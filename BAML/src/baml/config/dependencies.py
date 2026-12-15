"""Optional per-package declarations shared across presets."""
from dataclasses import dataclass
import json

from ..storage.preset_file import PresetFile
from ..storage.vault import validate_id


class DependencyFile(PresetFile):
    filename = "dependencies.json"


@dataclass
class Declarations:
    rules: dict
    errors: list


def check_targets(values):
    if (not isinstance(values, list) or not all(isinstance(k, str) for k in values)
            or len(set(values)) != len(values)):
        raise ValueError("依赖列表无效 / Invalid dependencies")
    return [validate_id(item) for item in values]


def read_rules(raw):
    if raw is None:
        return Declarations({}, [])
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
        if (not isinstance(data, dict) or set(data) != {"schema", "requires"}
                or type(data["schema"]) is not int or data["schema"] != 1
                or not isinstance(data["requires"], dict)):
            raise ValueError()
    except (ValueError, RecursionError):
        return Declarations({}, ["dependencies.json"])
    rules, errors = {}, []
    for key, values in data["requires"].items():
        try:
            validate_id(key)
            rules[key] = check_targets(values)
        except (TypeError, ValueError):
            errors.append(ascii(key)[:80])
    return Declarations(rules, errors)


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def save_rules(file, raw, declarations, change, records):
    if change is not None:
        if declarations.errors:
            raise ValueError("请先修复依赖文件 / Repair dependencies first")
        owner, values = change
        targets = check_targets(values)
        if validate_id(owner) not in records:
            raise ValueError("包已失效，请刷新 / Missing package, refresh")
        previous = declarations.rules.get(owner, [])
        if any(k not in records and k not in previous for k in targets):
            raise ValueError("目标已变更，请刷新 / Target changed, refresh")
        if targets:
            declarations.rules[owner] = targets
        else:
            declarations.rules.pop(owner, None)
    elif not declarations.errors:
        raise ValueError("无需修复 / No repair needed")
    text = json.dumps({"schema": 1, "requires": declarations.rules}, indent=2) + "\n"
    file.commit(text, raw, recovery=bool(declarations.errors))
    declarations.errors.clear()
