"""Compile unambiguous literal routing clauses from user-authored instructions."""
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .rules import allowed_destination

_SENTENCES = re.compile(r'(?<=[.!?])\s+|[\r\n;]+')
_CLAUSES = re.compile(r',\s*(?:(?:and|y)\s+)?', re.I)
_PATH = r'(?:"[^"\r\n]+"|[^\s,"]+)'
_EXT = re.compile(r'\.?(\w{1,12})$', re.UNICODE)
_FORMATS = re.compile(r'(?:(?:organize|group|sort)\s+(?:strictly\s+)?by\s+extension|(?:organiza|agrupa|clasifica)\s+por\s+extensi[oó]n)\s*:\s*(.+)', re.I)
_MOVE = re.compile(r'(?:put|move|route|send|mueve|envía|enruta)\s+(.+)', re.I)
_CLAUSE = re.compile(r'(.+?)\s+(?:(?:goes|go)\s+)?(?:into|to|in|a|en)\s+(' + _PATH + r')', re.I)
_FILENAME = re.compile(r'(?:"([^"/\\]+)"|([^\s"/\\]+))')
_CONDITIONAL = re.compile(r'\b(?:if|unless|except|only|excepto|salvo|si)\b', re.I)


def _key(text):
    return unicodedata.normalize('NFC', text).casefold()


@dataclass(frozen=True)
class Routes:
    extensions: dict[str, str]
    filenames: dict[str, str]
    semantic: tuple[tuple[str, str], ...]

    def destination(self, name):
        return self.filenames.get(_key(name)) or self.extensions.get(_key(Path(name).suffix[1:]))


def compile_routes(text):
    extensions, filenames = {}, {}
    semantic = []
    for sentence in _SENTENCES.split(text):
        sentence = sentence.strip().removesuffix('.').strip()
        formats = _FORMATS.fullmatch(sentence)
        move = _MOVE.fullmatch(sentence)
        if not (formats or move):
            continue
        clauses = _CLAUSES.split((formats or move)[1])
        parsed = [_CLAUSE.fullmatch(clause.strip()) for clause in clauses]
        if any(item is None for item in parsed):
            continue
        for item in parsed:
            selector, target = item.groups()
            target = target.removeprefix('"').removesuffix('"')
            if _CONDITIONAL.search(selector):
                continue
            if len(target) > 180 or not allowed_destination(target) or '\\' in target:
                raise ValueError('Use a safe relative destination in routing instructions.')
            if formats:
                match = _EXT.fullmatch(selector)
                if not match or not match[1].isalnum():
                    continue
                index, key = extensions, _key(match[1])
            else:
                match = _FILENAME.fullmatch(selector)
                name = (match[1] or match[2]) if match else ''
                if not Path(name).suffix:
                    semantic.append((selector, target))
                    continue
                index, key = filenames, _key(name)
            if key in index and index[key] != target:
                raise ValueError('Conflicting explicit destinations. Specify one destination per file or extension.')
            index[key] = target
    return Routes(extensions, filenames, tuple(semantic))


def ground_destination(suggested, semantic_routes):
    """Expand only an unambiguous leaf explicitly authorized by the user."""
    if not suggested or '/' in suggested:
        return suggested
    matches = {path for _, path in semantic_routes if _key(path.rsplit('/', 1)[-1]) == _key(suggested)}
    if len(matches) == 1:
        return matches.pop()
    return suggested
