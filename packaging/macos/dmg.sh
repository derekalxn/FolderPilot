#!/bin/sh
# Create a disk image with the app, a link to Applications and the FolderPilot icon.
# Usage: dmg.sh FolderPilot.app OUTPUT.dmg
set -eu

app=$1
image=$2
here=$(cd "$(dirname "$0")" && pwd -P)
work=$(mktemp -d "${TMPDIR:-/tmp}/folderpilot-dmg.XXXXXX")
mount="$work/mount"
cleanup() {
    if [ -d "$mount/FolderPilot.app" ]; then /usr/bin/hdiutil detach -quiet "$mount" || return 0; fi
    rm -rf "$work"
}
trap cleanup EXIT

mkdir "$work/files" "$mount"
/usr/bin/ditto "$app" "$work/files/FolderPilot.app"
ln -s /Applications "$work/files/Applications"
cp "$here/FolderPilot.icns" "$work/files/.VolumeIcon.icns"
/usr/bin/hdiutil create -quiet -volname FolderPilot -fs HFS+ -format UDRW -srcfolder "$work/files" "$work/draft.dmg"
/usr/bin/hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "$mount" "$work/draft.dmg"
# Tell Finder that this volume has its own icon.
/usr/bin/xattr -wx com.apple.FinderInfo \
    0000000000000000040000000000000000000000000000000000000000000000 "$mount"
/usr/bin/hdiutil detach -quiet "$mount"
/usr/bin/hdiutil convert -quiet "$work/draft.dmg" -format ULFO -o "$image"
/usr/bin/hdiutil verify -quiet "$image"
