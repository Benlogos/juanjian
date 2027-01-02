# -*- coding: utf-8 -*-
"""手工清单（逐条点名）读写 —— 与旧 Tk ``user_keep.txt`` 完全兼容（Qt-free）。

文件格式（UTF-8 纯文本，一行一条，可手改）::

    赵某某                       # 老格式：等于 keep
    赵某某 | keep
    张三 | as | 某甲             # 替换成自定义文字（原样写入，不包【】）
    某公司 | hide                # 隐去，变成遮蔽符
    某某茶业 | mask              # 自动编号（词条甲 / 词条乙…）

路径沿用旧 Tk：程序根目录下 ``user_keep.txt``（``paths.root_dir()``）；
测试/调用方可显式传 ``path``。

存储方式：**默认明文**（保持可手改、可复制到别的电脑/账户）；读取两种都认
（明文 / DPAPI 密文），并在「隐私与缓存…」提供可选加密开关（默认关）。
开启后写入走 ``secure_store`` DPAPI 密文，关闭后下次保存写回明文。
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional

import fsutil
import log_files
import paths
import secure_store

FILENAME = "user_keep.txt"
ACTIONS = ("mask", "keep", "as", "hide")
ACTION_LABELS = {
    "": "自动处理",
    "keep": "保留不动",
    "hide": "隐去（██）",
    "mask": "自动编号脱敏",
    "as": "换成我写的字",
}
LABEL_TO_ACTION = {v: k for k, v in ACTION_LABELS.items()}
KIND_LABELS = {
    "person": "人员", "org": "单位", "judicial": "裁判机构", "gov": "机关",
    "addr": "地址", "custom": "自定义", "number": "号码",
}


def default_path(root_dir: Optional[str] = None) -> str:
    """手工清单默认路径：程序根目录（与旧 Tk ``_keep_path`` 一致）。"""
    return os.path.join(root_dir or paths.root_dir(), FILENAME)


def parse_line(line: str) -> Optional[Dict[str, str]]:
    """一行文本 → ``{term, action, repl}``；空行/注释/空词返回 None。"""
    line = (line or "").strip()
    if not line or line.startswith("#"):
        return None
    parts = [p.strip() for p in line.split("|")]
    term = parts[0]
    if not term:
        return None
    if len(parts) > 1 and parts[1]:
        action = parts[1].lower()
    else:
        action = "keep"
    if action not in ACTIONS:
        # 不是动作词 → 整行当老格式词条，宁可当"保留"也别误当关键词全文替换
        return {"term": term, "action": "keep", "repl": ""}
    repl = "|".join(parts[2:]).strip() if len(parts) > 2 else ""
    if action == "as" and not repl:
        action = "mask"
    return {"term": term, "action": action, "repl": repl}


def normalize_items(items: Iterable[Any]) -> List[Dict[str, str]]:
    """清洗手工清单条目：去空、去重（后者覆盖前者）、规范动作。"""
    out: List[Dict[str, str]] = []
    idx: Dict[str, int] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        term = str(item.get("term") or "").strip()
        if not term:
            continue
        action = str(item.get("action") or "keep").strip().lower()
        if action not in ACTIONS:
            action = "keep"
        repl = str(item.get("repl") or "").strip()
        if action == "as" and not repl:
            action = "mask"
        if action != "as":
            repl = ""
        entry = {"term": term, "action": action, "repl": repl}
        if term in idx:
            out[idx[term]] = entry
        else:
            idx[term] = len(out)
            out.append(entry)
    return out


def load_rules(path: Optional[str] = None) -> List[Dict[str, str]]:
    """读取手工清单；文件不存在/读失败返回空列表（明文/密文/老格式自动兼容）。"""
    target = path or default_path()
    try:
        text = secure_store.read_text(target, None)
        if text is None:
            return []
        out: List[Dict[str, str]] = []
        for line in text.splitlines():
            m = parse_line(line)
            if m:
                out.append(m)
        return normalize_items(out)
    except Exception as exc:  # 兜底：读不出按空清单继续，但必须留痕（P3-5：清单静默失效会让点名保留/脱敏漏项）
        log_files.append_log("gui", "[手工清单] 读取失败，按空清单继续：%r" % (exc,), stamp=True)
        return []


def dump_rules(items: Iterable[Any]) -> str:
    """手工清单条目 → 文件文本（含注释头）。"""
    lines = [
        "# 手工清单：一行一条，格式「对象 | 处理方式 | 替换词」",
        "# 处理方式：mask 自动编号 / keep 保留 / hide 隐去 / as 换成后面写的词",
        "# 只写对象、不写处理方式，等于 keep（保留）",
        "# 以 # 开头的行是注释，不会被读取",
    ]
    for item in normalize_items(items):
        if item["action"] == "as":
            lines.append("%s | as | %s" % (item["term"], item["repl"]))
        else:
            lines.append("%s | %s" % (item["term"], item["action"]))
    return "\n".join(lines) + "\n"


def save_rules(items: Iterable[Any], path: Optional[str] = None) -> bool:
    """保存手工清单（原子写）；默认明文，开启可选加密时写 DPAPI 密文。

    注意：是否加密只看独立选项 ``is_user_keep_encrypted()``，不跟随通用
    「敏感产物保护」总开关（否则默认明文的手工清单会被总开关连带加密）。
    """
    target = path or default_path()
    try:
        text = dump_rules(items)
        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        if secure_store.is_user_keep_encrypted():
            return bool(secure_store.write_text(target, text, encrypt=True))
        fsutil.atomic_write_text(target, text, encoding="utf-8", newline="")
        return True
    except OSError:  # 兜底：保存/写入失败不阻断主流程
        return False


def convert_storage(encrypt: bool, path: Optional[str] = None) -> bool:
    """把已有手工清单文件原地转为密文（encrypt=True）或明文（False）。

    文件不存在视为成功；解密失败/写入失败返回 False（开关由调用方回退）。
    """
    target = path or default_path()
    if not os.path.isfile(target):
        return True
    try:
        text = secure_store.read_text(target, None)
        if text is None:
            return True
        secure_store.write_text(target, text, encrypt=bool(encrypt))
        return True
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def action_label(action: str) -> str:
    return ACTION_LABELS.get(str(action or ""), str(action))


def upsert_rule(items: Iterable[Any], term: str,
                action: str, repl: str = "") -> List[Dict[str, str]]:
    """设置/替换一条手工决定；``action`` 为空或 ``auto`` 表示从清单移除。"""
    term = (term or "").strip()
    cur = normalize_items(items)
    if not term:
        return cur
    action = str(action or "").strip().lower()
    cur = [m for m in cur if m["term"] != term]
    if action in ("", "auto"):
        return cur
    if action not in ACTIONS:
        action = "keep"
    repl = (repl or "").strip()
    if action == "as" and not repl:
        action = "mask"
    if action != "as":
        repl = ""
    cur.append({"term": term, "action": action, "repl": repl})
    return normalize_items(cur)


def rule_for(items: Iterable[Any], term: str) -> Optional[Dict[str, str]]:
    term = (term or "").strip()
    if not term:
        return None
    for m in normalize_items(items):
        if m["term"] == term:
            return m
    return None


def extract_entity_rows(text: str, *, desens_module: Any = None,
                        extra_terms: Optional[List[str]] = None,
                        mask_judicial: bool = False,
                        mask_gov: bool = False) -> List[Dict[str, Any]]:
    """从 Markdown 正文抽实体并去重计数，供「逐条点名」清单展示。

    返回 ``[{"raw", "count", "kind"}]``，地址排最后；失败返回空列表。
    """
    if desens_module is None:
        try:
            import desensitize_core as desens_module  # type: ignore[no-redef]
        except ImportError:  # 兜底：失败时走默认分支（返回/继续）
            return []
    try:
        ents = desens_module.extract_entities(
            text or "", extra_terms=list(extra_terms or []),
            mask_judicial=bool(mask_judicial), mask_gov=bool(mask_gov))
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return []
    order = {"person": 0, "org": 1, "judicial": 1, "gov": 1, "custom": 2, "addr": 3}
    seen: Dict[str, int] = {}
    kind_of: Dict[str, str] = {}
    for e in ents:
        raw = str(getattr(e, "raw", "") or "")
        if not raw:
            continue
        seen[raw] = seen.get(raw, 0) + 1
        kind_of.setdefault(raw, str(getattr(e, "kind", "org") or "org"))
    rows: List[Dict[str, Any]] = [
        {"raw": raw, "count": cnt, "kind": kind_of.get(raw, "org")}
        for raw, cnt in seen.items()]
    rows.sort(key=lambda r: (order.get(r["kind"], 9), -r["count"], r["raw"]))
    return rows
