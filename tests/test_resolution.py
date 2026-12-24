import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace

from folderpilot.duplicates import scan_duplicates
from folderpilot.resolution import Decision, recommend, resolve
from folderpilot.execution import undo
from folderpilot.history import History


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'files'
        self.root.mkdir()
        self.history = History(self.base / 'history.sqlite3')

    def put(self, name, data=b'hello'):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def pair(self):
        self.put('a.txt')
        self.put('nested/b.txt')
        return scan_duplicates(self.root, recursive=True)

    def run_action(self, report, action='review', keeper=Path('a.txt'), **kw):
        return resolve(report, [Decision(action, keeper)], self.history, confirmed=True, **kw)

    def test_recommend_existing_folder(self):
        self.assertEqual(recommend(self.pair().groups[0]), Path('nested/b.txt'))

    def test_keep_all_no_operation(self):
        r = self.pair()
        result = resolve(r, [Decision()], self.history, confirmed=True)
        self.assertIsNone(result.batch)
        self.assertEqual(self.history.rows(), [])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['a.txt', 'nested'])

    def test_requires_confirmation(self):
        r = self.pair()
        with self.assertRaises(ValueError):
            resolve(r, [Decision('review', Path('a.txt'))], self.history)
        self.assertTrue((self.root / 'nested/b.txt').exists())

    def test_invalid_keeper_rejected(self):
        r = self.pair()
        for keeper in (None, Path('missing'), Path('../outside')):
            with self.assertRaises(ValueError):
                self.run_action(r, keeper=keeper)
        self.assertEqual(self.history.rows(), [])

    def test_review_and_nested_undo(self):
        r = self.pair()
        result = self.run_action(r)
        self.assertFalse(result.issues)
        row, = self.history.rows(result.batch)
        staged = self.root / row['category'] / row['name']
        self.assertEqual(staged.read_bytes(), b'hello')
        self.assertTrue((self.root / 'a.txt').exists())
        self.assertFalse((self.root / 'nested/b.txt').exists())
        self.assertFalse(scan_duplicates(self.root, recursive=True).groups)
        self.assertEqual(undo(result.batch, self.history)[0]['state'], 'undone')
        self.assertEqual((self.root / 'nested/b.txt').read_bytes(), b'hello')

    def test_undo_never_overwrites(self):
        result = self.run_action(self.pair())
        self.put('nested/b.txt', b'new data')
        row, = undo(result.batch, self.history)
        self.assertEqual(row['state'], 'undo_failed')
        self.assertEqual((self.root / 'nested/b.txt').read_bytes(), b'new data')
        self.assertTrue((self.root / row['category'] / row['name']).exists())

    def test_changed_keeper_blocks_entire_group(self):
        r = self.pair()
        self.put('a.txt', b'world')
        result = self.run_action(r)
        self.assertTrue(result.issues)
        self.assertTrue((self.root / 'nested/b.txt').exists())
        self.assertEqual(self.history.rows(), [])

    def test_changed_copy_blocks_entire_group(self):
        r = self.pair()
        self.put('nested/b.txt', b'world')
        result = self.run_action(r)
        self.assertTrue(result.issues)
        self.assertEqual((self.root / 'nested/b.txt').read_bytes(), b'world')

    def test_symlink_substitution_blocks(self):
        r = self.pair()
        b = self.root / 'nested/b.txt'
        b.unlink()
        b.symlink_to(self.root / 'a.txt')
        self.assertTrue(self.run_action(r).issues)
        self.assertTrue(b.is_symlink())

    def test_root_replacement_rejected(self):
        r = self.pair()
        self.root.rename(self.base / 'old')
        self.root.mkdir()
        with self.assertRaises(ValueError):
            self.run_action(r)
        self.assertTrue((self.base / 'old/nested/b.txt').exists())

    def test_trash_success_simulated(self):
        r = self.pair()
        fake_trash = self.base / 'fake-trash'
        fake_trash.mkdir()
        def backend(p):
            p.rename(fake_trash / p.name)
        result = self.run_action(r, action='trash', trash_backend=backend)
        row, = self.history.rows(result.batch)
        self.assertEqual(row['state'], 'trashed')
        self.assertEqual((fake_trash / row['name']).read_bytes(), b'hello')
        self.assertEqual(undo(result.batch, self.history)[0]['state'], 'trashed')
        self.assertTrue((self.root / 'a.txt').exists())

    def test_trash_failure_leaves_undoable_copy(self):
        def backend(p):
            raise OSError('Trash unavailable')
        result = self.run_action(self.pair(), action='trash', trash_backend=backend)
        self.assertTrue(result.issues)
        row, = self.history.rows(result.batch)
        self.assertEqual(row['state'], 'moved')
        self.assertEqual(undo(result.batch, self.history)[0]['state'], 'undone')

    def test_trash_uncertain_not_undone(self):
        def backend(p):
            p.rename(self.base / 'uncertain-copy')
            raise OSError('Unknown outcome')
        result = self.run_action(self.pair(), action='trash', trash_backend=backend)
        self.assertEqual(self.history.rows(result.batch)[0]['state'], 'trash_uncertain')
        self.assertEqual(undo(result.batch, self.history)[0]['state'], 'trash_uncertain')

    def test_mixed_groups_and_preserve_one(self):
        for p in ('a', 'b', 'c'):
            self.put(p, b'one')
        for p in ('d', 'e'):
            self.put(p, b'two')
        r = scan_duplicates(self.root)
        result = resolve(r, [Decision('review', Path('c')), Decision()], self.history, confirmed=True)
        self.assertEqual(len(self.history.rows(result.batch)), 2)
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.is_file()), ['c', 'd', 'e'])

    def test_cli_confirmed_review(self):
        self.put('a')
        self.put('b')
        p = subprocess.run([sys.executable, 'main.py', '--db', str(self.history.path), 'resolve-duplicates', str(self.root)],
            input='r\n1\ny\n', text=True, capture_output=True, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((self.root / 'a').exists())
        self.assertFalse((self.root / 'b').exists())
        self.assertEqual(self.history.rows()[0]['state'], 'moved')


if __name__ == '__main__':
    unittest.main()
