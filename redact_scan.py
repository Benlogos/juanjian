# -*- coding: utf-8 -*-
"""扫描件坐标级打码（混合方案）：块文本检测 + 行级 OCR 定位 + 瓦片重识别。

适用对象：没有文字层（或文字层只有水印）的纯扫描 PDF。``redact_pdf`` 对这类
文件会抛 ``NoTextLayer`` 拒绝出件，本模块补上这条路：

1. **检测**（与 md 脱敏、复核导出口径一致）：读该 PDF 的 MinerU 解析结果
   （``home/doclib/parsed/<sha>/<tier>/*.json``），按页把块文本（含 HTML 表格）
   拼成全文，跑 ``desensitize_core.desensitize``，得到涉敏区间并映射回命中块。
   表格规则依赖 HTML 单元格结构，所以**不能**拿重跑 OCR 的零碎行文本做检测。
2. **定位**：用随项目分发的 PP-OCRv6 ONNX 模型（``mineru.model.ocr``，权重同
   MinerU，无需新依赖）对每页位图做行级检测 + 识别，得到行框 / 行文本；
   文本块用归一化文本对齐（SequenceMatcher）把命中区间映射到行内字符，
   表格块用命中的原文串在块内行文本中查位置。
3. **密表重识别**：块内仍有未匹配命中（最典型是字很密的小号账册表格），
   把该块区域以更高倍率切瓦片重跑 OCR，行变大后再匹配一次。
4. **兜底**：重识别后仍无法逐字定位的命中 → 整个块涂黑，并在说明文件里单列
   「整块遮盖告警」；绝不留着不盖。
5. 渲染 / 「全文 0 个可提取字符」自检 / 说明文件 复用 ``redact_pdf``。

边界：
- 字符级位置是行框内按字宽权重的估算（中文近等宽），不是字符真值坐标；
- 行框本身来自本机 OCR；与 MinerU 解析不是同一遍推理，可能有细微出入，
  对不上就落到「整块遮盖」兜底并告警。
"""
from __future__ import annotations

import bisect
import hashlib
import os
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import desensitize_core as D
import redact_pdf as R
from ocr_layout import LayoutDocument, normalize_text


class ScanOcrUnavailable(Exception):
    """OCR 引擎 / 模型不可用，或缺少该 PDF 的 MinerU 解析结果。"""


class ScanNoText(Exception):
    """整份 PDF 一页文字都没识别出来。"""


@dataclass(frozen=True)
class ScanLine:
    page: int                                  # 1 起
    bbox: Tuple[float, float, float, float]    # 页面归一化坐标（左上原点）
    text: str
    score: float = 1.0


# ------------------------------------------------------------------ 引擎与缓存

_ENGINE = None
#: OCR 行/页尺寸缓存：键 = (文件 sha256, scale)。第二轮审查 P3-1：以前键只有
#: 文件 sha，同一份 PDF 先 scale=2.0 再 3.0 会拿回 2.0 的像素尺寸，矩形按错
#: 尺寸落位（偏小=漏盖）；且只增不淘汰。现在按 (sha, scale) 分键 + LRU 上限。
_LINE_CACHE: "OrderedDict[Tuple[str, float], List[ScanLine]]" = OrderedDict()
_PAGE_PX_CACHE: "OrderedDict[Tuple[str, float], Dict[int, Tuple[int, int]]]" = OrderedDict()
_CACHE_MAX = 6


def cache_key(pdf_path: str, scale: float = 2.0) -> Tuple[str, float]:
    """缓存键：文件内容 + 渲染倍率（scale 必须入键）。"""
    return (_file_sha256(pdf_path), round(float(scale), 3))


def _cache_get(key: Tuple[str, float]):
    if key in _LINE_CACHE and key in _PAGE_PX_CACHE:
        _LINE_CACHE.move_to_end(key)
        _PAGE_PX_CACHE.move_to_end(key)
        return _LINE_CACHE[key], _PAGE_PX_CACHE[key]
    return None


def _cache_put(key: Tuple[str, float], lines: List[ScanLine],
               page_px: Dict[int, Tuple[int, int]]) -> None:
    _LINE_CACHE[key] = lines
    _PAGE_PX_CACHE[key] = page_px
    _LINE_CACHE.move_to_end(key)
    _PAGE_PX_CACHE.move_to_end(key)
    while len(_LINE_CACHE) > _CACHE_MAX:
        old, _v = _LINE_CACHE.popitem(last=False)
        _PAGE_PX_CACHE.pop(old, None)
    for k in [k for k in _PAGE_PX_CACHE if k not in _LINE_CACHE]:
        _PAGE_PX_CACHE.pop(k, None)


def _home_dir() -> str:
    """MinerU home：统一走 paths.home_dir()（第二轮审查 P2-3）。"""
    import paths
    return paths.home_dir()


def _models_dir() -> str:
    return os.path.join(_home_dir(), "models", "MinerU-4.5_models_onnx", "OCR", "paddleocr")


def _model_paths() -> Tuple[str, str]:
    base = _models_dir()
    return (os.path.join(base, "ch_PP-OCRv6_small_det_infer.onnx"),
            os.path.join(base, "ch_PP-OCRv6_small_rec_infer.onnx"))


def ocr_available() -> Tuple[bool, str]:
    """返回 (是否可用, 原因)。只做导入/文件检查，不加载模型。"""
    try:
        import mineru.model.ocr.pp_ocr_v6_onnx  # noqa: F401
        from mineru.model.ocr.resources import PPOCRV6_DICT_PATH  # noqa: F401
    except ImportError as exc:  # pragma: no cover - 环境差异
        return False, "mineru OCR 不可导入：%r" % (exc,)
    det, rec = _model_paths()
    if not (os.path.isfile(det) and os.path.isfile(rec)):
        return False, "缺少 OCR 模型文件（%s）" % _models_dir()
    return True, "PP-OCRv6 ONNX"


def _get_engine():
    global _ENGINE
    if _ENGINE is None:
        ok, why = ocr_available()
        if not ok:
            raise ScanOcrUnavailable(why)
        from mineru.model.ocr.pp_ocr_v6_onnx import PPOCRv6ONNX
        from mineru.model.ocr.resources import PPOCRV6_DICT_PATH
        det, rec = _model_paths()
        _ENGINE = PPOCRv6ONNX(det_model_path=det, rec_model_path=rec,
                              dict_path=str(PPOCRV6_DICT_PATH), device=None)
    return _ENGINE


def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ocr_image(engine, rgb) -> List[Tuple[Tuple[float, float, float, float], str, float]]:
    """对一张 RGB 数组做 det+rec，返回 [(归一化 bbox, 文本, 分数)]。"""
    height, width = rgb.shape[:2]
    bgr = rgb[:, :, ::-1].copy()
    result = engine.ocr(bgr, det=True, rec=True)
    rows = result[0] if result else None
    out = []
    for box, pair in (rows or []):
        text = (pair[0] if pair else "") or ""
        score = float(pair[1]) if pair and len(pair) > 1 else 0.0
        if not text.strip():
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        out.append(((min(xs) / width, min(ys) / height, max(xs) / width, max(ys) / height),
                    text, score))
    return out


def scan_workers_default() -> int:
    """扫描 OCR 并发页数（B3-4）：``JUANJIAN_SCAN_WORKERS`` 覆盖；默认 3（夹在 1–8）。

    真卷实测（RTX 3080 Ti / DirectML）：24 页对照 2 路 1.43×、3–4 路 1.49×，
    provider 输出逐条一致；继续加路数无收益（GPU 会话有争用）。``=1`` 强制串行。
    """
    raw = (os.environ.get("JUANJIAN_SCAN_WORKERS") or "").strip()
    try:
        val = int(raw) if raw else min(3, max(2, os.cpu_count() or 2))
    except ValueError:
        val = 3
    return max(1, min(8, val))


