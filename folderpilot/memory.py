"""Explicit, editable local AI preferences. Never learns silently from file contents."""
from dataclasses import dataclass
from pathlib import Path
from .analysis_cache import invalidate_responses
from .history import History, DEFAULT_DB

NOTE_LIMIT = 2000

@dataclass(frozen=True)
class PersonalContext:
    global_preferences: str = ''
    folder_preferences: str = ''

    def __post_init__(self):
        for value in (self.global_preferences, self.folder_preferences):
            if not isinstance(value, str) or len(value) > NOTE_LIMIT or '\x00' in value:
                raise ValueError('Preferences must be text of at most 2000 characters per scope.')

    def payload(self):
        return {'global_preferences': self.global_preferences, 'folder_preferences': self.folder_preferences}

    def __bool__(self):
        return bool(self.global_preferences.strip() or self.folder_preferences.strip())


class MemoryStore:
    def __init__(self, path=DEFAULT_DB):
        self.db = History(path)
        with self.db.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS ai_preferences (scope TEXT PRIMARY KEY, note TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS ai_setup (id INTEGER PRIMARY KEY CHECK(id=1), model TEXT NOT NULL)')

    @staticmethod
    def scope(folder):
        if folder is None:
            return ''
        path = Path(folder).expanduser()
        if not path.is_absolute():
            raise ValueError('Folder preferences require an absolute path.')
        return str(path.resolve())

    def context(self, folder):
        scope = self.scope(folder)
        with self.db.connect() as db:
            notes = dict(db.execute('SELECT scope, note FROM ai_preferences WHERE scope IN (?,?)', ('', scope)))
        return PersonalContext(notes.get('', ''), notes.get(scope, '') if scope else '')

    @staticmethod
    def _save_note(db, scope, note):
        if note.strip():
            return db.execute('''INSERT INTO ai_preferences VALUES (?,?)
                ON CONFLICT(scope) DO UPDATE SET note=excluded.note WHERE excluded.note != ai_preferences.note''',
                              (scope, note.strip())).rowcount
        return db.execute('DELETE FROM ai_preferences WHERE scope=?', (scope,)).rowcount

    def save(self, folder, note):
        PersonalContext(note)
        scope = self.scope(folder)
        with self.db.connect() as db:
            if self._save_note(db, scope, note):
                invalidate_responses(db)

    def save_context(self, folder, context):
        scope = self.scope(folder)
        if not scope and context.folder_preferences:
            raise ValueError('Select a folder first.')
        with self.db.connect() as db:
            changed = self._save_note(db, '', context.global_preferences)
            if scope:
                changed |= self._save_note(db, scope, context.folder_preferences)
            if changed:
                invalidate_responses(db)

    def list(self):
        with self.db.connect() as db:
            return tuple((row['scope'], row['note']) for row in db.execute('SELECT * FROM ai_preferences ORDER BY scope'))

    def clear(self):
        with self.db.connect() as db:
            db.execute('DELETE FROM ai_preferences')
            invalidate_responses(db)

    def model(self):
        with self.db.connect() as db:
            row = db.execute('SELECT model FROM ai_setup WHERE id=1').fetchone()
        return row['model'] if row else ''

    def save_model(self, model):
        if model:
            from .smart import Ollama
            Ollama(model)  # validate only; do not contact the service
        with self.db.connect() as db:
            if model:
                db.execute('INSERT INTO ai_setup VALUES (1,?) ON CONFLICT(id) DO UPDATE SET model=excluded.model', (model,))
            else:
                db.execute('DELETE FROM ai_setup WHERE id=1')
