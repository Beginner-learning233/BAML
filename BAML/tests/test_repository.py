import hashlib
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest
from baml.config.manager import Manager, Settings
from baml.mods.manager import Repository
from baml.storage import archive


@pytest.fixture
def repo(tmp_path):
    return Repository(Manager(tmp_path / "Data"))


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "素材"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub/中文.bin").write_bytes(b"test")
    (folder / "empty").touch()
    return folder


def test_import_and_verify(repo, source):
    m = repo.add(source)
    assert m.hashes["sub/中文.bin"] == hashlib.sha256(b"test").hexdigest()
    assert m.size == 4 and m.count == 2 and m.kind == "folder"
    assert repo.items() == [m] and repo.verify(m.id).ok
    content = repo.folder(m.id)
    (content / "sub/中文.bin").write_bytes(b"same")
    (content / "empty").unlink()
    (content / "extra").touch()
    result = repo.verify(m.id)
    assert result.changed == ("sub/中文.bin",)
    assert result.missing == ("empty",)
    assert result.extra == ("extra",)
    assert not result.ok and (source / "sub/中文.bin").read_bytes() == b"test"


def test_copy_update_edit_delete(repo, source):
    original = repo.add(source)
    with pytest.raises(FileExistsError):
        repo.add(source)
    other = repo.add(source, name="copy")
    repo.edit(original.id, "素材", "1.3", "测试")
    (source / "extra").touch()
    updated = repo.add(source, overwrite=original.id)
    assert (updated.id, updated.version, updated.notes) == (original.id, "1.3", "测试")
    assert updated.count == 3
    assert repo.edit(other.id, "new", "", "").name == "new"
    (repo.folder(other.id) / "extra").touch()
    results = repo.verify_many([original.id, other.id])
    assert results[original.id].ok and not results[other.id].ok
    repo.delete(original.id)
    assert not (repo.vault.mods / original.id).exists()
    assert len(repo.items()) == 1 and source.exists()
    assert not any(p.is_dir() for p in repo.vault.stage.iterdir())


def test_rollback(repo, source, monkeypatch):
    old = repo.add(source)
    (source / "extra").touch()
    move = repo.vault.move

    def fail(src, dst):
        if dst.name == old.id and (src / "content/extra").exists():
            raise OSError("simulated failure")
        move(src, dst)

    monkeypatch.setattr(repo.vault, "move", fail)
    with pytest.raises(OSError):
        repo.add(source, overwrite=old.id)
    assert repo.items() == [old] and repo.verify(old.id).ok


def test_zip_utf8(repo, tmp_path):
    path = tmp_path / "中文.zip"
    with ZipFile(path, "w") as z:
        z.mkdir("中文/")
        z.writestr("中文/sub/文.txt", "内容")
    m = repo.add(path)
    assert m.kind == "zip" and list(m.hashes) == ["sub/文.txt"]
    assert repo.verify(m.id).ok


@pytest.mark.parametrize("encoding", ["gbk", "utf8"])
def test_legacy_names(repo, tmp_path, encoding):
    path = tmp_path / "old.zip"
    data = "简体".encode(encoding)
    fake = "a" * len(data) + ".bin"
    with ZipFile(path, "w") as z:
        z.writestr(fake, b"x")
    path.write_bytes(path.read_bytes().replace(fake.encode(), data + b".bin"))
    assert "简体.bin" in repo.add(path).hashes


@pytest.mark.parametrize("name", ["../outside", "a/../../outside", r"..\bad", "C:/bad",
                                  "a:b", "/bad", r"\\host\bad", "con.txt", "a./bad"])
def test_slip(repo, tmp_path, name):
    path = tmp_path / "unsafe.zip"
    with ZipFile(path, "w") as z:
        z.writestr("good", b"good")
        z.writestr(name, b"bad")
    with pytest.raises(ValueError):
        repo.add(path)
    assert not repo.items()
    assert not any(p.is_dir() for p in repo.vault.stage.iterdir())
    assert not (tmp_path / "outside").exists()


def test_zip_symlink(repo, tmp_path):
    path = tmp_path / "links.zip"
    info = ZipInfo("file")
    info.create_system = 3
    info.external_attr = 0o120777 << 16
    with ZipFile(path, "w") as z:
        z.writestr(info, "../target")
    with pytest.raises(ValueError):
        repo.add(path)


