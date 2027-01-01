# -*- coding: utf-8 -*-
"""OCR 坐标层：读取 MinerU 中间结果的块级 bbox，把校阅元素对到原页位置。

数据来源（MinerU 4.5.x 本地引擎落盘，只读）：
    home/doclib/parsed/<sha256[:2]>/<sha256>/<tier>/<page_range>_<ts>.json

该 JSON 每页 ``blocks`` 带 0–1 归一化 bbox（左上原点），页尺寸在
``extensions.docvortex_layout.pages`` 的 ``width_pt`` / ``height_pt``。

边界：
- 只读解析产物和校阅原稿，不写回任何内容；
- 对齐采用「页内顺序 + 归一化文本包含」的贪心匹配，命中返回块级 bbox，
  对不上返回 None（界面优雅降级，不画猜的框）；
- 只有块级坐标；MinerU 4.5.3 的中间 JSON 不含字符置信度，也不含行级 bbox。
"""
from __future__ import annotations

import glob
import hashlib
import html
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

BBox = Tuple[float, float, float, float]

#: 归一化文本时剥掉的 markdown / 表格结构符号（两侧文本同样处理）
_STRUCTURAL = re.compile(r"[\s|#*`~_>\[\]()!\\-]+")
_TAG = re.compile(r"<[^>]+>")

#: 不作为对齐候选的块类型（图片块没有可校阅文字，且 bbox 常与正文重叠）
_NON_TEXT_KINDS = {"image"}


def normalize_text(text: str) -> str:
    """把 md 元素 / 解析块文本归一成可比较的字符流。

    去 HTML 标签、反转义、去 markdown 结构符号与空白。两侧用同一规则，
    所以「| 1 | 张三 |」与「<td>1</td><td>张三</td>」归一后可直接比较。
    """
    if not text:
        return ""
    text = _TAG.sub("", text)
    text = html.unescape(text).replace("**", "")
    return _STRUCTURAL.sub("", text)


def _block_text(block: Dict[str, Any]) -> str:
    """解析块 content 列表里的文字拼接（表格块是 HTML 串）。"""
    parts: List[str] = []
    for item in block.get("content") or []:
        if not isinstance(item, dict):
            continue
        value = item.get("content")
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            for sub in value:
                if isinstance(sub, dict) and isinstance(sub.get("content"), str):
                    parts.append(sub["content"])
    return "".join(parts)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def default_home() -> str:
    """MinerU home 目录：统一走 paths.home_dir()（MINERU_HOME 优先）。"""
    import paths
    return paths.home_dir()


@dataclass(frozen=True)
class LayoutBlock:
    index: int
    kind: str
    bbox: Optional[BBox]
    text: str


@dataclass
class PageLayout:
    number: int
    width_pt: float
    height_pt: float
    blocks: List[LayoutBlock] = field(default_factory=list)


@dataclass(frozen=True)
class BlockMatch:
    element_id: str
    page: int
    block_index: int
    kind: str
    bbox: BBox
    score: float  # 1.0 完全一致；0.9 元素落在块内；0.85 块落在元素内


def bbox_to_pixels(bbox: BBox, image_width: int, image_height: int,
                   pad: int = 0) -> Tuple[int, int, int, int]:
    """0–1 归一化 bbox → 渲染图上的像素矩形（左上原点），外扩 pad 像素并裁到图内。"""
    x0 = int(round(bbox[0] * image_width)) - pad
    y0 = int(round(bbox[1] * image_height)) - pad
    x1 = int(round(bbox[2] * image_width)) + pad
    y1 = int(round(bbox[3] * image_height)) + pad
    x0 = max(0, min(image_width - 1, x0))
    y0 = max(0, min(image_height - 1, y0))
    x1 = max(1, min(image_width, x1))
    y1 = max(1, min(image_height, y1))
    return x0, y0, x1, y1


