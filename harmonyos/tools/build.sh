#!/usr/bin/env bash
# Build an unsigned PC development HAP or release-mode APP. No key, account or private path is required.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd -P)
studio=${DEVECO_HOME:-/Applications/DevEco-Studio.app/Contents}
export DEVECO_SDK_HOME=${DEVECO_SDK_HOME:-"$studio/sdk"}
export JAVA_HOME=${JAVA_HOME:-"$studio/jbr/Contents/Home"}
export NODE_HOME=${NODE_HOME:-"$studio/tools/node"}
export PATH="$NODE_HOME/bin:$studio/tools/hvigor/bin:$studio/tools/ohpm/bin:$DEVECO_SDK_HOME/default/openharmony/native/build-tools/cmake/bin:$PATH"
if [[ ! -f "$DEVECO_SDK_HOME/default/sdk-pkg.json" ]]; then
  echo "Set DEVECO_HOME to the DevEco Studio Contents directory." >&2
  exit 1
fi
if grep -Eq 'signingConfigs?["'\'']?[[:space:]]*:' "$root/build-profile.json5"; then
  echo "Use an unsigned checkout for this build. Configure device signing in DevEco Studio separately." >&2
  exit 2
fi
if [[ -n "${MWB_BUILD_ROOT:-}" ]]; then
  # exFAT does not provide all the link semantics required by ohpm. Stage on APFS.
  [[ "$MWB_BUILD_ROOT" == /* && "$MWB_BUILD_ROOT" != / ]] || exit 2
  mkdir -p "$MWB_BUILD_ROOT"
  external=$(cd "$MWB_BUILD_ROOT" && pwd -P)
  case "$external/" in //|"$root/"*) echo "Choose a dedicated build root outside the source tree." >&2; exit 2;; esac
  case "$root/" in "$external/project/"*) echo "Source tree is inside the staging location." >&2; exit 2;; esac
  for dir in project home tmp cache; do
    [[ ! -L "$external/$dir" ]] || { echo "Use a dedicated build root without symlinks." >&2; exit 2; }
  done
  marker="$external/project/.mwb-staged"
  mkdir -p "$external/project"
  if [[ -L "$marker" || -n "$(ls -A "$external/project")" ]]; then
    if [[ ! -f "$marker" || -L "$marker" || "$(cat "$marker")" != "MusicWorkbench HarmonyOS build v1" ]]; then
      echo "Use an empty project directory for staging." >&2
      exit 2
    fi
  else
    (set -C; printf '%s\n' 'MusicWorkbench HarmonyOS build v1' > "$marker")
  fi
  export HOME="$external/home" TMPDIR="$external/tmp/" XDG_CACHE_HOME="$external/cache"
  export TMP="$TMPDIR" TEMP="$TMPDIR" HVIGOR_USER_HOME="$HOME/.hvigor" OHPM_HOME="$HOME/.ohpm"
  export npm_config_cache="$XDG_CACHE_HOME/npm" CLANG_MODULE_CACHE_PATH="$XDG_CACHE_HOME/clang"
  export JAVA_TOOL_OPTIONS="-Djava.io.tmpdir=$external/tmp -Duser.home=$HOME"
  mkdir -p "$HOME" "$TMPDIR" "$XDG_CACHE_HOME"
  rsync -rlt --delete --exclude '.mwb-staged' --exclude '._*' --exclude '.DS_Store' --exclude '.deps/' \
    --exclude '.git/' --exclude '.vscode/' --exclude '*.p12' --exclude '*.pem' --exclude '*.key' \
    --exclude '*.cer' --exclude '*.p7b' --exclude '*.jks' --exclude '*.keystore' \
    --exclude 'node_modules/' --exclude 'oh_modules/' --exclude '.hvigor/' \
    --exclude '.cxx/' --exclude 'build/' --exclude '.idea/' --exclude 'local.properties' \
    --exclude 'resources/rawfile/navidrome-package.json' --exclude 'resources/rawfile/licenses/' --exclude 'entry/libs/arm64-v8a/*_mwb.so' "$root/" "$external/project/"
  root="$external/project"
fi

cd "$root"
mode="${MWB_BUILD_MODE:-debug}"
case "$mode" in
  debug|app) ;;
  *) echo "Set MWB_BUILD_MODE to debug or app." >&2; exit 2 ;;
esac
python3 tools/prepare.py "$@"
python3 tools/build_media.py
python3 -B tools/build_plugin.py "$mode"
ohpm install --all
hap="entry/build/default/outputs/default/entry-default-unsigned.hap"
hsp="navidrome/build/default/outputs/default/navidrome-default-unsigned.hsp"
plugin=".deps/mwbnavlocal.hsp"
case "$mode" in
  debug)
    hvigorw --mode module -p module=entry@default -p product=default -p buildMode=debug assembleHap --no-daemon
    hvigorw --mode module -p module=navidrome@default -p product=default -p buildMode=debug assembleHsp --no-daemon
    python3 -B tools/check_hap.py "$hap" --hsp "$hsp" --plugin "$plugin" --checksum "$plugin.sha256"
    ;;
  app)
    hvigorw --mode project -p product=default -p buildMode=release assembleApp --no-daemon
    app="build/outputs/default/${root##*/}-default-unsigned.app"
    python3 -B tools/check_hap.py "$hap" --hsp "$hsp" --plugin "$plugin" --checksum "$plugin.sha256" --app "$app"
    printf '%s\n' "$root/$app"
    ;;
esac
printf '%s\n' "$root/$hap" "$root/$hsp" "$root/$plugin" "$root/$plugin.sha256"
