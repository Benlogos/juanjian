# -*- coding: utf-8 -*-
"""主体复核台（Qt 版，UI 重构 Phase 5 第一个迁移的工具窗）。

与旧 Tk 版同口径：
  - 命令行参数 ``--demo / --md / --registry / --trial-dir / --recall-v2`` 完全沿用；
  - 业务逻辑全部走 ``ReviewController`` / ``export_case`` / ``activity_log``，不重写算法；
  - 后台线程只投 ``queue.Queue``，主线程 QTimer 轮询更新；不跨线程碰控件；
  - 案件映射、试验记录、导出闸门与旧版一致（含「正式导出阻断 → 待复核导出」流程）。
"""
from __future__ import annotations

import argparse
import html
import os
import queue
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from case_adapter import CaseDocument
from entity_resolution import CANONICAL_HINT, is_valid_canonical, list_backups
from review_controller import ReviewController
from review_recorder import TrialRecorder
from review_export import (ExportBlockedError, FORCE_DIRNAME, UNVERIFIED_TAG,
                           export_case)
import activity_log as oplog

from . import theme
from .app import create_application
from .widgets import (AppButton, Card, CheckBox, DataTable, InfoBar, Input,
                      ModalDialog, Select)
from .theme import app_font
from .tool_window_base import ToolWindowBase

STATUS_LABEL = {
    "review": "待复核", "blocked": "有冲突",
    "split_review": "证件核对", "confirmed": "已确认",
}
STATUS_FILTER_KEYS = {
    "全部": None, "待复核": "review", "有冲突": "blocked",
    "证件核对": "split_review", "已确认": "confirmed",
}
STATUS_VARIANTS = {
    "review": "muted", "blocked": "danger",
    "split_review": "warn", "confirmed": "accent",
}


def demo_documents() -> List[CaseDocument]:
    """合成演示数据（与旧 Tk 版逐字一致，不涉真实卷宗）。"""
    doc1 = (
        "<!-- page 1 of 2 -->\n被告人：张某甲，男。\n"
        "证人：李某甲。\n第三人：李某乙。\n李某甲与李某乙分别陈述。\n"
        "<!-- page 2 of 2 -->\n被讯问人：张某乙，男。\n"
        "张某甲供述后，张某乙补充。"
    )
    doc2 = "<!-- page 1 of 1 -->\n证人：张某甲。\n张某甲作证。"
    return [
        CaseDocument("演示卷一", doc1, {"level": "soft", "source": "演示卷一.md"}),
        CaseDocument("演示卷二", doc2, {"level": "soft", "source": "演示卷二.md"}),
    ]


def _esc(text: Any) -> str:
    return html.escape(str(text or ""))


def _color_html(text: str, color: str, *, bold: bool = False) -> str:
    style = "color:%s;white-space:pre-wrap;" % color
    if bold:
        style += "font-weight:600;"
    return '<div style="%s">%s</div>' % (style, text)


# ====================================================================== 预览窗
class PreviewResultDialog(QtWidgets.QDialog):
    """实验脱敏预览（只读文本 + 摘要；不写文件）。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], doc_id: str, result: Any) -> None:
        super().__init__(parent)
        self.setObjectName("PreviewDialog")
        self.setWindowTitle("实验脱敏预览 · " + str(doc_id))
        self.resize(940, 720)
        self.result = result
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self.text_edit = QtWidgets.QTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(app_font(13))
        self.text_edit.setPlainText(str(getattr(result, "text", "") or ""))
        lay.addWidget(self.text_edit, 1)
        self.summary_label = QtWidgets.QLabel(
            "实体 %d · 替换 %d · 原值残留 %d · 启用规则残留 %d" % (
                len(getattr(result, "entities", None) or []),
                sum((getattr(result, "stats", None) or {}).values()),
                len(getattr(result, "leaks", None) or []),
                len(getattr(result, "residual_hard", None) or [])))
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setWordWrap(True)
        lay.addWidget(self.summary_label)
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        close_btn = AppButton("关闭", variant="default", size="small")
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        lay.addLayout(foot)


# ====================================================================== 裁剪前缀
class TrimSubjectDialog(QtWidgets.QDialog):
    """裁剪误识别前缀：A/B 各填「保留写法」，可选同时合并为同一主体。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget],
                 candidate: Dict[str, Any], controller: Any) -> None:
        super().__init__(parent)
        self.candidate = candidate
        self.controller = controller
        self.result_data: Optional[Dict[str, Any]] = None
        self.setObjectName("ModalDialog")
        self.setWindowTitle("裁剪前缀 · 只留真正主体")
        self.setModal(True)
        self.setMinimumWidth(560)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(8)
        desc = QtWidgets.QLabel(
            "如“某某入住”“某时到达”等误识别前文不是主体名的一部分。\n"
            "在下面填「保留写法」（必须是原写法里的连续片段，至少 2 个字）；\n"
            "合并/自定义/导出时只替换保留的这一段，前面的原文原样保留。")
        desc.setProperty("role", "muted")
        desc.setWordWrap(True)
        root.addWidget(desc)

        self.kind = candidate.get("kind") or "person"
        self.fields: Dict[str, Tuple[Input, str]] = {}
        self.previews: Dict[str, QtWidgets.QLabel] = {}
        self.left_input: Optional[Input] = None
        self.right_input: Optional[Input] = None
        self._make_field(root, "left", "A")
        if candidate["left"] != candidate["right"]:
            self._make_field(root, "right", "B")

        self.merge_cb = CheckBox("同时合并为同一主体（主写法用 A 的保留写法）", True)
        self.merge_cb.setVisible(candidate["left"] != candidate["right"])
        root.addWidget(self.merge_cb)

        self.error_label = QtWidgets.QLabel("")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)
        root.addStretch(1)

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.cancel_btn = AppButton("取消", variant="ghost", size="small")
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)
        self.ok_btn = AppButton("确定", variant="primary", size="small")
        self.ok_btn.clicked.connect(self.confirm)
        foot.addWidget(self.ok_btn)
        root.addLayout(foot)
        if self.left_input is not None:
            self.left_input.setFocus()

    def _make_field(self, root: QtWidgets.QVBoxLayout, side: str, label: str) -> None:
        raw = str(self.candidate[side])
        rec = self.controller.subject_trim(self.kind, raw)
        initial = (rec or {}).get("keep") or self.controller.guess_subject_keep(raw, self.kind)
        title = QtWidgets.QLabel("%s 原写法：%s" % (label, raw))
        title.setProperty("role", "h3")
        title.setWordWrap(True)
        root.addWidget(title)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        lab = QtWidgets.QLabel("保留写法：")
        lab.setProperty("role", "field")
        row.addWidget(lab)
        edit = Input("填写保留写法（原写法里的连续片段）", initial)
        row.addWidget(edit, 1)
        root.addLayout(row)
        pv = QtWidgets.QLabel("")
        pv.setWordWrap(True)
        root.addWidget(pv)
        self.fields[side] = (edit, raw)
        self.previews[side] = pv
        if side == "left":
            self.left_input = edit
        else:
            self.right_input = edit
        edit.textChanged.connect(lambda _t, s=side: self._update_preview(s))
        edit.returnPressed.connect(self.confirm)
        self._update_preview(side)

    def _update_preview(self, side: str) -> None:
        t = theme.active_tokens()
        edit, raw = self.fields[side]
        pv = self.previews[side]
        keep = edit.text().strip()
        if keep == raw:
            pv.setStyleSheet("color:%s;" % t["MUTED"])
            pv.setText("→ 未裁剪：整段原位写法都参与替换")
        elif len(keep) >= 2 and keep in raw:
            pos = raw.find(keep)
            bits = []
            if pos > 0:
                bits.append("前面「%s」保留" % raw[:pos])
            if pos + len(keep) < len(raw):
                bits.append("后面「%s」保留" % raw[pos + len(keep):])
            pv.setStyleSheet("color:%s;" % t["ACCENT"])
            pv.setText("→ 只替换「%s」%s" % (keep, "；" + "，".join(bits) if bits else ""))
        else:
            pv.setStyleSheet("color:%s;" % t["DANGER"])
            pv.setText("保留写法必须是原写法里的连续片段（至少 2 个字）")

    def confirm(self) -> bool:
        t = theme.active_tokens()
        vals: Dict[str, str] = {}
        for edit, raw in self.fields.values():
            keep = edit.text().strip()
            if len(keep) < 2 or keep not in raw:
                self.error_label.setStyleSheet("color:%s;font-weight:600;" % t["DANGER"])
                self.error_label.setText(
                    "「%s」的保留写法必须是原写法里的连续片段（至少 2 个字）。" % raw)
                return False
        for side, (edit, _raw) in self.fields.items():
            vals[side] = edit.text().strip()
        merge = bool(self.merge_cb.isChecked())
        if merge and self.candidate["left"] != self.candidate["right"]:
            # 主写法允许括号/字母数字等机构名常见字符（旧口径只认汉字+间隔点，
            # 「北京例癸（广州）律师事务所」会被挡死 → 点确定没反应）
            if not is_valid_canonical(vals.get("left", "")):
                self.error_label.setStyleSheet("color:%s;font-weight:600;" % t["DANGER"])
                self.error_label.setText(
                    "同时合并的主写法：" + CANONICAL_HINT + "；\n"
                    "也可以先取消勾选“同时合并”，只保存裁剪规则，再用“其他名称…”设置主写法。")
                return False
        self.result_data = {
            "ok": True,
            "left": vals.get("left", self.candidate["left"]),
            "right": vals.get("right", self.candidate["right"]),
            "merge": bool(merge and self.candidate["left"] != self.candidate["right"]),
        }
        self.accept()
        return True


