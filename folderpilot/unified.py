"""Coordinate review choices with the normal organization and duplicate engines."""
from dataclasses import dataclass, replace
from uuid import uuid4

from .execution import apply
from .resolution import resolve, validate


@dataclass(frozen=True)
class UnifiedResult:
    batch: str
    issues: tuple[str, ...]


def duplicate_actions(report, decisions):
    """Map group members to their reviewed disposition."""
    return {
        str(path): 'Retain copy' if path == decision.keeper else
        {'review': 'Review Folder', 'trash': 'Trash'}[decision.action]
        for group, decision in zip(report.groups, decisions)
        if decision.action != 'keep_all'
        for path in group.files
    }


def organization_plan(plan, report, decisions):
    if report.root != plan.root or report.identity != plan.identity:
        raise ValueError('The duplicate and organization previews must use the same folder.')
    decisions = tuple(decisions)
    validate(report, decisions)
    dispositions = duplicate_actions(report, decisions)
    moves_by_source = {move.source: move for move in plan.moves}
    for group, decision in zip(report.groups, decisions):
        if decision.action == 'keep_all':
            continue
        for path, fingerprint in zip(group.files, group.fingerprints):
            move = moves_by_source.get(str(path))
            if move is None:
                continue
            if move.status in ('skipped', 'blocked') and path != decision.keeper:
                raise ValueError(f'{move.source} is excluded. Keep it as the retained copy or choose Keep All.')
            if (move.fingerprint != fingerprint[:4] or
                    (move.source_ctime_ns is not None and move.source_ctime_ns != fingerprint[4])):
                raise ValueError(f'{move.source} changed between analysis steps. Run a new analysis.')
    # Removing any member from the move plan ensures that the keeper survives
    # even when the duplicate engine skips a stale group or Trash fails.
    return replace(plan, moves=tuple(m for m in plan.moves if m.source not in dispositions))


def apply_unified(plan, report, decisions, history, *, confirmed=False, trash_backend=None):
    if not confirmed:
        raise ValueError('Explicit confirmation required.')
    decisions = tuple(decisions)
    moves = organization_plan(plan, report, decisions)
    if any(move.status == 'conflict' for move in moves.moves):
        raise ValueError('Resolve destination conflicts before applying.')
    batch = uuid4().hex
    result = resolve(report, decisions, history, confirmed=True, trash_backend=trash_backend, batch=batch)
    if any(move.status == 'ready' for move in moves.moves):
        apply(moves, history, batch=batch)
    return UnifiedResult(batch, result.issues)
