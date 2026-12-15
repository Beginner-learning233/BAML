"""Each session owns exactly one child handle. No PID lookup or process-tree killing."""
from dataclasses import dataclass
from datetime import datetime
from threading import Event
from pathlib import Path
from ..mods import mika
from ..mods.deployment import pending

from PySide6.QtCore import QThread, Signal

from .command import LaunchError, command, spawn, HANDED_OFF
from .diagnostics import workspace_check
from ..storage.maintenance import Maintenance


@dataclass(frozen=True)
class Risk:
    conflicts: int
    dependencies: int
    warnings: int
    workspace: str = ''
    restore_count: int = 0
    resource_notice: str = ""
    managed_only: int = 0

    @property
    def present(self):
        return bool(self.conflicts or self.dependencies or self.warnings or self.workspace
                    or self.resource_notice or self.managed_only)


def resource_review(vault, snapshot):
    plan = mika.plan(vault, snapshot)
    managed = sum(m.id in snapshot.enabled and m.hashes != mika.SOURCE
                  for m in snapshot.records)
    if plan.actual in (1, 2, 3):
        return "diskPartial", managed
    if plan.wanted is True and plan.actual == 0:
        return "diskStock", managed
    if plan.wanted is False and plan.actual == 4:
        return "diskModified", managed
    if plan.actual == -1 and (plan.detail or plan.wanted is not None):
        return "diskUnknown", managed
    if plan.wanted is None and plan.actual >= 0:
        return "diskUnbound", managed
    return "", managed


@dataclass(frozen=True)
class State:
    phase: str = "idle"
    mode: str = ""
    pid: int | None = None
    started: str = ""
    exit_code: int | None = None
    reason: str = ""


class Session:
    def __init__(self, presets, clean, factory=spawn):
        self.presets = presets
        self.mode = "clean" if clean else "normal"
        self.factory = factory
        self.stop = Event()
        self.state = State("starting", self.mode)

    def clean_start(self, vault, confirm):
        # The official launcher may hand off to an unrelated process. Verify before opening it.
        with vault.lock():
            argv = command(vault.manager)
            game, mod, backup = mika.paths(vault)
            if not backup.parent.exists() and Path(argv[0]).name.casefold() != "bluearchive_jp_gamelauncher.exe":
                return self.factory(argv)
            try:
                count = mika.switch("status", game, mod, backup)
            except (OSError, ValueError, TypeError, KeyError):
                raise LaunchError("cleanUnverified") from None
            if count == 0:
                return self.factory(argv)
        if not confirm(Risk(0, 0, 0, restore_count=count)):
            raise LaunchError("cancelled")
        with vault.lock():
            argv = command(vault.manager)
            if mika.paths(vault) != (game, mod, backup):
                raise LaunchError("staleLaunch")
            try:
                if mika.switch("status", game, mod, backup) != count:
                    raise LaunchError("staleLaunch")
                mika.switch("restore", game, mod, backup)
                if mika.switch("status", game, mod, backup) != 0:
                    raise LaunchError("cleanUnverified")
            except (OSError, ValueError, TypeError, KeyError):
                raise LaunchError("cleanRestoreError") from None
            return self.factory(command(vault.manager))

    def start(self, confirm):
        vault = self.presets.repo.vault
        if self.mode == "clean":
            return self.clean_start(vault, confirm)
        revision = approved = None
        while True:
            problem = ""
            if self.mode == "normal" and vault.manager.current.external:
                check = workspace_check(vault.manager)
                if check.level == "block":
                    problem = check.detail
            with vault.lock():
                command(vault.manager)
                snapshot = self.presets.run_locked(revision=revision)
                notice, managed = resource_review(vault, snapshot)
                risk = Risk(len(snapshot.analysis.collisions), len(snapshot.analysis.problems),
                            len(snapshot.warnings) + int(snapshot.damaged), problem,
                            resource_notice=notice, managed_only=managed)
                if not risk.present or risk == approved:
                    # Recheck the client after a potentially long integrity scan.
                    return self.factory(command(vault.manager))
                revision = snapshot.revision
            # A modal dialog must never retain the repository write lock.
            if not confirm(risk):
                raise LaunchError("cancelled")
            approved = risk

    def run(self, notify, confirm):
        def emit(state):
            self.state = state
            notify(state)

        emit(self.state)
        vault = self.presets.repo.vault
        try:
            command(vault.manager)
            with vault.lock(1):
                if pending(vault.root):
                    raise LaunchError("modPending")
                child = self.start(confirm)
                if child is HANDED_OFF:
                    emit(State("handedOff", self.mode, reason="shellOpened"))
                    return
                started = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
                emit(State("running", self.mode, child.pid, started))
                requested = False
                while child.poll() is None:
                    if self.stop.wait(0.15) and not requested:
                        self.stop.clear()
                        if child.poll() is not None:
                            break
                        try:
                            child.terminate()
                            requested = True
                            emit(State("stopping", self.mode, child.pid, started))
                        except OSError:
                            if child.poll() is None:
                                emit(State("running", self.mode, child.pid, started,
                                           reason="stopFailed"))
                code = child.wait()
                result = State("exited", self.mode, child.pid, started, code,
                               "terminated" if requested else ("nonzero" if code else "finishedOk"))
        except LaunchError as error:
            result = State("idle" if str(error) in ("cancelled", "uacCancelled") else "failed",
                           self.mode, reason=str(error))
        except BlockingIOError:
            result = State("failed", self.mode, reason="alreadyRunning")
        except (ValueError, OSError):
            result = State("failed", self.mode, reason="staleLaunch")
        except Exception:
            # Never interpolate exceptions, command lines or child output.
            result = State("failed", self.mode, reason="launchFailed")
        emit(result)


class LaunchThread(QThread):
    changed = Signal(object)
    review = Signal(object)

    def __init__(self, presets, clean):
        super().__init__()
        self.session = Session(presets, clean)
        self.decision = Event()
        self.approved = False

    def confirm(self, risk):
        self.decision.clear()
        self.review.emit(risk)
        self.decision.wait()
        return self.approved

    def answer(self, approved):
        self.approved = approved
        self.decision.set()

    def run(self):
        self.session.run(self.changed.emit, self.confirm)
        state = self.session.state
        level = "error" if state.phase == "failed" else ("warn" if state.reason not in ("finishedOk", "shellOpened") else "info")
        Maintenance(self.session.presets.repo.vault.manager).record(
            state.mode, level, reason=state.reason if level != "info" else "")
