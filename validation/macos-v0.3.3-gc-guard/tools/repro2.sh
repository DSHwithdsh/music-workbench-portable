#!/bin/bash
# A/B harness: identical environment and steps for two app packages.
#
# usage: repro2.sh <app-path> <label> <rounds> <idle-seconds> <outdir> [mode] [synth-delay]
#   mode: idle | induce | synthetic
#     synthetic launches the app with DYLD_INSERT_LIBRARIES=libsynth.dylib, which creates a
#     GameControllerUI AlertPresentationAssertion token and hands it to the autorelease pool
#     after <synth-delay> seconds (default 20), i.e. the framework-side state that the real
#     controller-connect + focus-loss sequence leaves behind.
set -u

APP="$1"; LABEL="$2"; ROUNDS="${3:-3}"; IDLE="${4:-60}"; OUT="${5:-.}"; MODE="${6:-synthetic}"; SYNTH_DELAY="${7:-20}"
mkdir -p "$OUT"
LOG="$OUT/$LABEL.log"; JSONL="$OUT/$LABEL.jsonl"; GCLOG="$OUT/$LABEL.gclog"
CRASHDIR="$HOME/Library/Logs/DiagnosticReports"
: > "$LOG"; : > "$JSONL"; : > "$GCLOG"
SYNTH_LIB="${SYNTH_LIB:-/tmp/mwb/libsynth.dylib}"

log(){ printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }
now(){ date -u +%s; }
stamp(){ date -u +%Y-%m-%dT%H:%M:%SZ; }
gui_lines(){ ps -axo pid=,args= 2>/dev/null | grep -F "MusicWorkbench.app/Contents/MacOS/MusicWorkbench" | grep -v "grep"; }
gui_pid(){ gui_lines | grep -v -- "--musicworkbench-runtime-lease" | awk '{print $1}' | head -1; }
inner_running(){ gui_lines | grep -c "/var/folders/"; }
frontmost(){
  local f=""
  for i in 1 2 3; do
    f="$(osascript -e 'tell application "System Events" to get name of first application process whose frontmost is true' 2>/dev/null)"
    [ -n "$f" ] && { echo "$f"; return; }
    sleep 1
  done
  echo "unknown"
}
gcui_count(){ local p="$1"; [ -n "$p" ] || { echo 0; return; }; vmmap "$p" 2>/dev/null | grep -c "GameControllerUI"; }
crash_files(){ ls -1t "$CRASHDIR"/MusicWorkbench-*.ips 2>/dev/null; }
wait_clean(){ local i n; for i in $(seq 1 45); do n="$(ps -axo args= 2>/dev/null | grep -c "[M]usicWorkbench.app/Contents/MacOS/MusicWorkbench")"; [ "${n:-0}" = "0" ] && return 0; sleep 1; done; log "wait_clean: still $n MusicWorkbench processes"; return 1; }
gcevents(){ local n; n="$(grep -c "Connected devices changed" "$GCLOG" 2>/dev/null | head -1)"; echo "${n:-0}"; }
gccontroller(){ local n; n="$(grep -c "GCController" "$GCLOG" 2>/dev/null | head -1)"; echo "${n:-0}"; }

signature(){
python3 - "$1" <<'PY'
import json,sys
raw=open(sys.argv[1],encoding='utf-8').read(); nl=raw.find('\n')
head=json.loads(raw[:nl]); dec=json.JSONDecoder(); body,_=dec.raw_decode(raw[nl+1:].lstrip())
imgs=body['usedImages']; ft=body['faultingThread']; t=body['threads'][ft]
def nm(i):
    try: return imgs[i].get('name','?')
    except Exception: return '?'
frames=t.get('frames') or []
print(json.dumps({
 "file":sys.argv[1].split('/')[-1],"version":head.get('app_version'),"build":head.get('build_version'),
 "os":head.get('os_version'),"procLaunch":body.get('procLaunch'),"captureTime":body.get('captureTime'),
 "exception":body.get('exception',{}).get('type'),"signal":body.get('exception',{}).get('signal'),
 "exceptionCodes":body.get('exception',{}).get('codes'),
 "faultingThread":ft,"queue":t.get('name') or t.get('queue'),"frameCount":len(frames),
 "top5":" | ".join(f"{nm(f.get('imageIndex'))}+{f.get('imageOffset',0):#x} {f.get('symbol','')}" for f in frames[:5]),
},ensure_ascii=False))
PY
}

close_app(){
  local qm="close-button"
  osascript -e 'tell application id "io.github.dshwithdsh.musicworkbench" to activate' >/dev/null 2>&1
  sleep 1
  osascript -e 'tell application "System Events" to tell process "MusicWorkbench" to click button 1 of window 1' >/dev/null 2>&1
  for i in $(seq 1 12); do [ -z "$(gui_pid)" ] && break; sleep 1; done
  if [ -n "$(gui_pid)" ]; then
    qm="appleevent"
    osascript -e 'tell application id "io.github.dshwithdsh.musicworkbench" to quit' >/dev/null 2>&1
    for i in $(seq 1 12); do [ -z "$(gui_pid)" ] && break; sleep 1; done
  fi
  [ -n "$(gui_pid)" ] && qm="none(still-running)"
  echo "$qm"
}

