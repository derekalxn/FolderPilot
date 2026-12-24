"""Cancellable scanning and explicit duplicate resolution."""
from pathlib import Path
from threading import Event

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QCheckBox, QProgressBar, QTreeWidget, QTreeWidgetItem, QPlainTextEdit, QComboBox, QMessageBox,
    QGridLayout, QStackedWidget, QWidget)

from .labels import count
from .duplicates import scan_duplicates, ScanCancelled
from .resolution import Decision, recommend, resolve

LABELS = [("Keep All", "keep_all"), ("Review Folder", "review"), ("Trash", "trash")]


class ResolutionWorker(QThread):
    def __init__(self, report, decisions, history, parent=None):
        super().__init__(parent)
        self.report, self.decisions, self.history = report, decisions, history
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = resolve(self.report, self.decisions, self.history, confirmed=True)
        except Exception as exc:
            self.error = str(exc)


class ScanWorker(QThread):
    def __init__(self, root, recursive, parent=None):
        super().__init__(parent)
        self.root = root
        self.recursive = recursive
        self.cancelled = Event()
        self.report = None
        self.error = None

    def run(self):
        try:
            self.report = scan_duplicates(self.root, recursive=self.recursive,
                                          cancelled=self.cancelled.is_set)
        except ScanCancelled:
            self.error = 'Scan cancelled. No files changed.'
        except Exception as exc:
            self.error = str(exc)


