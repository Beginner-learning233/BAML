import json
import os
import subprocess
import time
from uuid import uuid4

import pytest

from baml.config.manager import Manager, Settings
from baml.config.presets import Presets, DEFAULT
from baml.mods.manager import Repository


@pytest.fixture
def library(tmp_path):
    repo = Repository(Manager(tmp_path / "Data"))
    keys = []
    for name in ("甲", "乙", "丙"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "data").write_bytes(b"base")
        keys.append(repo.add(folder).id)
    return Presets(repo), keys


def order(state):
    return [m.id for m in state.records]


def test_default_save_restart(library):
    service, keys = library
    a, b, c = keys
    before = {k: (service.repo.vault.package(k) / "manifest.json").read_bytes() for k in keys}
    first = service.run()
    assert not first.enabled and not service.file.target.exists()
    assert order(first) == keys
    state = service.run("toggle", b, first.revision)
    assert state.enabled == {b}
    service.run("move", (b, a), state.revision)
    restored = Presets(Repository(Manager(service.repo.vault.root))).run()
    assert order(restored) == [b, a, c] and restored.enabled == {b}
    assert not service.run("toggle", b).enabled
    for key in keys:
        assert (service.repo.vault.package(key) / "manifest.json").read_bytes() == before[key]


def test_independent_presets(library):
    p, keys = library
    a, b, c = keys
    p.run("toggle", a)
    p.run("move", (a, b))
    copied = p.run("copy", "备份")
    assert copied.enabled == {a} and order(copied) == [b, a, c]
    assert p.run("rename", "组合 B").names[copied.active] == "组合 B"
    p.run("toggle", c)
    p.run("move", (a, c))
    empty = p.run("create", "空白")
    assert not empty.enabled and order(empty) == keys
    p.run("delete")
    restored = p.run("switch", DEFAULT)
    assert restored.enabled == {a} and order(restored) == [b, a, c]
    restored = p.run("switch", copied.active)
    assert restored.enabled == {a, c} and order(restored) == [b, c, a]
    assert not p.run("clear").enabled
    assert p.run("delete").active == DEFAULT
    with pytest.raises(ValueError):
        p.run("delete")
    with pytest.raises(ValueError):
        p.run("copy", "default")


def test_missing_uuid_prune(library):
    p, (key, _, _) = library
    p.run("toggle", key)
    p.repo.delete(key)
    state = p.run()
    assert key not in order(state) and not state.enabled
    assert key in state.warnings[0] and "甲" in state.warnings[0]
    assert not p.run("prune").warnings


@pytest.mark.parametrize("fault", ["manifest", "content", "hash", "missing", "extra"])
def test_broken_package(library, fault):
    p, (a, b, _) = library
    p.run("toggle", a)
    p.run("toggle", b)
    package = p.repo.vault.package(a)
    content = package / "content"
    if fault == "manifest":
        (package / "manifest.json").write_text("{")
    elif fault == "content":
        content.rename(package / "gone")
    elif fault == "missing":
        (content / "data").unlink()
    elif fault == "extra":
        (content / "extra").touch()
    else:
        (content / "data").write_bytes(b"evil")
    state = p.run()
    assert state.enabled == {b} and state.warnings
    if fault != "manifest":
        assert not state.reports[a].ok
        assert order(p.run("move", (a, b))) == order(state)


@pytest.mark.parametrize("raw", [b"{", b"\xff", b"[]", b"null", b'{"schema":1,"schema":2}'])
def test_backup_repair(library, raw):
    p, (key, _, _) = library
    p.run("toggle", key)
    p.file.target.write_bytes(raw)
    broken = p.run()
    assert broken.damaged and not broken.enabled
    with pytest.raises(ValueError):
        p.run("clear")
    assert p.file.target.read_bytes() == raw
    state = p.run("repair", revision=broken.revision)
    assert not state.damaged and not state.enabled
    assert next(p.file.target.parent.glob("presets.bad-*.json")).read_bytes() == raw
    assert p.repo.verify(key).ok and p.run().active == DEFAULT


