"""Local Windows paths only. No general-purpose write API."""
from ctypes import windll
import os
import stat
from pathlib import Path


def check_path(path: Path):
    raw = str(path)
    if (not path.is_absolute() or ".." in path.parts or raw.startswith("\\\\")
            or ":" in raw[len(path.drive):] or "\0" in raw
            or any(p.endswith((" ", ".")) or os.path.isreserved(p)
                   for p in path.parts[1:])):
        raise ValueError("需要本地绝对路径 / Invalid local path")
    if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
        raise ValueError("仅限本地磁盘 / Local disks only")
    existing = None
    for node in [*reversed(path.parents), path]:
        try:
            info = node.lstat()
        except FileNotFoundError:
            break
        existing = node
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"拒绝目录联接或链接 / Link rejected: {node}")
        if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise ValueError(f"拒绝硬链接 / Hard link rejected: {node}")

    # Compare the final handle path to reject SUBST and short-name aliases.
    if existing is None or Path(os.path.realpath(existing, strict=True)) != existing:
        raise ValueError("拒绝别名路径 / Path alias rejected")


def check_client(root: Path, client: str, require_file=True):
    check_path(root)
    if not client:
        return
    exe = Path(client)
    check_path(exe)
    if exe.suffix.lower() != ".exe" or (require_file and not exe.is_file()):
        raise ValueError("请选择存在的 EXE 文件 / Select an existing EXE")
    game, data = exe.parent.resolve(), root.resolve()
    if data.is_relative_to(game) or game.is_relative_to(data):
        raise ValueError("游戏目录与工作区重叠 / Game and workspace overlap")


def check_game(root: Path, directory: str, require_files=True):
    if not directory:
        return
    game = Path(directory)
    check_path(game)
    if not game.name or root.resolve().is_relative_to(game.resolve()) or game.resolve().is_relative_to(root.resolve()):
        raise ValueError("游戏安装目录不能与数据目录重叠 / Overlapping game and data folders")
    if require_files:
        exe = game / "BlueArchive.exe"
        assets = game / "BlueArchive_Data/StreamingAssets/AssetBundles"
        check_path(exe)
        check_path(assets)
        if not exe.is_file() or not assets.is_dir():
            raise ValueError("请选择包含 BlueArchive.exe 和 BlueArchive_Data 的游戏安装目录 / Select the game folder")
