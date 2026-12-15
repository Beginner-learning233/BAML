"""Read-only enumeration. This module never creates paths or imports packages."""
from dataclasses import dataclass
from pathlib import Path
from .path_guard import check_client, check_path, check_game
from .vault import overlap


def external_root(data, settings):
    path = Path(settings.external)
    check_path(path)
    check_client(data, settings.client, False)
    check_game(data, settings.game_dir, False)
    if (not path.name or overlap(path, data) or (settings.game_dir and overlap(path, Path(settings.game_dir))) or
            (settings.client and overlap(path, Path(settings.client).parent))):
        raise ValueError("请选择独立目录，不能是磁盘根目录或与游戏、仓库重叠 / Select an isolated folder")
    if not path.is_dir():
        raise FileNotFoundError("请选择已存在的外部目录 / Select an existing directory")
    return path


@dataclass(frozen=True)
class Inventory:
    folders: int
    files: int
    size: int


def inspect_tree(root, progress=lambda count: None):
    pending = [root]
    seen = set()
    files = size = 0
    while pending:
        folder = pending.pop()
        check_path(folder)
        info = folder.stat()
        identity = (info.st_dev, info.st_ino) if info.st_ino else folder.resolve()
        if identity in seen:
            raise ValueError("目录循环 / Directory loop")
        seen.add(identity)
        for item in folder.iterdir():
            check_path(item)
            if item.is_dir():
                pending.append(item)
            elif item.is_file():
                size += item.stat().st_size
                files += 1
                progress(1)
            else:
                raise ValueError("不支持的条目 / Unsupported entry")
    return Inventory(len(seen) - 1, files, size)
