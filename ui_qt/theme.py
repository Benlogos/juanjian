# -*- coding: utf-8 -*-
"""卷见 Qt 主题：设计 token、QSS 生成、即时切换与对比度工具（Qt-only）。

视觉基线：B 方案「克制桌面版」——云白 Indigo / 深夜石墨，高密度、清晰层级、
原生桌面感。本模块不导入 tkinter；配置读写走 juanjian_app.config。
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from juanjian_app import config as app_cfg

FONT_FAMILY = "Microsoft YaHei UI"
FONT_FALLBACKS = ("Microsoft YaHei", "Segoe UI", "Arial")
MONO_FAMILY = "Consolas"
MONO_FALLBACKS = ("Cascadia Mono", "Courier New")

# 语义 token（浅色默认 / 深色可切）；沿用旧 Tk 壳同源色系，
# 但为 Qt 组件补齐 sidebar/强调/软底/焦点环等。
LIGHT: Dict[str, str] = {
    "BG": "#EEF1F6",
    "CARD": "#FFFFFF",
    "CARD_ALT": "#F7F8FB",
    "SIDEBAR": "#FBFCFE",
    "TEXT": "#111827",
    "TEXT_SECONDARY": "#374151",
    "MUTED": "#5F6B80",
    "BORDER": "#E2E7EF",
    "BORDER_SOFT": "#EEF2F7",
    "ACCENT": "#4F46E5",
    "ACCENT_HOVER": "#4338CA",
    "ACCENT_PRESSED": "#3730A3",
    "ACCENT_SOFT": "#EEF0FF",
    "ACCENT_OUTLINE": "#C7D2FE",
    # soft 按钮 hover：必须保持 ACCENT 文字 ≥4.5:1（原用 ACCENT_OUTLINE #C7D2FE 只有 4.22）
    "ACCENT_SOFT_HOVER": "#DCE2FD",
    "ACCENT_SOFT_HOVER_FG": "#4F46E5",
    "ON_ACCENT": "#FFFFFF",
    "SUCCESS": "#0B7A5A",
    "SUCCESS_SOFT": "#E7F6F1",
    "SUCCESS_HOVER": "#096A4E",
    "WARN": "#B45309",
    "WARN_SOFT": "#FEF4E6",
    "WARN_HOVER": "#9A4607",
    "DANGER": "#C92A2A",
    "DANGER_SOFT": "#FDECEC",
    "DANGER_HOVER": "#AE2222",
    # danger 实心 hover 上的文字：浅色主题用白字（5.46），深色主题 DANGER 是浅红必须用深字
    "DANGER_ON": "#FFFFFF",
    "PAGE_BG": "#E4E8F0",
    "INPUT_BG": "#FFFFFF",
    "DISABLED_BG": "#EDF0F6",
    "DISABLED_FG": "#9AA3B2",
    "ROW_HOVER": "#F7F9FC",
    "ROW_SELECTED": "#EEF0FF",
    "HEADER_BG": "#F7F8FB",
    "HIT_BG": "#FFFBEB",
    "CHIP_BG": "#F1F4FA",
    "FOCUS_RING": "#4F46E5",
    "SHADOW": "#DCE2EC",
    "TOOLTIP_BG": "#1F2937",
    "TOOLTIP_FG": "#F8FAFC",
    "TRACK_BG": "#E4E9F3",
    "OVERLAY": "#0F172A",
}
DARK: Dict[str, str] = {
    "BG": "#0F1115",
    "CARD": "#171A21",
    "CARD_ALT": "#1C2029",
    "SIDEBAR": "#12151B",
    "TEXT": "#E6EAF2",
    "TEXT_SECONDARY": "#BCC5D3",
    "MUTED": "#93A0B4",
    "BORDER": "#2A303C",
    "BORDER_SOFT": "#222733",
    "ACCENT": "#818CF8",
    "ACCENT_HOVER": "#A5B4FC",
    "ACCENT_PRESSED": "#6366F1",
    "ACCENT_SOFT": "#242B47",
    "ACCENT_OUTLINE": "#3B4678",
    "ACCENT_SOFT_HOVER": "#3B4678",
    "ACCENT_SOFT_HOVER_FG": "#C7D2FE",
    "ON_ACCENT": "#0F1115",
    "SUCCESS": "#34D399",
    "SUCCESS_SOFT": "#122C24",
    "SUCCESS_HOVER": "#6EE7B7",
    "WARN": "#FBBF24",
    "WARN_SOFT": "#3A2E14",
    "WARN_HOVER": "#FCD34D",
    "DANGER": "#F87171",
    "DANGER_SOFT": "#3A1A1A",
    "DANGER_HOVER": "#FCA5A5",
    "DANGER_ON": "#0F1115",
    "PAGE_BG": "#0B0D11",
    "INPUT_BG": "#1B202A",
    "DISABLED_BG": "#242A35",
    "DISABLED_FG": "#6E788B",
    "ROW_HOVER": "#1E2330",
    "ROW_SELECTED": "#242B47",
    "HEADER_BG": "#1B1F28",
    "HIT_BG": "#3A3216",
    "CHIP_BG": "#1E2430",
    "FOCUS_RING": "#818CF8",
    "SHADOW": "#05070B",
    "TOOLTIP_BG": "#E6EAF2",
    "TOOLTIP_FG": "#111827",
    "TRACK_BG": "#262C38",
    "OVERLAY": "#000000",
}
THEMES = {"light": LIGHT, "dark": DARK}
THEME_LABELS = {"light": "浅色（云白 Indigo）", "dark": "深色（深夜石墨）"}
THEME_NAMES = tuple(THEMES)
_ACTIVE_THEME = "light"


def active_tokens() -> Dict[str, str]:
    """当前生效主题的 token（自绘组件 paintEvent 用）。"""
    return tokens(_ACTIVE_THEME)


def active_theme() -> str:
    return _ACTIVE_THEME


# ------------------------------------------------------------------ 颜色工具
def _hex_to_rgb(color: str) -> Tuple[int, int, int]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError("无效颜色：%r" % (color,))
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def relative_luminance(color: str) -> float:
    r, g, b = [c / 255.0 for c in _hex_to_rgb(color)]
    vals = []
    for c in (r, g, b):
        vals.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG 2.x 对比度（1–21）。"""
    a, b = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def wcag_pass(fg: str, bg: str, large: bool = False, aa: bool = True) -> bool:
    need = (3.0 if large else 4.5) if aa else (4.5 if large else 7.0)
    return contrast_ratio(fg, bg) >= need


