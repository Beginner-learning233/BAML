import json
import os
import subprocess
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from baml.config.manager import Manager, Settings
from baml.config.privacy import sensitive
from baml.launcher.command import LaunchError, spawn
from baml.storage import maintenance as mod
from baml.storage.maintenance import Maintenance, LOGS, SUMMARY


@pytest.fixture
def service(tmp_path):
    return Maintenance(Manager(tmp_path / "Data"))


def test_bounded_rotation(service, monkeypatch):
    monkeypatch.setattr(mod, "LIMIT", 128)
    for count in range(15):
        assert service.record("verify", "warn", count)
    assert {f.name for f in service.logs.iterdir()} == set(LOGS)
    assert all(f.stat().st_size <= 128 for f in service.logs.iterdir())
    view = service.run()
    assert view.events[0][-1] == 14 and view.archived == 2
    assert view.log_bytes <= 3 * 128
    current = (service.logs / LOGS[0]).read_bytes()
    assert service.run("archive").removed == 2
    assert (service.logs / LOGS[0]).read_bytes() == current


@pytest.mark.parametrize("text", ["--password=hidden", "--api-key hidden",
                                  "token=hidden", "--access_token=hidden",
                                  "Bearer hidden", "https://user:hidden@host",
                                  "--secret hidden", "--key=hidden", '"/pwd:hidden"'])
def test_credentials(service, text):
    m = service.vault.manager
    assert sensitive(text)
    m.save(Settings(arguments=text))
    assert "hidden" not in repr(m.current)
    assert json.loads(m.file.target.read_text("utf8"))["arguments"] == ""
    with pytest.raises(LaunchError, match="privateArgs"):
        spawn(["ignored.exe", text])
    assert not service.record(text)
    assert not service.record("normal", text)
    assert not service.record("normal", "error", text)
    assert not service.record("normal", "error", reason=text)
    assert service.record("normal", "error")
    assert all(b"hidden" not in f.read_bytes() for f in service.logs.iterdir())


def test_damaged_and_untrusted(service):
    service.logs.mkdir(parents=True)
    malicious = service.logs / LOGS[1]
    malicious.write_text('["BAML1",1,"hidden","info",2]\n')
    unknown = service.logs / "user.txt"
    unknown.write_text("leave alone")
    service.cache.mkdir()
    bad = service.cache / SUMMARY
    bad.write_bytes(b"{")
    assert service.run("archive").skipped == 3
    assert service.run("cache").removed == 0
    assert bad.read_bytes() == b"{" and malicious.exists() and unknown.exists()
    assert not service.run().events
    with pytest.raises(ValueError):
        service.run("../Config")


def test_cache_and_protected_data(service, tmp_path):
    game, assets = tmp_path / "Game", tmp_path / "Assets"
    game.mkdir()
    assets.mkdir()
    exe = game / "test.exe"
    exe.touch()
    service.vault.manager.save(Settings(client=str(exe), external=str(assets)))
    root = service.vault.root
    keep = [exe, assets / "source", root / "Config" / "presets.json",
            root / "mods" / uuid4().hex / "content" / "file",
            root / "staging" / uuid4().hex / "restore"]
    for path in keep:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"safe")
    assert service.record("diagnose", "warn", 2, (4, 1, 1))
    cache = service.cache / SUMMARY
    raw = cache.read_bytes()
    old = service.cache / (".baml-" + uuid4().hex + ".tmp")
    new = service.cache / (".baml-" + uuid4().hex + ".tmp")
    for path in (old, new):
        path.write_bytes(raw)
    os.utime(old, (1_600_000_000, 1_600_000_000))
    extra = service.cache / "private"
    extra.mkdir()
    assert service.run().cache_bytes == len(raw) * 2
    assert service.run().summary[1:] == (4, 1, 1)
    result = service.run("cache")
    assert result.removed == 2 and result.skipped == 2
    assert result.cache_bytes == 0 and new.exists() and extra.exists()
    assert all(path.read_bytes() == b"safe" for path in keep)
    assert (root / "staging/repository.lock").is_file()


