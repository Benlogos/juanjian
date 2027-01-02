# -*- coding: utf-8 -*-
"""卷宗速查主窗（壳层混入）：状态文件 / 三栏构建 / 比例 / 键盘·主题 / 消息循环·关闭（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ② Batch 20，2027-01-01）：原 `QuickFindWindow` 的
「状态文件」「构建（三栏）」「主界面三栏比例」「键盘 / 主题 / 拖放」「消息循环 / 关闭」 几段方法（29 个）逐字搬到此，
由 `QuickFindWindow` 继承（`QuickFindWindowShellMixin`）；方法只经 `self.*` 访问实例状态，
零参 `super()` 沿 `QuickFindWindow` 的 MRO 解析。

单向依赖：stdlib / PySide6 / 核心引擎 quickfind（别名 qf）/ 本包已有原子模块；
不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

import log_files
import quickfind as qf
import secure_store

from . import theme
from .widgets import AppButton, Card, Input
from .quickfind_util import (
    DEFAULT_COMPARE_GEOMETRY, DEFAULT_COMPARE_SPLIT, DEFAULT_GEOMETRY, DEFAULT_MAIN_SPLIT,
    KIND_FILTERS, MAX_SPLIT_RATIO, MAX_ZOOM, MIN_MAIN_RATIOS, MIN_SPLIT_RATIO, MIN_ZOOM,
    SORT_OPTS, _format_geometry,
)
from .quickfind_view import ClickableFrame, PageView, ReadingTextEdit, render_reading

class QuickFindWindowShellMixin:
    """卷宗速查主窗的壳层混入：状态 / 构建 / 比例 / 键盘 / 关闭（自 QuickFindWindow 拆出）。"""

    # ------------------------------------------------------------ 状态文件
    def _load_state(self) -> Dict[str, Any]:
        st: Dict[str, Any] = {"recent_roots": [], "geometry": DEFAULT_GEOMETRY,
                              "compare_geometry": DEFAULT_COMPARE_GEOMETRY,
                              "compare_split": DEFAULT_COMPARE_SPLIT,
                              "compare_zoom": 1.0,
                              "compare_follow": True, "compare_topmost": True,
                              "main_split": list(DEFAULT_MAIN_SPLIT)}
        if self.state_path and os.path.isfile(self.state_path):
            try:
                # 状态含案卷目录（recent_roots）：走 secure_store 透明加密/兼容旧明文
                data = secure_store.read_json(self.state_path, None)
                if isinstance(data, dict):
                    st["recent_roots"] = [str(r) for r in (data.get("recent_roots") or [])
                                          if isinstance(r, str)][:5]
                    for key in ("geometry", "compare_geometry"):
                        val = data.get(key)
                        if isinstance(val, str) and "x" in val and len(val) < 40:
                            st[key] = val
                    for key in ("compare_follow", "compare_topmost"):
                        if isinstance(data.get(key), bool):
                            st[key] = data[key]
                    split = data.get("compare_split")
                    if isinstance(split, (int, float)):
                        st["compare_split"] = min(MAX_SPLIT_RATIO, max(MIN_SPLIT_RATIO, float(split)))
                    zoom = data.get("compare_zoom")
                    if isinstance(zoom, (int, float)):
                        st["compare_zoom"] = min(MAX_ZOOM, max(MIN_ZOOM, float(zoom)))
                    ms = data.get("main_split")
                    if isinstance(ms, (list, tuple)) and len(ms) == 3:
                        st["main_split"] = list(self._clamp_main_split(ms))
            except (OSError, ValueError) as exc:  # 兜底：读取失败回落默认布局，但留痕（P3-5）
                log_files.append_log("gui", "[速查状态] 读取失败，使用默认布局：%r" % (exc,),
                                     stamp=True)
        return st

    def _save_state(self) -> None:
        if not self.state_path:
            return
        if self.compare_alive():
            try:
                c = self.compare
                self.state["compare_follow"] = bool(c.follow_cb.isChecked())
                self.state["compare_topmost"] = bool(c.topmost_cb.isChecked())
                self.state["compare_zoom"] = round(float(c._zoom), 3)
            except (RuntimeError, AttributeError):  # 兜底：保存/写入失败不阻断主流程
                pass
        try:
            secure_store.write_json(self.state_path, self.state, indent=1)
        except (OSError, TypeError, ValueError) as exc:  # 兜底：保存/写入失败不阻断主流程，但留痕（P3-5）
            log_files.append_log("gui", "[速查状态] 保存失败：%r" % (exc,), stamp=True)

    def _schedule_save_state(self, delay_ms: int = 250) -> None:
        """拖动分栏时每次 move 不立刻写 DPAPI 文件：防抖到停手后再落盘。"""
        timer = getattr(self, "_save_state_timer", None)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._save_state)
            self._save_state_timer = timer
        try:
            timer.start(int(delay_ms))
        except (TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
            self._save_state()

    # ------------------------------------------------------------ 构建
    def _build(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._build_topbar(outer)
        self.stack = QtWidgets.QStackedWidget()
        outer.addWidget(self.stack, 1)
        self._build_empty()
        self._build_main()
        self.stack.addWidget(self.empty_frame)
        self.stack.addWidget(self.main_frame)
        self._build_statusbar(outer)
        self._show_empty()
        self._refresh_recent()
        self._sync_root_combo()
        self._refresh_lib_label()

    def _build_topbar(self, outer: QtWidgets.QVBoxLayout) -> None:
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("TopBar")
        wl = QtWidgets.QVBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        bar = QtWidgets.QHBoxLayout()
        bar.setContentsMargins(12, 6, 12, 6)
        bar.setSpacing(8)
        t = theme.active_tokens()
        mark = QtWidgets.QLabel("速")
        mark.setAlignment(QtCore.Qt.AlignCenter)
        mark.setFixedSize(22, 22)
        mark.setStyleSheet("background:%s;color:%s;border-radius:4px;font-weight:700;font-size:12px;"
                           % (t["ACCENT"], t["ON_ACCENT"]))
        bar.addWidget(mark)
        title = QtWidgets.QLabel("卷宗速查")
        title.setProperty("role", "h2")
        bar.addWidget(title)
        sub = QtWidgets.QLabel("原话 / 页码 / 原页框选")
        sub.setProperty("role", "muted")
        bar.addWidget(sub)
        bar.addStretch(1)
        self.lib_label = QtWidgets.QLabel("未打开卷宗")
        self.lib_label.setProperty("role", "mono")
        bar.addWidget(self.lib_label)
        wl.addLayout(bar)

        tool = QtWidgets.QHBoxLayout()
        tool.setContentsMargins(12, 5, 12, 6)
        tool.setSpacing(6)
        lab = QtWidgets.QLabel("卷宗")
        lab.setProperty("role", "muted")
        tool.addWidget(lab)
        self.root_combo = QtWidgets.QComboBox()
        self.root_combo.setMinimumWidth(200)
        self.root_combo.setMaximumWidth(260)
        self.root_combo.activated.connect(lambda _i: self._on_pick_recent())
        tool.addWidget(self.root_combo)
        self.open_folder_btn = AppButton("打开文件夹…", size="small", variant="primary")
        self.open_folder_btn.clicked.connect(self.on_open_folder)
        tool.addWidget(self.open_folder_btn)
        self.open_pdf_btn = AppButton("打开 PDF…", size="small")
        self.open_pdf_btn.clicked.connect(self.on_open_pdf)
        tool.addWidget(self.open_pdf_btn)
        self.refresh_btn = AppButton("刷新", size="small")
        self.refresh_btn.clicked.connect(self.on_refresh)
        tool.addWidget(self.refresh_btn)
        tool.addStretch(1)
        wl.addLayout(tool)
        outer.addWidget(wrap)

    def _build_statusbar(self, outer: QtWidgets.QVBoxLayout) -> None:
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("StatusBar")
        sl = QtWidgets.QHBoxLayout(wrap)
        sl.setContentsMargins(12, 4, 12, 4)
        sl.setSpacing(8)
        self.status_label = QtWidgets.QLabel("就绪 · 把 PDF 或案卷文件夹拖进窗口，或点「打开文件夹」")
        self.status_label.setProperty("role", "muted")
        sl.addWidget(self.status_label, 1)
        hint = QtWidgets.QLabel("Enter 搜索 · ↑↓ 选结果 · ←→ 翻原页 · Ctrl+P 对比窗")
        hint.setProperty("role", "muted")
        sl.addWidget(hint)
        outer.addWidget(wrap)

    def _build_empty(self) -> None:
        self.empty_frame = QtWidgets.QWidget()
        el = QtWidgets.QVBoxLayout(self.empty_frame)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(12)
        el.addStretch(1)
        card = Card("", "", pad=28, spacing=8)
        card.setMaximumWidth(680)
        card_wrap = QtWidgets.QHBoxLayout()
        card_wrap.addStretch(1)
        card_wrap.addWidget(card)
        card_wrap.addStretch(1)
        el.addLayout(card_wrap)
        mark = QtWidgets.QLabel("速")
        mark.setAlignment(QtCore.Qt.AlignCenter)
        mark.setFixedSize(44, 40)
        t = theme.active_tokens()
        mark.setStyleSheet("background:%s;color:%s;border-radius:8px;font-size:22px;font-weight:700;"
                           % (t["ACCENT_SOFT"], t["ACCENT"]))
        card.body.addWidget(mark, 0, QtCore.Qt.AlignHCenter)
        title = QtWidgets.QLabel("把 PDF 或整个案卷文件夹拖到这里")
        title.setProperty("role", "h1")
        title.setAlignment(QtCore.Qt.AlignCenter)
        card.add(title)
        desc = QtWidgets.QLabel(
            "扫描件没有文字层也能搜。首次会把卷宗识别成文字并建本地索引（约 0.7 秒/页），"
            "之后再打开秒开；索引与页面缓存只存在本机本案目录，不联网。")
        desc.setProperty("role", "secondary")
        desc.setAlignment(QtCore.Qt.AlignCenter)
        desc.setWordWrap(True)
        card.add(desc)
        btns = QtWidgets.QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        b1 = AppButton("打开文件夹…", variant="primary")
        b1.clicked.connect(self.on_open_folder)
        btns.addWidget(b1)
        b2 = AppButton("打开 PDF…")
        b2.clicked.connect(self.on_open_pdf)
        btns.addWidget(b2)
        btns.addStretch(1)
        card.body.addLayout(btns)
        hint = QtWidgets.QLabel("拖入窗口也可以 · 索引存在案卷目录的「速查」文件夹")
        hint.setProperty("role", "muted")
        hint.setAlignment(QtCore.Qt.AlignCenter)
        card.add(hint)
        self.recent_frame = QtWidgets.QWidget()
        self.recent_layout = QtWidgets.QVBoxLayout(self.recent_frame)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(4)
        recent_wrap = QtWidgets.QHBoxLayout()
        recent_wrap.addStretch(1)
        recent_wrap.addWidget(self.recent_frame)
        recent_wrap.addStretch(1)
        self.recent_frame.setMinimumWidth(560)
        el.addLayout(recent_wrap)
        el.addStretch(2)

    def _refresh_recent(self) -> None:
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                # 与 _clear_layout 同理：先 hide 再摘父，避免空态已切走时旧行
                # 变成「没被显式隐藏」的顶层小窗弹出来
                try:
                    w.hide()
                except (RuntimeError, AttributeError):  # 兜底：刷新/绘制失败不阻断响应
                    pass
                w.setParent(None)
                w.deleteLater()
        roots = self.state.get("recent_roots", [])
        if not roots:
            return
        cap = QtWidgets.QLabel("最近打开的卷宗")
        cap.setProperty("role", "muted")
        self.recent_layout.addWidget(cap)
        for root in roots:
            row = ClickableFrame()
            row.setObjectName("Card")
            row.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            hl = QtWidgets.QHBoxLayout(row)
            hl.setContentsMargins(10, 6, 10, 6)
            hl.setSpacing(8)
            t = theme.active_tokens()
            icon = QtWidgets.QLabel("卷")
            icon.setAlignment(QtCore.Qt.AlignCenter)
            icon.setFixedSize(20, 20)
            icon.setStyleSheet("background:%s;color:%s;border-radius:4px;font-size:11px;font-weight:700;"
                               % (t["ACCENT_SOFT"], t["ACCENT"]))
            hl.addWidget(icon)
            name = QtWidgets.QLabel(os.path.basename(root.rstrip("\\/")) or root)
            name.setProperty("role", "h3")
            hl.addWidget(name)
            hl.addStretch(1)
            indexed = os.path.isfile(os.path.join(root, "速查", qf.INDEX_FILE_NAME))
            st = QtWidgets.QLabel("已索引" if indexed else "未索引")
            st.setProperty("role", "mono")
            hl.addWidget(st)
            for w in (icon, name, st):
                w.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            row.clicked.connect(lambda r=root: self.open_library(r))
            self.recent_layout.addWidget(row)

    def _show_empty(self) -> None:
        self.stack.setCurrentWidget(self.empty_frame)

    def _build_main(self) -> None:
        self.main_frame = QtWidgets.QWidget()
        ml = QtWidgets.QVBoxLayout(self.main_frame)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        # 三栏（检索 / 摘录 / 原页）用可拖分隔条：默认 文字:原页 = 1:1，三条框体
        # 之间的分隔条都能拖（旧 Tk 版能手动调，Qt 版之前左右写死 304px、
        # 中间文字区吃掉剩余宽度 → 纯文字框太大）。
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.main_splitter.setObjectName("MainSplitter")
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.splitterMoved.connect(self._on_main_splitter_moved)
        ml.addWidget(self.main_splitter, 1)
        self._build_main_left()
        self._build_main_mid()
        self._build_main_right()

    def _build_main_left(self) -> None:
        # ---- 左：检索
        left = QtWidgets.QWidget()
        left.setMinimumWidth(220)
        left.setMaximumWidth(520)
        left.setObjectName("Sidebar")
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(6)
        srow = QtWidgets.QHBoxLayout()
        srow.setSpacing(6)
        self.query_input = Input("输入原话、人名、金额、卡号…")
        self.query_input.returnPressed.connect(lambda: self.run_search())
        self.query_input.installEventFilter(self)
        srow.addWidget(self.query_input, 1)
        self.search_btn = AppButton("搜索", variant="primary", size="small")
        self.search_btn.clicked.connect(lambda: self.run_search())
        srow.addWidget(self.search_btn)
        ll.addLayout(srow)

        frow = QtWidgets.QHBoxLayout()
        frow.setSpacing(4)
        self.doc_combo = QtWidgets.QComboBox()
        self.doc_combo.addItem("全部卷")
        self.doc_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.doc_combo, 1)
        self.kind_combo = QtWidgets.QComboBox()
        self.kind_combo.addItems([k for k, _ in KIND_FILTERS])
        self.kind_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.kind_combo)
        self.sort_combo = QtWidgets.QComboBox()
        self.sort_combo.addItems([s for s, _ in SORT_OPTS])
        self.sort_combo.currentIndexChanged.connect(self._on_filter_change)
        frow.addWidget(self.sort_combo)
        ll.addLayout(frow)

        self.meta_label = QtWidgets.QLabel("输入原话、人名、金额、卡号…")
        self.meta_label.setProperty("role", "muted")
        self.meta_label.setWordWrap(True)
        ll.addWidget(self.meta_label)

        self.results_scroll = QtWidgets.QScrollArea()
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.results_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.results_inner = QtWidgets.QWidget()
        self.results_layout = QtWidgets.QVBoxLayout(self.results_inner)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(4)
        self.results_layout.setAlignment(QtCore.Qt.AlignTop)
        self.results_scroll.setWidget(self.results_inner)
        ll.addWidget(self.results_scroll, 1)

        self.pager = QtWidgets.QWidget()
        pl = QtWidgets.QHBoxLayout(self.pager)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)
        self.pager_prev = AppButton("‹ 上一页", size="small", variant="subtle")
        self.pager_prev.clicked.connect(lambda: self._turn_page(-1))
        pl.addWidget(self.pager_prev)
        self.pager_label = QtWidgets.QLabel("")
        self.pager_label.setProperty("role", "muted")
        self.pager_label.setAlignment(QtCore.Qt.AlignCenter)
        pl.addWidget(self.pager_label, 1)
        self.pager_next = AppButton("下一页 ›", size="small", variant="subtle")
        self.pager_next.clicked.connect(lambda: self._turn_page(1))
        pl.addWidget(self.pager_next)
        self.pager.setVisible(False)
        ll.addWidget(self.pager)

        self.tip_label = QtWidgets.QLabel(
            "未找到？换更短的词，或删掉一个可能认错的字；数字/金额命中太多时，"
            "再加一个词（日期、金额、姓名）一起搜。")
        self.tip_label.setProperty("role", "muted")
        self.tip_label.setWordWrap(True)
        ll.addWidget(self.tip_label)
        self.main_splitter.addWidget(left)

    # ---- 左：检索
    def _build_main_mid(self) -> None:
        # ---- 中：摘录
        mid = QtWidgets.QWidget()
        mid.setMinimumWidth(320)
        mpad = QtWidgets.QVBoxLayout(mid)
        mpad.setContentsMargins(14, 12, 14, 12)
        mpad.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(6)
        self.where_label = QtWidgets.QLabel("选一条结果，这里显示摘录，右侧显示原页")
        self.where_label.setProperty("role", "h2")
        self.where_label.setWordWrap(True)
        head.addWidget(self.where_label, 1)
        self.source_chip = QtWidgets.QLabel("")
        self.source_chip.setObjectName("Pill")
        self.source_chip.setProperty("variant", "accent")
        self.source_chip.setVisible(False)
        head.addWidget(self.source_chip, 0, QtCore.Qt.AlignTop)
        mpad.addLayout(head)
        self.crumb_label = QtWidgets.QLabel("")
        self.crumb_label.setProperty("role", "muted")
        mpad.addWidget(self.crumb_label)
        self.reading_note = QtWidgets.QLabel("")
        self.reading_note.setProperty("role", "muted")
        self.reading_note.setWordWrap(True)
        mpad.addWidget(self.reading_note)

        # 入库进度卡（有任务时才显示）
        self.job_card = QtWidgets.QFrame()
        self.job_card.setObjectName("Card")
        self.job_card.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self._job_layout = QtWidgets.QVBoxLayout(self.job_card)
        self._job_layout.setContentsMargins(12, 8, 12, 8)
        self._job_layout.setSpacing(6)
        self.job_card.setVisible(False)
        mpad.addWidget(self.job_card)

        self.reading = ReadingTextEdit()
        self._style_reading(editing=False)
        self.reading._theme_callback = self._refresh_theme
        self.reading.customContextMenuRequested.connect(self._show_reading_menu)
        mpad.addWidget(self.reading, 1)

        arow = QtWidgets.QHBoxLayout()
        arow.setSpacing(6)
        self.copy_sentence_btn = AppButton("复制这句话", size="small")
        self.copy_sentence_btn.clicked.connect(self.copy_this_sentence)
        arow.addWidget(self.copy_sentence_btn)
        self.copy_citation_btn = AppButton("复制引用", size="small")
        self.copy_citation_btn.clicked.connect(self.copy_citation)
        arow.addWidget(self.copy_citation_btn)
        self.copy_image_btn = AppButton("复制带框截图", size="small")
        self.copy_image_btn.clicked.connect(self.copy_hit_image)
        arow.addWidget(self.copy_image_btn)
        self.compare_btn = AppButton("⧉ 弹出对比窗", variant="soft", size="small")
        self.compare_btn.clicked.connect(self.open_compare)
        arow.addWidget(self.compare_btn)
        self.edit_btn = AppButton("编辑校正稿", size="small")
        self.edit_btn.clicked.connect(self.toggle_edit_reading)
        arow.addWidget(self.edit_btn)
        self.cancel_edit_btn = AppButton("取消校正", size="small", variant="ghost")
        self.cancel_edit_btn.clicked.connect(self.cancel_edit_reading)
        self.cancel_edit_btn.setVisible(False)
        arow.addWidget(self.cancel_edit_btn)
        arow.addStretch(1)
        self.edit_hint = QtWidgets.QLabel("拖选文字可复制")
        self.edit_hint.setProperty("role", "muted")
        arow.addWidget(self.edit_hint)
        mpad.addLayout(arow)
        self.main_splitter.addWidget(mid)

    # ---- 中：摘录
    def _build_main_right(self) -> None:
        # ---- 右：原页
        right = QtWidgets.QWidget()
        right.setMinimumWidth(280)
        right.setObjectName("Sidebar")
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(12, 12, 12, 12)
        rl.setSpacing(6)
        rhead = QtWidgets.QHBoxLayout()
        rhead.setSpacing(4)
        self.page_title = QtWidgets.QLabel("原页")
        self.page_title.setProperty("role", "h2")
        rhead.addWidget(self.page_title)
        self.page_sub = QtWidgets.QLabel("")
        self.page_sub.setProperty("role", "muted")
        rhead.addStretch(1)
        self.page_fit_btn = AppButton("适应", size="small", variant="subtle")
        self.page_fit_btn.clicked.connect(self.zoom_fit)
        rhead.addWidget(self.page_fit_btn)
        self.page_zoom_in_btn = AppButton("＋", size="small", variant="subtle")
        self.page_zoom_in_btn.clicked.connect(self.zoom_in)
        rhead.addWidget(self.page_zoom_in_btn)
        self.page_zoom_out_btn = AppButton("−", size="small", variant="subtle")
        self.page_zoom_out_btn.clicked.connect(self.zoom_out)
        rhead.addWidget(self.page_zoom_out_btn)
        rl.addLayout(rhead)
        self.page_view = PageView()
        rl.addWidget(self.page_view, 1)
        self.page_caption = QtWidgets.QLabel("")
        self.page_caption.setProperty("role", "muted")
        self.page_caption.setWordWrap(True)
        self.page_caption.setMinimumHeight(32)
        rl.addWidget(self.page_caption)
        nav = QtWidgets.QHBoxLayout()
        nav.setSpacing(4)
        self.page_prev_btn = AppButton("← 上一页", size="small", variant="subtle")
        self.page_prev_btn.clicked.connect(lambda: self.flip_page(-1))
        nav.addWidget(self.page_prev_btn)
        self.page_pos = QtWidgets.QLabel("")
        self.page_pos.setProperty("role", "mono")
        self.page_pos.setAlignment(QtCore.Qt.AlignCenter)
        nav.addWidget(self.page_pos, 1)
        self.page_next_btn = AppButton("下一页 →", size="small", variant="subtle")
        self.page_next_btn.clicked.connect(lambda: self.flip_page(1))
        nav.addWidget(self.page_next_btn)
        rl.addLayout(nav)
        self.open_reader_btn = AppButton("在 PDF 阅读器打开本页", size="small")
        self.open_reader_btn.clicked.connect(self.on_open_pdf_reader)
        rl.addWidget(self.open_reader_btn)
        self.main_splitter.addWidget(right)

    # ---------- 主界面三栏比例（检索 / 摘录 / 原页） ----------
    @staticmethod
    def _clamp_main_split(values: Any) -> Tuple[float, float, float]:
        """把三栏比例规整成「每栏不低于下限、和为 1」；非法值回默认。

        做法：先抬到各自下限，再把「高出下限的部分」按比例缩放到剩余空间
        （保证规整结果仍然 ≥ 下限，不会因为归一化把某栏又压到下限以下）。
        """
        try:
            vals = [float(v) for v in (values or ())]
        except (TypeError, ValueError):
            vals = []
        if len(vals) != 3 or any(v <= 0 for v in vals) or sum(vals) <= 0:
            vals = list(DEFAULT_MAIN_SPLIT)
        vals = [max(MIN_MAIN_RATIOS[i], v) for i, v in enumerate(vals)]
        # 只是取整误差（和≈1 且都不低于下限）就原样保留：反复夹紧/归一化会让
        # 保存的 [0.2, 0.5515, 0.2486] 读回来变成另一串小数，比对不上。
        if abs(sum(vals) - 1.0) <= 0.01:
            return (vals[0], vals[1], vals[2])
        slack = [vals[i] - MIN_MAIN_RATIOS[i] for i in range(3)]
        over = sum(slack)
        if over > 1e-12:
            room = 1.0 - sum(MIN_MAIN_RATIOS)
            vals = [MIN_MAIN_RATIOS[i] + slack[i] * room / over for i in range(3)]
        else:
            vals = list(DEFAULT_MAIN_SPLIT)
        return (vals[0], vals[1], vals[2])

    def _apply_main_split(self) -> None:
        try:
            w = int(self.main_splitter.width())
            if w <= 240:
                return
            sizes = [int(round(w * r)) for r in self._main_split]
            sizes[1] += w - sum(sizes)          # 舍入误差补到中间栏
            self._main_split_adjusting = True
            try:
                self.main_splitter.setSizes(sizes)
            finally:
                self._main_split_adjusting = False
        except (AttributeError, RuntimeError, TypeError, ValueError):  # 兜底：异常降级，继续后续流程
            self._main_split_adjusting = False

    def _on_main_splitter_moved(self, *_a) -> None:
        if getattr(self, "_main_split_adjusting", False) or self._closing:
            return
        try:
            w = int(self.main_splitter.width())
            sizes = self.main_splitter.sizes()
            if w <= 240 or len(sizes) != 3 or sum(sizes) <= 0:
                return
            ratios = self._clamp_main_split([sz / float(w) for sz in sizes])
            if any(abs(a - b) > 0.004 for a, b in zip(ratios, self._main_split, strict=False)):
                self._main_split = ratios
                self.state["main_split"] = [round(r, 4) for r in ratios]
                self._schedule_save_state()
        except (AttributeError, RuntimeError, TypeError, ValueError):  # 兜底：非关键失败忽略
            pass

    def set_main_split(self, values: Any, save: bool = True) -> Tuple[float, float, float]:
        """设置三栏比例（检索 / 摘录 / 原页，和为 1）；save=True 写回状态文件。"""
        self._main_split = self._clamp_main_split(values)
        self._apply_main_split()
        if save:
            self.state["main_split"] = [round(r, 4) for r in self._main_split]
            self._save_state()
        return self._main_split

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # 窗口第一次显示/再次显示时按保存的比例落三栏宽度（show 之前宽度是 0）
        QtCore.QTimer.singleShot(0, self._apply_main_split)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # 缩放窗口时按比例重排（QTimer 防抖：拖边框时不要每像素 setSizes）
        timer = getattr(self, "_main_split_timer", None)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(60)
            timer.timeout.connect(self._apply_main_split)
            self._main_split_timer = timer
        timer.start()

    def _style_reading(self, *, editing: bool) -> None:
        t = theme.active_tokens()
        border = t["ACCENT"] if editing else t["BORDER"]
        self.reading.setStyleSheet(
            "QTextEdit{background:%s;color:%s;border:1px solid %s;border-radius:6px;}"
            % (t["CARD"], t["TEXT"], border))

    def _refresh_theme(self) -> None:
        """主题切换：文字框底色/边框、命中高亮与结果条目按新 token 重排。"""
        if getattr(self, "_theme_refreshing", False):
            return
        self._theme_refreshing = True
        try:
            self._style_reading(editing=self._edit_mode)
            if not self._edit_mode and self.current_blocks:
                self.reading_matches = render_reading(
                    self.reading, self.current_blocks, self.current_query)
            if self.hits:
                self._render_result_page()
            self.page_view.refresh_theme()
        except Exception:  # 兜底：刷新/绘制失败不阻断响应
            pass
        finally:
            self._theme_refreshing = False

    # ------------------------------------------------------------ 键盘
    def _bind_keys(self) -> None:
        def add(key: str, handler: Any) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts[key] = sc

        add("Ctrl+P", self.open_compare)
        add("Ctrl+O", self.on_open_folder)
        add("Ctrl+Shift+C", self.copy_citation)
        add("F5", self.on_refresh)
        add("F3", lambda: self.find_next(1))
        add("Shift+F3", lambda: self.find_next(-1))
        add("Ctrl+S", self._on_edit_save_key)
        add("Esc", self._on_edit_escape_key)

    def eventFilter(self, obj, event) -> bool:
        if obj is getattr(self, "query_input", None) and event.type() == QtCore.QEvent.KeyPress:
            if event.key() == QtCore.Qt.Key_Down:
                if self.hits:
                    self._move_selection(1)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        focus = QtWidgets.QApplication.focusWidget()
        typing = isinstance(focus, (QtWidgets.QLineEdit, QtWidgets.QComboBox)) or (
            focus is self.reading and self._edit_mode)
        if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up) and not typing and self.hits:
            self._move_selection(1 if key == QtCore.Qt.Key_Down else -1)
            event.accept()
            return
        if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right) and not typing and self.current_hit is not None:
            self.flip_page(-1 if key == QtCore.Qt.Key_Left else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._on_drop_files(paths)
            event.acceptProposedAction()

    # ------------------------------------------------------------ 消息循环 / 关闭
    def _on_poll(self) -> None:
        if self._closing:
            return
        self._drain_queue()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._destroyed:
            event.accept()
            return
        if not getattr(self, "_allow_close", False):
            if self._edit_mode:
                if not self._confirm_leave_edit():
                    event.ignore()
                    return
                self._leave_edit_ui()
        self._closing = True
        # 先取消入库任务并限时等 worker 退出，再关数据库/缓存（避免后台线程写已关闭的库/缓存）
        self._cancel_all_jobs(timeout=5.0)
        self._stop_poll()
        geo = _format_geometry(self)
        if geo and len(geo) < 40:
            self.state["geometry"] = geo
        if self.compare_alive():
            try:
                self.state["compare_split"] = round(
                    self.compare._clamp_split(self.compare._split_ratio), 4)
            except (AttributeError, TypeError, ValueError):  # 兜底：关闭/清理失败不阻断主流程
                pass
        self._save_state()
        if self.compare_alive():
            try:
                self.compare._handle_close()
                self.compare.close()
            except (RuntimeError, AttributeError):  # 兜底：关闭/清理失败不阻断主流程
                pass
        self.compare = None
        self._close_con()
        if self.page_cache is not None:
            try:
                self.page_cache.close()
            except (OSError, RuntimeError, AttributeError):  # 兜底：关闭/清理失败不阻断主流程
                pass
            self.page_cache = None
        self._cleanup()
        event.accept()

    def close(self) -> bool:
        return super().close()
