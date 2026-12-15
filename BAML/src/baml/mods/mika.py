"""Local, reversible CH0069 appearance switch. Only the pinned four bundles."""
from pathlib import Path
import csv
import hashlib
import json
import msvcrt
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass

BASE = Path(sys.executable).parent.parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[4]
GAME = Path(r"E:\YostarGames\BlueArchive_JP")
MOD = BASE / "exports/Mika-20261214-155639-264474"
BACKUP = BASE / "BAML-Data/MikaBackup/JP-1.75.0"
FILES = {
    "assets-_mx-spinecharacters-ch0069_spr-_mxdependency-textassets-2025-07-02_assets_all_a806a07dc4a6e85cccf8c2699773add7.bundle": [
        "66b5f809fc7d6f32430782ceec1f1c8ff6f76f2e3d45880f0e2075b9111d62f1",
        "94d2811de33cddcd59d18627c88b6dd1512d62b30135f2780f21a41c4655216a"
    ],
    "assets-_mx-spinecharacters-ch0069_spr-_mxdependency-textures-2025-07-02_assets_all_2f05601defd38a7f85614a0a41299b7b.bundle": [
        "6d09db5b8c1688a4fc1b7207d04a7ac4bcc60e637d12a5eb41da35f06cd8a130",
        "407c4c2183acc20dbcbc85b81332e4861c3eb4f62d06e28d3a55fea847598d57"
    ],
    "assets-_mx-spinelobbies-ch0069_home-_mxdependency-textassets-2025-07-02_assets_all_ba53f61ba618705572608e50d3d8c056.bundle": [
        "08679b7dbe050591d477a34c918a8f068796dc2589bffa7c31f340cc71abc5be",
        "d849b1b1b55f6f1ec0d9c5c058c9a88c1e5685cb9869aa13df0cc3e495f17d78"
    ],
    "assets-_mx-spinelobbies-ch0069_home-_mxdependency-textures-2025-07-02_assets_all_541f158778ca482fe892ba0ca4fcabff.bundle": [
        "43768009ddcfefa0ae61aafbe047b868675d6851644d9357bc4a6d07f30960c7",
        "6074108db278f88945bcc91a22acc03df4555c0460a6bfb4d666392092acf135"
    ]
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def guard(path):
    for p in (*reversed(path.parents), path):
        try:
            s = p.lstat()
        except FileNotFoundError:
            break
        require(not s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, f"拒绝链接 {p}")
        if stat.S_ISREG(s.st_mode):
            require(s.st_nlink == 1, f"拒绝硬链接 {p}")


def sha(path):
    guard(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version(game):
    for name in ("manifest.json", "game-launcher-config.json"):
        path = game / name
        guard(path)
        require(json.loads(path.read_text("utf-8-sig"))["version"] == "1.75.0", "版本变化，已停止")


def idle(game):
    version(game)
    tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
    result = subprocess.check_output([str(tasklist), "/FO", "CSV", "/NH"], timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    names = [row[0].casefold() for row in csv.reader(result.decode("mbcs","replace").splitlines()) if row]
    require(names and any(n.endswith(".exe") for n in names), "无法确认进程状态")
    require(not any("bluearchive" in n or "yostar" in n for n in names), "请先关闭游戏和启动器")


def copy_checked(src, dst, expected, previous=None):
    guard(src)
    guard(dst)
    with tempfile.NamedTemporaryFile(dir=dst.parent, prefix=".baml-", delete=False) as stream:
        temp = Path(stream.name)
        try:
            with src.open("rb") as source:
                shutil.copyfileobj(source, stream, 1024 * 1024)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        require(sha(temp) == expected, "复制校验错误")
        if previous is None:
            temp.rename(dst)  # Windows refuses an existing destination.
        else:
            require(sha(dst) == previous, "目标已变化，停止覆盖")
            os.replace(temp, dst)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def lock(backup):
    guard(backup)
    backup.mkdir(parents=True, exist_ok=True)
    path = backup / "operation.lock"
    guard(path)
    with path.open("a+b") as stream:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        yield


def switch(action, game, mod, backup, check=None):
    check = check or idle
    require(action in ("backup", "apply", "restore", "status"), "Invalid action")
    target = game / "BlueArchive_Data/StreamingAssets/AssetBundles"
    with lock(backup):
        if action in ("backup", "status"):
            version(game)
        else:
            check(game)
        before = {n: sha(target / n) for n in FILES}
        for n, pair in FILES.items():
            require(before[n] in pair, "发现未知或已更新文件，未覆盖 " + n)
            if action in ("apply", "backup"):
                require(sha(mod / n) == pair[1], "适配包变化 " + n)
        count = sum(before[n] == pair[1] for n, pair in FILES.items())
        print(f"当前未花适配包 {count}/4")
        if action == "status":
            return count
        for n, pair in FILES.items():
            saved = backup / n
            guard(saved)
            if not saved.exists():
                require(before[n] == pair[0], "原件备份缺失 " + n)
                copy_checked(target / n, saved, pair[0])
            require(sha(saved) == pair[0], "原件备份不匹配 " + n)
        print("原件备份校验通过 4/4", backup)
        if action == "backup":
            return
        index = int(action == "apply")
        if index:
            require(count in (0, 4), "发现部分替换，请先还原")
        sources = (backup, mod)
        changed = []
        try:
            for n, pair in FILES.items():
                if before[n] == pair[index]:
                    continue
                check(game)
                changed.append(n)
                copy_checked(sources[index] / n, target / n, pair[index], before[n])
            require(all(sha(target/n) == pair[index] for n, pair in FILES.items()), "最终复核失败")
        except BaseException:
            if index:
                for n in reversed(changed):
                    if sha(target/n) == FILES[n][1]:
                        copy_checked(backup/n, target/n, FILES[n][0], FILES[n][1])
                require(all(sha(target/n) == before[n] for n in FILES), "回滚未完成，请关闭游戏后还原")
                print("已回滚")
            raise
        print(("未花资源已还原", "未花资源已替换")[index], "SHA-256 4/4")


SOURCE = {
    "assets-_mx-spinecharacters-ch0069_spr-_mxdependency-textassets-2025-07-02_assets_all_2714686666.bundle": "531a750ecbfa3c822cc7680faecce730608c38547488418020ac6d34ceb6a5f8",
    "assets-_mx-spinecharacters-ch0069_spr-_mxdependency-textures-2025-07-02_assets_all_2898597233.bundle": "da18c61fd4ddabef6f357b51f7cefdd5bfc45316fd2e13c18b45a38088b452dd",
    "assets-_mx-spinelobbies-ch0069_home-_mxdependency-textassets-2025-07-02_assets_all_2623537973.bundle": "4efac6ef2fbf781ae304ae5628641bfa92dfdd8c3a85981647671423f7eeddfc",
    "assets-_mx-spinelobbies-ch0069_home-_mxdependency-textures-2025-07-02_assets_all_354550307.bundle": "45908df5bcc4ba0b6daebdcbcea6daba047c1b6edb7a219e799be6ea06a0a16c"
}

@dataclass(frozen=True)
class Plan:
    actual: int
    wanted: bool | None
    can_restore: bool
    can_apply: bool
    detail: str = ""

    @property
    def action(self):
        if self.wanted is False and self.can_restore:
            return "restore"
        if self.wanted and self.can_apply:
            return "apply"
        return ""


def paths(vault):
    game = Path(vault.manager.current.game_dir) if vault.manager.current.game_dir else GAME
    return game, vault.root.parent / "exports" / MOD.name, vault.root / "MikaBackup/JP-1.75.0"


def plan(vault, snap):
    matches = [m for m in snap.records if m.hashes == SOURCE]
    enabled = [m for m in matches if m.id in snap.enabled]
    wanted = bool(enabled) if matches else None
    blocked = (snap.damaged or snap.warnings or snap.rule_errors or snap.analysis.collisions
               or snap.analysis.problems or len(enabled) > 1)
    if blocked:
        wanted = None
    if not matches and not (vault.root / "MikaBackup").is_dir():
        return Plan(-1, None, False, False)
    try:
        game, mod, backup = paths(vault)
        version(game)
        target = game / "BlueArchive_Data/StreamingAssets/AssetBundles"
        current = {n: sha(target/n) for n in FILES}
        require(all(current[n] in pair for n,pair in FILES.items()), "资源已更新或未知 / Unknown resources")
        count = sum(current[n] == pair[1] for n,pair in FILES.items())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return Plan(-1, wanted, False, False, str(exc))
    try:
        for n, pair in FILES.items():
            saved = backup/n
            guard(saved)
            if saved.exists() or current[n] != pair[0]:
                require(sha(saved) == pair[0], "备份不匹配 / Backup mismatch")
        if count == 0 and wanted:
            require(all(sha(mod/n) == pair[1] for n,pair in FILES.items()),
                    "适配包不匹配 / Export mismatch")
    except (ValueError, OSError) as exc:
        return Plan(count, wanted, False, False, str(exc))
    return Plan(count, wanted, count > 0, count == 0 and wanted is True,
                "预设检查未通过 / Check preset" if blocked else "")


def deploy(presets, revision, previous, restore=False):
    from .deployment import pending
    vault = presets.repo.vault
    with vault.lock(1), vault.transaction():
        require(not pending(vault.root), "请先恢复自动部署 / Recover automatic session first")
        snap = presets.run_locked(revision=revision)
        fresh = plan(vault, snap)
        require(fresh == previous, "状态已变化，请刷新 / Refresh status")
        action = "restore" if restore and fresh.can_restore else fresh.action
        require(bool(action) and (not restore or action == "restore"), "无法执行 / Unavailable")
        switch(action, *paths(vault))
        return plan(vault, snap)
