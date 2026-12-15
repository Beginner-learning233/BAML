import os
import subprocess
from pathlib import Path
from dataclasses import replace
import pytest
from baml.config.manager import Manager, Settings
from baml.storage.path_guard import check_path


def test_example():
    import json
    sample = Path(__file__).resolve().parents[1] / "examples/config.example.json"
    assert Settings(**json.loads(sample.read_text())) == Settings()


def test_roundtrip(tmp_path):
    root = tmp_path / "Data"
    m = Manager(root)
    assert not root.exists()
    v = Settings(language="en_US", arguments="中文 and spaces")
    m.save(v)
    assert Manager(root).current == v


@pytest.mark.parametrize("layout", ["inside", "parent", "same"])
def test_overlap(tmp_path, layout):
    root = tmp_path / "Data"
    game = {"inside": root / "Game", "parent": tmp_path, "same": root}[layout]
    game.mkdir(parents=True, exist_ok=True)
    exe = game / "mock.exe"
    exe.write_bytes(b"unchanged")
    with pytest.raises(ValueError):
        Manager(root).save(Settings(client=str(exe)))
    assert exe.read_bytes() == b"unchanged"
    assert not (root / "Config").exists()


@pytest.mark.parametrize("path", ["../x", "C:/safe/../test", "C:/file:stream", "//server/share/game", "C:/aux.txt"])
def test_paths(path):
    with pytest.raises(ValueError):
        check_path(Path(path))


def test_corrupt(tmp_path):
    file = tmp_path / "Config/settings.json"
    file.parent.mkdir()
    file.write_text("{")
    with pytest.raises(ValueError):
        Manager(tmp_path)
    assert file.read_text() == "{"


def test_interrupted(tmp_path, monkeypatch):
    m = Manager(tmp_path)
    m.save(Settings())
    def fail(*args):
        raise PermissionError()
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        m.save(Settings(arguments="different"))
    assert Manager(tmp_path).current == Settings()
    assert not list(m.file.target.parent.glob("*.tmp"))


def test_stale(tmp_path):
    m = Manager(tmp_path)
    Manager(tmp_path).save(Settings(arguments="first"))
    with pytest.raises(ValueError):
        m.save(Settings())
    assert Manager(tmp_path).current.arguments == "first"


def test_hardlink(tmp_path):
    m = Manager(tmp_path)
    m.save(Settings())
    (tmp_path / "linked").hardlink_to(m.file.target)
    with pytest.raises(ValueError):
        m.save(Settings(arguments="unsafe"))


def test_junction(tmp_path):
    game = tmp_path / "Game"
    game.mkdir()
    link = tmp_path / "Config"
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(game)], check=True)
    try:
        with pytest.raises(ValueError):
            Manager(tmp_path).save(Settings())
        assert not list(game.iterdir())
    finally:
        link.rmdir()


def test_ui(tmp_path):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from baml.ui.main_window import Window
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "Data"
    exe = tmp_path / "模拟 游戏/game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"mock")
    w = Window(Manager(root))
    w.show()
    app.processEvents()
    w.client.setText(str(exe))
    w.language.setCurrentIndex(1)
    w.arguments.setText("--sample")
    w.resize(750, 575)
    w.labels["save"].click()
    assert w.notice.text() == "Settings saved"
    w.arguments.setText("discard")
    w.labels["reset"].click()
    assert w.arguments.text() == "--sample"
    w.close()
    reopened = Window(Manager(root))
    reopened.show()
    app.processEvents()
    assert reopened.client.text() == str(exe)
    assert reopened.status.text() == "Path verified"
    assert reopened.width() == 750
    reopened.close()
    assert list(exe.parent.iterdir()) == [exe]
    assert exe.read_bytes() == b"mock"