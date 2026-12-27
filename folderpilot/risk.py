"""Spot files whose move could break something, from names and folder contents only.

A risky file keeps its proposal but stays in place until the user allows it.
"""
from pathlib import Path
import stat

from .organization import classify, key

VERSION_CONTROL = {'.git', '.hg', '.svn', 'node_modules'}
PROJECT_FOLDERS = {'.xcodeproj', '.xcworkspace'}
MANIFESTS = {'package.json', 'pyproject.toml', 'setup.py', 'cargo.toml', 'go.mod', 'makefile',
             'cmakelists.txt', 'gemfile', 'composer.json', 'pom.xml', 'build.gradle', 'dockerfile'}
UNFINISHED = {'.crdownload', '.download', '.part', '.partial', '.opdownload', '.aria2'}
LINKED_MEDIA = {'.prproj', '.aep', '.drp', '.indd', '.blend', '.als', '.flp', '.rpp', '.c4d', '.ma', '.mb', '.fcpxml'}
APP_DATA = {'.sqlite', '.sqlite3', '.db', '.pst', '.ost', '.vmdk', '.vdi', '.qcow2', '.sparseimage'}
SYSTEM_ROOTS = ('/Applications', '/Library', '/System', '/usr', '/opt', '/bin', '/sbin', '/private/etc')
CLOUD_FOLDERS = ('Mobile Documents', 'CloudStorage')


def _system_folder(root):
    home = Path.home().resolve()
    library = home / 'Library'
    if root.is_relative_to(library):
        return not any(root.is_relative_to(library / name) for name in CLOUD_FOLDERS)
    return any(root.is_relative_to(folder) for folder in (*SYSTEM_ROOTS, home / 'Applications'))


def _link_targets(entries, root):
    """Names in this folder that a symbolic link in the same folder points to."""
    targets = set()
    for path in entries:
        try:
            if stat.S_ISLNK(path.lstat().st_mode):
                target = path.readlink()
                target = target if target.is_absolute() else root / target
                if target.parent == root:
                    targets.add(key(target.name))
        except OSError:
            continue
    return targets


def assess(root, entries):
    """Return {file name: reason} for the risky files directly inside root."""
    names = {key(p.name) for p in entries}
    suffixes = {p.suffix.lower() for p in entries}
    everything = ''
    if _system_folder(root):
        everything = 'macOS or your apps use this folder. Moving its files can stop them from working.'
    elif names & VERSION_CONTROL or suffixes & PROJECT_FOLDERS:
        everything = 'This folder looks like a software project. Moving its files can break it.'
    manifest = next((p.name for p in entries if key(p.name) in MANIFESTS), None)
    project = next((p.name for p in entries if p.suffix.lower() in LINKED_MEDIA), None)
    linked = _link_targets(entries, root)

    def reason(path):
        name, suffix = key(path.name), path.suffix.lower()
        if suffix in UNFINISHED:
            return 'This download may not be finished.'
        if name.startswith('~$'):
            return 'Temporary file of a document that is open.'
        if {'~$' + name, '~$' + name[2:], f'.~lock.{name}#'} & names:
            return 'This document looks open in another app.'
        if everything:
            return everything
        if name in linked:
            return 'A link in this folder points to this file and would stop working.'
        if suffix in APP_DATA or {name + '-wal', name + '-journal'} & names:
            return 'App data. The app that uses it may not find it after the move.'
        if suffix in LINKED_MEDIA:
            return 'Project file. It may lose track of the media it links to.'
        category = classify(path)
        if project and category in ('Images', 'Videos', 'Audio'):
            return f'{project} may link to this file and stop finding it.'
        if manifest and (name in MANIFESTS or category == 'Code'):
            return f'It may belong to a software project ({manifest}).'
        if suffix in ('.html', '.htm') and any(key(path.stem) + end in names for end in ('_files', '_archivos')):
            return 'Saved web page. Its folder of images would stay behind.'
        return ''

    return {p.name: text for p in entries if (text := reason(p))}
