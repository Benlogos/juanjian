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
    只盖「王玉平」三个字，其余不动。
  · 纯扫描件（手机拍照、扫描仪出的图）→ 没有文字层，没有字符坐标。
    这种情况本模块直接报错退出，不猜。猜的结果是"以为盖住了其实没盖"，
    比报错危险得多。扫描件请走 OCR 路线另行处理。
"""
import io
import os

import pypdfium2 as pdfium

import desensitize_core as D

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
#: 实测的真实水印卷宗：218 页里有字 211 页，distinct 只有 **1** 种
#: （每页都是同一串「某某院_某某某+执业证号」，一条重复三遍）。
_WM_DISTINCT_MAX = 2


def _is_stamp_layer(parts):
    """文字层是不是只盖了一层水印，正文其实是扫描图。

    【为什么必须单独识别这一种】`big.strip()` 非空就放行，于是"有水印的
    扫描件"会一路绿灯走下去：抽不出任何实体、命中 0 处、渲染出一份
    一个块都没盖的 218 页文件。**这比直接报错危险得多** —— 用户拿到
    一份看着像成品的文件，以为已经脱敏，实际上一页都没动。

    【判据为什么是"重复度"而不是"字符数"】字符数定不了阈值：封面、
    分隔页、手写页本来就没几个字。而水印的特征是**每页一模一样** ——
    211 页里只有 1~2 种不同内容。正常卷宗哪怕全是表格，每页内容也不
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
        for (s, e_end, code, label, raw) in res.spans:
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

        for (s, e, code, label, raw) in res.spans:
            # 一个实体可能被页边界切断，按页切开分别处理，不要丢。
            for i, o in enumerate(offs):
                end = o + len(parts[i])
                a, b = max(s, o), min(e, end)
                if a >= b:
                    continue
                tp = doc[i].get_textpage()
                rects = _char_boxes(tp, a - o, b - o, pages[i]["h"], scale)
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


def render(src, pages, out_pdf, scale=2.0, style="black", color="#000000"):
    """按方案渲染并写出 PDF。

    style="black" 涂黑（正式脱敏件）；"box" 只画红框不遮挡（人工核验用）。
    核验用的版本仍然是栅格化的 —— 它本来就不该当成品流转。
    """
    doc = pdfium.PdfDocument(src)
    imgs = []
    try:
        for p in pages:
            bmp = doc[p["index"]].render(scale=scale)
            img = bmp.to_pil().convert("RGB")
            dr = _drawer(img)
            W, H = img.size
            for (x0, y0, x1, y1) in p["rects"]:
                x0 = max(0, min(W - 1, x0))
                x1 = max(0, min(W, x1))
                y0 = max(0, min(H - 1, y0))
                y1 = max(0, min(H, y1))
                if x1 - x0 < 1 or y1 - y0 < 1:
                    continue
                if style == "box":
                    dr.rectangle([x0, y0, x1, y1], outline="#e01b24", width=2)
                else:
                    dr.rectangle([x0, y0, x1, y1], fill=color)
            imgs.append(img)
    finally:
        doc.close()

    if not imgs:
        raise ValueError("没有可输出的页面")
    dpi = max(72, int(round(72 * scale)))
    first, rest = imgs[0], imgs[1:]
    first.save(out_pdf, "PDF", resolution=dpi, save_all=True,
               append_images=rest)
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
        except Exception:
            base_dir = _OUT_DIR
            os.makedirs(base_dir, exist_ok=True)
        out_pdf = os.path.join(base_dir, stem + suffix)
    # 同名文件已经存在就加序号，绝不覆盖 —— 这可能是已经交付出去的成品的
    # 唯一副本，覆盖掉就没得找回来了。
    out_pdf = _unique_path(out_pdf)
    res, pages = plan(src, opts, scale=scale)
    render(src, pages, out_pdf, scale=scale, style=style)

    ok, msg = verify(out_pdf)
    note = build_note(src, out_pdf, res, pages, ok, msg)
    if note_path is None:
        note_path = os.path.splitext(out_pdf)[0] + "_说明.md"
    with open(note_path, "w", encoding="utf-8") as f:
        f.write(note)
    return {"pdf": out_pdf, "note": note_path, "res": res, "pages": pages,
            "safe": ok, "msg": msg}


def _unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists("%s(%d)%s" % (base, i, ext)):
        i += 1
    return "%s(%d)%s" % (base, i, ext)


def verify(out_pdf):
    """硬核自检：打码后的文件里还能不能抽出文字。

    这是整个打码功能唯一真正的安全承诺 —— 文字层必须清空。只要还剩
    一个字，框选复制就能把"已经盖住"的内容原样捞出来，那这文件就不能
    往外发。

    返回 (ok, 说明)。
    """
    doc = pdfium.PdfDocument(out_pdf)
    try:
        total = 0
        for i in range(len(doc)):
            n = doc[i].get_textpage().count_chars()
            total += n
    finally:
        doc.close()
    if total == 0:
        return True, "文字层已清空（全文 0 个可提取字符）"
    return False, ("⚠️ 仍可提取 %d 个字符 —— 这份文件不能当作脱敏件使用，"
                   "请勿外发" % total)


def build_note(src, out_pdf, res, pages, ok, msg):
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
        L.append("> ❌ **未通过**：%s" % msg)
        L.append("")
        L.append("> 请勿把这份文件当作脱敏件对外提供。")
    L.append("")

    L.append("## 二、逐条对照")
    L.append("")
    L.append("按页列出每一处被盖住的内容。核对时对着成品翻到对应页，"
             "看黑块的位置是否就是这里写的那一处。")
    L.append("")
    L.append("| 页 | 代号 | 类型 | 原文（此处为明文，请按正文密级处理） |")
    L.append("|---|---|---|---|")
    for p in pages:
        seen = set()
        for n in p["notes"]:
            key = (n["code"], n["raw"])
            if key in seen:
                continue
            seen.add(key)
            L.append("| %d | %s | %s | %s |"
                     % (p["index"] + 1, n["code"] or "—", n["label"],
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
