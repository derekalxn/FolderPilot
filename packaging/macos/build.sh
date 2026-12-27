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
name="FolderPilot-$version-macos-$(uname -m)"
/usr/bin/ditto -c -k --keepParent "$app" "$output/$name.zip"
sh "$root/packaging/macos/dmg.sh" "$app" "$output/$name.dmg"
for file in "$name.zip" "$name.dmg"; do
    (cd "$output" && /usr/bin/shasum -a 256 "$file" > "$file.sha256")
done
printf '\nApp: %s\nArchive: %s\nDisk image: %s\n' "$app" "$output/$name.zip" "$output/$name.dmg"
