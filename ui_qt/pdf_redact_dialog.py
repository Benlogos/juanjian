# -*- coding: utf-8 -*-
"""PDF 影像打码入口（Qt 版）：先列候选让人挑，再按选择渲染并显示自检结论。

- 只调用 ``redact_pdf.candidates / redact_pdf.redact_pdf``（以及扫描件时的
  ``redact_scan.scan_candidates / redact_scan.redact_scan``），不重写算法；
- 所有耗时步骤在工作线程里跑，事件经 ``queue.Queue`` 回到主线程 QTimer 处理；
- 水印擦除/自检结论完全来自 ``redact_pdf`` 返回的 ``safe / msg / pages``，
  界面不弱化「自检未通过」提示。
"""
from __future__ import annotations

import os
import queue
import threading
from typing import Any, Callable, Dict, List, Optional, Set

from PySide6 import QtCore, QtGui, QtWidgets

from . import theme
from .widgets import AppButton, DataTable, Divider, InfoBar, LinearProgress, ModalDialog


class PdfRedactDialog(QtWidgets.QDialog):
    def __init__(self, parent: Optional[QtWidgets.QWidget], pdf_path: str,
                 opts: Optional[Dict[str, Any]] = None, *,
                 redact_module: Any = None,
                 scan_module: Any = None,
                 on_edit_rules: Optional[Callable[[str], None]] = None,
                 on_done: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        super().__init__(parent)
        if redact_module is None:
            import redact_pdf as redact_module  # type: ignore[no-redef]
        self._redact = redact_module
        self._scan = scan_module
        self.pdf_path = os.path.abspath(pdf_path)
        self.opts = dict(opts or {})
        self._on_edit_rules = on_edit_rules
        self._on_done = on_done
        self.candidates: List[Dict[str, Any]] = []
        self.kept_terms: Set[str] = set()
        self.scan_mode = False
        self.busy = False
        self._rendering = False        # 正在渲染打码件（不可取消的不可逆步骤）
        self._task_gen = 0             # 任务代际：旧任务的队列事件一律丢弃
        self._hide_on_done = False     # 渲染中点了关闭：后台跑完后自动收尾
        self._allow_close = False
        self.result: Optional[Dict[str, Any]] = None
        self.error = ""
        self.q: "queue.Queue[tuple]" = queue.Queue()

        self.setObjectName("PdfRedactDialog")
        self.setWindowTitle("PDF 打码 · " + os.path.basename(self.pdf_path))
        self.setModal(True)
        self.resize(760, 620)
        self.setMinimumSize(620, 480)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)

        title = QtWidgets.QLabel("打码前挑一遍 · " + os.path.basename(self.pdf_path))
        title.setProperty("role", "h2")
        root.addWidget(title)
        desc = QtWidgets.QLabel(
            "第一步只列出这份 PDF 里会被打码的对象，不会改文件；"
            "选中的行可设为「保留不动（不打码）」，确认后才真正生成打码件。")
        desc.setProperty("role", "muted")
        desc.setWordWrap(True)
        root.addWidget(desc)

        self.status_label = QtWidgets.QLabel("正在分析这份 PDF 里会被打码的内容…")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.progress = LinearProgress(0)
        self.progress.setRange(0, 0)  # busy 动画
        root.addWidget(self.progress)

        self.table = DataTable(["原文", "类型", "次数", "处理"], [],
                               empty_text="正在读取文字层并统计候选…")
        self.table.setMinimumHeight(220)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda _i: self.toggle_selected_keep())
        root.addWidget(self.table, 1)

        mid = QtWidgets.QHBoxLayout()
        mid.setSpacing(6)
        self.toggle_btn = AppButton("保留选中（不打码）", variant="soft", size="small")
        self.toggle_btn.clicked.connect(self.toggle_selected_keep)
        self.toggle_btn.setEnabled(False)
        mid.addWidget(self.toggle_btn)
        self.auto_btn = AppButton("恢复自动", variant="ghost", size="small")
        self.auto_btn.clicked.connect(self.clear_kept)
        self.auto_btn.setEnabled(False)
        mid.addWidget(self.auto_btn)
        self.edit_rules_btn = AppButton("编辑规则…", variant="ghost", size="small")
        self.edit_rules_btn.clicked.connect(self._edit_rules)
        self.edit_rules_btn.setVisible(bool(on_edit_rules))
        mid.addWidget(self.edit_rules_btn)
        mid.addStretch(1)
        self.kept_label = QtWidgets.QLabel("")
        self.kept_label.setProperty("role", "muted")
        mid.addWidget(self.kept_label)
        root.addLayout(mid)

        self.result_bar = InfoBar("", variant="info")
        self.result_bar.setVisible(False)
        root.addWidget(self.result_bar)
        self.result_label = QtWidgets.QLabel("")
        self.result_label.setProperty("role", "secondary")
        self.result_label.setWordWrap(True)
        self.result_label.setVisible(False)
        root.addWidget(self.result_label)
        root.addWidget(Divider())

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.cancel_btn = AppButton("取消", variant="ghost", size="small")
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)
        self.start_btn = AppButton("按这个打码", variant="primary", size="small")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(lambda: self.start_redact())
        foot.addWidget(self.start_btn)
        root.addLayout(foot)

        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(80)
        QtCore.QTimer.singleShot(10, self._start_scan)

    # ------------------------------------------------------------ 扫描候选
    def _start_scan(self) -> None:
        self._launch(self._scan_work)

    def _launch(self, fn: Callable[[], None]) -> None:
        self.busy = True
        self.progress.setVisible(True)
        self._task_gen += 1
        gen = self._task_gen
        self._update_buttons()

        def runner() -> None:
            try:
                fn()
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.q.put(("fail", gen, repr(exc)))
        threading.Thread(target=runner, daemon=True).start()

    def _scan_work(self) -> None:
        gen = self._task_gen
        scan_mode = False
        try:
            cands = self._redact.candidates(self.pdf_path, self.opts)
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            no_text = isinstance(exc, getattr(self._redact, "NoTextLayer", ()))
            if no_text and self._scan is not None:
                self.q.put(("scan_mode", gen, True))
                try:
                    cands = self._scan.scan_candidates(self.pdf_path, self.opts)
                    scan_mode = True
                except Exception as exc2:  # 兜底：异常降级，继续后续流程
                    self.q.put(("fail", gen, str(exc2) or repr(exc2)))
                    return
            else:
                self.q.put(("fail", gen, str(exc) or repr(exc)))
                return
        self.q.put(("cands", gen, list(cands or []), scan_mode))

    def _candidate_rows(self) -> List[List[Any]]:
        rows: List[List[Any]] = []
        for c in self.candidates:
            raw = str(c.get("raw", ""))
            kept = raw in self.kept_terms
            action: Any = ("保留不动（不打码）", "warn") if kept else "按规则打码"
            rows.append([raw, str(c.get("label") or c.get("kind") or ""),
                         str(c.get("count", "")), action])
        return rows

    def _refresh_table(self) -> None:
        row = self.table.selected_row()
        self.table.set_rows(self._candidate_rows())
        if 0 <= row < len(self.candidates):
            self.table.select_row(row)
        self._update_buttons()

    def _update_buttons(self) -> None:
        row = self.table.selected_row()
        has_sel = 0 <= row < len(self.candidates)
        self.toggle_btn.setEnabled(has_sel and not self.busy)
        self.auto_btn.setEnabled(bool(self.kept_terms) and not self.busy)
        self.start_btn.setEnabled(bool(self.candidates) and not self.busy)
        # 渲染中禁用「取消/编辑规则」：渲染不可中断，关窗要走 closeEvent 的确认
        # 并让结果回传主窗（第二轮审查 P1-6）。
        self.cancel_btn.setEnabled(not self._rendering)
        self.edit_rules_btn.setEnabled(not self.busy)
        self.kept_label.setText(
            "已保留 %d 条" % len(self.kept_terms) if self.kept_terms else "")
        if has_sel:
            raw = str(self.candidates[row].get("raw", ""))
            self.toggle_btn.setText(
                "恢复自动（按规则打码）" if raw in self.kept_terms else "保留选中（不打码）")

    # ------------------------------------------------------------ 用户操作
    def toggle_selected_keep(self) -> None:
        if self.busy:
            return
        row = self.table.selected_row()
        if not (0 <= row < len(self.candidates)):
            return
        raw = str(self.candidates[row].get("raw", ""))
        if not raw:
            return
        if raw in self.kept_terms:
            self.kept_terms.discard(raw)
        else:
            self.kept_terms.add(raw)
        self._refresh_table()

    def clear_kept(self) -> None:
        if self.busy or not self.kept_terms:
            return
        self.kept_terms.clear()
        self._refresh_table()

    def _edit_rules(self) -> None:
        cb = self._on_edit_rules
        if self.busy:
            return
        if callable(cb):
            self.reject()
            cb(self.pdf_path)

    def effective_opts(self) -> Dict[str, Any]:
        """把界面上的「保留不动」并进 opts 的手工清单（不改全局清单）。"""
        opts = dict(self.opts)
        manual = [dict(m) for m in (opts.get("manual") or []) if isinstance(m, dict)]
        kept = set(self.kept_terms)
        manual = [m for m in manual if str(m.get("term")) not in kept]
        manual.extend({"term": t, "action": "keep", "repl": ""} for t in sorted(kept))
        opts["manual"] = manual
        return opts

    # ------------------------------------------------------------ 渲染
    def start_redact(self, *, confirm: bool = True) -> None:
        if self.busy or not self.candidates:
            return
        if confirm:
            ok = ModalDialog.confirm(
                self, "确认打码",
                "这一步会真的生成打码件，不可撤销。\n"
                "清单里标为「保留不动」的条目会保持明文，其余按当前规则处理。\n\n继续？",
                ok_text="按这个打码", danger=True)
            if not ok:
                return
        opts = self.effective_opts()
        scan_mode = self.scan_mode
        self._task_gen += 1
        gen = self._task_gen

        def work() -> None:
            try:
                if scan_mode and self._scan is not None:
                    res = self._scan.redact_scan(self.pdf_path, opts=opts)
                else:
                    res = self._redact.redact_pdf(self.pdf_path, opts=opts)
                self.q.put(("done", gen, res))
            except Exception as exc:  # 兜底：异常降级，继续后续流程
                self.q.put(("fail", gen, str(exc) or repr(exc)))
        self.busy = True
        self._rendering = True
        self.result = None
        self.error = ""
        self.result_bar.setVisible(False)
        self.result_label.setVisible(False)
        self.status_label.setStyleSheet("")
        self.status_label.setText("正在渲染打码件并自检…（整卷可能需要一两分钟）")
        self.progress.setVisible(True)
        self._update_buttons()
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ 队列轮询
    def _poll(self) -> None:
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                return
            kind = item[0]
            gen = item[1] if len(item) > 1 else None
            if gen is not None and gen != self._task_gen:
                continue            # 旧代际（已取消/已重开）的事件一律丢弃
            if kind == "scan_mode":
                self.scan_mode = True
                self.status_label.setText("没有文字层，改用 OCR 坐标分析（整卷较慢，请耐心等待）…")
            elif kind == "cands":
                _, _gen, cands, scan_mode = item
                self.scan_mode = bool(scan_mode)
                self.candidates = list(cands)
                self.kept_terms.clear()
                self.busy = False
                self.progress.setVisible(False)
                self._refresh_table()
                if not self.candidates:
                    self.status_label.setText(
                        "没有找到可打码的内容 —— 这份文件里没有能识别的姓名、单位、地址或号码。")
                    self.table.set_empty_text("没有找到可打码的内容")
                elif self.scan_mode:
                    self.status_label.setText(
                        "扫描件：共 %d 条候选，按 OCR 行级坐标定位打码（整页栅格化，文字层清空）"
                        % len(self.candidates))
                else:
                    self.status_label.setText(
                        "共 %d 条候选。选中的行可设为「保留不动（不打码）」，确认后再点右下角「按这个打码」。"
                        % len(self.candidates))
            elif kind == "done":
                _, _gen, res = item
                self._render_finished(res)
            elif kind == "fail":
                _, _gen, msg = item
                self._render_failed(str(msg))

    def _render_finished(self, res: Any) -> None:
        """渲染完成（含「关闭窗口后后台继续跑完」的情形）：照常回传主窗。"""
        self._rendering = False
        self.busy = False
        self.progress.setVisible(False)
        self.result = res if isinstance(res, dict) else {"raw": res}
        self._show_result(self.result)
        self._update_buttons()
        if callable(self._on_done):
            try:
                self._on_done(self.result)
            except Exception:  # 兜底：刷新/绘制失败不阻断响应
                pass
        if self._hide_on_done:
            self._allow_close = True
            self.done(QtWidgets.QDialog.Accepted)

    def _render_failed(self, msg: str) -> None:
        self._rendering = False
        self.busy = False
        self.error = str(msg)
        self.progress.setVisible(False)
        t = theme.active_tokens()
        self.status_label.setStyleSheet("color:%s;font-weight:600;" % t["DANGER"])
        self.status_label.setText("打码未完成：" + str(msg))
        self._update_buttons()
        if self._hide_on_done:
            # 窗口已经隐藏着，但失败也要回传主窗留痕，不能静默。
            if callable(self._on_done):
                try:
                    self._on_done({"pdf": "", "note": "", "safe": False,
                                   "msg": "打码未完成：" + str(msg), "pages": [], "res": None})
                except Exception:  # 兜底：刷新/绘制失败不阻断响应
                    pass
            self._allow_close = True
            self.done(QtWidgets.QDialog.Rejected)

    def _show_result(self, res: Dict[str, Any]) -> None:
        t = theme.active_tokens()
        pages = list(res.get("pages") or [])
        res_obj = res.get("res")
        n_spans = len(getattr(res_obj, "spans", None) or [])
        n_rects = sum(len(p.get("rects") or []) for p in pages if isinstance(p, dict))
        wm_n = sum(len(p.get("wm") or []) for p in pages if isinstance(p, dict))
        stats = res.get("stats") if isinstance(res.get("stats"), dict) else {}
        safe = bool(res.get("safe"))
        msg = str(res.get("msg") or "")
        bits = ["命中 %d 处涉敏内容，盖了 %d 个块" % (n_spans, n_rects)]
        if wm_n:
            # 报实际处理结果（擦净 / 回退黑块），不拿计划处数冒充已擦除。
            if "wm_erased" in stats:
                bit = "斜排水印擦净 %d 处" % int(stats.get("wm_erased", 0) or 0)
                if int(stats.get("wm_fallback", 0) or 0):
                    bit += "、擦不掉回退黑块 %d 处" % int(stats.get("wm_fallback", 0) or 0)
                bits.append(bit)
            else:
                bits.append("另擦除斜排水印 %d 处" % wm_n)
        self.status_label.setStyleSheet("")
        self.status_label.setText("，".join(bits) + "。")
        self.result_bar.setVisible(True)
        self.result_bar.setProperty("variant", "success" if safe else "danger")
        try:
            theme.repolish(self.result_bar)
        except Exception:  # 兜底：非关键失败忽略
            pass
        if safe:
            self.result_bar.set_text("自检通过：文字层已清空，成品可外发前复核。", title="打码完成")
            self.result_label.setStyleSheet("color:%s;" % t["SUCCESS"])
            self.result_label.setText("自检通过：文字层已清空")
        else:
            self.result_bar.set_text(
                "自检未通过——" + (msg or "遮挡块未落全，请人工核对后再决定是否使用。"),
                title="打码自检未通过")
            self.result_label.setStyleSheet("color:%s;font-weight:600;" % t["DANGER"])
            self.result_label.setText(
                "自检未通过——" + (msg or "遮挡块未落全，如未人工核对请勿外发"))
        pdf = str(res.get("pdf") or "")
        note = str(res.get("note") or "")
        self.result_label.setVisible(True)
        extra = []
        if pdf:
            extra.append("成品：" + pdf)
        if note:
            extra.append("说明：" + note)
        if extra:
            self.result_label.setText(self.result_label.text() + "\n" + "\n".join(extra))

    def done(self, result: int) -> None:
        try:
            self._poll_timer.stop()
        except Exception:  # 兜底：非关键失败忽略
            pass
        super().done(result)

    def reject(self) -> None:
        """取消/Esc：渲染中不能直接丢弃（结果仍会落盘），走关闭确认。"""
        if self._rendering and not self._allow_close:
            self.close()
            return
        self._task_gen += 1      # 作废在途的候选扫描结果
        self._allow_close = True
        super().reject()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._allow_close:
            event.accept()
            return
        if self._rendering:
            ok = ModalDialog.confirm(
                self, "打码正在渲染中",
                "打码件正在渲染（不可逆步骤），中途停下也不能把已写出的文件收回去。\n\n"
                "可以先关掉这个窗口，任务会在后台继续跑完；完成后主窗口会照常记录自检结论"
                "与成品路径。\n\n确定现在关闭窗口？",
                ok_text="关闭窗口（后台继续）", cancel_text="继续等待", danger=False)
            if not ok:
                event.ignore()
                return
            # 不真关：隐藏并把结果回传留着，后台跑完后再真正 done()
            self._hide_on_done = True
            self.hide()
            event.ignore()
            return
        self._task_gen += 1
        self._allow_close = True
        event.accept()
