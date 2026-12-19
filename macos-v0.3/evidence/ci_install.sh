#!/bin/bash
# Disposable GitHub-hosted Macs only. Run from macos-v0.3.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
[[ $1 == clean || $1 == coexist ]]
test "$(uname -m)" = arm64
work=$(mktemp -d "$RUNNER_TEMP/install.XXXXXX")
out="$PWD/build/install"
mkdir -p "$out" "$work/disk" "$work/runtime"
sw_vers > "$out/macos-version.txt"
export MUSIC_WORKBENCH_ROOT="$HOME/Library/Application Support/MusicWorkbenchMac-v0.2"
test ! -e "$MUSIC_WORKBENCH_ROOT"
app='/Applications/MusicWorkbench 0.4.1 Candidate.app'
old=/Applications/MusicWorkbench.app
test ! -e "$app"
test ! -e "$old"
if [[ $1 == coexist ]]; then
  curl --retry 3 -fsSL https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.4.0%2Bmacos/MusicWorkbench-0.4.0-arm64.dmg -o "$work/old.dmg"
  echo "8455b935d65b9d281d6e8d77f343a37d2db6845fb3509d16abfa3bf10488f185  $work/old.dmg" | shasum -a 256 -c -
  hdiutil attach -readonly -nobrowse -mountpoint "$work/disk" "$work/old.dmg"
  sudo ditto "$work/disk/MusicWorkbench.app" "$old"
  python3 -I evidence/eject_test_image.py "$work/disk"
  mkdir -p "$MUSIC_WORKBENCH_ROOT"
  echo '{"output":"synthetic-040"}' > "$MUSIC_WORKBENCH_ROOT/settings.json"
  check_old() {
    codesign --verify --deep --strict "$old"
    test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$old/Contents/Info.plist")" = 0.4.0
    shasum -a 256 "$old/Contents/Info.plist" "$old/Contents/Resources/WorkbenchRuntime.dmg" "$MUSIC_WORKBENCH_ROOT/settings.json"
  }
  check_old > "$out/before.txt"
fi
disk=MusicWorkbench-0.4.1-arm64.dmg
(cd ../dist && shasum -a 256 -c "$disk.sha256")
cp "../dist/$disk.sha256" "$out/"
hdiutil attach -readonly -nobrowse -mountpoint "$work/disk" "../dist/$disk"
hdiutil attach -readonly -nobrowse -mountpoint "$work/runtime" "$work/disk/MusicWorkbench.app/Contents/Resources/WorkbenchRuntime.dmg"
zipfile="$work/runtime.zip"
ditto -c -k --keepParent "$work/runtime/MusicWorkbench.app" "$zipfile"
python3 -I evidence/eject_test_image.py "$work/runtime"
python3 -I evidence/eject_test_image.py "$work/disk"
sha=$(shasum -a 256 "$zipfile" | cut -d' ' -f1)
echo "$sha" > "$out/zip-sha256.txt"
dir=$(python build_local_installer.py "$zipfile" --sha256 "$sha" --output "$work")
cp "$dir/pkg-evidence.json" "$out/"
started=$(date +%s)
sudo installer -pkg "$dir"/*.pkg -target / | tee "$out/installer.log"
python evidence/verify_installed_candidate.py "$zipfile" --sha256 "$sha" --started "$started" > "$out/receipt.json"
if [[ $1 == coexist ]]; then
  check_old > "$out/after.txt"
  diff "$out/before.txt" "$out/after.txt"
fi
echo "PKG_VERIFIED=yes" >> "$GITHUB_ENV"
export MUSIC_WORKBENCH_ROOT="$work/gui-state"
status=0
"$app/Contents/MacOS/MusicWorkbench" --gui-smoke "$out/gui-smoke.json" || status=$?
echo "$status" > "$out/gui-smoke.exit-code.txt"
args=(--sha256 "$sha")
if [[ $1 == clean ]]; then args+=(--fallback); fi
python evidence/verify_desktop_report.py "$out" "${args[@]}"
