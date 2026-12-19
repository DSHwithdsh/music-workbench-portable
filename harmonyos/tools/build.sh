#!/usr/bin/env bash
# Build an unsigned PC development HAP. No key, account or private path is required.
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
if [[ -n "${MWB_BUILD_ROOT:-}" ]]; then
  # exFAT does not provide all the link semantics required by ohpm. Stage on APFS.
  [[ "$MWB_BUILD_ROOT" == /* && "$MWB_BUILD_ROOT" != / ]] || exit 2
  mkdir -p "$MWB_BUILD_ROOT"
  external=$(cd "$MWB_BUILD_ROOT" && pwd -P)
  case "$external/" in "$root/"*) echo "Choose a build root outside the source tree." >&2; exit 2;; esac
  export HOME="$external/home" TMPDIR="$external/tmp/" XDG_CACHE_HOME="$external/cache"
  export TMP="$TMPDIR" TEMP="$TMPDIR" HVIGOR_USER_HOME="$HOME/.hvigor" OHPM_HOME="$HOME/.ohpm"
  export npm_config_cache="$XDG_CACHE_HOME/npm" CLANG_MODULE_CACHE_PATH="$XDG_CACHE_HOME/clang"
  export JAVA_TOOL_OPTIONS="-Djava.io.tmpdir=$external/tmp -Duser.home=$HOME"
  mkdir -p "$HOME" "$TMPDIR" "$XDG_CACHE_HOME" "$external/project"
  if [[ ! -e "$external/.mwb-build" && -n "$(ls -A "$external/project")" ]]; then
    echo "Use an empty project directory for staging." >&2
    exit 2
  fi
  touch "$external/.mwb-build"
  rsync -rlt --delete --exclude '._*' --exclude '.DS_Store' --exclude '.deps/' \
    --exclude 'node_modules/' --exclude 'oh_modules/' --exclude '.hvigor/' \
    --exclude '.cxx/' --exclude 'build/' --exclude '.idea/' --exclude 'local.properties' \
    --exclude 'resources/rawfile/licenses/' --exclude 'entry/libs/arm64-v8a/*_mwb.so' "$root/" "$external/project/"
  root="$external/project"
fi

cd "$root"
python3 tools/prepare.py "$@"
python3 tools/build_media.py
ohpm install --all
hvigorw --mode module -p module=entry@default -p product=default \
  -p buildMode=debug assembleHap --no-daemon
hap=entry/build/default/outputs/default/entry-default-unsigned.hap
python3 tools/check_hap.py "$hap"
printf '%s\n' "$root/$hap"
