"""Only UUID packages under mods/ and fresh transaction directories under staging/."""
from contextlib import contextmanager
import msvcrt
import os
import stat
from pathlib import Path
import re
from uuid import uuid4

from .path_guard import check_client, check_path, check_game


def validate_id(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("无效的 Mod ID / Invalid Mod ID")
    return value


def overlap(left, right):
    a, b = left.resolve(), right.resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def walk(folder):
    check_path(folder)
    for item in folder.iterdir():
        check_path(item)
        if item.is_dir():
            yield from walk(item)
        elif item.is_file():
            yield item
        else:
            raise ValueError(f"不支持的文件 / Unsupported file: {item}")


class Vault:
    def __init__(self, manager):
        self.manager = manager
        self.root = manager.file.root
        self.mods = self.root / "mods"
        self.stage = self.root / "staging"

    def validate(self):
        check_client(self.root, self.manager.current.client, False)
        check_game(self.root, self.manager.current.game_dir, False)
        if self.manager.file.read() != self.manager.original:
            raise ValueError("设置已更改，请重开程序 / Settings changed, reopen BAML")

    def source(self, path):
        self.validate()
        check_path(path)
        client = self.manager.current.client
        game = self.manager.current.game_dir
        if (overlap(self.root, path) or (client and overlap(Path(client).parent, path))
                or (game and overlap(Path(game), path))):
            raise ValueError("来源与游戏或工作区重叠 / Source overlaps game or workspace")
        if self.manager.current.external:
            external = Path(self.manager.current.external)
            check_path(external)
            if overlap(external, path):
                raise ValueError("来源与外部工作区重叠 / Source overlaps external workspace")
        if not path.name or not (path.is_dir() or
                                 (path.is_file() and path.suffix.lower() == ".zip")):
            raise ValueError("请选择文件夹或 ZIP / Select a folder or ZIP")

    def guard(self, path):
        if not any(path.is_relative_to(base) for base in (self.mods, self.stage)):
            raise ValueError("超出仓库范围 / Outside repository")
        check_path(path)
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("路径越界 / Path escaped workspace")
        return path

    def package(self, key):
        return self.guard(self.mods / validate_id(key))

    def fresh(self):
        return self.guard(self.stage / uuid4().hex)

    @contextmanager
    def transaction(self):
        with self.lock():
            self.guard(self.mods).mkdir(parents=True, exist_ok=True)
            yield

    @contextmanager
    def lock(self, offset=0, *, readonly=False):
        # Byte zero serializes writes. Byte one belongs to a live launch session.
        self.validate()
        if not readonly:
            self.guard(self.stage).mkdir(parents=True, exist_ok=True)
        lock = self.guard(self.stage / "repository.lock")
        if readonly and not lock.exists():
            # A pristine workspace has no lock file. Do not create it for a read.
            yield
            self.validate()
            if self.guard(lock).exists():
                raise ValueError("仓库已更改，请刷新 / Library changed, refresh")
            return
        with lock.open("rb" if readonly else "a+b") as stream:
            stream.seek(offset)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if offset == 1:
                    raise BlockingIOError("Launch session busy") from error
                raise ValueError("仓库正在使用 / Repository busy") from error
            try:
                self.validate()
                yield
            finally:
                stream.seek(offset)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)

    def move(self, src, dst):
        self.validate()
        self.guard(src).rename(self.guard(dst))

    def removable(self, path):
        for item in walk(self.guard(path)):
            if item.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                raise PermissionError(f"只读文件 / Read-only file: {item}")

    def discard(self, path):
        # Only remove a transaction directory. Never follow a name in a manifest.
        if path.parent != self.stage:
            raise ValueError("Not a staging directory")
        validate_id(path.name)
        self.guard(path)
        if not path.exists():
            return
        self.removable(path)

        def remove(folder):
            for child in sorted(folder.iterdir(), key=lambda p: p.name == "manifest.json"):
                self.guard(child)
                if child.is_dir():
                    remove(child)
                else:
                    child.unlink()
            self.guard(folder).rmdir()

        remove(path)

    def store(self, package, text):
        target = self.guard(package / "manifest.json")
        temp = self.guard(package / (uuid4().hex + ".tmp"))
        with temp.open("x", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        self.validate()
        self.guard(temp).replace(self.guard(target))
