from dataclasses import replace
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from baml.config.manager import Manager, Settings
from baml.config.presets import Presets
from baml.mods.manager import Repository
from baml.mods import mika, pc
from baml.launcher import command
from baml.launcher.process import Session
from baml.launcher.diagnostics import client_checks


@pytest.fixture
def configured(tmp_path):
    manager = Manager(tmp_path / "Data")
    folder = tmp_path / "游戏 安装"
    assets = folder / "BlueArchive_Data/StreamingAssets/AssetBundles"
    (assets/"Catalog").mkdir(parents=True)
    (assets/"Catalog/BundlePackingInfo.bytes").touch()
    (assets.parent/"catalog_Remote.bin").touch()
    (folder/"BlueArchive.exe").touch()
    manager.save(Settings(game_dir=str(folder), client=sys.executable))
    return Presets(Repository(manager))


def test_separate(configured):
    vault = configured.repo.vault
    m = Manager(vault.root)
    game = Path(m.current.game_dir)
    assert mika.paths(vault)[0] == game
    assert pc.resources(m.current.game_dir) == game / "BlueArchive_Data/StreamingAssets"
    assert command.command(m) == [sys.executable]
    assert {r.subject:r.level for r in client_checks(m)}["gameDir"]=="pass"
    with pytest.raises(ValueError):
        vault.source(game/"BlueArchive_Data")
    with pytest.raises(ValueError):
        m.save(replace(m.current, external=str(game/"BlueArchive_Data")))
    with pytest.raises(ValueError):
        m.save(replace(m.current, game_dir=str(vault.root)))
    with pytest.raises(ValueError):
        m.save(replace(m.current, game_dir=str(Path(sys.executable).parent)))


def test_old(configured):
    vault = configured.repo.vault
    path = vault.manager.file.target
    obj = json.loads(path.read_bytes())
    del obj["game_dir"]
    path.write_text(json.dumps(obj), "utf8")
    m = Manager(vault.root)
    assert not m.current.game_dir and m.current.client == sys.executable


def fail(code):
    def invoke(*args, **kwargs):
        raise ctypes.WinError(code)
    return invoke


@pytest.mark.parametrize("clean", [True,False])
def test_uac_handoff(configured, monkeypatch, clean):
    calls = []
    monkeypatch.setattr(subprocess,"Popen",fail(740))
    monkeypatch.setattr(os,"startfile",lambda *a,**kw: calls.append((a,kw)))
    session = Session(configured, clean)
    session.run(lambda s: None,lambda risk:True)
    assert session.state.phase == "handedOff" and session.state.pid is None
    assert calls == [((sys.executable,"runas"),dict(arguments="",cwd=str(Path(sys.executable).parent)))]


@pytest.mark.parametrize("code,reason",[(5,"launchDenied"),(1223,"uacCancelled"),(2,"launchFailed")])
def test_no_retry(configured,monkeypatch,code,reason):
    monkeypatch.setattr(subprocess,"Popen",fail(740 if code==1223 else code))
    monkeypatch.setattr(os,"startfile",fail(code) if code==1223 else lambda *a,**kw: pytest.fail("unexpected UAC"))
    with pytest.raises(command.LaunchError,match=reason):
        command.spawn(command.command(configured.repo.vault.manager))


def test_ui_fields(configured,monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication
    from baml.ui.main_window import Window
    app=QApplication.instance() or QApplication([])
    manager=configured.repo.vault.manager
    w=Window(manager)
    assert w.game_dir.text()==manager.current.game_dir
    assert w.client.text()==sys.executable
    w.client.clear()
    assert w.save() and w.game_dir.text()==manager.current.game_dir
    assert not Manager(manager.file.root).current.client
    w.close()
