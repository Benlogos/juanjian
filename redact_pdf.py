# -*- coding: utf-8 -*-
"""影像打码：把脱敏结果盖回 PDF 原页。

【为什么是"栅格化"而不是"画个黑框压上去"】
绝大多数 PDF 打码工具的做法是在页面上叠一个黑色矩形。那样做，原来的
文字层还在文件里 —— 随便什么人用阅读器框选、复制、或者换个工具提取，
就能把"已经打码"的内容一个字不差地捞出来。那不算脱敏，只算遮挡。

所以这里的做法是：整页渲染成位图，在位图上画块，再重新组装成 PDF。
代价是丢掉了文字层（文件变大、不能搜索），但换来的是"盖不住的东西
就不存在于文件里"。对脱敏件来说这笔交易是划算的。

【精度取决于原始文件有没有文字层】
  · 有文字层（Word 导出、律所系统生成的 PDF）→ 逐字符坐标，能精确地
    只盖「赵某某」三个字，其余不动。
  · 纯扫描件（手机拍照、扫描仪出的图）→ 没有文字层，没有字符坐标。
    这种情况本模块直接报错退出，不猜。猜的结果是"以为盖住了其实没盖"，
    比报错危险得多。扫描件请走 `redact_scan.py`（GUI 打码流程会自动转入）。
"""
import os

import pypdfium2 as pdfium

import desensitize_core as D
import fsutil

#: 兜底输出目录（正常走 output_dir_for：原文件旁 output\ 或用户设置的固定目录）
_OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")

#: 每行字符框合并时允许的垂直容差（相对字高）。中文行内字符高低不齐，
#: 上标、标点、不同字号的混排都会让 y 中心上下浮动，卡太死会把同一行
#: 拆成好几块，视觉上像一串方糖。
_ROW_TOL = 0.55

#: 黑块相对字符框外扩的比例。OCR/字体的墨迹通常略小于字符框，
#: 不外扩的话文字边缘会露出细细一圈白边，放大看能认出字形。
_PAD_RATIO = 0.06


class NoTextLayer(Exception):
    """这份 PDF 没有文字层（纯扫描件），拿不到字符坐标。"""


def _page_offsets(doc):
    """每页文本 + 该页在全文中的起始偏移。

    全文拼接是为了让脱敏引擎能像处理普通长文一样跑 —— 它靠"全文重复
    出现次数"判断一个候选是不是人名，按页切开单独跑会把这种统计打碎。
    """
    parts, offs = [], []
    for i in range(len(doc)):
        tp = doc[i].get_textpage()
        n = tp.count_chars()
        offs.append(sum(len(p) for p in parts))
        parts.append(tp.get_text_range(0, n) if n else "")
    return parts, offs, "".join(parts)


#: 判定"这页的文字层只是水印/页眉"时，去重后剩下几种不同文本。
#: 实测的真实水印卷宗：多页里绝大多数有字，distinct 只有 **1** 种
#: （每页都是同一串「某某院_某某某+执业证号」，一条重复三遍）。
_WM_DISTINCT_MAX = 2


def _is_stamp_layer(parts):
    """文字层是不是只盖了一层水印，正文其实是扫描图。

    【为什么必须单独识别这一种】`big.strip()` 非空就放行，于是"有水印的
    扫描件"会一路绿灯走下去：抽不出任何实体、命中 0 处、渲染出一份
    一个块都没盖的多页文件。**这比直接报错危险得多** —— 用户拿到
    一份看着像成品的文件，以为已经脱敏，实际上一页都没动。

    【判据为什么是"重复度"而不是"字符数"】字符数定不了阈值：封面、
    分隔页、手写页本来就没几个字。而水印的特征是**每页一模一样** ——
    多页里只有 1~2 种不同内容。正常卷宗哪怕全是表格，每页内容也不
    会重复。

    另外要求"页面上有图像对象"：纯文字 PDF 偶尔也有重复段落（模板函件、
    空白表格），但它们是真的文字层，坐标能用，不该拦。
    """
    texts = []
    for p in parts:
        t = "".join((p or "").split())
        if t:
            texts.append(t)
    if len(texts) < 3:
        return False
    if len(set(texts)) > _WM_DISTINCT_MAX:
        return False
    return True


def _has_image(doc):
    """页面上有没有图像对象。用来确认"正文是图、文字层是壳"。

    对象类型取值来自 PDFium 的 FPDF_PAGEOBJ_*：
    1=文字 2=路径 3=图像 4=阴影 5=表单。不同版本的 `pageobject.type`
    有时是 IntEnum、有时是裸 int，`.name` 还可能不存在，所以统一按
    字符串比 —— 只认 `.name` 的话这里会一直返回 False，判定就悄悄失效了。
    """
    def _kind(obj):
        t = getattr(obj, "type", None)
        nm = getattr(t, "name", None)
        if nm:
            return str(nm)
        return str(t)

    try:
        for i in range(min(len(doc), 3)):
            for obj in doc[i].get_objects():
                if _kind(obj) in ("3", "FPDF_PAGEOBJ_IMAGE", "IMAGE"):
                    return True
    except Exception:
        # 对象枚举在个别版本上不支持；拿不到就不据此判定，
        # 交给"重复度"那一条单独下结论。
        return False
    return False


