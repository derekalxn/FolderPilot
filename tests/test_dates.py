"""Moving and undoing must leave every date on the file as it was."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from folderpilot.core import preview
from folderpilot.dates import read_added, write_added
from folderpilot.duplicates import scan_duplicates
from folderpilot.execution import apply, recover, undo
from folderpilot.history import History
from folderpilot.resolution import Decision, resolve


@unittest.skipUnless(sys.platform == 'darwin', 'Date Added exists only on macOS')
class DateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'files'
        self.root.mkdir()
        self.history = History(Path(tmp.name) / 'history.sqlite3')
        self.file = self.root / 'report.pdf'
        self.file.write_bytes(b'sample')
        os.utime(self.file, (1.6e9, 1.6e9))
        self.set_added(self.file, (1_650_000_000, 123))

    def parent(self, path):
        fd = os.open(path.parent, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        return fd

    def set_added(self, path, value):
        self.assertTrue(write_added(self.parent(path), path.name, value))

    def dates(self, path):
        s = path.stat()
        return s.st_birthtime, s.st_mtime_ns, read_added(self.parent(path), path.name)

    def test_apply_and_undo_keep_every_date(self):
        before = self.dates(self.file)
        self.assertEqual(before[2], (1_650_000_000, 123))
        batch = apply(preview(self.root), self.history)
        self.assertEqual(self.dates(self.root / 'Documents/report.pdf'), before)
        undo(batch, self.history)
        self.assertEqual(self.dates(self.file), before)

    def test_undo_restores_the_date_recorded_before_the_move(self):
        before = self.dates(self.file)
        batch = apply(preview(self.root), self.history)
        self.set_added(self.root / 'Documents/report.pdf', (int(time.time()), 0))
        undo(batch, self.history)
        self.assertEqual(self.dates(self.file), before)

    def test_undo_of_a_batch_from_an_older_version(self):
        before = self.dates(self.file)
        batch = apply(preview(self.root), self.history)
        with self.history.connect() as db:
            db.execute('UPDATE operations SET added_time=NULL')
        undo(batch, self.history)
        self.assertEqual(self.dates(self.file), before)

    def test_interrupted_move_gets_its_date_back(self):
        before = self.dates(self.file)
        batch = apply(preview(self.root), self.history)
        self.set_added(self.root / 'Documents/report.pdf', (int(time.time()), 0))
        with self.history.connect() as db:
            db.execute("UPDATE operations SET state='pending'")
        self.assertEqual(recover(self.history, batch), 1)
        self.assertEqual(self.dates(self.root / 'Documents/report.pdf'), before)

    def test_review_folder_copy_keeps_its_dates(self):
        copy = self.root / 'report copy.pdf'
        copy.write_bytes(b'sample')
        self.set_added(copy, (1_640_000_000, 5))
        before = self.dates(copy)
        report = scan_duplicates(self.root)
        batch = resolve(report, [Decision('review', Path('report.pdf'))], self.history, confirmed=True).batch
        undo(batch, self.history)
        self.assertEqual(self.dates(copy), before)


if __name__ == '__main__':
    unittest.main()
