"""Read-only planner, editable destinations, and explicit conflict resolution."""
from dataclasses import dataclass, replace
from pathlib import Path
import stat
import os
from .filetypes import matches, normalize_types
from .risk import assess
from .rules import active_rules, allowed_destination
from .organization import (CATEGORIES, EXTENSIONS, key, classify, allowed_folder_name,
                           profile_folders, profile_subfolders, choose_route, choose_subfolder)


def signature(s):
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)


@dataclass(frozen=True)
class Move:
    source: str
    category: str  # destination folder, kept for journal compatibility
    name: str
    fingerprint: tuple
    status: str = 'ready'
    reason: str = ''
    classification: str = ''
    explanation: str = ''
    destination_identity: tuple | None = None
    destination_chain: tuple = ()  # identities of each existing path component, None if absent
    source_ctime_ns: int | None = None
    risk: str = ''  # why moving this file could break something
    risk_allowed: bool = False

    @property
    def held(self):
        """A risky move waits for the user and is never executed until allowed."""
        return bool(self.risk) and not self.risk_allowed


@dataclass(frozen=True)
class Plan:
    root: Path
    identity: tuple
    moves: tuple[Move, ...]
    skipped: tuple[str, ...] = ()
    mode: str = 'hybrid'
    filtered: int = 0  # regular files left out by the file type filter


def root_path(folder):
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Select a directory.')
    if root == Path(root.anchor) or root == Path.home().resolve():
        raise ValueError('Select a specific subfolder, not the filesystem root or home directory.')
    return root


def entry_index(entries):
    index = {}
    for p in entries:
        index.setdefault(key(p.name), []).append(p)
    return index


def destination(root, name, index):
    if not allowed_destination(name):
        raise ValueError('Use visible relative folder names without dots or traversal.')
    parts, chain = [], []
    current = root
    for part in name.split('/'):
        matching = index.get(key(part), [])
        if not matching:
            parts.append(part)
            chain.append(None)
            index = {}
            continue
        if len(matching) != 1:
            raise ValueError('Category is not a unique real directory.')
        p = matching[0]
        s = p.lstat()
        if not stat.S_ISDIR(s.st_mode):
            raise ValueError('Category is not a unique real directory.')
        parts.append(p.name)
        chain.append((s.st_dev, s.st_ino))
        current = p
        index = entry_index(current.iterdir())
    return '/'.join(parts), chain[-1], set(index), tuple(chain)


def _align_new_folders(moves, last=None):
    """Give new folders that differ only in letter case one spelling.

    The first active move decides; an edited move (last) adopts the others' spelling.
    """
    moves = list(moves)
    spelling = {}
    for i in sorted(range(len(moves)), key=lambda i: i == last):
        move = moves[i]
        if move.status not in ('ready', 'conflict') or not move.destination_chain:
            continue
        parts, prefix = [], ()
        for part, identity in zip(move.category.split('/'), move.destination_chain):
            prefix += (key(part),)
            parts.append(part if identity is not None else spelling.setdefault(prefix, part))
        if '/'.join(parts) != move.category:
            moves[i] = replace(move, category='/'.join(parts))
    return tuple(moves)


def preview(folder, mode='hybrid', routes=None, *, rules=(), adviser=None, types=()):
    if mode not in ('hybrid', 'standard'):
        raise ValueError('Choose hybrid or standard organization.')
    types = normalize_types(types)
    routes = dict(routes or {})
    for cat, name in routes.items():
        if cat not in (*CATEGORIES, 'Other') or not allowed_folder_name(name):
            raise ValueError(f'Invalid category override: {cat}={name}')
    root = root_path(folder)
    root_stat = root.stat()
    personal = active_rules(rules, root)
    entries = sorted(root.iterdir(), key=lambda p: (key(p.name), p.name))
    index = entry_index(entries)
    profiles = profile_folders(entries, index) if mode == 'hybrid' else []
    # A filtered plan focuses on one kind of file, so it also considers nested folders.
    subfolders = profile_subfolders(root) if types and mode == 'hybrid' else []
    risks = assess(root, entries)
    targets = {}
    moves, skipped, filtered = [], [], 0
    for p in entries:
        s = p.lstat()
        if p.name.startswith('.') or not stat.S_ISREG(s.st_mode):
            skipped.append(p.name)
            continue
        if not matches(p.name, types):
            filtered += 1
            continue
        cat = classify(p)
        route = choose_route(cat, index, profiles, mode)
        if subfolders and key(route.folder) not in index:
            route = choose_subfolder(cat, subfolders) or route
        name = routes.get(cat, route.folder)
        explanation = f'User category override: {cat}.' if cat in routes else route.explanation
        rule = None
        if cat not in routes:
            rule = next((r for r in personal if r.matches(p.name, cat)), None)
            if rule:
                explanation = f'Personal rule: {rule.label} ({rule.kind}: {rule.pattern}).'
                if rule.action == 'skip':
                    moves.append(Move(p.name, '', p.name, signature(s), 'skipped',
                                      'Excluded by personal rule.', cat, explanation))
                    continue
                name = rule.destination
        proposed_name = p.name
        if adviser is not None and rule is None and cat not in routes:
            suggestion = adviser(root, p.name, signature(s), cat, name)
            if suggestion is not None:
                name, proposed_name, explanation = suggestion
                if name is None:
                    moves.append(Move(p.name, '', p.name, signature(s), 'skipped',
                                      'Suggested to keep in original location.', cat, explanation))
                    continue
        try:
            if key(name) not in targets:
                targets[key(name)] = destination(root, name, index)
            name, identity, occupied, chain = targets[key(name)]
        except (OSError, ValueError) as exc:
            moves.append(Move(p.name, name, p.name, signature(s), 'blocked', str(exc), cat, explanation))
            continue
        conflict = key(proposed_name) in occupied
        moves.append(Move(p.name, name, proposed_name, signature(s), 'conflict' if conflict else 'ready',
                          'Destination name already exists.' if conflict else '', cat, explanation,
                          identity, chain, source_ctime_ns=s.st_ctime_ns,
                          risk=risks.get(p.name, '')))
        occupied.add(key(proposed_name))
    return Plan(root, (root_stat.st_dev, root_stat.st_ino), _align_new_folders(moves), tuple(skipped), mode, filtered)


