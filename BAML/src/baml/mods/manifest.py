from dataclasses import asdict, dataclass
from datetime import datetime
import json
import re
import os

from ..storage.vault import validate_id


def valid_relative(path):
    return all(part and part not in (".", "..") and not part.endswith((" ", "."))
               and not os.path.isreserved(part) and "\\" not in part and ":" not in part
               for part in path.split("/"))


def title(name):
    name = name.strip()
    if not name or len(name) > 255 or not name.isprintable():
        raise ValueError("名称无效 / Invalid name")
    return name


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    notes: str
    imported: str
    source: str
    kind: str
    count: int
    size: int
    hashes: dict[str, str]

    def encode(self):
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"

    @classmethod
    def read(cls, path, key):
        try:
            value = cls(**json.loads(path.read_text("utf-8")))
            if (validate_id(value.id) != key or title(value.name) != value.name
                    or not all(isinstance(s, str) for s in (value.version, value.notes, value.source))
                    or value.kind not in ("zip", "folder")
                    or type(value.size) is not int or value.size < 0
                    or type(value.count) is not int or not value.count
                    or not isinstance(value.hashes, dict) or value.count != len(value.hashes)
                    or not all(valid_relative(name) for name in value.hashes)
                    or len({name.casefold() for name in value.hashes}) != value.count
                    or not all(re.fullmatch("[0-9a-f]{64}", h) for h in value.hashes.values())):
                raise ValueError()
            for text in (value.version, value.notes, value.source, *value.hashes):
                text.encode("utf-8")
            datetime.fromisoformat(value.imported).astimezone()
            return value
        except (TypeError, AttributeError, ValueError, OverflowError, RecursionError) as error:
            raise ValueError(f"清单损坏 / Invalid manifest: {path}") from error
