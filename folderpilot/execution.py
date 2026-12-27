"""Exclusive atomic rename on macOS/Linux; never fall back to overwrite."""
import ctypes
import errno
import json
import os
import stat
import sys
import uuid
from contextlib import contextmanager, ExitStack
from pathlib import Path
from .core import signature, key
from .dates import read_added, write_added
from .duplicates import _parent
from .history import check_database_location


def _rename_exclusive(src_fd, src, dst_fd, dst):
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        func = getattr(libc, 'renameatx_np', None)
        flag = 4  # RENAME_EXCL (Darwin)
    elif sys.platform.startswith('linux'):
        func = getattr(libc, 'renameat2', None)
        flag = 1  # RENAME_NOREPLACE (Linux)
    else:
        func = None
    if func is None:
        raise OSError(errno.ENOTSUP, 'Safe exclusive rename is unavailable on this platform.')
    func.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    func.restype = ctypes.c_int
    if func(src_fd, os.fsencode(src), dst_fd, os.fsencode(dst), flag) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _component(name):
    if not name or name in ('.', '..') or '/' in name or '\x00' in name:
        raise ValueError('Invalid path component.')
    return name


def _identity(fd):
    s = os.fstat(fd)
    return s.st_dev, s.st_ino


@contextmanager
def _directory(path, *, parent=None, identity=None, create=False):
    if parent is not None:
        _component(path)
        if create:
            try:
                os.mkdir(path, dir_fd=parent)
            except FileExistsError:
                pass
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path, flags, dir_fd=parent)
    try:
        if identity is not None and _identity(fd) != tuple(identity):
            raise ValueError('Selected folder changed; analyze again.')
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _locked_root(path, identity=None):
    """Prevent overlapping FolderPilot writes across processes and nested roots."""
    try:
        import fcntl
    except ImportError as exc:
        raise OSError(errno.ENOTSUP, 'Safe filesystem operations require macOS or Linux.') from exc
    path = Path(path)
    if not path.is_absolute() or len(path.parts) < 2:
        raise ValueError('Select a folder below the filesystem root.')
    with ExitStack() as stack:
        fd = stack.enter_context(_directory(path.anchor))
        try:
            for part in path.parts[1:]:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fd = stack.enter_context(_directory(part, parent=fd))
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('FolderPilot is already changing this folder or a related folder.') from exc
        if identity is not None and _identity(fd) != tuple(identity):
            raise ValueError('Selected folder changed; analyze again.')
        yield fd


def _check_source(fd, name, fingerprint, ctime_ns=None):
    """Require the same unedited file. Pass ctime_ns only where the copy may be discarded:
    Finder tags and opening a file change it without touching the content."""
    s = os.stat(_component(name), dir_fd=fd, follow_symlinks=False)
    if (not stat.S_ISREG(s.st_mode) or signature(s) != tuple(fingerprint)
            or (ctime_ns is not None and s.st_ctime_ns != ctime_ns)):
        raise ValueError('File changed since preview or move; analyze again.')
    return s


def _check_destination(fd, name):
    _component(name)
    if any(key(existing) == key(name) for existing in os.listdir(fd)):
        raise FileExistsError('Destination already exists; nothing overwritten.')


def _sync_rename(src_fd, dst_fd):
    os.fsync(dst_fd)
    if _identity(src_fd) != _identity(dst_fd):
        os.fsync(src_fd)


@contextmanager
def _planned_destination(root, move, created, on_create):
    """Open all components without following links; pin existing identities."""
    parts = move.category.split('/')
    chain = move.destination_chain or (move.destination_identity,)
    if len(parts) != len(chain):
        raise ValueError('Invalid destination plan.')
    with ExitStack() as stack:
        fd = root
        for i, (part, identity) in enumerate(zip(parts, chain)):
            prefix = tuple(key(p) for p in parts[:i+1])
            names = [n for n in os.listdir(fd) if key(n) == key(part)]
            if identity is None and prefix not in created:
                if names:
                    raise ValueError('New destination appeared after preview; analyze again.')
                os.mkdir(_component(part), dir_fd=fd)
                os.fsync(fd)
                fd = stack.enter_context(_directory(part, parent=fd))
                created[prefix] = _identity(fd)
                on_create('/'.join(parts[:i+1]), created[prefix])
            else:
                if names != [part]:
                    raise ValueError('Destination changed; analyze again.')
                fd = stack.enter_context(_directory(part, parent=fd, identity=identity or created[prefix]))
        yield fd

