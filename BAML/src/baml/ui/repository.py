from datetime import datetime
from pathlib import Path
from time import monotonic

from PySide6.QtCore import Qt, QThread, Signal, QUrl
from PySide6.QtGui import QDesktopServices, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLineEdit, QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QLabel, QPlainTextEdit, QProgressBar, QMessageBox, QFileDialog, QInputDialog,
    QDialog, QDialogButtonBox, QFormLayout, QCheckBox)

from ..mods.manager import Repository
from ..mods.pc import eligible, export_pc
from ..mods import mika
from ..storage.maintenance import Maintenance
from ..config.privacy import sensitive
from ..config.presets import Presets
from .preset_bar import PresetBar
from .inspection import DependencyEditor, Inspection


def pretty(size):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


class Job(QThread):
    progress = Signal(str)

    def __init__(self, operation, service, event):
        super().__init__()
        self.operation = operation
        self.service, self.event_code = service, event
        self.result = self.error = None
        self.total = self.last = 0

    def tick(self, count):
        self.total += count
        if monotonic() - self.last > 0.12:
            self.last = monotonic()
            self.progress.emit(pretty(self.total))

    def run(self):
        try:
            self.result = self.operation(self.tick)
        except Exception as exc:
            self.error = type(exc).__name__ if sensitive(str(exc)) else f"{type(exc).__name__}: {exc}"
        if self.event_code:
            warnings = len(getattr(self.result, "warnings", ()))
            analysis = getattr(self.result, "analysis", None)
            if analysis:
                warnings += len(analysis.collisions) + len(analysis.problems)
            self.service.record(self.event_code, "error" if self.error else ("warn" if warnings else "info"),
                                warnings)


