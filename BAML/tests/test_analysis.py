import json
import os
from uuid import uuid4

import pytest

from baml.config.manager import Manager, Settings
from baml.config.presets import Presets, DEFAULT
from baml.mods.analysis import cycles
from baml.mods.manager import Repository


@pytest.fixture
def packages(tmp_path):
    repo = Repository(Manager(tmp_path / "Data"))
    for i, name in enumerate(["Alpha", "Beta", "Gamma"]):
        folder = tmp_path / name
        (folder / "assets").mkdir(parents=True)
        (folder / "assets" / ("X.bin" if i else "x.BIN")).write_bytes(bytes([i]))
        (folder / "重复.txt").write_bytes(b"same")
        repo.add(folder)
    p = Presets(repo)
    return p, [m.id for m in p.run().records]


def kinds(state):
    return {f.kind for f in state.analysis.problems}


def test_case_and_order(packages):
    p, (a, b, c) = packages
    assert not p.run("toggle", a).analysis.collisions
    state = p.run("toggle", b)
    first, second = state.analysis.collisions
    assert (first.path, first.kind, first.packages) == ("assets/x.bin", "diffFiles", (a, b))
    assert second.kind == "sameFiles"
    assert state.analysis.conflicting == {a, b} and not state.analysis.problems
    p.run("toggle", c)
    moved = p.run("move", (a, b))
    assert all(f.packages == (b, a, c) for f in moved.analysis.collisions)
    assert moved.enabled == {a, b, c}
    assert not p.run("create", "empty").analysis.collisions
    assert p.run("switch", DEFAULT).analysis == moved.analysis
    assert p.run("toggle", c).analysis.conflicting == {a, b}


def test_dependencies_follow_presets(packages):
    p, (a, b, c) = packages
    assert not p.run("dependencies", (a, [b])).analysis.problems
    assert kinds(p.run("toggle", a)) == {"depOff"}
    assert kinds(p.run("toggle", b)) == {"depLate"}
    assert not kinds(p.run("move", (a, b)))
    p.run("copy", "copy")
    assert kinds(p.run("toggle", b)) == {"depOff"}
    assert not kinds(p.run("switch", DEFAULT))
    p.repo.delete(b)
    state = p.run()
    assert kinds(state) == {"depMissing"} and state.enabled == {a}
    assert not kinds(p.run("dependencies", (a, [])))


def test_cycles_and_long_graph(packages):
    p, (a, b, c) = packages
    for node, target in [(a, b), (b, c), (c, a)]:
        p.run("dependencies", (node, [target]))
        state = p.run("toggle", node)
    assert [f.packages for f in state.analysis.problems if f.kind == "depCycle"] == [(a, b, c)]
    assert state.analysis.affected == {a, b, c} == state.enabled
    assert "depCycle" not in kinds(p.run("toggle", c))
    graph = {i: [(i + 1) % 2000] for i in range(2000)}
    assert len(next(cycles(graph))) == 2000
    assert list(cycles({1: [1], 2: [1], 3: [2, 1]})) == [[1]]


def test_refresh_corrupt_content(packages):
    p, (a, b, c) = packages
    p.run("dependencies", (a, [b]))
    p.run("toggle", a)
    p.run("toggle", b)
    (p.repo.folder(b) / "重复.txt").write_bytes(b"modified")
    state = p.run("verify")
    assert kinds(state) == {"depInvalid"} and not state.analysis.collisions
    assert state.enabled == {a}
    (p.repo.vault.package(b) / "manifest.json").write_text("{")
    assert kinds(p.run()) == {"depMissing"}


@pytest.mark.parametrize("name", ["../x", "C:/x", "a:stream", "con.txt", "foo\\bar"])
def test_dangerous_manifest(packages, name):
    p, (a, b, c) = packages
    file = p.repo.vault.package(b) / "manifest.json"
    data = json.loads(file.read_bytes())
    data["hashes"][name] = data["hashes"].pop("重复.txt")
    file.write_text(json.dumps(data))
    state = p.run()
    assert {m.id for m in state.records} == {a, c} and state.warnings


