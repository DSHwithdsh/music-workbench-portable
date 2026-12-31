"""Per-destination durable archive queue. Single writer, no host configuration access."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
import uuid

from extension_host import folder, identifier, read_limit
from music_core import atomic_json, file_hash, ffmpeg_subprocess_kwargs, TaskCanceled
from nd_api import Api, Access, Offline, supports_target_scan
from nd_files import (Conflict, plan, probe, deliver, bound_root, under, validate_template,
                      check_stop, selected_root, physical_relative)


def clean_error(exc):
    if isinstance(exc, (Access, Offline, Conflict)):
        return str(exc)[:200]
    if type(exc) is ValueError and str(exc) and not str(exc).isascii():
        return str(exc)[:200]
    code = getattr(exc, "winerror", 0)
    if code == 65:
        stage = "连接共享"
        names = {"canonical": "解析目录", "under": "检查目录", "mkdir": "创建子目录",
                 "_stream": "暂存文件", "_publish": "发布文件", "_hex": "读取校验",
                 "remove_sample": "清理测试曲", "snapshot": "读取属性"}
        tb = exc.__traceback__
        while tb:
            stage = names.get(tb.tb_frame.f_code.co_name, stage)
            tb = tb.tb_next
        return f"{stage}时 Windows 拒绝网络访问（65）。请检查共享权限和工作台的网络访问策略。"
    if code in (32, 33):
        return f"文件正被扫描或占用（WinError {code}），请稍候"
    if isinstance(exc, PermissionError):
        return f"读写权限不足（{code or exc.errno}），请检查共享授权"
    if isinstance(exc, FileNotFoundError):
        return "目录或文件不可用，请检查共享连接、源文件和工具"
    if isinstance(exc, OSError):
        code = getattr(exc, "winerror", None) or exc.errno or 0
        return f"文件访问异常（{code}），请检查磁盘空间或网络共享"
    if isinstance(exc, sqlite3.Error):
        return "无法访问本地扩展队列，请检查磁盘空间和目录权限"
    if isinstance(exc, subprocess.SubprocessError):
        return "音频工具处理失败，请检查 FFmpeg"
    return "请求失败，请检查参数、连接和组件版本"


def _date():
    return time.time()


def _id():
    return uuid.uuid4().hex


def _binding(item):
    parts = [os.path.normcase(item["source"]), item["sha"]]
    if "sides" not in item:
        # Archive receipts are planned lazily. Deduplicate the complete plan in _copy.
        parts.append("unplanned")
    elif item["sides"]:
        parts.append(sorted((os.path.normcase(s["relative"]), s["sha"]) for s in item["sides"]))
    key = json.dumps(parts, ensure_ascii=False)
    return hashlib.sha256(key.encode()).hexdigest()


def _open_db(path):
    for ext in ("", "-journal", "-wal", "-shm"):
        file = path.with_name(path.name+ext)
        if file.is_symlink() or file.is_junction() or (file.exists() and file.stat().st_nlink > 1):
            raise Access("队列位置不安全")
    db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA trusted_schema=OFF;
        PRAGMA synchronous=FULL;
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, receipt TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
            title TEXT NOT NULL, destination TEXT NOT NULL, phase TEXT NOT NULL,
            result TEXT NOT NULL, detail TEXT NOT NULL, next REAL NOT NULL,
            attempts INTEGER NOT NULL, needs_scan INTEGER NOT NULL, updated REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS by_phase ON jobs (phase, result, next);
        CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS flags (id TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    return db


class Destination:
    def __init__(self, store, key, stop, ffmpeg):
        self.store, self.key, self.stop, self.ffmpeg = store, key, stop, ffmpeg
        self.home = store.profile_dir(key)
        self.box = folder(self.home/"inbox", True)
        self.connection = self.home/"connection.json"
        self.profile, secret = self.read()
        self.api = self.client(secret)
        self.db = _open_db(self.home/"queue.sqlite")
        self.blocked = self.flag("blocked")
        self.suspended = bool(self.flag("pause"))
        self.scan_after = 0
        self.last_error = ""
        self.offline_until = 0
        self.read_after = 0

    def client(self, secret):
        p = self.profile
        return Api(p["url"], p["user"], secret, p["kind"])

    def read(self):
        if self.connection.is_symlink() or self.connection.is_junction():
            raise Access("连接文件不可用")
        data = self.store.vault.open(self.key, "connection", json.loads(read_limit(self.connection)))
        return data["profile"], data["secret"]

    def flag(self, field):
        row = self.db.execute("SELECT value FROM flags WHERE id=?", (field,)).fetchone()
        return row[0] if row else ""

    def set_flag(self, field, value):
        with self.db:
            self.db.execute("REPLACE INTO flags VALUES (?,?)", (field, value))

    def pause(self, value):
        self.set_flag("pause", "1" if value else "")
        self.suspended = value

    def block(self, detail):
        self.set_flag("blocked", detail)
        self.blocked = detail

    def relogin(self, secret):
        api = self.client(secret)
        info = api.inspect()
        api.ensure_folder(self.profile)
        if info["user"] != self.profile["user"]:
            raise Access("请用原账号更新凭据。切换用户时应新建连接。")
        p = dict(self.profile, admin=info["admin"], version=info["version"], stream=info["stream"])
        write_connection(self.store, p, secret)
        self.profile, self.api = p, api
        self.block("")
        self.retry("")

    def insert(self, item):
        job = _id()
        payload = self.store.vault.seal(self.key, "job/"+job, item)
        row = (job, _binding(item), payload, Path(item["source"]).name, item.get("relative", ""),
               "copy", "waiting", "等待传输", 0, 0, 0, _date())
        return self.db.execute("INSERT OR IGNORE INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row).rowcount

    def consume(self):
        for file in self.box.glob("*.json"):
            if not re.fullmatch("[0-9a-f]{32}", file.stem):
                continue
            if file.is_symlink() or file.is_junction():
                raise Access("归档通知不能是链接")
            check_stop(self.stop)
            raw = read_limit(file, 4*1024**2)
            data = self.store.vault.open(self.key, "archive/"+file.stem, json.loads(raw))
            if data["profile"] != self.key or data["schema"] != 1 or not self.profile["verified"]:
                raise Access("归档通知与目标连接不匹配")
            with self.db:
                if self.db.execute("INSERT OR IGNORE INTO events VALUES (?)", (file.stem,)).rowcount:
                    for entry in data["entries"]:
                        if (Path(entry["source"]).suffix.casefold() != ".flac" or
                                not re.fullmatch("[a-f0-9]{64}", entry["sha"])):
                            raise Access("无效的 FLAC 归档记录")
                        self.insert(dict(entry, local=data["local"]))
            # Commit first. A crash between commit and unlink simply replays the receipt.
            file.unlink()
            self.scan_after = _date()+1.5
            return True
        return False

    def unpack(self, row):
        return self.store.vault.open(self.key, "job/"+identifier(row["id"]), row["payload"])

    def summary(self):
        counts = {r[0]: r[1] for r in self.db.execute("SELECT result, COUNT(*) FROM jobs GROUP BY result")}
        return dict(self.profile, verified=bool(self.profile["verified"]), counts=counts,
                    scan_target=self.profile["admin"] and supports_target_scan(self.profile.get("version")),
                    blocked=self.blocked, paused=self.suspended, warning=self.last_error)

    def rows(self, offset=0):
        return [dict(r) for r in self.db.execute(
            "SELECT id,title,destination,phase,result,detail,attempts FROM jobs "
            "ORDER BY (result IN ('done','skip')), updated DESC, rowid DESC LIMIT 200 OFFSET ?",
            (max(0, int(offset)),))]

    def update(self, job, result, detail, *, delay=0, scan=0, phase=None, attempts=0):
        now = _date()
        with self.db:
            self.db.execute("UPDATE jobs SET result=?,detail=?,next=?,needs_scan=?,"
                            "phase=COALESCE(?,phase), attempts=?,updated=? WHERE id=?",
                            (result, detail[:240], now+delay, scan, phase, attempts, now, job))

    def retry(self, job):
        with self.db:
            cursor = self.db.execute("""
                UPDATE jobs SET result=CASE phase WHEN 'copy' THEN 'waiting' ELSE 'pending' END,
                    next=0, attempts=0, detail=CASE phase WHEN 'copy' THEN '等待传输' ELSE '只重新确认入库' END
                WHERE (id=? OR (?='' AND result!='skip')) AND result!='done'
            """, (job, job))
        self.block("")
        self.last_error = ""
        self.offline_until = 0
        return cursor.rowcount

    def skip(self, job):
        with self.db:
            return self.db.execute("UPDATE jobs SET result='skip', detail='用户跳过，保留已有文件' "
                                   "WHERE id=? AND result!='done'", (job,)).rowcount

    def _failure(self, row, exc):
        detail = clean_error(exc)
        if isinstance(exc, Access):
            self.block(detail)
            return
        if isinstance(exc, Conflict):
            self.update(row["id"], "conflict", detail)
        elif getattr(exc, "winerror", 0) == 65:
            self.update(row["id"], "error", detail)
            self.block(detail)
        elif (isinstance(exc, (PermissionError, ValueError, subprocess.SubprocessError))
              and getattr(exc, "winerror", 0) not in (32, 33)):
            self.update(row["id"], "error", detail)
        elif isinstance(exc, (Offline, OSError)):
            n = row["attempts"] + 1
            wait = min(300, 3 * 2**min(7, n-1))
            if isinstance(exc, Offline):
                self.offline_until = _date()+wait
            state = "offline" if row["phase"] == "copy" else "pending"
            self.update(row["id"], state, detail + f"，{wait} 秒后重试",
                        delay=wait, attempts=n, scan=row["needs_scan"])
        else:
            self.update(row["id"], "error", detail)

    def _copy(self, row):
        item = self.unpack(row)
        if "meta" not in item:
            item = plan(self.profile, item["source"], item["local"], item["sha"], self.stop)
            payload = self.store.vault.seal(self.key, "job/"+row["id"], item)
            with self.db:
                updated = self.db.execute("UPDATE OR IGNORE jobs SET receipt=?,payload=?,destination=? WHERE id=?",
                                          (_binding(item), payload, item["relative"], row["id"]))
                if not updated.rowcount:
                    self.db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
                    return
        self.api.ensure_folder(self.profile)
        before = item["relative"]
        detail = deliver(self.profile, item, row["id"], self.stop, self.ffmpeg)
        if item["relative"] != before:
            # The selected source already exists under an alias of this share.
            # Commit the original relative path before the verification phase.
            payload = self.store.vault.seal(self.key, "job/"+row["id"], item)
            with self.db:
                self.db.execute("UPDATE jobs SET payload=?,destination=? WHERE id=?",
                                (payload, item["relative"], row["id"]))
        self.update(row["id"], "pending", detail+"，等待曲库扫描", phase="verify", scan=1)
        self.scan_after = _date()+1.5

    def _scan(self, rows):
        self.api.ensure_folder(self.profile)
        # A folder may contain many tracks. Only ask for one scan per batch of folders.
        folders = {Path(self.unpack(row)["relative"]).parent.as_posix() for row in rows}
        detail = self.api.scan(self.profile, folders)
        with self.db:
            self.db.executemany("UPDATE jobs SET needs_scan=0,detail=detail || ? ,next=?,attempts=0 WHERE id=?",
                                [(" · "+detail, _date()+1, r["id"]) for r in rows])

    def _confirm(self, row):
        item = self.unpack(row)
        root = bound_root(self.profile)
        target = under(root, item["relative"])
        if not target.is_file():
            raise Conflict("已传输的音频不可见。仅重新核对，不会再次上传")
        if target.stat().st_size != item["meta"]["size"]:
            raise Conflict("目标文件已变化，请人工核对")
        song, reason = self.api.confirm(self.profile, item["meta"], item["relative"])
        if song:
            if file_hash(target, cancel=self.stop) != item["sha"]:
                raise Conflict("服务器文件与已验证的版本不一致")
            self.update(row["id"], "done", "服务器已识别 · SHA-256 一致")
        else:
            n = row["attempts"]+1
            wait = min(300, 3*2**min(n-1, 7))
            self.update(row["id"], "pending", f"{reason}，{wait} 秒后只重查", delay=wait, attempts=n)

    def step(self):
        if self.last_error:
            return False
        if _date() >= self.read_after:
            if self.consume():
                return True
            self.read_after = _date()+.4
        if self.suspended or self.blocked or _date() < self.offline_until:
            return False
        row = self.db.execute("SELECT * FROM jobs WHERE phase='copy' AND result IN ('waiting','offline') "
                              "AND next<=? ORDER BY next, rowid LIMIT 1", (_date(),)).fetchone()
        batch = []
        if not row and _date() >= self.scan_after:
            batch = self.db.execute("SELECT * FROM jobs WHERE result='pending' AND needs_scan=1 AND next<=? "
                                    "ORDER BY rowid LIMIT 500", (_date(),)).fetchall()
        if not row and not batch:
            row = self.db.execute("SELECT * FROM jobs WHERE result='pending' AND needs_scan=0 AND next<=? "
                                  "ORDER BY next, rowid LIMIT 1", (_date(),)).fetchone()
        if not row and not batch:
            return False
        try:
            if batch:
                self._scan(batch)
            elif row["phase"] == "copy":
                self._copy(row)
            else:
                self._confirm(row)
        except (InterruptedError, TaskCanceled):
            raise
        except Exception as exc:
            for failed in batch or [row]:
                self._failure(failed, exc)
                if self.blocked:
                    break
        return True


def write_connection(store, profile, secret):
    key = profile["id"]
    payload = store.vault.seal(key, "connection", dict(profile=profile, secret=secret))
    atomic_json(store.profile_dir(key, True)/"connection.json", payload)


class Engine:
    def __init__(self, store, ffmpeg, stop):
        self.store, self.ffmpeg, self.stop = store, ffmpeg, stop
        self.destinations = {}
        self.inaccessible = {}
        self.draft = self.preview = self.search = self.playback = None
        self.play_until = 0
        self.turn = 0
        self.cooldown = {}
        self.deployment = self.synchronizer = self.assistant = self.mix = None
        self.progress = lambda data: None
        self.cancel = None
        for path in store.state.iterdir():
            if re.fullmatch("[0-9a-f]{32}", path.name):
                try:
                    destination = Destination(store, path.name, stop, ffmpeg)
                    self.destinations[path.name] = destination
                    # There is only one worker per installation. A killed preview
                    # may have left a short WAV. Never touch other user files.
                    for f in destination.home.glob("preview-*.wav"):
                        if re.fullmatch(r"preview-[0-9a-f]{32}\.wav", f.name) and not f.is_symlink():
                            try:
                                if f.is_file():
                                    f.unlink()
                            except OSError:
                                pass
                except Exception:
                    self.inaccessible[path.name] = "无法读取此连接，请在原 Windows 账户下操作"

    def stop_audio(self):
        if self.playback:
            import winsound
            winsound.PlaySound(None, 0)
            try:
                self.playback.unlink(missing_ok=True)
            except OSError:
                pass  # Cleanup will be retried by the next worker.
            self.playback = None

    def close(self):
        for d in self.destinations.values():
            d.db.close()
        self.stop_audio()

    def status(self):
        return dict(profiles=[d.summary() for d in self.destinations.values()], auto=self.store.route(),
                    unavailable=self.inaccessible)

    def discover(self, url, user, secret, kind):
        self.draft = None
        api = Api(url, user.strip(), secret, kind)
        if self.cooldown.get(api.url, 0) > _date():
            raise Access("认证暂时受限，请在 20 秒后重试")
        try:
            info = api.inspect()
        except Access:
            self.cooldown[api.url] = _date()+20
            raise
        token = _id()
        self.draft = (token, _date()+600, api, info)
        return dict(info, token=token, url=api.url)

    def add(self, token, label, library, root, layout, template, lyrics, cover):
        if not self.draft or self.draft[0] != token or self.draft[1] < _date():
            raise Access("请重新连接服务器")
        _, _, api, info = self.draft
        label = label.strip()
        if not label or len(label)>48 or any(ord(c)<32 for c in label):
            raise ValueError("请输入不超过 48 个字的连接名称")
        if any(d.profile["label"].casefold()==label.casefold() for d in self.destinations.values()):
            raise ValueError("连接名称已存在")
        name = next((f["name"] for f in info["folders"] if library==f["id"]), None)
        if name is None:
            raise Access("请选择已授权的曲库")
        key = _id()
        p = dict(id=key, label=label, url=api.url, user=info["user"], kind=api.kind, version=info["version"],
                 library=library, library_name=name, root=root.strip(), layout=layout, template=template.strip(),
                 lyrics=bool(lyrics), cover=bool(cover), stream=info["stream"], admin=info["admin"], verified="")
        p["example"] = validate_template(p)
        if p["root"]:
            location = selected_root(p["root"])
            p["root"] = str(location)
            from nd_sync import get_setting, disjoint
            for other in self.destinations.values():
                bound = get_setting(other, "sync")
                if bound:
                    disjoint(location, bound["local"])
                if other.profile["root"]:
                    previous = Path(other.profile["root"])
                    if (location.is_relative_to(previous) or previous.is_relative_to(location) or
                            physical_relative(other.profile, location/"mapping-check") is not None):
                        raise Access("目标目录已被其他连接使用或互相嵌套，请使用独立目录")
            p["verified"] = probe(p, api, self.ffmpeg, self.stop)
        else:
            api.ensure_folder(p)
        write_connection(self.store, p, api.secret)
        self.destinations[key] = Destination(self.store, key, self.stop, self.ffmpeg)
        self.draft = None
        return dict(id=key, example=p["example"])

    def automatic(self, key):
        if key:
            d = self.destinations[key]
            if d.blocked:
                raise Access(d.blocked)
            d.api.ensure_folder(d.profile)
            bound_root(d.profile)
        self.store.set_route(key)
        return key

    def prepare(self, d, paths, local):
        if not d.profile.get("verified"):
            raise Access("当前连接只读，请先选择并验证目标目录")
        self.preview = None
        plans, skipped = [], []
        if not 0 < len(paths) <= 500:
            raise ValueError("请一次选择 1 到 500 个文件")
        for value in dict.fromkeys(paths):
            check_stop(self.stop)
            try:
                if Path(value).suffix.casefold() != ".flac":
                    raise ValueError("仅发送 FLAC")
                item = plan(d.profile, value, local, stop=self.stop)
                plans.append(item)
            except (OSError, ValueError) as e:
                skipped.append(Path(value).name[:180]+" · "+clean_error(e))
        token = _id()
        self.preview = (token, d.key, _date()+600, plans)
        return dict(token=token, skipped=skipped, files=[
            dict(name=Path(i["source"]).name, relative=i["relative"],
                 inside=i["inside"], sides=[Path(s["relative"]).name for s in i["sides"]])
            for i in plans])

    def enqueue(self, d, token):
        preview, self.preview = self.preview, None
        if not preview or preview[:2] != (token, d.key) or preview[2] < _date():
            raise Access("发送预览已失效，请重新选择歌曲")
        with d.db:
            count = sum(d.insert(item) for item in preview[3])
        return dict(added=count, duplicates=len(preview[3])-count)

    def remove(self, key):
        from nd_sync import get_setting
        from nd_files import marker
        from nd_trees import Local
        destination = self.destinations.get(key)
        if destination is not None:
            if get_setting(destination, "sync"):
                raise Access("请先在双向同步页恢复回收区文件并解除绑定，避免丢失恢复记录")
            if get_setting(destination, "assistant"):
                raise Access("请先在助手页撤销配对或移除本机授权")
            profile = destination.profile
            if profile.get("verified"):
                # Delete only our own authenticated marker. Never follow a moved
                # mount or touch media. Offline removal keeps the remote marker.
                try:
                    with Local(bound_root(profile), self.stop) as tree:
                        tree.remove_marker(marker(profile).name, profile["verified"].encode("ascii"))
                except (OSError, ValueError, Access):
                    pass
        self.stop_audio()
        self.search = self.preview = None
        self.mix = None
        if key == self.store.route():
            self.automatic("")
        if key in self.destinations:
            self.destinations.pop(key).db.close()
        self.inaccessible.pop(key, None)
        # Only generated local records below the component's profile directory.
        home = self.store.profile_dir(key)
        inbox = folder(home/"inbox")
        if inbox.is_dir():
            for f in inbox.iterdir():
                if re.fullmatch("[0-9a-f]{32}\\.json", f.name) and not f.is_symlink() and f.is_file():
                    f.unlink()
            if not any(inbox.iterdir()):
                inbox.rmdir()
        for name in ("queue.sqlite", "queue.sqlite-journal", "queue.sqlite-shm",
                     "queue.sqlite-wal", "connection.json"):
            f = home/name
            if f.is_file() and not f.is_symlink():
                f.unlink()
        if not any(home.iterdir()):
            home.rmdir()

    def find(self, d, query):
        if not query.strip() or len(query)>200:
            raise ValueError("请填写不超过 200 字的搜索词")
        d.api.ensure_folder(d.profile)
        songs = d.api.search(d.profile["library"], query.strip())
        self.search = (d.key, {str(s["id"]) for s in songs if s.get("id")})
        return [dict(id=str(s["id"]), title=str(s.get("title",""))[:200],
                     artist=str(s.get("artist",""))[:200], album=str(s.get("album",""))[:200],
                     format=str(s.get("suffix","")).upper()[:20]) for s in songs[:80] if s.get("id")]

    def play(self, d, song):
        import winsound
        if not self.search or self.search[0] != d.key or song not in self.search[1]:
            raise Access("请在当前目标重新搜索并选择曲目")
        self.stop_audio()
        data = d.api.request("stream", audio=True, id=song, maxBitRate=128, format="mp3")
        self.playback = d.home/("preview-"+_id()+".wav")
        cmd = [str(self.ffmpeg), "-v", "error", "-protocol_whitelist", "pipe",
               "-format_whitelist", "mp3,flac,wav,ogg,mov,aac", "-i", "pipe:0", "-t", "25",
               "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", "-n", str(self.playback)]
        try:
            subprocess.run(cmd, input=data, capture_output=True, timeout=20, check=True,
                           **ffmpeg_subprocess_kwargs(self.ffmpeg))
            winsound.PlaySound(str(self.playback), winsound.SND_ASYNC | winsound.SND_FILENAME |
                               winsound.SND_NODEFAULT)
            self.play_until = time.monotonic()+26
        except Exception:
            self.stop_audio()
            raise

    def handle(self, op, args):
        if op == "status":
            return self.status()
        if op == "deploy":
            from nd_deploy import Deployment
            if not self.deployment:
                self.deployment = Deployment(self.stop)
            self.deployment.progress = self.progress
            self.deployment.cancelled = lambda: self.stop.is_set() or (self.cancel and self.cancel.is_set())
            return self.deployment.run(**args)
        if op == "discover":
            return self.discover(**args)
        if op == "forget":
            self.draft = self.preview = None
            return
        if op == "add":
            return self.add(**args)
        if op == "auto":
            return self.automatic(args["profile"])
        if op == "stop_audio":
            return self.stop_audio()
        key = identifier(args.get("profile"))
        if op == "remove":
            return self.remove(key)
        d = self.destinations[key]
        if op in ("manage","sync","assistant","mix"):
            params = {k:v for k,v in args.items() if k!="profile"}
            if op == "mix":
                from nd_mix import Mix
                if self.mix is None:
                    self.mix = Mix(self)
                return self.mix.handle(d, **params)
            if op == "manage":
                from nd_manage import manage
                return manage(self, d, **params)
            if op == "sync":
                from nd_sync import Synchronizer
                if self.synchronizer is None:
                    self.synchronizer = Synchronizer(self)
                return self.synchronizer.handle(d, **params)
            from nd_remote import Assistant
            if self.assistant is None:
                self.assistant = Assistant(self)
            return self.assistant.handle(d, **params)
        if op == "rows":
            return d.rows(args.get("offset", 0))
        if op == "pause":
            return d.pause(bool(args["value"]))
        if op == "retry":
            return d.retry(args.get("job",""))
        if op == "skip":
            return d.skip(identifier(args["job"]))
        if op == "relogin":
            return d.relogin(args["secret"])
        if op == "test":
            info = d.api.inspect()
            d.api.ensure_folder(d.profile)
            if d.profile["verified"]:
                bound_root(d.profile)
            d.block("")
            return info
        if op == "preview":
            return self.prepare(d, args["paths"], args["local"])
        if op == "enqueue":
            return self.enqueue(d, args["token"])
        if op == "search":
            return self.find(d, args["query"])
        if op == "play":
            return self.play(d, args["song"])
        raise Access("不支持的操作")

    def step(self):
        if self.playback and time.monotonic() >= self.play_until:
            self.stop_audio()
        if self.draft and self.draft[1] < _date():
            self.draft = None
        if self.preview and self.preview[2] < _date():
            self.preview = None
        places = list(self.destinations.values())
        for _ in places:
            self.turn = (self.turn+1) % len(places)
            d = places[self.turn]
            try:
                if d.step():
                    return True
            except (InterruptedError, TaskCanceled):
                raise
            except Exception as exc:
                d.last_error = clean_error(exc)
                d.blocked = "本地队列异常，已暂停。请检查目录或重新连接"
                return True
        return False
