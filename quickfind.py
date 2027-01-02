# -*- coding: utf-8 -*-
r"""卷宗速查（QuickFind）引擎：无文字层扫描 PDF 卷宗的快速检索与定位底座。

设计稿：research/2026-12-28-quickfind-design.md（v0.2）。
本模块只做引擎（无 Tk、零第三方依赖，仅标准库 + sqlite3/FTS5），供
`quickfind_qt.py`（Qt 工具窗）与 CLI 调用；不改动任何原卷文件。

范围（M1 + M2，见设计稿 §6）：
- 结构感知切分（para / qa / table_row），带页码、章节、文书名；
- 一个卷宗文件夹一个库：`<根目录>/速查/索引.sqlite`，多卷共库（跨卷搜索）；
- 检索：中文「单字 + 二元组」FTS5、原样包含优先、OR 回退、高频词确定性排序；
- 多文档过滤 / 类型过滤 / 页码范围 / 按相关或按页码排序；
- 上下文扩展（同文书同节相邻块）；过期/缺失检查；只读目录回退本机缓存；
- **M2 冷启动取稿链**：校正稿 > 已有解析稿 `output\*.md` > 现场 MinerU 解析（`core.parse_file`）；
- **M2 定位**：命中词/块 → `ocr_layout` 块级 bbox（表格行对整表、跨页问答按页、对不上不画框）；
- **M2 页面渲染缓存**：`速查\页面缓存\<doc_id>\page_0012@2.0.png`（pypdfium2，按缩放档位分文件）。

约定：
- 页码一律是 PDF 物理页序（1 起），等于 Markdown 稿里 `<!-- page N of M -->` 的 N；
- 索引内容等同原文敏感级，只落本案目录（或本机缓存），不进仓库/日志/离线包。
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


SCHEMA_VERSION = "qf-1"
CHUNKER_VERSION = "qf-chunker-v1"
TOKENIZER = "uni-bi-v2"

INDEX_DIR_NAME = "速查"
INDEX_FILE_NAME = "索引.sqlite"
TEXT_DIR_NAME = "文本"
PAGE_CACHE_DIR_NAME = "页面缓存"
#: 扫描案卷目录时跳过的子目录（都是别的工具的产物或缓存）
EXCLUDED_DIRS = frozenset({"速查", "校阅", "复核", "output", "__pycache__", ".git"})

PAGE_RE = re.compile(r"<!--\s*page\s+(\d+)\s+of\s+(\d+)\s*-->", re.I)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
QA_RE = re.compile(r"^(问|答)\s*[:：]\s*(.*)$")
IMAGE_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")
PIPE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
HTML_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.S | re.I)
HTML_TR_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr\s*>", re.S | re.I)
HTML_CELL_RE = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", re.S | re.I)

_TOKEN_RE = re.compile(r"[0-9A-Za-z_]+|[\u3400-\u4dbf\u4e00-\u9fff\u3007\uf900-\ufaff]+")
_KIND_LABELS = {"para": "段落", "qa": "问答", "table_row": "表格行"}
KINDS = ("para", "qa", "table_row")


# =========================================================================
# 哈希 / 时间
# =========================================================================

def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


#: sha256_file 记忆化缓存：(规范化绝对路径, 字节数, mtime_ns) -> hexdigest
_SHA_CACHE: Dict[Tuple[str, int, int], str] = {}
_SHA_CACHE_MAX = 64


def sha256_file(path: str) -> str:
    """文件 SHA-256；按 (路径, 大小, mtime_ns) 记忆化。

    界面每完成一卷 / 每次刷新都要对库里所有卷跑一遍 doc_status（逐卷比 sha256），
    十几卷几百 MB 的卷宗每次重算会把 UI 线程卡住数秒；文件没动就直接复用缓存。
    """
    ap = os.path.abspath(path)
    try:
        st = os.stat(ap)
        key: Optional[Tuple[str, int, int]] = (
            os.path.normcase(ap), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        key = None
    if key is not None:
        hit = _SHA_CACHE.get(key)
        if hit is not None:
            return hit
    h = hashlib.sha256()
    with open(ap, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    digest = h.hexdigest()
    if key is not None:
        if len(_SHA_CACHE) >= _SHA_CACHE_MAX:
            _SHA_CACHE.clear()
        _SHA_CACHE[key] = digest
    return digest


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# =========================================================================
# 切块（结构感知：para / qa / table_row）
# =========================================================================

@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    seq: int
    kind: str
    page: int
    page_end: int
    section: str
    doc_title: str
    text: str
    context: str
    char_start: int
    char_end: int
    meta: Dict[str, Any] = field(default_factory=dict)


def plain_inline(raw: str) -> str:
    """去 HTML/Markdown 行内标记，合并空白；保留中文正文原样。"""
    s = raw
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"\\\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _looks_like_header(cells: List[str]) -> bool:
    nonempty = [c for c in cells if c]
    if not nonempty:
        return False
    if len(cells) >= 3 and len(nonempty) * 2 < len(cells):
        return False
    if max(len(c) for c in nonempty) < 2:
        return False
    for c in nonempty:
        if len(c) > 18:
            return False
        if re.fullmatch(r"[\d\s.,，。/\\:：\-—+()（）年月日%]+", c):
            return False
    return True


def _row_text(cells: List[str], header: Optional[List[str]]) -> str:
    pairs = []
    for i, val in enumerate(cells):
        if not val:
            continue
        if header and i < len(header) and header[i]:
            label = header[i]
        else:
            label = "列%d" % (i + 1)
        pairs.append("%s：%s" % (label, val))
    return "；".join(pairs)


def _split_pipe_row(raw: str) -> List[str]:
    s = raw.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    parts = re.split(r"(?<!\\)\|", s)
    return [plain_inline(p.replace("\\|", "|")) for p in parts]


def split_long_text(text: str, target: int = 480, hard: int = 800) -> List[Tuple[int, int, str]]:
    """超长段落按句子边界切块，返回 [(相对起点, 相对终点, 文本)]；不重叠。"""
    if len(text) <= hard:
        return [(0, len(text), text)]
    cuts: List[Tuple[int, int]] = []
    last = 0
    for m in re.finditer(r"[。！？!?；;]\s*", text):
        end = m.end()
        if end - last >= target:
            cuts.append((last, end))
            last = end
    if last < len(text):
        if cuts and len(text) - last < target // 3:
            cuts[-1] = (cuts[-1][0], len(text))
        else:
            cuts.append((last, len(text)))
    out: List[Tuple[int, int, str]] = []
    for a, b in cuts:
        piece = text[a:b].strip()
        if not piece:
            continue
        lead = text[a:b].find(piece)
        start = a + max(0, lead)
        while len(piece) > hard:
            head, piece = piece[:hard], piece[hard:]
            out.append((start, start + len(head), head))
            start += len(head)
        out.append((start, start + len(piece), piece))
    return out or [(0, len(text), text)]


class StructureChunker:
    """把带页标记的 Markdown 稿切成检索块（原文不改，只记偏移）。"""

    def __init__(self, doc_id: str, *, title: str = "",
                 target_chars: int = 480, min_chars: int = 260,
                 max_chars: int = 800, max_row_chars: int = 1600) -> None:
        self.doc_id = doc_id
        self.fallback_title = title or doc_id
        self.target_chars = target_chars
        self.min_chars = min_chars
        self.max_chars = max_chars
        self.max_row_chars = max_row_chars
        self.chunks: List[Chunk] = []
        self._stack: List[Tuple[int, str]] = []
        self._para_buf: List[Tuple[str, int, int]] = []
        self._para_len = 0
        self._para_ctx: Optional[Tuple[int, str, str]] = None
        self._pending_q: Optional[Dict[str, Any]] = None

    def chunks_for(self, text: str) -> List[Chunk]:
        markers = list(PAGE_RE.finditer(text))
        if not markers:
            self._parse_page(text, 1, 0, len(text))
        else:
            for i, marker in enumerate(markers):
                page = int(marker.group(1))
                start = marker.end()
                end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
                self._parse_page(text, page, start, end)
        self._flush_para()
        self._flush_qa()
        return self.chunks

    # ---------- 上下文 ----------
    def _title(self) -> str:
        return self._stack[0][1] if self._stack else self.fallback_title

    def _section(self) -> str:
        return " > ".join(t for _, t in self._stack) or self._title()

    def _context(self, page: int, page_end: int, section: str, title: str, extra: str = "") -> str:
        label = "第%d页" % page if page_end <= page else "第%d-%d页" % (page, page_end)
        subs = [p for p in section.split(" > ")[1:]] if section.startswith(title) else [section]
        ctx = "《%s》%s" % (title, label)
        if subs and subs != [title]:
            ctx += " · " + " > ".join(subs)
        if extra:
            ctx += " · " + extra
        return ctx

    # ---------- 输出 ----------
    def _emit(self, kind: str, text: str, *, page: int, page_end: Optional[int] = None,
              start: int = 0, end: int = 0, meta: Optional[Dict[str, Any]] = None,
              context_extra: str = "") -> None:
        text = text.strip()
        if not text:
            return
        page_end = page if page_end is None else page_end
        title = self._title()
        section = self._section()
        chunk = Chunk(
            chunk_id="%s#%05d" % (self.doc_id, len(self.chunks) + 1),
            doc_id=self.doc_id, seq=len(self.chunks) + 1, kind=kind,
            page=page, page_end=page_end, section=section, doc_title=title,
            text=text, context=self._context(page, page_end, section, title, context_extra),
            char_start=start, char_end=end, meta=dict(meta or {}),
        )
        self.chunks.append(chunk)

    # ---------- 段落缓冲 ----------
    def _flush_para(self) -> None:
        if not self._para_buf:
            return
        page, section, title = self._para_ctx or (0, "", self._title())
        text = "\n".join(x[0] for x in self._para_buf)
        start = self._para_buf[0][1]
        end = self._para_buf[-1][2]
        chunk = Chunk(
            chunk_id="%s#%05d" % (self.doc_id, len(self.chunks) + 1),
            doc_id=self.doc_id, seq=len(self.chunks) + 1, kind="para",
            page=page, page_end=page, section=section, doc_title=title,
            text=text, context=self._context(page, page, section, title),
            char_start=start, char_end=end,
            meta={"parts": len(self._para_buf)},
        )
        self.chunks.append(chunk)
        self._para_buf = []
        self._para_len = 0
        self._para_ctx = None

    def _add_para(self, text: str, start: int, end: int, page: int) -> None:
        self._flush_qa()
        if not text:
            return
        cur_ctx = (page, self._section(), self._title())
        if self._para_buf and self._para_ctx != cur_ctx:
            self._flush_para()
        if len(text) > self.max_chars:
            self._flush_para()
            for rel_a, rel_b, piece in split_long_text(text, target=self.target_chars, hard=self.max_chars):
                self._emit("para", piece, page=page, start=start + rel_a, end=start + rel_b,
                           meta={"parts": 1, "split_long": True})
            return
        if self._para_buf:
            total = self._para_len + 1 + len(text)
            if self._para_len >= self.min_chars or total > self.target_chars:
                self._flush_para()
        if not self._para_buf:
            self._para_ctx = cur_ctx
        self._para_buf.append((text, start, end))
        self._para_len = sum(len(x[0]) for x in self._para_buf) + len(self._para_buf) - 1

    # ---------- 问答 ----------
    def _flush_qa(self) -> None:
        if not self._pending_q:
            return
        q = self._pending_q
        self._pending_q = None
        self._emit("qa", "问：%s" % q["text"], page=q["page"], start=q["start"],
                   end=q["end"], meta={"turns": 1, "has_answer": False})

    def _add_qa(self, label: str, text: str, start: int, end: int, page: int) -> None:
        self._flush_para()
        if label == "答" and not text:
            return  # 空答视为尚未作答，保持待配对的「问」
        if label == "问":
            self._flush_qa()
            if text:
                self._pending_q = {"text": text, "start": start, "end": end, "page": page,
                                   "section": self._section(), "title": self._title()}
            return
        q = self._pending_q
        if q and q["section"] == self._section() and q["title"] == self._title():
            self._pending_q = None
            self._emit("qa", "问：%s\n答：%s" % (q["text"], text), page=q["page"], page_end=page,
                       start=q["start"], end=end,
                       meta={"turns": 2, "has_answer": True,
                             "answer_page": page, "answer_start": start})
        else:
            self._flush_qa()
            if text:
                self._emit("qa", "答：%s" % text, page=page, start=start, end=end,
                           meta={"turns": 1, "has_answer": True})

    # ---------- 表格 ----------
    def _emit_table(self, rows: List[Dict[str, Any]], *, page: int, table_id: str,
                    table_start: int, table_end: int, table_kind: str) -> None:
        rows = [r for r in rows if any(r["cells"])]
        if not rows:
            return
        header: Optional[List[str]] = None
        data = rows
        if len(rows) >= 2 and _looks_like_header(rows[0]["cells"]):
            header = rows[0]["cells"]
            data = rows[1:]
        n_rows = len(data)
        for idx, row in enumerate(data, 1):
            text = _row_text(row["cells"], header)
            if not text:
                continue
            pieces = [text] if len(text) <= self.max_row_chars else [
                text[i:i + self.max_row_chars] for i in range(0, len(text), self.max_row_chars)]
            for part_idx, piece in enumerate(pieces):
                start = row.get("start", table_start)
                end = row.get("end", table_end)
                self._emit("table_row", piece, page=page, start=start, end=end,
                           meta={"table_id": table_id, "row": idx, "rows": n_rows,
                                 "cols": len(header or row["cells"]), "table_kind": table_kind,
                                 "header_auto": bool(header), "part": part_idx + 1},
                           context_extra="表格第%d/%d行" % (idx, n_rows))
        _ = table_kind

    def _parse_html_table(self, block: str, page: int, table_start: int, table_end: int,
                          table_no: int) -> None:
        rows = []
        for rm in HTML_TR_RE.finditer(block):
            cells = [plain_inline(c) for c in HTML_CELL_RE.findall(rm.group(1))]
            if cells:
                # 行级源偏移：同一 HTML 表每行各有各的范围（不是整表共享）
                rows.append({"cells": cells, "start": table_start + rm.start(),
                             "end": table_start + rm.end()})
        self._emit_table(rows, page=page, table_id="p%04d-h%02d" % (page, table_no),
                         table_start=table_start, table_end=table_end, table_kind="html")

    def _parse_pipe_table(self, rows_raw: List[Tuple[str, int, int]], page: int, table_no: int) -> None:
        rows = []
        for raw, ls, le in rows_raw:
            if PIPE_SEP_RE.match(raw.strip()):
                continue
            cells = _split_pipe_row(raw)
            if any(cells):
                rows.append({"cells": cells, "start": ls, "end": le})
        self._emit_table(rows, page=page, table_id="p%04d-m%02d" % (page, table_no),
                         table_start=rows_raw[0][1] if rows_raw else 0,
                         table_end=rows_raw[-1][2] if rows_raw else 0, table_kind="md")

    # ---------- 页面扫描 ----------
    def _parse_page(self, text: str, page: int, start: int, end: int) -> None:
        body = text[start:end]
        lines: List[Tuple[str, int, int]] = []
        offset = start
        for raw in body.split("\n"):
            lines.append((raw, offset, offset + len(raw)))
            offset += len(raw) + 1
        i = 0
        n = len(lines)
        pipe_no = 0
        html_no = 0
        while i < n:
            raw, ls, le = lines[i]
            s = raw.strip()
            if not s:
                i += 1
                continue
            low = s.lower()
            # HTML 表格（可能跨行）
            if low.startswith("<table"):
                self._flush_para()
                self._flush_qa()
                buf = raw
                j = i
                while "</table>" not in buf.lower() and j + 1 < n:
                    j += 1
                    buf += "\n" + lines[j][0]
                html_no += 1
                m = HTML_TABLE_RE.search(buf)
                block = m.group(0) if m else buf
                block_start = ls + (m.start() if m else 0)
                self._parse_html_table(block, page, block_start, lines[j][2], html_no)
                i = j + 1
                continue
            # 纯 HTML 标签行 / 页内注释 / 图片行：跳过，不进正文
            if ((low.startswith("<") and low.endswith(">") and "<table" not in low)
                    or s.startswith("<!--") or IMAGE_RE.match(s)):
                i += 1
                continue
            # Markdown 管表：连续以 | 开头的行
            if s.startswith("|"):
                self._flush_para()
                self._flush_qa()
                group = []
                j = i
                while j < n and lines[j][0].strip().startswith("|"):
                    group.append(lines[j])
                    j += 1
                pipe_no += 1
                self._parse_pipe_table(group, page, pipe_no)
                i = j
                continue
            # 标题
            m = HEADING_RE.match(s)
            if m:
                self._flush_para()
                self._flush_qa()
                level = len(m.group(1))
                heading = plain_inline(m.group(2))
                if heading:
                    self._stack = [(lv, t) for lv, t in self._stack if lv < level]
                    self._stack.append((level, heading))
                i += 1
                continue
            # 问/答
            plain = plain_inline(s)
            if not plain:
                i += 1
                continue
            qm = QA_RE.match(plain)
            if qm:
                self._add_qa(qm.group(1), qm.group(2).strip(), ls, le, page)
                i += 1
                continue
            # 普通段落
            self._add_para(plain, ls, le, page)
            i += 1


def guess_title(text: str) -> str:
    """取稿里第一个标题当默认卷名；没有标题退回空串。"""
    for raw in (text or "").splitlines():
        s = raw.strip()
        m = HEADING_RE.match(s)
        if m:
            title = plain_inline(m.group(2))
            if title:
                return title
            break
        if s and not s.startswith("<!--"):
            break
    return ""


def count_pages(text: str) -> int:
    """从页标记推算总页数（无标记按 1 页）。"""
    best = 0
    for n, m in PAGE_RE.findall(text or ""):
        best = max(best, int(n), int(m or 0))
    return best or 1


def chunk_document(text: str, doc_id: str, *, title: str = "",
                   target_chars: int = 480, min_chars: int = 260,
                   max_chars: int = 800, max_row_chars: int = 1600) -> List[Chunk]:
    """把一份带页标记的 Markdown 稿切成检索块（原文不改，只记录偏移）。"""
    chunker = StructureChunker(doc_id, title=title, target_chars=target_chars,
                               min_chars=min_chars, max_chars=max_chars,
                               max_row_chars=max_row_chars)
    return chunker.chunks_for(text)


# =========================================================================
# 分词（uni-bi：单字 + 相邻二元组；中文 / 英文 / 数字统一规则）
# =========================================================================

def _units(text: str) -> List[str]:
    out: List[str] = []
    for m in _TOKEN_RE.finditer(text or ""):
        run = m.group(0)
        out.append(run.lower() if run[0].isascii() else run)
    return out


def index_tokens(text: str) -> str:
    """写入 FTS 的 tokens：连续串统一出「单字 + 相邻二元组」（英文数字先小写）。

    数字/证件/卡号也按字切二元组，查中间一段或整串都能命中；单字查单字。
    """
    out: List[str] = []
    for run in _units(text):
        out.extend(run)
        if len(run) > 1:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    return " ".join(out)


def query_tokens(query: str) -> List[str]:
    """查询分词：连续串 ≥2 字用二元组，单字用单字；去重保序。"""
    out: List[str] = []
    seen = set()
    for run in _units(query):
        terms = [run] if len(run) == 1 else [run[i:i + 2] for i in range(len(run) - 1)]
        for t in terms:
            if t and t not in seen:
                seen.add(t)
                out.append(t)
    return out


def normalize_query(query: str) -> str:
    """NFKC（全角数字/字母转半角）并去首尾空白。"""
    return unicodedata.normalize("NFKC", query or "").strip()


def _strip_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _match_expr(tokens: List[str], op: str = "AND") -> str:
    return (" %s " % op).join('"%s"' % t.replace('"', "") for t in tokens)


# =========================================================================
# 库位置（卷宗目录 / 只读回退）
# =========================================================================

def _dir_writable(path: str) -> bool:
    """目录能否写入（会顺手创建它；不可写返回 False，不抛异常）。"""
    try:
        os.makedirs(path, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".qf_probe_", dir=path)
        os.close(fd)
        try:
            os.remove(probe)
        except OSError:
            pass
        return True
    except OSError:
        return False


def default_cache_root() -> str:
    """只读卷宗目录的索引回退根（本机缓存）；实现与清理侧共用 page_cache。"""
    import page_cache
    return page_cache.fallback_cache_root()


def library_paths(root_dir: str, *, cache_root: Optional[str] = None) -> Dict[str, Any]:
    """一个卷宗文件夹的库位置。

    默认 `<根目录>/速查/索引.sqlite`；根目录不可写（光盘/U 盘只读）时回退到
    本机缓存 `<cache_root>/<sha256(根目录)[:12]>/索引.sqlite`，`fallback=True`。
    """
    root = os.path.abspath(root_dir)
    preferred = os.path.join(root, INDEX_DIR_NAME)
    if _dir_writable(preferred):
        base = preferred
        fallback = False
    else:
        import page_cache
        base = page_cache.fallback_cache_dir(root, cache_root=cache_root)
        os.makedirs(base, exist_ok=True)
        fallback = True
    index_path = os.path.join(base, INDEX_FILE_NAME)
    return {
        "root": root,
        "base_dir": base,
        "index_path": index_path,
        "text_dir": os.path.join(base, TEXT_DIR_NAME),
        "page_cache_dir": os.path.join(base, PAGE_CACHE_DIR_NAME),
        "fallback": fallback,
        "exists": os.path.isfile(index_path),
    }


def scan_pdfs(root_dir: str, *, recursive: bool = True) -> List[str]:
    """列出卷宗目录下可入库的 PDF（跳过 速查/校阅/复核/output 等子目录）。"""
    root = os.path.abspath(root_dir)
    out: List[str] = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith("."))
        for name in sorted(files):
            if name.lower().endswith(".pdf"):
                out.append(os.path.join(cur, name))
        if not recursive:
            break
    return out


# =========================================================================
# 建库 / 读写
# =========================================================================

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS docs (
    doc_id TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    title TEXT,
    pdf_sha256 TEXT,
    size_bytes INTEGER,
    pages INTEGER,
    md_source TEXT,
    md_path TEXT,
    md_sha256 TEXT,
    md_mtime REAL,
    indexed_at TEXT,
    n_chunks INTEGER
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    chunk_id TEXT UNIQUE NOT NULL,
    doc_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    page INTEGER NOT NULL,
    page_end INTEGER NOT NULL,
    section TEXT,
    doc_title TEXT,
    text TEXT NOT NULL,
    context TEXT,
    char_start INTEGER,
    char_end INTEGER,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id, seq);
CREATE INDEX IF NOT EXISTS idx_chunks_page ON chunks(doc_id, page);
CREATE INDEX IF NOT EXISTS idx_chunks_kind ON chunks(kind);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(tokens, tokenize='unicode61');
"""


