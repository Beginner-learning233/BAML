from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (QWidget, QPushButton, QComboBox, QHBoxLayout,
    QInputDialog, QMenu, QMessageBox, QCheckBox)


class PresetBar(QWidget):
    requested = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.state = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        self.combo.setMinimumWidth(115)
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.activated.connect(self.switch)
        layout.addWidget(self.combo, 1)
        self.manage = QPushButton()
        self.menu = QMenu(self)
        self.manage.setMenu(self.menu)
        layout.addWidget(self.manage)
        self.warning = QPushButton()
        self.warning.setStyleSheet("color: #a74012")
        self.warning.clicked.connect(self.explain)
        self.warning.hide()
        layout.addWidget(self.warning)
        self.only = QCheckBox()
        layout.addWidget(self.only)

    def translate(self, words):
        self.words = words
        self.manage.setText(words["presets"])
        self.only.setText(words["only"])
        self.menu.clear()
        self.actions = {}
        for key in ("create", "copy", "rename", "clear", "delete", "prune", "repair", "refresh"):
            label = {"delete": "deletePreset", "rename": "renamePreset"}.get(key, key)
            action = self.actions[key] = self.menu.addAction(words[label])
            action.triggered.connect(lambda checked=False, k=key: self.command(k))

    def update_state(self, state):
        self.state = state
        self.combo.clear()
        for key, name in state.names.items():
            self.combo.addItem(name, key)
        self.combo.setCurrentIndex(self.combo.findData(state.active))
        self.combo.setToolTip(self.words["orderTip"])
        self.problems = ([self.words["damaged"]] if state.damaged else []) + state.warnings
        self.warning.setVisible(bool(self.problems))
        self.warning.setText(self.words["warn"].format(len(self.problems)))
        self.warning.setToolTip("\n".join(self.problems[:4]))
        for key, action in self.actions.items():
            action.setEnabled(key == "refresh" or (state.damaged == (key == "repair")
                              and (key != "delete" or len(state.names) > 1)))

    def lock(self, busy):
        self.manage.setEnabled(not busy)
        self.combo.setEnabled(not busy and bool(self.state) and not self.state.damaged)

    def explain(self):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("BAML")
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText("\n".join(self.problems[:5]))
        if len(self.problems) > 5:
            dialog.setDetailedText("\n".join(self.problems))
        dialog.exec()

    def switch(self, row):
        key = self.combo.itemData(row)
        self.combo.setCurrentIndex(self.combo.findData(self.state.active))
        if key != self.state.active:
            self.requested.emit("switch", key)

    def command(self, key):
        if key == "refresh":
            self.requested.emit("load", None)
            return
        if not self.state:
            return
        label = self.actions[key].text()
        value = None
        if key in ("create", "rename", "copy"):
            initial = self.combo.currentText() if key != "create" else ""
            if key == "copy":
                initial += " (2)"
            value, accepted = QInputDialog.getText(self, label, self.words["name"], text=initial)
            if not accepted:
                return
        else:
            prompt = self.words["recoverAsk"] if key == "repair" else self.words["ask"].format(label)
            if QMessageBox.question(self, label, prompt, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) != QMessageBox.Yes:
                return
        self.requested.emit(key, value)
