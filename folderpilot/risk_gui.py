"""Let the user decide, file by file, whether a risky move may happen."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QAbstractItemView)

from .labels import count


class RiskDialog(QDialog):
    """Nothing is allowed by default. Accepting stores the choice in the plan; it moves no files."""

    def __init__(self, moves, parent=None):
        super().__init__(parent)
        self.moves = tuple(moves)
        self.setWindowTitle('Risky moves')
        self.resize(860, 440)
        layout = QVBoxLayout(self)
        heading = QLabel(f'{count(len(self.moves), "file")} could cause a problem if moved')
        heading.setObjectName('sectionTitle')
        layout.addWidget(heading)
        intro = QLabel('Files without a check mark stay where they are. Check the ones you still want to move. '
                       'You approve the whole plan afterwards.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.table = QTableWidget(len(self.moves), 3)
        self.table.setAccessibleName('Risky moves')
        self.table.setHorizontalHeaderLabels(['Move this file', 'Destination', 'Why it is risky'])
        self.table.verticalHeader().hide()
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for i, move in enumerate(self.moves):
            choice = QTableWidgetItem(move.source)
            choice.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            choice.setCheckState(Qt.CheckState.Checked if move.risk_allowed else Qt.CheckState.Unchecked)
            for j, item in enumerate((choice, QTableWidgetItem(f'{move.category}/{move.name}'), QTableWidgetItem(move.risk))):
                item.setToolTip(item.text())
                self.table.setItem(i, j, item)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(0, 210)
        self.table.setColumnWidth(1, 190)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        buttons = QHBoxLayout()
        self.keep_all = QPushButton('Keep all in place')
        self.keep_all.clicked.connect(lambda: self.check_all(False))
        self.allow_all = QPushButton('Check all')
        self.allow_all.clicked.connect(lambda: self.check_all(True))
        buttons.addWidget(self.keep_all)
        buttons.addWidget(self.allow_all)
        buttons.addStretch()
        cancel = QPushButton('Cancel')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton('Save choices')
        self.save.setObjectName('primary')
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)

    def check_all(self, allowed):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(Qt.CheckState.Checked if allowed else Qt.CheckState.Unchecked)

    def allowed(self):
        return tuple(move.source for i, move in enumerate(self.moves)
                     if self.table.item(i, 0).checkState() == Qt.CheckState.Checked)
