"""Bounded classification menu for explicit, exhaustively parsed routing requests."""
from dataclasses import dataclass
import re

from .directives import _CLAUSE, _CLAUSES, _MOVE, _SENTENCES, compile_routes

_KEEP = re.compile(
    r'(?:(?:keep|preserve|retain) (?:every |all |the )?(?:original )?filenames|'
    r'(?:conserva|mantén|preserva) (?:los )?nombres(?: originales)?)', re.I)


@dataclass(frozen=True)
class RouteMenu:
    entries: tuple[tuple[str, str], ...]

    def choices(self):
        return {str(i): pair for i, pair in enumerate(self.entries, 1)}

    def schema(self, identifiers):
        size = len(identifiers)
        codes = ['0', *self.choices()]
        return {'type': 'object', 'additionalProperties': False, 'required': ['codes'],
                'properties': {'codes': {'type': 'array', 'minItems': size, 'maxItems': size,
                                         'items': {'type': 'string', 'enum': codes}}}}

    def decode(self, raw, batch):
        if not isinstance(raw, dict) or set(raw) != {'codes'} or not isinstance(raw['codes'], list):
            raise ValueError('Missing classification codes.')
        if len(raw['codes']) != len(batch):
            raise ValueError('Unexpected classification count.')
        options = self.choices()
        result = {}
        for item, code in zip(batch, raw['codes'], strict=True):
            if not isinstance(code, str) or (code != '0' and code not in options):
                raise ValueError('Unexpected classification code.')
            if code == '0':
                result[item.id] = (None, item.name, 'AI: No requested category selected.')
            else:
                label, path = options[code]
                result[item.id] = (path, item.name, 'AI selected your category: ' + label)
        return result



_PROJECT_WORD = r'(?:project|proyecto)'
_PROJECT_LABEL = re.compile(
    r'(?:(?i:project|proyecto) ["“]?(?P<after>[A-Z][\w-]{2,31})["”]?|'
    r'(?P<before>[A-Z][\w-]{2,31}) (?i:project|proyecto))\b'
)
_TITLE_PROJECT = re.compile(
    r'^\s*(?:#+\s*)?(?:' + _PROJECT_WORD + r'\s+["“]?(?P<after>[\w-]+)|'
    r'(?P<before>[\w-]+)\s+' + _PROJECT_WORD + r')\b', re.I
)


def project_from_title(menu, excerpt):
    # Require an explicitly listed project and an unambiguous title.
    title = excerpt.splitlines()[0] if excerpt else ''
    if not (match := _TITLE_PROJECT.match(title)):
        return None
    key = (match['after'] or match['before']).casefold()
    projects = {}
    for label, path in menu.entries:
        for candidate in _PROJECT_LABEL.finditer(label):
            label_key = (candidate['after'] or candidate['before']).casefold()
            projects.setdefault(label_key, set()).add(path)
    paths = projects.get(key, ())
    if len(paths) != 1:
        return None
    # A second listed project in the file leaves membership to the classifier.
    if any(other != key and re.search(r'(?<!\w)' + re.escape(other) + r'(?!\w)', excerpt.casefold())
           for other in projects):
        return None
    return next(iter(paths))


def compile_menu(text, *, has_preferences, preserve_names):
    """Use only a complete routing list and an explicit request to keep names."""
    if not preserve_names or has_preferences:
        return None
    entries = []
    for raw in _SENTENCES.split(text):
        sentence = raw.strip().removesuffix('.').strip()
        if not sentence or _KEEP.fullmatch(sentence):
            continue
        move = _MOVE.fullmatch(sentence)
        if not move:
            return None
        clauses = _CLAUSES.split(move[1])
        if not all(_CLAUSE.fullmatch(clause.strip()) for clause in clauses):
            return None
        spec = compile_routes(sentence)
        if len(spec.semantic) + len(spec.filenames) != len(clauses) or spec.extensions:
            return None
        entries.extend(spec.semantic)
    if not 2 <= len(entries) <= 16:
        return None
    return RouteMenu(tuple(entries))