def open_index(db_path: str) -> sqlite3.Connection:
    """打开已有索引库（不存在则报 FileNotFoundError，不偷偷建空文件）。"""
    if not os.path.isfile(db_path):
        raise FileNotFoundError("索引库不存在：" + db_path)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA busy_timeout = 3000")  # 界面读 + 后台入库写并发时不立刻报 locked
    except sqlite3.Error:
        pass
    return con


def ensure_schema(con: sqlite3.Connection) -> None:
    con.executescript(_SCHEMA)
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is None:
        con.executemany(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            [("schema_version", SCHEMA_VERSION), ("chunker_version", CHUNKER_VERSION),
             ("tokenizer", TOKENIZER), ("created_at", _now())])
        con.commit()
    elif str(row[0]) != SCHEMA_VERSION:
        raise ValueError("索引版本不匹配：%s（当前 %s），请重建" % (row[0], SCHEMA_VERSION))


def init_index(db_path: str) -> str:
    """新建（或补全）一个空索引库，返回路径。"""
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        ensure_schema(con)
    finally:
        con.close()
    return db_path


def read_meta(con: sqlite3.Connection) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    for row in con.execute("SELECT key, value FROM meta"):
        try:
            meta[row["key"]] = json.loads(row["value"])
        except (TypeError, ValueError):
            meta[row["key"]] = row["value"]
    return meta


