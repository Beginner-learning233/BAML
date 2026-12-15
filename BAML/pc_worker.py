"""Isolate UnityPy native decoders from the desktop process."""
from pathlib import Path
import json
import sys


def main():
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    if not getattr(sys, "frozen", False):
        project = Path(__file__).resolve().parent
        sys.path[:0] = [str(project / "src"), str(project.parent), str(project.parent / "vendor")]
    import check_mika as engine
    from baml.storage.path_guard import check_path
    folder, assets, stage = map(Path, json.load(sys.stdin.buffer))
    for p in (folder, assets, stage):
        check_path(p)
    if (not stage.name.startswith(".partial-") or stage.parent.parent.name != "PCExports"
            or any(stage.iterdir())):
        raise ValueError("Invalid staging directory")
    engine.root = assets
    lookup = engine.catalog()
    _, pairs = engine.plan(folder, lookup)
    for src, target in pairs:
        check_path(src)
        check_path(target)
    engine.catalog = lambda: lookup
    engine.run(folder, stage)
    engine.verify(stage)


if __name__ == "__main__":
    main()