class DuplicateDialog(QDialog):
    def __init__(self, root, history, parent=None, report=None, staged=None):
        super().__init__(parent)
        self.root = root
        self.history = history
        self.worker = None
        self.report = None
        self.editors = []
        self.changed = False
        self.staged = staged
        self.setWindowTitle('FolderPilot · Duplicate Finder')
        self.resize(1050, 600)
        layout = QVBoxLayout(self)
        title = QLabel('Find exact duplicates')
        title.setStyleSheet('font-size: 22px; font-weight: 600;')
        layout.addWidget(title)
        path = QLabel(str(root))
        path.setTextFormat(Qt.TextFormat.PlainText)
        path.setWordWrap(True)
        layout.addWidget(path)
        self.recursive = QCheckBox('Include visible subfolders (except dotted folders)')
        layout.addWidget(self.recursive)
        self.status = QLabel('Read-only scan. No files will be moved or deleted.')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Duplicate group / relative path', 'Size (bytes)', 'Action', 'Copy to retain'])
        self.tree.setColumnWidth(0, 360)
        self.tree.setColumnWidth(2, 145)
        self.tree.setAccessibleName('Duplicate groups')
        self.tree.currentItemChanged.connect(self.show_choices)
        layout.addWidget(self.tree, 1)
        # Widgets placed inside a tree are missing from Qt's accessibility tree.
        self.choices = QStackedWidget()
        self.choices.hide()
        layout.addWidget(self.choices)
        self.warnings = QPlainTextEdit()
        self.warnings.setReadOnly(True)
        self.warnings.setMaximumHeight(110)
        self.warnings.hide()
        layout.addWidget(self.warnings)
        controls = QHBoxLayout()
        self.start = QPushButton('Scan for duplicates')
        self.start.clicked.connect(self.start_scan)
        controls.addWidget(self.start)
        self.bulk = QComboBox()
        self.bulk.addItem('Set all groups…', None)
        for label, value in LABELS:
            self.bulk.addItem(label, value)
        self.bulk.currentIndexChanged.connect(self.set_bulk)
        self.bulk.setEnabled(False)
        controls.addWidget(self.bulk)
        controls.addStretch()
        self.apply_button = QPushButton('Apply decisions…')
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply_decisions)
        controls.addWidget(self.apply_button)
        self.close_button = QPushButton('Close')
        self.close_button.clicked.connect(self.reject)
        controls.addWidget(self.close_button)
        layout.addLayout(controls)
        self.recursive.toggled.connect(self.invalidate_scan)
        if report is not None:
            self.display_report(report)
        if staged is not None:
            self.start.hide()
            self.recursive.hide()
            self.setWindowTitle('FolderPilot · Review duplicates')
            title.setText('Review duplicate groups')
            explanation = QLabel('Keep All leaves every copy in the organization plan. For Review Folder or Trash, '
                                 'choose an original to leave in place. Review Folder supports Undo; restore Trash '
                                 'copies from macOS Trash. Return to the plan and approve it to apply any choice.')
            explanation.setWordWrap(True)
            layout.insertWidget(2, explanation)
            self.apply_button.setText('Use choices in preview')
            self.close_button.setText('Cancel')
            for (action, keeper), decision in zip(self.editors, staged):
                action.setCurrentIndex(action.findData(decision.action))
                if decision.keeper is not None:
                    keeper.setCurrentIndex(keeper.findData(str(decision.keeper)))
            self.update_apply()

    def invalidate_scan(self, *_):
        self.report = None
        self.clear_groups()
        self.warnings.hide()
        self.bulk.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.status.setText("Scan again after changing the scope.")

    def start_scan(self):
        if self.worker is not None:
            return
        self.report = None
        self.apply_button.setEnabled(False)
        self.bulk.setEnabled(False)
        self.clear_groups()
        self.warnings.clear()
        self.warnings.hide()
        self.status.setText('Scanning and hashing candidate files…')
        self.progress.show()
        self.start.setEnabled(False)
        self.recursive.setEnabled(False)
        self.close_button.setText('Cancel scan')
        self.worker = ScanWorker(self.root, self.recursive.isChecked(), self)
        self.worker.finished.connect(self.scan_finished)
        self.worker.start()

    def cancel_scan(self):
        if isinstance(self.worker, ScanWorker):
            self.worker.cancelled.set()
            self.status.setText('Cancelling scan…')
            self.close_button.setEnabled(False)

    def reject(self):
        if self.worker is not None:
            self.cancel_scan()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            self.cancel_scan()
            event.ignore()
        else:
            super().closeEvent(event)

    def scan_finished(self):
        worker = self.worker
        if worker is None:
            return
        worker.wait()
        self.worker = None
        self.progress.hide()
        self.start.setEnabled(True)
        self.recursive.setEnabled(True)
        self.close_button.setEnabled(True)
        self.close_button.setText('Close')
        report = worker.report
        if worker.cancelled.is_set():
            self.status.setText('Scan cancelled. No files changed.')
        elif worker.error:
            self.status.setText(f'Scan failed: {worker.error}')
        elif report is not None:
            self.display_report(report)
        worker.deleteLater()

    def display_report(self, report):
        self.clear_groups()
        self.report = report
        for i, group in enumerate(report.groups, 1):
            item = QTreeWidgetItem(self.tree, [f'Group {i} · {len(group.files)} identical files', f'{group.size:,} each'])
            item.setToolTip(0, f'SHA-256: {group.sha256}')
            for path in group.files:
                child = QTreeWidgetItem(item, [str(path), f'{group.size:,}'])
                child.setToolTip(0, str(path))
            action = QComboBox()
            for label, value in LABELS:
                action.addItem(label, value)
            keeper = QComboBox()
            for path in group.files:
                keeper.addItem(str(path), str(path))
            keeper.setCurrentIndex(group.files.index(recommend(group)))
            for editor, name in ((action, f'Action for group {i}'), (keeper, f'Copy to retain for group {i}')):
                editor.setAccessibleName(name)
                # On macOS Qt reports the current value as a combo box's name.
                editor.setAccessibleDescription(name)
            page = QWidget()
            grid = QGridLayout(page)
            grid.setContentsMargins(0, 0, 0, 0)
            for column, (text, editor) in enumerate(((f'Action for group {i}', action), ('Copy to retain', keeper))):
                label = QLabel(text)
                label.setBuddy(editor)
                grid.addWidget(label, 0, column)
                grid.addWidget(editor, 1, column)
            grid.setColumnStretch(1, 1)
            self.choices.addWidget(page)
            self.editors.append((action, keeper))
            for editor in (action, keeper):
                editor.currentIndexChanged.connect(
                    lambda _, group_item=item, a=action, k=keeper: self.show_decision(group_item, a, k))
            self.show_decision(item, action, keeper)
            action.currentIndexChanged.connect(self.update_apply)
            item.setExpanded(True)
        if self.editors:
            self.choices.show()
            previous = self.tree
            for editor in (editor for pair in self.editors for editor in pair):
                QWidget.setTabOrder(previous, editor)
                previous = editor
            QWidget.setTabOrder(previous, self.bulk)
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.bulk.setEnabled(bool(self.editors))
        self.status.setText(f'{count(len(report.groups), "duplicate group")} · {count(report.redundant_bytes, "potential redundant logical byte")}\n'
                            f'{count(report.files_scanned, "unique file")} · {report.files_hashed} hashed · '
                            f'{count(report.hardlinks_skipped, "hardlink alias", "hardlink aliases")} · {report.excluded_entries} excluded · '
                            f'{count(len(report.issues), "warning")}. Snapshot only; physical savings may differ.')
        if report.issues:
            self.warnings.setPlainText('\n'.join(report.issues))
            self.warnings.show()

    def clear_groups(self):
        self.tree.clear()
        self.editors = []
        self.choices.hide()
        while self.choices.count():
            page = self.choices.widget(0)
            self.choices.removeWidget(page)
            page.deleteLater()

    def show_choices(self, item, _previous=None):
        if item is not None:
            self.choices.setCurrentIndex(self.tree.indexOfTopLevelItem(item.parent() or item))

    def show_decision(self, item, action, keeper):
        active = action.currentData() != 'keep_all'
        keeper.setEnabled(active)
        item.setText(2, action.currentText())
        item.setText(3, keeper.currentText() if active else 'All copies')

    def set_bulk(self, index):
        value = self.bulk.itemData(index)
        if value is not None:
            for action, _ in self.editors:
                action.setCurrentIndex(action.findData(value))
            self.bulk.setCurrentIndex(0)

    def update_apply(self, *_):
        self.apply_button.setEnabled(self.worker is None and
                                     (self.staged is not None or any(a.currentData() != 'keep_all' for a, _ in self.editors)))

    def apply_decisions(self):
        if self.worker is not None or self.report is None:
            return
        decisions = tuple(Decision(action.currentData(), Path(value) if (value := keeper.currentData()) is not None else None)
                          for action, keeper in self.editors)
        if self.staged is not None:
            self.staged = decisions
            self.accept()
            return
        lines = []
        for group, decision in zip(self.report.groups, decisions):
            if decision.action == 'keep_all':
                continue
            lines.append(f'{decision.action.upper()} — retain {decision.keeper}')
            lines.extend(f'  Move: {p}' for p in group.files if p != decision.keeper)
        if not lines:
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle('Confirm duplicate resolution')
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        redundant = sum(len(g.files) - 1 for g, d in zip(self.report.groups, decisions) if d.action != 'keep_all')
        dialog.setText(f'Move {count(redundant, "redundant copy", "redundant copies")}? Expand details to inspect paths. Matches compare data bytes, not tags or resource forks. Review copies support Undo. Trash copies must be recovered manually from system Trash; staged filenames may differ. No permanent deletion.')
        dialog.setDetailedText('\n'.join(lines))
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        if dialog.exec() != QMessageBox.StandardButton.Yes:
            return
        self.changed = True
        self.start.setEnabled(False)
        self.recursive.setEnabled(False)
        self.tree.setEnabled(False)
        self.choices.setEnabled(False)
        self.bulk.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.close_button.setEnabled(False)
        self.progress.show()
        self.status.setText('Revalidating and moving approved copies…')
        self.worker = ResolutionWorker(self.report, decisions, self.history, self)
        self.worker.finished.connect(self.resolution_finished)
        self.worker.start()

    def resolution_finished(self):
        worker = self.worker
        worker.wait()
        self.worker = None
        self.report = None
        self.clear_groups()
        self.tree.setEnabled(True)
        self.choices.setEnabled(True)
        self.progress.hide()
        self.start.setEnabled(True)
        self.recursive.setEnabled(True)
        self.close_button.setEnabled(True)
        self.warnings.clear()
        if worker.error:
            self.status.setText(f'Resolution stopped: {worker.error}. Inspect History before retrying.')
        else:
            result = worker.result
            rows = self.history.rows(result.batch) if result.batch else []
            reviewed = sum(r['state'] == 'moved' for r in rows)
            trashed = sum(r['state'] == 'trashed' for r in rows)
            self.status.setText(f'{reviewed} in review · {trashed} in Trash · {count(len(result.issues), "warning")}. Scan again for updated results. See History for Undo and review paths.')
            if result.issues:
                self.warnings.setPlainText('\n'.join(result.issues))
                self.warnings.show()
        worker.deleteLater()
