"""Exercise interactive login and cached-session fallback using loopback and a synthetic WSL peer."""
from contextlib import ExitStack
from pathlib import Path
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from frozen_protocol import HERE, MARK, eventually

binary=Path(sys.argv[1]).resolve()
assert binary.is_relative_to(HERE) and sys.argv[2].replace("-", "").isalnum()
root=HERE/"runs"/sys.argv[2]
root.mkdir(parents=True)
state=root/"service-runtime"
(state/"distro").mkdir(parents=True)
(state/"service.json").write_text(json.dumps({"id":"b"*32,"name":"MusicWorkbench-Portable-"+"b"*12,
                                             "install_dir":str(state/"distro")}))
(root/"settings.json").write_text('{"remember_service_credentials":true}')
events=root/"events.txt"
finish=root/"finish"
credential=state/"account-cred.json"
rows=[]
for mode in ("fresh","cached","expired"):
    env=dict(os.environ,SystemRoot=str(HERE/"simulated-windows"),MUSIC_WORKBENCH_ROOT=str(root),
             MUSIC_WORKBENCH_CRED_DIR=str(root/"profile"),MW_FIXTURE_EVENTS=str(events),
             MW_FIXTURE_MODE=mode,MW_FIXTURE_FINISH=str(finish),MW_FIXTURE_PROMPT=str(root/"prompt"))
    if mode!="fresh":
        env["MW_FIXTURE_CACHE"]="1"
    events.write_text("")
    finish.unlink(missing_ok=True)
    (root/"prompt").touch()
    proc=subprocess.Popen([binary,"--start","--embedded"],cwd=root,env=env,stdin=-1,stdout=-1,stderr=-2,
                          text=True,encoding="utf8",creationflags=subprocess.CREATE_NO_WINDOW)
    prompts=queue.Queue()
    log=[]
    def read():
        for line in proc.stdout:
            log.append(line)
            if line.startswith(MARK):
                prompts.put(json.loads(line[len(MARK):]))
    reader=threading.Thread(target=read,daemon=True)
    reader.start()
    def send(data):
        proc.stdin.write(json.dumps(data)+"\n")
        proc.stdin.flush()
    try:
        if mode!="cached":
            assert prompts.get(timeout=12)["kind"]=="credentials"
            send({"apple_id":"user@example.invalid","password":"synthetic-fixture"})
            pending=prompts.get(timeout=12)
            assert pending["kind"]=="2fa" and type(pending["request_id"]) is int
            send({"code":"123453","request_id":pending["request_id"]})
            eventually(lambda:"legitimate" in events.read_text())
        else:
            eventually(lambda:"restore" in events.read_text())
        with ExitStack() as stack:
            for port in (10020,20020):
                sock=stack.enter_context(socket.socket())
                sock.bind(("127.0.0.1",port))
                sock.listen(16)
            if mode=="cached":
                eventually(lambda:any("会话已恢复" in line for line in log))
                assert prompts.empty()
            else:
                eventually(lambda:any("加密保存账号" in line for line in log))
                assert credential.is_file() and "synthetic-fixture" not in credential.read_text()
            finish.touch()
            assert proc.wait(timeout=10)==0
        reader.join(2)
        assert not any(secret in line for line in log for secret in ("user@example.invalid","123453","synthetic-fixture"))
        actual=events.read_text().splitlines()
        assert actual=={"fresh":["started","prompt","legitimate"],"cached":["restore"],
                        "expired":["restore","started","prompt","legitimate"]}[mode],actual
        rows.append({"mode":mode,"events":actual,"ready":True,"exit":proc.returncode})
    except BaseException:
        print("fixture mode", mode, "events", events.read_text().splitlines(),
              "save_error", any("无法本地加密保存账号" in line for line in log), "process_exit",proc.poll(),
              "socket-ready probe reached", any("就绪" in line for line in log), flush=True)
        raise
    finally:
        finish.touch()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdin.close()
        reader.join(2)
        proc.stdout.close()
(root/"report.json").write_text(json.dumps(rows,indent=2)+"\n")
print(json.dumps(rows))
