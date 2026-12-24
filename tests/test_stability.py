"""Regression cases found while auditing dev.7; disposable folders only."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from folderpilot.cli import make_demo
from folderpilot.core import preview, resolve_conflict
from folderpilot.duplicates import scan_duplicates
from folderpilot.execution import apply, undo
from folderpilot.history import History, check_database_location
from folderpilot.resolution import Decision, resolve
from folderpilot.rules import Rule
from folderpilot.smart import smart_preview


class StabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'files'
        self.root.mkdir()

    def put(self, name, data=b'example'):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def test_live_database_never_organized(self):
        source = self.put('notes.txt')
        history = History(self.root / 'history.sqlite3')
        with self.assertRaisesRegex(ValueError, 'database'):
            apply(preview(self.root), history)
        self.assertTrue(source.exists())
        self.assertTrue(history.path.exists())
        self.assertEqual(history.rows(), [])

    def test_nested_database_blocks_duplicate_resolution(self):
        a = self.put('a.txt'); b = self.put('b.txt')
        h = History(self.root / 'internal' / 'history.sqlite3')
        report = scan_duplicates(self.root)
        with self.assertRaisesRegex(ValueError, 'database'):
            resolve(report, [Decision('review', Path('a.txt'))], h, confirmed=True)
        self.assertTrue(a.exists() and b.exists())
        self.assertEqual(h.rows(), [])
        self.assertFalse(list(self.root.glob('.folderpilot-review-*')))

    def test_database_symlink_alias(self):
        db = self.root / 'history.db'
        db.touch()
        alias = self.base / 'alias.db'; alias.symlink_to(db)
        with self.assertRaises(ValueError):
            check_database_location(self.root, alias)

    def test_cli_rejects_database_before_preview(self):
        db = self.root / 'new.db'
        result = subprocess.run([sys.executable, 'main.py', '--db', str(db), 'smart', str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('database', result.stdout)
        self.assertFalse(db.exists())

    def test_database_outside_tree_allowed(self):
        h = History(self.base / 'history.db')
        source = self.put('notes.txt')
        batch = apply(preview(self.root), h)
        self.assertEqual(h.rows(batch)[0]['state'], 'moved')
        self.assertEqual(undo(batch, h)[0]['state'], 'undone')
        self.assertTrue(source.exists())

    def test_root_replaced_between_smart_passes(self):
        self.put('a.txt')
        def replace_root(root, **kwargs):
            root.rename(self.base / 'old')
            root.mkdir()
            return scan_duplicates(root, **kwargs)
        with patch('folderpilot.smart.scan_duplicates', side_effect=replace_root):
            with self.assertRaisesRegex(ValueError, 'changed between'):
                smart_preview(self.root)
        self.assertTrue((self.base/'old'/'a.txt').exists())

    def test_long_conflict_name_keeps_extension_and_fits(self):
        name = 'x'*251 + '.txt'
        p = self.put(name, b'new')
        existing = self.put('Documents/'+name, b'old')
        plan = resolve_conflict(preview(self.root), 0, 'rename')
        target = plan.moves[0].name
        self.assertLessEqual(len(os.fsencode(target)), 255)
        self.assertTrue(target.endswith(' (1).txt'))
        h = History(self.base/'history.db')
        batch = apply(plan,h)
        self.assertEqual(h.rows(batch)[0]['state'], 'moved')
        self.assertEqual(existing.read_bytes(), b'old')
        self.assertEqual((existing.parent/target).read_bytes(), b'new')
        undo(batch,h)
        self.assertEqual(p.read_bytes(), b'new')

    def test_unsafe_folder_components_rejected(self):
        for name in ('School:Math', 'x'*241, 'School/\x7fNotes'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                Rule('test','extension','txt','route',name).normalized()

    def test_demo_rejects_symlinked_subfolder(self):
        outside = self.base/'outside'; outside.mkdir()
        (self.root/'Universidad').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            make_demo(self.root, hybrid=True)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.root/'report.pdf').exists())

    def test_demo_rejects_symlink_root(self):
        alias = self.base/'alias'; alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            make_demo(alias)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