def tokens(theme: str = "light") -> Dict[str, str]:
    return dict(THEMES.get(str(theme or "light").lower(), LIGHT))


# ------------------------------------------------------------------ 字体
def _available_families() -> set:
    try:
        return set(QtGui.QFontDatabase.families())
    except (RuntimeError, AttributeError):  # 兜底：失败时走默认分支（返回/继续）
        return set()


def font_family() -> str:
    fams = _available_families()
    for name in (FONT_FAMILY,) + FONT_FALLBACKS:
        if name in fams:
            return name
    return FONT_FAMILY


def mono_family() -> str:
    fams = _available_families()
    for name in (MONO_FAMILY,) + MONO_FALLBACKS:
        if name in fams:
            return name
    return MONO_FAMILY


def app_font(px: int = 13, weight: int = QtGui.QFont.Normal) -> QtGui.QFont:
    f = QtGui.QFont(font_family())
    f.setPixelSize(int(px))
    f.setWeight(weight)
    return f


def mono_font(px: int = 12, weight: int = QtGui.QFont.Normal) -> QtGui.QFont:
    f = QtGui.QFont(mono_family())
    f.setPixelSize(int(px))
    f.setWeight(weight)
    return f


# ------------------------------------------------------------------ QSS
def _qss_base(t: Dict[str, str]) -> str:
    """QSS 段：base。"""
    return f"""
/* ========== base ========== */
QWidget {{
    background: transparent;
    color: {t['TEXT']};
    font-family: "{font_family()}";
    font-size: 13px;
}}
QMainWindow, QDialog, QWidget#Root {{
    background: {t['BG']};
}}
QLabel {{ background: transparent; }}
QLabel[role="h1"] {{ font-size: 21px; font-weight: 700; color: {t['TEXT']}; }}
QLabel[role="h2"] {{ font-size: 16px; font-weight: 600; color: {t['TEXT']}; }}
QLabel[role="h3"] {{ font-size: 13px; font-weight: 600; color: {t['TEXT']}; }}
QLabel[role="body"] {{ font-size: 13px; color: {t['TEXT']}; }}
QLabel[role="secondary"] {{ font-size: 12px; color: {t['TEXT_SECONDARY']}; }}
QLabel[role="muted"] {{ font-size: 11px; color: {t['MUTED']}; }}
QLabel[role="mono"] {{ font-family: "{mono_family()}"; font-size: 12px; color: {t['TEXT']}; }}
QLabel[role="field"] {{ font-size: 11px; font-weight: 600; color: {t['MUTED']}; }}
QLabel[role="danger"] {{ font-size: 12px; color: {t['DANGER']}; }}
QLabel[role="success"] {{ font-size: 12px; color: {t['SUCCESS']}; }}
"""