@contextmanager
def _open_destination(root, category, identity=None):
    with ExitStack() as stack:
        fd = root
        for part in category.split('/'):
            fd = stack.enter_context(_directory(part, parent=fd))
        if identity is not None and _identity(fd) != tuple(identity):
            raise ValueError('The recorded destination folder changed.')
        yield fd


def _original_path(row):
    raw = row['source']
    for part in raw.split('/'):
        _component(part)
    return Path(raw)


def _optional_json(row, column):
    value = row[column]
    return json.loads(value) if value is not None else None


def _check_original_parent(fd, row):
    identity = _optional_json(row, 'source_parent')
    if identity is not None and _identity(fd) != tuple(identity):
        raise ValueError('The recorded original folder changed.')


def apply(plan, history, *, batch=None):
    check_database_location(plan.root, history.path)
    if any(m.status == 'conflict' for m in plan.moves):
        raise ValueError('Resolve every conflict before applying.')
    batch = batch or uuid.uuid4().hex
    created = {}

    def on_create(path, identity):
        history.record_directory(batch, plan, path, identity)

    with _locked_root(plan.root) as root:
        for m in plan.moves:
            if m.status != 'ready' or m.held:
                continue
            row = history.record(batch, plan, m)
            renamed = False
            try:
                if _identity(root) != tuple(plan.identity):
                    raise ValueError('Selected folder changed; analyze again.')
                _check_source(root, m.source, m.fingerprint)
                with _planned_destination(root, m, created, on_create) as dest:
                    _check_destination(dest, m.name)
                    added = read_added(root, m.source)
                    history.prepare(row, _identity(root), _identity(dest), added=added)
                    _check_source(root, m.source, m.fingerprint)
                    _rename_exclusive(root, m.source, dest, m.name)
                    renamed = True
                    write_added(dest, m.name, added)
                    moved = _check_source(dest, m.name, m.fingerprint)
                    _sync_rename(root, dest)
            except (OSError, ValueError) as exc:
                if renamed:
                    # Keep the durable intent for inspection if the rename happened
                    # but the filesystem could not confirm persistence.
                    raise
                history.transition(row, 'pending', 'failed', str(exc))
            else:
                history.transition(row, 'pending', 'moved', moved_ctime_ns=moved.st_ctime_ns)
    return batch


def _entry_state(fd, name, fingerprint, ctime_ns=None):
    try:
        entry = _check_source(fd, name, fingerprint, ctime_ns)
    except FileNotFoundError:
        return 'absent', None
    except ValueError:
        return 'different', None
    return 'matches', entry.st_ctime_ns


def _reconcile(root, row):
    state = row['state']
    destination_parent = _optional_json(row, 'destination_parent')
    original = _original_path(row)
    fingerprint = json.loads(row['fingerprint'])
    if row['source_parent'] is None or destination_parent is None:
        # Legacy or unprepared record. There is no verified path pair, but a move
        # cannot have happened while the same file is still at its original path.
        if state == 'pending':
            with _parent(root, original) as source:
                if _entry_state(source, original.name, fingerprint)[0] == 'matches':
                    return 'failed', 'Interrupted before the move started. The original is still in place.', None
        return None
    with _parent(root, original) as source, _open_destination(root, row['category'], destination_parent) as dest:
        _check_original_parent(source, row)
        source_state, _ = _entry_state(source, original.name, fingerprint)
        ctime = row['moved_ctime_ns'] if state == 'trash_pending' else None
        destination_state, destination_ctime = _entry_state(dest, row['name'], fingerprint, ctime)
        paths = source_state, destination_state
        if state == 'trash_pending':
            if paths == ('absent', 'matches'):
                return 'moved', 'Copy still in the review folder. Trash was not retried.', destination_ctime
            return 'trash_uncertain', 'Inspect the review folder and system Trash. FolderPilot cannot confirm where the copy went.', None
        if paths == ('matches', 'absent'):
            write_added(source, original.name, _optional_json(row, 'added_time'))
            _sync_rename(dest, source)
            if state == 'pending':
                return 'failed', 'Interrupted before the move completed. The original is still in place.', None
            return 'undone', 'Recovered an Undo that had already restored the original.', None
        if paths == ('absent', 'matches'):
            write_added(dest, row['name'], _optional_json(row, 'added_time'))
            _, destination_ctime = _entry_state(dest, row['name'], fingerprint)
            _sync_rename(source, dest)
            if state == 'pending':
                return 'moved', 'Recovered a move that had already completed.', destination_ctime
            return 'undo_failed', 'Interrupted before Undo completed. The moved file is still in place.', destination_ctime
        return None


