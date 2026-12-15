import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import logging

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT.parent / "vendor")]
from baml.config.manager import Manager
from baml.config.presets import Presets
from baml.mods.manager import Repository
from baml.offline import OfflineAdapter, build, require, HOST, VERSION
from baml.runtime import LAYOUT


def view(folder, check):
    from PySide6.QtWidgets import QApplication, QLabel, QTabWidget
    from PySide6.QtGui import QPixmap
    from PySide6.QtCore import Qt
    app = QApplication([])
    tabs = QTabWidget()
    tabs.setWindowTitle("BAML · 离线贴图预览 / Offline textures")
    plan = json.loads((folder / "session.json").read_text("utf8"))
    require((plan["host"], plan["version"]) == (HOST, VERSION), "host mismatch")
    for mod in plan["mods"]:
        for entry in mod["mappings"]:
            name = entry["target"]
            raw = (folder / name).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == entry["sha256"], "corrupt session")
            if name.endswith(".png"):
                pix = QPixmap()
                require(pix.loadFromData(raw, "PNG"), "decode error")
                label = QLabel()
                label.setAlignment(Qt.AlignCenter)
                label.setPixmap(pix.scaled(800, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                tabs.addTab(label, name)
                print(name, pix.width(), pix.height(), entry["sha256"][:12], flush=True)
    if not tabs.count():
        tabs.addTab(QLabel("未启用 Mod / No mods"), "Default")
    tabs.show()
    app.processEvents()
    if check:
        require(not tabs.grab().isNull(), "render failed")
        return 0
    return app.exec()


def main():
    args = argparse.ArgumentParser()
    group = args.add_mutually_exclusive_group()
    group.add_argument("--demo", action="store_true")
    group.add_argument("--mika", action="store_true")
    group.add_argument("--clean", action="store_true")
    args.add_argument("--check", action="store_true")
    args.add_argument("--unity", action="store_true")
    opt = args.parse_args()
    with tempfile.NamedTemporaryFile(mode="w", prefix="baml-offline-", suffix=".log",
                                     delete=False, encoding="utf8") as log:
        print("Log:", log.name, flush=True)
        logging.basicConfig(stream=log, format="%(asctime)s %(message)s", level=logging.INFO)
        logging.info("start unity=%s clean=%s", opt.unity, opt.clean)
        try:
            code = session(opt)
        except Exception as exc:
            logging.error("failed %s", type(exc).__name__)
            raise
        logging.info("exit %s", code)
        return code


def session(opt):
    with tempfile.TemporaryDirectory(prefix="baml-preview-") as tmp:
        base = Path(tmp)
        isolated = opt.demo or opt.mika or opt.clean
        service = Presets(Repository(Manager(base / "Data" if isolated else LAYOUT.data)))
        if opt.demo or opt.mika:
            src = HERE / "demo" if opt.demo else ROOT.parent / "local-mods" / "CH0069"
            service.run("toggle", service.repo.add(src).id)
        folder = base / "session"
        folder.mkdir()
        plan = build(service, OfflineAdapter(json.loads((HERE / "mika.json").read_text())), folder)
        print("preset", plan["preset"], "mods", len(plan["mods"]), flush=True)
        logging.info("preset=%s order=%s", plan["preset"], [m["id"] for m in plan["mods"]])
        if opt.unity:
            exe = HERE / "Player" / "BamlOfflineDemo.exe"
            require(exe.is_file(), "请先构建离线 Unity 示例")
            result = subprocess.run([str(exe), "--baml-session", str(folder)], cwd=exe.parent)
            require(result.returncode == 0, "Unity exit " + str(result.returncode))
            valid = {e["sha256"] for m in plan["mods"] for e in m["mappings"]
                     if e["target"].endswith(".png")} or {"clean"}
            require((folder / "receipt").read_text() in valid, "missing Unity confirmation")
            print("Unity confirmed")
            return 0
        return view(folder, opt.check)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("Preview failed:", type(exc).__name__, str(exc), file=sys.stderr)
        sys.exit(1)
