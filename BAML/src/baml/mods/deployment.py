"""Reversible JP 1.75.0 preset deployment. Never take filenames from user manifests."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import mika
from .approved import PACKS, INDEXES
from ..storage.path_guard import check_game, check_path

VERSION = "JP-1.75.0"
LABELS = {"ch0069":"未花 / Mika", "ch0139":"妃咲 / Kisaki"}


def enabled(snapshot):
    if (snapshot.damaged or snapshot.warnings or snapshot.rule_errors or
            snapshot.analysis.collisions or snapshot.analysis.problems):
        raise ValueError("预设校验未通过 / Check preset")
    codes = set()
    for mod in snapshot.records:
        if mod.id not in snapshot.enabled:
            continue
        code = next((k for k,v in PACKS.items() if v["source"] == mod.hashes), None)
        if code is None or code in codes:
            raise ValueError("不支持或重复的包 / Unsupported or duplicate: " + mod.name)
        codes.add(code)
    mika.require(len(codes)==len(snapshot.enabled), "预设缺少资源 / Missing selection")
    return codes


def marker(root):
    return root / "AutoBackup" / "pending.json"


def pending(root):
    path = marker(root)
    check_path(path)
    return path.exists()


class Deployment:
    def __init__(self, root, game, idle):
        self.root, self.game, self.idle = root, game, idle
        self.assets = game / "BlueArchive_Data/StreamingAssets"
        self.target = self.assets / "AssetBundles"
        self.cache = root / "AutoAssets" / VERSION
        self.journal = marker(root)
        self.files = {n:(code, pair) for code,pack in PACKS.items() for n,pair in pack["files"].items()}

    def backup(self, name):
        folder = "MikaBackup" if self.files[name][0]=="ch0069" else "AutoBackup"
        return self.root / folder / VERSION / name

    def inspect(self, recovery=False):
        check_game(self.root, str(self.game))
        mika.version(self.game)
        for filename, digest in INDEXES.items():
            mika.require(mika.sha(self.assets/filename)==digest, "索引变化 / Catalog changed")
        result = {}
        for name,(code,pair) in self.files.items():
            actual = mika.sha(self.target/name)
            mika.require(actual in pair, "未知文件，禁止覆盖 / Unknown file: "+name)
            result[name] = pair.index(actual)
            saved = self.backup(name)
            check_path(saved)
            if saved.exists() or result[name]:
                mika.require(mika.sha(saved)==pair[0], "备份校验失败 / Bad backup: "+name)
        if not recovery:
            for code in PACKS:
                values = {result[n] for n in PACKS[code]["files"]}
                mika.require(len(values)==1, "检测到部分替换，请先还原 / Partial deployment")
        return result

    def begin(self, codes):
        self.idle()
        mika.require(not pending(self.root), "有未完成的恢复 / Recovery pending")
        before = self.inspect()
        mika.require(codes <= PACKS.keys(), "Unknown selection")
        wanted = {n:int(c in codes) for n,(c,_) in self.files.items()}
        for n,(_,pair) in self.files.items():
            if wanted[n] or before[n]:
                mika.require(mika.sha(self.cache/n)==pair[1], "适配缓存缺失或已变更 / Bad conversion: "+n)
            saved = self.backup(n)
            if not saved.exists():
                saved.parent.mkdir(parents=True, exist_ok=True)
                mika.copy_checked(self.target/n,saved,pair[0])
        self.idle()
        self.journal.parent.mkdir(parents=True,exist_ok=True)
        check_path(self.journal)
        with NamedTemporaryFile("w",dir=self.journal.parent,delete=False,encoding="utf8") as out:
            json.dump(dict(version=VERSION, game=str(self.game), selected=sorted(codes)),out)
            out.flush()
            os.fsync(out.fileno())
        Path(out.name).rename(self.journal)
        try:
            self.set_files(wanted)
        except Exception:
            self.finish(before)
            raise
        return before

    def set_files(self, wanted):
        current = self.inspect(True)
        for n,(_,pair) in self.files.items():
            index = wanted[n]
            if index == current[n]:
                continue
            self.idle()
            mika.version(self.game)
            src = self.cache/n if index else self.backup(n)
            mika.copy_checked(src,self.target/n,pair[index],pair[current[n]])
        mika.require(self.inspect(True)==wanted,"最终校验失败 / Verification failed")

    def finish(self, rollback=None):
        self.idle()
        check_path(self.journal)
        state = json.loads(self.journal.read_text("utf8"))
        mika.require(state.get("version")==VERSION and Path(state["game"])==self.game,
                     "请恢复原游戏路径 / Original game path required")
        self.set_files(rollback if rollback is not None else dict.fromkeys(self.files,0))
        self.journal.unlink()
