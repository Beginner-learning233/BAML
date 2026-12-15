"""Build a private asset tree from the active BAML preset. Never launch a client."""
import json
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from baml.config.manager import Manager
from baml.config.presets import Presets
from baml.mods.manager import Repository
from baml.mods import pc, mika
from baml.runtime import LAYOUT
from baml.storage.vault import overlap
from baml.storage.path_guard import check_path


def selected(snap):
    if snap.damaged or snap.warnings or snap.rule_errors or snap.analysis.collisions or snap.analysis.problems:
        raise ValueError("预设存在冲突、损坏或依赖异常，请在仓库检查。" + str(snap.warnings))
    mods = [m for m in snap.records if m.id in snap.enabled]
    if not mods:
        raise ValueError("当前预设未勾选 Mod，未建立会话。")
    for mod in mods:
        if not pc.eligible(mod):
            raise ValueError(mod.name + " 需要四个 Spine 资源包")
    return mods


INDEXES = ("catalog_Remote.bin", "AssetBundles/Catalog/BundlePackingInfo.bytes")


def baseline(assets, session):
    """Use pristine Mika templates even if the shared install was already modified."""
    mika.version(assets.parent.parent)
    target = session / "reference"
    for name in INDEXES:
        src = assets / name
        check_path(src)
        (target/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target/name)
    for name, pair in mika.FILES.items():
        src = assets/"AssetBundles"/name
        if pc.digest(src) == pair[1]:
            src = LAYOUT.data/"MikaBackup/JP-1.75.0"/name
        if pc.digest(src) != pair[0]:
            raise ValueError("未花原版校验失败")
        shutil.copyfile(src, target/"AssetBundles"/name)
    return target


def build():
    LAYOUT.validate()
    manager = Manager(LAYOUT.data)
    repo = Repository(manager)
    vault = repo.vault
    presets = Presets(repo)
    assets = pc.resources(manager.current.game_dir)
    if overlap(vault.root, assets.parent.parent):
        raise ValueError("数据目录与游戏目录重叠")
    base = vault.root / "OfflineSessions"
    check_path(base)
    indexes = {name: pc.digest(assets/name) for name in INDEXES}
    with vault.lock(1):
        with vault.transaction():
            snap = presets.run_locked()
            mods = selected(snap)
            for mod in mods:
                if not repo.verify(mod.id).ok:
                    raise ValueError(mod.name + " 校验失败")
        base.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".building-", dir=base) as temp:
            session = Path(temp)
            bundles = session / "BlueArchive_Data/StreamingAssets/AssetBundles"
            bundles.mkdir(parents=True)
            rows = {}
            for mod in mods:
                print("正在适配", mod.name, flush=True)
                parent = session / "PCExports" / mod.id
                parent.mkdir(parents=True)
                with tempfile.TemporaryDirectory(prefix=".partial-", dir=parent) as tmp:
                    stage = Path(tmp)
                    source = baseline(assets, session) if mod.hashes == mika.SOURCE else assets
                    pc.convert(repo.folder(mod.id), source, stage)
                    code = pc.validate(stage, mod, source)
                    for row in json.loads((stage/"manifest.json").read_text("utf8"))["files"]:
                        name = row["file"]
                        if name.casefold() in rows:
                            raise ValueError("资源目标冲突 " + name)
                        (stage/name).rename(bundles/name)
                        live = pc.digest(assets/"AssetBundles"/name)
                        if source == assets and live != row["original_sha256"]:
                            raise ValueError("游戏资源发生变化")
                        if source != assets and live not in mika.FILES[name]:
                            raise ValueError("未知的未花版本")
                        rows[name.casefold()] = dict(row, mod=mod.name, character=code,
                            shared_sha256=live, reference="backup_or_original" if source != assets else "installed")
                parent.rmdir()
            (session/"PCExports").rmdir()
            with vault.transaction():
                selected(presets.run_locked(revision=snap.revision))
                if Manager(LAYOUT.data).current.game_dir != manager.current.game_dir:
                    raise ValueError("游戏目录已变化")
                for mod in mods:
                    if not repo.verify(mod.id).ok:
                        raise ValueError("源文件已变化")
                if any(pc.digest(assets/n) != h for n,h in indexes.items()):
                    raise ValueError("游戏索引发生变化")
                for row in rows.values():
                    name = row["file"]
                    if (pc.digest(bundles/name) != row["sha256"] or
                        pc.digest(assets/"AssetBundles"/name) != row["shared_sha256"]):
                        raise ValueError("资源已变化 " + name)
                report = dict(preset=snap.names[snap.active], revision=snap.revision,
                              game_tested=False, indexes=indexes, files=list(rows.values()))
                (session/"session.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),"utf8")
                final = base / ("session-" + session.name.removeprefix(".building-"))
                session.rename(final)
                return final


if __name__ == "__main__":
    try:
        path = build()
        print("离线资源回读通过，未启动游戏。", path, flush=True)
    except Exception as exc:
        print("隔离失败：", exc, flush=True)
        sys.exit(1)
