# -*- coding: utf-8 -*-
"""敏感产物保护：Windows DPAPI 透明加密 + 兼容明文的读写入口。

收敛哪些文件走这里（调用方显式使用本模块）：
  · 案件级实体映射.json（CaseRegistry）
  · OCR校阅记录.json / OCR校阅报告.json（含导出目录里的副本）
  · 操作记录.jsonl（activity_log）
  · 复核试验记录（review_recorder 的 events.jsonl 与快照）

页面缓存是 PNG，不做逐文件加密，走 page_cache.py 的过期清理。

设计：
  · 密文文件 = 一行魔数 + base64(DPAPI blob)。读端按魔数自动识别明文/密文，
    老明文文件照常读；下一次保存自动写回密文（迁移零操作）。
  · DPAPI 当前用户范围（CryptProtectData 不带 LOCAL_MACHINE）+ 应用熵。
    加密文件只能在「加密它的 Windows 账户 + 这台机器」上解开，正好挡住
    误拷 U 盘、网盘同步、同机其他账户翻看。
  · 开关默认开；「菜单 → 隐私与缓存…」里可关。写端按当前开关决定密文/明文，
    读端永远两种都认。
  · 边界：同账户下运行的程序、以及已经打开的界面（原文在内存里）挡不了；
    它不是对抗恶意软件的机制。
"""
from __future__ import annotations

import paths
import fsutil

import base64
import ctypes
import json
import os
import threading

MAGIC = b"JUANJIAN-DPAPI-1\n"
MAGIC_TEXT = MAGIC.decode("ascii")
#: 应用熵：别的程序就算用同一账户调 DPAPI，没有这串也解不开
ENTROPY = b"JuanJian.SecureStore.v1"
SETTINGS_NAME = "保护设置.json"
SETTINGS_KEY = "protect_artifacts"
#: 手工清单 user_keep.txt 的可选加密开关（默认关：保持可手改/可迁移）
USER_KEEP_KEY = "encrypt_user_keep"

_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_LOCK = threading.RLock()
#: 测试用：True/False 强制开关；None 表示按设置文件（默认开）
FORCE_ENABLED = None


class SecureStoreError(RuntimeError):
    """加密/解密失败（换账户或换机器、或文件损坏）。"""


# ------------------------------------------------------------------ DPAPI

if os.name == "nt":
    from ctypes import wintypes as _wt

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", _wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), _wt.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, _wt.DWORD, ctypes.POINTER(_DataBlob)]
    _crypt32.CryptProtectData.restype = _wt.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, _wt.DWORD, ctypes.POINTER(_DataBlob)]
    _crypt32.CryptUnprotectData.restype = _wt.BOOL
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def dpapi_available() -> bool:
    return os.name == "nt"


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, max(1, len(data)))
    ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))
    return _DataBlob(len(data), ptr), buf


def _win_err() -> str:
    try:
        code = ctypes.get_last_error()
        return "%s（错误码 %s）" % (ctypes.FormatError(code).strip(), code)
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return "未知错误"


def protect_bytes(data: bytes) -> bytes:
    """DPAPI 当前用户加密（带应用熵）。"""
    if os.name != "nt":
        raise SecureStoreError("敏感产物加密只支持 Windows（DPAPI 不可用）")
    blob_in, _b1 = _make_blob(bytes(data))
    ent, _b2 = _make_blob(ENTROPY)
    out = _DataBlob()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(blob_in), "JuanJian", ctypes.byref(ent),
        None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
    if not ok:
        raise SecureStoreError("DPAPI 加密失败：" + _win_err())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


def unprotect_bytes(blob: bytes) -> bytes:
    """DPAPI 当前用户解密。换账户/换机器/被改动都会失败。"""
    if os.name != "nt":
        raise SecureStoreError("敏感产物加密只支持 Windows（DPAPI 不可用）")
    blob_in, _b1 = _make_blob(bytes(blob))
    ent, _b2 = _make_blob(ENTROPY)
    out = _DataBlob()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, ctypes.byref(ent),
        None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out))
    if not ok:
        raise SecureStoreError(
            "无法解密敏感文件：它可能由其他 Windows 账户或其他电脑加密，"
            "也可能已损坏（" + _win_err() + "）")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


# ------------------------------------------------------------------ 密文信封

def is_encrypted_bytes(data: bytes) -> bool:
    return bytes(data).startswith(MAGIC)


def wrap_text(text: str) -> str:
    """明文 → 带魔数的密文信封文本。"""
    blob = protect_bytes(text.encode("utf-8"))
    body = base64.encodebytes(blob).decode("ascii")   # 76 列折行
    return MAGIC_TEXT + body


def unwrap_text(text: str) -> str:
    """接受明文或密文信封；密文则解密。"""
    if not text.startswith(MAGIC_TEXT):
        return text
    payload = "".join(text[len(MAGIC_TEXT):].split())
    try:
        blob = base64.b64decode(payload, validate=True)
    except Exception as exc:  # 兜底：先记一笔再继续抛
        raise SecureStoreError("加密敏感文件格式损坏：%s" % exc) from exc
    return unprotect_bytes(blob).decode("utf-8")