def _assert_real_text(doc, parts):
    """文字层只是水印时装死不行，必须把话说清楚。

    报的错和"完全没有文字层"是同一类，但说明要分开写：用户看到
    「没有文字层」再去翻文件，明明白白能看到水印文字，会觉得工具在胡说。
    """
    if not _is_stamp_layer(parts):
        return
    if not _has_image(doc):
        return
    kinds = {}
    for p in parts:
        t = "".join((p or "").split())
        if t:
            kinds[t] = kinds.get(t, 0) + 1
    sample = max(kinds, key=kinds.get) if kinds else ""
    raise NoTextLayer(
        "这份 PDF 的文字层只有水印（每页都是同一串「%s…」），"
        "正文其实是扫描图，没有字符坐标。\n\n"
        "打码要精确知道每个字在页面上的位置。文字层只有水印的话，"
        "能定位的只有那串水印 —— 正文一个字都盖不到，成品看起来像"
        "处理过了，实际上完全没脱敏。所以这里直接拒绝，不出文件。\n\n"
        "这份的出路是用 OCR 重做一份带文字层的 PDF，或者改用文字脱敏"
        "（md 稿）后另行排版。" % sample[:18])


def _glyph_boxes(tp, s, e):
    """页内字符区间 [s, e) 的逐字框（PDF 坐标，跳过零宽字符）。"""
    out = []
    n = tp.count_chars()
    for i in range(max(0, s), min(e, n)):
        x0, y0, x1, y1 = tp.get_charbox(i)
        if x1 - x0 <= 0.01 or y1 - y0 <= 0.01:
            continue
        out.append((x0, y0, x1, y1))
    return out


