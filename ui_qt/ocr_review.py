# -*- coding: utf-8 -*-
"""OCR 图文校阅台（Qt 版，UI 重构 Phase 5 第二个迁移的工具窗）。

与旧 Tk 版同口径：
  - 命令行参数 ``--md / --pdf / --store / --outdir / --cache-dir / --layout`` 完全沿用；
  - 业务逻辑全部走 ``ocr_reader`` / ``ocr_review`` / ``ocr_layout`` / ``activity_log``，不重写算法；
  - 编辑自动提交状态机与旧版一致：翻页 / 接受本页 / 接受当前项 / 无法辨认 / 导出 / 关窗
    前统一 commit 正在编辑的段落与表格单元格，未提交改动不丢；
  - 后台线程（质量线索）只投 ``queue.Queue``，主线程 QTimer 轮询；不跨线程碰控件；
  - 视图状态（校阅视图状态.json）/ 收藏页签（校阅收藏页签.json）/ 校阅记录 / 导出产物 /
    操作记录与旧版完全兼容。
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import random
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw
from PySide6 import QtCore, QtGui, QtWidgets

import activity_log as oplog
import fsutil
from ocr_layout import LayoutDocument, bbox_to_pixels
from ocr_reader import (META_LABELS, ReadableDocument, ReadableReviewController,
                        quality_hints_for_page, summarize_quality_hints)
from ocr_review import PdfPageRenderer

from . import theme
from .tool_window_base import ToolWindowBase
from .app import create_application
from .widgets import AppButton, Card, DataTable, Input, ModalDialog

STATUS = {"pending": "待校阅", "accepted": "已接受", "corrected": "已修正", "illegible": "无法辨认"}
STATUS_VARIANTS = {"pending": "warn", "accepted": "accent", "corrected": "success",
                   "illegible": "danger"}


def _ocr_page_lines_for_quality(png_path: str):
    """用随包 PP-OCRv6 对单页原页图做独立行级识别（供质量线索对照用）。

    只在用户点「质量线索（本页）」时调用；模型不可用时由调用方提示，不影响校阅主流程。
    """
    import numpy as np
    from PIL import Image as _PILImage
    import redact_scan as S
    image = _PILImage.open(png_path).convert("RGB")
    rgb = np.asarray(image)
    engine = S._get_engine()
    out = []
    for bbox, text, score in S._ocr_image(engine, rgb):
        out.append({"bbox": list(bbox), "text": text, "score": float(score)})
    return out


def _pil_to_qimage(image: "Image.Image") -> QtGui.QImage:
    rgb = image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QtGui.QImage(data, rgb.width, rgb.height, rgb.width * 3,
                          QtGui.QImage.Format.Format_RGB888)
    return qimage.copy()


# ====================================================================== 小组件
class OcrTextEdit(QtWidgets.QPlainTextEdit):
    """段落 / 伪表格单元格编辑框：获得焦点时通知窗口定位原页 bbox。"""

    focused = QtCore.Signal()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.focused.emit()


class ClickableCard(QtWidgets.QFrame):
    """只读格式提示卡：整卡可点（定位原页 bbox），不提供编辑。键盘也可聚焦+Enter 定位。"""

    clicked = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class ClickableLabel(QtWidgets.QLabel):
    clicked = QtCore.Signal()

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter, QtCore.Qt.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class OcrTableWidget(QtWidgets.QTableWidget):
    """表格网格：固定列宽 130px、可横向滚动；Shift+滚轮左右翻列（一格约一列）。

    单元格由窗口统一用浮动 QLineEdit 内联编辑（Enter 保存 / Esc 取消 / Tab 相邻格），
    本控件自身不开原生编辑，避免「翻页 / 关窗前未提交」的竞态。
    """

    COLUMN_WIDTH = 130
    ROW_HEIGHT = 28

    def __init__(self, rows: int, cols: int,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(rows, cols, parent)
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectItems)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(self.ROW_HEIGHT)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        self.horizontalHeader().setDefaultSectionSize(self.COLUMN_WIDTH)
        self.horizontalHeader().setMinimumSectionSize(40)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)

    def hscroll_by_columns(self, direction: int) -> None:
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() + int(direction) * self.COLUMN_WIDTH)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & QtCore.Qt.ShiftModifier:
            dy = event.angleDelta().y()
            if dy:
                self.hscroll_by_columns(-1 if dy > 0 else 1)
                event.accept()
                return
        super().wheelEvent(event)


# ====================================================================== 导出完成窗
class ExportResultDialog(QtWidgets.QDialog):
    """导出完成：统计 / 抽查结论、校正稿路径、打开所在目录。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], path: str,
                 lines: List[str]) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle("导出完成")
        self.setModal(False)
        self.resize(760, 320)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(8)
        msg = QtWidgets.QLabel("校正稿、校阅记录和报告已导出。")
        msg.setProperty("role", "h3")
        root.addWidget(msg)
        self.lines: List[QtWidgets.QLabel] = []
        for line in lines or []:
            lab = QtWidgets.QLabel(line)
            lab.setProperty("role", "secondary")
            lab.setWordWrap(True)
            root.addWidget(lab)
            self.lines.append(lab)
        cap = QtWidgets.QLabel("校正稿位置：")
        cap.setProperty("role", "field")
        root.addWidget(cap)
        self.path_entry = QtWidgets.QLineEdit(path)
        self.path_entry.setReadOnly(True)
        root.addWidget(self.path_entry)
        root.addStretch(1)
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        self.open_dir_btn = AppButton("打开所在目录", variant="default", size="small")
        foot.addWidget(self.open_dir_btn)
        foot.addStretch(1)
        self.close_btn = AppButton("关闭", variant="ghost", size="small")
        foot.addWidget(self.close_btn)
        root.addLayout(foot)