class LibraryPage(QWidget):
    working = Signal(bool)
    columns = ("state", "name", "count", "size", "status", "analysis", "imported", "version", "notes")

    def __init__(self, manager):
        super().__init__()
        self.repo = Repository(manager)
        self.service = Maintenance(manager)
        self.presets = Presets(self.repo)
        self.controls = PresetBar()
        self.controls.requested.connect(self.change)
        self.controls.only.toggled.connect(self.filter_rows)
        self.working.connect(self.controls.lock)
        self.enabled = set()
        self.busy = False
        self.records = []
        self.reports = {}
        self.buttons = {}
        self.exports = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 10, 24, 18)
        layout.setSpacing(7)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("title")
        top.addWidget(self.title)
        top.addStretch()
        self.inspect = QPushButton()
        self.inspect.setObjectName("inspect")
        self.inspect.setEnabled(False)
        self.inspect.clicked.connect(self.show_analysis)
        top.addWidget(self.inspect)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        self.search.setMinimumWidth(196)
        top.addWidget(self.search)
        layout.addLayout(top)
        self.alert = QLabel()
        self.alert.setWordWrap(True)
        self.alert.setObjectName("alert")
        layout.addWidget(self.alert)
        layout.addWidget(self.controls)
        actions = (("folder", lambda: self.pick(False)), ("zip", lambda: self.pick(True)),
                   ("verify", lambda: self.verify(False)), ("all", lambda: self.verify(True)),
                   ("requires", self.edit_dependencies))
        self.toolbar(layout, actions)
        pc_row = QHBoxLayout()
        self.auto_pc = QCheckBox()
        pc_row.addWidget(self.auto_pc)
        self.working.connect(self.auto_pc.setDisabled)
        for key, handler in (("pcExport", self.adapt), ("pcReveal", self.reveal_export)):
            button = self.buttons[key] = QPushButton()
            button.clicked.connect(handler)
            pc_row.addWidget(button)
        pc_row.addStretch()
        layout.addLayout(pc_row)
        self.plan = None
        row = QHBoxLayout()
        self.actual = QLabel()
        self.actual.setWordWrap(True)
        self.actual.setTextFormat(Qt.PlainText)
        row.addWidget(self.actual, 1)
        for key, handler in (("mRefresh", lambda: self.change("load")),
                             ("mSync", lambda: self.sync_mika(False)),
                             ("mRestore", lambda: self.sync_mika(True))):
            button = self.buttons[key] = QPushButton()
            button.clicked.connect(handler)
            row.addWidget(button)
        layout.addLayout(row)
        self.table = QTableWidget(0, len(self.columns))
        self.empty = QLabel(self.table.viewport())
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setObjectName("emptyLibrary")
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.empty.hide()
        empty_layout = QVBoxLayout(self.table.viewport())
        empty_layout.setContentsMargins(16, 2, 16, 2)
        empty_layout.addWidget(self.empty)
        self.table.setMinimumHeight(110)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(37)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self.selection)
        self.table.doubleClicked.connect(lambda idx: self.edit() if idx.column() else None)
        self.table.itemChanged.connect(self.checked)
        layout.addWidget(self.table, 1)
        self.toolbar(layout, (("open", self.open_folder), ("edit", self.edit),
                              ("delete", self.delete), ("up", lambda: self.move(-1)),
                              ("down", lambda: self.move(1))))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(32)
        self.details.setMaximumHeight(72)
        self.details.setObjectName("libraryDetails")
        layout.addWidget(self.details)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(5)
        self.bar.hide()
        layout.addWidget(self.bar)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        layout.addWidget(self.message)

    def toolbar(self, layout, actions):
        row = QHBoxLayout()
        for key, action in actions:
            button = self.buttons[key] = QPushButton()
            button.setObjectName("save" if key == "folder" else key)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)

    def load(self, words):
        self.w = words
        self.auto_pc.setText(words["pcAuto"])
        self.auto_pc.setToolTip(words["pcHint"])
        self.buttons["pcExport"].setToolTip(words["pcHint"])
        self.controls.translate(words)
        self.title.setText(words["repo"])
        self.inspect.setText(words["inspect"])
        self.search.setPlaceholderText(words["search"])
        self.alert.setText(words["unset"])
        self.alert.setVisible(not self.repo.vault.manager.current.client)
        for key, button in self.buttons.items():
            button.setText(words[key])
        self.table.setHorizontalHeaderLabels([words[k] for k in self.columns])
        for col, width in enumerate((72, 139, 65, 78, 88, 115, 148, 78, 132)):
            self.table.setColumnWidth(col, width)
        self.reports.clear()
        self.search.clear()
        self.change("load")

    def change(self, action, value=None, focus=None, adapt_after=False):
        if self.busy:
            return
        state = self.controls.state
        previous_plan = self.plan
        revision = None if action == "load" or not state else state.revision
        selected = self.current()
        if focus is None and selected:
            focus = selected.id

        result = []
        def display(snapshot):
            self.show_mika(result[0])
            if action in ("load", "switch", "create", "copy", "delete", "repair"):
                self.reports.clear()
            self.controls.update_state(snapshot)
            self.controls.lock(False)
            self.enabled = snapshot.enabled
            count = len(snapshot.analysis.collisions) + len(snapshot.analysis.problems)
            self.inspect.setEnabled(True)
            self.inspect.setText(f'{self.w["inspect"]} ({count})')
            self.buttons["requires"].setText(self.w["repairRules" if snapshot.rule_errors else "requires"])
            self.reports.update(snapshot.reports)
            self.reports = {m.id: self.reports[m.id] for m in snapshot.records
                            if m.id in self.reports}
            self.populate(snapshot.records, focus)
            if (action in ("toggle", "switch") and previous_plan and
                    previous_plan.wanted is True and self.plan.action == "restore"):
                self.sync_mika(True)
                return
            if snapshot.damaged and action == "load":
                self.controls.explain()
            if adapt_after and not snapshot.damaged and self.current() and self.current().id == focus:
                self.adapt()

        event = {"load": "library", "verify": "verify", "dependencies": "rules",
                 "repairRules": "rules"}.get(action, "preset")
        def read(tick):
            snap = self.presets.run(action, value, revision, tick)
            result.append(mika.plan(self.repo.vault, snap))
            return snap
        self.launch(read, display, event)

    def show_mika(self, plan):
        self.plan = plan
        w = self.w
        wanted = w["mUnbound" if plan.wanted is None else "mOn" if plan.wanted else "mOff"]
        status = w[{-1: "mUnknown", 0: "mStock", 4: "mInstalled"}.get(plan.actual, "mPartial")]
        self.actual.setText(w["mState"].format(wanted, status.format(plan.actual)) +
                            (" ⚠" if plan.detail else ""))
        self.actual.setToolTip(plan.detail or w["mTip"])
        self.buttons["mSync"].setText(w["mRevert" if plan.action == "restore" else "mSync"])
        self.buttons["mRestore"].setToolTip(w["mRestoreHint"])

    def sync_mika(self, restore):
        if self.busy or not self.plan or not self.controls.state:
            return
        plan = self.plan
        revision = self.controls.state.revision
        action = "restore" if restore else plan.action
        if not action or (restore and not plan.can_restore):
            return
        ask = self.w["mAskRestore" if action == "restore" else "mAskApply"].format(mika.GAME)
        if QMessageBox.question(self, "BAML", ask, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        self.plan = None
        self.actual.setText(self.w["mRefresh"])

        def done(updated):
            self.show_mika(updated)
            self.selection()
            self.message.setText(self.w["mComplete"])
        self.launch(lambda tick: mika.deploy(self.presets, revision, plan, restore), done)

    def show_analysis(self):
        if self.controls.state:
            Inspection(self, self.controls.state, self.w).exec()

    def edit_dependencies(self):
        state = self.controls.state
        if not state or self.busy:
            return
        if state.rule_errors:
            if QMessageBox.question(self, self.w["repairRules"], self.w["fixAsk"],
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self.change("repairRules")
            return
        mod = self.current()
        if mod:
            dialog = DependencyEditor(self, state, mod, self.w)
            if dialog.exec():
                self.change("dependencies", (mod.id, dialog.targets()))

    def lock_checks(self, busy):
        self.table.blockSignals(True)
        for row, record in enumerate(self.records):
            cell = self.table.item(row, 0)
            report = self.reports.get(record.id)
            if busy or self.controls.state.damaged or (report and not report.ok):
                cell.setFlags(cell.flags() & ~Qt.ItemIsUserCheckable)
            else:
                cell.setFlags(cell.flags() | Qt.ItemIsUserCheckable)
        self.table.blockSignals(False)

    def checked(self, item):
        if item.column() or item.row() < 0:
            return
        key = self.records[item.row()].id
        self.table.blockSignals(True)
        item.setCheckState(Qt.Checked if key in self.enabled else Qt.Unchecked)
        self.table.blockSignals(False)
        if not self.busy and self.controls.state and not self.controls.state.damaged:
            self.change("toggle", key, key)

    def adjacent(self, step):
        m = self.current()
        if not m:
            return None
        start = self.table.selectionModel().selectedRows()[0].row()
        for row in range(start + step, len(self.records) if step > 0 else -1, step):
            key = self.records[row].id
            if not self.table.isRowHidden(row) and (key not in self.reports or self.reports[key].ok):
                return key
        return None

    def move(self, step):
        other = self.adjacent(step)
        if other:
            self.change("move", (self.current().id, other))

    def launch(self, operation, done, event=None):
        if self.busy:
            return
        self.busy = True
        self.lock_checks(True)
        self.working.emit(True)
        self.bar.show()
        self.selection()
        self.message.setText(self.w["busy"])
        self.job = Job(operation, self.service, event)
        self.done = done
        self.job.progress.connect(self.progress)
        self.job.finished.connect(self.finished)
        self.job.start()

    def progress(self, size):
        self.message.setText(self.w["busy"] + "  ·  " + size)

    def finished(self):
        job = self.job
        job.deleteLater()
        self.busy = False
        self.lock_checks(False)
        self.bar.hide()
        self.working.emit(False)
        self.selection()
        if job.error:
            self.message.setText(self.w["failed"])
            QMessageBox.warning(self, "BAML", job.error)
            return
        self.done(job.result)

    def current(self):
        rows = self.table.selectionModel().selectedRows()
        if rows and not self.table.isRowHidden(rows[0].row()):
            return self.records[rows[0].row()]

    def populate(self, records, focus=None):
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.records = records
        self.table.setRowCount(len(records))
        for i, mod in enumerate(records):
            report = self.reports.get(mod.id)
            status = "pending" if not report else ("ok" if report.ok else "issue")
            stamp = datetime.fromisoformat(mod.imported).astimezone().strftime("%Y-%m-%d %H:%M")
            analysis = self.controls.state.analysis
            conflicts = mod.id in analysis.conflicting
            issues = mod.id in analysis.affected
            flag = "noneFound" if mod.id in self.enabled else "skipped"
            if flag == "noneFound" and self.controls.state.rule_errors:
                flag = "partialFlag"
            if conflicts:
                flag = "both" if issues else "conflict"
            elif issues:
                flag = "depFlag"
            fields = [str(i + 1), mod.name, str(mod.count), pretty(mod.size), self.w[status],
                      self.w[flag], stamp,
                      mod.version, mod.notes.replace("\n", " ")]
            for j, text in enumerate(fields):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if j == 0:
                    cell.setCheckState(Qt.Checked if mod.id in self.enabled else Qt.Unchecked)
                    cell.setToolTip(self.w["orderTip"])
                    if self.controls.state.damaged or (report and not report.ok):
                        cell.setFlags(cell.flags() & ~Qt.ItemIsUserCheckable)
                if j == 5:
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setToolTip(self.w["staticNote"])
                    if conflicts or issues:
                        cell.setBackground(QColor("#fff0d6"))
                        cell.setForeground(QColor("#8c4500"))
                    else:
                        cell.setForeground(QColor("#547084"))
                if j == 4:
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setBackground(QColor({"ok": "#d3f7ed", "issue": "#ffe5d5",
                                               "pending": "#edf2fa"}[status]))
                    cell.setForeground(QColor({"ok": "#00614b", "issue": "#973900",
                                               "pending": "#536581"}[status]))
                self.table.setItem(i, j, cell)
        self.table.blockSignals(False)
        self.filter_rows()
        for i, mod in enumerate(records):
            if mod.id == focus and not self.table.isRowHidden(i):
                self.table.selectRow(i)
        self.selection()
        self.message.setText(self.w["enabledSummary"].format(len(self.enabled), len(records),
                             sum(not r.ok for r in self.reports.values())))

    def filter_rows(self):
        query = self.search.text().casefold().strip()
        for i, m in enumerate(self.records):
            hidden = self.controls.only.isChecked() and m.id not in self.enabled
            self.table.setRowHidden(i, hidden or query not in f"{m.name} {m.version} {m.notes}".casefold())
        if not self.current():
            self.table.clearSelection()
            for i in range(len(self.records)):
                if not self.table.isRowHidden(i):
                    self.table.selectRow(i)
                    break
        self.selection()

    def selection(self):
        m = self.current()
        for key, button in self.buttons.items():
            available = key in ("folder", "zip") or (bool(self.records) if key == "all" else bool(m))
            if key == "mRefresh":
                available = True
            if key == "mSync":
                available = self.plan and self.plan.action
            if key == "mRestore":
                available = self.plan and self.plan.can_restore
            if key == "pcExport":
                available = m and eligible(m)
            if key == "pcReveal":
                available = m and m.id in self.exports and self.exports[m.id][0] == m.hashes
            if key == "requires":
                state = self.controls.state
                available = state and not state.damaged and (state.rule_errors or m)
            if key in ("up", "down"):
                available = (m and self.controls.state and not self.controls.state.damaged
                             and (m.id not in self.reports or self.reports[m.id].ok)
                             and self.adjacent(-1 if key == "up" else 1))
            button.setEnabled(not self.busy and bool(available))
        lines = []
        if m:
            count = len(self.controls.state.requires.get(m.id, []))
            lines.append(f"{m.name}   ·   {self.w['depCount'].format(count)}   ·   {m.source}")
            if m.id in self.exports and self.exports[m.id][0] == m.hashes:
                lines.append(self.w["pcDone"].format(self.exports[m.id][1]))
            elif eligible(m):
                lines.append(self.w["pcHint"])
            result = self.reports.get(m.id)
            if result:
                if result.error:
                    lines.append(result.error)
                for category in ("missing", "changed", "extra"):
                    lines.extend(f"{self.w[category]}  ·  {p}" for p in getattr(result, category))
            if m.notes:
                lines.append(m.notes)
        show_empty = not self.busy and not m and not any(
            not self.table.isRowHidden(i) for i in range(len(self.records)))
        self.empty.setText(self.w["noResults" if self.records else "emptyLibrary"])
        self.empty.setVisible(show_empty)
        self.table.horizontalHeader().setVisible(not show_empty)
        self.table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if show_empty else Qt.ScrollBarAsNeeded)
        self.details.setVisible(not show_empty)
        self.details.setPlainText("\n".join(lines) if m else self.w["noResults" if self.records else "initial"])

    def pick(self, zipped):
        path = (QFileDialog.getOpenFileName(self, self.w["zip"], "", "ZIP (*.zip)")[0]
                if zipped else QFileDialog.getExistingDirectory(self, self.w["folder"]))
        if path:
            self.import_path(Path(path))

    def import_path(self, path):
        self.launch(lambda tick: self.repo.suggest(path), lambda name: self.confirm_import(path, name))

    def confirm_import(self, path, name):
        overwrite = None
        old = next((m for m in self.records if m.name.casefold() == name.casefold()), None)
        if old:
            dialog = QMessageBox(self)
            dialog.setTextFormat(Qt.PlainText)
            dialog.setText(self.w["dup"].format(name))
            rename = dialog.addButton(self.w["rename"], QMessageBox.ActionRole)
            update = dialog.addButton(self.w["replace"], QMessageBox.DestructiveRole)
            dialog.setDefaultButton(dialog.addButton(QMessageBox.Cancel))
            dialog.exec()
            if dialog.clickedButton() == rename:
                name, accepted = QInputDialog.getText(self, self.w["rename"], self.w["name"],
                                                      text=name + " (2)")
                if not accepted:
                    return
            elif dialog.clickedButton() == update:
                overwrite = old.id
            else:
                return
        self.launch(lambda tick: self.repo.add(path, name, overwrite, tick), self.added, "import")

    def added(self, mod):
        self.exports.pop(mod.id, None)
        self.search.clear()
        self.reports.pop(mod.id, None)
        self.controls.only.setChecked(False)
        self.change("load", focus=mod.id, adapt_after=self.auto_pc.isChecked() and eligible(mod))

    def adapt(self):
        mod = self.current()
        if self.busy or not mod or not eligible(mod):
            return

        def ready(path):
            self.exports[mod.id] = (mod.hashes, path)
            self.selection()
            self.message.setText(self.w["pcDone"].format(path))

        self.launch(lambda tick: export_pc(self.repo, mod, tick), ready)
        self.message.setText(self.w["pcWorking"])

    def reveal_export(self):
        mod = self.current()
        if mod and mod.id in self.exports:
            path = self.exports[mod.id][1]
            if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                QMessageBox.warning(self, "BAML", str(path))

    def verify(self, all_items):
        self.change("verify", None if all_items else self.current().id)

    def open_folder(self):
        key = self.current().id

        def reveal(path):
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                QMessageBox.warning(self, "BAML", str(path))

        self.launch(lambda tick: self.repo.folder(key), reveal)

    def edit(self):
        mod = self.current()
        if not mod or self.busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.w["edit"])
        form = QFormLayout(dialog)
        name, version, notes = QLineEdit(mod.name), QLineEdit(mod.version), QPlainTextEdit(mod.notes)
        for key, widget in (("name", name), ("version", version), ("notes", notes)):
            form.addRow(self.w[key], widget)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            args = (mod.id, name.text(), version.text(), notes.toPlainText())
            self.launch(lambda tick: self.repo.edit(*args),
                        lambda updated: self.change("load", focus=updated.id), "edit")

    def delete(self):
        mod = self.current()
        if QMessageBox.question(self, self.w["delete"], self.w["confirm"].format(mod.name),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def removed(_):
            self.reports.pop(mod.id, None)
            self.change("load")

        self.launch(lambda tick: self.repo.delete(mod.id), removed, "remove")
