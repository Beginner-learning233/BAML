"""Non-modal, read-only results. Only the explicit Save button changes settings."""
from dataclasses import replace
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QLabel, QLineEdit, QPushButton, QFileDialog,
    QHBoxLayout, QVBoxLayout, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QMessageBox)

from ..launcher.diagnostics import diagnose
from ..storage.maintenance import Maintenance


class CheckJob(QThread):
    count = Signal(int)

    def __init__(self, presets, external):
        super().__init__()
        self.presets = presets
        self.external = external
        self.results = []
        self.error = ""
        self.last = self.files = 0

    def tick(self, n):
        self.files += n
        if monotonic() - self.last > 0.15:
            self.count.emit(self.files)
            self.last = monotonic()

    def run(self):
        manager = self.presets.repo.vault.manager
        try:
            inventory = None
            if self.external is not None:
                inventory = manager.save(replace(manager.current, external=self.external), self.tick)
            self.results = diagnose(self.presets, self.tick, inventory)
        except FileNotFoundError:
            self.error = "missingExternal"
        except PermissionError:
            self.error = "permissionHelp"
        except (ValueError, OSError):
            self.error = "saveExternalError"
        except Exception:
            self.error = "checkError"
        counts = tuple(sum(r.level == level for r in self.results) for level in ("pass", "warn", "block"))
        level = "error" if self.error or counts[2] else ("warn" if counts[1] else "info")
        Maintenance(manager).record("diagnose", level, counts[1] + counts[2],
                                    None if self.error else counts, reason=self.error)


class WorkspacePanel(QDialog):
    working = Signal(bool)

    def __init__(self, parent, presets):
        super().__init__(parent)
        self.presets = presets
        self.manager = presets.repo.vault.manager
        self.busy = False
        self.worker = None
        self.resize(865, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        self.title = QLabel()
        self.title.setObjectName("brand")
        layout.addWidget(self.title)
        self.help = QLabel()
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setClearButtonEnabled(True)
        row.addWidget(self.path, 1)
        self.choose = QPushButton()
        self.choose.clicked.connect(self.browse)
        row.addWidget(self.choose)
        self.save = QPushButton()
        self.save.setObjectName("save")
        self.save.clicked.connect(lambda: self.start(True))
        row.addWidget(self.save)
        layout.addLayout(row)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("diagnostics")
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 168)
        self.table.setColumnWidth(1, 103)
        layout.addWidget(self.table)
        self.notice = QLabel()
        self.notice.setObjectName("capabilityNotice")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        foot = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        self.refresh = QPushButton()
        self.refresh.clicked.connect(lambda: self.start(False))
        foot.addWidget(self.refresh)
        layout.addLayout(foot)
        self.path.textChanged.connect(self.update_buttons)
        for btn in (self.choose, self.save, self.refresh):
            btn.setAutoDefault(False)

    def translate(self, words):
        self.words = words
        self.setWindowTitle(words["checkTitle"])
        self.title.setText(words["external"])
        self.help.setText(words["externalHelp"])
        self.path.setPlaceholderText(words["externalHint"])
        self.choose.setText(words["browse"])
        self.save.setText(words["saveExternal"])
        self.refresh.setText(words["retryChecks"])
        self.table.setHorizontalHeaderLabels([words[k] for k in ("item", "grade", "advice")])
        self.notice.setText(words["capabilityNote"])
        if hasattr(self, "last_results"):
            self.display(self.last_results)
        self.update_buttons()

    def open_panel(self, words):
        self.translate(words)
        self.path.setText(self.manager.current.external)
        self.path.setCursorPosition(0)
        self.show()
        self.raise_()
        self.start(False)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, self.words["external"], "",
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks)
        if folder:
            self.path.setText(str(Path(folder)))

    def update_buttons(self):
        changed = self.path.text() != self.manager.current.external
        self.save.setEnabled(not self.busy and changed)
        self.refresh.setEnabled(not self.busy and not changed)
        self.choose.setEnabled(not self.busy)
        self.path.setEnabled(not self.busy)
        if changed and not self.busy:
            self.status.setText(self.words["pendingExternal"])

    def start(self, saving=False):
        if self.busy or not self.isEnabled():
            return
        if saving and self.parent().draft() != self.manager.current:
            QMessageBox.warning(self, "BAML", self.words["saveFirst"])
            return
        self.busy = True
        self.update_buttons()
        self.table.setRowCount(0)
        self.status.setText(self.words["checking"])
        self.working.emit(True)
        self.worker = CheckJob(self.presets, self.path.text() if saving else None)
        self.worker.count.connect(self.scanning)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def scanning(self, count):
        self.status.setText(self.words["scanCount"].format(count))

    def finish(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        self.busy = False
        self.working.emit(False)
        self.update_buttons()
        if worker.error:
            self.status.setText(self.words[worker.error])
            return
        self.last_results = worker.results
        self.display(self.last_results)

    def display(self, results):
        self.table.setRowCount(len(results))
        colors = {"pass": ("#daf6ec", "#00634c"), "warn": ("#fff0cf", "#854500"),
                  "block": ("#ffe2df", "#a0241b")}
        for row, result in enumerate(results):
            cells = [self.words[result.subject], self.words[result.level],
                     self.words[result.detail].format(*result.values)]
            for col, value in enumerate(cells):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if col == 1:
                    bg, fg = colors[result.level]
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setBackground(QColor(bg))
                    cell.setForeground(QColor(fg))
                self.table.setItem(row, col, cell)
        self.table.resizeRowsToContents()
        stats = [sum(c.level == k for c in results) for k in ("pass", "warn", "block")]
        self.status.setText(self.words["checkSummary"].format(*stats))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.table.resizeRowsToContents()
