"""Bounded opt-in cache of AI responses and in-memory text extraction."""
from collections import OrderedDict
import hashlib
import json
from threading import Lock
import time

from .history import History, check_database_location

TTL = 7 * 86400
LIMIT = 256
RESPONSE_LIMIT = 64 * 1024
STORAGE_LIMIT = 4 * 1024 * 1024
EXTRACTION_LIMIT = 2 * 1024 * 1024


def cache_key(namespace, model_digest, context, fingerprints, contract):
    payload = [namespace, model_digest, context, fingerprints, contract]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True,
                                     separators=(',', ':')).encode()).hexdigest()


def invalidate_responses(db):
    """Clear responses in the caller's SQLite transaction, including on dev.12 databases."""
    tables = {row[0] for row in db.execute('''SELECT name FROM sqlite_master WHERE type='table'
                                             AND name IN ('ai_cache', 'ai_cache_state')''')}
    if 'ai_cache_state' in tables:
        db.execute('UPDATE ai_cache_state SET revision=revision+1 WHERE id=1')
    if 'ai_cache' in tables:
        db.execute('DELETE FROM ai_cache')


class AnalysisCache:
    def __init__(self, path, *, ttl=TTL, max_entries=LIMIT,
                 max_bytes=STORAGE_LIMIT, extraction_bytes=EXTRACTION_LIMIT):
        for limit in (ttl, max_entries, max_bytes, extraction_bytes):
            if type(limit) is not int or limit < 0:
                raise ValueError('Cache limits must be nonnegative integers.')
        self.ttl = ttl
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.extraction_bytes = extraction_bytes
        self.lock = Lock()
        self.excerpts = OrderedDict()
        self.excerpt_bytes = 0
        self.extraction_generation = 0
        self.db = History(path)
        with self.db.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS ai_cache
                (key TEXT PRIMARY KEY, response TEXT NOT NULL, created REAL NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS ai_cache_state
                (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)''')
            db.execute('INSERT OR IGNORE INTO ai_cache_state VALUES (1, 0)')
            self._prune(db, time.time())

    def check_scope(self, root):
        check_database_location(root, self.db.path)

    def revision(self):
        with self.db.connect() as db:
            row = db.execute('SELECT revision FROM ai_cache_state WHERE id=1').fetchone()
            if row and type(row['revision']) is int and row['revision'] >= 0:
                return row['revision']
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT revision FROM ai_cache_state WHERE id=1').fetchone()
            if row and type(row['revision']) is int and row['revision'] >= 0:
                return row['revision']
            # Use a new epoch so active analyses cannot repopulate suspect entries.
            revision = time.time_ns()
            db.execute('INSERT OR REPLACE INTO ai_cache_state VALUES (1, ?)', (revision,))
            db.execute('DELETE FROM ai_cache')
            return revision

    def get(self, key, *, revision=None):
        if not (self.ttl and self.max_entries and self.max_bytes):
            return None
        with self.db.connect() as db:
            row = db.execute('''SELECT response, created FROM ai_cache WHERE key=? AND created>=?
                AND (? IS NULL OR ?=(SELECT revision FROM ai_cache_state WHERE id=1))''',
                             (key, time.time() - self.ttl, revision, revision)).fetchone()
            if row:
                try:
                    return json.loads(row['response'])
                except (ValueError, TypeError, RecursionError):
                    # A bad cache row must not affect history or delete a concurrent replacement.
                    db.execute('DELETE FROM ai_cache WHERE key=? AND created=? AND response=?',
                               (key, row['created'], row['response']))
        return None

    def _prune(self, db, now):
        db.execute('DELETE FROM ai_cache WHERE created<?', (now - self.ttl,))
        db.execute('''DELETE FROM ai_cache WHERE key IN (
            SELECT key FROM (
                SELECT key, row_number() OVER newest AS position,
                    sum(length(CAST(response AS BLOB))) OVER newest AS bytes
                FROM ai_cache
                WINDOW newest AS (ORDER BY created DESC, key ROWS UNBOUNDED PRECEDING)
            ) WHERE position>? OR bytes>?
        )''', (self.max_entries, self.max_bytes))

    def prune(self):
        with self.db.connect() as db:
            self._prune(db, time.time())

    def put(self, key, response, *, revision=None):
        if not (self.ttl and self.max_entries and self.max_bytes):
            return
        data = json.dumps(response, ensure_ascii=True)
        if len(data) > min(RESPONSE_LIMIT, self.max_bytes):
            return
        with self.db.connect() as db:
            now = time.time()
            inserted = db.execute('''INSERT OR REPLACE INTO ai_cache
                SELECT ?, ?, ? WHERE ? IS NULL OR ?=(SELECT revision FROM ai_cache_state WHERE id=1)''',
                                  (key, data, now, revision, revision))
            if inserted.rowcount:
                self._prune(db, now)

    def extract(self, extension, data, parser):
        """Reuse processing for identical bounded input, with results kept only in RAM."""
        if not (self.ttl and self.max_entries and self.extraction_bytes):
            return parser(extension, data)
        key = (parser, extension, hashlib.sha256(data).digest())
        with self.lock:
            generation = self.extraction_generation
            now = time.monotonic()
            self._prune_excerpts(now)
            if key in self.excerpts:
                text, _, _ = self.excerpts[key]
                self.excerpts.move_to_end(key)
                return text
        text = parser(extension, data)
        # Include a fixed entry allowance to bound even repeated empty excerpts.
        size = len(text.encode('utf-8', errors='surrogatepass')) + 256
        if size <= self.extraction_bytes:
            with self.lock:
                if generation == self.extraction_generation and key not in self.excerpts:
                    self.excerpts[key] = (text, size, now + self.ttl)
                    self.excerpt_bytes += size
                    self._prune_excerpts(now)
        return text

    def _prune_excerpts(self, now):
        expired = [key for key, (_, _, expires) in self.excerpts.items() if expires <= now]
        for key in expired:
            _, size, _ = self.excerpts.pop(key)
            self.excerpt_bytes -= size
        while len(self.excerpts) > self.max_entries or self.excerpt_bytes > self.extraction_bytes:
            _, (_, size, _) = self.excerpts.popitem(last=False)
            self.excerpt_bytes -= size

    def clear(self):
        with self.lock:
            self.extraction_generation += 1
            self.excerpts.clear()
            self.excerpt_bytes = 0
        with self.db.connect() as db:
            invalidate_responses(db)
