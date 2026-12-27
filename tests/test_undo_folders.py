"""Undo removes only empty folders that the same batch created."""
import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from folderpilot import execution
from folderpilot.core import change_destination, preview
from folderpilot.duplicates import scan_duplicates
from folderpilot.history import History
from folderpilot.labels import folder_summary
from folderpilot.resolution import Decision, resolve


class UndoFolderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / 'files'
        self.root.mkdir()
        (self.root / 'notes.txt').write_text('synthetic notes')
        self.history = History(self.base / 'history.sqlite3')

    def apply_to(self, destination, batch='batch'):
        plan = change_destination(preview(self.root), 0, destination)
        return execution.apply(plan, self.history, batch=batch)

    def states(self, batch='batch'):
        return {row['path']: row['state'] for row in self.history.directories(batch)}

    def folders(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob('*') if p.is_dir())

    def test_undo_removes_nested_folders_created_by_the_batch(self):
        self.apply_to('School/Mathematics')
        self.assertEqual(self.states(), {'School': 'created', 'School/Mathematics': 'created'})
        self.assertEqual(execution.undo('batch', self.history)[0]['state'], 'undone')
        self.assertEqual(self.folders(), [])
        self.assertEqual((self.root / 'notes.txt').read_text(), 'synthetic notes')
        self.assertEqual(set(self.states().values()), {'removed'})

    def test_undoing_an_older_batch_first_explains_the_order(self):
        self.apply_to('School', batch='older')
        inner = change_destination(preview(self.root / 'School'), 0, 'Math')
        execution.apply(inner, self.history, batch='newer')
        row = execution.undo('older', self.history)[0]
        self.assertEqual(row['state'], 'undo_failed')
        self.assertIn('undo that batch first', row['detail'])
        self.assertTrue((self.root / 'School/Math/notes.txt').exists())
        execution.undo('newer', self.history)
        self.assertEqual(execution.undo('older', self.history)[0]['state'], 'undone')
        self.assertEqual((self.root / 'notes.txt').read_text(), 'synthetic notes')

    def test_existing_empty_folders_are_never_removed(self):
        (self.root / 'School').mkdir()
        (self.root / 'Unrelated').mkdir()
        self.apply_to('School/Mathematics')
        execution.undo('batch', self.history)
        self.assertEqual(self.folders(), ['School', 'Unrelated'])

    def test_folders_with_any_content_stay(self):
        self.apply_to('School/Mathematics')
        (self.root / 'School' / '.DS_Store').write_bytes(b'finder')
        execution.undo('batch', self.history)
        self.assertEqual(self.folders(), ['School'])
        self.assertEqual((self.root / 'School' / '.DS_Store').read_bytes(), b'finder')
        self.assertEqual(self.states(), {'School': 'created', 'School/Mathematics': 'removed'})

    def test_replaced_folder_is_not_removed(self):
        self.apply_to('School')
        (self.root / 'School').rename(self.root / 'Renamed')
        (self.root / 'Renamed' / 'notes.txt').rename(self.base / 'notes.txt')
        (self.root / 'School').mkdir()
        execution.undo('batch', self.history)
        self.assertEqual(self.folders(), ['Renamed', 'School'])

    def test_symlink_in_place_of_a_folder_is_not_followed(self):
        self.apply_to('School/Mathematics')
        outside = self.base / 'outside'
        (outside / 'Mathematics').mkdir(parents=True)
        execution_undo = execution._undo_move

        def swap(*args):
            execution_undo(*args)
            (self.root / 'School').rename(self.base / 'moved')
            (self.root / 'School').symlink_to(outside)
        with patch.object(execution, '_undo_move', side_effect=swap):
            execution.undo('batch', self.history)
        self.assertTrue((outside / 'Mathematics').is_dir())
        self.assertTrue((self.root / 'School').is_symlink())

    def test_failed_undo_keeps_its_folder_for_a_retry(self):
        self.apply_to('School')
        moved = self.root / 'School' / 'notes.txt'
        moved.rename(self.base / 'elsewhere.txt')
        self.assertEqual(execution.undo('batch', self.history)[0]['state'], 'undo_failed')
        self.assertEqual(self.folders(), ['School'])

    def test_removal_error_does_not_fail_undo(self):
        self.apply_to('School')
        with patch.object(execution.os, 'rmdir', side_effect=PermissionError(errno.EACCES, 'denied')):
            self.assertEqual(execution.undo('batch', self.history)[0]['state'], 'undone')
        self.assertEqual(self.folders(), ['School'])
        self.assertEqual(self.states(), {'School': 'created'})

    def test_batches_without_folder_records_leave_folders_alone(self):
        self.apply_to('School')
        with self.history.connect() as db:
            db.execute('DELETE FROM directories')
        execution.undo('batch', self.history)
        self.assertEqual(self.folders(), ['School'])

    def resolve_duplicates(self, action, backend=None):
        (self.root / 'copy.txt').write_text('synthetic notes')
        report = scan_duplicates(self.root)
        return resolve(report, [Decision(action, Path('notes.txt'))], self.history,
                       confirmed=True, trash_backend=backend, batch='batch')

    def test_review_folder_is_removed_after_its_copies_return(self):
        self.resolve_duplicates('review')
        execution.undo('batch', self.history)
        self.assertEqual(self.folders(), [])
        self.assertTrue((self.root / 'copy.txt').exists())

    def test_uncertain_trash_keeps_the_review_folder(self):
        def backend(path):
            os.rename(path, self.base / 'trashed.txt')
            raise OSError('unknown result')
        self.resolve_duplicates('trash', backend)
        self.assertEqual(execution.undo('batch', self.history)[0]['state'], 'trash_uncertain')
        self.assertEqual(len(self.folders()), 1)

    def test_summary_reports_removed_and_kept_folders(self):
        self.apply_to('School/Mathematics')
        (self.root / 'School' / '.DS_Store').write_bytes(b'finder')
        execution.undo('batch', self.history)
        self.assertEqual(folder_summary(self.history.directories('batch')),
                         'Removed 1 empty folder created by this batch. '
                         'Kept 1 folder that is not empty, changed or still needed.')
        self.assertEqual(folder_summary([]), '')


if __name__ == '__main__':
    unittest.main()
