from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from folderpilot.core import change_filename, preview, skip_move
from folderpilot.duplicates import scan_duplicates
from folderpilot.execution import undo
from folderpilot.history import History
from folderpilot.resolution import Decision
from folderpilot.unified import apply_unified

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from folderpilot.duplicate_gui import DuplicateDialog
    from folderpilot.gui import Window
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


class UnifiedFixtures:
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / 'files'
        self.root.mkdir()
        self.history = History(base / 'history.db')
        for name, data in (('keeper.txt', b'same'), ('copy.txt', b'same'), ('001.txt', b'other content')):
            (self.root / name).write_bytes(data)

    def snapshot(self):
        return {path.name: sha256(path.read_bytes()).hexdigest() for path in self.root.iterdir() if path.is_file()}


class UnifiedTests(UnifiedFixtures, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.original = self.snapshot()
        self.plan = preview(self.root)
        index = next(i for i, m in enumerate(self.plan.moves) if m.source == '001.txt')
        self.plan = change_filename(self.plan, index, 'Meaningful.txt')
        self.report = scan_duplicates(self.root)

    def test_one_batch_preserves_keeper_and_undo_restores_content(self):
        outcome = apply_unified(self.plan, self.report, [Decision('review', Path('keeper.txt'))],
                                self.history, confirmed=True)
        self.assertFalse(outcome.issues)
        rows = {row['source']: row for row in self.history.rows(outcome.batch)}
        self.assertEqual(set(rows), {'001.txt', 'copy.txt'})
        self.assertEqual(rows['001.txt']['name'], 'Meaningful.txt')
        self.assertIn('.folderpilot-review-', rows['copy.txt']['category'])
        self.assertEqual(self.snapshot(), {'keeper.txt': self.original['keeper.txt']})
        for name, row in rows.items():
            destination = self.root / row['category'] / row['name']
            self.assertEqual(sha256(destination.read_bytes()).hexdigest(), self.original[name])
        self.assertEqual([row['state'] for row in undo(outcome.batch, self.history)], ['undone', 'undone'])
        self.assertEqual(self.snapshot(), self.original)

    def test_requires_joint_confirmation(self):
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            apply_unified(self.plan, self.report, [Decision('review', Path('keeper.txt'))], self.history)
        self.assertEqual(self.history.rows(), [])
        self.assertEqual(self.snapshot(), self.original)

    def test_manual_skip_cannot_be_overridden_by_duplicate_choice(self):
        copy_index = next(i for i, m in enumerate(self.plan.moves) if m.source == 'copy.txt')
        skipped = skip_move(self.plan, copy_index)
        with self.assertRaisesRegex(ValueError, 'excluded'):
            apply_unified(skipped, self.report, [Decision('trash', Path('keeper.txt'))],
                          self.history, confirmed=True)
        self.assertEqual(self.history.rows(), [])
        self.assertEqual(self.snapshot(), self.original)

    def test_duplicate_scan_cannot_substitute_new_files_into_old_plan(self):
        for name in ('keeper.txt', 'copy.txt'):
            (self.root / name).write_bytes(b'new duplicate content')
        report = scan_duplicates(self.root)
        with self.assertRaisesRegex(ValueError, 'changed between analysis'):
            apply_unified(self.plan, report, [Decision('review', Path('keeper.txt'))],
                          self.history, confirmed=True)
        self.assertEqual(self.history.rows(), [])
        self.assertTrue((self.root / '001.txt').is_file())

    def test_stale_group_leaves_both_copies_in_place(self):
        (self.root / 'keeper.txt').write_bytes(b'changed after confirmation preview')
        outcome = apply_unified(self.plan, self.report, [Decision('review', Path('keeper.txt'))],
                                self.history, confirmed=True)
        self.assertTrue(outcome.issues)
        self.assertEqual([row['source'] for row in self.history.rows(outcome.batch)], ['001.txt'])
        self.assertEqual((self.root / 'keeper.txt').read_bytes(), b'changed after confirmation preview')
        self.assertEqual((self.root / 'copy.txt').read_bytes(), b'same')

    def test_keep_all_allows_ordinary_organization(self):
        outcome = apply_unified(self.plan, self.report, [Decision()], self.history, confirmed=True)
        rows = self.history.rows(outcome.batch)
        self.assertEqual({row['source'] for row in rows}, set(self.original))
        for row in rows:
            self.assertEqual(row['state'], 'moved')
            self.assertFalse(row['category'].startswith('.folderpilot-review-'))


@unittest.skipIf(QApplication is None, 'PySide6 not installed')
class UnifiedGuiTests(UnifiedFixtures, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_staged_choices_take_one_confirmation_for_both_engines(self):
        original = self.snapshot()
        window = Window(self.history.path)
        self.addCleanup(window.close)
        window.selected_root = str(self.root)
        window.organize_smart()

        def choose_review(dialog):
            action, keeper = dialog.editors[0]
            action.setCurrentIndex(action.findData('review'))
            keeper.setCurrentIndex(keeper.findText('keeper.txt'))
            QTimer.singleShot(0, dialog.apply_decisions)
            return original_exec(dialog)

        original_exec = DuplicateDialog.exec
        with patch.object(DuplicateDialog, 'exec', choose_review):
            window.review_smart_duplicates()
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.history.rows(), [])
        self.assertIn('1 to Review Folder', window.status.text())
        copy_row = next(i for i, m in enumerate(window.plan.moves) if m.source == 'copy.txt')
        window.table.setCurrentCell(copy_row, 0)
        self.assertFalse(window.rename.isEnabled())
        self.assertFalse(window.skip.isEnabled())

        with patch('folderpilot.gui.confirm', return_value=False) as confirm:
            window.apply_plan()
            confirm.assert_called_once()
        self.assertEqual(self.snapshot(), original)

        with patch('folderpilot.gui.confirm', return_value=True) as confirm, \
             patch.object(QMessageBox, 'information'):
            window.apply_plan()
            confirm.assert_called_once()
        rows = self.history.rows()
        self.assertEqual({row['source'] for row in rows}, {'001.txt', 'copy.txt'})
        self.assertEqual(len({row['batch'] for row in rows}), 1)
        self.assertEqual(self.snapshot(), {'keeper.txt': original['keeper.txt']})
