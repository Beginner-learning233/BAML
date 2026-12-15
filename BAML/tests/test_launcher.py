import json
import os
from pathlib import Path
import subprocess
import sys
import time
import venv

import pytest

from baml.config.manager import Manager, Settings
from baml.config.presets import Presets
from baml.launcher.command import LaunchError, command, parse_arguments
from baml.launcher.process import Session
from baml.mods.manager import Repository


class Child:
    pid = 55667

    def __init__(self, code=0):
        self.code = code
        self.calls = 0

    def terminate(self):
        self.calls += 1
        self.code = 1

    def poll(self):
        return self.code

    def wait(self):
        assert self.code is not None
        return self.code


@pytest.fixture
def configured(tmp_path):
    manager = Manager(tmp_path / "Data")
    manager.save(Settings(client=sys.executable, arguments='--name "two words" --key=secret'))
    return Presets(Repository(manager))


def test_command_split():
    assert parse_arguments("  \t ") == []
    values = ["--user", "a b", "中文", "", "x&y", '"abc"', "a b\\", "c:\\folder\\name"]
    assert parse_arguments(subprocess.list2cmdline(values)) == values
    assert parse_arguments('  --a\t--b="long value"') == ["--a", "--b=long value"]


@pytest.mark.parametrize("value", ['"unfinished', "x\0bad", "x\nbad", "x\rbad", "a" * 32767],
                         ids=["quote", "nul", "lf", "cr", "long"])
def test_reject_args(value):
    with pytest.raises(LaunchError, match="badArgs"):
        parse_arguments(value)


def test_invalid_client(tmp_path):
    manager = Manager(tmp_path / "Data")
    exe = tmp_path / "Game/mock.exe"
    exe.parent.mkdir()
    for path, code in [("", "noClient"), (str(exe), "badClient"),
                       (str(exe.parent / "../bad.exe"), "badClient"),
                       (r"\\host\share\x.exe", "badClient"),
                       (str(exe) + ":file.exe", "badClient"),
                       (str(exe.parent / "con.exe"), "badClient")]:
        manager.current = Settings(client=path)
        with pytest.raises(LaunchError, match=code):
            command(manager)
    exe.write_bytes(b"not an executable")
    manager.current = Settings(client=str(exe))
    with pytest.raises(LaunchError, match="badBinary"):
        command(manager)
    assert list(exe.parent.iterdir()) == [exe]


def test_launch_hardlink(tmp_path):
    manager = Manager(tmp_path / "Data")
    exe = tmp_path / "Game/mock.exe"
    exe.parent.mkdir()
    exe.touch()
    (tmp_path / "other").hardlink_to(exe)
    manager.current = Settings(client=str(exe))
    with pytest.raises(LaunchError, match="badClient"):
        command(manager)


def test_launch_junction(tmp_path):
    source = tmp_path / "Game"
    source.mkdir()
    (source / "client.exe").touch()
    link = tmp_path / "Alias"
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(source)], check=True)
    try:
        manager = Manager(tmp_path / "Data")
        manager.current = Settings(client=str(link / "client.exe"))
        with pytest.raises(LaunchError, match="badClient"):
            command(manager)
    finally:
        link.rmdir()


def test_real_test_client(tmp_path, monkeypatch):
    # A disposable venv launcher, no real game and no writes by the test client.
    root = tmp_path / "模拟 客户端"
    venv.EnvBuilder(with_pip=False).create(root)
    exe = root / "Scripts/python.exe"
    script = tmp_path / "probe.py"
    script.write_text("import os, sys, pathlib\n"
                      "assert pathlib.Path.cwd() == pathlib.Path(sys.executable).parent\n"
                      "assert 'BAML_SAMPLE' not in os.environ\n"
                      "assert sys.argv[1:] == ['one two', 'a&b']\n"
                      "sys.exit(23)\n")
    monkeypatch.setenv("BAML_SAMPLE", "hidden")
    args = subprocess.list2cmdline(["-I", "-B", str(script), "one two", "a&b"])
    manager = Manager(tmp_path / "Data")
    manager.save(Settings(client=str(exe), arguments=args))
    before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
    seen = []
    Session(Presets(Repository(manager)), True).run(seen.append, lambda risk: False)
    assert [s.phase for s in seen] == ["starting", "running", "exited"]
    assert seen[-1].exit_code == 23 and seen[-1].pid > 0 and seen[-1].started
    assert before == {p: p.stat().st_mtime_ns for p in root.rglob("*")}


def test_conflict_confirm_clean(configured, tmp_path, monkeypatch):
    p = configured
    folder = tmp_path / "Package"
    folder.mkdir()
    (folder / "x").write_bytes(b"x")
    a, b = (p.repo.add(folder, name).id for name in ("A", "B"))
    p.run("dependencies", (a, [b]))
    p.run("toggle", a)
    p.run("toggle", b)
    calls, prompts, seen = [], [], []

    def factory(argv):
        calls.append(argv)
        return Child()

    Session(p, False, factory).run(seen.append, lambda risk: prompts.append(risk))
    assert not calls and seen[-1].reason == "cancelled"
    assert prompts[0].conflicts == prompts[0].dependencies == 1
    Session(p, False, factory).run(seen.append, lambda risk: True)
    assert seen[-1].mode == "normal" and seen[-1].exit_code == 0
    monkeypatch.setattr(p, "run_locked", lambda **kw: pytest.fail("Clean read preset"))
    Session(p, True, factory).run(seen.append, lambda risk: pytest.fail("Clean asked"))
    assert seen[-1].mode == "clean" and len(calls) == 2
    assert calls[0] == calls[1] == [sys.executable, "--name", "two words", "--key=secret"]
    assert "secret" not in repr(seen)


