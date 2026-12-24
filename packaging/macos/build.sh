#!/bin/sh
set -eu

if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'Run this build on macOS.' >&2
    exit 1
fi

root=$(cd "$(dirname "$0")/../.." && pwd -P)
python=${PYTHON:-"$root/.venv/bin/python"}
mkdir -p "$root/dist"
output=$(mktemp -d "$root/dist/macos-$(uname -m).XXXXXX")
export PYTHONHASHSEED=0
export PYINSTALLER_CONFIG_DIR="$output/cache"
"$python" -m PyInstaller --workpath "$output/work" --distpath "$output/build" \
    "$root/packaging/macos/FolderPilot.spec"

app="$output/build/FolderPilot.app"
/usr/bin/codesign --verify --deep --strict "$app"
version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist")
archive="FolderPilot-$version-macos-$(uname -m).zip"
/usr/bin/ditto -c -k --keepParent "$app" "$output/$archive"
(cd "$output" && /usr/bin/shasum -a 256 "$archive" > "$archive.sha256")
printf '\nApp: %s\nArchive: %s\n' "$app" "$output/$archive"