def _update(plan, index, move):
    moves = plan.moves[:index] + (move,) + plan.moves[index+1:]
    return replace(plan, moves=_align_new_folders(moves, last=index))


def change_destination(plan, index, folder):
    move = plan.moves[index]
    name, identity, occupied, chain = destination(plan.root, folder, entry_index(plan.root.iterdir()))
    # Include reserved paths, but never treat skipped/blocked moves as active.
    occupied.update(key(m.name) for j, m in enumerate(plan.moves) if j != index and
                    m.status in ('ready', 'conflict') and key(m.category) == key(name))
    conflict = key(move.name) in occupied
    return _update(plan, index, replace(move, category=name, name=move.name,
                   status='conflict' if conflict else 'ready',
                   reason='Destination name already exists.' if conflict else '',
                   explanation='Destination selected by user.', destination_identity=identity, destination_chain=chain))


def send_all(plan, folder):
    """Send every active file of the plan to one folder, new or existing at any depth."""
    name, identity, occupied, chain = destination(plan.root, folder, entry_index(plan.root.iterdir()))
    moves = []
    for move in plan.moves:
        if move.status in ('ready', 'conflict', 'blocked'):
            conflict = key(move.name) in occupied
            occupied.add(key(move.name))
            move = replace(move, category=name, status='conflict' if conflict else 'ready',
                           reason='Destination name already exists.' if conflict else '',
                           explanation='Destination selected by user.',
                           destination_identity=identity, destination_chain=chain)
        moves.append(move)
    return replace(plan, moves=_align_new_folders(moves))


def allow_risk(plan, sources):
    """Record the user's choice: risky files named in sources may move; the rest stay."""
    sources = set(sources)
    return replace(plan, moves=tuple(replace(m, risk_allowed=m.source in sources) if m.risk else m
                                     for m in plan.moves))


def skip_move(plan, index):
    return _update(plan, index, replace(plan.moves[index], status='skipped', reason='Skipped by user.'))


def resolve_conflict(plan, index, action):
    move = plan.moves[index]
    if move.status != 'conflict':
        raise ValueError('Only conflicts can be resolved.')
    if action == 'skip':
        return skip_move(plan, index)
    if action != 'rename':
        raise ValueError('Choose skip or rename.')
    name, identity, occupied, chain = destination(plan.root, move.category, entry_index(plan.root.iterdir()))
    if (move.destination_chain and chain != move.destination_chain) or (move.destination_identity is not None and identity != move.destination_identity):
        raise ValueError('Category changed; analyze again.')
    occupied.update(key(m.name) for j, m in enumerate(plan.moves) if j != index and
                    m.status in ('ready', 'conflict') and key(m.category) == key(move.category))
    path = Path(move.name)
    i = 1
    while True:
        suffix = f' ({i}){path.suffix}'
        limit = 255 - len(os.fsencode(suffix))
        stem = path.stem
        while stem and len(os.fsencode(stem)) > limit:
            stem = stem[:-1]
        if not stem:
            raise ValueError('Filename extension leaves no room for a conflict suffix; skip or rename manually.')
        new_name = stem + suffix
        if key(new_name) not in occupied:
            break
        i += 1
    return _update(plan, index, replace(move, category=name, name=new_name, status='ready',
                   reason='Keep both: approved rename.', destination_identity=identity, destination_chain=chain))


def change_filename(plan, index, filename):
    """Edit a proposed basename, preserving the original extension."""
    move = plan.moves[index]
    if move.status not in ('ready', 'conflict'):
        raise ValueError('Select a ready or conflicting move.')
    if (not filename or filename.startswith('.') or any(c in filename for c in '/\\:\x00') or
            any(ord(c)<32 for c in filename) or len(filename.encode('utf-8'))>240 or
            Path(filename).suffix != Path(move.source).suffix):
        raise ValueError('Use a safe filename with the original extension.')
    name, identity, occupied, chain = destination(plan.root, move.category, entry_index(plan.root.iterdir()))
    if chain != move.destination_chain:
        raise ValueError('Destination changed; analyze again.')
    occupied.update(key(m.name) for j,m in enumerate(plan.moves) if j != index and m.status in ('ready','conflict') and key(m.category)==key(name))
    conflict = key(filename) in occupied
    return _update(plan, index, replace(move, name=filename, status='conflict' if conflict else 'ready',
                   reason='Destination name already exists.' if conflict else 'Name selected by user.'))