# ------------------------------------------------------------------ 开关

def _home_dir() -> str:
    return paths.home_dir()


def settings_path() -> str:
    return os.path.join(_home_dir(), SETTINGS_NAME)


def _read_settings() -> dict:
    try:
        with open(settings_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return {}


def is_enabled() -> bool:
    """当前是否应把敏感产物写成密文（默认开；DPAPI 不可用时退回明文）。"""
    if FORCE_ENABLED is not None:
        return bool(FORCE_ENABLED) and dpapi_available()
    data = _read_settings()
    flag = bool(data.get(SETTINGS_KEY, True))
    return flag and dpapi_available()


def set_enabled(flag: bool) -> bool:
    """持久化开关；返回是否写成功。"""
    try:
        path = settings_path()
        with _LOCK, fsutil.FileLock(path, timeout=5.0):
            data = _read_settings()
            data[SETTINGS_KEY] = bool(flag)
            fsutil.atomic_write_text(
                path, json.dumps(data, ensure_ascii=False, indent=2))
        return True
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return False


def is_user_keep_encrypted() -> bool:
    """手工清单 user_keep.txt 是否加密保存（独立选项，默认关；DPAPI 不可用时恒关）。"""
    if not dpapi_available():
        return False
    return bool(_read_settings().get(USER_KEEP_KEY, False))


def set_user_keep_encrypted(flag: bool) -> bool:
    """持久化手工清单加密选项；返回是否写成功。"""
    try:
        path = settings_path()
        with _LOCK, fsutil.FileLock(path, timeout=5.0):
            data = _read_settings()
            data[USER_KEEP_KEY] = bool(flag)
            fsutil.atomic_write_text(
                path, json.dumps(data, ensure_ascii=False, indent=2))
        return True
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return False


# ------------------------------------------------------------------ 文件读写

def decrypt_file_text(path: str) -> str:
    """直接解出文件明文（不落盘）。测试/导出明文副本用。"""
    with open(path, "rb") as fh:
        data = fh.read()
    if is_encrypted_bytes(data):
        return unwrap_text(data.decode("utf-8", errors="replace"))
    return data.decode("utf-8")


def read_text(path: str, default=None):
    """读文本：密文自动解密，明文原样返回；文件不存在返回 default。"""
    if not path or not os.path.isfile(path):
        return default
    with open(path, "rb") as fh:
        data = fh.read()
    if is_encrypted_bytes(data):
        env = data.decode("utf-8", errors="replace")
        return unwrap_text(env)
    return data.decode("utf-8")


def _atomic_payload(path: str, payload: str) -> None:
    fsutil.atomic_write_text(path, payload, encoding="utf-8", newline="")


def write_text(path: str, text: str, encrypt=None) -> bool:
    """原子写文本。encrypt=None 时按当前开关（开启→密文）。返回是否写成密文。

    跨进程文件锁 + 唯一临时名：多开窗口/多进程同时写同一敏感文件不会互踩 .tmp。
    """
    if encrypt is None:
        encrypt = is_enabled()
    payload = wrap_text(text) if encrypt else text
    with _LOCK, fsutil.FileLock(path, timeout=10.0):
        _atomic_payload(path, payload)
    return bool(encrypt)


def update_text(path: str, transform, encrypt=None, default="") -> bool:
    """持跨进程锁做「读→改→原子写」。transform(old_text) 返回新文本。

    读改写必须在同一把锁里完成，否则两个进程各读旧值再写回会丢更新。
    """
    if encrypt is None:
        encrypt = is_enabled()
    with _LOCK, fsutil.FileLock(path, timeout=10.0):
        old = read_text(path, default)
        old = "" if old is None else old
        new = transform(old)
        payload = wrap_text(new) if encrypt else new
        _atomic_payload(path, payload)
    return bool(encrypt)


def read_json(path: str, default=None):
    """读 JSON：密文自动解密；缺失返回 default。"""
    text = read_text(path, None)
    if text is None:
        return default
    try:
        return json.loads(text)
    except ValueError as exc:
        raise SecureStoreError(
            "敏感文件不是有效的 JSON（%s）：%s" % (os.path.basename(path), exc)) from exc


def write_json(path: str, data, indent: int = 2, sort_keys: bool = False,
               default=str, encrypt=None) -> bool:
    text = json.dumps(data, ensure_ascii=False, indent=indent,
                      sort_keys=sort_keys, default=default)
    return write_text(path, text, encrypt=encrypt)


def append_text(path: str, text: str, encrypt=None) -> bool:
    """往（可能加密的）文本文件末尾追加；读改写全程持跨进程锁再整体原子写回。"""
    def _merge(old: str) -> str:
        if old and not old.endswith("\n"):
            old += "\n"
        return old + text

    return update_text(path, _merge, encrypt=encrypt)


def append_jsonl(path: str, obj, encrypt=None) -> bool:
    line = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    if not line.endswith("\n"):
        line += "\n"
    return append_text(path, line, encrypt=encrypt)
