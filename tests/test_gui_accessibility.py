"""Keyboard, accessibility, layout and wording checks on real Qt widgets."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QAccessible
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton
    from folderpilot import gui
    from folderpilot.duplicate_gui import DuplicateDialog
    from folderpilot.duplicates import scan_duplicates
    from folderpilot.resolution import Decision
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


def accessible_names(interface, role):
    names = []
    for i in range(interface.childCount()):
        child = interface.child(i)
        if child is not None and child.isValid():
            if child.role() == role and not child.state().invisible:
                names.append(child.text(QAccessible.Text.Name) + ' ' +
                             child.text(QAccessible.Text.Description))
            names.extend(accessible_names(child, role))
    return names


@unittest.skipIf(QApplication is None, 'PySide6 not installed')
class GuiAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / 'files'; self.root.mkdir()
        for pair in ('one', 'two'):
            for suffix in 'ab':
                (self.root / f'{pair}_{suffix}.txt').write_text(f'identical {pair}{pair}')
        self.window = gui.Window(base / 'history.sqlite3')
        self.addCleanup(self.window.close)
        self.window.selected_root = str(self.root)

    def dialog(self):
        report = scan_duplicates(self.root)
        dialog = DuplicateDialog(self.root, self.window.history, self.window, report=report,
                                 staged=tuple(Decision() for _ in report.groups))
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def action(self, text):
        for menu in self.window.menus.actions():
            for action in menu.menu().actions():
                if action.text() == text:
                    return action
        self.fail(f'No menu command {text}')

    def test_main_commands_have_menu_shortcuts_that_follow_the_buttons(self):
        apply_action = self.action('Apply changes…')
        self.assertFalse(apply_action.shortcut().isEmpty())
        self.assertFalse(apply_action.isEnabled())
        self.action('Organize my files').trigger()
        self.assertIsNotNone(self.window.plan)
        self.assertTrue(apply_action.isEnabled())
        self.assertFalse(self.action('Edit name…').isEnabled())
        self.window.table.setCurrentCell(0, 0)
        self.assertTrue(self.action('Edit name…').isEnabled())

    def test_menu_apply_still_asks_for_approval(self):
        self.window.organize_smart()
        with patch.object(gui, 'confirm', return_value=False) as question:
            self.action('Apply changes…').trigger()
        question.assert_called_once()
        self.assertEqual(self.window.history.rows(), [])

    def test_command_return_analyzes_and_never_applies(self):
        self.assertEqual(self.action('Organize my files').shortcut().toString(), 'Ctrl+Return')
        self.assertEqual(self.action('Apply changes…').shortcut().toString(), 'Ctrl+Shift+Return')

    def test_shortcuts_are_unique(self):
        keys = [action.shortcut().toString() for menu in self.window.menus.actions()
                for action in menu.menu().actions() if not action.shortcut().isEmpty()]
        self.assertGreaterEqual(len(keys), 6)
        self.assertEqual(len(keys), len(set(keys)))

    def test_tab_reaches_buttons(self):
        hints = self.app.styleHints()
        self.addCleanup(hints.setTabFocusBehavior, hints.tabFocusBehavior())
        gui.enable_keyboard_navigation(self.app)
        self.window.show()
        self.window.activateWindow()
        self.window.instructions.setFocus()
        QTest.keyClick(self.window.instructions, Qt.Key.Key_Tab)
        self.assertIsInstance(self.window.focusWidget(), QPushButton)

    def test_keyboard_focus_is_visible_on_every_button_style(self):
        hints = self.app.styleHints()
        self.addCleanup(hints.setTabFocusBehavior, hints.tabFocusBehavior())
        gui.enable_keyboard_navigation(self.app)
        self.window.show()
        self.window.activateWindow()
        # Focus is only drawn in the active window, and macOS may activate it a moment later.
        self.assertTrue(QTest.qWaitForWindowActive(self.window, 5000))
        for button in (self.window.choose, self.window.smart_button, self.window.settings_button):
            self.window.instructions.setFocus()
            self.app.processEvents()
            before = button.grab().toImage()
            button.setFocus()
            self.app.processEvents()
            self.assertNotEqual(button.grab().toImage(), before, button.text())

    def answer(self, *keys):
        """Answer a real confirmation using only key presses."""
        def press():
            box = self.app.activeModalWidget()
            self.assertTrue(box.testOption(QMessageBox.Option.DontUseNativeDialog))
            self.assertEqual(box.defaultButton(), box.button(QMessageBox.StandardButton.No))
            for key in keys:
                QTest.keyClick(box.focusWidget() or box, key)
        QTimer.singleShot(200, press)
        return gui.confirm(self.window, 'Confirm changes', 'Organize 1 file?')

    def test_confirmation_works_from_the_keyboard_and_defaults_to_no(self):
        hints = self.app.styleHints()
        self.addCleanup(hints.setTabFocusBehavior, hints.tabFocusBehavior())
        gui.enable_keyboard_navigation(self.app)
        self.window.show()
        self.assertFalse(self.answer(Qt.Key.Key_Return))
        self.assertFalse(self.answer(Qt.Key.Key_Escape))
        self.assertTrue(self.answer(Qt.Key.Key_Tab, Qt.Key.Key_Space))

    def test_tab_goes_from_groups_to_their_choices(self):
        dialog = self.dialog()
        hints = self.app.styleHints()
        self.addCleanup(hints.setTabFocusBehavior, hints.tabFocusBehavior())
        gui.enable_keyboard_navigation(self.app)
        for index, (action, keeper) in enumerate(dialog.editors):
            action.setCurrentIndex(action.findData('review'))
            dialog.tree.setCurrentItem(dialog.tree.topLevelItem(index))
            dialog.tree.setFocus()
            for expected in (action, keeper, dialog.bulk):
                QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
                self.assertIs(dialog.focusWidget(), expected)

    def test_duplicate_choices_are_named_in_the_accessibility_tree(self):
        dialog = self.dialog()
        names = accessible_names(QAccessible.queryAccessibleInterface(dialog), QAccessible.Role.ComboBox)
        self.assertTrue(any('Action for group 1' in name for name in names), names)
        self.assertTrue(any('Copy to retain for group 1' in name for name in names), names)

    def test_group_selection_shows_its_own_choices(self):
        dialog = self.dialog()
        second = dialog.tree.topLevelItem(1)
        dialog.tree.setCurrentItem(second.child(0))
        action, keeper = dialog.editors[1]
        self.assertTrue(action.isVisible())
        self.assertFalse(dialog.editors[0][0].isVisible())
        action.setCurrentIndex(action.findData('review'))
        keeper.setCurrentIndex(1)
        self.assertEqual(second.text(2), 'Review Folder')
        self.assertEqual(second.text(3), keeper.currentText())
        self.assertEqual(dialog.tree.topLevelItem(0).text(2), 'Keep All')
        self.assertEqual(dialog.tree.topLevelItem(0).text(3), 'All copies')

    def test_rescan_clears_old_choices(self):
        dialog = self.dialog()
        dialog.invalidate_scan()
        self.assertEqual(dialog.editors, [])
        self.assertEqual(dialog.choices.count(), 0)
        self.assertFalse(dialog.choices.isVisible())

    def test_window_fits_a_small_display(self):
        self.window.organize_smart()
        self.window.show()
        self.app.processEvents()
        self.assertLessEqual(self.window.minimumSizeHint().width(), 1000)
        self.window.settings_button.setChecked(True)
        self.app.processEvents()
        self.assertLessEqual(self.window.minimumSizeHint().width(), 1000)
        if self.app.platformName() == 'cocoa':  # other platforms use different font metrics
            self.assertLessEqual(self.window.minimumSizeHint().height(), 740)
        self.window.resize(self.window.minimumSizeHint())
        self.app.processEvents()
        for widget in (self.window.ai_note, self.window.model_name, self.window.vision_enabled):
            self.assertGreaterEqual(widget.height(), widget.minimumSizeHint().height())
            self.assertGreaterEqual(widget.width(), widget.minimumSizeHint().width())

    def test_preview_shows_more_rows_and_whole_paths(self):
        self.window.organize_smart()
        self.window.resize(1100, 700)
        self.window.show()
        self.app.processEvents()
        table = self.window.table
        self.assertGreaterEqual(table.viewport().height() // table.rowHeight(0), 7)
        path = 'School/Mathematics/Mathematics study guide.pdf'
        self.assertGreater(table.columnWidth(1), table.fontMetrics().horizontalAdvance(path) + 12)
        self.assertTrue(table.isColumnHidden(4))

    def test_details_column_appears_when_there_is_a_reason(self):
        self.window.organize_smart()
        self.window.table.setCurrentCell(0, 0)
        self.window.skip_selected()
        self.assertFalse(self.window.table.isColumnHidden(4))

    def test_history_uses_local_time(self):
        old = os.environ.get('TZ')

        def restore():
            os.environ.pop('TZ', None)
            if old is not None:
                os.environ['TZ'] = old
            time.tzset()
        self.addCleanup(restore)
        os.environ['TZ'] = 'America/Mexico_City'
        time.tzset()
        self.assertEqual(gui.local_time('2026-12-23 16:29:32'), '2026-12-23 10:29:32')
        self.assertEqual(gui.local_time('unknown'), 'unknown')

        self.window.organize_smart()
        with patch.object(gui, 'confirm', return_value=True), \
             patch.object(QMessageBox, 'information'):
            self.window.apply_plan()
        with self.window.history.connect() as db:
            db.execute("UPDATE operations SET created='2026-12-23 16:29:32'")
        with patch.object(QInputDialog, 'getItem', return_value=('', False)) as chooser:
            self.window.history_dialog()
        self.assertTrue(chooser.call_args.args[3][0].startswith('2026-12-23 10:29:32'))

    def test_labels_keep_ampersand_and_use_singular(self):
        self.assertEqual(self.window.settings_button.text(), 'Settings && advanced tools…')
        self.assertEqual(gui.count(1, 'copy', 'copies'), '1 copy')
        self.assertEqual(gui.count(0, 'conflict'), '0 conflicts')
        for name in ('two_a.txt', 'two_b.txt'):
            (self.root / name).unlink()
        self.window.organize_smart()
        self.assertIn('1 exact duplicate group.', self.window.smart_summary.text())
        self.assertTrue(self.dialog().status.text().startswith('1 duplicate group ·'))


if __name__ == '__main__':
    unittest.main()
