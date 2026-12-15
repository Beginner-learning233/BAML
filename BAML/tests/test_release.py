import json
import sys
from pathlib import Path

import pytest

from baml.config.manager import Manager, Settings
from baml.config.presets import Presets
from baml.mods.manager import Repository
from baml.runtime import Layout, locate
from baml.launcher import command


def test_source_layout():
    root = Path(__file__).absolute().parents[1]
    assert locate() == Layout(root, root)
    assert locate().data == root.parent / "BAML-Data"


def test_frozen_layout(tmp_path, monkeypatch):
    program = tmp_path / "中文 路径"
    program.mkdir()
    assets = tmp_path / "assets"
    assets.mkdir()
    monkeypatch.chdir(assets)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(assets), raising=False)
    monkeypatch.setattr(sys, "executable", str(program / "BAML.exe"))
    layout = locate()
    layout.validate()
    assert layout.assets == assets and layout.data == tmp_path / "BAML-Data"
    assert not layout.data.exists()
    layout.data.write_bytes(b"protected")
    with pytest.raises(ValueError):
        layout.validate()
    assert layout.data.read_bytes() == b"protected"


def test_program_cannot_be_data(tmp_path):
    folder = tmp_path / "BAML-Data"
    folder.mkdir()
    with pytest.raises(ValueError):
        Layout(folder, folder).validate()


def test_release_assets():
    root = locate().assets
    Settings(**json.loads((root / "examples/config.example.json").read_text("utf8"))).validate()
    locales = root / "resources/locales"
    zh, en = [json.loads((locales / name).read_text("utf8"))
              for name in ("zh_CN.json", "en_US.json")]
    assert zh.keys() == en.keys() and all(zh.values()) and all(en.values())
    assert (root / "resources/baml.ico").read_bytes()[:4] == bytes([0, 0, 1, 0])


def test_repository_restart(tmp_path):
    data = tmp_path / "BAML-Data"
    source = tmp_path / "素材"
    source.mkdir()
    (source / "item.bin").write_bytes(b"payload")
    repo = Repository(Manager(data))
    a = repo.add(source).id
    b = repo.add(source, name="B").id
    presets = Presets(repo)
    presets.run("dependencies", (b, [a]))
    assert presets.run("toggle", b).analysis.problems
    presets.run("toggle", a)
    reopened = Repository(Manager(data))
    state = Presets(reopened).run()
    assert state.enabled == {a, b}
    assert state.analysis.conflicting == {a, b}
    assert reopened.verify(a).ok and reopened.verify(b).ok
    assert (source / "item.bin").read_bytes() == b"payload"


def test_stale_settings_after_upgrade(tmp_path):
    data = tmp_path / "BAML-Data"
    path = data / "Config/settings.json"
    path.parent.mkdir(parents=True)
    old = b'{"version":1,"language":"zh_CN","client":"","arguments":"","geometry":""}'
    path.write_bytes(old)
    first, second = Manager(data), Manager(data)
    assert first.current.external == "" and path.read_bytes() == old
    first.save(Settings(language="en_US"))
    with pytest.raises(ValueError):
        second.save(Settings())
    assert Manager(data).current.language == "en_US"


def test_frozen_spawn_failure_restores_search_path(tmp_path, monkeypatch):
    changes = []
    class Kernel:
        def GetDllDirectoryW(self, size, buffer):
            buffer.value = str(tmp_path)

        def SetDllDirectoryW(self, path):
            changes.append(path)
            return 1

    def denied(*args, **kwargs):
        assert changes == [None]
        assert not kwargs["shell"]
        assert not {"_PYI_TEST", "QT_PLUGIN_PATH"} & kwargs["env"].keys()
        raise PermissionError()

    monkeypatch.setattr(command.ctypes.windll, "kernel32", Kernel())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setenv("_PYI_TEST", "1")
    monkeypatch.setenv("QT_PLUGIN_PATH", str(tmp_path / "plugins"))
    monkeypatch.setattr(command.subprocess, "Popen", denied)
    with pytest.raises(command.LaunchError):
        command.spawn([str(tmp_path / "mock.exe")])
    assert changes == [None, str(tmp_path)]
