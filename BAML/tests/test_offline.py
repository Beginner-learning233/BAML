import json
from pathlib import Path
import pytest
from baml.config.manager import Manager
from baml.config.presets import Presets
from baml.mods.manager import Repository
from baml.offline import OfflineAdapter, build


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "vendor"))
    service = Presets(Repository(Manager(tmp_path / "Data")))
    out = tmp_path / "session"
    out.mkdir()
    src = tmp_path / "demo"
    src.mkdir()
    (src / "color.json").write_text('{"host":"BAML.Offline","version":"1.0.0","color":"#f49dbb"}')
    key = service.repo.add(src).id
    service.run("toggle", key)
    return service, out, key


def test_switch(setup):
    p, out, key = setup
    initial = p.run().active
    p.run("create", "empty")
    assert not build(p, OfflineAdapter({}), out)["mods"]
    p.run("switch", initial)
    nextdir = out / "next"
    nextdir.mkdir()
    plan = build(p, OfflineAdapter({}), nextdir)
    assert plan["mods"][0]["id"] == key
    assert (nextdir / "demo.png").read_bytes().startswith(b"\x89PNG")
    assert json.loads((nextdir / "session.json").read_bytes()) == plan


@pytest.mark.parametrize("error", ["version", "corruption", "unsupported", "conflict"])
def test_no_publish(setup, error):
    p, out, key = setup
    if error == "corruption":
        (p.repo.folder(key) / "color.json").write_bytes(b"bad")
    if error in ("conflict", "unsupported"):
        src = out.parent / "extra"
        src.mkdir()
        (src / ("color.json" if error == "conflict" else "bad")).write_bytes(b"bad")
        p.run("toggle", p.repo.add(src).id)
    with pytest.raises(ValueError):
        build(p, OfflineAdapter({}), out, "0" if error == "version" else "1.0.0")
    assert not (out / "session.json").exists()


def test_order(setup):
    p, out, key = setup
    src = out.parent / "other"
    src.mkdir()
    (src / "other").write_bytes(b"ok")
    other = p.repo.add(src).id
    p.run("toggle", other)
    p.run("move", (other, key))

    class TestAdapter(OfflineAdapter):
        def convert(self, hashes, read):
            name = next(iter(hashes))
            yield name, name.split(".")[0] + ".atlas", read(name, 1024)

    assert [m["id"] for m in build(p, TestAdapter({}), out)["mods"]] == [other, key]
