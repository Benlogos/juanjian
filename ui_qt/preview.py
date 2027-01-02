# -*- coding: utf-8 -*-
"""脱敏预览：摘要判定、高亮标记、富文本渲染与完整预览对话框。

- 纯数据函数（``preview_summary`` / ``preview_markers`` / ``alias_rows``）不依赖 Qt 控件，
  方便无头测试；
- 展示函数把脱敏稿渲染进 ``QTextEdit``：代号/标注高亮，残留原文标红，点名保留标黄；
- ``PreviewDialog`` 是旧 Tk 预览窗的 Qt 对应：左文 + 右代号对照 + 疑似清单 + 编辑规则。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from . import theme
from .widgets import AppButton, DataTable

ALIAS_TOKEN_RE = re.compile(r"【[^】\n]{1,24}】")
MARK_BOLD_RE = re.compile(r"\*\*([^*\n]{1,60})\*\*")


def preview_summary(res: Any) -> Dict[str, Any]:
    """从脱敏结果提取预览摘要与自检口径（不含敏感原文）。"""
    stats = dict(getattr(res, "stats", None) or {})
    total = sum(int(v or 0) for v in stats.values())
    mode = str(getattr(res, "mode", "redact") or "redact")
    is_mark = mode == "mark"
    entities = list(getattr(res, "entities", None) or [])
    originals = list(getattr(res, "originals", None) or [])
    spans = list(getattr(res, "spans", None) or [])
    suspects = list(getattr(res, "suspects", None) or [])
    leaks = list(getattr(res, "leaks", None) or [])
    residual_hard = list(getattr(res, "residual_hard", None) or [])
    kept = list(getattr(res, "kept", None) or [])
    n_entities = len(entities)
    gaps: List[str] = []
    if is_mark and not n_entities:
        n_entities = len({(sp[3], sp[4]) for sp in spans if len(sp) >= 5})
    if is_mark:
        summary = "标出 %d 处 · 实体 %d 个 · 疑似未标注 %d 条" % (
            total, n_entities, len(suspects))
        selfcheck = "mark"
        selfcheck_text = "仅标注：原文未改"
    else:
        summary = "共替换 %d 处 · 实体 %d 个 · 疑似未脱敏 %d 条" % (
            total, n_entities, len(suspects))
        gaps = []
        try:
            import desensitize_core as _core
            gaps = _core.scope_gaps(res)
        except (ImportError, AttributeError):  # 兜底：异常降级，继续后续流程
            gaps = []
        if leaks or residual_hard:
            selfcheck = "fail"
            selfcheck_text = "残留自检未通过：残留 %d 项 / 启用规则漏换 %d 处" % (
                len(leaks), len(residual_hard))
        elif gaps:
            # 自检只证明「跑到的那几条规则没漏换」；仅主体/轻度/自定义/关规则
            # 这类跑法本来就没覆盖全部敏感类型，必须明说「仅限当前范围」。
            selfcheck = "ok"
            selfcheck_text = "残留自检通过（仅限当前范围）"
            summary += " · 范围未全覆盖"
        else:
            selfcheck = "ok"
            selfcheck_text = "残留自检通过"
    if kept:
        # 不说这一句，用户会在预览里看到某个单位名还是明文，以为脱敏有漏洞。
        summary += " · 点名保留 %d 条" % len(kept)
    return {
        "mode": mode,
        "is_mark": is_mark,
        "total": total,
        "stats": stats,
        "entities_n": n_entities,
        "originals_n": len(originals),
        "spans_n": len(spans),
        "suspects_n": len(suspects),
        "leaks_n": len(leaks),
        "residual_hard_n": len(residual_hard),
        "kept_n": len(kept),
        "scope_gaps": (gaps if not is_mark else []),
        "selfcheck": selfcheck,
        "selfcheck_text": selfcheck_text,
        "summary": summary,
    }


def suspects_title(res: Any) -> str:
    if str(getattr(res, "mode", "redact") or "redact") == "mark":
        return "疑似未标注（规则没覆盖，重点看这里）"
    return "疑似未脱敏（规则没覆盖，需人工确认）"


def suspects_lines(res: Any, limit: int = 6) -> List[str]:
    out = []
    for s in list(getattr(res, "suspects", None) or [])[:limit]:
        try:
            out.append("· %s（%s 次）— %s" % (
                s.get("text", ""), s.get("count", "?"), s.get("why", "")))
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            continue
    return out


def alias_rows(res: Any) -> Tuple[List[str], List[List[Any]]]:
    """预览右侧对照行：脱敏模式「代号 ← 原文」，标注模式「类型 · 原文」。"""
    mode = str(getattr(res, "mode", "redact") or "redact")
    if mode == "mark":
        seen: Dict[Tuple[str, str], int] = {}
        order: List[Tuple[str, str]] = []
        for sp in list(getattr(res, "spans", None) or []):
            if len(sp) < 5:
                continue
            key = (str(sp[3] or "其他"), str(sp[4] or ""))
            if not key[1]:
                continue
            if key not in seen:
                order.append(key)
            seen[key] = seen.get(key, 0) + 1
        if not order:
            for item in list(getattr(res, "originals", None) or []):
                try:
                    key = (str(item[0] or "其他"), str(item[1] or ""))
                except Exception:  # 兜底：失败时走默认分支（返回/继续）
                    continue
                if not key[1]:
                    continue
                if key not in seen:
                    order.append(key)
                seen[key] = seen.get(key, 0) + 1
        rows: List[List[Any]] = []
        for key in order:
            n = seen[key]
            raw = key[1] + ("  ×%d" % n if n > 1 else "")
            rows.append([key[0], raw])
        return ["类型", "原文"], rows
    rows = []
    for e in list(getattr(res, "entities", None) or []):
        alias = str(getattr(e, "alias", "") or "")
        raw = str(getattr(e, "raw", "") or "")
        rows.append([alias, raw])
    return ["代号", "原文"], rows


def _raw_values(res: Any, attr: str) -> List[str]:
    vals: List[str] = []
    for item in list(getattr(res, attr, None) or []):
        raw = ""
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            raw = str(item[1] or "")
        elif isinstance(item, str):
            raw = item
        if raw and len(raw) <= 80 and raw not in vals:
            vals.append(raw)
    return vals


def preview_markers(res: Any, text: str) -> List[Tuple[int, int, str]]:
    """返回 ``[(start, end, kind)]``：kind ∈ alias / leak / kept。"""
    text = text or ""
    out: List[Tuple[int, int, str]] = []
    for m in ALIAS_TOKEN_RE.finditer(text):
        out.append((m.start(), m.end(), "alias"))
    if str(getattr(res, "mode", "redact") or "redact") == "mark":
        for m in MARK_BOLD_RE.finditer(text):
            out.append((m.start(), m.end(), "alias"))
    else:
        for raw in _raw_values(res, "leaks") + _raw_values(res, "residual_hard"):
            for m in re.finditer(re.escape(raw), text):
                out.append((m.start(), m.end(), "leak"))
        for raw in _raw_values(res, "kept"):
            for m in re.finditer(re.escape(raw), text):
                out.append((m.start(), m.end(), "kept"))
    # 同位置去重（别名 token 可能同时命中 kept/leak 的原文，不重复上色）
    seen = set()
    uniq: List[Tuple[int, int, str]] = []
    for s, e, kind in out:
        if e <= s or (s, e, kind) in seen:
            continue
        seen.add((s, e, kind))
        uniq.append((s, e, kind))
    uniq.sort(key=lambda x: (x[0], x[1]))
    return uniq


def _apply_format(doc: QtGui.QTextDocument, start: int, end: int, fmt: QtGui.QTextCharFormat) -> None:
    cursor = QtGui.QTextCursor(doc)
    cursor.setPosition(int(start))
    cursor.setPosition(int(end), QtGui.QTextCursor.KeepAnchor)
    cursor.mergeCharFormat(fmt)


def apply_preview_formats(edit: QtWidgets.QTextEdit, res: Any, *,
                          tokens: Optional[Dict[str, str]] = None) -> None:
    """把 ``res.text`` 写进 QTextEdit 并上色：代号高亮 / 残留标红 / 点名保留标黄。"""
    t = tokens or theme.active_tokens()
    text = str(getattr(res, "text", "") or "")
    edit.setPlainText(text)
    doc = edit.document()
    fmt_alias = QtGui.QTextCharFormat()
    fmt_alias.setForeground(QtGui.QColor(t["ACCENT"]))
    fmt_alias.setBackground(QtGui.QColor(t["ACCENT_SOFT"]))
    fmt_alias.setFontWeight(QtGui.QFont.DemiBold)
    fmt_leak = QtGui.QTextCharFormat()
    fmt_leak.setForeground(QtGui.QColor(t["DANGER"]))
    fmt_leak.setBackground(QtGui.QColor(t["DANGER_SOFT"]))
    fmt_leak.setUnderlineStyle(QtGui.QTextCharFormat.WaveUnderline)
    fmt_leak.setUnderlineColor(QtGui.QColor(t["DANGER"]))
    fmt_kept = QtGui.QTextCharFormat()
    fmt_kept.setForeground(QtGui.QColor(t["WARN"]))
    fmt_kept.setBackground(QtGui.QColor(t["WARN_SOFT"]))
    formats = {"alias": fmt_alias, "leak": fmt_leak, "kept": fmt_kept}
    for s, e, kind in preview_markers(res, text):
        fmt = formats.get(kind)
        if fmt is not None:
            _apply_format(doc, s, e, fmt)


def cell_text(value: Any) -> str:
    """表格单元格的显示文本（兼容 ``(文本, 色调)`` 元组）。"""
    if isinstance(value, (tuple, list)):
        return str(value[0]) if value else ""
    return "" if value is None else str(value)


def entity_needles(alias: str, raw: str, *, is_mark: bool) -> List[str]:
    """对照表一行在预览正文里定位用的候选串（按优先顺序）。

    脱敏稿里原文已被换成代号，先找代号（正文里是【代号】）；代号找不到（例如号码类
    漏脱仍留着原文）再退回原文。标注稿原文没改，直接找原文（去掉 ×n 计数后缀）。
    """
    raw = str(raw or "").split("  ×")[0].strip()
    alias = str(alias or "").strip()
    if is_mark:
        return [raw] if raw else []
    return [n for n in (alias, raw) if n]


def rule_action_label(action: str, repl: str = "") -> str:
    """逐条点名动作的人话标签（记录日志 / 窗内状态 / 手工清单同一口径）。"""
    act = str(action or "").strip().lower()
    if act == "as":
        return "自定义「%s」" % repl if repl else "自动脱敏"
    return {"keep": "不脱敏（保留原文）", "mask": "自动脱敏", "hide": "隐去（遮蔽符）",
            "auto": "恢复自动（从手工清单移除）"}.get(act, str(action or ""))


def locate_in_edit(edit: QtWidgets.QTextEdit, needle: str, *, advance: bool = False) -> bool:
    """在预览文本里选中并滚动到匹配处；找不到时保持光标/滚动不动（不跳回文首）。

    ``advance=True`` 时从当前选区末尾往后找下一处，找不到再从头绕回第一处。
    """
    needle = needle or ""
    if not needle:
        return False
    doc = edit.document()
    start = 0
    if advance:
        cur = edit.textCursor()
        if cur.hasSelection():
            start = cur.selectionEnd()
    found = doc.find(needle, start)
    if found.isNull() and start > 0:
        found = doc.find(needle, 0)
    if found.isNull():
        return False
    edit.setTextCursor(found)
    edit.ensureCursorVisible()
    return True


def locate_any(edit: QtWidgets.QTextEdit, needles: List[str], *,
               advance: bool = False) -> bool:
    """按顺序试若干候选串，第一个命中的就定位并返回 True；都没命中返回 False。"""
    for n in needles or []:
        if n and locate_in_edit(edit, n, advance=advance):
            return True
    return False


class PreviewDialog(QtWidgets.QDialog):
    """完整预览窗（旧 Tk ``_show_preview`` 的 Qt 版）：左富文本 + 右对照/疑似。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], res: Any, path: str, *,
                 on_edit_rules: Optional[Any] = None,
                 on_set_rule: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.res = res
        self.path = path
        self._on_edit_rules = on_edit_rules
        self._on_set_rule = on_set_rule
        self.last_rule_action: Optional[Tuple[str, str, str]] = None
        self._decided: Dict[str, Tuple[str, str]] = {}
        self._entity_rows: List[Tuple[str, str, str]] = []
        # 循环定位状态：上次定位到的行 / 疑似词，以及按下前已选中的行
        self._last_entity_row = -1
        self._entity_press_prev_row = -1
        self._last_suspect_raw = ""
        self._summary = preview_summary(res)
        self.setObjectName("PreviewDialog")
        title_prefix = "标注预览 · " if self._summary["is_mark"] else "脱敏预览 · "
        self.setWindowTitle(title_prefix + os.path.basename(str(path or "")))
        self.resize(1040, 700)
        self.setMinimumSize(820, 520)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        self.summary_label = QtWidgets.QLabel(self._summary["summary"])
        self.summary_label.setProperty("role", "h3")
        head.addWidget(self.summary_label)
        self.selfcheck_label = QtWidgets.QLabel(self._summary["selfcheck_text"])
        self.selfcheck_label.setProperty("role", "secondary")
        head.addWidget(self.selfcheck_label)
        head.addStretch(1)
        self.hint_label = QtWidgets.QLabel(
            "左边是加粗后的样子；点条目定位，右键条目可逐条点名"
            if self._summary["is_mark"] else
            "代号对照只在窗口显示、不写文件；点条目定位，右键条目可逐条点名")
        self.hint_label.setProperty("role", "muted")
        head.addWidget(self.hint_label)
        root.addLayout(head)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        self.text_edit = QtWidgets.QTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(theme.mono_font(12))
        self.text_edit.setLineWrapMode(QtWidgets.QTextEdit.WidgetWidth)
        apply_preview_formats(self.text_edit, res)
        body.addWidget(self.text_edit, 1)

        right = QtWidgets.QWidget()
        right.setFixedWidth(324)
        rcol = QtWidgets.QVBoxLayout(right)
        rcol.setContentsMargins(0, 0, 0, 0)
        rcol.setSpacing(8)
        self.alias_title = QtWidgets.QLabel("对照表")
        self.alias_title.setProperty("role", "field")
        rcol.addWidget(self.alias_title)
        self.entity_table = DataTable(["代号", "原文"], [],
                                      empty_text="没有替换/标注条目")
        self.entity_table.setMinimumHeight(200)
        self.entity_table.setToolTip(
            "点一行在左侧预览定位；右键可设为保留 / 自动脱敏 / 自定义代号 / 隐去（改完窗口不关）")
        self.entity_table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.entity_table.customContextMenuRequested.connect(self._entity_menu_at)
        self.entity_table.pressed.connect(self._on_entity_pressed)
        self.entity_table.clicked.connect(self._on_entity_clicked)
        self.entity_table.selectionModel().selectionChanged.connect(self._on_entity_selected)
        rcol.addWidget(self.entity_table, 1)

        self.suspect_title = QtWidgets.QLabel(suspects_title(res))
        self.suspect_title.setProperty("role", "field")
        rcol.addWidget(self.suspect_title)
        self.suspect_list = QtWidgets.QListWidget()
        self.suspect_list.setMaximumHeight(160)
        self.suspect_list.setToolTip(
            "点一条在左侧预览定位；右键可设为保留 / 自动脱敏 / 自定义代号 / 隐去；"
            "改完留在列表里变绿，可继续改下一条")
        self.suspect_list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.suspect_list.customContextMenuRequested.connect(self._suspect_menu_at)
        self.suspect_list.itemClicked.connect(self._on_suspect_clicked)
        rcol.addWidget(self.suspect_list)
        body.addWidget(right)
        root.addLayout(body, 1)

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        self.edit_rules_btn = AppButton("编辑规则…", variant="soft", size="small")
        self.edit_rules_btn.clicked.connect(self._edit_rules)
        foot.addWidget(self.edit_rules_btn)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setProperty("role", "muted")
        self.status_label.setWordWrap(True)
        foot.addWidget(self.status_label, 1)
        self.close_btn = AppButton("关闭", variant="primary", size="small")
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

        self._close_sc = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self)
        self._close_sc.activated.connect(self.accept)

        self._apply_selfcheck_style()
        self._update_alias_title()
        self._fill_entities()
        self._fill_suspects()

    def _apply_selfcheck_style(self) -> None:
        t = theme.active_tokens()
        kind = self._summary["selfcheck"]
        color = {"ok": t["SUCCESS"], "fail": t["DANGER"], "mark": t["WARN"]}.get(kind, t["MUTED"])
        self.selfcheck_label.setStyleSheet("color:%s;font-weight:600;" % color)

    def changeEvent(self, event) -> None:
        # 主题切换（QSS 重刷）后富文本字符格式不会自动跟随，需要重上色
        if (event.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange)
                and hasattr(self, "text_edit") and hasattr(self, "res")):
            if not getattr(self, "_restyling", False):
                self._restyling = True
                try:
                    apply_preview_formats(self.text_edit, self.res)
                    self._apply_selfcheck_style()
                finally:
                    self._restyling = False
        super().changeEvent(event)

    def _update_alias_title(self) -> None:
        if self._summary["is_mark"]:
            self.alias_title.setText("标出内容（类型 · 原文）")
        else:
            self.alias_title.setText("代号 ← 原文")

    def set_status(self, text: str, tone: str = "muted") -> None:
        t = theme.active_tokens()
        color = {"success": t["SUCCESS"], "danger": t["DANGER"],
                 "warn": t["WARN"]}.get(tone, t["MUTED"])
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color:%s;" % color)

    # ------------------------------------------------------------ 刷新 / 决策体现
    def _fill_entities(self) -> None:
        """按当前结果重建对照表；本次窗口里已点过名的条目整行标绿。"""
        headers, rows = alias_rows(self.res)
        self._entity_rows = []
        shown: List[List[Any]] = []
        for r in rows:
            alias = str(r[0]) if len(r) > 0 else ""
            disp = str(r[1]) if len(r) > 1 else ""
            key = disp.split("  ×")[0]
            self._entity_rows.append((alias, key, disp))
            decided = self._decided.get(key)
            if decided is None:
                shown.append([alias, disp])
            else:
                note = rule_action_label(decided[0], decided[1])
                shown.append([(alias, "success"), ("%s  ✓ %s" % (disp, note), "success")])
        self.entity_table.set_columns(headers)
        self.entity_table.set_rows(shown)
        self._last_entity_row = -1          # 重算后行含义可能变了：从头开始定位
        self._entity_press_prev_row = -1

    def _fill_suspects(self) -> None:
        """重建疑似清单（全部列出，不只前 6 条）；已点名的条目变绿并带状态。"""
        suspects = list(getattr(self.res, "suspects", None) or [])
        self.suspect_list.blockSignals(True)
        try:
            self.suspect_list.clear()
            self.suspect_title.setText(suspects_title(self.res))
            for s in suspects:
                if not isinstance(s, dict):
                    s = {"text": str(s), "count": "?", "why": ""}
                raw = str(s.get("text", ""))
                base = "· %s（%s 次）— %s" % (raw, s.get("count", "?"), s.get("why", ""))
                item = QtWidgets.QListWidgetItem(base)
                item.setData(QtCore.Qt.UserRole, raw)
                item.setData(QtCore.Qt.UserRole + 1, base)
                self.suspect_list.addItem(item)
        finally:
            self.suspect_list.blockSignals(False)
        has = bool(suspects)
        self.suspect_title.setVisible(has)
        self.suspect_list.setVisible(has)
        self._last_suspect_raw = ""
        self._mark_decided()

    def _mark_decided(self) -> None:
        """本次窗口里已点名的疑似条目：变绿 + 追加「✓ 已设为：…」。"""
        t = theme.active_tokens()
        for i in range(self.suspect_list.count()):
            item = self.suspect_list.item(i)
            raw = str(item.data(QtCore.Qt.UserRole) or "")
            base = str(item.data(QtCore.Qt.UserRole + 1) or item.text())
            decided = self._decided.get(raw)
            if decided is None:
                item.setText(base)
                item.setData(QtCore.Qt.ForegroundRole, None)
                continue
            item.setText("%s  ✓ 已设为：%s" % (base, rule_action_label(decided[0], decided[1])))
            item.setData(QtCore.Qt.ForegroundRole, QtGui.QColor(t["SUCCESS"]))

    def update_result(self, res: Any, path: str = "") -> None:
        """主窗重算完预览后回填新结果：本窗不关，只刷新正文/对照/疑似清单。"""
        self.res = res
        if path:
            self.path = path
        self._summary = preview_summary(res)
        self.summary_label.setText(self._summary["summary"])
        self.selfcheck_label.setText(self._summary["selfcheck_text"])
        self._apply_selfcheck_style()
        self._update_alias_title()
        vbar = self.text_edit.verticalScrollBar()
        pos = vbar.value()
        apply_preview_formats(self.text_edit, res)
        vbar.setValue(min(pos, vbar.maximum()))
        self._fill_entities()
        self._fill_suspects()
        cur = self.status_label.text()
        if "（预览重算中…）" in cur:
            self.set_status(cur.replace("（预览重算中…）", "（预览已更新）"), "success")

    # ------------------------------------------------------------ 定位
    def _needles_for_entity(self, row: int) -> List[str]:
        if not (0 <= row < len(self._entity_rows)):
            return []
        alias, raw, _disp = self._entity_rows[row]
        return entity_needles(alias, raw, is_mark=self._summary["is_mark"])

    def _locate_needles(self, needles: List[str], *, advance: bool = False) -> bool:
        return locate_any(self.text_edit, needles, advance=advance)

    def _on_entity_pressed(self, *_a) -> None:
        # pressed 早于选中变化：记下「按下前选中的是哪一行」
        self._entity_press_prev_row = self.entity_table.selected_row()

    def _on_entity_selected(self, *_a) -> None:
        row = self.entity_table.selected_row()
        if row < 0 or row == self._last_entity_row:
            return
        self._last_entity_row = row
        self._locate_needles(self._needles_for_entity(row))

    def _on_entity_clicked(self, *_a) -> None:
        """同一条目再点一次：定位到下一处（到底绕回第一处）；换行从第一处开始。"""
        row = self.entity_table.selected_row()
        if row < 0:
            return
        needles = self._needles_for_entity(row)
        if row != self._last_entity_row:
            self._last_entity_row = row
            self._locate_needles(needles)
            return
        if self._entity_press_prev_row == row:   # 按在已选中的同一行上才算续跳
            self._locate_needles(needles, advance=True)

    def _on_suspect_clicked(self, item: QtWidgets.QListWidgetItem) -> None:
        raw = str(item.data(QtCore.Qt.UserRole) or "")
        if not raw:
            return
        advance = (raw == self._last_suspect_raw)
        self._last_suspect_raw = raw
        self._locate_needles([raw], advance=advance)

    # ------------------------------------------------------------ 逐条点名（右键）
    def apply_rule_action(self, term: str, action: str, repl: str = "") -> None:
        """把逐条决定交给主窗（记入手工清单并重算预览）；本窗保持打开、等新结果回填。

        回调返回 ``False``（例如手工清单写盘失败）时在窗内提示，不关闭窗口。
        """
        term = (term or "").strip()
        if not term:
            return
        self.last_rule_action = (term, action, repl or "")
        self._decided[term] = (action, repl or "")
        label = rule_action_label(action, repl or "")
        cb = self._on_set_rule
        ok: Any = True
        err = ""
        if callable(cb):
            try:
                ok = cb(term, action, repl or "")
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                ok = False
                err = repr(exc)
        self._fill_entities()
        self._mark_decided()
        if ok is False:
            self.set_status(
                "已应用到本次预览，但写入手工清单失败（重启后会丢）：%s"
                % (err or "手工清单文件可能不可写，详见主窗日志"), "danger")
        else:
            self.set_status("已记入手工清单：%s → %s（预览重算中…）" % (term, label), "success")

    def _ask_custom(self, term: str) -> None:
        val, ok = QtWidgets.QInputDialog.getText(
            self, "自定义代号",
            "把「%s」替换成（原样写入；需要括号请自己加，如：【张某】）：" % term)
        if ok:
            val = (val or "").strip()
            if val:
                self.apply_rule_action(term, "as", val)

    def _populate_rule_menu(self, menu: QtWidgets.QMenu, term: str, *,
                            locate: bool = True,
                            locate_needles: Optional[List[str]] = None) -> None:
        if locate:
            targets = list(locate_needles if locate_needles is not None
                           else ([term] if term else []))
            menu.addAction("在预览中定位", lambda: self._locate_needles(targets))
            menu.addSeparator()
        menu.addAction("不脱敏（保留原文）", lambda: self.apply_rule_action(term, "keep"))
        menu.addAction("自动脱敏（按敏感词脱掉）", lambda: self.apply_rule_action(term, "mask"))
        menu.addAction("自定义代号…", lambda: self._ask_custom(term))
        menu.addAction("隐去（遮蔽符）", lambda: self.apply_rule_action(term, "hide"))
        menu.addSeparator()
        menu.addAction("恢复自动（从手工清单移除）", lambda: self.apply_rule_action(term, "auto"))

    def build_suspect_menu(self, term: str) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        self._populate_rule_menu(menu, term)
        return menu

    def _suspect_menu_at(self, pos: QtCore.QPoint) -> None:
        if self.suspect_list is None:
            return
        item = self.suspect_list.itemAt(pos)
        if item is None:
            return
        term = str(item.data(QtCore.Qt.UserRole) or "")
        if not term:
            return
        self.suspect_list.setCurrentItem(item)
        menu = self.build_suspect_menu(term)
        self._last_menu = menu
        try:
            menu.exec(self.suspect_list.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def build_entity_menu(self, row: int) -> Optional[QtWidgets.QMenu]:
        if not (0 <= row < len(self._entity_rows)):
            return None
        _alias, raw, _disp = self._entity_rows[row]
        if not raw:
            return None
        menu = QtWidgets.QMenu(self)
        self._populate_rule_menu(menu, raw, locate_needles=self._needles_for_entity(row))
        menu.setProperty("term", raw)
        return menu

    def _entity_menu_at(self, pos: QtCore.QPoint) -> None:
        idx = self.entity_table.indexAt(pos)
        if not idx.isValid():
            return
        menu = self.build_entity_menu(idx.row())
        if menu is None:
            return
        self.entity_table.select_row(idx.row())
        self._last_menu = menu
        try:
            menu.exec(self.entity_table.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _edit_rules(self) -> None:
        cb = self._on_edit_rules
        self.accept()
        if callable(cb):
            cb()
