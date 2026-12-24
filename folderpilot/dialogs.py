"""Shared confirmation dialog."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox


def confirm(parent, title, text):
    """Ask Yes or No, defaulting to No.

    macOS's native alert ignores Tab unless a system-wide setting is on, which
    leaves Yes unreachable from the keyboard. Qt's own dialog does not.
    """
    box = QMessageBox(parent)
    box.setOption(QMessageBox.Option.DontUseNativeDialog)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setEscapeButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes
