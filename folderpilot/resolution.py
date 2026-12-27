"""Explicit duplicate resolution, with exclusive staging and a local journal.

Not a transaction across groups. Never permanently unlink user files. Designed
for private, non-concurrently modified folders on macOS/Linux.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import stat
import uuid

from .core import Move, Plan
from .dates import read_added, write_added
from .history import check_database_location
from .duplicates import Candidate, _hash, _parent, _still_current
from .execution import (_directory, _locked_root, _identity, _check_destination,
                        _check_source, _rename_exclusive, _sync_rename)

ACTIONS = ('review', 'trash', 'keep_all')

@dataclass(frozen=True)
class Decision:
    action: str = 'keep_all'
    keeper: Path | None = None

@dataclass(frozen=True)
class Result:
    batch: str | None
    issues: tuple[str, ...]


def recommend(group):
    """Prefer already-organized files; then a stable alphabetical tie-break."""
    return min(group.files, key=lambda p: (-len(p.parts), str(p).casefold(), str(p)))


def validate(report, decisions):
    if len(decisions) != len(report.groups):
        raise ValueError('One decision is required per group.')
    if not report.identity:
        raise ValueError('Scan again before resolving.')
    seen = set()
    for group, decision in zip(report.groups, decisions):
        if decision.action not in ACTIONS:
            raise ValueError('Unknown action.')
        if len(group.files) < 2 or len(group.files) != len(group.fingerprints):
            raise ValueError('Invalid duplicate snapshot.')
        for path in group.files:
            if path.is_absolute() or not path.parts or any(x in ('.', '..') for x in path.parts) or path in seen:
                raise ValueError('Invalid or repeated path in snapshot.')
            seen.add(path)
        if decision.action != 'keep_all' and decision.keeper not in group.files:
            raise ValueError('Select one original to keep in every active group.')


def _system_trash(path):
    from send2trash import send2trash
    send2trash(str(path))


def _verify(fd, candidate, digest):
    if _hash(fd, candidate, lambda: False) != digest:
        raise ValueError(f'{candidate.path}: content no longer matches; scan again.')
    _still_current(fd, candidate)


def resolve(report, decisions, history, *, confirmed=False, trash_backend=None, batch=None):
    """Resolve approved groups. Failed trash calls leave review copies when possible.

    The backend is injectable for tests; real Trash is never exercised in tests.
    Review moves can be undone using the existing history.
    """
    decisions = tuple(decisions)
    validate(report, decisions)
    if not confirmed:
        raise ValueError('Explicit confirmation required.')
    if all(d.action == 'keep_all' for d in decisions):
        return Result(None, ())
    if any(d.action == 'trash' for d in decisions) and trash_backend is None:
        from send2trash import send2trash  # fail before moving if unavailable
        trash_backend = _system_trash
    check_database_location(report.root, history.path)
    staging_id = uuid.uuid4().hex
    batch = batch or staging_id
    category = '.folderpilot-review-' + staging_id
    plan = Plan(report.root, report.identity, ())
    issues = []
    with _locked_root(report.root, report.identity) as root:
        # Private, unique staging/review folder; excluded by both scanners.
        os.mkdir(category, mode=0o700, dir_fd=root)
        os.fsync(root)
        with _directory(category, parent=root) as dest:
            stage_identity = _identity(dest)
            history.record_directory(batch, plan, category, stage_identity)
            for group, decision in zip(report.groups, decisions):
                if decision.action == 'keep_all':
                    continue
                candidates = dict(zip(group.files, (Candidate(p, f) for p, f in zip(group.files, group.fingerprints))))
                keeper = candidates[decision.keeper]
                try:
                    for candidate in candidates.values():
                        _verify(root, candidate, group.sha256)
                except (OSError, ValueError) as exc:
                    issues.append(f'Group skipped: {exc}')
                    continue
                for candidate in candidates.values():
                    if candidate == keeper:
                        continue
                    # UUID names avoid collisions even for equal names in separate folders.
                    name = uuid.uuid4().hex[:12] + "-" + candidate.path.name
                    if len(os.fsencode(name)) > 255:
                        name = uuid.uuid4().hex + candidate.path.suffix[:16]
                    move = Move(str(candidate.path), category, name, candidate.fingerprint[:4])
                    row = history.record(batch, plan, move)
                    renamed = False
                    try:
                        _verify(root, keeper, group.sha256)
                        _verify(root, candidate, group.sha256)
                        with _parent(root, candidate.path) as parent:
                            _check_destination(dest, name)
                            added = read_added(parent, candidate.path.name)
                            history.prepare(row, _identity(parent), stage_identity, added=added)
                            _check_source(parent, candidate.path.name, move.fingerprint, candidate.fingerprint[-1])
                            _rename_exclusive(parent, candidate.path.name, dest, name)
                            renamed = True
                            write_added(dest, name, added)
                            moved = _check_source(dest, name, move.fingerprint)
                            _sync_rename(parent, dest)
                    except (OSError, ValueError) as exc:
                        if renamed:
                            raise
                        history.transition(row, 'pending', 'failed', str(exc))
                        issues.append(f'{candidate.path}: {exc}')
                        continue
                    history.transition(row, 'pending', 'moved', 'Duplicate review copy',
                                       moved_ctime_ns=moved.st_ctime_ns)
                    if decision.action == 'trash':
                        # Revalidate the keeper and staged copy before invoking the OS.
                        try:
                            _verify(root, keeper, group.sha256)
                            with _directory(report.root, identity=report.identity) as current:
                                with _directory(category, parent=current, identity=stage_identity) as current_dest:
                                    _check_source(current_dest, name, move.fingerprint, moved.st_ctime_ns)
                        except (OSError, ValueError) as exc:
                            issues.append(f'{candidate.path}: kept in review; {exc}')
                            continue
                        history.transition(row, 'moved', 'trash_pending', 'Inspect review folder and system Trash if interrupted.')
                        try:
                            trash_backend(report.root / category / name)
                        except Exception as exc:
                            detail = f'Trash failed: {exc}'
                            try:
                                _check_source(dest, name, move.fingerprint, moved.st_ctime_ns)
                            except (OSError, ValueError):
                                history.transition(row, 'trash_pending', 'trash_uncertain', detail)
                            else:
                                history.transition(row, 'trash_pending', 'moved', detail + '; retained in review')
                            issues.append(f'{candidate.path}: {detail}')
                        else:
                            try:
                                _check_source(dest, name, move.fingerprint, moved.st_ctime_ns)
                            except FileNotFoundError:
                                os.fsync(dest)
                                history.transition(row, 'trash_pending', 'trashed', 'Use system Trash to recover; no FolderPilot Undo.')
                            except (OSError, ValueError) as exc:
                                history.transition(row, 'trash_pending', 'trash_uncertain', str(exc))
                                issues.append(f'{candidate.path}: could not verify Trash result')
                            else:
                                history.transition(row, 'trash_pending', 'moved', 'Trash did not remove staged copy; retained in review')
                                issues.append(f'{candidate.path}: retained in review')
    # Empty review folders stay for predictable inspection until Undo removes them.
    return Result(batch, tuple(issues))