def recognize_pages(pdf_path: str, scale: float = 2.0,
                    progress: Optional[Callable[[int, int], None]] = None,
                    use_cache: bool = True,
                    workers: Optional[int] = None) -> Tuple[List[ScanLine], Dict[int, Tuple[int, int]]]:
    """整份 PDF OCR，返回 (行列表, {页码: (宽px, 高px)})。结果按文件 sha 缓存。

    B3-4：页面渲染仍在主线程顺序做（pypdfium2 同一文档不跨线程共享），
    每页渲染完就投给线程池跑 ``_ocr_image``（GPU/DirectML 会话并发调用），
    用「在途页数 ≤ workers+1」的有界窗口控内存；结果按页序收集，行顺序与
    串行完全一致（逐条哈希实测一致）。某页并发调用抛错时该页回主线程串行
    重跑，不让单页异常打断整本。
    """
    import numpy as np
    import pypdfium2 as pdfium
    from concurrent.futures import ThreadPoolExecutor
    try:
        key = cache_key(pdf_path, scale)
    except OSError as exc:
        raise ScanNoText("读不到 PDF：%r" % (exc,)) from exc
    if use_cache:
        hit = _cache_get(key)
        if hit is not None:
            return hit
    engine = _get_engine()
    doc = pdfium.PdfDocument(pdf_path)
    lines: List[ScanLine] = []
    page_px: Dict[int, Tuple[int, int]] = {}
    try:
        total = len(doc)
        n_workers = scan_workers_default() if workers is None else max(1, min(8, int(workers)))
        if n_workers <= 1 or total <= 1:
            for i in range(total):
                pil = doc[i].render(scale=scale).to_pil().convert("RGB")
                rgb = np.asarray(pil)
                page = i + 1
                page_px[page] = (pil.width, pil.height)
                for bbox, text, score in _ocr_image(engine, rgb):
                    lines.append(ScanLine(page=page, bbox=bbox, text=text, score=score))
                if progress is not None:
                    progress(page, total)
        else:
            pending: Dict[int, Tuple[int, Any, Any]] = {}   # idx -> (page, rgb, future)
            next_render = 0
            next_collect = 0
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                while next_collect < total:
                    # 保持至多 n_workers+1 页在途（含已渲染未收集的）
                    while next_render < total and (next_render - next_collect) < n_workers + 1:
                        pil = doc[next_render].render(scale=scale).to_pil().convert("RGB")
                        rgb = np.asarray(pil)
                        page = next_render + 1
                        page_px[page] = (pil.width, pil.height)
                        pending[next_render] = (page, rgb, pool.submit(_ocr_image, engine, rgb))
                        next_render += 1
                    page, rgb, fut = pending.pop(next_collect)
                    try:
                        rows = fut.result()
                    except Exception:
                        rows = _ocr_image(engine, rgb)   # 回主线程串行兜底
                    for bbox, text, score in rows:
                        lines.append(ScanLine(page=page, bbox=bbox, text=text, score=score))
                    next_collect += 1
                    if progress is not None:
                        progress(page, total)
    finally:
        doc.close()
    if not lines:
        raise ScanNoText("这份 PDF 没有识别出任何文字（可能是纯图片页或空白页）")
    _cache_put(key, lines, page_px)
    return lines, page_px


# ------------------------------------------------------------------ 检测（MinerU 块文本流）

