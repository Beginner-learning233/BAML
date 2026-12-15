"""Read-only analysis view and a separate UUID declaration editor."""
from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PySide6.QtWidgets import (QLabel, QVBoxLayout, QHBoxLayout, QLineEdit, QDialog,
    QDialogButtonBox, QListWidget, QListWidgetItem, QComboBox, QTableView,
    QHeaderView, QAbstractItemView, QPlainTextEdit)


def paragraph(text):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class DependencyEditor(QDialog):
    def __init__(self, parent, state, mod, words):
        super().__init__(parent)
        self.setWindowTitle(words["requires"] + "  ·  " + mod.name)
        self.resize(540, 400)
        layout = QVBoxLayout(self)
        layout.addWidget(paragraph(words["depHelp"]))
        self.list = QListWidget()
        layout.addWidget(self.list)
        current = state.requires.get(mod.id, [])
        choices = {m.id: m.name for m in state.records if m.id != mod.id}
        for key in current:
            choices.setdefault(key, mod.name if key == mod.id else words["depMissing"])
        for key, name in choices.items():
            item = QListWidgetItem(f"{name}    ·    {key}", self.list)
            item.setData(Qt.UserRole, key)
            item.setCheckState(Qt.Checked if key in current else Qt.Unchecked)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def targets(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]


class Findings(QAbstractTableModel):
    def __init__(self, state, words):
        super().__init__()
        self.words = words
        self.labels = {m.id: f"#{i} {m.name}" for i, m in enumerate(state.records, 1)}
        self.sources = (state.analysis.collisions, state.analysis.problems)
        self.rows = []
        self.headers = [words[k] for k in ("reason", "relative", "participants")]

    def filter(self, group, text):
        query = text.casefold().strip()
        matches = []
        for i, source in enumerate(self.sources, 1):
            if group and group != i:
                continue
            for row in source:
                if (not query or query in row.path or any(
                        query in key or query in self.labels.get(key, "").casefold()
                        for key in row.packages)):
                    matches.append(row)
        self.beginResetModel()
        self.rows = matches
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 3

    def headerData(self, section, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]

    def data(self, index, role):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        row = self.rows[index.row()]
        if index.column() == 0:
            return self.words[row.kind]
        if index.column() == 1:
            return row.path or "—"
        names = [self.labels.get(key, key) for key in row.packages]
        if role == Qt.ToolTipRole:
            return "\n".join(f"{name}  ·  {key}" for name, key in zip(names, row.packages))
        if row.kind == "depCycle":
            return "  ·  ".join(names)
        if row.path:
            return f"({len(names)})  " + "  →  ".join(names)
        return names[0] + "  " + self.words["needs"] + "  " + names[1]


class Inspection(QDialog):
    def __init__(self, parent, state, words):
        super().__init__(parent)
        self.setWindowTitle(words["inspect"] + "  ·  " + state.names[state.active])
        self.resize(910, 530)
        layout = QVBoxLayout(self)
        result = state.analysis
        summary = paragraph(words["totals"].format(len(result.collisions), len(result.conflicting),
                                                  len(result.problems), len(result.affected)))
        summary.setObjectName("brand")
        layout.addWidget(summary)
        layout.addWidget(paragraph(words["staticNote"]))
        if state.rule_errors or state.damaged:
            layout.addWidget(paragraph(words["partial"]))
        row = QHBoxLayout()
        self.group = QComboBox()
        self.group.addItems([words[k] for k in ("allFindings", "conflict", "depIssue")])
        row.addWidget(self.group)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(words["findIssue"])
        row.addWidget(self.search)
        layout.addLayout(row)
        self.table = QTableView()
        self.model = Findings(state, words)
        self.table.setModel(self.model)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setColumnWidth(0, 175)
        self.table.setColumnWidth(1, 285)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self.table)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setMaximumHeight(86)
        layout.addWidget(self.info)
        self.table.selectionModel().currentRowChanged.connect(self.describe)
        self.search.textChanged.connect(self.refresh)
        self.group.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.model.filter(self.group.currentIndex(), self.search.text())
        if self.model.rows:
            self.table.selectRow(0)
            self.describe(self.model.index(0, 0))
        else:
            self.info.setPlainText(self.model.words["noFindings"])

    def describe(self, index):
        if index.isValid():
            row = index.row()
            self.info.setPlainText("   ·   ".join(self.model.index(row, col).data() for col in range(3)))
