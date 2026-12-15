from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .manifest import Manifest, title
from ..storage.archive import copy_package, digest
from ..storage.vault import Vault, validate_id, walk


@dataclass(frozen=True)
class Report:
    missing: tuple = ()
    changed: tuple = ()
    extra: tuple = ()
    error: str = ""

    @property
    def ok(self):
        return not (self.missing or self.changed or self.extra or self.error)


class Repository:
    def __init__(self, manager):
        self.vault = Vault(manager)

    def read(self, key):
        package = self.vault.package(key)
        return Manifest.read(self.vault.guard(package / "manifest.json"), key)

    def scan(self):
        self.vault.validate()
        mods = self.vault.guard(self.vault.mods)
        records, errors = [], []
        if mods.exists():
            for path in mods.iterdir():
                try:
                    records.append(self.read(path.name))
                except (OSError, ValueError) as exc:
                    errors.append(f"{path.name}: {exc}")
        return sorted(records, key=lambda m: m.imported, reverse=True), errors

    def items(self):
        records, errors = self.scan()
        if errors:
            raise ValueError("\n".join(errors))
        return records

    def folder(self, key):
        self.vault.validate()
        self.read(key)
        path = self.vault.guard(self.vault.package(key) / "content")
        if not path.is_dir():
            raise FileNotFoundError(str(path))
        return path

    def suggest(self, path):
        self.vault.source(path)
        return title(path.name if path.is_dir() else path.stem)

    def find(self, name):
        return next((m for m in self.items() if m.name.casefold() == name.casefold()), None)

    def add(self, path, name=None, overwrite=None, progress=lambda n: None):
        path = Path(path)
        suggested = self.suggest(path)
        name = title(suggested if name is None else name)
        v = self.vault
        with v.transaction():
            old = self.find(name)
            if old and old.id != overwrite:
                raise FileExistsError(name)
            if overwrite is not None and not old:
                raise ValueError("更新目标已变更 / Update target changed")
            key = old.id if old else uuid4().hex
            target, stage, backup = v.package(key), v.fresh(), v.fresh()
            if old:
                v.removable(target)
            stage.mkdir()
            try:
                hashes, size = copy_package(v, path, stage / "content", progress)
                record = Manifest(key, name, old.version if old else "", old.notes if old else "",
                                  datetime.now(timezone.utc).isoformat(), str(path),
                                  "folder" if path.is_dir() else "zip", len(hashes), size, hashes)
                v.store(stage, record.encode())
                if old:
                    v.move(target, backup)
                try:
                    v.move(stage, target)
                except Exception:
                    if old:
                        v.move(backup, target)
                    raise
                if old:
                    try:
                        v.discard(backup)
                    except (OSError, ValueError) as error:
                        raise OSError(f"已更新，旧副本未清理 / Updated, cleanup failed: {backup}") from error
                return record
            finally:
                v.discard(stage)

    def edit(self, key, name, version, notes):
        validate_id(key)
        with self.vault.transaction():
            name = title(name)
            conflict = self.find(name)
            if conflict and conflict.id != key:
                raise FileExistsError(name)
            updated = replace(self.read(key), name=name, version=version.strip(), notes=notes.strip())
            self.vault.store(self.vault.package(key), updated.encode())
            return updated

    def delete(self, key):
        validate_id(key)
        v = self.vault
        with v.transaction():
            self.read(key)
            target, trash = v.package(key), v.fresh()
            v.removable(target)
            v.move(target, trash)
            try:
                v.discard(trash)
            except Exception:
                if trash.exists():
                    v.move(trash, target)
                raise

    def verify(self, key, progress=lambda n: None):
        self.vault.validate()
        record = self.read(key)
        folder = self.vault.guard(self.vault.package(key) / "content")
        actual = {}
        if folder.exists():
            for path in walk(folder):
                with path.open("rb") as src:
                    actual[path.relative_to(folder).as_posix()] = digest(src, progress)[0]
        expected = record.hashes
        return Report(tuple(sorted(expected.keys() - actual.keys())),
                      tuple(sorted(k for k in expected.keys() & actual.keys()
                                   if expected[k] != actual[k])),
                      tuple(sorted(actual.keys() - expected.keys())))

    def verify_many(self, keys, progress=lambda n: None):
        results = {}
        for key in keys:
            try:
                results[key] = self.verify(key, progress)
            except (ValueError, OSError) as error:
                results[key] = Report(error=str(error))
        return results