def test_partial_recovery_and_backup(packages):
    p, (a, b, c) = packages
    p.run("toggle", a)
    raw = json.dumps({"schema": 1, "requires": {a: [b], c: ["../bad"], "../evil": []}}).encode()
    p.dependencies.target.write_bytes(raw)
    state = p.run()
    assert state.requires == {a: [b]} and len(state.rule_errors) == 2
    assert kinds(state) == {"depOff"}
    with pytest.raises(ValueError):
        p.run("dependencies", (a, []))
    assert not p.run("repairRules").rule_errors
    assert next(p.dependencies.target.parent.glob("dependencies.bad-*.json")).read_bytes() == raw
    assert p.run().requires == {a: [b]}
    p.dependencies.target.write_bytes(b"{")
    assert p.run().rule_errors
    assert not p.run("repairRules").requires
    assert p.run().enabled == {a}


def test_isolation_atomic_and_stale(packages, monkeypatch):
    p, (a, b, c) = packages
    package = p.repo.vault.package(a)
    before = {f: f.read_bytes() for f in package.rglob("*") if f.is_file()}
    initial = p.run()
    state = p.run("dependencies", (a, [b]), initial.revision)
    assert not p.file.target.exists()
    assert state.requires == {a: [b]}
    with pytest.raises(ValueError, match="refresh"):
        p.run("dependencies", (a, []), initial.revision)
    with p.repo.vault.transaction(), pytest.raises(ValueError, match="busy"):
        p.run("dependencies", (a, []))
    for target in ("../danger", "x:bad", uuid4().hex):
        with pytest.raises(ValueError):
            p.run("dependencies", (a, [target]))
    original = p.dependencies.target.read_bytes()

    def fail(*args):
        raise PermissionError()

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(PermissionError):
        p.run("dependencies", (a, []))
    assert p.dependencies.target.read_bytes() == original
    assert not list(p.dependencies.target.parent.glob("*.tmp"))
    assert before == {f: f.read_bytes() for f in package.rglob("*") if f.is_file()}


@pytest.mark.parametrize("filename", ["mock.exe", "assets.bin"])
def test_dependency_hardlink(packages, tmp_path, filename):
    p, (a, b, c) = packages
    game = tmp_path / "Game"
    game.mkdir()
    exe = game / "mock.exe"
    exe.write_bytes(b"original")
    p.repo.vault.manager.save(Settings(client=str(exe)))
    target = game / filename
    if target != exe:
        target.write_bytes(b"assets")
    before = {f.name: f.read_bytes() for f in game.iterdir()}
    p.dependencies.target.hardlink_to(target)
    if target == exe:
        with pytest.raises(ValueError, match="Hard link rejected"):
            p.run()
    else:
        assert p.run().rule_errors
    for action, value in [("repairRules", None), ("dependencies", (a, [b]))]:
        with pytest.raises(ValueError):
            p.run(action, value)
    assert before == {f.name: f.read_bytes() for f in game.iterdir()}


def test_details_and_editor(packages, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from baml.ui.inspection import DependencyEditor, Inspection
    from baml.ui.main_window import Window
    app = QApplication.instance() or QApplication([])
    p, (a, b, c) = packages
    window = Window(p.repo.vault.manager)
    p.run("toggle", a)
    state = p.run("toggle", b)
    editor = DependencyEditor(window, state, state.records[0], window.words)
    editor.list.item(0).setCheckState(Qt.Checked)
    assert editor.targets() == [b]
    state = p.run("dependencies", (a, editor.targets()))
    for words in window.translations.values():
        dialog = Inspection(window, state, words)
        assert dialog.model.rowCount() == 3
        dialog.search.setText("X.BIN")
        assert dialog.model.rowCount() == 1
        dialog.group.setCurrentIndex(2)
        assert not dialog.model.rowCount()
        dialog.search.setText("beta")
        assert dialog.model.rowCount() == 1
        assert dialog.model.index(0, 0).data() == words["depLate"]
        dialog.close()
    app.processEvents()
