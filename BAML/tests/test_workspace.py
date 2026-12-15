import json
import os
from pathlib import Path
from dataclasses import replace
import subprocess
import sys
import time

import pytest

from baml.config.manager import Manager, Settings
from baml.config.presets import Presets
from baml.launcher.diagnostics import diagnose, workspace_check, client_checks
from baml.launcher.process import Session
from baml.mods.manager import Repository
from baml.storage.path_guard import check_path


def status(rows):
    return {item.subject: item for item in rows}


def snapshot(root):
    return {str(f.relative_to(root)): (f.read_bytes(), f.stat().st_mtime_ns)
            for f in root.rglob("*") if f.is_file()}


@pytest.fixture
def env(tmp_path):
    folder = tmp_path / "外部目录"
    (folder / "nested").mkdir(parents=True)
    (folder / "nested" / "image.bin").write_bytes(b"abc")
    (folder / "x.zip").write_bytes(b"zip")
    manager = Manager(tmp_path / "Data")
    return manager, folder, Presets(Repository(manager))


def test_readonly_fresh_and_legacy(env):
    m, folder, presets = env
    result = status(diagnose(presets))
    assert result["client"].level == "block" and result["external"].level == "warn"
    assert result["runtime"].detail == "runtimeUnknown"
    assert not m.file.root.exists()
    m.file.target.parent.mkdir(parents=True)
    m.file.target.write_text(json.dumps(dict(version=1, language="en_US", client="",
                                            arguments="", geometry="")), "utf8")
    original = snapshot(m.file.root)
    legacy = Manager(m.file.root)
    assert not legacy.current.external
    assert status(diagnose(Presets(Repository(legacy))))["repo"].level == "pass"
    assert snapshot(m.file.root) == original


def test_scan_readonly_unlink_and_stale(env):
    m, folder, presets = env
    before = snapshot(folder)
    m.save(Settings(external=str(folder), client=sys.executable))
    other = Manager(m.file.root)
    assert other.current.external == str(folder)
    data = snapshot(m.file.root)
    checks = status(diagnose(presets))
    assert checks["client"].level == checks["parentFolder"].level == "pass"
    assert checks["external"].values == (1, 2, 6)
    assert checks["runtime"].level == "warn"
    assert snapshot(folder) == before and snapshot(m.file.root) == data
    assert not (m.file.root / "mods").exists()
    with presets.repo.vault.lock():
        assert status(diagnose(presets))["repo"].level == "block"
    m.save(Settings())
    with pytest.raises(ValueError):
        other.save(Settings())
    assert not Manager(m.file.root).current.external and snapshot(folder) == before


def test_boundary_and_sources(env, tmp_path):
    m, folder, presets = env
    game = tmp_path / "client" / "game"
    (game / "resources").mkdir(parents=True)
    exe = game / "client.exe"
    exe.write_bytes(b"original")
    before = snapshot(game)
    m.save(Settings(client=str(exe), external=str(folder)))
    original = m.file.target.read_bytes()
    for bad in (game, game.parent, game / "resources", tmp_path, m.file.root,
                m.file.root / "Config", folder / "x.zip", folder / "missing"):
        with pytest.raises((ValueError, OSError)):
            m.save(replace(m.current, external=str(bad)))
    for bad in (folder, folder / "nested", folder / "x.zip", folder.parent, game):
        with pytest.raises(ValueError):
            presets.repo.add(bad)
    (folder / "game.exe").touch()
    with pytest.raises(ValueError):
        m.save(replace(m.current, client=str(folder / "game.exe")))
    assert m.file.target.read_bytes() == original
    rows = status(diagnose(presets))
    assert rows["client"].detail == "badBinary" and snapshot(game) == before


@pytest.mark.parametrize("bad", [r"\\host\share\dir", "C:/data/../home", "C:/home/a:b",
                                  "C:/com1", "C:/dir./sub", "folder", "C:/"])
def test_invalid_path(env, bad):
    m, _, _ = env
    with pytest.raises((ValueError, OSError)):
        m.save(Settings(external=bad))
    assert not m.file.root.exists()


def test_alias_and_mapped(env, monkeypatch):
    from baml.storage import path_guard
    m, folder, _ = env
    with monkeypatch.context() as patch:
        patch.setattr(path_guard.windll.kernel32, "GetDriveTypeW", lambda drive: 4)
        with pytest.raises(ValueError):
            check_path(folder)
    with monkeypatch.context() as patch:
        patch.setattr(os.path, "realpath", lambda path, **kw: str(folder.parent))
        with pytest.raises(ValueError, match="alias"):
            check_path(folder)


