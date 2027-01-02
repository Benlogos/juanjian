# -*- coding: utf-8 -*-
"""主窗（脱敏/模型混入）：脱敏页交互 / 规则编辑 / 模型辅助 / 预览 / 刷新（自 ui_qt/main_window.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `MainWindow` 的「脱敏」与「刷新」两段方法（58 个）整体
搬到此，由 `MainWindow` 继承（`MainWindowDesensMixin`）。`LEVEL_ITEMS` 来自
`main_window_shell`（同一对象，避免反向依赖）。

单向依赖：stdlib / PySide6 / `juanjian_app` 服务层 / `.dialogs` / `.preview` /
`.main_window_shell` / `.theme`；不 import `ui_qt.main_window`。
"""

from __future__ import annotations

import os
import queue
import threading
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtWidgets

import activity_log as oplog
import mineru_core as core
from juanjian_app import config as app_cfg
from juanjian_app import desens_service as app_desens
from juanjian_app import detars_service as app_detars
from juanjian_app import manual_rules

from . import theme
from .dialogs import ModelAssistPromptDialog, RuleEditorDialog
from .main_window_shell import LEVEL_ITEMS
from .preview import (PreviewDialog, alias_rows, apply_preview_formats, cell_text,
                      entity_needles, locate_any, preview_summary, rule_action_label)


