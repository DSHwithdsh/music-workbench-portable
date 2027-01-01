"""Opt-in two-way media sync. Three-way conflict detection with an explicit commit."""

from contextlib import contextmanager
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

from mutagen.flac import FLAC
from mac_runtime import process_env
from music_core import file_hash
from nd_api import Access, SCAN_REQUESTED
from nd_files import (
    Conflict,
    bound_root,
    check_stop,
    metadata,
    physical_relative,
    selected_root,
    verify_audio,
)
from nd_sftp import SFTP, settings
from nd_trees import Local, index, key, valid


def uid():
    return uuid.uuid4().hex


def too_many_missing(count, total):
    return count > 20 or count * 10 > total


def initialize(d):
    d.db.executescript("""
    CREATE TABLE IF NOT EXISTS mw_settings(name TEXT PRIMARY KEY, envelope TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS mw_baseline(
        path TEXT PRIMARY KEY, sha TEXT NOT NULL, lsize INTEGER, ltime INTEGER, rsize INTEGER, rtime INTEGER);
    CREATE TABLE IF NOT EXISTS mw_recycle(
        id TEXT PRIMARY KEY, side TEXT, path TEXT, sha TEXT, since INTEGER, binding TEXT);
    """)


def get_setting(d, name):
    initialize(d)
    record = d.db.execute("SELECT envelope FROM mw_settings WHERE name=?", (name,)).fetchone()
    if record:
        return d.store.vault.open(d.key, "settings-" + name, record[0])
    return {}


def put_setting(d, name, data):
    initialize(d)
    with d.db:
        if data:
            sealed = d.store.vault.seal(d.key, "settings-" + name, data)
            d.db.execute("INSERT OR REPLACE INTO mw_settings VALUES(?,?)", (name, sealed))
        else:
            d.db.execute("DELETE FROM mw_settings WHERE name=?", (name,))


def pcm(file, ffmpeg):
    cmd = [
        str(ffmpeg),
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-protocol_whitelist",
        "file",
        "-f",
        "flac",
        "-i",
        str(file),
        "-map",
        "0:a:0",
        "-c:a",
        "pcm_s32le",
        "-f",
        "hash",
        "-hash",
        "sha256",
        "-",
    ]
    check = subprocess.run(cmd, timeout=300, capture_output=True, env=process_env(ffmpeg))
    match = re.fullmatch(rb"SHA256=([a-fA-F0-9]{64})", check.stdout.strip())
    if check.returncode or not match:
        raise Access("FLAC 解码失败，未写入")
    info = FLAC(file).info
    return (
        info.sample_rate,
        info.channels,
        info.bits_per_sample,
        info.total_samples,
        info.md5_signature,
        match.group(1),
    )


def enrich(source, target, ffmpeg):
    """Only operate on a staged copy. Blank standard tags and absent cover only."""
    before = pcm(target, ffmpeg)
    incoming = pcm(source, ffmpeg)
    if (
        before[:4] != incoming[:4]
        or before[-1] != incoming[-1]
        or (before[4] and incoming[4] and before[4] != incoming[4])
    ):
        raise Conflict("同名 FLAC 音频不同，不允许合并标签")
    a, b = FLAC(source), FLAC(target)
    old_pictures = [p.write() for p in b.pictures]
    old_tags = {
        k: list(v)
        for k, v in (b.tags.as_dict() if hasattr(b.tags, "as_dict") else {k: b[k] for k in b.keys()}).items()
        if any(str(s).strip() for s in v)
    }
    standard = {
        "title",
        "album",
        "artist",
        "albumartist",
        "tracknumber",
        "tracktotal",
        "discnumber",
        "disctotal",
        "genre",
        "date",
        "composer",
        "lyricist",
        "comment",
        "lyrics",
        "unsyncedlyrics",
        "musicbrainz_trackid",
        "musicbrainz_albumid",
        "isrc",
    }
    changed = []
    for k in a.keys():
        if (
            (k in standard or re.fullmatch(r"(?:unsynced)?lyrics[-_:][a-z0-9_-]+", k))
            and (not any(v.strip() for v in b.get(k, [])))
            and any(v.strip() for v in a[k])
        ):
            b[k] = list(a[k])
            changed.append(k)
    if not old_pictures and a.pictures:
        for picture in a.pictures:
            b.add_picture(picture)
        changed.append("artwork")
    if not changed:
        raise Conflict("没有可安全补全的空白字段，未替换原文件")
    b.save()
    after = FLAC(target)
    if (
        pcm(target, ffmpeg) != before
        or any(after.get(k) != v for k, v in old_tags.items())
        or ([p.write() for p in after.pictures] != (old_pictures or [p.write() for p in a.pictures]))
    ):
        raise Conflict("音频、已有标签或封面校验异常，未写入")
    return changed


