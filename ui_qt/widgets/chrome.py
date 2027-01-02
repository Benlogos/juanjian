# -*- coding: utf-8 -*-
"""主窗骨架组件：Sidebar / TopBar / StatusBar（Phase 3 主窗拼装用）。"""
from __future__ import annotations

from typing import Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import icons, theme
from .buttons import AppButton

BRAND_LOGO_PX = 28      # 侧栏品牌标逻辑尺寸（像素）


def apply_brand_pixmap(label: QtWidgets.QLabel, logical: int = BRAND_LOGO_PX) -> bool:
    """把真正的应用图标（仓库根 juanjian.ico）贴到 label 上。

    2026-12-30 维护者反馈应用内标志还是旧的「强调色方块 + 卷」占位：那是 QLabel 文字
    画的，不读 juanjian.ico。这里改为直接取 QIcon(APP_ICON) 的位图（2x 采样保清晰）；
    图标文件缺失时返回 False，调用方退回文字占位。
    """
    try:
        from ..app import APP_ICON
        icon = QtGui.QIcon(APP_ICON)
        if not icon.isNull():
            pm = icon.pixmap(QtCore.QSize(logical * 2, logical * 2))
            if not pm.isNull():
                pm.setDevicePixelRatio(2.0)
                label.setPixmap(pm)
                label.setAlignment(QtCore.Qt.AlignCenter)
                return True
    except Exception:  # 兜底：非关键失败忽略
        pass
    return False


class Sidebar(QtWidgets.QFrame):
    itemClicked = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(216)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 14, 12, 12)
        root.setSpacing(4)
        brand = QtWidgets.QHBoxLayout()
        brand.setSpacing(8)
        logo = QtWidgets.QLabel()
        logo.setAlignment(QtCore.Qt.AlignCenter)
        logo.setFixedSize(BRAND_LOGO_PX, BRAND_LOGO_PX)
        logo.setAccessibleName("卷见标志")
        self._logo = logo
        self._logo_pixmap = apply_brand_pixmap(logo, BRAND_LOGO_PX)
        if not self._logo_pixmap:
            logo.setText("卷")
        self._theme_busy = False
        self.refresh_theme()
        brand.addWidget(logo)
        name_col = QtWidgets.QVBoxLayout()
        name_col.setSpacing(0)
        name = QtWidgets.QLabel("卷见")
        name.setProperty("role", "h3")
        # 副标题显示版本号（维护者 2026-12-30：删掉「本地 · 离线」，换成版本）
        try:
            import version as _app_version
            _tag_text = str(getattr(_app_version, "__version__", "") or "")
        except ImportError:  # 兜底：异常降级，继续后续流程
            _tag_text = ""
        tag = QtWidgets.QLabel(_tag_text)
        tag.setObjectName("BrandVersion")
        tag.setProperty("role", "muted")
        name_col.addWidget(name)
        name_col.addWidget(tag)
        self.brand_tag = tag
        brand.addLayout(name_col, 1)
        root.addLayout(brand)
        root.addSpacing(12)
        self._buttons: Dict[str, AppButton] = {}
        self._icon_names: Dict[str, str] = {}
        self._section_labels: List[QtWidgets.QLabel] = []
        self._root = root
        self._nav_layout = QtWidgets.QVBoxLayout()
        self._nav_layout.setSpacing(2)
        root.addLayout(self._nav_layout)
        root.addStretch(1)
        self.footer_layout = QtWidgets.QVBoxLayout()
        self.footer_layout.setSpacing(2)
        root.addLayout(self.footer_layout)
        self.offline = QtWidgets.QLabel("本机离线运行 · 数据不出本机")
        self.offline.setProperty("role", "muted")
        self.offline.setWordWrap(True)
        root.addWidget(self.offline)

    def add_section(self, text: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(text)
        lab.setProperty("role", "field")
        lab.setContentsMargins(4, 10, 0, 2)
        self._nav_layout.addWidget(lab)
        self._section_labels.append(lab)
        return lab

    def add_footer_section(self, text: str) -> QtWidgets.QLabel:
        """底部区（footer）的分组标题：与 footer 项一起贴着侧栏底部，不再悬在导航区尾部。"""
        lab = QtWidgets.QLabel(text)
        lab.setProperty("role", "field")
        lab.setContentsMargins(4, 8, 0, 2)
        footer_lab = getattr(self, "footer_layout", None)
        if footer_lab is not None:
            footer_lab.addWidget(lab)
        else:                       # 极端兜底：footer_layout 还没建
            self._nav_layout.addWidget(lab)
        self._section_labels.append(lab)
        return lab

    def add_item(self, key: str, text: str, icon_name: Optional[str] = None,
                 *, footer: bool = False) -> AppButton:
        btn = AppButton(text, variant="ghost")
        btn.setObjectName("NavItem")
        btn.setProperty("variant", "default")
        btn.setProperty("btnSize", "medium")
        if icon_name:
            t = theme.active_tokens()
            btn.setIcon(icons.icon(icon_name, t["MUTED"], 16))
            self._icon_names[key] = icon_name
        btn.setCheckable(False)
        btn.clicked.connect(lambda _=False, k=key: self.itemClicked.emit(k))
        (self.footer_layout if footer else self._nav_layout).addWidget(btn)
        self._buttons[key] = btn
        return btn

    def set_active(self, key: str) -> None:
        for k, btn in self._buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            theme.repolish(btn)

    def refresh_theme(self) -> None:
        """主题切换：文字占位标时重刷内联配色；真图标（白底黑字自带底）不随主题着色。"""
        if getattr(self, "_logo_pixmap", False):
            return
        t = theme.active_tokens()
        try:
            self._logo.setStyleSheet(
                "QLabel{background:%s;color:%s;border-radius:6px;font-weight:700;font-size:12px;}"
                % (t["ACCENT"], t["ON_ACCENT"]))
        except (RuntimeError, AttributeError):  # 兜底：刷新/绘制失败不阻断响应
            pass

    def changeEvent(self, event) -> None:
        if (event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange)
                and not getattr(self, "_theme_busy", False)):
            self._theme_busy = True
            try:
                self.refresh_theme()
            finally:
                self._theme_busy = False
        super().changeEvent(event)

    def refresh_icons(self, color: Optional[str] = None) -> None:
        self.refresh_theme()
        c = color or theme.active_tokens()["MUTED"]
        for key, name in self._icon_names.items():
            btn = self._buttons.get(key)
            if btn is not None:
                btn.setIcon(icons.icon(name, c, 16))

    def active_key(self) -> str:
        for k, btn in self._buttons.items():
            if btn.property("active") == "true":
                return k
        return ""


