# -*- coding: utf-8 -*-
"""独立 OCR 图文校阅：原稿不可变、稳定块 ID、修订日志与异常队列。"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import threading
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List

import secure_store
import fsutil

PAGE_RE = re.compile(r"<!--\s*page\s+(\d+)\s+of\s+(\d+)\s*-->")


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic(path: str, text: str) -> None:
    fsutil.atomic_write_text(path, text, encoding="utf-8", newline="")


@dataclass
class OcrBlock:
    block_id: str
    page: int
    ordinal: int
    line_index: int
    text: str


@dataclass
class OcrPage:
    number: int
    marker: str
    body: str
    blocks: List[OcrBlock]


class OcrDocument:
    def __init__(self, raw_text: str) -> None:
        self.raw_text = raw_text
        self.sha256 = _sha(raw_text)
        self.prefix = ""
        self.pages: List[OcrPage] = []
        self.block_map: Dict[str, OcrBlock] = {}
        self._parse()

    def _parse(self) -> None:
        matches = list(PAGE_RE.finditer(self.raw_text))
        if not matches:
            raise ValueError("OCR Markdown 缺少 page 标记")
        self.prefix = self.raw_text[:matches[0].start()]
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(self.raw_text)
            body = self.raw_text[match.end():end]
            lines = body.split("\n")
            blocks = []
            for line_index, line in enumerate(lines):
                if not line.strip():
                    continue
                ordinal = len(blocks)
                block = OcrBlock("p%04d-b%04d" % (int(match.group(1)), ordinal),
                                 int(match.group(1)), ordinal, line_index, line)
                blocks.append(block)
                self.block_map[block.block_id] = block
            if not blocks:
                block = OcrBlock("p%04d-b0000" % int(match.group(1)), int(match.group(1)),
                                 0, 0, "")
                blocks.append(block)
                self.block_map[block.block_id] = block
            self.pages.append(OcrPage(int(match.group(1)), match.group(0), body, blocks))

    def page(self, number: int) -> OcrPage:
        return next(page for page in self.pages if page.number == number)

    def corrected_text(self, decisions: Dict[str, Dict[str, Any]]) -> str:
        parts = [self.prefix]
        for page in self.pages:
            lines = page.body.split("\n")
            for block in page.blocks:
                decision = decisions.get(block.block_id)
                if decision and decision.get("status") == "corrected":
                    lines[block.line_index] = decision.get("corrected") or ""
            parts.append(page.marker + "\n".join(lines))
        return "".join(parts)


class OcrAnomalyDetector:
    def detect(self, document: OcrDocument) -> List[Dict[str, Any]]:
        lengths = [len(re.sub(r"\s+", "", page.body)) for page in document.pages]
        ordered = sorted(lengths)
        median = ordered[len(ordered) // 2] if ordered else 0
        items: Dict[str, Dict[str, Any]] = {}

        def add(page: OcrPage, block: OcrBlock, rule: str, severity: str, reason: str) -> None:
            item = items.setdefault(block.block_id, {
                "anomaly_id": block.block_id, "block_id": block.block_id,
                "page": page.number, "rules": [], "reasons": [],
                "severity": "low", "excerpt": block.text[:160],
                "status": "pending",
            })
            if rule not in item["rules"]:
                item["rules"].append(rule)
                item["reasons"].append(reason)
            rank = {"low": 0, "medium": 1, "high": 2}
            if rank[severity] > rank[item["severity"]]:
                item["severity"] = severity

        for page in document.pages:
            first = page.blocks[0]
            compact_len = len(re.sub(r"\s+", "", page.body))
            if compact_len < 20:
                add(page, first, "page_low_text", "high", "页面有效文字少于20字，可能漏识别或空白页")
            elif median > 80 and compact_len > max(700, median * 2.5):
                add(page, first, "page_dense", "medium", "页面文字量显著高于全卷中位数，可能图层重复")
            for block in page.blocks:
                text = block.text
                if "�" in text:
                    add(page, block, "replacement_char", "high", "存在Unicode替换字符")
                if re.search(r"勿有限公司|有公司", text):
                    add(page, block, "damaged_org_suffix", "high", "公司后缀疑似OCR破损")
                if re.search(r"\.{3,}|_{4,}|\\_{2,}", text):
                    add(page, block, "abnormal_punctuation", "medium", "存在异常连续标点或转义")
                if len(text) > 500:
                    add(page, block, "long_block", "medium", "文本块超过500字，可能表格或阅读顺序异常")
                if text.count("<table") != text.count("</table>") or text.count("<tr") != text.count("</tr>"):
                    add(page, block, "html_structure", "high", "HTML表格标签数量不配对")
        return sorted(items.values(), key=lambda x: (x["page"], x["block_id"]))


class OcrReviewController:
    def __init__(self, document: OcrDocument, store_path: str = "") -> None:
        self.document = document
        self.store_path = store_path
        self.anomalies = OcrAnomalyDetector().detect(document)
        self.decisions: Dict[str, Dict[str, Any]] = {}
        self.events_path = os.path.join(os.path.dirname(store_path), "events.jsonl") if store_path else ""
        self._load()

    def _record(self, event: str, **data: Any) -> None:
        """校阅事件日志：DPAPI 保护落盘，且写日志失败绝不影响已完成的 decide/save。"""
        if not self.events_path:
            return
        try:
            row = {"timestamp": _now(), "event": event, **data}
            secure_store.append_text(
                self.events_path, json.dumps(row, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
            pass

    def _load(self) -> None:
        if not self.store_path or not os.path.isfile(self.store_path):
            return
        data = secure_store.read_json(self.store_path)
        if data.get("source_sha256") != self.document.sha256:
            raise ValueError("校阅记录对应的OCR原稿哈希不一致")
        decisions = data.get("decisions") or {}
        for block_id, decision in decisions.items():
            block = self.document.block_map.get(block_id)
            if block is None or decision.get("original") != block.text:
                raise ValueError("校阅记录块已失效: " + block_id)
        self.decisions = decisions

    def save(self) -> None:
        if not self.store_path:
            return
        secure_store.write_text(self.store_path, json.dumps({
            "version": 1, "source_sha256": self.document.sha256,
            "decisions": self.decisions,
        }, ensure_ascii=False, indent=2))

    def decide(self, block_id: str, status: str, corrected: str = "", note: str = "") -> Dict[str, Any]:
        block = self.document.block_map[block_id]
        if status not in ("accepted", "corrected", "illegible"):
            raise ValueError("未知校阅状态")
        if status == "corrected" and corrected == block.text:
            status = "accepted"
        decision = {
            "original": block.text,
            "corrected": block.text if status != "corrected" else corrected,
            "status": status, "note": note, "updated_at": _now(),
        }
        self.decisions[block_id] = decision
        self.save()
        self._record("block_decision", block_id=block_id, page=block.page,
                     status=status, original_chars=len(block.text),
                     corrected_chars=len(decision["corrected"]))
        return decision

    def clear(self, block_id: str) -> None:
        self.decisions.pop(block_id, None)
        self.save()
        self._record("block_decision_cleared", block_id=block_id)

    def review_items(self) -> List[Dict[str, Any]]:
        anomaly_map = {item["block_id"]: dict(item) for item in self.anomalies}
        for block_id, decision in self.decisions.items():
            block = self.document.block_map[block_id]
            item = anomaly_map.get(block_id) or {
                "anomaly_id": block_id, "block_id": block_id, "page": block.page,
                "rules": ["manual"], "reasons": ["人工加入校阅"], "severity": "low",
                "excerpt": block.text[:160],
            }
            item["status"] = decision["status"]
            anomaly_map[block_id] = item
        for item in anomaly_map.values():
            item.setdefault("status", "pending")
        return sorted(anomaly_map.values(), key=lambda x: (
            x["status"] != "pending", x["page"], x["block_id"]))

    def stats(self) -> Dict[str, Any]:
        statuses = Counter(d["status"] for d in self.decisions.values())
        reviewed_anomalies = sum(1 for a in self.anomalies if a["block_id"] in self.decisions)
        change_ratio = []
        for decision in self.decisions.values():
            if decision["status"] == "corrected":
                change_ratio.append(1 - difflib.SequenceMatcher(
                    None, decision["original"], decision["corrected"]).ratio())
        return {
            "pages": len(self.document.pages), "blocks": len(self.document.block_map),
            "anomalies": len(self.anomalies), "pending_anomalies": len(self.anomalies) - reviewed_anomalies,
            "reviewed_anomalies": reviewed_anomalies,
            "anomaly_review_coverage": reviewed_anomalies / len(self.anomalies) if self.anomalies else 1.0,
            "decisions": len(self.decisions), "accepted": statuses.get("accepted", 0),
            "corrected": statuses.get("corrected", 0), "illegible": statuses.get("illegible", 0),
            "mean_corrected_block_change_ratio": sum(change_ratio) / len(change_ratio) if change_ratio else 0.0,
        }

    def export(self, outdir: str) -> Dict[str, Any]:
        os.makedirs(outdir, exist_ok=True)
        corrected = self.document.corrected_text(self.decisions)
        main_path = os.path.join(outdir, "OCR校正稿.md")
        report_path = os.path.join(outdir, "OCR校阅报告.json")
        record_path = os.path.join(outdir, "OCR校阅记录.json")
        _atomic(main_path, corrected)
        secure_store.write_text(record_path, json.dumps({
            "source_sha256": self.document.sha256, "decisions": self.decisions,
        }, ensure_ascii=False, indent=2))
        report = {
            "created_at": _now(), "source_sha256": self.document.sha256,
            "output_sha256": _sha(corrected), **self.stats(),
            "note": "统计反映校阅覆盖和修订幅度，不代表未校阅文本绝对准确",
        }
        secure_store.write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2))
        self._record("exported", outdir=outdir, output_sha256=report["output_sha256"])
        return {"main": main_path, "record": record_path, "report": report_path, **report}


class PdfPageRenderer:
    """原页 → PNG 缓存渲染器（线程安全）。

    pypdfium2 的 PdfDocument 不是线程安全的，而 Qt 校阅台里「质量线索」在后台
    线程渲染、主线程同时翻页/缩放也会渲染同一份文档 —— 用一把锁把渲染串行化
    （第二轮审查：质量线索 worker 与主线程共用渲染器）。缓存命中不需要锁。
    """

    def __init__(self, pdf_path: str, cache_dir: str) -> None:
        self.pdf_path = pdf_path
        self.cache_dir = cache_dir
        self.doc = None
        self._lock = threading.Lock()
        os.makedirs(cache_dir, exist_ok=True)
        try:
            import page_cache
            page_cache.clean([cache_dir], days=page_cache.DEFAULT_DAYS)
        except (ImportError, OSError):  # 兜底：非关键失败忽略
            pass

    def render(self, page_number: int, scale: float = 1.4) -> str:
        path = os.path.join(self.cache_dir, "page_%04d.png" % page_number)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        with self._lock:
            # 二次检查：等锁期间另一线程可能已经把同一页渲染好了
            if os.path.isfile(path) and os.path.getsize(path) > 0:
                return path
            if self.doc is None:
                import pypdfium2 as pdfium
                self.doc = pdfium.PdfDocument(self.pdf_path)
            image = self.doc[page_number - 1].render(scale=scale).to_pil()
            # 先写唯一临时文件再原子替换：崩溃/磁盘满不会留下被当作有效缓存的半截 PNG
            tmp = fsutil.unique_tmp_path(path)
            try:
                image.save(tmp, "PNG")
                os.replace(tmp, path)
            except Exception:  # 兜底：清理临时文件后原样重抛（catch-all 才清得干净）
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise
        return path

    def close(self) -> None:
        """关闭文档句柄（与后台渲染串行，避免渲染中途被关）。"""
        with self._lock:
            if self.doc is not None:
                try:
                    self.doc.close()
                except Exception:  # 兜底：关闭/清理失败不阻断主流程
                    pass
                self.doc = None
