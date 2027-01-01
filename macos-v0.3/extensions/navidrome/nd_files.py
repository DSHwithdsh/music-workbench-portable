"""One-way, fail-closed FLAC delivery to an explicitly tested local/SMB directory."""
import errno
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unicodedata
import uuid

from mutagen.flac import FLAC
from mutagen import MutagenError
from mac_runtime import process_env
from music_core import file_hash, rename_new
from music_organizer import layout_relative, transcode_name
from music_tags import read_audio_fields

from nd_api import Access, Offline, SCAN_REQUESTED

BLOCK = 1024 * 1024
LAYOUTS = ("artist", "album", "relative", "custom")
COVER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
COVERS = ("cover.jpg", "cover.png", "cover.jpeg", "cover.webp", "folder.jpg", "folder.png",
          "folder.jpeg", "folder.webp", "front.jpg", "front.png")


class Conflict(ValueError):
    pass


def check_stop(stop):
    if stop.is_set():
        raise InterruptedError("传输已暂停")


def _linked(path):
    return path.is_symlink()


def _reserved(name):
    # Preserve compatibility with common SMB shares even on a local Mac.
    stem = name.split(".", 1)[0].rstrip().upper()
    return (bool(re.search(r'[\x00-\x1f<>:"/\\|?*]', name)) or
            bool(re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]", stem)))


def _relative(value):
    path = Path(value)
    if (not path.parts or path.is_absolute() or
            any(part.startswith(".") or part.endswith((" ", ".")) or _reserved(part)
                or len(part.encode("utf-8")) > 255 for part in path.parts)):
        raise ValueError("文件名或相对路径不安全，请检查模板")
    return path


def canonical(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise ValueError("请选择本机或 Finder 已挂载的共享目录")
    if _linked(path) or path.resolve(strict=True) != path:
        raise ValueError("路径含链接，请选择真实路径")
    return path


def selected_root(value):
    # The server is managed separately. Never mount or create a missing share.
    root = canonical(value)
    if not root.is_dir() or root in (Path("/"), Path("/Volumes")):
        raise ValueError("请选择已存在的音乐文件夹")
    if root.is_relative_to("/Volumes") and not Path(*root.parts[:3]).is_mount():
        raise ValueError("卷未挂载，请先在 Finder 中连接共享或外置盘")
    return root


def under(root, name, create=False):
    part = _relative(name)
    if canonical(root) != root:
        raise Access("目标目录已改变，请重新测试")
    out = root
    for piece in part.parts:
        if out.is_dir() and not os.path.lexists(out/piece):
            # Windows may store NFC and NFD separately, macOS SMB may return
            # either spelling. Do not create a second entry with the same name.
            key = unicodedata.normalize("NFC", piece).casefold()
            with os.scandir(out) as entries:
                if any(unicodedata.normalize("NFC", e.name).casefold()==key for e in entries):
                    raise Conflict("目标有同名或不同 Unicode 写法的文件，请人工核对")
        out /= piece
        if out.exists() and out.stat().st_dev != root.stat().st_dev:
            raise Access("目标文件夹跨越其他挂载点")
        if _linked(out):
            raise ValueError("目标路径包含链接或目录联接")
        if create and out != root/part:
            if out.parent.stat().st_dev != root.stat().st_dev:
                raise Access("目标文件夹跨越其他挂载点")
            out.mkdir(exist_ok=True)
            if canonical(out) != out:
                raise ValueError("上级路径变化，请重新验证")
    if out.resolve() != out:
        raise ValueError("目标目录发生变化")
    if not out.is_relative_to(root):
        raise ValueError("拒绝写入授权目录之外")
    return out


def marker(profile):
    if not re.fullmatch("[0-9a-f]{32}", profile["id"]):
        raise ValueError("连接标识异常")
    return Path(profile["root"])/(".mw-" + profile["id"] + ".id")


def bound_root(profile):
    if not profile.get("verified"):
        raise Access("请先验证音乐库对应的目录")
    root = selected_root(profile["root"])
    token = marker(profile)
    if _linked(token) or not token.is_file() or token.stat().st_size != 32:
        raise Access("目录验证标记不可用，请检查挂载位置后重新验证")
    if token.read_bytes() != profile["verified"].encode("ascii"):
        raise Access("目标目录已更换，已阻止写入")
    return root


def physical_relative(profile, source, root=None):
    """Find a local/SMB alias of this binding without trusting a path prefix alone."""
    identity = root.stat() if root is not None else None
    token = marker(profile)
    for base in source.parents:
        same = identity and identity.st_ino and os.path.samestat(identity, base.stat())
        if not same:
            # A network share may report different device IDs through different protocols.
            test = base/token.name
            if (_linked(test) or not test.is_file() or test.stat().st_size != 32 or
                    test.read_bytes() != profile["verified"].encode("ascii")):
                continue
        return _relative(source.relative_to(base))
    return None


def path_for(profile, source, local, tags):
    title = transcode_name(tags["title"], source, ".flac")
    artist = tags["album_artist"] or tags["artist"] or "未知艺人"
    fields = dict(tags, album_artist=artist, title=tags["title"] or title[:-5])
    layout = profile["layout"]
    if layout == "relative":
        rel = source.relative_to(local)
    elif layout == "custom":
        if not profile["template"].strip():
            raise ValueError("自定义路径模板不能为空")
        rel = layout_relative(source, fields, "legacy_task", template=profile["template"])
    elif layout in ("album", "artist"):
        rel = layout_relative(source, fields, "artist_album").with_name(title)
        if layout == "album":
            rel = Path(*rel.parts[1:])
    else:
        raise ValueError("不支持的目录布局")
    return _relative(rel)


def validate_template(profile):
    if profile["layout"] not in LAYOUTS or len(profile["template"]) > 220:
        raise ValueError("请检查目录模板")
    if profile["layout"] == "custom":
        for component in profile["template"].replace("\\", "/").split("/"):
            if _reserved(re.sub(r"\{[^}]*\}", "title", component)):
                raise ValueError("自定义模板含无效字符或共享目录保留名称")
    tags = dict(title="示例曲目", album_artist="专辑艺人", artist="歌手", album="专辑", disc="1", track="2")
    return path_for(profile, Path("本地/示例曲目.flac"), Path("本地"), tags).as_posix()


def metadata(source):
    try:
        audio = FLAC(source)
        tags = read_audio_fields(audio)
        info = audio.info
    except (MutagenError, ValueError, TypeError) as exc:
        raise ValueError("不是可读取的 FLAC 文件") from exc
    if info.length <= 0:
        raise ValueError("FLAC 时长无效")
    def number(field):
        first = tags[field].split("/")[0]
        return int(first) if first.isdecimal() else 0
    return tags, dict(title=tags["title"] or source.stem, artist=tags["artist"], album=tags["album"],
                      size=source.stat().st_size, duration=info.length, track=number("track"),
                      discNumber=number("disc"), samplingRate=info.sample_rate,
                      bitDepth=info.bits_per_sample, channelCount=info.channels)


def companions(source, target, profile):
    pairs = []
    if not (profile.get("lyrics") or profile.get("cover")):
        return pairs
    entries = {p.name.casefold(): p for p in source.parent.iterdir() if not p.name.startswith(".")}
    if profile.get("lyrics"):
        pattern = re.compile(re.escape(source.stem) + r"((?:\.[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*)?\.(?:lrc|txt|ttml))$", re.I)
        for path in entries.values():
            m = pattern.fullmatch(path.name)
            if m:
                pairs.append((path, target.with_name(target.stem + m.group(1))))
    if profile.get("cover"):
        for ext in COVER_EXTENSIONS:
            image = entries.get(source.with_suffix(ext).name.casefold())
            if image and image.name.casefold() not in COVERS and target.with_suffix(ext).name.casefold() not in COVERS:
                pairs.append((image, target.with_suffix(ext)))
                break
        for name in COVERS:
            if name in entries:
                pairs.append((entries[name], target.with_name(name)))
                break
    return pairs


def plan(profile, source, local, expected="", stop=None):
    source = canonical(source)
    local = canonical(local)
    if not source.is_relative_to(local) or source.suffix.lower() != ".flac" or not source.is_file():
        raise ValueError("只接受已归档的本地 FLAC")
    _relative(source.relative_to(local))
    sha = file_hash(source, cancel=stop)
    if expected and sha != expected:
        raise Conflict("归档后源文件已改变，请在音乐库重新发送")
    tags, meta = metadata(source)
    root = Path(profile["root"])
    inside = source.is_relative_to(root)
    rel = source.relative_to(root) if inside else path_for(profile, source, local, tags)
    sides = []
    if not inside:
        for path, dest in companions(source, rel, profile):
            if canonical(path) != path or not path.is_file() or path.stat().st_size > 32 * 1024**2:
                raise ValueError("伴随文件不是普通文件或体积过大")
            sides.append(dict(source=str(path), relative=_relative(dest).as_posix(),
                              sha=file_hash(path, cancel=stop), cover=path.suffix.casefold() in COVER_EXTENSIONS))
    return dict(source=str(source), local=str(local), relative=rel.as_posix(), sha=sha,
                meta=meta, sides=sides, inside=inside)


def with_share_retry(operation, stop):
    for wait in (0, .1, .3, .6, 1.2, 2):
        if stop.wait(wait):
            raise InterruptedError()
        try:
            return operation()
        except OSError as exc:
            if exc.errno not in (errno.EBUSY, errno.EAGAIN, errno.ETXTBSY):
                raise
    raise Offline("文件正在使用，稍后重试")


def _hex(path, stop):
    return with_share_retry(lambda: file_hash(path, cancel=stop), stop)


def _stream(source, part, sha, stop):
    """Resume only an exact byte prefix of this immutable source snapshot."""
    length = source.stat().st_size
    h = hashlib.sha256()
    with source.open("rb") as src:
        if os.path.lexists(part):
            if _linked(part) or not part.is_file() or part.stat().st_nlink > 1 or part.stat().st_size > length:
                raise Conflict("暂存文件异常，已停止写入")
            with part.open("rb") as prior:
                for chunk in iter(lambda: prior.read(BLOCK), b""):
                    check_stop(stop)
                    if chunk != src.read(len(chunk)):
                        raise Conflict("暂存内容与源文件不一致")
                    h.update(chunk)
            mode = "ab"
        else:
            mode = "xb"
        flags = os.O_WRONLY | os.O_NOFOLLOW | (os.O_APPEND if mode == "ab" else os.O_CREAT | os.O_EXCL)
        with os.fdopen(os.open(part, flags, 0o600), mode) as out:
            opened = os.fstat(out.fileno())
            if opened.st_nlink != 1 or not os.path.samestat(opened, part.lstat()) or out.tell() != src.tell():
                raise Conflict("暂存文件发生变化")
            for chunk in iter(lambda: src.read(BLOCK), b""):
                check_stop(stop)
                out.write(chunk)
                h.update(chunk)
            out.flush()
            os.fsync(out.fileno())
    if h.hexdigest() != sha or part.stat().st_size != length or _hex(part, stop) != sha:
        raise Conflict("大小或 SHA-256 校验失败，未发布")


def _publish(part, target, stop):
    try:
        with_share_retry(lambda: rename_new(part, target), stop)
    except FileExistsError:
        raise Conflict("发布时出现同名文件，已保护原文件") from None


def verify_audio(source, ffmpeg, stop):
    check_stop(stop)
    cmd = [str(ffmpeg), "-v", "error", "-nostdin", "-xerror", "-f", "flac", "-i", str(source),
           "-map", "0:a:0", "-f", "null", "-"]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env=process_env(ffmpeg)) as proc:
        while proc.poll() is None:
            if stop.wait(.15):
                proc.terminate()
                raise InterruptedError()
        if proc.returncode:
            raise ValueError("FLAC 解码校验失败，请检查源文件")


def deliver(profile, item, job, stop, ffmpeg):
    if not re.fullmatch("[0-9a-f]{32}", job):
        raise ValueError("无效任务编号")
    root = bound_root(profile)
    # Offline planning must never wait on SMB. Check physical identity when
    # the share is online, before creating even a single album directory.
    target = under(root, item["relative"])
    if target.suffix.lower() != ".flac":
        raise ValueError("输出必须为 FLAC")
    existing_audio = os.path.lexists(target)
    if existing_audio:
        if not target.is_file() or _hex(target, stop) != item["sha"]:
            size = target.stat().st_size if target.is_file() else 0
            raise Conflict(f"同名文件内容不同：目标 {size} B，本地 {item['meta']['size']} B。两份文件均已保留")
        verify_audio(target, ffmpeg, stop)
        if not item["sides"]:
            return "原文件已在库目录，未重复传输"
    if item["inside"]:
        raise Conflict("原文件已移动，不能复制回原位置")
    local = canonical(item["local"])
    source = canonical(item["source"])
    _relative(source.relative_to(local))
    alias = physical_relative(profile, source, root)
    if alias is not None:
        existing = under(root, alias)
        if not existing.is_file() or _hex(existing, stop) != item["sha"]:
            raise Conflict("目标库的另一访问路径与源文件不一致，请核对")
        verify_audio(source, ffmpeg, stop)
        item.update(relative=alias.as_posix(), inside=True, sides=[])
        return "此文件已在目标库的另一访问路径，未重复传输"
    if source.suffix.lower() != ".flac" or _hex(source, stop) != item["sha"]:
        raise Conflict("源文件已改变，请重新预览")
    if not existing_audio:
        verify_audio(source, ffmpeg, stop)
    staged = []
    notes = []
    parts = item["sides"] if existing_audio else [*item["sides"], item]
    for i, entry in enumerate(parts):
        check_stop(stop)
        dest = under(root, entry["relative"], create=True)
        src = canonical(entry["source"])
        if src.parent != source.parent or dest.parent != target.parent:
            raise ValueError("伴随文件超出专辑目录")
        if entry is not item:
            if (src, Path(entry["relative"])) not in companions(source, Path(item["relative"]), profile):
                raise Conflict("伴随文件清单已变化")
            if entry["cover"]:
                names = COVERS if dest.name.casefold() in COVERS else {target.stem.casefold() + ext for ext in COVER_EXTENSIONS}
                if any(p.name.casefold() in names for p in dest.parent.iterdir()):
                    notes.append("保留已有封面")
                    continue
            if os.path.lexists(dest):
                if not dest.is_file() or _hex(dest, stop) != entry["sha"]:
                    notes.append("保留已有封面" if entry["cover"] else "保留已有歌词")
                continue
        part = dest.with_name(f".mw-{job}-{i}.part")
        with_share_retry(lambda: _stream(src, part, entry["sha"], stop), stop)
        staged.append((entry, part, dest))
    for entry, part, dest in staged:
        if _hex(canonical(entry["source"]), stop) != entry["sha"]:
            raise Conflict("传输期间源文件发生变化，未发布音频")
    if existing_audio and (under(root, item["relative"]) != target or _hex(target, stop) != item["sha"]):
        raise Conflict("传输期间目标音频已变化，未发布伴随文件")
    for entry, part, dest in staged:
        if bound_root(profile) != root or under(root, entry["relative"]) != dest or _linked(part):
            raise Access("目标位置已变化，停止发布")
        if _hex(part, stop) != entry["sha"]:
            raise Conflict("暂存内容已变化，停止发布")
        _publish(part, dest, stop)
    if _hex(target, stop) != item["sha"]:
        raise Conflict("发布后校验失败，请人工核对")
    return "；".join(["SHA-256 一致", *dict.fromkeys(notes)])


def remove_sample(path, sha):
    # A server-side scanner may retain an open handle after reporting a hit.
    for delay in (0, .15, .35, .75, 1.5, 2.5):
        if delay:
            time.sleep(delay)
        try:
            if path.is_file() and not _linked(path) and file_hash(path) == sha:
                path.unlink()
            return
        except OSError as exc:
            if exc.errno not in (errno.EBUSY, errno.EAGAIN, errno.ETXTBSY):
                raise
    raise Access("测试文件仍被占用，请稍后检查测试目录 " + path.parent.name)


def probe(profile, api, ffmpeg, stop, timeout=35):
    """Prove that this writable directory actually feeds this user's selected library."""
    api.ensure_folder(profile)
    root = selected_root(profile["root"])
    if not root.is_dir():
        raise ValueError("请选择已存在的音乐目录")
    identity = root.stat()
    name = "MWCheck" + uuid.uuid4().hex
    dest = under(root, name + "/" + name + ".flac")
    token = marker(profile)
    if os.path.lexists(token):
        # Never replace a marker if the mapping changed.
        if not profile.get("verified") or bound_root(profile) != root:
            raise Access("该目录已有其他验证标记")
    with tempfile.TemporaryDirectory(prefix="mw-nd-probe-") as folder:
        sample = Path(folder)/dest.name
        cmd = [str(ffmpeg), "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
               "-metadata", "title="+name, "-metadata", "artist=MusicWorkbench",
               "-metadata", "album="+name, "-c:a", "flac", str(sample)]
        subprocess.run(cmd, capture_output=True, timeout=15, check=True, env=process_env(ffmpeg))
        sha = _hex(sample, stop)
        meta = metadata(sample)[1]
        rel = dest.relative_to(root).as_posix()
        part = dest.with_name("."+name+".part")
        dest.parent.mkdir()
        wrote = False
        try:
            if under(root, rel) != dest:
                raise Access("目录已变化")
            with_share_retry(lambda: _stream(sample, part, sha, stop), stop)
            _publish(part, dest, stop)
            wrote = True
            reason = api.scan(profile, [name])
            started = time.monotonic()
            until = started + timeout
            # The server may accept a request while its startup scan is still
            # running. Retry only the same disposable directory once. Never
            # request a full scan or retry a refusal or authentication failure.
            retry_at = started + 6 if reason == SCAN_REQUESTED else None
            while time.monotonic() < until:
                check_stop(stop)
                if api.confirm(profile, meta, rel)[0]:
                    if under(root, rel) != dest or _hex(dest, stop) != sha:
                        raise Access("测试文件已变化，拒绝绑定")
                    break
                if retry_at is not None and time.monotonic() >= retry_at:
                    if under(root, rel) != dest or _hex(dest, stop) != sha:
                        raise Access("测试文件已变化，拒绝绑定")
                    retry_at = None
                    reason = api.scan(profile, [name])
                stop.wait(1)
            else:
                raise Access("写入成功，但指定库未识别测试曲目。"+reason+"。请检查目录映射或扫描间隔。")
        finally:
            if under(root, rel) == dest:
                if wrote:
                    remove_sample(dest, sha)
                    if not stop.is_set():
                        try:
                            api.scan(profile, [name])
                        except (Access, Offline):
                            pass
                remove_sample(part, sha)
                try:
                    dest.parent.rmdir()
                except OSError:
                    pass
    check_stop(stop)
    if profile.get("verified"):
        return profile["verified"]
    if canonical(root) != root or (identity.st_ino and not os.path.samestat(root.stat(), identity)):
        raise Access("目标目录已更换，拒绝绑定")
    value = uuid.uuid4().hex
    with token.open("xb") as f:
        f.write(value.encode("ascii"))
    return value
