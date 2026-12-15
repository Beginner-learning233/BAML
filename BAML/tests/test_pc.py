from pathlib import Path
import json
import time
import hashlib
import pytest

from baml.config.manager import Manager
from baml.mods.manager import Repository
from baml.mods import pc


@pytest.fixture
def example(tmp_path, monkeypatch):
    game = tmp_path / "Game/BlueArchive_Data/StreamingAssets"
    (game / "AssetBundles").mkdir(parents=True)
    monkeypatch.setattr(pc, "resources", lambda client: game)
    repo = Repository(Manager(tmp_path / "Data"))
    src = tmp_path / "input"
    src.mkdir()
    for i in range(4):
        (src / f"assets-_mx-spine{i}.bundle").write_bytes(bytes([i]))
    return repo, src, game


def fake(folder, assets, stage):
    rows = []
    for path in folder.glob("*.bundle"):
        raw = path.read_bytes()
        h = hashlib.sha256(raw).hexdigest()
        (stage / path.name).write_bytes(raw)
        rows.append(dict(file=path.name, source=str(path), source_sha256=h,
                         sha256=h, original_sha256=h))
    (stage / "manifest.json").write_text(json.dumps(dict(character="ch0069", game_tested=False, files=rows)))


def test_generations(example, monkeypatch):
    repo, src, game = example
    for f in src.iterdir():
        (game / "AssetBundles" / f.name).write_bytes(f.read_bytes())
    mod = repo.add(src)
    monkeypatch.setattr(pc, "convert", fake)
    first = pc.export_pc(repo, mod)
    second = pc.export_pc(repo, mod)
    assert first != second and first.exists() and repo.verify(mod.id).ok
    assert json.loads((first / "manifest.json").read_text())["mod_id"] == mod.id


def test_bad_output(example, monkeypatch):
    repo, src, game = example
    mod = repo.add(src)
    for f in src.iterdir():
        (game / "AssetBundles" / f.name).write_bytes(f.read_bytes())
    def broken(folder, assets, stage):
        fake(folder, assets, stage)
        next(stage.glob("*.bundle")).write_bytes(b"broken")
    monkeypatch.setattr(pc, "convert", broken)
    with pytest.raises(ValueError, match="changed"):
        pc.export_pc(repo, mod)
    assert repo.verify(mod.id).ok
    assert not list((repo.vault.root / "PCExports" / mod.id).iterdir())


def test_unsupported(example):
    repo, src, game = example
    (src / "other").write_bytes(b"extra")
    with pytest.raises(ValueError, match="four"):
        pc.export_pc(repo, repo.add(src))


def test_auto_ui(example, monkeypatch):
    repo, src, game = example
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from baml.ui.main_window import Window
    for f in src.iterdir():
        (game / "AssetBundles" / f.name).write_bytes(f.read_bytes())
    monkeypatch.setattr(pc, "convert", fake)
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    app = QApplication.instance() or QApplication([])
    w = Window(repo.vault.manager)
    page = w.library
    def wait():
        end = time.monotonic() + 30
        while page.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
        assert not page.busy and not errors, errors
    w.show()
    w.switch.click()
    wait()
    assert not page.auto_pc.isChecked()
    page.auto_pc.setChecked(True)
    page.import_path(src)
    wait()
    assert page.buttons["pcReveal"].isEnabled()
    assert page.current().id in page.exports
    w.close()
