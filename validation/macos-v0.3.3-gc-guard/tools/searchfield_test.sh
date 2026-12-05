#!/bin/bash
# Search-field interaction test for the v0.3.2 SIGABRT report (MWSearchField mouseDown ->
# NSTextView mouse tracking -> Tk timer callback -> PyEval_RestoreThread NULL tstate -> abort).
#
# usage: searchfield_test.sh <app-path> <label> <outdir> [iterations]
#
# The interaction is real mouse input: click into the native search field, type, drag-select
# across the text, then move focus somewhere else, repeated <iterations> times.
set -u

APP="$1"; LABEL="$2"; OUT="$3"; ITER="${4:-12}"
mkdir -p "$OUT"
LOG="$OUT/$LABEL.log"; JSONL="$OUT/$LABEL.jsonl"
CRASHDIR="$HOME/Library/Logs/DiagnosticReports"
: > "$LOG"; : > "$JSONL"

log(){ printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" | tee -a "$LOG"; }
gui_pid(){ ps -axo pid=,args= 2>/dev/null | grep -F "MusicWorkbench.app/Contents/MacOS/MusicWorkbench" | grep -v -- "--musicworkbench-runtime-lease" | grep -v grep | awk '{print $1}' | head -1; }
frontmost(){ osascript -e 'tell application "System Events" to get name of first application process whose frontmost is true' 2>/dev/null; }
crash_files(){ ls -1t "$CRASHDIR"/MusicWorkbench-*.ips 2>/dev/null; }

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
print(json.dumps({"file":sys.argv[1].split('/')[-1],"version":head.get('app_version'),
 "exception":body.get('exception',{}).get('type'),"signal":body.get('exception',{}).get('signal'),
 "asi":body.get('asi'),"frameCount":len(frames),
 "has_search_field":any("MWSearchField" in (f.get('symbol') or "") for f in frames),
 "has_pythoncmd":any("PythonCmd" in (f.get('symbol') or "") for f in frames),
 "has_restore_thread":any("PyEval_RestoreThread" in (f.get('symbol') or "") for f in frames),
 "top6":" | ".join(f"{nm(f.get('imageIndex'))}+{f.get('imageOffset',0):#x} {f.get('symbol','')}" for f in frames[:6])},ensure_ascii=False))
PY
}

log "search-field test app=$APP label=$LABEL iterations=$ITER"
before="$(crash_files | head -5 | tr '\n' ' ')"
open "$APP" >/dev/null 2>&1
pid=""; for i in $(seq 1 45); do pid="$(gui_pid)"; [ -n "$pid" ] && break; sleep 1; done
[ -n "$pid" ] || { log "app did not start"; exit 1; }
sleep 12
log "pid=$pid frontmost=$(frontmost)"

# locate the search field through the accessibility tree
read -r FX FY FW FH <<<"$(osascript <<'AS' 2>/dev/null
tell application "System Events"
  tell process "MusicWorkbench"
    set w to window 1
    set best to missing value
    repeat with e in (entire contents of w)
      try
        if (role of e is "AXTextField") and (subrole of e is "AXSearchField") then
          set p to position of e
          set s to size of e
          return ((item 1 of p) as text) & " " & ((item 2 of p) as text) & " " & ((item 1 of s) as text) & " " & ((item 2 of s) as text)
        end if
      end try
    end repeat
    return "none none none none"
  end tell
end tell
AS
)"
log "search field rect: x=$FX y=$FY w=$FW h=$FH"
if [ "$FX" = "none" ]; then
  # fall back to the first text field of the window
  read -r FX FY FW FH <<<"$(osascript <<'AS' 2>/dev/null
tell application "System Events"
  tell process "MusicWorkbench"
    set w to window 1
    repeat with e in (entire contents of w)
      try
        if (role of e is "AXTextField") then
          set p to position of e
          set s to size of e
          return ((item 1 of p) as text) & " " & ((item 2 of p) as text) & " " & ((item 1 of s) as text) & " " & ((item 2 of s) as text)
        end if
      end try
    end repeat
    return "none none none none"
  end tell
end tell
AS
)"
  log "fallback text field rect: x=$FX y=$FY w=$FW h=$FH"
fi
[ "$FX" = "none" ] && { log "no text field found"; exit 2; }

CX=$(( FX + FW / 2 )); CY=$(( FY + FH / 2 ))
LEFT=$(( FX + 12 )); RIGHT=$(( FX + FW - 12 ))
log "click point centre=($CX,$CY) drag from ($LEFT,$CY) to ($RIGHT,$CY)"

crashed=0
for i in $(seq 1 "$ITER"); do
  if [ -z "$(gui_pid)" ]; then crashed=1; log "iteration $i: process gone"; break; fi
  osascript -e "tell application \"System Events\" to click at {$CX, $CY}" >/dev/null 2>&1
  sleep 0.4
  osascript -e 'tell application "System Events" to keystroke "test"' >/dev/null 2>&1
  sleep 0.3
  osascript -e "tell application \"System Events\" to click at {$LEFT, $CY}" >/dev/null 2>&1
  sleep 0.2
  osascript -e "tell application \"System Events\" to click at {$RIGHT, $CY} using {shift down}" >/dev/null 2>&1
  sleep 0.3
  osascript -e "tell application \"System Events\" to click at {$CX, $(( CY + 120 ))}" >/dev/null 2>&1
  sleep 0.4
  if [ -z "$(gui_pid)" ]; then crashed=1; log "iteration $i: process gone after interaction"; break; fi
  log "iteration $i done, frontmost=$(frontmost)"
done

result="survived"; newsig="null"
if [ "$crashed" -eq 1 ]; then
  result="crashed"
  for i in $(seq 1 40); do
    n="$(crash_files | head -1)"
    case " $before " in *" $n "*) sleep 2;; *) newsig="$(signature "$n")"; break;; esac
  done
  log "crash signature: $newsig"
else
  osascript -e 'tell application "System Events" to tell process "MusicWorkbench" to click button 1 of window 1' >/dev/null 2>&1
  sleep 6
fi
printf '{"label":"%s","iterations":%s,"result":"%s","search_field_rect":"%s %s %s %s","crash":%s}\n' \
  "$LABEL" "$ITER" "$result" "$FX" "$FY" "$FW" "$FH" "$newsig" >> "$JSONL"
log "done result=$result"