def _snapshot(tree, name, out=None):
    props = tree.info(name)
    if props is None:
        raise Conflict("文件已消失，请重新比较")
    digest = tree.materialize(name, out) if out is not None else tree.digest(name)
    if tree.info(name) != props:
        raise Conflict("读取期间文件已改变，请重新比较")
    return props, digest


def matches(record, side, props):
    if record is None or props is None:
        return False
    offset = 1 + side * 2
    return record[offset] is not None and record[offset : offset + 2] == props[1:]


def changes(left, right, base):
    if left == right:
        return "equal" if left else "gone"
    if not base:
        return "conflict" if left and right else ("new_local" if left else "new_server")
    if not left or not right:
        if (left or right) != base:
            return "delete_conflict"
        return "missing_local" if not left else "missing_server"
    if left == base:
        return "server_changed"
    if right == base:
        return "local_changed"
    return "conflict"


def disjoint(left, right):
    a, b = Path(left), Path(right)
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise Access("双向同步目录不可相同或互相嵌套")
    # Compare identities of the ancestors to catch aliases such as mapped drives.
    for x, y in ((a, b), (b, a)):
        ix = x.stat()
        if ix.st_ino and any(p.samefile(x) for p in [y, *y.parents] if p != Path(p.anchor)):
            raise Access("双向同步实际目录重叠")


def confirm_remote(tree, d, stop):
    """Validate SFTP and library authorization with a random, recoverable test song."""
    name = "MWCheck" + uid()
    rel = f"{name}/{name}.flac"
    with tempfile.TemporaryDirectory(prefix="mw-sftp-") as temp:
        file = Path(temp) / (name + ".flac")
        cmd = [
            str(d.ffmpeg),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-metadata",
            "title=" + name,
            "-metadata",
            "artist=MusicWorkbench",
            "-metadata",
            "album=" + name,
            "-c:a",
            "flac",
            str(file),
        ]
        subprocess.run(cmd, timeout=20, check=True, capture_output=True, env=process_env(d.ffmpeg))
        sha = file_hash(file)
        meta = metadata(file)[1]
        tree.publish(rel, file, sha)
        try:
            requested = d.api.scan(d.profile, [name]) == SCAN_REQUESTED
            for attempt in range(35):
                check_stop(stop)
                if d.api.confirm(d.profile, meta, rel)[0]:
                    tree.expect(rel, sha)
                    return
                if requested and attempt == 6:
                    tree.expect(rel, sha)
                    d.api.scan(d.profile, [name])
                stop.wait(1)
            raise Access("SFTP 路径不能在所选曲库中确认，请检查授权、目录及服务端扫描")
        finally:
            tree.cleanup_probe(rel, sha)
            if not stop.is_set():
                d.api.scan(d.profile, [name])


class Stop:
    def __init__(self, engine):
        self.engine = engine

    def is_set(self):
        return self.engine.stop.is_set() or self.engine.cancel is not None and self.engine.cancel.is_set()

    def wait(self, seconds):
        return self.engine.stop.wait(seconds) or self.is_set()


