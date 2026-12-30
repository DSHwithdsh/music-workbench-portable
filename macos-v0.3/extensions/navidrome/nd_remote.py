"""Pinned TLS for the separately authorized, optional Navidrome helper."""

import base64
import hashlib
import hmac
import http.client
import json
from pathlib import Path
import re
import ssl
import tempfile
from urllib.parse import urlsplit

from music_core import file_hash
from nd_api import Access, Offline, endpoint
from nd_files import canonical, check_stop, verify_audio
from nd_trees import valid


def address(url, profile):
    url = endpoint(url)
    target = urlsplit(url)
    if (
        target.scheme != "https"
        or target.path
        or not target.port
        or target.hostname != urlsplit(profile["url"]).hostname
    ):
        raise ValueError("请填写同一服务器的 HTTPS 助手地址及端口，不能带路径")
    return url


def session(config, profile):
    url = urlsplit(address(config["url"], profile))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    # Private server certificate: enforce the manually confirmed SHA-256 pin
    # before sending any pairing code, RPC body or media, including on reconnect.
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if "pem" in config:
        with tempfile.TemporaryDirectory(prefix="MW-client-") as tmp:
            path = Path(tmp) / "identity.pem"
            if "ENCRYPTED PRIVATE KEY" not in config["pem"]:
                raise Access("设备密钥格式异常")
            path.write_text(config["certificate"] + config["pem"], encoding="ascii")
            ctx.load_cert_chain(path, password=config["password"])
    conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=12, context=ctx)
    conn.connect()
    try:
        actual = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(config["pin"], actual):
            raise Access("服务器助手证书指纹不符，未发送请求。请在服务器上核实。")
        conn.auto_open = False
        conn.sock.settimeout(330)
        return conn
    except BaseException:
        conn.close()
        raise


def request(d, config, action, *, params=None, upload=None, stop=None, progress=None):
    try:
        if upload:
            request(d, config, "preflight", params={"path": upload[1]})
        conn = session(config, d.profile)
        try:
            headers = {
                "X-Library": d.profile["library"],
                "Content-Type": "application/json",
                "Connection": "close",
            }
            if upload:
                path, relative, sha = upload
                size = path.stat().st_size
                chunk = 256 * 1024
                headers.update(
                    {
                        "X-Path64": base64.b64encode(relative.encode("utf-8")).decode("ascii"),
                        "X-Size": str(size),
                        "X-SHA256": sha,
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(size + 32 * ((size + chunk - 1) // chunk)),
                    }
                )

                def chunks():
                    with path.open("rb") as f:
                        last = -1
                        while block := f.read(chunk):
                            check_stop(stop)
                            yield hashlib.sha256(block).digest() + block
                            pct = f.tell() * 100 // size
                            if pct != last:
                                progress(dict(stage="upload", detail=f"正在向助手发送文件   {pct}%"))
                                last = pct

                body = chunks()
            else:
                body = json.dumps(params or {}).encode("utf-8")
            try:
                conn.request("POST", "/v1/" + action, body=body, headers=headers)
            finally:
                if upload:
                    body.close()
            with conn.getresponse() as resp:
                if resp.status != 200:
                    raise Access("助手拒绝操作，请检查配对码、设备授权、库编号和目标文件")
                buf = resp.read(128 * 1024 + 1)
                if len(buf) > 128 * 1024:
                    raise Access("助手响应超过限制")
                result = json.loads(buf)
                if not isinstance(result, dict):
                    raise Access("助手协议不匹配")
                return result
        finally:
            conn.close()
    except InterruptedError:
        raise
    except (OSError, http.client.HTTPException):
        raise Offline("助手连接中断，请检查助手进程与证书。操作结果请查审计记录。") from None


class Assistant:
    def __init__(self, engine):
        self.engine = engine

    def handle(self, d, action, url="", pin="", code="", device="", file="", relative=""):
        from nd_sync import get_setting, put_setting, Stop

        config = get_setting(d, "assistant")
        if action == "local":
            return dict(paired=bool(config), url=config.get("url", ""), id=config.get("id", ""))
        if action == "clear":
            put_setting(d, "assistant", {})
            return {}
        if action == "pair":
            if config:
                raise Access("该连接已配对，请先撤销旧设备")
            pin = pin.strip().lower().replace(":", "")
            if not re.fullmatch("[a-f0-9]{64}", pin) or not re.fullmatch("[a-f0-9]{16}", code):
                raise ValueError("请核对完整 SHA-256 指纹和一次性配对码")
            data = dict(url=address(url, d.profile), pin=pin)
            d.api.ensure_folder(d.profile)
            result = request(d, data, "pair", params=dict(code=code, device=device))
            data.update({k: result[k] for k in ("certificate", "pem", "password", "id")})
            if not re.fullmatch("[0-9a-f]{64}", data["id"]) or not hmac.compare_digest(
                hashlib.sha256(ssl.PEM_cert_to_DER_cert(data["certificate"])).hexdigest(), data["id"]
            ):
                raise Access("设备证书验证未通过")
            status = request(d, data, "status")
            put_setting(d, "assistant", data)
            return dict(status, id=data["id"])
        if not config:
            raise Access("请先单独配对服务器助手")
        if action == "forget":
            result = request(d, config, "forget")
            if result.get("revoked") is True:
                put_setting(d, "assistant", {})
            return result
        if action == "upload":
            d.api.ensure_folder(d.profile)
            stop = Stop(self.engine)
            path = canonical(file)
            valid(relative)
            if (
                path.suffix.casefold() != ".flac"
                or relative.split("/")[-1] != path.name
                or not path.is_file()
                or path.stat().st_nlink != 1
            ):
                raise Access("仅可发送手动选择的 FLAC 原名文件")
            verify_audio(path, d.ffmpeg, stop)
            sha = file_hash(path, cancel=stop)
            check_stop(stop)
            result = request(
                d, config, "upload", upload=(path, relative, sha), stop=stop, progress=self.engine.progress
            )
            if result.get("sha256") != sha or result.get("bytes") != path.stat().st_size:
                raise Access("服务器文件摘要验证失败")
            try:
                result["scan"] = d.api.scan(d.profile, [relative.rpartition("/")[0]])
            except Exception:
                result["scan"] = "已传输，扫描待重试"
            return result
        if action not in ("status", "logs", "audit", "backup", "restart"):
            raise Access("助手不支持该操作")
        return request(d, config, action)
