from collections import deque
from datetime import datetime

import sys
from PySide6.QtCore import Qt, Signal, QProcess
from ..runtime import LAYOUT
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QVBoxLayout, QPushButton,
                               QLabel, QMessageBox, QPlainTextEdit, QDialog)
from ..launcher.process import LaunchThread, State
from ..launcher.automatic import AutoThread
from ..mods import deployment as dep


class LaunchBar(QFrame):
    active = Signal(bool)

    def __init__(self, presets, dirty):
        super().__init__()
        self.setObjectName("launchBar")
        self.presets = presets
        self.dirty = dirty
        self.worker = None
        self.blocked = False
        self.refresh_after_restore = False
        self.auto_status = ""
        self.state = State()
        self.events = deque(maxlen=80)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 8, 24, 10)
        layout.setSpacing(5)
        row = QHBoxLayout()
        self.phase = QLabel()
        self.phase.setObjectName("sessionPhase")
        row.addWidget(self.phase)
        row.addStretch()
        self.bami = QPushButton()
        self.bami.setVisible(not getattr(sys, "frozen", False))
        self.bami.clicked.connect(lambda: self.isolate(preview=True))
        tools = QHBoxLayout()
        tools.addWidget(self.bami)
        self.offline = QPushButton()
        self.offline.setVisible(not getattr(sys, "frozen", False))
        self.offline.clicked.connect(self.isolate)
        tools.addWidget(self.offline)
        tools.addStretch()
        self.auto = QPushButton()
        self.auto.setObjectName("modStart")
        self.auto.clicked.connect(self.start_auto)
        self.end_wait = QPushButton()
        self.end_wait.clicked.connect(self.cancel_wait)
        tools.addWidget(self.end_wait)
        tools.addWidget(self.auto)
        self.buttons = {}
        for key, handler in (("history", self.history), ("stop", self.stop),
                             ("clean", lambda: self.start(True)), ("normal", lambda: self.start(False))):
            button = self.buttons[key] = QPushButton()
            button.setObjectName(key)
            button.clicked.connect(handler)
            row.addWidget(button)
        layout.addLayout(row)
        layout.addLayout(tools)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.detail)

    def translate(self, words):
        self.words = words
        self.bami.setText(words["bami"])
        self.offline.setText(words["offlineTest"])
        self.offline.setToolTip(words["offlineTip"])
        for key, button in self.buttons.items():
            button.setText(words[key])
        self.buttons["clean"].setToolTip(words["cleanTip"])
        self.buttons["normal"].setToolTip(words["normalTip"])
        self.render()

    def describe(self, state):
        parts = []
        if state.mode:
            parts.append(self.words[state.mode + "Mode"])
        if state.pid is not None:
            parts += [f"PID {state.pid}", state.started]
        if state.exit_code is not None:
            parts.append(self.words["exitCode"].format(state.exit_code))
        if state.reason:
            parts.append(self.words[state.reason])
        return "   ·   ".join(parts) or self.words["sessionHint"]

    def render(self):
        try:
            recovery = dep.pending(self.presets.repo.vault.root)
        except (ValueError, OSError):
            recovery = True
        self.auto.setText(self.words["modRecover" if recovery else "modStart"])
        self.auto.setEnabled(self.worker is None and not self.blocked)
        self.end_wait.setText(self.words["modEndWait"])
        self.end_wait.setVisible(isinstance(self.worker, AutoThread) and not self.worker.recovery)
        self.bami.setEnabled(self.worker is None and not self.blocked)
        self.offline.setEnabled(self.worker is None and not self.blocked)
        self.phase.setText(self.words[self.state.phase])
        self.phase.setProperty("state", self.state.phase)
        self.phase.style().unpolish(self.phase)
        self.phase.style().polish(self.phase)
        self.detail.setText(self.describe(self.state))
        for key in ("normal", "clean"):
            self.buttons[key].setEnabled(self.worker is None and not self.blocked and not recovery)
        if recovery and self.worker is None:
            self.detail.setText(self.words["modPending"])
        elif self.auto_status:
            self.detail.setText(self.words[self.auto_status])
            if isinstance(self.worker, AutoThread):
                self.phase.setText(self.words["modStart"])
        self.buttons["stop"].setEnabled(isinstance(self.worker, LaunchThread) and self.state.phase == "running")
        self.buttons["history"].setEnabled(bool(self.events))

    def block(self, busy):
        self.blocked = busy
        self.render()

    def update_state(self, state):
        self.state = state
        self.events.append((datetime.now().strftime("%H:%M:%S"), state))
        self.render()

    def start_auto(self):
        if self.worker is not None or self.blocked:
            return
        if self.dirty():
            QMessageBox.warning(self, "BAML", self.words["saveFirst"])
            return
        vault = self.presets.repo.vault
        revision = None
        try:
            recovery = dep.pending(vault.root)
            if recovery:
                text = self.words["modRecoverAsk"]
            else:
                snap = self.presets.run()
                revision = snap.revision
                codes = dep.enabled(snap)
                choice = ", ".join(dep.LABELS[c] for c in sorted(codes))
                text = self.words["modAsk"].format(choice or self.words["modStock"])
            text += "\n\n" + vault.manager.current.game_dir
        except Exception as exc:
            QMessageBox.warning(self, "BAML", str(exc))
            return
        box = QMessageBox(QMessageBox.Warning, self.auto.text(), text,
                          QMessageBox.Yes | QMessageBox.No, self)
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        worker = self.worker = AutoThread(self.presets, recovery, revision)
        worker.progress.connect(self.auto_progress)
        worker.finished.connect(self.auto_done)
        self.active.emit(True)
        self.render()
        self.auto_progress("modRestoring" if recovery else "modDeploying")
        worker.start()

    def auto_progress(self, key):
        self.auto_status = key
        self.phase.setText(self.words["modStart"])
        self.detail.setText(self.words[key])
        self.end_wait.setEnabled(key=="modWaiting")

    def cancel_wait(self):
        if isinstance(self.worker, AutoThread):
            self.worker.cancel.set()
            self.end_wait.setEnabled(False)

    def auto_done(self):
        result, error = self.worker.result, self.worker.error
        self.auto_status = result
        self.state = State("failed" if error else "idle")
        self.refresh_after_restore = True
        self.release()
        self.phase.setText(self.words["failed" if error else "idle"])
        self.detail.setText(self.words[result])
        if error:
            message = QMessageBox(self)
            message.setWindowTitle("BAML")
            message.setTextFormat(Qt.PlainText)
            message.setIcon(QMessageBox.Warning)
            message.setText(self.words[result] + "\n" + self.words.get(error,error))
            message.exec()

    def isolate(self, checked=False, *, preview=False):
        if self.worker is not None or self.blocked:
            return
        if self.dirty():
            QMessageBox.warning(self, "BAML", self.words["saveFirst"])
            return
        self.auto_status = ""
        proc = self.worker = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        self.progress_text = ""
        proc.readyReadStandardOutput.connect(self.read_progress)
        proc.finished.connect(self.isolation_done)
        proc.errorOccurred.connect(self.isolation_error)
        self.active.emit(True)
        self.render()
        self.phase.setText(self.bami.text() if preview else self.offline.text())
        self.detail.setText(self.offline.toolTip())
        script = "bami.py" if preview else "isolated.py"
        proc.start(sys.executable, ["-I", "-B", "-X", "utf8", str(LAYOUT.program/script)])

    def read_progress(self):
        self.progress_text += bytes(self.worker.readAllStandardOutput()).decode("utf8", "replace")
        self.detail.setText(self.progress_text.strip().split("\n")[-1])

    def isolation_error(self, error):
        if error == QProcess.FailedToStart:
            self.progress_text = self.worker.errorString()
            self.isolation_done(-1)

    def isolation_done(self, code, status=QProcess.NormalExit):
        self.read_progress()
        self.release()
        message = QMessageBox(self)
        message.setWindowTitle(self.offline.text())
        message.setTextFormat(Qt.PlainText)
        message.setIcon(QMessageBox.Information if code == 0 and status == QProcess.NormalExit else QMessageBox.Warning)
        message.setText(self.progress_text.strip() or "Offline worker failed")
        message.exec()

    def start(self, clean):
        if self.worker is not None or self.blocked:
            return
        if self.dirty():
            QMessageBox.warning(self, "BAML", self.words["saveFirst"])
            return
        self.auto_status = ""
        worker = self.worker = LaunchThread(self.presets, clean)
        worker.changed.connect(self.update_state)
        worker.review.connect(self.review)
        worker.finished.connect(self.release)
        self.active.emit(True)
        self.render()
        worker.start()

    def review(self, risk):
        if risk.restore_count:
            message = self.words["cleanRestoreAsk"].format(risk.restore_count)
            answer = QMessageBox.question(self, self.words["clean"], message,
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            self.refresh_after_restore = answer == QMessageBox.Yes
            self.worker.answer(answer == QMessageBox.Yes)
            return
        message = self.words["riskAsk"].format(risk.conflicts, risk.dependencies, risk.warnings)
        if risk.managed_only:
            message = self.words["managedOnly"].format(risk.managed_only) + "\n\n" + message
        if risk.resource_notice:
            message = self.words[risk.resource_notice] + "\n\n" + message
        if risk.workspace:
            message = self.words["external"] + " · " + self.words[risk.workspace] + "\n\n" + message
        approved = QMessageBox.question(self, self.words["normal"], message,
                                        QMessageBox.Yes | QMessageBox.No,
                                        QMessageBox.No) == QMessageBox.Yes
        self.worker.answer(approved)

    def stop(self):
        worker = self.worker
        if worker is None or self.state.phase != "running":
            return
        pid = self.state.pid
        answer = QMessageBox.question(self, self.words["stop"], self.words["stopAsk"].format(pid),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if (answer == QMessageBox.Yes and worker is self.worker and
                self.state.phase == "running" and self.state.pid == pid):
            self.buttons["stop"].setDisabled(True)
            worker.session.stop.set()

    def release(self):
        self.worker.deleteLater()
        self.worker = None
        self.active.emit(False)
        self.render()

    def history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.words["history"])
        dialog.resize(650, 340)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText("\n".join(f"{stamp}  {self.words[item.phase]}  {self.describe(item)}"
                                    for stamp, item in reversed(self.events)))
        layout.addWidget(text)
        dialog.exec()