class Synchronizer:
    def __init__(self, engine):
        self.engine = engine
        self.stop = Stop(engine)
        self.preview = None

    def notify(self, detail):
        self.engine.progress(dict(stage="sync", detail=detail))

    @staticmethod
    def marker(d, side):
        return (".mw-sync-" if side == 0 else ".mw-") + d.key + ".id"

    def bind(self, d, local, remote=None):
        if get_setting(d, "sync"):
            raise Access("已有同步绑定，请先解除原绑定")
        d.api.ensure_folder(d.profile)
        root = selected_root(local)
        disjoint(root, self.engine.store.root / "data" / "extensions")
        for other in self.engine.destinations.values():
            cfg = get_setting(other, "sync")
            if cfg:
                disjoint(root, cfg["local"])
            if other.profile["root"]:
                disjoint(root, other.profile["root"])
                if physical_relative(other.profile, root / "mw-check") is not None:
                    raise Access("本地同步目录已是服务器曲库的一部分")
        if remote:
            if d.profile["root"]:
                raise Access("SFTP 请使用单独的无目录连接，不得重复绑定同一曲库")
            cfg = settings(**remote)
            for other in self.engine.destinations.values():
                found = get_setting(other, "sync").get("sftp")
                if found and found["host"] == cfg["host"] and found["port"] == cfg["port"]:
                    x, y = found["folder"] + "/", cfg["folder"] + "/"
                    if x.startswith(y) or y.startswith(x):
                        raise Access("该 SFTP 目录与其他同步任务重叠")
        else:
            cfg = None
        local_id, remote_id = uid(), uid() if remote else d.profile["verified"]
        self.notify("正在核对路径、目录标记与曲库访问权…")
        with (
            Local(root, self.stop) as left,
            SFTP(cfg, self.stop) if remote else Local(bound_root(d.profile), self.stop) as right,
        ):
            for ancestor in root.parents:
                if ancestor == Path(ancestor.anchor):
                    continue
                if any(ancestor.glob(".mw-*.id")):
                    raise Access("上级目录已有同步绑定")
            index(left)
            index(right, tokens=() if remote else (self.marker(d, 1),))
            if remote:
                confirm_remote(right, d, self.stop)
            token = self.marker(d, 0)
            left.write(token, [local_id.encode()])
            written = False
            try:
                if remote:
                    right.write(self.marker(d, 1), [remote_id.encode()])
                    written = True
                put_setting(
                    d,
                    "sync",
                    dict(token=uid(), local=str(root), sftp=cfg, local_id=local_id, remote_id=remote_id),
                )
            except BaseException:
                if written:
                    right.remove_marker(self.marker(d, 1), remote_id.encode())
                left.remove_marker(token, local_id.encode())
                raise
        return self.status(d)

    def check_markers(self, d, cfg, pair):
        for i, tree in enumerate(pair):
            if tree.small(self.marker(d, i)) != cfg[("local_id", "remote_id")[i]].encode():
                raise Access("曲库挂载点或目录验证标记已改变，已暂停同步")

    @contextmanager
    def trees(self, d, cfg):
        if not cfg:
            raise Access("请先绑定同步目录")
        d.api.ensure_folder(d.profile)
        with (
            Local(cfg["local"], self.stop) as left,
            SFTP(cfg["sftp"], self.stop) if cfg["sftp"] else Local(bound_root(d.profile), self.stop) as right,
        ):
            pair = (left, right)
            self.check_markers(d, cfg, pair)
            yield pair

    def unbind(self, d, cfg):
        self.preview = None
        with self.trees(d, cfg) as pair:
            if d.db.execute("SELECT 1 FROM mw_recycle LIMIT 1").fetchone():
                raise Access("回收区仍有可恢复文件，请先恢复后再解除绑定")
            local_token = cfg["local_id"].encode()
            pair[0].remove_marker(self.marker(d, 0), local_token)
            if cfg["sftp"]:
                try:
                    pair[1].remove_marker(self.marker(d, 1), cfg["remote_id"].encode())
                except BaseException:
                    pair[0].write(self.marker(d, 0), [local_token])
                    raise
        put_setting(d, "sync", {})
        with d.db:
            d.db.execute("DELETE FROM mw_baseline")
        return self.status(d)

    def status(self, d):
        cfg = get_setting(d, "sync")
        if not cfg:
            return dict(bound=False)
        remote = cfg["sftp"]
        return dict(
            bound=True,
            local=cfg["local"],
            sftp=bool(remote),
            remote=(remote["host"] + ":" + remote["folder"]) if remote else d.profile["root"],
            count=d.db.execute("SELECT COUNT(*) FROM mw_baseline").fetchone()[0],
        )

    def compare(self, d, cfg, full=False):
        self.preview = None
        started = time.monotonic()
        self.notify("正在读取两个目录，仅预览，不修改音乐…")
        with self.trees(d, cfg) as pair:
            files = [index(tree, tokens=(self.marker(d, i),)) for i, tree in enumerate(pair)]
            base = {r[0]: tuple(r[1:]) for r in d.db.execute("SELECT * FROM mw_baseline")}
            counts = [sum(k not in side for k in base) for side in files]
            paths = sorted(set(base).union(*files))
            equal = []
            diffs = []
            changes_by_id = {}
            for j, k in enumerate(paths):
                check_stop(self.stop)
                old = base.get(k)
                a, b = files[0].get(k), files[1].get(k)
                if (
                    a
                    and b
                    and not full
                    and not isinstance(pair[1], SFTP)
                    and a[0] == b[0]
                    and matches(old, 0, a)
                    and matches(old, 1, b)
                ):
                    continue
                if j and j % 100 == 0:
                    self.notify(f"正在核验变更文件    {j} / {len(paths)}")
                hashes = []
                for i, x in enumerate((a, b)):
                    if not x:
                        hashes.append(None)
                    elif not full and matches(old, i, x) and not isinstance(pair[i], SFTP):
                        hashes.append(old[0])
                    else:
                        hashes.append(pair[i].digest(x[0]))
                kind = changes(*hashes, old[0] if old else None)
                if a and b and a[0] != b[0]:
                    kind = "name_conflict"
                if kind == "equal":
                    equal.append((k, hashes[0], *a[1:], *b[1:]))
                elif kind != "gone":
                    item = dict(
                        path=(a or b)[0],
                        kind=kind,
                        local=a[0] if a else None,
                        server=b[0] if b else None,
                        hashes=hashes,
                        base=old[0] if old else None,
                    )
                    diffs.append(item)
                    if kind.startswith("new_"):
                        changes_by_id.setdefault((kind, hashes[0] or hashes[1]), []).append(item)
            # Collapse a unique rename instead of presenting it as deletion plus duplication.
            from collections import Counter

            candidates = Counter((r["kind"], r["base"]) for r in diffs)
            for item in diffs:
                kind = item["kind"]
                if kind in ("missing_local", "missing_server"):
                    side = kind.split("_")[1]
                    renamed = changes_by_id.get(("new_" + side, item["base"]), [])
                    if (
                        len(renamed) == 1
                        and candidates[kind, item["base"]] == 1
                        and not renamed[0].get("handled")
                    ):
                        item.update(kind="rename_" + side, renamed=renamed[0]["path"])
                        renamed[0]["handled"] = True
                        counts[int(side == "server")] -= 1
            diffs = [x for x in diffs if not x.get("handled")]
            disappeared = max(counts)
            breaker = too_many_missing(disappeared, len(base))
            self.check_markers(d, cfg, pair)
            self.preview = dict(
                token=uid(),
                profile=d.key,
                binding=cfg["token"],
                time=time.monotonic(),
                rows=diffs,
                equal=equal,
                blocked=breaker,
                missing=disappeared,
                absent=[k for k in base if k not in files[0] and k not in files[1]],
                counts=[len(side) for side in files],
                read=sum(t.bytes_read for t in pair),
                elapsed=round(time.monotonic() - started, 2),
            )
        return self.page(d, cfg, self.preview["token"])

    def validated(self, d, cfg, token):
        p = self.preview
        if (
            not p
            or not cfg
            or not token
            or p["token"] != token
            or p["profile"] != d.key
            or cfg["token"] != p["binding"]
            or time.monotonic() - p["time"] > 1200
        ):
            raise Access("比较结果已过期或目标已切换，请重新预览")
        return p

    def page(self, d, cfg, token, offset=0):
        p = self.validated(d, cfg, token)
        offset = max(0, int(offset))
        page = [dict(x, index=i) for i, x in enumerate(p["rows"][offset : offset + 200], offset)]
        return dict(
            token=token,
            rows=page,
            offset=offset,
            blocked=p["blocked"],
            missing=p["missing"],
            equal=len(p["equal"]),
            total=len(p["rows"]),
            counts=p["counts"],
            safe=sum(x["kind"].startswith("new_") for x in p["rows"]),
            read=p["read"],
            elapsed=p["elapsed"],
        )

    @staticmethod
    def recycle_path(d, record):
        if not re.fullmatch("[a-f0-9]{32}", record["id"]):
            raise Access("回收记录不正确")
        return ".mw-trash/" + d.key + "/" + record["id"] + "/" + valid(record["path"]).split("/")[-1]

    def recycle(self, d, cfg, side, tree, name, sha):
        tree.expect(name, sha)
        ignore = ".mw-trash/.ndignore"
        if tree.info(ignore) is None:
            tree.write(ignore, [b"*\n"])
        elif tree.small(ignore) != b"*\n":
            raise Access("回收目录已有外部配置，停止写入")
        r = dict(id=uid(), path=name, sha=sha, side=side, since=int(time.time()), binding=cfg["token"])
        path = self.recycle_path(d, r)
        # Durable receipt comes before the move, so a killed worker cannot orphan an original.
        with d.db:
            d.db.execute("INSERT INTO mw_recycle VALUES(:id,:side,:path,:sha,:since,:binding)", r)
        try:
            tree.move(name, path)
            tree.expect(path, sha)
        except BaseException:
            if tree.info(path) is None and tree.info(name):
                with d.db:
                    d.db.execute("DELETE FROM mw_recycle WHERE id=?", (r["id"],))
            raise
        return r

    def restore(self, d, cfg, receipt, alternate=False):
        r = d.db.execute(
            "SELECT * FROM mw_recycle WHERE id=? AND binding=?", (receipt, cfg["token"])
        ).fetchone()
        if not r:
            raise Access("回收记录不可用")
        name = valid(r["path"])
        with self.trees(d, cfg) as pair:
            tree = pair[int(r["side"])]
            old = self.recycle_path(d, r)
            if tree.info(old) is None:
                # Interrupted BEFORE the original moved (or AFTER recovery succeeded).
                tree.expect(name, r["sha"])
            else:
                tree.expect(old, r["sha"])
                if alternate:
                    path = Path(name)
                    name = path.with_stem(path.stem + " (恢复-" + receipt[:8] + ")").as_posix()
                tree.expect(name, None)
                tree.move(old, name)
                tree.expect(name, r["sha"])
        with d.db:
            d.db.execute("DELETE FROM mw_recycle WHERE id=?", (receipt,))
        self.preview = None
        if int(r["side"]) == 1:
            self.scan(d, {name})
        return self.trash(d, cfg)

    def trash(self, d, cfg, offset=0):
        if not cfg:
            return dict(rows=[], total=0, offset=0)
        total = d.db.execute("SELECT COUNT(*) FROM mw_recycle WHERE binding=?", (cfg["token"],)).fetchone()[0]
        rows = d.db.execute(
            "SELECT * FROM mw_recycle WHERE binding=? ORDER BY since DESC, id LIMIT 200 OFFSET ?",
            (cfg["token"], max(0, offset)),
        )
        return dict(rows=[dict(r) for r in rows], total=total, offset=offset)

    def scan(self, d, changed):
        if not changed:
            return ""
        try:
            return d.api.scan(d.profile, sorted({p.rpartition("/")[0] for p in changed}))
        except Exception:
            return "文件已校验，服务端扫描待手动重试"

    def publish(self, d, cfg, pair, item, action, changed):
        src, dst = (0, 1) if action in ("push", "fill_server") else (1, 0)
        path = item["path"]
        names = [item["local"] or path, item["server"] or path]
        sha = item["hashes"]
        if not sha[src] or item["kind"] == "name_conflict":
            raise Conflict("请检查文件路径与方向，同名异写需要先手动处理")
        with tempfile.TemporaryDirectory(prefix="MW-Sync-") as temp:
            tmp = Path(temp) / ("source" + Path(path).suffix)
            with tmp.open("xb") as f:
                source = _snapshot(pair[src], names[src], f)
                if source[1] != sha[src]:
                    raise Conflict("预览后源文件已发生变化，请重新比较")
            pair[dst].expect(names[dst], sha[dst])
            newhash = sha[src]
            if action.startswith("fill_"):
                if not sha[dst] or tmp.suffix.lower() != ".flac":
                    raise Conflict("仅支持两边都有的 FLAC")
                target = Path(temp) / "target.flac"
                with target.open("xb") as f:
                    if pair[dst].materialize(names[dst], f) != sha[dst]:
                        raise Conflict("目标已变化")
                enrich(tmp, target, d.ffmpeg)
                tmp = target
                newhash = file_hash(tmp)
            elif tmp.suffix.lower() == ".flac":
                verify_audio(tmp, d.ffmpeg, self.stop)
            tree = pair[dst]
            part = tree.stage(names[dst], tmp, newhash)
            saved = None
            try:
                check_stop(self.stop)
                self.check_markers(d, cfg, pair)
                pair[src].expect(names[src], sha[src])
                if sha[dst]:
                    saved = self.recycle(d, cfg, dst, tree, names[dst], sha[dst])
                tree.move(part, names[dst])
                destination, digest = _snapshot(tree, names[dst])
                if digest != newhash:
                    raise Conflict("发布后目标文件已改变，请重新比较")
                if dst:
                    changed.add(path)
            except BaseException:
                if saved and tree.info(names[dst]) is None:
                    backup = self.recycle_path(d, saved)
                    tree.expect(backup, sha[dst])
                    tree.move(backup, names[dst])
                    with d.db:
                        d.db.execute("DELETE FROM mw_recycle WHERE id=?", (saved["id"],))
                tree.discard(part)
                raise
            if newhash == sha[src]:
                # Keep the published ancestor even for a first push. NULL source
                # metadata forces compare() to hash again, even for same-stat edits.
                props = [(None, None), (None, None)]
                props[dst] = destination
                try:
                    if _snapshot(pair[src], names[src]) == source:
                        props[src] = source[0]
                except (FileNotFoundError, Conflict):
                    pass
                self.save(d, [(key(path), newhash, *props[0], *props[1])])
            # A field-only merge can leave two different tag sets. Do not declare
            # them byte-identical or use either as an automatic overwrite baseline.

    @staticmethod
    def save(d, items):
        with d.db:
            d.db.executemany("INSERT OR REPLACE INTO mw_baseline VALUES(?,?,?,?,?,?)", items)

    def _check_before_commit(self, d, cfg, pair, rows):
        # Either mount can change after preview, even for a one-way addition.
        # Only exempt a rename already paired during preview with unchanged bytes.
        base = {r[0] for r in d.db.execute("SELECT path FROM mw_baseline")}
        if base:
            for side, tree in enumerate(pair):
                check_stop(self.stop)
                live = index(tree, tokens=(self.marker(d, side),))
                missing = base.difference(live)
                if not too_many_missing(len(missing), len(base)):
                    continue
                kind = "rename_server" if side else "rename_local"
                for row in rows:
                    if row["kind"] != kind or key(row["path"]) not in missing:
                        continue
                    if key(row["renamed"]) in live:
                        check_stop(self.stop)
                        tree.expect(row["renamed"], row["base"])
                        missing.remove(key(row["path"]))
                if too_many_missing(len(missing), len(base)):
                    raise Access("预览后大量文件消失。请检查挂载状态，已暂停写入")
        self.check_markers(d, cfg, pair)
        check_stop(self.stop)

    def commit(self, d, cfg, token, action, indices):
        p = self.validated(d, cfg, token)
        if p["blocked"]:
            raise Access("大量文件消失。请先检查两个目录与挂载状态，已暂停写入")
        if action == "safe":
            selected = [r for r in p["rows"] if r["kind"].startswith("new_")]
        else:
            if (
                not indices
                or len(set(indices)) != len(indices)
                or any(type(i) is not int or i < 0 or i >= len(p["rows"]) for i in indices)
            ):
                raise Access("请重新选择当前预览中的文件")
            selected = [p["rows"][i] for i in indices]
        if action not in ("safe", "push", "pull", "fill_local", "fill_server", "trash", "rename"):
            raise ValueError("未知同步操作")
        self.preview = None
        changed = set()
        with self.trees(d, cfg) as pair:
            self._check_before_commit(d, cfg, pair, p["rows"])
            with d.db:
                d.db.executemany("INSERT OR REPLACE INTO mw_baseline VALUES(?,?,?,?,?,?)", p["equal"])
                d.db.executemany("DELETE FROM mw_baseline WHERE path=?", [(k,) for k in p["absent"]])
            try:
                for i, row in enumerate(selected, 1):
                    check_stop(self.stop)
                    self.notify(f"正在核验并处理    {i} / {len(selected)}")
                    self.check_markers(d, cfg, pair)
                    kind = row["kind"]
                    path = row["path"]
                    if action == "trash":
                        if kind not in ("missing_local", "missing_server"):
                            raise Conflict("只能联动回收一端消失且另一端未变的文件")
                        side = int(kind == "missing_local")
                        pair[1 - side].expect(path, None)
                        self.recycle(d, cfg, side, pair[side], path, row["base"])
                        if side:
                            changed.add(path)
                    elif action == "rename":
                        if not kind.startswith("rename_"):
                            raise Conflict("只能处理文件指纹一致的改名")
                        side = int(kind == "rename_local")
                        new = row["renamed"]
                        pair[1 - side].expect(path, None)
                        pair[1 - side].expect(new, row["base"])
                        pair[side].expect(path, row["base"])
                        pair[side].move(path, new)
                        pair[side].expect(new, row["base"])
                        self.save(d, [(key(new), row["base"], *pair[0].info(new), *pair[1].info(new))])
                        if side:
                            changed.update((path, new))
                    else:
                        if kind.startswith("rename_"):
                            raise Conflict("请单独确认改名，完成扫描后再处理标签")
                        mode = ("push" if kind == "new_local" else "pull") if action == "safe" else action
                        self.publish(d, cfg, pair, row, mode, changed)
                        continue
                    with d.db:
                        d.db.execute("DELETE FROM mw_baseline WHERE path=?", (key(path),))
            finally:
                scan = self.scan(d, changed)
        return dict(completed=len(selected), scan=scan, recorded=len(p["equal"]))

    def handle(self, d, action, **kw):
        cfg = get_setting(d, "sync")
        if action == "status":
            return self.status(d)
        if action == "bind":
            return self.bind(d, **kw)
        if action == "unbind" and cfg:
            return self.unbind(d, cfg)
        if action == "preview":
            return self.compare(d, cfg, **kw)
        if action == "page":
            return self.page(d, cfg, **kw)
        if action == "apply":
            return self.commit(d, cfg, kw["token"], kw["mode"], kw.get("indices", []))
        if action == "trash":
            return self.trash(d, cfg, **kw)
        if action == "restore" and cfg:
            return self.restore(d, cfg, **kw)
        raise Access("请先完成同步目录绑定")
