"""Read-only PC asset inputs, independent, immutable export generations."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from ..runtime import LAYOUT
from . import mika
from ..storage.path_guard import check_path
from ..storage.vault import overlap, walk


def eligible(mod):
    return len(mod.hashes) == 4 and all(
        "/" not in name and name.startswith("assets-_mx-spine") and name.endswith(".bundle")
        for name in mod.hashes)


def resources(game_dir):
    game = Path(game_dir) if game_dir else mika.GAME
    assets = game / "BlueArchive_Data" / "StreamingAssets"
    for path in (assets / "catalog_Remote.bin", assets / "AssetBundles/Catalog/BundlePackingInfo.bytes"):
        check_path(path)
        if not path.is_file():
            raise ValueError("未找到 PC 资源目录，请检查客户端路径 / Missing PC catalogs")
    return assets


def convert(folder, assets, stage):
    if getattr(sys, "frozen", False):
        exe = LAYOUT.program / "BAML-PC" / "BAML-PC.exe"
        check_path(exe)
        cmd = [str(exe)]
    else:
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(LAYOUT.program / "pc_worker.py")]
    from ..launcher.command import client_search_path
    with client_search_path():
        child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    with child:
        try:
            _, errors = child.communicate(json.dumps([str(folder), str(assets), str(stage)]).encode(),
                                          timeout=300)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
    if child.returncode:
        reason = [s for s in errors.decode("utf8", "replace").splitlines()
                  if s.strip() and not s.startswith("[PYI-")]
        raise ValueError(reason[-1][:300] if reason else f"PC worker exit {child.returncode}")


def digest(path):
    check_path(path)
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate(stage, mod, assets):
    manifest = stage / "manifest.json"
    check_path(manifest)
    data = json.loads(manifest.read_text("utf8"))
    rows = data["files"]
    code = data["character"]
    if (not re.fullmatch("[a-z0-9_]+", code) or len(rows) != 4 or data["game_tested"] is not False
            or {Path(r["source"]).name: r["source_sha256"] for r in rows} != mod.hashes):
        raise ValueError("源包不匹配 / Source mismatch")
    names = {r["file"] for r in rows}
    if (len(names) != 4 or any(not re.fullmatch(r"[a-zA-Z0-9_-]+[.]bundle", n) for n in names)
            or {p.relative_to(stage).as_posix() for p in walk(stage)} != names | {"manifest.json"}):
        raise ValueError("导出文件异常 / Unexpected export files")
    for row in rows:
        name = row["file"]
        if (digest(stage / name) != row["sha256"] or
                digest(assets / "AssetBundles" / name) != row["original_sha256"]):
            raise ValueError("输出或客户端资源已变化 / Output or PC assets changed")
        row["source"] = Path(row["source"]).name
        row["original"] = name
    data.update(schema=1, mod_id=mod.id, mod_version=mod.version)
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    return code


def export_pc(repo, mod, tick=lambda size: None):
    if not eligible(mod):
        raise ValueError("仅支持根目录中的四个角色包 / Expected four top-level Spine bundles")
    vault = repo.vault
    with vault.lock(1), vault.transaction():
        assets = resources(vault.manager.current.game_dir)
        if overlap(vault.root, assets.parent.parent):
            raise ValueError("游戏与数据目录重叠 / Overlapping game and data directories")
        if repo.read(mod.id) != mod or not repo.verify(mod.id, tick).ok:
            raise ValueError("请刷新并校验原包 / Refresh and verify package")
        if mod.hashes == mika.SOURCE:
            for name, pair in mika.FILES.items():
                if digest(assets / "AssetBundles" / name) != pair[0]:
                    raise ValueError("未花已应用或游戏资源变化，请先确认原版 / Original Mika resources required")
        dest = vault.root / "PCExports" / mod.id
        check_path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        check_path(dest)
        with tempfile.TemporaryDirectory(dir=dest, prefix=".partial-") as temp:
            stage = Path(temp)
            convert(repo.folder(mod.id), assets, stage)
            code = validate(stage, mod, assets)
            vault.validate()
            if repo.read(mod.id) != mod or not repo.verify(mod.id).ok:
                raise ValueError("适配期间原包已变化 / Source changed")
            final = dest / (code + datetime.now().strftime("-%Y%m%d-%H%M%S-%f"))
            check_path(final)
            stage.rename(final)
            return final
