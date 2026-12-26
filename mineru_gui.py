# -*- coding: utf-8 -*-
"""
卷鉴 —— 图形化启停面板
============================
双击桌面的「卷鉴.bat」打开。

功能：启动 / 停止 / 重启，实时显示运行状态、内存占用、显卡型号。
"""

import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import tkinter as tk
from tkinter import filedialog
from tkinter import messagebox
from tkinter import font as tkfont, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mineru_core as core

# 脱敏是纯文本处理，不依赖引擎；模块缺失时整页降级成一句提示，
# 不能因为这个把整个工具箱带崩。
try:
    import desensitize_core as desens
except Exception:
    desens = None

# 本地模型桥接（DeTars-PII）。同样是可选件：装不上 pii-env 时整块
# 「模型辅助」降级，规则脱敏照常能用。它只依赖 onnxruntime，
# 不装 torch，所以跟 MinerU 的环境互不干扰。
try:
    import detars_bridge
except Exception:
    detars_bridge = None

# 影像打码另外一套依赖（pypdfium2 + Pillow），单独兜底：
# 文本脱敏能用、打码装不上，是很可能的组合（离线包里未必带 Pillow）。
try:
    import redact_pdf
    REDACT_OK = True
except Exception:
    redact_pdf = None
    REDACT_OK = False

try:
    import drop_target
except Exception:          # 拖放只是锦上添花，装不上也不影响主功能
    drop_target = None

# ---------- 配色（v0.2「云白 Indigo」设计语言） ----------
# 思路：冷调浅灰底 + 纯白表面 + 靛蓝主色调。所有控件都从这组常量取色，
# 改主题只动这里——不要再往控件里塞裸的十六进制颜色。
BG = "#F2F4FA"
CARD = "#ffffff"
TEXT = "#0F172A"
MUTED = "#5f6b80"
BORDER = "#E2E8F0"
GREEN = "#0c8460"      # 运行中
RED = "#d31f1f"        # 已停止 / 危险
AMBER = "#b45309"      # 处理中
BLUE = "#4f46e5"       # 主色（靛蓝）
ACCENT = BLUE
ACCENT_HOVER = "#4338ca"
ACCENT_SOFT = "#eef0ff"      # 主色的淡底（选中态 / 软按钮）
GREEN_SOFT = "#e6f7f1"
RED_SOFT = "#fdecec"
AMBER_SOFT = "#fef5e6"
BORDER_SOFT = "#EEF2F7"

FONT = "Microsoft YaHei UI"

# ---------- 应用元信息 ----------
APP_NAME = "卷鉴"
APP_NAME_EN = "JuanJian"
APP_TAGLINE = "本地卷宗解析与脱敏"
APP_VER = "v0.5.0"
APP_REPO = "https://github.com/Benlogos/juanjian"

#: 预览对话框「编辑规则…」按钮的哨兵返回值（区别于 None=取消 / list=结果）
_EDIT_RULES = object()
APP_AUTHOR = "张清斌（Benlogos）"