def test_limit(repo, source, monkeypatch):
    monkeypatch.setattr(archive, "MAX_BYTES", 2)
    with pytest.raises(ValueError):
        repo.add(source)
    assert repo.items() == []


def test_game_and_workspace(repo, tmp_path, source):
    exe = source / "client.exe"
    exe.write_bytes(b"original")
    manager = repo.vault.manager
    manager.save(Settings(client=str(exe)))
    for path in (source, source / "sub", tmp_path, repo.vault.root):
        with pytest.raises(ValueError):
            repo.add(path)
    with pytest.raises(ValueError):
        repo.vault.guard(source / "new")
    with pytest.raises(ValueError):
        repo.delete("../素材")
    assert exe.read_bytes() == b"original" and not repo.vault.mods.exists()


def test_tampered_manifest(repo, source):
    m = repo.add(source)
    manifest = repo.vault.package(m.id) / "manifest.json"
    content = json.loads(manifest.read_text("utf8"))
    content["id"] = "../素材"
    manifest.write_text(json.dumps(content), "utf8")
    with pytest.raises(ValueError):
        repo.delete(m.id)
    assert source.exists() and manifest.exists()


def test_missing_content(repo, source):
    m = repo.add(source)
    repo.folder(m.id).rename(repo.vault.package(m.id) / "moved")
    assert set(repo.verify(m.id).missing) == set(m.hashes)


def test_junction_target(repo, tmp_path, source):
    game = tmp_path / "Game"
    game.mkdir()
    exe = game / "client.exe"
    exe.write_bytes(b"original")
    repo.vault.manager.save(Settings(client=str(exe)))
    link = repo.vault.mods
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(game)], check=True)
    try:
        with pytest.raises(ValueError):
            repo.add(source)
        assert list(game.iterdir()) == [exe]
    finally:
        link.rmdir()


def test_hardlink_delete(repo, source):
    m = repo.add(source)
    linked = repo.folder(m.id) / "linked"
    linked.hardlink_to(source / "empty")
    with pytest.raises(ValueError):
        repo.delete(m.id)
    assert linked.exists() and (source / "empty").exists()


def test_ui_worker(repo, source, monkeypatch):
    import time
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from baml.ui.main_window import Window
    app = QApplication.instance() or QApplication([])
    w = Window(repo.vault.manager)
    page = w.library
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))

    def wait():
        end = time.monotonic() + 10
        while page.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        assert not page.busy and not errors, errors

    w.show()
    w.switch.click()
    wait()
    page.import_path(source)
    assert page.busy and not w.switch.isEnabled()
    wait()
    assert page.table.rowCount() == 1
    page.search.setText("no-match")
    assert page.table.isRowHidden(0) and not page.buttons["delete"].isEnabled()
    page.search.clear()
    page.buttons["verify"].click()
    wait()
    assert page.table.item(0, 4).text() == "正常"
    (repo.folder(page.current().id) / "new.txt").touch()
    page.buttons["all"].click()
    wait()
    assert "new.txt" in page.details.toPlainText()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    page.buttons["delete"].click()
    assert len(repo.items()) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    page.buttons["delete"].click()
    wait()
    assert not repo.items()
    w.switch.click()
    w.close()


def test_corrupt_manifest_isolated(repo, source):
    good = repo.add(source)
    bad = repo.add(source, "broken")
    (repo.vault.package(bad.id) / "manifest.json").write_text("{")
    records, errors = repo.scan()
    assert records == [good] and bad.id in errors[0]
    results = repo.verify_many([good.id, bad.id])
    assert results[good.id].ok and results[bad.id].error


def test_duplicate_case_in_zip(repo, tmp_path):
    path = tmp_path / "dupe.zip"
    with ZipFile(path, "w") as z:
        z.writestr("x", b"a")
        z.writestr("X", b"b")
    with pytest.raises(ValueError):
        repo.add(path)
    assert repo.items() == []


def test_game_zip_and_stale_settings(repo, tmp_path, source):
    exe = source / "game.exe"
    exe.touch()
    path = source / "assets.zip"
    with ZipFile(path, "w") as z:
        z.writestr("a", b"x")
    other = Manager(repo.vault.root)
    other.save(Settings(client=str(exe)))
    with pytest.raises(ValueError):
        repo.add(path)
    with pytest.raises(ValueError):
        Repository(other).add(path)
    assert not repo.vault.mods.exists()