class MainWindowDesensMixin:
    """主窗脱敏/模型混入：脱敏页 / 规则 / 模型辅助 / 预览 / 刷新（自 MainWindow 拆出，2027-01-01）。"""

    # ============================================================ 脱敏
    def _level_code_from_index(self) -> str:
        idx = self.desens_level.currentIndex()
        if 0 <= idx < len(LEVEL_ITEMS):
            return LEVEL_ITEMS[idx][0]
        return "soft"

    def _set_level_select(self, code: str) -> None:
        codes = [c for c, _label in LEVEL_ITEMS]
        idx = codes.index(code) if code in codes else 0
        self.desens_level.blockSignals(True)
        try:
            self.desens_level.setCurrentIndex(idx)
        finally:
            self.desens_level.blockSignals(False)

    def _refresh_rule_summary(self) -> None:
        if not hasattr(self, "desens_rule_label"):
            return
        label = dict(LEVEL_ITEMS).get(self.d_level, self.d_level)
        label = label.split("（")[0]
        n_total = len(self._rule_meta)
        n_on = sum(1 for v in self.d_rule_enable.values() if v) if n_total else 0
        if not n_total:
            rules = "规则元数据不可用"
        elif self.d_level in ("mark", "entity"):
            rules = "规则不生效（%s）" % ("仅标注" if self.d_level == "mark" else "仅主体")
        else:
            rules = "规则 %d/%d 条生效" % (n_on, n_total)
        orgs = []
        if self.d_judicial:
            orgs.append("裁判/调解机构")
        if self.d_gov:
            orgs.append("其他国家机关")
        org_text = "脱敏 " + "、".join(orgs) if orgs else "保留"
        text = "当前：%s · %s\n机构：%s" % (label, rules, org_text)
        if self.d_terms:
            text += " · 自定义词 %d 条" % len(self.d_terms)
        if self.d_keep:
            text += " · 手工 %d 条" % len(self.d_keep)
        self.desens_rule_label.setText(text)

    def _on_desens_level_changed(self, _idx: int = -1) -> None:
        if self._suppress_opts_change:
            return
        self.d_level = self._level_code_from_index()
        self.d_rule_enable = app_desens.default_rule_enables(self.d_level, self._rule_levels)
        self._refresh_rule_summary()
        self._on_desens_opts_changed()

    def _on_map_toggled(self, checked: bool = False) -> None:
        if self.desensing:
            # 批量脱敏/预览进行中不让改开关（结果会与预览不一致）：恢复原状态
            switch = self.desens_map_switch
            switch.blockSignals(True)
            try:
                switch.setChecked(not bool(checked))
            finally:
                switch.blockSignals(False)
            self.desens_map_warn.setVisible(not bool(checked))
            return
        self.desens_map_warn.setVisible(bool(checked))
        if not self._suppress_opts_change:
            self._on_desens_opts_changed()

    def _on_desens_opts_changed(self) -> None:
        """模式 / 规则 / 自定义词变化后：按新选项重算当前预览（或等当前任务结束后重算）。"""
        self._refresh_rule_summary()
        if self._suppress_opts_change:
            return
        target = self._pv_target_path
        if not target:
            return
        if self.desensing:
            self._pv_repreview_pending = True
            return
        row = -1
        for i, f in enumerate(self.d_files):
            if f.get("path") == target:
                row = i
                break
        if row < 0:
            self._pv_target_path = ""
            return
        self.desens_table.select_row(row)
        self.on_desens_preview()

    def _open_rule_editor(self) -> None:
        snapshot = {
            "level": self.d_level,
            "enable": dict(self.d_rule_enable),
            "judicial": self.d_judicial,
            "gov": self.d_gov,
            "terms": list(self.d_terms),
            "keep": [dict(m) for m in self.d_keep],
            "model": bool(self.d_model),
        }
        dlg = RuleEditorDialog(self, snapshot, rules=self._rule_meta,
                               on_apply=self._apply_rule_state)
        dlg.exec()

    def _save_manual_rules(self) -> bool:
        ok = manual_rules.save_rules(self.d_keep, self._manual_path)
        if not ok:
            self._log("手工清单保存失败：%s" % self._manual_path, "err")
        return ok

    def _set_manual_rule(self, term: str, action: str, repl: str = "") -> bool:
        """逐条点名：把单个词的决定写入手工清单、立即重算预览；返回是否落盘成功。"""
        term = (term or "").strip()
        if not term:
            return False
        self.d_keep = manual_rules.upsert_rule(self.d_keep, term, action, repl)
        if term in self.d_terms:
            self.d_terms = [t for t in self.d_terms if t != term]
        ok = self._save_manual_rules()
        label = rule_action_label(action, repl)
        self._log("预览决定：%s → %s（记入手工清单，重算预览）" % (term, label), "dim")
        self._write_status("逐条点名：%s → %s" % (term, label))
        self._refresh_rule_summary()
        self._on_desens_opts_changed()
        return ok

    def _remove_manual_rule(self, term: str) -> None:
        self._set_manual_rule(term, "auto")

    def _model_candidates(self, source: str) -> List[Dict[str, Any]]:
        """当前文件该带的模型候选（只取人名/地址；找不到/没勾选返回空）。"""
        if not (self.d_model and source):
            return []
        return app_detars.model_candidates(source)

    def _apply_rule_state(self, state: Dict[str, Any]) -> None:
        state = dict(state or {})
        self._suppress_opts_change = True
        keep_changed = False
        try:
            level = str(state.get("level") or "soft")
            self.d_level = level if level in app_desens.LEVELS else "soft"
            self.d_rule_enable = {str(k): bool(v)
                                  for k, v in (state.get("enable") or {}).items()}
            self.d_judicial = bool(state.get("judicial"))
            self.d_gov = bool(state.get("gov"))
            self.d_terms = [str(t) for t in (state.get("terms") or []) if str(t)]
            if "keep" in state:
                new_keep = manual_rules.normalize_items(state.get("keep") or [])
                keep_changed = new_keep != self.d_keep
                self.d_keep = new_keep
            if "model" in state:
                self.d_model = bool(state.get("model"))
            self._set_level_select(self.d_level)
            self._refresh_rule_summary()
        finally:
            self._suppress_opts_change = False
        if keep_changed:
            self._save_manual_rules()
        self._log("规则已更新：%s · 手工清单 %d 条 · 自定义词 %d 条" % (
            dict(LEVEL_ITEMS).get(self.d_level, self.d_level).split("（")[0],
            len(self.d_keep), len(self.d_terms)), "dim")
        self._on_desens_opts_changed()

    def _desens_opts(self, source: str = "") -> Dict[str, Any]:
        return app_desens.build_desens_opts(
            level=self.d_level, enable=dict(self.d_rule_enable),
            mask_judicial=self.d_judicial, mask_gov=self.d_gov,
            gen_map=self.desens_map_switch.isChecked(), source=source,
            d_keep=[dict(m) for m in self.d_keep], d_terms=list(self.d_terms),
            model_candidates=self._model_candidates(source))

    # ------------------------------------------------------ 预览前的模型辅助询问
    def _model_prompt_mode(self) -> str:
        """预览前是否询问开启模型辅助（'ask' 默认 / 'never' 不再提示）。"""
        try:
            return app_cfg.get_model_prompt(self._cfg)
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return "ask"

    def _set_model_prompt(self, value: str) -> None:
        try:
            app_cfg.set_model_prompt(self._cfg, value)
            app_cfg.save_gui_config(self._cfg)
        except Exception:  # 兜底：非关键失败忽略
            pass

    def _set_model_enabled(self, on: bool) -> None:
        """程序内改模型辅助开关：不触发 toggled（避免重入重算），也不受忙碌拒翻。"""
        self.d_model = bool(on)
        self._refresh_model_ui()

    @staticmethod
    def _file_key(path: str) -> str:
        return os.path.normcase(os.path.abspath(str(path or "")))

    @staticmethod
    def _model_eta_text(path: str) -> str:
        """给询问窗的粗估耗时（按实测 GPU≈1000 字/秒、CPU≈190 字/秒 + 4 秒加载）。"""
        try:
            chars = max(1, int(os.path.getsize(path) / 3))
        except OSError:  # 兜底：失败时走默认分支（返回/继续）
            return ""
        gpu = False
        try:
            import detars_bridge
            gpu = "GPU" in detars_bridge.runtime_label()
        except (ImportError, AttributeError, RuntimeError):  # 兜底：非关键失败忽略
            pass
        sec = chars / (1000.0 if gpu else 190.0) + 4.0
        est = ("约 %d 秒" % max(5, int(round(sec)))) if sec < 60 else (
            "约 %d 分钟" % max(1, int(round(sec / 60.0))))
        return "本机估算：%s（%s，约 %s 字）" % (
            est, "GPU 加速" if gpu else "CPU", "{:,}".format(chars))

    def _should_prompt_model(self, path: str) -> bool:
        """要不要问一句：开关关着、没在跑、该文件没候选、环境就绪、没说过不再提示。"""
        if not path or self.d_model or self._model_running():
            return False
        if self._model_prompt_mode() != "ask":
            return False
        if self._file_key(path) in self._model_asked:
            return False
        try:
            info = app_detars.candidate_info(path)
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return False
        if not (info.get("has_bridge") and info.get("env_ok")):
            return False
        return not info.get("has_candidates")

    def _ask_model_assist(self, path: str) -> Tuple[bool, bool, bool]:
        """弹询问窗；任何异常都退回「照常规则预览、不用模型」，别挡住预览。"""
        try:
            return ModelAssistPromptDialog.ask(self, eta_text=self._model_eta_text(path))
        except Exception as exc:
            self._log("模型辅助询问窗失败：%r" % (exc,), "err")
            return True, False, False

    def _on_preview_clicked(self) -> None:
        """用户主动点「预览改动」：先问要不要模型辅助，再出规则预览（必要时后台补候选）。"""
        if self.desensing:
            self._pv_repreview_pending = True
            return
        row = self._selected_desens_row()
        if row < 0 and self.d_files:
            row = 0
        if row < 0:
            self._write_status("先添加并选中一个 Markdown 文件")
            return
        path = self.d_files[row]["path"]
        use_model = False
        if self._should_prompt_model(path):
            ok, use_model, never = self._ask_model_assist(path)
            if not ok:
                return
            self._model_asked.add(self._file_key(path))
            if never:
                self._set_model_prompt("never")
                self._log("已记住：以后预览前不再询问模型辅助", "dim")
            if use_model:
                self._set_model_enabled(True)
        self.on_desens_preview()
        if use_model:
            self._start_model_generation(path, auto=True)

    def _selected_desens_row(self) -> int:
        row = self.desens_table.selected_row()
        if 0 <= row < len(self.d_files):
            return row
        return -1

    def on_desens_preview(self) -> None:
        if self.desensing:
            self._pv_repreview_pending = True
            return
        row = self._selected_desens_row()
        if row < 0 and self.d_files:
            row = 0
        if row < 0:
            self._write_status("先添加并选中一个 Markdown 文件")
            return
        path = self.d_files[row]["path"]
        opts = self._desens_opts(path)
        sig = app_desens.opts_fingerprint(opts)
        self._pv_req_id += 1
        req_id = self._pv_req_id
        self._pv_target_path = path
        self._pv_opts_sig = sig
        self.desensing = True
        self._set_desens_controls()
        self.desens_preview.setPlainText("正在生成预览…")
        self.desens_badge.setVisible(False)
        self.desens_suspect_bar.setVisible(False)
        self._log("=== 预览脱敏：%s ===" % os.path.basename(path), "dim")
        self._write_status("正在生成脱敏预览…")
        threading.Thread(
            target=app_desens.run_preview_worker,
            args=(path, opts, req_id, sig, self.desens_q),
            kwargs={"desens_module": self._desens_module, "log_fn": self._log_cb},
            daemon=True).start()

    def on_desens_run(self) -> None:
        if self.desensing:
            return
        row = self._selected_desens_row()
        if row >= 0:
            targets = [self.d_files[row]]
        else:
            targets = [f for f in self.d_files if not str(f.get("status") or "").startswith("完成")]
        if not targets:
            self._write_status("没有待脱敏的文件")
            return
        if not self._confirm_model_running(targets):
            return
        if self.desens_map_switch.isChecked():
            self._log("注意：映射表包含原文，等同未脱敏文件，别外发", "err")
        plans: List[tuple] = []
        for f in targets:
            p = f["path"]
            try:
                plans.append((p, self._desens_opts(p)))
            except Exception as exc:
                self._log("读取脱敏选项失败: %s %r" % (os.path.basename(p), exc), "err")
                plans.append((p, None))
        self.desensing = True
        self._set_desens_controls()
        self._log("=== 开始脱敏 %d 个文件 ===" % len(plans), "dim")
        self._write_status("正在脱敏 %d 个文件…" % len(plans))
        outdir_cfg = core.custom_output_dir() or None
        threading.Thread(
            target=app_desens.run_desens_worker,
            args=(plans, outdir_cfg, self.desens_q),
            kwargs={"desens_module": self._desens_module, "core_module": core,
                    "log_fn": self._log_cb},
            daemon=True).start()

    def _confirm_model_running(self, targets: List[Dict[str, Any]]) -> bool:
        """脱敏前：目标文稿的模型候选还在生成且尚无候选 → 问一句（默认等它跑完）。"""
        if not self._model_running():
            return True
        running = self._file_key(self._model_path)
        if not any(self._file_key(str(t.get("path") or "")) == running for t in targets):
            return True
        try:
            if app_detars.candidate_info(self._model_path).get("has_candidates"):
                return True
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return True
        ret = QtWidgets.QMessageBox.question(
            self, "模型候选还在生成",
            "「%s」的模型候选还在生成（%d%%）。现在脱敏这批将不含模型候选，"
            "可能漏人名/地址。\n\n点「是」继续（不带模型候选）；点「否」等它跑完再脱。"
            % (os.path.basename(self._model_path), int(self._model_progress)),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No)
        return ret == QtWidgets.QMessageBox.Yes

    def _set_desens_controls(self) -> None:
        self.desens_add_btn.setEnabled(not self.desensing)
        self.desens_review_btn.setEnabled(not self.desensing and bool(self.d_files))
        self.desens_preview_btn.setEnabled(not self.desensing)
        self.desens_run_btn.setEnabled(not self.desensing and bool(self.d_files))
        self.desens_level.setEnabled(not self.desensing)
        self.desens_rules_btn.setEnabled(not self.desensing)
        self.desens_map_switch.setEnabled(not self.desensing)
        self.desens_model_switch.setEnabled(not self.desensing)
        self.desens_zoom_btn.setEnabled(not self.desensing and self._last_preview is not None)
        self._refresh_model_ui()

    def _preview_needs_recompute(self) -> bool:
        """当前预览是否已落后于最新选项/文件（批量脱敏结束后据此自动重算）。"""
        if not self._pv_target_path or not self._last_preview:
            return False
        if getattr(self, "_pv_repreview_pending", False):
            return True
        if self._pv_target_path != self._last_preview[1]:
            return True
        try:
            cur = app_desens.opts_fingerprint(self._desens_opts(self._pv_target_path))
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return False
        return bool(self._pv_opts_sig) and cur != self._pv_opts_sig

    def _resume_pending_preview(self) -> None:
        if self.desensing or not self._preview_needs_recompute():
            return
        self._pv_repreview_pending = False
        self._log("选项在任务期间有变化，按最新选项重算预览 …", "dim")
        self.on_desens_preview()

    def _update_desens_selection(self, *_a) -> None:
        row = self._selected_desens_row()
        if 0 <= row < len(self.d_files):
            self._write_status("已选中：" + os.path.basename(self.d_files[row]["path"]))
        self._refresh_model_ui()

    # ------------------------------------------------------ 待脱敏文件：双击 / 右键菜单
    def _on_desens_item_double_clicked(self, index: Any = None) -> None:
        """双击文件行：用系统默认程序打开该 md。"""
        row = self._selected_desens_row()
        try:
            if index is not None and index.isValid():
                row = int(index.row())
        except (AttributeError, TypeError, ValueError):  # 兜底：非关键失败忽略
            pass
        if not (0 <= row < len(self.d_files)):
            return
        path = str(self.d_files[row].get("path") or "")
        if not path:
            return
        if core.open_path(path):
            self._write_status("已用默认程序打开：" + os.path.basename(path))
        else:
            self._log("打不开文件（可能已被移动或删除）：" + path, "warn")
            self._write_status("打不开文件（可能已被移动或删除）：" + os.path.basename(path))

    def _open_desens_file_dir(self, row: int) -> None:
        """打开该文件所在目录（用系统文件管理器）。"""
        if not (0 <= row < len(self.d_files)):
            return
        path = str(self.d_files[row].get("path") or "")
        d = os.path.dirname(os.path.abspath(path)) if path else ""
        if d and os.path.isdir(d) and core.open_path(d):
            self._write_status("已打开所在目录：" + d)
        else:
            self._log("所在目录打不开（可能已被移动或删除）：" + (d or path), "warn")
            self._write_status("所在目录打不开（可能已被移动或删除）")

    def _on_desens_review_row(self, row: int) -> None:
        if not (0 <= row < len(self.d_files)):
            return
        self.desens_table.select_row(row)
        self._on_desens_entity_review()

    def _on_desens_preview_row(self, row: int) -> None:
        if not (0 <= row < len(self.d_files)):
            return
        self.desens_table.select_row(row)
        self._on_preview_clicked()

    def _on_desens_model_assist_row(self, row: int) -> None:
        """右键「模型辅助补人名/地址」：已有候选就开开关；没候选就后台生成。"""
        if not (0 <= row < len(self.d_files)):
            return
        path = str(self.d_files[row].get("path") or "")
        if not path:
            return
        if self._model_running():
            self._write_status("模型正在为「%s」补候选，先等它跑完或点「终止」"
                               % os.path.basename(self._model_path or ""))
            return
        try:
            info = app_detars.candidate_info(path)
        except Exception:  # 兜底：异常降级，继续后续流程
            info = {}
        key = self._file_key(path)
        if info.get("has_candidates"):
            self._model_asked.add(key)
            self._set_model_enabled(True)
            self._log("模型辅助：%s 已有候选，已开启模型辅助" % os.path.basename(path), "dim")
            self._write_status("已开启模型辅助（%s 已有候选）" % os.path.basename(path))
            if self._pv_target_path and self._file_key(self._pv_target_path) == key:
                self._on_desens_opts_changed()
            return
        if not (info.get("has_bridge") and info.get("env_ok")):
            msg = str(info.get("env_msg") or "模型运行环境未就绪")
            self._log("模型辅助不可用：" + msg, "warn")
            self._write_status("模型辅助不可用：" + msg)
            return
        self._model_asked.add(key)          # 菜单已显式点名，之后预览不再弹窗询问
        self._set_model_enabled(True)
        self._start_model_generation(path, auto=True)

    def build_desens_menu(self, row: int) -> Optional[QtWidgets.QMenu]:
        """待脱敏文件右键菜单：待脱敏（未完成）给 4 个动作；已完成只给「打开文件所在目录」。"""
        if not (0 <= row < len(self.d_files)):
            return None
        f = self.d_files[row]
        status = str(f.get("status") or "待脱敏")
        done = status.startswith("完成")
        menu = QtWidgets.QMenu(self)
        menu.setProperty("row", row)
        if not done:
            act_review = menu.addAction("主体复核…",
                                        lambda: self._on_desens_review_row(row))
            act_preview = menu.addAction("预览改动",
                                         lambda: self._on_desens_preview_row(row))
            act_model = menu.addAction("模型辅助补人名/地址",
                                       lambda: self._on_desens_model_assist_row(row))
            busy = bool(self.desensing)
            for act in (act_review, act_preview, act_model):
                act.setEnabled(not busy)
            menu.addSeparator()
        menu.addAction("打开文件所在目录", lambda: self._open_desens_file_dir(row))
        return menu

    def _desens_menu_at(self, pos: QtCore.QPoint) -> None:
        idx = self.desens_table.indexAt(pos)
        if not idx.isValid():
            return
        row = idx.row()
        menu = self.build_desens_menu(row)
        if menu is None:
            return
        self.desens_table.select_row(row)
        self._last_menu = menu
        try:
            menu.exec(self.desens_table.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    # ------------------------------------------------------------ 模型辅助
    def _model_target_md(self) -> str:
        row = self._selected_desens_row()
        if 0 <= row < len(self.d_files):
            return str(self.d_files[row].get("path") or "")
        if len(self.d_files) == 1:
            return str(self.d_files[0].get("path") or "")
        return ""

    def _model_running(self) -> bool:
        proc = self._model_proc
        if proc is None:
            return False
        try:
            return proc.poll() is None
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return False

    def _refresh_model_ui(self) -> None:
        if not hasattr(self, "desens_model_status"):
            return
        switch = self.desens_model_switch
        switch.blockSignals(True)
        try:
            switch.setChecked(bool(self.d_model))
        finally:
            switch.blockSignals(False)
        target = self._model_target_md()
        running = self._model_running()
        self.desens_model_stop_btn.setEnabled(running)
        if running:
            self.desens_model_gen_btn.setEnabled(False)
            self.desens_model_gen_btn.setText("生成中…")
            self.desens_model_progress.setVisible(True)
            self.desens_model_progress.set_value(max(0, min(100, int(self._model_progress))))
            if target and self._model_path and self._file_key(target) != self._file_key(self._model_path):
                self.desens_model_status.setText(
                    "正在为「%s」后台补候选…（不影响当前预览，跑完会提示）"
                    % os.path.basename(self._model_path))
            else:
                self.desens_model_status.setText(
                    self._model_message or (
                        "正在后台补候选… %d%%（可停止，跑完自动刷新预览）"
                        % int(self._model_progress)))
            return
        info = app_detars.candidate_info(target) if target else {
            "has_bridge": True, "env_ok": True, "env_msg": "",
            "has_candidates": False, "auto_n": 0, "review_n": 0,
            "progress_pct": 0, "pct": 0}
        if not target:
            self.desens_model_gen_btn.setEnabled(False)
            self.desens_model_gen_btn.setText("生成候选…")
            self.desens_model_progress.setVisible(False)
            self.desens_model_status.setText("先在左侧选中一个 md 文件（只选一个），再生成模型候选")
            return
        if not info.get("has_bridge") or not info.get("env_ok"):
            self.desens_model_gen_btn.setEnabled(False)
            self.desens_model_gen_btn.setText("生成候选…")
            self.desens_model_progress.setVisible(False)
            self.desens_model_status.setText(str(info.get("env_msg") or "模型运行环境未就绪"))
            return
        if info.get("has_candidates"):
            self.desens_model_gen_btn.setEnabled(not self.desensing)
            self.desens_model_gen_btn.setText("重新生成…")
            self.desens_model_progress.setVisible(True)
            self.desens_model_progress.set_value(100)
            review_n = int(info.get("review_n") or 0)
            self.desens_model_status.setText(
                "已有候选：%d 个人名/地址（勾上就用）%s"
                % (int(info.get("auto_n") or 0),
                   "、%d 个机构候选" % review_n if review_n else ""))
            return
        pct = int(info.get("progress_pct") or 0)
        self.desens_model_gen_btn.setEnabled(not self.desensing)
        if pct:
            self.desens_model_gen_btn.setText("继续生成…")
            self.desens_model_progress.setVisible(True)
            self.desens_model_progress.set_value(max(0, min(100, pct)))
            self.desens_model_status.setText(
                "上次跑到第 %d 段就停了；候选未完成，当前预览只有规则结果；点「继续生成…」接着跑" % pct)
        else:
            self.desens_model_gen_btn.setText("生成候选…")
            self.desens_model_progress.setVisible(False)
            self.desens_model_status.setText(
                "该文稿还没跑过模型；当前预览只有规则结果（可能漏人名/地址），"
                "打开上方开关或点「生成候选…」可在后台补")

    def _on_model_toggled(self, checked: bool = False) -> None:
        if self.desensing:
            switch = self.desens_model_switch
            switch.blockSignals(True)
            try:
                switch.setChecked(not bool(checked))
            finally:
                switch.blockSignals(False)
            return
        self.d_model = bool(checked)
        self._log("模型辅助：" + ("开启（补人名/地址）" if self.d_model else "关闭"), "dim")
        if self.d_model:
            self._maybe_auto_generate(self._model_target_md())
        if self._pv_target_path:
            self._on_desens_opts_changed()

    def _maybe_auto_generate(self, path: str) -> bool:
        """开关打开 / 弹窗勾选后：该文稿没候选、环境就绪、没在跑 → 后台自动生成。"""
        if not path or self._model_running():
            return False
        try:
            info = app_detars.candidate_info(path)
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return False
        if info.get("has_candidates") or not (info.get("has_bridge") and info.get("env_ok")):
            return False
        return self._start_model_generation(path, auto=True)

    def _start_model_generation(self, path: str, *, auto: bool = False) -> bool:
        """拉起模型候选子进程；auto=True 为后台自动补（勾选 / 打开开关触发）。"""
        if self._model_running():
            return False
        if not path:
            if not auto:
                self._log("请先在列表里选中一个 md 文件，再点「生成候选…」", "warn")
                self._write_status("先在列表里选中一个 md 文件")
            return False
        self._model_progress = 0
        self._model_message = ""
        self._model_ok = False
        proc, err = app_detars.start_generation(path, self._model_q)
        tag = "模型候选自动生成" if auto else "模型候选生成"
        if proc is None:
            self._model_message = err or "模型候选生成失败"
            self._log("%s失败：%s" % (tag, self._model_message), "err")
            self._write_status(tag + "失败：" + self._model_message)
            self._refresh_model_ui()
            return False
        self._model_proc = proc
        self._model_path = path
        self._model_message = ("正在后台补候选…（可停止，跑完自动刷新预览）" if auto
                               else "正在生成模型候选…")
        self._log("=== 模型生成候选%s：%s ===" % ("（后台自动）" if auto else "",
                                              os.path.basename(path)), "dim")
        self._log("  说明：这一步只算候选、不动文件；随时可以点「停止」，下次能接着跑", "dim")
        self._write_status(("正在后台补模型候选：" if auto else "正在生成模型候选：")
                           + os.path.basename(path))
        self._refresh_model_ui()
        return True

    def _on_model_generate(self) -> None:
        if self._model_running():
            return
        self._start_model_generation(self._model_target_md(), auto=False)

    def _on_model_stop(self) -> None:
        proc = self._model_proc
        if proc is None or not self._model_running():
            self._log("模型没在跑", "dim")
            self._refresh_model_ui()
            return
        self._log("正在终止模型进程…已跑完的段落会保留，下次可续跑", "warn")
        self._model_message = "正在终止模型进程…"
        ok = app_detars.stop_process(proc)
        if not ok:
            self._model_message = "终止失败"
            self._log("终止失败", "err")
        self._refresh_model_ui()

    def _drain_model(self) -> None:
        while True:
            try:
                item = self._model_q.get_nowait()
            except queue.Empty:
                return
            kind = item[0]
            payload = item[1] if len(item) > 1 else None
            if kind == "model_progress":
                try:
                    pct = float((payload or {}).get("pct") or 0)
                except (TypeError, ValueError):  # 兜底：异常降级，继续后续流程
                    pct = 0.0
                self._model_progress = int(max(0, min(100, pct)))
                self._model_message = ("正在后台补候选… %d%%（可停止，跑完自动刷新预览）"
                                       % self._model_progress)
                if self._model_running():
                    self._refresh_model_ui()
            elif kind == "model_line":
                if payload:
                    self._log("  " + str(payload), "dim")
            elif kind == "model_ok":
                self._model_progress = 100
                self._model_ok = True
                info = app_detars.candidate_info(self._model_path)
                auto_n = int(info.get("auto_n") or 0)
                review_n = int(info.get("review_n") or 0)
                self.d_model = bool(auto_n)
                self._model_message = ("模型候选生成完成：%d 个人名/地址、%d 个机构候选"
                                       % (auto_n, review_n))
                self._log(self._model_message, "ok")
                self._write_status(self._model_message)
                if self._pv_target_path and self._pv_target_path == self._model_path:
                    self._log("模型候选已并入，预览自动刷新", "dim")
                    self._on_desens_opts_changed()
            elif kind == "model_err":
                self._model_ok = False
                self._model_message = str(payload or "模型生成失败")
                self._log("模型生成失败：" + self._model_message, "err")
                self._write_status("模型生成失败：" + self._model_message)
            elif kind == "model_exit":
                try:
                    rc = int(payload)
                except (TypeError, ValueError):  # 兜底：异常降级，继续后续流程
                    rc = -1
                self._log("模型进程已退出（code %s）" % rc,
                          "dim" if rc == 0 else "warn")
                self._model_proc = None
                self._refresh_model_ui()

    def _show_preview(self, res: Any, path: str) -> None:
        """预览结果上屏：富文本高亮 + 自检徽标 + 对照表 + 疑似条。"""
        self._last_preview = (res, path)
        apply_preview_formats(self.desens_preview, res)
        summary = preview_summary(res)
        t = theme.active_tokens()
        color = {"ok": t["SUCCESS"], "fail": t["DANGER"], "mark": t["WARN"]}.get(
            summary["selfcheck"], t["MUTED"])
        self.desens_badge.setText(summary["selfcheck_text"])
        self.desens_badge.setStyleSheet("color:%s;font-weight:600;" % color)
        self.desens_badge.setVisible(True)
        headers, rows = alias_rows(res)
        self.desens_alias_table.set_columns(headers)
        self.desens_alias_table.set_rows(rows)
        self.desens_alias_table.setVisible(bool(rows))
        self._alias_located_row = -1        # 重算后行含义可能变了：从头开始定位
        self._alias_press_prev_row = -1
        suspects = list(getattr(res, "suspects", None) or [])
        if suspects:
            names = "、".join(str(s.get("text", "")) for s in suspects[:3]
                              if isinstance(s, dict))
            more = "…" if len(suspects) > 3 else ""
            what = "疑似未标注" if summary["is_mark"] else "疑似未脱敏"
            self.desens_suspect_bar.set_text(
                "%s %d 条：%s%s（点「放大预览 / 逐条点名…」可逐条定位并修改）"
                % (what, len(suspects), names, more))
            self.desens_suspect_bar.setVisible(True)
        else:
            self.desens_suspect_bar.setVisible(False)
        self.desens_zoom_btn.setEnabled(True)
        stats = summary["stats"]
        total = summary["total"]
        if summary["is_mark"]:
            self.desens_status.setText(
                "预览（仅标注）：%s · 正文原文未改（仅供核对）" % os.path.basename(path))
            self.desens_stat.setText("%s · 共标出 %d 处" % (
                summary["selfcheck_text"], total))
        else:
            parts = "、".join("%s %d 处" % (k, v)
                              for k, v in sorted(stats.items(), key=lambda x: -x[1]))
            self.desens_status.setText(
                "预览：%s · 共 %d 处替换" % (os.path.basename(path), total))
            self.desens_stat.setText(
                (summary["selfcheck_text"] + " · " + parts) if parts
                else summary["selfcheck_text"])
            self._log("预览完成：%s · %d 处替换" % (os.path.basename(path), total), "ok")
        self._set_desens_controls()
        self._write_status("预览完成：" + os.path.basename(path))
        dlg = getattr(self, "_preview_dialog", None)
        if dlg is not None and dlg.isVisible():
            try:
                dlg.update_result(res, path)
            except Exception as exc:
                self._log("刷新预览窗失败：%r" % (exc,), "err")

    def _on_alias_pressed(self, *_a) -> None:
        # pressed 早于选中变化：记下「按下前选中的是哪一行」
        self._alias_press_prev_row = self.desens_alias_table.selected_row()

    def _locate_alias_row(self, row: int, *, advance: bool = False) -> None:
        if not self._last_preview:
            return
        cell = self.desens_alias_table._model.row(row)
        if not cell:
            return
        summary = preview_summary(self._last_preview[0])
        alias = cell_text(cell[0])
        raw = cell_text(cell[1]) if len(cell) > 1 else ""
        locate_any(self.desens_preview,
                   entity_needles(alias, raw, is_mark=summary["is_mark"]),
                   advance=advance)

    def _on_alias_selected(self, *_a) -> None:
        if not self._last_preview:
            return
        row = self.desens_alias_table.selected_row()
        if row < 0 or row == self._alias_located_row:
            return
        self._alias_located_row = row
        self._locate_alias_row(row)

    def _on_alias_clicked(self, *_a) -> None:
        """同一条目再点一次：在预览里跳到下一处（到底绕回第一处）；换行从第一处开始。"""
        if not self._last_preview:
            return
        row = self.desens_alias_table.selected_row()
        if row < 0:
            return
        if row != self._alias_located_row:
            self._alias_located_row = row
            self._locate_alias_row(row)
            return
        if self._alias_press_prev_row == row:
            self._locate_alias_row(row, advance=True)

    def _build_preview_dialog(self) -> Optional[PreviewDialog]:
        if not self._last_preview:
            return None
        res, path = self._last_preview
        return PreviewDialog(self, res, path, on_edit_rules=self._open_rule_editor,
                             on_set_rule=self._set_manual_rule)

    def _open_preview_dialog(self) -> None:
        dlg = self._build_preview_dialog()
        if dlg is None:
            self._write_status("先点「预览改动」生成预览")
            return
        self._preview_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._preview_dialog = None
            dlg.deleteLater()

    def _reload_history_if_visible(self) -> None:
        if self._view_key == "history":
            try:
                self.history_view.reload()
            except Exception:  # 兜底：刷新/绘制失败不阻断响应
                pass

    def _drain_desens(self) -> None:
        while True:
            try:
                item = self.desens_q.get_nowait()
            except queue.Empty:
                return
            kind = item[0]
            if kind == "preview_fail":
                msg = item[1]
                req = item[2] if len(item) > 2 else None
                if req is not None and req != self._pv_req_id:
                    continue
                self._log("预览失败：" + str(msg), "err")
                self.desens_preview.setPlainText("预览失败：" + str(msg))
                dlg = getattr(self, "_preview_dialog", None)
                if dlg is not None and dlg.isVisible():
                    try:
                        dlg.set_status("预览重算失败：" + str(msg), "danger")
                    except Exception:  # 兜底：非关键失败忽略
                        pass
                self.desensing = False
                self._set_desens_controls()
            elif kind == "status":
                _, path, st = item
                app_desens.update_file_status(self.d_files, path, st)
                self._refresh_views()
            elif kind == "stat":
                _, name, out = item
                for msg, tag in app_desens.format_stat_messages(name, out):
                    self._log(msg, tag)
                try:
                    oplog.record("脱敏", name, app_desens.stat_summary(out),
                                 {"产物": out.get("main", ""), "映射表": out.get("map", ""),
                                  "明细": dict(out.get("stats", {}) or {}),
                                  "模式": out.get("tag") or out.get("mode", "redact"),
                                  "疑似未脱敏": out.get("suspects", 0),
                                  "点名保留": out.get("kept", 0)})
                except Exception as exc:  # 兜底：操作记录写入失败不阻断脱敏统计展示，但留痕（P3-5）
                    oplog.note_error("操作记录写入失败（脱敏）：%r" % (exc,))
                self.desens_stat.setText(app_desens.stat_summary(out))
                self._write_status("脱敏完成：" + name + " → " + os.path.basename(out.get("main", "")))
                self._reload_history_if_visible()
            elif kind == "preview":
                cur_req = getattr(self, "_pv_req_id", None)
                action, payload = app_desens.preview_result_decision(
                    item, current_req_id=cur_req, target_path=self._pv_target_path,
                    current_sig_fn=lambda p: app_desens.opts_fingerprint(self._desens_opts(p)))
                if action == "stale":
                    self.desensing = False
                    self._set_desens_controls()
                    self._log("已忽略过期的预览结果（已有更新的预览请求）", "dim")
                    continue
                if action == "recompute":
                    self.desensing = False
                    self._pv_repreview_pending = False
                    self._set_desens_controls()
                    self._log("选项在预览期间发生变化，按最新选项重新生成预览 …", "dim")
                    self.on_desens_preview()
                    continue
                res, path = payload
                self.desensing = False
                self._set_desens_controls()
                self._show_preview(res, path)
                if getattr(self, "_pv_repreview_pending", False):
                    self._pv_repreview_pending = False
                    self.on_desens_preview()
            elif kind == "done":
                _, ok_n, total = item
                self.desensing = False
                self._set_desens_controls()
                if ok_n == total:
                    self._log("全部完成：%d 个文件" % ok_n, "ok")
                else:
                    self._log("脱敏结束：成功 %d / 共 %d" % (ok_n, total), "err")
                self._refresh_views()
                self._reload_history_if_visible()
                self._resume_pending_preview()
            elif kind == "idle":
                req = item[1] if len(item) > 1 else None
                if req is not None and req != self._pv_req_id:
                    continue
                self.desensing = False
                self._set_desens_controls()
                self._resume_pending_preview()

    # ============================================================ 刷新
    def _refresh_views(self) -> None:
        self._refresh_home()
        self._refresh_parse_table()
        self._refresh_desens_table()
        self._refresh_model_ui()
        self._save_state()

    def _refresh_home(self) -> None:
        rows = []
        for f in self.files:
            st = str(f.get("status") or "待解析")
            if st.startswith("完成"):
                var = "success"
            elif st.startswith("失败"):
                var = "danger"
            elif "取消" in st:
                var = "warn"
            else:
                var = "muted"
            rows.append([os.path.basename(f.get("path", "")), "文档解析", (st, var),
                         os.path.basename(f.get("out", "")) or "—"])
        for f in self.d_files:
            st = str(f.get("status") or "待脱敏")
            var = "success" if st.startswith("完成") else ("danger" if st.startswith("失败") else "muted")
            rows.append([os.path.basename(f.get("path", "")), "信息脱敏", (st, var), "—"])
        self.home_table.set_rows(rows[:12])
        # 流水线状态
        has_any = bool(self.files or self.d_files)
        parse_done = bool(self.files) and all(str(f.get("status") or "").startswith("完成") for f in self.files)
        parse_now = self.parsing or (
            bool(self.files) and not parse_done
            and any(str(f.get("status") or "") != "待解析" for f in self.files))
        des_done = bool(self.d_files) and all(str(f.get("status") or "").startswith("完成") for f in self.d_files)
        des_now = self.desensing
        redact = self._last_redact or {}
        redact_done = bool(redact.get("safe") and redact.get("pdf"))
        states = ["done" if has_any else "ready",
                  "now" if parse_now else ("done" if parse_done else ("ready" if self.files else "todo")),
                  "done" if parse_done and not self.parsing else ("ready" if parse_done else "todo"),
                  "now" if des_now else ("done" if des_done else ("ready" if self.d_files or parse_done else "todo")),
                  "done" if des_done and not self.desensing else ("ready" if des_done else "todo"),
                  "done" if redact_done else
                  ("now" if redact and not redact_done else ("ready" if des_done else "todo"))]
        self.home_pipeline.set_states(states)
        contexts = [
            "已添加 %d 份待解析 / %d 份待脱敏" % (len(self.files), len(self.d_files)) if has_any else "添加待处理文书",
            "MinerU OCR 生成 Markdown" if not parse_done else "解析完成，可进入校阅",
            "OCR 校阅台人工核对",
            "规则 + 本地模型辅助" if not des_done else "脱敏完成，等待外发前核对",
            "主体归并 / 逐条确认",
            ("打码自检通过" if redact_done else
             ("打码自检未通过，请人工核对" if redact else "栅格化覆盖 + 自检")),
        ]
        for i, (state, detail) in enumerate(zip(states, contexts, strict=False)):
            if i < len(self.home_steps.rows):
                self.home_steps.set_state(i, state)
                self.home_steps.set_detail(i, detail)
        self._set_parse_controls()
        self._set_desens_controls()

    def _refresh_parse_table(self) -> None:
        sel = self.parse_table.selected_row()
        rows = [[os.path.basename(f.get("path", "")), f.get("status", "待解析"),
                 os.path.basename(f.get("out", "")) or "—"] for f in self.files]
        self.parse_table.blockSignals(True)
        try:
            self.parse_table.set_rows(rows)
            if 0 <= sel < len(self.files):
                self.parse_table.select_row(sel)
        finally:
            self.parse_table.blockSignals(False)
        self._update_parse_inspector()

    def _refresh_desens_table(self) -> None:
        # 状态刷新（入库/脱敏进度）会重建表格行；按行恢复选中，避免用户选中的文件/目标丢失
        sel = self._selected_desens_row()
        rows = [[os.path.basename(f.get("path", "")), f.get("status", "待脱敏")] for f in self.d_files]
        self.desens_table.blockSignals(True)
        try:
            self.desens_table.set_rows(rows)
            if 0 <= sel < len(self.d_files):
                self.desens_table.select_row(sel)
        finally:
            self.desens_table.blockSignals(False)
        self._set_desens_controls()
