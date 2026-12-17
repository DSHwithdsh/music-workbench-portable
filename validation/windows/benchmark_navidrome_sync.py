"""Local two-tree test. Every sample is a valid, short synthetic FLAC. No server access."""

import argparse
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import Mock
import uuid
import psutil
from check_navidrome_features import synth, host, Engine, write_connection


def bench(temp, ffmpeg, limit):
    model = temp / "sample.flac"
    synth(ffmpeg, model)
    data = model.read_bytes()
    managed = temp / "fixture"
    managed.mkdir()
    root = temp / "曲库"
    left = temp / "本地"
    root.mkdir()
    left.mkdir()
    key = uuid.uuid4().hex
    p = dict(
        id=key,
        label="Bench",
        url="http://127.0.0.1:4533",
        user="bench",
        kind="password",
        library="1",
        library_name="Bench",
        root=str(root),
        version="0.65.0",
        layout="relative",
        template="",
        lyrics=True,
        cover=True,
        stream=True,
        admin=True,
        verified=uuid.uuid4().hex,
    )
    (root / (".mw-" + key + ".id")).write_bytes(p["verified"].encode())
    store = host.Store(managed)
    store.prepare(True)
    store.profile_dir(key, True)
    write_connection(store, p, "synthetic-key")
    e = Engine(store, ffmpeg, threading.Event())
    dest = e.destinations[key]
    dest.api = Mock()
    dest.api.scan.return_value = "test"

    def run(action, **kw):
        return e.handle("sync", dict(profile=key, action=action, **kw))

    proc = psutil.Process()
    try:
        run("bind", local=str(left))
        delta = 0
        for n in (1000, 10000, 50000):
            if n > limit:
                break
            for i in range(delta, n):
                for side in (left, root):
                    folder = side / ("测试" + str(i // 100))
                    if i % 100 == 0:
                        folder.mkdir()
                    (folder / f"{i:05}.flac").write_bytes(data)
            delta = n
            print("Synthetic pairs", n, flush=True)
            cpu = time.process_time()
            cold = run("preview", full=True)
            assert not cold["blocked"] and not cold["total"] and cold["equal"] == n
            run("apply", token=cold["token"], mode="safe")
            warm = run("preview")
            assert not warm["blocked"] and not warm["total"] and warm["read"] == 0, warm["read"]
            print(
                json.dumps(
                    dict(
                        files=n,
                        sha_seconds=cold["elapsed"],
                        incremental_seconds=warm["elapsed"],
                        cold_read=cold["read"],
                        warm_read=warm["read"],
                        cpu_s=round(time.process_time() - cpu, 2),
                        peak_MiB=round(proc.memory_info().peak_wset / 1024**2, 1),
                    )
                ),
                flush=True,
            )
        folder = left / "批量新增"
        folder.mkdir()
        for i in range(100):
            (folder / f"{i}.flac").write_bytes(data)
        plan = run("preview")
        dest.api.scan.reset_mock()
        started = time.monotonic()
        applied = run("apply", token=plan["token"], mode="safe")
        assert applied["completed"] == 100 and dest.api.scan.call_count == 1
        assert all((root / f"批量新增/{i}.flac").read_bytes() == data for i in range(100))
        print(
            "PASS 100 files, aggregate scan requests",
            dest.api.scan.call_count,
            "seconds",
            round(time.monotonic() - started, 2),
            flush=True,
        )
    finally:
        e.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("ffmpeg", type=Path)
    p.add_argument("--max", type=int, default=50000)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="MW-Bench-") as work:
        bench(Path(work), args.ffmpeg.resolve(strict=True), args.max)
