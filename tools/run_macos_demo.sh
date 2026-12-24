#!/bin/sh
set -eu

if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'This demo launcher requires macOS.' >&2
    exit 1
fi

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_dir"
python="$repo_dir/.venv/bin/python"

if [ ! -x "$python" ]; then
    if ! command -v python3 >/dev/null 2>&1 ||
        ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
        printf '%s\n' 'Install Python 3.10 or newer from https://www.python.org/downloads/macos/, then run this command again.' >&2
        exit 1
    fi
    python3 -m venv .venv
fi

printf '%s\n' 'Checking FolderPilot dependencies. The first run may take a few minutes.'
"$python" -m pip --disable-pip-version-check install -r requirements.txt

demo_dir=$(mktemp -d "${TMPDIR:-/tmp}/folderpilot-demo.XXXXXX")
"$python" -B main.py demo "$demo_dir/Sample files" --smart --duplicates
exec "$python" -B main.py --db "$demo_dir/history.sqlite3" gui --folder "$demo_dir/Sample files"