def test_stale_during_review(configured):
    p = configured
    p.file.target.write_bytes(b"{")
    session = Session(p, False, lambda argv: pytest.fail("stale launch"))

    def confirm(risk):
        assert risk.warnings
        p.run("repair")
        return True

    session.run(lambda s: None, confirm)
    assert session.state.reason == "staleLaunch"


def test_no_pid_recovery_or_secret_leak(configured):
    p = configured
    old = p.file.target.with_name("session.json")
    old.write_bytes(b"{")
    seen = []

    def fail(argv):
        raise RuntimeError("secret " + repr(argv))

    Session(p, False, fail).run(seen.append, lambda r: True)
    assert seen[-1].reason == "launchFailed" and "secret" not in repr(seen)
    Session(p, True, lambda argv: Child()).run(seen.append, lambda r: True)
    assert seen[-1].exit_code == 0 and old.read_bytes() == b"{"
    assert "secret" not in repr(seen)


def test_stop_only_owned_and_lock_release(configured):
    p = configured
    child = Child(None)
    session = Session(p, True, lambda argv: child)
    seen = []

    def observe(state):
        seen.append(state.phase)
        if state.phase == "running":
            other = Session(p, True, lambda argv: pytest.fail("duplicate"))
            other.run(lambda state: None, lambda r: True)
            assert other.state.reason == "alreadyRunning"
            session.stop.set()

    session.run(observe, lambda risk: True)
    assert seen == ["starting", "running", "stopping", "exited"]
    assert child.calls == 1 and session.state.reason == "terminated"
    with p.repo.vault.lock(1):
        pass


def test_ui_control(configured, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox, QLineEdit
    from baml.ui.main_window import Window
    from baml.launcher import process
    app = QApplication.instance() or QApplication([])
    child = Child(None)
    original = process.Session
    monkeypatch.setattr(process, "Session", lambda p, clean: original(p, clean, lambda argv: child))
    w = Window(configured.repo.vault.manager)
    w.show()
    bar = w.launcher

    def wait(predicate):
        limit = time.monotonic() + 8
        while not predicate() and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.01)
        assert predicate()

    try:
        assert w.arguments.echoMode() == QLineEdit.Password
        w.switch.click()
        wait(lambda: not w.library.busy)
        bar.buttons["clean"].click()
        wait(lambda: bar.state.phase == "running")
        assert not w.switch.isEnabled() and not w.close()
        assert w.library.search.isEnabled() and not w.library.buttons["folder"].isEnabled()
        assert not bar.buttons["normal"].isEnabled()
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
        bar.buttons["stop"].click()
        assert child.calls == 0
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
        bar.buttons["stop"].click()
        wait(lambda: bar.worker is None)
        assert w.switch.isEnabled() and bar.state.phase == "exited" and child.calls == 1
        assert "secret" not in repr(bar.events) and "secret" not in bar.detail.text()
    finally:
        child.code = 1
        wait(lambda: bar.worker is None)
        w.close()


def test_stop_denied_still_monitored(configured):
    class Denied(Child):
        def terminate(self):
            raise PermissionError()

    child = Denied(None)
    session = Session(configured, False, lambda argv: child)
    states = []

    def observe(state):
        states.append(state)
        if state.reason == "stopFailed":
            child.code = 0
        elif state.phase == "running":
            session.stop.set()

    session.run(observe, lambda risk: True)
    assert states[-2].reason == "stopFailed" and states[-1].reason == "finishedOk"


def test_no_client_no_launch(tmp_path):
    p = Presets(Repository(Manager(tmp_path / "Data")))
    for clean in (True, False):
        session = Session(p, clean, lambda argv: pytest.fail("unexpected spawn"))
        session.run(lambda state: None, lambda risk: True)
        assert session.state.reason == "noClient"
    assert not p.repo.vault.root.exists()


def test_stale_settings_block_clean(configured):
    p = configured
    manager = Manager(p.repo.vault.root)
    manager.save(Settings(client=sys.executable, arguments="changed"))
    session = Session(p, True, lambda argv: pytest.fail("unexpected spawn"))
    session.run(lambda state: None, lambda risk: True)
    assert session.state.reason == "staleLaunch"

@pytest.mark.parametrize("count,wanted,expected", [
    (0, True, "diskStock"), (4, False, "diskModified"),
    (2, True, "diskPartial"), (-1, True, "diskUnknown"),
    (4, None, "diskUnbound"), (0, False, ""), (4, True, ""),
])
def test_resource_review(configured, monkeypatch, count, wanted, expected):
    from baml.launcher.process import resource_review, mika
    monkeypatch.setattr(mika, "plan", lambda *_: mika.Plan(count, wanted, False, False))
    assert resource_review(configured.repo.vault, configured.run("load")) == (expected, 0)


def test_managed_only_cancel(configured, tmp_path):
    folder = tmp_path / "Managed"
    folder.mkdir()
    (folder / "x").write_bytes(b"x")
    configured.run("toggle", configured.repo.add(folder, "Other").id)
    prompts, seen = [], []
    Session(configured, False, lambda _: pytest.fail("unexpected launch")).run(seen.append, prompts.append)
    assert prompts[0].managed_only == 1 and seen[-1].reason == "cancelled"