def _qss_buttons(t: Dict[str, str]) -> str:
    """QSS 段：buttons。"""
    return f"""
/* ========== buttons ========== */
QPushButton {{
    border-radius: 6px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 600;
    background: {t['CARD']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER']};
    min-height: 16px;
}}
QPushButton:hover {{ background: {t['CARD_ALT']}; border-color: {t['ACCENT_OUTLINE']}; }}
QPushButton:pressed {{ background: {t['ACCENT_SOFT']}; }}
QPushButton:focus {{ border: 1px solid {t['FOCUS_RING']}; }}
QPushButton:disabled {{ background: {t['DISABLED_BG']}; color: {t['DISABLED_FG']}; border-color: {t['BORDER_SOFT']}; }}
QPushButton[variant="primary"] {{
    background: {t['ACCENT']}; color: {t['ON_ACCENT']}; border: 1px solid {t['ACCENT']};
}}
QPushButton[variant="primary"]:hover {{ background: {t['ACCENT_HOVER']}; border-color: {t['ACCENT_HOVER']}; }}
QPushButton[variant="primary"]:pressed {{ background: {t['ACCENT_PRESSED']}; }}
QPushButton[variant="primary"]:disabled {{
    background: {t['DISABLED_BG']}; color: {t['DISABLED_FG']}; border-color: {t['BORDER_SOFT']};
}}
QPushButton[variant="soft"] {{
    background: {t['ACCENT_SOFT']}; color: {t['ACCENT']}; border: 1px solid {t['ACCENT_OUTLINE']};
}}
QPushButton[variant="soft"]:hover {{ background: {t['ACCENT_SOFT_HOVER']}; color: {t['ACCENT_SOFT_HOVER_FG']}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {t['TEXT_SECONDARY']}; }}
QPushButton[variant="ghost"]:hover {{ background: {t['CARD_ALT']}; color: {t['TEXT']}; }}
QPushButton[variant="subtle"] {{
    background: {t['CARD_ALT']}; border: 1px solid {t['BORDER_SOFT']}; color: {t['TEXT_SECONDARY']};
}}
QPushButton[variant="danger"] {{
    background: {t['DANGER_SOFT']}; color: {t['DANGER']}; border: 1px solid {t['DANGER']};
}}
QPushButton[variant="danger"]:hover {{ background: {t['DANGER']}; color: {t['DANGER_ON']}; }}
QPushButton[variant="soft"]:disabled, QPushButton[variant="subtle"]:disabled,
QPushButton[variant="ghost"]:disabled, QPushButton[variant="danger"]:disabled {{
    background: {t['DISABLED_BG']}; color: {t['DISABLED_FG']}; border-color: {t['BORDER_SOFT']};
}}
QPushButton[btnSize="small"] {{ padding: 4px 10px; font-size: 11px; min-height: 14px; }}
QPushButton[btnSize="large"] {{ padding: 10px 18px; font-size: 13px; }}
"""