# ====================================================================== 复核台主窗
class EntityReviewWindow(ToolWindowBase):
    def __init__(self, controller: Optional[ReviewController] = None,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller or ReviewController()
        self.candidates: List[Dict[str, Any]] = []
        self._visible_indices: List[int] = []
        self.selected: Optional[Dict[str, Any]] = None
        self.occurrence_links: Dict[str, Dict[str, Any]] = {}
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self._finalized = False
        self._preview_dialog: Optional[PreviewResultDialog] = None
        self.last_preview_result: Any = None
        self._oplog_baseline = self._entity_snapshot()

        self.setWindowTitle("卷见 主体复核台")
        self.resize(1180, 760)
        self.setMinimumSize(960, 640)
        self._build_ui()
        self._start_poll()
        self._update_stats_label_empty()

    # ------------------------------------------------------------ 构建 UI
    def _button(self, text: str, cmd: Any, *, variant: str = "default",
                busy: bool = True) -> AppButton:
        btn = AppButton(text, variant=variant, size="small")
        btn.clicked.connect(cmd)
        if busy:
            self._busy_controls.append(btn)
        return btn

    def _build_ui(self) -> None:
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 12)
        lay.setSpacing(8)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        title = QtWidgets.QLabel("主体复核台")
        title.setProperty("role", "h1")
        sub = QtWidgets.QLabel("案件级归并 · 出现级改派 · 候选召回与导出")
        sub.setProperty("role", "muted")
        tcol.addWidget(title)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        self.stats_label = QtWidgets.QLabel("尚未载入卷宗")
        self.stats_label.setProperty("role", "muted")
        self.stats_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.stats_label.setWordWrap(False)
        head.addWidget(self.stats_label)
        lay.addLayout(head)

        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(6)
        self.open_btn = self._button("选择卷宗 MD", self.on_open_files, variant="primary")
        toolbar.addWidget(self.open_btn)
        self.load_reg_btn = self._button("载入实验映射", self.on_load_registry)
        toolbar.addWidget(self.load_reg_btn)
        self.save_reg_btn = self._button("保存实验映射", self.on_save_registry)
        toolbar.addWidget(self.save_reg_btn)
        self.restore_btn = self._button("恢复备份…", self.on_restore_backup)
        toolbar.addWidget(self.restore_btn)
        toolbar.addSpacing(12)
        doc_lab = QtWidgets.QLabel("卷宗")
        doc_lab.setProperty("role", "field")
        toolbar.addWidget(doc_lab)
        self.doc_combo = Select([])
        self.doc_combo.setMinimumWidth(170)
        toolbar.addWidget(self.doc_combo)
        self.preview_btn = self._button("生成脱敏预览", self.on_preview)
        toolbar.addWidget(self.preview_btn)
        self.export_btn = self._button("导出复核结果", self.on_export, variant="soft")
        toolbar.addWidget(self.export_btn)
        toolbar.addStretch(1)
        lay.addLayout(toolbar)

        warn = InfoBar(
            "实验工具：合并会改变主体关系。映射文件含原文，只能保存在私密目录；真实案件请逐对核验。",
            variant="warn")
        lay.addWidget(warn)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(4)

        left = Card("待确认候选", "搜索 / 筛选候选对；右键可快速处理", pad=10)
        left.setMinimumWidth(380)
        filt = QtWidgets.QHBoxLayout()
        filt.setSpacing(6)
        s_lab = QtWidgets.QLabel("搜索")
        s_lab.setProperty("role", "field")
        filt.addWidget(s_lab)
        self.search_input = Input("写法 / 理由 / 确认名")
        self.search_input.textChanged.connect(lambda _t: self._apply_filters())
        filt.addWidget(self.search_input, 1)
        self.status_filter = Select(list(STATUS_FILTER_KEYS.keys()))
        self.status_filter.setFixedWidth(104)
        self.status_filter.currentIndexChanged.connect(lambda _i: self._apply_filters())
        filt.addWidget(self.status_filter)
        left.body.addLayout(filt)
        self.batch_btn = self._button("选中项批量保留为不同主体", self.on_batch_separate,
                                      variant="soft", busy=False)
        left.add(self.batch_btn)
        self.table = DataTable(["状态", "两个写法", "候选理由"], [],
                               empty_text="尚未载入卷宗 — 点上方「选择卷宗 MD」载入同案 Markdown")
        self.table.set_multi_select(True)
        self.table.setMinimumHeight(260)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.Interactive)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(1, 168)
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_context_menu)
        left.add(self.table, 1)
        splitter.addWidget(left)

        right = Card("候选详情与证据", "", pad=12)
        right.setMinimumWidth(520)
        self.header_label = QtWidgets.QLabel("选择左侧候选后查看证据")
        self.header_label.setProperty("role", "h2")
        self.header_label.setWordWrap(True)
        right.add(self.header_label)
        self.code_label = QtWidgets.QLabel("")
        self.code_label.setWordWrap(True)
        right.add(self.code_label)
        self.identity_top_btn = AppButton("核验证件并确认同一主体", variant="soft", size="small")
        self.identity_top_btn.clicked.connect(self.on_identity_same)
        self.identity_top_btn.setVisible(False)
        right.add(self.identity_top_btn)
        self.identity_evidence_btn = AppButton("查看关联证件证据", variant="ghost", size="small")
        self.identity_evidence_btn.clicked.connect(self.show_identifier_evidence)
        self.identity_evidence_btn.setVisible(False)
        right.add(self.identity_evidence_btn)
        self.detail_view = QtWidgets.QTextBrowser()
        self.detail_view.setOpenLinks(False)
        self.detail_view.setOpenExternalLinks(False)
        self.detail_view.setFont(app_font(12))
        self.detail_view.anchorClicked.connect(self._on_anchor_clicked)
        self.detail_view.setMinimumHeight(220)
        right.add(self.detail_view, 1)

        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        self.identity_btn = self._button("证件核对：确认同一主体", self.on_identity_same,
                                         busy=False)
        self.identity_btn.setVisible(False)
        actions.addWidget(self.identity_btn)
        self.merge_a_btn = self._button("合并为 A", self.on_merge_a, busy=False)
        actions.addWidget(self.merge_a_btn)
        self.merge_b_btn = self._button("合并为 B", self.on_merge_b, busy=False)
        actions.addWidget(self.merge_b_btn)
        self.other_btn = self._button("其他名称…", self.on_custom_name, busy=False)
        actions.addWidget(self.other_btn)
        self.separate_btn = self._button("保留冲突", self.on_separate, busy=False)
        actions.addWidget(self.separate_btn)
        actions.addStretch(1)
        self.clear_btn = self._button("清除选择", self.on_clear_selection, variant="ghost",
                                      busy=False)
        actions.addWidget(self.clear_btn)
        right.body.addLayout(actions)

        actions2 = QtWidgets.QHBoxLayout()
        actions2.setSpacing(6)
        self.trim_btn = self._button("裁剪前缀 / 只留主体…", self.on_trim_subject, busy=False)
        actions2.addWidget(self.trim_btn)
        trim_hint = QtWidgets.QLabel("去掉误识别的前文（如“某某入住”）；替换时前缀原样保留")
        trim_hint.setProperty("role", "muted")
        trim_hint.setWordWrap(True)
        actions2.addWidget(trim_hint, 1)
        right.body.addLayout(actions2)
        self._set_decision_state(False)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([430, 700])
        lay.addWidget(splitter, 1)

        self.status_label = QtWidgets.QLabel("就绪。可用 --demo 启动合成演示。")
        self.status_label.setProperty("role", "muted")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

    def _update_stats_label_empty(self) -> None:
        if not self.candidates:
            self.stats_label.setText("尚未载入卷宗")

    # ------------------------------------------------------------ 忙碌 / 状态
    def _on_busy_changed(self, busy: bool) -> None:
        self._refresh_decision_buttons()

    def _refresh_decision_buttons(self) -> None:
        if not hasattr(self, "merge_a_btn"):
            return
        row_enabled = self.selected is not None and not self.busy
        split = bool(self.selected and (
            self.selected.get("status") == "split_review"
            or self.selected.get("decision") == "identity_same"))
        show_actions = row_enabled and not split
        for btn in (getattr(self, "merge_a_btn", None), getattr(self, "merge_b_btn", None),
                    getattr(self, "other_btn", None), getattr(self, "separate_btn", None),
                    getattr(self, "trim_btn", None)):
            if btn is not None:
                btn.setEnabled(bool(show_actions))
        for btn in (getattr(self, "identity_btn", None),
                    getattr(self, "identity_top_btn", None),
                    getattr(self, "identity_evidence_btn", None)):
            if btn is not None:
                btn.setEnabled(bool(row_enabled and split))
        if hasattr(self, "batch_btn"):
            self.batch_btn.setEnabled(not self.busy)

    def _set_decision_state(self, enabled: bool) -> None:
        for btn in (getattr(self, "merge_a_btn", None), getattr(self, "merge_b_btn", None),
                    getattr(self, "other_btn", None), getattr(self, "separate_btn", None),
                    getattr(self, "trim_btn", None)):
            if btn is not None:
                btn.setEnabled(bool(enabled))

    # ------------------------------------------------------------ 候选列表 / 筛选
    def _candidate_matches_filter(self, candidate: Dict[str, Any]) -> bool:
        key = STATUS_FILTER_KEYS.get(self.status_filter.currentText() if hasattr(self, "status_filter") else "全部")
        if key and candidate.get("status") != key:
            return False
        text = (self.search_input.text() if hasattr(self, "search_input") else "").strip().lower()
        if not text:
            return True
        hay = " ".join([
            str(candidate.get("left") or ""), str(candidate.get("right") or ""),
            str(candidate.get("reason") or ""), str(candidate.get("confirmation") or ""),
            str(candidate.get("canonical") or ""),
        ]).lower()
        return text in hay

    def _apply_filters(self) -> None:
        if not hasattr(self, "table"):
            return
        pair = None
        if self.selected:
            pair = [self.selected.get("left"), self.selected.get("right")]
        self._render_tree(select_first=pair is None, select_pair=pair)

    def _render_tree(self, select_first: bool = True,
                     select_pair: Optional[List[str]] = None) -> None:
        self.candidates = list(getattr(self.controller, "all_candidates", []) or [])
        self._visible_indices = []
        rows: List[List[Any]] = []
        for index, candidate in enumerate(self.candidates):
            if not self._candidate_matches_filter(candidate):
                continue
            self._visible_indices.append(index)
            status = str(candidate.get("status") or "")
            label = STATUS_LABEL.get(status, status)
            rows.append([
                (label, STATUS_VARIANTS.get(status, "muted")),
                "%s  ↔  %s" % (candidate.get("left", ""), candidate.get("right", "")),
                candidate.get("confirmation") or candidate.get("reason") or "",
            ])
        self.table.set_rows(rows)

        docs = [str(doc.doc_id) for doc in (self.controller.documents or [])]
        cur = self.doc_combo.currentText()
        self.doc_combo.blockSignals(True)
        try:
            idx = docs.index(cur) if cur in docs else 0
            self.doc_combo.set_items(docs, keep_index=idx)
        finally:
            self.doc_combo.blockSignals(False)

        stats = self.controller.stats()
        stat_text = (
            "卷宗 %(documents)d · 待复核 %(pending)d · 冲突 %(blocked)d · "
            "证件核对 %(split_review)d · 已确认 %(confirmed)d" % stats)
        if len(rows) != len(self.candidates):
            stat_text += " · 显示 %d/%d" % (len(rows), len(self.candidates))
        self.stats_label.setText(stat_text)

        target_row = -1
        if select_pair:
            want = set(select_pair)
            for row_i, cand_i in enumerate(self._visible_indices):
                item = self.candidates[cand_i]
                if {item.get("left"), item.get("right")} == want:
                    target_row = row_i
                    break
        elif select_first and rows:
            target_row = 0
        if target_row >= 0:
            self.table.select_row(target_row)
            self._on_table_selection()
        else:
            self.clear_detail()
        mapping = self.controller.registry_path or "尚未指定映射文件"
        unsaved = " · 决策未保存" if self.controller.dirty else ""
        self._set_status("映射：%s%s" % (mapping, unsaved))

    def refresh(self, select_first: bool = True,
                select_pair: Optional[List[str]] = None) -> None:
        self.candidates = list(getattr(self.controller, "all_candidates", []) or [])
        self._render_tree(select_first=select_first, select_pair=select_pair)

    def _on_table_selection(self, *_a) -> None:
        rows = self.table.selected_rows()
        if not rows:
            return
        row = rows[0]
        if 0 <= row < len(self._visible_indices):
            idx = self._visible_indices[row]
            if 0 <= idx < len(self.candidates):
                self.show_candidate(self.candidates[idx])

    def selected_candidates(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for row in self.table.selected_rows():
            if 0 <= row < len(self._visible_indices):
                idx = self._visible_indices[row]
                if 0 <= idx < len(self.candidates):
                    out.append(self.candidates[idx])
        return out

    def clear_detail(self) -> None:
        self.selected = None
        self.occurrence_links = {}
        self.header_label.setText("选择左侧候选后查看证据")
        self.code_label.setText("")
        self.detail_view.setHtml("")
        for btn in (self.identity_btn, self.identity_top_btn, self.identity_evidence_btn):
            btn.setVisible(False)
        self._set_decision_state(False)
        self._refresh_decision_buttons()

    # ------------------------------------------------------------ 详情（富文本 + 出现级链接）
    def _tokens(self) -> Dict[str, str]:
        return theme.active_tokens()

    def _append_samples_html(self, parts: List[str], title: str, raw: str,
                             samples: List[Dict[str, Any]]) -> None:
        t = self._tokens()
        parts.append(_color_html(_esc(title), t["ACCENT"], bold=True))
        parts.append(_color_html("点击下划线姓名，可只改派这一次出现，不影响其他位置。", t["MUTED"]))
        if not samples:
            parts.append(_color_html("未找到可直接展示的原文位置。", t["MUTED"]))
            return
        for sample in samples:
            state = self.controller.occurrence_state(sample)
            override = state.get("override")
            suffix = ""
            if override:
                suffix = " · 本次出现已改归 %s（%s）" % (
                    override.get("target_variant", ""), state.get("target_code") or "代号待定")
            meta = "%s · 第%s页 · %s · %s%s" % (
                sample.get("doc_id", ""), sample.get("page") or "?",
                sample.get("role") or "未标角色", sample.get("source") or "未知来源", suffix)
            parts.append(_color_html(_esc(meta), t["MUTED"]))
            key = str(len(self.occurrence_links))
            self.occurrence_links[key] = {"sample": sample, "candidate": self.selected}
            context = str(sample.get("context") or "")
            raw_text = str(sample.get("raw") or raw)
            off = int(sample.get("start", 0) or 0) - int(sample.get("context_start", 0) or 0)
            if not (0 <= off <= len(context) and context[off:off + len(raw_text)] == raw_text):
                found = context.find(raw_text)
                off = found if found >= 0 else -1
            if off >= 0:
                before = _esc(context[:off])
                after = _esc(context[off + len(raw_text):])
                link = '<a href="occ:%s" style="color:%s;text-decoration:underline;">%s</a>' % (
                    key, t["DANGER"], _esc(raw_text))
                body = before + link + after
            else:
                link = '<a href="occ:%s" style="color:%s;text-decoration:underline;">%s</a>' % (
                    key, t["DANGER"], _esc(raw_text))
                body = _esc(context) + link
            parts.append(_color_html(body, t["TEXT"]))

    def show_candidate(self, candidate: Dict[str, Any]) -> None:
        t = self._tokens()
        self.selected = candidate
        self.occurrence_links = {}
        self.header_label.setText("%s  ↔  %s" % (candidate.get("left", ""), candidate.get("right", "")))
        left_codes, right_codes = self.controller.candidate_codes(candidate)
        code_text = "当前代号：%s  /  %s" % (
            "、".join(left_codes) or "-", "、".join(right_codes) or "-")
        if candidate.get("status") == "confirmed":
            code_text += " · 已确认：%s" % candidate.get("confirmation", "")
        self.code_label.setText(code_text)
        self.code_label.setStyleSheet("color:%s;font-weight:600;" % t["ACCENT"])
        self.merge_a_btn.setText("合并为 A：%s" % candidate.get("left", ""))
        self.merge_b_btn.setText("合并为 B：%s" % candidate.get("right", ""))
        self.separate_btn.setText(
            "拆分为原写法" if candidate.get("decision") == "merge" else "保留冲突")

        parts: List[str] = []
        parts.append(_color_html(_esc("候选依据：%s" % candidate.get("reason", "")),
                                 t["ACCENT"], bold=True))
        if candidate.get("status") == "confirmed":
            parts.append(_color_html(
                _esc("当前决定：%s（可继续修改）" % candidate.get("confirmation", "")),
                t["ACCENT"], bold=True))
            if candidate.get("decision") == "merge":
                parts.append(_color_html("主写法只用于私密映射；脱敏正文仍统一使用代号。", t["MUTED"]))
        if candidate.get("conflict"):
            parts.append(_color_html(_esc("冲突提示：%s" % candidate["conflict"]), t["DANGER"]))
        parts.append(_color_html(
            _esc("涉及文档：%s" % "、".join(candidate.get("documents") or [])), t["MUTED"]))
        kind = candidate.get("kind") or "person"
        trims = []
        for side, label in (("left", "A"), ("right", "B")):
            if side == "right" and candidate.get("right") == candidate.get("left"):
                continue
            rec = self.controller.subject_trim(kind, candidate[side])
            if rec:
                trims.append((label, rec))
        if trims:
            parts.append(_color_html(
                "已裁剪前缀（合并/导出时只替换保留部分，前面的误识别信息原样保留）：",
                t["ACCENT"], bold=True))
            for label, rec in trims:
                why = []
                if rec.get("removed_prefix"):
                    why.append("截掉前面「%s」" % rec["removed_prefix"])
                if rec.get("removed_suffix"):
                    why.append("截掉后面「%s」" % rec["removed_suffix"])
                parts.append(_color_html(
                    _esc("%s：%s → 只保留「%s」%s" % (
                        label, rec.get("raw", ""), rec.get("keep", ""),
                        ("（" + "、".join(why) + "）") if why else "")), t["MUTED"]))
        self._append_samples_html(parts, "左侧写法的出现证据（最多 4 处）",
                                  candidate.get("left", ""), candidate.get("left_samples") or [])
        self._append_samples_html(parts, "右侧写法的出现证据（最多 4 处）",
                                  candidate.get("right", ""), candidate.get("right_samples") or [])
        if candidate.get("status") == "split_review":
            parts.append(_color_html("关联证件证据（用于核对，不代表姓名必须拆分）",
                                     t["ACCENT"], bold=True))
            for evidence in candidate.get("identifier_evidence") or []:
                parts.append(_color_html(_esc("%s · 第%s页 · %s" % (
                    evidence.get("doc_id", ""), evidence.get("page") or "?",
                    evidence.get("identifier", ""))), t["MUTED"]))
                parts.append(_color_html(_esc(evidence.get("context", "")), t["TEXT"]))
            parts.append(_color_html(
                "若确认是同名不同人，请点击上方具体姓名出现位置，选择“独立为新主体”。",
                t["DANGER"]))
        body = ('<div style="font-family:\'%s\';font-size:13px;color:%s;">%s</div>'
                % (theme.FONT_FAMILY, t["TEXT"], "".join(parts)))
        self.detail_view.setHtml(body)

        split = (candidate.get("status") == "split_review"
                 or candidate.get("decision") == "identity_same")
        for btn in (self.identity_btn, self.identity_top_btn, self.identity_evidence_btn):
            btn.setVisible(bool(split))
        self._set_decision_state(not split)
        self._refresh_decision_buttons()

    def show_identifier_evidence(self) -> None:
        found = self.detail_view.find("关联证件证据")
        if not found:
            self._info("暂无独立证件证据", "未提取到独立证件片段，请核对上方姓名出现的原文上下文。")
            return
        self._set_status("已定位到右侧“关联证件证据”区域")

    # ------------------------------------------------------------ 出现级链接 / 菜单
    def build_occurrence_menu(self, sample: Dict[str, Any],
                              candidate: Dict[str, Any]) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        head = menu.addAction("仅本次出现：%s · 第%s页" % (
            sample.get("raw", ""), sample.get("page") or "?"))
        head.setEnabled(False)
        if candidate.get("left") != candidate.get("right"):
            for side, label in (("left", "A"), ("right", "B")):
                target = candidate[side]
                act = menu.addAction("本次出现改归 %s：%s" % (label, target))
                act.triggered.connect(
                    lambda _c=False, s=sample, t=target: self.apply_occurrence_override(s, t))
            suggestions = self.controller.name_suggestions(candidate, limit=6)
            if suggestions:
                other = menu.addMenu("本次出现改归其他候选 C")
                for name in suggestions:
                    a = other.addAction(name)
                    a.triggered.connect(
                        lambda _c=False, s=sample, n=name: self.apply_occurrence_override(s, n))
        act_ind = menu.addAction("本次出现独立为新主体")
        act_ind.triggered.connect(lambda _c=False, s=sample: self.create_independent_occurrence(s))
        existing = self.controller.occurrence_subject_options(sample)
        if existing:
            sub = menu.addMenu("改归已新建独立主体")
            for item in existing:
                a = sub.addAction(item["code"])
                a.triggered.connect(
                    lambda _c=False, s=sample, sid=item["subject_id"]:
                    self.assign_independent_occurrence(s, sid))
        if self.controller.occurrence_state(sample).get("override"):
            menu.addSeparator()
            act_reset = menu.addAction("恢复这一次出现的组级决定")
            act_reset.triggered.connect(
                lambda _c=False, s=sample: self.clear_occurrence_override(s))
        return menu

    def _on_anchor_clicked(self, url: Any) -> None:
        text = url.toString() if hasattr(url, "toString") else str(url)
        if not text.startswith("occ:"):
            return
        link = self.occurrence_links.get(text[4:])
        if not link:
            return
        menu = self.build_occurrence_menu(link["sample"], link["candidate"])
        self._last_menu = menu
        try:
            menu.exec(QtGui.QCursor.pos())
        finally:
            menu.deleteLater()

    def apply_occurrence_override(self, sample: Dict[str, Any], target: str) -> None:
        if self.busy:
            return
        try:
            self.controller.set_occurrence_override(sample, target)
            state = self.controller.occurrence_state(sample)
            pair = [self.selected["left"], self.selected["right"]]
            self.refresh(select_pair=pair)
            if (state.get("override") or {}).get("target_mode") == "same_group_name":
                self._set_status("已确认本次写法按 %s 解释；同属一组，代号不变" % target)
            else:
                self._set_status("已只改派这一次出现到 %s；其他出现位置不变" % target)
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法改派本次出现", str(exc))

    def create_independent_occurrence(self, sample: Dict[str, Any]) -> None:
        ok = ModalDialog.confirm(
            self, "确认同名不同人",
            "仅为这一次出现创建独立主体和新代号。其他出现位置不会自动改变。是否继续？",
            ok_text="继续", danger=False)
        if not ok:
            return
        try:
            subject = self.controller.create_independent_occurrence(sample)
            pair = [self.selected["left"], self.selected["right"]]
            self.refresh(select_pair=pair)
            self._set_status("本次出现已独立为 %s" % subject["code"])
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法新建主体", str(exc))

    def assign_independent_occurrence(self, sample: Dict[str, Any], subject_id: str) -> None:
        if self.busy:
            return
        try:
            self.controller.assign_occurrence_subject(sample, subject_id)
            pair = [self.selected["left"], self.selected["right"]]
            self.refresh(select_pair=pair)
            self._set_status("本次出现已归入所选独立主体")
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法归入独立主体", str(exc))

    def clear_occurrence_override(self, sample: Dict[str, Any]) -> None:
        if self.busy:
            return
        try:
            self.controller.clear_occurrence_override(sample)
            pair = [self.selected["left"], self.selected["right"]]
            self.refresh(select_pair=pair)
            self._set_status("这一次出现已恢复组级决定")
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法恢复", str(exc))

    # ------------------------------------------------------------ 列表右键菜单
    def build_candidate_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        cand = self.selected
        if self.busy:
            hint = menu.addAction("后台处理中，请稍候…")
            hint.setEnabled(False)
            return menu
        if not cand:
            return menu
        if (cand.get("status") == "split_review"
                or cand.get("decision") == "identity_same"):
            a1 = menu.addAction("核验证件并确认同一主体")
            a1.triggered.connect(lambda _c=False: self.on_identity_same())
            a2 = menu.addAction("查看关联证件证据")
            a2.triggered.connect(lambda _c=False: self.show_identifier_evidence())
            return menu
        a = menu.addAction("合并为 A：%s" % cand.get("left", ""))
        a.triggered.connect(lambda _c=False: self.on_merge_a())
        b = menu.addAction("合并为 B：%s" % cand.get("right", ""))
        b.triggered.connect(lambda _c=False: self.on_merge_b())
        suggestions = self.controller.name_suggestions(cand, limit=6)
        if suggestions:
            sub = menu.addMenu("合并并确认其他近似名称")
            for name in suggestions:
                act = sub.addAction(name)
                act.triggered.connect(
                    lambda _c=False, n=name: self.on_custom_name(n))
        a_other = menu.addAction("自定义确认名称…")
        a_other.triggered.connect(lambda _c=False: self.on_custom_name())
        a_trim = menu.addAction("裁剪前缀 / 只留主体…")
        a_trim.triggered.connect(lambda _c=False: self.on_trim_subject())
        menu.addSeparator()
        a_sep = menu.addAction(
            "拆分为原写法" if cand.get("decision") == "merge" else "保留冲突")
        a_sep.triggered.connect(lambda _c=False: self.on_separate())
        return menu

    def _table_context_menu(self, pos: QtCore.QPoint) -> None:
        if self.busy:
            return
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        row = idx.row()
        if not (0 <= row < len(self._visible_indices)):
            return
        cand = self.candidates[self._visible_indices[row]]
        self.table.select_row(row)
        self.show_candidate(cand)
        menu = self.build_candidate_menu()
        self._last_menu = menu
        try:
            menu.exec(self.table.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    # ------------------------------------------------------------ 选择 / 批量
    def on_clear_selection(self) -> None:
        self.table.clearSelection()
        self.clear_detail()

    def on_batch_separate(self) -> None:
        if self.busy:
            return
        chosen: List[Tuple[str, str]] = []
        skipped_split = 0
        for candidate in self.selected_candidates():
            if candidate.get("status") == "split_review":
                skipped_split += 1
                continue
            chosen.append((candidate["left"], candidate["right"]))
        if not chosen:
            self._set_status(
                "请先在左侧选中待确认候选（证件核对待单独核验，不能批量处理）"
                if skipped_split else "请先在左侧选中要批量处理的候选")
            return
        extra = ("（另有 %d 项证件核对待单独处理，已跳过）\n" % skipped_split
                 if skipped_split else "")
        ok = ModalDialog.confirm(
            self, "批量保留为不同主体",
            "将对选中的 %d 个候选项应用「保留冲突 / 保留为不同主体」。\n%s是否继续？"
            % (len(chosen), extra),
            ok_text="继续", danger=False)
        if not ok:
            return
        done, errors = 0, []
        for left, right in chosen:
            current = next((c for c in self.controller.all_candidates
                            if c.get("left") == left and c.get("right") == right), None)
            if current is None or current.get("status") == "split_review":
                continue
            try:
                self.controller.decide(current, "separate")
                done += 1
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                errors.append("%s ↔ %s：%s" % (left, right, exc))
        self.refresh(select_first=False)
        self._record_oplog("批量保留为不同主体 %d 项" % done)
        msg = "已批量确认 %d 项：保留为不同主体" % done
        if errors:
            msg += "；失败 %d 项" % len(errors)
        self._set_status(msg)

    # ------------------------------------------------------------ 打开 / 载入 / 保存 / 备份
    def _info(self, title: str, message: str) -> None:
        QtWidgets.QMessageBox.information(self, title, message)

    def _error(self, title: str, message: str) -> None:
        QtWidgets.QMessageBox.warning(self, title, message)

    def on_open_files(self) -> None:
        if self.busy:
            return
        if self.controller.dirty and not ModalDialog.confirm(
                self, "放弃未保存决策",
                "当前有未保存的复核决策。继续载入新卷宗会丢失这些决策，是否继续？",
                ok_text="继续载入", danger=True):
            return
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "选择同案卷宗 Markdown", "",
            "Markdown (*.md);;所有文件 (*.*)")
        if not paths:
            return
        self._set_busy(True, "正在抽取候选，首次处理大卷需要几秒……")

        def worker() -> None:
            try:
                documents = self.controller.documents_from_paths(list(paths))
                self.controller.set_documents(documents)
                self.events.put(("refresh", "已载入 %d 份卷宗" % len(documents)))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def on_load_registry(self) -> None:
        if self.busy:
            return
        if self.controller.dirty and not ModalDialog.confirm(
                self, "放弃未保存决策",
                "载入另一份映射会丢失当前未保存决策。是否继续？",
                ok_text="继续载入", danger=True):
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "载入案件级实验映射", "",
            "实验映射 (*.json);;所有文件 (*.*)")
        if not path:
            return
        self._set_busy(True, "正在载入映射并重算主体关系……")

        def worker() -> None:
            try:
                self.controller.load_registry(path)
                self.events.put(("refresh", "映射已载入"))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def on_restore_backup(self, backup_path: Optional[str] = None) -> None:
        if self.busy:
            return
        target = self.controller.registry_path or ""
        if not target:
            self._info("还没有映射文件", "先保存过一次实验映射（产生备份）后才能恢复。")
            return
        backups = list_backups(target)
        if not backups:
            self._info(
                "没有可恢复的备份",
                "当前映射位置还没有历史备份。\n每次保存映射时会自动把上一版备份到同目录的"
                "「备份」文件夹（保留最近 10 份）。")
            return
        chosen = backup_path
        if not chosen:
            labels = []
            for path in backups:
                try:
                    stat = os.stat(path)
                    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
                    size = "%.1f KB" % (stat.st_size / 1024.0)
                except OSError:
                    when, size = "?", "?"
                labels.append("%s · %s · %s" % (when, size, os.path.basename(path)))
            label, ok = QtWidgets.QInputDialog.getItem(
                self, "恢复映射备份", "选择要恢复的备份（新 → 旧）", labels, 0, False)
            if not ok:
                return
            try:
                chosen = backups[labels.index(label)]
            except Exception:  # 兜底：保存/写入失败不阻断主流程
                return
        if not ModalDialog.confirm(
                self, "确认恢复备份",
                "将把这份备份载入到当前复核台（原映射文件在你点「保存实验映射」前不会被改写）：\n%s\n\n"
                "当前未保存的决策会丢失。是否继续？" % os.path.basename(chosen),
                ok_text="恢复", danger=True):
            return
        self._set_busy(True, "正在恢复映射备份……")

        def worker(backup: str = chosen, dst: str = target) -> None:
            try:
                self.controller.restore_registry(backup, dst)
                self.events.put(("restored", backup))
            except Exception as exc:  # 兜底：保存/写入失败不阻断主流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def on_save_registry(self) -> None:
        if not self.controller.prepared:
            self._info("尚无数据", "请先载入卷宗。")
            return
        base = os.path.dirname(self.controller.registry_path) if self.controller.registry_path else ""
        default = os.path.join(base, "案件级实体映射.json") if base else "案件级实体映射.json"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "保存到私密目录", default, "实验映射 (*.json);;所有文件 (*.*)")
        if not path:
            return
        if not ModalDialog.confirm(
                self, "确认保存敏感映射",
                "该文件包含原始姓名、变体、角色和复核决策，等同敏感卷宗材料。\n"
                "请确认保存位置不会同步或外发。是否继续？",
                ok_text="保存", danger=False):
            return
        self._set_busy(True, "正在保存实验映射……")

        def worker(dst: str = path) -> None:
            try:
                self.controller.save_registry(dst)
                self.events.put(("saved", dst))
            except Exception as exc:  # 兜底：保存/写入失败不阻断主流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------ 操作记录
    def _entity_snapshot(self) -> Dict[str, Any]:
        data = getattr(getattr(self.controller, "engine", None), "registry", None)
        data = getattr(data, "data", {}) or {}
        decisions = {}
        for item in data.get("review_decisions", []) or []:
            key = (item.get("kind"), item.get("left"), item.get("right"))
            decisions[key] = {"decision": item.get("decision"), "canonical": item.get("canonical")}
        overrides = {}
        for item in data.get("occurrence_overrides", []) or []:
            key = (item.get("doc_id"), item.get("start"), item.get("end"), item.get("raw"))
            overrides[key] = (item.get("target_variant"), item.get("target_mode"))
        trims = {}
        for item in data.get("subject_trims", []) or []:
            trims[(item.get("kind"), item.get("raw"))] = item.get("keep")
        return {"decisions": decisions, "overrides": overrides, "trims": trims,
                "subjects": len(data.get("subjects", {}) or {})}

    def _record_oplog(self, action: str = "") -> None:
        try:
            snap = self._entity_snapshot()
            base = getattr(self, "_oplog_baseline", None) or {
                "decisions": {}, "overrides": {}, "trims": {}}
            changes: List[str] = []
            labels = {"merge": "合并为同一主体", "separate": "保留为不同主体",
                      "identity_same": "核验证件后确认同一主体"}
            for key, cur in snap["decisions"].items():
                if base["decisions"].get(key) == cur:
                    continue
                _kind, left, right = key
                d = cur.get("decision") or "未定"
                text = "%s / %s：%s" % (left, right, labels.get(d, d))
                if cur.get("canonical"):
                    text += "（名称：%s）" % cur["canonical"]
                changes.append(text)
            modes = {"same_group_name": "同组名称确认",
                     "cross_group_subject": "改派到另一主体",
                     "new_independent_subject": "新建独立主体"}
            for key, cur in snap["overrides"].items():
                if base["overrides"].get(key) == cur:
                    continue
                _doc, _s, _e, raw = key
                changes.append("出现级调整：「%s」→「%s」（%s）" % (
                    raw, cur[0], modes.get(cur[1], cur[1] or "出现级覆盖")))
            for key, cur in (snap.get("trims") or {}).items():
                if (base.get("trims") or {}).get(key) == cur:
                    continue
                _kind, raw = key
                if cur:
                    changes.append("裁剪前缀：「%s」→ 只保留「%s」" % (raw, cur))
                else:
                    changes.append("取消裁剪：「%s」" % raw)
            explicit = getattr(self.controller, "registry_path", "") or ""
            self._oplog_baseline = snap
            if not changes and not action:
                return
            docs = [getattr(d, "doc_id", "") for d in (getattr(self.controller, "documents", []) or [])]
            docs = [d for d in docs if d]
            title = docs[0] if docs else "主体复核"
            if len(docs) > 1:
                title = "%s 等 %d 份" % (docs[0], len(docs))
            summary = "本次复核调整 %d 项" % len(changes)
            if action:
                summary += " · " + action
            details = {"修改明细": changes, "文书": docs,
                       "主体总数": snap["subjects"], "映射文件": explicit}
            oplog.record("主体复核", title, summary, details)
        except Exception as exc:  # 兜底：操作记录写入失败不阻断复核，但留痕到 oplog_errors.log（P3-5）
            oplog.note_error("操作记录写入失败（主体复核）：%r" % (exc,))

    # ------------------------------------------------------------ 复核决定
    def on_identity_same(self) -> None:
        if self.busy or not self.selected:
            return
        ok = ModalDialog.confirm(
            self, "确认证件核对结果",
            "请确认你已核对关联证件证据，并判断这些出现位置仍属于同一主体。\n"
            "该决定不会拆分姓名，也不会改变现有代号。",
            ok_text="确认同一主体", danger=False)
        if not ok:
            return
        self._apply_decision("identity_same")

    def on_merge(self) -> None:
        self.on_merge_a()

    def on_merge_a(self) -> None:
        self._on_merge_choice("left")

    def on_merge_b(self) -> None:
        self._on_merge_choice("right")

    def _on_merge_choice(self, side: str) -> None:
        if self.busy or not self.selected:
            return
        candidate = self.selected
        canonical = candidate[side]
        ok = ModalDialog.confirm(
            self, "确认主体合并",
            "请确认你已经看过上下文，并判断下面两个写法指向同一现实主体：\n\n"
            "A：%s\nB：%s\n\n主写法选择：%s\n"
            "合并后本案各卷共用代号；主写法仅用于私密映射。"
            % (candidate["left"], candidate["right"], canonical),
            ok_text="确认合并", danger=False)
        if not ok:
            return
        self._apply_decision("merge", canonical)

    def on_custom_name(self, name: Optional[str] = None) -> None:
        if self.busy or not self.selected or self.selected.get("status") == "split_review":
            return
        candidate = self.selected
        if name is None:
            suggestions = self.controller.name_suggestions(candidate)
            name, ok = QtWidgets.QInputDialog.getText(
                self, "自定义确认名称",
                "输入这两个 OCR 写法实际对应的正确姓名。\n卷内相近名称：%s"
                % ("、".join(suggestions) or "无"),
                text=(suggestions[0] if suggestions else ""))
            if not ok:
                return
        if not name:
            return
        name = name.strip()
        if not is_valid_canonical(name):
            self._error("名称格式不正确", CANONICAL_HINT)
            return
        ok = ModalDialog.confirm(
            self, "确认名称 C",
            "A：%s\nB：%s\n确认名称：%s\n\n"
            "若确认名称已是卷内主体，将一并归并；若它在原文出现，也会纳入同一代号替换。\n"
            "正确姓名只写入私密映射，不会写回脱敏正文。"
            % (candidate["left"], candidate["right"], name),
            ok_text="确认", danger=False)
        if not ok:
            return
        self._apply_decision("merge", name)

    def on_separate(self) -> None:
        if self.busy or not self.selected:
            return
        if self.selected.get("decision") == "merge" and not ModalDialog.confirm(
                self, "拆分为原写法",
                "将按合并前快照恢复两个主体的原代号和变体归属。是否继续？",
                ok_text="拆分", danger=False):
            return
        self._apply_decision("separate")

    def _apply_decision(self, decision: str, canonical: Optional[str] = None) -> None:
        if self.busy:
            # 后台在跑（预览/导出/载入/备份）时不允许改决策：否则导出渲染与敏感
            # 映射会来自两个不同快照（第二轮审查 P1-9）。
            return
        try:
            candidate = self.selected
            if not candidate:
                return
            pair = [candidate["left"], candidate["right"]]
            self.controller.decide(candidate, decision, canonical=canonical)
            self.refresh(select_pair=pair)
            action = ("已确认·复核为%s" % canonical if decision == "merge"
                      else "已确认·证件核对为同一主体" if decision == "identity_same"
                      else "已确认·保留冲突，原写法已恢复")
            self._set_status("%s；%s" % (
                action, "决策已写入映射" if self.controller.registry_path else "决策尚未保存"))
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法应用决策", str(exc))

    # ------------------------------------------------------------ 裁剪前缀
    def _ask_trim_dialog(self, candidate: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        dlg = TrimSubjectDialog(self, candidate, self.controller)
        dlg.exec()
        return dlg.result_data if dlg.result_data else None

    def on_trim_subject(self, _candidate: Optional[Dict[str, Any]] = None) -> None:
        if self.busy or not self.selected or self.selected.get("status") == "split_review":
            return
        candidate = self.selected
        ans = self._ask_trim_dialog(candidate)
        if not ans:
            return
        kind = candidate.get("kind") or "person"
        pair = [candidate["left"], candidate["right"]]
        items = [(kind, candidate["left"], ans["left"])]
        if candidate["right"] != candidate["left"]:
            items.append((kind, candidate["right"], ans["right"]))
        try:
            self.controller.set_subject_trims(items)
            did_merge = False
            if ans.get("merge") and candidate["left"] != candidate["right"]:
                current = next(
                    (c for c in self.controller.all_candidates
                     if c.get("kind") == kind and c.get("left") == pair[0]
                     and c.get("right") == pair[1]), None)
                if current is None:
                    raise ValueError("候选已刷新，请重新选择后再试")
                self.controller.decide(current, "merge", canonical=ans["left"])
                did_merge = True
            self.refresh(select_pair=pair)
            self._record_oplog("裁剪前缀" + ("并合并" if did_merge else ""))
            if did_merge:
                self._set_status(
                    "已裁剪前缀并合并为同一主体（主写法：%s）；正文只替换保留部分，前缀原样保留"
                    % ans["left"])
            else:
                self._set_status(
                    "已保存裁剪规则：合并/导出时只替换保留部分，前缀原样保留；候选状态未变")
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._error("无法裁剪主体", str(exc))

    # ------------------------------------------------------------ 预览 / 导出
    def on_preview(self) -> None:
        if self.busy or not self.controller.prepared or not self.doc_combo.currentText():
            return
        doc_id = self.doc_combo.currentText()
        self._set_busy(True, "正在生成当前卷脱敏预览……")

        def worker() -> None:
            try:
                result = self.controller.render(doc_id)
                self.events.put(("preview", doc_id, result))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _show_preview(self, doc_id: str, result: Any) -> None:
        self.last_preview_result = result
        old = self._preview_dialog
        if old is not None:
            try:
                old.close()
                old.deleteLater()
            except Exception:  # 兜底：非关键失败忽略
                pass
        dlg = PreviewResultDialog(self, doc_id, result)
        self._preview_dialog = dlg
        try:
            dlg.destroyed.connect(
                lambda *_a, d=dlg: setattr(self, "_preview_dialog", None)
                if getattr(self, "_preview_dialog", None) is d else None)
        except Exception:  # 兜底：非关键失败忽略
            pass
        dlg.show()
        dlg.raise_()

    def on_export(self) -> None:
        if self.busy or not self.controller.prepared:
            return
        ok = ModalDialog.confirm(
            self, "确认导出（含敏感映射）",
            "导出目录将生成：\n"
            "· 脱敏稿与脱敏说明（仅当无点名保留、无疑似项、无原值泄漏/启用规则残"
            "留且自检通过时才可外发）\n"
            "· 案件级敏感映射.md（含原始姓名、变体与复核决定，仅限本机）\n"
            "· 导出清单.json\n\n"
            "导出前会自动预检：命中上述任一项时默认阻断正式导出，届时可显式确认"
            "改存「待复核导出」（文件名与清单标注【未通过自检】，仅限本机复核）。\n"
            "整个导出目录请勿直接外发，外发时只拿通过自检的脱敏稿与说明。\n是否继续导出？",
            ok_text="继续导出", danger=False)
        if not ok:
            return
        base = os.path.dirname(self.controller.registry_path) if self.controller.registry_path else ""
        if not base:
            base = QtWidgets.QFileDialog.getExistingDirectory(self, "选择复核结果保存目录")
        if not base:
            return
        outdir = os.path.join(base, "导出")
        self._set_busy(True, "正在预检并导出复核结果……")

        def worker() -> None:
            try:
                manifest = export_case(self.controller, outdir)
                self.events.put(("export", outdir, manifest))
            except ExportBlockedError as exc:
                self.events.put(("export_blocked", base, exc))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.events.put(("error", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _open_dir(self, path: str) -> None:
        try:
            if os.name == "nt" and hasattr(os, "startfile"):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                from mineru_core import open_path
                open_path(path)
        except (OSError, ImportError):  # 兜底：非关键失败忽略
            pass

    # ------------------------------------------------------------ 后台事件轮询
    def _on_poll(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                return
            kind = event[0]
            self._set_busy(False)
            if kind == "refresh":
                self.refresh()
                self._set_status(event[1])
            elif kind == "saved":
                path = event[1] if len(event) > 1 else ""
                self.refresh(select_first=False)
                self._record_oplog("已保存映射")
                self._set_status("实验映射已保存：%s" % path)
            elif kind == "restored":
                chosen = event[1] if len(event) > 1 else ""
                self.refresh(select_first=False)
                self._record_oplog("已恢复映射备份")
                self._set_status("已恢复备份：%s；确认无误后点「保存实验映射」写回原文件"
                                 % os.path.basename(chosen))
            elif kind == "preview":
                self._show_preview(event[1], event[2])
                self._set_status("脱敏预览已生成，未写入文件")
            elif kind == "export_blocked":
                base, exc = event[1], event[2]
                details = getattr(exc, "details", {}) or {}
                lines = ["· %s：%s" % (item.get("doc_id"), item.get("text") or "")
                         for item in (details.get("documents") or [])]
                blocker_desc = "、".join(lines) if lines else "存在未通过自检项"
                self._set_status("正式导出已阻断：" + blocker_desc)
                msg = (
                    "预检发现以下问题，正式导出已默认阻断：\n\n%s\n\n"
                    "· 「点名保留 / 疑似未脱敏」两节会列出原文；\n"
                    "· 有原值泄漏或启用规则残留时，脱敏稿本身也不可外发。\n\n"
                    "是否改为导出到「%s」？\n"
                    "该目录的文件名与清单会显著标注%s，仅限本机复核，不得外发。"
                    % (blocker_desc, FORCE_DIRNAME, UNVERIFIED_TAG))
                if ModalDialog.confirm(
                        self, "预检未通过：正式导出已被阻断", msg,
                        ok_text="导出待复核版本", cancel_text="取消", danger=True):
                    forced_dir = os.path.join(base, FORCE_DIRNAME)
                    self._set_busy(True, "正在导出待复核版本（未通过自检，仅限本机）……")

                    def force_worker(target: str = forced_dir) -> None:
                        try:
                            manifest = export_case(self.controller, target,
                                                   force_unverified=True)
                            self.events.put(("export", target, manifest))
                        except Exception as exc2:  # 兜底：异常降级，继续后续流程
                            self.events.put(("error", str(exc2)))
                    threading.Thread(target=force_worker, daemon=True).start()
            elif kind == "export":
                outdir, manifest = event[1], event[2]
                forced = bool(manifest.get("forced_unverified"))
                self._record_oplog(
                    "已导出复核结果（未通过自检，仅限本机）" if forced else "已导出复核结果")
                self._set_status(
                    ("未通过自检导出（仅限本机）：" if forced else "复核结果已导出：") + outdir)
                sensitive = manifest.get("sensitive_mapping") or os.path.join(
                    outdir, "案件级敏感映射.md")
                if forced:
                    title = "导出完成（未通过自检 · 仅限本机，不得外发）"
                    body = (
                        "状态：%s\n\n"
                        "⚠ 本次为人工确认后的强制导出：\n  %s\n"
                        "文件名与清单已标注%s；仅限本机复核，不得外发。\n\n"
                        "⚠ 导出目录里含敏感映射文件：\n  %s\n"
                        "（含原始姓名、变体与复核决定，切勿随脱敏稿一起外发）\n\n"
                        "是否打开导出目录？"
                        % (manifest.get("status"), manifest.get("warning") or "-",
                           UNVERIFIED_TAG, sensitive))
                else:
                    title = "导出完成（含敏感映射，外发前必看）"
                    body = (
                        "状态：%s\n\n"
                        "脱敏稿与脱敏说明仅在状态为 verified（无点名保留、无疑似项、"
                        "无原值泄漏/启用规则残留且自检通过）时可外发。\n\n"
                        "⚠ 导出目录里含敏感映射文件：\n  %s\n"
                        "（含原始姓名、变体与复核决定，切勿随脱敏稿一起外发）\n\n"
                        "外发时只拿通过自检的脱敏稿与脱敏说明；整个导出目录只留在本机。\n\n"
                        "是否打开导出目录？" % (manifest.get("status"), sensitive))
                if ModalDialog.confirm(self, title, body, ok_text="打开导出目录",
                                       cancel_text="关闭", danger=False):
                    self._open_dir(outdir)
            elif kind == "error":
                self._error("操作失败", str(event[1] if len(event) > 1 else ""))
                self._set_status("操作失败：" + str(event[1] if len(event) > 1 else ""))

    # ------------------------------------------------------------ 关闭
    def _on_cleanup(self) -> None:
        if getattr(self.controller, "recorder", None) and not self._finalized:
            try:
                self.controller.recorder.finalize(
                    self.controller,
                    "closed_with_unsaved_changes" if self.controller.dirty else "closed")
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
            self._finalized = True

    def shutdown(self, force: bool = False) -> bool:
        if self.controller.dirty and not force and not ModalDialog.confirm(
                self, "决策尚未保存",
                "关闭窗口会丢失未保存的复核决策。是否仍然关闭？",
                ok_text="仍然关闭", danger=True):
            return False
        self._record_oplog("关闭复核台")
        self._cleanup()
        self._allow_close = True
        self.close()
        return True

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if getattr(self, "_allow_close", False):
            self._cleanup()
            event.accept()
            return
        if self.busy and not ModalDialog.confirm(
                self, "后台处理中",
                "后台任务仍在进行（预览/导出/载入/备份）。现在关闭会丢弃它在完成后的"
                "结果展示；已开始的导出仍可能把文件写完。\n\n确定关闭？",
                ok_text="仍然关闭", danger=True):
            event.ignore()
            return
        if self.controller.dirty and not ModalDialog.confirm(
                self, "决策尚未保存",
                "关闭窗口会丢失未保存的复核决策。是否仍然关闭？",
                ok_text="仍然关闭", danger=True):
            event.ignore()
            return
        self._record_oplog("关闭复核台")
        self._cleanup()
        event.accept()


# ====================================================================== 入口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="卷见 主体复核台（Qt 版）")
    parser.add_argument("--demo", action="store_true", help="载入合成演示数据")
    parser.add_argument("--md", nargs="*", default=[], help="载入同案 Markdown 文件")
    parser.add_argument("--registry", default="", help="载入已有实验映射 JSON")
    parser.add_argument("--trial-dir", default="", help="私密试验记录目录")
    parser.add_argument("--recall-v2", action="store_true", help="启用结构化候选召回增强")
    return parser


def build_controller(args: argparse.Namespace) -> ReviewController:
    recorder = TrialRecorder(args.trial_dir) if args.trial_dir else None
    if recorder:
        recorder.record("session_started", demo=args.demo, md=args.md,
                        registry=args.registry, trial_dir=args.trial_dir,
                        recall_v2=args.recall_v2)
    controller = ReviewController(args.registry or None, recorder=recorder)
    if args.registry:
        controller.load_registry(args.registry)
    if args.demo:
        controller.set_documents(demo_documents())
    elif args.md:
        documents = controller.documents_from_paths(args.md)
        if args.recall_v2:
            for document in documents:
                document.opts["recall_v2"] = True
        controller.set_documents(documents)
    return controller


def run_app(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
    controller = build_controller(args)
    app = create_application([sys.argv[0]], enable_exception_hook=True)
    win = EntityReviewWindow(controller)
    win.show()
    if controller.prepared:
        win.refresh()
    return int(app.exec())


def main(argv: Optional[List[str]] = None) -> int:
    return run_app(argv)


if __name__ == "__main__":
    raise SystemExit(main())
