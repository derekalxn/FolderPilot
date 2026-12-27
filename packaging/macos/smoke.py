"""Copy the app out of a locally built ZIP or disk image and launch it with a disposable database."""
import argparse
from contextlib import closing
from pathlib import Path
import os
import plistlib
import signal
import sqlite3
import subprocess
import tempfile
import time


def wait_for_window(is_running, database):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if database.is_file():
            try:
                with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
                    assert db.execute('SELECT COUNT(*) FROM operations').fetchone() == (0,)
            except sqlite3.OperationalError:
                pass
            else:
                time.sleep(1)
                if is_running():
                    return
        time.sleep(0.2)
    raise RuntimeError('FolderPilot did not initialize its test history and remain open within 20 seconds.')


def app_pids(executable):
    listing = subprocess.run(['/bin/ps', '-axww', '-o', 'pid=,command='], check=True, capture_output=True,
                             text=True, timeout=5).stdout
    expected = str(executable)
    return [int(pid) for pid, command in (line.strip().split(None, 1) for line in listing.splitlines())
            if command == expected]


def check_launch_services(bundle, env, database):
    executable = bundle / 'Contents/MacOS/FolderPilot'
    command = ['/usr/bin/open', '-n', '-F', '-g']
    for key, value in env.items():
        command.extend(['--env', f'{key}={value}'])
    subprocess.run([*command, str(bundle)], check=True, timeout=20)
    try:
        wait_for_window(lambda: bool(app_pids(executable)), database)
    finally:
        for pid in app_pids(executable):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                continue


def unpack(archive, root):
    if archive.suffix != '.dmg':
        subprocess.run(['/usr/bin/ditto', '-x', '-k', archive, root], check=True, timeout=60)
        return
    mount = root / 'mount'
    mount.mkdir()
    subprocess.run(['/usr/bin/hdiutil', 'attach', '-quiet', '-readonly', '-nobrowse', '-noautoopen',
                    '-mountpoint', mount, archive], check=True, timeout=60)
    try:
        assert os.readlink(mount / 'Applications') == '/Applications', 'Missing link to Applications'
        assert (mount / '.VolumeIcon.icns').is_file(), 'Missing disk image icon'
        subprocess.run(['/usr/bin/ditto', mount / 'FolderPilot.app', root / 'FolderPilot.app'], check=True, timeout=60)
    finally:
        subprocess.run(['/usr/bin/hdiutil', 'detach', '-quiet', mount], check=True, timeout=30)


def smoke(archive, *, launch_services=False):
    with tempfile.TemporaryDirectory(prefix='folderpilot-bundle-') as directory:
        root = Path(directory).resolve()
        unpack(archive, root)
        bundle = root / 'FolderPilot.app'
        subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', bundle], check=True, timeout=30)
        for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'lgpl-3.0.txt', 'gpl-3.0.txt',
                     'Qt-third-party.txt', 'Inter.txt'):
            assert (bundle / 'Contents/Resources/licenses' / name).is_file(), f'Missing {name}'
        for name in ('check.svg', 'chevron.svg', 'logo.svg', 'logo-dark.svg',
                     *(f'fonts/Inter-{weight}.ttf' for weight in ('Regular', 'Medium', 'SemiBold', 'ExtraBold'))):
            assert list(bundle.rglob(f'folderpilot/assets/{name}')), f'Missing {name}'
        with (bundle / 'Contents/Info.plist').open('rb') as stream:
            icon = bundle / 'Contents/Resources' / plistlib.load(stream)['CFBundleIconFile']
        assert icon.read_bytes() == (Path(__file__).parent / 'FolderPilot.icns').read_bytes(), 'Wrong app icon'
        assert not [p for p in bundle.rglob('*') if 'virtualkeyboard' in p.name.lower()], 'GPL-only Qt module bundled'
        executable = bundle / 'Contents/MacOS/FolderPilot'
        home = root / 'clean-home'
        home.mkdir()
        clean = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PYTHONPATH': '', 'PYTHONHOME': '',
                 'VIRTUAL_ENV': '', 'QT_QPA_PLATFORM': 'cocoa' if launch_services else
                 os.environ.get('QT_QPA_PLATFORM', 'cocoa')}
        env = {**os.environ, **clean}
        subprocess.run([executable, 'ai-setup'], cwd=root, env=env, check=True, timeout=20)
        database = home / '.folderpilot/history.sqlite3'
        if launch_services:
            check_launch_services(bundle, clean, database)
            print('Launch Services opened the extracted app without arguments and initialized a fresh history.')
            return

        process = subprocess.Popen([executable], cwd=root, env=env)
        try:
            wait_for_window(lambda: process.poll() is None, database)
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    print('Extracted bundle passed signature verification, CLI diagnostics, and Qt/SQLite startup.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--launch-services', action='store_true', help='Use the Finder-style macOS open path')
    args = parser.parse_args()
    smoke(args.archive.resolve(strict=True), launch_services=args.launch_services)
