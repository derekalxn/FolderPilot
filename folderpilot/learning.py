"""Opt-in evidence from successful, explicitly corrected moves only.
Suggestions are advisory, folder-specific and never activate a rule silently.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
from .history import History
from .organization import classify, key
from .rules import Rule, allowed_destination, active_rules, name_in_stem, name_words


@dataclass(frozen=True)
class Pattern:
    extension: str
    destination: str
    count: int

    def description(self):
        return f'{self.count} distinct .{self.extension} files'

    def rule(self, root):
        return Rule('Learned preference: '+self.extension, 'extension', self.extension,
                    'route', self.destination, str(Path(root).resolve()), 999999).normalized()


@dataclass(frozen=True)
class ProjectPattern:
    project: str
    destination: str
    count: int
    formats: int

    def description(self):
        return f'{self.count} distinct files with the project name “{self.project}” across {self.formats} extensions'

    def rule(self, root):
        return Rule('Learned project: ' + self.project, 'project_name', self.project,
                    'route', self.destination, str(Path(root).resolve()), 999998).normalized()


def _project_patterns(rows, rules):
    projects = {}
    by_word = {}
    for row in rows:
        for word in set(name_words(Path(row['source']).stem)):
            by_word.setdefault(word, []).append(row)
        parts = row['destination'].split('/')
        if len(parts) < 2 or key(parts[-2]) not in ('projects', 'proyectos'):
            continue
        project = parts[-1]
        if sum(map(len, name_words(project))) >= 4 and name_in_stem(project, row['source']):
            projects[(project, row['destination'])] = None
    results = []
    for project, destination in sorted(projects):
        matching = [r for r in by_word.get(name_words(project)[0], ()) if name_in_stem(project, r['source'])]
        formats = {r['extension'] for r in matching}
        if len(matching) < 3 or len(formats) < 2:
            continue
        if any(r['destination'] != destination for r in matching):
            continue
        if any(rule.matches(r['source'], classify(Path(r['source']))) for rule in rules for r in matching):
            continue
        results.append(ProjectPattern(project, destination, len(matching), len(formats)))
    return results


class LearningStore:
    def __init__(self, path):
        self.db = History(path)
        with self.db.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS learning_evidence (scope TEXT, file_key TEXT, extension TEXT, destination TEXT, operation_id INTEGER, PRIMARY KEY(scope,file_key))')
            db.execute('CREATE TABLE IF NOT EXISTS learning_preferences (name TEXT PRIMARY KEY, enabled INTEGER NOT NULL)')

    def enabled(self, name):
        with self.db.connect() as db:
            r = db.execute('SELECT enabled FROM learning_preferences WHERE name=?', (name,)).fetchone()
        return bool(r and r['enabled'])

    def set_enabled(self, name, enabled):
        if name not in ('cache','learning'):
            raise ValueError('Unknown preference')
        with self.db.connect() as db:
            db.execute('INSERT OR REPLACE INTO learning_preferences VALUES (?,?)', (name, int(enabled)))

    def record(self, plan, batch):
        corrected = {move.source: move for move in plan.moves
                     if move.explanation == 'Destination selected by user.' and move.status == 'ready'}
        if not corrected:
            return
        scope = str(plan.root)
        root_identity = json.dumps(plan.identity)
        with self.db.connect() as db:
            # Serialize with preference writes, Undo and evidence clears.
            db.execute('BEGIN IMMEDIATE')
            enabled = db.execute('SELECT enabled FROM learning_preferences WHERE name=?',
                                 ('learning',)).fetchone()
            if not enabled or not enabled['enabled']:
                return
            rows = db.execute('''SELECT * FROM operations WHERE batch=? AND state='moved'
                AND root=? AND root_identity=? ORDER BY id''', (batch, scope, root_identity))
            for row in rows:
                move = corrected.get(row['source'])
                if (move is None or row['category'] != move.category or row['name'] != move.name
                        or row['fingerprint'] != json.dumps(move.fingerprint)):
                    continue
                ext = key(Path(move.source).suffix.lstrip('.'))
                if not ext or not ext.isalnum() or not allowed_destination(move.category):
                    continue
                # Distinct filesystem identity, not path or repeated undo/reapply.
                ident = hashlib.sha256(json.dumps(move.fingerprint[:2]).encode()).hexdigest()
                db.execute('''INSERT INTO learning_evidence VALUES (?,?,?,?,?)
                    ON CONFLICT(scope, file_key) DO UPDATE SET extension=excluded.extension,
                        destination=excluded.destination, operation_id=excluded.operation_id
                    WHERE excluded.operation_id > learning_evidence.operation_id''',
                           (scope, ident, ext, move.category, row['id']))

    def suggestions(self, root, rules=()):
        if not self.enabled('learning'):
            return ()
        folder = Path(root).resolve()
        try:
            st = folder.stat()
        except FileNotFoundError:
            return ()
        scope = str(folder)
        applicable = active_rules(rules, folder)
        with self.db.connect() as db:
            rows = db.execute('''SELECT e.extension, e.destination, o.source FROM learning_evidence e
                JOIN operations o ON o.id=e.operation_id AND o.state='moved'
                WHERE e.scope=? AND o.root_identity=?''',
                              (scope, json.dumps((st.st_dev, st.st_ino)))).fetchall()
        by_extension = {}
        for r in rows:
            routes = by_extension.setdefault(r['extension'], {})
            routes[r['destination']] = routes.get(r['destination'], 0) + 1
        projects = _project_patterns(rows, applicable)
        result = list(projects)
        for ext, group in sorted(by_extension.items()):
            if len(group) != 1:
                continue
            (destination, count), = group.items()
            if count < 3 or any(project.destination == destination for project in projects):
                continue
            category = classify(Path(f'file.{ext}'))
            if any(rule.kind == 'name_contains' or rule.matches(f'file.{ext}', category)
                   for rule in applicable):
                continue
            result.append(Pattern(ext, destination, count))
        return tuple(result)

    def clear(self):
        with self.db.connect() as db:
            db.execute('DELETE FROM learning_evidence')
