"""Inject interruptions around real filesystem renames using disposable files."""
import errno
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from folderpilot import execution
from folderpilot.core import preview
from folderpilot.history import History


class Interrupted(BaseException):
    """Skip normal exception handling as a process interruption would."""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.root = self.base / 'files'
        self.root.mkdir()
        self.original = self.root / 'notes.txt'
        self.original.write_bytes(b'FolderPilot synthetic recovery fixture\n')
        self.expected_hash = digest(self.original)
        self.destination = self.root / 'Documents' / self.original.name
        self.history = History(self.base / 'history.sqlite3')
        self.batch = 'recovery-test'

    def interrupt_move(self, *, after):
        rename = execution._rename_exclusive

        def interrupt(*args):
            if after:
                rename(*args)
            raise Interrupted()

        with patch.object(execution, '_rename_exclusive', side_effect=interrupt):
            with self.assertRaises(Interrupted):
                execution.apply(preview(self.root), self.history, batch=self.batch)

    def state(self):
        return self.history.rows(self.batch)[0]['state']

    def test_permission_denied_before_rename_preserves_source(self):
        with patch.object(execution, '_rename_exclusive',
                          side_effect=PermissionError(errno.EACCES, 'Synthetic denial')):
            execution.apply(preview(self.root), self.history, batch=self.batch)
        self.assertEqual(self.state(), 'failed')
        self.assertEqual(digest(self.original), self.expected_hash)
        self.assertFalse(self.destination.exists())

    def test_undo_enospc_remains_retryable_with_unchanged_bytes(self):
        execution.apply(preview(self.root), self.history, batch=self.batch)
        with patch.object(execution, '_rename_exclusive',
                          side_effect=OSError(errno.ENOSPC, 'Synthetic full device')):
            self.assertEqual(execution.undo(self.batch, self.history)[0]['state'], 'undo_failed')
        self.assertEqual(digest(self.destination), self.expected_hash)
        self.assertFalse(self.original.exists())
        self.assertEqual(execution.undo(self.batch, self.history)[0]['state'], 'undone')
        self.assertEqual(digest(self.original), self.expected_hash)

    def test_actual_child_exit_after_rename_recovers_on_reopen(self):
        script = (
            'import os, sys; from folderpilot import execution; '
            'from folderpilot.core import preview; from folderpilot.history import History; '
            'execution._sync_rename = lambda *args: os._exit(87); '
            'execution.apply(preview(sys.argv[1]), History(sys.argv[2]), batch=sys.argv[3])'
        )
        child = subprocess.run([sys.executable, '-B', '-c', script, str(self.root),
                                str(self.history.path), self.batch],
                               cwd=Path(execution.__file__).resolve().parents[1], timeout=12)
        self.assertEqual(child.returncode, 87)
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(digest(self.destination), self.expected_hash)
        reopened = History(self.history.path)
        self.assertEqual(execution.recover(reopened), 1)
        self.assertEqual(execution.undo(self.batch, reopened)[0]['state'], 'undone')
        self.assertEqual(digest(self.original), self.expected_hash)

    def test_move_interrupted_before_rename_leaves_source_intact(self):
        self.interrupt_move(after=False)
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.state(), 'failed')
        self.assertEqual(digest(self.original), self.expected_hash)
        self.assertFalse(self.destination.exists())
        self.assertEqual(execution.recover(self.history), 0)

    def test_move_interrupted_after_rename_is_recovered_and_undoable(self):
        self.interrupt_move(after=True)
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(execution.recover(History(self.history.path)), 1)
        self.assertEqual(self.state(), 'moved')
        self.assertFalse(self.original.exists())
        self.assertEqual(digest(self.destination), self.expected_hash)
        self.assertEqual(execution.recover(self.history), 0)
        self.assertEqual(execution.undo(self.batch, self.history)[0]['state'], 'undone')
        self.assertEqual(digest(self.original), self.expected_hash)

    def test_undo_interrupted_after_rename_is_recovered_without_replay(self):
        execution.apply(preview(self.root), self.history, batch=self.batch)
        with patch.object(execution, '_sync_rename', side_effect=Interrupted()):
            with self.assertRaises(Interrupted):
                execution.undo(self.batch, self.history)
        self.assertEqual(self.state(), 'undo_pending')
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.state(), 'undone')
        self.assertEqual(digest(self.original), self.expected_hash)
        self.assertFalse(self.destination.exists())
        self.assertEqual(execution.recover(self.history), 0)

    def test_undo_interrupted_before_rename_can_be_retried(self):
        execution.apply(preview(self.root), self.history, batch=self.batch)
        with patch.object(execution, '_rename_exclusive', side_effect=Interrupted()):
            with self.assertRaises(Interrupted):
                execution.undo(self.batch, self.history)
        self.assertEqual(self.state(), 'undo_pending')
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.state(), 'undo_failed')
        self.assertEqual(digest(self.destination), self.expected_hash)
        self.assertEqual(execution.undo(self.batch, self.history)[0]['state'], 'undone')
        self.assertEqual(digest(self.original), self.expected_hash)

    def test_recovery_leaves_a_replaced_source_and_destination_intact(self):
        self.interrupt_move(after=True)
        self.original.write_bytes(b'Unrelated replacement')
        self.assertEqual(execution.recover(self.history), 0)
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(self.original.read_bytes(), b'Unrelated replacement')
        self.assertEqual(digest(self.destination), self.expected_hash)

    def test_recovery_refuses_to_trust_a_replaced_destination_directory(self):
        self.interrupt_move(after=True)
        old_directory = self.root / 'old-documents'
        self.destination.parent.rename(old_directory)
        self.destination.parent.mkdir()
        (old_directory / self.destination.name).rename(self.destination)

        self.assertEqual(execution.recover(self.history), 0)
        self.assertEqual(self.state(), 'pending')
        self.assertEqual(digest(self.destination), self.expected_hash)
        self.assertFalse(self.original.exists())

    def test_nested_root_cannot_be_modified_while_parent_is_locked(self):
        nested = self.root / 'nested'
        nested.mkdir()
        note = nested / 'notes.txt'
        note.write_bytes(b'Nested fixture')
        plan = preview(nested)
        with execution._locked_root(self.root):
            with self.assertRaisesRegex(ValueError, 'already changing'):
                execution.apply(plan, self.history)
        self.assertEqual(note.read_bytes(), b'Nested fixture')
        self.assertEqual(self.history.rows(), [])

    def test_trash_interruption_retains_the_staged_copy_for_undo(self):
        execution.apply(preview(self.root), self.history, batch=self.batch)
        row = self.history.rows(self.batch)[0]
        self.history.transition(row['id'], 'moved', 'trash_pending')
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.state(), 'moved')
        self.assertEqual(digest(self.destination), self.expected_hash)

    def test_trash_interruption_reports_uncertainty_for_absent_copy(self):
        execution.apply(preview(self.root), self.history, batch=self.batch)
        row = self.history.rows(self.batch)[0]
        self.history.transition(row['id'], 'moved', 'trash_pending')
        simulated_trash = self.base / 'simulated-trash.txt'
        self.destination.rename(simulated_trash)
        self.assertEqual(execution.recover(self.history), 1)
        self.assertEqual(self.state(), 'trash_uncertain')
        self.assertEqual(digest(simulated_trash), self.expected_hash)
        self.assertFalse(self.original.exists())
