"""Personal rule editor. Saving rules never moves any files."""
from pathlib import Path
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QPushButton,
    QLineEdit, QComboBox, QCheckBox, QSpinBox, QFileDialog, QMessageBox, QDialogButtonBox)
from .dialogs import confirm
from .rules import Rule, KINDS, ACTIONS
from .organization import CATEGORIES


class RuleEditor(QDialog):
    def __init__(self, rule, root, parent=None):
        super().__init__(parent)
        self.rule = rule
        self.setWindowTitle('Edit personal rule' if rule.id else 'New personal rule')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Rules are local. Lower priority numbers run first.'))
        form = QFormLayout()
        self.label = QLineEdit(rule.label)
        self.kind = QComboBox(); self.kind.addItems(KINDS); self.kind.setCurrentText(rule.kind)
        self.pattern = QLineEdit(rule.pattern)
        self.action = QComboBox(); self.action.addItems(ACTIONS); self.action.setCurrentText(rule.action)
        self.destination = QLineEdit(rule.destination); self.destination.setPlaceholderText('Projects/Nautilus')
        self.scope = QLineEdit(rule.scope); self.scope.setPlaceholderText('Blank = all selected folders')
        scope_bar = QHBoxLayout(); scope_bar.addWidget(self.scope)
        choose = QPushButton('Choose…'); choose.clicked.connect(self.choose_scope); scope_bar.addWidget(choose)
        if root:
            current = QPushButton('Current'); current.clicked.connect(lambda: self.scope.setText(str(root))); scope_bar.addWidget(current)
        self.priority = QSpinBox(); self.priority.setRange(0,999999); self.priority.setValue(rule.priority)
        self.enabled = QCheckBox('Enabled'); self.enabled.setChecked(rule.enabled)
        for label, widget in [('Rule name',self.label),('Match type',self.kind),('Pattern',self.pattern),('Action',self.action),('Destination',self.destination)]:
            form.addRow(label,widget)
        form.addRow('Folder scope',scope_bar); form.addRow('Priority',self.priority); form.addRow('',self.enabled)
        layout.addLayout(form)
        self.help = QLabel(); self.help.setWordWrap(True); layout.addWidget(self.help)
        self.kind.currentTextChanged.connect(self.update_help); self.action.currentTextChanged.connect(self.update_help); self.update_help()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate); buttons.rejected.connect(self.reject); layout.addWidget(buttons)

    def choose_scope(self):
        folder = QFileDialog.getExistingDirectory(self,'Rule applies only to this folder',self.scope.text())
        if folder: self.scope.setText(folder)

    def update_help(self, *_):
        self.destination.setEnabled(self.action.currentText() == 'route')
        self.help.setText({'extension':'One extension, e.g. pdf or .psd.', 'project_name':'Whole words in the filename, e.g. Moss Studio.', 'name_contains':'Case-insensitive text in the filename, e.g. Nautilus.', 'category':'Categories: '+', '.join((*CATEGORIES,'Other'))}[self.kind.currentText()])

    def validate(self):
        try:
            self.rule = Rule(self.label.text(), self.kind.currentText(), self.pattern.text(),
                             self.action.currentText(), self.destination.text(), self.scope.text(),
                             self.priority.value(), self.enabled.isChecked(), self.rule.id).normalized()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self,'Invalid rule',str(exc)); return
        self.accept()


class RulesDialog(QDialog):
    def __init__(self, store, root=None, parent=None):
        super().__init__(parent)
        self.store, self.root, self.changed = store, root, False
        self.setWindowTitle('Personal rules'); self.resize(980,440)
        layout = QVBoxLayout(self)
        label = QLabel('Folder-specific rules run before global rules. First match wins; lower priority runs first. Saving does not move files.'); label.setWordWrap(True); layout.addWidget(label)
        self.table = QTableWidget(0,7)
        self.table.setHorizontalHeaderLabels(['Enabled','Priority','Name','Match','Action / destination','Scope','ID'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        bar = QHBoxLayout()
        for text, handler in [('New rule…',self.add),('Edit…',self.edit),('Delete…',self.delete),('Close',self.accept)]:
            button = QPushButton(text); button.clicked.connect(handler); bar.addWidget(button)
        layout.addLayout(bar); self.refresh()

    def refresh(self):
        self.rules = self.store.list(); self.table.setRowCount(len(self.rules))
        for i,r in enumerate(self.rules):
            for j,value in enumerate(('Yes' if r.enabled else 'No',str(r.priority),r.label,f'{r.kind}: {r.pattern}',r.destination if r.action=='route' else 'Skip',r.scope or 'All folders',str(r.id))):
                item=QTableWidgetItem(value); item.setToolTip(value); self.table.setItem(i,j,item)

    def modify(self, rule):
        editor = RuleEditor(rule,self.root,self)
        if editor.exec():
            try:
                self.store.save(editor.rule); self.changed=True; self.refresh()
            except Exception as exc: QMessageBox.warning(self,'Personal rules',str(exc))

    def add(self): self.modify(Rule('', 'name_contains', ''))
    def edit(self):
        i=self.table.currentRow()
        if i>=0: self.modify(self.rules[i])
    def delete(self):
        i=self.table.currentRow()
        if i>=0 and confirm(self,'Delete rule',f'Delete rule {self.rules[i].label}? Files will not change.'):
            try:
                self.store.delete(self.rules[i].id); self.changed=True; self.refresh()
            except Exception as exc: QMessageBox.warning(self,'Personal rules',str(exc))
