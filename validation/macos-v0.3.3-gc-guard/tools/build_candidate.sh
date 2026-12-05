#!/bin/bash
# Build a candidate MusicWorkbench package: the official v0.3.3 app with a rebuilt
# libWorkbenchGlass.dylib that additionally contains native_gc_guard.m.
#
# usage: build_candidate.sh <official-outer-app> <official-runtime-dmg> <v033-source-dir> <output-dir>
set -euo pipefail

OUTER="$1"; RUNTIME="$2"; SRC="$3"; OUT="$4"
GUARD="$(dirname "$0")/../candidate/native_gc_guard.m"
WORK="$(mktemp -d /tmp/mwb-candidate-XXXXXX)"
MOUNT="$WORK/mnt"
mkdir -p "$MOUNT" "$OUT"

echo "== stage inner app from the official runtime image (from a copy, so a running app's mount is untouched)"
cp "$RUNTIME" "$WORK/runtime-copy.dmg"
hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$MOUNT" "$WORK/runtime-copy.dmg" >/dev/null
ditto "$MOUNT/MusicWorkbench.app" "$WORK/stage/MusicWorkbench.app"
hdiutil detach "$MOUNT" >/dev/null
echo "== shipped dylib for reference"
shasum -a 256 "$WORK/stage/MusicWorkbench.app/Contents/Frameworks/native/libWorkbenchGlass.dylib"

echo "== rebuild libWorkbenchGlass.dylib from the v0.3.3 sources plus the guard"
xcrun --sdk macosx clang -dynamiclib -arch arm64 -mmacosx-version-min=13.0 -fobjc-arc -O2 \
  -install_name @rpath/libWorkbenchGlass.dylib \
  "$SRC/native_glass.m" "$SRC/native_symbols.m" "$GUARD" \
  -framework Cocoa -framework QuartzCore -framework CoreGraphics \
  -o "$WORK/libWorkbenchGlass.dylib"
lipo "$WORK/libWorkbenchGlass.dylib" -verify_arch arm64
codesign --force --sign - --timestamp=none "$WORK/libWorkbenchGlass.dylib"

echo "== swap the dylib into the inner app and re-sign"
INNER="$WORK/stage/MusicWorkbench.app"
cp "$WORK/libWorkbenchGlass.dylib" "$INNER/Contents/Frameworks/native/libWorkbenchGlass.dylib"
codesign --force --sign - --timestamp=none "$INNER/Contents/Frameworks/native/libWorkbenchGlass.dylib"
codesign --force --deep --sign - --timestamp=none "$INNER"
codesign --verify --deep --strict --verbose=2 "$INNER" 2>&1 | tail -2

CDHASH="$(codesign --display --verbose=4 --arch arm64 "$INNER" 2>&1 | sed -n 's/^CDHash=\([0-9a-fA-F]\{40\}\)$/\1/p' | tr 'A-F' 'a-f')"
echo "== inner CDHash $CDHASH"
[ -n "$CDHASH" ] || { echo "missing CDHash"; exit 1; }

echo "== rebuild the runtime image"
hdiutil create -fs HFS+ -volname "MusicWorkbench Runtime" -srcfolder "$WORK/stage" -format UDZO \
  "$WORK/WorkbenchRuntime.dmg" >/dev/null

echo "== assemble the candidate outer app"
CAND="$OUT/MusicWorkbench.app"
rm -rf "$CAND"
ditto "$OUTER" "$CAND"
cp "$WORK/WorkbenchRuntime.dmg" "$CAND/Contents/Resources/WorkbenchRuntime.dmg"
python3 - "$CAND/Contents/Info.plist" "$CDHASH" <<'PY'
import plistlib, sys
path, cdhash = sys.argv[1], sys.argv[2]
with open(path, "rb") as stream:
    info = plistlib.load(stream)
info["MusicWorkbenchRuntimeCDHash"] = cdhash
with open(path, "wb") as stream:
    plistlib.dump(info, stream)
print("outer Info.plist CDHash ->", cdhash, "runtime id ->", info.get("MusicWorkbenchRuntimeID"))
PY
/usr/bin/xattr -cr "$CAND"
codesign --force --sign - --timestamp=none "$CAND"
codesign --verify --deep --strict --verbose=2 "$CAND" 2>&1 | tail -2
plutil -p "$CAND/Contents/Info.plist" | grep -E "MusicWorkbenchRuntime|CFBundleVersion|CFBundleShortVersionString"
echo "== candidate ready: $CAND"
echo "work dir: $WORK"
