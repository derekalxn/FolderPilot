"""Regressions from the December 27 review, on disposable files only."""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from folderpilot import execution
from folderpilot.core import change_destination, preview, signature
from folderpilot.history import History
from folderpilot.smart import read_excerpt


class Interrupted(BaseException):
    """Skip normal exception handling as a process interruption would."""


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / 'files'
        self.root.mkdir()
        self.history = History(self.base / 'history.sqlite3')

    def add(self, name, data=b'sample'):
        path = self.root / name
        path.write_bytes(data)
        return path

    def states(self):
        return {row['source']: row['state'] for row in self.history.rows()}

    def touch_metadata(self, path):
        """Change only the inode change time, as a Finder tag does."""
        before = path.stat()
        mode = stat.S_IMODE(before.st_mode)
        path.chmod(mode ^ stat.S_IXUSR)
        path.chmod(mode)
        after = path.stat()
        self.assertNotEqual(before.st_ctime_ns, after.st_ctime_ns)
        self.assertEqual(signature(before), signature(after))

    # Metadata changes

    def test_metadata_change_after_preview_does_not_block_apply(self):
        source = self.add('notes.txt')
        plan = preview(self.root)
        self.touch_metadata(source)
        execution.apply(plan, self.history)
        self.assertEqual(self.states(), {'notes.txt': 'moved'})

    def test_metadata_change_after_move_does_not_block_undo(self):
        source = self.add('notes.txt')
        batch = execution.apply(preview(self.root), self.history)
        self.touch_metadata(self.root / 'Documents/notes.txt')
        execution.undo(batch, self.history)
        self.assertEqual(self.states(), {'notes.txt': 'undone'})
        self.assertEqual(source.read_bytes(), b'sample')

    def test_edited_file_still_blocks_apply_and_undo(self):
        source = self.add('notes.txt')
        plan = preview(self.root)
        source.write_bytes(b'edited text')
        execution.apply(plan, self.history)
        self.assertEqual(self.states(), {'notes.txt': 'failed'})
        batch = execution.apply(preview(self.root), self.history)
        moved = self.root / 'Documents/notes.txt'
        moved.write_bytes(b'edited again, later')
        execution.undo(batch, self.history)
        self.assertEqual(self.history.rows(batch)[0]['state'], 'undo_failed')
        self.assertEqual(moved.read_bytes(), b'edited again, later')

    # New folders that differ only in letter case

    def test_new_folders_differing_in_case_share_one_spelling(self):
        self.add('a.txt'); self.add('b.csv')
        folders = {'a.txt': 'School/Math', 'b.csv': 'school/Chemistry'}
        plan = preview(self.root, adviser=lambda root, name, *rest: (folders[name], name, 'test'))
        self.assertEqual([m.category for m in plan.moves], ['School/Math', 'School/Chemistry'])
        batch = execution.apply(plan, self.history)
        self.assertEqual(self.states(), {'a.txt': 'moved', 'b.csv': 'moved'})
        execution.undo(batch, self.history)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['a.txt', 'b.csv'])

    def test_edited_destination_joins_the_folder_already_planned(self):
        self.add('a.txt'); self.add('b.csv')
        plan = change_destination(preview(self.root), 1, 'documents')
        self.assertEqual({m.category for m in plan.moves}, {'Documents'})
        execution.apply(plan, self.history)
        self.assertEqual(set(self.states().values()), {'moved'})

    def test_editing_the_first_move_keeps_the_other_moves_spelling(self):
        self.add('a.txt'); self.add('b.csv')
        plan = change_destination(preview(self.root), 0, 'spreadsheets')
        self.assertEqual({m.category for m in plan.moves}, {'Spreadsheets'})

    # Private history

    def test_new_history_is_private(self):
        path = self.base / 'new' / 'history.sqlite3'
        History(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_existing_history_becomes_private_and_keeps_its_records(self):
        self.add('notes.txt')
        execution.apply(preview(self.root), self.history)
        self.history.path.chmod(0o644)
        self.base.chmod(0o755)
        reopened = History(self.history.path)
        self.assertEqual(stat.S_IMODE(reopened.path.stat().st_mode), 0o600)
        self.assertEqual(len(reopened.rows()), 1)
        # A folder the user chose with --db is not ours to restrict.
        self.assertEqual(stat.S_IMODE(self.base.stat().st_mode), 0o755)

    # Text excerpts

    def excerpt(self, data):
        path = self.add('text.txt', data)
        return read_excerpt(self.root, path.name, signature(path.lstat()))

    def test_accent_split_by_the_read_limit(self):
        self.assertTrue(self.excerpt(b'x' + 'ñ'.encode() * 40000).startswith('xñ'))

    def test_legacy_encoding(self):
        self.assertEqual(self.excerpt('Química y molécula'.encode('cp1252')), 'Química y molécula')

    def test_binary_data_is_not_read_as_text(self):
        with self.assertRaises(UnicodeDecodeError):
            self.excerpt(b'\xff\xfe\x01\x02\x03binary')

    # Early interruption

    def interrupt_before_prepare(self):
        with patch.object(History, 'prepare', side_effect=Interrupted()):
            with self.assertRaises(Interrupted):
                execution.apply(preview(self.root), self.history, batch='early')

    def test_interruption_before_the_move_is_closed(self):
        source = self.add('notes.txt')
        self.interrupt_before_prepare()
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.states(), {'notes.txt': 'failed'})
        self.assertEqual(source.read_bytes(), b'sample')

    def test_early_interruption_stays_open_when_the_original_is_missing(self):
        source = self.add('notes.txt')
        self.interrupt_before_prepare()
        source.rename(self.base / 'elsewhere.txt')
        self.assertEqual(execution.recover(self.history), 0)
        self.assertEqual(self.states(), {'notes.txt': 'pending'})


if __name__ == '__main__':
    unittest.main()