def _hms(sec):
    """秒 → 「1小时12分」这种给人看的时间。

    模型跑 110 万字要两小时，「还需 4283 秒」没人算得出来，
    所以要转成人话。
    """
    try:
        sec = int(sec)
    except Exception:
        return "—"
    if sec < 0:
        return "—"
    if sec < 60:
        return "%d秒" % sec
    if sec < 3600:
        return "%d分" % (sec // 60)
    h, m = sec // 3600, (sec % 3600) // 60
    return "%d小时%d分" % (h, m) if m else "%d小时" % h


# ------------------------------------------------------------------ 界面配置
#
# 只存窗口大小，不存位置：位置在换显示器、换分辨率、插拔扩展屏之后都是错的，
# 反而要用户再拖回来。大小才是他真正介意的那件事。
def _cfg_path():
    """配置文件放在 MinerU 数据目录（跟模型、doclib 一起），不污染代码目录。"""
    home = os.environ.get("MINERU_HOME")
    if not home:
        root_dir = os.path.dirname(os.path.abspath(__file__))
        home = os.path.join(root_dir, "home")
    return os.path.join(home, "gui.json")


def _load_cfg():
    """读配置。任何异常都当没有配置 —— 界面尺寸读不出来不该阻止程序启动。"""
    try:
        with io.open(_cfg_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_cfg(d):
    """写配置。失败就静默放弃 —— 记不住尺寸是小事，弹个报错框才是坏事。"""
    try:
        p = _cfg_path()
        d = dict(d)
        with io.open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


class _ProgBar(tk.Canvas):
    """自绘的细进度条。

    用 Canvas 而不是 ttk.Progressbar，是因为 Windows 上 ttk 走 vista
    原生主题，`configure(background=...)` 被忽略，永远是系统那个绿色渐变。
    这里用两条圆头线画：底槽 + 已完成部分，颜色完全可控，还能做圆角。
    """

    def __init__(self, parent, height=6, trough="#e4e9f3",
                 fill=BLUE, bg=BG, **kw):
        super().__init__(parent, height=height, bg=bg, highlightthickness=0,
                         bd=0, **kw)
        self._h = height
        self._trough_color = trough
        self._fill_color = fill
        self._value = 0.0
        self.bind("<Configure>", lambda _e: self._redraw())

    def set(self, pct):
        pct = max(0.0, min(100.0, float(pct)))
        if abs(pct - self._value) < 0.5:      # 变化太小就不重画
            return
        self._value = pct
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self._h
        if w <= 2:
            return
        # 圆头线自带半圆端帽，视觉上就是圆角矩形
        self.create_line(h / 2, h / 2, w - h / 2, h / 2,
                         width=h, capstyle="round",
                         fill=self._trough_color)
        if self._value > 0:
            x1 = h / 2
            x2 = x1 + (w - h) * self._value / 100.0
            if x2 - x1 < 1:
                x2 = x1 + 1
            self.create_line(x1, h / 2, x2, h / 2,
                             width=h, capstyle="round",
                             fill=self._fill_color)


def _short_gpu(name):
    """副标题里显示短显卡名（去掉厂商前缀，省宽度）。

    完整名字（带 NVIDIA GeForce）在状态卡的「加速设备」里照常显示。
    """
    s = (name or "").strip()
    for pre in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon ", "AMD ", "Intel(R) "):
        if s.startswith(pre):
            return s[len(pre):]
    return s


def _round_rect(cv, x1, y1, x2, y2, r, **kw):
    """在 Canvas 上画圆角矩形（平滑多边形近似）。"""
    r = max(0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = (x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1)
    return cv.create_polygon(pts, smooth=True, **kw)


class _Pill(tk.Canvas):
    """圆角胶囊按钮（v0.2 新设计语言）。

    tk.Button 在 Windows 上做不了圆角/悬停色，所以自绘。
    接口刻意做成和 tk.Button 兼容：configure(text=/state=)、cget("text")、
    cget("state")、invoke() —— 上层业务代码与既有测试不用改。
    """

    _STYLES = {
        "accent":     {"fill": ACCENT, "hover": ACCENT_HOVER, "fg": "#ffffff", "line": ""},
        "green":      {"fill": GREEN, "hover": "#0c8a68", "fg": "#ffffff", "line": ""},
        "soft":       {"fill": ACCENT_SOFT, "hover": "#e2e6ff", "fg": ACCENT, "line": ""},
        "soft-red":   {"fill": RED_SOFT, "hover": "#fadcdc", "fg": RED, "line": ""},
        "soft-amber": {"fill": AMBER_SOFT, "hover": "#fbe9cc", "fg": AMBER, "line": ""},
        "ghost":      {"fill": CARD, "hover": "#f5f8fd", "fg": TEXT, "line": BORDER},
        "link":       {"fill": BG, "hover": BORDER_SOFT, "fg": MUTED, "line": ""},
    }
    _DISABLED_FILL = "#edf0f6"
    _DISABLED_FG = "#a2aabd"

    def __init__(self, parent, text="", command=None, style="ghost",
                 fs=10, bold=False, height=32, radius=None, **kw):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2", **kw)
        self._text = text
        self._command = command
        self._style = style
        self._fs = fs
        self._bold = bold
        self._state = "normal"
        self._hover = False
        self._radius = radius if radius is not None else height / 2.0
        self._fit_width()
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _fit_width(self):
        """按文字量宽度：pack 时不 fill 的按钮（如「机构候选…」）要靠它。"""
        try:
            f = tkfont.Font(root=self, font=(FONT, self._fs,
                                             "bold" if self._bold else "normal"))
            tw = f.measure(self._text)
            super().configure(width=max(28, tw + (30 if self.winfo_reqheight() >= 36 else 22)))
        except Exception:
            pass

    # --- 兼容 tk.Button 的接口 ---
    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        redraw = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._fit_width()
            redraw = True
        if "state" in kw:
            self._state = str(kw.pop("state"))
            redraw = True
        if "command" in kw:
            self._command = kw.pop("command")
        if "style" in kw:
            self._style = kw.pop("style")
            redraw = True
        if kw:
            super().configure(**kw)
        if redraw:
            self._draw()

    config = configure

    def invoke(self):
        if self._state != "disabled" and self._command:
            self._command()

    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._draw()

    def _on_click(self, _e):
        self.invoke()

    def _draw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            return
        st = self._STYLES.get(self._style, self._STYLES["ghost"])
        if self._state == "disabled":
            fill, fg, line = self._DISABLED_FILL, self._DISABLED_FG, ""
        else:
            fill = st["hover"] if self._hover else st["fill"]
            fg = st["fg"]
            line = st["line"]
        _round_rect(self, 1, 1, w - 1, h - 1, self._radius,
                    fill=fill, outline=line, width=1)
        self.create_text(w / 2.0, h / 2.0, text=self._text, fill=fg,
                         font=(FONT, self._fs, "bold" if self._bold else "normal"))


class _TabChip(tk.Canvas):
    """分段式页签：选中态是实心主色胶囊，未选中只是灰色文字。"""

    def __init__(self, parent, text, command):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=34, width=112, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._active = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", lambda _e: self._command())

    def set_active(self, on):
        self._active = bool(on)
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1:
            return
        if self._active:
            _round_rect(self, 1, 1, w - 1, h - 1, h / 2.0,
                        fill=ACCENT, outline="")
            self.create_text(w / 2.0, h / 2.0, text=self._text,
                             fill="#ffffff", font=(FONT, 10, "bold"))
        else:
            self.create_text(w / 2.0, h / 2.0, text=self._text,
                             fill=MUTED, font=(FONT, 10))


class _Card(tk.Canvas):
    """圆角卡片容器（v0.4）。

    背景用画布画圆角矩形，内容放内层 Frame（body）。body 四边内缩 pad，
    且 pad >= radius —— body 的直角落在圆角之外，不会把圆角戳成方形。

    stretch=False（默认）：高度由内容决定（状态卡/列表卡这类）。
    stretch=True：跟着父容器伸缩（弹窗里铺满剩余空间的面板），此时 body
    跟着画布尺寸走，内容自己 pack(fill="both", expand=True)。
    """

    def __init__(self, parent, *, pad=16, radius=16, fill=CARD,
                 line=BORDER, pbg=None, stretch=False, **kw):
        try:
            base_bg = pbg or parent.cget("bg")
        except Exception:
            base_bg = pbg or BG
        self._stretch = stretch
        if not stretch:
            kw.setdefault("height", 1)
        super().__init__(parent, bg=base_bg, highlightthickness=0, bd=0, **kw)
        self._pad = pad
        self._radius = radius
        self._fill = fill
        self._line = line
        self.body = tk.Frame(self, bg=fill)
        self._win = self.create_window(pad, pad, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body)
        self.bind("<Configure>", self._on_canvas)
        if not stretch:
            # 首帧引导：Canvas 初始高 1px，body 还没被摆出来，<Configure> 触发不了
            # 鸡生蛋；idle 时主动按 body 的请求高度定一次高。
            self.after_idle(self._sync_size)

    def _sync_size(self):
        if self._stretch:
            return
        try:
            h = self.body.winfo_reqheight() + 2 * self._pad
            if self.winfo_height() != h:
                self.configure(height=h)
                self._paint()
        except Exception:
            pass

    def _on_body(self, _e=None):
        try:
            if not self._stretch:
                self.configure(height=self.body.winfo_reqheight() + 2 * self._pad)
            self._paint()
        except Exception:
            pass

    def _on_canvas(self, _e=None):
        try:
            w = self.winfo_width()
            if w > 4:
                self.itemconfigure(self._win, width=w - 2 * self._pad)
            if self._stretch:
                h = self.winfo_height()
                if h > 4:
                    self.itemconfigure(self._win, height=h - 2 * self._pad)
            self._paint()
        except Exception:
            pass

    def _paint(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if w <= 2 or h <= 2:
                return
            self.delete("cardbg")
            _round_rect(self, 0, 0, w - 1, h - 1, self._radius,
                        fill=self._fill, outline=self._line, tags="cardbg")
            self.tag_lower("cardbg")
        except Exception:
            pass

    def set_line(self, color):
        self._line = color
        self._paint()

class _Toggle(tk.Canvas):
    """拨动开关 + 标签（替代原生 Checkbutton）。

    接口与 tk.Checkbutton 对齐：configure(text=/state=/command=/fg=)、
    cget("text"/"state")；variable 变化时自动重绘（trace）。
    """

    _TRACK_W = 28

    def __init__(self, parent, text="", variable=None, command=None,
                 fs=10, height=24, state="normal", fg=TEXT, **kw):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2", **kw)
        self.var = variable if variable is not None else tk.BooleanVar(value=False)
        self._text = text
        self._cmd = command
        self._fs = fs
        self._state = state
        self._fg = fg
        self._hover = False
        self._trace = self.var.trace_add("write", lambda *_a: self._draw())
        self._fit_width()
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _fit_width(self):
        try:
            f = tkfont.Font(root=self, font=(FONT, self._fs))
            tw = f.measure(self._text)
            super().configure(width=self._TRACK_W + 8 + tw + 4)
        except Exception:
            pass

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        if key == "fg":
            return self._fg
        return super().cget(key)

    def configure(self, cnf=None, **kw):
        if cnf:
            kw.update(cnf)
        redraw = False
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._fit_width()
            redraw = True
        if "state" in kw:
            self._state = str(kw.pop("state"))
            redraw = True
        if "command" in kw:
            self._cmd = kw.pop("command")
        if "fg" in kw:
            self._fg = kw.pop("fg")
            redraw = True
        if kw:
            super().configure(**kw)
        if redraw:
            self._draw()

    config = configure

    def invoke(self):
        """等价于点一下（测试 / 程序内模拟点击用）。"""
        self._click()

    def _click(self, _e=None):
        if self._state == "disabled":
            return
        try:
            self.var.set(not bool(self.var.get()))
        except Exception:
            return
        if self._cmd:
            self._cmd()

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._draw()

    def _draw(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if w <= 1 or h <= 1:
                return
            self.delete("all")
            try:
                on = bool(self.var.get())
            except Exception:
                on = False
            tw = self._TRACK_W
            th = 16
            ty = (h - th) / 2.0
            disabled = (self._state == "disabled")
            if disabled:
                track = "#E4E7EC" if not on else "#C7CBF3"
                knob = "#FFFFFF"
                fg = "#A4ACBC"
            else:
                track = ACCENT if on else "#CBD5E1"
                knob = "#FFFFFF"
                fg = ACCENT if self._hover else self._fg
            _round_rect(self, 0, ty, tw, ty + th, th / 2.0,
                        fill=track, outline="")
            kx = tw - 8 if on else 8
            self.create_oval(kx - 5.5, h / 2.0 - 5.5, kx + 5.5, h / 2.0 + 5.5,
                             fill=knob, outline="")
            self.create_text(tw + 8, h / 2.0, text=self._text, fill=fg,
                             font=(FONT, self._fs), anchor="w")
        except Exception:
            pass


class _Choice(tk.Canvas):
    """单选胶囊（替代 Radiobutton 组，模式选择用）。"""

    def __init__(self, parent, text, variable, value, command=None,
                 fs=10, height=28):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self.var = variable
        self._value = value
        self._cmd = command
        self._fs = fs
        self._hover = False
        try:
            f = tkfont.Font(root=self, font=(FONT, fs))
            super().configure(width=f.measure(text) + 26)
        except Exception:
            super().configure(width=70)
        self._trace = self.var.trace_add("write", lambda *_a: self._draw())
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _click(self, _e=None):
        if self.var.get() != self._value:
            self.var.set(self._value)
        if self._cmd:
            self._cmd()

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._draw()

    def _draw(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if w <= 1 or h <= 1:
                return
            self.delete("all")
            sel = (self.var.get() == self._value)
            if sel:
                _round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0,
                            fill=ACCENT_SOFT, outline=ACCENT, width=1)
                self.create_text(w / 2.0, h / 2.0, text=self._text,
                                 fill=ACCENT, font=(FONT, self._fs, "bold"))
            else:
                line = ACCENT if self._hover else BORDER
                _round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0,
                            fill=CARD, outline=line, width=1)
                self.create_text(w / 2.0, h / 2.0, text=self._text,
                                 fill=TEXT, font=(FONT, self._fs))
        except Exception:
            pass


class _Select(tk.Canvas):
    """下拉选择（替代 ttk.Combobox，档位用）：胶囊按钮 + 弹出菜单。"""

    def __init__(self, parent, variable, values, fs=10, height=30, width=None):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self._values = list(values)
        self._fs = fs
        self._hover = False
        w = width or 120
        super().configure(width=w)
        self._trace = self.var.trace_add("write", lambda *_a: self._draw())
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", self._pop)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._draw()

    def _pop(self, _e=None):
        m = tk.Menu(self, tearoff=0, bg=CARD, fg=TEXT,
                    activebackground=ACCENT_SOFT, activeforeground=ACCENT,
                    font=(FONT, self._fs), bd=0, relief="flat")
        for v in self._values:
            m.add_command(label=v, command=lambda x=v: self.var.set(x))
        try:
            m.tk_popup(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height())
        finally:
            try:
                m.grab_release()
            except Exception:
                pass

    def _draw(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if w <= 1 or h <= 1:
                return
            self.delete("all")
            line = ACCENT if self._hover else BORDER
            _round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0,
                        fill=CARD, outline=line, width=1)
            self.create_text(12, h / 2.0, text=self.var.get(), anchor="w",
                             fill=TEXT, font=(FONT, self._fs))
            # 右侧小箭头（画一个向下的 V）
            cx, cy = w - 14, h / 2.0
            self.create_line(cx - 4, cy - 2, cx, cy + 2, cx + 4, cy - 2,
                             fill=MUTED, width=1.6, capstyle="round",
                             joinstyle="round")
        except Exception:
            pass


class _TermChip(tk.Canvas):
    """自定义词胶囊：词 + 右上角 ×（点 × 删词）。

    整颗胶囊是浅靛蓝底（跟模式胶囊的选中态同族），×× 悬停变红。
    """

    def __init__(self, parent, text, on_remove, fs=9, height=26):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, height=height, bg=pbg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._on_remove = on_remove
        self._fs = fs
        self._x_hover = False
        try:
            f = tkfont.Font(root=self, font=(FONT, fs))
            self._cw = f.measure(text) + 38
        except Exception:
            self._cw = 80
        super().configure(width=self._cw)
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._set_x(False))
        self.bind("<Button-1>", self._click)

    def _in_x(self, x):
        return x >= self._cw - 22

    def _motion(self, e):
        self._set_x(self._in_x(e.x))

    def _set_x(self, on):
        if on != self._x_hover:
            self._x_hover = on
            self._draw()

    def _click(self, e):
        if self._in_x(e.x):
            try:
                self.after_idle(lambda: self._on_remove(self._text))
            except Exception:
                pass

    def _draw(self):
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if w <= 2 or h <= 2:
                return
            self.delete("all")
            _round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0,
                        fill=ACCENT_SOFT, outline=BORDER)
            self.create_text(10, h / 2.0, text=self._text, anchor="w",
                             fill=TEXT, font=(FONT, self._fs))
            cx, cy = w - 12, h / 2.0
            col = RED if self._x_hover else MUTED
            self.create_line(cx - 3, cy - 3, cx + 3, cy + 3, fill=col,
                             width=1.5, capstyle="round")
            self.create_line(cx - 3, cy + 3, cx + 3, cy - 3, fill=col,
                             width=1.5, capstyle="round")
        except Exception:
            pass


class _TermChips(tk.Frame):
    """「已加的自定义词」—— 流式词贴容器（宽了自动换行，删一个重排）。"""

    def __init__(self, parent, on_remove):
        try:
            pbg = parent.cget("bg")
        except Exception:
            pbg = BG
        super().__init__(parent, bg=pbg)
        self._terms = []
        self._on_remove = on_remove
        self._job = None
        self.bind("<Configure>", self._on_conf)

    def set_terms(self, terms):
        self._terms = list(terms or [])
        self._render()

    def _on_conf(self, _e=None):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(120, self._render)

    def _render(self):
        self._job = None
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        for c in self.winfo_children():
            c.destroy()
        if not self._terms:
            return
        avail = max(160, self.winfo_width() - 2)
        try:
            font = tkfont.Font(root=self, font=(FONT, 9))
        except Exception:
            font = None
        row = None
        x = 0
        for t in self._terms:
            wid = (font.measure(t) if font else 60) + 38
            if row is None or (x > 0 and x + wid > avail):
                row = tk.Frame(self, bg=self.cget("bg"))
                row.pack(anchor="w")
                x = 0
            _TermChip(row, t, self._on_remove).pack(side="left",
                                                    padx=(0, 6), pady=(0, 4))
            x += wid + 6


class _Tooltip:
    """鼠标停留 600ms 弹一行提示（浅白卡片 + 细边）。"""

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self._job = None
        self._top = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._cancel()
        try:
            self._job = self.widget.after(650, self._show)
        except Exception:
            pass

    def _cancel(self):
        if self._job:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def _show(self):
        if self._top is not None:
            return
        try:
            x = self.widget.winfo_rootx() + 8
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            top = tk.Toplevel(self.widget)
            top.wm_overrideredirect(True)
            top.configure(bg="#334155")
            tk.Label(top, text=self.text, bg="#334155", fg="#F8FAFC",
                     font=(FONT, 10), padx=8, pady=4).pack()
            top.geometry("+%d+%d" % (x, y))
            self._top = top
        except Exception:
            self._top = None

    def _hide(self, _e=None):
        self._cancel()
        if self._top is not None:
            try:
                self._top.destroy()
            except Exception:
                pass
            self._top = None


class App:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self._last_action = "start"
        # 窗口尺寸记忆：用户拖过一次就记住，下次打开还是那个大小。
        # 之前没有任何持久化，每次启动都按内容重算 —— 而脱敏页比文档解析页
        # 高 480px，于是每次切过去都变尺寸，用户每次都得再拖一次。
        self._cfg = _load_cfg()
        self._user_wh = None        # 用户手动定下的 (宽, 高)，None 表示还没拖过
        self._fitting = False       # 程序自己调尺寸期间为真（别记成用户尺寸）
        self.log_q = queue.Queue()
        self.state_q = queue.Queue()
        self.done_q = queue.Queue()
        self.parse_q = queue.Queue()

        # 待解析文件队列：每项 {path, status, out}
        self.files = []
        self.parsing = False
        # 解析进度：同样由 worker 线程产生，只能经队列回主线程。
        # 进度来得比较密（0.4 秒一次），所以消费端一次 drain 到最新一条即可，
        # 不要逐条刷新控件。
        self.prog_q = queue.Queue()
        self._prog_mark = 0        # 日志里已报告到第几个 25%
        self._cur_file = ""        # 正在解析的文件（进度行要显示它的名字）
        self._prog_info = None     # 最近一次的进度快照
        self._parse_t0 = 0.0       # 本次解析开始时间（用于每秒刷「已用 x 秒」）
        self._prog_hb = 0.0
        self._prog_active = False  # 当前文件是否还在解析（控制心跳是否刷新）
        # 拖放的文件路径。WM_DROPFILES 是在窗口消息处理中被调用的，
        # 那里不能碰 Tk 控件（会重入解释器），所以只塞队列，主循环再消费。
        self.drop_q = queue.Queue()
        # 脱敏任务的结果（预览文本 / 完成情况）也只能经队列回主线程
        self.desens_q = queue.Queue()
        self.d_files = []          # [{path, status}]
        self.desensing = False

        # 探测节流：detail 探测（调 mineru status）要 3-4 秒，
        # 用标志位防止线程堆积，而不是让它越排越多。
        self._probing = False
        self._want_detail = False
        self._tick = 0
        self._running = False
        self._gpu_ready = None
        self._gpu_name = ""

        root.title("%s — %s" % (APP_NAME, APP_TAGLINE))
        root.configure(bg=BG)

        # 任务栏 / 标题栏图标（缺了就静默跳过，不影响功能）
        ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "juanjian.ico")
        if os.path.exists(ico):
            try:
                root.iconbitmap(default=ico)
            except Exception:
                pass

        self._build()
        self._poll()
        self._refresh_async()
        # 拖放要等窗口真正建立（map）后才能拿到顶层句柄，所以推迟到事件循环里装。
        self.root.after(150, self._enable_drop)
        # 用户拖动窗口边缘改尺寸 → 记住它，下次打开照这个开。
        # 绑在 root 上而不是自己做拖拽检测：<Configure> 在窗口改尺寸时
        # 会连续触发，所以 _remember_size 里做了 600ms 防抖。
        self.root.bind("<Configure>", self._remember_size, add="+")
        # 【关键】接管 Tk 的异常出口。
        # 默认行为是把 traceback 打到 stderr —— 而本工具由 pythonw.exe 启动，
        # stderr 是个空设备，异常就这么彻底消失了。表现是：点了按钮毫无反应，
        # 没有任何提示，也没有任何日志。用户报的「机构候选点了没反应」就是
        # `tk.Toplevel(self)` 抛 AttributeError 被这样吞掉的。
        # 接管之后，任何回调里的意外都会写进运行日志，并且落盘完整 traceback。
        self.root.report_callback_exception = self._on_tk_error
        # 键盘快捷键：Ctrl+O 添加文件 / F5 重新探测引擎状态
        self.root.bind("<Control-o>", lambda _e: self.on_add_files())
        self.root.bind("<Control-O>", lambda _e: self.on_add_files())
        self.root.bind("<F5>", lambda _e: self._spawn_probe(True))

    def _on_tk_error(self, exc, val, tb):
        """Tkinter 回调里的未捕获异常 → 界面上说一声，别静默吞掉。"""
        brief = "%s: %s" % (getattr(exc, "__name__", exc), val)
        try:
            self.write_log("界面操作出错：%s" % brief, "err")
            self.write_log("  这不是脱敏本身的问题，规则脱敏照常能用。"
                           "完整堆栈已写进日志文件", "dim")
        except Exception:
            pass
        try:
            d = core.LOG_DIR if hasattr(core, "LOG_DIR") else os.path.dirname(
                os.path.abspath(__file__))
            p = os.path.join(d, "gui_errors.log")
            with io.open(p, "a", encoding="utf-8") as f:
                f.write("\n===== %s =====\n"
                        % time.strftime("%Y-%m-%d %H:%M:%S"))
                f.write("".join(traceback.format_exception(exc, val, tb)))
        except Exception:
            pass

    # ---------------------------------------------------------- 界面
    def _style_ttk(self):
        """ttk 控件（下拉框 / 滚动条）统一到新设计语言。

        Windows 默认的 vista 主题没法改配色（白框+系统灰箭头），换成 clam
        之后才能把边框、箭头、底色都调成我们的米白+靛蓝一系。
        """
        try:
            st = ttk.Style(self.root)
            st.theme_use("clam")
            st.configure("TScrollbar", background="#d7deec", troughcolor=BG,
                         bordercolor=BG, arrowcolor=MUTED, relief="flat",
                         lightcolor="#d7deec", darkcolor="#d7deec",
                         gripcount=0)
            st.map("TScrollbar", background=[("active", "#c4cde0")])
            st.configure("TCombobox", fieldbackground=CARD, background=CARD,
                         foreground=TEXT, arrowcolor=MUTED,
                         bordercolor=BORDER, lightcolor=CARD, darkcolor=CARD,
                         selectbackground=ACCENT_SOFT, selectforeground=TEXT,
                         arrowsize=13, padding=3)
            st.map("TCombobox",
                   fieldbackground=[("readonly", CARD)],
                   background=[("readonly", CARD)],
                   bordercolor=[("focus", ACCENT)])
        except Exception:
            pass

    def _build(self):
        self._style_ttk()
        # ---------- 标题栏（品牌块 + 标题/副标题 + 版本徽标） ----------
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=24, pady=(20, 12))

        mark = tk.Canvas(head, width=44, height=44, bg=BG,
                         highlightthickness=0, bd=0)
        mark.pack(side="left")
        _round_rect(mark, 0, 0, 44, 44, 13, fill=ACCENT, outline="")
        # 右上角一颗浅色小圆点做点缀（画在圆角方块内部，边界干净）
        mark.create_oval(27, 6, 38, 17, fill="#8b89f5", outline="")
        mark.create_text(22, 23, text="卷", fill="#ffffff",
                         font=(FONT, 16, "bold"))

        htext = tk.Frame(head, bg=BG)
        htext.pack(side="left", padx=(12, 0))
        trow = tk.Frame(htext, bg=BG)
        trow.pack(anchor="w")
        tk.Label(trow, text=APP_NAME, bg=BG, fg=TEXT,
                 font=(FONT, 17, "bold")).pack(side="left")
        tk.Label(trow, text=APP_TAGLINE, bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="left", padx=(8, 0), pady=(4, 0))
        # 副标题不再写死显卡型号：探测到真实显卡后由 _sync_subtitle 更新。
        # 写死 "RTX 3080 Ti" 是开发时本机的卡，换机后界面会骗人。
        self.lb_sub = tk.Label(htext,
                               text="MinerU 4.5.3 · DeTars-PII 3.1.1 · 规则脱敏",
                               bg=BG, fg=MUTED, font=(FONT, 10))
        self.lb_sub.pack(anchor="w", pady=(2, 0))

        # 右上角：版本徽标 + 操作菜单
        vb = tk.Label(head, text=APP_VER, bg=ACCENT_SOFT, fg=ACCENT,
                      font=(FONT, 9, "bold"), padx=10, pady=3)
        vb.pack(side="right")
        self.btn_menu = _Pill(head, "菜单 ▾", self._show_menu,
                              style="ghost", fs=10, height=28)
        self.btn_menu.pack(side="right", padx=(0, 8))

        # ---------- 状态卡片（圆角卡） ----------
        card = _Card(self.root, pad=20, radius=18)
        card.pack(fill="x", padx=24, pady=(0, 14))
        cbody = card.body

        row = tk.Frame(cbody, bg=CARD)
        row.pack(fill="x", pady=(0, 2))

        self.dot = tk.Canvas(row, width=12, height=12, bg=CARD,
                             highlightthickness=0)
        self.dot.pack(side="left", pady=(5, 0))
        self._dot_id = self.dot.create_oval(1, 1, 11, 11, fill=MUTED, outline="")

        self.lb_status = tk.Label(row, text="正在检测 ...", bg=CARD, fg=TEXT,
                                  font=(FONT, 14, "bold"))
        self.lb_status.pack(side="left", padx=(9, 0))

        # 指标行
        metrics = tk.Frame(cbody, bg=CARD)
        metrics.pack(fill="x", pady=(10, 0))

        self.lb_mem = self._metric(metrics, "内存占用", "—")
        self.lb_gpu = self._metric(metrics, "加速设备", "—")

        # 按钮区
        btns = tk.Frame(self.root, bg=BG)
        btns.pack(fill="x", padx=24, pady=(0, 14))
        for i in range(3):
            btns.columnconfigure(i, weight=1)

        self.btn_start = self._button(btns, "启动引擎", GREEN, self.on_start, 0)
        self.btn_stop = self._button(btns, "停止", RED, self.on_stop, 1)
        self.btn_restart = self._button(btns, "重启", BLUE, self.on_restart, 2)

        # ---------- 分页：文档解析 / 信息脱敏 ----------
        # 不用 ttk.Notebook 是有原因的：Notebook 的高度由**所有页里最高的
        # 那一页**决定，装了两个功能高度不同的页之后，矮的那页底下会空出
        # 一大片灰（实测空 200px），看着像界面没画完。
        # 这里用两个自绘胶囊页签 + pack/pack_forget 切换，高度只跟当前页走。
        tabbar = tk.Frame(self.root, bg=BG)
        tabbar.pack(fill="x", padx=24, pady=(0, 2))

        self._tabs = {}
        self._tab_now = "parse"
        self._sz_job = None       # 记尺寸的防抖定时器
        for key, label in (("parse", "文档解析"), ("desens", "信息脱敏")):
            chip = _TabChip(tabbar, label,
                            lambda k=key: self._switch_tab(k))
            chip.pack(side="left", padx=(0, 6))
            self._tabs[key] = chip

        self.page_parse = tk.Frame(self.root, bg=BG)
        self.page_desens = tk.Frame(self.root, bg=BG)
        # both+expand：脱敏页里套了滚动容器，得撑满剩余高度才能滚
        self.page_parse.pack(fill="both", expand=True, padx=24, pady=(6, 0))
        self._paint_tabs()

        sec = self.page_parse
        sh = tk.Frame(sec, bg=BG)
        sh.pack(fill="x", pady=(10, 6))
        tk.Label(sh, text="待解析文件", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="left")

        self.tier_var = tk.StringVar(value="基础（快）")
        self.sel_tier = _Select(sh, self.tier_var, ("基础（快）", "精细（慢）"),
                                fs=10, height=30, width=120)
        self.sel_tier.pack(side="right")
        tk.Label(sh, text="档位", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="right", padx=(0, 6))
        _Tooltip(self.sel_tier,
                 "基础：速度快，清晰印刷体够用；精细：版面复杂时更准，慢约 1.6 倍")

        # 文件列表（支持把文件直接拖进来；空列表时叠一行引导文案）
        self._drop_card = _Card(sec, pad=10, radius=14)
        self._drop_card.pack(fill="x")
        fw = self._drop_card.body
        self.drop_frame = fw          # 保留旧引用名

        self.filelist = tk.Listbox(fw, bg=CARD, fg=TEXT, font=(FONT, 11),
                                   bd=0, highlightthickness=0,
                                   activestyle="none", height=6,
                                   selectbackground="#E4E8FF",
                                   selectforeground=TEXT)
        self.filelist.pack(side="left", fill="both", expand=True,
                           padx=(4, 0), pady=2)
        fsb = ttk.Scrollbar(fw, command=self.filelist.yview)
        fsb.pack(side="right", fill="y")
        self.filelist.configure(yscrollcommand=fsb.set)
        self.filelist.bind("<Double-Button-1>", self.on_file_open)
        self.lb_empty = tk.Label(fw, text="把 PDF / 扫描件 / 图片拖到这里\n或点下方「添加文件」",
                                 bg=CARD, fg=MUTED, font=(FONT, 11), justify="center")
        self.lb_empty.place(relx=0.5, rely=0.5, anchor="center")

        # 解析操作行
        pbar = tk.Frame(sec, bg=BG)
        pbar.pack(fill="x", pady=(7, 0))
        for i in range(3):
            pbar.columnconfigure(i, weight=1)

        self.btn_add = self._small_button(pbar, "＋ 添加文件",
                                          self.on_add_files, 0)
        self.btn_parse = self._small_button(pbar, "开始解析",
                                            self.on_parse, 1, BLUE)
        self.btn_outdir = self._small_button(pbar, "打开输出目录",
                                             self.on_open_outdir, 2)

        # 解析进度：一条细进度条 + 右侧文字
        # 进度条反映粗进度（按阶段加权），文字给精确信息（已解析几页）。
        # 两者都给，是因为单看百分比不知道走到哪了，单看页数又会在
        # 版面分析完成后停在 60/60 不动（后面还有一大段 OCR）。
        prow = tk.Frame(sec, bg=BG)
        self._prog_row = prow
        prow.pack(fill="x", pady=(8, 0))

        # 不用 ttk.Progressbar：Windows 的 vista 主题是原生绘制，
        # configure(background=...) 完全不生效，跑起来是系统默认的绿色，
        # 跟这套配色打架。Canvas 自绘反而更简单也更贴合。
        # 先放右侧文字、再放进度条，否则进度条先占位后不会跟着撑开
        self.lb_prog = tk.Label(prow, text="", bg=BG, fg=MUTED,
                                font=(FONT, 9), width=28, anchor="w")
        self.lb_prog.pack(side="right", padx=(10, 0))

        self.prog = _ProgBar(prow, height=6)
        self.prog.pack(side="left", fill="x", expand=True)

        self.lb_hint = tk.Label(sec, text="", bg=BG, fg=MUTED,
                                font=(FONT, 9))
        self.lb_hint.pack(anchor="w", pady=(5, 0))
        self._drop_ok = False
        self._update_hint()
        # 空闲时不显示进度行，界面干净些；开始解析时才 pack 出来
        self._prog_row.pack_forget()

        # 日志
        # 【为什么不再 expand】日志和上面的页如果都 expand，Tk 会按权重大致
        # 平分剩余高度。实测脱敏页只拿到 292px，而它的内容要 423px —— 于是
        # 明明窗口够大也得滚。改成：页面优先吃剩余空间，日志拿固定高度。
        # 想让日志更高，把 Text 的 height 调大即可（7 行约 140px）。
        logf = tk.Frame(self.root, bg=BG)
        logf.pack(fill="both", expand=False, padx=24, pady=(0, 10))

        bar = tk.Frame(logf, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        tk.Label(bar, text="运行日志", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="left")
        _Pill(bar, "清空", self.clear_log, style="link", fs=10,
              height=24).pack(side="right")

        self._log_card = _Card(logf, pad=8, radius=14)
        self._log_card.pack(fill="both", expand=True)
        wrap = self._log_card.body

        self.log = tk.Text(wrap, bg=CARD, fg=TEXT, font=("Consolas", 10),
                           bd=0, padx=10, pady=8, wrap="word",
                           state="disabled", cursor="arrow", height=7)
        self.log.pack(side="left", fill="both", expand=True)

        sb = ttk.Scrollbar(wrap, command=self.log.yview)
        sb.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=sb.set)

        self.log.tag_configure("ok", foreground=GREEN)
        self.log.tag_configure("err", foreground=RED)
        self.log.tag_configure("info", foreground=TEXT)
        self.log.tag_configure("dim", foreground=MUTED)

        # 脱敏页放在日志之后建，这样它的按钮回调能直接用 self.write_log
        self._build_desens(self.page_desens)

        # 页脚
        tk.Label(self.root, text="引擎常驻后台运行，关闭本窗口不会停止服务",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(pady=(0, 12))

    # ---------------------------------------------------------- 页签
    def _paint_tabs(self):
        for key, lb in self._tabs.items():
            on = (key == self._tab_now)
            if hasattr(lb, "set_active"):
                lb.set_active(on)
            else:
                lb.configure(fg=TEXT if on else MUTED,
                             font=(FONT, 10, "bold") if on else (FONT, 10),
                             bg=CARD if on else BG)

    def _switch_tab(self, key):
        if key == self._tab_now:
            return
        cur = self.page_parse if self._tab_now == "parse" else self.page_desens
        nxt = self.page_parse if key == "parse" else self.page_desens
        cur.pack_forget()
        # 页签条和页内容都要重新 pack，顺序不能反，否则页会跑到页签上面去。
        # fill/expand 要给 both+True：脱敏页里套了滚动容器，容器得撑满
        # 剩余高度才谈得上"内容超出就滚"。日志区是固定高度、在这之后 pack，
        # 所以它不会受影响，永远是底部那一条。
        nxt.pack(fill="both", expand=True, padx=24, pady=(6, 0),
                 after=self._tabs["parse"].master)
        self._tab_now = key
        self._paint_tabs()
        # 切过去之后要让滚动条重新判断一次要不要露面
        self.root.after(30, self._d_scrollbar_sync)
        self._fit_height()

    def _fit_height(self):
        """按当前页内容调窗口，**保证整个窗口留在屏幕内**。

        【修的是哪两个毛病】
        1. 原来只写 `geometry("{w}x{h}")`，不给位置 —— 窗口顶部钉在原处
           往下长。脱敏页比文档解析页高 480px，一涨，底部就长出屏幕外，
           用户必须手动拖。这是"每次都要拖"的第一层原因。
        2. 原来用 `_auto_hw` 判断"用户是否手动调过"，一旦用户拖过就
           **永久**不再自动调整 —— 连切页需要变高变矮都不管了。这是第二层。

        现在的规矩：
          · 用户拖过 → **完全按用户的尺寸**，只在放不下内容时补高/补宽（且不出屏）
          · 没拖过   → 按内容算，但仍受屏幕约束
          · 任何情况下都重算 x/y，底部留 60px 余量

        【宽度也要补】脱敏页是左右两栏（约 990px 宽），文档解析页只要
        600 多。首次打开窗口按解析页算宽，点「信息脱敏」若不加宽，
        右栏（模式 / 规则 / 模型辅助 / 开始脱敏）全被切在窗口外，要手动
        拖右下角才看得见。所以宽度同样按「内容需求」补齐（受屏幕限制）。
        """
        try:
            self.root.update_idletasks()
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            cur_w = self.root.winfo_width()
            cur_h = self.root.winfo_height()
            cur_x = self.root.winfo_rootx()
            cur_y = self.root.winfo_rooty()

            need_h = self.root.winfo_reqheight()
            need_w = self.root.winfo_reqwidth()
            max_h = sh - 120                     # 给任务栏和窗口标题栏留位
            max_w = sw - 80                      # 左右各留点边
            if self._user_wh:
                # 【用户拖的尺寸就是上限，除非内容放不下】
                # 早先写成 `need_h = max(need_h, user_h)` 再用 need_h 定高，
                # 但 need_h 来自 winfo_reqheight()，它受当前布局影响、可能
                # 偏小或偏大，结果就是"用户想 820，程序给他 620"。
                # 正确做法：用户值直接当目标，只有内容更高时才顶上去。
                cur_w = min(self._user_wh[0], sw - 40)
                need_h = max(self._user_wh[1], min(need_h, max_h))
            # 当前页放不下时把宽度补够（受屏幕限制）
            if need_w > cur_w:
                cur_w = min(need_w, max_w)
            target_h = max(400, min(need_h, max_h))

            # 关键：位置跟着高度走。底部不越过 (屏幕高 - 60)。
            ny = cur_y
            if ny + target_h > sh - 60:
                ny = sh - target_h - 60
            ny = max(20, ny)
            nx = min(max(10, cur_x), max(10, sw - cur_w - 20))

            if (cur_w, target_h, nx, ny) == (cur_w, cur_h, cur_x, cur_y):
                return
            self._fitting = True      # 期间别把这次变化记成"用户拖的"
            try:
                self.root.geometry("%dx%d+%d+%d" % (cur_w, target_h, nx, ny))
                self.root.update_idletasks()
            finally:
                self._fitting = False
        except Exception:
            self._fitting = False

    def _remember_size(self, event=None):
        """用户拖过窗口就记住尺寸（防抖 600ms，免得拖动过程中反复写盘）。

        `event.widget is self.root` 这个判断不能省：`<Configure>` 会被
        子控件的事件冒泡上来，不滤的话每加一个控件都触发一次，白忙。
        """
        if self._fitting:
            return
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        try:
            self.root.after_cancel(self._sz_job)
        except Exception:
            pass
        self._sz_job = self.root.after(600, self._do_remember_size)

    def _do_remember_size(self):
        if self._fitting:
            return
        try:
            # 窗口已经销毁时别再碰它：<Configure> 排队 600ms，期间用户
            # 完全可能已经把窗口关了，这时 winfo_* 会抛 TclError。
            if not self.root.winfo_exists():
                return
            w, h = self.root.winfo_width(), self.root.winfo_height()
            sh = self.root.winfo_screenheight()
            # 只记"合理的"尺寸：太小可能是布局瞬间的中间态
            if w < 500 or h < 400 or h > sh:
                return
            if self._user_wh == (w, h) and self._cfg.get("win_w") == w \
                    and self._cfg.get("win_h") == h:
                return
            self._user_wh = (w, h)
            self._cfg["win_w"] = w
            self._cfg["win_h"] = h
            _save_cfg(self._cfg)
        except Exception:
            pass


    # ---------------------------------------------------------- 脱敏页
    def _build_desens(self, sec):
        """信息脱敏页：选 md → 调规则 → 预览 / 出稿。

        页面只做"选文件和开关"，真正的替换逻辑全在 desensitize_core 里。

        【为什么是左右两栏 + 滚动兜底】
        原来 12 个区块纵向堆着，实测要 736px —— 文档解析页只要 255px。
        切到这一页窗口就得长 480px，长出去的那截跑到屏幕外，用户每次
        都得手动拖。按「左边选文件、右边调参数」分成两栏之后右栏约
        370px，整体少掉 360px。

        再套一层滚动容器是给极端情况兜底：1366×768 的笔记本上，哪怕
        分了栏也可能放不下，那时至少能滚，而不是逼用户拖窗口。
        """
        if desens is None:
            tk.Label(sec, text="脱敏模块未加载（desensitize_core.py 缺失）",
                     bg=BG, fg=RED, font=(FONT, 10)).pack(pady=40)
            return

        # ---- 滚动兜底
        # Canvas + 内嵌 Frame 是 tk 里做整体滚动的常规做法：
        # Canvas 自己不变，里面装一个完整尺寸的 body，靠 yview 移动它。
        host = tk.Frame(sec, bg=BG)
        host.pack(fill="both", expand=True, pady=(6, 0))
        host.columnconfigure(0, weight=1)
        host.rowconfigure(0, weight=1)

        self.d_canvas = tk.Canvas(host, bg=BG, highlightthickness=0, bd=0)
        self.d_canvas.grid(row=0, column=0, sticky="nsew")
        self.d_vsb = ttk.Scrollbar(host, orient="vertical",
                                   command=self.d_canvas.yview)
        # 滚动条默认不网格化，只有内容超高才出现 —— 平时露出来反而碍眼
        self.d_canvas.configure(yscrollcommand=self._d_scroll_set)

        body = tk.Frame(self.d_canvas, bg=BG)
        self._d_body = body
        self._d_body_id = self.d_canvas.create_window((0, 0), window=body,
                                                     anchor="nw")
        body.bind("<Configure>", self._d_body_conf)
        self.d_canvas.bind("<Configure>", self._d_canvas_conf)
        # 鼠标滚轮：进到脱敏页才绑，免得跟别处的滚动打架
        self._bind_wheel(self.d_canvas, body)

        # ---- 左右两栏
        # 左：选什么（文件、清单）。右：怎么脱（模式、规则、执行）。
        # 这个划分让视线从左到右正好是"输入 → 处理"的顺序。
        cols = tk.Frame(body, bg=BG)
        cols.pack(fill="both", expand=True)
        left = tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 14))
        right = tk.Frame(cols, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        # 简称，后面所有区块的 parent 都用它。用 L/R 而不是 left/right 是
        # 为了在长函数里一眼看出"这块归哪边"。
        L, R = left, right

        # ---- 文档列表
        head = tk.Frame(L, bg=BG)
        head.pack(fill="x", pady=(10, 6))
        tk.Label(head, text="待脱敏文件", bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(side="left")
        self.d_count = tk.Label(head, text="", bg=BG, fg=MUTED,
                                font=(FONT, 9))
        self.d_count.pack(side="right")

        self._d_list_card = _Card(L, pad=8, radius=14)
        self._d_list_card.pack(fill="x")
        wrap = self._d_list_card.body
        self.d_list = tk.Listbox(wrap, bg=CARD, fg=TEXT, font=(FONT, 10),
                                 bd=0, highlightthickness=0,
                                 activestyle="none", height=5,
                                 selectmode="extended",
                                 selectbackground="#E4E8FF",
                                 selectforeground=TEXT)
        self.d_list.pack(side="left", fill="both", expand=True,
                         padx=(4, 0), pady=2)
        dsb = ttk.Scrollbar(wrap, command=self.d_list.yview)
        dsb.pack(side="right", fill="y")
        self.d_list.configure(yscrollcommand=dsb.set)
        # 双击直接用系统默认程序打开（.md 一般绑在 Typora / VSCode 上）
        self.d_list.bind("<Double-Button-1>", self.on_d_open)
        # 换选中文件时刷新「模型辅助」那一行的候选状态 —— 每份卷宗
        # 的候选文件是各存各的，不刷新会让人以为上一份的候选还在。
        self.d_list.bind("<<ListboxSelect>>",
                         lambda e: self._refresh_model_label())

        # ---- 操作行
        dbar = tk.Frame(L, bg=BG)
        dbar.pack(fill="x", pady=(7, 0))
        for i in range(3):
            dbar.columnconfigure(i, weight=1)
        self.btn_d_add = self._small_button(dbar, "＋ 添加 MD",
                                            self.on_d_add, 0)
        self.btn_d_scan = self._small_button(dbar, "扫描输出目录",
                                             self.on_d_scan, 1)
        self.btn_d_out = self._small_button(dbar, "打开输出目录",
                                            self.on_open_outdir, 2)

        # ---- 模式（原来只叫"强度"，现在多了两个不是"强度"的东西：
        #      「仅标注」压根不替换、「仅主体」只换主体不碰号码。
        #      所以标签改成"模式"，六选一。）
        lv = tk.Frame(R, bg=BG)
        lv.pack(fill="x", pady=(10, 0))
        tk.Label(lv, text="模式", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(anchor="w")
        self.d_level = tk.StringVar(value="soft")
        # 顺序按"改得越来越少"排：标注(不改) → 仅主体 → 轻度 → 标准 → 最严。
        # 这里原本叫「仅号码」，和后来新增的「仅主体」并排时会产生歧义——
        # 用户会以为"仅号码"意味着姓名也不换，其实姓名/单位/地址始终都换。
        # 文案要跟实际行为对齐：只有「仅主体」保留号码，其余脱敏档位
        # 姓名/单位/地址都会换掉。写成"只脱证件号码"会让人以为名字会留着，
        # 那是很危险的理解偏差。
        #
        # 【6 个选项分两行】右栏 470px 宽，一行塞 6 个会把「自定义」挤到
        # 看不见（实测就被切掉了）。3+3 排开，每个都有一整行可用宽度。
        row = None
        _modes = (("mark", "仅标注", "只在原文上标出敏感处，一个字不改"),
                  ("entity", "仅主体", "只替换姓名/单位/地址，号码保持原样"),
                  ("hard", "轻度", "只脱号码类的硬指标"),
                  ("soft", "标准", "号码 + 姓名/单位/地址，日常用这档"),
                  ("keep", "最严", "在标准基础上再脱邮编等弱特征"),
                  ("manual", "自定义", "开关全由你勾：规则 / 机构 / 模型辅助，勾上的才脱"))
        for i, (val, txt, tip) in enumerate(_modes):
            if i % 3 == 0:
                row = tk.Frame(lv, bg=BG)
                row.pack(fill="x", pady=(2, 0))
            ch = _Choice(row, txt, self.d_level, val,
                         command=self._sync_rules, fs=10, height=30)
            ch.pack(side="left", padx=(0, 8))
            _Tooltip(ch, tip)

        # ---- 规则开关（每条规则一个勾，关掉就跳过）
        rf = tk.Frame(R, bg=BG)
        rf.pack(fill="x", pady=(8, 0))
        self.d_rules = {}
        # 【每行 3 列，不是 5 列】分栏之后右栏只有 470px 宽，5 列时
        # 「统一社会信用代码」那一列会被切掉，用户看不到也点不到。
        # 3 列 x 5 行的代价是多占 2 行（约 40px），换来的是每条都完整可见。
        ncol = 3
        for i, r in enumerate(desens.RULES):
            # 以前这里把 "keep" 档的规则（邮编）直接 continue 掉，只在「最严」
            # 时才在引擎里生效——结果是最严档悄悄多脱了一类，界面上却找不到
            # 那个勾，用户想关掉都没地方关。现在全列出来，靠灰显表达
            # 「当前档位不生效」。
            v = tk.BooleanVar(value=True)
            cb = _Toggle(rf, text=r["name"], variable=v, fs=10, height=24)
            cb.grid(row=i // ncol, column=i % ncol, sticky="w",
                    padx=(0, 14), pady=(0, 4))
            self.d_rules[r["id"]] = {"var": v, "level": r["level"], "w": cb}


        # ---- 机构脱敏（默认保留）
        # 默认不勾，是有法律依据的：最高法《关于人民法院在互联网公布裁判
        # 文书的规定》要求保留法院名称与案号，2026 年初还通报整改过一批
        # 把法院、法官一起隐去的法院。所以不能替用户默认脱掉。
        # 但确有场景要脱（案卷丢给外部模型、做教学案例、当事人本身就是
        # 某区市监局），所以给两个开关，由用户当场决定。
        jf = tk.Frame(R, bg=BG)
        jf.pack(fill="x", pady=(7, 0))
        tk.Label(jf, text="机构", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(0, 8))
        self.d_judicial = tk.BooleanVar(value=False)
        self.d_gov = tk.BooleanVar(value=False)
        self._org_cbs = []
        for var, txt in ((self.d_judicial, "裁判机构/调解组织"),
                         (self.d_gov, "其他国家机关")):
            cb = _Toggle(jf, text=txt, variable=var, fs=10, height=24)
            cb.pack(side="left", padx=(0, 12))
            self._org_cbs.append(cb)
        # 说明文字另起一行，用小字。
        # 【为什么不挤在同一行】右栏只有 470px，两个勾选框已占掉大半，
        # 说明文字挂在同一行会被右边界切掉（实测只能看到「（法院/检察院/仲裁」）。
        # 宁可多占 13px 也要把话说完 —— 这句是「默认保留」的唯一提示，
        # 看不全等于没提示。
        tk.Label(R, text="法院/检察院/仲裁委/市监局/知产局等默认保留，勾上才脱敏",
                 bg=BG, fg=MUTED, font=(FONT, 8), anchor="w",
                 justify="left").pack(fill="x", pady=(1, 0))

        # ---- 保留清单（按条目点名放行）
        # 上面那两个开关是**按类型**放行（所有法院都留着），这里解决的是
        # 类型开关解决不了的那类判断：「这家鉴定所在本案里是背景，不是
        # 当事人」「这个银行名是交易对手，脱了反而看不懂案子的资金走向」。
        # 规则集永远猜不到这种判断，只能留一个人工入口。
        kf = tk.Frame(L, bg=BG)
        kf.pack(fill="x", pady=(7, 0))
        tk.Label(kf, text="手工清单", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(0, 8))
        _Pill(kf, "逐条点名…", self.on_d_keep, style="ghost", fs=10,
              height=28).pack(side="right")
        self.d_keep = self._load_keep()
        self.lb_keep = tk.Label(kf, text="", bg=BG, fg=MUTED, font=(FONT, 9),
                                anchor="w")
        self.lb_keep.pack(side="left", fill="x", expand=True)
        self._refresh_keep()

        tk.Label(L, text="一张表管两件事：哪些词保留不动、哪些词要脱成什么。"
                           "各模式都生效：在自动结果上做增删；"
                           "「自定义」模式下只有你勾的开关和这张表里的词会动",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="left",
                 anchor="w", wraplength=600).pack(fill="x", pady=(2, 0))

        # ---- 自定义词条
        cf = tk.Frame(L, bg=BG)
        cf.pack(fill="x", pady=(9, 0))
        tk.Label(cf, text="自定义词", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(0, 6))
        self.d_term = tk.Entry(cf, bg=CARD, fg=TEXT, font=(FONT, 10), bd=0,
                               highlightbackground=BORDER,
                               highlightthickness=1, insertbackground=TEXT)
        self.d_term.pack(side="left", fill="x", expand=True, ipady=4)
        self.d_term.bind("<Return>", lambda _e: self.on_d_term())
        self.d_term_btn = _Pill(cf, "添加", self.on_d_term, style="ghost",
                                fs=10, height=28)
        self.d_term_btn.pack(side="left", padx=(6, 0))
        self.d_terms = []
        self.terms_box = _TermChips(L, self._remove_term)
        self.terms_box.pack(fill="x", pady=(6, 0))

        # ---- 本地模型辅助（DeTars-PII）
        # 【为什么是"辅助"而不是"接管"】模型在数字类上 43% 是噪音
        # （CARD_DETAIL 全是「2300」、EMAIL 把「吉安」当邮箱），而规则的正则
        # 对卡号/身份证是精确的。所以模型只管两件规则做不到的事：
        # 补"纯叙述性出现"的人名（「老板是刘小鹏」这种没有角色词、不在表格
        # 里的人），以及同一个住址的 OCR 变体。数字类和机构名一律不碰。
        #
        # 【机构为什么不自动脱】用户 2026-12-13 定的原则：「公司/银行/海关/
        # 公安机关等很大程度上还是默认不脱…脱敏操作很可能导致语境错乱」。
        # 「本院认为」一涂整段就废了。所以机构候选只出建议清单，人勾了才脱。
        #
        # 【为什么走独立进程】detars_pii 只装在 pii-env，GUI 跑在 env/。
        # 往主环境装会和 MinerU 的 onnxruntime（WindowsML / DirectML）打架。
        # 走 subprocess 还顺带拿到了进度、终止、续跑三件事。
        self.mbox = tk.Frame(R, bg=BG)
        mbox = self.mbox
        mbox.pack(fill="x", pady=(10, 0))

        mh = tk.Frame(mbox, bg=BG)
        mh.pack(fill="x")
        tk.Label(mh, text="模型辅助", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(0, 8))
        self.d_model = tk.BooleanVar(value=False)
        self.cb_model = _Toggle(mh, text="补人名/地址", variable=self.d_model,
                                command=self._refresh_model_label,
                                fs=10, height=24)
        self.cb_model.pack(side="left", padx=(0, 10))
        _Tooltip(self.cb_model,
                 "用本地 DeTars 模型补规则抓不到的人名/地址（首次加载模型要多等几秒）")
        # 按钮区放在标题行，从右往左排：机构候选 / 终止 / 生成
        self.btn_d_orgsug = _Pill(mh, "机构候选…", self.on_d_org_suggest,
                                  style="ghost", fs=10, height=28)
        self.btn_d_orgsug.configure(state="disabled")
        self.btn_d_orgsug.pack(side="right")
        self.btn_d_stop = _Pill(mh, "终止", self.on_d_stop_gen,
                                style="soft-red", fs=10, height=28)
        self.btn_d_stop.configure(state="disabled")
        self.btn_d_stop.pack(side="right", padx=(0, 6))
        self.btn_d_gen = _Pill(mh, "生成候选…", self.on_d_gen_candidates,
                               style="ghost", fs=10, height=28)
        self.btn_d_gen.configure(state="disabled")
        self.btn_d_gen.pack(side="right", padx=(0, 6))

        # 进度条：只在生成/中断时显示，平时隐藏（不占视觉噪音）
        self.mrow = tk.Frame(mbox, bg=BG)
        self.mprog = _ProgBar(self.mrow, height=5)
        self.mprog.pack(side="left", fill="x", expand=True)
        self.mprog_txt = tk.Label(self.mrow, text="", bg=BG, fg=MUTED,
                                  font=(FONT, 9))
        self.mprog_txt.pack(side="right", padx=(8, 0))

        self.lb_model = tk.Label(mbox, text="", bg=BG, fg=MUTED, font=(FONT, 9),
                                 anchor="w", justify="left", wraplength=600)
        self.lb_model.pack(fill="x", pady=(3, 0))

        self._org_suggest = []      # 上一次生成的机构候选（review 档）
        self._model_proc = None     # 正在跑的 subprocess.Popen
        self._model_killed = False  # 是不是用户自己点的终止（决定日志措辞）
        self._model_path = None     # 它作用在哪份文件上
        self._model_t0 = 0.0
        self._model_eta = 0.0

        # ---- 影像打码（PDF 专用）
        #
        # 和上面那排按钮不是一回事：上面处理的是 md 文本，这里处理的是
        # PDF 原页。为什么要单开一个入口，而不是"脱敏时顺手打个码"：
        # 打码的产物是**位图 PDF**，体积大、不能搜索，只在"要交给外面的人
        # 看页面、又不能让页面上的字被复制走"时才需要。默认给每份 md 都
        # 配一份打码 PDF，是拿体积和可检索性去换一个多数场景用不上的保障。
        pf = tk.Frame(R, bg=BG)
        pf.pack(fill="x", pady=(6, 0))
        pf.columnconfigure(1, weight=1)     # 按钮走 grid（_small_button 用 grid），
        self.btn_d_pdf = self._small_button(   # 同容器里不能再混 pack
            pf, "选 PDF 打码…", self.on_d_pdf, 0)
        tk.Label(pf, text="盖黑块回 PDF 原页，文字层一并清掉",
                 bg=BG, fg=MUTED, font=(FONT, 9),
                 anchor="w").grid(row=0, column=1, sticky="w", padx=(8, 0))

        # ---- 映射表开关（单独按钮 + 警告，用户明确要求）
        # 放在左栏：它决定「多出一个交付物」，属于"要输出什么"，
        # 跟左栏的选文件是一类事；放在右栏还会让右栏比左栏高 64px。
        mf = tk.Frame(L, bg=BG)
        mf.pack(fill="x", pady=(8, 0))
        self.d_map = tk.BooleanVar(value=False)
        _Toggle(mf, text="同时生成映射表（含原文，切勿外发）",
                variable=self.d_map, fs=10, height=24, fg=AMBER).pack(side="left")
        # 「打开映射表」：有映射表时可用（跑过带映射表的脱敏后点亮）；
        # 没有的话点它会去输出目录找最新的映射表，找不到给出提示
        self._last_map_path = ""
        self.btn_d_mapopen = _Pill(mf, "打开映射表", self.on_open_map,
                                   style="ghost", fs=9, height=26)
        self.btn_d_mapopen.configure(state="disabled")
        self.btn_d_mapopen.pack(side="left", padx=(8, 0))

        # ---- 执行
        ab = tk.Frame(R, bg=BG)
        ab.pack(fill="x", pady=(8, 2))
        for i in range(2):
            ab.columnconfigure(i, weight=1)
        self.btn_d_preview = self._small_button(ab, "预览改动", self.on_d_preview,
                                             0)
        self.btn_d_run = self._small_button(ab, "开始脱敏", self.on_d_run,
                                            1, BLUE)

        self.lb_d_hint = tk.Label(
            L, text="", bg=BG, fg=MUTED, font=(FONT, 9), anchor="w",
            justify="left", wraplength=600)
        self.lb_d_hint.pack(fill="x", pady=(4, 0))
        self._d_hint()

        self.on_d_scan(silent=True)

    def _d_hint(self):
        """底部说明随模式变——固定一句"姓名始终脱敏"在「仅标注」下是错的。"""
        lv = self.d_level.get()
        if lv == "mark":
            txt = ("仅标注：一个字都不改，只把涉敏处加粗，输出 .标注.md，"
                   "供你人工核验有没有漏标。")
        elif lv == "entity":
            txt = ("仅主体：只换姓名/单位/地址，号码一律不动。"
                   "适合拿去外部做案情分析。")
        elif lv == "manual":
            n = len(self._manual_mask()) + len(self.d_terms or [])
            txt = ("自定义：上面的规则开关、机构开关、模型辅助全由你勾 —— "
                   "勾上的才脱。默认全勾（等同最严），不想要的关掉即可。")
            if n:
                txt += f"手工清单里的 {n} 条词照常叠加。"
        else:
            txt = ("姓名/单位/地址始终脱敏，此档只决定号码类规则开几条。")
        try:
            self.lb_d_hint.configure(text=txt)
        except Exception:
            pass

    # ---------------------------------------------------- 脱敏页滚动兜底
    def _d_body_conf(self, _e=None):
        """内层内容尺寸变了 → 更新可滚动范围 + 让画布报出真实需求尺寸。

        【必须同步 canvas 的 height/width】Canvas 是"哑"的容器：它不关心
        里面 create_window 塞了多大的 frame，自己永远报默认尺寸。于是
        `root.winfo_reqheight()` / `reqwidth()` 算出来是「空画布」的尺寸：
          · 高度差 106px → `_fit_height` 把窗口定得太矮，明明能放下却要滚；
          · 宽度报 418 而内容要 987 → 切到脱敏页时窗口不扩宽，右栏（模式/
            规则/模型辅助）被切在窗口外，用户得手动拖大才能看见。
        把 canvas 的 height/width 设成内容需求尺寸，req* 才可信。
        """
        try:
            self.d_canvas.configure(scrollregion=self.d_canvas.bbox("all"))
            self.d_canvas.configure(height=self._d_body.winfo_reqheight())
            self.d_canvas.configure(width=self._d_body.winfo_reqwidth())
        except Exception:
            pass
        self._d_scrollbar_sync()

    def _d_canvas_conf(self, e):
        """画布尺寸变了 → 把内层撑到画布宽度，否则右侧会空一条。"""
        try:
            self.d_canvas.itemconfigure(self._d_body_id, width=e.width)
        except Exception:
            pass
        self._d_scrollbar_sync()

    def _d_scrollbar_sync(self):
        """内容比可视区高才显示滚动条，否则收起。

        【为什么要动态显隐】平时内容放得下的时候右侧挂一条灰滚动条，
        既碍眼又暗示"下面还有东西"，其实没有。
        """
        try:
            self.d_canvas.update_idletasks()
            need = self._d_body.winfo_reqheight()
            have = self.d_canvas.winfo_height()
            if need > have + 2:
                if not self.d_vsb.winfo_ismapped():
                    self.d_vsb.grid(row=0, column=1, sticky="ns")
            else:
                if self.d_vsb.winfo_ismapped():
                    self.d_vsb.grid_remove()
                # 内容变矮之后滚到一半的位置要归零，否则会空一截
                self.d_canvas.yview_moveto(0)
        except Exception:
            pass

    def _d_scroll_set(self, first, last):
        """把 yview 的回调转给滚动条（滚动条可能没显示，照样更新）。"""
        try:
            self.d_vsb.set(first, last)
        except Exception:
            pass

    def _bind_wheel(self, *widgets):
        """鼠标滚轮。

        tk 在 Windows 上滚轮事件只发给"有焦点"的窗口，而 Canvas 一般
        拿不到焦点，所以要显式绑 <MouseWheel> 并手动 yview_scroll。
        只绑在脱敏页的容器上，不影响别的页。
        """
        def on_wheel(e):
            try:
                if self.d_vsb.winfo_ismapped():     # 没滚动条就别截事件
                    self.d_canvas.yview_scroll(
                        -1 if e.delta > 0 else 1, "units")
            except Exception:
                pass
            return "break"

        for w in widgets:
            try:
                w.bind("<MouseWheel>", on_wheel, add="+")
            except Exception:
                pass

    def _metric(self, parent, label, value):
        box = tk.Frame(parent, bg=CARD)
        box.pack(side="left", padx=(0, 42))
        tk.Label(box, text=label, bg=CARD, fg=MUTED,
                 font=(FONT, 9)).pack(anchor="w")
        lb = tk.Label(box, text=value, bg=CARD, fg=TEXT,
                      font=(FONT, 14, "bold"))
        lb.pack(anchor="w", pady=(2, 0))
        return lb

    def _button(self, parent, text, color, cmd, col):
        # 三种主操作各自的「语气」：启动 = 实心绿（主要动作），
        # 停止 = 红色淡底，重启 = 靛蓝淡底
        if color == GREEN:
            style = "green"
        elif color == RED:
            style = "soft-red"
        else:
            style = "soft"
        b = _Pill(parent, text, cmd, style=style, fs=12, bold=True, height=42)
        b.grid(row=0, column=col, padx=(0 if col == 0 else 10, 0), sticky="ew")
        return b

    def _small_button(self, parent, text, cmd, col, color=None):
        style = "accent" if (color == BLUE) else "ghost"
        b = _Pill(parent, text, cmd, style=style, fs=10, height=32)
        b.grid(row=0, column=col, padx=(0 if col == 0 else 8, 0), sticky="ew")
        return b

    # ---------------------------------------------------------- 日志
    def write_log(self, msg, tag="info"):
        self.log_q.put((msg, tag))

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _flush_log(self):
        while True:
            try:
                msg, tag = self.log_q.get_nowait()
            except queue.Empty:
                return
            self.log.configure(state="normal")
            self.log.insert("end", msg + "\n", tag)
            self.log.see("end")
            self.log.configure(state="disabled")

    # ---------------------------------------------------------- 状态
    def _set_status(self, text, color):
        self.lb_status.configure(text=text)
        self.dot.itemconfigure(self._dot_id, fill=color)

    def _refresh_async(self):
        # 快路径只扫进程和端口（约 30 毫秒），每次刷新都用。
        #
        # 显卡信息要调 mineru status（约 3.8 秒），只在两个时机探：
        #   1) 首次打开面板
        #   2) 发现引擎在运行、但还不知道显卡（比如在面板外被启动 / 刚重启）
        # 启动完成后那一探由 _done() 触发。其余时间一律走快路径——
        # 显卡型号启动后就固定了，反复花 3.8 秒调 CLI 纯属浪费，
        # 而且每多调一次 CLI 就多一次拉起控制台子进程的机会。
        self._tick += 1
        want_detail = (self._tick == 1) or (self._running and self._gpu_ready is None)
        if not self.busy:
            self._spawn_probe(want_detail)
        self.root.after(3000, self._refresh_async)

    def _spawn_probe(self, detail=False):
        # detail 请求不丢弃：如果当前有探测在跑，先记下来，等它结束后补一次，
        # 否则刚完成启动时那次需要显卡信息的探测会被快探测挤掉。
        if detail:
            self._want_detail = True
        if self._probing:
            return
        d = self._want_detail
        self._want_detail = False
        self._probing = True
        threading.Thread(target=self._probe, args=(d,), daemon=True).start()

    def _probe(self, detail=False):
        try:
            self.state_q.put(core.state(detail=detail))
        except Exception as exc:
            self.state_q.put({"error": repr(exc)})
        finally:
            self._probing = False

    def _sync_subtitle(self):
        """副标题：一眼看出这工具靠什么本地模型跑。

        v0.3.2 起把用到的本地模型都摆上来（而不只是 MinerU）：
          MinerU 4.5.3（文档解析）· DeTars-PII 3.1.1（模型辅助）· 规则脱敏
        探测到显卡后再追加「显卡型号 · DirectML 加速」。
        显卡名用短名（去掉 NVIDIA GeForce 前缀），否则 648px 宽的默认
        窗口里这行会被裁掉；完整型号在状态卡的「加速设备」里。
        """
        try:
            if not hasattr(self, "lb_sub"):
                return
            parts = ["MinerU 4.5.3", "DeTars-PII 3.1.1", "规则脱敏"]
            if self._gpu_name:
                parts.append(_short_gpu(self._gpu_name))
            if self._gpu_ready:
                parts.append("DirectML 加速")
            self.lb_sub.configure(text=" · ".join(parts))
        except Exception:
            pass

    def _apply_state(self):
        try:
            st = self.state_q.get_nowait()
        except queue.Empty:
            return
        if self.busy:
            return
        if "error" in st:
            self._set_status("状态检测失败", AMBER)
            return
        # 快路径不带显卡信息（None），沿用上次已知结果，别把界面降级成"加载中"
        if st.get("gpu_ready") is not None:
            self._gpu_ready = st["gpu_ready"]
            if st.get("gpu_name"):
                self._gpu_name = st["gpu_name"]
                self._sync_subtitle()
        # 记录运行状态，供下一轮 _refresh_async 判断是否需要补一次 detail 探测
        self._running = bool(st["running"])
        if not self._running:
            # 停下来了，显卡信息作废；下次再起来要重新识别
            self._gpu_ready = None
            self._gpu_name = ""
            self._sync_subtitle()
        if st["running"]:
            if self._gpu_ready:
                self._set_status("运行中 · GPU 就绪", GREEN)
            elif self._gpu_ready is False:
                self._set_status("运行中 · 加载中", AMBER)
            else:
                self._set_status("运行中 · 检测中", AMBER)
        else:
            self._set_status("已停止", RED)
        self.lb_mem.configure(text=f"{st['mem_mb']} MB" if st["mem_mb"] else "—")
        if st["running"]:
            self.lb_gpu.configure(text=self._gpu_name or ("DirectML" if self._gpu_ready else "—"))
        else:
            self.lb_gpu.configure(text="—")

    # ---------------------------------------------------------- 文档解析
    def _enable_drop(self):
        """给窗口装上"拖文件进来"的能力（Windows 原生，无第三方依赖）"""
        if drop_target is None:
            return
        try:
            ok = drop_target.enable_drop(self.root, self._on_drop_raw)
        except Exception:
            ok = False
        self._drop_ok = bool(ok)
        # 提示文案依赖"能不能拖"，装好后要刷新一次
        self._update_hint()

    def _on_drop_raw(self, paths):
        """⚠️ 这个回调运行在窗口的消息处理过程中，绝对不能碰 Tk 控件。

        直接把路径塞进队列，交给主循环的 _flush_drop 处理。
        """
        try:
            self.drop_q.put(list(paths))
        except Exception:
            pass

    def _flush_drop(self):
        try:
            paths = self.drop_q.get_nowait()
        except queue.Empty:
            return
        # 收到拖放立刻给个视觉反馈：边框闪一下绿
        self._flash_drop_frame()
        self._add_paths(paths, from_drop=True)

    def _flash_drop_frame(self):
        try:
            self._drop_card.set_line(GREEN)
            self.root.after(600, lambda: self._drop_card.set_line(BORDER))
        except Exception:
            pass

    def _update_hint(self):
        """列表空/非空时给不同提示；有拖放能力时优先教拖拽"""
        if self.files:
            txt = "双击「完成」的条目可直接打开识别结果"
        else:
            # 空列表时框内已经有引导语了，这里不再复读 "拖进来"，改说结果去哪
            txt = "支持 PDF / 扫描件 / 图片；解析结果写入原文件旁 output/<原文件名>.md（或你设置的输出目录）"
        try:
            self.lb_hint.configure(text=txt)
        except Exception:
            pass

    def _add_paths(self, paths, from_drop=False):
        """统一的"加入待解析列表"入口，按钮和拖放共用"""
        if self.parsing:
            self.write_log("正在解析，暂不能添加文件", "dim")
            return
        added, skipped, unsupported = 0, 0, []
        for raw in paths:
            p = os.path.abspath(raw)
            if not os.path.isfile(p):
                skipped += 1
                continue
            if not p.lower().endswith(core.SUPPORTED_EXT):
                unsupported.append(os.path.basename(p))
                continue
            if any(f["path"] == p for f in self.files):
                skipped += 1
                continue
            self.files.append({"path": p, "status": "待解析", "out": ""})
            added += 1

        if added:
            self._render_files()
            self._update_hint()
            how = "拖入" if from_drop else "添加"
            self.write_log(f"已{how} {added} 个文件，点「开始解析」", "dim")
        if unsupported:
            self.write_log("跳过不支持的文件：" + "、".join(unsupported[:3])
                           + (" 等" if len(unsupported) > 3 else ""), "dim")
        if skipped and not added:
            self.write_log("这些文件已在列表中，或不是有效文件", "dim")

    def _render_files(self):
        self.filelist.delete(0, "end")
        for f in self.files:
            name = os.path.basename(f["path"])
            self.filelist.insert("end", f"{name}    · {f['status']}")
        for i, f in enumerate(self.files):
            st = f["status"]
            if st.startswith("完成"):
                self.filelist.itemconfigure(i, foreground=GREEN)
            elif st.startswith("失败"):
                self.filelist.itemconfigure(i, foreground=RED)
            elif st.startswith("解析中"):
                self.filelist.itemconfigure(i, foreground=AMBER)
            else:
                self.filelist.itemconfigure(i, foreground=TEXT)
        # 空列表时叠一行引导（有内容就藏起来）
        try:
            if self.files:
                self.lb_empty.place_forget()
            else:
                self.lb_empty.place(relx=0.5, rely=0.5, anchor="center")
        except Exception:
            pass

    def _set_parse_enabled(self, on):
        st = "normal" if on else "disabled"
        for b in (self.btn_add, self.btn_parse):
            b.configure(state=st)

    def on_add_files(self):
        if self.parsing:
            return
        paths = filedialog.askopenfilenames(
            title="选择要识别的文档",
            filetypes=[
                ("可识别文档", "*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
                ("PDF", "*.pdf"),
                ("图片", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
                ("全部文件", "*.*"),
            ])
        if not paths:
            return
        self._add_paths(list(paths))

    def on_parse(self):
        if self.parsing or self.busy:
            return
        todo = [f["path"] for f in self.files
                if not f["status"].startswith("完成")]
        if not todo:
            self.write_log("没有待解析的文件（已完成的不会重复跑）", "dim")
            return

        tval = "basic" if self.tier_var.get().startswith("基础") else "standard"
        self.parsing = True
        self._set_parse_enabled(False)
        self._set_busy(True)          # 解析期间锁住启停按钮，别把引擎停掉
        self.write_log(f"=== 开始解析 {len(todo)} 个文件（档位 {tval}）===", "dim")
        self._prog_mark = 0
        self._cur_file = ""
        self._set_progress(0, "准备中 …", idle=False)

        def worker():
            ok_n = 0
            for idx, path in enumerate(todo, 1):
                self._cur_file = path
                self.parse_q.put(("status", path, "解析中"))
                if len(todo) > 1:
                    # write_log 本身就是往队列塞，从 worker 线程调用是安全的，
                    # 而且和 parse_file 的日志走同一条队列，顺序不会乱。
                    self.write_log(f"[{idx}/{len(todo)}] "
                                   + os.path.basename(path), "dim")
                self.prog_q.put(("reset",))

                def on_prog(info, _p=path):
                    self.prog_q.put(("tick", _p, info))

                out = core.default_out_path(path)
                try:
                    ok, msg = core.parse_file(path, out_md=out, tier=tval,
                                              log=self._log_cb,
                                              progress=on_prog)
                except Exception as exc:
                    self._log_cb("解析异常：" + repr(exc), "err")
                    ok, msg = False, "异常"
                self.prog_q.put(("finish",))
                self.parse_q.put(("status", path,
                                  ("完成 · " + msg) if ok else ("失败 · " + msg)))
                self.parse_q.put(("out", path, out if ok else ""))
                if ok:
                    ok_n += 1
            self.parse_q.put(("done", ok_n, len(todo)))

        threading.Thread(target=worker, daemon=True).start()

    # ---------------------------------------------------------- 进度显示
    def _set_progress(self, pct, text, idle=True):
        """更新进度条与右侧文字。

        idle=True 表示回到空闲态：隐藏进度行（否则空槽就是一条灰线，
        看着像没画完），同时清空文字。
        """
        try:
            if idle and not text:
                self._prog_row.pack_forget()
                self.lb_prog.configure(text="")
                return
            if not self._prog_row.winfo_ismapped():
                # pack_forget 之后再 pack 回来，位置要一致：
                # 必须在「＋添加文件 / 开始解析 / 打开目录」那一行之后。
                self._prog_row.pack(fill="x", pady=(8, 0),
                                    after=self.btn_add.master)
            self.prog.set(pct)
            self.lb_prog.configure(text=text, fg=MUTED if idle else AMBER)
        except Exception:
            pass

    @staticmethod
    def _prog_text(info, elapsed):
        """把进度快照翻译成一句人话。

        页数只有在「版面分析」阶段才讲得通——那之后页早就全过完了，
        再显示「文字识别 · 第 60/60 页」会让人以为在重复解析。
        """
        if info is None:
            return f"排队中 … · {elapsed:.0f}s"
        phase = info["phase"]
        if phase == "排队":
            return f"排队中 … · {elapsed:.0f}s"
        if phase == "生成 Markdown":
            return f"正在生成 Markdown · {elapsed:.0f}s"
        if phase == "版面分析" and info["total"]:
            return (f"版面分析 · 第 {info['done']}/{info['total']}"
                    f" 页 · {elapsed:.0f}s")
        if info["sub_total"]:
            return (f"{phase} {info['sub_done']}/{info['sub_total']}"
                    f" · {elapsed:.0f}s")
        if info["total"]:
            return f"{phase} · 已解析 {info['done']}/{info['total']} 页 · {elapsed:.0f}s"
        return f"{phase} · 已用 {elapsed:.0f}s"

    def _flush_prog(self):
        """消费进度队列。

        tick 是高频的（0.4 秒一条），积压时只认最新一条就够；
        但 reset/finish 是控制消息，必须按序处理，不能被丢掉——
        否则多文件批量时会出现「上一个文件显示完成、下一个已经开跑」的错位。
        """
        ctrl = []
        latest_tick = None
        while True:
            try:
                msg = self.prog_q.get_nowait()
            except queue.Empty:
                break
            if msg[0] == "tick":
                latest_tick = msg
            else:
                ctrl.append(msg)

        for kind in ctrl:
            if kind[0] == "reset":
                self._prog_mark = 0
                self._prog_info = None
                self._prog_active = True
                self._parse_t0 = time.time()
                self._set_progress(0, "排队中 …", idle=False)
            elif kind[0] == "finish":
                # 单个文件结束就收起进度行。不要在这里显示「100% 完成」——
                # 列表那一行已经写了「完成 · 25.0s」，进度行再挂一行是重复的，
                # 而且批量时下一个文件的 reset 紧接着就来，会闪。
                self._prog_info = None
                self._prog_active = False
                self._set_progress(0, "", idle=True)

        if latest_tick is not None and self._prog_active:
            self._apply_tick(latest_tick)
        elif not ctrl:
            # 队列空了也要每秒重绘一次：引擎启动/排队阶段日志是静的，
            # 秒数得继续走，用户才能分辨「在等」和「真卡住」。
            self._tick_elapsed()

    def _apply_tick(self, msg):
        _, path, info = msg
        self._prog_info = info
        pct, phase = info["percent"], info["phase"]
        done, total = info["done"], info["total"]

        self._set_progress(pct, self._prog_text(info, info["elapsed"]),
                           idle=False)

        # 日志只在跨过 25% 时记一行，否则 60 页会刷出几十行把日志冲掉
        mark = pct // 25
        if mark > self._prog_mark:
            self._prog_mark = mark
            if total:
                self.write_log(f"  进度 {pct}% · {phase} · {done}/{total} 页"
                               f"（{info['elapsed']:.1f}s）", "dim")
            else:
                self.write_log(f"  进度 {pct}% · {phase}"
                               f"（{info['elapsed']:.1f}s）", "dim")

    def _tick_elapsed(self):
        """日志静默时每秒刷新「已用 x 秒」。
        注意：只更新秒数，不动百分号和页数——那两个数字必须来自
        引擎日志，否则真卡住时秒数还在涨，反而掩盖了问题。"""
        if not self._prog_active or not self.parsing:
            return
        now = time.time()
        if now - self._prog_hb < 1.0:
            return
        self._prog_hb = now
        el = now - self._parse_t0
        info = self._prog_info
        pct = info["percent"] if info else 0
        self._set_progress(pct, self._prog_text(info, el), idle=False)

    def _flush_parse(self):
        while True:
            try:
                item = self.parse_q.get_nowait()
            except queue.Empty:
                return

            if item[0] == "status":
                _, path, st = item
                for f in self.files:
                    if f["path"] == path:
                        f["status"] = st
                self._render_files()

            elif item[0] == "out":
                _, path, out = item
                for f in self.files:
                    if f["path"] == path:
                        f["out"] = out

            elif item[0] == "done":
                _, ok_n, total = item
                self.parsing = False
                self._set_parse_enabled(True)
                self._set_busy(False)
                self._update_hint()
                if ok_n == total:
                    self.write_log(f"全部完成：{ok_n} 个文件", "ok")
                else:
                    self.write_log(f"解析结束：成功 {ok_n} / 共 {total}", "err")
                _outs = []
                for _f in self.files:
                    if _f.get("out"):
                        _d = os.path.dirname(_f["out"])
                        if _d not in _outs:
                            _outs.append(_d)
                if not _outs:
                    _outs = [core.last_output_dir()]
                for _d in _outs:
                    self.write_log(f"结果目录：{_d}", "dim")
                self.write_log("")
                self._set_progress(0, "", idle=True)

    def on_file_open(self, _evt=None):
        sel = self.filelist.curselection()
        if not sel:
            return
        f = self.files[sel[0]]
        if f["out"] and os.path.exists(f["out"]):
            core.open_path(f["out"])
        elif f["status"].startswith("完成"):
            _d = os.path.dirname(f["out"]) if f.get("out") else core.last_output_dir()
            core.open_path(_d)
        else:
            self.write_log("该文件还没解析完成", "dim")

    def on_output_dir_setting(self):
        """设置输出目录：默认（原文件所在目录的 output\\）或固定目录。"""
        cur = core.custom_output_dir()
        win = tk.Toplevel(self.root)
        win.title("输出目录设置")
        win.configure(bg=BG)
        win.geometry("620x330")
        win.transient(self.root)
        win.bind("<Escape>", lambda _e: win.destroy())

        tk.Label(win, text="输出目录", bg=BG, fg=TEXT,
                 font=(FONT, 12, "bold"), anchor="w").pack(fill="x", padx=18,
                                                           pady=(14, 4))
        tk.Label(win, text="不设置（默认）：每个文件的产物写到「原文件所在目录\\output\\」；\n"
                           "设成固定目录：解析 / 脱敏 / 打码的产物统一写到那个目录。",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="left", anchor="w",
                 wraplength=570).pack(fill="x", padx=18)

        mode = tk.StringVar(value="custom" if cur else "auto")
        ch = tk.Frame(win, bg=BG)
        ch.pack(fill="x", padx=18, pady=(10, 4))
        _Choice(ch, "跟随原文件（默认）", mode, "auto", fs=9,
                height=28).pack(side="left", padx=(0, 8))
        _Choice(ch, "固定目录", mode, "custom", fs=9,
                height=28).pack(side="left")

        ef = tk.Frame(win, bg=BG)
        ef.pack(fill="x", padx=18, pady=(4, 4))
        ent = tk.Entry(ef, bg=CARD, fg=TEXT, font=(FONT, 10), bd=0,
                       highlightbackground=BORDER, highlightthickness=1,
                       insertbackground=TEXT)
        ent.pack(side="left", fill="x", expand=True, ipady=4)
        if cur:
            ent.insert(0, cur)

        def _pick():
            try:
                d = filedialog.askdirectory(
                    title="选择输出目录", initialdir=ent.get() or None)
            except Exception:
                d = ""
            if d:
                ent.delete(0, "end")
                ent.insert(0, d)
                mode.set("custom")

        _Pill(ef, "浏览…", _pick, style="ghost", fs=10,
              height=30).pack(side="left", padx=(6, 0))

        msg = tk.Label(win, text="", bg=BG, fg=AMBER, font=(FONT, 9),
                       anchor="w")
        msg.pack(fill="x", padx=18, pady=(2, 0))

        def _sync(*_a):
            try:
                on = mode.get() == "custom"
                ent.configure(state="normal" if on else "disabled",
                              fg=TEXT if on else MUTED)
            except Exception:
                pass

        mode.trace_add("write", lambda *_a: _sync())
        _sync()

        def _save():
            if mode.get() == "custom":
                p = ent.get().strip()
                if not p:
                    msg.configure(text="固定目录不能为空：填一个路径，或选回「跟随原文件」。",
                                  fg=RED)
                    return
            else:
                p = ""
            if not core.set_custom_output_dir(p):
                msg.configure(text="写入设置失败，请检查目录权限后重试。", fg=RED)
                return
            win.destroy()
            self.write_log("输出目录：" + (p if p else
                            "跟随原文件（原文件所在目录下的 output\\）"), "dim")

        bf = tk.Frame(win, bg=BG)
        bf.pack(fill="x", padx=18, pady=(10, 14))
        _Pill(bf, "取消", win.destroy, style="ghost", fs=10,
              height=30).pack(side="right", padx=(8, 0))
        _Pill(bf, "保存", _save, style="accent", fs=10, bold=True,
              height=32).pack(side="right")

    def on_open_outdir(self):
        d = core.ensure_output_dir()
        if core.open_path(d):
            self.write_log("已打开结果目录：" + d, "dim")
        else:
            self.write_log("打不开结果目录：" + d, "err")

    # ---------------------------------------------------------- 顶部菜单 / 关于
    def _show_menu(self):
        """表头「菜单 ▾」：常用跳转和窗口级操作集中在这里。"""
        m = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                    activebackground=ACCENT_SOFT, activeforeground=ACCENT,
                    font=(FONT, 10), bd=0, relief="flat")
        eng = tk.Menu(m, tearoff=0, bg=CARD, fg=TEXT,
                      activebackground=ACCENT_SOFT, activeforeground=ACCENT,
                      font=(FONT, 10), bd=0, relief="flat")
        eng.add_command(label="启动引擎", command=self.on_start)
        eng.add_command(label="停止引擎", command=self.on_stop)
        eng.add_command(label="重启引擎", command=self.on_restart)
        m.add_cascade(label="引擎", menu=eng)
        m.add_separator()
        m.add_command(label="打开输出目录", command=self.on_open_outdir)
        m.add_command(label="输出目录设置…", command=self.on_output_dir_setting)
        m.add_command(label="打开程序目录", command=self.on_open_progdir)
        m.add_command(label="打开日志目录", command=self.on_open_logdir)
        m.add_separator()
        m.add_command(label="运行自检…", command=self.on_selfcheck)
        m.add_command(label="关于 " + APP_NAME + "…", command=self.on_about)
        m.add_separator()
        m.add_command(label="退出", command=self.root.destroy)
        try:
            x = self.btn_menu.winfo_rootx()
            y = self.btn_menu.winfo_rooty() + self.btn_menu.winfo_height() + 2
            m.tk_popup(x, y)
        finally:
            try:
                m.grab_release()
            except Exception:
                pass

    def on_open_progdir(self):
        if core.open_path(core.MINERU_ROOT):
            self.write_log("已打开程序目录：" + core.MINERU_ROOT, "dim")
        else:
            self.write_log("打不开程序目录：" + core.MINERU_ROOT, "err")

    def on_open_logdir(self):
        d = core.LOG_DIR
        if not os.path.isdir(d):
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass
        if core.open_path(d):
            self.write_log("已打开日志目录：" + d, "dim")
        else:
            self.write_log("打不开日志目录：" + d, "err")

    def on_selfcheck(self, save_path=None):
        """「运行自检」：跑一遍 selfcheck.py，把输出贴进弹出窗。"""
        win = tk.Toplevel(self.root)
        win.title("运行自检")
        win.configure(bg=BG)
        win.bind("<Escape>", lambda _e: win.destroy())
        win.geometry("620x520")
        # 独立弹窗：滚轮绑在自己身上，关窗自动失效
        tk.Label(win, text="正在自检（检查文件、两个环境依赖和模型，约 10-20 秒）...",
                 bg=BG, fg=MUTED, font=(FONT, 10)).pack(anchor="w", padx=16, pady=(12, 4))
        st = tk.Label(win, text="", bg=BG, fg=TEXT, font=(FONT, 10, "bold"))
        st.pack(anchor="w", padx=16)
        wrap = tk.Frame(win, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=16, pady=(6, 14))
        txt = tk.Text(wrap, bg=CARD, fg=TEXT, font=("Consolas", 9),
                      bd=0, padx=10, pady=8, wrap="word")
        txt.pack(fill="both", expand=True)
        txt.insert("1.0", "")
        q = queue.Queue()

        def worker():
            try:
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                r = subprocess.run(
                    [sys.executable, "-u",
                     os.path.join(core.MINERU_ROOT, "selfcheck.py")],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", cwd=core.MINERU_ROOT, timeout=240,
                    env=env)
                q.put(((r.stdout or "") + (r.stderr or ""), r.returncode))
            except Exception as exc:
                q.put(("自检没跑起来：%r" % (exc,), -1))

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            if not win.winfo_exists():
                return
            try:
                out, code = q.get_nowait()
            except queue.Empty:
                win.after(200, poll)
                return
            txt.insert("1.0", out)
            txt.configure(state="disabled")
            st.configure(text=("全部通过" if code == 0 else "有未通过项（见下方）"),
                         fg=GREEN if code == 0 else AMBER)

        win.after(200, poll)

    def on_about(self):
        """「关于」窗口：操作指南 / 环境依赖 / 开源信息 / 作者。"""
        win = tk.Toplevel(self.root)
        win.title("关于 " + APP_NAME)
        win.configure(bg=BG)
        win.bind("<Escape>", lambda _e: win.destroy())
        win.geometry("720x680")
        win.minsize(560, 420)

        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=22, pady=(18, 8))
        mk = tk.Canvas(top, width=44, height=44, bg=BG,
                       highlightthickness=0, bd=0)
        mk.pack(side="left")
        _round_rect(mk, 0, 0, 44, 44, 13, fill=ACCENT, outline="")
        mk.create_oval(27, 6, 38, 17, fill="#8b89f5", outline="")
        mk.create_text(22, 23, text="卷", fill="#ffffff", font=(FONT, 16, "bold"))
        tt = tk.Frame(top, bg=BG)
        tt.pack(side="left", padx=(12, 0))
        tk.Label(tt, text=APP_NAME + "  " + APP_NAME_EN, bg=BG, fg=TEXT,
                 font=(FONT, 16, "bold")).pack(anchor="w")
        tk.Label(tt, text=APP_TAGLINE + " · " + APP_VER, bg=BG, fg=MUTED,
                 font=(FONT, 10)).pack(anchor="w", pady=(2, 0))

        host = tk.Frame(win, bg=BG)
        host.pack(fill="both", expand=True, padx=22, pady=(0, 16))
        cv = tk.Canvas(host, bg=BG, highlightthickness=0, bd=0)
        cv.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(host, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        body = tk.Frame(cv, bg=BG)
        bid = cv.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>",
                  lambda _e: (cv.winfo_exists()
                              and cv.configure(scrollregion=cv.bbox("all"))))
        cv.bind("<Configure>",
                lambda e: cv.winfo_exists() and cv.itemconfigure(bid, width=e.width))
        win.bind("<MouseWheel>",
                 lambda e: cv.winfo_exists()
                 and cv.yview_scroll(int(-e.delta / 120), "units"))

        def sec(title):
            tk.Label(body, text=title, bg=BG, fg=ACCENT,
                     font=(FONT, 11, "bold")).pack(anchor="w", pady=(14, 4))

        def para(txt, fg=None):
            tk.Label(body, text=txt, bg=BG, fg=fg or TEXT, font=(FONT, 10),
                     justify="left", anchor="w", wraplength=640
                     ).pack(anchor="w", pady=(0, 3))

        def link(txt, url):
            lb = tk.Label(body, text=txt, bg=BG, fg=BLUE, font=(FONT, 10),
                          cursor="hand2")
            lb.pack(anchor="w", pady=(0, 2))
            lb.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))

        sec("操作指南")
        para("1. 文档解析：把 PDF / 扫描件 / 图片拖进列表（或点「＋ 添加文件」）→ "
             "选档位（基础=快，精细=版面复杂时用）→ 点「开始解析」。"
             "结果写入原文件所在目录下的 output/<原文件名>.md"
             "（菜单「输出目录设置…」可改成固定目录）。")
        para("2. 信息脱敏：切到顶部「信息脱敏」页签 → 在列表里选要处理的 md（可多选）"
             "→ 选模式 → 需要时勾「模型辅助」→ 点「开始脱敏」。"
             "产物默认写在 md 同目录；设了固定输出目录则写那里。"
             "「同时生成映射表」旁的「打开映射表」可直接查看。")
        para("3. 机构名默认不脱：法院 / 检察院 / 银行 / 公安等一律保留（裁判文书里"
             "「本院认为」被涂掉整段就废了）。确实要脱，到「机构」里勾开关，"
             "或用「机构候选…」逐条确认。")
        para("4. PDF 打码：把识别出的敏感位置画成黑块盖回 PDF 原页，并清掉文字层"
             "（打码后的 PDF 不可检索）。")
        para("5. 引擎：状态显示「运行中 · GPU 就绪」即可解析；关掉窗口引擎仍在后台，"
             "要停用右上角「菜单」或「停止」按钮。")

        sec("环境与依赖")
        para("· 系统：Windows 10 / 11（64 位）；建议 NVIDIA 独显（无独显可跑 CPU，较慢）")
        para("· 运行时：Python 3.11（离线安装包自带便携版，不依赖系统 Python）")
        para("· 文档解析：MinerU 4.5.3（ONNX Runtime + Windows ML 加速）")
        para("· 信息脱敏：内置规则引擎 desensitize_core + DeTars-PII 3.1.1"
             "（onnxruntime + sentencepiece）")
        para("· PDF 打码：pypdfium2 + Pillow")
        para("· 模型：MinerU 4.5 模型（约 1.6GB：basic 414MB + 标准档 GGUF 1.2GB）+ DeTars-PII（约 954MB），随离线包提供；"
             "解析与脱敏全程在本机离线完成，不上传任何内容")

        sec("开源与致谢")
        para("本软件以 AGPL-3.0 协议开源：可自由使用、修改、再分发（含内部/商业用途）；"
             "若修改后以网络服务形式对外提供，需按协议开放修改后的源码。")
        para("用到的开源组件：MinerU（AGPL-3.0）、DeTars-PII（Apache-2.0）、"
             "PyYAML（MIT）、pypdfium2（BSD-3-Clause / Apache-2.0）、"
             "Pillow（HPND）、onnxruntime（MIT）等。")
        para("许可证全文见安装目录 LICENSE 及各依赖包 dist-info。")

        sec("作者")
        para("作者：" + APP_AUTHOR)
        link("项目主页  " + APP_REPO, APP_REPO)
        link("问题反馈  " + APP_REPO + "/issues", APP_REPO + "/issues")
        tk.Label(body, text="", bg=BG).pack(pady=(6, 0))

    # ---------------------------------------------------------- 脱敏页逻辑
    # 自己产出的文件要跳过，否则再点一次扫描，列表里全是上次的产物。
    # 用正则而不是几个固定后缀：文件名现在带档位标记（`.脱敏-标准.md`、
    # `.标注.md`、`.映射表-仅主体.md`），枚举后缀会漏。
    # 要求前面有那个点，是为了别把用户自己的「脱敏方案.md」也当成产物。
    _D_SKIP_RE = re.compile(r"\.(脱敏说明|脱敏|标注说明|标注|映射表)(-[^.]*)?\.md$")

    def on_d_scan(self, silent=False):
        """把「还没脱敏过」的 md 扫进来。

        扫描范围（去重）：固定输出目录（如果设了）+ 已解析文件各自旁边的
        output\\ + 最近用过的目录 + 旧的全局 output\\。
        已经生成的 .脱敏-*/.标注*/.映射表* 跳过，否则再点一次全是产物。
        """
        if desens is None:
            return
        dirs = []

        def _add(d):
            try:
                if d and os.path.isdir(d) and d not in dirs:
                    dirs.append(d)
            except Exception:
                pass

        _add(core.custom_output_dir())
        for f in (getattr(self, "files", None) or []):
            try:
                _add(os.path.join(os.path.dirname(os.path.abspath(f["path"])),
                                  "output"))
            except Exception:
                continue
        try:
            _add(core.last_output_dir())
        except Exception:
            pass
        _add(core.OUTPUT_DIR)
        picked = 0
        for d in dirs:
            try:
                names = sorted(os.listdir(d))
            except Exception:
                continue
            for n in names:
                if not n.lower().endswith(".md"):
                    continue
                if self._D_SKIP_RE.search(n):
                    continue
                p = os.path.join(d, n)
                if any(f["path"] == p for f in self.d_files):
                    continue
                self.d_files.append({"path": p, "status": "待脱敏"})
                picked += 1
        self._render_d_files()
        if picked and not silent:
            self.write_log(f"扫描到 {picked} 个 md 文件", "dim")
        elif not silent:
            self.write_log("输出目录里没有新的 md（先解析文档，或手动添加）", "dim")

    def on_d_add(self):
        if self.desensing:
            return
        paths = filedialog.askopenfilenames(
            title="选择要脱敏的 Markdown",
            filetypes=[("Markdown", "*.md"), ("全部文件", "*.*")])
        if not paths:
            return
        added = 0
        for p in paths:
            p = os.path.abspath(p)
            if not os.path.isfile(p) or any(f["path"] == p for f in self.d_files):
                continue
            self.d_files.append({"path": p, "status": "待脱敏"})
            added += 1
        self._render_d_files()
        if added:
            self.write_log(f"已添加 {added} 个文件", "dim")

    def on_d_pdf(self):
        """选一个 PDF，先列出会被打码的对象让人挑，确认后才盖黑块。

        【为什么中间要插一步"挑"】打码是破坏性的：出结果之前谁也看不到
        打了什么，出结果之后只能整份重来。而"有些信息故意要露出来"是真实
        场景 —— 申报奖项、投标、自我营销的材料，代理人、执业证号、工作
        经历恰恰是加分项，打掉反而废了这份材料。所以第一步只算"会打哪些"，
        列成清单让人逐条决定，第二步才渲染。

        两段都跑在子线程：候选要读整份 PDF 的文本层，渲染要跑几分钟，
        占着主线程整个窗口会假死（连"正在处理"都刷不出来）。
        """
        if not REDACT_OK:
            messagebox.showwarning(
                "打码不可用",
                "缺少影像打码模块（redact_pdf.py 或 pypdfium2）。\n\n"
                "这个功能需要 pypdfium2 来读 PDF 的字符坐标。")
            return
        path = filedialog.askopenfilename(
            title="选择要打码的 PDF",
            filetypes=[("PDF", "*.pdf"), ("全部文件", "*.*")])
        if not path:
            return
        path = os.path.abspath(path)
        if self.desensing:
            self.write_log("正在脱敏，请等这一批跑完", "warn")
            return

        opts = self._d_opts(path)
        self.desensing = True
        self.btn_d_pdf.configure(state="disabled")
        self.write_log("=== 影像打码 ===", "ok")
        self.write_log(f"  {os.path.basename(path)}", "dim")
        self.write_log("  先列一遍这份文件里有哪些会被打……", "dim")

        def scan():
            try:
                cands = redact_pdf.candidates(path, opts)
                self.desens_q.put(("pdf_cands", (path, cands, opts)))
            except Exception as e:
                self.desens_q.put(("pdf_fail", (path, e)))

        threading.Thread(target=scan, daemon=True).start()

    def _on_pdf_cands(self, payload):
        """候选算完了：列出来让人逐条决定，确认后才真正渲染。

        这是"先挑后打"的中间站。它有两种结局，两种都必须把状态复位：
          · 用户点「取消」→ 一个字都不改，日志说明没生成成品；
          · 用户点「按这个打码」→ 把他的选择并进 opts，起线程渲染。
        漏掉复位的话，下一次点「选 PDF 打码…」会被"正在脱敏"挡住，
        而且没有任何提示 —— 看起来就是按钮坏了。
        """
        path, cands, opts = payload
        name = os.path.basename(path)
        if not cands:
            self.write_log("  没有找到可打码的内容 —— 这份文件里没有能识别的"
                           "姓名、单位、地址或号码", "warn")
            self._pdf_reset()
            return

        preset = {}
        for m in (self.d_keep or []):
            preset[m["term"]] = (m.get("action", "keep"), m.get("repl", ""))

        self.write_log(f"  候选 {len(cands)} 条，等你在清单里挑", "dim")
        out = self._manual_dialog(
            "打码前挑一遍 · " + name,
            f"这份 PDF 里有 {len(cands)} 条内容会被打码。"
            "哪些该留、哪些该换，在这里一次定好。",
            [(c["raw"], c["count"], c["kind"]) for c in cands],
            preset=preset,
            note="留白（自动处理）= 按当前模式打码。"
                 "想保住代理人、执业证号、工作经历这类"
                 "「本来就要亮出来」的信息，把它设成「保留不动」。",
            ok_text="按这个打码",
            ok_note="⚠️ 这一步会真的生成打码件，不可撤销。"
                    "清单里选「自动处理」的条目仍按当前模式处理 —— "
                    "「自定义」模式里开关由你自己勾，勾上的才生效。",
            extra=("编辑规则…", _EDIT_RULES))

        if out is _EDIT_RULES:
            # 在这里直接改规则：改完按新规则重算这份清单（不退出打码流程）
            self.write_log("  先改规则，改完按新规则重算清单 ...", "dim")
            self._rule_editor_dialog()
            self._pdf_rescan(path)
            return
        if out is None:
            self.write_log("  已取消，没有生成打码件", "dim")
            self._pdf_reset()
            return

        # 本次的决定直接并进 opts 的 manual：不动全局清单。
        # PDF 打码往往是一次性任务（一份投标材料、一份简历），
        # 把它的决定写进全局清单，下次脱敏 md 卷宗时那些词还在生效，
        # 用户会莫名其妙地发现"怎么没脱"。
        merged = [dict(m) for m in out]
        have = {m["term"] for m in merged}
        for m in (self.d_keep or []):
            if m["term"] not in have:
                merged.append(dict(m))
        opts = dict(opts)
        opts["manual"] = merged

        n_keep = sum(1 for m in out if m["action"] == "keep")
        n_other = sum(1 for m in out if m["action"] in ("as", "hide", "mask"))
        if n_keep or n_other:
            self.write_log(f"  按你的选择：{n_keep} 条保留、"
                           f"{n_other} 条指定处理方式", "dim")

        def render():
            try:
                res = redact_pdf.redact_pdf(path, opts=opts)
                self.desens_q.put(("pdf_done", res))
            except Exception as e:
                self.desens_q.put(("pdf_fail", (path, e)))

        threading.Thread(target=render, daemon=True).start()

    def _pdf_reset(self):
        """把打码的忙碌状态复位。取消、出错、没内容都走这里。"""
        self.desensing = False
        try:
            self.btn_d_pdf.configure(state="normal")
        except Exception:
            pass

    def _pdf_rescan(self, path):
        """改完规则后重算这份 PDF 的打码候选（回到「打码前挑一遍」）。"""
        opts = self._d_opts(path)
        self.write_log("  按新规则重新计算会被打码的内容 ...", "dim")

        def scan():
            try:
                cands = redact_pdf.candidates(path, opts)
                self.desens_q.put(("pdf_cands", (path, cands, opts)))
            except Exception as e:
                self.desens_q.put(("pdf_fail", (path, e)))

        threading.Thread(target=scan, daemon=True).start()

    def _rule_editor_dialog(self):
        """在预览里直接改规则（模式 / 规则开关 / 机构 / 模型 / 自定义词）。

        改的是主界面同一批变量（d_level / d_rules[...]["var"] / d_judicial /
        d_gov / d_model / d_terms），关掉后回主界面看到的也是同一份状态。
        """
        if desens is None:
            return
        win = tk.Toplevel(self.root)
        win.title("编辑规则")
        win.configure(bg=BG)
        win.geometry("680x640")
        win.transient(self.root)
        win.bind("<Escape>", lambda _e: win.destroy())

        tk.Label(win, text="编辑规则", bg=BG, fg=TEXT, font=(FONT, 12, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(14, 2))
        tk.Label(win, text="改完关掉这个窗，会按新规则重新算一遍预览清单。",
                 bg=BG, fg=MUTED, font=(FONT, 9), anchor="w",
                 justify="left").pack(fill="x", padx=18)

        # ---- 模式
        tk.Label(win, text="模式", bg=BG, fg=MUTED, font=(FONT, 9),
                 anchor="w").pack(fill="x", padx=18, pady=(10, 2))
        lv = tk.Frame(win, bg=BG)
        lv.pack(fill="x", padx=18)
        ed_rules = []

        def _sync_ed_states():
            for rid, tgl in ed_rules:
                try:
                    w = self.d_rules[rid]["w"]
                    tgl.configure(state=w.cget("state"), fg=w.cget("fg"))
                except Exception:
                    pass

        def _on_mode():
            self._sync_rules()
            _sync_ed_states()

        modes = (("mark", "仅标注"), ("entity", "仅主体"), ("hard", "轻度"),
                 ("soft", "标准"), ("keep", "最严"), ("manual", "自定义"))
        row = None
        for i, (val, txt) in enumerate(modes):
            if i % 3 == 0:
                row = tk.Frame(lv, bg=BG)
                row.pack(fill="x", pady=(2, 0))
            _Choice(row, txt, self.d_level, val, command=_on_mode,
                    fs=9, height=30).pack(side="left", padx=(0, 8))

        # ---- 规则开关
        tk.Label(win, text="规则开关", bg=BG, fg=MUTED, font=(FONT, 9),
                 anchor="w").pack(fill="x", padx=18, pady=(10, 2))
        rf = tk.Frame(win, bg=BG)
        rf.pack(fill="x", padx=18)
        rule_names = {r["id"]: r["name"] for r in desens.RULES}
        for i, (rid, rr) in enumerate(self.d_rules.items()):
            tgl = _Toggle(rf, text=rule_names.get(rid, rid),
                          variable=rr["var"], fs=9, height=24)
            tgl.grid(row=i // 3, column=i % 3, sticky="w",
                     padx=(0, 14), pady=(0, 4))
            ed_rules.append((rid, tgl))
        _sync_ed_states()

        # ---- 机构 / 模型
        tk.Label(win, text="机构与模型", bg=BG, fg=MUTED, font=(FONT, 9),
                 anchor="w").pack(fill="x", padx=18, pady=(8, 2))
        of = tk.Frame(win, bg=BG)
        of.pack(fill="x", padx=18)
        for var, txt in ((self.d_judicial, "裁判机构/调解组织"),
                         (self.d_gov, "其他国家机关")):
            _Toggle(of, text=txt, variable=var, fs=9,
                    height=24).pack(side="left", padx=(0, 12))
        _Toggle(of, text="补人名/地址（模型辅助）", variable=self.d_model,
                fs=9, height=24,
                command=self._refresh_model_label).pack(side="left")

        # ---- 自定义词（与主界面共用 d_terms；删词也同步）
        tk.Label(win, text="自定义词", bg=BG, fg=MUTED, font=(FONT, 9),
                 anchor="w").pack(fill="x", padx=18, pady=(10, 2))
        tf = tk.Frame(win, bg=BG)
        tf.pack(fill="x", padx=18)
        ent = tk.Entry(tf, bg=CARD, fg=TEXT, font=(FONT, 10), bd=0,
                       highlightbackground=BORDER, highlightthickness=1,
                       insertbackground=TEXT)
        ent.pack(side="left", fill="x", expand=True, ipady=4)

        def _ed_remove(term):
            self._remove_term(term)
            try:
                edchips.set_terms(self.d_terms)
            except Exception:
                pass

        edchips = _TermChips(win, _ed_remove)
        edchips.pack(fill="x", padx=18, pady=(6, 0))
        edchips.set_terms(self.d_terms or [])

        def _ed_add():
            t = ent.get().strip()
            if not t:
                return
            ent.delete(0, "end")
            if t in (self.d_terms or []):
                return
            self.d_terms.append(t)
            self._render_terms()
            edchips.set_terms(self.d_terms)

        ent.bind("<Return>", lambda _e: _ed_add())
        _Pill(tf, "添加", _ed_add, style="ghost", fs=10,
              height=28).pack(side="left", padx=(6, 0))

        # ---- 底部
        bf = tk.Frame(win, bg=BG)
        bf.pack(fill="x", padx=18, pady=(12, 14))

        def _apply():
            win.destroy()

        _Pill(bf, "取消", win.destroy, style="ghost", fs=10,
              height=30).pack(side="right", padx=(8, 0))
        _Pill(bf, "应用", _apply, style="accent", fs=10, bold=True,
              height=32).pack(side="right")
        win.wait_window()
        try:
            self._d_hint()
            self._refresh_model_label()
        except Exception:
            pass

    def _on_pdf_done(self, out):
        self._pdf_reset()
        res = out["res"]
        self.write_log(f"  命中 {len(res.spans)} 处涉敏内容，"
                       f"盖了 {sum(len(p['rects']) for p in out['pages'])} 个块",
                       "dim")
        if out["safe"]:
            self.write_log("  自检通过：文字层已清空", "ok")
        else:
            # 这条必须显眼。打码件要外发，自检不过就是安全事件，不是警告。
            self.write_log("  ！自检未通过：" + out["msg"], "err")
            messagebox.showerror(
                "打码自检未通过",
                "成品里仍能提取出文字，**不要**把它当作脱敏件外发。\n\n"
                + out["msg"])
        self.write_log(f"  成品：{out['pdf']}", "ok")
        self.write_log(f"  说明：{out['note']}", "dim")
        try:
            core.open_path(os.path.dirname(out["pdf"]))
        except Exception:
            pass

    def _on_pdf_fail(self, payload):
        path, e = payload
        self._pdf_reset()
        name = os.path.basename(path)
        if isinstance(e, redact_pdf.NoTextLayer):
            # 扫描件走不通，要讲清楚为什么，以及出路在哪。只说"失败"的话，
            # 用户会以为是 bug，反复重试。
            self.write_log(f"  {name}：没有文字层，无法打码", "err")
            messagebox.showinfo(
                "这份 PDF 打不了码",
                "它没有文字层（多半是扫描件或拍照件）。\n\n"
                "打码要精确知道每个字在页面上的位置，没有文字层就没有这个"
                "信息。工具不会去猜 —— 猜错的后果是「看着盖住了、其实没盖」，"
                "比直接拒绝危险得多。\n\n"
                "可行的办法：\n"
                "  · 用「文档解析」跑 OCR，得到带文字层的 pdf；\n"
                "  · 或者对这类材料改用文字脱敏（md 稿）。")
        else:
            self.write_log(f"  {name}：打码失败 —— {e}", "err")
            messagebox.showerror("打码失败", str(e))

    def on_d_open(self, _event=None):
        """双击列表项，用系统默认程序打开那个 md。

        加的这道「文件还在不在」检查不是多余：列表是扫描时的快照，
        中间用户可能在资源管理器里把文件删了或改名了，直接 os.startfile
        会抛一个看不懂的 OSError。
        """
        sel = self.d_list.curselection()
        if not sel:
            return
        try:
            f = self.d_files[sel[0]]
        except IndexError:
            return
        p = f["path"]
        if not os.path.isfile(p):
            self.write_log("文件不在了：" + p, "err")
            return
        try:
            os.startfile(p)
            self.write_log("已打开：" + os.path.basename(p), "dim")
        except Exception as exc:
            self.write_log("打不开：" + repr(exc), "err")

    def _render_d_files(self):
        self.d_list.delete(0, "end")
        for f in self.d_files:
            self.d_list.insert("end",
                               f"{os.path.basename(f['path'])}    · {f['status']}")
        for i, f in enumerate(self.d_files):
            st = f["status"]
            if st.startswith("完成"):
                self.d_list.itemconfigure(i, foreground=GREEN)
            elif st.startswith("失败"):
                self.d_list.itemconfigure(i, foreground=RED)
            else:
                self.d_list.itemconfigure(i, foreground=TEXT)
        self.d_count.configure(text=f"{len(self.d_files)} 个文件")
        # 列表变了，选中状态也就变了 —— 模型辅助区必须跟着重算一遍。
        # `delete(0,"end")` 会把选中清掉，但 <<ListboxSelect>> 不一定触发
        # （程序化改动不产生虚拟事件），所以这里显式刷。
        # hasattr 保护：构造期 _render_d_files 可能早于 btn_d_gen 建出来。
        if hasattr(self, "btn_d_gen"):
            self._refresh_model_label()

    def _sync_rules(self):
        """模式变了就把规则开关同步成该模式的默认值，并决定要不要灰掉。

        各模式语义：
          · 仅标注 / 仅主体：号码规则一条都不跑 → 全灰（灰而不是"点了没生效"，
            免得用户以为勾上就生效）
          · 轻度 / 标准 / 最严：按档位给一组默认勾法；档位管不到的（如标准档下
            keep 级邮编）灰掉
          · 自定义：**全部放开、默认全勾**，规则由用户自己勾（勾上的才跑），
            机构开关也放开。旧版把自定义做成"只按清单脱"、把开关全灰掉，
            用户点了自定义却什么都勾不了 —— 这次按字面意思改正。
        """
        lv = self.d_level.get()
        custom = lv == "manual"
        numeric_off = lv in ("mark", "entity")
        for r in self.d_rules.values():
            keep_only_off = (r["level"] == "keep" and lv != "keep")
            if custom:
                r["var"].set(True)
                off = False
            elif numeric_off:
                r["var"].set(False)
                off = True
            elif keep_only_off:
                r["var"].set(False)
                off = True
            elif lv == "hard":
                r["var"].set(r["level"] == "hard")
                off = False
            elif lv == "soft":
                r["var"].set(r["level"] in ("hard", "soft"))
                off = False
            else:                      # keep（最严）
                r["var"].set(True)
                off = False
            try:
                r["w"].configure(state="disabled" if off else "normal",
                                 fg=MUTED if off else TEXT)
            except Exception:
                pass
            # 旧版在这里对 manual 强制清关（灰掉）；现在放开，别回头再清
        # 标注模式没有"代号"，映射表无从谈起
        try:
            if lv == "mark":
                self.d_map.set(False)
        except Exception:
            pass
        for cb in getattr(self, "_org_cbs", []):
            try:
                cb.configure(state="normal", fg=TEXT)
            except Exception:
                pass
        self._d_hint()

    # ---------------------------------------------------------- 手工清单
    #
    # 原来这里是两份东西：一份「保留清单」（点名不脱），一份「自定义词」
    # （点名要脱）。用户提出来这两件事其实是一张表的两个方向 ——
    # 都是"先找出对象，再按我的意思处理"。合并后每个词只回答一个问题：
    # **它该怎么处理**。
    #
    # 文件格式（一行一条，UTF-8 纯文本，能直接手改）：
    #
    #     王玉平                       ← 老格式，等于 keep
    #     王玉平 | keep                ← 保留不动
    #     张三 | as | 某甲             ← 替换成「某甲」（原样写入，不包【】）
    #     东莞市某某公司 | hide        ← 隐去，变成 ██
    #     某某茶业 | mask              ← 自动编号（词条甲 / 词条乙…）
    #
    # 老格式必须继续认：用户的 user_keep.txt 可能还在硬盘上，
    # 升级之后读不出来，他会以为"我设的保留全丢了"。

    def _keep_path(self):
        # 放程序目录，不放用户目录：这个工具箱本来就是绿色的，
        # 拖走整个目录就带着设置走。
        return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "user_keep.txt")

    _ACTIONS = ("mask", "keep", "as", "hide")

    def _parse_manual_line(self, line):
        """一行文本 → {term, action, repl}；看不懂的行返回 None。"""
        line = line.strip()
        if not line or line.startswith("#"):
            return None
        parts = [p.strip() for p in line.split("|")]
        term = parts[0]
        if not term:
            return None
        action = parts[1].lower() if len(parts) > 1 and parts[1] else "keep"
        if action not in self._ACTIONS:
            # 不是动作词 → 整行当老格式的词条。宁可当成"保留"，
            # 也别把用户手写进来的一整行当成关键词去全文替换。
            return {"term": term, "action": "keep", "repl": ""}
        repl = "|".join(parts[2:]).strip() if len(parts) > 2 else ""
        if action == "as" and not repl:
            action = "mask"
        return {"term": term, "action": action, "repl": repl}

    def _load_keep(self):
        """读手工清单。"""
        try:
            with open(self._keep_path(), encoding="utf-8") as f:
                out = []
                for ln in f:
                    m = self._parse_manual_line(ln)
                    if m:
                        out.append(m)
                return out
        except FileNotFoundError:
            return []
        except Exception:
            return []

    def _save_keep(self, items):
        try:
            with open(self._keep_path(), "w", encoding="utf-8") as f:
                f.write("# 手工清单：一行一条，格式「对象 | 处理方式 | 替换词」\n")
                f.write("# 处理方式：mask 自动编号 / keep 保留 / "
                        "hide 隐去 / as 换成后面写的词\n")
                f.write("# 只写对象、不写处理方式，等于 keep（保留）\n")
                f.write("# 以 # 开头的行是注释，不会被读取\n")
                for it in items:
                    act = it.get("action") or "keep"
                    if act == "as":
                        f.write("%s | as | %s\n" % (it["term"], it.get("repl", "")))
                    else:
                        f.write("%s | %s\n" % (it["term"], act))
        except Exception as e:
            self.write_log(f"手工清单保存失败：{e}", "err")

    def _manual_mask(self):
        """清单里要处理的那些条目（mask/as/hide），不含保留项。"""
        return [m for m in (getattr(self, "d_keep", None) or [])
                if m.get("action") in ("mask", "as", "hide")]

    def _refresh_keep(self):
        items = getattr(self, "d_keep", None) or []
        n_k = sum(1 for m in items if m.get("action") == "keep")
        n_m = sum(1 for m in items if m.get("action") in ("mask", "as", "hide"))
        if not items:
            txt = "未设 —— 按模式自动处理"
        else:
            bits = []
            if n_k:
                bits.append(f"保留 {n_k}")
            if n_m:
                bits.append(f"按我的意思脱 {n_m}")
            head = "、".join(m["term"] for m in items[:3])
            txt = "，".join(bits) + f" ｜ {head}" + ("…" if len(items) > 3 else "")
        try:
            self.lb_keep.configure(text=txt)
        except Exception:
            pass
        # 自定义模式下「有几条要脱」直接决定跑完有没有变化，
        # 提示文案得跟着刷新，不能等下次切模式才更新。
        try:
            if self.d_level.get() == "manual":
                self._d_hint()
        except Exception:
            pass

    # ---------------------------------------------------------- 模型辅助
    def _model_target(self):
        """模型辅助作用在哪份文件上：优先用选中的那一个。

        【为什么不再兜底到"第一个待脱敏的"】旧逻辑在没选中时偷偷挑了列表
        第一项，于是老张以为"我没选文件、它报错了"，其实是它自己去跑了
        另一个文件。这种隐含兜底比报错更让人困惑 —— 显式要求选一个。

        【注意】`_d_selected()` 返回的是 dict 列表（`{"path","status"}`），
        不是路径列表。取 .path，别把整个 dict 传下去。
        """
        sel = self._d_selected() if hasattr(self, "_d_selected") else []
        if len(sel) != 1:
            return None
        return sel[0].get("path") if isinstance(sel[0], dict) else sel[0]

    def _model_btn(self, btn, **kw):
        try:
            btn.configure(**kw)
        except Exception:
            pass

    def _mprog_show(self, on):
        """进度条按需显隐，并且固定排在说明文字**上面**。

        `before=` 不能省：lb_model 是更早 pack 的，后 pack 的默认排在它下面，
        看上去就是「先读一行细节、再看到条」，顺序拧着。进度这种东西应该
        一眼先扫到，所以插到文字前面。
        """
        try:
            if on:
                self.mrow.pack(fill="x", pady=(5, 0), before=self.lb_model)
            else:
                self.mrow.pack_forget()
        except Exception:
            pass

    def _refresh_model_label(self):
        """把「该说什么话、哪个按钮能点」收在一处，避免各处零散地改控件状态。

        六种状态，一目了然：
          no_env   环境缺失     → 生成禁用，说清缺什么
          no_file  没选文件     → 生成禁用，让你先选
          running  正在跑       → 生成禁用 / 终止可用 / 进度条动
          partial  上次中断     → 生成变「继续生成」，说跑到几成
          ready    已有候选     → 进度满 / 机构候选可用 / 勾选自动开
          idle     未生成       → 生成可用，说明要花多久
        """
        if detars_bridge is None:
            self._model_btn(self.btn_d_gen, state="disabled", text="生成候选…")
            self._model_btn(self.btn_d_stop, state="disabled")
            self._model_btn(self.btn_d_orgsug, state="disabled")
            self.lb_model.configure(text="模型桥接模块未加载（detars_bridge.py 缺失）")
            self._mprog_show(False)
            return

        ok, why = detars_bridge.env_status()
        if not ok:
            self._model_btn(self.btn_d_gen, state="disabled", text="生成候选…")
            self._model_btn(self.btn_d_stop, state="disabled")
            self._model_btn(self.btn_d_orgsug, state="disabled")
            self.lb_model.configure(text=why)
            self._mprog_show(False)
            return

        # ---- running：别的状态都不用看了，一切归它
        if self._model_proc is not None and self._model_proc.poll() is None:
            self._model_btn(self.btn_d_gen, state="disabled", text="生成中…")
            self._model_btn(self.btn_d_stop, state="normal")
            self._model_btn(self.btn_d_orgsug, state="disabled")
            self._mprog_show(True)
            return

        path = self._model_target()
        if not path:
            self._model_btn(self.btn_d_gen, state="disabled", text="生成候选…")
            self._model_btn(self.btn_d_stop, state="disabled")
            self._model_btn(self.btn_d_orgsug, state="disabled")
            self.lb_model.configure(
                text="先在列表里选中一个 md 文件（只选一个），再生成候选")
            self._mprog_show(False)
            return

        cand = detars_bridge.load_for(path)
        part = detars_bridge.candidate_path(path) + ".progress"
        pct, done_pct = 0, 0
        if os.path.isfile(part):
            try:
                n = int(io.open(part, encoding="utf-8").read().strip() or "0")
                done_pct = n
            except Exception:
                done_pct = 0

        if cand:
            a = len(detars_bridge.auto_only(cand))
            r = len(cand.get("review") or [])
            self._model_btn(self.btn_d_gen, state="normal", text="重新生成…")
            self._model_btn(self.btn_d_stop, state="disabled")
            self._model_btn(self.btn_d_orgsug,
                            state="normal" if r else "disabled")
            self.d_model.set(bool(a))
            self.mprog.set(100)
            self.mprog_txt.configure(text="100%")
            self._mprog_show(True)
            self.lb_model.configure(
                text="已生成：%d 个人名/地址（勾上就用）、%d 个机构候选"
                     "（点「机构候选…」逐条决定，默认全部不脱）" % (a, r))
            return

        # 没有成品候选
        if done_pct:
            self._model_btn(self.btn_d_gen, state="normal", text="继续生成…")
            self._model_btn(self.btn_d_stop, state="disabled")
            self._model_btn(self.btn_d_orgsug, state="disabled")
            self.d_model.set(False)
            self._mprog_show(True)
            self.lb_model.configure(
                text="上次跑到第 %d 段就停了。点「继续生成…」从断点接着跑，"
                     "不用从头来" % done_pct)
            return

        self._model_btn(self.btn_d_gen, state="normal", text="生成候选…")
        self._model_btn(self.btn_d_stop, state="disabled")
        self._model_btn(self.btn_d_orgsug, state="disabled")
        self.d_model.set(False)
        self._mprog_show(False)
        self.lb_model.configure(
            text="%s 还没跑过模型。110 万字约 2 小时，可以挂着跑，"
                 "随时能终止" % os.path.basename(path))

    def _model_env_ready(self):
        """点按钮前的最后一道校验，避免跑到一半才报环境错。"""
        if detars_bridge is None:
            self.write_log("模型桥接模块未加载（detars_bridge.py 缺失）", "err")
            return None
        ok, why = detars_bridge.env_status()
        if not ok:
            self.write_log(why, "err")
            return None
        py = detars_bridge.find_python()
        if not py:
            self.write_log("没找到模型运行环境（%s）" % detars_bridge.PII_ENV, "err")
            return None
        return py

    def on_d_gen_candidates(self):
        """起一个独立进程跑模型，逐行读它的进度。

        【为什么不是 threading + 直接调模型】detars_pii 只装在 pii-env，
        GUI 跑在 env。放同一个进程里要么装两遍依赖、要么 ModuleNotFound。
        走 subprocess 之后，模型的内存也在子进程里，终止时立刻归还。
        """
        py = self._model_env_ready()
        if not py:
            return
        path = self._model_target()
        if not path:
            self.write_log("请先在列表里选中一个 md 文件，再点「生成候选…」", "warn")
            self._refresh_model_label()
            return
        if self._model_proc is not None and self._model_proc.poll() is None:
            self.write_log("模型已经在跑了，要停就点「终止」", "dim")
            return
        if not os.path.isfile(path):
            self.write_log("文件不存在：%s" % path, "err")
            return

        out = detars_bridge.candidate_path(path)
        part = out + ".progress"
        resume = os.path.isfile(part)
        cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "detars_cli.py")
        cmd = [py, "-u", cli, path, "--out", out]
        if resume:
            cmd.append("--resume")

        self.write_log("=== 模型生成候选：%s%s ==="
                       % (os.path.basename(path), "（续跑）" if resume else ""), "dim")
        self.write_log("  说明：这一步只算候选、不动文件；随时可以点「终止」，"
                       "下次能接着跑", "dim")
        try:
            # 【必须禁掉控制台窗口】我原来以为"GUI 是 pythonw 起的，子进程不会
            # 弹窗"，这是错的。pythonw.exe 本身没有控制台，但它用 CreateProcess
            # 去拉 python.exe（控制台子系统程序）时，Windows 见子进程需要一个
            # 控制台而父进程没有，就给它新分配一个 —— 于是屏幕上冒出一个黑框，
            # 标题是 python，内容是模型的日志。CREATE_NO_WINDOW 就是明确告诉
            # 系统"别建控制台"，子进程照样能跑，只是没有窗口。
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                cwd=os.path.dirname(os.path.abspath(__file__)),
                universal_newlines=True, encoding="utf-8", errors="replace",
                bufsize=1, creationflags=flags)
        except Exception as exc:
            self.write_log("启动模型进程失败：%r" % (exc,), "err")
            return

        self._model_proc = proc
        self._model_killed = False      # 新起一轮，清掉上一轮的终止标记
        self._model_path = path
        self._model_t0 = time.time()
        self.mprog.set(0)
        self.mprog_txt.configure(text="0%")
        self._refresh_model_label()

        def reader():
            """把子进程的 JSON 行转成界面更新，全部经队列回主线程。"""
            try:
                for line in proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    if not line.startswith("{"):
                        self.desens_q.put(("model_log", line))
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        self.desens_q.put(("model_log", line))
                        continue
                    t = obj.get("t")
                    if t == "p":
                        self.desens_q.put(("model_prog", obj))
                    elif t == "log":
                        self.desens_q.put(("model_log", obj.get("msg") or ""))
                    elif t == "ok":
                        self.desens_q.put(("model_ok", obj))
                    elif t == "err":
                        self.desens_q.put(("model_err", obj.get("msg") or ""))
            except Exception as exc:
                self.desens_q.put(("model_log", "读取进程输出失败：%r" % (exc,)))
            finally:
                rc = proc.wait()
                self.desens_q.put(("model_exit", rc))

        threading.Thread(target=reader, daemon=True).start()

    def on_d_stop_gen(self):
        """终止模型进程。已跑的进度留在 .progress 里，下次能续。"""
        proc = self._model_proc
        if proc is None or proc.poll() is not None:
            self.write_log("模型没在跑", "dim")
            self._refresh_model_label()
            return
        self.write_log("正在终止模型进程…已跑完的段落会保留，下次可续跑", "warn")
        self._model_killed = True       # 让退出事件知道这是「自己点的」，不是故障
        try:
            proc.terminate()
        except Exception as exc:
            self._model_killed = False
            self.write_log("终止失败：%r" % (exc,), "err")
        self._model_btn(self.btn_d_stop, state="disabled")

    def on_d_org_suggest(self):
        """机构候选清单：模型认出来的具体主体，逐个决定脱不脱。

        【为什么必须人来看】模型分不清「华乐公司」是当事人（要脱）还是
        「东莞海关缉私分局」是办案机关（不能脱）。前者是犯罪主体，后者
        脱掉之后读者就不知道是谁在办案。这个判断只能靠人。
        所以清单默认**全部不勾**（= 不脱），要脱的才勾。
        """
        path = self._model_target()
        cand = detars_bridge.load_for(path) if (detars_bridge and path) else None
        if not cand:
            self.write_log("这份文件还没有模型候选，先点「生成候选…」", "dim")
            return
        items = cand.get("review") or []
        if not items:
            self.write_log("候选里没有待确认的机构，没什么可勾的", "dim")
            return
        # 已经手工点名过的，按当前状态预勾
        decided = {m["term"]: m for m in (self.d_keep or []) if m.get("term")}
        # 【Toplevel 的父必须是 Tk 窗口，不能是 App】App 只是个普通类，
        # 没有 .tk 属性，`tk.Toplevel(self)` 会抛
        # `AttributeError: 'App' object has no attribute 'tk'`。
        # 而 pythonw 没有 stderr，Tkinter 回调里的异常被静默吞掉 ——
        # 表现就是"点了没反应"。用户报的正是这个。
        win = tk.Toplevel(self.root)
        win.title("机构候选 —— 勾上的才脱")
        win.configure(bg=BG)
        win.geometry("640x580")
        win.bind("<Escape>", lambda _e: win.destroy())
        tk.Label(win, text="模型认出的具体商业主体。默认全部不脱 ——"
                           "只有确实是本案当事人（或涉密）的，才勾。",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="left",
                 wraplength=600).pack(fill="x", padx=14, pady=(12, 6))
        _cand_card = _Card(win, pad=10, radius=14, stretch=True)
        _cand_card.pack(fill="both", expand=True, padx=16)
        wrap = _cand_card.body
        cv = tk.Canvas(wrap, bg=CARD, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=CARD)
        inner.bind("<Configure>",
                   lambda e: (cv.winfo_exists()
                               and cv.configure(scrollregion=cv.bbox("all"))))
        cv.create_window((0, 0), window=inner, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        vars_ = {}
        for it in items:
            raw = it.get("raw") or ""
            if not raw:
                continue
            v = tk.BooleanVar(
                value=decided.get(raw, {}).get("action") == "mask")
            vars_[raw] = v
            row = tk.Frame(inner, bg=CARD)
            row.pack(fill="x", pady=2)
            _Toggle(row, text=raw, variable=v, fs=10, height=26).pack(side="left")
            tk.Label(row, text="x%d" % it.get("count", 0), bg=BG, fg=MUTED,
                     font=(FONT, 9)).pack(side="right")

        def apply_and_close():
            keep = [m for m in (self.d_keep or [])
                    if m["term"] not in vars_]
            n = 0
            for raw, v in vars_.items():
                if v.get():
                    keep.append({"term": raw, "action": "mask", "repl": ""})
                    n += 1
            self.d_keep = keep
            self._refresh_keep()
            self.write_log("机构候选：勾了 %d 个「要脱」，其余保持不脱" % n, "dim")
            win.destroy()

        bf = tk.Frame(win, bg=BG)
        bf.pack(fill="x", padx=16, pady=12)
        # 【颜色常量是 BLUE，不是 ACCENT】这个对话框是很早写的，当时脑子里
        # 有个 ACCENT，实际本文件的强调色叫 BLUE。NameError 在这里不会被
        # pythonw 显示出来 —— 表现是窗口弹出来了、但「确定」按钮没建出来，
        # 用户勾完发现没法保存，还是等于"点了没用"。
        _Pill(bf, "取消", win.destroy, style="ghost", fs=10,
              height=32).pack(side="right", padx=(0, 8))
        _Pill(bf, "确定", apply_and_close, style="accent", fs=10,
              bold=True, height=32).pack(side="right")

    def on_d_keep(self):
        """把这份文件里抽到的实体列出来，逐条指定「这一条怎么处理」。

        界面从"勾选框"改成了"每一行一个处理方式"，因为勾选框走不通：
        勾 = 不脱（原来的保留清单），可用户同时还想点名"这个词一定脱"，
        两个方向的勾选框没法共存。现在每行只回答一个问题就行 ——
        自动 / 保留 / 隐去 / 换成什么。
        """
        if desens is None:
            return
        targets = self._d_selected()
        if not targets:
            self.write_log("先在列表里选一个文件，我才能列出它里面有哪些实体", "dim")
            return
        path = targets[0]["path"]
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except Exception as e:
            self.write_log(f"读不了 {os.path.basename(path)}：{e}", "err")
            return

        # 这里刻意不传 keep/manual：清单里已有的条目也要列出来，
        # 否则用户给某条设完之后想改，重新打开对话框却看不见它。
        ents = desens.extract_entities(
            text, extra_terms=list(self.d_terms),
            mask_judicial=bool(self.d_judicial.get()),
            mask_gov=bool(self.d_gov.get()))

        # 去重 + 计数，按类型分组。地址一律排在最后——它们又长又多，
        # 挤在前面会把真正要看的单位名淹掉。
        order = {"person": 0, "org": 1, "judicial": 1, "gov": 1,
                 "custom": 2, "addr": 3}
        seen = {}
        for e in ents:
            seen[e.raw] = seen.get(e.raw, 0) + 1
        kind_of = {}
        for e in ents:
            kind_of.setdefault(e.raw, e.kind)
        rows = sorted(seen.items(),
                      key=lambda kv: (order.get(kind_of.get(kv[0], "org"), 9),
                                      -kv[1], kv[0]))

        cur = {}
        for m in (self.d_keep or []):
            cur[m["term"]] = (m.get("action", "keep"), m.get("repl", ""))

        out = self._manual_dialog(
            "手工清单 · " + os.path.basename(path),
            f"这份文件里抽出 {len(rows)} 条实体。"
            "每一条都可以指定「怎么处理」，不指定就交给自动。",
            [(raw, cnt, kind_of.get(raw, "org")) for raw, cnt in rows],
            preset=cur,
            note="清单是全局的，对所有文件都生效。"
                 "选「自动」= 不进清单，由当前模式决定。",
            with_add=True)
        if out is None:
            return
        self.d_keep = out
        self._save_keep(out)
        self._refresh_keep()
        n_k = sum(1 for m in out if m["action"] == "keep")
        n_m = len(out) - n_k
        self.write_log(f"手工清单：{n_k} 条保留、{n_m} 条按你的意思脱", "ok")

    #: 「处理方式」下拉的中文标签 ↔ 引擎动作。
    #: 空动作 = 不进清单（交给自动）。放在类属性里，因为对话框和
    #: 保存逻辑两处都要用，写死两份迟早对不上。
    _ACT = [("自动处理", ""), ("保留不动", "keep"),
            ("隐去（██）", "hide"), ("自动编号脱敏", "mask"),
            ("换成我写的字", "as")]
    #: 类型码 → 界面上的中文。`number` 在 PDF 打码的候选清单里会出现
    #: （身份证/手机号/银行卡这些走规则、没有 kind），漏了它就会在界面上
    #: 直接印出英文 "number"。
    _TYPE_CN = {"person": "人员", "org": "单位", "judicial": "裁判机构",
                "gov": "机关", "addr": "地址", "custom": "自定义",
                "number": "号码"}

    def _manual_dialog(self, title, subtitle, rows, preset=None,
                       note="", with_add=False, ok_text="保存", ok_note="",
                       extra=None):
        """弹出「逐条指定怎么处理」对话框，模态等用户决定。

        rows     [(raw, cnt, kind)]，cnt 是这处会被处理几次（0 = 文里没有）
        preset   {term: (action, repl)} 已作过的决定
        with_add 是否给"手填一条"的输入框（抽不出来的词需要它）

        返回 [{"term","action","repl"}]，取消返回 None。

        【为什么做成一个方法而不是两处各写一份】这个对话框有两百行，
        「手工清单」用一次、PDF 打码前的挑选用一次。复制一遍的代价不是
        多两百行，而是**两份会各自演化**：以后给这一版加个动作、改个
        排序，另一份就悄悄变成了旧的。用户在两处看到不同的选项，
        会以为其中一处是 bug。
        """
        preset = preset or {}
        lbl2act = {lbl: act for lbl, act in self._ACT}
        act2lbl = {act: lbl for lbl, act in self._ACT}

        WIN_W, WIN_H = 720, 660
        win = tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg=BG)
        win.geometry("%dx%d" % (WIN_W, WIN_H))
        win.transient(self.root)

        tk.Label(win, text=subtitle, bg=BG, fg=TEXT, font=(FONT, 11, "bold"),
                 anchor="w").pack(fill="x", padx=16, pady=(14, 2))
        if note:
            tk.Label(win, text=note, bg=BG, fg=MUTED, font=(FONT, 9),
                     anchor="w", justify="left",
                     wraplength=WIN_W - 40).pack(fill="x", padx=16)

        states = []      # [(term, kind, cnt, var_act, var_repl, entry)]

        def _row(parent, term, cnt, kind, act="", repl=""):
            f = tk.Frame(parent, bg=CARD)
            f.pack(fill="x", padx=6, pady=1)
            # 用 grid 而不是 pack：名字列要能伸缩（地址那种长条目 pack 到
            # 最后会被右侧的固定控件挤掉半截），而右边三列宽度固定。
            f.columnconfigure(0, weight=1)
            var_act = tk.StringVar(value=act2lbl.get(act, "自动处理"))
            var_repl = tk.StringVar(value=repl)

            tk.Label(f, text=term, bg=CARD, fg=TEXT, font=(FONT, 10),
                     anchor="w").grid(row=0, column=0, sticky="ew")
            tail = self._TYPE_CN.get(kind, kind) + (f" · {cnt} 次" if cnt > 1 else "")
            # 宽度按最长的那几项留足：「裁判机构 · 12 次」是 11 个字符，
            # 卡 11 会把中间的字挤成省略号，读出来就成了「裁判机…」。
            tk.Label(f, text=tail, bg=CARD, fg=MUTED,
                     font=(FONT, 9), width=13,
                     anchor="w").grid(row=0, column=1, sticky="w")

            e = tk.Entry(f, textvariable=var_repl, bg=CARD, fg=TEXT,
                         font=(FONT, 9), bd=0, width=14,
                         highlightbackground=BORDER, highlightthickness=1,
                         insertbackground=TEXT)
            e.grid(row=0, column=2, padx=(4, 4), ipady=2, sticky="e")

            _Select(f, var_act, [lbl for lbl, _ in self._ACT],
                    fs=9, height=28, width=132).grid(row=0, column=3,
                                                     sticky="e", padx=(2, 0))

            def _sync(*_a):
                # 只有「换成我写的字」才需要输入框，别的都灰掉。
                # 常驻灰掉而不是隐藏：隐藏会让整行高度消失，列表一滚
                # 位置就跳，用户在长的名单里很容易点错行。
                on = var_act.get() == "换成我写的字"
                try:
                    e.configure(state="normal" if on else "disabled",
                                fg=TEXT if on else MUTED)
                except Exception:
                    pass

            var_act.trace_add("write", _sync)
            _sync()
            states.append((term, kind, cnt, var_act, var_repl, e))

        if with_add:
            mf = tk.Frame(win, bg=BG)
            mf.pack(fill="x", padx=16, pady=(8, 6))
            ent_manual = tk.Entry(mf, bg=CARD, fg=TEXT, font=(FONT, 10), bd=0,
                                  highlightbackground=BORDER, highlightthickness=1,
                                  insertbackground=TEXT)
            ent_manual.pack(side="left", fill="x", expand=True, ipady=4)

        # ---- 可滚动的列表（圆角卡）
        _list_card = _Card(win, pad=8, radius=14, stretch=True)
        _list_card.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        wrap = _list_card.body
        cv = tk.Canvas(wrap, bg=CARD, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=CARD)
        inner.bind("<Configure>",
                   lambda _e: (cv.winfo_exists()
                               and cv.configure(scrollregion=cv.bbox("all"))))
        cw = cv.create_window((0, 0), window=inner, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        cv.bind("<Configure>", lambda e: cv.itemconfigure(cw, width=e.width))
        def _wheel(e):
            if not cv.winfo_exists():
                return
            cv.yview_scroll(int(-e.delta / 120), "units")

        # 绑在对话框（Toplevel）而不是 bind_all：
        # bind_all 是全局的，窗口关掉之后绑定还在，下次在主窗口滚轮就会调到
        # 已经销毁的 canvas —— 报 "TclError: invalid command name
        # .!toplevel.!frame2.!canvas"。Toplevel 的 bindtags 会接住子控件
        # 冒泡上来的鼠标事件，够用，而且随窗口销毁自动消失。
        win.bind("<MouseWheel>", _wheel)

        if with_add:
            def add_manual():
                t = ent_manual.get().strip()
                if not t:
                    return
                ent_manual.delete(0, "end")
                for st in states:
                    if st[0] == t:
                        st[3].set("自动编号脱敏")
                        return
                _row(inner, t, 0, "custom", "mask", "")
            _Pill(mf, "加一条", add_manual, style="ghost", fs=10,
                  height=30).pack(side="left", padx=(6, 0))

        # 已有的决定先摆出来，顺序跟列表一致
        for raw, cnt, kind in rows:
            act, repl = preset.get(raw, ("", ""))
            _row(inner, raw, cnt, kind, act, repl)
        # 清单里有、但这份文件里没抽到的，也要能看见和修改
        for raw, (act, repl) in preset.items():
            if not any(raw == st[0] for st in states):
                _row(inner, raw, 0, "custom", act, repl)

        # ---- 底部
        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=16, pady=(0, 14))
        if ok_note:
            tk.Label(win, text=ok_note, bg=BG, fg=AMBER, font=(FONT, 9),
                     anchor="w", justify="left",
                     wraplength=WIN_W - 40).pack(fill="x", padx=16, pady=(0, 4))
            bar.pack_forget()
            bar.pack(fill="x", padx=16, pady=(0, 14))

        result = [None]

        def set_all(act):
            lbl = act2lbl[act]
            for st in states:
                st[3].set(lbl)

        def do_ok():
            out = []
            for term, _k, _c, var_act, var_repl, _e in states:
                act = lbl2act.get(var_act.get(), "")
                if not act:
                    continue        # 「自动处理」不进清单
                repl = var_repl.get().strip()
                if act == "as" and not repl:
                    # 说要自定义却没写字 → 退成自动编号，而不是换成空。
                    # 换成空会把前后文粘起来，读起来像病句。
                    act = "mask"
                out.append({"term": term, "action": act, "repl": repl})
            result[0] = out
            _close()

        def _close():
            win.destroy()

        win.bind("<Escape>", lambda _e: _close())
        for txt, cmd in (("全部自动", lambda: set_all("")),
                         ("全部保留", lambda: set_all("keep")),
                         ("全部隐去", lambda: set_all("hide")),
                         ("取消", _close)):
            _Pill(bar, txt, cmd, style="ghost", fs=10,
                  height=30).pack(side="left", padx=(0, 6))
        _Pill(bar, ok_text, do_ok, style="accent", fs=10, bold=True,
              height=32).pack(side="right")
        if extra is not None:
            _elbl, _eval = extra

            def _do_extra():
                result[0] = _eval
                _close()

            _Pill(bar, _elbl, _do_extra, style="ghost", fs=10,
                  height=30).pack(side="left", padx=(0, 6))

        # 模态：调用方拿到结果才继续。PDF 打码必须这样——它下一步就要
        # 用这份决定去渲染，不能等回调。
        win.wait_window()
        return result[0]

    def on_d_term(self):
        t = self.d_term.get().strip()
        if not t:
            return
        if t in self.d_terms:
            self.write_log(f"「{t}」已经在列表里了", "dim")
            self.d_term.delete(0, "end")
            return
        self.d_terms.append(t)
        self.d_term.delete(0, "end")
        self._render_terms()

    def _render_terms(self):
        """把 d_terms 重画成词贴，并刷新底部提示里的计数。"""
        try:
            self.terms_box.set_terms(self.d_terms)
        except Exception:
            pass
        self._d_hint()

    def _remove_term(self, term):
        """点词贴上的 ×：从 d_terms 里删掉这个词。"""
        if term in (self.d_terms or []):
            self.d_terms = [t for t in self.d_terms if t != term]
            self.write_log(f"已移除自定义词：「{term}」", "dim")
        self._render_terms()

    def _d_opts(self, source=""):
        """把界面状态翻成 desensitize_core 的 opts。

        「模式」这一个单选要拆成几个字段：mark/entity 是 mode；hard/soft/keep
        是 redact 下的 level；「自定义」不是独立的引擎 mode，而是
        redact + level="keep"（把各层级都放行，真正由 enable 开关逐条决定）。
        """
        lv = self.d_level.get()
        custom = lv == "manual"
        if lv in ("mark", "entity"):
            mode, level = lv, "soft"
        elif custom:
            mode, level = "redact", "keep"
        else:
            mode, level = "redact", lv
        enable = {rid: r["var"].get() for rid, r in self.d_rules.items()}

        # 手工清单 + 「自定义词」输入框合成一份 manual。
        # 两个入口都保留：手工清单适合"在名单里逐条挑"，输入框适合
        # "手上正好有个词，赶紧加一个"。冲突时以手工清单为准 ——
        # 它是有界面、能看见、能改的，而输入框加完只显示一行摘要。
        manual = [dict(m) for m in (self.d_keep or [])]
        have = {m["term"] for m in manual}
        for t in (self.d_terms or []):
            if t and t not in have:
                manual.append({"term": t, "action": "mask", "repl": ""})

        return {
            "enable": enable,
            "mode": mode,
            "level": level,
            "custom": custom,
            "manual": manual,
            "mask_judicial": bool(self.d_judicial.get()),
            "mask_gov": bool(self.d_gov.get()),
            "gen_map": bool(self.d_map.get()),
            "source": source,
            "model_candidates": self._model_candidates(source),
        }

    def _model_candidates(self, source):
        """这份文件该带哪些模型候选（只取人名/地址，机构走人工清单）。

        找不到候选文件、或用户没勾「补人名/地址」时返回空列表 ——
        核心引擎那边 model_candidates 为空就完全走原来的路，逐字节不变。
        """
        if not (detars_bridge and source):
            return []
        try:
            if not self.d_model.get():
                return []
        except Exception:
            return []
        cand = detars_bridge.load_for(source)
        return detars_bridge.auto_only(cand) if cand else []

    def _d_selected(self):
        sel = self.d_list.curselection()
        if not sel:
            return []
        return [self.d_files[i] for i in sel]

    def on_open_map(self):
        """打开映射表：优先最近生成的那份；没有就找输出目录里最新的。"""
        p = getattr(self, "_last_map_path", "")
        if p and os.path.isfile(p):
            core.open_path(p)
            self.write_log("已打开映射表：" + p, "dim")
            return
        dirs = []
        c = core.custom_output_dir()
        if c:
            dirs.append(c)
        try:
            dirs.append(core.last_output_dir())
        except Exception:
            pass
        dirs.append(core.OUTPUT_DIR)
        for f in (getattr(self, "d_files", None) or []):
            d = os.path.dirname(f.get("path", "") or "")
            if d:
                dirs.append(d)
        best, best_m = "", 0.0
        for d in dict.fromkeys(dirs):
            try:
                for n in os.listdir(d):
                    if "映射表" in n and n.lower().endswith(".md"):
                        fp = os.path.join(d, n)
                        mt = os.path.getmtime(fp)
                        if mt > best_m:
                            best, best_m = fp, mt
            except Exception:
                continue
        if best and core.open_path(best):
            self._last_map_path = best
            try:
                self.btn_d_mapopen.configure(state="normal")
            except Exception:
                pass
            self.write_log("已打开映射表：" + best, "dim")
        else:
            self.write_log("还没有映射表：先勾上「同时生成映射表」跑一次脱敏",
                           "dim")

    def on_d_preview(self):
        if desens is None or self.desensing:
            return
        targets = self._d_selected()
        if not targets:
            self.write_log("先在上面选一个 md 文件", "dim")
            return
        f = targets[0]
        if len(targets) > 1:
            self.write_log(f"预览只看第一个：{os.path.basename(f['path'])}", "dim")
        self.desensing = True
        self._set_d_enabled(False)
        self.write_log("=== 预览脱敏 ===", "dim")
        # 【source 必须传完整路径】候选文件是 md 的兄弟文件（xxx.detars.json），
        # `_model_candidates` 里要拿它去 load_for。传 basename 的话找不到文件，
        # 结果就是「预览里那些模型补的人名没被脱，正式跑却脱了」—— 同一个
        # 选项两处结果不一样，最招人怀疑。实测确认过这个不一致。
        path = f["path"]
        opts = self._d_opts(path)

        def worker():
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
                res = desens.desensitize(txt, opts)
                self.desens_q.put(("preview", res, path))
            except Exception as exc:
                self.write_log("预览失败: " + repr(exc), "err")
                self.desens_q.put(("idle",))

        threading.Thread(target=worker, daemon=True).start()

    def on_d_run(self):
        if desens is None or self.desensing:
            return
        targets = self._d_selected() or [
            f for f in self.d_files if not f["status"].startswith("完成")]
        if not targets:
            self.write_log("没有待脱敏的文件", "dim")
            return
        if self.d_map.get():
            self.write_log("注意：映射表包含原文，等同未脱敏文件，别外发", "err")
        self.desensing = True
        self._set_d_enabled(False)
        self.write_log(f"=== 开始脱敏 {len(targets)} 个文件 ===", "dim")

        def worker():
            ok_n = 0
            for f in targets:
                path = f["path"]
                self.desens_q.put(("status", path, "脱敏中"))
                try:
                    # 【opts 必须逐个文件算，不能在循环外算一次】模型候选
                    # 是按文件存的（`xxx.detars.json`），source 为空就取不到
                    # 候选，等于模型辅助在多文件批量时静默失效。
                    # 实测就是这个 BUG：`opts = self._d_opts()` 放在循环外，
                    # source 是 ""，model_candidates 永远是空列表。
                    opts = self._d_opts(path)
                    _outdir = core.custom_output_dir() or None
                    out = desens.run_file(path, opts=opts, outdir=_outdir)
                    core.remember_output_dir(_outdir or os.path.dirname(path))
                    ok_n += 1
                    self.desens_q.put(("status", path, "完成"))
                    self.desens_q.put(("stat", os.path.basename(path), out))
                except Exception as exc:
                    self.write_log("脱敏失败: " + os.path.basename(path)
                                   + " " + repr(exc), "err")
                    self.desens_q.put(("status", path, "失败"))
            self.desens_q.put(("done", ok_n, len(targets)))

        threading.Thread(target=worker, daemon=True).start()

    def _set_d_enabled(self, on):
        st = "normal" if on else "disabled"
        for b in (self.btn_d_add, self.btn_d_preview, self.btn_d_run):
            try:
                b.configure(state=st)
            except Exception:
                pass

    def _on_model_event(self, kind, item):
        """模型进程的事件，全部在主线程处理（子进程读线程只往队列丢）。"""
        if kind == "model_prog":
            o = item[1]
            self.mprog.set(o.get("pct", 0))
            self.mprog_txt.configure(text="%s%%" % o.get("pct", 0))
            el = o.get("elapsed", 0) or 0
            eta = o.get("eta", 0) or 0
            self.lb_model.configure(
                text="第 %d/%d 段 · 已 %s · 还需约 %s · %s 字/秒 · 已出 %d 处"
                     % (o.get("done", 0), o.get("total", 0),
                        _hms(el), _hms(eta),
                        "{:,}".format(o.get("speed", 0)), o.get("spans", 0)))
            return

        if kind == "model_log":
            msg = item[1]
            if msg:
                self.write_log("  " + msg, "dim")
            return

        if kind == "model_ok":
            o = item[1]
            self._model_proc = None
            self._model_killed = False
            self.mprog.set(100)
            self.mprog_txt.configure(text="100%")
            self.write_log("候选已生成：人名/地址 %d 个、机构候选 %d 个 → %s"
                           % (o.get("auto", 0), o.get("review", 0),
                              os.path.basename(o.get("out", ""))), "ok")
            self.write_log("  机构候选默认全部不脱。确认哪些是本案当事人，"
                           "点「机构候选…」勾选", "dim")
            self._refresh_model_label()
            return

        if kind == "model_err":
            self._model_proc = None
            self._model_killed = False
            msg = item[1] or "未知错误"
            self.write_log("模型生成失败：%s" % msg, "err")
            self.write_log("  规则脱敏不受影响，可以继续用", "dim")
            self._refresh_model_label()
            return

        if kind == "model_exit":
            rc = item[1]
            proc = self._model_proc
            # 【自己点的终止不是故障】proc.kill/terminate 之后退出码必然非 0，
            # 照原样打"退出（代码 1）"会让人以为出错了。用户点终止时想看到
            # 的是"停了、进度留着、能接着跑"。
            if self._model_killed:
                self.write_log("已终止。已完成的段落都留着了，"
                               "点「继续生成…」从断点接着跑", "warn")
            elif rc not in (0, None) and proc is not None:
                self.write_log("模型进程已退出（代码 %s）" % rc, "warn")
            self._model_proc = None
            self._model_killed = False
            self._refresh_model_label()

    def _flush_desens(self):
        while True:
            try:
                item = self.desens_q.get_nowait()
            except queue.Empty:
                return

            kind = item[0]
            if kind == "pdf_cands":
                self._on_pdf_cands(item[1])
                continue
            if kind == "pdf_done":
                self._on_pdf_done(item[1])
                continue
            if kind == "pdf_fail":
                self._on_pdf_fail(item[1])
                continue
            if kind in ("model_prog", "model_log", "model_ok",
                        "model_err", "model_exit"):
                self._on_model_event(kind, item)
                continue

            if kind == "status":
                _, path, st = item
                for f in self.d_files:
                    if f["path"] == path:
                        f["status"] = st
                self._render_d_files()

            elif kind == "stat":
                _, name, out = item
                parts = "、".join(f"{k}{v}处" for k, v in
                                  sorted(out["stats"].items(), key=lambda x: -x[1]))
                mode = out.get("mode", "redact")
                tag = out.get("tag", "")
                if mode == "mark":
                    self.write_log(f"{name}：标出 {out['total']} 处（仅标注）",
                                   "ok")
                    self.write_log(f"  明细 {parts}", "dim")
                    self.write_log("  产出 .标注.md —— 原文一字未改，切勿外发",
                                   "dim")
                elif tag == "自定义":
                    # 自定义模式的开关全是用户自己勾的：最容易困惑的是
                    # "跑了没变化"或"怎么这个没脱"。把原因直接摊在日志里。
                    if out["total"] == 0:
                        self.write_log(f"{name}：0 处替换（自定义）", "warn")
                        self.write_log("  你的开关一条都没命中 —— 看看规则开关"
                                       "是不是关着、清单里的词是否写岔了", "dim")
                    else:
                        self.write_log(f"{name}：{out['total']} 处替换（自定义）",
                                       "ok")
                        self.write_log(f"  明细 {parts}", "dim")
                        self.write_log("  只按你勾的开关和清单来（没勾的不动）",
                                       "dim")
                else:
                    self.write_log(f"{name}：{out['total']} 处替换（{tag}）", "ok")
                    self.write_log(f"  明细 {parts}", "dim")
                    # 残留自检的结果一定要打出来。这是整个工具唯一"验过"而
                    # 不是"声称"的环节——只在文件里写、日志里不写，用户不会翻。
                    if out.get("leaks") or out.get("residual_hard"):
                        self.write_log(
                            f"  ⚠ 残留自检未通过：原值仍可检出 {out.get('leaks', 0)} 项、"
                            f"启用规则漏换 {out.get('residual_hard', 0)} 处，"
                            "详见说明文件第二节", "err")
                    else:
                        self.write_log("  ✓ 残留自检通过：已替换的原值在稿中检不出",
                                       "dim")
                    if out.get("suspects"):
                        self.write_log(f"  疑似未脱敏 {out['suspects']} 条，"
                                       "见说明文件（人工确认）", "dim")
                    if out.get("kept"):
                        self.write_log(f"  点名保留 {out['kept']} 条（未脱敏，"
                                       "说明文件里已单列）", "dim")
                # 产物名必须打出来。产物的文件名是**脱敏后**的（原名里的当事人
                # 姓名同样算泄漏），和列表里显示的原名不一样，不说一句的话
                # 用户去输出目录按原名找会找不到。
                out_name = os.path.basename(out.get("main") or "")
                if out_name and out_name != name:
                    self.write_log(f"  → 产物已按脱敏名保存：{out_name}", "dim")
                _mp = out.get("map") or ""
                if _mp and os.path.isfile(_mp):
                    self._last_map_path = _mp
                    try:
                        self.btn_d_mapopen.configure(state="normal")
                    except Exception:
                        pass
                    self.write_log(f"  映射表：{_mp}", "dim")

            elif kind == "preview":
                _, res, path = item
                self._show_preview(res, path)

            elif kind == "done":
                _, ok_n, total = item
                self.desensing = False
                self._set_d_enabled(True)
                if ok_n == total:
                    self.write_log(f"全部完成：{ok_n} 个文件", "ok")
                else:
                    self.write_log(f"脱敏结束：成功 {ok_n} / 共 {total}", "err")
                self.write_log("")

            elif kind == "idle":
                self.desensing = False
                self._set_d_enabled(True)

    def _show_preview(self, res, path):
        """预览窗口：左边看脱敏稿，右边看代号对照。

        对照表一定会显示原文——不然没法判断"这处到底该不该改"。
        它只在内存里，不落盘，关窗即消失，所以没有映射表那种泄露风险。
        """
        self.desensing = False
        self._set_d_enabled(True)

        win = tk.Toplevel(self.root)
        is_mark = getattr(res, "mode", "redact") == "mark"
        win.title(("标注预览 · " if is_mark else "脱敏预览 · ")
                  + os.path.basename(path))
        win.configure(bg=BG)
        win.geometry("1000x680")
        win.bind("<Escape>", lambda _e: win.destroy())

        total = sum(res.stats.values())
        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=16, pady=(14, 8))
        head_txt = (f"标出 {total} 处 · 实体 {len(res.entities)} 个 · "
                    f"疑似未标注 {len(res.suspects)} 条" if is_mark else
                    f"共替换 {total} 处 · 实体 {len(res.entities)} 个 · "
                    f"疑似未脱敏 {len(res.suspects)} 条")
        kept_n = len(getattr(res, "kept", None) or [])
        if kept_n:
            # 不说这一句，用户会在预览里看到某个单位名还是明文，
            # 以为脱敏有漏洞。
            head_txt += f" · 点名保留 {kept_n} 条"
        tk.Label(bar, text=head_txt,
                 bg=BG, fg=TEXT, font=(FONT, 11, "bold")).pack(side="left")
        # 自检结果放在标题行，是预览窗口里唯一能一眼看出"到底脱干净没有"的
        # 东西。不通过就用红字，别让人以为预览好看就等于安全。
        # 标注模式没有自检的概念（原文本来就没改），这里改提示口径，
        # 否则会永远显示一个红叉，纯属吓人。
        if is_mark:
            tk.Label(bar, text="仅标注：原文未改", bg=BG, fg=AMBER,
                     font=(FONT, 10)).pack(side="left", padx=(14, 0))
        elif getattr(res, "leaks", None) or getattr(res, "residual_hard", None):
            tk.Label(bar, text=f"⚠ 残留 {len(res.leaks)} 项 / "
                               f"启用规则漏换 {len(res.residual_hard)} 处",
                     bg=BG, fg=RED, font=(FONT, 10, "bold")).pack(side="left",
                                                                 padx=(14, 0))
        else:
            tk.Label(bar, text="✓ 残留自检通过", bg=BG, fg=GREEN,
                     font=(FONT, 10)).pack(side="left", padx=(14, 0))
        tk.Label(bar, text=("左边是加粗后的样子，右边不写文件" if is_mark
                            else "右边是代号对照，只在本窗口显示，不写文件"),
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="right")

        def _pv_edit_rules():
            # 直接在预览里改规则：关掉预览 → 打开规则编辑 → 用新规则重算再弹预览
            win.destroy()
            self._rule_editor_dialog()
            self.on_d_preview()

        _Pill(bar, "编辑规则…", _pv_edit_rules, style="ghost", fs=9,
              height=28).pack(side="right", padx=(0, 8))

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        lw = _Card(body, pad=8, radius=14, stretch=True)
        lw.grid(row=0, column=0, sticky="nsew")
        lb = lw.body
        tv = tk.Text(lb, bg=CARD, fg=TEXT, font=("Consolas", 10), bd=0,
                     padx=8, pady=6, wrap="word")
        tv.pack(side="left", fill="both", expand=True)
        tsb = ttk.Scrollbar(lb, command=tv.yview)
        tsb.pack(side="right", fill="y")
        tv.configure(yscrollcommand=tsb.set)
        tv.insert("1.0", res.text)
        tv.tag_configure("code", foreground=BLUE, background="#eef0ff")
        tv.tag_configure("sus", foreground=RED)
        for m in re.finditer(r"【[^】]{1,20}】", res.text):
            tv.tag_add("code", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
        tv.configure(state="disabled")

        rw = _Card(body, pad=8, radius=14, stretch=True, width=336)
        rw.grid(row=0, column=1, sticky="ns", padx=(10, 0))
        rb = rw.body
        # 标注模式下右侧不能叫「代号 ← 原文」——标注稿里压根没有代号这回事，
        # 一个字都没换。这时候右侧该回答的是「都标了些什么、归哪类」，
        # 所以列成「类型 · 原文」，并且用出现次数去重，免得几十条同样的人名
        # 把列表刷满。
        tk.Label(rb, text=("标出内容（类型 · 原文）" if is_mark
                           else "代号 ← 原文"),
                 bg=CARD, fg=MUTED,
                 font=(FONT, 9)).pack(anchor="w", padx=2, pady=(2, 4))
        lst = tk.Listbox(rb, bg=CARD, fg=TEXT, font=(FONT, 9), bd=0,
                         highlightthickness=0, width=32,
                         activestyle="none")
        lst.pack(fill="both", expand=True)
        if is_mark:
            seen_m = {}
            for typ, raw in res.originals:
                seen_m[(typ, raw)] = seen_m.get((typ, raw), 0) + 1
            for (typ, raw), n in seen_m.items():
                lst.insert("end", f"{typ} · {raw}" + (f"  ×{n}" if n > 1 else ""))
                if typ == "地址":
                    lst.itemconfigure("end", foreground=MUTED)
        else:
            for e in res.entities:
                lst.insert("end", f"{e.alias}  ←  {e.raw}")
                if e.kind == "addr":
                    lst.itemconfigure("end", foreground=MUTED)

        if res.suspects:
            sf = _Card(win, pad=10, radius=14)
            sf.pack(fill="x", padx=16, pady=(0, 14))
            sfb = sf.body
            tk.Label(sfb, text=("疑似未标注（规则没覆盖，重点看这里）" if is_mark
                                else "疑似未脱敏（规则没覆盖，需人工确认）"),
                     bg=CARD,
                     fg=AMBER, font=(FONT, 9)).pack(anchor="w", pady=(0, 4))
            for s in res.suspects[:6]:
                tk.Label(sfb, text=f"· {s['text']}（{s['count']} 次）— {s['why']}",
                         bg=CARD, fg=MUTED, font=(FONT, 9),
                         anchor="w", justify="left",
                         wraplength=920).pack(fill="x")

        self.write_log(("预览：标出 %d 处，实体 %d 个" if is_mark
                        else "预览：%d 处替换，实体 %d 个")
                       % (total, len(res.entities)), "dim")

    # ---------------------------------------------------------- 动作
    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.btn_start, self.btn_stop, self.btn_restart):
            b.configure(state=state)

    def _run(self, title, fn, action="start"):
        if self.busy or self.parsing:
            return
        self._last_action = action
        self._set_busy(True)
        self._set_status(title, AMBER)
        self.write_log(f"=== {title} ===", "dim")

        def worker():
            try:
                ok = fn(self._log_cb)
            except Exception as exc:
                self._log_cb("操作异常: " + repr(exc), "err")
                ok = False
            # 不能在工作线程里调 root.after —— 那是跨线程操作 Tk，
            # 会抛 "main thread is not in main loop"。交给主线程轮询处理。
            self.done_q.put(ok)

        threading.Thread(target=worker, daemon=True).start()

    def _log_cb(self, msg, tag="info"):
        # 只往队列里塞，由主线程的 _poll 统一渲染。
        # Tkinter 控件不能跨线程操作，否则会抛 "main thread is not in main loop"。
        self.write_log(msg, tag)

    def _done(self, ok):
        self._set_busy(False)
        self.write_log("完成" if ok else "未达成预期状态，请查看上方日志",
                       "ok" if ok else "err")
        self.write_log("")
        # 先用刚完成的动作给个即时反馈，再异步探测真实状态纠正。
        # 探测要调 mineru status（几百毫秒到数秒），不能干等着界面不动。
        if ok:
            if self._last_action == "stop":
                self._set_status("已停止", RED)
                self.lb_mem.configure(text="—")
                self.lb_gpu.configure(text="—")
                self._gpu_ready = None
                self._gpu_name = ""
                self._sync_subtitle()
            else:
                self._set_status("运行中 · GPU 就绪", GREEN)
                # 快路径只要 30 毫秒，直接在主线程取一次内存，别让用户
                # 看着"运行中"却显示"内存 —" 干等 3-4 秒的 detail 探测。
                try:
                    fast = core.state(detail=False)
                    if fast["mem_mb"]:
                        self.lb_mem.configure(text=f"{fast['mem_mb']} MB")
                except Exception:
                    pass
                # 显卡名直接从 start() 已经解析过的 status 输出里取，
                # 不用再等一次 3.8 秒的异步探测。
                try:
                    nm = core.known_gpu_name()
                    if nm:
                        self._gpu_name = nm
                        self._gpu_ready = True
                        self.lb_gpu.configure(text=nm)
                        self._sync_subtitle()
                except Exception:
                    pass
        # 停止后引擎已经不在，没有显卡可查，不必再付一次 3.8 秒的 CLI 调用。
        self._spawn_probe(self._last_action != "stop")

    def on_start(self):
        self._run("启动引擎", core.start, "start")

    def on_stop(self):
        self._run("停止引擎", core.stop, "stop")

    def on_restart(self):
        self._run("重启引擎", core.restart, "start")

    # ---------------------------------------------------------- 主循环
    def _poll(self):
        self._flush_log()
        self._apply_state()
        self._check_done()
        self._flush_parse()
        self._flush_prog()
        self._flush_drop()
        self._flush_desens()
        self.root.after(120, self._poll)

    def _check_done(self):
        """主线程消费完成信号"""
        try:
            ok = self.done_q.get_nowait()
        except queue.Empty:
            return
        self._done(ok)


def main():
    # DPI 感知必须在创建窗口之前设置，否则 Windows 会缩放整个窗口导致模糊/布局错位
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    app = App(root)
    root.update_idletasks()

    # 尺寸优先级：用户上次拖的 > 按内容算 > 地板值，全部夹在屏幕内。
    # 【为什么不直接按内容算】脱敏页比文档解析页高 480px，按内容算的话
    # 每次切页窗口都会跳一下。记住用户的选择才是稳的。
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    cfg_w = app._cfg.get("win_w")
    cfg_h = app._cfg.get("win_h")
    if isinstance(cfg_w, int) and isinstance(cfg_h, int) and cfg_w > 500:
        w, h = cfg_w, cfg_h
        app._user_wh = (w, h)
    else:
        w = max(root.winfo_reqwidth(), 620)
        h = max(root.winfo_reqheight(), 620)
    w = min(w, sw - 80)
    h = min(h, sh - 120)
    x = (sw - w) // 2
    y = max(30, (sh - h) // 2 - 40)
    app._fitting = True            # 这次是我们摆位置，别记成用户拖的
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    root.minsize(560, 520)
    root.update_idletasks()
    app._fitting = False
    root.mainloop()


if __name__ == "__main__":
    main()