def test_untrusted_uuid(library):
    p, (key, _, _) = library
    p.run("toggle", key)
    data = json.loads(p.file.target.read_bytes())
    data["presets"][DEFAULT]["items"][0]["id"] = "../Game/client.exe"
    p.file.target.write_text(json.dumps(data))
    assert p.run().damaged
    p.run("repair")
    with pytest.raises(ValueError):
        p.run("toggle", "../../outside")
    with pytest.raises(ValueError):
        p.run("switch", uuid4().hex)


def test_stale_and_locked(library):
    p, (a, b, _) = library
    old = p.run()
    new = p.run("toggle", a)
    with pytest.raises(ValueError, match="refresh"):
        p.run("toggle", b, old.revision)
    with p.repo.vault.transaction(), pytest.raises(ValueError, match="busy"):
        p.run("clear")
    assert p.run().revision == new.revision


def test_interrupted_write(library, monkeypatch):
    p, (key, _, _) = library
    p.run("toggle", key)
    original = p.file.target.read_bytes()

    def fail(*args):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError):
        p.run("clear")
    assert p.file.target.read_bytes() == original
    assert not list(p.file.target.parent.glob("*.tmp"))


def test_config_junction(library, tmp_path):
    p, (key, _, _) = library
    game = tmp_path / "Game"
    game.mkdir()
    exe = game / "client.exe"
    exe.write_bytes(b"game")
    manager = p.repo.vault.manager
    manager.save(Settings(client=str(exe)))
    config = p.file.target.parent
    config.rename(config.with_name("saved"))
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(config), str(game)], check=True)
    try:
        with pytest.raises(ValueError):
            p.run("toggle", key)
        assert list(game.iterdir()) == [exe] and exe.read_bytes() == b"game"
    finally:
        config.rmdir()


def test_config_hardlink(library, tmp_path):
    p, (key, _, _) = library
    game = tmp_path / "Game"
    game.mkdir()
    exe = game / "client.exe"
    exe.touch()
    p.repo.vault.manager.save(Settings(client=str(exe)))
    target = game / "original"
    target.write_bytes(b"unchanged")
    p.file.target.hardlink_to(target)
    with pytest.raises(ValueError):
        p.run("toggle", key)
    assert target.read_bytes() == b"unchanged"


def test_ui_presets(library, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
    from baml.ui.main_window import Window
    p, (a, b, c) = library
    app = QApplication.instance() or QApplication([])
    w = Window(p.repo.vault.manager)
    page = w.library
    bar = page.controls
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))

    def wait():
        end = time.monotonic() + 10
        while page.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        assert not page.busy and not errors, errors
        assert w.switch.isEnabled() and bar.manage.isEnabled()

    w.show()
    w.switch.click()
    wait()
    page.table.item(0, 0).setCheckState(Qt.Checked)
    assert page.busy and not bar.combo.isEnabled() and not w.close()
    assert page.search.isEnabled() and not page.buttons["delete"].isEnabled()
    wait()
    assert page.enabled == {a}
    page.buttons["down"].click()
    wait()
    assert order(bar.state) == [b, a, c]
    bar.only.click()
    assert page.table.isRowHidden(0) and not page.table.isRowHidden(1)
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: ("自定义", True))
    bar.actions["create"].trigger()
    wait()
    assert not page.enabled and bar.combo.currentText() == "自定义"
    bar.combo.activated.emit(0)
    wait()
    assert page.enabled == {a}
    w.switch.click()
    w.language.setCurrentIndex(1)
    w.switch.click()
    wait()
    assert bar.only.text() == "Enabled only"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Discard)
    w.close()


def test_new_package_and_overwrite(library, tmp_path):
    p, (a, b, c) = library
    p.run("toggle", a)
    p.run("move", (a, b))
    added = p.repo.add(tmp_path / "甲", name="新包")
    p.repo.add(tmp_path / "甲", overwrite=a)
    snapshot = p.run()
    assert order(snapshot) == [b, a, c, added.id]
    assert snapshot.enabled == {a}


def test_repair_content_restores_intent(library):
    p, (a, b, c) = library
    p.run("toggle", a)
    file = p.repo.folder(a) / "data"
    file.write_bytes(b"other")
    invalid = p.run("verify")
    assert not invalid.enabled and invalid.warnings
    file.write_bytes(b"base")
    assert p.run("verify", a).enabled == {a}
