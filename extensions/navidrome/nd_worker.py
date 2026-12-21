"""One serialized writer for all destinations; only the pipe reader runs concurrently."""
import json
import queue
import threading
import time

from music_core import TaskCanceled
from nd_engine import Engine, clean_error


def run(stream, output, hello, store, ffmpeg, limit):
    inbox = queue.Queue(128)
    stop = threading.Event()

    def receive():
        # Associate cancellation with the UI action even before the worker dequeues it.
        current = None
        try:
            while True:
                raw = stream.readline(limit+1)
                if not raw or len(raw)>limit:
                    return
                message = json.loads(raw)
                del raw
                if message.get("op") == "cancel_action":
                    if current is not None:
                        current.set()
                    continue
                action_cancel = threading.Event()
                if message.get("op") in ("mix", "deploy", "sync", "assistant", "manage"):
                    current = action_cancel
                inbox.put_nowait((message, action_cancel))
                del message
        finally:
            stop.set()

    def send(op, mid="", result=None, error=""):
        raw = json.dumps(dict(op=op, id=mid, value=result, error=error),
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8")+b"\n"
        if len(raw)>limit:
            return send(op, mid, error="结果过多，请分批处理")
        output.write(raw)
        output.flush()

    engine = Engine(store, ffmpeg, stop)
    engine.progress = lambda data: send("progress", result=data)
    threading.Thread(target=receive, daemon=True).start()
    try:
        send("hello", hello["id"], engine.status())
        delay = .3
        changed, last_status = False, 0
        while not stop.is_set() and store.active():
            try:
                msg, engine.cancel = inbox.get(timeout=delay)
            except queue.Empty:
                msg = None
            requested = msg is not None
            if requested:
                op, mid = msg["op"], msg["id"]
                try:
                    value = engine.handle(op, msg["args"])
                    send(op, mid, result=value)
                    changed |= op in ("add", "remove", "pause", "auto", "enqueue", "skip", "test", "retry", "relogin")
                except (InterruptedError,TaskCanceled):
                    send(op, mid, error=("已取消，已识别的特征保留。刷新曲库可查看。"
                                         if op == "mix" else "已取消操作。已核验的文件保留，未完成的项目可以重新预览。"))
                except Exception as exc:
                    send(op, mid, error=clean_error(exc))
                finally:
                    msg = None
                    engine.cancel = None
            if stop.is_set():
                return
            if changed and (time.monotonic() - last_status > .35 or requested):
                send("changed", result=engine.status())
                last_status = time.monotonic()
                changed = False
            if not inbox.empty():
                delay = 0
                continue
            try:
                worked = engine.step()
            except (TaskCanceled, InterruptedError):
                return
            delay = .02 if worked else .45
            changed |= worked
    finally:
        engine.close()
