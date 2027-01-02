# -*- coding: utf-8 -*-
"""本机操作记录：解析 / 脱敏 / OCR 校阅 / 主体复核 的留痕。

写在 <MINERU_ROOT>/home/操作记录.jsonl（JSONL，一行一条）。内容可能包含原文修改
与改名选择，属敏感文件：默认经 secure_store 用 DPAPI 加密落盘（仅当前 Windows
账户可读），只保存在本机、不随仓库或安装包外发。旧明文文件仍可读，下次写入
自动转为密文。

P2 增强：
- 每条记录自动带 `case`（案件名，取源文件/产物路径推断，也可显式传入）；
- `load_records` 支持按案件、日期范围（YYYY-MM-DD，含首尾）过滤；
- `delete_record` / `clear_records` 支持撤销单条或清空；
- `export_records` 导出 JSON / 可读文本（明文导出，界面会先提醒）；
- 条数/体积保留策略可通过 `home/操作记录设置.json` 配置，默认仍为
  1.5 MB 上限 + 保留最近 500 条。
"""
from __future__ import annotations

import log_files
import paths

import datetime as dt
import json
import os
import threading
import uuid

import secure_store
import fsutil

KINDS = ("解析", "脱敏", "OCR校阅", "主体复核", "卷宗速查")

ENABLED = True          # 测试可关闭，避免把合成数据写进真实日志
LAST_ERROR = ""         # 最近一次写入失败原因（空 = 正常）；UI/测试可检查
_MAX_BYTES = 1_500_000
_KEEP_LINES = 500
_LOCK = threading.Lock()

_SETTINGS_NAME = "操作记录设置.json"
_MIN_BYTES, _MAX_BYTES_LIMIT = 50_000, 50_000_000
_MIN_LINES, _MAX_LINES_LIMIT = 20, 20_000
_CASE_SKIP_DIRS = {"校阅", "复核", "速查", "output", "导出", "out"}


def home_dir() -> str:
    """与 mineru_core 的 MINERU_HOME 保持一致（统一走 paths.home_dir）。"""
    return paths.home_dir()


def log_path() -> str:
    return os.path.join(home_dir(), "操作记录.jsonl")


def settings_path() -> str:
    return os.path.join(home_dir(), _SETTINGS_NAME)


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _clamp(v, lo, hi, default):
    try:
        v = int(v)
    except (ValueError, TypeError):  # 兜底：失败时走默认分支（返回/继续）
        return default
    return max(lo, min(hi, v))