def _meta_set(con: sqlite3.Connection, key: str, value: Any) -> None:
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                (key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)))


def list_docs(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = con.execute("SELECT * FROM docs ORDER BY rel_path, doc_id").fetchall()
    return [dict(r) for r in rows]


def get_doc(con: sqlite3.Connection, doc_id: str) -> Optional[Dict[str, Any]]:
    row = con.execute("SELECT * FROM docs WHERE doc_id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def _delete_doc_rows(con: sqlite3.Connection, doc_id: str) -> int:
    ids = [r[0] for r in con.execute("SELECT id FROM chunks WHERE doc_id = ?", (doc_id,))]
    if ids:
        con.executemany("DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in ids])
        con.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
    return len(ids)


def index_document(db_path: str, md_path: Optional[str] = None, *, pdf_path: Optional[str] = None,
                   md_text: Optional[str] = None, doc_id: Optional[str] = None,
                   rel_path: Optional[str] = None, title: Optional[str] = None,
                   source: str = "md", force: bool = False) -> Dict[str, Any]:
    """把一份带页标记的 Markdown 稿写入库（一份稿 = 一卷）。

    - doc_id 默认取 PDF 字节 sha256 前 16 位；没给 PDF 时取稿文本 sha256 前 16 位。
      给了 pdf_path（文件须存在）才会记 pdf_sha256 / size_bytes，供过期检查用。
    - 同一 doc_id 已入库且 force=False → 跳过并返回 skipped=True；
      force=True → 原子替换这一卷的块与倒排（其它卷不动）。
    - 建库/替换在单事务内完成；失败回滚，不留半截卷。
    """
    if md_text is None:
        if not md_path or not os.path.isfile(md_path):
            raise FileNotFoundError(md_path or "缺少 Markdown 稿")
        with open(md_path, "r", encoding="utf-8", errors="replace") as handle:
            md_text = handle.read()
    if not md_text.strip():
        raise ValueError("稿里没有可检索文字：" + str(md_path or "<md_text>"))

    pdf_sha = ""
    pdf_size = 0
    if pdf_path:
        if not os.path.isfile(pdf_path):
            raise FileNotFoundError(pdf_path)
        pdf_sha = sha256_file(pdf_path)
        pdf_size = os.path.getsize(pdf_path)

    md_sha = sha256_text(md_text)
    doc_id = doc_id or (pdf_sha[:16] if pdf_sha else md_sha[:16])
    stem = os.path.splitext(os.path.basename(pdf_path or md_path or doc_id))[0]
    rel_path = rel_path or os.path.basename(pdf_path or md_path or (doc_id + ".pdf"))
    final_title = (title or "").strip() or guess_title(md_text) or stem

    t0 = time.perf_counter()
    chunks = chunk_document(md_text, doc_id, title=final_title)
    t1 = time.perf_counter()
    if not chunks:
        raise ValueError("稿里没有可检索文字：" + str(md_path or "<md_text>"))

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        ensure_schema(con)
        existing = con.execute("SELECT * FROM docs WHERE doc_id = ?", (doc_id,)).fetchone()
        if existing is not None and not force:
            return {"doc_id": doc_id, "title": existing["title"] or "", "skipped": True,
                    "chunks": existing["n_chunks"] or 0, "pages": existing["pages"] or 0,
                    "source": existing["md_source"] or "", "rel_path": existing["rel_path"] or ""}

        by_kind: Dict[str, int] = {}
        idx_fn = index_tokens
        with con:
            if existing is not None:
                _delete_doc_rows(con, doc_id)
            for c in chunks:
                by_kind[c.kind] = by_kind.get(c.kind, 0) + 1
                cur = con.execute(
                    "INSERT INTO chunks(chunk_id, doc_id, seq, kind, page, page_end, section, "
                    "doc_title, text, context, char_start, char_end, meta) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (c.chunk_id, c.doc_id, c.seq, c.kind, c.page, c.page_end, c.section,
                     c.doc_title, c.text, c.context, c.char_start, c.char_end,
                     json.dumps(c.meta, ensure_ascii=False)))
                con.execute("INSERT INTO chunks_fts(rowid, tokens) VALUES (?, ?)",
                            (cur.lastrowid, idx_fn(c.text)))
            pages = max(max(c.page_end for c in chunks), count_pages(md_text))
            md_mtime = os.path.getmtime(md_path) if md_path and os.path.isfile(md_path) else 0.0
            con.execute(
                "INSERT OR REPLACE INTO docs(doc_id, rel_path, title, pdf_sha256, size_bytes, pages, "
                "md_source, md_path, md_sha256, md_mtime, indexed_at, n_chunks) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc_id, rel_path, final_title, pdf_sha, pdf_size, pages, source,
                 os.path.abspath(md_path) if md_path else "", md_sha, md_mtime, _now(), len(chunks)))
            _meta_set(con, "updated_at", _now())
        t2 = time.perf_counter()
    finally:
        con.close()

    return {
        "doc_id": doc_id, "title": final_title, "skipped": False, "chunks": len(chunks),
        "by_kind": by_kind, "pages": pages, "source": source, "rel_path": rel_path,
        "chunk_seconds": round(t1 - t0, 3), "index_seconds": round(t2 - t1, 3),
        "build_seconds": round(t2 - t0, 3), "db_bytes": os.path.getsize(db_path),
        "replaced": existing is not None,
    }


def remove_doc(con: sqlite3.Connection, doc_id: str) -> bool:
    """从库里删掉一卷（块 + 倒排 + 卷记录）。返回是否删到了东西。"""
    with con:
        had = con.execute("SELECT 1 FROM docs WHERE doc_id = ?", (doc_id,)).fetchone() is not None
        _delete_doc_rows(con, doc_id)
        con.execute("DELETE FROM docs WHERE doc_id = ?", (doc_id,))
    return had


def doc_status(con: sqlite3.Connection, root_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """逐卷检查是否可用：ok / missing（原 PDF 不在）/ changed（原 PDF 变了）/ outdated（库版本旧）。

    另给 `hint`：这卷当初是用 OCR/解析稿入库的、现在又有了更新的校阅校正稿 → "有校正稿，可重建"。
    """
    meta = read_meta(con)
    lib_outdated = (str(meta.get("schema_version", "")) != SCHEMA_VERSION
                    or str(meta.get("chunker_version", "")) != CHUNKER_VERSION)
    out: List[Dict[str, Any]] = []
    for d in list_docs(con):
        status, reason = "ok", ""
        hint = ""
        pdf_path = os.path.join(root_dir, d["rel_path"]) if root_dir else ""
        if lib_outdated:
            status, reason = "outdated", "索引版本与当前程序不一致，需重建"
        elif d.get("pdf_sha256"):
            if not pdf_path or not os.path.isfile(pdf_path):
                status, reason = "missing", "原 PDF 不在"
            elif sha256_file(pdf_path) != d["pdf_sha256"]:
                status, reason = "changed", "原 PDF 已变化，需重建"
        if status == "ok" and d.get("md_source") != "corrected" and pdf_path and os.path.isfile(pdf_path):
            for cand, src in md_candidates(pdf_path, root_dir=root_dir):
                if src != "corrected" or not os.path.isfile(cand):
                    continue
                try:
                    if os.path.getmtime(cand) > float(d.get("md_mtime") or 0) + 1.0:
                        hint = "有校正稿，可重建"
                except OSError:
                    pass
                break
        item = dict(d)
        item.update({"status": status, "reason": reason, "hint": hint, "pdf_path": pdf_path})
        out.append(item)
    return out


def index_info(db_path: str) -> Dict[str, Any]:
    """库概况：meta + 卷列表 + 块数（只读打开）。"""
    con = open_index(db_path)
    try:
        meta = read_meta(con)
        docs = list_docs(con)
        n_chunks = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        n_fts = con.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        by_kind = {r[0]: r[1] for r in con.execute(
            "SELECT kind, COUNT(*) FROM chunks GROUP BY kind ORDER BY kind")}
    finally:
        con.close()
    return {"meta": meta, "docs": docs, "chunks": n_chunks, "fts_rows": n_fts,
            "by_kind": by_kind, "db_bytes": os.path.getsize(db_path), "db_path": db_path}


# =========================================================================
# M2 冷启动：取稿链（校正稿 > 已有解析稿 > 现场 OCR）与入库
# =========================================================================

#: 取稿来源的显示名（界面/CLI 用）
MD_SOURCE_LABELS = {"corrected": "校正稿", "parsed": "解析稿", "ocr": "现场 OCR", "md": "外部稿"}


def md_candidates(pdf_path: str, *, root_dir: Optional[str] = None,
                  out_dir: Optional[str] = None) -> List[Tuple[str, str]]:
    """按优先级列出这份 PDF 可能对应的 Markdown 稿候选：[(路径, 来源)]。

    1) corrected：校阅校正稿（`校阅\\<名>\\导出\\OCR校正稿.md`，可能落在
       PDF 同目录、其 output\\ 下、根目录或固定输出目录下）；
    2) parsed：MinerU 解析稿（`output\\<名>.md` / 固定输出目录 / PDF 同目录）。
    是否采用还要过 mtime 检查（稿不能比原 PDF 旧），见 resolve_source_md。
    """
    pdf = os.path.abspath(pdf_path)
    stem = os.path.splitext(os.path.basename(pdf))[0]
    pdf_dir = os.path.dirname(pdf)
    seen = set()
    out: List[Tuple[str, str]] = []

    def add(path: str, source: str) -> None:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            out.append((os.path.abspath(path), source))

    review_bases: List[str] = []
    if out_dir:
        review_bases.append(os.path.abspath(out_dir))
    review_bases += [pdf_dir, os.path.join(pdf_dir, "output")]
    if root_dir:
        review_bases.append(os.path.abspath(root_dir))
    for base in review_bases:
        add(os.path.join(base, "校阅", stem, "导出", "OCR校正稿.md"), "corrected")

    parse_bases: List[str] = []
    if out_dir:
        parse_bases.append(os.path.abspath(out_dir))
    parse_bases += [os.path.join(pdf_dir, "output"), pdf_dir]
    for base in parse_bases:
        add(os.path.join(base, stem + ".md"), "parsed")
    return out


class MdEditError(ValueError):
    """速查预览的手动校正无法安全写回 Markdown 源稿。"""


def corrected_md_path(pdf_path: str, md_path: str = "", md_source: str = "") -> str:
    """速查预览保存校正稿时的目标路径（与 OCR 校阅台导出位置约定一致）。

    - 已是校正稿 → 原地更新；
    - 解析稿在 ``<pdf_dir>/output/<名>.md`` 或 ``<pdf_dir>/<名>.md`` →
      写到同目录 ``校阅/<名>/导出/OCR校正稿.md``（取稿链能直接找到）；
    - 现场 OCR 稿在库内 ``文本/`` 下 → 落到原 PDF 旁的 ``校阅/<名>/导出/OCR校正稿.md``。
    """
    if md_source == "corrected" and md_path:
        return os.path.abspath(md_path)
    pdf = os.path.abspath(pdf_path) if pdf_path else ""
    if pdf and md_path:
        md_abs = os.path.abspath(md_path)
        md_dir = os.path.dirname(md_abs)
        pdf_dir = os.path.dirname(pdf)
        if os.path.normcase(md_dir) in (os.path.normcase(pdf_dir),
                                        os.path.normcase(os.path.join(pdf_dir, "output"))):
            mstem = os.path.splitext(os.path.basename(md_abs))[0]
            return os.path.join(md_dir, "校阅", mstem, "导出", "OCR校正稿.md")
    if pdf:
        stem = os.path.splitext(os.path.basename(pdf))[0]
        return os.path.join(os.path.dirname(pdf), "校阅", stem, "导出", "OCR校正稿.md")
    if md_path:
        md_abs = os.path.abspath(md_path)
        mstem = os.path.splitext(os.path.basename(md_abs))[0]
        return os.path.join(os.path.dirname(md_abs), "校阅", mstem, "导出", "OCR校正稿.md")
    raise MdEditError("缺少原 PDF 与文字稿路径，无法确定校正稿保存位置")


def apply_preview_edits(md_text: str, edits: List[Dict[str, Any]]) -> str:
    """把速查预览里对块的删改写回 Markdown 源稿（只支持 para/qa 块）。

    ``edits`` 每项：``char_start`` / ``char_end``（相对源稿的块范围）、
    ``old_text``（预览里的块原文）、``new_text``（改后文字）、``kind``。
    按行对齐原始非空行，保留未改动的原始行（含 Markdown 标记/空行）；
    任何对不齐、重叠、表格块都抛 ``MdEditError``，不静默改错位置。
    """
    text = md_text
    ordered = sorted(edits or [], key=lambda e: int(e.get("char_start") or 0), reverse=True)
    prev_start: Optional[int] = None
    for ed in ordered:
        kind = ed.get("kind") or ""
        if kind not in ("para", "qa"):
            raise MdEditError("暂不支持在速查里直接修改表格行，请到 OCR 校阅台修改")
        start = int(ed.get("char_start") if ed.get("char_start") is not None else -1)
        end = int(ed.get("char_end") if ed.get("char_end") is not None else -1)
        old_text = str(ed.get("old_text") or "")
        new_text = str(ed.get("new_text") or "")
        if start < 0 or end > len(text) or start >= end:
            raise MdEditError("块的源稿范围无效（索引可能已过期），请刷新重建后再试")
        if prev_start is not None and end > prev_start:
            raise MdEditError("预览里的块位置重叠，无法安全写回源稿")
        prev_start = start
        if old_text == new_text:
            continue
        raw = text[start:end]
        raw_lines = raw.split("\n")
        old_lines = old_text.split("\n") if old_text else []
        nonblank = [i for i, line in enumerate(raw_lines) if line.strip()]
        if len(nonblank) != len(old_lines):
            raise MdEditError("这一块的原文行列对不上（索引可能已过期），请刷新重建后再试")
        new_lines = [ln.rstrip() for ln in (new_text.split("\n") if new_text else [])]
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
        out_lines: List[str] = []
        raw_ptr = 0

        def emit_until(idx: int, _out: List[str] = out_lines, _raw: List[str] = raw_lines) -> None:
            nonlocal raw_ptr
            while raw_ptr < idx:
                _out.append(_raw[raw_ptr])
                raw_ptr += 1

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for i in range(i1, i2):
                    ri = nonblank[i]
                    emit_until(ri)
                    out_lines.append(raw_lines[ri])
                    raw_ptr = ri + 1
            else:
                start_r = nonblank[i1] if i1 < len(nonblank) else len(raw_lines)
                emit_until(start_r)
                if i2 > i1:
                    raw_ptr = nonblank[i2 - 1] + 1
                out_lines.extend(new_lines[j1:j2])
        emit_until(len(raw_lines))
        new_raw = "\n".join(out_lines)
        text = text[:start] + new_raw + text[end:]
    return text


def resolve_source_md(pdf_path: str, *, root_dir: Optional[str] = None,
                      out_dir: Optional[str] = None) -> Optional[Dict[str, str]]:
    """找现成可用的稿（优先级：校正稿 > 解析稿）；没有返回 None（调用方走 OCR）。

    稿的修改时间不能早于原 PDF（允许 1 秒误差）：否则可能 PDF 换过、稿是旧的，
    宁可不用（不拿错稿建索引）。
    """
    try:
        pdf_m = os.path.getmtime(pdf_path)
    except OSError:
        return None
    for path, source in md_candidates(pdf_path, root_dir=root_dir, out_dir=out_dir):
        if not os.path.isfile(path):
            continue
        try:
            if os.path.getmtime(path) + 1.0 < pdf_m:
                continue
        except OSError:
            continue
        return {"md_path": path, "source": source}
    return None


def _default_parse(pdf_path: str, out_md: str, *, tier: str = "basic",
                   log: Optional[Callable[..., Any]] = None,
                   progress: Optional[Callable[..., Any]] = None,
                   cancel: Any = None) -> Tuple[bool, str]:
    """现场 OCR：复用 MinerU 解析（`core.parse_file`，自动起引擎、页级进度）。

    惰性导入 mineru_core：引擎/依赖缺失时模块本身仍可导入、可测。
    """
    import mineru_core as core
    return core.parse_file(pdf_path, out_md=out_md, tier=tier,
                           log=log or (lambda *a, **k: None),
                           cancel=cancel, progress=progress)


def ingest_pdf(pdf_path: str, root_dir: Optional[str] = None, *, db_path: Optional[str] = None,
               out_dir: Optional[str] = None, parse_fn: Optional[Callable[..., Any]] = None,
               tier: str = "basic", force: bool = False,
               log: Optional[Callable[..., Any]] = None,
               progress: Optional[Callable[..., Any]] = None,
               cancel: Any = None, index_lock: Any = None) -> Dict[str, Any]:
    """把一份 PDF 收进卷宗库（冷启动全流程，M2）。

    1. 已入库且 PDF 字节没变（force=False）→ 直接返回 skipped=True；
    2. 取稿：校正稿 > 已有解析稿（resolve_source_md，稿比 PDF 旧则不用）；
    3. 都没有 → 现场 OCR：`parse_fn(pdf, out_md, tier=…, log=…, progress=…, cancel=…)`
       写稿到 `<库>/文本/<名>.md`（默认 parse_fn 走 `mineru_core.parse_file`）；
    4. 入库（index_document force=True），并清掉同一 rel_path 的旧卷（原 PDF 换过时）。

    返回 {"status": "ready"|"failed", ...}；failed 时带 "error"。
    `cancel` 被置位时不再建立索引（解析中途取消/关窗不留下半成品索引）。
    `index_lock` 可传入外部锁对象，让索引写入与界面的保存校正稿/刷新重建串行。
    """
    pdf = os.path.abspath(pdf_path)
    if not os.path.isfile(pdf):
        raise FileNotFoundError(pdf)
    root = os.path.abspath(root_dir or os.path.dirname(pdf))
    paths = library_paths(root)
    db = db_path or paths["index_path"]
    pdf_sha = sha256_file(pdf)
    doc_id = pdf_sha[:16]
    rel = os.path.relpath(pdf, root)
    if rel.startswith(".."):
        rel = os.path.basename(pdf)

    def _cancelled() -> bool:
        try:
            return bool(cancel is not None and cancel.is_set())
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return False

    # 1) 已入库且 PDF 未变 → 跳过（不取稿、不解析）
    if os.path.isfile(db) and not force:
        con = open_index(db)
        try:
            doc = get_doc(con, doc_id)
        finally:
            con.close()
        if doc is not None and doc.get("pdf_sha256") == pdf_sha:
            return {"status": "ready", "skipped": True, "doc_id": doc_id,
                    "title": doc.get("title") or "", "source": doc.get("md_source") or "",
                    "chunks": doc.get("n_chunks") or 0, "pages": doc.get("pages") or 0,
                    "rel_path": doc.get("rel_path") or rel, "md_path": doc.get("md_path") or ""}

    def _notify(phase: str, **extra: Any) -> None:
        if progress is None:
            return
        try:
            progress({"phase": phase, "done": 0, "total": 0, **extra})
        except Exception:  # 兜底：非关键失败忽略
            pass

    # 2) 取稿：现成稿 > 现场 OCR
    found = resolve_source_md(pdf, root_dir=root, out_dir=out_dir)
    if found is not None:
        md_path, source = found["md_path"], found["source"]
        # 缓存命中没有 OCR 进度，给界面一个明确阶段，别让人盯半天「排队中」
        _notify("读取缓存稿", elapsed=0)
    else:
        os.makedirs(paths["text_dir"], exist_ok=True)
        # 文件名带 doc_id 前 8 位：不同子目录里同名的 PDF（都叫「讯问笔录.pdf」）不会互相覆盖
        md_path = os.path.join(paths["text_dir"], "%s_%s.md" % (
            os.path.splitext(os.path.basename(pdf))[0][:60], doc_id[:8]))
        fn = parse_fn or _default_parse
        ok, msg = fn(pdf, md_path, tier=tier, log=log, progress=progress, cancel=cancel)
        if not ok:
            return {"status": "failed", "doc_id": doc_id, "rel_path": rel,
                    "error": msg or "解析失败"}
        if _cancelled():
            return {"status": "failed", "doc_id": doc_id, "rel_path": rel,
                    "error": "已取消（未建立索引）"}
        source = "ocr"
    if _cancelled():
        return {"status": "failed", "doc_id": doc_id, "rel_path": rel,
                "error": "已取消（未建立索引）"}

    # 3) 入库（同一 doc_id 覆盖式重建）
    _notify("建立索引", elapsed=0)
    # 卷名默认取 PDF 文件名（去扩展名）：律师认的是「卷二 证据卷」这样的文件名，
    # 而 OCR 稿的 H1 常是页眉/红头（实测有把「XX海关缉私局」当标题的），不可靠。
    display_title = os.path.splitext(os.path.basename(pdf))[0]

    def _index_and_clean() -> Dict[str, Any]:
        out = index_document(db, md_path, pdf_path=pdf, doc_id=doc_id, rel_path=rel,
                             title=display_title, source=source, force=True)
        # 4) 同一 rel_path 的旧卷（原 PDF 被换过、doc_id 变了）清掉，避免同路径两卷
        con = open_index(db)
        try:
            for d in list_docs(con):
                if d["rel_path"] == rel and d["doc_id"] != doc_id:
                    remove_doc(con, d["doc_id"])
        finally:
            con.close()
        return out

    try:
        if index_lock is not None:
            with index_lock:
                stats = _index_and_clean()
        else:
            stats = _index_and_clean()
    except Exception as exc:  # 稿为空/损坏等：返回失败原因，不让界面崩
        return {"status": "failed", "doc_id": doc_id, "rel_path": rel,
                "error": "%s: %s" % (type(exc).__name__, exc)}
    stats.update({"status": "ready", "skipped": False, "md_path": md_path, "source": source})
    return stats


# =========================================================================
# 检索
# =========================================================================

@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    seq: int
    kind: str
    page: int
    page_end: int
    section: str
    doc_title: str
    text: str
    context: str
    char_start: int
    char_end: int
    score: float = 0.0
    meta: Dict[str, Any] = field(default_factory=dict)
    matched: str = "fts"
    doc_name: str = ""
    rel_path: str = ""

    def short(self, width: int = 60) -> str:
        body = re.sub(r"\s+", " ", self.text).strip()
        return body if len(body) <= width else body[:width] + "…"


@dataclass
class SearchResult:
    query: str
    hits: List[Hit]
    mode: str            # "and"（全部查询词）/ "or"（部分匹配回退）/ "empty"
    total: int           # 满足当前 FTS 条件的总命中数（未截断）
    elapsed_ms: float
    tokens: List[str] = field(default_factory=list)


_CHUNK_COLS = ("c.chunk_id, c.doc_id, c.seq, c.kind, c.page, c.page_end, c.section, c.doc_title, "
               "c.text, c.context, c.char_start, c.char_end, c.meta, "
               "d.rel_path AS doc_rel, d.title AS doc_name")


def _row_to_hit(row: sqlite3.Row, score: float = 0.0) -> Hit:
    try:
        meta = json.loads(row["meta"] or "{}")
    except ValueError:
        meta = {}
    return Hit(
        chunk_id=row["chunk_id"], doc_id=row["doc_id"], seq=row["seq"], kind=row["kind"],
        page=row["page"], page_end=row["page_end"], section=row["section"] or "",
        doc_title=row["doc_title"] or "", text=row["text"], context=row["context"] or "",
        char_start=row["char_start"], char_end=row["char_end"], score=score, meta=meta,
        doc_name=row["doc_name"] or "", rel_path=row["doc_rel"] or "",
    )


def _filters(kinds: Optional[Iterable[str]], doc_ids: Optional[Iterable[str]],
             page_min: Optional[int], page_max: Optional[int]) -> Tuple[List[str], List[Any]]:
    where: List[str] = []
    params: List[Any] = []
    if kinds:
        ks = [k for k in kinds if k in KINDS]
        if not ks:
            return ["0"], []
        where.append("c.kind IN (%s)" % ",".join("?" * len(ks)))
        params.extend(ks)
    if doc_ids:
        ds = [str(d) for d in doc_ids]
        where.append("c.doc_id IN (%s)" % ",".join("?" * len(ds)))
        params.extend(ds)
    if page_min is not None:
        where.append("c.page_end >= ?")
        params.append(int(page_min))
    if page_max is not None:
        where.append("c.page <= ?")
        params.append(int(page_max))
    return where, params


_FROM = ("FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
         "JOIN docs d ON d.doc_id = c.doc_id ")


def _ensure_con_functions(con: sqlite3.Connection) -> None:
    """注册检索用的 SQL 函数（jf_strip/jf_count），幂等。"""
    def _strip(value):
        return _strip_ws(value or "")

    def _count(value, needle):
        if not needle:
            return 0
        return _strip_ws(value or "").count(needle)

    try:
        con.create_function("jf_strip", 1, _strip, deterministic=True)
        con.create_function("jf_count", 2, _count, deterministic=True)
    except TypeError:      # 老 SQLite 不支持 deterministic 参数
        con.create_function("jf_strip", 1, _strip)
        con.create_function("jf_count", 2, _count)


def _run_fts(con: sqlite3.Connection, tokens: List[str], op: str, fetch: int,
             kinds: Optional[Iterable[str]], doc_ids: Optional[Iterable[str]],
             page_min: Optional[int], page_max: Optional[int],
             order: str = "bm25") -> List[Hit]:
    extra, params = _filters(kinds, doc_ids, page_min, page_max)
    if extra == ["0"]:
        return []
    where = ["chunks_fts MATCH ?"] + extra
    order_sql = ("d.rel_path ASC, c.page ASC, c.seq ASC" if order == "page"
                 else "score ASC, c.id ASC")
    sql = ("SELECT %s, bm25(chunks_fts) AS score %s WHERE %s "
           "ORDER BY %s LIMIT ?" % (_CHUNK_COLS, _FROM, " AND ".join(where), order_sql))
    rows = con.execute(sql, [_match_expr(tokens, op)] + params + [int(fetch)]).fetchall()
    return [_row_to_hit(r, score=float(r["score"])) for r in rows]


def _run_fts_exact(con: sqlite3.Connection, tokens: List[str], op: str, q_norm: str,
                   limit: int,
                   kinds: Optional[Iterable[str]], doc_ids: Optional[Iterable[str]],
                   page_min: Optional[int], page_max: Optional[int]) -> List[Hit]:
    """原样包含第一轮：只取「去空白后原样包含查询串」的命中，按出现次数→卷/页/块序。"""
    if not q_norm:
        return []
    extra, params = _filters(kinds, doc_ids, page_min, page_max)
    if extra == ["0"]:
        return []
    where = ["chunks_fts MATCH ?"] + extra + ["instr(jf_strip(c.text), ?) > 0"]
    sql = ("SELECT %s, bm25(chunks_fts) AS score %s WHERE %s "
           "ORDER BY jf_count(c.text, ?) DESC, d.rel_path ASC, c.page ASC, c.seq ASC "
           "LIMIT ?" % (_CHUNK_COLS, _FROM, " AND ".join(where)))
    rows = con.execute(sql, [_match_expr(tokens, op)] + params
                       + [q_norm, q_norm, int(limit)]).fetchall()
    return [_row_to_hit(r, score=float(r["score"])) for r in rows]


def _count_fts(con: sqlite3.Connection, tokens: List[str], op: str,
               kinds: Optional[Iterable[str]], doc_ids: Optional[Iterable[str]],
               page_min: Optional[int], page_max: Optional[int]) -> int:
    extra, params = _filters(kinds, doc_ids, page_min, page_max)
    if extra == ["0"]:
        return 0
    where = ["chunks_fts MATCH ?"] + extra
    sql = "SELECT COUNT(*) %s WHERE %s" % (_FROM, " AND ".join(where))
    return int(con.execute(sql, [_match_expr(tokens, op)] + params).fetchone()[0])


def search(con: sqlite3.Connection, query: str, *, limit: int = 50,
           doc_ids: Optional[Iterable[str]] = None, kinds: Optional[Iterable[str]] = None,
           page_min: Optional[int] = None, page_max: Optional[int] = None,
           sort: str = "relevance", fallback_or: bool = True) -> SearchResult:
    """检索一卷或多卷。

    - 全部查询词 AND 命中 → mode="and"；AND 为 0 且开了 fallback_or → 退化 OR → mode="or"；
    - 排序（relevance）：原样包含查询串（去空白归一）优先 → 出现次数多 → 卷/页/块序
      （原样命中之间不拿 BM25 排，避免近似的表格行被 BM25 噪声打乱）；未原样包含的按 BM25；
    - sort="page"：忽略相关度，按 卷（rel_path）→ 页 → 块序，适合通读某一页的命中。
    """
    t_start = time.perf_counter()
    q = normalize_query(query)
    tokens = query_tokens(q)
    if not tokens:
        return SearchResult(query=q, hits=[], mode="empty", total=0,
                            elapsed_ms=round((time.perf_counter() - t_start) * 1000, 3),
                            tokens=[])
    _ensure_con_functions(con)
    limit = max(0, int(limit))

    def _empty(mode="empty"):
        return SearchResult(query=q, hits=[], mode=mode, total=0,
                            elapsed_ms=round((time.perf_counter() - t_start) * 1000, 3),
                            tokens=tokens)

    if sort == "page":
        # 按页序直接下推 SQL 排序 + 分页，不在「BM25 预截断的前 N 条」里再重排
        total = _count_fts(con, tokens, "AND", kinds, doc_ids, page_min, page_max)
        op, mode = "AND", "and"
        if total == 0 and fallback_or and len(tokens) > 1:
            total = _count_fts(con, tokens, "OR", kinds, doc_ids, page_min, page_max)
            op, mode = "OR", "or"
        if total == 0:
            return _empty()
        hits = _run_fts(con, tokens, op, limit, kinds, doc_ids, page_min, page_max,
                        order="page")
        for h in hits:
            h.matched = "fts"
        return SearchResult(query=q, hits=hits, mode=mode, total=total,
                            elapsed_ms=round((time.perf_counter() - t_start) * 1000, 3),
                            tokens=tokens)

    total = _count_fts(con, tokens, "AND", kinds, doc_ids, page_min, page_max)
    op, mode = "AND", "and"
    if total == 0 and fallback_or and len(tokens) > 1:
        total = _count_fts(con, tokens, "OR", kinds, doc_ids, page_min, page_max)
        op, mode = "OR", "or"
    if total == 0:
        return _empty()

    # 相关度：原样包含做成独立第一轮 SQL（按出现次数→卷/页/块序，不丢早页/低 BM25 命中）；
    # 不足 limit 再用 BM25 顺序补齐未入选命中。
    q_norm = _strip_ws(q)
    hits = _run_fts_exact(con, tokens, op, q_norm, limit,
                          kinds, doc_ids, page_min, page_max)
    if len(hits) < limit:
        seen = {h.chunk_id for h in hits}
        rows = _run_fts(con, tokens, op, limit + len(seen), kinds, doc_ids,
                        page_min, page_max)
        for h in rows:
            if h.chunk_id in seen:
                continue
            hits.append(h)
            seen.add(h.chunk_id)
            if len(hits) >= limit:
                break
    for h in hits:
        h.matched = "fts"
    return SearchResult(query=q, hits=hits, mode=mode, total=total,
                        elapsed_ms=round((time.perf_counter() - t_start) * 1000, 3),
                        tokens=tokens)


_PAGE_RANGE_RE = re.compile(
    r"(?:^|\s)(?:p|page|页)\s*[:：]?\s*(\d+)(?:\s*[-~～到至]\s*(\d+))?(?=\s|$)", re.I)


def extract_page_range(query: str):
    """摘出查询里的页码范围语法（B3-3）：``p:3`` / ``p:3-5`` / ``页:3-5`` / ``page 2``。

    返回 ``(clean_query, page_min, page_max)``；没有范围语法时后两项为 None。
    多个范围片段取并集（最小下限 / 最大上限）。
    """
    q = str(query or "")
    pmin = pmax = None

    def _sub(m):
        nonlocal pmin, pmax
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        lo, hi = (a, b) if a <= b else (b, a)
        pmin = lo if pmin is None else min(pmin, lo)
        pmax = hi if pmax is None else max(pmax, hi)
        return " "

    clean = _PAGE_RANGE_RE.sub(_sub, q)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean, pmin, pmax


def near_hits(con: sqlite3.Connection, query: str, *, limit: int = 3,
              doc_ids: Optional[Iterable[str]] = None,
              kinds: Optional[Iterable[str]] = None,
              page_min: Optional[int] = None, page_max: Optional[int] = None):
    """查不到原句时的近似提示（B3-3）：依次去掉 1 字、2 字，用相邻子串重搜。

    返回 ``(hits, probe)``：``probe`` 是实际能命中的子串；找不到返回 ``([], "")``。
    只做原样（不退化 OR），避免近似结果过杂；最多返回 ``limit`` 条。
    """
    q = _strip_ws(normalize_query(query))
    if len(q) < 3:
        return [], ""
    seen = set()
    for drop in (1, 2):
        k = len(q) - drop
        if k < 2:
            break
        probes = []
        for i in range(0, len(q) - k + 1):
            sub = q[i:i + k]
            if sub in seen:
                continue
            seen.add(sub)
            probes.append(sub)
        for sub in probes:
            res = search(con, sub, limit=limit, doc_ids=doc_ids, kinds=kinds,
                         page_min=page_min, page_max=page_max, fallback_or=False)
            if res.hits:
                return res.hits, sub
    return [], ""


def get_chunk(con: sqlite3.Connection, chunk_id: str) -> Optional[Hit]:
    row = con.execute("SELECT %s %s WHERE c.chunk_id = ?" % (_CHUNK_COLS, _FROM),
                      (chunk_id,)).fetchone()
    return _row_to_hit(row) if row else None


def expand_context(con: sqlite3.Connection, chunk_or_id: Any, *,
                   budget: int = 1200) -> Dict[str, Any]:
    """阅读扩展：以命中块为中心，在同文书同一节内向前/后并入相邻块直到预算。

    返回 blocks（按顺序，带 is_hit 标记，供界面高亮命中块）与合并后的 text。
    """
    hit = get_chunk(con, chunk_or_id) if isinstance(chunk_or_id, str) else chunk_or_id
    if hit is None:
        raise KeyError("未找到块: %s" % chunk_or_id)
    rows = list(con.execute(
        "SELECT %s %s WHERE c.doc_id = ? ORDER BY c.seq" % (_CHUNK_COLS, _FROM),
        (hit.doc_id,)))
    index = next((i for i, r in enumerate(rows) if r["chunk_id"] == hit.chunk_id), None)
    if index is None:
        return {"chunk_ids": [hit.chunk_id], "text": hit.text, "page_start": hit.page,
                "page_end": hit.page_end, "truncated": False, "count": 1,
                "blocks": [{"chunk_id": hit.chunk_id, "text": hit.text, "is_hit": True,
                            "page": hit.page, "page_end": hit.page_end, "kind": hit.kind,
                            "section": hit.section}]}
    picked = {index}
    total = len(rows[index]["text"])
    center_section = hit.section
    left = right = index

    def same_section(r: sqlite3.Row) -> bool:
        return (r["section"] or "") == center_section

    while True:
        moved = False
        for step in (-1, 1):
            cand = (left - 1) if step < 0 else (right + 1)
            if cand < 0 or cand >= len(rows) or cand in picked:
                continue
            r = rows[cand]
            if not same_section(r):
                continue
            text_len = len(r["text"])
            if total + 2 + text_len > budget:
                continue
            picked.add(cand)
            total += 2 + text_len
            if step < 0:
                left = cand
            else:
                right = cand
            moved = True
        if not moved or len(picked) == len(rows):
            break
    ordered = sorted(picked)
    pages = [rows[i]["page"] for i in ordered]
    pages_end = [rows[i]["page_end"] for i in ordered]
    truncated = ((left > 0 and same_section(rows[left - 1]))
                 or (right < len(rows) - 1 and same_section(rows[right + 1])))
    blocks = [{"chunk_id": rows[i]["chunk_id"], "text": rows[i]["text"], "is_hit": i == index,
               "page": rows[i]["page"], "page_end": rows[i]["page_end"], "kind": rows[i]["kind"],
               "section": rows[i]["section"] or ""} for i in ordered]
    return {
        "chunk_ids": [rows[i]["chunk_id"] for i in ordered],
        "text": "\n\n".join(rows[i]["text"] for i in ordered),
        "blocks": blocks,
        "page_start": min(pages), "page_end": max(pages_end),
        "count": len(ordered), "truncated": truncated,
    }


# =========================================================================
# M2 定位：命中块 → 原页块级 bbox（复用 ocr_layout 坐标层）
# =========================================================================

#: 不参与文字对齐的块类型（图片块没有可框的正文）
_NO_TEXT_KINDS = frozenset({"image"})

#: 原页渲染的缩放档位（缓存文件名带档位：page_0012@2.0.png）
SCALE_BUCKETS = (1.4, 2.0, 2.8)


def snap_scale(scale: float) -> float:
    """把任意缩放吸附到最近的档位（避免缓存被无数小数档位撑爆）。"""
    try:
        s = float(scale)
    except (TypeError, ValueError):
        s = 2.0
    return min(SCALE_BUCKETS, key=lambda b: abs(b - s))


_LOC_KEEP_RE = re.compile(r"[^0-9a-z\u3400-\u4dbf\u4e00-\u9fff]+")


def _loc_canon(text: str) -> str:
    """定位对齐用的强归一：只留汉字/数字/英文（小写），标点、空白、符号差异全部抹平。

    真实卷里 md 的「问：」与版面块里的「问:」、全半角逗号、换行差异都会让逐字比较失败，
    所以对齐前统一去标点再比。
    """
    return _LOC_KEEP_RE.sub("", (text or "").lower())


def _match_overlap(a: str, b: str) -> int:
    """两串按顺序能对上的字符数（difflib 匹配块大小之和；容忍中间多/少一两个字）。"""
    if not a or not b:
        return 0
    from difflib import SequenceMatcher
    sm = SequenceMatcher(None, a, b, autojunk=False)
    return int(sum(m.size for m in sm.get_matching_blocks()))


def locate_hit(layout: Any, hit: Any, query: str = "", *, page: Optional[int] = None,
               max_boxes: int = 3) -> Dict[str, Any]:
    """把一条命中定位到原页上的块级 bbox（0–1 归一化，左上原点）。

    hit：quickfind.Hit（或同形对象：kind / page / page_end / text / meta）。
    page：要定位哪一页（默认命中首页）；只在该块覆盖的 [page, page_end] 内有效
          （跨页问答翻到后一页时，传 page=后一页再定位）。

    所有文本比较都先过 `_loc_canon`（去标点/空白、英文小写），所以「问：」对「问:」、
    全半角逗号这类排版差异不影响定位。

    匹配顺序（对不上就返回空 boxes，不画猜的框）：
      1. table    表格行 → 该页第 k 个表格块（块级坐标只能框整表；k 来自 table_id）
      2. window   查询词在同一块里出现，且该块属于命中块正文（最准）
      3. window   查询词前后各 ~16 字的窗口在某个块里出现（稿与版面文字略有出入时）
      4. chunk    整个命中块被某个块包含
      5. block    某个块（≥4 字）被命中块包含（多段合并块 / 跨页问答的「问」页）
      6. fuzzy    模糊对齐：查询词 ≥80% 的字符能按顺序对上某一块（块≥6字），
                  或某一块（≥8字）≥75% 能对上命中块正文——处理 OCR 稿与版面块
                  差一两个字、多一个页眉编码的情况；门槛高，宁可不框也不乱框

    返回 {"page", "matched_by": "table"|"window"|"chunk"|"block"|"fuzzy"|"none",
          "boxes": [{"bbox": [x0,y0,x1,y1], "block_index", "kind", "why", "score"}]}
    """
    p = int(page) if page is not None else int(getattr(hit, "page", 0) or 0)
    result: Dict[str, Any] = {"page": p, "boxes": [], "matched_by": "none"}
    if layout is None or hit is None:
        return result
    hp = int(getattr(hit, "page", 0) or 0)
    hpe = int(getattr(hit, "page_end", hp) or hp)
    if hp < 1 or p < hp or p > hpe:
        return result
    pg = layout.page(p) if hasattr(layout, "page") else None
    if pg is None:
        return result
    blocks = [b for b in pg.blocks if getattr(b, "bbox", None) is not None
              and (getattr(b, "kind", "") or "").lower() not in _NO_TEXT_KINDS]
    if not blocks:
        return result

    def box(b: Any, why: str, score: float) -> Dict[str, Any]:
        return {"bbox": [float(v) for v in b.bbox], "block_index": int(b.index),
                "kind": str(getattr(b, "kind", "") or ""), "why": why, "score": score}

    def done(why: str, boxes: List[Dict[str, Any]]) -> Dict[str, Any]:
        result["boxes"] = boxes
        result["matched_by"] = why
        return result

    # 1) 表格行 → 整张表（按 table_id 序号先选候选，再用块文本校验，避免同页多表串位）
    if (getattr(hit, "kind", "") or "") == "table_row":
        meta = getattr(hit, "meta", None) or {}
        m = re.search(r"-([mh])(\d+)$", str(meta.get("table_id") or ""))
        tables = [b for b in blocks if "table" in (getattr(b, "kind", "") or "").lower()]
        row_c = _loc_canon(getattr(hit, "text", "") or "")

        def _table_score(b: Any) -> float:
            if not row_c:
                return 1.0
            bc = _loc_canon(getattr(b, "text", "") or "")
            if not bc:
                return 0.0
            if row_c in bc or bc in row_c:
                return 1.0
            # 稿件会带表头标签（如「金额 320元」）而版面块只有原表文本：按字符重叠兜底
            return _match_overlap(row_c, bc) / float(len(row_c))

        if m and tables and row_c:
            k = int(m.group(2)) - 1
            cand = tables[k] if 0 <= k < len(tables) else None
            # 校验：候选表块文本必须基本对得上该行（表格行 → 整表框）；对不上就不是它
            if cand is not None and _table_score(cand) >= 0.6:
                return done("table", [box(cand, "table", 1.0)])
            # 同页混排 HTML 表(h) / 管道表(m) 时序号体系可能错位：按文本找真正含它的表
            best_t, best_s = None, 0.0
            for t in tables:
                s = _table_score(t)
                if s > best_s:
                    best_t, best_s = t, s
            if best_t is not None and best_s >= 0.6:
                return done("table", [box(best_t, "table", 0.9)])
            # 文本对不上不硬猜，继续走后面的 chunk/window 匹配
        elif m and tables:
            k = int(m.group(2)) - 1
            if 0 <= k < len(tables):
                return done("table", [box(tables[k], "table", 1.0)])

    chunk_c = _loc_canon(getattr(hit, "text", "") or "")
    if not chunk_c:
        return result
    q_c = _loc_canon(query or "")
    bns = [_loc_canon(b.text) for b in blocks]

    # 2) 查询词就在某个块里，且该块属于命中块正文
    if q_c:
        for b, bn in zip(blocks, bns, strict=False):
            if q_c in bn and bn in chunk_c:
                return done("window", [box(b, "window", 1.0)])

    # 3) 查询词前后窗口匹配（稿与版面文字不完全一致时兜底）
    if q_c:
        idx = chunk_c.find(q_c)
        if idx >= 0:
            window = chunk_c[max(0, idx - 16): idx + len(q_c) + 16]
            if len(window) >= 2:
                for b, bn in zip(blocks, bns, strict=False):
                    if window in bn:
                        return done("window", [box(b, "window", 0.9)])

    # 4) 整个命中块被某个块包含
    cands = []
    for b, bn in zip(blocks, bns, strict=False):
        if len(bn) >= 3 and (bn == chunk_c or (len(chunk_c) >= 3 and chunk_c in bn)):
            cands.append(box(b, "chunk", 1.0 if bn == chunk_c else 0.95))
    if cands:
        return done("chunk", cands[:max(1, int(max_boxes))])

    # 5) 反向：块被命中块包含（多段合并块、跨页问答的「问」页）
    rev = []
    for b, bn in zip(blocks, bns, strict=False):
        if len(bn) >= 4 and bn in chunk_c:
            rev.append(box(b, "block", 0.85))
    if rev:
        return done("block", rev[:max(1, int(max_boxes))])

    # 6a) 模糊：查询词 ≥80% 能对上某一块（OCR 稿与版面块差一两个字 / 多一个页眉编码）
    if q_c and len(q_c) >= 6:
        best = None  # (ratio, size, box)
        for b, bn in zip(blocks, bns, strict=False):
            if len(bn) < 6:
                continue
            size = _match_overlap(q_c, bn)
            ratio = size / float(len(q_c))
            if size >= 8 and ratio >= 0.8 and (best is None or (ratio, size) > (best[0], best[1])):
                best = (ratio, size, box(b, "fuzzy", round(0.75 * ratio, 2)))
        if best is not None:
            return done("fuzzy", [best[2]])

    # 6b) 模糊：某一块 ≥75% 能对上命中块正文（块至少 8 字）
    fuzzy = []
    for b, bn in zip(blocks, bns, strict=False):
        if len(bn) < 8:
            continue
        size = _match_overlap(chunk_c, bn)
        ratio = size / float(len(bn))
        if size >= 8 and ratio >= 0.75:
            fuzzy.append(box(b, "fuzzy", round(0.7 * ratio, 2)))
    if fuzzy:
        return done("fuzzy", fuzzy[:max(1, int(max_boxes))])
    return result


# =========================================================================
# M2 原页渲染缓存（pypdfium2，按档位分文件、原子落盘、按需打开 PDF）
# =========================================================================

class PageImageCache:
    """原页 PNG 缓存：`<cache_dir>/<doc_id>/page_0012@2.0.png`。

    - `render()` 首次渲染后落盘，之后直接返回缓存路径；
    - 文件名带缩放档位（见 SCALE_BUCKETS），不同缩放互不覆盖；
    - 先写 `.tmp` 再 `os.replace`，半截文件不会被当成缓存；
    - `close()` 释放 PDF 句柄（Windows 上不释放会锁住临时文件/原文件）。
    """

    def __init__(self, cache_dir: str) -> None:
        self.cache_dir = cache_dir
        self._docs: Dict[str, Any] = {}

    def path_for(self, doc_id: str, page: int, scale: float = 2.0) -> str:
        # doc_id 净化：只允许安全字符且不得是 ./..；其余（含路径分隔符）用哈希代替，
        # 防止恶意/错误的 doc_id 把缓存写到 cache_dir 之外。
        raw = str(doc_id or "")
        safe = raw if (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", raw)
                       and ".." not in raw) else ""
        if not safe:
            safe = "doc-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return os.path.join(self.cache_dir, safe,
                            "page_%04d@%.1f.png" % (int(page), snap_scale(scale)))

    def has(self, doc_id: str, page: int, scale: float = 2.0) -> bool:
        path = self.path_for(doc_id, page, scale)
        try:
            return os.path.isfile(path) and os.path.getsize(path) > 0
        except OSError:
            return False

    def render(self, pdf_path: str, doc_id: str, page: int, scale: float = 2.0) -> str:
        """渲染（或取缓存）第 page 页（1 起），返回 PNG 路径。缺 pypdfium2 等会抛异常。"""
        page = int(page)
        if page < 1:
            raise ValueError("页码从 1 开始：%r" % (page,))
        scale = snap_scale(scale)
        path = self.path_for(doc_id, page, scale)
        if self.has(doc_id, page, scale):
            return path
        import pypdfium2 as pdfium  # 惰性导入：引擎/测试不必依赖渲染库
        key = os.path.abspath(pdf_path)
        doc = self._docs.get(key)
        if doc is None:
            doc = pdfium.PdfDocument(key)
            self._docs[key] = doc
        total = len(doc)
        if page > total:
            raise IndexError("页码超出范围：%d（共 %d 页）" % (page, total))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        import fsutil
        tmp = fsutil.unique_tmp_path(path)
        try:
            image = doc[page - 1].render(scale=scale).to_pil()
            image.save(tmp, "PNG")
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return path

    def close(self) -> None:
        for doc in list(self._docs.values()):
            try:
                doc.close()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
        self._docs.clear()


# =========================================================================
# CLI（调试 / 自测用；正式入口是 quickfind_qt.py）
# =========================================================================

def _fmt_build(stats: Dict[str, Any]) -> str:
    if stats.get("skipped"):
        return "跳过（已入库）：《%s》 %d 块 · %d 页" % (
            stats.get("title") or stats["doc_id"], stats.get("chunks", 0), stats.get("pages", 0))
    return "入库《%s》 %d 块（%s） · %d 页 · 切块 %.3fs + 写库 %.3fs = %.3fs · 库 %.1f KB" % (
        stats.get("title") or stats["doc_id"], stats.get("chunks", 0),
        " / ".join("%s %d" % (_KIND_LABELS.get(k, k), v) for k, v in sorted(stats.get("by_kind", {}).items())),
        stats.get("pages", 0), stats.get("chunk_seconds", 0), stats.get("index_seconds", 0),
        stats.get("build_seconds", 0), stats.get("db_bytes", 0) / 1024.0)


def _default_root_for(srcs: List[str], db: str) -> str:
    """库在 `<根>/速查/索引.sqlite` 时取根目录；否则取源文件所在目录。"""
    db_dir = os.path.dirname(os.path.abspath(db))
    if os.path.basename(db_dir) == INDEX_DIR_NAME:
        return os.path.dirname(db_dir)
    return os.path.dirname(os.path.abspath(srcs[0]))


def cmd_build(args: argparse.Namespace) -> int:
    ok = 0
    root = args.root or _default_root_for(args.sources, args.db)
    for src in args.sources:
        if src.lower().endswith(".pdf"):
            # M2：PDF 走冷启动取稿链（校正稿 > 解析稿 > 现场 OCR）
            res = ingest_pdf(src, root, db_path=args.db, out_dir=(args.out or None),
                             tier=args.tier, force=args.force)
            if res.get("status") == "ready":
                print("入库《%s》 %d 块 · %d 页 · 稿源 %s%s" % (
                    res.get("title") or res.get("doc_id") or "", res.get("chunks", 0),
                    res.get("pages", 0), MD_SOURCE_LABELS.get(res.get("source", ""), res.get("source", "")),
                    "（已入库，跳过）" if res.get("skipped") else ""))
                ok += 1
            else:
                print("入库失败：%s（%s）" % (os.path.basename(src), res.get("error", "")), file=sys.stderr)
            continue
        pdf = args.pdf if (args.pdf and len(args.sources) == 1) else None
        stats = index_document(args.db, src, pdf_path=pdf, doc_id=(args.id if len(args.sources) == 1 else None),
                               title=(args.title if len(args.sources) == 1 else None),
                               source=args.source, force=args.force)
        print(_fmt_build(stats))
        ok += 1
    return 0 if ok == len(args.sources) else 2


def cmd_info(args: argparse.Namespace) -> int:
    info = index_info(args.db)
    meta = info["meta"]
    print("索引库：%s（%.1f KB）" % (info["db_path"], info["db_bytes"] / 1024.0))
    print("版本：schema=%s chunker=%s tokenizer=%s" % (
        meta.get("schema_version", ""), meta.get("chunker_version", ""), meta.get("tokenizer", "")))
    print("卷 %d 份 · 块 %d（%s）" % (
        len(info["docs"]), info["chunks"],
        " / ".join("%s %d" % (_KIND_LABELS.get(k, k), v) for k, v in info["by_kind"].items())))
    for d in info["docs"]:
        print("  - %s  《%s》 %d 页 %d 块 [%s] %s" % (
            d["doc_id"], d["title"] or "", d["pages"] or 0, d["n_chunks"] or 0,
            d["md_source"] or "", d["rel_path"] or ""))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    con = open_index(args.db)
    try:
        res = search(con, args.query, limit=args.k, doc_ids=args.doc, kinds=args.kinds,
                     page_min=args.page_min, page_max=args.page_max, sort=args.sort)
    finally:
        con.close()
    if args.json:
        print(json.dumps({
            "query": res.query, "mode": res.mode, "total": res.total, "elapsed_ms": res.elapsed_ms,
            "hits": [{"chunk_id": h.chunk_id, "doc_id": h.doc_id, "doc_name": h.doc_name or h.doc_title,
                      "rel_path": h.rel_path, "page": h.page, "page_end": h.page_end, "kind": h.kind,
                      "seq": h.seq, "text": h.text, "score": round(h.score, 6)} for h in res.hits],
        }, ensure_ascii=False, indent=2))
        return 0
    if not res.hits:
        print("未命中（%s）：%s" % (res.mode, res.query))
        return 1
    print("命中 %d 条（显示 %d，%s，%.2f ms）：%s" % (
        res.total, len(res.hits), "全部词" if res.mode == "and" else "部分匹配", res.elapsed_ms, res.query))
    for i, h in enumerate(res.hits, 1):
        page = "P%d" % h.page if h.page == h.page_end else "P%d-%d" % (h.page, h.page_end)
        print("[%d] 《%s》 %s · %s · %s" % (i, h.doc_name or h.doc_title, page,
                                             _KIND_LABELS.get(h.kind, h.kind), h.chunk_id))
        print("    " + h.short(90))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="quickfind", description="卷宗速查引擎（M2：取稿 + 索引 + 检索 + 定位，无界面）")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="把 Markdown 稿或 PDF 入库（可多份；PDF 走取稿链，缺稿时现场 OCR）")
    b.add_argument("db")
    b.add_argument("sources", nargs="+")
    b.add_argument("--pdf", default="", help="对应的原 PDF（只给一卷 Markdown 时生效，用于记 sha 与过期检查）")
    b.add_argument("--id", default="", help="指定 doc_id（只给一卷 Markdown 时生效）")
    b.add_argument("--title", default="", help="指定卷名（只给一卷 Markdown 时生效）")
    b.add_argument("--source", default="md", help="稿源标记（Markdown 入库时用）：md / ocr / parsed / corrected")
    b.add_argument("--root", default="", help="卷宗根目录（PDF 入库时用；默认从库路径或 PDF 位置推断）")
    b.add_argument("--out", default="", help="固定输出目录（output\\*.md 所在目录；可选）")
    b.add_argument("--tier", default="basic", help="现场 OCR 档位：basic（默认）/ standard")
    b.add_argument("--force", action="store_true", help="已入库也重建这一卷")
    b.set_defaults(func=cmd_build)

    i = sub.add_parser("info", help="库概况")
    i.add_argument("db")
    i.set_defaults(func=cmd_info)

    s = sub.add_parser("search", help="检索")
    s.add_argument("db")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=10)
    s.add_argument("--doc", action="append", default=None, help="限定卷（可多次）")
    s.add_argument("--kinds", default="", help="限定类型：para,qa,table_row")
    s.add_argument("--page-min", type=int, default=None)
    s.add_argument("--page-max", type=int, default=None)
    s.add_argument("--sort", choices=["relevance", "page"], default="relevance")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_search)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "kinds", "") and isinstance(args.kinds, str):
        args.kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
