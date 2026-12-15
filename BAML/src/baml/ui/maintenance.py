from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QDialog, QLabel, QPushButton, QComboBox, QVBoxLayout,
    QHBoxLayout, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QMessageBox)

from ..storage.maintenance import Maintenance, LEVELS
from .repository import pretty


class MaintenanceJob(QThread):
    def __init__(self, service, action):
        super().__init__()
        self.service, self.action = service, action
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.service.run(self.action)
        except BlockingIOError:
            self.error = "alreadyRunning"
        except (ValueError, OSError):
            self.error = "maintenanceBlocked"
        except Exception:
            self.error = "checkError"


class MaintenancePanel(QDialog):
    working = Signal(bool)

    def __init__(self, parent, manager):
        super().__init__(parent)
        self.service = Maintenance(manager)
        self.busy = False
        self.data = None
        self.resize(825, 595)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 18)
        box.setSpacing(10)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("brand")
        top.addWidget(self.title, 1)
        self.filter = QComboBox()
        self.filter.currentIndexChanged.connect(self.populate)
        top.addWidget(self.filter)
        box.addLayout(top)
        self.summary = QLabel()
        self.summary.setObjectName("capabilityNotice")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setColumnWidth(0, 192)
        self.table.setColumnWidth(1, 110)
        self.table.setColumnWidth(3, 112)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        box.addWidget(self.table)
        self.help = QLabel()
        self.help.setWordWrap(True)
        box.addWidget(self.help)
        actions = QHBoxLayout()
        self.buttons = {}
        for action in ("view", "folder", "archive", "cache"):
            button = self.buttons[action] = QPushButton()
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, key=action: self.start(key))
            actions.addWidget(button)
        box.addLayout(actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)

    def translate(self, words):
        self.words = words
        self.setWindowTitle(words["maintenance"])
        self.title.setText(words["eventsTitle"])
        self.help.setText(words["retention"])
        for key, button in self.buttons.items():
            button.setText(words["maint_" + key])
        active = self.filter.currentIndex()
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItems([words["log_" + k] for k in ("any", *LEVELS)])
        self.filter.setCurrentIndex(max(active, 0))
        self.filter.blockSignals(False)
        self.table.setHorizontalHeaderLabels([words[k] for k in ("eventTime", "eventLevel",
                                                               "eventType", "eventCount")])
        self.render()

    def open_panel(self, words):
        self.translate(words)
        self.show()
        self.raise_()
        self.start("view")

    def start(self, action):
        if self.busy or not self.isEnabled():
            return
        if action in ("cache", "archive"):
            if QMessageBox.question(self, self.windowTitle(), self.words["confirm_" + action],
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self.busy = True
        self.working.emit(True)
        self.render()
        self.status.setText(self.words["busy"])
        self.worker = MaintenanceJob(self.service, action)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def finish(self):
        job = self.worker
        self.worker = None
        job.deleteLater()
        self.busy = False
        self.working.emit(False)
        self.data = job.result
        self.render()
        if job.error:
            self.status.setText(self.words[job.error])
        elif self.data.folder and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.data.folder))):
            self.status.setText(self.words["maintenanceBlocked"])

    def render(self):
        data = self.data
        for key, button in self.buttons.items():
            allowed = key in ("view", "folder") or (data and
                      (data.archived if key == "archive" else data.cache_bytes))
            button.setEnabled(not self.busy and bool(allowed))
        self.populate()
        if not data:
            self.summary.setText(self.words["noOverview"])
            return
        details = self.words["usage"].format(pretty(data.log_bytes), pretty(data.cache_bytes))
        if data.summary:
            stamp, passed, warnings, blocked = data.summary
            details += "\n" + self.words["lastScan"].format(
                datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M"), passed, warnings, blocked)
        self.summary.setText(details)
        self.status.setText(self.words["cleanStats"].format(data.removed, data.skipped))

    def populate(self):
        self.table.setRowCount(0)
        if not self.data:
            return
        selected = self.filter.currentIndex()
        rows = [row for row in self.data.events if not selected or row[3] == LEVELS[selected - 1]]
        if not rows:
            self.table.setRowCount(1)
            self.table.setSpan(0, 0, 1, 4)
            self.table.setItem(0, 0, QTableWidgetItem(self.words["noEvents"]))
            return
        self.table.clearSpans()
        self.table.setRowCount(len(rows))
        for i, (_, stamp, event, level, count, *reason) in enumerate(rows):
            label = self.words["evt_" + event]
            if reason:
                label += " · " + self.words[reason[0]]
            fields = (datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S"),
                      self.words["log_" + level], label, str(count))
            for j, value in enumerate(fields):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if j == 1:
                    item.setTextAlignment(Qt.AlignCenter)
                    item.setForeground(QColor({"info":"#006950", "warn":"#925000",
                                               "error":"#b22d29"}[level]))
                self.table.setItem(i, j, item)
        self.table.resizeRowsToContents()
