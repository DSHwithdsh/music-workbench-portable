#!/usr/bin/env bash
# Run from the unpacked kit in the user's openEuler terminal.
# No sudo, system service, login hook, command evaluation or downloaded code.
set -euo pipefail
umask 077

fail() { printf '%s\n' "$1" >&2; exit 1; }
usage() {
  printf '%s\n' \
    '请在解压后的开发包目录运行。直接启动只提供合成测试曲。' \
    '  bash service/start.sh' \
    '  bash service/start.sh --text' \
    '  bash service/start.sh --share ./Music' \
    '  bash service/start.sh --share ./Music --artifacts ./events.jsonl' \
    '  bash service/start.sh --share ./Music --catalog ./exports.json' \
    '  bash service/start.sh --share ./Music --report ./report.json' \
    '  bash service/start.sh --online' \
    '  bash service/start.sh --catalog-url https://media.example.org/files/full.json' \
    '  bash service/start.sh --lookup-apple --apple-link "https://music.apple.com/us/song/id/531446365"' \
    '  bash service/start.sh --fetch-to ./新目录 --catalog-url https://media.example.org/files/full.json' \
    '取整曲可加 --apple-link 选歌、--lookup-apple 核对曲长、--fetch-format ALAC 限定格式。' \
    '查询和取整曲完成后自动退出。Apple 公开目录只提供曲目信息，音频来自指定清单。' \
    '  bash service/start.sh --check' \
    '终端需保持开启。断开配对或按 Ctrl+C 即退出。'
}

