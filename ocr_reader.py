# -*- coding: utf-8 -*-
"""OCR 校阅 v2：连续可读页面、结构化表格、源码永不进入校阅框。"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
from collections import Counter
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from ocr_review import OcrDocument
import fsutil
import secure_store


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic(path: str, text: str) -> None:
    fsutil.atomic_write_text(path, text, encoding="utf-8", newline="")


def _clean(raw: str) -> str:
    text = re.sub(r"<[^>]+>", "", raw)
    text = html.unescape(text).replace("**", "")
    return re.sub(r"\s+", " ", text).strip()


def _cell_lines(raw: str) -> str:
    """表格单元格 raw HTML → 多行纯文本（保留 <br>/段落换行，供带框文书按正文显示与导出）。"""
    text = str(raw or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(?:p|div|li)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("**", "")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def is_pseudo_table(table: Dict[str, Any]) -> bool:
    """是不是被误识别成表格的「带框文书 / 单列文本」。

    真实表格至少要有同一行里并排的多列内容；拘留证、拘留通知书这类外框加一条
    竖线的版式常被解析成 2 列但整列为空，或每行只有一格文字排在两列里。
    判定（刻意保守，正常多列表单如提讯提押证不会被误判）：
      · 有文字的有效列 <= 1；或
      · 没有任何一行同时出现 2 个及以上非空单元格（只是文字换列，不是网格）。
    """
    cells = table.get("cells") or []
    if not cells:
        return False
    cols = set()
    row_nonempty: Dict[int, int] = {}
    for cell in cells:
        if _cell_lines(cell.get("raw") if cell.get("raw") is not None
                       else (cell.get("display") or "")):
            cols.add(cell.get("column"))
            r = int(cell.get("row") or 0)
            row_nonempty[r] = row_nonempty.get(r, 0) + 1
    if len(cols) <= 1:
        return True
    return max(row_nonempty.values(), default=0) <= 1


def table_flat_text(table: Dict[str, Any], decisions: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    """把伪表格按行序压平成正文文本（应用校阅决定后的内容）。"""
    rows: Dict[int, List[Dict[str, Any]]] = {}
    for cell in table.get("cells") or []:
        rows.setdefault(int(cell.get("row") or 0), []).append(cell)
    lines: List[str] = []
    for row in sorted(rows):
        parts: List[str] = []
        for cell in sorted(rows[row], key=lambda c: int(c.get("column") or 0)):
            decision = (decisions or {}).get(cell.get("id") or "")
            if cell.get("meta"):
                text = _cell_lines(cell.get("raw") or "")
            elif decision and decision.get("status") == "corrected":
                text = str(decision.get("corrected") or "").strip()
            else:
                text = _cell_lines(cell.get("raw") or "")
            if text:
                parts.append(text)
        if parts:
            lines.append(" ".join(parts))
    return "\n".join(lines)


#: 格式/系统信息（只读提示，不参与校阅修改）
META_LABELS = {
    "image_block": "图像块占位",
    "seal": "印章标记",
    "image_note": "图像说明",
}

_IMAGE_BLOCK_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")
_SEAL_RE = re.compile(r"^seal\s*$", re.I)
_IMAGE_NOTE_PATTERNS = (
    re.compile(r"^the image (?:provided|shown|above)?\s*(?:is|appears|does not|contains|shows)\b", re.I),
    re.compile(r"^this image\b", re.I),
    re.compile(r"\bno ocr output can be generated\b", re.I),
    re.compile(r"\bdoes not contain any text\b", re.I),
)


def classify_meta(text: str) -> Optional[str]:
    """识别 MinerU 输出的格式/系统信息（只作提示，不拿来校阅修改）。

    覆盖真实卷宗里见到的几类：
      · 图像占位：`![Image block](doc:.../page:8/block:2)`；
      · 印章标记：单独一行 `seal`；
      · 模型对纯图片/二维码页生成的英文图像说明/拒识文本（如
        “The image provided is a QR code … no OCR output can be generated.”）。
    只匹配很明确的形态，不靠“是英文”这种宽泛条件误伤正常正文。
    """
    s = str(text or "").strip()
    if not s:
        return None
    if _IMAGE_BLOCK_RE.match(s):
        return "image_block"
    if _SEAL_RE.match(s):
        return "seal"
    for pattern in _IMAGE_NOTE_PATTERNS:
        if pattern.search(s):
            return "image_note"
    return None


class _TableParser(HTMLParser):
    """用 HTML 解析器解析页面里的表格，替代正则硬切。

    正则 `<table>.*?</table>` 遇到嵌套表格会在内层闭合处截断；缺闭合标签时表头/表尾
    也会错位。这里按标签栈收集最外层表格：
      · 嵌套表格整段留在外层单元格的 raw 里（不把内层行当成外层行，不猜合并格）；
      · colspan / rowspan 只记录在单元格元数据里，不复制文本去填满被合并的格子；
      · 标签截断/错配/单元格在 <tr> 外 → damaged=True 并记 notes（不硬猜结构）；
      · 单元格 raw/start/end 仍是原 page body 的内层字符偏移（与既有替换逻辑兼容）。
    """

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=False)
        self.text = text
        self._line_starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                self._line_starts.append(i + 1)
        self._stack: List[Dict[str, Any]] = []
        self.tables: List[Dict[str, Any]] = []

    def _pos(self) -> int:
        line, col = self.getpos()
        base = self._line_starts[line - 1] if 0 < line <= len(self._line_starts) else 0
        return max(0, min(len(self.text), base + col))

    def _after_tag(self) -> int:
        gt = self.text.find(">", self._pos())
        return gt + 1 if gt >= 0 else self._pos()

    @staticmethod
    def _span(value: Any) -> int:
        try:
            n = int(str(value).strip())
            return n if n > 1 else 1
        except (ValueError, TypeError):  # 兜底：失败时走默认分支（返回/继续）
            return 1

    def _close_cell(self, st: Dict[str, Any], pos: int) -> None:
        cell = st.get("cur_cell")
        if not cell:
            return
        st["cur_cell"] = None
        start = cell.pop("content_start", pos)
        start = max(0, min(start, pos))
        raw = self.text[start:pos]
        cell["start"] = start
        cell["end"] = pos
        cell["raw"] = raw
        cell["display"] = _clean(raw)
        st["cur_row"].append(cell)

    def _finish_row(self, st: Dict[str, Any]) -> None:
        row = st.get("cur_row")
        if row:
            st["rows"].append(row)
        st["cur_row"] = None

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = (tag or "").lower()
        if tag == "table":
            if self._stack:
                outer = self._stack[-1]
                outer["complex"] = True
                outer["nested"] = True
            self._stack.append({
                "start": self._pos(), "end": None, "rows": [], "cur_row": None,
                "cur_cell": None, "row_seq": 0, "damaged": False, "complex": False,
                "nested": False, "notes": [], "closed": False,
            })
            return
        if not self._stack:
            return
        st = self._stack[-1]
        if len(self._stack) > 1:
            return                     # 内层表格结构不参与外层行/列统计
        pos = self._pos()
        if tag == "tr":
            self._close_cell(st, pos)
            self._finish_row(st)
            st["row_seq"] += 1
            st["cur_row"] = []
        elif tag in ("td", "th"):
            if st.get("cur_row") is None:
                st["damaged"] = True
                st["notes"].append("单元格出现在 <tr> 之外")
                st["row_seq"] += 1
                st["cur_row"] = []
            self._close_cell(st, pos)
            attrs_d = {str(k).lower(): v for k, v in (attrs or [])}
            colspan = self._span(attrs_d.get("colspan"))
            rowspan = self._span(attrs_d.get("rowspan"))
            if colspan > 1 or rowspan > 1:
                st["complex"] = True
            cell = {
                "row": st["row_seq"], "column": len(st["cur_row"]) + 1,
                "start": pos, "end": pos, "raw": "", "display": "",
                "colspan": colspan, "rowspan": rowspan,
                "content_start": self._after_tag(),
            }
            st["cur_cell"] = cell

    def handle_endtag(self, tag: str) -> None:
        tag = (tag or "").lower()
        if not self._stack:
            return
        if tag == "table":
            st = self._stack[-1]
            pos = self._pos()
            if len(self._stack) == 1:
                self._close_cell(st, pos)
                self._finish_row(st)
            st["end"] = self._after_tag()
            st["closed"] = True
            self._stack.pop()
            if not self._stack:
                self.tables.append(self._finalize(st))
            return
        if len(self._stack) > 1:
            return
        st = self._stack[-1]
        pos = self._pos()
        if tag == "tr":
            self._close_cell(st, pos)
            self._finish_row(st)
        elif tag in ("td", "th"):
            self._close_cell(st, pos)

    def close(self) -> None:
        super().close()
        # 文件结束时仍开着的表格：标记 damaged，按剩余文本收口
        while self._stack:
            st = self._stack.pop()
            if not st.get("closed"):
                st["damaged"] = True
                st["notes"].append("表格未闭合（缺少 </table>）")
                st["end"] = len(self.text)
                self._close_cell(st, len(self.text))
                self._finish_row(st)
                if not self._stack:
                    self.tables.append(self._finalize(st))

    def _finalize(self, st: Dict[str, Any]) -> Dict[str, Any]:
        raw = self.text[st["start"]:st["end"] if st["end"] is not None else len(self.text)]
        return {
            "start": st["start"], "end": st["end"] if st["end"] is not None else len(self.text),
            "rows": st["row_seq"], "cells": [c for row in st["rows"] for c in row],
            "raw": raw, "damaged": st["damaged"], "complex": st["complex"],
            "nested": st["nested"], "notes": list(st["notes"]),
        }


def parse_tables(body: str) -> List[Dict[str, Any]]:
    """解析一段锁定页面正文里的全部最外层表格（供测试与页面解析共用）。"""
    parser = _TableParser(body)
    parser.feed(body)
    parser.close()
    return parser.tables


def _qnorm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def quality_hints_for_page(elements, ocr_lines, low_score: float = 0.82,
                           mismatch_sim: float = 0.55) -> Dict[str, Dict[str, Any]]:
    """低置信线索：把校阅元素与独立 OCR（PP-OCRv6 行级 text/score）对照。

    只给「优先看这里」的提示，不改字、不替人做决定。双读各自独立的证据：
      · low_ocr_score：独立 OCR 这一行置信度低（< low_score）；
      · dual_mismatch：独立 OCR 置信度高、但文字与校阅稿差异大（相似度 < mismatch_sim）→ high；
      · ocr_missing：本页独立 OCR 找不到能与该项对上的行（可能漏识别/错位）。
    返回 {element_id: {flags, level, score, similarity, reasons}}。
    """
    from difflib import SequenceMatcher
    lines = []
    for item in ocr_lines or []:
        if isinstance(item, dict):
            text = str(item.get("text") or "")
            score = item.get("score", item.get("conf", 0.0))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            text, score = str(item[0] or ""), item[1]
        else:
            continue
        tn = _qnorm(text)
        if not tn:
            continue
        try:
            sc = float(score)
        except (ValueError, TypeError):  # 兜底：异常降级，继续后续流程
            sc = 0.0
        lines.append((tn, sc))
    hints: Dict[str, Dict[str, Any]] = {}
    if not lines:
        return hints
    for element in elements or []:
        eid = element.get("id")
        if not eid:
            continue
        en = _qnorm(element.get("display") or element.get("raw") or "")
        if not en:
            continue
        best = None
        for tn, sc in lines:
            if tn == en:
                sim = 1.0
            elif len(en) >= 4 and (tn in en or en in tn):
                short, long_ = (tn, en) if len(tn) < len(en) else (en, tn)
                sim = max(0.75, len(short) / max(1, len(long_)))
            else:
                sim = SequenceMatcher(None, en, tn).ratio()
            if best is None or sim > best[0] + 1e-9 or (abs(sim - best[0]) < 1e-9 and sc < best[1]):
                best = (sim, sc, tn)
        if best is None or best[0] < 0.45:
            hints[eid] = {
                "flags": ["ocr_missing"], "level": "low", "score": None,
                "similarity": round(best[0], 3) if best else 0.0,
                "reasons": ["独立 OCR 未对应该项文字，可能漏识别或错位"],
            }
            continue
        sim, score, _tn = best
        flags: List[str] = []
        reasons: List[str] = []
        level = "low"
        if score < low_score:
            flags.append("low_ocr_score")
            reasons.append("OCR 行置信度偏低（%.2f）" % score)
        if score >= low_score and sim < mismatch_sim:
            flags.append("dual_mismatch")
            level = "high"
            reasons.append("独立 OCR 置信度较高但与校阅稿差异较大（相似度 %.2f），建议对照原页" % sim)
        if flags:
            hints[eid] = {"flags": flags, "level": level, "score": round(score, 3),
                          "similarity": round(sim, 3), "reasons": reasons}
    return hints


def summarize_quality_hints(hints: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    vals = list((hints or {}).values())
    high = sum(1 for h in vals if h.get("level") == "high")
    return {
        "total": len(vals),
        "high": high,
        "low": len(vals) - high,
        "low_score": sum(1 for h in vals if "low_ocr_score" in (h.get("flags") or [])),
        "dual_mismatch": sum(1 for h in vals if "dual_mismatch" in (h.get("flags") or [])),
        "ocr_missing": sum(1 for h in vals if "ocr_missing" in (h.get("flags") or [])),
    }


class ReadableDocument:
    def __init__(self, raw_text: str) -> None:
        self.base = OcrDocument(raw_text)
        self.sha256 = self.base.sha256
        self.pages: Dict[int, List[Dict[str, Any]]] = {}
        self.element_map: Dict[str, Dict[str, Any]] = {}
        for page in self.base.pages:
            self._parse_page(page.number, page.body)

    def _parse_page(self, page_number: int, body: str) -> None:
        elements: List[Dict[str, Any]] = []
        # 用 HTML 解析器拿到结构校验后的表格（空表——真解析不出任何单元格——不占位，
        # 仍交给段落逻辑保留原文，不让文字凭空消失）。
        tables = [t for t in parse_tables(body) if t["cells"]]
        cursor = 0
        for table_index, parsed in enumerate(tables, 1):
            self._paragraphs(page_number, body, cursor, parsed["start"], elements)
            table_id = "p%04d-t%02d" % (page_number, table_index)
            cells = []
            for cell in parsed["cells"]:
                cell_id = "%s-r%03d-c%03d" % (table_id, cell["row"], cell["column"])
                item = {
                    "id": cell_id, "type": "cell", "page": page_number,
                    "table_id": table_id, "row": cell["row"], "column": cell["column"],
                    "start": cell["start"], "end": cell["end"],
                    "raw": cell["raw"], "display": cell["display"],
                }
                if cell.get("colspan", 1) > 1:
                    item["colspan"] = cell["colspan"]
                if cell.get("rowspan", 1) > 1:
                    item["rowspan"] = cell["rowspan"]
                meta = classify_meta(item["display"])
                if meta:
                    item["meta"] = meta
                cells.append(item)
                self.element_map[cell_id] = item
            table = {
                "id": table_id, "type": "table", "page": page_number,
                "start": parsed["start"], "end": parsed["end"],
                "raw": parsed["raw"], "cells": cells, "rows": parsed["rows"],
            }
            if parsed.get("complex"):
                table["complex"] = True
                if parsed.get("nested"):
                    table["nested"] = True
            if parsed.get("damaged"):
                table["damaged"] = True
                table["notes"] = list(parsed.get("notes") or [])
            if is_pseudo_table(table):
                table["pseudo"] = True
                for item, cell in zip(cells, parsed["cells"], strict=False):
                    lines = _cell_lines(cell.get("raw") or "")
                    if lines:
                        item["display"] = lines
            elements.append(table)
            cursor = parsed["end"]
        self._paragraphs(page_number, body, cursor, len(body), elements)
        self.pages[page_number] = elements

    def _paragraphs(self, page: int, body: str, start: int, end: int,
                    elements: List[Dict[str, Any]]) -> None:
        segment = body[start:end]
        for match in re.finditer(r"[^\n]+", segment):
            raw = match.group(0)
            display = _clean(raw)
            if not display:
                continue
            index = 1 + sum(e["type"] == "paragraph" for e in elements)
            item = {
                "id": "p%04d-x%04d" % (page, index), "type": "paragraph", "page": page,
                "start": start + match.start(), "end": start + match.end(),
                "raw": raw, "display": display,
            }
            meta = classify_meta(display)
            if meta:
                item["meta"] = meta        # 格式/系统提示：只读展示，不参与校阅
            elements.append(item)
            self.element_map[item["id"]] = item

    def anomalies(self) -> List[Dict[str, Any]]:
        """高置信异常：Unicode 替换符 / 公司后缀破损 / 表格结构异常。

        表格结构异常来自 HTML 解析器校验（不配对、截断、嵌套、合并单元格），
        只作为「优先看这里」的线索列在首个单元格上，不自动猜字、不自动改结构。
        """
        items: Dict[str, Dict[str, Any]] = {}

        def add(item: Dict[str, Any]) -> None:
            eid = item["element_id"]
            prev = items.get(eid)
            if prev is None:
                items[eid] = item
                return
            for reason in item["reasons"]:
                if reason not in prev["reasons"]:
                    prev["reasons"].append(reason)
            rank = {"low": 0, "medium": 1, "high": 2}
            if rank.get(item.get("severity"), 0) > rank.get(prev.get("severity"), 0):
                prev["severity"] = item["severity"]

        for element in self.element_map.values():
            if element.get("meta"):
                continue
            display = element["display"]
            reasons = []
            if "\ufffd" in display:
                reasons.append("存在Unicode替换字符")
            if re.search(r"勿有限公司|有公司", display):
                reasons.append("公司后缀疑似OCR破损")
            if reasons:
                add({
                    "element_id": element["id"], "page": element["page"],
                    "severity": "high", "reasons": reasons,
                    "excerpt": display[:160], "status": "pending",
                })

        for page_elements in self.pages.values():
            for element in page_elements:
                if element.get("type") != "table":
                    continue
                if not element.get("damaged") and not element.get("complex"):
                    continue
                cells = element.get("cells") or []
                if not cells:
                    continue
                reasons = []
                severity = "low"
                if element.get("damaged"):
                    severity = "high"
                    detail = "、".join(element.get("notes") or [])
                    reasons.append("表格HTML结构异常（标签不配对或截断%s）：请对照原页逐格核对，未猜测缺失结构"
                                   % ("：" + detail if detail else ""))
                if element.get("complex"):
                    nested = "嵌套表格、" if element.get("nested") else ""
                    reasons.append("复杂表格结构（%s合并单元格）：按原单元格展示，未自动展开合并格或补全内容"
                                   % nested)
                first = cells[0]
                add({
                    "element_id": first["id"], "page": element["page"],
                    "severity": severity, "reasons": reasons,
                    "excerpt": first["display"][:160], "status": "pending",
                })

        return sorted(items.values(), key=lambda x: (x["page"], x["element_id"]))

    def corrected_text(self, decisions: Dict[str, Dict[str, Any]]) -> str:
        parts = [self.base.prefix]
        for page in self.base.pages:
            body = page.body
            replacements = []
            pseudo_ids = {e["id"] for e in self.pages.get(page.number, [])
                          if e.get("type") == "table" and e.get("pseudo")}
            for element_id, decision in decisions.items():
                element = self.element_map.get(element_id)
                if not element or element["page"] != page.number:
                    continue
                if element.get("meta"):
                    continue                    # 格式/系统提示：原样保留在导出稿里，不参与修订
                if element.get("table_id") and element["table_id"] in pseudo_ids:
                    # 伪表格整块压平导出，下面统一替换；这里只校验修订原文一致
                    if decision.get("status") == "corrected" and element["raw"] != decision.get("original"):
                        raise ValueError("修订原文与源文件不一致: " + element_id)
                    continue
                if decision["status"] != "corrected":
                    continue
                if element["raw"] != decision["original"]:
                    raise ValueError("修订原文与源文件不一致: " + element_id)
                replacements.append((element["start"], element["end"],
                                     html.escape(decision["corrected"], quote=False)))
            for element in self.pages.get(page.number, []):
                if element.get("type") == "table" and element.get("pseudo"):
                    flat = table_flat_text(element, decisions)
                    replacements.append((element["start"], element["end"],
                                         html.escape(flat, quote=False)))
            for start, end, text in sorted(replacements, reverse=True):
                body = body[:start] + text + body[end:]
            parts.append(page.marker + body)
        return "".join(parts)


class ReadableReviewController:
    def __init__(self, document: ReadableDocument, store_path: str) -> None:
        self.document = document
        self.store_path = store_path
        self.anomaly_items = document.anomalies()
        self.decisions: Dict[str, Dict[str, Any]] = {}
        self.spot_check = None
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self.store_path):
            return
        data = secure_store.read_json(self.store_path)
        if data.get("source_sha256") != self.document.sha256:
            raise ValueError("OCR校阅v2记录的源稿哈希不一致")
        for element_id, decision in data.get("decisions", {}).items():
            if self.document.element_map[element_id]["raw"] != decision["original"]:
                raise ValueError("OCR校阅v2元素已失效: " + element_id)
        self.decisions = data.get("decisions", {})

    def save(self) -> None:
        secure_store.write_text(self.store_path, json.dumps({
            "version": 2, "source_sha256": self.document.sha256,
            "decisions": self.decisions,
        }, ensure_ascii=False, indent=2))

    def decide(self, element_id: str, status: str, corrected: str = "") -> None:
        element = self.document.element_map[element_id]
        if status == "corrected" and corrected == element["display"]:
            status = "accepted"
        self.decisions[element_id] = {
            "original": element["raw"], "original_display": element["display"],
            "corrected": corrected if status == "corrected" else element["display"],
            "status": status, "updated_at": _now(),
        }
        self.save()

    def clear(self, element_id: str) -> None:
        self.decisions.pop(element_id, None)
        self.save()

    def review_items(self) -> List[Dict[str, Any]]:
        items = {}
        for item in self.anomaly_items:
            element = self.document.element_map.get(item["element_id"]) or {}
            if element.get("meta"):
                continue
            items[item["element_id"]] = dict(item)
        for element_id, decision in self.decisions.items():
            element = self.document.element_map[element_id]
            if element.get("meta"):
                continue                # 旧记录里格式信息的“已接受”等不进待校阅清单
            item = items.get(element_id) or {
                "element_id": element_id, "page": element["page"], "severity": "low",
                "reasons": ["人工校阅"], "excerpt": element["display"][:160],
            }
            item["status"] = decision["status"]
            items[element_id] = item
        for item in items.values():
            item.setdefault("status", "pending")
        return sorted(items.values(), key=lambda x: (
            x["status"] != "pending", x["page"], x["element_id"]))

    def stats(self) -> Dict[str, Any]:
        meta_ids = {eid for eid, e in self.document.element_map.items() if e.get("meta")}
        real_decisions = {k: v for k, v in self.decisions.items() if k not in meta_ids}
        counts = Counter(d["status"] for d in real_decisions.values())
        reviewed = sum(item["element_id"] in real_decisions for item in self.anomaly_items)
        pseudo_tables = [e for page in self.document.pages.values() for e in page
                         if e.get("type") == "table" and e.get("pseudo")]
        pseudo_ids = {e["id"] for e in pseudo_tables}
        return {
            "pages": len(self.document.pages),
            "paragraphs": (sum(e["type"] == "paragraph" and not e.get("meta")
                               for page in self.document.pages.values() for e in page)
                           + len(pseudo_tables)),
            "tables": (sum(e["type"] == "table" for page in self.document.pages.values() for e in page)
                       - len(pseudo_tables)),
            "cells": sum(1 for e in self.document.element_map.values()
                         if e["type"] == "cell" and e.get("table_id") not in pseudo_ids
                         and not e.get("meta")),
            "meta": len(meta_ids),
            "anomalies": len(self.anomaly_items), "pending_anomalies": len(self.anomaly_items) - reviewed,
            "decisions": len(real_decisions), "accepted": counts.get("accepted", 0),
            "corrected": counts.get("corrected", 0), "illegible": counts.get("illegible", 0),
        }

    def export(self, outdir: str) -> Dict[str, Any]:
        os.makedirs(outdir, exist_ok=True)
        corrected = self.document.corrected_text(self.decisions)
        main = os.path.join(outdir, "OCR校正稿.md")
        report_path = os.path.join(outdir, "OCR校阅报告.json")
        _atomic(main, corrected)
        report = {
            "created_at": _now(), "source_sha256": self.document.sha256,
            "output_sha256": _sha(corrected), **self.stats(),
        }
        spot_check = getattr(self, "spot_check", None)
        if spot_check:
            report["spot_check"] = spot_check
        report["note"] = "仅统计校阅覆盖，不声称未校阅文本绝对准确"
        secure_store.write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2))
        secure_store.write_text(os.path.join(outdir, "OCR校阅记录.json"), json.dumps({
            "source_sha256": self.document.sha256, "decisions": self.decisions,
        }, ensure_ascii=False, indent=2))
        return {"main": main, "report": report_path, **report}
