# -*- coding: utf-8 -*-
"""主窗（工具/引擎混入）：工具窗启动 / 解析 / 引擎状态 / 轮询 / 关闭与托盘（自 ui_qt/main_window.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `MainWindow` 的「工具窗拉起」「文件添加 / 拖放」「解析」
「引擎状态」「日志 / 状态」「轮询主循环」「关闭 / 托盘」几段方法（51 个）整体搬到此，
由 `MainWindow` 继承（`MainWindowToolsMixin`）。

单向依赖：stdlib / PySide6 / `juanjian_app` 服务层 / `.dialogs` / `.widgets` /
`.pdf_redact_dialog` / `.theme` / `.app`；不 import `ui_qt.main_window`。
"""

from __future__ import annotations

import datetime as dt
import html as _html
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import activity_log as oplog
import mineru_core as core
import paths
from juanjian_app import config as app_cfg
from juanjian_app import lifecycle as app_lifecycle
from juanjian_app import parse_service as app_parse
from juanjian_app import tool_windows as app_tools

from . import theme
from .app import APP_ICON
from .dialogs import RuleEditorDialog
from .pdf_redact_dialog import PdfRedactDialog
from .widgets import ModalDialog


class MainWindowToolsMixin:
    """主窗工具/引擎混入：工具窗启动 / 解析 / 引擎 / 轮询 / 关闭（自 MainWindow 拆出，2027-01-01）。"""

    def _launch_tool(self, script: str, args: List[str], label: str) -> Optional[subprocess.Popen]:
        handle = None
        log_path = ""
        try:
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), script)
            # stderr 落日志文件：工具窗启动即崩时不能只留一句「异常退出（退出码 1）」，
            # 要能把最后一行 traceback 带进日志/状态栏（第二轮审查 L2）。
            try:
                log_dir = os.path.join(paths.log_dir(), "tools")
                os.makedirs(log_dir, exist_ok=True)
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                log_path = os.path.join(log_dir, "%s-%s.log" % (
                    os.path.splitext(script)[0] or "tool", stamp))
                handle = open(log_path, "ab")
            except OSError:
                log_path = ""
            kw: Dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL}
            kw["stderr"] = handle if handle is not None else subprocess.DEVNULL
            if os.name == "nt":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            proc = subprocess.Popen([sys.executable, path] + list(args), **kw)
            rec = app_tools.record_launch(self._review_procs, proc, label=label,
                                          script=script, args=list(args))
            if log_path:
                rec["log_path"] = log_path
            self._log("已打开%s" % label, "dim")
            self._write_status("已打开" + label)
            return proc
        except Exception as exc:
            self._log("启动%s失败：%r" % (label, exc), "err")
            return None
        finally:
            # 父进程把写端交给子进程后可以立刻关掉自己的句柄（子进程仍持有）。
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass

    def active_review_windows(self) -> List[Dict[str, Any]]:
        return app_tools.active_windows(self._review_procs)

    # ------------------------------------------------------------ 独立工具窗（Qt 子进程）
    def _review_initial_dir(self) -> str:
        for coll in (self.d_files, self.files):
            if coll:
                d = os.path.dirname(str(coll[-1].get("path") or ""))
                if d and os.path.isdir(d):
                    return d
        try:
            d = core.OUTPUT_DIR
            if d and os.path.isdir(d):
                return d
        except OSError:  # 兜底：非关键失败忽略
            pass
        return ""

    def _source_pdf_for_md(self, md: str) -> str:
        target = os.path.normcase(os.path.abspath(md))
        for f in self.files:
            out = str(f.get("out") or "")
            src = str(f.get("path") or "")
            if out and src and os.path.normcase(os.path.abspath(out)) == target:
                if os.path.isfile(src):
                    return src
        guess = os.path.splitext(os.path.abspath(md))[0] + ".pdf"
        return guess if os.path.isfile(guess) else ""

    @staticmethod
    def _check_pdf_openable(pdf_path: str) -> str:
        """选完 PDF 先试着打开一下；打不开返回原因（空串 = 正常）。"""
        try:
            import pypdfium2 as pdfium
        except ImportError:  # 兜底：失败时走默认分支（返回/继续）
            return ""
        try:
            doc = pdfium.PdfDocument(pdf_path)
            try:
                pages = len(doc)
            finally:
                try:
                    doc.close()
                except Exception:  # 兜底：非关键失败忽略
                    pass
            if pages < 1:
                return "PDF 里没有页面"
            return ""
        except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
            return str(exc) or repr(exc)

    def _start_ocr_review(self) -> None:
        """OCR 校阅台：第 1 步选 Markdown，第 2 步选原 PDF，之后拉起独立 Qt 工具窗。"""
        md, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "OCR 校阅台（第 1 步／共 2 步）· 选择要校阅的 Markdown 稿",
            self._review_initial_dir(),
            "Markdown (*.md);;全部文件 (*.*)")
        if not md:
            self._write_status("已取消打开 OCR 校阅台")
            return
        md = os.path.abspath(md)
        if not os.path.isfile(md):
            self._log("找不到所选 Markdown：%s" % md, "err")
            self._write_status("找不到所选 Markdown")
            return
        suggested = self._source_pdf_for_md(md)
        pdf, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "OCR 校阅台（第 2 步／共 2 步）· 选择这份稿对应的原 PDF",
            suggested or os.path.dirname(md),
            "PDF (*.pdf);;全部文件 (*.*)")
        if not pdf:
            self._write_status("已取消打开 OCR 校阅台")
            return
        pdf = os.path.abspath(pdf)
        err = self._check_pdf_openable(pdf)
        if err:
            QtWidgets.QMessageBox.warning(
                self, "原 PDF 打不开",
                "这个文件作为 PDF 打不开：\n%s\n\n%s\n\n"
                "图文校阅需要「Markdown 稿 + 对应的原 PDF」两个文件，请重新选择原 PDF。"
                % (pdf, err))
            self._log("原 PDF 打不开：%s（%s）" % (pdf, err), "err")
            self._write_status("原 PDF 打不开，已取消打开 OCR 校阅台")
            return
        self._launch_ocr_review(md, pdf)

    def _launch_ocr_review(self, md: str, pdf: str) -> None:
        md, pdf = os.path.abspath(md), os.path.abspath(pdf)
        base = os.path.splitext(os.path.basename(md))[0]
        review_dir = os.path.join(os.path.dirname(md), "校阅", base)
        args = ["--md", md, "--pdf", pdf,
                "--store", os.path.join(review_dir, "OCR校阅记录.json"),
                "--outdir", os.path.join(review_dir, "导出"),
                "--cache-dir", os.path.join(review_dir, "页面缓存")]
        self._launch_tool("ocr_review_qt.py", args, "OCR 校阅台")

    def _start_entity_review(self) -> None:
        """主体复核台：选同案 Markdown（可多选），选完直接进操作台。"""
        picked, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "主体复核台 · 选择同案 Markdown（可多选：同案多卷请一起选上）",
            self._review_initial_dir(),
            "Markdown (*.md);;全部文件 (*.*)")
        if not picked:
            self._write_status("已取消打开主体复核台")
            return
        mds: List[str] = []
        skipped: List[str] = []
        for p in picked:
            ap = os.path.abspath(p)
            if os.path.isfile(ap) and ap.lower().endswith(".md"):
                if ap not in mds:
                    mds.append(ap)
            else:
                skipped.append(os.path.basename(ap))
        if not mds:
            self._log("主体复核台需要 .md 稿子，所选文件都不是 Markdown："
                      + "、".join(skipped[:3]), "err")
            self._write_status("主体复核台需要 Markdown 稿")
            return
        if skipped:
            self._log("已忽略非 Markdown 文件：" + "、".join(skipped[:3]), "dim")
        self._launch_entity_review(mds)

    def _launch_entity_review(self, mds: List[str]) -> None:
        mds = [os.path.abspath(p) for p in mds]
        if not mds:
            return
        md_dir = os.path.dirname(mds[0])
        outdir = os.path.join(md_dir, "复核")
        legacy = os.path.join(md_dir, "案件级实体映射.json")
        registry = (legacy if (os.path.isfile(legacy)
                               and not os.path.isfile(os.path.join(outdir, "案件级实体映射.json")))
                    else os.path.join(outdir, "案件级实体映射.json"))
        args = ["--md"] + mds + ["--registry", registry,
                                 "--trial-dir", outdir, "--recall-v2"]
        self._launch_tool("entity_review_qt.py", args, "主体复核台")

    def _launch_quickfind(self) -> None:
        """卷宗速查：拉起 Qt 版 quickfind_qt.py（旧 Tk 入口已退役）。"""
        self._launch_tool("quickfind_qt.py", [], "卷宗速查")

    def _on_desens_entity_review(self) -> None:
        chosen: List[Dict[str, Any]] = []
        row = self._selected_desens_row()
        if 0 <= row < len(self.d_files):
            chosen = [self.d_files[row]]
        elif len(self.d_files) == 1:
            chosen = list(self.d_files)
        if not chosen:
            if self.d_files:
                self._write_status("先在列表里选中要复核的 md（同案多卷可分别复核），再点「主体复核」")
            else:
                self._write_status("还没有待脱敏的 md，先点「添加 Markdown」")
            return
        mds: List[str] = []
        missing: List[str] = []
        for f in chosen:
            p = str(f.get("path") or "")
            if p.lower().endswith(".md") and os.path.isfile(p):
                ap = os.path.abspath(p)
                if ap not in mds:
                    mds.append(ap)
            else:
                missing.append(os.path.basename(p) if p else "?")
        if missing:
            self._log("文件不在了：" + "、".join(missing[:3]), "err")
        if not mds:
            self._write_status("所选文件不是可用的 Markdown")
            return
        self._launch_entity_review(mds)

    # ------------------------------------------------------------ PDF 打码入口
    def _open_pdf_redact(self, path: Optional[str] = None) -> None:
        redact_mod = self._redact_module
        if redact_mod is None:
            try:
                import redact_pdf as redact_mod  # type: ignore[no-redef]
            except ImportError as exc:
                QtWidgets.QMessageBox.warning(
                    self, "打码不可用",
                    "缺少影像打码模块（redact_pdf.py 或 pypdfium2）。\n\n"
                    "这个功能需要 pypdfium2 来读 PDF 的字符坐标。\n%r" % (exc,))
                return
        scan_mod = self._redact_scan_module
        if scan_mod is None and self._redact_module is None:
            try:
                import redact_scan as scan_mod  # type: ignore[no-redef]
            except ImportError:  # 兜底：异常降级，继续后续流程
                scan_mod = None
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "选择要打码的 PDF", self._review_initial_dir(),
                "PDF (*.pdf);;全部文件 (*.*)")
            if not path:
                self._write_status("已取消 PDF 打码")
                return
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            self._log("找不到 PDF：%s" % path, "err")
            self._write_status("找不到要打码的 PDF")
            return
        if scan_mod is not None:
            try:
                needs_guide = bool(scan_mod.needs_parse_guide(path))
            except Exception:  # 兜底：异常降级，继续后续流程
                needs_guide = False
            if needs_guide:
                ok = ModalDialog.confirm(
                    self, "扫描件需要先解析",
                    "这份 PDF 没有文字层（很可能是扫描件或拍照件）。\n\n"
                    "扫描件打码要先有 MinerU 的解析结果（块级文本与表格结构）才能检测"
                    "敏感内容并做行级定位，现在还没有它的解析记录。\n\n"
                    "请先到「文档解析」把它跑一遍（清晰印刷体选「基础」档即可，速度快），"
                    "完成后再回来点打码。\n\n是否现在把它加入解析列表并切到「文档解析」页？",
                    ok_text="加入解析并前往", cancel_text="取消")
                if ok:
                    self.add_parse_files([path])
                    self.show_view("parse")
                    self._log("已加入解析列表：选好档位后点「开始解析」，完成后再回来打码", "dim")
                else:
                    self._write_status("已取消：扫描件需先解析再打码")
                return
        opts = self._desens_opts(path)
        dlg = PdfRedactDialog(
            self, path, opts, redact_module=redact_mod, scan_module=scan_mod,
            on_edit_rules=self._pdf_edit_rules, on_done=self._on_pdf_redacted)
        self._pdf_redact_dialog = dlg
        dlg.exec()

    def _pdf_edit_rules(self, path: str) -> None:
        snapshot = {"level": self.d_level, "enable": dict(self.d_rule_enable),
                    "judicial": self.d_judicial, "gov": self.d_gov,
                    "terms": list(self.d_terms)}
        dlg = RuleEditorDialog(self, snapshot)
        dlg.exec()
        if dlg.result_state:
            self._apply_rule_state(dlg.result_state)
            self._open_pdf_redact(path)

    def _on_pdf_redacted(self, res: Dict[str, Any]) -> None:
        pdf = str(res.get("pdf") or "")
        note = str(res.get("note") or "")
        if not pdf:
            # 渲染失败（含关窗后后台失败）也要留痕，不能悄无声息
            self._log("打码未完成：" + (str(res.get("msg") or "") or "未知原因"), "err")
            self._write_status("PDF 打码未完成：" + (str(res.get("msg") or "") or "未知原因"))
            return
        safe = bool(res.get("safe"))
        pages = list(res.get("pages") or [])
        res_obj = res.get("res")
        n_spans = len(getattr(res_obj, "spans", None) or [])
        n_rects = sum(len(p.get("rects") or []) for p in pages if isinstance(p, dict))
        wm_n = sum(len(p.get("wm") or []) for p in pages if isinstance(p, dict))
        stats = res.get("stats") if isinstance(res.get("stats"), dict) else {}
        if wm_n and "wm_erased" in stats:
            extra = "，水印擦净 %d 处" % int(stats.get("wm_erased", 0) or 0)
            if int(stats.get("wm_fallback", 0) or 0):
                extra += "、回退黑块 %d 处" % int(stats.get("wm_fallback", 0) or 0)
        else:
            extra = "，另擦除斜排水印 %d 处" % wm_n if wm_n else ""
        self._last_redact = {
            "pdf": pdf, "note": note, "safe": safe,
            "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._log("  命中 %d 处涉敏内容，盖了 %d 个块%s" % (n_spans, n_rects, extra), "dim")
        if safe:
            self._log("  自检通过：文字层已清空", "ok")
        else:
            self._log("  自检未通过——" + (str(res.get("msg") or "") or "请人工核对"), "err")
        if pdf:
            self._log("  成品：%s" % pdf, "ok")
        if note:
            self._log("  说明：%s" % note, "dim")
        self._write_status("PDF 打码完成：" + os.path.basename(pdf)
                           + ("（自检通过）" if safe else "（自检未通过，请人工核对）"))
        self._refresh_views()

    # ============================================================ 文件添加 / 拖放
    def _on_parse_add(self) -> None:
        if self.parsing:
            return
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "选择要识别的文档", "",
            "可识别文档 (*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;"
            "PDF (*.pdf);;图片 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;全部文件 (*.*)")
        if paths:
            self.add_parse_files(list(paths))
            self.show_view("parse")

    def add_parse_files(self, paths: List[str]) -> int:
        have = {os.path.normcase(os.path.abspath(f["path"])) for f in self.files}
        added = 0
        for p in paths or []:
            p = os.path.abspath(str(p))
            if not os.path.isfile(p):
                continue
            if os.path.splitext(p)[1].lower() not in (
                    ".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
                continue
            if os.path.normcase(p) in have:
                continue
            have.add(os.path.normcase(p))
            self.files.append({"path": p, "status": "待解析", "out": ""})
            added += 1
        if added:
            self._log("已加入 %d 个待解析文件" % added, "dim")
            self._write_status("已加入 %d 个待解析文件" % added)
            self._refresh_views()
        return added

    def _on_desens_add(self) -> None:
        if self.desensing:
            return
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "选择 Markdown 稿", "", "Markdown (*.md *.markdown);;全部文件 (*.*)")
        if paths:
            self.add_desens_files(list(paths))

    def add_desens_files(self, paths: List[str]) -> int:
        have = {os.path.normcase(os.path.abspath(f["path"])) for f in self.d_files}
        added = 0
        for p in paths or []:
            p = os.path.abspath(str(p))
            if not os.path.isfile(p) or os.path.splitext(p)[1].lower() not in (".md", ".markdown"):
                continue
            if os.path.normcase(p) in have:
                continue
            have.add(os.path.normcase(p))
            self.d_files.append({"path": p, "status": "待脱敏"})
            added += 1
        if added:
            self._log("已加入 %d 个待脱敏文件" % added, "dim")
            self._refresh_views()
        return added

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        paths: List[str] = []
        for url in event.mimeData().urls():
            p = url.toLocalFile()
            if not p:
                continue
            if os.path.isdir(p):
                try:
                    for name in os.listdir(p):
                        full = os.path.join(p, name)
                        if os.path.isfile(full):
                            paths.append(full)
                except OSError:
                    pass
            elif os.path.isfile(p):
                paths.append(p)
        pdfs = [p for p in paths
                if os.path.splitext(p)[1].lower() in (".pdf", ".png", ".jpg", ".jpeg",
                                                       ".bmp", ".tif", ".tiff", ".webp")]
        mds = [p for p in paths if os.path.splitext(p)[1].lower() in (".md", ".markdown")]
        n1 = self.add_parse_files(pdfs) if pdfs else 0
        n2 = self.add_desens_files(mds) if mds else 0
        if n1 and not n2:
            self.show_view("parse")
        elif n2 and not n1:
            self.show_view("desens")
        elif not n1 and not n2:
            self._write_status("拖入的文件没有 PDF/图片/Markdown")
        if n1 or n2:
            self._refresh_views()
            self._flash_drop_feedback(n1, n2)
        event.acceptProposedAction()

    def _flash_drop_feedback(self, n_pdf: int, n_md: int) -> None:
        parts = []
        if n_pdf:
            parts.append("%d 个文档" % n_pdf)
        if n_md:
            parts.append("%d 个 Markdown" % n_md)
        self._write_status("已接收拖入：" + "、".join(parts))

    # ============================================================ 解析
    def on_parse(self) -> None:
        if self.parsing or self.busy:
            return
        todo = app_parse.pending_paths(self.files)
        if not todo:
            self._write_status("没有待解析的文件（已完成的不会重复跑）")
            return
        tval = "standard" if self.parse_tier.currentIndex() == 1 else "basic"
        self.parsing = True
        evt = threading.Event()
        self._parse_cancel = evt
        self._set_parse_controls()
        self._prog.mark = 0
        self.parse_progress.set_value(0)
        self.parse_progress_label.setText("准备中 …")
        self._log("=== 开始解析 %d 个文件（档位 %s）===" % (len(todo), core.tier_label(tval)), "dim")
        self._write_status("正在解析 %d 个文件…" % len(todo))
        thread = threading.Thread(
            target=app_parse.run_parse_batch,
            args=(todo, tval, evt, self.parse_q, self.prog_q),
            kwargs={"log_fn": self._log_cb, "parse_fn": self._parse_fn},
            daemon=True)
        self._parse_thread = thread
        thread.start()
        self._refresh_views()

    def on_parse_cancel(self) -> None:
        evt = getattr(self, "_parse_cancel", None)
        if not self.parsing or evt is None:
            return
        if not evt.is_set():
            evt.set()
            self._log("正在取消解析（终止当前文件并跳过剩余）…", "dim")
            self.parse_cancel_btn.setEnabled(False)

    def _set_parse_controls(self) -> None:
        self.parse_add_btn.setEnabled(not self.parsing)
        self.parse_start_btn.setEnabled((not self.parsing) and bool(app_parse.pending_paths(self.files)))
        self.parse_cancel_btn.setEnabled(bool(self.parsing))
        self.parse_tier.setEnabled(not self.parsing)

    def _drain_parse(self) -> None:
        changed = False
        while True:
            try:
                item = self.parse_q.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "status":
                _, path, st = item
                for f in self.files:
                    if f["path"] == path:
                        f["status"] = st
                changed = True
                self._refresh_views()
            elif kind == "out":
                _, path, out = item
                for f in self.files:
                    if f["path"] == path:
                        f["out"] = out
                        if out:
                            try:
                                oplog.record("解析", os.path.basename(path),
                                             f.get("status", "解析完成"),
                                             {"源文件": path, "产出原稿": out})
                            except Exception:  # 兜底：非关键失败忽略
                                pass
                changed = True
            elif kind == "done":
                _, ok_n, total = item
                evt = self._parse_cancel
                canceled = bool(evt is not None and evt.is_set())
                self.parsing = False
                self._parse_cancel = None
                if canceled:
                    self._log("解析已取消：完成 %d / 共 %d" % (ok_n, total), "err")
                elif ok_n == total:
                    self._log("全部完成：%d 个文件" % ok_n, "ok")
                else:
                    self._log("解析结束：成功 %d / 共 %d" % (ok_n, total), "err")
                self.parse_progress.set_value(0)
                self.parse_progress_label.setText("尚未开始" if not self.files else "等待下一次解析")
                self._write_status("解析完成 %d/%d" % (ok_n, total))
                changed = True
        if changed:
            self._set_parse_controls()
            self._refresh_views()
            self._reload_history_if_visible()

    def _drain_progress(self) -> None:
        ctrl = []
        latest = None
        while True:
            try:
                msg = self.prog_q.get_nowait()
            except queue.Empty:
                break
            if msg[0] == "tick":
                latest = msg
            else:
                ctrl.append(msg)
        for kind in ctrl:
            if kind[0] == "reset":
                self._prog.reset()
                self.parse_progress.set_value(0)
                self.parse_progress_label.setText("排队中 …")
            elif kind[0] == "finish":
                self._prog.finish()
        if latest is not None and self._prog.active:
            info = latest[2]
            self._prog.info = info
            pct = int(info.get("percent") or 0)
            self.parse_progress.set_value(pct)
            self.parse_progress_label.setText(app_parse.format_progress(info, info.get("elapsed", 0)))
            line = self._prog.apply_tick(info)
            if line:
                self._log(line.strip(), "dim")
        elif not ctrl and self.parsing:
            got = self._prog.elapsed_tick(time.time(), self.parsing)
            if got is not None:
                pct, text = got
                self.parse_progress.set_value(pct)
                self.parse_progress_label.setText(text)

    def _update_parse_inspector(self, *_a) -> None:
        row = self.parse_table.selected_row()
        if 0 <= row < len(self.files):
            f = self.files[row]
            self.parse_ins_name.setText(os.path.basename(f.get("path", "")))
            self.parse_ins_status.setText("状态：" + str(f.get("status") or "待解析"))
            self.parse_ins_out.setText("产出：" + (f.get("out") or "—"))
        else:
            self.parse_ins_name.setText("（未选择）")
            self.parse_ins_status.setText("状态：—")
            self.parse_ins_out.setText("产出：—")

    # ============================================================ 引擎状态
    def _set_engine_controls(self) -> None:
        busy = bool(getattr(self, "busy", False))
        for btn in (getattr(self, "eng_start_btn", None),
                    getattr(self, "eng_stop_btn", None),
                    getattr(self, "eng_restart_btn", None)):
            if btn is not None:
                btn.setEnabled(not busy)

    def _engine_action(self, label: str, fn_name: str) -> None:
        if self.busy or self.parsing:
            self._write_status("有任务在进行，暂时不能%s引擎" % label)
            return
        fn = getattr(core, fn_name, None)
        if not callable(fn):
            self._log("缺少引擎操作：%s" % fn_name, "err")
            return
        self.busy = True
        self._set_engine_controls()
        self._log("=== %s引擎 ===" % label, "dim")
        self._write_status("正在%s引擎…" % label)

        def worker() -> None:
            try:
                ok = bool(fn(self._log_cb))
                self._engine_q.put((label, ok, ""))
            except Exception as exc:
                self._log("操作异常: %r" % (exc,), "err")
                self._engine_q.put((label, False, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _drain_engine_action(self) -> None:
        while True:
            try:
                item = self._engine_q.get_nowait()
            except queue.Empty:
                return
            label = item[0] if item else ""
            ok = bool(item[1]) if len(item) > 1 else False
            self.busy = False
            self._set_engine_controls()
            if ok:
                self._log("完成", "ok")
                self._write_status("已%s引擎" % label)
                if label in ("启动", "重启"):
                    self.eng_status.setText("运行中 · GPU 就绪")
                    self.eng_dot.set_state("run")
                else:
                    self.eng_status.setText("已停止")
                    self.eng_dot.set_state("idle")
                    self.eng_detail.setText("加速设备：— · 内存：—")
            else:
                self._log("未达成预期状态，请查看上方日志", "err")
                self._write_status("引擎%s未达成预期，请查看日志" % label)
            self._engine_tick()

    def _engine_tick(self) -> None:
        if self._closing:
            return
        self._engine.refresh(self.busy)

    def _drain_engine(self) -> None:
        try:
            st = self.state_q.get_nowait()
        except queue.Empty:
            return
        res = self._engine.apply_state(st, self.busy)
        if res is None:
            return
        if res.get("error"):
            self.eng_status.setText("状态检测失败")
            self.eng_dot.set_state("warn")
            return
        key = res["status_key"]
        label = {"running_gpu": "运行中 · GPU 就绪", "running_loading": "运行中 · 加载中",
                 "running_checking": "运行中 · 检测中", "stopped": "已停止"}.get(key, "已停止")
        self.eng_status.setText(label)
        self.eng_dot.set_state(
            "run" if res["running"] and res.get("gpu_ready")
            else ("warn" if res["running"] else "idle"))
        mem = res.get("mem_mb") or 0
        self.eng_detail.setText("加速设备：%s · 内存：%s" % (res.get("gpu_text") or "—",
                                                           ("%d MB" % mem) if mem else "—"))

    # ============================================================ 日志 / 状态
    def _log_cb(self, msg: str, tag: str = "info") -> None:
        self.log_q.put((msg, tag))

    def _log(self, msg: str, tag: str = "info") -> None:
        self.log_q.put((msg, tag))

    def _flush_log(self) -> None:
        if not self.log_q.qsize() and not self.log_panel.isVisible():
            return
        lines = []
        while True:
            try:
                msg, tag = self.log_q.get_nowait()
            except queue.Empty:
                break
            t = theme.active_tokens()
            colors = {"info": t["TEXT_SECONDARY"], "dim": t["MUTED"], "muted": t["MUTED"],
                      "ok": t["SUCCESS"], "warn": t["WARN"], "err": t["DANGER"]}
            color = colors.get(tag, colors["info"])
            lines.append('<span style="color:%s;">%s</span>' % (color, _html.escape(str(msg))))
        if lines:
            self.log_panel.append("<br>".join(lines))
            bar = self.log_panel.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _write_status(self, text: str) -> None:
        self.status.set_left(str(text))

    # ============================================================ 轮询主循环
    def _poll(self) -> None:
        if self._closing:
            return
        self._flush_log()
        self._drain_engine()
        self._drain_engine_action()
        self._drain_parse()
        self._drain_progress()
        self._drain_desens()
        self._drain_model()
        try:
            app_tools.poll_windows(self._review_procs, self._log_cb,
                                   lambda: "", lambda rec: self._on_tool_closed(rec))
        except Exception:  # 兜底：非关键失败忽略
            pass
        self._flush_log()

    def _on_tool_closed(self, rec: Dict[str, Any]) -> None:
        code = rec.get("code")
        if code not in (0, None):
            tail = app_tools.log_tail(str(rec.get("log_path") or ""))
            self._write_status("%s 异常退出（退出码 %s）%s" % (
                rec.get("label", "工具窗口"), code, tail))
        else:
            self._write_status("%s 已关闭" % rec.get("label", "工具窗口"))
        try:
            self._last_tool = {
                "label": str(rec.get("label", "")), "script": str(rec.get("script", "")),
                "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            self._save_state()
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            pass

    # ============================================================ 关闭 / 托盘
    def _ensure_tray(self) -> bool:
        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            return False
        if self._tray is None:
            icon = QtGui.QIcon(APP_ICON) if os.path.isfile(APP_ICON) else self.windowIcon()
            self._tray = QtWidgets.QSystemTrayIcon(icon, self)
            self._tray.setToolTip("卷见 · 本地离线运行中")
            menu = QtWidgets.QMenu(self)
            act_open = menu.addAction("打开主窗")
            act_open.triggered.connect(self._restore_from_tray)
            menu.addSeparator()
            act_quit = menu.addAction("停止引擎并退出")
            act_quit.triggered.connect(self._tray_quit)
            self._tray.setContextMenu(menu)
            self._tray_menu = menu
            self._tray.activated.connect(
                lambda reason: self._restore_from_tray() if reason in (
                    QtWidgets.QSystemTrayIcon.Trigger, QtWidgets.QSystemTrayIcon.DoubleClick) else None)
        # 每次进入托盘都要确认图标是显示的：_restore_from_tray 会把图标藏起来，
        # 只创建时 show 一次的话，「关闭 → 托盘恢复 → 再关闭」就会窗口和图标一起消失
        # （第二轮审查 P1-4 探针）。
        if not self._tray.isVisible():
            self._tray.show()
        return True

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self._tray is not None:
            self._tray.hide()

    def _tray_quit(self) -> None:
        if not self._confirm_exit_busy():
            self._restore_from_tray()
            return
        self._force_quit = True
        self._begin_shutdown(stop_engine=True)

    def _confirm_exit_busy(self) -> bool:
        # 统一口径：解析 / 批量脱敏/打码 / 引擎启停 / DeTars 模型 / 工具窗，
        # 与 lifecycle.busy_description 共用一份清单（不再自己数漏项）。
        prompt = app_lifecycle.request_exit_prompt(
            app_lifecycle.busy_description(self))
        if not prompt:
            return True
        title, text = prompt
        ret = QtWidgets.QMessageBox.question(
            self, title, text,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No)
        return ret == QtWidgets.QMessageBox.Yes

    def _prepare_shutdown(self) -> None:
        """收尾第一步（GUI 线程）：落状态、停定时器、藏托盘。"""
        try:
            self._save_state(force=True)
            self._save_window_size()
        except Exception:  # 兜底：关闭/清理失败不阻断主流程
            pass
        for timer in (getattr(self, "_poll_timer", None), getattr(self, "_engine_timer", None)):
            try:
                if timer is not None:
                    timer.stop()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
        tray = self._tray
        if tray is not None:
            try:
                tray.hide()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
            # 交给后台线程的 cleanup_for_close 之前先摘掉：QSystemTrayIcon 不能在
            # 非 GUI 线程里操作。
            self._tray = None
            self._tray_menu = None

    def _cleanup_blocking(self, stop_engine: bool = True) -> None:
        """收尾第二步（可放后台线程）：省得关窗时界面卡「未响应」。

        先向工具窗发正常关闭请求（它们要在 closeEvent 里提交编辑/存状态），
        超时才强杀；再把解析线程 join 住（置取消事件 → 看门狗杀子进程 → 线程退出）。
        """
        try:
            warnings = app_lifecycle.cleanup_for_close(self, stop_tools=True) or []
        except Exception as exc:  # 兜底：关闭/清理失败不阻断主流程
            warnings = ["关闭工具窗口时出错：%r" % (exc,)]
        thread = getattr(self, "_parse_thread", None)
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=10.0)
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
            if thread.is_alive():
                warnings.append("解析线程未在 10 秒内退出（后台仍在收尾，已尽力取消）")
        if stop_engine:
            try:
                core.stop()
            except Exception as exc:  # 兜底：关闭/清理失败不阻断主流程
                warnings.append("停止引擎时出错：%r" % (exc,))
        self._shutdown_warnings = list(warnings)
        if warnings:
            try:
                os.makedirs(paths.log_dir(), exist_ok=True)
                with open(os.path.join(paths.log_dir(), "shutdown.log"), "a",
                          encoding="utf-8") as handle:
                    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    for text in warnings:
                        handle.write("[%s] %s\n" % (stamp, text))
            except OSError:
                pass
        self._shutdown_done = True

    def _shutdown(self, stop_engine: bool = True) -> None:
        """同步收尾（测试/强制退出用）：不等后台线程，直接做完。"""
        if self._shutdown_done:
            return
        self._closing = True
        self._prepare_shutdown()
        self._cleanup_blocking(stop_engine)

    def _begin_shutdown(self, stop_engine: bool = True) -> None:
        """异步收尾：隐藏主窗 → 后台线程停工具窗/引擎 → 完成后真正退出。

        关窗时同步调 core.stop() 最长要等好几十秒，界面会「未响应」，用户强杀就
        留下子进程（第二轮审查 P1-10）。这里改成后台做完再 quit()。
        """
        if getattr(self, "_shutdown_started", False):
            return
        self._shutdown_started = True
        self._closing = True
        self._prepare_shutdown()
        self.hide()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            try:
                app.setQuitOnLastWindowClosed(False)
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
        self._shutdown_finished = threading.Event()
        thread = threading.Thread(target=self._run_shutdown_thread,
                                  kwargs={"stop_engine": stop_engine},
                                  name="juanjian-shutdown", daemon=True)
        self._shutdown_thread = thread
        thread.start()
        timer = QtCore.QTimer(self)
        timer.setInterval(80)
        timer.timeout.connect(self._check_shutdown_done)
        self._shutdown_timer = timer
        timer.start()

    def _run_shutdown_thread(self, stop_engine: bool = True) -> None:
        try:
            self._cleanup_blocking(stop_engine)
        finally:
            finished = getattr(self, "_shutdown_finished", None)
            if finished is not None:
                finished.set()

    def _check_shutdown_done(self) -> None:
        finished = getattr(self, "_shutdown_finished", None)
        if finished is not None and not finished.is_set():
            return
        timer = getattr(self, "_shutdown_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except Exception:  # 兜底：关闭/清理失败不阻断主流程
                pass
        self._finish_quit()

    def _finish_quit(self) -> None:
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._force_quit:
            event.accept()
            return
        action = app_cfg.get_close_action(self._cfg)
        if action == "exit":
            if not self._confirm_exit_busy():
                event.ignore()
                return
            self._force_quit = True
            if getattr(self, "_shutdown_done", False):
                # 之前同步收尾过（测试/强制路径）：直接关
                event.accept()
                return
            # 后台收尾完成后由 _check_shutdown_done 调 app.quit()；先别 accept，
            # 否则主窗销毁后 QTimer 也跟着没了。
            event.ignore()
            self._begin_shutdown(stop_engine=True)
            return
        if not self._ensure_tray():
            QtWidgets.QMessageBox.warning(
                self, "托盘不可用",
                "无法创建系统托盘图标。窗口保持打开；可在菜单中改关闭行为或稍后再试。")
            event.ignore()
            return
        self.hide()
        event.ignore()

    def shutdown_now(self) -> None:
        """测试/强制退出用：直接收尾并接受关闭（不发停止引擎请求）。"""
        self._force_quit = True
        self._shutdown(stop_engine=False)
        self.close()