def _qss_inputs(t: Dict[str, str]) -> str:
    """QSS 段：inputs。"""
    return f"""
/* ========== inputs ========== */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox {{
    background: {t['INPUT_BG']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER']};
    border-radius: 6px;
    padding: 6px 9px;
    selection-background-color: {t['ACCENT_SOFT']};
    selection-color: {t['TEXT']};
}}
QLineEdit {{ min-height: 18px; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {t['ACCENT']};
}}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{
    background: {t['DISABLED_BG']}; color: {t['DISABLED_FG']};
}}
QLineEdit[invalid="true"] {{ border: 1px solid {t['DANGER']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {t['CARD']};
    border: 1px solid {t['BORDER']};
    outline: 0;
    selection-background-color: {t['ACCENT_SOFT']};
    selection-color: {t['TEXT']};
    padding: 4px;
}}
QCheckBox, QRadioButton {{ spacing: 6px; color: {t['TEXT']}; background: transparent; font-size: 12px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; }}
"""


def _qss_containers(t: Dict[str, str]) -> str:
    """QSS 段：cards / containers。"""
    return f"""
/* ========== cards / containers ========== */
QFrame#Card {{
    background: {t['CARD']};
    border: 1px solid {t['BORDER']};
    border-radius: 8px;
}}
QFrame#Card[flat="true"] {{ border: none; background: {t['CARD_ALT']}; }}
QFrame#Sidebar {{ background: {t['SIDEBAR']}; border-right: 1px solid {t['BORDER']}; }}
QFrame#TopBar {{ background: {t['CARD']}; border-bottom: 1px solid {t['BORDER']}; }}
QFrame#StatusBar {{ background: {t['CARD']}; border-top: 1px solid {t['BORDER']}; }}
QFrame#Divider {{ background: {t['BORDER']}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#InfoBar {{ border-radius: 6px; border: 1px solid {t['BORDER']}; background: {t['CARD_ALT']}; }}
QFrame#InfoBar[variant="info"] {{ background: {t['ACCENT_SOFT']}; border-color: {t['ACCENT_OUTLINE']}; }}
QFrame#InfoBar[variant="success"] {{ background: {t['SUCCESS_SOFT']}; border-color: {t['SUCCESS']}; }}
QFrame#InfoBar[variant="warn"] {{ background: {t['WARN_SOFT']}; border-color: {t['WARN']}; }}
QFrame#InfoBar[variant="danger"] {{ background: {t['DANGER_SOFT']}; border-color: {t['DANGER']}; }}
"""


def _qss_pills(t: Dict[str, str]) -> str:
    """QSS 段：chips / pills。"""
    return f"""
/* ========== chips / pills ========== */
QLabel#Pill {{
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
    background: {t['CHIP_BG']};
    color: {t['TEXT_SECONDARY']};
    border: 1px solid transparent;
}}
QLabel#Pill[variant="accent"] {{
    background: {t['ACCENT_SOFT']}; color: {t['ACCENT']}; border-color: {t['ACCENT_OUTLINE']};
}}
QLabel#Pill[variant="success"] {{ background: {t['SUCCESS_SOFT']}; color: {t['SUCCESS']}; }}
QLabel#Pill[variant="warn"] {{ background: {t['WARN_SOFT']}; color: {t['WARN']}; }}
QLabel#Pill[variant="danger"] {{ background: {t['DANGER_SOFT']}; color: {t['DANGER']}; }}
QLabel#Pill[variant="neutral"] {{ background: {t['CHIP_BG']}; color: {t['TEXT_SECONDARY']}; }}
"""


def _qss_progress(t: Dict[str, str]) -> str:
    """QSS 段：progress。"""
    return f"""
/* ========== progress ========== */
QProgressBar {{
    background: {t['TRACK_BG']};
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{ background: {t['ACCENT']}; border-radius: 4px; }}
QProgressBar[variant="success"]::chunk {{ background: {t['SUCCESS']}; }}
QProgressBar[variant="warn"]::chunk {{ background: {t['WARN']}; }}
"""


