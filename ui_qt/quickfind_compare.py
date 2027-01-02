# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版）· 独立对比窗 CompareWindow（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `ui_qt/quickfind.py` 的「独立对比窗（Ctrl+P）」整段
（`CompareWindow`）搬到此。由 `QuickFindWindow.open_compare()` 创建并持有。

单向依赖：stdlib + PySide6 + `.theme` + `.widgets`（AppButton / CheckBox）+
`.quickfind_util`（常量 / 几何 / 引用文案）+ `.quickfind_view`（CompareTextEdit /
PageView / render_reading）。不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from . import theme
from .quickfind_util import (
    DEFAULT_COMPARE_GEOMETRY, DEFAULT_COMPARE_SPLIT, MAX_SPLIT_RATIO, MAX_ZOOM,
    MIN_SPLIT_RATIO, MIN_ZOOM, ZOOM_BUCKETS, _format_geometry, _parse_geometry,
    citation_text,
)
from .quickfind_view import CompareTextEdit, PageView, render_reading
from .widgets import AppButton, CheckBox


# =========================================================================
# 独立对比窗（Ctrl+P）：左原文摘录 + 右原页图
# =========================================================================

class CompareWindow(QtWidgets.QMainWindow):
    """「原文 + 原页」并排的独立顶层窗口。

    - 跟随主窗（默认勾）：主窗换一条结果时同步刷新；取消勾选即固定当前这一条。
    - 置顶（默认勾）：压在文书草稿旁边对照。
    - 单实例：由 QuickFindWindow.open_compare() 管理；关闭不影响主窗。
    """

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self.app = app
        self.setWindowTitle("卷见 · 速查对比")
        self._closing = False
        self.hit: Any = None
        self.query = ""
        self.blocks: Optional[List[Dict[str, Any]]] = None
        self.page = 0
        self._photo: Optional[QtGui.QPixmap] = None
        self._split_ratio = self._clamp_split(app.state.get("compare_split", DEFAULT_COMPARE_SPLIT))
        self._sash_adjusting = False
        self._zoom = self._clamp_zoom(app.state.get("compare_zoom", 1.0))
        self._text_zoom_px = self._zoom_px()
        w, h = _parse_geometry(app.state.get("compare_geometry") or DEFAULT_COMPARE_GEOMETRY,
                               (980, 620))
        self.resize(w, h)
        self.setMinimumSize(720, 480)
        self._build()
        self._bind_keys()
        self.apply_topmost(save=False)
        self._show_placeholder()

    # ---------- 构建 ----------
    def _build(self) -> None:
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QtWidgets.QFrame()
        head.setObjectName("TopBar")
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(14, 6, 14, 6)
        hl.setSpacing(6)
        brand = QtWidgets.QLabel("卷见")
        brand.setProperty("role", "h3")
        hl.addWidget(brand)
        sub = QtWidgets.QLabel("· 速查对比")
        sub.setProperty("role", "muted")
        hl.addWidget(sub)
        hl.addStretch(1)
        self.title_label = QtWidgets.QLabel("（还没有选中的命中）")
        self.title_label.setProperty("role", "h3")
        hl.addWidget(self.title_label)
        self.query_label = QtWidgets.QLabel("")
        self.query_label.setObjectName("Pill")
        self.query_label.setProperty("variant", "accent")
        self.query_label.setVisible(False)
        hl.addWidget(self.query_label)
        outer.addWidget(head)

        tool = QtWidgets.QFrame()
        tl = QtWidgets.QHBoxLayout(tool)
        tl.setContentsMargins(14, 5, 14, 5)
        tl.setSpacing(6)
        self.copy_sentence_btn = AppButton("复制这句话", size="small")
        self.copy_sentence_btn.clicked.connect(self.copy_this_sentence)
        tl.addWidget(self.copy_sentence_btn)
        self.copy_citation_btn = AppButton("复制引用", size="small")
        self.copy_citation_btn.clicked.connect(self.copy_citation)
        tl.addWidget(self.copy_citation_btn)
        self.open_pdf_btn = AppButton("在 PDF 阅读器打开本页", size="small")
        self.open_pdf_btn.clicked.connect(self.open_pdf)
        tl.addWidget(self.open_pdf_btn)
        hint = QtWidgets.QLabel("分隔条可拖动 · Ctrl+滚轮缩放 · 放大后可拖拽平移")
        hint.setProperty("role", "muted")
        tl.addWidget(hint)
        tl.addStretch(1)
        self.follow_cb = CheckBox("跟随主窗", bool(self.app.state.get("compare_follow", True)))
        tl.addWidget(self.follow_cb)
        self.topmost_cb = CheckBox("置顶", bool(self.app.state.get("compare_topmost", True)))
        tl.addWidget(self.topmost_cb)
        esc_hint = QtWidgets.QLabel("Esc 关闭")
        esc_hint.setProperty("role", "muted")
        tl.addWidget(esc_hint)
        outer.addWidget(tool)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(4)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        left = QtWidgets.QWidget()
        left.setMinimumWidth(220)
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        t = theme.active_tokens()
        self.text = CompareTextEdit()
        self.text.setStyleSheet("QTextEdit{background:%s;color:%s;}" % (t["CARD"], t["TEXT"]))
        self.text._theme_callback = self._refresh_theme
        self.text.zoomRequested.connect(self._on_wheel_zoom)
        self.text.customContextMenuRequested.connect(self._show_text_menu)
        ll.addWidget(self.text)
        self.splitter.addWidget(left)

        right = QtWidgets.QWidget()
        right.setMinimumWidth(260)
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(12, 8, 12, 10)
        rl.setSpacing(6)
        rhead = QtWidgets.QHBoxLayout()
        rhead.setSpacing(4)
        self.page_title_label = QtWidgets.QLabel("原页")
        self.page_title_label.setProperty("role", "h3")
        rhead.addWidget(self.page_title_label)
        self.page_pos_label = QtWidgets.QLabel("")
        self.page_pos_label.setProperty("role", "muted")
        rhead.addWidget(self.page_pos_label)
        rhead.addStretch(1)
        self.fit_btn = AppButton("适应", size="small", variant="subtle")
        self.fit_btn.clicked.connect(self.zoom_fit)
        rhead.addWidget(self.fit_btn)
        self.zoom_out_btn = AppButton("−", size="small", variant="subtle")
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        rhead.addWidget(self.zoom_out_btn)
        self.zoom_label = QtWidgets.QLabel(self._zoom_text())
        self.zoom_label.setProperty("role", "mono")
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(QtCore.Qt.AlignCenter)
        rhead.addWidget(self.zoom_label)
        self.zoom_in_btn = AppButton("＋", size="small", variant="subtle")
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        rhead.addWidget(self.zoom_in_btn)
        rl.addLayout(rhead)

        self.page_view = PageView()
        self.page_view.zoomRequested.connect(self._on_wheel_zoom)
        rl.addWidget(self.page_view, 1)

        self.caption_label = QtWidgets.QLabel("")
        self.caption_label.setProperty("role", "muted")
        self.caption_label.setWordWrap(True)
        self.caption_label.setMinimumHeight(30)
        rl.addWidget(self.caption_label)

        nav = QtWidgets.QHBoxLayout()
        self.prev_btn = AppButton("← 上一页", size="small", variant="subtle")
        self.prev_btn.clicked.connect(lambda: self.flip_page(-1))
        nav.addWidget(self.prev_btn)
        nav.addStretch(1)
        self.next_btn = AppButton("下一页 →", size="small", variant="subtle")
        self.next_btn.clicked.connect(lambda: self.flip_page(1))
        nav.addWidget(self.next_btn)
        rl.addLayout(nav)
        self.splitter.addWidget(right)

        self.splitter.setStretchFactor(0, 45)
        self.splitter.setStretchFactor(1, 55)
        outer.addWidget(self.splitter, 1)

        self.follow_cb.toggled.connect(lambda _c: self._on_follow_change())
        self.topmost_cb.toggled.connect(lambda _c: self.apply_topmost())

    def _bind_keys(self) -> None:
        def add(key: str, handler: Any) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(handler)

        add("Esc", self.close)
        add("Ctrl+=", self.zoom_in)
        add("Ctrl++", self.zoom_in)
        add("Ctrl+-", self.zoom_out)
        add("Ctrl+0", self.zoom_fit)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._apply_split_ratio)

    def _refresh_theme(self) -> None:
        """主题切换：左栏文字框底色与命中高亮按新 token 重排（QTextEdit 字符格式不跟 QSS）。"""
        if getattr(self, "_theme_refreshing", False):
            return
        self._theme_refreshing = True
        try:
            t = theme.active_tokens()
            self.text.setStyleSheet("QTextEdit{background:%s;color:%s;}" % (t["CARD"], t["TEXT"]))
            if self.blocks:
                render_reading(self.text, self.blocks, self.query)
            self.page_view.refresh_theme()
        except Exception:  # 兜底：刷新/绘制失败不阻断响应
            pass
        finally:
            self._theme_refreshing = False

    # ---------- 分栏比例 ----------
    @staticmethod
    def _clamp_split(value: Any) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = DEFAULT_COMPARE_SPLIT
        return min(MAX_SPLIT_RATIO, max(MIN_SPLIT_RATIO, v))

    @staticmethod
    def _clamp_zoom(value: Any) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 1.0
        return min(MAX_ZOOM, max(MIN_ZOOM, v))

    def _apply_split_ratio(self) -> None:
        try:
            w = int(self.splitter.width())
            if w <= 120:
                return
            left = max(80, min(w - 100, int(round(w * self._split_ratio))))
            self._sash_adjusting = True
            try:
                self.splitter.setSizes([left, w - left])
            finally:
                self._sash_adjusting = False
        except Exception:  # 兜底：异常降级，继续后续流程
            self._sash_adjusting = False

    def _on_splitter_moved(self, *_a) -> None:
        if self._sash_adjusting or self._closing:
            return
        try:
            w = int(self.splitter.width())
            sizes = self.splitter.sizes()
            if w <= 120 or len(sizes) < 2:
                return
            ratio = self._clamp_split(sizes[0] / float(w))
            if abs(ratio - self._split_ratio) > 0.004:
                self._split_ratio = ratio
                self.app.state["compare_split"] = round(ratio, 4)
                self.app._schedule_save_state()
        except Exception:  # 兜底：非关键失败忽略
            pass

    def set_split_ratio(self, ratio: float, save: bool = True) -> float:
        """设置左右比例（左侧宽度占比，0.28~0.72）；save=True 时写回状态文件。"""
        self._split_ratio = self._clamp_split(ratio)
        self._apply_split_ratio()
        if save:
            self.app.state["compare_split"] = round(self._split_ratio, 4)
            self.app._save_state()
        return self._split_ratio

    # ---------- 整体缩放（左文 + 右原页同步） ----------
    def _zoom_text(self) -> str:
        return "%d%%" % int(round(self._zoom * 100))

    def _zoom_px(self) -> int:
        return max(9, min(34, int(round(13 * self._zoom))))

    def _apply_text_zoom(self) -> None:
        self._text_zoom_px = self._zoom_px()
        try:
            self.text.setFont(theme.app_font(self._text_zoom_px))
        except Exception:  # 兜底：非关键失败忽略
            pass

    def set_zoom(self, zoom: float, save: bool = True) -> float:
        """设置整个对比窗内容缩放（左文+右原页）；1.0 = 适应窗口，范围 0.75–3.0。"""
        new = self._clamp_zoom(zoom)
        if abs(new - self._zoom) < 1e-6:
            self.zoom_label.setText(self._zoom_text())
            return self._zoom
        anchor = self.page_view.view_anchor()
        self._zoom = new
        self.zoom_label.setText(self._zoom_text())
        self._apply_text_zoom()
        if self.hit is not None:
            self.show_page(self.page, keep_view=True, anchor=anchor)
        else:
            self.page_view.set_zoom(self._zoom)
        if save:
            self.app.state["compare_zoom"] = round(self._zoom, 3)
            self.app._save_state()
        return self._zoom

    def _step_zoom(self, direction: int) -> float:
        buckets = list(ZOOM_BUCKETS)
        cur = min(buckets, key=lambda b: abs(b - self._zoom))
        idx = buckets.index(cur)
        ni = max(0, min(len(buckets) - 1, idx + direction))
        if ni == idx and abs(cur - self._zoom) < 1e-6:
            return self._zoom
        return self.set_zoom(buckets[ni])

    def zoom_in(self) -> float:
        return self._step_zoom(1)

    def zoom_out(self) -> float:
        return self._step_zoom(-1)

    def zoom_fit(self) -> float:
        return self.set_zoom(1.0)

    def _on_wheel_zoom(self, direction: int) -> None:
        if direction > 0:
            self.zoom_in()
        elif direction < 0:
            self.zoom_out()

    # ---------- 勾选 ----------
    def _on_follow_change(self) -> None:
        self.app.state["compare_follow"] = bool(self.follow_cb.isChecked())
        self.app._save_state()

    def apply_topmost(self, save: bool = True) -> None:
        want = bool(self.topmost_cb.isChecked())
        try:
            was_visible = self.isVisible()
            self.setWindowFlag(QtCore.Qt.WindowStaysOnTopHint, want)
            if was_visible:
                self.show()
        except Exception:  # 兜底：非关键失败忽略
            pass
        if save:
            self.app.state["compare_topmost"] = want
            self.app._save_state()

    # ---------- 显示 ----------
    def _show_placeholder(self) -> None:
        self.page_view.show_placeholder("（还没有选中的命中）")

    def show_hit(self, hit: Any, query: str, blocks: Optional[List[Dict[str, Any]]]) -> None:
        self.hit = hit
        self.query = query or ""
        self.blocks = blocks
        doc = self.app._doc_by_id(hit.doc_id)
        name = (doc or {}).get("title") or getattr(hit, "doc_name", "") or getattr(hit, "doc_title", "")
        if hit.page == hit.page_end:
            ptxt = "第 %d 页" % hit.page
        else:
            ptxt = "第 %d-%d 页" % (hit.page, hit.page_end)
        self.title_label.setText("《%s》 %s" % (name, ptxt))
        self.query_label.setText(("“%s”" % self.query) if self.query else "")
        self.query_label.setVisible(bool(self.query))
        render_reading(self.text, blocks, self.query)
        if self.hit is not None:
            self.show_page(hit.page)

    def show_page(self, page: int, keep_view: bool = False,
                  anchor: Tuple[float, float] = (0.5, 0.5)) -> None:
        hit = self.hit
        if hit is None:
            return
        doc = self.app._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or hit.page or 1)
        page = max(1, min(int(page), pages))
        self.page = page
        self.page_title_label.setText("原页 · 第 %d 页" % page)
        self.page_pos_label.setText("第 %d / %d 页" % (page, pages))
        if not keep_view:
            self.page_view.show_loading("正在载入原页，请稍候…")
        try:
            pdf = self.app._pdf_path(hit.doc_id)
            img, boxes, why, note = self.app.page_view_data(hit, self.query, page)
        except Exception:  # 兜底：异常降级，继续后续流程
            pdf, img, boxes, why, note = None, None, [], "none", "原页渲染失败"
        if img is None:
            self._photo = None
            self.page_view.show_empty("（无原页图）")
        else:
            try:
                self.page_view.show_image(img, boxes, zoom=self._zoom,
                                          keep_anchor=anchor if keep_view else None)
                self._photo = self.page_view._photo
            except Exception:  # 兜底：异常降级，继续后续流程
                self._photo = None
                self.page_view.show_empty("（原页图显示失败）")
        self.caption_label.setText(self.app.page_caption_text(pdf, boxes, why, note))

    def flip_page(self, delta: int) -> None:
        if self.hit is None:
            return
        doc = self.app._doc_by_id(self.hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(self.hit.page_end or 1)
        self.show_page(max(1, min(self.page + delta, pages)))

    # ---------- 复制 / 打开 ----------
    def build_text_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.addAction("复制选中", lambda: self.app.copy_selection(self.text))
        menu.addAction("复制这句话", self.copy_this_sentence)
        menu.addAction("复制引用", self.copy_citation)
        return menu

    def _show_text_menu(self, pos: QtCore.QPoint) -> None:
        menu = self.build_text_menu()
        try:
            menu.exec(self.text.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def copy_this_sentence(self) -> None:
        if self.hit is None:
            self.app._set_status("对比窗还没有内容：先在主窗选一条结果")
            return
        self.app._set_clipboard(self.hit.text, "已复制这句话（%d 字）· 对比窗" % len(self.hit.text))

    def copy_citation(self) -> None:
        if self.hit is None:
            self.app._set_status("对比窗还没有内容：先在主窗选一条结果")
            return
        text = citation_text(self.hit, self.app._doc_by_id(self.hit.doc_id))
        self.app._set_clipboard(text, "已复制引用：" + text + " · 对比窗")

    def open_pdf(self) -> None:
        if self.hit is None:
            return
        self.app.open_pdf_reader(self.hit, self.page or self.hit.page)

    # ---------- 关闭 ----------
    def _handle_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        geo = _format_geometry(self)
        if geo:
            self.app.state["compare_geometry"] = geo
        if self.app.compare is self:
            self.app.compare = None
        try:
            self.app._save_state()
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            pass

    def close(self) -> bool:
        self._handle_close()
        return super().close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._handle_close()
        event.accept()
