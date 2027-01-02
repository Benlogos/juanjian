# -*- coding: utf-8 -*-
"""命令面板的最近文件与文书正文搜索（Qt-free，可在后台线程跑）。

与旧 Tk ``_wb_recent_files / _wb_search_candidates / _wb_load_search_text /
_wb_search_text`` 同口径：最多 8 个候选、单文件 ≤3MB、缓存按
(path, mtime_ns, size) 失效、查询至少 2 字、最多 6 条命中。
"""
from __future__ import annotations

import os
from typing import Any, Dict, Iterable, List, Optional

MAX_FILE_BYTES = 3_000_000
MAX_CACHE_ENTRIES = 32


def recent_files(files: Iterable[Dict[str, Any]],
                 d_files: Iterable[Dict[str, Any]],
                 limit: int = 8) -> List[Dict[str, str]]:
    """最近文件：解析产出 md 优先，其次脱敏队列里的 md（去重保序）。"""
    out: List[Dict[str, str]] = []
    seen = set()

    def push(label: str, path: str) -> None:
        if not path or path in seen:
            return
        seen.add(path)
        out.append({"label": label, "path": path})

    for f in reversed(list(files or [])):
        p = str(f.get("out") or f.get("path") or "")
        if p:
            push("解析 · %s" % os.path.basename(p), p)
    for f in reversed(list(d_files or [])):
        p = str(f.get("path") or "")
        if p:
            push("脱敏 · %s" % os.path.basename(p), p)
    return out[:limit]


def search_candidates(files: Iterable[Dict[str, Any]],
                      d_files: Iterable[Dict[str, Any]],
                      limit: int = 8) -> List[str]:
    """正文搜索候选：解析产出 md / 脱敏队列 md/txt（去重、存在）。"""
    paths: List[str] = []
    seen = set()
    for f in list(files or []) + list(d_files or []):
        p = str(f.get("out") or f.get("path") or "")
        if not p or p in seen:
            continue
        if not p.lower().endswith((".md", ".txt")) or not os.path.isfile(p):
            continue
        seen.add(p)
        paths.append(p)
        if len(paths) >= limit:
            break
    return paths


def snippet(text: str, needle: str, radius: int = 24) -> str:
    """命中处前后各 radius 字的单行摘要；没命中返回空串。"""
    if not text or not needle:
        return ""
    pos = text.lower().find(needle.lower())
    if pos < 0:
        return ""
    lo = max(0, pos - radius)
    hi = min(len(text), pos + len(needle) + radius)
    frag = text[lo:hi].replace("\n", " ").replace("\r", " ").strip()
    return ("…" if lo > 0 else "") + frag + ("…" if hi < len(text) else "")


def load_search_text(path: str, cache: Dict[Any, str]) -> Optional[str]:
    """按 (路径, mtime_ns, 大小) 缓存正文；超过 3MB 返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    if st.st_size > MAX_FILE_BYTES:
        return None
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    if key in cache:
        return cache[key]
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    if len(cache) >= MAX_CACHE_ENTRIES:
        cache.clear()
    cache[key] = text
    return text


def search_text(query: str, paths: Iterable[str], cache: Dict[Any, str],
                limit: int = 6) -> List[Dict[str, Any]]:
    """在候选文书正文里找关键字，返回 [{label, path, name, count, snippet}]。"""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    ql = q.lower()
    hits: List[Dict[str, Any]] = []
    for path in paths or []:
        text = load_search_text(path, cache)
        if text is None:
            continue
        low = text.lower()
        if ql not in low:
            continue
        n = low.count(ql)
        snip = snippet(text, q)
        name = os.path.basename(path)
        hits.append({
            "label": "%s · 命中 %d 处 · %s" % (name, n, snip),
            "path": path, "name": name, "count": n, "snippet": snip,
        })
        if len(hits) >= limit:
            break
    return hits


def search_worker(query: str, paths: List[str], cache: Dict[Any, str],
                  gen: int, out_q: Any, limit: int = 6) -> None:
    """后台线程入口：结果以 (gen, query, hits) 放进队列（不碰界面）。

    线程内异常不再伪装成「没有命中」：回传一条带 ``error`` 键的伪命中，由命令面板
    显式显示为失败提示（P3-5），并写 gui_errors.log 留痕。
    """
    try:
        hits = search_text(query, paths, cache, limit=limit)
    except Exception as exc:  # 兜底：检索线程异常 → 失败可见（P3-5）
        import log_files
        log_files.append_log("gui", "[正文检索] 失败（查询长度 %d）：%r" % (len(query or ""), exc),
                             stamp=True)
        hits = [{"error": "%s: %s" % (type(exc).__name__, exc)}]
    out_q.put((gen, query, hits))
