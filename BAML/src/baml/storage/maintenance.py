"""Fixed local targets. Never traverse staging, accept deletion paths or store free text."""
from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
from time import time
from uuid import uuid4

from .path_guard import check_path
from .vault import Vault, overlap

LIMIT = 64 * 1024
LOGS = ("events.jsonl", "events.1.jsonl", "events.2.jsonl")
SUMMARY = "diagnostics.json"
EVENTS = frozenset(("library", "import", "edit", "remove", "preset", "verify",
                    "diagnose", "normal", "clean", "cleanup", "rules"))
LEVELS = ("info", "warn", "error")
REASONS = frozenset(("noClient", "badClient", "badBinary", "badArgs", "privateArgs", "staleLaunch",
                     "alreadyRunning", "cleanUnverified", "cleanRestoreError", "uacCancelled", "launchDenied", "launchFailed", "cancelled", "nonzero",
                     "terminated", "permissionHelp", "checkError", "missingExternal", "saveExternalError"))
INVALID = (ValueError, OSError, TypeError, RecursionError, OverflowError)


@dataclass(frozen=True)
class Overview:
    events: list
    log_bytes: int
    cache_bytes: int
    skipped: int
    archived: int
    summary: tuple
    removed: int
    folder: Path | None = None


def number(n):
    return type(n) is int and 0 <= n <= 4294967295


def validate_event(record):
    if (not isinstance(record, list) or len(record) not in (5, 6) or record[0] != "BAML1"
            or not number(record[1]) or record[2] not in EVENTS
            or record[3] not in LEVELS or not number(record[4])
            or (len(record) == 6 and record[5] not in REASONS)):
        raise ValueError("Invalid event")
    return record


def encode(row):
    return (json.dumps(row, separators=(",", ":")) + "\n").encode("ascii")


class Maintenance:
    def __init__(self, manager):
        self.vault = Vault(manager)
        self.logs = self.vault.root / "Logs"
        self.cache = self.vault.root / "Cache"

    def boundary(self):
        self.vault.validate()
        external = self.vault.manager.current.external
        if external:
            path = Path(external)
            check_path(path)
            if overlap(self.vault.root, path):
                raise ValueError("Unsafe workspace")

    def guard(self, path):
        if path.parent not in (self.cache, self.logs):
            raise ValueError("Outside maintenance scope")
        check_path(path)
        return path

    def read(self, path):
        self.guard(path)
        with path.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        if not raw or len(raw) > LIMIT:
            raise ValueError("Unrecognized data")
        if path.parent == self.logs:
            rows = [validate_event(json.loads(line)) for line in raw.splitlines()]
            if b"".join(map(encode, rows)) != raw:
                raise ValueError("Unrecognized log")
            return raw, rows
        row = json.loads(raw)
        if (not isinstance(row, list) or len(row) != 5 or row[0] != "BAML-CHECK1"
                or not all(map(number, row[1:])) or encode(row) != raw):
            raise ValueError("Unrecognized cache")
        return raw, tuple(row[1:])

    def _write(self, path, raw):
        if len(raw) > LIMIT:
            raise ValueError("Too large")
        self.guard(path).parent.mkdir(exist_ok=True)
        temp = self.guard(path.with_name(f".baml-{uuid4().hex}.tmp"))
        with temp.open("xb") as out:
            try:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
                out.close()
                self.boundary()
                os.replace(self.guard(temp), self.guard(path))
            finally:
                out.close()
                self.guard(temp).unlink(missing_ok=True)

    def _append(self, event, level, count, reason=""):
        row = ["BAML1", int(time()), event, level, count]
        if reason:
            row.append(reason)
        entry = encode(validate_event(row))
        current = self.logs / LOGS[0]
        try:
            raw = self.read(current)[0]
        except FileNotFoundError:
            raw = b""
        if len(raw) + len(entry) > LIMIT:
            for i in (2, 1):
                dest = self.guard(self.logs / LOGS[i])
                if dest.exists():
                    self.read(dest)
                try:
                    old = self.read(self.logs / LOGS[i - 1])[0]
                except FileNotFoundError:
                    continue
                self._write(dest, old)
            raw = b""
        self._write(current, raw + entry)

    def record(self, event, level="info", count=0, summary=None, reason=""):
        # Logging is best effort. A blocked log must not fail an import or a launch.
        try:
            self.boundary()
            with self.vault.lock():
                self._append(event, level, count, reason)
                if summary is not None:
                    passed, warnings, blocked = summary
                    if not all(map(number, (passed, warnings, blocked))):
                        raise ValueError("Invalid summary")
                    target = self.guard(self.cache / SUMMARY)
                    if target.exists():
                        self.read(target)
                    self._write(target, encode(["BAML-CHECK1", int(time()), passed, warnings, blocked]))
            return True
        except INVALID:
            return False

    def run(self, action="view"):
        if action not in ("view", "folder", "cache", "archive"):
            raise ValueError("Unknown operation")
        self.boundary()
        if action in ("cache", "archive"):
            with self.vault.lock(1), self.vault.lock():
                result = self._scan(action)
                if result.removed and action == "cache":
                    try:
                        self._append("cleanup", "info", result.removed)
                    except INVALID:
                        pass
                return result
        with self.vault.lock(readonly=action == "view"):
            return self._scan(action)

    def _scan(self, action):
        events, summary = [], ()
        log_bytes = cache_bytes = skipped = archived = removed = 0
        for folder in (self.logs, self.cache):
            check_path(folder)
            if folder == self.logs and action == "folder":
                folder.mkdir(exist_ok=True)
            if not folder.exists():
                continue
            for path in folder.iterdir():
                is_log = folder == self.logs
                temporary = bool(re.fullmatch(r"\.baml-[0-9a-f]{32}\.tmp", path.name))
                if not temporary and path.name not in (LOGS if is_log else (SUMMARY,)):
                    skipped += 1
                    continue
                try:
                    raw, data = self.read(path)
                    if temporary and time() - path.stat().st_mtime < 86400:
                        skipped += 1
                        continue
                except INVALID:
                    skipped += 1
                    continue
                old_log = is_log and path.name != LOGS[0]
                if (action == "archive" and old_log) or (action == "cache" and not is_log):
                    try:
                        self.boundary()
                        if self.read(path)[0] != raw:
                            raise ValueError("Changed")
                        self.guard(path).unlink()
                        removed += 1
                        continue
                    except INVALID:
                        skipped += 1
                if is_log:
                    log_bytes += len(raw)
                    archived += int(old_log)
                    if not temporary:
                        events.extend((LOGS.index(path.name), i, row) for i, row in enumerate(data))
                else:
                    cache_bytes += len(raw)
                    if not temporary:
                        summary = data
        events.sort(key=lambda t: (t[0], -t[1]))
        return Overview([row for _, _, row in events[:200]], log_bytes, cache_bytes, skipped,
                        archived, summary, removed, self.logs if action == "folder" else None)
