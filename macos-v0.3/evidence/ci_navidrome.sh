#!/bin/bash
# Test fixtures live on loopback only, never in the app or its distribution.
set -euo pipefail
[[ $GITHUB_ACTIONS == true && $RUNNER_ENVIRONMENT == github-hosted && $(uname -m) == arm64 ]]
work=$(mktemp -d "$RUNNER_TEMP/navidrome.XXXXXX")
curl -fsSL --retry 3 --max-time 120 https://github.com/navidrome/navidrome/releases/download/v0.65.0/navidrome_0.65.0_darwin_arm64.tar.gz -o "$work/server.tar.gz"
echo "f3a4adaa00c983876dff05eca9565a2cf603d067a80d8d5f01fe96af269c8243  $work/server.tar.gz" | shasum -a 256 -c -
tar -xzf "$work/server.tar.gz" -C "$work" navidrome
test -x "$work/navidrome"
# Use a fresh, temporary Keychain instead of assuming a login keychain exists.
original=$(security default-keychain -d user | cut -d '"' -f2)
restore_keychain() {
  if [[ -n "$original" ]]; then security default-keychain -d user -s "$original"; fi
  security delete-keychain "$work/qa.keychain-db"
}
key=$(openssl rand -hex 24)
security create-keychain -p "$key" "$work/qa.keychain-db"
trap restore_keychain EXIT
security default-keychain -d user -s "$work/qa.keychain-db"
security unlock-keychain -p "$key" "$work/qa.keychain-db"
unset key
if [[ $1 == features ]]; then
  export MUSIC_WORKBENCH_FFMPEG="$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  python evidence/check_assistant.py
  python -u evidence/check_smart_playlist.py --server "$work/navidrome" --package build/extension/mw-ext-*.zip \
    --output build/reports/smart-playlist.json
  python evidence/check_navidrome_features.py "$work/navidrome" "$MUSIC_WORKBENCH_FFMPEG"
  python evidence/check_navidrome_features.py "$work/navidrome" "$MUSIC_WORKBENCH_FFMPEG" --ssh
elif [[ $1 == packaged ]]; then
  export MUSIC_WORKBENCH_FFMPEG="$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  export MUSIC_WORKBENCH_ROOT="$work/desktop-fixture"
  archive="$work/navidrome_0.65.0_darwin_arm64.tar.gz"
  mv "$work/server.tar.gz" "$archive"
  (cd dist && shasum -a 256 -c mw-nd-*.zip.sha256 mw-ext-*.zip.sha256)
  ditto -x -k dist/mw-nd-*.zip "$work/独立 助手"
  cli="$work/独立 助手/mw-nd-assistant-1.0.0-macos-arm64/mw-nd-assistant"
  codesign --verify --strict "$cli"
  python -u evidence/verify_packaged_service.py --assistant "$cli" --component dist/mw-ext-*.zip \
    --archive "$archive" --app dist/MusicWorkbench.app --output build/reports/packaged-service.json
elif [[ $1 == managed ]]; then
  (cd build/assistant && shasum -a 256 -c mw-nd-*.zip.sha256)
  ditto -x -k build/assistant/mw-nd-*.zip "$work/独立 助手"
  cli="$work/独立 助手/mw-nd-assistant-1.0.0-macos-arm64/mw-nd-assistant"
  codesign --verify --strict "$cli"
  python -u evidence/verify_managed_mac.py --assistant "$cli" --component build/extension/mw-ext-*.zip \
    --output build/reports/managed-mac.json
elif [[ $1 == ui ]]; then
  python -c 'from build_macos import build_glass_bridge; build_glass_bridge()'
  mkdir -p build/reports
  python -u evidence/verify_extension_ui.py --server "$work/navidrome" --package build/extension/mw-ext-*.zip \
    --output build/reports/extension-ui.json
elif [[ $1 == share ]]; then
  export MUSIC_WORKBENCH_FFMPEG="$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  smbd="$(brew --prefix samba)/sbin/samba-dot-org-smbd"
  test -x "$smbd"
  set -- --smbd "$smbd" --server "$work/navidrome" --package build/extension/mw-ext-*.zip
  if [[ -d build/qa-artifact/dist ]]; then
    disk=MusicWorkbench-0.4.4-arm64.dmg
    (cd build/qa-artifact/dist && shasum -a 256 -c "$disk.sha256")
    cmp build/extension/mw-ext-*.zip build/qa-artifact/dist/mw-ext-*.zip
    mkdir "$work/disk"
    hdiutil attach -readonly -nobrowse -mountpoint "$work/disk" "build/qa-artifact/dist/$disk"
    ditto "$work/disk/MusicWorkbench.app" "$work/MusicWorkbench.app"
    python3 -I evidence/eject_test_image.py "$work/disk"
    codesign --verify --deep --strict "$work/MusicWorkbench.app"
    set -- "$@" --executable "$work/MusicWorkbench.app/Contents/MacOS/MusicWorkbench"
  fi
  python evidence/verify_extension_share.py "$@" --output build/reports/extension-share.json
elif [[ $1 == migrate ]]; then
  mkdir -p build/reports
  if [[ -x .venv/bin/python ]]; then
    python_exe=.venv/bin/python
    export MUSIC_WORKBENCH_FFMPEG="$(brew --prefix ffmpeg)/bin/ffmpeg"
  else
    python_exe=python
    export MUSIC_WORKBENCH_FFMPEG="$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  fi
  MW_TEST_KEYCHAIN="$work/qa.keychain-db" MW_MIGRATE_SERVER="$work/navidrome" PYTHONPATH=src "$python_exe" -u evidence/verify_update_restart.py
elif [[ $1 == full ]]; then
  export MUSIC_WORKBENCH_FFMPEG="$(brew --prefix ffmpeg)/bin/ffmpeg"
  export MUSIC_WORKBENCH_MP4BOX="$(command -v MP4Box)"
  .venv/bin/python evidence/verify_navidrome.py --server "$work/navidrome" --package dist/mw-ext-*.zip \
    --executable dist/MusicWorkbench.app/Contents/MacOS/MusicWorkbench --output build/reports/navidrome.json
  .venv/bin/python -u evidence/check_smart_playlist.py --server "$work/navidrome" --package dist/mw-ext-*.zip \
    --executable dist/MusicWorkbench.app/Contents/MacOS/MusicWorkbench --output build/reports/smart-playlist.json
  .venv/bin/python evidence/verify_extension_ui.py --server "$work/navidrome" --package dist/mw-ext-*.zip \
    --output build/reports/extension-ui.json
else
  export MUSIC_WORKBENCH_FFMPEG="$(python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  python -c 'from build_macos import build_glass_bridge; build_glass_bridge()'
  python evidence/verify_navidrome.py --server "$work/navidrome" --package build/extension/mw-ext-*.zip \
    --output build/reports/navidrome.json
  python evidence/verify_extension_ui.py --server "$work/navidrome" --package build/extension/mw-ext-*.zip \
    --output build/reports/extension-ui.json
  python evidence/verify_extension_disk.py --server "$work/navidrome" --package build/extension/mw-ext-*.zip \
    --output build/reports/extension-disk.json
fi