if [[ "$#" == 1 && "$1" == --help ]]; then usage; exit 0; fi
[[ "$(uname -s)" == Linux && "$(uname -m)" == aarch64 ]] || fail '请在融合开发引擎的 ARM64 Linux 终端运行。'
(( EUID != 0 )) || fail '请切换到自己的普通 Linux 账户，不需要 sudo。'
[[ -n "$HOME" && "$HOME" == /* && "$HOME" != / && -d "$HOME" && -O "$HOME" ]] || fail '请检查 Linux 个人目录。'
for tool in sha256sum cp mktemp stat chmod rm mkdir rmdir df awk sleep dirname; do
  command -v "$tool" >/dev/null || fail "缺少工具 $tool，请检查 Linux 环境。"
done
kit=$(cd -P -- "$(dirname -- "$0")/.." && pwd -P)
check=0
if [[ "$#" -gt 0 && "$1" == --check ]]; then check=1; shift; fi
text=0
if [[ "$#" -gt 0 && "$1" == --text ]]; then text=1; shift; fi
if [[ ! -w "$kit" ]]; then text=1; fi
if [[ "$#" == 1 && "$1" == --online ]]; then
  echo '请粘贴工作台 HTTPS 清单直链并按回车。请勿输入口令或账号。'
  IFS= read -r location || fail '未提供链接。'
  [[ "$location" == https://* && "$location" != *['?#@']* ]] || fail '清单链接需以 https:// 开头，不含账号、查询参数或片段。'
  set -- --catalog-url "$location"
fi
source_args=()
demo=0
once=0
if [[ "${1:-}" == --fetch-to || "${1:-}" == --lookup-apple ]]; then
  (( !check )) || fail '取歌和查询为独立操作，请勿附加 --check。'
  if [[ "$1" == --fetch-to ]]; then
    [[ "$#" -ge 4 && -n "$2" && "$3" == --catalog-url && "$4" == https://* ]] ||
      fail '请指定 --fetch-to 新目录 --catalog-url HTTPS清单链接。'
  else
    [[ "$#" == 3 && "$2" == --apple-link && -n "$3" ]] || fail '请指定 --lookup-apple --apple-link 单曲或专辑链接。'
  fi
  once=1
  source_args=("$@")
else
case "$#" in
  0) demo=1 ;;
  2|4)
    case "$1" in
      --share)
        [[ -d "$2" && ! -L "$2" && -r "$2" ]] || fail '请指定可读的专用音乐目录。'
        [[ "$#" == 2 || "$3" == --artifacts || "$3" == --catalog || "$3" == --report ]] ||
          fail '可加 --artifacts、--catalog 或 --report 选择成品。'
        ;;
      --catalog-url)
        [[ "$2" == https://* && ( "$#" == 2 || "$3" == --origin-token-file ) ]] ||
          fail '请使用固定 HTTPS 清单链接。仅文件服务令牌可用 --origin-token-file 指定。'
        ;;
      *) usage; exit 2 ;;
    esac
    source_args=("$@")
    ;;
  *) usage; exit 2 ;;
esac
fi
available=$(df -Pk -- "$HOME" | awk 'END{print $4}')
[[ "$available" =~ ^[0-9]+$ ]] && (( available >= 32768 )) || fail 'Linux 个人目录至少需要 32 MiB 可用空间。'
work=$(mktemp -d -- "$HOME/mwb-amdl.XXXXXXXXXX")
child=''
link=''
cleanup() {
  trap - INT TERM HUP EXIT
  if [[ -n "$child" ]]; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
  fi
  rm -f -- "$work/engine" "$work/demo/rondo.flac"
  if [[ -d "$work/demo" ]]; then rmdir -- "$work/demo"; fi
  rmdir -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
stage() {
  local file="$1" destination="$2" digest actual
  digest=$(awk -v file="$file" '$2 == file {print $1}' "$kit/SHA256SUMS")
  [[ "$digest" =~ ^[a-f0-9]{64}$ && -f "$kit/$file" && ! -L "$kit/$file" ]] || fail '开发包缺少文件或摘要，请重新解压完整开发包。'
  cp -- "$kit/$file" "$destination"
  actual=$(sha256sum < "$destination")
  [[ "$actual" == "$digest  -" ]] || fail '文件校验失败，请重新核对开发包。'
}
stage service/mwb-amdl-linux-arm64 "$work/engine"
chmod 700 "$work/engine"
if (( once )); then
  "$work/engine" "${source_args[@]}" &
  child=$!
  status=0
  wait "$child" || status=$?
  child=''
  exit "$status"
fi
if (( demo )); then
  mkdir -- "$work/demo"
  stage sample/rondo.flac "$work/demo/rondo.flac"
  source_args=(--share "$work/demo")
  echo '本次只提供《落日回旋》合成曲。个人音乐未共享。'
fi
if (( check )); then
  "$work/engine" --desktop --check "${source_args[@]}"
  exit 0
fi
identity() {
  if [[ "$1" == --share ]]; then stat -Lc '%d:%i' -- "$2"; fi
  if [[ "$#" == 4 ]]; then stat -Lc '%d:%i:%s:%y' -- "$4"; fi
  return 0
}
initial=$(identity "${source_args[@]}")
for attempt in 1 2 3; do
  if (( attempt > 1 )); then
    echo '服务意外中断，正在重新启动。请用新的连接文件或连接文本重新配对。'
    sleep "$attempt"
    [[ "$(identity "${source_args[@]}")" == "$initial" ]] || fail '来源已更换，请确认后手动启动。'
  fi
  link="$kit/MWB-Link-${work##*.}-$attempt.json"
  [[ ! -e "$link" && ! -L "$link" ]] || fail '连接文件名已被使用，请重新运行。'
  if (( text )); then
    "$work/engine" --desktop --link-text "${source_args[@]}" &
  else
    "$work/engine" --desktop --public "$link" "${source_args[@]}" &
  fi
  child=$!
  status=0
  wait "$child" || status=$?
  child=''
  if (( status == 0 )); then echo '本机下载服务已停止。'; exit 0; fi
  # Do not loop on operator shutdown, missing media, invalid settings or port conflicts.
  if { (( !text )) && [[ ! -f "$link" || -L "$link" ]]; } || (( status != 2 && status != 137 && status != 139 && status != 134 )); then
    exit "$status"
  fi
done
fail '服务接连三次中断，已停止自动重启。请检查 Linux 的可用内存和音乐来源。'
