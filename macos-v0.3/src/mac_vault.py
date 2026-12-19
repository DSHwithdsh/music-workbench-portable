"""Use a random local Keychain key to authenticate a profile and all of its queue records."""
import base64
import ctypes as ct
from functools import lru_cache
import hashlib
import json
import os
import re
import threading

from music_core import ROOT

_lock = threading.RLock()


class KeychainUnavailable(ValueError):
    def __init__(self, status):
        super().__init__("无法访问扩展密钥，请检查当前用户的登录钥匙串。")
        self.status = status


@lru_cache(maxsize=8)
def _key(account, create):
    # Never put the key or server password in argv, environment, settings or logs.
    service = b"io.github.dshwithdsh.musicworkbench.extensions"
    lib = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    ptr, length, string = ct.c_void_p, ct.c_uint32, ct.c_char_p
    find = lib.SecKeychainFindGenericPassword
    find.argtypes = [ptr, length, string, length, string, ct.POINTER(length), ct.POINTER(ptr), ptr]
    find.restype = ct.c_int32
    add = lib.SecKeychainAddGenericPassword
    add.argtypes = [ptr, length, string, length, string, length, ptr, ptr]
    add.restype = ct.c_int32
    free = lib.SecKeychainItemFreeContent
    free.argtypes = [ptr, ptr]
    args = (None, len(service), service, len(account), account)
    data, size = ptr(), length()
    status = find(*args, ct.byref(size), ct.byref(data), None)
    if status == -25300 and create:  # errSecItemNotFound
        secret = os.urandom(32)
        status = add(*args, len(secret), secret, None)
        if not status:
            return secret
        if status == -25299:  # Another worker created the same key first.
            return _key(account, False)
    elif not status:
        try:
            if size.value == 32:
                return ct.string_at(data, size.value)
        finally:
            free(None, data)
    raise KeychainUnavailable(status)


class ScopedVault:
    def __init__(self, component, root=ROOT):
        self.prefix = b"MusicWorkbench:1:" + component.encode("ascii") + b":"
        self.account = self.prefix + hashlib.sha256(os.fsencode(root)).hexdigest().encode("ascii")

        self._session_cipher = None

    def unlock_existing(self, *, interactive=False):
        """Read once per process, before opening profiles or an automatic route.

        A new ad-hoc signature can require the user's Keychain approval. Silent
        startup must return a useful state instead of getting stuck in a prompt.
        This never creates or updates a Keychain item or changes its access list.
        """
        with _lock:
            if self._session_cipher is not None:
                return
            if interactive:
                self._session_cipher = self._cipher(False)
                return
            lib = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
            get = lib.SecKeychainGetUserInteractionAllowed
            get.argtypes, get.restype = [ct.POINTER(ct.c_ubyte)], ct.c_int32
            allow = lib.SecKeychainSetUserInteractionAllowed
            allow.argtypes, allow.restype = [ct.c_ubyte], ct.c_int32
            previous = ct.c_ubyte()
            status = get(ct.byref(previous)) or allow(False)
            if status:
                raise KeychainUnavailable(status)
            try:
                self._session_cipher = self._cipher(False)
            finally:
                status = allow(previous.value)
                if status:
                    raise KeychainUnavailable(status)

    def _aad(self, key, purpose):
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("无效连接编号")
        return self.prefix + key.encode("ascii") + b":" + purpose.encode("ascii")

    def _cipher(self, create):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        with _lock:
            if self._session_cipher is not None:
                return self._session_cipher
            return AESGCM(_key(self.account, create))

    def seal(self, key, purpose, value):
        aad = self._aad(key, purpose)
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        nonce = os.urandom(12)
        data = self._cipher(True).encrypt(nonce, raw, aad)
        return base64.b64encode(nonce + data).decode("ascii")

    def open(self, key, purpose, value):
        from cryptography.exceptions import InvalidTag
        aad = self._aad(key, purpose)
        raw = base64.b64decode(value, validate=True)
        if len(raw) < 28:
            raise ValueError("扩展记录不完整")
        try:
            return json.loads(self._cipher(False).decrypt(raw[:12], raw[12:], aad))
        except InvalidTag:
            raise ValueError("扩展记录的校验未通过") from None