def _is_slanted_line(boxes):
    """字符中心是否沿一条明显斜线排布（OCR 斜排水印的典型形态）。

    普通横排文字 y 中心基本不动；斜排水印每个字沿斜线依次抬升/下降，
    且 x 单调递增。这里只做几何初判，调用方还要结合「同一写法在全文
    重复出现」；渲染时还会确认墨色确实是浅灰水印，不是的话回退黑块。
    """
    if len(boxes) < 2:
        return False
    centers = [((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0) for b in boxes]
    heights = sorted(b[3] - b[1] for b in boxes)
    med_h = heights[len(heights) // 2]
    dx = centers[-1][0] - centers[0][0]
    dy = centers[-1][1] - centers[0][1]
    if dx <= 0 or med_h <= 0:
        return False
    steps = list(zip(centers, centers[1:], strict=False))
    right = sum(1 for a, b in steps if b[0] > a[0])
    if right < 0.7 * len(steps):
        return False
    return abs(dy) >= 0.30 * med_h and abs(dy) / dx >= 0.15


def _char_boxes(tp, s, e, page_h, scale):
    """页内字符区间 [s, e) → 按行分组的矩形（图像坐标，y 轴朝下）。

    分行的理由：一个实体被换行切断时（机构名在 PDF 里几乎必然被切断），
    取所有字符框的外接矩形会得到一个大方块，把两行之间的空白、以及
    同行的其它内容一起盖掉。按行切，就是两个贴合的条。
    """
    rows = []
    for i in range(s, e):
        if i < 0 or i >= tp.count_chars():
            continue
        x0, y0, x1, y1 = tp.get_charbox(i)
        # 零宽字符（空格、换行、制表）没有可见墨迹。它们的 charbox 是
        # 一个退化的点，混进并集会把矩形拉长到行尾 —— 这正好是"盖了
        # 半页"的成因。
        if x1 - x0 <= 0.01 or y1 - y0 <= 0.01:
            continue
        rows.append((x0, y0, x1, y1))

    if not rows:
        return []

    # 按 y 中心从下到上（PDF 坐标 y 越大越靠上）分组。逐行扫描而不是按
    # 中心排序后聚类：字符本来就按阅读顺序返回，扫描一遍即可，也不必
    # 假设任何排序。
    groups = []
    for box in rows:
        cy = (box[1] + box[3]) / 2.0
        h = box[3] - box[1]
        hit = None
        for g in groups:
            if abs(g["cy"] - cy) <= max(h, g["h"]) * _ROW_TOL:
                hit = g
                break
        if hit is None:
            groups.append({"cy": cy, "h": h,
                           "x0": box[0], "y0": box[1],
                           "x1": box[2], "y1": box[3]})
        else:
            hit["x0"] = min(hit["x0"], box[0])
            hit["y0"] = min(hit["y0"], box[1])
            hit["x1"] = max(hit["x1"], box[2])
            hit["y1"] = max(hit["y1"], box[3])
            hit["cy"] = (hit["cy"] + cy) / 2.0

    out = []
    for g in groups:
        h = g["y1"] - g["y0"]
        pad = max(1.0, h * _PAD_RATIO)
        x0 = (g["x0"] - pad) * scale
        x1 = (g["x1"] + pad) * scale
        # PDF 原点在左下，位图原点在左上 —— 这里翻转。
        y0 = (page_h - (g["y1"] + pad)) * scale
        y1 = (page_h - (g["y0"] - pad)) * scale
        out.append((x0, y0, x1, y1))
    return out


def has_real_text_layer(src):
    """快速判断这份 PDF 是否有可用的真实文字层（供打码前「要不要先解析」引导用）。

    只读文字层，不跑脱敏、不渲染；与 candidates/plan 的 NoTextLayer 判据一致：
    没字、或者只有每页重复的水印文字层 + 页面图像，都算没有。
    解析失败按「有文字层」处理，交给后续原流程报真实错误。
    """
    doc = pdfium.PdfDocument(src)
    try:
        parts, _offs, big = _page_offsets(doc)
        if not big.strip():
            return False
        if _is_stamp_layer(parts) and _has_image(doc):
            return False
        return True
    finally:
        doc.close()


def candidates(src, opts=None):
    """列出这份 PDF 里"不干预的话会被打码"的全部对象，供动手前挑一遍。

    返回 [{"raw", "kind", "count", "label"}]，按类型分组、组内按次数降序。
    `count` 是这一处会被盖几个块 —— 用户决定要不要保留时，这一栏比原文
    本身更有参考价值：盖 8 处的一般是当事人，盖 1 处的多半是背景信息。

    【为什么必须有这个入口】打码是一键的，出了结果才知道打了什么。
    简历、投标件这类材料恰恰是"有些信息故意要露出来"（工作经历、
    代理人、执业证号都是加分项），等打完才发现「工作单位被打黑了」，
    只能整份重来。

    【为什么用 desensitize 的 spans 统计，而不是自己数】自己数会数错。
    同一家公司先以全称出现、再以简称出现，实体表里是两条但字符串不同；
    一个地址被 PDF 断成两行，字面 count 查不到。而 `res.spans` 是消歧、
    合并、编号之后的最终落点 —— **它有多少条，成品上就有多少个块**。
    清单和实际打出来的东西必须一一对应，否则用户按清单挑完，成品仍然
    多打了几个没列出来的地方，这张清单就成了误导。

    【为什么忽略用户已设的 manual】这里要回答的是"什么都不干预会打哪些"。
    若带上已有的 keep，被保留的条目就不会出现在清单里，用户想改回来
    也没处点。清单要的是全集。
    """
    opts = dict(opts or {})
    doc = pdfium.PdfDocument(src)
    try:
        parts, offs, big = _page_offsets(doc)
        if not big.strip():
            raise NoTextLayer(
                "这份 PDF 没有文字层（很可能是扫描件或拍照件），"
                "列不出可脱敏的对象。")
        # 文字层只有水印的扫描件也会让上面那句放行 —— 必须在"列清单"
        # 这一步就拦住，否则用户会看到一张空清单，以为文件里没有敏感
        # 信息，而不是"这份文件打不了码"。
        _assert_real_text(doc, parts)
        bare = {k: v for k, v in opts.items() if k not in ("manual", "keep")}
        bare["manual"] = []
        res = D.desensitize(big, bare)

        seen, kind_of, name_of, order = {}, {}, {}, []
        for e in res.entities:
            kind_of[e.raw] = e.kind
            name_of[e.raw] = D._KIND_CN.get(e.kind, "其他")
        for (_s, _e_end, _code, label, raw) in res.spans:
            if raw not in seen:
                order.append(raw)
                name_of.setdefault(raw, label or "其他")
            seen[raw] = seen.get(raw, 0) + 1
        # 没被最终落点覆盖的实体（被更长的区间压掉了）不进清单：
        # 它们本来就不会被盖。
        order = [r for r in order if seen.get(r)]

        # 分组和 kind 一律按**显示名**反推，不单看 entity.kind。
        # 同一家公司先以全称、再以简称出现时，简称那条不在实体表里
        # （被合并成全称的别名了）。只看 entity.kind 的话它查不到，
        # 就落进 `kind_of.get(r, "number")` 的默认值 —— 一家公司被标成
        # "号码"，在清单里排到身份证后面，用户根本不会去那儿找它。
        _lbl2kind = {"姓名": "person", "裁判机构": "judicial",
                     "国家机关": "gov", "单位名称": "org",
                     "自定义词条": "custom", "地址": "addr"}
        # 排序分组：地址又长又多，排最后，别把真正要看的单位名淹掉。
        _group = {"姓名": 0, "裁判机构": 1, "国家机关": 1, "单位名称": 1,
                  "自定义词条": 2, "地址": 3}

        def _kind(r):
            return kind_of.get(r) or _lbl2kind.get(name_of.get(r), "number")

        def _rank(d):
            return _group.get(d["label"], 4)

        rows = [{"raw": r, "kind": _kind(r),
                 "count": seen[r], "label": name_of.get(r, "其他")}
                for r in order]
        rows.sort(key=lambda d: (_rank(d), -d["count"], d["raw"]))
        return rows
    finally:
        doc.close()


def plan(src, opts=None, scale=2.0):
    """算打码方案，不落盘。返回 [(页号, [矩形, ...], [备注])]，方便先预览。

    矩形是图像坐标（左上原点）。备注用来解释"这里为什么有个块"，
    最后会写进说明文件 —— 不然拿到成品的人只看到一片黑，无从核对。
    """
    opts = dict(opts or {})
    doc = pdfium.PdfDocument(src)
    try:
        parts, offs, big = _page_offsets(doc)
        if not big.strip():
            raise NoTextLayer(
                "这份 PDF 没有文字层（很可能是扫描件或拍照件）。"
                "拿不到字符坐标就无法确定该盖哪里，本工具不做猜测。"
                "请先用 OCR 转成带文字层的 PDF，或改用文字版材料。")
        # 见 _assert_real_text：文字层只有水印时，命中的会是 0 处，
        # 但流程不会报错，最后交出一份 "块数 0" 的成品。
        _assert_real_text(doc, parts)

        res = D.desensitize(big, opts)

        pages = []
        for i in range(len(doc)):
            pg = doc[i]
            pages.append({
                "index": i,
                "w": pg.get_width(),
                "h": pg.get_height(),
                "rects": [],
                "notes": [],
            })

        raw_counts = {}
        for sp in res.spans:
            raw_counts[sp[4]] = raw_counts.get(sp[4], 0) + 1

        for (s, e, code, label, raw) in res.spans:
            # 一个实体可能被页边界切断，按页切开分别处理，不要丢。
            repeated = raw_counts.get(raw, 0) >= 2
            for i, o in enumerate(offs):
                end = o + len(parts[i])
                a, b = max(s, o), min(e, end)
                if a >= b:
                    continue
                tp = doc[i].get_textpage()
                page_w, page_h = pages[i]["w"], pages[i]["h"]
                glyphs = _glyph_boxes(tp, a - o, b - o)
                # 斜排水印：文字层里每个字都是旋转后的方形外框，按普通横排
                # 行分组会拼出横跨正文的巨块。改记「擦除框」，渲染时只擦掉
                # 浅灰水印像素，不涂黑正文；非浅灰（擦不掉）自动回退黑块。
                if repeated and _is_slanted_line(glyphs):
                    wm_boxes = []
                    for (x0, y0, x1, y1) in glyphs:
                        cx0, cy0 = max(0.0, x0), max(0.0, y0)
                        cx1, cy1 = min(page_w, x1), min(page_h, y1)
                        if cx1 - cx0 <= 0.01 or cy1 - cy0 <= 0.01:
                            continue
                        wm_boxes.append((
                            cx0 * scale, (page_h - cy1) * scale,
                            cx1 * scale, (page_h - cy0) * scale))
                    fallback = _char_boxes(tp, a - o, b - o, page_h, scale)
                    if wm_boxes:
                        pages[i].setdefault("wm", []).append({
                            "boxes": wm_boxes, "fallback": fallback,
                            "label": label, "code": code or "（标注）",
                            "raw": raw})
                    if a == s:
                        pages[i]["notes"].append(
                            {"label": label, "code": code or "（标注）",
                             "raw": raw, "method": "watermark"})
                    continue
                rects = [r for r in _char_boxes(tp, a - o, b - o, page_h, scale)
                         if _touches_page(r, page_w * scale, page_h * scale)]
                if not rects:
                    continue
                pages[i]["rects"].extend(rects)
                # 只在这条实体的第一页记一次备注，免得同一个代号写两遍。
                if a == s:
                    pages[i]["notes"].append(
                        {"label": label, "code": code or "（标注）", "raw": raw})
        return res, pages
    finally:
        doc.close()


#: 「浅灰水印」像素判定：亮度区间 + 中性灰（避免误伤彩色印章）
#:
#: 【为什么下界必须等于 _WM_DARK】上一版是 115 / 120 两档：灰度落在 [115,120)
#: 的水印像素"既不算深色保护区、又不算可擦目标"——结果字芯整片留在页面上，
#: 只擦掉了边缘抗锯齿，擦除计数却算成功（第二轮审查 P1-2 探针：0.45/0.46
#: 灰阶时水印框内残留 3698/3884 个非白像素，verify 仍判 safe）。两档之间
#: 不留缝：不深于正文阈值的浅灰像素一律可擦，擦完还要复核框内残墨。
_WM_GRAY_LO = 115.0
_WM_GRAY_HI = 252.0
_WM_BG_MARGIN = 3.0
_WM_DARK = 115.0
_WM_NEUTRAL_SPREAD = 18
_WM_MIN_PER_CHAR = 25


def _erase_watermark_layer(img, entries):
    """把斜排浅灰水印的墨迹从位图里直接擦成白色。

    只处理每个水印 span 的字符框内部：亮度不深于正文阈值（_WM_DARK）、且不
    紧邻深色正文笔画的像素才擦（正文黑字及其抗锯齿边原样保留）。
    逐个 span 统计可擦像素量：够多才采纳擦除；采纳前再复核**擦完之后框里
    没有残墨**（彩色/非中性像素等擦不掉的东西）；不满足就整条回退黑块遮盖。

    返回 (img, failed_entries, removed_pixels)。
    """
    import numpy as np
    from PIL import Image, ImageFilter

    arr = np.array(img)
    gray = arr.mean(axis=2, dtype=np.float32)
    spread = np.ptp(arr, axis=2)
    H, W = gray.shape
    bg = float(np.percentile(gray, 90))
    hi = min(_WM_GRAY_HI, bg - _WM_BG_MARGIN)
    if hi <= _WM_GRAY_LO + 8:
        return img, list(entries), 0
    dark = gray < _WM_DARK
    if dark.any():
        near_dark = np.asarray(
            Image.fromarray((dark * 255).astype("uint8"), mode="L")
            .filter(ImageFilter.MaxFilter(5))) > 0
    else:
        near_dark = np.zeros((H, W), dtype=bool)
    target = ((~near_dark) & (gray >= _WM_GRAY_LO) & (gray <= hi)
              & (spread <= _WM_NEUTRAL_SPREAD))
    if not target.any():
        return img, list(entries), 0
    # 擦不掉的「可见墨迹」：比底色暗、又不是被保护的深色正文 → 彩色像素等。
    # （深色正文 near_dark 不算残墨；被擦掉的目标像素擦完就是底色。）
    stubborn = (~near_dark) & (gray < hi) & (~target)

    def _slices(box, pad=2):
        x0 = max(0, int(box[0]) - pad)
        y0 = max(0, int(box[1]) - pad)
        x1 = min(W, int(box[2]) + pad + 1)
        y1 = min(H, int(box[3]) + pad + 1)
        return x0, y0, x1, y1

    failed = []
    mask = np.zeros((H, W), dtype=bool)
    for entry in entries:
        boxes = entry.get("boxes") or []
        cnt = 0
        for box in boxes:
            x0, y0, x1, y1 = _slices(box)
            if x1 > x0 and y1 > y0:
                cnt += int(target[y0:y1, x0:x1].sum())
        if cnt < max(60, _WM_MIN_PER_CHAR * len(boxes)):
            failed.append(entry)
            continue
        # 复核：框内除了「将被擦掉的目标像素」与「受保护的深色正文」，
        # 不能再有别的东西（彩色像素、过暗挂不进保护区的像素都算）。
        stubborn_cnt = 0
        for box in boxes:
            x0, y0, x1, y1 = _slices(box)
            if x1 > x0 and y1 > y0:
                stubborn_cnt += int(stubborn[y0:y1, x0:x1].sum())
        tol = max(6, int(cnt * 0.02))
        if stubborn_cnt > tol:
            failed.append(entry)
            continue
        for box in boxes:
            x0, y0, x1, y1 = _slices(box)
            if x1 > x0 and y1 > y0:
                mask[y0:y1, x0:x1] = True
    hit = target & mask
    removed = int(hit.sum())
    if removed:
        arr[hit] = int(round(min(255.0, max(0.0, bg))))
        img = Image.fromarray(arr, mode="RGB")
    return img, failed, removed


def _touches_page(rect, W, H):
    """矩形裁到页面后可绘制区域是否还有至少 1px（页外 OCR 幽灵文字直接跳过）。"""
    x0, y0, x1, y1 = rect
    if x1 - x0 < 1 or y1 - y0 < 1:
        return False
    return (min(W, x1) - max(0.0, x0) >= 1
            and min(H, y1) - max(0.0, y0) >= 1)


def render(src, pages, out_pdf, scale=2.0, style="black", color="#000000", stats=None):
    """按方案渲染并写出 PDF。

    style="black" 涂黑（正式脱敏件）；"box" 只画红框不遮挡（人工核验用。
    核验用的版本仍然是栅格化的 —— 它本来就不该当成品流转，verify 会强制判不安全）。

    流式写出：一次只保留当前页位图（写单页临时 PDF 后导入输出文档再释放），
    不再把所有页的 RGB 位图同时攒在内存里（200+ 页卷宗原来的峰值上 GB）。
    stats（可选 dict）回填 {"drawn", "clipped", "pages"} 供 verify 核对。
    页计划里带 "wm"（斜排浅灰水印）时，优先擦除水印墨迹；擦不动才回退黑块，
    并额外回填 wm_erased / wm_fallback / wm_removed_px。
    """
    import tempfile
    dpi = max(72, int(round(72 * scale)))
    drawn = 0
    clipped = 0
    wm_total = sum(len(p.get("wm") or []) for p in pages)
    wm_erased = 0
    wm_fallback = 0
    wm_removed = 0
    wm_fallback_rects = 0
    doc = pdfium.PdfDocument(src)
    out_doc = None
    try:
        with tempfile.TemporaryDirectory(prefix="jj-redact-") as work:
            for pos, p in enumerate(pages):
                bmp = doc[p["index"]].render(scale=scale)
                try:
                    img = bmp.to_pil().convert("RGB")
                finally:
                    try:
                        bmp.close()
                    except Exception:  # 兜底：刷新/绘制失败不阻断响应
                        pass
                try:
                    wm_entries = p.get("wm") or []
                    failed_wm = []
                    if wm_entries and style != "box":
                        img, failed_wm, removed = _erase_watermark_layer(img, wm_entries)
                        wm_erased += len(wm_entries) - len(failed_wm)
                        wm_fallback += len(failed_wm)
                        wm_removed += removed
                    dr = _drawer(img)
                    W, H = img.size
                    # box 核验版把水印 span 的原黑块框也画出来；正式版只画
                    # 普通遮挡块 + 擦不掉的水印回退块。
                    box_extra = []
                    if style == "box":
                        for e in wm_entries:
                            box_extra.extend(e.get("fallback") or [])
                    for (x0, y0, x1, y1) in list(p["rects"]) + box_extra:
                        # 完全落在页外 / 本身为空 / 裁剪后不足 1 像素：记为未落块，
                        # 不能把页外矩形硬压成贴边 1px 假块蒙混过关。
                        if (x1 <= 0 or y1 <= 0 or x0 >= W or y0 >= H
                                or x1 - x0 < 1 or y1 - y0 < 1):
                            clipped += 1
                            continue
                        x0 = max(0, x0)
                        y0 = max(0, y0)
                        x1 = min(W, x1)
                        y1 = min(H, y1)
                        if x1 - x0 < 1 or y1 - y0 < 1:
                            clipped += 1
                            continue
                        if style == "box":
                            dr.rectangle([x0, y0, x1, y1], outline="#e01b24", width=2)
                        else:
                            dr.rectangle([x0, y0, x1, y1], fill=color)
                        drawn += 1
                    if style != "box" and failed_wm:
                        for e in failed_wm:
                            for (x0, y0, x1, y1) in e.get("fallback") or []:
                                x0 = max(0, x0)
                                y0 = max(0, y0)
                                x1 = min(W, x1)
                                y1 = min(H, y1)
                                if x1 - x0 < 1 or y1 - y0 < 1:
                                    continue
                                dr.rectangle([x0, y0, x1, y1], fill=color)
                                wm_fallback_rects += 1
                    part_path = os.path.join(work, "page_%05d.pdf" % pos)
                    img.save(part_path, "PDF", resolution=dpi)
                finally:
                    try:
                        img.close()
                    except Exception:  # 兜底：刷新/绘制失败不阻断响应
                        pass
                part = pdfium.PdfDocument(part_path)
                try:
                    if out_doc is None:
                        out_doc = pdfium.PdfDocument.new()
                    out_doc.import_pages(part)
                finally:
                    part.close()
            if out_doc is None:
                raise ValueError("没有可输出的页面")
            os.makedirs(os.path.dirname(os.path.abspath(out_pdf)), exist_ok=True)
            tmp_out = out_pdf + ".tmp.pdf"
            out_doc.save(tmp_out)
            os.replace(tmp_out, out_pdf)
    finally:
        if out_doc is not None:
            try:
                out_doc.close()
            except Exception:  # 兜底：刷新/绘制失败不阻断响应
                pass
        doc.close()
    if stats is not None:
        stats.update({"drawn": drawn, "clipped": clipped, "pages": len(pages)})
        if wm_total:
            stats.update({"wm_erased": wm_erased, "wm_fallback": wm_fallback,
                          "wm_removed_px": wm_removed,
                          "wm_fallback_rects": wm_fallback_rects})
    return out_pdf


def _drawer(img):
    from PIL import ImageDraw
    return ImageDraw.Draw(img)


def redact_pdf(src, out_pdf=None, opts=None, scale=2.0, style="black",
               note_path=None):
    """一步到位：算方案 → 渲染 → 自检 → 写说明。

    返回 dict：{"pdf", "note", "res", "pages", "safe", "msg"}。
    `safe` 是那道文字层自检的结论，成品能不能外发看它。
    """
    if out_pdf is None:
        # 默认落 <PDF 所在目录>\output\（或用户设置的固定输出目录），
        # 和文档解析的产物放一起；不直接写回源文件同一层。
        stem = os.path.splitext(os.path.basename(src))[0]
        suffix = "_标注.pdf" if style == "box" else "_打码.pdf"
        try:
            import mineru_core as _core
            base_dir = _core.output_dir_for(src)
        except (ImportError, AttributeError, OSError):  # 兜底：异常降级，继续后续流程
            base_dir = _OUT_DIR
            os.makedirs(base_dir, exist_ok=True)
        out_pdf = os.path.join(base_dir, stem + suffix)
    # 同名文件已经存在就加序号，绝不覆盖 —— 这可能是已经交付出去的成品的
    # 唯一副本，覆盖掉就没得找回来了。
    out_pdf = _unique_path(out_pdf)
    res, pages = plan(src, opts, scale=scale)
    stats: dict = {}
    render(src, pages, out_pdf, scale=scale, style=style, stats=stats)

    planned_wm = sum(len(p.get("wm") or []) for p in pages)
    wm_handled = None
    if style != "box":
        wm_handled = stats.get("wm_erased", 0) + stats.get("wm_fallback", 0)
    ok, msg = verify(out_pdf, style=style, expect_pages=len(pages),
                     planned_rects=sum(len(p["rects"]) for p in pages),
                     drawn_rects=stats.get("drawn"),
                     planned_wm=planned_wm, wm_handled=wm_handled,
                     wm_fallback=stats.get("wm_fallback"),
                     wm_fallback_rects=stats.get("wm_fallback_rects"))
    note = build_note(src, out_pdf, res, pages, ok, msg, stats=stats)
    if note_path is None:
        note_path = os.path.splitext(out_pdf)[0] + "_说明.md"
    # 原子写：崩在半路也不会留下半截说明。
    fsutil.atomic_write_text(note_path, note, encoding="utf-8", newline="")
    return {"pdf": out_pdf, "note": note_path, "res": res, "pages": pages,
            "safe": ok, "msg": msg, "stats": stats}


def _unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists("%s(%d)%s" % (base, i, ext)):
        i += 1
    return "%s(%d)%s" % (base, i, ext)


def verify(out_pdf, style="black", expect_pages=None,
           planned_rects=None, drawn_rects=None,
           planned_wm=None, wm_handled=None,
           wm_fallback=None, wm_fallback_rects=None):
    """硬核自检：打码后的文件还能不能抽出文字 + 页数/遮挡块是否落全。

    这是整个打码功能唯一真正的安全承诺 —— 文字层必须清空。只要还剩
    一个字，框选复制就能把"已经盖住"的内容原样捞出来，那这文件就不能
    往外发。

    除文字层外还核对：
      · style="box"（只画红框的核验版）强制不安全 —— 页面内容并未遮挡；
      · PDF 页数与计划页数一致（缺页/多页都不算通过）；
      · 计划绘制的遮挡块数 == 实际落成的块数（有块被裁空/跳过就不通过）；
      · 水印 span 全部「擦除成功或回退黑块」，且回退的黑块真落到了页面上
        （擦除是否干净由 render 里的框内残墨复核把关，不是看计划数）。
    返回 (ok, 说明)。
    """
    doc = pdfium.PdfDocument(out_pdf)
    try:
        pages_n = len(doc)
        total = 0
        for i in range(pages_n):
            n = doc[i].get_textpage().count_chars()
            total += n
    finally:
        doc.close()
    if style == "box":
        if total != 0:
            return False, ("这是「红框核验版」：只画框未遮挡，且仍可提取 %d 个字符；"
                           "未脱敏，仅供人工核验，不得外发" % total)
        return False, "这是「红框核验版」：只画框未遮挡，页面内容未脱敏，仅供人工核验，不得外发"
    if expect_pages is not None and pages_n != expect_pages:
        return False, ("页数不一致：计划 %d 页，成品 %d 页，有页缺失或重复，"
                       "如未人工核对请勿外发" % (expect_pages, pages_n))
    if planned_rects is not None and drawn_rects is not None:
        if int(drawn_rects) != int(planned_rects):
            return False, ("遮挡块未落全：计划 %d 块，实际绘制 %d 块，"
                           "有命中未被遮挡，如未人工核对请勿外发"
                           % (planned_rects, drawn_rects))
    if planned_wm and wm_handled is not None:
        if int(wm_handled) != int(planned_wm):
            return False, ("水印擦除未全部完成：计划 %d 处，实际处理 %d 处，"
                           "有命中未被处理，如未人工核对请勿外发"
                           % (planned_wm, wm_handled))
    if wm_fallback and wm_fallback_rects is not None:
        if int(wm_fallback_rects) < int(wm_fallback):
            return False, ("水印回退块未落全：%d 处水印擦不掉、回退黑块，"
                           "实际只落了 %d 块，如未人工核对请勿外发"
                           % (wm_fallback, wm_fallback_rects))
    if total == 0:
        return True, "文字层已清空（全文 0 个可提取字符）"
    return False, ("仍可提取 %d 个字符，这份文件不能当作脱敏件使用，"
                   "如未人工核对请勿外发" % total)


def build_note(src, out_pdf, res, pages, ok, msg, stats=None):
    """打码说明。和文字脱敏的说明文件一样，它本身就含原文，同等密级。"""
    import datetime
    L = []
    L.append("# 影像打码说明")
    L.append("")
    L.append("| 项目 | 内容 |")
    L.append("|---|---|")
    L.append("| 原件 | %s |" % os.path.basename(src))
    L.append("| 成品 | %s |" % os.path.basename(out_pdf))
    L.append("| 生成时间 | %s |" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    L.append("| 页数 | %d |" % len(pages))
    L.append("| 打码块 | %d |" % sum(len(p["rects"]) for p in pages))
    wm_total = sum(len(p.get("wm") or []) for p in pages)
    if wm_total:
        # 报实际结果（擦净 / 回退黑块），不报计划数——计划 4 处、实际只擦净 0 处
        # 而全部回退黑块时，写「擦除 4 处」就是骗人。
        st = stats or {}
        if "wm_erased" in st:
            L.append("| 水印处理 | 擦净 %d 处 / 回退黑块 %d 处（共 %d 处）|"
                     % (st.get("wm_erased", 0), st.get("wm_fallback", 0), wm_total))
        else:
            L.append("| 水印擦除 | %d 处 |" % wm_total)
    L.append("| 涉敏条目 | %d |" % len(res.spans))
    L.append("")

    L.append("## 一、安全自检")
    L.append("")
    if ok:
        L.append("> ✅ **通过**：%s" % msg)
        L.append("")
        L.append("> 成品的页面已整体栅格化为位图，原件里的文字层不存在了。"
                 "用阅读器框选、复制、或用任何工具提取，都拿不到打码处的原文。")
    else:
        L.append("> **未通过**：%s" % msg)
        L.append("")
        L.append("> 请先人工核对成品；确认无误前不要外发这份文件。")
    L.append("")

    L.append("## 二、逐条对照")
    L.append("")
    L.append("按页列出每一处被盖住或擦除的内容。核对时对着成品翻到对应页，"
             "看黑块的位置是否就是这里写的那一处。")
    if wm_total:
        L.append("")
        L.append("> 标「水印擦除」的斜排浅灰水印不盖黑块：只擦除水印墨迹，"
                 "正文保持可读；若水印不是可分离的浅灰色，会自动回退为黑块遮盖。")
    L.append("")
    L.append("| 页 | 代号 | 类型 | 原文（此处为明文，请按正文密级处理） |")
    L.append("|---|---|---|---|")
    for p in pages:
        seen = set()
        for n in p["notes"]:
            key = (n["code"], n["raw"], n.get("method"))
            if key in seen:
                continue
            seen.add(key)
            kind = n["label"] + ("（水印擦除）" if n.get("method") == "watermark" else "")
            L.append("| %d | %s | %s | %s |"
                     % (p["index"] + 1, n["code"] or "—", kind,
                        str(n["raw"]).replace("|", "\\|")))
    L.append("")

    L.append("## 三、类型统计")
    L.append("")
    if res.stats:
        L.append("| 类型 | 处数 |")
        L.append("|---|---|")
        for k, v in sorted(res.stats.items(), key=lambda kv: -kv[1]):
            L.append("| %s | %d |" % (k, v))
    else:
        L.append("本文未命中任何规则。")
    L.append("")

    L.append("## 四、这份成品丢了什么")
    L.append("")
    L.append("为了让打码真正不可恢复，整页被转成了图片。代价是：")
    L.append("")
    L.append("- **不能再全文搜索和复制**，只能看；")
    L.append("- 文件体积比原件大（位图比文字占地方）；")
    L.append("- 放大到很大时会略有模糊（按 2 倍分辨率渲染，正常阅读和打印够用）。")
    L.append("")
    L.append("这是有意的取舍：能搜索的脱敏件，也就意味着能被检索出打码内容。")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python redact_pdf.py <pdf 路径>")
        raise SystemExit(2)
    s = sys.argv[1]
    out = redact_pdf(s, opts={"mode": "redact", "level": "hard"})
    print("写出：", out["pdf"])
    print("说明：", out["note"])
    print("自检：", "通过" if out["safe"] else "未通过", out["msg"])
    for p in out["pages"]:
        print("第 %d 页：%d 个块，%d 条备注"
              % (p["index"] + 1, len(p["rects"]), len(p["notes"])))
        for n in p["notes"]:
            print("   %s ← %s（%s）" % (n["code"], n["raw"], n["label"]))