def _detect(layout: LayoutDocument, opts: Optional[Dict[str, Any]]):
    """把 layout 的块文本（含 HTML 表格）拼成全文跑 desensitize，命中归到块。

    返回 (res, hits_by_block)：hits_by_block[(page, block_index)] =
    [(块内起点, 块内终点, code, label, raw), ...]
    """
    parts: List[str] = []
    meta: List[Tuple[int, int, str, int, int]] = []  # page, block_index, kind, start, end
    pos = 0
    for pno in sorted(layout.pages):
        for b in layout.pages[pno].blocks:
            if b.kind == "image" or not b.text:
                continue
            meta.append((pno, b.index, b.kind, pos, pos + len(b.text)))
            parts.append(b.text)
            pos += len(b.text) + 1
            parts.append("\n")
    text = "".join(parts)
    res = D.desensitize(text, dict(opts or {}))
    starts = [m[3] for m in meta]
    hits: Dict[Tuple[int, int], List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    for (s, e, code, label, raw) in res.spans:
        if e <= s or not meta:
            continue
        i = bisect.bisect_right(starts, s) - 1
        if i < 0:
            i = 0
        while i < len(meta) and meta[i][3] < e:
            pno, bi, _kind, bs, be = meta[i]
            lo, hi = max(s, bs), min(e, be)
            if hi > lo:
                hits[(pno, bi)].append((lo - bs, hi - bs, code, label, raw))
            i += 1
    return res, hits


# ------------------------------------------------------------------ 行框内的字符定位

_STRUCT_CHARS = set("|#*`~_>[]()!\\-")


def _norm_map(text: str) -> Tuple[str, List[int]]:
    """归一化文本 + 每个归一字符对应的原文下标（规则同 ocr_layout.normalize_text 的纯文本版）。"""
    chars: List[str] = []
    index: List[int] = []
    for i, ch in enumerate(text):
        if ch.isspace() or ch in _STRUCT_CHARS:
            continue
        chars.append(ch)
        index.append(i)
    return "".join(chars), index


def _raw_to_norm(text: str) -> List[int]:
    """原文偏移 → 归一文本偏移的前缀计数表（长度 len(text)+1）。"""
    table = [0] * (len(text) + 1)
    count = 0
    for i, ch in enumerate(text):
        table[i] = count
        if ch.isspace() or ch in _STRUCT_CHARS:
            continue
        count += 1
    table[len(text)] = count
    return table


def _char_weight(ch: str) -> float:
    """字宽权重（em 近似）：全角 1.0，ASCII 0.55，间隔 0.35。"""
    if ch.isspace():
        return 0.35
    if ord(ch) < 128:
        return 0.55
    if 0xFF61 <= ord(ch) <= 0xFFDC:
        return 0.55
    return 1.0


def _char_x_range(text: str, i0: int, i1: int, x0: float, x1: float) -> Tuple[float, float]:
    """行内字符区间 [i0, i1) → 行框内 x 方向起止（按字宽权重累加估算）。"""
    weights = [_char_weight(ch) for ch in text]
    total = sum(weights) or 1.0
    return x0 + (sum(weights[:i0]) / total) * (x1 - x0), x0 + (sum(weights[:i1]) / total) * (x1 - x0)


def _merge_runs(indices: Sequence[int]) -> List[Tuple[int, int]]:
    runs: List[Tuple[int, int]] = []
    for idx in sorted(set(indices)):
        if runs and idx == runs[-1][1]:
            runs[-1] = (runs[-1][0], idx + 1)
        else:
            runs.append((idx, idx + 1))
    return runs


def line_rects(line: ScanLine, hits: Sequence[Tuple[int, int, str, str, str]],
               page_width_px: int, page_height_px: int) -> List[Tuple[float, float, float, float]]:
    """一行内的全部命中 → 该行上的像素矩形列表（渲染图像素坐标，左上原点）。"""
    text = line.text
    if not text:
        return []
    x0, y0, x1, y1 = (line.bbox[0] * page_width_px, line.bbox[1] * page_height_px,
                      line.bbox[2] * page_width_px, line.bbox[3] * page_height_px)
    h = max(1.0, y1 - y0)
    pad_x, pad_y = max(2.0, 0.10 * h), max(1.0, 0.04 * h)
    covered: List[int] = []
    for (lo, hi, *_rest) in hits:
        covered.extend(range(max(0, lo), min(len(text), hi)))
    if not covered:
        return []
    # 命中覆盖整行大部分 → 整行涂黑，更干净也防估算偏差
    if len(set(covered)) >= 0.85 * len(text):
        return [(x0 - pad_x, y0 - pad_y, x1 + pad_x, y1 + pad_y)]
    rects = []
    for run_start, run_end in _merge_runs(covered):
        cx0, cx1 = _char_x_range(text, run_start, run_end, x0, x1)
        rects.append((cx0 - pad_x, y0 - pad_y, cx1 + pad_x, y1 + pad_y))
    return rects


# ------------------------------------------------------------------ 块内定位

def _locate_text_block(block, hits, lines: Sequence[ScanLine]):
    """文本块：归一化文本对齐 → 行内原始字符区间。

    返回 (per_line, unmatched)：per_line[ScanLine] = [(行内 lo, hi, code, label, raw)]
    """
    per_line: Dict[ScanLine, List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    unmatched: List[Tuple[int, int, str, str, str]] = []
    if not block.text or not lines:
        return per_line, list(hits)
    block_norm, _ = _norm_map(block.text)
    raw_to_norm = _raw_to_norm(block.text)
    concat_parts: List[str] = []
    line_maps: List[Tuple[ScanLine, str, List[int], int]] = []
    offset = 0
    for ln in lines:
        lnorm, lidx = _norm_map(ln.text)
        if not lnorm:
            continue
        line_maps.append((ln, lnorm, lidx, offset))
        concat_parts.append(lnorm)
        offset += len(lnorm)
    concat = "".join(concat_parts)
    if not block_norm or not concat:
        return per_line, list(hits)
    matcher = SequenceMatcher(None, block_norm, concat, autojunk=False)
    equal_blocks = [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag == "equal"]
    for (s, e, code, label, raw) in hits:
        a = raw_to_norm[max(0, min(s, len(block.text)))]
        b = raw_to_norm[max(0, min(e, len(block.text)))]
        if a >= b:
            unmatched.append((s, e, code, label, raw))
            continue
        matched = 0
        for (i1, i2, j1, _j2) in equal_blocks:
            lo, hi = max(a, i1), min(b, i2)
            if hi <= lo:
                continue
            matched += hi - lo
            cj0, cj1 = j1 + (lo - i1), j1 + (hi - i1)   # concat 上的区间
            for (ln, lnorm, lidx, loff) in line_maps:
                l_lo = max(cj0, loff)
                l_hi = min(cj1, loff + len(lnorm))
                if l_hi <= l_lo:
                    continue
                p0, p1 = l_lo - loff, l_hi - loff
                per_line[ln].append((lidx[p0], lidx[p1 - 1] + 1, code, label, raw))
        if matched * 2 < (b - a):
            unmatched.append((s, e, code, label, raw))
    return per_line, unmatched


def _locate_table_block(block, hits, lines: Sequence[ScanLine]):
    """表格块：把块内行文本拆碎后拼成一串归一文本，再用命中原文串做精确/容错查找。

    为什么拼成一串：账册类密表的文字在 OCR 结果里常被切成碎 token（如卡号被拆成
    几段、姓名按字分行），单行内找不到完整串，拼起来才能匹配；命中区间再按归
    属映射回各行。

    返回 (per_line, unmatched)。
    """
    return _locate_by_direct_matches(hits, lines)


def _locate_by_direct_matches(hits, lines: Sequence[ScanLine]):
    """在拼接行文本里直接找命中原文串（表格块/文本块的兜底定位共用）。

    文本块的正向对齐是 SequenceMatcher(整块文本 ↔ 行文本)；当块内短词重复多次或
    局部读错时，对齐可能把某一处漏掉，但原文串本身在多行里仍然精确存在。这里按
    原文串直接找，且**先处理长串**：短串的 1 字容错窗口可能压在长串的真身上，
    把被长串占用的位置先标记掉，避免短串把长串的命中吃掉。
    """
    per_line: Dict[ScanLine, List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    unmatched: List[Tuple[int, int, str, str, str]] = []
    if not lines:
        return per_line, list(hits)
    concat_chars: List[str] = []
    owners: List[Tuple[int, int]] = []      # concat 每个字符 → (行下标, 行内原文字符下标)
    line_list: List[ScanLine] = []
    for ln in lines:
        nm, idx = _norm_map(ln.text)
        if not nm:
            continue
        li = len(line_list)
        line_list.append(ln)
        for k, ch in enumerate(nm):
            concat_chars.append(ch)
            owners.append((li, idx[k]))
    concat = "".join(concat_chars)
    if not concat:
        return per_line, list(hits)
    taken = [False] * len(concat)
    by_raw: Dict[str, List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    for h in hits:
        by_raw[normalize_text(h[4])].append(h)
    for rn, group in sorted(by_raw.items(), key=lambda kv: -len(kv[0])):
        spans = _find_occurrences(concat, rn, taken, expected=len(group)) if rn else []
        if not spans:
            unmatched.extend(group)
            continue
        code, label, raw = group[0][2], group[0][3], group[0][4]
        for (a, b) in spans:
            i = a
            while i < b:
                li, pos0 = owners[i]
                j = i
                while j + 1 < b and owners[j + 1][0] == li:
                    j += 1
                pos1 = owners[j][1]
                lo, hi = min(pos0, pos1), max(pos0, pos1) + 1
                per_line[line_list[li]].append((lo, hi, code, label, raw))
                i = j + 1
        # 只对上一部分出现（同串在块里命中 N 次、OCR 只读回 M<N 处）：少掉的那几处
        # 也必须进 unmatched，交给片段覆盖/列条带/兜底；以前静默丢弃 = 漏盖。
        if len(spans) < len(group):
            unmatched.extend(group[len(spans):])
    return per_line, unmatched


def _locate_block(block, hits, lines: Sequence[ScanLine]):
    """块定位总入口：文本块走对齐，漏掉的再用直接串匹配兜底；表格块直接串匹配。"""
    if block.kind == "table":
        return _locate_table_block(block, hits, lines)
    per_line, unmatched = _locate_text_block(block, hits, lines)
    if unmatched:
        extra, unmatched = _locate_by_direct_matches(unmatched, lines)
        for ln, items in extra.items():
            per_line[ln].extend(items)
    return per_line, unmatched


def _digit_heavy(text: str) -> bool:
    """数字占比 ≥ 一半（卡号/证件号/账号这类容错对象）。"""
    return bool(text) and sum(ch.isdigit() for ch in text) * 2 >= len(text)


def _find_occurrences(concat: str, rn: str, taken: List[bool],
                      expected: int = 1) -> List[Tuple[int, int]]:
    """在拼接串里找 rn：先精确（全部出现），找不到再容错。

    容错口径：长串（≥6，如卡号/证件号/电话）允许 ≤15% 字符误读——密表重识别仍会有
    个别数字读错；短串（3–5）最多允许 1 个字符不符；2 字以下只认精确。

    长数字（≥15 位、数字为主）在 15% 容错仍找不到时再放宽一次：16 位允许 3 位误差、
    19/20 位允许 4 位（≈22%），但**只接受局部唯一最优的窗口**（邻近 ±2 移位没有
    同分/更优窗口）；expected==1 时出现多簇候选视为歧义、不猜。数字串够长，随机
    文本凑出 15 位里 12+ 位相同的概率可以忽略，唯一性闸门挡住的是滑窗错位。
    """
    length = len(rn)
    out: List[Tuple[int, int]] = []
    if not length or length > len(concat):
        return out
    start = 0
    while True:
        pos = concat.find(rn, start)
        if pos < 0:
            break
        if not any(taken[pos:pos + length]):
            out.append((pos, pos + length))
            for k in range(pos, pos + length):
                taken[k] = True
        start = pos + 1
    if out or length < 3:
        return out
    if length >= 6:
        max_miss = max(1, int(length * 0.15))
        i = 0
        while i <= len(concat) - length:
            if any(taken[i:i + length]):
                i += 1
                continue
            miss = 0
            for k in range(length):
                if concat[i + k] != rn[k]:
                    miss += 1
                    if miss > max_miss:
                        break
            if miss <= max_miss:
                out.append((i, i + length))
                for k in range(i, i + length):
                    taken[k] = True
                i += length
            else:
                i += 1
        if out or length < 15 or not _digit_heavy(rn):
            return out
        # 长数字二次容错：放宽阈值 + 局部唯一窗口（16 位→3 位，19/20 位→4 位）
        ext = max(3, int(length * 0.22))
        min_digits = max(4, int(length * 0.6))
        cands: List[Tuple[int, int]] = []
        for i in range(len(concat) - length + 1):
            if any(taken[i:i + length]):
                continue
            seg = concat[i:i + length]
            if sum(1 for ch in seg if ch.isdigit()) < min_digits:
                continue
            miss = 0
            for k in range(length):
                if seg[k] != rn[k]:
                    miss += 1
                    if miss > ext:
                        break
            if miss <= ext:
                cands.append((miss, i))
        if not cands:
            return out
        cands.sort()
        chosen: List[Tuple[int, int]] = []
        limit = 2 if expected == 1 else max(1, expected)   # 多找一簇用于判歧义
        for miss, i in cands:
            if any(not (i + length <= j or j + length <= i) for _, j in chosen):
                continue
            near = [m for m, j in cands if abs(j - i) <= 2]
            if min(near) < miss or near.count(min(near)) > 1:
                continue          # 邻近移位并列/更优 → 窗口不唯一，不认这一处
            chosen.append((miss, i))
            if len(chosen) >= limit:
                break
        if expected == 1 and len(chosen) != 1:
            return out
        chosen = chosen[:max(1, expected)]
        for _miss, i in chosen:
            out.append((i, i + length))
            for k in range(i, i + length):
                taken[k] = True
        return out
    # 短串 3–5：最多 1 个字符不符，取第一处
    for i in range(len(concat) - length + 1):
        if any(taken[i:i + length]):
            continue
        if sum(1 for k in range(length) if concat[i + k] != rn[k]) <= 1:
            out.append((i, i + length))
            for k in range(i, i + length):
                taken[k] = True
            break
    return out


def _find_piece_cover(rn: str, lines: Sequence[ScanLine], used: set,
                      min_size: int = 3, gap: int = 1):
    """用「片段覆盖」拼回 rn：找若干 token 行里与 rn 对齐的公共块，首尾相接盖满整个 rn。

    适用场景：卡号/账号在单元格里折成两行、又叠了水印噪声（token 文本比片段长很多），
    整串在拼接文本里对不上，但每个 token 里仍有一段（如 11 位 + 5 位）和原文一致。
    返回 [(raw_a, raw_b, 行下标, 行内 lo, 行内 hi)]；盖不满返回 None。
    """
    length = len(rn)
    pieces = []
    for li, line in enumerate(lines):
        if li in used:
            continue
        tn, idx = _norm_map(line.text)
        if len(tn) < min_size:
            continue
        matcher = SequenceMatcher(None, rn, tn, autojunk=False)
        for (a, b, size) in matcher.get_matching_blocks():
            if size < min_size or a >= length or b >= len(idx):
                continue
            hi_b = min(b + size, len(idx))
            if hi_b <= b:
                continue
            pieces.append((a, a + size, li, idx[b], idx[hi_b - 1] + 1))
    pieces.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    cover = 0
    chosen = []
    for piece in pieces:
        a, b = piece[0], piece[1]
        if a <= cover + gap and b > cover:
            chosen.append(piece)
            cover = b
        if cover >= length:
            break
    return chosen if cover >= length else None


def _anchor_column_strip(rn: str, hits_count: int, lines: Sequence[ScanLine],
                         block, page_width_px: int, page_height_px: int):
    """锚点列条带：整串覆盖不了、但存在部分匹配 token 时，按 x 聚类找它所在的列，整列涂黑。

    典型场景：银行流水「交易对方名称」列反复出现同一个单位全称（世行/例甲甲等），
    文案断成三四行、字很小，单字错读多到拼不回整串；但每行里总有一段（≥4 字）能
    对上。把这些片段 token 按横向位置聚类，主簇的 x 区间就是该列，纵贯整块画竖带。
    候选须有足够的锚点（≥该串命中次数、且至少 2 个）且聚类窄（x 宽 ≤ 0.3 页宽），
    否则不猜（返回 None）。
    """
    if block.bbox is None:
        return None
    digits = sum(ch.isdigit() for ch in rn)
    anchor_min = 5 if digits * 2 >= len(rn) else 4
    anchors = []
    for line in lines:
        tn, _ = _norm_map(line.text)
        if len(tn) < anchor_min:
            continue
        matcher = SequenceMatcher(None, rn, tn, autojunk=False)
        longest = max((size for _a, _b, size in matcher.get_matching_blocks()), default=0)
        if longest >= anchor_min:
            anchors.append(((line.bbox[0] + line.bbox[2]) / 2, line.bbox[0], line.bbox[2]))
    need = max(2, (hits_count + 1) // 2)   # 锚点不必等于命中数：聚类成立即可（列条带覆盖同列同值）
    if len(anchors) < need:
        return None
    anchors.sort()
    best: List[Tuple[float, float, float]] = []
    left = 0
    window = 0.09
    for right in range(len(anchors)):
        while anchors[right][0] - anchors[left][0] > window:
            left += 1
        if right - left + 1 > len(best):
            best = anchors[left:right + 1]
    if len(best) < need:
        return None
    x0 = min(a[1] for a in best)
    x1 = max(a[2] for a in best)
    if x1 - x0 > 0.30:
        return None
    pad = 2.0
    return (max(0.0, x0 * page_width_px - pad),
            max(0.0, block.bbox[1] * page_height_px - pad),
            min(float(page_width_px), x1 * page_width_px + pad),
            min(float(page_height_px), block.bbox[3] * page_height_px + pad))


def _locate_by_pieces(block, hits, lines: Sequence[ScanLine],
                      page_width_px: int, page_height_px: int):
    """折行/水印噪声兜底定位：按原文串分组做片段覆盖；覆盖不全的组用「列条带」兜住。

    返回 (per_line, strip_rects_px, still_unmatched)。
      - 覆盖足额：命中落到具体的行内字符区间；
      - 覆盖了一部分（同一串重复多行，个别行没读出来）：以已定位行的横向范围为列宽、
        纵贯整块画一条竖带，把该串在块内其余出现一并盖住（同列同样的值）；
      - 完全盖不满：留给调用方（整块兜底）。
    """
    per_line: Dict[ScanLine, List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    strip_rects: List[Tuple[float, float, float, float]] = []
    still: List[Tuple[int, int, str, str, str]] = []
    if not lines:
        return per_line, strip_rects, list(hits)
    groups: Dict[str, List[Tuple[int, int, str, str, str]]] = defaultdict(list)
    for h in hits:
        groups[normalize_text(h[4])].append(h)
    for rn, group in groups.items():
        if not rn:
            still.extend(group)
            continue
        used: set = set()
        covers = 0
        while covers < len(group):
            cover = _find_piece_cover(rn, lines, used)
            if not cover:
                break
            for (_a, _b, li, lo, hi) in cover:
                used.add(li)
                per_line[lines[li]].append((lo, hi, group[0][2], group[0][3], group[0][4]))
            covers += 1
        if covers >= len(group):
            continue
        if covers > 0 and block.bbox is not None:
            xs0 = min(lines[li].bbox[0] for li in used)
            xs1 = max(lines[li].bbox[2] for li in used)
            pad = 2.0
            strip_rects.append((
                max(0.0, xs0 * page_width_px - pad),
                max(0.0, block.bbox[1] * page_height_px - pad),
                min(float(page_width_px), xs1 * page_width_px + pad),
                min(float(page_height_px), block.bbox[3] * page_height_px + pad)))
        else:
            anchor_strip = _anchor_column_strip(rn, len(group), lines, block,
                                                page_width_px, page_height_px)
            if anchor_strip is not None:
                strip_rects.append(anchor_strip)
            else:
                still.extend(group)
    return per_line, strip_rects, still


#: 待尝试的旋转方向（90° 横置账册很常见：整张表在竖版页面上侧躺着扫）
_ROTATIONS = ("0", "CW", "CCW")


def _rotate_rgb(rgb, rot: str):
    """按方向旋转位图数组：CW = 顺时针 90°，CCW = 逆时针 90°。"""
    import numpy as np
    if rot == "CW":
        return np.ascontiguousarray(np.rot90(rgb, k=-1))
    if rot == "CCW":
        return np.ascontiguousarray(np.rot90(rgb, k=1))
    if rot == "180":
        return np.ascontiguousarray(np.rot90(rgb, k=2))
    return rgb


def _rotated_bbox_to_page(rot: str, bbox: Tuple[float, float, float, float],
                          u0: float, v0: float, u1: float, v1: float
                          ) -> Tuple[float, float, float, float]:
    """旋转后 crop 归一化 bbox → 原页面归一化 bbox（左上原点）。

    rot 是施加在 crop 上的旋转；以顺时针 90° 为例：(u', v') = (1 - v, u)，
    反推 u = v'，v = 1 - u'。
    """
    if rot == "CW":
        a0, b0, a1, b1 = v0, 1 - u1, v1, 1 - u0
    elif rot == "CCW":
        a0, b0, a1, b1 = 1 - v1, u0, 1 - v0, u1
    elif rot == "180":
        a0, b0, a1, b1 = 1 - u1, 1 - v1, 1 - u0, 1 - v0
    else:
        a0, b0, a1, b1 = u0, v0, u1, v1
    pw, ph = bbox[2] - bbox[0], bbox[3] - bbox[1]
    return (bbox[0] + a0 * pw, bbox[1] + b0 * ph, bbox[0] + a1 * pw, bbox[1] + b1 * ph)


def _ocr_rgb_tiles(engine, rgb, tile_px: int = 960, overlap: int = 96):
    """把位图切瓦片（每片不超过 tile_px，避免检测模型下采样压掉小字）分别 OCR。

    相邻瓦片带 overlap 像素重叠：压在分缝上的长号码（卡号/证件号）至少在一个
    瓦片里是完整的，不会因切缝断裂而失去整串。

    返回 [(u0, v0, u1, v1, text, score)]：坐标为整张（旋转后）crop 的归一化坐标。
    """
    height, width = rgb.shape[:2]
    if width <= 0 or height <= 0:
        return []
    cols = max(1, -(-width // tile_px))
    rows = max(1, -(-height // tile_px))
    tw, th = width / cols, height / rows
    out = []
    for r in range(rows):
        for c in range(cols):
            x0 = max(0, int(c * tw) - overlap)
            y0 = max(0, int(r * th) - overlap)
            x1 = min(width, int((c + 1) * tw) + overlap)
            y1 = min(height, int((r + 1) * th) + overlap)
            tile = rgb[y0:y1, x0:x1]
            if tile.size == 0 or float(tile.mean()) > 250.0:
                continue
            tile_w, tile_h = x1 - x0, y1 - y0
            for (bu0, bv0, bu1, bv1), text, score in _ocr_image(engine, tile):
                out.append(((x0 + bu0 * tile_w) / width, (y0 + bv0 * tile_h) / height,
                            (x0 + bu1 * tile_w) / width, (y0 + bv1 * tile_h) / height,
                            text, score))
    return out


def _render_block_crop(src: str, page: int, bbox: Tuple[float, float, float, float],
                       scale: float = 2.0, hi_factor: float = 2.0):
    """把页面区域按高倍率渲染出来，返回裁剪后的 RGB 数组。"""
    import numpy as np
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(src)
    try:
        pil = doc[page - 1].render(scale=scale * hi_factor).to_pil().convert("RGB")
    finally:
        doc.close()
    rgb = np.asarray(pil)
    height, width = rgb.shape[:2]
    x0 = int(max(0.0, bbox[0]) * width)
    y0 = int(max(0.0, bbox[1]) * height)
    x1 = int(min(1.0, bbox[2]) * width)
    y1 = int(min(1.0, bbox[3]) * height)
    return rgb[y0:y1, x0:x1]


class _PageCropCache:
    """整页高倍渲染缓存：同一页同一倍率只渲染一次，按 LRU 留最近几页。

    以前每个待重识别块都重开 PDF、整页按 4 倍渲染再裁剪；一页多个块时
    重复渲染开销翻倍（多页样本的块分散在百余页里）。
    页图只常驻几页（4 倍 A4 约 25MB/张），不长期占内存。
    """

    def __init__(self, src: str, scale: float = 2.0, hi_factor: float = 2.0,
                 max_entries: int = 3):
        self.src = src
        self.scale = float(scale)
        self.hi_factor = float(hi_factor)
        self.max_entries = max(1, int(max_entries))
        self._doc = None
        self._imgs: Dict[Tuple[int, float], Any] = {}
        self._order: List[Tuple[int, float]] = []

    def crop(self, page: int, bbox: Tuple[float, float, float, float],
             hi_factor: Optional[float] = None):
        import numpy as np
        import pypdfium2 as pdfium
        hf = self.hi_factor if hi_factor is None else float(hi_factor)
        key = (int(page), round(hf, 3))
        rgb = self._imgs.get(key)
        if rgb is None:
            if self._doc is None:
                self._doc = pdfium.PdfDocument(self.src)
            pil = self._doc[page - 1].render(scale=self.scale * hf).to_pil().convert("RGB")
            rgb = np.asarray(pil)
            self._imgs[key] = rgb
            self._order.append(key)
            while len(self._order) > self.max_entries:
                old = self._order.pop(0)
                self._imgs.pop(old, None)
        height, width = rgb.shape[:2]
        x0 = int(max(0.0, bbox[0]) * width)
        y0 = int(max(0.0, bbox[1]) * height)
        x1 = int(min(1.0, bbox[2]) * width)
        y1 = int(min(1.0, bbox[3]) * height)
        return rgb[y0:y1, x0:x1]

    def close(self) -> None:
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
            self._doc = None
        self._imgs.clear()
        self._order.clear()


def _page_initial_direction(lines: Sequence[ScanLine],
                            page_px: Optional[Tuple[int, int]]) -> str:
    """按整页 OCR 行框宽高比先猜一次页方向（只决定尝试顺序，不决定结果）。

    横置 90° 扫描页在 0° 整页 OCR 出来的行框是竖长条（宽/高 中位数实测约 0.25），
    正常横排页是扁长条（约 3+）。猜中就把「0° 先试」那趟整块 OCR 省掉；猜不中
    方向仍由「定位剩余最少」兜底，不会错盖。
    """
    if not lines or not page_px:
        return "0"
    w, h = page_px
    ratios = []
    for ln in lines:
        bw = (ln.bbox[2] - ln.bbox[0]) * w
        bh = (ln.bbox[3] - ln.bbox[1]) * h
        if bw > 0 and bh > 0:
            ratios.append(bw / bh)
    if not ratios:
        return "0"
    ratios.sort()
    median = ratios[len(ratios) // 2]
    return "CW" if median < 0.8 else "0"


def _direction_order(votes: Optional[Dict[str, int]],
                     initial: Optional[str] = None) -> List[str]:
    """方向尝试顺序：该页已有投票按投票首选，否则按页级初始方向（默认 0°）。

    同一个扫描页通常整页同向（要么正放，要么横置 90°）。首个块试出方向后
    给该页投一票，后面的块直接用页级首选方向，不再每块先跑 3 次整块探测。
    """
    head = initial if initial in _ROTATIONS else "0"
    if votes:
        head = max(votes.items(), key=lambda kv: (kv[1], kv[0] == head))[0]
    return [head] + [r for r in _ROTATIONS if r != head]


def _rotation_probe_order(engine, crop) -> List[str]:
    """粗略判方向：各方向整块单遍 OCR，按识别出的字符数降序（仅决定尝试顺序）。"""
    scores = {}
    for rot in _ROTATIONS:
        probe = _rotate_rgb(crop, rot)
        scores[rot] = sum(len(text) for _b, text, _s in _ocr_image(engine, probe))
    return sorted(_ROTATIONS, key=lambda r: -scores[r])


def _lines_from_rotated_tiles(engine, crop, rot: str,
                              bbox: Tuple[float, float, float, float], page: int,
                              tile_px: int = 960) -> List[ScanLine]:
    """某方向下切瓦片 OCR，并把坐标转回原页面归一化坐标系。"""
    rotated = _rotate_rgb(crop, rot)
    out: List[ScanLine] = []
    for u0, v0, u1, v1, text, score in _ocr_rgb_tiles(engine, rotated, tile_px):
        px0, py0, px1, py1 = _rotated_bbox_to_page(rot, bbox, u0, v0, u1, v1)
        out.append(ScanLine(page=page, bbox=(px0, py0, px1, py1), text=text, score=score))
    margin = 0.01
    return [ln for ln in out
            if bbox[0] - margin <= (ln.bbox[0] + ln.bbox[2]) / 2 <= bbox[2] + margin
            and bbox[1] - margin <= (ln.bbox[1] + ln.bbox[3]) / 2 <= bbox[3] + margin]


# ------------------------------------------------------------------ 候选、方案与渲染

def _kind_label_map(res: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
    kind_of, label_of = {}, {}
    for entity in getattr(res, "entities", []) or []:
        kind_of[entity.raw] = entity.kind
        label_of[entity.raw] = D._KIND_CN.get(entity.kind, "其他")
    for span in res.spans:
        label_of.setdefault(span[4], span[3] or "其他")
    return kind_of, label_of


def _candidates_from_spans(res: Any) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    order: List[str] = []
    for (_s, _e, _code, _label, raw) in res.spans:
        if raw not in counts:
            order.append(raw)
        counts[raw] = counts.get(raw, 0) + 1
    kind_of, label_of = _kind_label_map(res)
    lbl2kind = {"姓名": "person", "裁判机构": "judicial", "国家机关": "gov",
                "单位名称": "org", "自定义词条": "custom", "地址": "addr"}
    group = {"姓名": 0, "裁判机构": 1, "国家机关": 1, "单位名称": 1,
             "自定义词条": 2, "地址": 3}
    rows = []
    for raw in order:
        label = label_of.get(raw, "其他")
        kind = kind_of.get(raw) or lbl2kind.get(label, "number")
        rows.append({"raw": raw, "kind": kind, "count": counts[raw], "label": label})
    rows.sort(key=lambda d: (group.get(d["label"], 4), -d["count"], d["raw"]))
    return rows


def _require_layout(src: str, layout: Optional[LayoutDocument]) -> LayoutDocument:
    if layout is not None:
        return layout
    layout = LayoutDocument.load_for_pdf(src)
    if layout is None:
        raise ScanOcrUnavailable(
            "这份 PDF 没有文字层，也找不到它的 MinerU 整本解析结果。"
            "请先用「文档解析」把这个 PDF 完整跑一遍（需要其中的块级文本和表格结构做敏感性检测），再来打码。"
            "（只解析了部分页的抽页结果不算——页号会被重新编号，对不上原 PDF。）")
    return layout


def has_layout_for(pdf_path: str) -> bool:
    """这份 PDF 是否已有可用的 MinerU 解析结果（扫描件打码的前提）。"""
    try:
        return LayoutDocument.load_for_pdf(pdf_path) is not None
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def needs_parse_guide(pdf_path: str) -> bool:
    """未解析的扫描件直接点打码 → True（GUI 先弹手动引导，不必等后台跑一轮才失败）。

    只有「本来能走扫描件 OCR 打码（模型可用）、没有真实文字层、又找不到解析结果」三条都满足
    才拦；文字层 PDF 照常走 redact_pdf，模型不可用照常走原来的安装完整性提示。
    """
    if not ocr_available()[0]:
        return False
    if has_layout_for(pdf_path):
        return False
    try:
        if R.has_real_text_layer(pdf_path):
            return False
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False
    return True


def scan_candidates(src: str, opts: Optional[Dict[str, Any]] = None,
                    layout: Optional[LayoutDocument] = None) -> List[Dict[str, Any]]:
    """扫描件版「打码前挑一遍」：返回 [{raw, kind, count, label}]。

    与 redact_pdf.candidates 不同：检测直接来自 MinerU 解析的块文本流（不重跑 OCR），
    不依赖本页图片。
    """
    layout = _require_layout(src, layout)
    if not getattr(layout, "is_full_document", True):
        raise ScanOcrUnavailable(
            "这份 PDF 的 MinerU 解析结果不是整本（只解析了部分页）：抽页解析的页号会从 1 重新编号，"
            "无法对应原 PDF 的页，不能据此挑选打码内容。请先用「文档解析」对全本重新解析后再试。")
    res, _hits = _detect(layout, opts)
    return _candidates_from_spans(res)


def _fill_page_px(src: str, scale: float,
                  page_px: Optional[Dict[int, Tuple[int, int]]]
                  ) -> Tuple[int, Dict[int, Tuple[int, int]]]:
    """返回 (总页数, page_px)：缺页尺寸时用 pdfium 渲染一次补齐。"""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(src)
    try:
        total = len(doc)
        if page_px is None:
            page_px = {}
        for i in range(total):
            if (i + 1) not in page_px:
                bm = doc[i].render(scale=scale)
                page_px[i + 1] = (bm.width, bm.height)
                bm.close()
    finally:
        doc.close()
    return total, page_px


def _plan_coverage(layout: LayoutDocument, total: int,
                   page_px: Dict[int, Tuple[int, int]], pages: List[Dict[str, Any]]
                   ) -> Tuple[LayoutDocument, List[Dict[str, Any]], set]:
    """页覆盖校验：解析结果必须覆盖 PDF 全部页且每页有可用块。

    抽页解析（只解析了前 N 页）或解析缺页时，未覆盖页的原文根本不在
    hits_by_block 里，以前静默跳过却照报 safe；现在一律整页涂黑并告警。
    返回 (layout（抽页解析时换成空文档）, coverage_gaps, blackout_pages)。
    """
    coverage_gaps: List[Dict[str, Any]] = []
    blackout_pages: set = set()
    if not getattr(layout, "is_full_document", True):
        # 抽页解析：MinerU 会重写 PDF、page_idx 从 0 重新编号，页号对不上原 PDF。
        # 没有可靠映射就不猜 —— 整本按「未覆盖」处理，全部页整页涂黑并告警。
        # （第二轮审查 P1-3：旧逻辑只看 range(1, total+1) 缺不缺页，抽了第 2-3 页
        #   当 1-2 页用，第 1 页不涂、第 2 页涂错块，自检照样 safe。）
        layout = LayoutDocument({})
        for pno in range(1, total + 1):
            coverage_gaps.append({"page": pno, "reason": "partial_layout"})
    else:
        for pno in range(1, total + 1):
            pl = layout.pages.get(pno)
            if pl is None:
                coverage_gaps.append({"page": pno, "reason": "missing_layout"})
            elif not any(b.bbox is not None and (b.text or "").strip() for b in pl.blocks):
                coverage_gaps.append({"page": pno, "reason": "no_usable_blocks"})
    for gap in coverage_gaps:
        w, h = page_px.get(gap["page"], (0, 0))
        gap["blackout"] = bool(w > 0 and h > 0)
        if gap["blackout"]:
            pages[gap["page"] - 1]["rects"].append((0.0, 0.0, float(w), float(h)))
            blackout_pages.add(gap["page"])
    return layout, coverage_gaps, blackout_pages


def _lines_inside(bbox: Tuple[float, float, float, float],
                  lines_pool: Sequence[ScanLine], margin: float = 0.01) -> List[ScanLine]:
    """块内行：行框中点落在块 bbox（外扩 margin）里的行。"""
    return [ln for ln in lines_pool
            if bbox[0] - margin <= (ln.bbox[0] + ln.bbox[2]) / 2 <= bbox[2] + margin
            and bbox[1] - margin <= (ln.bbox[1] + ln.bbox[3]) / 2 <= bbox[3] + margin]


class _ScanPlanner:
    """扫描件打码计划器：持 pages / 缓存 / 计数，逐块定位命中并落遮挡框。"""

    def __init__(self, src: str, layout: LayoutDocument, page_px: Dict[int, Tuple[int, int]],
                 pages: List[Dict[str, Any]], total: int, scale: float,
                 lines: Sequence[ScanLine],
                 tile_ocr: Optional[Callable[[int, Tuple[float, float, float, float]],
                                             List[ScanLine]]],
                 tile_retry: bool, blackout_pages: set) -> None:
        self.src = src
        self.layout = layout
        self.page_px = page_px
        self.pages = pages
        self.total = total
        self.scale = scale
        self.tile_ocr = tile_ocr
        self.tile_retry = tile_retry
        self.blackout_pages = blackout_pages
        self.lines_by_page: Dict[int, List[ScanLine]] = defaultdict(list)
        for ln in lines:
            self.lines_by_page[ln.page].append(ln)
        self.seen_notes: Dict[int, set] = {}
        self.fallback_blocks: List[Dict[str, Any]] = []
        self.hit_blocks = 0
        self.page_dir_votes: Dict[int, Dict[str, int]] = {}
        self.tile_cache: Dict[Tuple[Any, ...], List[ScanLine]] = {}
        self.crop_cache: Optional[_PageCropCache] = None
        self.second_tried = 0
        self.second_helped = 0
        self.clipped_rects = 0

    def run(self, hits_by_block) -> None:
        for (page, block_index), hits in sorted(hits_by_block.items()):
            self._plan_block(page, block_index, hits)

    def close(self) -> None:
        if self.crop_cache is not None:
            self.crop_cache.close()

    def meta(self, coverage_gaps: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {"fallback_blocks": self.fallback_blocks, "hit_blocks": self.hit_blocks,
                "coverage_gaps": coverage_gaps, "clipped_rects": self.clipped_rects,
                "page_dirs": {p: _direction_order(v)[0] for p, v in self.page_dir_votes.items()},
                "second_read_tried": self.second_tried, "second_read_helped": self.second_helped}

    # ------------------------------------------------------------ 落框与备注
    def add_note(self, page: int, code: str, label: str, raw: str) -> None:
        seen = self.seen_notes.setdefault(page, set())
        key = (code, raw)
        if key in seen:
            return
        seen.add(key)
        if 1 <= page <= self.total:
            self.pages[page - 1]["notes"].append({"label": label, "code": code or "（标注）", "raw": raw})

    def _blackout_page(self, page: int, block_index: int, kind: str, hits) -> None:
        """整页涂黑兜底（同一页只加一次），并把命中记入整块遮盖告警与备注。"""
        w, h = self.page_px.get(page, (0, 0))
        if page not in self.blackout_pages and w > 0 and h > 0:
            self.pages[page - 1]["rects"].append((0.0, 0.0, float(w), float(h)))
            self.blackout_pages.add(page)
        self.fallback_blocks.append({"page": page, "block": block_index,
                                     "kind": kind, "count": len(hits)})
        for (_s, _e, code, label, raw) in hits:
            self.add_note(page, code, label, raw)

    def add_line_hits(self, page: int, per_line, width: int, height: int) -> List[Any]:
        """把行级命中裁到页内后落框并记备注；返回没落成框、须交回残差的命中。"""
        unplaced: List[Any] = []
        for ln, lhits in per_line.items():
            rects = line_rects(ln, lhits, width, height)
            placed = 0
            clipped = False
            for rect in rects:
                rx0 = max(0.0, min(float(width), rect[0]))
                ry0 = max(0.0, min(float(height), rect[1]))
                rx1 = max(0.0, min(float(width), rect[2]))
                ry1 = max(0.0, min(float(height), rect[3]))
                if rx1 - rx0 >= 1 and ry1 - ry0 >= 1:
                    self.pages[page - 1]["rects"].append((rx0, ry0, rx1, ry1))
                    placed += 1
                else:
                    clipped = True
            for (_lo, _hi, code, label, raw) in lhits:
                self.add_note(page, code, label, raw)
            # 行级框为空/被裁空：这些命中没有落成遮挡块，计入残差交回整块兜底
            if lhits and (placed == 0 or clipped):
                if clipped:
                    self.clipped_rects += 1
                unplaced.extend(lhits)
        return unplaced

    # ------------------------------------------------------------ 逐块定位
    def _plan_block(self, page: int, block_index: int, hits) -> None:
        if page not in self.layout.pages or not (1 <= page <= self.total):
            if 1 <= page <= self.total and hits:
                self._blackout_page(page, block_index, "unknown", hits)
            return
        block = next((b for b in self.layout.pages[page].blocks if b.index == block_index), None)
        if not hits:
            return
        if block is None or block.bbox is None:
            # 有命中却没有可用块（解析块缺失/无 bbox）：不能静默跳过
            self._blackout_page(page, block_index,
                                block.kind if block is not None else "unknown", hits)
            return
        width, height = self.page_px.get(page, (0, 0))
        if width <= 0 or height <= 0:
            self._blackout_page(page, block_index, block.kind, hits)
            return
        self.hit_blocks += 1
        lines_in = _lines_inside(block.bbox, self.lines_by_page.get(page, []))
        per_line, unmatched = _locate_block(block, hits, lines_in)
        local_unplaced = self.add_line_hits(page, per_line, width, height)
        if unmatched and self.tile_retry:
            unmatched = self._retry_unmatched(page, block, unmatched, width, height, local_unplaced)
        if local_unplaced:
            # 行级框被裁空/为空而没落块的命中：并入未定位残差，走整块兜底
            unmatched = list(unmatched)
            seen_u = set(unmatched)
            for item in local_unplaced:
                if item not in seen_u:
                    unmatched.append(item)
                    seen_u.add(item)
        if unmatched:
            self._fallback_block(page, block, unmatched)

    def _fallback_block(self, page: int, block, unmatched) -> None:
        """兜底：整个块涂黑（安全优先），说明里单独告警。"""
        pad = 2.0
        bbox = block.bbox
        width, height = self.page_px.get(page, (0, 0))
        self.fallback_blocks.append({"page": page, "block": block.index,
                                     "kind": block.kind, "count": len(unmatched)})
        self.pages[page - 1]["rects"].append((
            max(0.0, bbox[0] * width - pad), max(0.0, bbox[1] * height - pad),
            min(float(width), bbox[2] * width + pad), min(float(height), bbox[3] * height + pad)))
        for item in unmatched:
            if len(item) >= 5:
                _s, _e, code, label, raw = item[:5]
                self.add_note(page, code, label, raw)

    # ------------------------------------------------------------ 密表重识别
    def _retry_unmatched(self, page: int, block, unmatched, width: int, height: int,
                         local_unplaced) -> Any:
        """块内仍有未定位命中：注入的 tile_ocr，或页级方向瓦片重识别 + 二次读法。"""
        if self.tile_ocr is not None:
            per_line2, unmatched2 = _locate_block(block, unmatched, self.tile_ocr(page, block.bbox))
            local_unplaced.extend(self.add_line_hits(page, per_line2, width, height))
            return unmatched2
        # 密表块重识别：按「页级方向偏好」逐方向做瓦片 OCR（结果按块/方向缓存）；
        # 每个方向都继续做片段覆盖/列条带，以「最终剩余」最少的为准，
        # 任一方向清空即停。不再做每块 3 次整块探测 OCR（那一步纯属白读）。
        if self.crop_cache is None:
            self.crop_cache = _PageCropCache(self.src, scale=self.scale, hi_factor=2.0)
        crop = self.crop_cache.crop(page, block.bbox)
        if not crop.size:
            return unmatched
        engine = _get_engine()
        rem_in = unmatched
        best = self._best_direction(page, block, engine, crop, rem_in, width, height)
        best_rot = "0"
        if best is not None:
            per_line2, piece_per, strips, unmatched, best_rot = best
            if len(unmatched) < len(rem_in):
                votes = self.page_dir_votes.setdefault(page, {})
                votes[best_rot] = votes.get(best_rot, 0) + 1
            if per_line2:
                local_unplaced.extend(self.add_line_hits(page, per_line2, width, height))
            if piece_per:
                local_unplaced.extend(self.add_line_hits(page, piece_per, width, height))
            self.pages[page - 1]["rects"].extend(strips)
        # 二次读法：换一个放大倍率（2.0→2.6）只重读最优方向；残余更少才采纳。
        # 不同倍率的检测框/识别结果互补（16/19 位账号在 2.0 倍下拼不回、2.6 倍能拼回）。
        if unmatched:
            unmatched = self._second_read(page, block, engine, unmatched, width, height,
                                          local_unplaced, best_rot)
        return unmatched

    def _best_direction(self, page: int, block, engine, crop, rem_in,
                        width: int, height: int):
        """逐方向瓦片 OCR 试定位，返回剩余最少的 (per_line, piece_per, strips, rem, rot)。"""
        bbox = block.bbox
        best = None  # (per_line, piece_per, strips, rem, rot)
        init_dir = _page_initial_direction(self.lines_by_page.get(page, []),
                                           self.page_px.get(page))
        dirs = _direction_order(self.page_dir_votes.get(page), init_dir)
        for rot in dirs:
            tkey = (page, tuple(round(v, 4) for v in bbox), rot,
                    round(float(self.scale) * 2.0, 3), 960, 2.0)
            retry_lines = self.tile_cache.get(tkey)
            if retry_lines is None:
                retry_lines = _lines_from_rotated_tiles(engine, crop, rot, bbox, page)
                self.tile_cache[tkey] = retry_lines
            per_line2, rem = _locate_block(block, rem_in, retry_lines)
            piece_per, strips, rem_final = (None, [], rem)
            if rem:
                piece_per, strips, rem_final = _locate_by_pieces(
                    block, rem, retry_lines, width, height)
            if best is None or len(rem_final) < len(best[3]):
                best = (per_line2, piece_per, strips, rem_final, rot)
            if not rem_final:
                break
        return best

    def _second_read(self, page: int, block, engine, unmatched, width: int, height: int,
                     local_unplaced, best_rot: str):
        """按最优方向、2.6 倍放大再读一次；残余更少才采纳，返回（可能更新的）残差。"""
        bbox = block.bbox
        self.second_tried += 1
        alt_hf = 2.6
        akey = (page, tuple(round(v, 4) for v in bbox), best_rot,
                round(float(self.scale) * alt_hf, 3), 960, alt_hf)
        alt_lines = self.tile_cache.get(akey)
        if alt_lines is None:
            alt_crop = self.crop_cache.crop(page, bbox, hi_factor=alt_hf)
            alt_lines = (_lines_from_rotated_tiles(engine, alt_crop, best_rot, bbox, page)
                         if alt_crop.size else [])
            self.tile_cache[akey] = alt_lines
        if not alt_lines:
            return unmatched
        pl3, rem3 = _locate_block(block, unmatched, alt_lines)
        pp3, strips3, rem4 = (None, [], rem3)
        if rem3:
            pp3, strips3, rem4 = _locate_by_pieces(block, rem3, alt_lines, width, height)
        if len(rem4) < len(unmatched):
            self.second_helped += 1
            if pl3:
                local_unplaced.extend(self.add_line_hits(page, pl3, width, height))
            if pp3:
                local_unplaced.extend(self.add_line_hits(page, pp3, width, height))
            self.pages[page - 1]["rects"].extend(strips3)
            return rem4
        return unmatched


def scan_plan(src: str, opts: Optional[Dict[str, Any]] = None, scale: float = 2.0,
              layout: Optional[LayoutDocument] = None,
              lines: Optional[Sequence[ScanLine]] = None,
              page_px: Optional[Dict[int, Tuple[int, int]]] = None,
              tile_ocr: Optional[Callable[[int, Tuple[float, float, float, float]], List[ScanLine]]] = None,
              tile_retry: bool = True,
              progress: Optional[Callable[[int, int], None]] = None):
    """算扫描件打码方案，不落盘。

    返回 (res, pages, scan_lines, meta)：
      pages[i] = {"index", "rects": [(x0,y0,x1,y1) 像素坐标], "notes": [...]}
      meta = {"fallback_blocks": [{"page", "block", "kind", "count"}], "hit_blocks": N}
    """
    layout = _require_layout(src, layout)
    if lines is None:
        lines, page_px = recognize_pages(src, scale=scale, progress=progress)
    lines = list(lines)

    total, page_px = _fill_page_px(src, scale, page_px)
    pages = [{"index": i, "rects": [], "notes": []} for i in range(total)]
    layout, coverage_gaps, blackout_pages = _plan_coverage(layout, total, page_px, pages)

    res, hits_by_block = _detect(layout, opts)
    planner = _ScanPlanner(src=src, layout=layout, page_px=page_px, pages=pages, total=total,
                           scale=scale, lines=lines, tile_ocr=tile_ocr, tile_retry=tile_retry,
                           blackout_pages=blackout_pages)
    planner.run(hits_by_block)
    planner.close()
    return res, pages, lines, planner.meta(coverage_gaps)


def _fallback_section(meta: Dict[str, Any]) -> str:
    blocks = meta.get("fallback_blocks") or []
    gaps = meta.get("coverage_gaps") or []
    clipped = int(meta.get("clipped_rects") or 0)
    if not blocks and not gaps and not clipped:
        return ""
    reason_cn = {"missing_layout": "缺少解析页（抽页解析或解析缺页）",
                 "no_usable_blocks": "该页解析结果没有可用文字块",
                 "partial_layout": "解析结果不是整本（抽页解析），页号无法对应原页"}
    lines = ["", "## 五、整块遮盖告警", ""]
    if gaps:
        lines += ["以下页的 MinerU 解析结果缺失或不完整，**整页已按「安全优先」涂黑**；"
                  "请先对全本重新解析后再打码（整页涂黑可读性差，但不会漏脱）：", "",
                  "| 页 | 原因 | 已整页涂黑 |", "|---|---|---|"]
        for g in gaps:
            lines.append("| %d | %s | %s |" % (
                g["page"], reason_cn.get(g.get("reason", ""), g.get("reason", "")),
                "是" if g.get("blackout") else "否（无法取得页尺寸，请人工核对）"))
        lines.append("")
    if clipped:
        lines += ["另有 **%d** 处行级定位框为空或被裁空（未落成遮挡块），"
                  "已计入残差并按整块兜底；下列告警即包含这些命中：" % clipped, ""]
    if blocks:
        lines += ["以下文字块在行级定位（含密表瓦片重识别、不同倍率二次读法）后仍有命中无法逐字对上，"
                  "已按「安全优先」把整块涂黑。这些位置可能多盖了同块的无关文字，请人工核对：", "",
                  "| 页 | 块序号 | 类型 | 未定位命中数 |", "|---|---|---|---|"]
        for b in blocks:
            lines.append("| %d | %d | %s | %d |" % (b["page"], b["block"], b["kind"], b["count"]))
    return "\n".join(lines) + "\n"


def redact_scan(src: str, out_pdf: Optional[str] = None, opts: Optional[Dict[str, Any]] = None,
                scale: float = 2.0, style: str = "black",
                note_path: Optional[str] = None,
                layout: Optional[LayoutDocument] = None,
                lines: Optional[Sequence[ScanLine]] = None,
                page_px: Optional[Dict[int, Tuple[int, int]]] = None,
                tile_ocr: Optional[Callable[[int, Tuple[float, float, float, float]], List[ScanLine]]] = None,
                tile_retry: bool = True,
                progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """一步到位：检测 → 行级定位（必要时瓦片重识别）→ 渲染黑块 → 自检 → 写说明。"""
    res, pages, scan_lines, meta = scan_plan(
        src, opts, scale=scale, layout=layout, lines=lines, page_px=page_px,
        tile_ocr=tile_ocr, tile_retry=tile_retry, progress=progress)
    if out_pdf is None:
        stem = os.path.splitext(os.path.basename(src))[0]
        suffix = "_标注.pdf" if style == "box" else "_打码.pdf"
        try:
            import mineru_core as _core
            base_dir = _core.output_dir_for(src)
        except (ImportError, AttributeError):  # 兜底：异常降级，继续后续流程
            base_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
            os.makedirs(base_dir, exist_ok=True)
        out_pdf = os.path.join(base_dir, stem + suffix)
    out_pdf = R._unique_path(out_pdf)
    stats: Dict[str, Any] = {}
    R.render(src, pages, out_pdf, scale=scale, style=style, stats=stats)
    planned_wm = sum(len(p.get("wm") or []) for p in pages)
    wm_handled = None
    if style != "box":
        wm_handled = stats.get("wm_erased", 0) + stats.get("wm_fallback", 0)
    ok, msg = R.verify(
        out_pdf, style=style, expect_pages=len(pages),
        planned_rects=sum(len(p["rects"]) for p in pages),
        drawn_rects=stats.get("drawn"),
        planned_wm=planned_wm or None, wm_handled=wm_handled,
        wm_fallback=stats.get("wm_fallback"),
        wm_fallback_rects=stats.get("wm_fallback_rects"))
    note = R.build_note(src, out_pdf, res, pages, ok, msg, stats=stats)
    note = note.replace(
        "| 生成时间 |",
        "| 生成方式 | 扫描件 OCR 坐标打码（MinerU 块文本检测 + PP-OCRv6 行框定位） |\n| 生成时间 |", 1)
    note = note.replace(
        "| 水印擦除 |",
        "| 水印处理 |", 1)
    tail = _fallback_section(meta)
    if tail:
        note = note.rstrip("\n") + "\n" + tail
    if note_path is None:
        note_path = os.path.splitext(out_pdf)[0] + "_说明.md"
    import fsutil as _fsutil
    _fsutil.atomic_write_text(note_path, note, encoding="utf-8", newline="")
    return {"pdf": out_pdf, "note": note_path, "res": res, "pages": pages,
            "safe": ok, "msg": msg, "scan_lines": scan_lines, "meta": meta,
            "stats": stats}