class LayoutDocument:
    """一本文档的块级坐标（只读）。

    ``is_full_document``：MinerU 解析结果是不是整本。**抽页解析**（只解析了
    某几页）时 MinerU 会重写 PDF、``page_idx`` 从 0 重新编号，页号不再等于
    原 PDF 页号——这种结果只能当「未知页映射」处理，绝不能按 1..k 页直接套
    到原 PDF 上（第二轮审查 P1-3：会把第 2 页的块画到第 1 页上）。
    """

    def __init__(self, pages: Dict[int, PageLayout], source_path: str = "",
                 tier: str = "", is_full_document: bool = True) -> None:
        self.pages = pages
        self.source_path = source_path
        self.tier = tier
        self.is_full_document = bool(is_full_document)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], source_path: str = "") -> "LayoutDocument":
        ext = data.get("extensions") or {}
        tier = ((ext.get("mineru") or {}).get("tier")) or ""
        # 缺字段的老结果按「整本」对待（此前行为），显式 False 才算抽页。
        full_flag = data.get("is_full_document", True)
        is_full = True if full_flag is None else bool(full_flag)
        sizes: Dict[int, Tuple[float, float]] = {}
        for item in ((ext.get("docvortex_layout") or {}).get("pages") or []):
            if isinstance(item, dict) and isinstance(item.get("page_idx"), int):
                sizes[item["page_idx"]] = (
                    float(item.get("width_pt") or 0), float(item.get("height_pt") or 0))
        pages: Dict[int, PageLayout] = {}
        for pg in data.get("pages") or []:
            if not isinstance(pg, dict):
                continue
            idx = pg.get("page_idx")
            if not isinstance(idx, int):
                continue
            w, h = sizes.get(idx, (0.0, 0.0))
            blocks: List[LayoutBlock] = []
            for pos, raw in enumerate(pg.get("blocks") or []):
                if not isinstance(raw, dict):
                    continue
                bbox = raw.get("bbox")
                clean: Optional[BBox] = None
                if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                    try:
                        vals = tuple(float(v) for v in bbox)
                        if all(0.0 <= v <= 1.0 for v in vals) and vals[2] > vals[0] and vals[3] > vals[1]:
                            clean = vals  # type: ignore[assignment]
                    except (TypeError, ValueError):
                        clean = None
                blocks.append(LayoutBlock(index=pos, kind=str(raw.get("type") or ""),
                                          bbox=clean, text=_block_text(raw)))
            pages[idx + 1] = PageLayout(number=idx + 1, width_pt=w, height_pt=h, blocks=blocks)
        return cls(pages, source_path=source_path, tier=tier,
                   is_full_document=is_full)

    @classmethod
    def from_json(cls, path: str) -> "LayoutDocument":
        with open(path, "r", encoding="utf-8") as handle:
            return cls.from_dict(json.load(handle), source_path=path)

    @classmethod
    def load_for_pdf(cls, pdf_path: str, home_dir: Optional[str] = None) -> Optional["LayoutDocument"]:
        """找不到该 PDF 的解析结果时返回 None（调用方按无坐标降级）。"""
        path = find_parse_json(pdf_path, home_dir=home_dir)
        if not path:
            return None
        try:
            return cls.from_json(path)
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def page(self, number: int) -> Optional[PageLayout]:
        return self.pages.get(number)

    def align(self, document: Any) -> Dict[str, BlockMatch]:
        """把 ReadableDocument 的元素对到页内块。

        document.pages: {页码: [element dict...]}，元素含 id/type/raw/display。
        返回 {element_id: BlockMatch}；对不上的元素不在表里，表格单元格映射到
        所在表格块。
        """
        result: Dict[str, BlockMatch] = {}
        if not self.is_full_document:
            # 抽页解析的 page_idx 已从 0 重排，按页号对齐会张冠李戴；宁可不画框。
            return result
        for page_number in sorted(document.pages):
            layout_page = self.pages.get(page_number)
            if layout_page is None:
                continue
            blocks = [b for b in layout_page.blocks
                      if b.kind not in _NON_TEXT_KINDS and b.bbox is not None]
            if not blocks:
                continue
            normed = [normalize_text(b.text) for b in blocks]
            cursor = 0
            for element in document.pages[page_number]:
                display = element.get("display") or ""
                if display.lstrip().startswith("!["):
                    continue  # markdown 图片行没有可校阅文本
                raw = element.get("raw") if element.get("type") == "table" else display
                text = normalize_text(raw or display)
                if not text:
                    continue
                chosen: Optional[Tuple[int, float]] = None
                for pos in range(cursor, len(blocks)):
                    score = _match_score(text, normed[pos])
                    if score > 0.0:
                        chosen = (pos, score)
                        break
                if chosen is None:
                    continue
                pos, score = chosen
                match = BlockMatch(element_id=element["id"], page=page_number,
                                   block_index=blocks[pos].index, kind=blocks[pos].kind,
                                   bbox=blocks[pos].bbox, score=score)  # type: ignore[arg-type]
                result[element["id"]] = match
                # 完全一致 / 块被元素覆盖：该块已消耗完；元素落在块内：指针留在该块
                cursor = pos if score == 0.9 else pos + 1
        return result


def _match_score(text: str, block_text: str) -> float:
    """归一化文本匹配分：1.0 相等；0.9 元素在块内；0.85 块在元素内；否则 0。"""
    if not text or not block_text:
        return 0.0
    if text == block_text:
        return 1.0
    if len(text) >= 3 and text in block_text:
        return 0.9
    if len(block_text) >= 3 and block_text in text:
        return 0.85
    return 0.0


def find_parse_json(pdf_path: str, home_dir: Optional[str] = None) -> Optional[str]:
    """按源文件 sha256 定位 MinerU 解析结果 JSON；没有则返回 None。

    只认**整本解析**结果（``is_full_document`` 为真）：抽页解析的 ``page_idx``
    被 MinerU 重排过，按页号套到原 PDF 上会错位（第二轮审查 P1-3）。
    同一份文件有多份整本结果时取时间戳最新的，避免旧结果盖过新结果。
    """
    home = home_dir or default_home()
    try:
        digest = sha256_file(pdf_path)
    except OSError:
        return None
    root = os.path.join(home, "doclib", "parsed", digest[:2], digest)
    candidates = glob.glob(os.path.join(root, "*", "*.json"))
    if not candidates:
        return None

    ranked: List[Tuple[int, str]] = []
    for path in candidates:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        flag = data.get("is_full_document", True)
        if flag is False:
            continue
        match = re.search(r"_(\d+)\.json$", os.path.basename(path))
        stamp = int(match.group(1)) if match else int(os.path.getmtime(path) * 1000)
        ranked.append((stamp, path))
    if not ranked:
        return None
    return max(ranked)[1]
