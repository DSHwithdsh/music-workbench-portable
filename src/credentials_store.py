"""Current-user Windows DPAPI credentials, with an encrypted profile backup."""
import base64
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

PROTECTION = "win32-dpapi-current-user"
ENTROPY = b"MusicWorkbench-AppleID-v1"
CRYPTPROTECT_UI_FORBIDDEN = 1


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]


def _crypt(data, *, encrypt, entropy_bytes=ENTROPY):
    if os.name != "nt":
        raise OSError("此系统无法使用 Windows DPAPI")
    source = ctypes.create_string_buffer(data)
    entropy = ctypes.create_string_buffer(entropy_bytes)
    incoming = _Blob(len(data), ctypes.addressof(source))
    salt = _Blob(len(entropy_bytes), ctypes.addressof(entropy))
    out = _Blob()
    dll = ctypes.windll.crypt32
    function = dll.CryptProtectData if encrypt else dll.CryptUnprotectData
    blob_ptr = ctypes.POINTER(_Blob)
    function.argtypes = [blob_ptr, ctypes.c_void_p, blob_ptr, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, blob_ptr]
    function.restype = wintypes.BOOL
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        if not function(ctypes.byref(incoming), None, ctypes.byref(salt), None, None,
                        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            raise ctypes.WinError()
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        if out.pbData:
            free(out.pbData)


def mask_apple_id(apple_id: str) -> str:
    local, separator, domain = apple_id.strip().partition("@")
    if not local:
        return "***" if separator else ""
    return local[0] + "***" + (local[-1] if len(local) > 2 else "") + separator + domain


def credential_paths(root=None) -> tuple[Path, Path | None]:
    if root is None:
        from music_core import ROOT
        root = ROOT
    primary = Path(root) / "service-runtime/account-cred.json"
    override = os.environ.get("MUSIC_WORKBENCH_CRED_DIR")
    if override is not None:
        return primary, Path(override) / primary.name if override else None
    if os.name == "nt":
        profile = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        profile = Path.home() / ".config"
    return primary, profile / "MusicWorkbench" / primary.name


def _write(path, envelope):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def save_credentials(root, apple_id: str, password: str) -> Path:
    apple_id = apple_id.strip()
    if not apple_id or not password:
        raise ValueError("请输入 Apple ID 和密码")
    payload = json.dumps(dict(version=1, apple_id=apple_id, password=password)).encode()
    envelope = dict(version=1, protection=PROTECTION, apple_id_hint=mask_apple_id(apple_id),
                    updated_at=datetime.now(timezone.utc).isoformat(),
                    blob=base64.b64encode(_crypt(payload, encrypt=True)).decode("ascii"))
    primary, profile = credential_paths(root)
    _write(primary, envelope)
    if profile and profile != primary:
        _write(profile, envelope)
    return primary


def _read(root, mirror=False):
    primary, profile = credential_paths(root)
    for source, path in (("local", primary), ("profile", profile)):
        if path is None:
            continue
        try:
            env = json.loads(path.read_text(encoding="utf-8"))
            if env["version"] != 1 or env["protection"] != PROTECTION:
                continue
            payload = json.loads(_crypt(base64.b64decode(env["blob"], validate=True), encrypt=False))
            user, password = payload["apple_id"], payload["password"]
            if payload["version"] != 1 or not all(isinstance(s, str) and s for s in (user, password)):
                continue
        except (OSError, ValueError, TypeError, KeyError):
            continue
        if mirror and source == "profile" and primary.parent.is_dir():
            try:
                _write(primary, env)
            except OSError:
                pass
        return user, password, source
    return None


def load_credentials(root) -> tuple[str, str] | None:
    result = _read(root, mirror=True)
    return result[:2] if result else None


def credential_status(root) -> dict:
    result = _read(root)
    if result:
        return dict(saved=True, apple_id_hint=mask_apple_id(result[0]), source=result[2], protection=PROTECTION)
    return dict(saved=False, apple_id_hint="", source="none", protection="")


def clear_credentials(root) -> bool:
    removed = False
    for path in credential_paths(root):
        if path is not None:
            try:
                path.unlink()
                removed = True
            except FileNotFoundError:
                pass
    return removed
