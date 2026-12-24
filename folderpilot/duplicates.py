"""Read-only exact-content duplicate detection for macOS and Linux.

Group by size, then stream SHA-256 only for candidate sizes. Directory and
file descriptors are opened without following symlinks inside the chosen root.
"""
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat

from .core import root_path

CHUNK_SIZE = 1024 * 1024


class ScanCancelled(Exception):
    """A cancelled scan never returns a partial duplicate report."""


@dataclass(frozen=True)
class Candidate:
    path: Path  # relative to root
    fingerprint: tuple

    @property
    def size(self):
        return self.fingerprint[2]


@dataclass(frozen=True)
class DuplicateGroup:
    size: int
    sha256: str
    files: tuple[Path, ...]
    fingerprints: tuple[tuple, ...] = ()

    @property
    def redundant_bytes(self):
        return self.size * (len(self.files) - 1)


@dataclass(frozen=True)
class DuplicateReport:
    root: Path
    groups: tuple[DuplicateGroup, ...]
    files_scanned: int
    files_hashed: int
    hardlinks_skipped: int
    excluded_entries: int
    issues: tuple[str, ...]
    identity: tuple = ()

    @property
    def redundant_bytes(self):
        return sum(group.redundant_bytes for group in self.groups)


def _fingerprint(s):
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _check(cancelled):
    if cancelled():
        raise ScanCancelled('Duplicate scan cancelled; no files changed.')


def _dir_flags():
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def _parent(root_fd, relative):
    fd = os.dup(root_fd)
    try:
        for part in relative.parts[:-1]:
            next_fd = os.open(part, _dir_flags(), dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def _hash(root_fd, candidate, cancelled):
    with _parent(root_fd, candidate.path) as parent:
        # NONBLOCK prevents a replaced regular file becoming a blocking FIFO.
        fd = os.open(candidate.path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            s = os.fstat(stream.fileno())
            if not stat.S_ISREG(s.st_mode) or _fingerprint(s) != candidate.fingerprint:
                raise OSError('File changed before hashing')
            digest = hashlib.sha256()
            remaining = candidate.size
            while remaining:
                _check(cancelled)
                chunk = stream.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise OSError('File shortened during hashing')
                digest.update(chunk)
                remaining -= len(chunk)
            if stream.read(1) or _fingerprint(os.fstat(stream.fileno())) != candidate.fingerprint:
                raise OSError('File changed during hashing')
            return digest.hexdigest()


def _still_current(root_fd, candidate):
    with _parent(root_fd, candidate.path) as parent:
        s = os.stat(candidate.path.name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(s.st_mode) or _fingerprint(s) != candidate.fingerprint:
            raise OSError('File changed since enumeration')


def scan_duplicates(folder, *, recursive=False, cancelled=lambda: False):
    """Return a snapshot report; never rename, move or delete any entries.

    Visible regular files only. Optional recursion skips dotted directories
    (including application bundles), symlinks and other devices. Hardlink aliases
    are not counted as independent copies. Errors are reported, not hidden.
    """
    if not all(hasattr(os, flag) for flag in ('O_NOFOLLOW', 'O_DIRECTORY', 'O_NONBLOCK')):
        raise RuntimeError('Safe duplicate scanning is currently supported on macOS and Linux.')
    root = root_path(folder)
    _check(cancelled)
    root_fd = os.open(root, _dir_flags())
    issues = []
    by_size = defaultdict(list)
    seen = set()
    excluded = hardlinks = hashed = 0
    try:
        device = os.fstat(root_fd).st_dev
        # Explicit stack of relative directories, not open descriptors.
        pending = [Path('.')]
        while pending:
            _check(cancelled)
            directory = pending.pop()
            try:
                with _parent(root_fd, directory / '_entry') as fd:
                    if os.fstat(fd).st_dev != device:
                        excluded += 1
                        continue
                    with os.scandir(fd) as entries:
                        for entry in sorted(entries, key=lambda e: e.name):
                            _check(cancelled)
                            path = directory / entry.name
                            if entry.name.startswith('.'):
                                excluded += 1
                                continue
                            try:
                                s = entry.stat(follow_symlinks=False)
                                if s.st_dev != device:
                                    excluded += 1
                                elif stat.S_ISDIR(s.st_mode) and recursive and '.' not in entry.name:
                                    pending.append(path)
                                elif not stat.S_ISREG(s.st_mode):
                                    excluded += 1
                                elif (s.st_dev, s.st_ino) in seen:
                                    hardlinks += 1
                                else:
                                    seen.add((s.st_dev, s.st_ino))
                                    by_size[s.st_size].append(Candidate(path, _fingerprint(s)))
                            except OSError as exc:
                                issues.append(f'{path}: {exc}')
            except OSError as exc:
                issues.append(f'{directory}: {exc}')
        groups = []
        for size, candidates in sorted(by_size.items()):
            _check(cancelled)
            if len(candidates) < 2:
                continue
            by_digest = defaultdict(list)
            for candidate in candidates:
                _check(cancelled)
                try:
                    digest = _hash(root_fd, candidate, cancelled)
                    hashed += 1
                    by_digest[digest].append(candidate)
                except OSError as exc:
                    issues.append(f'{candidate.path}: {exc}')
            for digest, matches in by_digest.items():
                if len(matches) < 2:
                    continue
                valid = []
                for candidate in matches:
                    _check(cancelled)
                    try:
                        _still_current(root_fd, candidate)
                        valid.append(candidate)
                    except OSError as exc:
                        issues.append(f'{candidate.path}: {exc}')
                if len(valid) > 1:
                    ordered = sorted(valid, key=lambda c: c.path)
                    groups.append(DuplicateGroup(size, digest, tuple(c.path for c in ordered),
                                                 tuple(c.fingerprint for c in ordered)))
        _check(cancelled)
        # Refuse to present results against a root that has been replaced.
        current = root.stat(follow_symlinks=False)
        opened = os.fstat(root_fd)
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise OSError('Selected directory changed during scan')
        return DuplicateReport(root, tuple(sorted(groups, key=lambda g: (-g.redundant_bytes, g.files))),
                               len(seen), hashed, hardlinks, excluded, tuple(issues),
                               (opened.st_dev, opened.st_ino))
    finally:
        os.close(root_fd)
