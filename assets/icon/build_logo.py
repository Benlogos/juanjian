# -*- coding: utf-8 -*-
"""卷见图标 v4 生成器：白底 + 碑帖「巻」（浓墨前层）+ 碑帖「見」（淡墨后层）。

字源：唐·裴休《圭峰禅师碑》（大中九年 / 855）宋拓本，两字同碑同拓：
      「巻」取自碑文「凡九十餘巻」（册页 16）→ source/juan_raw_crop.png（192×164）
      「見」取自碑文「皆明如來知見而善說法要」（册页 24）→ source/jian_raw_crop.png（162×142）
      碑刻与宋拓本早已进入公有领域；本脚本只对拓片做阈值去噪、补孔、修边等清理。
      2026-12-31 起：按维护者选定的稿 3「深叠·墨韵」换掉原右上角放大镜——「見」做淡墨后层，
      「巻」外圈加白色晕边把「見」推开，形成前后两层（拿纸拓碑的层次感）。

依赖：numpy、Pillow（无需 PySide6）。
用法：python assets/icon/build_logo.py
产物（写在本目录）：juanjian.ico、png/juanjian_<size>.png、master_1024.png、preview.png
      仓库根目录的 juanjian.ico 即本脚本产物，改参数后复制过去即可。
"""
from collections import deque
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_JUAN = os.path.join(HERE, 'source', 'juan_raw_crop.png')
SRC_JIAN = os.path.join(HERE, 'source', 'jian_raw_crop.png')
PNG_DIR = os.path.join(HERE, 'png')

INK = (17, 17, 17)           # 浓墨（前层「巻」）
PAPER = (255, 255, 255)
EDGE = (222, 222, 222)

# ---- 版式（256 基准坐标，稿 3「深叠·墨韵」）----
BG_R = 54                     # 底板圆角
# 前层「巻」（浓墨）
G_H = 158                     # 字形高度
G_CX = 114.0                  # 字形水平中心
G_TOP = 72.0                  # 字形顶边
# 后层「見」（淡墨，右上压角）
J_H = 108                     # 字形高度
J_CX = 183.0                  # 字形水平中心
J_TOP = 22.0                  # 字形顶边
J_RGB = (126, 134, 152)       # 淡墨冷灰 #7E8698
J_ALPHA = 1.0                 # 后层不透明度（1.0 = 直接用 J_RGB 的灰度）
HALO = 7.0                    # 「巻」白色晕边宽度（256 基准），把后层「見」推开一圈

S = 4                         # 合成倍率（1024 母版）


# ----------------------------------------------------------------------------
# 1) 从拓片裁切图提取墨迹 alpha（4x 升采样后处理，保住笔锋）
# ----------------------------------------------------------------------------
def _dilate(m, it=1):
    for _ in range(it):
        p = np.pad(m, 1)
        m = (p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
             | p[:-2, :-2] | p[:-2, 2:] | p[2:, :-2] | p[2:, 2:])
    return m


def _erode(m, it=1):
    return ~_dilate(~m, it)


def _components(mask, vals):
    """4 邻域连通域，返回 [(成员坐标列表, 是否碰边, vals(成员))]。"""
    h, w = mask.shape
    seen = np.zeros((h, w), bool)
    out = []
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not seen[y, x]:
                q = deque([(y, x)])
                seen[y, x] = True
                pix = []
                edge = False
                while q:
                    cy, cx = q.popleft()
                    pix.append((cy, cx))
                    if cy in (0, h - 1) or cx in (0, w - 1):
                        edge = True
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
                out.append((pix, edge, vals(pix)))
    return out


def extract_glyph_alpha(src: str, z: int = 4) -> np.ndarray:
    """返回墨迹 alpha（0..1，float32），高分辨率。"""
    raw = Image.open(src).convert('L')
    big = raw.resize((raw.width * z, raw.height * z), Image.LANCZOS)
    a = np.asarray(big).astype(np.float32)
    bg = np.asarray(big.filter(ImageFilter.GaussianBlur(15 * z))).astype(np.float32)
    d = a - bg

    # 灰度软阈值：笔锋浓淡保留在 alpha 里
    al = np.clip((d - 5.0) / 33.0, 0, 1)

    # 主墨迹区域外 8px 以外的零散噪点清零
    core = al > 0.45
    comps = [(pix, e, len(pix)) for pix, e, _ in _components(core, lambda p: p)]
    keep = np.zeros_like(core)
    for pix, _e, n in comps:
        if n >= 400:
            for y, x in pix:
                keep[y, x] = True
    al = al * _dilate(keep, 8)

    blurred = Image.fromarray((al * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.0))
    al = np.asarray(blurred).astype(np.float32) / 255.0
    return al


