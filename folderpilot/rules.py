"""Local persistent rules, ordered per scope; no file contents or network access."""
from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3
import re
from .organization import CATEGORIES, allowed_folder_name, key
from .history import History, DEFAULT_DB

KINDS = ('extension', 'name_contains', 'category', 'project_name')
ACTIONS = ('route', 'skip')


def name_words(name):
    return tuple(re.findall(r"[^\W_]+", key(name)))


def name_in_stem(project, filename):
    words, phrase = name_words(Path(filename).stem), name_words(project)
    return bool(phrase) and any(words[i:i+len(phrase)] == phrase for i in range(len(words)))


def allowed_destination(name):
    return isinstance(name, str) and all(allowed_folder_name(p) for p in name.split('/'))


@dataclass(frozen=True)
class Rule:
    label: str
    kind: str
    pattern: str
    action: str = 'route'
    destination: str = ''
    scope: str = ''
    priority: int = 100
    enabled: bool = True
    id: int = 0

    def normalized(self):
        label, pattern = self.label.strip(), self.pattern.strip()
        if not label or not pattern or self.kind not in KINDS or self.action not in ACTIONS:
            raise ValueError('Provide a label, valid match type, pattern and action.')
        if self.kind == 'extension':
            pattern = pattern.removeprefix('.')
            if not pattern or not all(c.isalnum() for c in pattern):
                raise ValueError('Use one extension, e.g. pdf or psd.')
        if self.kind == 'project_name' and not name_words(pattern):
            raise ValueError('Use words from the project name.')
        if self.kind == 'category' and pattern not in (*CATEGORIES, 'Other'):
            raise ValueError('Unknown standard category.')
        if self.action == 'route' and not allowed_destination(self.destination):
            raise ValueError('Use a relative visible folder path, e.g. Projects/Nautilus.')
        if not isinstance(self.priority, int) or not 0 <= self.priority <= 999999:
            raise ValueError('Priority must be between 0 and 999999; lower runs first.')
        if self.scope and not Path(self.scope).is_absolute():
            raise ValueError('Rule scope must be an absolute folder path.')
        scope = str(Path(self.scope).resolve()) if self.scope else ''
        return replace(self, label=label, pattern=pattern, scope=scope,
                       destination=self.destination if self.action == 'route' else '')

    def matches(self, filename, category):
        if self.kind == 'extension':
            return key(Path(filename).suffix.lstrip('.')) == key(self.pattern)
        if self.kind == 'name_contains':
            return key(self.pattern) in key(filename)
        if self.kind == 'project_name':
            return name_in_stem(self.pattern, filename)
        return category == self.pattern


def active_rules(rules, root):
    # Specific folder wins over global; smaller priority then stable ID.
    return sorted((r for r in (r.normalized() for r in rules)
                   if r.enabled and r.scope in ('', str(root))),
                  key=lambda r: (not bool(r.scope), r.priority, r.id))


class RuleStore:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path)
        self.db = History(self.path)
        with self.db.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS personal_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL,
                kind TEXT NOT NULL, pattern TEXT NOT NULL, action TEXT NOT NULL,
                destination TEXT NOT NULL, scope TEXT NOT NULL,
                priority INTEGER NOT NULL, enabled INTEGER NOT NULL)''')

    def list(self):
        with self.db.connect() as db:
            return tuple(Rule(**{**dict(row), 'enabled': bool(row['enabled'])})
                         for row in db.execute('SELECT * FROM personal_rules ORDER BY priority,id'))

    def save(self, rule):
        rule = rule.normalized()
        values = (rule.label, rule.kind, rule.pattern, rule.action, rule.destination,
                  rule.scope, rule.priority, int(rule.enabled))
        with self.db.connect() as db:
            if rule.id:
                cur = db.execute('''UPDATE personal_rules SET label=?,kind=?,pattern=?,action=?,
                    destination=?,scope=?,priority=?,enabled=? WHERE id=?''', (*values, rule.id))
                if cur.rowcount != 1:
                    raise ValueError('Rule not found.')
                return rule
            cur = db.execute('''INSERT INTO personal_rules (label,kind,pattern,action,destination,scope,priority,enabled)
                VALUES (?,?,?,?,?,?,?,?)''', values)
            return replace(rule, id=cur.lastrowid)

    def delete(self, rule_id):
        with self.db.connect() as db:
            if db.execute('DELETE FROM personal_rules WHERE id=?', (rule_id,)).rowcount != 1:
                raise ValueError('Rule not found.')


def load_rules(path=DEFAULT_DB):
    return RuleStore(path).list() if Path(path).exists() else ()
