"""Exercise a real frozen Windows EXE against our local, non-networking WSL fixture."""
from pathlib import Path
import hashlib
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
MARK = "__MW_PROMPT__:"
def eventually(test, seconds=14):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = test()
        if value:
            return value
        time.sleep(.025)
    raise AssertionError("Timed out waiting for the simulated peer or manager")

def run(binary, label, cleaned, mode):
    folder = HERE / "runs" / label / mode
    folder.mkdir(parents=True, exist_ok=False)
    state = folder / "service-runtime"
    (state/"distro").mkdir(parents=True)
    (state/"service.json").write_text(json.dumps({"name":"MusicWorkbench-Portable-"+"b"*12, "id":"b"*32, "install_dir":str(state/"distro")}), encoding="utf8")
    (folder/"settings.json").write_text('{"remember_service_credentials":false}', encoding="utf8")
    events = folder/"events.txt"
    def get_events():
        return events.read_text().splitlines() if events.exists() else []
    temp = folder / "temp"
    temp.mkdir()
    env={**os.environ, "MUSIC_WORKBENCH_ROOT":str(folder), "MUSIC_WORKBENCH_CRED_DIR":str(folder/"cred"),
         "SystemRoot":str(HERE/"simulated-windows"), "PATH":str(Path(os.environ["SystemRoot"])/"System32"),
         "MW_FIXTURE_MODE":mode, "MW_FIXTURE_EVENTS":str(events),
         "MW_FIXTURE_PROMPT":str(folder/"prompt"), "MW_FIXTURE_FINISH":str(folder/"finish"),
         "TEMP":str(temp), "TMP":str(temp)}
    for k in ("PYTHONPATH","PYTHONHOME","MW_TEST_WSL_DISTRO"): env.pop(k, None)
    q=queue.Queue()
    lines=[]
    p=subprocess.Popen([binary,"--start","--embedded"], cwd=folder, env=env, stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf8", errors="replace",
                       creationflags=subprocess.CREATE_NO_WINDOW)
    def consume():
        for line in p.stdout:
            lines.append(line.rstrip())
            if line.startswith(MARK):
                q.put(json.loads(line[len(MARK):]))
    thread=threading.Thread(target=consume, daemon=True); thread.start()
    def send(obj):
        p.stdin.write(json.dumps(obj)+"\n"); p.stdin.flush()
    try:
        first=q.get(timeout=14)
        assert first["kind"]=="credentials", first
        send({"apple_id":"test@example.invalid","password":"synthetic-fixture"})
        if mode=="challenge":
            eventually(lambda:"started" in get_events())
            send({"request_id":"expired-previous-session","code":"123451"})
            time.sleep(.65)
            (folder/"prompt").touch()
            prompt=q.get(timeout=14)
            assert prompt["kind"]=="2fa",prompt
            rid=prompt.get("request_id")
            if cleaned: assert rid, prompt
            send({"request_id":"different-from-current","code":"123452"})
            send({"request_id":rid,"code":"123453"})
            send({"request_id":rid,"code":"123454"})
            eventually(lambda:"legitimate" in get_events())
            time.sleep(.8)
            (folder/"finish").touch()
        rc=p.wait(timeout=14)
        thread.join(2)
        assert not any(secret in line for line in lines for secret in ("123451","123452","123453","123454","synthetic-fixture","test@example.invalid"))
        got=get_events()
        if mode=="challenge":
            expected=["started","prompt","legitimate"] if cleaned else ["started","early","prompt","stale","legitimate","replayed"]
            assert got==expected, (got,expected)
        else:
            assert got==["started"], got
        assert (rc!=0)==cleaned, (rc,lines)
        assert not (folder/"cred").exists()
        return {"fixture":mode,"peer_events":got,"exit_code":rc,"opaque_prompt_id":bool(rid) if mode=="challenge" else None,
                "fixture_credentials_persisted":False,"manager_log":lines}
    except BaseException:
        print("manager messages", [s for s in lines if "fixture" not in s and "example.invalid" not in s],get_events(), file=sys.stderr)
        raise
    finally:
        (folder/"finish").touch()
        if p.poll() is None:
            p.kill()
        p.wait(timeout=5)
        p.stdin.close()
        thread.join(4)
        p.stdout.close()

if __name__=="__main__":
    label = sys.argv[1]
    binary = Path(sys.argv[2]).resolve()
    assert label.replace("-","").isalnum() and binary.is_relative_to(HERE)
    assert (HERE/"simulated-windows/System32/wsl.exe").is_file()
    for port in (10020,20020):
        with socket.socket() as sock:
            sock.settimeout(.5)
            assert sock.connect_ex(("127.0.0.1",port))!=0, "Occupied test port; no service modified"
    old=sys.argv[3]=="original"
    assert old or sys.argv[3]=="corrected"
    rows=[run(binary,label,not old,mode) for mode in ("challenge","early-exit")]
    with binary.open("rb") as f: sha=hashlib.file_digest(f,"sha256").hexdigest()
    summary={"label":label,"binary_sha256":sha,"tests":rows}
    (HERE/"runs"/label/"report.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding="utf8")
    for row in rows: print(row["fixture"],row["peer_events"],row["exit_code"],row["opaque_prompt_id"])
