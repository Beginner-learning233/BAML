"""Opt-in offline adapters. Never resolve or start the configured game client."""
from hashlib import sha256
import json
from pathlib import Path
import re

from .config.dependencies import unique_keys

HOST = "BAML.Offline"
VERSION = "1.0.0"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def build(presets, adapter, folder, version=VERSION):
    require(version == VERSION and adapter.host == HOST, "host/version mismatch")
    vault = presets.repo.vault
    with vault.transaction():
        snap = presets.run_locked()
        require(not (snap.damaged or snap.warnings or snap.analysis.collisions
                     or snap.analysis.problems or snap.rule_errors), "检查仓库、冲突和依赖")
        mods, seen, targets = [], set(), set()
        for mod in snap.records:
            if mod.id not in snap.enabled:
                continue
            deps = snap.requires.get(mod.id, [])
            require(set(deps) <= seen, "请将依赖包排在前面")
            def read(name, limit):
                path = vault.guard(vault.package(mod.id) / "content" / name)
                with path.open("rb") as stream:
                    data = stream.read(limit + 1)
                require(len(data) <= limit and sha256(data).hexdigest() == mod.hashes[name],
                        "size/hash mismatch")
                return data
            entries = []
            for source, key, payload in adapter.convert(mod.hashes, read):
                require(key not in targets, "duplicate target")
                targets.add(key)
                require(re.fullmatch(r"[A-Za-z0-9_]+[.](png|atlas|skel)", key), "bad key")
                with (folder / key).open("xb") as out:
                    out.write(payload)
                entries.append(dict(source=source, target=key, sha256=sha256(payload).hexdigest()))
            require(entries, "empty package")
            mods.append(dict(id=mod.id, version=mod.version, requires=deps,
                             order=len(mods), mappings=entries))
            seen.add(mod.id)
        plan = dict(schema=1, host=HOST, version=version, preset=snap.active,
                    adapter=adapter.name, mods=mods)
        # Publish only after all files pass preflight.
        with (folder / "session.json").open("x", encoding="utf8") as out:
            json.dump(plan, out, indent=2)
        return plan


class OfflineAdapter:
    host = HOST
    name = "texture-preview"

    def __init__(self, pins):
        self.pins = pins

    def convert(self, hashes, read):
        from PIL import Image
        from io import BytesIO
        if set(hashes) == {"color.json"}:
            obj = json.loads(read("color.json", 256), object_pairs_hook=unique_keys)
            require(isinstance(obj, dict) and obj.get("version") == VERSION and
                    obj.get("host") == HOST and re.fullmatch("#[0-9a-fA-F]{6}", str(obj.get("color"))),
                    "invalid demo or version")
            buf = BytesIO()
            Image.new("RGB", (128, 128), obj["color"]).save(buf, "PNG")
            yield "color.json", "demo.png", buf.getvalue()
            return
        require(hashes == {k: v["sha256"] for k, v in self.pins.items()},
                "仅支持已核对的未花原始四包或 color.json")
        import UnityPy
        for name, pin in self.pins.items():
            env = UnityPy.load(read(name, 48 << 20))
            pending = set(pin["objects"])
            for obj in env.objects:
                if obj.type.name not in ("Texture2D", "TextAsset"):
                    continue
                asset = obj.read()
                key = asset.m_Name
                require(key in pending, "unexpected object")
                pending.remove(key)
                if obj.type.name == "Texture2D":
                    buf = BytesIO()
                    asset.image.save(buf, "PNG", compress_level=1)
                    yield name, key + ".png", buf.getvalue()
                else:
                    yield name, key, asset.m_Script.encode("utf8", "surrogateescape")
            require(not pending, "missing object")
