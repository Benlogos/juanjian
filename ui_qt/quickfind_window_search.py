# -*- coding: utf-8 -*-
"""卷宗速查主窗（检索混入）：搜索 / 近似词 / 结果分页与键盘移动（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ② Batch 20，2027-01-01）：原 `QuickFindWindow` 的
「检索」 几段方法（23 个）逐字搬到此，
由 `QuickFindWindow` 继承（`QuickFindWindowSearchMixin`）；方法只经 `self.*` 访问实例状态，
零参 `super()` 沿 `QuickFindWindow` 的 MRO 解析。

单向依赖：stdlib / PySide6 / 核心引擎 quickfind（别名 qf）/ 本包已有原子模块；
不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

from typing import Any, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import quickfind as qf

from . import theme
from .widgets import AppButton
from .quickfind_util import (
    KIND_FILTERS, KIND_LABELS, RESULTS_LIMIT, RESULT_PAGE_SIZE, SORT_OPTS, _record_oplog,
    snippet_segments,
)
from .quickfind_view import ClickableFrame, ResultItem

class QuickFindWindowSearchMixin:
    """卷宗速查主窗的检索混入：搜索 / 近似词 / 分页（自 QuickFindWindow 拆出，2027-01-01）。"""

    # ------------------------------------------------------------ 检索
    def _selected_doc_ids(self) -> Optional[List[str]]:
        if self.doc_combo.currentIndex() <= 0:
            return None
        doc_id = self.doc_combo.currentData()
        if doc_id:
            return [str(doc_id)]
        # 兼容没有 itemData 的旧调用方（手工 addItems 的）：退回收显名匹配
        name = self.doc_combo.currentText()
        for d in self.docs:
            if self._doc_name(d) == name:
                return [d["doc_id"]]
        return None

    def _on_filter_change(self, *_a) -> None:
        if getattr(self, "_filter_guard", False):
            return
        if self.query_input.text().strip():
            self.run_search(log_activity=False)

    def _clear_results_list(self) -> None:
        self._clear_layout(self.results_layout)
        self._result_widgets = []
        self._result_page = 0
        self._result_page_start = 0
        self._pager_visible = False
        self._near_banner_label = None
        if hasattr(self, "pager"):
            self.pager.setVisible(False)

    def _clear_selection_display(self) -> None:
        if self._edit_mode:
            self._leave_edit_ui()
        self.current_index = -1
        self.current_hit = None
        self.current_blocks = None
        self.current_page = 0
        self.boxes = []
        self.where_label.setText("选一条结果，这里显示摘录，右侧显示原页")
        self.crumb_label.setText("")
        self.source_chip.setText("")
        self.source_chip.setVisible(False)
        self.reading_note.setText("")
        self.reading.clear()
        self.reading_matches = []
        self.page_title.setText("原页")
        self.page_sub.setText("")
        self.page_pos.setText("")
        self.page_caption.setText("")
        self.page_view.show_placeholder("选中左侧结果后显示原页图")

    def _clear_results_and_reading(self) -> None:
        self.hits = []
        self.result = None
        self._clear_results_list()
        self._clear_selection_display()
        self.meta_label.setText("输入原话、人名、金额、卡号…")

    def run_search(self, query: Optional[str] = None, *, auto_select: bool = True,
                   log_activity: bool = True) -> List[Any]:
        if self._edit_mode:
            if not self._confirm_leave_edit():
                return self.hits
            self._leave_edit_ui()
        if query is not None:
            self.query_input.setText(query)
        raw_q = self.query_input.text().strip()
        clean_q, page_min, page_max = qf.extract_page_range(raw_q)
        if raw_q and not clean_q:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("请输入要搜的词（可带 p:3-5 限页码）")
            self._set_status("页码范围要配合关键词一起用，例如：付款期限 p:3-5")
            return []
        q = clean_q or raw_q
        self.current_query = q
        self._search_raw_query = raw_q
        self._page_range = (page_min, page_max)
        if not q:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("输入原话、人名、金额、卡号…")
            return []
        if self.con is None:
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("还没有索引：把 PDF 拖进来，或点「打开文件夹」自动入库")
            self._set_status("还没有索引：先打开卷宗（或把 PDF 拖进窗口）")
            return []
        kinds = KIND_FILTERS[self.kind_combo.currentIndex()][1] if self.kind_combo.currentIndex() >= 0 else None
        sort = SORT_OPTS[self.sort_combo.currentIndex()][1] if self.sort_combo.currentIndex() >= 0 else "relevance"
        try:
            res = qf.search(self.con, q, limit=RESULTS_LIMIT, doc_ids=self._selected_doc_ids(),
                            kinds=kinds, sort=sort, page_min=page_min, page_max=page_max)
        except (qf.sqlite3.Error, OSError, ValueError, RuntimeError) as exc:  # 兜底：异常降级，继续后续流程
            self.hits = []
            self._clear_results_list()
            self._clear_selection_display()
            self.meta_label.setText("检索出错：%s" % str(exc)[:50])
            self._set_status("检索出错：" + str(exc)[:80])
            return []
        self.result = res
        self.hits = res.hits
        self.near_suggest = None
        self._render_results(res)
        if res.hits:
            mode_txt = "全部词" if res.mode == "and" else "部分匹配"
            shown_note = ("（仅显示前 %d 条）" % len(res.hits)
                          if int(res.total or 0) > len(res.hits) else "")
            if log_activity:
                _record_oplog(
                    "卷宗速查", "检索",
                    "命中 %d 条 · %s · %.1f ms" % (res.total, mode_txt, res.elapsed_ms),
                    {"命中数": int(res.total), "模式": mode_txt,
                     "耗时ms": round(float(res.elapsed_ms), 1)})
            self.meta_label.setText("命中 %d 条%s · %s · %.1f ms" % (
                res.total, shown_note, mode_txt, res.elapsed_ms))
            tip = "（部分匹配：有些字词没对上，结果可能更杂）" if res.mode == "or" else ""
            near_suffix = ""
            if res.mode == "or":
                probe, nhits = self._near_probe(clean_q or raw_q, kinds, page_min, page_max)
                if probe:
                    self.near_suggest = (probe, nhits)
                    self._attach_near_banner(probe)
                    tip += "（可能有个别字认错：稿里写作「%s」）" % probe
                    near_suffix = " · 近似「%s」" % probe
            if page_min is not None:
                rng_txt = ("p:%d-%d" % (page_min, page_max)) if page_min != page_max else ("p:%d" % page_min)
                tip += "（页码限定 %s）" % rng_txt
                self.meta_label.setText("命中 %d 条%s · %s · %.1f ms · %s" % (
                    res.total, shown_note, mode_txt, res.elapsed_ms, rng_txt))
            if near_suffix:
                self.meta_label.setText(self.meta_label.text() + near_suffix)
            self._set_status("命中 %d 条%s · %s · %.1f ms%s" % (
                res.total, shown_note, mode_txt, res.elapsed_ms, tip))
            if auto_select:
                self.select_hit(0)
        else:
            self._clear_selection_display()
            self.meta_label.setText("未命中 · %.1f ms" % res.elapsed_ms)
            self._set_status("未找到：换更短的词，或删掉一个可能认错的字；数字/金额太多时加一个词一起搜")
            self._suggest_near(clean_q or raw_q, kinds, page_min, page_max)
        return res.hits

    def _near_probe(self, query: str, kinds, page_min, page_max):
        """近似错字探测：返回 (probe, nhits)；没有近似返回 (None, [])。"""
        try:
            nhits, probe = qf.near_hits(self.con, query, limit=3,
                                        doc_ids=self._selected_doc_ids(), kinds=kinds,
                                        page_min=page_min, page_max=page_max)
        except (qf.sqlite3.Error, OSError, ValueError, RuntimeError):  # 兜底：异常降级，继续后续流程
            nhits, probe = [], ""
        return (probe, nhits) if probe and nhits else (None, [])

    def _attach_near_banner(self, probe: str) -> None:
        """部分匹配时在结果列表顶部加一条「可能错字」提示（不清空已有结果）。"""
        wrap = QtWidgets.QFrame()
        wrap.setObjectName("InfoBar")
        wrap.setProperty("variant", "warn")
        hl = QtWidgets.QHBoxLayout(wrap)
        hl.setContentsMargins(8, 4, 8, 4)
        hl.setSpacing(6)
        lab = QtWidgets.QLabel("部分匹配 · 稿里可能是「%s」" % probe)
        lab.setStyleSheet("color:%s;font-weight:700;" % theme.active_tokens()["WARN"])
        hl.addWidget(lab)
        btn = AppButton("按此重搜", variant="soft", size="small")
        btn.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
        hl.addWidget(btn)
        hl.addStretch(1)
        self._near_banner_label = lab
        self.results_layout.insertWidget(0, wrap)

    def _suggest_near(self, query: str, kinds, page_min, page_max) -> None:
        """0 命中时的近似错字提示：去一字子串重搜，列出可点重搜的近似写法。"""
        probe, nhits = self._near_probe(query, kinds, page_min, page_max)
        if not probe:
            return
        self.near_suggest = (probe, nhits)
        self._render_near_suggestions(probe, nhits)
        self.meta_label.setText("未命中原句 · 近似「%s」%d 条（可能有个别字认错）" % (
            probe, len(nhits)))
        self._set_status("未找到原句；有近似写法「%s」——点结果区可按它重搜" % probe)

    def _render_near_suggestions(self, probe: str, nhits: List[Any]) -> None:
        self._clear_results_list()
        wrap = QtWidgets.QWidget()
        wl = QtWidgets.QVBoxLayout(wrap)
        wl.setContentsMargins(4, 8, 4, 8)
        wl.setSpacing(4)
        lab = QtWidgets.QLabel("未找到原句，稿里可能是「%s」→" % probe)
        lab.setStyleSheet("color:%s;font-weight:700;" % theme.active_tokens()["WARN"])
        lab.setWordWrap(True)
        wl.addWidget(lab)
        btn = AppButton("按「%s」重搜" % probe, variant="soft", size="small")
        btn.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(btn)
        row.addStretch(1)
        wl.addLayout(row)
        for h in nhits:
            doc = self._doc_by_id(h.doc_id)
            name = (doc or {}).get("title") or h.doc_name or h.doc_title
            txt = " ".join(str(h.text or "").split())[:70]
            item = ClickableFrame()
            il = QtWidgets.QHBoxLayout(item)
            il.setContentsMargins(0, 0, 0, 0)
            lb = QtWidgets.QLabel("· 《%s》第 %d 页：%s" % (name, h.page, txt))
            lb.setProperty("role", "secondary")
            lb.setWordWrap(True)
            lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            il.addWidget(lb)
            item.clicked.connect(lambda _c=False, p=probe: self._adopt_near(p))
            wl.addWidget(item)
        self.results_layout.addWidget(wrap)

    def _adopt_near(self, probe: str) -> None:
        """采用近似写法重搜（把查询框换成近似词并正常检索）。"""
        self.query_input.setText(probe)
        self.near_suggest = None
        self.run_search(probe)

    def find_next(self, delta: int = 1) -> None:
        """F3 / Shift+F3：在结果列表里跳到下一条 / 上一条命中（循环）。"""
        if not self.hits:
            return
        n = len(self.hits)
        cur = getattr(self, "current_index", -1)
        nxt = (cur + delta) % n if 0 <= cur < n else (0 if delta >= 0 else n - 1)
        self.select_hit(nxt)

    def _page_count(self) -> int:
        n = len(getattr(self, "hits", None) or [])
        return max(1, (n + RESULT_PAGE_SIZE - 1) // RESULT_PAGE_SIZE)

    def _render_results(self, res: Any) -> None:
        self._render_total = int(getattr(res, "total", 0) or 0)
        self._clear_results_list()
        if not getattr(res, "hits", None):
            lab = QtWidgets.QLabel("没有找到。\n试试更短的词，或删掉一个可能认错的字。")
            lab.setProperty("role", "secondary")
            lab.setWordWrap(True)
            self.results_empty_label = lab
            self.results_layout.addWidget(lab)
            return
        self._result_page = 0
        self._render_result_page()

    def _render_result_page(self) -> None:
        """只渲染当前页（默认每页 20 条）：50 条全量重建太重，分页后压到 1/3 以内。"""
        self._clear_layout(self.results_layout)
        self._result_widgets = []
        page = max(0, min(self._result_page, self._page_count() - 1))
        self._result_page = page
        start = page * RESULT_PAGE_SIZE
        self._result_page_start = start
        end = min(len(self.hits), start + RESULT_PAGE_SIZE)
        for i in range(start, end):
            self._build_result_item(i, self.hits[i], self.current_query)
        self._update_pager()

    def _update_pager(self) -> None:
        pages = self._page_count()
        if pages <= 1:
            self._pager_visible = False
            self.pager.setVisible(False)
            return
        self._pager_visible = True
        self.pager.setVisible(True)
        lo = self._result_page * RESULT_PAGE_SIZE + 1
        hi = min(len(self.hits), (self._result_page + 1) * RESULT_PAGE_SIZE)
        total = max(int(getattr(self, "_render_total", 0) or 0), len(self.hits))
        if total > len(self.hits):
            # qf.search 只返回前 RESULTS_LIMIT 条：别写「共 50 条」把总命中数说小
            count_txt = "显示前 %d / 共 %d 条" % (len(self.hits), total)
        else:
            count_txt = "共 %d 条" % len(self.hits)
        self.pager_label.setText("第 %d/%d 页 · 第 %d–%d 条 · %s" % (
            self._result_page + 1, pages, lo, hi, count_txt))
        self.pager_prev.setEnabled(self._result_page > 0)
        self.pager_next.setEnabled(self._result_page < pages - 1)

    def _turn_page(self, delta: int) -> None:
        if not self.hits:
            return
        page = max(0, min(self._result_page + delta, self._page_count() - 1))
        if page == self._result_page:
            return
        self._result_page = page
        self._render_result_page()
        first = page * RESULT_PAGE_SIZE
        if first < len(self.hits):
            self.select_hit(first)

    def _result_item_for(self, idx: int):
        local = idx - getattr(self, "_result_page_start", 0)
        if 0 <= local < len(self._result_widgets):
            return self._result_widgets[local]
        return None

    def _build_result_item(self, idx: int, hit: Any, query: str) -> None:
        t = theme.active_tokens()
        item = ResultItem()
        hl = QtWidgets.QHBoxLayout(item)
        hl.setContentsMargins(0, 0, 6, 0)
        hl.setSpacing(0)
        bar = QtWidgets.QFrame()
        bar.setFixedWidth(3)
        hl.addWidget(bar)
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(8, 5, 2, 5)
        body.setSpacing(3)
        r1 = QtWidgets.QHBoxLayout()
        r1.setSpacing(6)
        name = getattr(hit, "doc_name", "") or getattr(hit, "doc_title", "") or getattr(hit, "rel_path", "")
        name_label = QtWidgets.QLabel("《%s》" % name)
        name_label.setFont(theme.app_font(12, QtGui.QFont.Bold))
        r1.addWidget(name_label)
        pg = "P%d" % hit.page if hit.page == hit.page_end else "P%d-%d" % (hit.page, hit.page_end)
        page_label = QtWidgets.QLabel(pg)
        page_label.setStyleSheet("color:%s;font-weight:700;" % t["ACCENT"])
        page_label.setFont(theme.mono_font(12, QtGui.QFont.Bold))
        r1.addWidget(page_label)
        r1.addStretch(1)
        kind_label = QtWidgets.QLabel(KIND_LABELS.get(hit.kind, hit.kind))
        kind_label.setStyleSheet("background:%s;color:%s;border-radius:4px;padding:1px 5px;font-size:11px;"
                                 % (t["CHIP_BG"], t["MUTED"]))
        r1.addWidget(kind_label)
        body.addLayout(r1)
        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(0)
        snippet_labels: List[QtWidgets.QLabel] = []
        match_labels: List[QtWidgets.QLabel] = []
        plain_labels: List[QtWidgets.QLabel] = []
        for seg, is_mark in snippet_segments(hit.text, query, max_units=42):
            lb = QtWidgets.QLabel(seg)
            if is_mark:
                lb.setStyleSheet("background:%s;color:%s;font-weight:700;"
                                 % (t["ACCENT_SOFT"], t["ACCENT"]))
                match_labels.append(lb)
            else:
                lb.setStyleSheet("color:%s;" % t["TEXT_SECONDARY"])
                plain_labels.append(lb)
            lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            r2.addWidget(lb)
            snippet_labels.append(lb)
        r2.addStretch(1)
        body.addLayout(r2)
        hl.addLayout(body, 1)
        for w in (name_label, page_label, kind_label):
            w.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        item.clicked.connect(lambda i=idx: self._on_result_click(i))
        item.keyPressed.connect(self._on_result_key)
        self.results_layout.addWidget(item)
        self._result_widgets.append({
            "frame": item, "bar": bar, "name_label": name_label, "page_label": page_label,
            "kind_label": kind_label, "snippet_labels": snippet_labels,
            "match_labels": match_labels, "plain_labels": plain_labels,
        })
        self._paint_result_item(idx)

    def _paint_result_item(self, idx: int) -> None:
        item = self._result_item_for(idx)
        if item is None:
            return
        t = theme.active_tokens()
        selected = (idx == self.current_index)
        bg = t["ROW_SELECTED"] if selected else "transparent"
        item["frame"].setStyleSheet(
            "QFrame#ResultItem{background:%s;border-radius:6px;}" % bg)
        item["bar"].setStyleSheet(
            "background:%s;border-radius:2px;" % (t["ACCENT"] if selected else "transparent"))
        item["selected"] = selected

    def _on_result_click(self, idx: int) -> None:
        self.select_hit(idx)
        item = self._result_item_for(idx)
        if item is not None:
            try:
                item["frame"].setFocus()
            except (RuntimeError, AttributeError, KeyError, TypeError):  # 兜底：非关键失败忽略
                pass

    def _on_result_key(self, key: int) -> None:
        if key == QtCore.Qt.Key_Down:
            self._move_selection(1)
        elif key == QtCore.Qt.Key_Up:
            self._move_selection(-1)
        elif key == QtCore.Qt.Key_Left:
            self.flip_page(-1)
        elif key == QtCore.Qt.Key_Right:
            self.flip_page(1)

    def _move_selection(self, delta: int) -> None:
        if not self.hits:
            return
        if self.current_index < 0:
            self.select_hit(0)
            return
        i = max(0, min(len(self.hits) - 1, self.current_index + delta))
        if i != self.current_index:
            self.select_hit(i)
            item = self._result_item_for(i)
            if item is not None:
                try:
                    item["frame"].setFocus()
                    self.results_scroll.ensureWidgetVisible(item["frame"])
                except (RuntimeError, AttributeError, KeyError, TypeError):  # 兜底：非关键失败忽略
                    pass
