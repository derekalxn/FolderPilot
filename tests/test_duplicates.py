import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from folderpilot import duplicates as dup
from folderpilot.cli import make_demo


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_different_names_and_same_size_nonmatch(self):
        self.put('a.pdf', b'hello')
        self.put('b.jpg', b'hello')
        self.put('c.txt', b'world')
        r = dup.scan_duplicates(self.root)
        self.assertEqual(len(r.groups), 1)
        self.assertEqual(r.groups[0].files, (Path('a.pdf'), Path('b.jpg')))
        self.assertEqual(r.groups[0].sha256, hashlib.sha256(b'hello').hexdigest())
        self.assertEqual(r.redundant_bytes, 5)

    def test_unique_size_not_hashed(self):
        self.put('a', b'a')
        self.put('b', b'bb')
        with patch.object(dup, '_hash', side_effect=AssertionError('Should not hash')):
            r = dup.scan_duplicates(self.root)
        self.assertEqual(r.files_hashed, 0)
        self.assertEqual(r.files_scanned, 2)

    def test_recursive_opt_in(self):
        self.put('a', b'data')
        self.put('nested/deeper/b', b'data')
        self.assertFalse(dup.scan_duplicates(self.root).groups)
        r = dup.scan_duplicates(self.root, recursive=True)
        self.assertEqual(r.groups[0].files, (Path('a'), Path('nested/deeper/b')))

    def test_hidden_packages_symlinks_fifo_excluded(self):
        self.put('a', b'data')
        self.put('.hidden', b'data')
        self.put('.private/b', b'data')
        self.put('App.app/b', b'data')
        (self.root / 'link').symlink_to(self.root / 'a')
        (self.root / 'loop').symlink_to(self.root, target_is_directory=True)
        os.mkfifo(self.root / 'pipe')
        r = dup.scan_duplicates(self.root, recursive=True)
        self.assertFalse(r.groups)
        self.assertEqual(r.files_scanned, 1)
        self.assertEqual(r.excluded_entries, 6)

    def test_hardlinks_not_independent_copies(self):
        a = self.put('a', b'data')
        os.link(a, self.root / 'b')
        r = dup.scan_duplicates(self.root)
        self.assertEqual(r.hardlinks_skipped, 1)
        self.assertFalse(r.groups)
        self.put('c', b'data')
        r = dup.scan_duplicates(self.root)
        self.assertEqual(r.redundant_bytes, 4)
        self.assertEqual(r.groups[0].files, (Path('a'), Path('c')))

    def test_multiple_groups_sorted_by_redundancy(self):
        for name, data in [('a', b'xx'), ('b', b'xx'), ('c', b'yy'), ('d', b'yy'), ('e', b'yy')]:
            self.put(name, data)
        r = dup.scan_duplicates(self.root)
        self.assertEqual([g.redundant_bytes for g in r.groups], [4, 2])
        self.assertEqual(r.redundant_bytes, 6)

    def test_empty_files(self):
        self.put('a', b'')
        self.put('b', b'')
        r = dup.scan_duplicates(self.root)
        self.assertEqual(len(r.groups), 1)
        self.assertEqual(r.redundant_bytes, 0)

    def test_large_file_chunked_and_read_only(self):
        data = b'X' * (2 * dup.CHUNK_SIZE + 11)
        a = self.put('a', data)
        b = self.put('b', data)
        before = [(p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_size) for p in (a, b)]
        r = dup.scan_duplicates(self.root)
        self.assertEqual(r.groups[0].sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(before, [(p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_size) for p in (a, b)])
        self.assertEqual(a.read_bytes(), data)
        self.assertEqual(b.read_bytes(), data)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['a', 'b'])

    def test_cancel_during_hash(self):
        self.put('a', b'x' * (dup.CHUNK_SIZE * 2))
        self.put('b', b'x' * (dup.CHUNK_SIZE * 2))
        original = dup._hash
        def cancel(root_fd, candidate, cancelled):
            ticks = iter([False, True])
            return original(root_fd, candidate, lambda: next(ticks, True))
        with patch.object(dup, '_hash', side_effect=cancel):
            with self.assertRaises(dup.ScanCancelled):
                dup.scan_duplicates(self.root)
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_change_before_hash_reported(self):
        self.put('a', b'hello')
        self.put('b', b'hello')
        original = dup._hash
        def change(fd, candidate, cancelled):
            if candidate.path.name == 'b':
                self.put('b', b'world!')
            return original(fd, candidate, cancelled)
        with patch.object(dup, '_hash', side_effect=change):
            r = dup.scan_duplicates(self.root)
        self.assertFalse(r.groups)
        self.assertEqual(len(r.issues), 1)
        self.assertIn('changed', r.issues[0])

    def test_change_after_hash_reported(self):
        self.put('a', b'hello')
        self.put('b', b'hello')
        original = dup._hash
        def change(fd, candidate, cancelled):
            digest = original(fd, candidate, cancelled)
            if candidate.path.name == 'b':
                self.put('a', b'changed!')
            return digest
        with patch.object(dup, '_hash', side_effect=change):
            r = dup.scan_duplicates(self.root)
        self.assertFalse(r.groups)
        self.assertEqual(len(r.issues), 1)

    def test_replaced_by_symlink_not_read(self):
        a = self.put('a', b'hello')
        b = self.put('b', b'hello')
        original = dup._hash
        def replace(fd, candidate, cancelled):
            if candidate.path.name == 'b':
                b.unlink()
                b.symlink_to(a)
            return original(fd, candidate, cancelled)
        with patch.object(dup, '_hash', side_effect=replace):
            r = dup.scan_duplicates(self.root)
        self.assertFalse(r.groups)
        self.assertTrue(r.issues)

    def test_read_error_reported(self):
        self.put('a', b'x')
        self.put('b', b'x')
        with patch.object(dup, '_hash', side_effect=PermissionError('denied')):
            r = dup.scan_duplicates(self.root)
        self.assertEqual(len(r.issues), 2)
        self.assertFalse(r.groups)

    def test_demo_cli_integration(self):
        make_demo(self.root, hybrid=True, duplicates=True)
        make_demo(self.root, hybrid=True, duplicates=True)
        r = dup.scan_duplicates(self.root, recursive=True)
        self.assertEqual(len(r.groups), 1)
        self.assertEqual(len(r.groups[0].files), 2)
        result = subprocess.run([sys.executable, 'main.py', 'duplicates', str(self.root), '--recursive'],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('1 duplicate groups', result.stdout)
        self.assertIn('duplicate_a.txt', result.stdout)
        self.assertNotIn('same_size_different.txt', result.stdout)


if __name__ == '__main__':
    unittest.main()
