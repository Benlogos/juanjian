# -*- coding: utf-8 -*-
"""卷宗速查主窗（阅读混入）：预览校正稿 / 选中命中与原页 / 复制打开 / 对比窗（自 ui_qt/quickfind.py 拆出）。

模块化（P2 ② Batch 20，2027-01-01）：原 `QuickFindWindow` 的
「预览里直接校正稿」「选中命中 / 原页」「复制 / 打开」「对比窗」 几段方法（34 个）逐字搬到此，
由 `QuickFindWindow` 继承（`QuickFindWindowReadingMixin`）；方法只经 `self.*` 访问实例状态，
零参 `super()` 沿 `QuickFindWindow` 的 MRO 解析。

单向依赖：stdlib / PySide6 / 核心引擎 quickfind（别名 qf）/ 本包已有原子模块；
不 import `ui_qt.quickfind`。
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from PIL import Image
from PySide6 import QtCore, QtWidgets

import fsutil
import log_files
import quickfind as qf
from ocr_layout import LayoutDocument

from . import theme
from .widgets import ModalDialog
from .quickfind_util import (
    KIND_LABELS, RESULT_PAGE_SIZE, SOURCE_LABELS, WHY_LABELS, _clipboard, _open_pdf_at_page,
    citation_text, copy_image_to_clipboard, make_hit_crop,
)
from .quickfind_view import render_reading
from .quickfind_compare import CompareWindow

class QuickFindWindowReadingMixin:
    """卷宗速查主窗的阅读/原页/复制混入（自 QuickFindWindow 拆出，2027-01-01）。"""

    # ------------------------------------------------------------ 预览里直接校正稿
    def build_reading_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        if self._edit_mode:
            menu.addAction("保存到校正稿（Ctrl+S）", self.save_reading_edits)
            menu.addAction("取消校正（Esc）", self.cancel_edit_reading)
            return menu
        menu.addAction("复制选中", lambda: self.copy_selection(self.reading))
        menu.addAction("复制这句话", self.copy_this_sentence)
        menu.addAction("复制引用", self.copy_citation)
        return menu

    def _show_reading_menu(self, pos: QtCore.QPoint) -> None:
        menu = self.build_reading_menu()
        try:
            menu.exec(self.reading.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _on_edit_save_key(self) -> None:
        if self._edit_mode:
            self.save_reading_edits()

    def _on_edit_escape_key(self) -> None:
        if self._edit_mode:
            self.cancel_edit_reading()

    def _confirm_leave_edit(self, reason: str = "") -> bool:
        if not self._edit_mode:
            return True
        detail = ""
        if reason:
            detail = "接着会「%s」，本次未保存的改动会丢弃。\n\n" % reason
        return bool(ModalDialog.confirm(
            self, "放弃校正？", "正在编辑校正稿，还有改动没有保存。\n\n" + detail
            + "确定放弃修改并继续？",
            ok_text="放弃修改", cancel_text="继续编辑", danger=True))

    def _leave_edit_ui(self) -> None:
        self._edit_mode = False
        self._edit_blocks = []
        self._edit_doc_id = ""
        self.reading.setReadOnly(True)
        self.reading.clear()
        self._style_reading(editing=False)
        self.edit_btn.setText("编辑校正稿")
        self.cancel_edit_btn.setVisible(False)
        self.edit_hint.setText("拖选文字可复制")

    def toggle_edit_reading(self) -> None:
        if self._edit_mode:
            self.save_reading_edits()
        else:
            self.begin_edit_reading()

    def begin_edit_reading(self) -> None:
        if self._edit_mode:
            return
        if self.current_hit is None or not self.current_blocks:
            self._set_status("先在左侧选一条结果，再编辑校正稿")
            return
        doc = self._doc_by_id(self.current_hit.doc_id)
        md_path = (doc or {}).get("md_path") or ""
        if not doc or not md_path or not os.path.isfile(md_path):
            self._set_status("这卷没有可编辑的文字稿文件，无法保存校正稿")
            return
        if self.con is None:
            self._set_status("索引未建立，无法校正")
            return
        self._edit_doc_id = self.current_hit.doc_id
        self._edit_blocks = [dict(b) for b in self.current_blocks]
        self._edit_note_before = str(self.reading_note.text() or "")
        self._edit_mode = True
        self.reading.setReadOnly(False)
        self.reading.setPlainText("\n\n".join(b.get("text") or "" for b in self._edit_blocks))
        self.reading.setFont(theme.app_font(13))
        self._style_reading(editing=True)
        self.edit_btn.setText("保存到校正稿")
        self.cancel_edit_btn.setVisible(True)
        self.edit_hint.setText("删改后保存：写入校正稿并重建索引")
        self.reading_note.setText(
            "校正模式：直接在框内删改文字；Ctrl+S 保存到校正稿并重建本卷索引"
            "（以后在 OCR 校阅台重新导出会覆盖这里的修改）")
        self.reading.setFocus()

    def cancel_edit_reading(self) -> None:
        if not self._edit_mode:
            return
        self._leave_edit_ui()
        if self.current_hit is not None:
            self.reading_matches = render_reading(self.reading, self.current_blocks, self.current_query)
            self.reading_note.setText(self._edit_note_before)
        self._set_status("已取消校正（未保存）")

    def _warn(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.warning(self, title, text)

    def _error(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.critical(self, title, text)

    def save_reading_edits(self) -> None:
        if not self._edit_mode:
            return
        doc = self._doc_by_id(self._edit_doc_id) or {}
        md_path = doc.get("md_path") or ""
        if not md_path or not os.path.isfile(md_path):
            self._error("无法保存校正稿", "找不到当前文字稿文件，可能已被移动或删除。")
            return
        pdf = self._pdf_path(doc["doc_id"])
        if doc.get("pdf_sha256") and not pdf:
            self._warn("原 PDF 不在",
                       "原 PDF 不在当前卷宗目录，无法重建索引。\n请先把原 PDF 放回原位，再回来保存校正稿。")
            return
        parts = self.reading.toPlainText().split("\n\n")
        if len(parts) != len(self._edit_blocks):
            self._warn("无法写回校正稿",
                       "编辑时块与块之间的空行（分隔空行）被增删了，无法对应回原来的块。\n"
                       "请保持块与块之间空一行再保存。")
            return
        changes = []
        for i, b in enumerate(self._edit_blocks):
            old_text = b.get("text") or ""
            new_text = parts[i].strip("\n")
            if new_text != old_text:
                changes.append((b, old_text, new_text))
        if not changes:
            self._set_status("没有改动，未写入校正稿")
            return
        try:
            with open(md_path, "r", encoding="utf-8") as fh:
                md_old = fh.read()
        except OSError as exc:
            self._error("无法保存校正稿", "读不开当前稿：\n%s\n\n%s" % (md_path, exc))
            return
        if doc.get("md_sha256") and qf.sha256_text(md_old) != doc["md_sha256"]:
            self._warn("校正稿已变化",
                       "这份稿在索引建立后已经被改动过。\n"
                       "请点上方「刷新」——它会按磁盘现状重建这一卷的索引；"
                       "刷新完成后再点「编辑校正稿」重新改。")
            return
        edits = []
        for b, old_text, new_text in changes:
            row = None
            if self.con is not None:
                try:
                    row = self.con.execute(
                        "SELECT kind, char_start, char_end, text FROM chunks WHERE chunk_id = ?",
                        (b.get("chunk_id"),)).fetchone()
                except (qf.sqlite3.Error, RuntimeError):  # 兜底：保存/写入失败不阻断主流程
                    row = None
            if row is None:
                self._warn("索引已过期",
                           "找不到这个块在索引里的记录。\n请点上方「刷新」重建索引（会按磁盘现状重编），"
                           "刷新后再点「编辑校正稿」重新改。")
                return
            kind = row["kind"]
            if kind not in ("para", "qa"):
                self._warn("暂不支持改表格行",
                           "当前预览里有改动的表格行。表格请在 OCR 校阅台修改；本次未保存。")
                return
            if (row["text"] or "") != old_text:
                self._warn("索引已过期",
                           "这个块的内容和索引对不上。\n请点上方「刷新」重建索引（会按磁盘现状重编），"
                           "刷新后再点「编辑校正稿」重新改。")
                return
            edits.append({"chunk_id": b.get("chunk_id"), "kind": kind,
                          "char_start": row["char_start"], "char_end": row["char_end"],
                          "old_text": old_text, "new_text": new_text})
        try:
            md_new = qf.apply_preview_edits(md_old, edits)
        except qf.MdEditError as exc:
            self._warn("无法写回校正稿", str(exc))
            return
        target = md_path
        if doc.get("md_source") != "corrected":
            existing = []
            if pdf:
                try:
                    existing = [p for p, src in qf.md_candidates(
                        pdf, root_dir=self.lib["root"] if self.lib else None)
                        if src == "corrected" and os.path.isfile(p)]
                except (OSError, qf.sqlite3.Error, RuntimeError):  # 兜底：保存/写入失败不阻断主流程
                    existing = []
            if existing:
                self._warn("已有校正稿",
                           "这卷目录里已经有校正稿，但当前索引用的还是旧稿。\n"
                           "请点上方「刷新」——它会改用已有校正稿重建索引；"
                           "刷新完成后再点「编辑校正稿」。")
                return
            try:
                target = qf.corrected_md_path(pdf or "", md_path, doc.get("md_source") or "")
            except qf.MdEditError as exc:
                self._warn("无法保存校正稿", str(exc))
                return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(target)) or ".", exist_ok=True)
            fsutil.atomic_write_text(target, md_new, encoding="utf-8", newline="")
        except OSError as exc:  # 兜底：保存/写入失败不阻断主流程
            self._error("保存校正稿失败", "写不进校正稿：\n%s\n\n%s" % (target, exc))
            return
        try:
            # 与后台入库 worker 的索引写入串行（只锁写库那一小段，不挡解析）
            with self._index_lock:
                qf.index_document(self.lib["index_path"], md_path=target, pdf_path=pdf,
                                  doc_id=doc["doc_id"], rel_path=doc.get("rel_path") or "",
                                  title=doc.get("title") or "", source="corrected", force=True)
        except (OSError, qf.sqlite3.Error, RuntimeError) as exc:  # 兜底：保存/写入失败不阻断主流程
            self._error("校正稿已保存，但重建索引失败",
                        "校正稿已写入：\n%s\n\n重建索引出错：\n%s\n\n"
                        "请点「刷新」或稍后重新入库这份 PDF。" % (target, exc))
            return
        self._leave_edit_ui()
        self._close_con()
        self._layouts.clear()
        self._reload_docs()
        self._refresh_lib_label()
        # 保留原始查询串（含 p:3-5 页码范围）；current_query 只剩关键词
        query = getattr(self, "_search_raw_query", "") or self.current_query
        try:
            self.run_search(query, auto_select=True, log_activity=False)
        except Exception as exc:  # 兜底：校正稿已落盘，刷新结果列表失败必须可见（P3-5）
            log_files.append_log("gui", "[速查校正稿] 保存后刷新命中列表失败：%r" % (exc,),
                                 stamp=True)
            self._set_status("已保存到校正稿并重建索引；刷新结果列表失败：%r" % (exc,))
            return
        self._set_status("已保存到校正稿并重建索引：%s" % os.path.basename(target))

    # ------------------------------------------------------------ 选中命中
    def select_hit(self, index: int, *, page: Optional[int] = None) -> None:
        if self._edit_mode:
            if index == self.current_index:
                return
            if not self._confirm_leave_edit():
                return
            self._leave_edit_ui()
        if index < 0 or index >= len(self.hits):
            return
        want_page = index // RESULT_PAGE_SIZE
        if want_page != getattr(self, "_result_page", 0):
            self._result_page = want_page
            self._render_result_page()
        old = self.current_index
        self.current_index = index
        if old != index:
            self._paint_result_item(old)
            self._paint_result_item(index)
        hit = self.hits[index]
        self.current_hit = hit
        doc = self._doc_by_id(hit.doc_id)
        name = (doc or {}).get("title") or hit.doc_name or hit.doc_title
        q = self.current_query
        try:
            exp = qf.expand_context(self.con, hit.chunk_id, budget=1200)
        except (qf.sqlite3.Error, RuntimeError):  # 兜底：异常降级，继续后续流程
            exp = {"blocks": [{"chunk_id": hit.chunk_id, "text": hit.text, "is_hit": True,
                               "page": hit.page, "page_end": hit.page_end, "kind": hit.kind,
                               "section": hit.section}], "count": 1, "text": hit.text}
        self.current_blocks = exp.get("blocks") or []
        ptxt = "第 %d 页" % hit.page if hit.page == hit.page_end else "第 %d-%d 页" % (hit.page, hit.page_end)
        self.where_label.setText("《%s》 · %s" % (name, ptxt))
        self.crumb_label.setText(hit.section or "")
        src = (doc or {}).get("md_source") or ""
        chip = ("基于%s" % SOURCE_LABELS.get(src, src)) if src else ""
        self.source_chip.setText(chip)
        self.source_chip.setVisible(bool(chip))
        self.reading_note.setText("扩展 %d 块 · %s · 输出 %d 字" % (
            int(exp.get("count") or 1), KIND_LABELS.get(hit.kind, hit.kind), len(exp.get("text") or "")))
        self.reading_matches = render_reading(self.reading, self.current_blocks, q)
        self._show_page(hit.page if page is None else page)
        if self.compare_alive() and self.compare.follow_cb.isChecked():
            self.compare.show_hit(hit, q, self.current_blocks)
        self._set_status("第 %d/%d 条 · 《%s》%s · %s" % (
            index + 1, len(self.hits), name, ptxt, KIND_LABELS.get(hit.kind, hit.kind)))

    def _show_page(self, page: int) -> None:
        hit = self.current_hit
        if hit is None:
            return
        doc = self._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or hit.page or 1)
        page = max(1, min(int(page), pages))
        self.current_page = page
        self.page_title.setText("原页 · 第 %d 页" % page)
        self.page_sub.setText(("共 %d 页" % pages) if pages else "")
        self.page_pos.setText("第 %d / %d 页" % (page, pages))
        prev_status = self.status_label.text()
        self.page_view.show_loading("正在载入原页，请稍候…")
        self._set_status("正在载入原页，请稍候…")
        try:
            pdf = self._pdf_path(hit.doc_id)
            img, boxes, why, note = self.page_view_data(hit, self.current_query, page)
            self.boxes = boxes
            if img is None:
                self.page_view.show_empty("（无原页图）")
            else:
                try:
                    self.page_view.show_image(img, boxes, zoom=1.0)
                except (RuntimeError, AttributeError):  # 兜底：异常降级，继续后续流程
                    self.page_view.show_empty("（原页图显示失败）")
            self.page_caption.setText(self.page_caption_text(pdf, boxes, why, note))
        finally:
            if prev_status:
                self._set_status(prev_status)

    def page_view_data(self, hit: Any, query: str, page: int):
        """返回 (PIL 图或 None, boxes, matched_by, note)：取原页图 + 该页的命中框。"""
        pdf = self._pdf_path(hit.doc_id)
        if pdf is None:
            return None, [], "none", "原 PDF 不在（%s），无法显示原页" % (
                (self._doc_by_id(hit.doc_id) or {}).get("rel_path") or "文件缺失")
        note = ""
        boxes: List[Dict[str, Any]] = []
        why = "none"
        if hit.page <= page <= hit.page_end:
            boxes, why, note = self.boxes_for(hit, query, page)
        else:
            rng = "第 %d 页" % hit.page if hit.page == hit.page_end else "第 %d-%d 页" % (hit.page, hit.page_end)
            note = "本页不是这条命中的位置（命中在%s）" % rng
        img = self.page_image(hit.doc_id, page, self.render_scale)
        if img is None:
            note = "原页渲染失败（缺 pypdfium2/PIL，或 PDF 打不开）"
        return img, boxes, why, note

    @staticmethod
    def page_caption_text(pdf: Optional[str], boxes: List[Dict[str, Any]], why: str, note: str) -> str:
        if note:
            return note
        if boxes:
            return "琥珀框 = 命中块在原页的位置（块级坐标 · %s）" % WHY_LABELS.get(why, why)
        return ""

    def boxes_for(self, hit: Any, query: str, page: int):
        layout = self._layout_for(hit.doc_id)
        if layout is None:
            return [], "none", "未找到解析坐标（这份卷没有 MinerU 解析结果），不画框"
        res = qf.locate_hit(layout, hit, query, page=page)
        if res.get("matched_by") == "none" or not res.get("boxes"):
            return [], "none", "本页没定位到命中块（对不上不画框）"
        return res["boxes"], res["matched_by"], ""

    def _layout_for(self, doc_id: str) -> Any:
        if doc_id in self._layouts:
            return self._layouts[doc_id]
        layout = None
        pdf = self._pdf_path(doc_id)
        if pdf is not None:
            try:
                layout = LayoutDocument.load_for_pdf(pdf)
            except (OSError, ValueError, RuntimeError):  # 兜底：异常降级，继续后续流程
                layout = None
        if layout is not None:
            self._layouts[doc_id] = layout       # 没找到不缓存：解析稿补上后刷新即可命中
        return layout

    def page_image(self, doc_id: str, page: int, scale: float = 2.0) -> Any:
        pdf = self._pdf_path(doc_id)
        if pdf is None or self.page_cache is None:
            return None
        try:
            path = self.page_cache.render(pdf, doc_id, int(page), scale)
            with Image.open(path) as im:
                return im.convert("RGB").copy()
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return None

    def flip_page(self, delta: int) -> None:
        hit = self.current_hit
        if hit is None:
            return
        doc = self._doc_by_id(hit.doc_id)
        pages = int((doc or {}).get("pages") or 0) or int(hit.page_end or 1)
        self._show_page(max(1, min(self.current_page + delta, pages)))

    def _set_render_scale(self, scale: float) -> None:
        self.render_scale = qf.snap_scale(scale)
        self._set_status("原页清晰度档位：×%.1f" % self.render_scale)
        if self.current_hit is not None:
            self._show_page(self.current_page)

    def zoom_in(self) -> None:
        buckets = list(qf.SCALE_BUCKETS)
        i = buckets.index(qf.snap_scale(self.render_scale))
        self._set_render_scale(buckets[min(i + 1, len(buckets) - 1)])

    def zoom_out(self) -> None:
        buckets = list(qf.SCALE_BUCKETS)
        i = buckets.index(qf.snap_scale(self.render_scale))
        self._set_render_scale(buckets[max(i - 1, 0)])

    def zoom_fit(self) -> None:
        self._set_render_scale(2.0)

    # ------------------------------------------------------------ 复制 / 打开
    def _clipboard_instance(self):
        return _clipboard()

    def _on_theme_changed(self) -> None:
        self._refresh_theme()

    def copy_selection(self, widget: Optional[QtWidgets.QTextEdit] = None) -> str:
        w = widget if widget is not None else self.reading
        text = ""
        try:
            text = (w.textCursor().selectedText() or "").replace("\u2029", "\n")
        except (RuntimeError, AttributeError):  # 兜底：异常降级，继续后续流程
            text = ""
        if text:
            self._set_clipboard(text, "已复制选中（%d 字）" % len(text))
        elif w is self.reading:
            self.copy_this_sentence()
        return text

    def copy_this_sentence(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        self._set_clipboard(self.current_hit.text, "已复制这句话（%d 字）" % len(self.current_hit.text))

    def copy_citation(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        text = citation_text(self.current_hit, self._doc_by_id(self.current_hit.doc_id))
        self._set_clipboard(text, "已复制引用：" + text)

    def copy_hit_image(self) -> None:
        """复制带框截图到剪贴板：裁出当前页命中框附近并画琥珀框。"""
        hit = self.current_hit
        if hit is None:
            self._set_status("先选一条结果")
            return
        page = int(getattr(self, "current_page", 0) or hit.page)
        if self._pdf_path(hit.doc_id) is None:
            self._set_status("原 PDF 不在，无法截图")
            return
        img = self.page_image(hit.doc_id, page, max(2.0, float(getattr(self, "render_scale", 2.0))))
        if img is None:
            self._set_status("原页渲染失败，无法截图")
            return
        boxes = getattr(self, "boxes", None)
        if boxes is None:
            boxes, _why, _note = self.boxes_for(hit, self.current_query, page)
        try:
            crop = make_hit_crop(img, boxes or [])
        except (OSError, ValueError, TypeError, RuntimeError) as exc:  # 兜底：异常降级，继续后续流程
            self._set_status("截图失败：%s" % str(exc)[:60])
            return
        ok, err = copy_image_to_clipboard(crop)
        if ok:
            self._set_status("已复制带框截图（%d×%d，含 %d 个框）— 可直接粘贴到文档/聊天"
                             % (crop.size[0], crop.size[1], len(boxes or [])))
        else:
            self._set_status("复制图片失败：%s" % err[:80])

    def open_pdf_reader(self, hit: Any, page: int) -> None:
        """在系统默认 PDF 阅读器打开对应页（`#page=N` 尽力而为，不支持则打开文档）。"""
        pdf = self._pdf_path(hit.doc_id) if hit is not None else None
        if pdf is None:
            self._set_status("原 PDF 不在，打不开")
            return
        _open_pdf_at_page(pdf, int(page or getattr(hit, "page", 1)))
        self._set_status("已在系统 PDF 阅读器打开：%s（第 %d 页）" % (os.path.basename(pdf), int(page or 1)))

    def on_open_pdf_reader(self) -> None:
        if self.current_hit is None:
            self._set_status("先选一条结果")
            return
        self.open_pdf_reader(self.current_hit, self.current_page or self.current_hit.page)

    # ------------------------------------------------------------ 对比窗
    def compare_alive(self) -> bool:
        c = self.compare
        return c is not None and not c._closing

    def open_compare(self) -> Optional[CompareWindow]:
        if self.compare_alive():
            c = self.compare
            try:
                c.showNormal()
                c.raise_()
                c.activateWindow()
            except (RuntimeError, AttributeError):  # 兜底：非关键失败忽略
                pass
            if self.current_hit is not None:
                c.show_hit(self.current_hit, self.current_query, self.current_blocks)
            return c
        self.compare = CompareWindow(self)
        if self.current_hit is not None:
            self.compare.show_hit(self.current_hit, self.current_query, self.current_blocks)
        self.compare.show()
        self.compare.raise_()
        self.compare.activateWindow()
        self._set_status("已弹出对比窗（Ctrl+P 再按聚焦；Esc 关闭对比窗）")
        return self.compare