def test_hardlink_tree(env, tmp_path):
    m, folder, _ = env
    game = tmp_path / "game"
    game.mkdir()
    exe = game / "game.exe"
    exe.touch()
    data = game / "original"
    data.write_bytes(b"untouched")
    m.save(Settings(client=str(exe)))
    (folder / "nested" / "link").hardlink_to(data)
    with pytest.raises(ValueError, match="Hard link"):
        m.save(replace(m.current, external=str(folder)))
    assert not Manager(m.file.root).current.external and data.read_bytes() == b"untouched"


def test_junction_cycle(env):
    m, folder, _ = env
    link = folder / "nested" / "again"
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(folder)], check=True)
    try:
        with pytest.raises(ValueError, match="Link rejected"):
            m.save(Settings(external=str(folder)))
        assert not m.file.root.exists()
    finally:
        link.rmdir()


def test_missing_empty_args_and_permissions(env, monkeypatch):
    m, folder, p = env
    empty = folder / "empty"
    empty.mkdir()
    m.save(Settings(external=str(empty), client=sys.executable, arguments='--secret="secret'))
    assert workspace_check(m).detail == "emptyExternal"
    empty.rmdir()
    rows = status(diagnose(p))
    assert rows["args"].level == "block" and "secret" not in repr(rows)
    assert rows["external"].detail == "missingExternal"
    with monkeypatch.context() as patch:
        def deny(*args):
            raise PermissionError()
        patch.setattr(os, "scandir", deny)
        assert status(client_checks(m))["parentFolder"].detail == "permissionHelp"


def test_analysis_and_damaged_presets(env, tmp_path):
    m, folder, p = env
    m.save(Settings(external=str(folder)))
    src = tmp_path / "pack"
    src.mkdir()
    (src / "file").touch()
    a, b = [p.repo.add(src, name).id for name in ("A", "B")]
    p.run("dependencies", (a, [b]))
    p.run("toggle", a)
    p.run("toggle", b)
    original = snapshot(m.file.root)
    rows = status(diagnose(p))
    assert rows["conflict"].level == rows["depIssue"].level == "warn"
    assert snapshot(m.file.root) == original
    p.file.target.write_bytes(b"{")
    assert status(diagnose(p))["presets"].level == "block"
    assert p.file.target.read_bytes() == b"{"


def test_preflight_no_workspace_forwarding(env, monkeypatch):
    m, folder, p = env
    m.save(Settings(client=sys.executable, external=str(folder), arguments="--base"))
    folder.rename(folder.with_name("other"))
    calls, prompts = [], []

    class Fake:
        pid = 7
        def wait(self):
            return 0
        poll = wait

    def spawn(argv):
        calls.append(argv)
        return Fake()

    Session(p, False, spawn).run(lambda s: None, prompts.append)
    assert prompts[0].workspace == "missingExternal" and not calls
    Session(p, False, spawn).run(lambda s: None, lambda risk: True)
    monkeypatch.setattr("baml.launcher.process.workspace_check", lambda m: pytest.fail("clean scan"))
    Session(p, True, spawn).run(lambda s: None, lambda risk: pytest.fail("clean prompt"))
    assert calls == [[sys.executable, "--base"]] * 2


def test_panel_worker(env, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from baml.ui.main_window import Window
    m, folder, p = env
    app = QApplication.instance() or QApplication([])
    w = Window(m)
    w.show()
    panel = w.panel

    def wait():
        deadline = time.monotonic() + 10
        while (panel.busy or w.library.busy) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert not panel.busy and not w.library.busy

    w.check_button.click()
    assert panel.busy and not w.switch.isEnabled() and not w.close()
    wait()
    panel.path.setText(str(folder))
    panel.save.click()
    wait()
    assert m.current.external == str(folder) and panel.table.rowCount() >= 6
    panel.hide()
    w.language.setCurrentIndex(1)
    w.switch.click()
    wait()
    w.check_button.click()
    assert panel.busy and w.library.search.isEnabled() and not w.library.buttons["folder"].isEnabled()
    assert not w.launcher.buttons["clean"].isEnabled()
    wait()
    assert panel.refresh.text() == "Check again" and w.library.buttons["folder"].isEnabled()
    panel.refresh.click()
    wait()
    assert w.launcher.buttons["clean"].isEnabled()
    panel.hide()
    w.switch.click()
    w.reset()
    w.close()