def _qss_table(t: Dict[str, str]) -> str:
    """QSS 段：table。"""
    return f"""
/* ========== table ========== */
QTableView {{
    background: {t['CARD']};
    alternate-background-color: {t['CARD']};
    border: 1px solid {t['BORDER']};
    border-radius: 6px;
    gridline-color: transparent;
    selection-background-color: {t['ROW_SELECTED']};
    selection-color: {t['TEXT']};
    outline: 0;
    font-size: 12px;
}}
QTableView::item {{ padding: 6px 8px; border-bottom: 1px solid {t['BORDER_SOFT']}; }}
QTableView::item:hover {{ background: {t['ROW_HOVER']}; }}
QTableView::item:selected {{ background: {t['ROW_SELECTED']}; color: {t['TEXT']}; }}
QHeaderView::section {{
    background: {t['HEADER_BG']};
    color: {t['MUTED']};
    border: none;
    border-bottom: 1px solid {t['BORDER']};
    padding: 6px 8px;
    font-size: 11px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: {t['HEADER_BG']}; border: none; }}
QAbstractScrollArea {{ background: transparent; }}
"""


def _qss_scrollbars(t: Dict[str, str]) -> str:
    """QSS 段：scrollbars。"""
    return f"""
/* ========== scrollbars ========== */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['TRACK_BG']}; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {t['BORDER']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {t['TRACK_BG']}; border-radius: 5px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['BORDER']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def _qss_menus(t: Dict[str, str]) -> str:
    """QSS 段：menus / tooltip / dialogs。"""
    return f"""
/* ========== menus / tooltip / dialogs ========== */
QMenu {{
    background: {t['CARD']};
    border: 1px solid {t['BORDER']};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 4px; color: {t['TEXT']}; font-size: 12px; }}
