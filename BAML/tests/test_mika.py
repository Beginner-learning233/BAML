import hashlib
import time
import pytest
from baml.mods import mika
from baml.config.manager import Manager
from baml.config.presets import Presets
from baml.mods.manager import Repository


@pytest.fixture
def case(tmp_path, monkeypatch):
    game = tmp_path / "Game"
    target = game / "BlueArchive_Data/StreamingAssets/AssetBundles"
    target.mkdir(parents=True)
    for name in ("manifest.json", "game-launcher-config.json"):
        (game / name).write_text('{"version":"1.75.0"}')
    mod = tmp_path / "exports" / "Mika"
    mod.mkdir(parents=True)
    files = {}
    for i in range(4):
        n = f"{i}.bundle"
        (target/n).write_bytes(bytes([i]))
        (mod/n).write_bytes(bytes([i+10]))
        files[n] = [mika.sha(target/n), mika.sha(mod/n)]
    monkeypatch.setattr(mika, "GAME", game)
    monkeypatch.setattr(mika, "MOD", mod)
    monkeypatch.setattr(mika, "FILES", files)
    monkeypatch.setattr(mika, "idle", mika.version)
    repo = Repository(Manager(tmp_path / "Data"))
    src = tmp_path / "Input"
    src.mkdir()
    (src/"input").write_bytes(b"mock")
    record = repo.add(src)
    monkeypatch.setattr(mika, "SOURCE", record.hashes)
    p = Presets(repo)
    p.run("toggle", record.id)
    return p, target


def test_preset_sync(case):
    p, target = case
    snap = p.run()
    plan = mika.plan(p.repo.vault, snap)
    assert plan.action == "apply"
    done = mika.deploy(p, snap.revision, plan)
    assert done.actual == 4 and not done.action
    off = p.run("create", "clean")
    restore = mika.plan(p.repo.vault, off)
    assert restore.action == "restore" and restore.actual == 4
    assert mika.deploy(p, off.revision, restore).actual == 0


@pytest.mark.parametrize("error", ["unknown", "version", "stale", "source", "busy"])
def test_stop(case, error, monkeypatch):
    p, target = case
    snap = p.run()
    plan = mika.plan(p.repo.vault, snap)
    if error == "unknown":
        (target/"1.bundle").write_bytes(b"updated")
    elif error == "version":
        (mika.GAME/"manifest.json").write_text('{"version":"1.76"}')
    elif error == "stale":
        p.run("create", "other")
    elif error == "source":
        (mika.MOD/"0.bundle").write_bytes(b"bad")
    else:
        monkeypatch.setattr(mika, "idle", lambda _: mika.require(False, "busy"))
    before = [mika.sha(target/n) for n in mika.FILES]
    with pytest.raises(ValueError):
        mika.deploy(p, snap.revision, plan)
    assert [mika.sha(target/n) for n in mika.FILES] == before


def test_partial_restore(case):
    p, target = case
    snap = p.run()
    mika.deploy(p, snap.revision, mika.plan(p.repo.vault, snap))
    (target/"0.bundle").write_bytes(bytes([0]))
    plan = mika.plan(p.repo.vault, snap)
    assert plan.can_restore and not plan.can_apply and plan.actual == 3
    assert mika.deploy(p, snap.revision, plan, True).actual == 0
    assert p.run().enabled == snap.enabled


def test_ui(case, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from baml.ui.main_window import Window
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    p, target = case
    app = QApplication.instance() or QApplication([])
    w = Window(p.repo.vault.manager)
    page = w.library
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: errors.append(a[-1]))
    def wait():
        end = time.monotonic()+15
        while page.busy and time.monotonic()<end:
            app.processEvents()
            time.sleep(.005)
        assert not page.busy and not errors, errors
    w.show()
    w.switch.click()
    wait()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    page.buttons["mSync"].click()
    assert page.plan.actual == 0
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    page.buttons["mSync"].click()
    wait()
    assert page.plan.actual == 4
    key = next(iter(page.controls.state.enabled))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
    page.change("toggle", key)
    wait()
    assert page.plan.actual == 4 and page.plan.wanted is False
    page.change("toggle", key)
    wait()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    page.change("toggle", key)
    wait()
    assert page.plan.actual == 0 and page.plan.wanted is False
    page.change("toggle", key)
    wait()
    page.buttons["mSync"].click()
    wait()
    assert page.plan.actual == 4
    page.buttons["mRestore"].click()
    wait()
    assert page.plan.actual == 0
    w.close()


@pytest.mark.parametrize("scenario", ["original", "partial", "full", "cancel", "unknown", "broken", "version"])
def test_restore_before_start(case, scenario):
    from baml.launcher.process import Session, HANDED_OFF
    from baml.config.manager import Settings
    from pathlib import Path
    import sys
    p, target = case
    vault = p.repo.vault
    vault.manager.save(Settings(client=sys.executable))
    backup = mika.paths(vault)[2]
    backup.mkdir(parents=True)
    for name in mika.FILES:
        (backup/name).write_bytes((target/name).read_bytes())
    if scenario != "original":
        for name in list(mika.FILES)[:2 if scenario == "partial" else 4]:
            (target/name).write_bytes((mika.MOD/name).read_bytes())
    if scenario == "broken":
        (backup/"0.bundle").write_bytes(b"broken backup")
    if scenario == "unknown":
        (target/"3.bundle").write_bytes(b"new patch")
    if scenario == "version":
        (mika.GAME/"manifest.json").write_text('{"version":"2.0"}')
    started = []
    asked = []
    def factory(argv):
        assert all(mika.sha(target/name)==pair[0] for name,pair in mika.FILES.items())
        started.append(argv)
        return HANDED_OFF
    def confirm(risk):
        asked.append(risk.restore_count)
        return scenario != "cancel"
    before = p.file.read_bytes()
    session = Session(p,True,factory)
    session.run(lambda _:None,confirm)
    assert bool(started) == (scenario in ("original","partial","full"))
    assert asked == {"partial":[2],"full":[4],"cancel":[4],"broken":[4]}.get(scenario,[])
    assert p.file.read_bytes() == before
    if scenario in ("cancel","unknown","broken","version"):
        assert mika.sha(target/"0.bundle")==mika.FILES["0.bundle"][1]
