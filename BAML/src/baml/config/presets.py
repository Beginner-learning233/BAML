"""Ordered preset snapshots. No path is ever derived from preset JSON."""
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from uuid import uuid4

from ..mods.manifest import title
from ..mods.analysis import Analysis, analyze
from .dependencies import DependencyFile, read_rules, save_rules, unique_keys
from ..mods.manager import Report
from ..storage.preset_file import PresetFile
from ..storage.vault import validate_id

DEFAULT = "0" * 32


def initial():
    return {"schema": 1, "active": DEFAULT,
            "presets": {DEFAULT: {"name": "Default", "items": []}}}


def revision_of(raw, rules, records):
    digest = sha256()
    for blob in (raw, rules):
        digest.update(b"-" if blob is None else sha256(blob).digest())
    for record in sorted(records, key=lambda m: m.id):
        digest.update(sha256(record.encode().encode()).digest())
    return digest.hexdigest()


def decode(raw):
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    if (set(data) != {"schema", "active", "presets"} or type(data["schema"]) is not int
            or data["schema"] != 1 or validate_id(data["active"]) not in data["presets"]):
        raise ValueError("Invalid preset data")
    names = set()
    for key, preset in data["presets"].items():
        validate_id(key)
        name = title(preset["name"]).casefold()
        if (set(preset) != {"name", "items"} or name in names
                or not isinstance(preset["items"], list)):
            raise ValueError("Invalid preset")
        names.add(name)
        seen = set()
        for item in preset["items"]:
            if (set(item) != {"id", "name", "enabled"} or validate_id(item["id"]) in seen
                    or type(item["enabled"]) is not bool):
                raise ValueError("Invalid entry")
            title(item["name"])
            seen.add(item["id"])
    return data


@dataclass
class Snapshot:
    revision: str
    active: str
    names: dict
    records: list
    enabled: set
    reports: dict
    warnings: list
    damaged: bool
    analysis: Analysis
    requires: dict
    rule_errors: list


class Presets:
    def __init__(self, repo):
        self.repo = repo
        self.file = PresetFile(repo.vault)
        self.dependencies = DependencyFile(repo.vault)

    @staticmethod
    def manage(data, action, value):
        presets = data["presets"]
        current = data["active"]
        if action in ("create", "rename", "copy"):
            name = title(value)
            if any(p["name"].casefold() == name.casefold() for k, p in presets.items()
                   if action != "rename" or k != current):
                raise ValueError("预设名称重复 / Duplicate preset name")
            if action == "rename":
                presets[current]["name"] = name
            else:
                key = uuid4().hex
                entries = deepcopy(presets[current]["items"]) if action == "copy" else []
                presets[key] = {"name": name, "items": entries}
                data["active"] = key
        elif action == "switch":
            if validate_id(value) not in presets:
                raise ValueError("预设不存在 / Unknown preset")
            data["active"] = value
        elif action == "delete":
            if len(presets) == 1:
                raise ValueError("至少保留一个预设 / Keep one preset")
            del presets[current]
            data["active"] = next(iter(presets))
        elif action not in ("load", "verify", "toggle", "move", "clear", "repair", "prune", "dependencies", "repairRules"):
            raise ValueError("Unknown action")

    def run(self, action="load", value=None, revision=None, progress=lambda size: None):
        with self.repo.vault.transaction():
            return self.run_locked(action, value, revision, progress)

    def run_locked(self, action="load", value=None, revision=None, progress=lambda size: None):
        """Caller holds the repository lock through the complete snapshot operation."""
        raw = self.file.read_bytes()
        records, warnings = self.repo.scan()
        try:
            rules_raw = self.dependencies.read_bytes()
            rules = read_rules(rules_raw)
        except (OSError, ValueError) as exc:
            rules_raw = None
            rules = read_rules(None)
            rules.errors.append(str(exc))
            if action in ("dependencies", "repairRules"):
                raise
        token = revision_of(raw, rules_raw, records)
        if revision is not None and revision != token:
            raise ValueError("仓库或配置已变更，请刷新 / Library or settings changed, refresh")
        damaged = False
        try:
            data = initial() if raw is None else decode(raw)
        except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
            damaged = True
            data = initial()
        if damaged and action not in ("load", "verify", "repair"):
            raise ValueError("请先重建预设 / Rebuild presets first")
        if action == "repair" and not damaged:
            raise ValueError("预设正常 / No recovery needed")
        self.manage(data, action, value)
        by_id = {m.id: m for m in records}
        current = data["presets"][data["active"]]
        entries = current["items"]
        if action == "prune":
            entries[:] = [e for e in entries if e["id"] in by_id]
        index = {e["id"]: e for e in entries}
        for mod in sorted(records, key=lambda m: (m.imported, m.id)):
            if mod.id not in index:
                index[mod.id] = {"id": mod.id, "enabled": False, "name": mod.name}
                entries.append(index[mod.id])
            index[mod.id]["name"] = mod.name
        checks = set()
        if action == "clear":
            for entry in entries:
                entry["enabled"] = False
        if action in ("toggle", "move"):
            key = validate_id(value if action == "toggle" else value[0])
            if key not in by_id:
                raise ValueError("包已失效，请刷新 / Missing package, refresh")
            if action == "toggle":
                index[key]["enabled"] = not index[key]["enabled"]
            else:
                neighbor = validate_id(value[1])
                if neighbor not in by_id:
                    raise ValueError("排序目标失效 / Missing target")
                checks.update((key, neighbor))
        if action == "verify":
            checks.update(by_id if value is None else [validate_id(value)])
        checks.update(k for k in by_id if index[k]["enabled"])
        reports = self.repo.verify_many(sorted(checks), progress)
        for mod in records:
            if mod.id not in reports:
                try:
                    folder = self.repo.vault.guard(self.repo.vault.package(mod.id) / "content")
                    if not folder.is_dir():
                        raise FileNotFoundError(str(folder))
                except (ValueError, OSError) as exc:
                    reports[mod.id] = Report(error=str(exc))
        invalid = {k for k, r in reports.items() if not r.ok}
        if action == "toggle" and key in invalid:
            index[key]["enabled"] = False
        if action == "move" and not invalid.intersection((key, neighbor)):
            a, b = entries.index(index[key]), entries.index(index[neighbor])
            entries[a], entries[b] = entries[b], entries[a]
        enabled, ordered = set(), []
        for e in entries:
            k = e["id"]
            if k not in by_id:
                warnings.append(f"缺失 / Missing: {e['name']} ({k})")
                continue
            ordered.append(by_id[k])
            if k in invalid:
                warnings.append(f"已跳过 / Skipped: {e['name']} ({k})")
            elif e["enabled"]:
                enabled.add(k)
        if action in ("dependencies", "repairRules"):
            if action == "dependencies" and value is None:
                raise ValueError("Missing declaration")
            save_rules(self.dependencies, rules_raw, rules,
                       value if action == "dependencies" else None, by_id)
            rules_raw = self.dependencies.read_bytes()
            token = revision_of(raw, rules_raw, records)
        elif action not in ("load", "verify"):
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            self.file.commit(text, raw, recovery=damaged)
            token = revision_of(self.file.read_bytes(), rules_raw, records)
            damaged = False
        if rules.errors:
            warnings.append("依赖声明已跳过 / Skipped declarations: " + ", ".join(rules.errors))
        findings = analyze(ordered, enabled, rules.rules, invalid)
        return Snapshot(token, data["active"], {k: p["name"] for k, p in data["presets"].items()},
                        ordered, enabled, reports, warnings, damaged, findings, rules.rules, rules.errors)