log "A/B harness app=$APP label=$LABEL rounds=$ROUNDS idle=${IDLE}s mode=$MODE synth_delay=${SYNTH_DELAY}s"
log "baseline crash reports: $(crash_files | head -3 | tr '\n' ' ')"
log stream --style compact --info --debug --predicate 'process == "MusicWorkbench" AND (subsystem == "com.apple.gamecontroller" OR eventMessage CONTAINS "[synth]")' >> "$GCLOG" 2>/dev/null &
STREAM_PID=$!
trap 'kill $STREAM_PID >/dev/null 2>&1' EXIT

pre="$(gui_pid)"
if [ -n "$pre" ]; then log "closing pre-existing gui pid=$pre"; close_app >/dev/null; sleep 6; fi

for r in $(seq 1 "$ROUNDS"); do
  kind="cold-launch"; [ "$r" -gt 1 ] && kind="reopen"
  wait_clean
  before="$(crash_files | head -5 | tr '\n' ' ')"
  launch_ts="$(stamp)"; t0="$(now)"
  log "=== round $r ($kind) launch at $launch_ts"
  if [ "$MODE" = "synthetic" ]; then
    open --env DYLD_INSERT_LIBRARIES="$SYNTH_LIB" --env MUSIC_WORKBENCH_SYNTHETIC_DELAY="$SYNTH_DELAY" "$APP" >/dev/null 2>&1
  else
    open "$APP" >/dev/null 2>&1
  fi
  pid=""; for i in $(seq 1 45); do pid="$(gui_pid)"; [ -n "$pid" ] && break; sleep 1; done
  if [ -z "$pid" ]; then
    log "round $r: app did not start"; printf '{"round":%s,"kind":"%s","mode":"%s","result":"no-start","launch":"%s"}\n' "$r" "$kind" "$MODE" "$launch_ts" >> "$JSONL"; continue
  fi
  inner=0; for i in $(seq 1 30); do inner="$(inner_running)"; [ "$inner" -gt 0 ] && break; sleep 1; done
  log "round $r: pid=$pid inner_runtime_app=$inner frontmost=$(frontmost)"
  gcui_seen=0; focus_changes=0; last_focus="$(frontmost)"; crashed=0; induced=0
  gc_before="$(gcevents)"; gcc_before="$(gccontroller)"
  while :; do
    el=$(( $(now) - t0 )); [ "$el" -ge "$IDLE" ] && break
    cur="$(gui_pid)"; f="$(frontmost)"
    if [ "$f" != "$last_focus" ]; then focus_changes=$((focus_changes+1)); log "round $r: frontmost $last_focus -> $f at t=${el}s"; last_focus="$f"; fi
    if [ $(( el % 10 )) -lt 5 ]; then
      c="$(gcui_count "$pid")"
      if [ "${c:-0}" -gt 0 ] && [ "$gcui_seen" -eq 0 ]; then gcui_seen=1; log "round $r: GameControllerUI present at t=${el}s"; fi
    fi
    if [ -z "$cur" ]; then crashed=1; log "round $r: process $pid disappeared at t=${el}s"; break; fi
    if [ "$MODE" = "induce" ] && [ "$induced" -eq 0 ]; then
      if [ "$(gccontroller)" -gt "${gcc_before:-0}" ] || [ "$gcui_seen" -eq 1 ]; then
        induced=1; log "round $r: controller/session event at t=${el}s -> moving focus to Finder"
        osascript -e 'tell application "Finder" to activate' >/dev/null 2>&1
        focus_changes=$((focus_changes+1)); last_focus="Finder(induced)"
      fi
    fi
    sleep 5
  done
  end_ts="$(stamp)"; el=$(( $(now) - t0 ))
  gc_events=$(( $(gcevents) - gc_before )); gc_ctrl=$(( $(gccontroller) - gcc_before ))
  result="survived"; newsig="null"
  if [ "$crashed" -eq 1 ]; then
    result="crashed"
    for i in $(seq 1 40); do
      n="$(crash_files | head -1)"
      case " $before " in *" $n "*) sleep 2;; *) newsig="$(signature "$n")"; break;; esac
    done
    [ "$newsig" != "null" ] && log "round $r: crash signature: $newsig" || log "round $r: no new crash report"
  else
    qm="$(close_app)"; log "round $r: survived ${el}s, closed (method=$qm)"; sleep 8
  fi
  printf '{"round":%s,"kind":"%s","mode":"%s","result":"%s","launch":"%s","end":"%s","elapsed":%s,"pid":"%s","inner_runtime_app":%s,"gcui_loaded":%s,"focus_changes":%s,"gc_session_events":%s,"gc_controller_events":%s,"induced":%s,"crash":%s}\n' \
    "$r" "$kind" "$MODE" "$result" "$launch_ts" "$end_ts" "$el" "$pid" "$inner" "$gcui_seen" "$focus_changes" "$gc_events" "$gc_ctrl" "$induced" "$newsig" >> "$JSONL"
  wait_clean
  sleep 4
done

kill $STREAM_PID >/dev/null 2>&1
log "harness done"
cat "$JSONL" >> "$LOG"
