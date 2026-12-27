"""Persistent local write-ahead operation history."""
import sqlite3
import json
import os
import stat
from pathlib import Path
from contextlib import contextmanager

DEFAULT_DB = Path.home() / '.folderpilot' / 'history.sqlite3'

def check_database_location(folder, database):
    """Keep the live SQLite journal and its sidecars outside any managed tree."""
    root = Path(folder).expanduser().resolve()
    db = Path(database).expanduser()
    entry = db.parent.resolve() / db.name
    if any(p.is_relative_to(root) for p in (entry, db.resolve())):
        raise ValueError('Choose a folder that does not contain the FolderPilot database.')


class History:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path).expanduser().absolute()
        self._make_private()
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS operations (
              id INTEGER PRIMARY KEY, batch TEXT NOT NULL, root TEXT NOT NULL,
              root_identity TEXT NOT NULL, source TEXT NOT NULL, category TEXT NOT NULL,
              name TEXT NOT NULL, fingerprint TEXT NOT NULL,
              state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
              created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS directories (
              id INTEGER PRIMARY KEY, batch TEXT NOT NULL, root TEXT NOT NULL,
              root_identity TEXT NOT NULL, path TEXT NOT NULL, identity TEXT NOT NULL,
              state TEXT NOT NULL DEFAULT 'created');
            ''')
            # Serialize first-open migrations across GUI/CLI processes.
            db.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(operations)')}
            for column in ('source_parent', 'destination_parent'):
                if column not in columns:
                    db.execute(f'ALTER TABLE operations ADD COLUMN {column} TEXT')
            if 'added_time' not in columns:
                db.execute('ALTER TABLE operations ADD COLUMN added_time TEXT')
            if 'moved_ctime_ns' not in columns:
                db.execute('ALTER TABLE operations ADD COLUMN moved_ctime_ns INTEGER')
            db.execute('CREATE INDEX IF NOT EXISTS operation_state ON operations(state)')
            db.execute('CREATE INDEX IF NOT EXISTS operation_batch ON operations(batch)')

    def _make_private(self):
        """Keep file names and preferences unreadable to other accounts on this computer.

        SQLite gives its journal the mode of the database. An existing folder is only
        restricted when it is FolderPilot's own, never one chosen with --db.
        """
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        own = (self.path, self.path.parent) if self.path == DEFAULT_DB else (self.path,)
        for path in own:
            try:
                mode = stat.S_IMODE(path.stat().st_mode)
                if mode & 0o077:
                    path.chmod(mode & 0o700)
            except OSError:
                pass  # Some volumes have no permissions; history still has to work.

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA synchronous = FULL')
            with db:
                yield db
        finally:
            db.close()

    def record(self, batch, plan, move):
        with self.connect() as db:
            cur = db.execute('INSERT INTO operations (batch,root,root_identity,source,category,name,fingerprint,state) VALUES (?,?,?,?,?,?,?,?)',
                (batch, str(plan.root), json.dumps(plan.identity), move.source, move.category, move.name, json.dumps(move.fingerprint), 'pending'))
            return cur.lastrowid

    def prepare(self, row_id, source_parent, destination_parent, *, state='pending', added=None):
        """Persist both opened directory identities, and the Date Added, before a rename."""
        with self.connect() as db:
            cur = db.execute('UPDATE operations SET source_parent=?, destination_parent=?, '
                             'added_time=COALESCE(?, added_time) '
                             'WHERE id=? AND state=?',
                             (json.dumps(source_parent), json.dumps(destination_parent),
                              json.dumps(added) if added else None, row_id, state))
            if cur.rowcount != 1:
                raise RuntimeError('History changed; operation stopped.')

    def transition(self, row_id, old, new, detail='', *, moved_ctime_ns=None):
        with self.connect() as db:
            cur = db.execute('UPDATE operations SET state=?, detail=?, moved_ctime_ns=COALESCE(?, moved_ctime_ns) '
                             'WHERE id=? AND state=?', (new, detail, moved_ctime_ns, row_id, old))
            if cur.rowcount != 1:
                raise RuntimeError('History changed; operation stopped.')

    def record_directory(self, batch, plan, path, identity):
        """Remember a folder this batch created, so Undo can remove it if it ends up empty."""
        with self.connect() as db:
            db.execute('INSERT INTO directories (batch,root,root_identity,path,identity) VALUES (?,?,?,?,?)',
                       (batch, str(plan.root), json.dumps(plan.identity), path, json.dumps(identity)))

    def directories(self, batch):
        with self.connect() as db:
            return list(db.execute('SELECT * FROM directories WHERE batch=? ORDER BY id DESC', (batch,)))

    def directory_removed(self, row_id):
        with self.connect() as db:
            db.execute("UPDATE directories SET state='removed' WHERE id=?", (row_id,))

    def rows(self, batch=None, *, interrupted=False):
        sql = 'SELECT * FROM operations WHERE 1'
        params = ()
        if batch is not None:
            sql += ' AND batch=?'
            params = (batch,)
        if interrupted:
            sql += " AND state IN ('pending', 'undo_pending', 'trash_pending')"
        with self.connect() as db:
            return list(db.execute(sql + ' ORDER BY id DESC', params))

    def operation(self, row_id):
        with self.connect() as db:
            return db.execute('SELECT * FROM operations WHERE id=?', (row_id,)).fetchone()