# ====================================================================== 校阅台主窗
class OcrReviewWindow(ToolWindowBase):
    def __init__(self, controller: ReadableReviewController, renderer: PdfPageRenderer,
                 outdir: str, layout: Optional[LayoutDocument] = None,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.renderer = renderer
        self.outdir = outdir
        self.layout = layout
        self.matches: Dict[str, Any] = layout.align(controller.document) if layout is not None else {}
        self.highlight_rect: Optional[Tuple[int, int, int, int]] = None  # 原页图像素坐标
        self.image_size: Tuple[int, int] = (0, 0)
        self.items: List[Dict[str, Any]] = []
        self.current_page = 1
        self.current_element = ""
        self.editors: Dict[str, OcrTextEdit] = {}
        self.tables: Dict[str, OcrTableWidget] = {}
        self.table_hscrolls: Dict[str, QtWidgets.QScrollBar] = {}
        self._table_rows: Dict[str, List[int]] = {}
        self.photo: Optional[QtGui.QPixmap] = None
        self.export_dialog: Optional[ExportResultDialog] = None
        self.export_result_path = ""
        self.export_path_entry: Optional[QtWidgets.QLineEdit] = None
        self.zoom = 0.8
        self.cell_editor: Optional[QtWidgets.QLineEdit] = None
        self.cell_editor_info: Optional[Dict[str, Any]] = None
        self._sample_ids: Optional[List[str]] = None
        self._sample_total = 0
        self._sample_results: Dict[str, str] = {}
        self.bookmarks: List[int] = []
        self._quality_hints: Dict[int, Dict[str, Any]] = {}
        self._quality_pending = 0
        # 质量线索线程可取消 + 代际（第二轮审查：关窗后 daemon 线程还在渲染写缓存）
        self._quality_cancel = threading.Event()
        self._quality_gen = 0
        self._quality_thread: Optional[threading.Thread] = None
        self._reader_page: Optional[int] = None
        self._refreshing = False
        self._suppress_commit = False
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self._view_state = self._load_view_state()
        if "zoom" in self._view_state:
            self.zoom = float(self._view_state["zoom"])
        saved_page = int(self._view_state.get("page") or 0)
        self.current_page = saved_page if saved_page in controller.document.pages else 1
        self._oplog_baseline = self._decision_sig_map()   # 进入时的决策快照，只记本次新改动
        self._restored_page = saved_page if saved_page in controller.document.pages else 0

        self.setWindowTitle("卷见 OCR 图文校阅台")
        self.resize(1380, 880)
        self.setMinimumSize(1100, 680)
        self._load_bookmarks()
        self._build()
        self._bind_hotkeys()
        self._start_poll()
        self._render_bookmarks()
        if layout is None:
            self._set_status("未找到该 PDF 的解析坐标：校阅照常，仅原页不画定位框")
        else:
            self._set_status("坐标层已载入：%d 页 · %d 个元素可定位"
                             % (len(layout.pages), len(self.matches)))
        self.refresh_items(select_first=not bool(self._restored_page))
        if self._restored_page:
            self.goto_page(self._restored_page)
            self._set_status("已恢复上次位置：第 %d 页 · 缩放 %.1f" % (self.current_page, self.zoom))

    # ------------------------------------------------------------ 构建界面
    def _tool_btn(self, text: str, cmd: Any, *, variant: str = "default") -> AppButton:
        btn = AppButton(text, variant=variant, size="small")
        btn.clicked.connect(cmd)
        return btn

    def _build(self) -> None:
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(8)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        title = QtWidgets.QLabel("OCR 图文校阅台")
        title.setProperty("role", "h1")
        sub = QtWidgets.QLabel("原页对照 · 连续阅读 · 表格单元格编辑")
        sub.setProperty("role", "muted")
        tcol.addWidget(title)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        tag = QtWidgets.QLabel("工作台")
        tag.setObjectName("Pill")
        tag.setProperty("variant", "accent")
        head.addWidget(tag, 0, QtCore.Qt.AlignTop)
        outer.addLayout(head)

        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(6)
        self.export_btn = self._tool_btn("导出校正稿", self.on_export, variant="primary")
        toolbar.addWidget(self.export_btn)
        self.save_btn = self._tool_btn("保存本页修正", self.save_page)
        toolbar.addWidget(self.save_btn)
        self.accept_page_btn = self._tool_btn("接受本页", self.accept_page)
        toolbar.addWidget(self.accept_page_btn)
        self.illegible_btn = self._tool_btn("当前项无法辨认", self.mark_illegible)
        toolbar.addWidget(self.illegible_btn)
        self.clear_btn = self._tool_btn("撤销当前项", self.clear_current)
        toolbar.addWidget(self.clear_btn)
        self.sample_btn = self._tool_btn("随机抽查", self.on_sample, variant="subtle")
        toolbar.addWidget(self.sample_btn)
        self.quality_btn = self._tool_btn("质量线索（本页）", self.run_quality_check_async,
                                          variant="subtle")
        toolbar.addWidget(self.quality_btn)
        toolbar.addStretch(1)
        outer.addLayout(toolbar)

        self.stats_label = QtWidgets.QLabel("")
        self.stats_label.setProperty("role", "secondary")
        self.stats_label.setWordWrap(True)
        outer.addWidget(self.stats_label)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(6)
        self.bookmark_btn = AppButton("☆ 收藏本页", variant="subtle", size="small")
        self.bookmark_btn.clicked.connect(self.toggle_bookmark_page)
        bar.addWidget(self.bookmark_btn)
        bm_lab = QtWidgets.QLabel("收藏页签：")
        bm_lab.setProperty("role", "muted")
        bar.addWidget(bm_lab)
        self._bookmark_tabs = QtWidgets.QWidget()
        self._bookmark_tabs_layout = QtWidgets.QHBoxLayout(self._bookmark_tabs)
        self._bookmark_tabs_layout.setContentsMargins(0, 0, 0, 0)
        self._bookmark_tabs_layout.setSpacing(4)
        bar.addWidget(self._bookmark_tabs, 1)
        outer.addLayout(bar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(4)

        # ---- 左：待校阅异常 / 随机抽查列表
        left = Card("", "", pad=8, spacing=6)
        left.setMinimumWidth(240)
        self.list_title = QtWidgets.QLabel("高置信异常与校阅记录")
        self.list_title.setProperty("role", "h3")
        self.list_title.setWordWrap(True)
        left.add(self.list_title)
        self.table = DataTable(["状态", "页", "内容"], [], empty_text="暂无待校阅项")
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        left.add(self.table, 1)
        splitter.addWidget(left)

        # ---- 中：原页图 + 翻页 / 缩放
        center = Card("", "", pad=8, spacing=6)
        center.setMinimumWidth(380)
        nav = QtWidgets.QHBoxLayout()
        nav.setSpacing(4)
        self.prev_btn = self._tool_btn("上一页", lambda: self.goto_page(self.current_page - 1),
                                       variant="subtle")
        nav.addWidget(self.prev_btn)
        self.next_btn = self._tool_btn("下一页", lambda: self.goto_page(self.current_page + 1),
                                       variant="subtle")
        nav.addWidget(self.next_btn)
        self.page_input = Input("", "1")
        self.page_input.setFixedWidth(56)
        self.page_input.returnPressed.connect(self.on_jump)
        nav.addWidget(self.page_input)
        self.jump_btn = self._tool_btn("跳转", self.on_jump, variant="subtle")
        nav.addWidget(self.jump_btn)
        nav.addStretch(1)
        self.zoom_out_btn = self._tool_btn("缩小", lambda: self.change_zoom(-0.2), variant="subtle")
        nav.addWidget(self.zoom_out_btn)
        self.zoom_in_btn = self._tool_btn("放大", lambda: self.change_zoom(0.2), variant="subtle")
        nav.addWidget(self.zoom_in_btn)
        center.body.addLayout(nav)
        t = theme.active_tokens()
        self.image_scroll = QtWidgets.QScrollArea()
        self.image_scroll.setWidgetResizable(False)
        self.image_scroll.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
        self.image_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.image_scroll.setStyleSheet(
            "QScrollArea{background:%s;border:1px solid %s;border-radius:6px;}"
            % (t["PAGE_BG"], t["BORDER"]))
        self.image_label = QtWidgets.QLabel()
        self.image_label.setAlignment(QtCore.Qt.AlignCenter)
        self.image_scroll.setWidget(self.image_label)
        center.body.addWidget(self.image_scroll, 1)
        splitter.addWidget(center)

        # ---- 右：连续阅读区
        right = Card("", "", pad=8, spacing=6)
        right.setMinimumWidth(520)
        self.header_label = QtWidgets.QLabel("")
        self.header_label.setProperty("role", "h2")
        right.add(self.header_label)
        self.reader_scroll = QtWidgets.QScrollArea()
        self.reader_scroll.setWidgetResizable(True)
        self.reader_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.reader_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.reader = QtWidgets.QWidget()
        self.reader_layout = QtWidgets.QVBoxLayout(self.reader)
        self.reader_layout.setContentsMargins(4, 4, 10, 8)
        self.reader_layout.setSpacing(6)
        self.reader_scroll.setWidget(self.reader)
        right.add(self.reader_scroll, 1)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 5)
        splitter.setSizes([280, 460, 640])
        outer.addWidget(splitter, 1)

        self.status_label = QtWidgets.QLabel("就绪")
        self.status_label.setProperty("role", "muted")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

    # ------------------------------------------------------------ 列表条目
    def _collect_items(self) -> List[Dict[str, Any]]:
        """左侧列表条目：正常是高置信异常+校阅记录；抽查模式换成随机样本。"""
        if getattr(self, "_sample_ids", None):
            out = []
            for element_id in self._sample_ids:
                element = self.controller.document.element_map.get(element_id)
                if not element:
                    continue
                decision = self.controller.decisions.get(element_id)
                out.append({
                    "element_id": element_id, "page": element["page"],
                    "severity": "sample", "reasons": ["随机抽查"],
                    "excerpt": element["display"][:160],
                    "status": decision["status"] if decision else "pending",
                })
            return out
        items = list(self.controller.review_items())
        existing = {it.get("element_id") for it in items}
        for page_hints in (getattr(self, "_quality_hints", None) or {}).values():
            for element_id, hint in page_hints.items():
                if element_id in existing:
                    continue
                element = self.controller.document.element_map.get(element_id)
                if not element:
                    continue
                existing.add(element_id)
                decision = self.controller.decisions.get(element_id)
                items.append({
                    "element_id": element_id, "page": element["page"],
                    "severity": "high" if hint.get("level") == "high" else "low",
                    "rules": ["quality"], "reasons": list(hint.get("reasons") or ["质量线索"]),
                    "excerpt": element["display"][:160],
                    "status": decision["status"] if decision else "pending",
                })
        items.sort(key=lambda x: (x.get("status") != "pending", x.get("page", 0),
                                  x.get("element_id", "")))
        return items

    # ------------------------------------------------------------ 上次位置记忆（页 / 缩放）
    def _view_state_path(self) -> str:
        folder = os.path.dirname(os.path.abspath(self.controller.store_path or "."))
        return os.path.join(folder, "校阅视图状态.json")

    def _load_view_state(self) -> Dict[str, Any]:
        try:
            with open(self._view_state_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("source_sha256") != self.controller.document.sha256:
                return {}
            out: Dict[str, Any] = {}
            page = int(data.get("page") or 0)
            zoom = float(data.get("zoom") or 0.8)
            if page in self.controller.document.pages:
                out["page"] = page
            if 0.4 <= zoom <= 2.0:
                out["zoom"] = zoom
            return out
        except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
            return {}

    def _save_view_state(self) -> None:
        try:
            path = self._view_state_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            payload = json.dumps({
                "version": 1, "source_sha256": self.controller.document.sha256,
                "page": int(getattr(self, "current_page", 1) or 1),
                "zoom": round(float(getattr(self, "zoom", 0.8)), 2),
            }, ensure_ascii=False, indent=2)
            fsutil.atomic_write_text(path, payload, encoding="utf-8", newline="")
        except (OSError, TypeError, ValueError):  # 兜底：界面状态落盘失败不影响校阅
            pass

    # ------------------------------------------------------------ 质量线索（低置信 / 双读不一致，只提示不改字）
    @staticmethod
    def _quality_flag_text(hint: Dict[str, Any]) -> str:
        flags = set(hint.get("flags") or [])
        if "dual_mismatch" in flags:
            return "【双读不一致】"
        if "low_ocr_score" in flags:
            return "【低置信】"
        if "ocr_missing" in flags:
            return "【OCR未对上】"
        return "【低置信】"

    def _quality_compute(self, page: int) -> Dict[str, Dict[str, Any]]:
        """纯计算：渲染原页 + 独立 OCR + 对齐（不碰控件，可在后台线程跑）。"""
        png = self.renderer.render(page)
        ocr_lines = _ocr_page_lines_for_quality(png)
        flat = []
        for element in self.controller.document.pages[page]:
            if element["type"] == "paragraph":
                if not element.get("meta"):
                    flat.append(element)
            elif element["type"] == "table":
                flat.extend(cell for cell in (element.get("cells") or []) if not cell.get("meta"))
        return quality_hints_for_page(flat, ocr_lines)

    def _quality_apply(self, page: int, hints: Dict[str, Dict[str, Any]]):
        """主线程：写入本页线索、刷新列表与状态栏（返回 hints 便于同步调用方）。"""
        self._quality_hints[page] = hints
        summary = summarize_quality_hints(hints)
        self.refresh_items(self.current_element)
        if summary["total"]:
            self._set_status(
                "质量线索（第 %d 页）：高优先 %d 项 · 低置信 %d 项（双读不一致 %d / 低分 %d / 未对上 %d）；"
                "仅作优先查看提示，不自动改字" % (
                    page, summary["high"], summary["low"], summary["dual_mismatch"],
                    summary["low_score"], summary["ocr_missing"]))
        else:
            self._set_status("质量线索（第 %d 页）：未发现低置信线索" % page)
        return hints

    def run_quality_check(self, page: Optional[int] = None) -> Optional[Dict[str, Dict[str, Any]]]:
        """同步版（脚本/测试直调）：对指定页跑质量线索；界面按钮走后台版。"""
        page = self.current_page if page is None else int(page)
        if page not in self.controller.document.pages:
            return None
        try:
            hints = self._quality_compute(page)
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._set_status("质量线索生成失败：%s" % exc)
            return None
        return self._quality_apply(page, hints)

    def run_quality_check_async(self, page: Optional[int] = None) -> None:
        """界面按钮：后台线程算质量线索（不阻塞主线程），完成后回主线程更新。"""
        page = self.current_page if page is None else int(page)
        if page not in self.controller.document.pages:
            return
        self.quality_btn.setEnabled(False)
        self._set_status("正在生成质量线索（第 %d 页）…" % page)
        self._quality_pending = int(getattr(self, "_quality_pending", 0) or 0) + 1
        # 新一代任务：之前还在跑的那次作废（结果不再回写）
        self._quality_gen = int(getattr(self, "_quality_gen", 0) or 0) + 1
        gen = self._quality_gen
        cancel = threading.Event()
        self._quality_cancel = cancel

        def worker() -> None:
            try:
                if cancel.is_set():
                    return
                hints = self._quality_compute(page)
                if cancel.is_set() or gen != self._quality_gen:
                    return          # 已取消/已换页重算/窗口已关：别再回写
                self.events.put(("quality_ok", page, hints))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                if not cancel.is_set() and gen == self._quality_gen:
                    self.events.put(("quality_err", page, exc))

        thread = threading.Thread(target=worker, daemon=True)
        self._quality_thread = thread
        thread.start()

    def _quality_suffix(self, page: int, element_id: str) -> str:
        hints = (getattr(self, "_quality_hints", None) or {}).get(page)
        if not hints:
            return ""
        hint = hints.get(element_id)
        return self._quality_flag_text(hint) if hint else ""

    # ------------------------------------------------------------ 统计摘要（界面 / 导出确认 / 导出完成窗共用一套口径）
    @staticmethod
    def _fmt_rate(rate) -> str:
        return "未核查" if rate is None else ("%.1f%%" % (rate * 100))

    def _spot_check_line(self, sc=None) -> str:
        sc = sc if sc is not None else self._spot_check_summary()
        if not sc:
            return ""
        return ("随机抽查：抽 %d 项，已核查 %d 项（正确 %d / 修正 %d / 无法辨认 %d），错误率 %s"
                % (sc["samples"], sc["reviewed"], sc["correct"], sc["corrected"],
                   sc["illegible"], self._fmt_rate(sc.get("error_rate"))))

    def _update_stats_label(self) -> None:
        st = self.controller.stats()
        text = ("页 %(pages)d · 表 %(tables)d · 单元格 %(cells)d · 异常 %(anomalies)d · 待校阅 %(pending_anomalies)d"
                " · 已处理 %(decisions)d（修正 %(corrected)d / 接受 %(accepted)d / 无法辨认 %(illegible)d）" % st)
        if st.get("meta"):
            text += " · 格式提示 %d 项（只读）" % st["meta"]
        sc = self._spot_check_summary()
        if sc and sc.get("reviewed"):
            text += " · 抽查 %d 项 错误率 %s" % (sc["samples"], self._fmt_rate(sc.get("error_rate")))
        self.stats_label.setText(text)

    def _stats_summary_lines(self, stats=None, spot_check=None) -> List[str]:
        st = stats or self.controller.stats()
        lines = [
            "本次校阅：页 %d · 表 %d · 单元格 %d · 段落 %d" % (
                st["pages"], st["tables"], st["cells"], st.get("paragraphs", 0)),
            "已处理 %d 项（修正 %d / 接受 %d / 无法辨认 %d）· 高置信异常 %d 项待处理（共 %d 项）" % (
                st["decisions"], st["corrected"], st["accepted"], st["illegible"],
                st["pending_anomalies"], st["anomalies"]),
        ]
        line = self._spot_check_line(spot_check)
        if line:
            lines.append(line)
        return lines

    # ------------------------------------------------ 收藏页签（像浏览器收藏夹：收藏常用页，点页签快速跳回）
    def _bookmark_path(self) -> str:
        folder = os.path.dirname(os.path.abspath(self.controller.store_path or "."))
        return os.path.join(folder, "校阅收藏页签.json")

    def _load_bookmarks(self) -> None:
        self.bookmarks = []
        try:
            with open(self._bookmark_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("source_sha256") != self.controller.document.sha256:
                return
            pages = []
            for item in data.get("pages") or []:
                try:
                    p = int(item)
                except (TypeError, ValueError):
                    continue
                if p in self.controller.document.pages and p not in pages:
                    pages.append(p)
            self.bookmarks = sorted(pages)
        except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
            self.bookmarks = []

    def _save_bookmarks(self) -> None:
        try:
            path = self._bookmark_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            payload = json.dumps({
                "version": 1, "source_sha256": self.controller.document.sha256,
                "pages": sorted(self.bookmarks),
            }, ensure_ascii=False, indent=2)
            fsutil.atomic_write_text(path, payload, encoding="utf-8", newline="")
        except (OSError, TypeError, ValueError):  # 兜底：书签落盘失败不影响阅读
            pass

    def toggle_bookmark_page(self) -> None:
        page = self.current_page
        if page in self.bookmarks:
            self.bookmarks.remove(page)
            self._set_status("已取消收藏第 %d 页" % page)
        else:
            self.bookmarks.append(page)
            self.bookmarks.sort()
            self._set_status("已收藏第 %d 页，点上方页签可快速跳回" % page)
        self._save_bookmarks()
        self._render_bookmarks()

    def _goto_bookmark(self, page: int) -> None:
        if page in self.controller.document.pages:
            self.goto_page(page)

    def _remove_bookmark(self, page: int) -> None:
        if page in self.bookmarks:
            self.bookmarks.remove(page)
            self._save_bookmarks()
            self._render_bookmarks()
            self._set_status("已移除第 %d 页收藏" % page)

    def _render_bookmarks(self) -> None:
        layout = getattr(self, "_bookmark_tabs_layout", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                # 先 hide 再摘父：还没被 Qt 显示过的控件直接 setParent(None)
                # 会变成没被显式隐藏的顶层小窗弹出来（同 quickfind._clear_layout）
                try:
                    w.hide()
                except Exception:  # 兜底：清旧控件时 hide 失败仍继续摘父移除
                    pass
                w.setParent(None)
                w.deleteLater()
        current = getattr(self, "current_page", 1)
        if not self.bookmarks:
            empty = QtWidgets.QLabel("（还没有收藏页；翻到常用页后点「☆ 收藏本页」）")
            empty.setProperty("role", "muted")
            layout.addWidget(empty)
        else:
            for page in self.bookmarks:
                active = page == current
                tab = QtWidgets.QWidget()
                hl = QtWidgets.QHBoxLayout(tab)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.setSpacing(0)
                page_btn = AppButton("第 %d 页" % page,
                                     variant="primary" if active else "subtle", size="small")
                page_btn.clicked.connect(lambda _c=False, p=page: self._goto_bookmark(p))
                hl.addWidget(page_btn)
                close_btn = AppButton("×", variant="ghost", size="small")
                close_btn.setFixedWidth(24)
                close_btn.clicked.connect(lambda _c=False, p=page: self._remove_bookmark(p))
                hl.addWidget(close_btn)
                layout.addWidget(tab)
        layout.addStretch(1)
        btn = getattr(self, "bookmark_btn", None)
        if btn is not None:
            btn.setText("★ 已收藏" if current in self.bookmarks else "☆ 收藏本页")

    # ------------------------------------------------------------ 列表刷新 / 选择
    def refresh_items(self, select_element: str = "", select_first: bool = True) -> None:
        self.items = self._collect_items()
        rows: List[List[Any]] = []
        for item in self.items:
            excerpt = item["excerpt"]
            suffix = self._quality_suffix(item.get("page", 0), item["element_id"])
            if suffix:
                excerpt = suffix + " " + excerpt
            status = item.get("status", "pending")
            rows.append([(STATUS.get(status, status), STATUS_VARIANTS.get(status, "muted")),
                         item["page"], excerpt])
        self._refreshing = True
        try:
            self.table.set_rows(rows)
        finally:
            self._refreshing = False
        self._update_stats_label()
        self._update_list_title()
        selected = next((i for i, it in enumerate(self.items)
                         if it["element_id"] == select_element), -1)
        if selected >= 0:
            self._select_list_row(selected)
            self.goto_element(self.items[selected]["element_id"])
        elif self.items and select_first:
            self._select_list_row(0)
            self.goto_element(self.items[0]["element_id"])
        else:
            self.goto_page(self.current_page)

    def _select_list_row(self, row: int) -> None:
        if not (0 <= row < self.table.row_count()):
            return
        was = self._refreshing
        self._refreshing = True
        try:
            self.table.select_row(row)
            idx = self.table.model().index(row, 0)
            if idx.isValid():
                self.table.scrollTo(idx)
        finally:
            self._refreshing = was

    def _on_table_selection(self, *_a) -> None:
        if getattr(self, "_refreshing", False):
            return
        row = self.table.selected_row()
        if 0 <= row < len(self.items):
            self.goto_element(self.items[row]["element_id"])

    # ------------------------------------------------------------ 原页图
    def _bbox_for(self, element_id: str):
        """元素 → 当前页坐标框；表格单元格映射到所在表格块。"""
        match = self.matches.get(element_id)
        if match is None and "-r" in element_id:
            match = self.matches.get(element_id.split("-r", 1)[0])
        if match is not None and match.page == self.current_page:
            return match.bbox
        return None

    def _image_target_width(self) -> int:
        vp = self.image_scroll.viewport().width() if hasattr(self, "image_scroll") else 0
        return max(420, int(max(int(vp), 1) * self.zoom))

    def load_image(self, page: int) -> None:
        path = self.renderer.render(page)
        with Image.open(path) as opened:
            image = opened.convert("RGB")
        width = self._image_target_width()
        height = max(1, int(image.height * width / max(1, image.width)))
        image = image.resize((width, height), Image.Resampling.LANCZOS)
        self.highlight_rect = None
        if self.layout is not None:
            bbox = self._bbox_for(self.current_element)
            if bbox is not None:
                rect = bbox_to_pixels(bbox, image.width, image.height, pad=3)
                ImageDraw.Draw(image).rectangle(
                    list(rect), outline=theme.active_tokens()["DANGER"], width=3)
                self.highlight_rect = rect
        self.image_size = (image.width, image.height)
        pixmap = QtGui.QPixmap.fromImage(_pil_to_qimage(image))
        self.photo = pixmap
        self.image_label.setFixedSize(pixmap.size())
        self.image_label.setPixmap(pixmap)

    def _set_page_text(self, page: int) -> None:
        self.page_input.setText(str(page))

    def goto_page(self, page: int) -> None:
        if page not in self.controller.document.pages:
            return
        self._commit_all_editors()
        self._destroy_cell_editor()
        self.current_page = page
        # 翻页后「当前项」不能还是上一页的元素：否则无法辨认/Ctrl+Enter 会作用
        # 到看不见的上一页元素上，还把视图弹回去（第二轮审查 P2）。
        if self.current_element:
            el = self.controller.document.element_map.get(self.current_element)
            if el is None or el.get("page") != page:
                self.current_element = ""
        self._set_page_text(page)
        self.header_label.setText("第 %d 页 · 连续阅读与表格校阅" % page)
        self.load_image(page)
        self._build_reader(page)
        self._render_bookmarks()
        self._update_list_title()
        self._save_view_state()

    # ------------------------------------------------------------ 连续阅读区（只读渲染 + 编辑框）
    def _clear_reader(self) -> None:
        while self.reader_layout.count():
            item = self.reader_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                try:
                    w.hide()
                except Exception:  # 兜底：同上，摘布局前 hide 失败不阻断
                    pass
                w.setParent(None)
                w.deleteLater()

    def _sync_reader_size(self) -> None:
        """内容重建后让 QScrollArea 重算滚动范围。

        QScrollArea 只在自身或内部 widget 收到 Resize 时更新滚动条；布局内容变高
        只发 LayoutRequest，不触发它 → 既没滚动条、内容还会被压缩。先把内部 widget
        拉回视口大小（触发 Resize），widgetResizable 会再按最小高度撑开并出现滚动条。
        """
        try:
            self.reader_layout.activate()
            vp = self.reader_scroll.viewport().size()
            if vp.width() > 0 and vp.height() > 0:
                self.reader.resize(vp)
        except Exception:  # 兜底：阅读区按视口 resize 失败不影响渲染
            pass

    def _build_reader(self, page: int) -> None:
        self._destroy_cell_editor()
        self._clear_reader()
        self.editors, self.tables = {}, {}
        self.table_hscrolls = {}
        self._table_rows = {}
        self._reader_page = page
        self.header_label.setText("第 %d 页 · 连续阅读与表格校阅" % page)
        for element in self.controller.document.pages.get(page, []):
            if element["type"] == "paragraph":
                if element.get("meta"):
                    self._build_meta(element)
                    continue
                self._build_paragraph(element)
            else:
                self._build_table(element)
        self.reader_layout.addStretch(1)
        self._sync_reader_size()

    def _build_paragraph(self, element: Dict[str, Any]) -> None:
        frame = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(frame)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        decision = self.controller.decisions.get(element["id"])
        label = QtWidgets.QLabel(
            element["id"] + (" · " + STATUS[decision["status"]] if decision else ""))
        label.setProperty("role", "muted")
        lay.addWidget(label)
        display = element["display"]
        height = min(7, max(2, len(display) // 65 + 1))
        editor = OcrTextEdit()
        editor.setPlainText(decision["corrected"] if decision else display)
        editor.setFixedHeight(int(height * editor.fontMetrics().lineSpacing() + 18))
        editor.focused.connect(lambda key=element["id"]: self._focus_element(key))
        lay.addWidget(editor)
        self.editors[element["id"]] = editor
        self.reader_layout.addWidget(frame)

    def _build_meta(self, element: Dict[str, Any]) -> None:
        """格式/系统信息：只读提示卡，不提供校阅编辑框（原稿与导出保持原样）。"""
        meta = str(element.get("meta") or "")
        label = META_LABELS.get(meta, "格式提示")
        card = ClickableCard()
        lay = QtWidgets.QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        hint = QtWidgets.QLabel("%s · %s（格式提示，无需校阅修改）"
                                % (element["id"], label))
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        hint.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        body = QtWidgets.QLabel(element["display"])
        body.setProperty("role", "secondary")
        body.setWordWrap(True)
        body.setTextInteractionFlags(QtCore.Qt.NoTextInteraction)
        body.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(hint)
        lay.addWidget(body)
        card.clicked.connect(lambda key=element["id"]: self._focus_element(key))
        self.reader_layout.addWidget(card)

    def _build_table(self, element: Dict[str, Any]) -> None:
        if element.get("pseudo"):
            self._build_pseudo_table(element)
            return
        table_id = element["id"]
        max_col = max((cell["column"] for cell in element["cells"]), default=1)
        frame = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(frame)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(4)
        title = QtWidgets.QLabel(
            "%s · %d 行 × %d 列（双击任意单元格直接改，含首行；Enter 保存 / Esc 取消；"
            "列多时拖底部横向滚动条或 Shift+滚轮左右翻列）"
            % (table_id, element["rows"], max_col))
        title.setProperty("role", "h3")
        title.setWordWrap(True)
        title.setStyleSheet("color:%s;" % theme.active_tokens()["ACCENT"])
        lay.addWidget(title)
        by_row: Dict[int, Dict[int, str]] = {}
        for cell in element["cells"]:
            decision = self.controller.decisions.get(cell["id"])
            if decision and decision.get("status") == "illegible":
                # 标了「无法辨认」的格子要看得见，不能还显示原字（第二轮审查 P2）
                by_row.setdefault(cell["row"], {})[cell["column"]] = "【无法辨认】"
            elif decision and decision.get("status") == "corrected":
                by_row.setdefault(cell["row"], {})[cell["column"]] = str(
                    decision.get("corrected") or "")
            else:
                by_row.setdefault(cell["row"], {})[cell["column"]] = cell["display"]
        rows_sorted = sorted(by_row)
        self._table_rows[table_id] = rows_sorted
        headers = self._table_header_plan(element, max_col)[0]
        widget = OcrTableWidget(len(rows_sorted), max_col)
        widget.setHorizontalHeaderLabels(headers)
        for r_idx, row_num in enumerate(rows_sorted):
            for c_idx in range(1, max_col + 1):
                item = QtWidgets.QTableWidgetItem(by_row[row_num].get(c_idx, ""))
                item.setFlags(QtCore.Qt.ItemIsSelectable | QtCore.Qt.ItemIsEnabled)
                widget.setItem(r_idx, c_idx - 1, item)
        display_rows = min(15, max(2, len(rows_sorted) or int(element.get("rows") or 2)))
        widget.setFixedHeight(30 + display_rows * OcrTableWidget.ROW_HEIGHT + 18)
        widget.cellDoubleClicked.connect(
            lambda r, c, table=element, w=widget: self.on_cell_edit(table, w, r, c))
        # 单击要落到具体单元格的 id 上：以前绑的是表 id（p0001-t01，不在
        # element_map 里），之后点「无法辨认/Ctrl+Enter」直接 KeyError（P1-7-2）。
        widget.cellClicked.connect(
            lambda r, c, key=table_id: self._focus_cell(key, r, c))
        self.tables[table_id] = widget
        self.table_hscrolls[table_id] = widget.horizontalScrollBar()
        lay.addWidget(widget)
        self.reader_layout.addWidget(frame)

    def _build_pseudo_table(self, element: Dict[str, Any]) -> None:
        """带框文书 / 单列伪表格：按正文段落展示，不再用表格网格硬套表头。"""
        frame = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(frame)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        title = QtWidgets.QLabel(
            "%s · 带框文书 / 单列内容（按正文显示与校阅，原表格框已展开）" % element["id"])
        title.setProperty("role", "muted")
        title.setWordWrap(True)
        lay.addWidget(title)
        cells = sorted(element.get("cells") or [],
                       key=lambda c: (int(c.get("row") or 0), int(c.get("column") or 0)))
        for cell in cells:
            display = str(cell.get("display") or "")
            if not display.strip():
                continue
            if cell.get("meta"):
                tag = ClickableLabel(
                    "%s · %s（格式提示，无需校阅修改）：%s"
                    % (cell["id"], META_LABELS.get(str(cell["meta"]), "格式提示"),
                       display.replace("\n", " ")))
                tag.setProperty("role", "muted")
                tag.setWordWrap(True)
                tag.setCursor(QtCore.Qt.ArrowCursor)
                tag.clicked.connect(lambda key=cell["id"]: self._focus_element(key))
                lay.addWidget(tag)
                continue
            decision = self.controller.decisions.get(cell["id"])
            block = QtWidgets.QWidget()
            bl = QtWidgets.QVBoxLayout(block)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(2)
            label = QtWidgets.QLabel(
                cell["id"] + (" · " + STATUS[decision["status"]] if decision else ""))
            label.setProperty("role", "muted")
            bl.addWidget(label)
            height = min(10, max(2, 1 + len(display) // 65 + display.count("\n")))
            editor = OcrTextEdit()
            editor.setPlainText(decision["corrected"] if decision else display)
            editor.setFixedHeight(int(height * editor.fontMetrics().lineSpacing() + 18))
            editor.focused.connect(lambda key=cell["id"]: self._focus_element(key))
            bl.addWidget(editor)
            lay.addWidget(block)
            self.editors[cell["id"]] = editor
        self.reader_layout.addWidget(frame)

    @staticmethod
    def _table_header_plan(element: Dict[str, Any], max_col: int):
        """返回 (列标题列表, 是否把首行当表头)。

        不自动把首行当表头：真实卷宗里的表单（如提讯提押证）首行本身就是
        「犯罪嫌疑人姓名 / 林某文 / 性别 / 男 / 出生日期」这类待校阅内容；
        一旦当表头藏起来就没法修改。统一用「列N」做列号，所有行都可编辑。
        """
        return ["列%d" % c for c in range(1, max_col + 1)], False

    @staticmethod
    def _table_header_labels(element: Dict[str, Any], max_col: int) -> list:
        """列标题（兼容旧调用）：统一用 列N，不猜首行表头。"""
        return OcrReviewWindow._table_header_plan(element, max_col)[0]

    # ------------------------------------------------------------ 表格单元格内联编辑（状态机）
    @staticmethod
    def _on_table_hwheel(widget: Any, delta: int) -> None:
        """Shift+滚轮：横向滚动表格（列多时不用去够底部滚动条），一格约一列。"""
        if not delta:
            return
        widget.hscroll_by_columns(-1 if delta > 0 else 1)

    def on_cell_edit(self, table: Any, widget: OcrTableWidget,
                     row_index: int, col_index: int) -> None:
        """双击表格单元格（或测试直调）：打开内联编辑框；不可见时退回输入对话框。"""
        table_id = table["id"] if isinstance(table, dict) else str(table)
        rows = self._table_rows.get(table_id) or []
        if not (0 <= row_index < len(rows)) or col_index < 0:
            return
        table_row = rows[row_index]
        cell_id = "%s-r%03d-c%03d" % (table_id, int(table_row), int(col_index) + 1)
        cell = self.controller.document.element_map.get(cell_id)
        if not cell:
            return
        if cell.get("meta"):
            self._set_status("格式提示，无需校阅修改")
            return
        self.current_element = cell_id
        current = self.controller.decisions.get(cell_id, {}).get("corrected", cell["display"])
        item = widget.item(row_index, col_index)
        rect = widget.visualItemRect(item) if item is not None else QtCore.QRect()
        if rect.isEmpty() or not widget.isVisible():
            corrected, ok = QtWidgets.QInputDialog.getText(
                self, "修订单元格", cell_id, text=current)
            if not ok:
                return
            self._apply_cell_edit(cell_id, widget, row_index, col_index, corrected)
            return
        self._open_cell_editor(table_id, widget, table_row, row_index, col_index,
                               cell_id, current, rect)

    def _open_cell_editor(self, table_id: str, widget: OcrTableWidget, table_row: int,
                          row_index: int, col_index: int, cell_id: str, current: str,
                          rect: QtCore.QRect) -> None:
        """在单元格上浮一个 QLineEdit：Enter/失焦保存，Esc 取消，Tab 相邻格。"""
        self._finish_cell_editor(commit=True)
        editor = QtWidgets.QLineEdit(widget.viewport())
        editor.setText(current)
        editor.selectAll()
        editor.setGeometry(QtCore.QRect(rect))
        editor.show()
        editor.raise_()
        editor.setFocus()
        editor.installEventFilter(self)
        self.cell_editor = editor
        self.cell_editor_info = {
            "table_id": table_id, "widget": widget, "table_row": int(table_row),
            "row_index": int(row_index), "col_index": int(col_index), "cell_id": cell_id,
        }

    def eventFilter(self, obj, event) -> bool:
        editor = getattr(self, "cell_editor", None)
        info = getattr(self, "cell_editor_info", None)
        if editor is None or obj is not editor or not info:
            return super().eventFilter(obj, event)
        etype = event.type()
        if etype == QtCore.QEvent.KeyPress:
            key = event.key()
            if key == QtCore.Qt.Key_Escape:
                self._cancel_cell_editor_from(editor)
                return True
            if key in (QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab):
                shift = bool(event.modifiers() & QtCore.Qt.ShiftModifier)
                direction = 1 if (key == QtCore.Qt.Key_Tab and not shift) else -1
                self._commit_and_move_from(editor, direction)
                return True
            if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                self._commit_cell_editor_from(editor)
                return True
        elif etype == QtCore.QEvent.FocusOut:
            self._commit_cell_editor_from(editor)
        return super().eventFilter(obj, event)

    def _commit_cell_editor_from(self, editor: QtWidgets.QLineEdit) -> None:
        if self.cell_editor is not editor:
            return
        info = self.cell_editor_info or {}
        text = editor.text()
        self._destroy_cell_editor()
        if info:
            self._apply_cell_edit(info["cell_id"], info["widget"], info["row_index"],
                                  info["col_index"], text)

    def _cancel_cell_editor_from(self, editor: QtWidgets.QLineEdit) -> None:
        if self.cell_editor is not editor:
            return
        self._destroy_cell_editor()
        self._set_status("已取消单元格修改")

    def _commit_and_move_from(self, editor: QtWidgets.QLineEdit, direction: int) -> None:
        if self.cell_editor is not editor:
            return
        info = dict(self.cell_editor_info or {})
        text = editor.text()
        self._destroy_cell_editor()
        if not info:
            return
        self._apply_cell_edit(info["cell_id"], info["widget"], info["row_index"],
                              info["col_index"], text)
        self._open_adjacent_cell(info["table_id"], info["widget"], info["table_row"],
                                 info["row_index"], info["col_index"], direction)

    def _open_adjacent_cell(self, table_id: str, widget: OcrTableWidget, table_row: int,
                            row_index: int, col_index: int, direction: int) -> None:
        """Tab / Shift+Tab 保存当前格后，就地打开同一行右/左一格继续改。"""
        idx = int(col_index) + int(direction)
        max_col = widget.columnCount()
        if idx < 0 or idx >= max_col:
            self._set_status("已是本行第一列" if direction < 0 else "已是本行最后一列")
            return
        cell_id = "%s-r%03d-c%03d" % (table_id, int(table_row), idx + 1)
        cell = self.controller.document.element_map.get(cell_id)
        if not cell:
            return
        current = self.controller.decisions.get(cell_id, {}).get("corrected", cell["display"])
        self.current_element = cell_id
        item = widget.item(row_index, idx)
        rect = widget.visualItemRect(item) if item is not None else QtCore.QRect()
        if rect.isEmpty():
            rect = QtCore.QRect(idx * OcrTableWidget.COLUMN_WIDTH,
                                row_index * OcrTableWidget.ROW_HEIGHT,
                                OcrTableWidget.COLUMN_WIDTH, OcrTableWidget.ROW_HEIGHT)
        self._open_cell_editor(table_id, widget, table_row, row_index, idx, cell_id,
                               current, rect)

    def _destroy_cell_editor(self) -> None:
        editor = getattr(self, "cell_editor", None)
        self.cell_editor = None
        self.cell_editor_info = None
        if editor is not None:
            try:
                editor.removeEventFilter(self)
            except Exception:  # 兜底：单元格编辑框即将销毁，移除过滤器失败可忽略
                pass
            try:
                editor.hide()
                editor.setParent(None)
                editor.deleteLater()
            except Exception:  # 兜底：单元格编辑框即将销毁，隐藏/摘父失败可忽略
                pass

    def _finish_cell_editor(self, commit: bool = True) -> None:
        """把当前内联编辑框收口（提交或丢弃），供翻页/再次双击/刷新前调用。"""
        editor = getattr(self, "cell_editor", None)
        info = getattr(self, "cell_editor_info", None)
        if editor is None or not info:
            return
        try:
            text = editor.text()
        except Exception:  # 兜底：异常降级，继续后续流程
            text = None
        self._destroy_cell_editor()
        if commit and text is not None:
            self._apply_cell_edit(info["cell_id"], info["widget"], info["row_index"],
                                  info["col_index"], text)

    def _apply_cell_edit(self, cell_id: str, widget: OcrTableWidget, row_index: int,
                         col_index: int, corrected: str) -> None:
        cell = self.controller.document.element_map.get(cell_id) or {}
        if cell.get("meta"):
            self._set_status("格式提示，无需校阅修改")
            return
        display = str(cell.get("display") or "")
        cur = self.controller.decisions.get(cell_id) or {}
        if corrected == display:
            if cur.get("status") == "corrected":
                # 改回原样：撤掉此前的「已修正」
                self.controller.clear(cell_id)
                self._note_sample(cell_id, "correct")
                self._set_status("单元格已改回原稿，修正已撤销")
            elif cur.get("status") == "illegible":
                # 已标「无法辨认」的格子原样确认不能被归一成 accepted（P2）
                self._set_status("该单元格已标记无法辨认（内容未改动）")
            else:
                # 原样确认 = 看过没问题
                self.controller.decide(cell_id, "accepted")
                self._note_sample(cell_id, "correct")
                self._set_status("单元格已确认无误")
        else:
            self.controller.decide(cell_id, "corrected", corrected)
            self._note_sample(cell_id, "corrected")
            self._set_status("单元格修正已保存")
        item = widget.item(row_index, col_index)
        if item is not None:
            item.setText(corrected)
        self.refresh_items(cell_id)

    # ------------------------------------------------------------ 操作记录（写给工作台「操作记录」看）
    def _decision_sig_map(self):
        return {eid: (d.get("status"), d.get("corrected"), d.get("updated_at"))
                for eid, d in (self.controller.decisions or {}).items()}

    def _record_oplog(self, exported: bool = False) -> None:
        try:
            base = getattr(self, "_oplog_baseline", None) or {}
            snapshot = self._decision_sig_map()
            changed = []
            for eid, d in (self.controller.decisions or {}).items():
                if base.get(eid) == snapshot.get(eid):
                    continue
                changed.append((eid, d))
            self._oplog_baseline = snapshot
            if not changed and not exported:
                return
            doc = self.controller.document
            n_ok = n_corr = n_ill = 0
            lines = []
            for eid, d in changed:
                st = d.get("status")
                element = doc.element_map.get(eid, {})
                page = element.get("page", "?")
                before = str(d.get("original_display") or element.get("display") or "")[:120]
                if st == "corrected":
                    n_corr += 1
                    lines.append("第 %s 页 %s：原「%s」→ 改「%s」" % (
                        page, eid, before, str(d.get("corrected") or "")[:120]))
                elif st == "illegible":
                    n_ill += 1
                    lines.append("第 %s 页 %s：标记无法辨认（原「%s」）" % (page, eid, before))
                elif st == "accepted":
                    n_ok += 1
            summary = "本次修正 %d 处 · 接受 %d 项 · 无法辨认 %d 项" % (n_corr, n_ok, n_ill)
            if exported:
                summary += " · 已导出校正稿"
            store = str(getattr(self.controller, "store_path", "") or "")
            title = os.path.basename(os.path.dirname(os.path.abspath(store))) if store else "OCR 校阅"
            details = {
                "修正": n_corr, "接受": n_ok, "无法辨认": n_ill,
                "修改明细": lines,
                "导出目录": os.path.dirname(os.path.abspath(self.outdir)) if exported else "",
                "记录文件": store,
            }
            sc = self._spot_check_summary()
            if sc:
                details["随机抽查"] = self._spot_check_line(sc)
            oplog.record("OCR校阅", title or "OCR 校阅", summary, details)
        except Exception as exc:  # 兜底：操作记录写入失败不阻断校阅，但留痕到 oplog_errors.log（P3-5）
            oplog.note_error("操作记录写入失败（OCR校阅）：%r" % (exc,))

    # ------------------------------------------------------------ 编辑提交 / 未保存检测
    def _commit_all_editors(self, exclude=()) -> bool:
        """把当前页正文框与表格内联编辑框里的改动统一提交（decide 即落盘）。

        翻页、关窗、接受本页、标无法辨认、导出前都先调这里——正文框改动
        以前只有 Ctrl+S/「保存本页修正」才写回，翻页或关窗会静默丢失。
        返回 True 表示确实有改动被提交。exclude 里的元素只丢弃编辑框、不提交
        （用于「标无法辨认」放弃当前项正在改的文字）。
        """
        if getattr(self, "_suppress_commit", False):
            # 正在做「撤销当前项」之类的回退重建：这时的编辑框文本是旧值，
            # 绝不能顺手写回去（第二轮审查 P1-7-1：撤销后改字被自动提交复活）。
            return False
        exclude = set(exclude or ())
        changed = False
        # 1) 表格内联编辑框
        info = getattr(self, "cell_editor_info", None)
        editor = getattr(self, "cell_editor", None)
        if editor is not None and info:
            try:
                text = editor.text()
            except Exception:  # 兜底：异常降级，继续后续流程
                text = None
            self._destroy_cell_editor()
            cell_id = info.get("cell_id")
            cell = self.controller.document.element_map.get(cell_id) if cell_id else None
            if cell is not None and cell_id not in exclude and text is not None:
                cur = self.controller.decisions.get(cell_id)
                if text != cell["display"]:
                    if not (cur and cur.get("status") == "corrected"
                            and cur.get("corrected") == text):
                        self.controller.decide(cell_id, "corrected", text)
                        self._note_sample(cell_id, "corrected")
                        changed = True
                elif cur and cur.get("status") == "corrected":
                    self.controller.clear(cell_id)
                    changed = True
                item = info["widget"].item(info["row_index"], info["col_index"])
                if item is not None:
                    item.setText(text)
        # 2) 正文段落 / 伪表格正文框
        for element_id, ed in list((getattr(self, "editors", None) or {}).items()):
            if element_id in exclude:
                continue
            element = self.controller.document.element_map.get(element_id)
            if element is None:
                continue
            try:
                text = ed.toPlainText()
            except Exception:  # 兜底：失败时走默认分支（返回/继续）
                continue
            cur = self.controller.decisions.get(element_id)
            if text != element["display"]:
                if not (cur and cur.get("status") == "corrected"
                        and cur.get("corrected") == text):
                    self.controller.decide(element_id, "corrected", text)
                    self._note_sample(element_id, "corrected")
                    changed = True
            elif cur and cur.get("status") == "corrected":
                # 改回原样：撤掉此前的「已修正」，别让旧修正文本留在导出里
                self.controller.clear(element_id)
                changed = True
        return changed

    def _has_unsaved_edits(self) -> bool:
        """当前页是否有尚未提交到校阅记录的编辑（dirty 标记，供关窗兜底）。"""
        info = getattr(self, "cell_editor_info", None)
        editor = getattr(self, "cell_editor", None)
        if editor is not None and info:
            try:
                text = editor.text()
                cell_id = info.get("cell_id")
                cell = self.controller.document.element_map.get(cell_id)
                current = (self.controller.decisions.get(cell_id) or {}).get(
                    "corrected", cell["display"] if cell else "")
                if text != current:
                    return True
            except Exception:  # 兜底：读取决策判断未保存改动失败 → 跳过该条
                pass
        for element_id, ed in (getattr(self, "editors", None) or {}).items():
            element = self.controller.document.element_map.get(element_id)
            if element is None:
                continue
            try:
                text = ed.toPlainText()
            except Exception:  # 兜底：保存/写入失败不阻断主流程
                continue
            current = (self.controller.decisions.get(element_id) or {}).get(
                "corrected", element["display"])
            if text != current:
                return True
        return False

    def _accept_element(self, element_id: str) -> None:
        """接受单个元素：已修正/已标无法辨认的项保留原决定，不被「接受」覆盖成原稿。"""
        cur = self.controller.decisions.get(element_id)
        if cur and cur.get("status") in ("corrected", "illegible"):
            return
        self.controller.decide(element_id, "accepted")

    # ------------------------------------------------------------ 热键
    def _bind_hotkeys(self) -> None:
        """Ctrl+S 保存本页正文 · Alt+←/→ 翻页 · Ctrl+Enter 接受当前项（编辑框内也可用）。"""
        self._shortcuts: Dict[str, QtGui.QShortcut] = {}

        def add(key: str, handler: Any) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts[key] = sc

        add("Ctrl+S", self.save_page)
        add("Alt+Left", lambda: self.goto_page(self.current_page - 1))
        add("Alt+Right", lambda: self.goto_page(self.current_page + 1))
        add("Ctrl+Return", self._hotkey_accept_current)
        add("Ctrl+Enter", self._hotkey_accept_current)

    def _hotkey_accept_current(self, _event: Any = None) -> None:
        """接受当前项：先统一提交当前页编辑，再标记当前项已接受（不覆盖已修正文本）。"""
        if not self.current_element:
            return
        prev = self.current_element
        if prev not in self.controller.document.element_map:
            self.current_element = ""
            self._set_status("当前没有选中的校阅项：先在中间点选一个段落或单元格")
            return
        self._commit_all_editors()
        self._accept_element(prev)
        cur = self.controller.decisions.get(prev) or {}
        if cur.get("status") == "corrected":
            self._note_sample(prev, "corrected")
        elif cur.get("status") == "accepted":
            self._note_sample(prev, "correct")
        self.refresh_items(prev)
        moved = self._advance_to_next_pending(prev)
        self._set_status("当前项已接受" + ("，已跳到下一项待校阅" if moved else "；高置信异常已全部处理"))

    def _cell_id_at(self, table_id: str, row_index: int, col_index: int) -> str:
        """表格可视行列 → 单元格元素 id（合并列命中首个跨列格；取不到返回空串）。"""
        rows = (getattr(self, "_table_rows", None) or {}).get(table_id) or []
        if not (0 <= row_index < len(rows)):
            return ""
        row_num, col_num = rows[row_index], int(col_index) + 1
        element = None
        for item in self.controller.document.pages.get(self.current_page, []):
            if item.get("id") == table_id:
                element = item
                break
        if element is None:
            return ""
        for cell in element.get("cells") or []:
            if cell.get("row") != row_num:
                continue
            span = int(cell.get("colspan") or 1)
            if cell.get("column") <= col_num < cell.get("column") + span:
                return str(cell["id"])
        return ""

    def _focus_cell(self, table_id: str, row_index: int, col_index: int) -> None:
        cell_id = self._cell_id_at(table_id, row_index, col_index)
        if cell_id:
            self._focus_element(cell_id)

    def _focus_element(self, element_id: str) -> None:
        element = self.controller.document.element_map.get(element_id)
        if element is None:
            # 表格容器 id、已销毁的旧元素等：不能当「当前项」，否则后续动作 KeyError
            return
        if element.get("meta"):
            # 格式提示只读卡不是校阅对象：点了也不能写入隐藏决策（P2）
            self._set_status("格式提示，无需校阅修改")
            return
        if element_id == self.current_element:
            return
        self.current_element = element_id
        if self.layout is not None:
            self.load_image(self.current_page)

    def save_page(self) -> None:
        self._commit_all_editors()
        self.refresh_items(self.current_element)
        self._set_status("本页正文修正已保存；表格单元格修改时已即时保存")

    def accept_page(self) -> None:
        self._commit_all_editors()
        for element in self.controller.document.pages[self.current_page]:
            if element["type"] == "paragraph":
                if element.get("meta"):
                    continue
                self._accept_element(element["id"])
            else:
                for cell in element["cells"]:
                    if not cell.get("meta"):
                        self._accept_element(cell["id"])
        for element_id in list(getattr(self, "_sample_ids", None) or []):
            element = self.controller.document.element_map.get(element_id)
            if element and element["page"] == self.current_page:
                cur = (self.controller.decisions.get(element_id) or {}).get("status")
                if cur == "accepted":
                    # 只给「这次真被接受」的样本记 correct；已标「无法辨认」或
                    # 已修正的样本保持原结论，不能借「接受本页」洗成正确（P1-7-3）。
                    self._note_sample(element_id, "correct")
        prev = self.current_element
        self.refresh_items(prev)
        moved = self._advance_to_next_pending(prev)
        self._set_status("本页已明确接受" + ("，已跳到下一项待校阅" if moved else "；高置信异常已全部处理"))

    def _advance_to_next_pending(self, prev_element: str) -> bool:
        """处理完一项后跳到下一条待校阅异常（按页序往后，到底绕回开头）。"""
        prev = self.controller.document.element_map.get(prev_element, {})
        key = (prev.get("page", 0), prev_element)
        pending = [it for it in self.items if it.get("status") == "pending"]
        if not pending:
            return False
        later = [it for it in pending if (it["page"], it["element_id"]) > key]
        nxt = later[0] if later else pending[0]
        if nxt["page"] != self.current_page:
            self.goto_page(nxt["page"])
        self.goto_element(nxt["element_id"])
        try:
            idx = next(i for i, it in enumerate(self.items)
                       if it["element_id"] == nxt["element_id"])
            self._select_list_row(idx)
        except Exception:  # 兜底：定位列表行失败（列表可能重建中）
            pass
        return True

    def _goto_first_pending(self) -> None:
        pending = [it for it in self.items if it.get("status") == "pending"]
        if not pending:
            return
        it = pending[0]
        if it["page"] != self.current_page:
            self.goto_page(it["page"])
        self.goto_element(it["element_id"])
        try:
            idx = next(i for i, x in enumerate(self.items) if x["element_id"] == it["element_id"])
            self._select_list_row(idx)
        except Exception:  # 兜底：同上，选中列表行失败不阻断跳转
            pass

    # ------------------------------------------------------------ 随机抽查（抽样验收）
    def _update_list_title(self) -> None:
        lb = getattr(self, "list_title", None)
        if lb is None:
            return
        n = len(getattr(self, "_sample_ids", None) or [])
        if n:
            lb.setText("随机抽查（%d 项）" % n)
            return
        text = "高置信异常与校阅记录"
        page = getattr(self, "current_page", 1)
        hints = getattr(self, "_quality_hints", {}).get(page)
        if hints is not None:
            sm = summarize_quality_hints(hints)
            if sm["total"]:
                text += " · 本页质量线索：高 %d / 低 %d" % (sm["high"], sm["low"])
            else:
                text += " · 本页质量线索：未发现"
        lb.setText(text)

    def on_sample(self, k: int = 8) -> None:
        """随机抽查若干元素：再点一次退出；改错照常保存，供批量接受后抽样验收。"""
        if getattr(self, "_sample_ids", None):
            self._sample_ids = None
            self._update_list_title()
            self.sample_btn.setText("随机抽查")
            self.refresh_items(self.current_element)
            self._set_status("已退出随机抽查，回到高置信异常列表")
            return
        ids = [eid for eid, el in self.controller.document.element_map.items()
               if not el.get("meta")]
        if not ids:
            return
        picked = random.sample(ids, min(k, len(ids)))
        self._sample_ids = picked
        self._sample_total = len(picked)
        self._sample_results = {}
        self._update_list_title()
        self.sample_btn.setText("退出抽查")
        self.refresh_items("")
        self._set_status("随机抽查 %d 项：在左侧逐项点选对照原页图；发现错误照常修改" % len(picked))

    def goto_element(self, element_id: str) -> None:
        element = self.controller.document.element_map.get(element_id)
        if not element:
            return
        if element["page"] != self.current_page:
            self.goto_page(element["page"])
        if self._reader_page != self.current_page:
            # 旧 Tk 版坑：启动时首项就在当前页，goto_element 不翻页 → 阅读区空白；
            # 这里保证阅读区始终按当前页建好（有改动也不丢：先提交再重建）。
            self._commit_all_editors()
            self._build_reader(self.current_page)
        changed = element_id != self.current_element
        self.current_element = element_id
        if self.layout is not None and (changed or self.highlight_rect is None):
            self.load_image(self.current_page)
        editor = self.editors.get(element_id)
        if editor is not None:
            editor.setFocus()
            self.reader_scroll.ensureWidgetVisible(editor)

    def on_jump(self) -> None:
        try:
            page = int(self.page_input.text().strip())
        except ValueError:
            QtWidgets.QMessageBox.warning(self, "页码错误", "请输入数字页码")
            return
        self.goto_page(page)

    def change_zoom(self, delta: float) -> None:
        self.zoom = min(2.0, max(0.4, self.zoom + delta))
        self.load_image(self.current_page)
        self._save_view_state()

    def _note_sample(self, element_id: str, kind: str) -> None:
        """抽查模式下记录样本核查结论（correct / corrected / illegible）；修正/无法辨认的不被接受抹平。"""
        ids = getattr(self, "_sample_ids", None)
        if not ids or element_id not in ids:
            return
        results = getattr(self, "_sample_results", None)
        if results is None:
            results = self._sample_results = {}
        prev = results.get(element_id)
        if kind == "correct" and prev in ("corrected", "illegible"):
            # 「接受」不能把已修正/已标无法辨认的抽查结论洗成正确（P1-7-3）
            return
        results[element_id] = kind
        try:
            self._update_stats_label()
        except Exception:  # 兜底：更新统计标签失败不阻断抽查
            pass

    def _spot_check_summary(self):
        """本轮随机抽查汇总（写进报告与导出窗口）；没抽查过返回 None。"""
        total = int(getattr(self, "_sample_total", 0) or 0)
        if total <= 0:
            return None
        results = getattr(self, "_sample_results", None) or {}
        reviewed = len(results)
        corrected = sum(1 for v in results.values() if v == "corrected")
        illegible = sum(1 for v in results.values() if v == "illegible")
        correct = sum(1 for v in results.values() if v == "correct")
        error_rate = round(corrected / reviewed, 4) if reviewed else None
        return {
            "samples": total, "reviewed": reviewed, "correct": correct,
            "corrected": corrected, "illegible": illegible,
            "error_rate": error_rate,
            "note": "错误率 = 已核查样本中需修正项 ÷ 已核查项；无法辨认单列，不计入错误率",
        }

    def mark_illegible(self) -> None:
        eid = self.current_element
        element = self.controller.document.element_map.get(eid) if eid else None
        if not element:
            self.current_element = ""
            self._set_status("当前没有选中的校阅项：先在中间点选一个段落或单元格")
            return
        if element.get("meta"):
            self._set_status("格式提示，无需校阅修改")
            return
        prev = eid
        # 当前项要标成「无法辨认」：它的编辑框内容丢弃，其他元素未保存的修改先提交
        self._commit_all_editors(exclude=(prev,))
        self.controller.decide(prev, "illegible")
        self._note_sample(prev, "illegible")
        # 正文框与表格单元格都要重建显示（标了无法辨认的格子不能还显示原字）
        if prev in (getattr(self, "editors", None) or {}) or element.get("type") == "cell":
            self._build_reader(self.current_page)
        self.refresh_items(prev)
        moved = self._advance_to_next_pending(prev)
        self._set_status("当前项已标记无法辨认" + ("，已跳到下一项待校阅" if moved else "；高置信异常已全部处理"))

    def clear_current(self) -> None:
        """撤销当前项：记录回到未处理，并丢弃该元素未保存的编辑框改动。

        以前只调 controller.clear + refresh_items：正文框文本还是改后的样子，
        refresh 落到 goto_page → _commit_all_editors 把改字又写回去（P1-7-1）。
        现在先把内联编辑框丢掉、正文框恢复原稿，并在「禁止提交」状态下重建。
        """
        eid = self.current_element
        if not eid:
            return
        element = self.controller.document.element_map.get(eid)
        if element is None:
            self.current_element = ""
            return
        # 1) 表格内联编辑框正开在这一格：丢弃不提交
        info = getattr(self, "cell_editor_info", None)
        if info and info.get("cell_id") == eid and getattr(self, "cell_editor", None) is not None:
            try:
                self._finish_cell_editor(commit=False)
            except Exception:  # 兜底：清理单元格编辑框失败仍继续清记录
                pass
        self.controller.clear(eid)
        # 2) 清掉记录 + 把正文框文本恢复成原稿
        editor = (getattr(self, "editors", None) or {}).get(eid)
        if editor is not None:
            try:
                editor.blockSignals(True)
                editor.setPlainText(element.get("display") or "")
                editor.blockSignals(False)
            except Exception:  # 兜底：恢复编辑框文本失败（随后会重建）
                pass
        # 3) 重建期间禁止任何编辑框自动提交（refresh 可能落到 goto_page/重建阅读区）
        self._suppress_commit = True
        try:
            self._build_reader(self.current_page)   # 标题/状态标签与格子文字回到原稿
            self.refresh_items(eid)
        finally:
            self._suppress_commit = False
        self._set_status("已撤销当前项的决定与未保存改动")

    # ------------------------------------------------------------ 导出
    def on_export(self) -> None:
        self._commit_all_editors()
        stats = self.controller.stats()
        pending = int(stats.get("pending_anomalies", 0) or 0)
        summary_text = "\n".join(self._stats_summary_lines(stats))
        if pending:
            first = ModalDialog.confirm(
                self, "还有 %d 项待校阅异常" % pending,
                "当前统计：\n%s\n\n"
                "高置信异常还有 %d 项没处理（共 %d 项）。\n\n"
                "要先回去处理完再导出吗？\n"
                "选「先回去处理」回到校阅并跳到第一项；选「继续导出」继续导出流程。"
                % (summary_text, pending, stats.get("anomalies", pending)),
                ok_text="先回去处理", cancel_text="继续导出", danger=False)
            if first:
                self._set_status("已取消导出：先去处理 %d 项待校阅异常" % pending)
                self._goto_first_pending()
                return
            second = ModalDialog.confirm(
                self, "确认导出未处理异常的稿子？",
                "当前统计：\n%s\n\n"
                "仍有 %d 项待校阅异常未处理，未处理的部分会按原稿保留。\n"
                "确定现在导出吗？" % (summary_text, pending),
                ok_text="仍然导出", cancel_text="取消导出", danger=True)
            if not second:
                self._set_status("已取消导出：还有 %d 项待校阅异常" % pending)
                self._goto_first_pending()
                return
        self.controller.spot_check = self._spot_check_summary()
        result = self.controller.export(self.outdir)
        self._record_oplog(exported=True)
        self._set_status("校正稿、校阅记录和报告已导出")
        self._show_export_result(result["main"])

    def _show_export_result(self, path: str) -> None:
        if self.export_dialog is not None:
            try:
                self.export_dialog.close()
            except Exception:  # 兜底：旧导出结果对话框即将被替换，关闭失败可忽略
                pass
        self.export_result_path = path
        st = self.controller.stats()
        # 用导出时真正写进报告的同一份 spot_check，不在窗口里另算一遍
        spot_check = getattr(self.controller, "spot_check", None)
        dlg = ExportResultDialog(self, path, self._stats_summary_lines(st, spot_check))
        dlg.open_dir_btn.clicked.connect(self.open_export_dir)
        dlg.close_btn.clicked.connect(dlg.close)
        self.export_dialog = dlg
        self.export_path_entry = dlg.path_entry
        dlg.show()
        dlg.raise_()

    def open_export_dir(self) -> None:
        if self.export_result_path:
            folder = os.path.dirname(self.export_result_path)
            try:
                if hasattr(os, "startfile"):
                    os.startfile(folder)  # type: ignore[attr-defined]
                else:
                    from mineru_core import open_path
                    open_path(folder)
            except (OSError, ImportError):  # 兜底：打开文件所在目录失败（仅提示路径）
                pass

    # ------------------------------------------------------------ 后台事件轮询（质量线索）
    def _on_poll(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                return
            kind = event[0]
            self._quality_pending = max(0, int(getattr(self, "_quality_pending", 0) or 0) - 1)
            if self._quality_pending == 0:
                try:
                    self.quality_btn.setEnabled(True)
                except Exception:  # 兜底：恢复质量按钮可用态失败（控件可能已销毁）
                    pass
            if kind == "quality_ok":
                self._quality_apply(event[1], event[2])
            elif kind == "quality_err":
                self._set_status("质量线索生成失败：%s" % event[2])

    # ------------------------------------------------------------ 关闭
    def _on_cleanup(self) -> None:
        # 先取消质量线索后台线程并限时等它退出（它可能在渲染原页/写页面缓存）
        try:
            self._quality_cancel.set()
            self._quality_gen = int(getattr(self, "_quality_gen", 0) or 0) + 1
            th = getattr(self, "_quality_thread", None)
            if th is not None and th.is_alive():
                th.join(timeout=3.0)
        except Exception:  # 兜底：关闭时等质量线程 join 失败不影响关闭
            pass
        if self.export_dialog is not None:
            try:
                self.export_dialog.close()
            except Exception:  # 兜底：关闭时关导出对话框失败（对象将被丢弃）
                pass
            self.export_dialog = None

    def _on_close(self) -> None:
        """兼容旧测试口径：关窗走 closeEvent 同一套流程（提交 → 存状态 → 记 oplog → 清理）。"""
        self.close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if getattr(self, "_destroyed", False):
            event.accept()
            return
        if getattr(self, "_allow_close", False):
            self._cleanup()
            event.accept()
            return
        try:
            self._commit_all_editors()
        except Exception as exc:  # 兜底：关闭/清理失败不阻断主流程
            if not ModalDialog.confirm(
                    self, "保存失败，仍要关闭吗？",
                    "当前页有修改未能保存到校阅记录：%s\n\n"
                    "仍要关闭窗口吗？未保存的修改会丢失。" % exc,
                    ok_text="仍然关闭", cancel_text="取消", danger=True):
                event.ignore()
                return
        self._save_view_state()
        self._record_oplog(exported=False)
        self._cleanup()
        event.accept()


# ====================================================================== 入口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="卷见 OCR 图文校阅台（Qt 版）")
    parser.add_argument("--md", required=True)
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--store", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--layout", default="",
                        help="MinerU 解析结果 JSON；不传则按 PDF 的 sha256 在 home/doclib/parsed 下自动查找")
    return parser


def build_controller(args: argparse.Namespace):
    """按旧版 main() 同口径构造 (controller, renderer, layout)。"""
    with open(args.md, encoding="utf-8", errors="replace") as handle:
        document = ReadableDocument(handle.read())
    controller = ReadableReviewController(document, args.store)
    renderer = PdfPageRenderer(args.pdf, args.cache_dir)
    layout = None
    try:
        layout = (LayoutDocument.from_json(args.layout) if args.layout
                  else LayoutDocument.load_for_pdf(args.pdf))
    except Exception:
        layout = None  # 坐标层只是定位提示，缺失/损坏不影响校阅
    return controller, renderer, layout


def run_app(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
    controller, renderer, layout = build_controller(args)
    app = create_application([sys.argv[0]], enable_exception_hook=True)
    win = OcrReviewWindow(controller, renderer, args.outdir, layout=layout)
    win.show()
    return int(app.exec())


def main(argv: Optional[List[str]] = None) -> int:
    return run_app(argv)


if __name__ == "__main__":
    raise SystemExit(main())
