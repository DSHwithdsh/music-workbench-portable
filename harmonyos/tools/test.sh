#!/usr/bin/env bash
# Host-only tests. Use a source copy on a filesystem supporting symlinks.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd -P)
studio=${DEVECO_HOME:-/Applications/DevEco-Studio.app/Contents}
export PATH="$studio/tools/node/bin:$studio/sdk/default/openharmony/native/build-tools/cmake/bin:$PATH"
tsc=${MWB_TSC:-"$studio/tools/hvigor/hvigor-ohos-plugin/node_modules/typescript/bin/tsc"}
out=${MWB_TEST_ROOT:-"$root/build/host-tests"}
mkdir -p "$out"
out=$(cd "$out" && pwd -P)
export TMPDIR="$out/tmp/" TMP="$out/tmp/" TEMP="$out/tmp/" PYTHONDONTWRITEBYTECODE=1
export CLANG_MODULE_CACHE_PATH="$out/clang-cache"
mkdir -p "$TMPDIR"
cd "$root"
python3 tools/prepare.py "$@"
python3 tools/build_media.py --host
cmake -S entry/src/main/cpp -B "$out/native" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build "$out/native" --target core_test -j 4
python3 tests/test_core.py "$out/native/core_test"
python3 tests/test_dsp.py "$out/native/core_test"
python3 tests/test_storage.py "$out/native/core_test"
python3 tests/test_delivery.py "$out/native/core_test"
if [[ -n "${MWB_TEST_FFMPEG:-}" ]]; then
  python3 tests/test_aac.py "$out/native/core_test" "$MWB_TEST_FFMPEG"
fi
python3 tests/theme.py
python3 tests/test_staging.py
python3 tests/test_module_tool.py
node "$tsc" --strict --skipLibCheck --target ES2020 --module commonjs --outDir "$out/rules" entry/src/main/ets/core/*.ts
node "$tsc" --strict --skipLibCheck --target ES2020 --module commonjs --outDir "$out/navidrome" navidrome/src/main/ets/NavProtocol.ts
node tests/navidrome.mjs "$out/navidrome"
node tests/extensions.mjs "$out/rules"
node tests/extension_release.mjs "$out/rules"
node tests/extension_probe/market.mjs "$tsc"
node tests/releases.mjs "$out/rules"
node "$tsc" --strict --skipLibCheck --target ES2020 --module commonjs --outDir "$out/rules" mwbkit/src/main/ets/BaseUrl.ts
node tests/origin.mjs "$out/rules"
if [[ -n "${MWB_REFERENCE_ROOT:-}" ]]; then
  python3 "$MWB_REFERENCE_ROOT/harmonyos/tests/reference_rules.py" > "$out/reference.json"
  python3 "$MWB_REFERENCE_ROOT/harmonyos/tests/reference_downloads.py" > "$out/download-reference.json"
  python3 "$MWB_REFERENCE_ROOT/harmonyos/tests/reference_publish.py" > "$out/publish-reference.json"
  evidence=$(mktemp -d "$TMPDIR/reports.XXXXXXXX")
  python3 "$MWB_REFERENCE_ROOT/harmonyos/tests/reference_reports.py" "$evidence/sample"
  node tests/archive.mjs "$out/rules" "$evidence/sample"
  if [[ "${MWB_TEST_SERVICE:-}" == 1 ]]; then
    (cd service && MWB_REPORT_TEST_DIR="$evidence/sample" go test -count=1 ./...)
  fi
  node tests/publish.mjs "$out/rules" "$out/publish-reference.json"
  node tests/download.mjs "$out/rules" "$out/download-reference.json"
  node tests/rules.mjs "$out/rules" "$out/reference.json"
else
  node tests/archive.mjs "$out/rules"
  node tests/download.mjs "$out/rules"
  node tests/publish.mjs "$out/rules"
  node tests/rules.mjs "$out/rules"
fi
if [[ "${MWB_LONG_TEST:-}" == 1 ]]; then
  python3 tests/large_file.py "$out/native/core_test"
fi