def get_policy() -> dict:
    """读取保留策略（体积上限 / 保留条数）；配置文件损坏或缺失回退默认值。"""
    policy = {"max_bytes": _MAX_BYTES, "keep_lines": _KEEP_LINES}
    try:
        path = settings_path()
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                if data.get("max_bytes") is not None:
                    policy["max_bytes"] = _clamp(
                        data.get("max_bytes"), _MIN_BYTES, _MAX_BYTES_LIMIT, _MAX_BYTES)
                if data.get("keep_lines") is not None:
                    policy["keep_lines"] = _clamp(
                        data.get("keep_lines"), _MIN_LINES, _MAX_LINES_LIMIT, _KEEP_LINES)
    except (OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    return policy


def set_policy(max_bytes=None, keep_lines=None) -> dict:
    """设置并持久化保留策略（忽略 None 字段；越界夹紧到安全范围）。"""
    cur = get_policy()
    if max_bytes is not None:
        cur["max_bytes"] = _clamp(max_bytes, _MIN_BYTES, _MAX_BYTES_LIMIT, cur["max_bytes"])
    if keep_lines is not None:
        cur["keep_lines"] = _clamp(keep_lines, _MIN_LINES, _MAX_LINES_LIMIT, cur["keep_lines"])
    try:
        os.makedirs(home_dir(), exist_ok=True)
        fsutil.atomic_write_text(
            settings_path(), json.dumps(cur, ensure_ascii=False, indent=2))
    except OSError:  # 兜底：非关键失败忽略
        pass
    return cur


def last_error() -> str:
    """最近一次操作记录写入失败的原因（空 = 正常）。"""
    return LAST_ERROR


def _note_error(message: str) -> None:
    global LAST_ERROR
    LAST_ERROR = str(message or "")
    try:
        log_files.append_log("oplog", "%s  %s" % (_now(), LAST_ERROR))
    except OSError:  # 兜底：非关键失败忽略
        pass


def note_error(message: str) -> None:
    """公共入口（P3-5 失败可见）：UI 侧包着 ``oplog.record`` 的兜底捕获到这里上报。

    更新 ``last_error()`` 并写 ``oplog_errors.log``（轮转）；不抛异常。
    """
    _note_error(message)


def _trim_text(text: str, keep_lines: int = _KEEP_LINES) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    lines = lines[-keep_lines:]
    return "\n".join(lines) + ("\n" if lines else "")


def _case_from_path(path: str) -> str:
    try:
        p = os.path.abspath(str(path))
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return ""
    p = p.rstrip("\\/")
    if not p:
        return ""
    d = os.path.dirname(p) if os.path.splitext(p)[1] else p
    parts = [x for x in d.replace("\\", "/").split("/") if x]
    while parts and parts[-1] in _CASE_SKIP_DIRS:
        parts.pop()
    if not parts:
        return ""
    if len(parts) >= 2 and parts[-2] in _CASE_SKIP_DIRS:
        # 校阅\<文书名>\记录.json / 复核\映射.json：再上一层才是案件目录
        return parts[-3] if len(parts) >= 3 else parts[-2]
    return parts[-1]


def infer_case(details=None) -> str:
    """从详情里的路径字段推断案件名（优先源文件，其次记录/映射/产物）。"""
    if not isinstance(details, dict):
        return ""
    for key in ("源文件", "记录文件", "映射文件", "产物", "产出原稿", "映射表", "导出目录"):
        val = details.get(key)
        if isinstance(val, list):
            val = val[0] if val else ""
        if isinstance(val, str) and val.strip():
            case = _case_from_path(val)
            if case:
                return case
    return ""


def record(kind: str, title: str, summary: str = "", details=None, ts: str = "",
           case: str = "") -> dict:
    """记一条操作（永不抛异常：操作记录坏了不能拖垮主流程）。

    写入走 secure_store.update_text（跨进程文件锁 + 读改写一锁完成 + 唯一临时名
    原子替换），多开窗口同时写不会丢记录；写失败记入 LAST_ERROR / oplog_errors.log。
    """
    global LAST_ERROR
    details = details if isinstance(details, dict) else {}
    entry = {
        "id": uuid.uuid4().hex[:12],
        "time": ts or _now(),
        "kind": str(kind or ""),
        "title": str(title or ""),
        "summary": str(summary or ""),
        "details": details,
        "case": str(case or infer_case(details) or ""),
    }
    if not ENABLED:
        return entry
    try:
        path = log_path()
        line = json.dumps(entry, ensure_ascii=False, default=str)
        policy = get_policy()

        def _merge(old: str) -> str:
            if old and not old.endswith("\n"):
                old += "\n"
            text = old + line + "\n"
            if len(text.encode("utf-8")) > policy["max_bytes"]:
                text = _trim_text(text, policy["keep_lines"])
            return text

        try:
            secure_store.update_text(path, _merge)
        except secure_store.SecureStoreError as exc:
            # 旧文件解不开（换了账户/损坏）：不覆盖它，别把仅存的记录毁掉
            _note_error("旧操作记录无法解密：" + str(exc))
            return entry
        LAST_ERROR = ""
    except Exception as exc:  # 兜底：保存/写入失败不阻断主流程
        _note_error("%s: %s" % (type(exc).__name__, exc))
    return entry


def _read_all():
    """读全部记录（文件顺序，旧→新），坏行跳过；失败返回空列表。"""
    out = []
    try:
        path = log_path()
        if not os.path.isfile(path):
            return []
        text = secure_store.read_text(path, "") or ""
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:  # 兜底：失败时走默认分支（返回/继续）
                continue
            if isinstance(item, dict):
                out.append(item)
    except (OSError, ValueError) as exc:  # 兜底：失败时走默认分支（返回/继续）
        _note_error("读取操作记录失败：%s: %s" % (type(exc).__name__, exc))
        return []
    return out


def load_records(kind: str = "全部", limit: int = 400, case: str = "",
                 date_from: str = "", date_to: str = ""):
    """读取操作记录：按时间从新到旧；支持类型 / 案件 / 日期（含首尾）过滤。

    `limit <= 0` 表示不截断。
    """
    out = []
    for item in _read_all():
        if kind and kind != "全部" and item.get("kind") != kind:
            continue
        rec_case = item.get("case") or infer_case(item.get("details"))
        if case and rec_case != case:
            continue
        day = str(item.get("time", ""))[:10]
        if date_from and day and day < date_from:
            continue
        if date_to and day and day > date_to:
            continue
        out.append(item)
    out.reverse()
    if limit and limit > 0:
        out = out[:limit]
    return out


def list_cases() -> list:
    """出现过的案件名（去重、按名称排序；空串不算）。"""
    cases = set()
    for item in _read_all():
        c = item.get("case") or infer_case(item.get("details"))
        if c:
            cases.add(c)
    return sorted(cases)


def _write_all(records) -> bool:
    lines = []
    for item in records:
        try:
            lines.append(json.dumps(item, ensure_ascii=False, default=str))
        except (TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
            continue
    text = "\n".join(lines) + ("\n" if lines else "")
    try:
        os.makedirs(home_dir(), exist_ok=True)
        with _LOCK:
            secure_store.write_text(log_path(), text)
        return True
    except OSError:  # 兜底：保存/写入失败不阻断主流程
        return False


def delete_record(record_id: str) -> bool:
    """撤销（删除）指定 id 的一条记录；返回是否删掉了。"""
    if not record_id:
        return False
    records = _read_all()
    kept = [r for r in records if r.get("id") != record_id]
    if len(kept) == len(records):
        return False
    return _write_all(kept)


def clear_records() -> bool:
    """清空全部操作记录（界面必须二次确认）。"""
    return _write_all([])


def export_records(path: str, records=None, kind: str = "全部", case: str = "",
                   date_from: str = "", date_to: str = "") -> int:
    """导出记录到指定路径（.json 存结构化数据，其余写成可读文本）；返回条数。

    导出文件是**明文**（不加密）：界面在调用前必须提醒用户妥善保管。
    """
    if records is None:
        records = load_records(kind=kind, limit=0, case=case,
                               date_from=date_from, date_to=date_to)
    records = list(records)
    lower = str(path).lower()
    if lower.endswith(".json"):
        payload = {
            "exported_at": _now(),
            "count": len(records),
            "records": records,
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    else:
        lines = [
            "卷见 · 操作记录导出",
            "导出时间：%s" % _now(),
            "记录条数：%d" % len(records),
            "⚠ 本文件为明文，可能含原文修改与当事人信息，请妥善保管，勿外发。",
            "",
        ]
        for rec in records:
            lines.append("=" * 60)
            lines.append("%s  ·  %s  ·  %s" % (
                rec.get("time", ""), rec.get("kind", ""), rec.get("title", "")))
            if rec.get("case"):
                lines.append("案件：%s" % rec["case"])
            if rec.get("summary"):
                lines.append(rec["summary"])
            details = rec.get("details") or {}
            for key, value in details.items():
                if value in ("", None, [], {}):
                    continue
                if isinstance(value, list) and all(isinstance(x, str) for x in value):
                    lines.append("%s（%d 条）：" % (key, len(value)))
                    for it in value:
                        lines.append("  · %s" % it)
                elif isinstance(value, (dict, list)):
                    lines.append("%s：%s" % (
                        key, json.dumps(value, ensure_ascii=False, default=str)))
                else:
                    lines.append("%s：%s" % (key, value))
            lines.append("")
        text = "\n".join(lines)
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return len(records)