def recover(history, batch=None):
    """Reconcile interrupted journal entries without moving or deleting files."""
    recovered = 0
    for snapshot in history.rows(batch, interrupted=True):
        try:
            with _locked_root(snapshot['root'], json.loads(snapshot['root_identity'])) as root:
                row = history.operation(snapshot['id'])
                if row is None or row['state'] != snapshot['state']:
                    continue
                result = _reconcile(root, row)
                if result is not None:
                    state, detail, ctime = result
                    history.transition(row['id'], row['state'], state, detail, moved_ctime_ns=ctime)
                    recovered += 1
        except (OSError, ValueError, TypeError):
            # Leave the intent visible if the root is locked, directory identities
            # changed, or a path cannot be inspected reliably.
            continue
    return recovered


def undo(batch, history):
    recover(history, batch)
    for snapshot in history.rows(batch):
        if snapshot['state'] not in ('moved', 'undo_failed'):
            continue
        try:
            with _locked_root(snapshot['root'], json.loads(snapshot['root_identity'])) as root:
                row = history.operation(snapshot['id'])
                if row is None or row['state'] != snapshot['state']:
                    continue
                _undo_move(history, root, row)
        except (OSError, ValueError) as exc:
            # A lock or root-open error does not imply an Undo was attempted.
            raise ValueError(f'Could not finish Undo: {exc}') from exc
    _remove_created_directories(batch, history)
    return history.rows(batch)


def _remove_created_directories(batch, history):
    """Remove folders this batch created, only while they are the same and empty.

    rmdir refuses a folder with any entry, hidden files included. Folders that an
    unfinished operation still refers to stay, so it can be retried or inspected.
    """
    directories = [row for row in history.directories(batch) if row['state'] == 'created']
    if not directories:
        return
    in_use = [(row['root'], row['category']) for row in history.rows()
              if row['state'] not in ('undone', 'failed', 'trashed')]
    for row in sorted(directories, key=lambda row: row['path'].count('/'), reverse=True):
        path = row['path']
        if any(root == row['root'] and (category == path or category.startswith(path + '/'))
               for root, category in in_use):
            continue
        try:
            with _locked_root(row['root'], json.loads(row['root_identity'])) as root:
                relative = Path(path)
                with _parent(root, relative) as parent:
                    with _directory(relative.name, parent=parent, identity=json.loads(row['identity'])):
                        pass
                    os.rmdir(relative.name, dir_fd=parent)
                    os.fsync(parent)
        except (OSError, ValueError):
            continue
        history.directory_removed(row['id'])


def _undo_move(history, root, row):
    history.transition(row['id'], row['state'], 'undo_pending')
    renamed = False
    try:
        destination = _optional_json(row, 'destination_parent')
        with _open_destination(root, row['category'], destination) as dest:
            fingerprint = json.loads(row['fingerprint'])
            _check_source(dest, row['name'], fingerprint)
            relative = _original_path(row)
            with _parent(root, relative) as original_parent:
                _check_original_parent(original_parent, row)
                _check_destination(original_parent, relative.name)
                if row['source_parent'] is None or destination is None:
                    history.prepare(row['id'], _identity(original_parent), _identity(dest), state='undo_pending')
                _check_source(dest, row['name'], fingerprint)
                added = _optional_json(row, 'added_time') or read_added(dest, row['name'])
                _rename_exclusive(dest, row['name'], original_parent, relative.name)
                renamed = True
                write_added(original_parent, relative.name, added)
                _sync_rename(dest, original_parent)
    except (OSError, ValueError) as exc:
        if renamed:
            raise
        detail = ('The file is no longer where this batch put it. If a newer batch moved it, undo that batch first.'
                  if isinstance(exc, FileNotFoundError) else str(exc))
        history.transition(row['id'], 'undo_pending', 'undo_failed', detail)
    else:
        history.transition(row['id'], 'undo_pending', 'undone')