@pytest.mark.parametrize("offset", [0, 1])
def test_busy_and_stale(service, offset):
    assert service.record("diagnose", summary=(3, 1, 0))
    with service.vault.lock(offset), pytest.raises((ValueError, BlockingIOError)):
        service.run("cache")
    Manager(service.vault.root).save(Settings(language="en_US"))
    with pytest.raises(ValueError):
        service.run("cache")
    assert (service.cache / SUMMARY).is_file()


def test_busy_file(service, monkeypatch):
    service.record("diagnose", summary=(3, 1, 0))
    original = Path.unlink

    def locked(path, *args, **kwargs):
        if path.name == SUMMARY:
            raise PermissionError()
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked)
    stats = service.run("cache")
    assert stats.skipped == 1 and stats.removed == 0 and stats.cache_bytes > 0


def test_atomic_failure(service, monkeypatch):
    service.record("library")
    current = service.logs / LOGS[0]
    before = current.read_bytes()

    def fail(*args):
        raise OSError()

    monkeypatch.setattr(os, "replace", fail)
    assert not service.record("import")
    assert current.read_bytes() == before
    assert not list(service.logs.glob("*.tmp"))


def test_cache_hardlink(service, tmp_path):
    service.record("diagnose", summary=(1, 2, 3))
    copy = tmp_path / "outside"
    copy.hardlink_to(service.cache / SUMMARY)
    original = copy.read_bytes()
    assert service.run("cache").skipped == 1
    assert copy.read_bytes() == original and (service.cache / SUMMARY).exists()


@pytest.mark.parametrize("folder", ["Logs", "Cache"])
def test_junction_blocked(service, tmp_path, folder):
    game = tmp_path / "Game"
    game.mkdir()
    exe = game / "client.exe"
    exe.write_bytes(b"original")
    service.vault.manager.save(Settings(client=str(exe)))
    link = service.vault.root / folder
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(game)], check=True)
    try:
        assert not service.record("diagnose", summary=(1, 2, 3))
        with pytest.raises(ValueError):
            service.run("cache")
        assert list(game.iterdir()) == [exe] and exe.read_bytes() == b"original"
    finally:
        link.rmdir()


def test_ui_maintenance(service, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from baml.ui.main_window import Window
    app = QApplication.instance() or QApplication([])
    w = Window(service.vault.manager)
    w.show()
    panel = w.maintenance

    def wait():
        deadline = time.monotonic() + 12
        while (panel.busy or w.library.busy or w.panel.busy) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        assert not panel.busy and not w.library.busy and not w.panel.busy

    assert set(w.translations["en_US"]) == set(w.translations["zh_CN"])
    for lang in w.translations.values():
        assert mod.REASONS <= lang.keys()
        for event in mod.EVENTS:
            assert lang["evt_" + event]
    w.check_button.click()
    wait()
    assert (service.cache / SUMMARY).exists()
    w.maint_button.click()
    assert not w.switch.isEnabled() and not w.close()
    wait()
    assert panel.data.summary and panel.data.events[0][2] == "diagnose"
    w.language.setCurrentIndex(1)
    assert panel.buttons["cache"].text() == "Clear cache"
    assert w.panel.refresh.text() == "Check again"
    panel.filter.setCurrentIndex(1)
    assert panel.table.rowCount() >= 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    panel.buttons["cache"].click()
    assert (service.cache / SUMMARY).exists()
    w.switch.click()
    wait()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    panel.buttons["cache"].click()
    assert w.library.search.isEnabled() and not w.library.buttons["folder"].isEnabled()
    assert not w.launcher.buttons["normal"].isEnabled()
    wait()
    assert panel.data.removed == 1 and not (service.cache / SUMMARY).exists()
    assert w.switch.isEnabled() and w.launcher.buttons["normal"].isEnabled()
    w.switch.click()
    w.reset()
    w.close()
