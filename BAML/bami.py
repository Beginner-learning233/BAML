"""BAMI offline host. No process attachment or writes to game resources."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import isolated as iso
sys.path.insert(0, str(ROOT.parent))
import check_mika as engine
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QVBoxLayout, QWidget, QPushButton

TREE = "BlueArchive_Data/StreamingAssets/AssetBundles"
PATTERN = re.compile(r"assets-_mx-spine(characters|lobbies)-(ch[0-9]+)_(spr|home)-_mxdependency-(textures|textassets)-[\d-]+_assets_all_[a-f0-9]{32}\.bundle")


def groups(rows):
    result = {}
    for row in rows:
        match = PATTERN.fullmatch(row["file"])
        if not match:
            raise ValueError("不支持的资源名")
        family, code, role, kind = match.groups()
        if code != row["character"] or (family == "characters") != (role == "spr"):
            raise ValueError("角色或场景不匹配")
        pair = result.setdefault((code, role), {})
        if kind in pair:
            raise ValueError("重复映射")
        pair[kind] = row
    if not result or any(len(pair) != 2 or (code, "home" if role=="spr" else "spr") not in result
                         for (code,role),pair in result.items()):
        raise ValueError("立绘或大厅不完整")
    return result


def read_bundle(folder, row, expected):
    path = folder / row["file"]
    iso.check_path(path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row[expected]:
        raise ValueError("资源校验失败 " + path.name)
    return engine.objects(engine.UnityPy.load(data))


def textures(folder, pair, expected):
    text = read_bundle(folder, pair["textassets"], expected)
    objects = {key[2]: engine.raw(obj) for key,obj in text.items() if key[0]=="TextAsset"}
    row = pair["textures"]
    name = row["character"].upper() + ("_spr" if "_spr-" in row["file"] else "_home")
    if engine.version(objects[name+".skel"]) != b"4.2.33":
        raise ValueError("仅验证过 Spine 4.2.33")
    atlas = objects[name+".atlas"].decode("utf8")
    pages = re.findall(r"(?m)^([^\r\n]+)\.png\s*\nsize:\s*(\d+),\s*(\d+)", atlas)
    images = {key[2]:obj for key,obj in read_bundle(folder,row,expected).items() if key[0]=="Texture2D"}
    if not pages or len(pages)!=len({p[0] for p in pages}):
        raise ValueError("图集页异常")
    out = {}
    for page,w,h in pages:
        texture = images[page]
        if (texture.m_Width,texture.m_Height) != (int(w),int(h)) or max(int(w),int(h))>8192:
            raise ValueError("图集尺寸错误")
        image = texture.image.convert("RGBA")
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        image.thumbnail((1200,1200))
        preview = QImage(image.tobytes(),image.width,image.height,QImage.Format_RGBA8888).copy()
        out[page] = (digest,preview)
    return out


def load(session):
    iso.check_path(session/"session.json")
    plan = json.loads((session/"session.json").read_text("utf8"))
    game = iso.pc.resources(iso.Manager(iso.LAYOUT.data).current.game_dir)
    if any(iso.pc.digest(game/key)!=plan["indexes"][key] for key in iso.INDEXES):
        raise ValueError("索引已更新，请重新创建会话")
    result = []
    for (code,role),pair in groups(plan["files"]).items():
        print(code, role, flush=True)
        base = session/"reference/AssetBundles" if pair["textures"]["reference"]=="backup_or_original" else game/"AssetBundles"
        first = textures(base,pair,"original_sha256")
        second = textures(session/TREE,pair,"sha256")
        if first.keys()!=second.keys():
            raise ValueError("图集页面不匹配")
        for page in first:
            result.append((code+" · "+("立绘" if role=="spr" else "大厅")+" · "+page,first[page],second[page]))
    return result


class Viewer(QWidget):
    def __init__(self, pages):
        super().__init__()
        self.pages = pages
        self.setWindowTitle("BAMI  |  离线纹理对照")
        self.resize(860,780)
        layout = QVBoxLayout(self)
        self.list = QComboBox()
        self.list.addItems([name for name,_,_ in pages])
        self.canvas = QLabel(alignment=Qt.AlignCenter)
        self.canvas.setMinimumSize(300,300)
        self.canvas.setStyleSheet("background:#202b39")
        self.canvas.setSizePolicy(self.canvas.sizePolicy().Policy.Ignored,self.canvas.sizePolicy().Policy.Ignored)
        self.info = QLabel()
        self.switch = QPushButton()
        self.switch.setCheckable(True)
        self.switch.setChecked(True)
        layout.addWidget(self.list)
        layout.addWidget(self.canvas,1)
        layout.addWidget(self.info)
        layout.addWidget(self.switch)
        self.list.currentIndexChanged.connect(self.draw)
        self.switch.toggled.connect(self.draw)
        self.draw()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.draw()

    def draw(self):
        name,a,b = self.pages[self.list.currentIndex()]
        use = self.switch.isChecked()
        digest,image = b if use else a
        self.canvas.setPixmap(QPixmap.fromImage(image).scaled(self.canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.switch.setText("查看参考纹理" if use else "查看隔离 Mod")
        self.info.setText(("隔离 Mod" if use else "参考纹理")+"   ·   "+("像素不同" if a[0]!=b[0] else "像素相同")+"   ·   "+digest[:16]+"   ·   仅显示图集，未启动游戏")


def main():
    test = sys.argv[1:2]==["--test"]
    session = Path(sys.argv[2]) if test else iso.build()
    print(session, flush=True)
    pages = load(session)
    app = QApplication(["BAMI"])
    viewer = Viewer(pages)
    viewer.show()
    if test or app.platformName()=="offscreen":
        for i,(name,a,b) in enumerate(pages):
            viewer.list.setCurrentIndex(i)
            state = []
            for mode in (False,True):
                viewer.switch.setChecked(mode)
                app.processEvents()
                img = viewer.canvas.pixmap().toImage()
                assert not img.isNull()
                state.append(hashlib.sha256(img.constBits()).hexdigest())
            print(name, a[0]!=b[0], state[0]!=state[1])
        QTimer.singleShot(0,viewer.close)
        return app.exec()
    print("离线图集已打开。关闭对照窗口后可继续操作 BAML。", flush=True)
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