class TopBar(QtWidgets.QFrame):
    searchClicked = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(48)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(16, 0, 12, 0)
        row.setSpacing(10)
        self.crumb = QtWidgets.QLabel("工作台")
        self.crumb.setProperty("role", "h3")
        row.addWidget(self.crumb)
        self.doc_label = QtWidgets.QLabel("")
        self.doc_label.setProperty("role", "muted")
        row.addWidget(self.doc_label)
        row.addStretch(1)
        self.search_btn = AppButton("搜索命令  Ctrl K", variant="subtle", size="small",
                                    icon_name="search", icon_color=theme.active_tokens()["MUTED"])
        self.search_btn.clicked.connect(self.searchClicked.emit)
        row.addWidget(self.search_btn)
        self.theme_btn = AppButton("主题", variant="ghost", size="small")
        row.addWidget(self.theme_btn)
        self.menu_btn = AppButton("菜单", variant="ghost", size="small")
        self.menu_btn.setToolTip("关闭行为 / 输出目录 / 隐私与缓存 / 快捷键 / 关于 / 退出")
        row.addWidget(self.menu_btn)

    def set_crumb(self, text: str, doc: str = "") -> None:
        self.crumb.setText(text)
        self.doc_label.setText(doc)


class StatusBar(QtWidgets.QFrame):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("StatusBar")
        self.setFixedHeight(26)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        self.left = QtWidgets.QLabel("就绪")
        self.left.setProperty("role", "muted")
        self.right = QtWidgets.QLabel("")
        self.right.setProperty("role", "muted")
        row.addWidget(self.left)
        row.addStretch(1)
        self.right_widgets = QtWidgets.QHBoxLayout()
        self.right_widgets.setSpacing(8)
        row.addLayout(self.right_widgets)
        row.addWidget(self.right)

    def set_left(self, text: str) -> None:
        self.left.setText(text)

    def set_right(self, text: str) -> None:
        self.right.setText(text)

    def add_right(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self.right_widgets.addWidget(widget)
        return widget
