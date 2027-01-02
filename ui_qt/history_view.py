# -*- coding: utf-8 -*-
"""操作记录页（旧 Tk ``on_history`` 的 Qt 版）。

读取本机 ``操作记录.jsonl``（DPAPI 加密由 activity_log 处理）：按类型 / 案件 /
日期筛选，右侧查看详情，支持导出（明文先提醒）、删除选中与清空。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtWidgets

import activity_log

from . import theme
from .widgets import AppButton, Card, DataTable, Input, ModalDialog, Select


def record_detail_text(rec: Dict[str, Any]) -> str:
    """一条操作记录 → 右侧详情可读文本（含明细 JSON）。"""
    lines = [
        "%s · %s" % (rec.get("kind", ""), rec.get("title", "")),
        "时间：%s" % rec.get("time", ""),
        "案件：%s" % (rec.get("case") or "—"),
        "摘要：%s" % (rec.get("summary") or "—"),
    ]
    details = rec.get("details") or {}
    if isinstance(details, dict) and details:
        lines.append("")
        lines.append("明细：")
        try:
            pretty = json.dumps(details, ensure_ascii=False, indent=2, default=str)
        except (TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
            pretty = str(details)
        lines.extend(pretty.splitlines())
    return "\n".join(lines)


class HistoryView(QtWidgets.QWidget):
    statusMessage = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, *,
                 log_module: Any = None) -> None:
        super().__init__(parent)
        self._log = log_module or activity_log
        self.records: List[Dict[str, Any]] = []
        self._all_cases: List[str] = []
        self._loading = False
        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)

        head = QtWidgets.QHBoxLayout()
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        title = QtWidgets.QLabel("操作记录")
        title.setProperty("role", "h1")
        sub = QtWidgets.QLabel(
            "解析 / 脱敏 / OCR 校阅 / 主体复核 / 卷宗速查 的本地留痕"
            "（含原文修改，仅本机保存）")
        sub.setProperty("role", "muted")
        tcol.addWidget(title)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        self.refresh_btn = AppButton("刷新", variant="ghost", size="small")
        self.refresh_btn.clicked.connect(lambda: self.reload())
        head.addWidget(self.refresh_btn)
        self.export_btn = AppButton("导出…", variant="ghost", size="small")
        self.export_btn.clicked.connect(self._export)
        head.addWidget(self.export_btn)
        self.delete_btn = AppButton("删除选中", variant="ghost", size="small")
        self.delete_btn.clicked.connect(self._delete_selected)
        head.addWidget(self.delete_btn)
        self.clear_btn = AppButton("清空", variant="danger", size="small")
        self.clear_btn.clicked.connect(self._clear_all)
        head.addWidget(self.clear_btn)
        lay.addLayout(head)

        # ---- 筛选条
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(6)
        k_lab = QtWidgets.QLabel("类型")
        k_lab.setProperty("role", "field")
        bar.addWidget(k_lab)
        kinds = ["全部"] + [str(k) for k in getattr(self._log, "KINDS", ())]
        self.kind_select = Select(kinds)
        self.kind_select.setFixedWidth(120)
        self.kind_select.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.kind_select)
        c_lab = QtWidgets.QLabel("案件")
        c_lab.setProperty("role", "field")
        bar.addWidget(c_lab)
        self.case_select = Select(["全部案件"])
        self.case_select.setMinimumWidth(150)
        self.case_select.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.case_select)
        d_lab = QtWidgets.QLabel("日期")
        d_lab.setProperty("role", "field")
        bar.addWidget(d_lab)
        self.from_input = Input("YYYY-MM-DD")
        self.from_input.setFixedWidth(118)
        self.from_input.returnPressed.connect(self.reload)
        bar.addWidget(self.from_input)
        to_lab = QtWidgets.QLabel("至")
        to_lab.setProperty("role", "muted")
        bar.addWidget(to_lab)
        self.to_input = Input("YYYY-MM-DD")
        self.to_input.setFixedWidth(118)
        self.to_input.returnPressed.connect(self.reload)
        bar.addWidget(self.to_input)
        self.apply_btn = AppButton("应用", variant="ghost", size="small")
        self.apply_btn.clicked.connect(self.reload)
        bar.addWidget(self.apply_btn)
        self.reset_btn = AppButton("清除筛选", variant="subtle", size="small")
        self.reset_btn.clicked.connect(self.reset_filters)
        bar.addWidget(self.reset_btn)
        bar.addStretch(1)
        self.count_label = QtWidgets.QLabel("共 0 条")
        self.count_label.setProperty("role", "muted")
        bar.addWidget(self.count_label)
        lay.addLayout(bar)

        # ---- 列表 + 详情
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        left = Card("记录列表", "点一行查看详情", pad=10)
        self.table = DataTable(["时间", "类型", "对象", "摘要"], [],
                               empty_text="还没有操作记录 — 去「文档解析」「信息脱敏」跑一遍再来看看")
        self.table.setMinimumHeight(260)
        self.table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        self.table.doubleClicked.connect(lambda _i: self._on_selection_changed())
        left.add(self.table, 1)
        body.addWidget(left, 3)

        right = Card("记录详情", "仅本机可见；导出为明文，请妥善保管", pad=10)
        right.setMinimumWidth(270)
        self.detail_text = QtWidgets.QTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setFont(theme.mono_font(11))
        right.add(self.detail_text, 1)
        body.addWidget(right, 2)
        lay.addLayout(body, 1)
        self._set_detail("")

    # ------------------------------------------------------------ 筛选
    def _on_filter_changed(self, *_a) -> None:
        if not self._loading:
            self.reload()

    def reset_filters(self) -> None:
        self._loading = True
        try:
            self.kind_select.setCurrentIndex(0)
            if self.case_select.count():
                self.case_select.setCurrentIndex(0)
            self.from_input.clear()
            self.to_input.clear()
        finally:
            self._loading = False
        self.reload()

    def set_filters(self, *, kind: Optional[str] = None, case: Optional[str] = None,
                    date_from: Optional[str] = None, date_to: Optional[str] = None) -> None:
        """供测试/命令面板设置筛选项（随后自动 reload）。"""
        self._loading = True
        try:
            if kind is not None:
                idx = self.kind_select.findText(kind)
                if idx >= 0:
                    self.kind_select.setCurrentIndex(idx)
            if case is not None:
                idx = self.case_select.findText(case or "全部案件")
                if idx >= 0:
                    self.case_select.setCurrentIndex(idx)
            if date_from is not None:
                self.from_input.setText(date_from)
            if date_to is not None:
                self.to_input.setText(date_to)
        finally:
            self._loading = False
        self.reload()

    def query(self) -> Dict[str, str]:
        return {
            "kind": self.kind_select.currentText() or "全部",
            "case": "" if self.case_select.currentText() in ("", "全部案件")
            else self.case_select.currentText(),
            "date_from": self.from_input.text().strip(),
            "date_to": self.to_input.text().strip(),
        }

    def reload(self) -> None:
        q = self.query()
        # 刷新案件下拉（保留当前选择）
        try:
            cases = [str(c) for c in self._log.list_cases()]
        except Exception:  # 兜底：刷新/绘制失败不阻断响应
            cases = []
        cur_case = q["case"]
        self._loading = True
        try:
            self.case_select.clear()
            self.case_select.addItems(["全部案件"] + cases)
            if cur_case and cur_case not in cases:
                self.case_select.addItem(cur_case)
            idx = self.case_select.findText(cur_case or "全部案件")
            self.case_select.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._loading = False
        kw = {"kind": q["kind"] or "全部", "limit": 400}
        if cur_case:
            kw["case"] = cur_case
        if q["date_from"]:
            kw["date_from"] = q["date_from"]
        if q["date_to"]:
            kw["date_to"] = q["date_to"]
        load_error = ""
        try:
            self.records = list(self._log.load_records(**kw))
        except Exception as exc:  # 兜底：刷新/绘制失败不阻断响应（但不再伪装成「0 条」）
            self.records = []
            load_error = "%s: %s" % (type(exc).__name__, exc)
        rows = []
        for rec in self.records:
            ts = str(rec.get("time", ""))
            short = ts[5:16].replace("T", " ") if len(ts) >= 16 else ts
            rows.append([short, str(rec.get("kind", "")), str(rec.get("title", "")),
                         str(rec.get("summary", ""))])
        self.table.set_rows(rows)
        if load_error:
            # P3-5 失败可见：读不出记录（损坏/解密失败）时明确提示，不显示「共 0 条」
            self.count_label.setText("读取失败")
            self._set_detail("操作记录读取失败：%s\n\n"
                             "记录文件可能损坏或当前账户无法解密；详见日志目录下的 "
                             "oplog_errors.log，或点顶栏「运行日志」查看日志目录。" % load_error)
            return
        self.count_label.setText("共 %d 条" % len(rows))
        if rows:
            self.table.select_row(0)
            self._show_detail(self.records[0])
        else:
            filtered = bool(cur_case or q["date_from"] or q["date_to"]
                            or q["kind"] not in ("", "全部"))
            if filtered:
                self._set_detail("没有符合当前筛选条件的记录。\n\n"
                                 "可切换类型 / 案件 / 日期，或点「清除筛选」查看全部。")
            else:
                self._set_detail("还没有操作记录。\n\n"
                                 "去「文档解析」「信息脱敏」跑一遍，"
                                 "或打开 OCR 校阅台 / 主体复核台 / 卷宗速查，"
                                 "这里会自动记下每次操作。")

    def _on_selection_changed(self, *_a) -> None:
        row = self.table.selected_row()
        if 0 <= row < len(self.records):
            self._show_detail(self.records[row])

    def _set_detail(self, text: str) -> None:
        self.detail_text.setPlainText(text or "")

    def _show_detail(self, rec: Dict[str, Any]) -> None:
        self._set_detail(record_detail_text(rec))

    # ------------------------------------------------------------ 导出 / 删除 / 清空
    def _export(self) -> None:
        if not self.records:
            self.statusMessage.emit("当前没有可导出的记录")
            return
        ok = ModalDialog.confirm(
            self, "导出提醒",
            "导出的操作记录是明文文件，可能包含原文修改与当事人信息。\n"
            "请妥善保管，不要随意外发。\n\n继续导出吗？",
            ok_text="继续导出")
        if not ok:
            return
        default = "操作记录_%s.json" % dt.date.today().strftime("%Y%m%d")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "导出操作记录", default, "JSON (*.json);;文本 (*.txt);;全部文件 (*.*)")
        if not path:
            return
        self.export_to_path(path)

    def export_to_path(self, path: str) -> int:
        """把当前筛选结果写到指定路径（明文）；返回导出条数。"""
        try:
            n = int(self._log.export_records(path, records=self.records))
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self.statusMessage.emit("导出失败：%r" % (exc,))
            return 0
        self.statusMessage.emit("已导出 %d 条到 %s" % (n, os.path.basename(path)))
        return n

    def _delete_selected(self) -> None:
        row = self.table.selected_row()
        if not (0 <= row < len(self.records)):
            self.statusMessage.emit("先选中一条记录再删除")
            return
        rec = self.records[row]
        ok = ModalDialog.confirm(
            self, "删除操作记录",
            "删除这条记录？\n\n%s · %s\n%s" % (
                rec.get("kind", ""), rec.get("title", ""), rec.get("summary", "")),
            ok_text="删除", danger=True)
        if not ok:
            return
        rid = str(rec.get("id") or "")
        ok = bool(self._log.delete_record(rid)) if rid else False
        self.statusMessage.emit("已删除选中记录" if ok else "删除失败：记录不存在或无法写回")
        self.reload()

    def _clear_all(self) -> None:
        if not self.records:
            self.statusMessage.emit("当前没有可清空的记录")
            return
        ok = ModalDialog.confirm(
            self, "清空操作记录",
            "将清空全部 %d 条本机操作记录（含原文修改，清空后不可恢复）。继续？"
            % len(self.records),
            ok_text="全部清空", danger=True)
        if not ok:
            return
        ok = bool(self._log.clear_records())
        self.statusMessage.emit("已清空操作记录" if ok else "清空失败：无法写回记录文件")
        self.reload()
