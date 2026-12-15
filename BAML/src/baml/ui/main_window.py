from dataclasses import replace
import json
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import (QWidget, QLabel, QLineEdit, QComboBox, QPushButton,
    QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox, QFrame, QStackedWidget)
from .repository import LibraryPage
from .launch_bar import LaunchBar
from .workspace import WorkspacePanel
from .maintenance import MaintenancePanel
from ..config.privacy import sensitive
from .. import __version__
from ..storage.path_guard import check_client, check_game

from ..runtime import LAYOUT

RES = LAYOUT.assets / "resources"


class Window(QWidget):
    def __init__(self, manager):
        super().__init__()
        self.manager = manager
        self.setWindowTitle("BAML   /   Blue Archive Mod Launcher")
        self.resize(970, 740)
        self.setMinimumSize(680, 570)
        self.setStyleSheet((RES / "themes/light.qss").read_text("utf-8"))
        self.translations = {code: json.loads((RES / f"locales/{code}.json").read_text("utf-8"))
                             for code in ("zh_CN", "en_US")}
        self.labels = {}
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        settings = QWidget()
        self.pages.addWidget(settings)
        self.library = LibraryPage(manager)
        self.pages.addWidget(self.library)
        outer = QVBoxLayout(settings)
        outer.setContentsMargins(28, 4, 28, 8)
        outer.setSpacing(6)
        header = QHBoxLayout()
        brand = QLabel("BAML")
        brand.setObjectName("brand")
        header.addWidget(brand)
        version = QLabel("v" + __version__)
        version.setObjectName("version")
        header.addWidget(version)
        header.addStretch()
        self.maint_button = QPushButton()
        self.maint_button.clicked.connect(self.open_maintenance)
        header.addWidget(self.maint_button)
        header.setContentsMargins(28, 16, 28, 8)
        self.check_button = QPushButton()
        self.check_button.clicked.connect(self.open_checks)
        header.addWidget(self.check_button)
        self.switch = QPushButton()
        self.switch.clicked.connect(self.navigate)
        header.addWidget(self.switch)
        self.library.working.connect(self.switch.setDisabled)
        shell.addLayout(header)
        shell.addWidget(self.pages)
        self.launcher = LaunchBar(self.library.presets, lambda: self.draft() != manager.current)
        shell.addWidget(self.launcher)
        self.library.working.connect(self.launcher.block)
        self.launcher.active.connect(self.session_lock)
        self.panel = WorkspacePanel(self, self.library.presets)
        self.maintenance = MaintenancePanel(self, manager)
        self.maintenance.working.connect(self.session_lock)
        self.maintenance.working.connect(self.launcher.block)
        self.maintenance.working.connect(self.panel.setDisabled)
        for signal in (self.panel.working, self.library.working, self.launcher.active):
            signal.connect(self.maintenance.setDisabled)
            signal.connect(self.maint_button.setDisabled)
        self.panel.working.connect(self.session_lock)
        self.panel.working.connect(self.launcher.block)
        self.library.working.connect(self.check_button.setDisabled)
        self.library.working.connect(self.panel.setDisabled)
        self.launcher.active.connect(self.panel.setDisabled)
        for key in ("title", "intro"):
            self.labels[key] = QLabel()
            self.labels[key].setWordWrap(True)
            self.labels[key].setObjectName(key)
            outer.addWidget(self.labels[key])
        card = QFrame()
        card.setObjectName("card")
        outer.addWidget(card)
        box = QVBoxLayout(card)
        box.setContentsMargins(22, 10, 22, 10)
        box.setSpacing(5)
        self.game_dir = QLineEdit()
        self.game_dir.setClearButtonEnabled(True)
        self.game_status = QLabel()
        self.game_status.setObjectName("clientBadge")
        self.client = QLineEdit()
        self.client.setClearButtonEnabled(True)
        self.arguments = QLineEdit()
        self.arguments.setEchoMode(QLineEdit.Password)
        self.arguments.setClearButtonEnabled(True)
        self.language = QComboBox()
        self.language.addItem("简体中文", "zh_CN")
        self.language.addItem("English", "en_US")
        self.status = QLabel()
        self.status.setObjectName("clientBadge")
        for key, widget in (("gameDir", self.game_dir), ("client", self.client), ("args", self.arguments),
                            ("language", self.language)):
            row = QHBoxLayout()
            self.labels[key] = QLabel()
            row.addWidget(self.labels[key])
            row.addStretch()
            if key == "client":
                row.addWidget(self.status)
            elif key == "gameDir":
                row.addWidget(self.game_status)
            box.addLayout(row)
            field = QHBoxLayout()
            field.addWidget(widget)
            if key == "client":
                self.labels["browse"] = QPushButton()
                self.labels["browse"].clicked.connect(self.browse)
                field.addWidget(self.labels["browse"])
            if key == "gameDir":
                self.labels["browseGame"] = QPushButton()
                self.labels["browseGame"].clicked.connect(self.browse_game)
                field.addWidget(self.labels["browseGame"])
            box.addLayout(field)
        self.labels["data"] = QLabel()
        box.addWidget(self.labels["data"])
        path = QLabel(str(manager.file.root))
        path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        path.setObjectName("path")
        box.addWidget(path)
        outer.addStretch()
        actions = QHBoxLayout()
        self.notice = QLabel()
        actions.addWidget(self.notice)
        actions.addStretch()
        for key, fn in (("reset", self.reset), ("save", self.save)):
            button = self.labels[key] = QPushButton()
            button.setObjectName(key)
            button.clicked.connect(fn)
            actions.addWidget(button)
        outer.addLayout(actions)
        self.client.textChanged.connect(self.refresh)
        self.game_dir.textChanged.connect(self.refresh)
        self.arguments.textChanged.connect(self.refresh)
        self.language.currentIndexChanged.connect(self.refresh)
        self.reset()
        if manager.current.geometry:
            self.restoreGeometry(QByteArray.fromHex(manager.current.geometry.encode()))

    def open_maintenance(self):
        if self.maintenance.busy:
            self.maintenance.show()
            self.maintenance.raise_()
            return
        if not (self.library.busy or self.panel.busy or self.launcher.worker):
            self.maintenance.open_panel(self.words)

    def open_checks(self):
        if self.maintenance.busy:
            return
        if self.panel.busy:
            self.panel.show()
            self.panel.raise_()
            return
        if self.launcher.worker or self.library.busy:
            return
        self.panel.open_panel(self.words)

    def session_lock(self, active):
        self.check_button.setDisabled(self.launcher.worker is not None or self.maintenance.busy)
        self.switch.setDisabled(active)
        self.pages.widget(0).setDisabled(active)
        if self.library.controls.state:
            self.library.busy = active
            self.library.controls.lock(active)
            self.library.lock_checks(active)
            self.library.selection()
            if not active and self.launcher.refresh_after_restore:
                self.launcher.refresh_after_restore = False
                if self.pages.currentIndex():
                    self.library.change("load")

    def navigate(self):
        if self.maintenance.busy or self.panel.busy or self.launcher.worker or self.library.busy:
            return
        if self.pages.currentIndex():
            self.pages.setCurrentIndex(0)
            self.switch.setText(self.words["repo"])
        elif (self.draft().client != self.manager.current.client or
              self.draft().game_dir != self.manager.current.game_dir):
            QMessageBox.warning(self, "BAML", self.words["clientFirst"])
        else:
            self.switch.setText(self.words["title"])
            self.pages.setCurrentIndex(1)
            self.library.load(self.words)

    def draft(self):
        return replace(self.manager.current, client=self.client.text().strip().strip('"'),
                       game_dir=self.game_dir.text().strip().strip('"'),
                       language=self.language.currentData(), arguments=self.arguments.text())

    def refresh(self):
        draft = self.draft()
        self.words = words = self.translations[draft.language]
        self.launcher.translate(words)
        self.maint_button.setText(words["maintenance"])
        if self.maintenance.isVisible() and self.maintenance.words != words:
            self.maintenance.translate(words)
        if self.panel.isVisible() and self.panel.words != words:
            self.panel.translate(words)
        self.check_button.setText(words["checkTitle"])
        self.switch.setText(words['repo'])
        for key, widget in self.labels.items():
            widget.setText(words[key])
        self.game_dir.setPlaceholderText(words["gameHint"])
        try:
            check_game(self.manager.file.root, draft.game_dir)
            game_state = "valid" if draft.game_dir else "gameEmpty"
        except (ValueError, OSError):
            game_state = "invalid"
        self.game_status.setText(words[game_state])
        self.game_status.setProperty("state", game_state)
        self.game_status.style().unpolish(self.game_status)
        self.game_status.style().polish(self.game_status)
        self.client.setPlaceholderText(words["hint"])
        self.arguments.setPlaceholderText(words["optional"])
        try:
            check_client(self.manager.file.root, draft.client)
            state = "valid" if draft.client else "empty"
        except (OSError, ValueError):
            state = "invalid"
        self.status.setText(words[state])
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        dirty = draft != self.manager.current
        self.labels["reset"].setEnabled(dirty)
        self.notice.setText(words["dirty"] if dirty else "")

    def reset(self):
        value = self.manager.current
        self.game_dir.setText(value.game_dir)
        self.client.setText(value.client)
        self.arguments.setText(value.arguments)
        self.language.setCurrentIndex(self.language.findData(value.language))
        self.refresh()

    def browse_game(self):
        path = QFileDialog.getExistingDirectory(self, self.words["gameDir"], self.game_dir.text())
        if path:
            self.game_dir.setText(str(Path(path)))

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, self.words["client"], "", "EXE (*.exe)")
        if path:
            self.client.setText(str(Path(path)))

    def save(self, discard=False):
        value = self.manager.current if discard else self.draft()
        if value.arguments != self.manager.current.arguments and sensitive(value.arguments):
            QMessageBox.warning(self, "BAML", self.words["privateArgs"])
            return False
        value = replace(value, geometry=bytes(self.saveGeometry().toHex()).decode())
        try:
            self.manager.save(value)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "BAML", str(error))
            return False
        self.reset()
        self.notice.setText(self.words["saved"])
        return True

    def closeEvent(self, event):
        if self.maintenance.busy:
            self.launcher.detail.setText(self.words["wait"])
            event.ignore()
            return
        if self.panel.busy:
            self.launcher.detail.setText(self.words["wait"])
            event.ignore()
            return
        if self.launcher.worker:
            self.launcher.detail.setText(self.words["liveClose"])
            event.ignore()
            return
        if self.library.busy:
            self.library.message.setText(self.words["wait"])
            event.ignore()
            return
        discard = False
        if self.draft() != self.manager.current:
            answer = QMessageBox.question(self, "BAML", self.words["question"],
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer == QMessageBox.Cancel:
                event.ignore()
                return
            discard = answer == QMessageBox.Discard
        if not self.save(discard):
            exit_now = QMessageBox.question(self, "BAML",
                self.words["exitAnyway"],
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if exit_now != QMessageBox.Yes:
                event.ignore()