# ----------------------------------------------------------------------------
# 2) 修边：轮廓二值化 → 闭补裂口 → 填笔画内小孔 → 开去毛刺 → 软边
# ----------------------------------------------------------------------------
def clean_glyph(alpha: np.ndarray) -> np.ndarray:
    blurred = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.2))
    f = np.asarray(blurred).astype(np.float32) / 255.0
    solid = np.clip((f - 0.28) / 0.34, 0, 1) > 0.5

    solid = _erode(_dilate(solid, 2), 2)             # 闭：补小裂口

    inv = ~solid                                     # 填内部小孔（拓片斑驳）
    h, w = solid.shape
    for pix, edge, n in _components(inv, lambda p: len(p)):
        if not edge and n < 300:
            for y, x in pix:
                solid[y, x] = True

    solid = _dilate(_erode(solid, 2), 2)             # 开：去毛刺

    blurred = Image.fromarray((solid * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.0))
    soft = np.asarray(blurred).astype(np.float32) / 255.0
    soft = np.clip((soft - 0.25) / 0.5, 0, 1)

    ys, xs = np.where(soft > 0.1)
    pad = 2
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + 1 + pad)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + 1 + pad)
    return soft[y0:y1, x0:x1]


def glyph_rgba(src: str, rgb, alpha_mul: float = 1.0) -> Image.Image:
    """把某张拓片裁切图清理成指定颜色的 RGBA 字形。"""
    al = clean_glyph(extract_glyph_alpha(src))
    h, w = al.shape
    rgba = np.zeros((h, w, 4), np.uint8)
    rgba[..., 0:3] = rgb
    rgba[..., 3] = np.clip(al * alpha_mul * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, 'RGBA')


# ----------------------------------------------------------------------------
# 3) 合成母版（1024）：底板 → 后层「見」（淡墨）→「巻」白晕 → 前层「巻」（浓墨）
# ----------------------------------------------------------------------------
def compose_master(glyph: Image.Image, jian: Image.Image) -> Image.Image:
    k = S
    W = 256 * k
    im = Image.new('RGBA', (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, W - 1, W - 1], radius=BG_R * k, fill=PAPER + (255,))
    e = 1.5 * k
    d.rounded_rectangle([e, e, W - 1 - e, W - 1 - e], radius=(BG_R - 1.5) * k,
                        outline=EDGE + (255,), width=round(3 * k))

    # 后层：見（淡墨）
    jh = round(J_H * k)
    jw = round(jian.width * jh / jian.height)
    j2 = jian.resize((jw, jh), Image.LANCZOS)
    im.alpha_composite(j2, (round(J_CX * k - jw / 2), round(J_TOP * k)))

    # 前层：巻（浓墨）
    gh = round(G_H * k)
    gw = round(glyph.width * gh / glyph.height)
    g2 = glyph.resize((gw, gh), Image.LANCZOS)
    gx, gy = round(G_CX * k - gw / 2), round(G_TOP * k)

    # 白晕：把「巻」的 alpha 模糊后取阈值扩张一圈，叠在「見」上面把后层推开
    if HALO > 0:
        am = Image.new('L', (W, W), 0)
        am.paste(g2.split()[3], (gx, gy))
        am = am.filter(ImageFilter.GaussianBlur(HALO * k * 0.55))
        halo_a = am.point(lambda v: 255 if v > 40 else 0)
        halo = Image.new('RGBA', (W, W), (255, 255, 255, 0))
        halo.putalpha(halo_a)
        im.alpha_composite(halo)

    im.alpha_composite(g2, (gx, gy))
    return im


# ----------------------------------------------------------------------------
# 4) 导出各尺寸 PNG / ICO / 预览
# ----------------------------------------------------------------------------
def export_all(master: Image.Image):
    os.makedirs(PNG_DIR, exist_ok=True)
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256, 512, 1024)
    paths = {}
    for s in sizes:
        p = os.path.join(PNG_DIR, f'juanjian_{s}.png')
        master.resize((s, s), Image.LANCZOS).save(p)
        paths[s] = p
    ico_sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    Image.open(paths[256]).convert('RGBA').save(os.path.join(HERE, 'juanjian.ico'), format='ICO',
                                                sizes=[(s, s) for s in ico_sizes])

    # 预览长图：三底色 256 + 真实像素条
    cell, pad, strip_h = 256, 36, 168
    W = cell * 3 + pad * 4
    H = pad + cell + pad + strip_h + pad
    sheet = Image.new('RGB', (W, H), '#f4f5f7')
    im256 = Image.open(paths[256]).convert('RGBA')
    for i, bg in enumerate(('#ffffff', '#e9ebef', '#1b1d21')):
        box = Image.new('RGBA', (cell, cell), bg)
        box.alpha_composite(im256)
        sheet.paste(box.convert('RGB'), (pad + i * (cell + pad), pad))
    strip = Image.new('RGBA', (W - 2 * pad, strip_h), '#e9ebef')
    x, base = 40, strip_h // 2 + 28
    for s in (128, 64, 48, 32, 24, 16):
        im = Image.open(paths[s]).convert('RGBA')
        strip.alpha_composite(im, (x, base - s))
        x += s + 34
    sheet.paste(strip.convert('RGB'), (pad, pad * 2 + cell))
    sheet.save(os.path.join(HERE, 'preview.png'))
    return paths


def main():
    g = glyph_rgba(SRC_JUAN, INK)
    j = glyph_rgba(SRC_JIAN, J_RGB, J_ALPHA)
    master = compose_master(g, j)
    master.save(os.path.join(HERE, 'master_1024.png'))
    export_all(master)
    print('done ->', HERE, '| juan', g.size, 'jian', j.size)


if __name__ == '__main__':
    main()