QMenu::item:selected {{ background: {t['ACCENT_SOFT']}; color: {t['ACCENT']}; }}
QMenu::separator {{ height: 1px; background: {t['BORDER_SOFT']}; margin: 4px 6px; }}
QToolTip {{
    background: {t['TOOLTIP_BG']};
    color: {t['TOOLTIP_FG']};
    border: none;
    border-radius: 4px;
    padding: 5px 8px;
    font-size: 11px;
}}
QDialog {{ background: {t['BG']}; }}
QDialog#ModalDialog {{ background: {t['CARD']}; border: 1px solid {t['BORDER']}; border-radius: 10px; }}
QDialog#CommandPalette {{ background: {t['CARD']}; border: 1px solid {t['BORDER']}; border-radius: 10px; }}
QFrame#Drawer {{ background: {t['CARD']}; border-left: 1px solid {t['BORDER']}; }}
QListWidget {{
    background: {t['CARD']};
    border: 1px solid {t['BORDER']};
    border-radius: 6px;
    outline: 0;
    padding: 4px;
    font-size: 12px;
}}
QListWidget::item {{ padding: 6px 8px; border-radius: 4px; }}
QListWidget::item:selected {{ background: {t['ACCENT_SOFT']}; color: {t['ACCENT']}; }}
QListWidget::item:hover {{ background: {t['ROW_HOVER']}; }}
QSplitter::handle {{ background: {t['BORDER']}; width: 1px; height: 1px; }}
QPushButton#NavItem {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: {t['TEXT_SECONDARY']}; text-align: left; padding: 7px 10px; font-weight: 500;
}}
QPushButton#NavItem:hover {{ background: {t['CARD_ALT']}; color: {t['TEXT']}; }}
QPushButton#NavItem[active="true"] {{
    background: {t['ACCENT_SOFT']}; color: {t['ACCENT']}; font-weight: 600;
    border-color: {t['ACCENT_OUTLINE']};
}}
QFrame#Toast {{
    background: {t['TEXT']}; color: {t['CARD']}; border-radius: 6px;
}}
QFrame#Toast QLabel {{ color: {t['CARD']}; font-size: 12px; background: transparent; }}
QFrame#Toast[variant="danger"] {{ background: {t['DANGER']}; }}
QFrame#Toast[variant="success"] {{ background: {t['SUCCESS']}; }}
QFrame#Toast[variant="warn"] {{ background: {t['WARN']}; }}
QFrame#Drawer {{ background: {t['CARD']}; border-left: 1px solid {t['BORDER']}; }}
QFrame#EmptyWell {{
    background: transparent;
    border: 1px dashed {t['BORDER']};
    border-radius: 8px;
}}
"""


def build_qss(theme: str = "light") -> str:
    """按 token 生成全局 QSS（所有组件通过 objectName / 动态属性匹配）。

    各段见 `_qss_*`（按 QSS 注释章节一一对应，顺序即拼接顺序）。
    """
    t = tokens(theme)
    return "".join((
        _qss_base(t),
        _qss_buttons(t),
        _qss_inputs(t),
        _qss_containers(t),
        _qss_pills(t),
        _qss_progress(t),
        _qss_table(t),
        _qss_scrollbars(t),
        _qss_menus(t),
    ))


def repolish(widget: QtWidgets.QWidget) -> None:
    """改动态属性（variant/size 等）后刷新样式。"""
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except (RuntimeError, AttributeError):  # 兜底：刷新/绘制失败不阻断响应
        pass


class ThemeManager(QtCore.QObject):
    """读取/保存主题并即时刷全局 QSS（不重启）。"""

    themeChanged = QtCore.Signal(str)

    def __init__(self, app: Optional[QtWidgets.QApplication] = None,
                 initial: Optional[str] = None, parent: Optional[QtCore.QObject] = None) -> None:
        super().__init__(parent)
        self.app = app or QtWidgets.QApplication.instance()
        self._theme = "light"
        if initial:
            self._theme = str(initial).lower() if str(initial).lower() in THEMES else "light"
        else:
            try:
                self._theme = app_cfg.read_theme_setting("light")
            except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
                self._theme = "light"

    @property
    def theme(self) -> str:
        return self._theme

    def tokens(self) -> Dict[str, str]:
        return tokens(self._theme)

    def color(self, key: str) -> str:
        return tokens(self._theme)[key]

    def apply(self, theme: Optional[str] = None, *, save: bool = False,
              widget: Optional[QtWidgets.QWidget] = None) -> str:
        name = (theme or self._theme or "light").strip().lower()
        if name not in THEMES:
            raise ValueError("未知主题：%s" % name)
        global _ACTIVE_THEME
        self._theme = name
        _ACTIVE_THEME = name
        app = self.app or QtWidgets.QApplication.instance()
        if app is not None:
            qss = build_qss(name)
            # 幂等短路：QSS 与当前 app 上的完全一致时跳过 setStyleSheet。
            # 实测重复 setStyleSheet 与首次同样贵（成本 ∝ 存活的 widget 数：数万个时 ~16s/次），
            # 而 create_application / 每个测试类 setUpClass / tearDown 复位都会 apply 同一主题。
            if app.styleSheet() != qss:
                app.setStyleSheet(qss)
            app.setFont(app_font(13))
            pal = app.palette()
            t = tokens(name)
            pal.setColor(QtGui.QPalette.Window, QtGui.QColor(t["BG"]))
            pal.setColor(QtGui.QPalette.Base, QtGui.QColor(t["CARD"]))
            pal.setColor(QtGui.QPalette.Text, QtGui.QColor(t["TEXT"]))
            pal.setColor(QtGui.QPalette.WindowText, QtGui.QColor(t["TEXT"]))
            pal.setColor(QtGui.QPalette.Highlight, QtGui.QColor(t["ACCENT"]))
            pal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor(t["ON_ACCENT"]))
            app.setPalette(pal)
        if save:
            try:
                app_cfg.write_theme_setting(name)
            except (OSError, ValueError):  # 兜底：非关键失败忽略
                pass
        if widget is not None:
            repolish(widget)
        self.themeChanged.emit(name)
        return name

    def toggle(self, *, save: bool = False) -> str:
        return self.apply("dark" if self._theme == "light" else "light", save=save)
