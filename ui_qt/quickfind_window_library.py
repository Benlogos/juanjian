# -*- coding: utf-8 -*-
"""卷宗速查主窗（库管理 / 入库混入）：打开卷宗 / 刷新重建索引 / 拖放 / 入库任务与队列（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ② Batch 20，2027-01-01）：原 `QuickFindWindow` 的
「库管理」「入库任务」 几段方法（30 个）逐字搬到此，
由 `QuickFindWindow` 继承（`QuickFindWindowLibraryMixin`）；方法只经 `self.*` 访问实例状态，
零参 `super()` 沿 `QuickFindWindow` 的 MRO 解析。

单向依赖：stdlib / PySide6 / 核心引擎 quickfind（别名 qf）/ 本包已有原子模块；
不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

import os
import queue
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtWidgets

import page_cache
import quickfind as qf

from . import theme
from .widgets import AppButton, ModalDialog
from .quickfind_util import SOURCE_LABELS, _record_oplog, fmt_progress

class QuickFindWindowLibraryMixin:
    """卷宗速查主窗的库管理/入库混入（自 QuickFindWindow 拆出，2027-01-01）。"""

    # ------------------------------------------------------------ 库管理
    def _doc_name(self, doc: Dict[str, Any]) -> str:
        return (doc.get("title") or os.path.splitext(os.path.basename(doc.get("rel_path") or ""))[0]
                or doc.get("doc_id") or "")

    def _doc_by_id(self, doc_id: str) -> Optional[Dict[str, Any]]:
        for d in self.docs:
            if d.get("doc_id") == doc_id:
                return d
        return None

    def _pdf_path(self, doc_id: str) -> Optional[str]:
        doc = self._doc_by_id(doc_id)
        if not doc or not self.lib:
            return None
        if not doc.get("pdf_sha256"):
            return None
        path = os.path.join(self.lib["root"], doc.get("rel_path") or "")
        return path if os.path.isfile(path) else None

    def _close_con(self) -> None:
        if self.con is not None:
            try:
                self.con.close()
            except (qf.sqlite3.Error, AttributeError, RuntimeError):  # 兜底：关闭/清理失败不阻断主流程
                pass
            self.con = None

    def _touch_recent(self, root: str) -> None:
        rec = [r for r in self.state.get("recent_roots", [])
               if os.path.normcase(r) != os.path.normcase(root)]
        rec.insert(0, root)
        self.state["recent_roots"] = rec[:5]
        self._sync_root_combo(current=root)
        self._refresh_recent()
        self._save_state()

    def _sync_root_combo(self, current: Optional[str] = None) -> None:
        roots = self.state.get("recent_roots", [])
        vals = [os.path.basename(r.rstrip("\\/")) or r for r in roots]
        self.root_combo.blockSignals(True)
        try:
            self.root_combo.clear()
            self.root_combo.addItems(vals)
            if current:
                self.root_combo.setCurrentText(os.path.basename(current.rstrip("\\/")) or current)
            elif vals and not self.root_combo.currentText():
                self.root_combo.setCurrentIndex(0)
        finally:
            self.root_combo.blockSignals(False)

    def _on_pick_recent(self) -> None:
        idx = self.root_combo.currentIndex()
        roots = self.state.get("recent_roots", [])
        if 0 <= idx < len(roots):
            self.open_library(roots[idx])

    def open_library(self, root_dir: str, *, add_pdfs: Optional[List[str]] = None,
                     scan: bool = False, auto_enqueue: bool = True) -> bool:
        """打开一个卷宗文件夹（一个文件夹一个库）。

        切库前必须先收掉旧库的入库任务：取消未完成任务并限时等待 worker 退出、
        清空任务列表与队列，并推进库代际——否则旧库排队的 PDF 会写进新库索引。
        """
        root = os.path.abspath(root_dir)
        if not os.path.isdir(root):
            self._set_status("打不开文件夹：" + root)
            return False
        # 正在编辑校正稿：先问「放弃修改？」——以前这里直接切库，_clear_selection_display
        # 里无条件 _leave_edit_ui()，长段校正白改无任何提示（第二轮审查 P1-8）。
        if self._edit_mode:
            if not self._confirm_leave_edit():
                self._set_status("已取消切换卷宗：仍在编辑校正稿")
                return False
            self._leave_edit_ui()
        self._cancel_all_jobs(timeout=5.0)
        self._lib_gen = getattr(self, "_lib_gen", 0) + 1
        self._close_con()
        # 切库后对比窗里的旧案命中/摘录不能留在屏幕上（投屏/共享场景泄露）
        if self.compare_alive():
            try:
                self.compare._handle_close()
                self.compare.close()
            except (RuntimeError, AttributeError):  # 兜底：非关键失败忽略
                pass
        self.compare = None
        if self.page_cache is not None:
            try:
                self.page_cache.close()
            except (OSError, RuntimeError, AttributeError):  # 兜底：非关键失败忽略
                pass
        self.lib = qf.library_paths(root, cache_root=self.cache_root)
        self._touch_recent(root)
        self._layouts.clear()
        self.page_cache = qf.PageImageCache(self.lib["page_cache_dir"])
        # 页面缓存自动过期清理（防长期堆积；删了下次看图重渲染，不影响索引）
        try:
            page_cache.clean(page_cache.find_cache_dirs([root]), days=page_cache.DEFAULT_DAYS)
        except (OSError, ValueError, RuntimeError, AttributeError):  # 兜底：非关键失败忽略
            pass
        if os.path.isfile(self.lib["index_path"]):
            try:
                self.con = qf.open_index(self.lib["index_path"])
            except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：异常降级，继续后续流程
                self.con = None
        self.stack.setCurrentWidget(self.main_frame)
        QtCore.QTimer.singleShot(0, self._apply_main_split)
        self._clear_results_and_reading()
        self._reload_docs()
        self._refresh_lib_label()
        todo: List[str] = []
        if add_pdfs:
            for p in add_pdfs:
                p = os.path.abspath(p)
                if p.lower().endswith(".pdf") and os.path.isfile(p):
                    todo.append(p)
        if scan:
            inv = {os.path.normcase(p) for p in todo}
            todo += [p for p in qf.scan_pdfs(root) if os.path.normcase(p) not in inv]
        if auto_enqueue and todo:
            self.enqueue_ingest(todo)
        self._set_status("已打开卷宗：%s（%d 卷）%s" % (
            os.path.basename(root.rstrip("\\/")) or root, len(self.docs),
            " · 正在入库 %d 份 PDF…" % len(todo) if todo else ""))
        return True

    def _reload_docs(self) -> None:
        if self.lib and self.con is None and os.path.isfile(self.lib["index_path"]):
            try:
                self.con = qf.open_index(self.lib["index_path"])
            except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：刷新/绘制失败不阻断响应
                self.con = None
        self.docs = []
        self.doc_status = []
        if self.con is not None:
            try:
                self.docs = qf.list_docs(self.con)
                self.doc_status = qf.doc_status(self.con, self.lib["root"]) if self.lib else []
            except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：刷新/绘制失败不阻断响应
                self.docs, self.doc_status = [], []
            if self.con is not None:
                try:
                    self.con.execute("PRAGMA busy_timeout = 3000")
                except (qf.sqlite3.Error, RuntimeError):  # 兜底：刷新/绘制失败不阻断响应
                    pass
        # 卷下拉用 itemData 存 doc_id：不同子目录下的同名卷（卷一/讯问笔录.pdf、
        # 卷二/讯问笔录.pdf）以前按显示名取第一个，选卷二实际查到卷一（P1-8）。
        # 重名时显示相对路径，唯一时保持短名。
        prev_id = self.doc_combo.currentData() if self.doc_combo.currentIndex() > 0 else None
        counts: Dict[str, int] = {}
        for d in self.docs:
            name = self._doc_name(d)
            counts[name] = counts.get(name, 0) + 1
        self._filter_guard = True
        try:
            self.doc_combo.clear()
            self.doc_combo.addItem("全部卷", None)
            for d in self.docs:
                name = self._doc_name(d)
                if counts.get(name, 0) > 1:
                    rel = str(d.get("rel_path") or "").replace("\\", "/")
                    if rel:
                        name = rel
                self.doc_combo.addItem(name, d.get("doc_id"))
            target = 0
            if prev_id:
                found = self.doc_combo.findData(prev_id)
                if found >= 0:
                    target = found
            self.doc_combo.setCurrentIndex(target)
        finally:
            self._filter_guard = False

    def _refresh_lib_label(self) -> None:
        if self.lib is None:
            self.lib_label.setText("未打开卷宗")
        elif self.con is None:
            self.lib_label.setText("索引：尚未建立")
        else:
            chunks = sum(int(d.get("n_chunks") or 0) for d in self.docs)
            tail = " · 本机缓存" if self.lib.get("fallback") else ""
            self.lib_label.setText("索引：%d 卷 · %s 块%s" % (len(self.docs), format(chunks, ","), tail))

    def on_open_folder(self) -> None:
        if self._confirm_switch:
            init = self.lib["root"] if self.lib else ""
            picked = QtWidgets.QFileDialog.getExistingDirectory(
                self, "选择案卷文件夹（整个文件夹里的 PDF 都会入库）", init or "")
        else:
            picked = ""
        if not picked:
            if self._confirm_switch:
                self._set_status("已取消打开文件夹")
            return
        self.open_library(picked, scan=True)

    def on_open_pdf(self) -> None:
        if self._confirm_switch:
            picked, _f = QtWidgets.QFileDialog.getOpenFileNames(
                self, "选择 PDF（可多选）", "", "PDF (*.pdf);;全部文件 (*.*)")
            pdfs = list(picked or [])
        else:
            pdfs = []
        if not pdfs:
            if self._confirm_switch:
                self._set_status("已取消打开 PDF")
            return
        self._open_pdfs(pdfs)

    def _open_pdfs(self, pdfs: List[str], *, ask: bool = True) -> None:
        """打开/添加若干 PDF：未开库→以其所在目录为根；PDF 在别的目录→问是否切换卷宗。"""
        pdfs = [os.path.abspath(p) for p in pdfs if p.lower().endswith(".pdf") and os.path.isfile(p)]
        if not pdfs:
            return
        first_dir = os.path.dirname(pdfs[0])
        if self.lib is None:
            self.open_library(first_dir, add_pdfs=pdfs)
            return
        if os.path.normcase(first_dir) != os.path.normcase(self.lib["root"]):
            switch = True
            if ask and self._confirm_switch:
                switch = ModalDialog.confirm(
                    self, "切换卷宗？",
                    "这些 PDF 不在当前卷宗目录里：\n%s\n\n"
                    "「切换」= 切换到它们所在的文件夹（另开一个卷宗库）\n"
                    "「仍加进当前卷宗」= 仍加进当前卷宗（%s）"
                    % (first_dir, os.path.basename(self.lib["root"])),
                    ok_text="切换", cancel_text="仍加进当前卷宗")
            if switch:
                self.open_library(first_dir, add_pdfs=pdfs)
                return
        self.enqueue_ingest(pdfs)

    def on_refresh(self) -> None:
        """刷新：按磁盘现状**重建需要重建的卷索引**，再重读列表 / 重跑搜索。

        以前这里只 `_reload_docs()`（重读索引表）——从不重建索引；而保存校正稿
        被拦时又都提示「请先点刷新重建索引」，用户点了刷新（编辑中还会被问
        「是否放弃校正」= 退出编辑）却什么都没重建，于是陷入死循环
        （维护者 2026-12-30 反馈：编辑校正稿后无法保存）。
        """
        if self._edit_mode:
            if not self._confirm_leave_edit("刷新索引（按磁盘现状重建过期的卷）"):
                self._set_status("已取消刷新：仍在编辑校正稿")
                return
            self._leave_edit_ui()
        rebuilt, failed = self._rebuild_stale_indexes()
        self._layouts.clear()
        self._reload_docs()
        self._refresh_lib_label()
        bad = [d for d in self.doc_status if d.get("status") != "ok"]
        note = ""
        if failed:
            note = "刷新：%d 卷索引重建失败（%s）" % (
                len(failed), "；".join("%s：%s" % (self._doc_name(d), err)
                                      for d, err in failed[:2]))
        elif rebuilt:
            note = "刷新完成：已按磁盘现状重建 %d 卷索引（%s）" % (
                len(rebuilt), "、".join(self._doc_name(d) for d in rebuilt[:3]))
        elif bad:
            note = "刷新：%d 卷有变化（%s）" % (
                len(bad), "；".join("%s：%s" % (self._doc_name(d), d.get("reason") or d.get("status"))
                                   for d in bad[:2]))
        elif self.docs:
            hints = [d for d in self.doc_status if d.get("hint")]
            note = "刷新完成：%d 卷%s" % (
                len(self.docs), ("；" + hints[0]["hint"]) if hints else "")
        searched = False
        if self.query_input.text().strip() and self.con is not None:
            before = self.status_label.text()
            self.run_search()
            searched = self.status_label.text() != before
        if note:
            # 重建结果不能被搜索状态盖掉：拼在一起说
            self._set_status(note + ("；" + self.status_label.text() if searched else ""))
        self._refresh_recent()

    def _stale_index_plan(self) -> List[Dict[str, Any]]:
        """哪些卷的索引该按磁盘现状重建（只切块建索引，不重跑 OCR/解析）。

        触发条件任一：索引记的稿内容和磁盘不一致 / 有更该用的稿（校阅台导出的
        校正稿优先）/ 索引版本过期或原 PDF 变了（doc_status 非 ok）。
        """
        plan: List[Dict[str, Any]] = []
        if not self.lib or self.con is None:
            return plan
        root = self.lib.get("root") or ""
        try:
            statuses = {d.get("doc_id"): d for d in qf.doc_status(self.con, root)}
        except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：异常降级，继续后续流程
            statuses = {}
        for doc in self.docs:
            doc_id = str(doc.get("doc_id") or "")
            pdf = self._pdf_path(doc_id)
            if not pdf:
                continue
            md_path = str(doc.get("md_path") or "")
            md_src = str(doc.get("md_source") or "")
            md_sha = str(doc.get("md_sha256") or "")
            target_md, target_src = md_path, md_src
            try:
                found = qf.resolve_source_md(pdf, root_dir=root or None)
            except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：异常降级，继续后续流程
                found = None
            if found and found.get("md_path"):
                target_md, target_src = str(found["md_path"]), str(found.get("source") or "")
            if not target_md or not os.path.isfile(target_md):
                continue
            try:
                with open(target_md, "r", encoding="utf-8", errors="replace") as handle:
                    cur_sha = qf.sha256_text(handle.read())
            except OSError:
                continue
            status = str((statuses.get(doc_id) or {}).get("status") or "ok")
            same_path = (os.path.normcase(os.path.abspath(target_md))
                         == os.path.normcase(os.path.abspath(md_path))) if md_path else False
            need = (cur_sha != md_sha) or (not same_path) or (target_src != md_src) \
                or status not in ("ok", "")
            if need:
                plan.append({"doc": doc, "pdf": pdf, "md_path": target_md,
                             "source": target_src})
        return plan

    def _rebuild_stale_indexes(self):
        """按 `_stale_index_plan` 逐卷重建索引。返回 (重建成功的 doc 列表, [(doc, 错误)])。"""
        plan = self._stale_index_plan()
        rebuilt: List[Dict[str, Any]] = []
        failed: List[Tuple[Dict[str, Any], str]] = []
        if not plan or self.lib is None:
            return rebuilt, failed
        db = self.lib.get("index_path") or ""
        if not db:
            return rebuilt, failed
        # 先关掉界面持有的读连接：避免与重建的写连接互相等锁
        self._close_con()
        self._layouts.clear()
        for item in plan:
            doc = item["doc"]
            try:
                with self._index_lock:
                    qf.index_document(
                        db, md_path=item["md_path"], pdf_path=item["pdf"],
                        doc_id=doc["doc_id"], rel_path=doc.get("rel_path") or "",
                        title=doc.get("title") or "", source=item["source"], force=True)
                rebuilt.append(doc)
            except (OSError, qf.sqlite3.Error, RuntimeError) as exc:  # 兜底：异常降级，继续后续流程
                failed.append((doc, "%s: %s" % (type(exc).__name__, exc)))
        return rebuilt, failed

    def _on_drop_files(self, paths: List[str]) -> None:
        """拖放回调：只塞队列，不碰控件（由主线程轮询处理）。"""
        try:
            self._ui_q.put(("drop", list(paths or [])))
        except Exception:  # 兜底：非关键失败忽略
            pass

    def _handle_drop(self, paths: List[str]) -> None:
        dirs = [p for p in paths if os.path.isdir(p)]
        pdfs = [p for p in paths if p.lower().endswith(".pdf") and os.path.isfile(p)]
        if dirs:
            self.open_library(dirs[0], add_pdfs=pdfs, scan=True)
        elif pdfs:
            self._open_pdfs(pdfs)

    # ------------------------------------------------------------ 入库任务
    def _job(self, job_id: int) -> Optional[Dict[str, Any]]:
        for j in self.jobs:
            if j["id"] == job_id:
                return j
        return None

    def enqueue_ingest(self, pdfs: List[str]) -> List[Dict[str, Any]]:
        if self.lib is None:
            return []
        active = {os.path.normcase(j["path"]) for j in self.jobs
                  if j["state"] in ("排队", "解析中", "入库中")}
        # 每个任务入队即绑定当前库快照（root / index_path）：之后切库也不会写错库
        lib_snap = {"root": self.lib["root"], "index_path": self.lib["index_path"],
                    "fallback": bool(self.lib.get("fallback"))}
        added: List[Dict[str, Any]] = []
        for p in pdfs or []:
            p = os.path.abspath(p)
            if not p.lower().endswith(".pdf") or not os.path.isfile(p):
                continue
            if os.path.normcase(p) in active:
                continue
            self._job_seq += 1
            job = {"id": self._job_seq, "path": p, "name": os.path.basename(p), "state": "排队",
                   "text": "排队中", "pct": 0.0, "result": None,
                   "lib": dict(lib_snap), "cancel": threading.Event()}
            self.jobs.append(job)
            added.append(job)
        if added:
            self._refresh_jobs_ui()
            self._ensure_worker()
        return added

    def _cancel_all_jobs(self, timeout: float = 5.0) -> None:
        """取消未完成的入库任务并作废旧 worker 代际（切库/关窗收尾用）。

        不在 UI 线程 join 等待：以前 join(timeout=5) 会把界面卡最多 5 秒，超时后
        又假装已收尾（清 jobs / 置 worker=None），后台线程其实还在写索引。
        现在只置取消事件 + 推进代际，旧 worker 自行退出；它的后续事件都带旧 gen，
        在 _drain_queue 里统一丢弃（timeout 参数仅为兼容旧调用保留）。
        """
        self._lib_gen = getattr(self, "_lib_gen", 0) + 1
        try:
            self._cancel_evt.set()
        except Exception:  # 兜底：非关键失败忽略
            pass
        for job in list(getattr(self, "jobs", []) or []):
            ev = job.get("cancel")
            if ev is not None:
                try:
                    ev.set()
                except Exception:  # 兜底：非关键失败忽略
                    pass
        worker = getattr(self, "_worker", None)
        self._worker = None
        if worker is not None and worker.is_alive():
            retired = [w for w in getattr(self, "_retired_workers", []) if w.is_alive()]
            retired.append(worker)
            self._retired_workers = retired[-8:]
        self.jobs = []
        try:
            while True:
                self._ui_q.get_nowait()
        except queue.Empty:
            pass
        if hasattr(self, "_refresh_jobs_ui"):
            try:
                self._refresh_jobs_ui()
            except Exception:  # 兜底：非关键失败忽略
                pass

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._cancel_evt.clear()
        gen = getattr(self, "_lib_gen", 0)
        self._worker = threading.Thread(target=self._ingest_worker, args=(gen,), daemon=True)
        self._worker.start()

    def _ingest_worker(self, gen: Optional[int] = None) -> None:
        if gen is None:
            gen = getattr(self, "_lib_gen", 0)
        t0 = time.time()
        n_ok = n_fail = n_chunks = n_pages = 0
        while True:
            if getattr(self, "_lib_gen", 0) != gen:
                break                   # 已切库：旧 worker 不再认领任何任务
            job = next((j for j in self.jobs if j["state"] == "排队"), None)
            if job is None:
                break
            job["state"] = "解析中"
            self._ui_q.put(("job", job["id"], "解析中", gen))
            jid = job["id"]
            lib_snap = job.get("lib") or {
                "root": self.lib["root"] if self.lib else "",
                "index_path": self.lib["index_path"] if self.lib else ""}

            def on_prog(info, _jid=jid, _gen=gen):
                self._ui_q.put(("progress", _jid, info, _gen))

            try:
                # cancel 始终传入该任务自己的 Event（取消一次不会让后续任务失去取消能力）
                res = qf.ingest_pdf(
                    job["path"], lib_snap["root"], db_path=lib_snap["index_path"],
                    parse_fn=self.parse_fn, log=lambda *a, **k: None, progress=on_prog,
                    cancel=job.get("cancel"), index_lock=self._index_lock)
            except Exception as exc:  # 单卷失败不拖垮队列
                res = {"status": "failed", "error": "%s: %s" % (type(exc).__name__, exc)}
            if res.get("status") == "ready":
                n_ok += 1
                n_chunks += int(res.get("chunks") or 0)
                n_pages += int(res.get("pages") or 0)
            else:
                n_fail += 1
            self._ui_q.put(("job_done", jid, res, gen))
        summary = {"ok": n_ok, "failed": n_fail, "chunks": n_chunks,
                   "pages": n_pages, "elapsed": round(time.time() - t0, 2),
                   "gen": gen}
        self._ui_q.put(("worker_done", summary, gen))

    def _event_gen(self, ev: Tuple[Any, ...]) -> Optional[int]:
        """取出队列事件携带的库代际（旧格式没有则返回 None = 视为当前代际）。"""
        kind = ev[0] if ev else ""
        if kind in ("job", "progress", "job_done"):
            return ev[3] if len(ev) > 3 and isinstance(ev[3], int) else None
        if kind == "worker_done":
            return ev[2] if len(ev) > 2 and isinstance(ev[2], int) else None
        return None

    def _drain_queue(self) -> None:
        cur_gen = getattr(self, "_lib_gen", 0)
        jobs_dirty = False
        docs_dirty = False
        while True:
            try:
                ev = self._ui_q.get_nowait()
            except queue.Empty:
                break
            kind = ev[0]
            gen = self._event_gen(ev)
            if gen is not None and gen != cur_gen:
                continue            # 旧库 worker 的事件：切库后一律丢弃
            if kind == "drop":
                self._handle_drop(ev[1])
            elif kind == "job":
                job = self._job(ev[1])
                if job is not None:
                    job["state"] = "解析中"
                    job["text"] = "开始解析…"
                jobs_dirty = True
            elif kind == "progress":
                job = self._job(ev[1])
                if job is not None and job["state"] == "解析中":
                    info = ev[2] if isinstance(ev[2], dict) else {}
                    text = "解析中 · " + fmt_progress(info)
                    pct = float(info.get("percent") or 0)
                    # 进度快照 0.4s 一条、文案按秒变：没变就不重建进度卡
                    if text != job["text"] or abs(pct - float(job.get("pct") or 0)) >= 0.5:
                        job["text"] = text
                        job["pct"] = pct
                        jobs_dirty = True
            elif kind == "job_done":
                job = self._job(ev[1])
                res = ev[2] if isinstance(ev[2], dict) else {}
                if job is not None:
                    job["result"] = res
                    if res.get("status") == "ready":
                        job["state"] = "完成"
                        job["pct"] = 100.0
                        if res.get("skipped"):
                            job["text"] = "已入库 · %d 块" % int(res.get("chunks") or 0)
                        else:
                            job["text"] = "%d 块 · %d 页 · 稿源 %s" % (
                                int(res.get("chunks") or 0), int(res.get("pages") or 0),
                                SOURCE_LABELS.get(res.get("source") or "", res.get("source") or ""))
                    else:
                        job["state"] = "失败"
                        job["text"] = "失败：" + str(res.get("error") or "未知错误")[:80]
                docs_dirty = True
                jobs_dirty = True
            elif kind == "worker_done":
                summary = ev[1] if len(ev) > 1 and isinstance(ev[1], dict) else {}
                gen = ev[2] if len(ev) > 2 else getattr(self, "_lib_gen", 0)
                if gen != getattr(self, "_lib_gen", 0):
                    continue            # 旧库 worker 的收尾事件：不影响新库状态
                if docs_dirty:          # 收尾文案里的「库内共 N 卷」要读最新的
                    self._reload_docs()
                    self._refresh_lib_label()
                    docs_dirty = False
                done = [j for j in self.jobs if j["state"] == "完成"]
                failed = [j for j in self.jobs if j["state"] == "失败"]
                if failed:
                    self._set_status("入库结束：成功 %d 卷 · 失败 %d 卷（见中间列表，可点「清除失败项」）"
                                     % (len(done), len(failed)))
                elif done:
                    self._set_status("入库完成：%d 卷 · 库内共 %d 卷" % (len(done), len(self.docs)))
                jobs_dirty = True
                n_ok = int(summary.get("ok") or 0)
                n_fail = int(summary.get("failed") or 0)
                if n_ok or n_fail:
                    _record_oplog(
                        "卷宗速查", "入库完成",
                        "入库 %d 卷%s · %d 块 · 用时 %.1f s" % (
                            n_ok, ("（失败 %d）" % n_fail) if n_fail else "",
                            int(summary.get("chunks") or 0),
                            float(summary.get("elapsed") or 0.0)),
                        {"成功卷数": n_ok, "失败卷数": n_fail,
                         "块数": int(summary.get("chunks") or 0),
                         "页数": int(summary.get("pages") or 0),
                         "用时秒": float(summary.get("elapsed") or 0.0)})
        # 一轮事件处理完只重读/重建一次：同一轮里连来 job/progress/job_done
        # 时不再反复重建进度卡、反复逐卷校验索引（大卷宗时会把界面拖卡）。
        if docs_dirty:
            self._reload_docs()
            self._refresh_lib_label()
        if jobs_dirty:
            self._refresh_jobs_ui()

    def _clear_layout(self, layout: QtWidgets.QLayout) -> None:
        """递归清空布局：嵌套的 addLayout 子布局里的控件也要 hide+setParent(None)+deleteLater，
        否则每次进度刷新都叠一层旧标签/按钮（第二轮审查 P2 进度卡泄漏）。

        必须先 ``hide()`` 再 ``setParent(None)``：刚 add 进布局、Qt 还没来得及显示
        的控件（WA_WState_Hidden 未置位），直接摘掉父级会变成一个「没被显式隐藏」
        的顶层窗口，待排队的 Show 事件一到就弹出来——同一轮事件里连刷两次进度卡
        时，旧控件就会变成一串标题为「卷见」的小窗反复弹跳，并把界面拖死
        （2026-12-31 维护者反馈：添加文件夹时窗口卡死 + 小窗弹跳 + Python 未响应）。
        """
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                try:
                    w.hide()
                except (RuntimeError, AttributeError):  # 兜底：非关键失败忽略
                    pass
                w.setParent(None)
                w.deleteLater()
                continue
            child = item.layout()
            if child is not None:
                self._clear_layout(child)
                try:
                    child.setParent(None)
                    child.deleteLater()
                except (RuntimeError, AttributeError):  # 兜底：非关键失败忽略
                    pass

    def _refresh_jobs_ui(self) -> None:
        self._clear_layout(self._job_layout)
        active = [j for j in self.jobs if j["state"] in ("排队", "解析中", "入库中")]
        failed = [j for j in self.jobs if j["state"] == "失败"]
        if not active and not failed:
            if self._jobs_visible:
                self.job_card.setVisible(False)
                self._jobs_visible = False
            return
        if not self._jobs_visible:
            self.job_card.setVisible(True)
            self._jobs_visible = True
        t = theme.active_tokens()
        if active:
            cur = active[0]
            done_count = len([j for j in self.jobs if j["state"] in ("完成", "失败")])
            idx = done_count + 1
            total = done_count + len(active)
            head = QtWidgets.QHBoxLayout()
            title = QtWidgets.QLabel("正在把这批卷宗变成可搜的（%d / %d）" % (idx, total))
            title.setProperty("role", "h3")
            head.addWidget(title)
            head.addStretch(1)
            cancel_btn = AppButton("取消当前解析", size="small", variant="subtle")
            cancel_btn.clicked.connect(self._cancel_current)
            head.addWidget(cancel_btn)
            self._job_layout.addLayout(head)
            for j in active:
                row = QtWidgets.QHBoxLayout()
                name = QtWidgets.QLabel(j["name"])
                row.addWidget(name)
                row.addStretch(1)
                txt = QtWidgets.QLabel(j["text"])
                txt.setStyleSheet("color:%s;font-family:%s;font-size:11px;"
                                  % (t["ACCENT"] if j is cur else t["MUTED"], theme.mono_family()))
                row.addWidget(txt)
                self._job_layout.addLayout(row)
                bar = QtWidgets.QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(int(max(0.0, min(100.0, float(j.get("pct") or 0)))))
                bar.setTextVisible(False)
                bar.setFixedHeight(8)
                self._job_layout.addWidget(bar)
            hint = QtWidgets.QLabel("已入库的卷可以照常检索（不阻塞）；关掉窗口会暂停，下次打开请重新拖入。")
            hint.setProperty("role", "muted")
            self._job_layout.addWidget(hint)
        for j in failed:
            row = QtWidgets.QHBoxLayout()
            name = QtWidgets.QLabel("✕ " + j["name"])
            name.setStyleSheet("color:%s;font-weight:700;" % t["DANGER"])
            row.addWidget(name)
            row.addStretch(1)
            txt = QtWidgets.QLabel(j["text"])
            txt.setStyleSheet("color:%s;font-size:11px;" % t["DANGER"])
            row.addWidget(txt)
            self._job_layout.addLayout(row)
        if failed:
            brow = QtWidgets.QHBoxLayout()
            if not active:
                lab = QtWidgets.QLabel("有 %d 卷入库失败（可重新拖入重试）" % len(failed))
                lab.setStyleSheet("color:%s;font-weight:700;" % t["DANGER"])
                brow.addWidget(lab)
            brow.addStretch(1)
            clear_btn = AppButton("清除失败项", size="small", variant="subtle")
            clear_btn.clicked.connect(self.clear_failed_jobs)
            brow.addWidget(clear_btn)
            self._job_layout.addLayout(brow)

    def _cancel_current(self) -> None:
        self._cancel_evt.set()
        for job in self.jobs:
            if job.get("state") in ("解析中", "入库中"):
                ev = job.get("cancel")
                if ev is not None:
                    ev.set()
        self._set_status("已请求取消当前解析（当前这份会停下，已入库的卷不受影响）")

    def clear_failed_jobs(self) -> None:
        self.jobs = [j for j in self.jobs if j["state"] != "失败"]
        self._refresh_jobs_ui()

    def wait_jobs(self, timeout: float = 15.0) -> None:
        """测试/脚本用：把任务队列跑到没有活动任务为止。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self._drain_queue()
            active = [j for j in self.jobs if j["state"] in ("排队", "解析中", "入库中")]
            if not active and (self._worker is None or not self._worker.is_alive()):
                break
            time.sleep(0.01)
        self._drain_queue()
