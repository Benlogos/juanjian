# -*- coding: utf-8 -*-
"""Qt 主窗的设置/帮助/关于弹窗：编辑规则、输出目录、隐私与缓存、快捷键、关于。

所有弹窗只调用无头服务 / 业务核心函数，不导入任何 Tk 模块。
"""
from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtWidgets

from juanjian_app import desens_service as app_desens
from juanjian_app import manual_rules

from . import theme
from .shortcuts import QT_SHORTCUTS
from .widgets import AppButton, CheckBox, Divider, Input, ModalDialog, Select


# ====================================================================== 编辑规则
class RuleEditorDialog(QtWidgets.QDialog):
    """编辑脱敏模式 / 规则开关 / 机构脱敏 / 手工清单 / 自定义词 / 模型辅助开关。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], state: Dict[str, Any], *,
                 rules: Optional[Sequence[Dict[str, Any]]] = None,
                 on_apply: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle("编辑规则")
        self.setModal(True)
        self.resize(680, 700)
        self.setMinimumSize(580, 520)
        self._on_apply = on_apply
        self.result_state: Optional[Dict[str, Any]] = None
        if rules is None:
            import desensitize_core  # 延迟导入：仅打开规则窗时才加载
            rules = desensitize_core.RULES
        self._rules = [dict(r) for r in (rules or [])]
        self.rule_levels: Dict[str, str] = {
            str(r.get("id")): str(r.get("level") or "hard") for r in self._rules}
        self._terms: List[str] = [str(t) for t in ((state or {}).get("terms") or []) if str(t)]
        self._enables: Dict[str, bool] = dict((state or {}).get("enable") or {})
        # 构造末尾 _sync_rules_for_level 会按档位默认重写所有复选框并覆盖
        # self._enables —— 先把「上次保存的逐条开关」留一份快照，之后回填。
        self._saved_enables: Dict[str, bool] = dict(self._enables)
        self._manual: List[Dict[str, str]] = manual_rules.normalize_items(
            (state or {}).get("keep") or [])

        self._build_ui(state)
        self._render_terms()
        self._render_manual()
        self._sync_manual_repl()
        self._sync_rules_for_level(app_desens.LEVELS[self.level_select.currentIndex()])
        self._restore_saved_enables()

    def _build_ui(self, state: Dict[str, Any]) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        holder = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(holder)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)
        scroll.setWidget(holder)

        title = QtWidgets.QLabel("编辑规则")
        title.setProperty("role", "h2")
        root.addWidget(title)
        hint = QtWidgets.QLabel(
            "改完点「应用」后会按新规则重算预览清单；手工清单另存到 user_keep.txt（旧 Tk 同样读取）。")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._build_level_section(root, state)
        root.addWidget(Divider())
        self._build_rules_section(root)
        self._build_org_section(root, state)
        self._build_model_section(root, state)
        root.addWidget(Divider())
        self._build_terms_section(root)
        root.addWidget(Divider())
        self._build_manual_section(root)
        root.addStretch(1)
        self._build_footer(outer, scroll)

    def _build_level_section(self, root: QtWidgets.QVBoxLayout, state: Dict[str, Any]) -> None:
        # ---- 模式
        lv_row = QtWidgets.QHBoxLayout()
        lv_row.setSpacing(8)
        lv_lab = QtWidgets.QLabel("模式")
        lv_lab.setProperty("role", "field")
        lv_row.addWidget(lv_lab)
        self.level_select = Select([app_desens.LEVEL_LABELS[k] for k in app_desens.LEVELS])
        level = str((state or {}).get("level") or "soft")
        if level not in app_desens.LEVELS:
            level = "soft"
        self.level_select.setCurrentIndex(app_desens.LEVELS.index(level))
        self.level_select.currentIndexChanged.connect(self._on_level_changed)
        lv_row.addWidget(self.level_select, 1)
        root.addLayout(lv_row)
        self.level_hint = QtWidgets.QLabel(app_desens.LEVEL_HINTS.get(level, ""))
        self.level_hint.setProperty("role", "muted")
        self.level_hint.setWordWrap(True)
        root.addWidget(self.level_hint)

    def _build_rules_section(self, root: QtWidgets.QVBoxLayout) -> None:
        # ---- 规则开关（3 列网格）
        r_head = QtWidgets.QHBoxLayout()
        r_lab = QtWidgets.QLabel("规则开关")
        r_lab.setProperty("role", "field")
        r_head.addWidget(r_lab)
        r_note = QtWidgets.QLabel("灰显 = 当前模式不生效；自定义模式下全部可勾")
        r_note.setProperty("role", "muted")
        r_head.addWidget(r_note)
        r_head.addStretch(1)
        root.addLayout(r_head)
        rules_wrap = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(rules_wrap)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        self.rule_checks: Dict[str, CheckBox] = {}
        for i, r in enumerate(self._rules):
            rid = str(r.get("id"))
            cb = CheckBox(str(r.get("name") or rid))
            self.rule_checks[rid] = cb
            grid.addWidget(cb, i // 3, i % 3)
        root.addWidget(rules_wrap)

    def _build_org_section(self, root: QtWidgets.QVBoxLayout, state: Dict[str, Any]) -> None:
        # ---- 机构
        org_lab = QtWidgets.QLabel("机构")
        org_lab.setProperty("role", "field")
        root.addWidget(org_lab)
        org_row = QtWidgets.QHBoxLayout()
        org_row.setSpacing(12)
        self.judicial_cb = CheckBox("裁判机构/调解组织", bool((state or {}).get("judicial")))
        self.gov_cb = CheckBox("其他国家机关", bool((state or {}).get("gov")))
        org_row.addWidget(self.judicial_cb)
        org_row.addWidget(self.gov_cb)
        org_row.addStretch(1)
        root.addLayout(org_row)
        org_hint = QtWidgets.QLabel(
            "默认保留法院/国家机关名称（裁判文书公开要求）；确有需要再勾选。")
        org_hint.setProperty("role", "muted")
        org_hint.setWordWrap(True)
        root.addWidget(org_hint)

    def _build_model_section(self, root: QtWidgets.QVBoxLayout, state: Dict[str, Any]) -> None:
        # ---- 模型辅助（DeTars-PII；候选由主窗「生成候选…」产出）
        model_lab = QtWidgets.QLabel("模型辅助")
        model_lab.setProperty("role", "field")
        root.addWidget(model_lab)
        self.model_cb = CheckBox("补人名/地址（模型辅助）", bool((state or {}).get("model")))
        root.addWidget(self.model_cb)
        model_hint = QtWidgets.QLabel(
            "用本地 DeTars 模型补规则抓不到的人名/地址（机构不自动脱）；"
            "候选需先在「信息脱敏」右栏点「生成候选…」。")
        model_hint.setProperty("role", "muted")
        model_hint.setWordWrap(True)
        root.addWidget(model_hint)

    def _build_terms_section(self, root: QtWidgets.QVBoxLayout) -> None:
        # ---- 自定义词
        t_lab = QtWidgets.QLabel("自定义词（按自定义词条强制脱敏）")
        t_lab.setProperty("role", "field")
        root.addWidget(t_lab)
        t_row = QtWidgets.QHBoxLayout()
        t_row.setSpacing(6)
        self.term_input = Input("输入自定义词条，回车或点「添加」")
        self.term_input.returnPressed.connect(self.add_term_from_input)
        t_row.addWidget(self.term_input, 1)
        self.add_term_btn = AppButton("添加", variant="ghost", size="small")
        self.add_term_btn.clicked.connect(self.add_term_from_input)
        t_row.addWidget(self.add_term_btn)
        root.addLayout(t_row)
        self.term_list = QtWidgets.QListWidget()
        self.term_list.setMaximumHeight(92)
        root.addWidget(self.term_list)
        rm_row = QtWidgets.QHBoxLayout()
        rm_row.addStretch(1)
        self.remove_term_btn = AppButton("移除选中词", variant="ghost", size="small")
        self.remove_term_btn.clicked.connect(self.remove_selected_term)
        rm_row.addWidget(self.remove_term_btn)
        root.addLayout(rm_row)

    def _build_manual_section(self, root: QtWidgets.QVBoxLayout) -> None:
        # ---- 手工清单（逐条点名；对所有文件生效）
        m_lab = QtWidgets.QLabel("手工清单（逐条点名：对所有文件生效）")
        m_lab.setProperty("role", "field")
        root.addWidget(m_lab)
        m_row = QtWidgets.QHBoxLayout()
        m_row.setSpacing(6)
        self.manual_term_input = Input("对象（人名 / 单位 / 地址 / 号码）")
        m_row.addWidget(self.manual_term_input, 2)
        self.manual_action_select = Select(
            [manual_rules.ACTION_LABELS[a] for a in ("",) + manual_rules.ACTIONS])
        self.manual_action_select.currentIndexChanged.connect(self._sync_manual_repl)
        m_row.addWidget(self.manual_action_select, 1)
        self.manual_repl_input = Input("替换词（仅「换成我写的字」）")
        self.manual_repl_input.setEnabled(False)
        m_row.addWidget(self.manual_repl_input, 1)
        root.addLayout(m_row)
        m_btns = QtWidgets.QHBoxLayout()
        m_btns.setSpacing(6)
        self.manual_add_btn = AppButton("加入清单", variant="ghost", size="small")
        self.manual_add_btn.clicked.connect(self.add_manual_from_input)
        m_btns.addWidget(self.manual_add_btn)
        self.manual_remove_btn = AppButton("移除选中", variant="ghost", size="small")
        self.manual_remove_btn.clicked.connect(self.remove_selected_manual)
        m_btns.addWidget(self.manual_remove_btn)
        m_btns.addStretch(1)
        m_hint = QtWidgets.QLabel("「自动处理」= 从清单移除；其余动作弹窗确认后立即重算预览。")
        m_hint.setProperty("role", "muted")
        m_btns.addWidget(m_hint)
        root.addLayout(m_btns)
        self.manual_list = QtWidgets.QListWidget()
        self.manual_list.setMaximumHeight(110)
        root.addWidget(self.manual_list)
        m_tip = QtWidgets.QLabel(
            "提示：在预览窗/预览区右键疑似条或对照行，也能直接设为保留/隐去/自定义代号。")
        m_tip.setProperty("role", "muted")
        m_tip.setWordWrap(True)
        root.addWidget(m_tip)

    def _build_footer(self, outer: QtWidgets.QVBoxLayout, scroll: QtWidgets.QScrollArea) -> None:
        # ---- 底部（固定在滚动区外）
        outer.addWidget(scroll, 1)
        foot_wrap = QtWidgets.QWidget()
        fw = QtWidgets.QVBoxLayout(foot_wrap)
        fw.setContentsMargins(18, 8, 18, 12)
        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.cancel_btn = AppButton("取消", variant="ghost", size="small")
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)
        self.apply_btn = AppButton("应用", variant="primary", size="small")
        self.apply_btn.clicked.connect(self.apply)
        foot.addWidget(self.apply_btn)
        fw.addLayout(foot)
        outer.addWidget(foot_wrap)


    # ------------------------------------------------------------ 模式 / 规则
    def current_level(self) -> str:
        idx = self.level_select.currentIndex()
        return app_desens.LEVELS[idx] if 0 <= idx < len(app_desens.LEVELS) else "soft"

    def set_level(self, level: str) -> None:
        if level in app_desens.LEVELS:
            self.level_select.setCurrentIndex(app_desens.LEVELS.index(level))

    def _on_level_changed(self, _idx: int) -> None:
        lv = self.current_level()
        self.level_hint.setText(app_desens.LEVEL_HINTS.get(lv, ""))
        self._sync_rules_for_level(lv)

    def _sync_rules_for_level(self, level: str) -> None:
        st = app_desens.rule_state(level, self.rule_levels)
        for rid, cb in self.rule_checks.items():
            info = st.get(rid, {"enabled": True, "interactive": True})
            cb.blockSignals(True)
            cb.setChecked(bool(info["enabled"]))
            cb.setEnabled(bool(info["interactive"]))
            cb.blockSignals(False)
            self._enables[rid] = bool(info["enabled"])

    def _restore_saved_enables(self) -> None:
        """把上次保存的逐条规则开关回填到「可交互」的勾选框上。

        打开编辑窗要看到上次保存的勾选状态（第二轮审查 P1-5：只用档位默认值
        覆盖，重开再点「应用」就静默恢复默认）。切档仍走档位默认（_on_level_changed），
        只有「直接打开编辑窗」才回填；不可交互（灰掉）的条目保持档位默认。
        """
        if not self._saved_enables:
            return
        st = app_desens.rule_state(self.current_level(), self.rule_levels)
        for rid, cb in self.rule_checks.items():
            info = st.get(rid, {"enabled": True, "interactive": True})
            if not info.get("interactive", True):
                continue
            if rid in self._saved_enables:
                cb.blockSignals(True)
                cb.setChecked(bool(self._saved_enables[rid]))
                cb.blockSignals(False)
                self._enables[rid] = bool(self._saved_enables[rid])

    # ------------------------------------------------------------ 自定义词
    def _render_terms(self) -> None:
        self.term_list.clear()
        for term in self._terms:
            self.term_list.addItem(term)

    def add_term(self, term: str) -> bool:
        term = (term or "").strip()
        if not term or term in self._terms:
            return False
        self._terms.append(term)
        self._render_terms()
        return True

    def add_term_from_input(self) -> None:
        if self.add_term(self.term_input.text()):
            self.term_input.clear()

    def remove_selected_term(self) -> None:
        row = self.term_list.currentRow()
        if 0 <= row < len(self._terms):
            del self._terms[row]
            self._render_terms()

    # ------------------------------------------------------------ 手工清单
    def _selected_manual_action(self) -> str:
        idx = self.manual_action_select.currentIndex()
        actions = ("",) + manual_rules.ACTIONS
        return actions[idx] if 0 <= idx < len(actions) else ""

    def _sync_manual_repl(self, *_a) -> None:
        on = self._selected_manual_action() == "as"
        self.manual_repl_input.setEnabled(on)

    def _render_manual(self) -> None:
        self.manual_list.clear()
        for item in self._manual:
            action = item.get("action", "keep")
            label = manual_rules.action_label(action)
            if action == "as":
                label += "「%s」" % item.get("repl", "")
            it = QtWidgets.QListWidgetItem("%s → %s" % (item.get("term", ""), label))
            it.setData(QtCore.Qt.UserRole, dict(item))
            self.manual_list.addItem(it)

    def add_manual(self, term: str, action: str, repl: str = "") -> bool:
        term = (term or "").strip()
        if not term:
            return False
        self._manual = manual_rules.upsert_rule(self._manual, term, action, repl)
        self._render_manual()
        return True

    def add_manual_from_input(self) -> None:
        term = self.manual_term_input.text().strip()
        if not term:
            return
        action = self._selected_manual_action()
        repl = self.manual_repl_input.text().strip()
        if self.add_manual(term, action, repl):
            self.manual_term_input.clear()
            self.manual_repl_input.clear()

    def remove_selected_manual(self) -> None:
        row = self.manual_list.currentRow()
        if 0 <= row < len(self._manual):
            term = self._manual[row].get("term", "")
            self._manual = manual_rules.upsert_rule(self._manual, term, "")
            self._render_manual()

    # ------------------------------------------------------------ 结果
    def collect_state(self) -> Dict[str, Any]:
        enable: Dict[str, bool] = {}
        for rid, cb in self.rule_checks.items():
            enable[rid] = bool(cb.isChecked())
        return {
            "level": self.current_level(),
            "enable": enable,
            "judicial": bool(self.judicial_cb.isChecked()),
            "gov": bool(self.gov_cb.isChecked()),
            "terms": list(self._terms),
            "keep": [dict(m) for m in self._manual],
            "model": bool(self.model_cb.isChecked()),
        }

    def apply(self) -> None:
        state = self.collect_state()
        self.result_state = state
        if callable(self._on_apply):
            self._on_apply(copy.deepcopy(state))
        self.accept()


# ====================================================================== 输出目录
class OutputDirDialog(QtWidgets.QDialog):
    """输出目录设置（旧 Tk ``on_output_dir_setting``）。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], *,
                 core_module: Any = None) -> None:
        super().__init__(parent)
        if core_module is None:
            import mineru_core as core_module  # type: ignore[no-redef]
        self._core = core_module
        self.result_dir: Optional[str] = None
        self.setObjectName("ModalDialog")
        self.setWindowTitle("输出目录设置")
        self.setModal(True)
        self.resize(600, 300)
        self.setMinimumWidth(520)

        cur = ""
        try:
            cur = str(self._core.custom_output_dir() or "")
        except Exception:  # 兜底：异常降级，继续后续流程
            cur = ""

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)
        title = QtWidgets.QLabel("输出目录")
        title.setProperty("role", "h2")
        root.addWidget(title)
        desc = QtWidgets.QLabel(
            "不设置（默认）：每个文件的产物写到「原文件所在目录\\output\\」；\n"
            "设成固定目录：解析 / 脱敏 / 打码的产物统一写到那个目录。")
        desc.setProperty("role", "muted")
        desc.setWordWrap(True)
        root.addWidget(desc)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        lab = QtWidgets.QLabel("方式")
        lab.setProperty("role", "field")
        row.addWidget(lab)
        self.mode_select = Select(["跟随原文件（默认）", "固定目录"])
        self.mode_select.setCurrentIndex(1 if cur else 0)
        self.mode_select.currentIndexChanged.connect(self._sync_mode)
        row.addWidget(self.mode_select, 1)
        root.addLayout(row)

        prow = QtWidgets.QHBoxLayout()
        prow.setSpacing(6)
        self.path_input = Input("固定输出目录路径", cur)
        prow.addWidget(self.path_input, 1)
        self.browse_btn = AppButton("浏览…", variant="ghost", size="small")
        self.browse_btn.clicked.connect(self._browse)
        prow.addWidget(self.browse_btn)
        root.addLayout(prow)

        self.msg_label = QtWidgets.QLabel("")
        self.msg_label.setWordWrap(True)
        self.msg_label.setProperty("role", "secondary")
        root.addWidget(self.msg_label)
        root.addStretch(1)

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        self.cancel_btn = AppButton("取消", variant="ghost", size="small")
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)
        self.save_btn = AppButton("保存", variant="primary", size="small")
        self.save_btn.clicked.connect(self.save)
        foot.addWidget(self.save_btn)
        root.addLayout(foot)
        self._sync_mode()

    def _sync_mode(self, *_a) -> None:
        custom = self.mode_select.currentIndex() == 1
        self.path_input.setEnabled(custom)
        self.browse_btn.setEnabled(custom)

    def _browse(self) -> None:
        d = QtWidgets.QFileDialog.getExistingDirectory(
            self, "选择输出目录", self.path_input.text().strip() or "")
        if d:
            self.mode_select.setCurrentIndex(1)
            self.path_input.setText(d)

    def save(self) -> None:
        if self.mode_select.currentIndex() == 1:
            p = self.path_input.text().strip()
            if not p:
                self.msg_label.setStyleSheet("color:%s;" % theme.active_tokens()["DANGER"])
                self.msg_label.setText("固定目录不能为空：填一个路径，或选回「跟随原文件」。")
                return
        else:
            p = ""
        try:
            ok = bool(self._core.set_custom_output_dir(p))
        except Exception:  # 兜底：保存/写入失败不阻断主流程
            ok = False
        if not ok:
            self.msg_label.setStyleSheet("color:%s;" % theme.active_tokens()["DANGER"])
            self.msg_label.setText("写入设置失败，请检查目录权限后重试。")
            return
        self.result_dir = p
        self.accept()


# ====================================================================== 隐私与缓存
class PrivacyDialog(QtWidgets.QDialog):
    """隐私与缓存（旧 Tk ``on_privacy_settings``）：DPAPI 开关 + 页面缓存清理。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget],
                 roots_fn: Optional[Callable[[], List[str]]] = None, *,
                 secure_module: Any = None, cache_module: Any = None) -> None:
        super().__init__(parent)
        if secure_module is None:
            import secure_store as secure_module  # type: ignore[no-redef]
        if cache_module is None:
            import page_cache as cache_module  # type: ignore[no-redef]
        self._secure = secure_module
        self._cache = cache_module
        self._roots_fn = roots_fn or (lambda: [])
        self.last_message = ""
        self.setObjectName("ModalDialog")
        self.setWindowTitle("隐私与缓存")
        self.setModal(True)
        self.resize(640, 560)
        self.setMinimumWidth(560)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)

        title = QtWidgets.QLabel("隐私与缓存")
        title.setProperty("role", "h2")
        root.addWidget(title)

        p_title = QtWidgets.QLabel("敏感产物保护")
        p_title.setProperty("role", "h3")
        root.addWidget(p_title)
        p_desc = QtWidgets.QLabel(
            "加密范围：案件级实体映射.json、OCR校阅记录/报告（含导出副本）、"
            "操作记录.jsonl、复核试验记录、DeTars 候选与断点（.detars.json / .part.jsonl / .progress）。\n"
            "用 Windows DPAPI 按当前账户加密：文件被拷到别的电脑或别的账户解不开，"
            "挡住误拷 U 盘与网盘同步。\n"
            "老明文文件仍可正常读取，下次保存自动转为密文。"
            "同账户下运行的程序和已打开的界面不受此保护。\n"
            "手工清单 user_keep.txt 默认保持明文（可手改/可迁移），如需加密可在下方单独勾选。")
        p_desc.setProperty("role", "muted")
        p_desc.setWordWrap(True)
        root.addWidget(p_desc)

        avail = bool(self._secure.dpapi_available())
        cur_on = bool(self._secure.is_enabled())
        self.dpapi_check = CheckBox(
            "加密保存敏感产物（DPAPI · 仅当前 Windows 账户可读）", cur_on)
        self.dpapi_check.setEnabled(avail)
        self.dpapi_check.clicked.connect(self._on_dpapi_clicked)
        root.addWidget(self.dpapi_check)
        self.state_label = QtWidgets.QLabel("")
        self.state_label.setWordWrap(True)
        root.addWidget(self.state_label)

        cur_uk = False
        try:
            if hasattr(self._secure, "is_user_keep_encrypted"):
                cur_uk = bool(self._secure.is_user_keep_encrypted())
        except Exception:  # 兜底：异常降级，继续后续流程
            cur_uk = False
        self._uk_supported = hasattr(self._secure, "set_user_keep_encrypted")
        self.user_keep_check = CheckBox(
            "同时加密手工清单 user_keep.txt（默认关闭；开启后记事本不能直接改，"
            "换电脑/账户解不开）", cur_uk)
        self.user_keep_check.setEnabled(avail and self._uk_supported)
        self.user_keep_check.clicked.connect(self._on_user_keep_clicked)
        root.addWidget(self.user_keep_check)
        self.user_keep_state = QtWidgets.QLabel("")
        self.user_keep_state.setProperty("role", "muted")
        self.user_keep_state.setWordWrap(True)
        root.addWidget(self.user_keep_state)

        root.addWidget(Divider())

        c_title = QtWidgets.QLabel("页面缓存（OCR 校阅原页图 / 速查）")
        c_title.setProperty("role", "h3")
        root.addWidget(c_title)
        c_desc = QtWidgets.QLabel(
            "校阅时渲染的原页图缓存在各文书目录的 校阅\\<文书>\\页面缓存\\ 下（不逐张加密）。\n"
            "清理只删缓存文件，不影响校阅记录；下次看图自动重新渲染。")
        c_desc.setProperty("role", "muted")
        c_desc.setWordWrap(True)
        root.addWidget(c_desc)
        self.cache_label = QtWidgets.QLabel("")
        self.cache_label.setProperty("role", "secondary")
        self.cache_label.setWordWrap(True)
        root.addWidget(self.cache_label)

        crow = QtWidgets.QHBoxLayout()
        crow.setSpacing(6)
        self.clean_expired_btn = AppButton(
            "清理 %d 天前" % int(getattr(self._cache, "DEFAULT_DAYS", 7)),
            variant="soft", size="small")
        self.clean_expired_btn.clicked.connect(self.clean_expired)
        crow.addWidget(self.clean_expired_btn)
        self.clean_all_btn = AppButton("全部清理…", variant="ghost", size="small")
        self.clean_all_btn.clicked.connect(self.clean_all)
        crow.addWidget(self.clean_all_btn)
        self.refresh_btn = AppButton("刷新", variant="ghost", size="small")
        self.refresh_btn.clicked.connect(lambda: self.refresh_cache())
        crow.addWidget(self.refresh_btn)
        crow.addStretch(1)
        root.addLayout(crow)

        mrow = QtWidgets.QHBoxLayout()
        mrow.setSpacing(6)
        self.migrate_btn = AppButton("加密历史明文…", variant="ghost", size="small")
        self.migrate_btn.clicked.connect(self.migrate_plaintext)
        mrow.addWidget(self.migrate_btn)
        mrow.addStretch(1)
        root.addLayout(mrow)
        self.msg_label = QtWidgets.QLabel("")
        self.msg_label.setProperty("role", "muted")
        self.msg_label.setWordWrap(True)
        root.addWidget(self.msg_label)
        root.addStretch(1)

        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        self.close_btn = AppButton("关闭", variant="primary", size="small")
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

        self._refresh_dpapi_state()
        self._refresh_user_keep_state()
        self.refresh_cache()

    # ------------------------------------------------------------ DPAPI
    def _refresh_user_keep_state(self, msg: Optional[str] = None) -> None:
        t = theme.active_tokens()
        if not self._secure.dpapi_available() or not self._uk_supported:
            self.user_keep_state.setStyleSheet("color:%s;" % t["WARN"])
            self.user_keep_state.setText(
                "当前系统不支持 DPAPI（仅 Windows 可用），手工清单只能按明文保存。")
            return
        try:
            on = bool(self._secure.is_user_keep_encrypted())
        except Exception:  # 兜底：刷新/绘制失败不阻断响应
            on = False
        if msg:
            self.user_keep_state.setStyleSheet(
                "color:%s;" % (t["SUCCESS"] if on else t["MUTED"]))
            self.user_keep_state.setText(msg)
        elif on:
            self.user_keep_state.setStyleSheet("color:%s;" % t["SUCCESS"])
            self.user_keep_state.setText(
                "当前：已开启（user_keep.txt 以 DPAPI 密文保存；记事本不能直接改，换电脑/账户解不开）")
        else:
            self.user_keep_state.setStyleSheet("color:%s;" % t["MUTED"])
            self.user_keep_state.setText(
                "当前：未加密（默认；可直接用记事本改；含人名/单位时请勿随程序目录一起发给别人）")

    def _on_user_keep_clicked(self, _checked: bool = False) -> None:
        if not self._secure.dpapi_available() or not self._uk_supported:
            return
        want = bool(self.user_keep_check.isChecked())
        ok = False
        try:
            ok = bool(self._secure.set_user_keep_encrypted(want))
        except Exception:  # 兜底：异常降级，继续后续流程
            ok = False
        if ok:
            # 已有文件立即原地转换（缺文件视为成功）；失败回退开关，避免半开状态
            try:
                ok = bool(manual_rules.convert_storage(want))
            except Exception:  # 兜底：异常降级，继续后续流程
                ok = False
            if not ok:
                try:
                    self._secure.set_user_keep_encrypted(not want)
                except Exception:  # 兜底：非关键失败忽略
                    pass
        if not ok:
            self.user_keep_check.blockSignals(True)
            self.user_keep_check.setChecked(not want)
            self.user_keep_check.blockSignals(False)
            self._refresh_user_keep_state("保存设置失败：请检查文件是否被占用/权限是否足够。")
            return
        if want:
            self._refresh_user_keep_state(
                "已开启：user_keep.txt 改为 DPAPI 密文保存（记事本不能直接改；换电脑/账户解不开）。")
        else:
            self._refresh_user_keep_state("已关闭：user_keep.txt 已恢复明文保存（可用记事本直接改）。")
        self.last_message = "手工清单加密：" + ("已开启（DPAPI）" if want else "已关闭（明文）")
        self.msg_label.setText(self.last_message)
    def _refresh_dpapi_state(self, msg: Optional[str] = None) -> None:
        t = theme.active_tokens()
        if not self._secure.dpapi_available():
            self.state_label.setStyleSheet("color:%s;" % t["WARN"])
            self.state_label.setText(
                "当前系统不支持 DPAPI（仅 Windows 可用），敏感产物只能按明文保存。")
            return
        on = bool(self._secure.is_enabled())
        if msg:
            self.state_label.setStyleSheet("color:%s;" % (t["SUCCESS"] if on else t["WARN"]))
            self.state_label.setText(msg)
        elif on:
            self.state_label.setStyleSheet("color:%s;" % t["SUCCESS"])
            self.state_label.setText(
                "当前：已开启（新写入的敏感产物为密文；旧明文文件仍可读，下次保存自动转密文）")
        else:
            self.state_label.setStyleSheet("color:%s;" % t["WARN"])
            self.state_label.setText("当前：已关闭（敏感产物按明文保存）")

    def _on_dpapi_clicked(self, _checked: bool = False) -> None:
        if not self._secure.dpapi_available():
            return
        want = bool(self.dpapi_check.isChecked())
        try:
            ok = bool(self._secure.set_enabled(want))
        except Exception:  # 兜底：异常降级，继续后续流程
            ok = False
        if not ok:
            self.dpapi_check.blockSignals(True)
            self.dpapi_check.setChecked(not want)
            self.dpapi_check.blockSignals(False)
            self._refresh_dpapi_state("保存设置失败：请检查目录权限后重试。")
            return
        if want:
            self._refresh_dpapi_state(
                "已开启：新写入的敏感产物用 DPAPI 加密；旧明文文件仍可读，下次保存自动转密文。")
        else:
            self._refresh_dpapi_state("已关闭：之后写入的敏感产物按明文保存。")
        self.last_message = "敏感产物保护：" + ("已开启（DPAPI）" if want else "已关闭（明文）")
        self.msg_label.setText(self.last_message)

    # ------------------------------------------------------------ 页面缓存
    def cache_dirs(self) -> List[str]:
        try:
            return list(self._cache.find_cache_dirs(self._roots_fn()))
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return []

    def refresh_cache(self, msg: Optional[str] = None) -> Dict[str, Any]:
        dirs = self.cache_dirs()
        st = self._cache.cache_stats(dirs)
        text = "已知案件目录下：%d 个缓存目录 · %d 个文件 · %s" % (
            st.get("dirs", 0), st.get("files", 0),
            self._cache.human_size(st.get("bytes", 0)))
        if msg:
            text += "\n" + msg
        self.cache_label.setText(text)
        return st

    def clean_expired(self) -> Optional[Dict[str, Any]]:
        dirs = self.cache_dirs()
        st = self._cache.cache_stats(dirs)
        if not st.get("files"):
            self.refresh_cache("没有可清理的缓存文件。")
            return None
        days = int(getattr(self._cache, "DEFAULT_DAYS", 7))
        res = self._cache.clean(dirs, days=days)
        msg = "本次清理 %d 个文件，释放 %s（保留 %d 个）" % (
            res.get("removed", 0), self._cache.human_size(res.get("freed", 0)),
            res.get("kept", 0))
        self.refresh_cache(msg)
        self.last_message = "页面缓存清理：" + msg
        self.msg_label.setText(self.last_message)
        return res

    def clean_all(self) -> Optional[Dict[str, Any]]:
        dirs = self.cache_dirs()
        st = self._cache.cache_stats(dirs)
        if not st.get("files"):
            self.refresh_cache("没有可清理的缓存文件。")
            return None
        ok = ModalDialog.confirm(
            self, "清理全部页面缓存",
            "将删除 %d 个缓存文件（%s），下次看图会重新渲染。继续？" % (
                st.get("files", 0), self._cache.human_size(st.get("bytes", 0))),
            ok_text="全部清理", danger=True)
        if not ok:
            return None
        res = self._cache.clean(dirs, delete_all=True)
        msg = "本次清理 %d 个文件，释放 %s（保留 %d 个）" % (
            res.get("removed", 0), self._cache.human_size(res.get("freed", 0)),
            res.get("kept", 0))
        self.refresh_cache(msg)
        self.last_message = "页面缓存清理：" + msg
        self.msg_label.setText(self.last_message)
        return res

    def migrate_plaintext(self) -> None:
        ok = ModalDialog.confirm(
            self, "加密历史明文敏感产物",
            "将在 程序目录/home/当前案件目录 中查找仍是明文的敏感产物"
            "（映射、校阅记录、操作记录、状态文件、DeTars 候选/断点等），原地转为 DPAPI 密文"
            "（仅当前 Windows 账户可读），并校验解密一致。\n\n是否继续？",
            ok_text="继续加密", danger=True)
        if not ok:
            return
        try:
            from tools import secure_migrate  # type: ignore
            import paths
            roots = [paths.root_dir(), paths.home_dir()] + self.cache_dirs()
            res = secure_migrate.migrate_plaintext(roots)
            msg = "历史明文加密：扫描 %d 个，转密文 %d 个，已是密文 %d 个，错误 %d 个" % (
                res.get("scanned", 0), res.get("encrypted", 0),
                res.get("already", 0), res.get("errors", 0))
            self.last_message = msg
            self.msg_label.setText(msg)
            self.msg_label.setStyleSheet("color:%s;" % theme.active_tokens()[
                "SUCCESS" if not res.get("errors") else "DANGER"])
        except (ImportError, OSError) as exc:  # 兜底：异常降级，继续后续流程
            self.msg_label.setStyleSheet("color:%s;" % theme.active_tokens()["DANGER"])
            self.msg_label.setText("加密失败：%r" % (exc,))


# ====================================================================== 快捷键帮助
class ShortcutsDialog(QtWidgets.QDialog):
    """快捷键与操作提示（F1 / Ctrl+/）。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget],
                 entries: Optional[Sequence[Sequence[str]]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle("快捷键帮助")
        self.setModal(True)
        self.resize(620, 580)
        self.setMinimumSize(520, 440)
        t = theme.active_tokens()
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)
        head = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("快捷键与操作提示")
        title.setProperty("role", "h2")
        head.addWidget(title)
        head.addStretch(1)
        tip = QtWidgets.QLabel("Esc 关闭")
        tip.setProperty("role", "muted")
        head.addWidget(tip)
        root.addLayout(head)
        root.addWidget(Divider())

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        body = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(body)
        col.setContentsMargins(2, 4, 2, 4)
        col.setSpacing(4)
        self.entries = [tuple(e) for e in (entries or QT_SHORTCUTS)]
        last_group = None
        for group, keys, desc in self.entries:
            if group != last_group:
                gl = QtWidgets.QLabel(group)
                gl.setStyleSheet("color:%s;font-weight:600;margin-top:6px;" % t["ACCENT"])
                col.addWidget(gl)
                last_group = group
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(10)
            kl = QtWidgets.QLabel(keys)
            kl.setMinimumWidth(132)
            kl.setStyleSheet(
                "background:%s;color:%s;border-radius:4px;padding:2px 6px;"
                "font-family:'%s';font-size:11px;font-weight:600;" % (
                    t["ACCENT_SOFT"], t["ACCENT"], theme.MONO_FAMILY))
            row.addWidget(kl)
            dl = QtWidgets.QLabel(desc)
            dl.setWordWrap(True)
            dl.setProperty("role", "secondary")
            row.addWidget(dl, 1)
            col.addLayout(row)
        col.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        self.close_btn = AppButton("知道了", variant="primary", size="small")
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)


# ====================================================================== 关于
class AboutDialog(QtWidgets.QDialog):
    """关于卷见（可滚动完整版）。"""

    def __init__(self, parent: Optional[QtWidgets.QWidget], *,
                 version: str = "", home_dir: str = "", out_dir: str = "") -> None:
        super().__init__(parent)
        if not version:
            import version as _ver
            version = str(getattr(_ver, "__version__", ""))
        self.setObjectName("ModalDialog")
        self.setWindowTitle("关于卷见")
        self.setModal(True)
        self.resize(620, 600)
        self.setMinimumSize(520, 440)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)
        self.text_view = QtWidgets.QTextBrowser()
        self.text_view.setOpenExternalLinks(False)
        self.text_view.setOpenLinks(False)
        self.text_view.anchorClicked.connect(self._open_link)
        self.text_view.setHtml(self._build_html(version, home_dir, out_dir))
        root.addWidget(self.text_view, 1)
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        self.close_btn = AppButton("关闭", variant="primary", size="small")
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

    @staticmethod
    def _open_link(url: Any) -> None:
        """只放行 http/https 外链（作者主页 / 仓库 / 问题反馈）。"""
        try:
            text = url.toString() if hasattr(url, "toString") else str(url)
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            return
        if str(text).startswith(("https://", "http://")):
            import webbrowser
            try:
                webbrowser.open(str(text))
            except Exception:  # 兜底：非关键失败忽略
                pass

    @staticmethod
    def _build_html(version: str, home_dir: str, out_dir: str) -> str:
        import version as _ver
        author = str(getattr(_ver, "AUTHOR", "张清斌律师（Benlogos）"))
        repo = str(getattr(_ver, "REPO_URL", "https://github.com/Benlogos/juanjian"))
        out_dir = out_dir or "跟随原文件（原文件所在目录\\output\\）"
        return (
            "<h2>卷见（JuanJian）</h2>"
            "<p>本地卷宗解析、校阅与脱敏工具箱 —— 数据和模型都不离开本机。</p>"
            "<p><b>作者</b>：%s<br>"
            "<b>项目主页 / 问题反馈</b>：<a href=\"%s\">%s</a></p>"
            "<p><b>版本</b>：%s　<b>许可</b>：Apache-2.0</p>"
            "<p><b>Qt 主窗</b>：今日书案 · 文档解析 · 信息脱敏 · 操作记录；"
            "OCR 校阅台 / 主体复核台 / 卷宗速查 / PDF 打码入口均已接入。</p>"
            "<p><b>数据目录</b>：%s<br><b>输出目录</b>：%s</p>"
            "<hr>"
            "<p><b>本地与隐私</b>：解析使用本机 MinerU 引擎；脱敏与打码在本机完成；"
            "案件级映射、校阅记录、操作记录等敏感产物默认用 Windows DPAPI "
            "按当前账户加密保存（可在「隐私与缓存…」里调整）。</p>"
            "<p><b>外发前请注意</b>：仅自检通过的脱敏稿 / 打码件才适合外发；"
            "标注稿、映射表与明文导出记录都包含原文，切勿外发。</p>"
            "<hr>"
            "<p><b>第三方组件与许可</b>：见程序目录的 THIRD_PARTY_NOTICES.md 与 "
            "licenses/。Qt / PySide6 采用 LGPL-3.0（动态链接，可替换库）。</p>"
            "<p><b>界面说明</b>：当前为 Qt 界面；旧 Tk 界面已退役，不再提供回退入口。"
            "如启动失败请查看 home/logs/boot_error.log。</p>"
            % (_html_escape(author), _html_escape(repo), _html_escape(repo),
               _html_escape(version), _html_escape(home_dir or "—"), _html_escape(out_dir)))


def _html_escape(text: Any) -> str:
    import html
    return html.escape(str(text or ""))


class GuideDialog(QtWidgets.QDialog):
    """操作指南：按功能模块介绍主要操作（右上角菜单「操作指南」/ 命令面板打开）。"""

    #: HTML 正文（纯静态文本，不含外链）
    SECTIONS = (
        ("一、整体流程", (
            "今日书案看进度 →「文档解析」把 PDF/图片识别成文字稿 →「信息脱敏」预览并导出。"
            "需要细修时：OCR 校阅台（改 OCR 错字）→ 主体复核台（合并/拆分同一主体）→"
            " PDF 打码（原件影像遮盖）→ 卷宗速查（按原话搜卷宗、看原页）。",
            "任何导出件外发前先看自检结论：只有「自检通过」且写明可外发的脱敏稿 / 打码件才适合外发；"
            "标注稿、映射表、含原文的清单都只限本机保存。",
        )),
        ("二、文档解析", (
            "① 点「添加文件」或把 PDF / 图片拖进窗口；② 选档位：「基础」适合清晰印刷体、速度快，"
            "「精细」慢一些、版面复杂时更稳；③ 点「开始解析」，列表里会显示进度；点「取消解析」"
            "会终止当前文件并跳过剩余队列。",
            "解析依赖本机 MinerU 引擎：首页引擎卡或右上角「菜单」里可启动 / 停止 / 重启引擎。"
            "解析完成的稿子会自动出现在今日书案的「最近文书」里，可直接拿去脱敏。",
        )),
        ("三、信息脱敏", (
            "① 选好 md 文件 → ② 选模式：「标准」日常用，「最严」多脱邮编等弱特征，「轻度」只脱号码，"
            "「仅主体」只换姓名/单位/地址，「仅标注」只加粗不改字，「自定义」自己勾规则；"
            "③ 点「预览」看改动（只在内存里，不落盘）；④ 「逐条点名…」可对某一条单独设"
            "「保留 / 自动脱敏 / 换代号 / 隐去 / 自定义替换」；⑤ 确认后点「开始脱敏」。",
            "说明文件顶部会写清这次自检的适用范围：仅主体 / 轻度 / 自定义这类没有覆盖全部类型的，"
            "会明确提示「仅限当前范围，不可直接对外提供」；要对外请用标准或最严档重跑一份。",
        )),
        ("四、OCR 校阅台", (
            "左侧是异常 / 校阅记录 / 抽查清单；中间上方是原页（可缩放，红框标出当前位置）；"
            "右侧是连续阅读区。正文直接点进去改字，翻页 / 保存时自动提交（Ctrl+S 保存本页）。",
            "表格双击单元格编辑：Enter 提交并下移、Esc 取消、Tab 跳到相邻列。"
            "工具栏可「接受当前项（Ctrl+Enter）」「接受本页」「无法辨认」「撤销当前项」；"
            "「随机抽查」的统计会写进导出报告。",
            "导出前会二次确认并提示还有多少条待校阅异常；导出产生校正稿与校阅报告。",
        )),
        ("五、主体复核台", (
            "打开后先看左侧「待确认候选」，右侧是 A/B 两个写法及出现证据。"
            "常用动作：合并为 A / 合并为 B（选主写法）、其他名称…（自定义确认名）、"
            "保留冲突（拆成两个主体）、核验证件并确认同一主体。",
            "「裁剪前缀 / 只留真正主体」用于「某某入住 / 某时到达」这类误识别前文："
            "在 A、B 各填保留写法（须是原写法里的连续片段、至少 2 个字），可同时勾选合并；"
            "合并的主写法支持 2–40 个字符（汉字、字母数字、括号、间隔点等）。",
            "列表里可按住 Ctrl/Shift 多选后「批量保留为不同主体」；详情里点带下划线的出现位置"
            "可只改派这一次。导出走「导出复核结果」：未通过自检默认阻断，确认后才能强制导出到"
            "「待复核导出」目录，文件名与清单都会标【未通过自检】。",
        )),
        ("六、PDF 打码", (
            "选一份 PDF → 先列出会打的候选 → 选中某行可设为「保留不动（不打码）」→ "
            "点「按这个打码」生成打码件并自检。有文字层的 PDF 逐字定位；扫描件需先在"
            "「文档解析」跑完整本解析，再按 OCR 行框定位。",
            "自检结论必须通过（文字层已清空、遮挡块落全）才可外发；斜排浅灰水印优先擦除墨迹，"
            "擦不掉会自动回退黑块遮盖。",
        )),
        ("七、卷宗速查", (
            "打开案卷文件夹（或把 PDF 拖进来）→ 首次自动入库 → 在左上角搜原话 / 人名 / 金额；"
            "可按卷、类型、排序筛选，页码语法如「付款期限 p:3-5」。",
            "三栏（检索 | 摘录 | 原页）之间的分隔条都可以拖，比例会记住；双击结果、↑↓ 选结果、"
            "←→ 翻原页、Ctrl+P 弹出对比窗、F3 下一条、Shift+F3 上一条。",
            "右侧原页可缩放 / 适应，也可「在 PDF 阅读器打开本页」。「编辑校正稿」改完点保存会重建本卷"
            "索引；若提示先刷新，点上方「刷新」按磁盘现状重建索引后再进入编辑即可。",
        )),
        ("八、隐私与缓存", (
            "案件级映射、校阅记录、操作记录等敏感产物默认用 Windows DPAPI 加密。"
            "「隐私与缓存…」里可开关加密、清理页面缓存（含只读卷宗的回退缓存）、一键把历史明文转密文。",
            "当前为 Qt 界面；旧 Tk 界面已退役，不再提供回退入口。"
            "如启动失败，请查看 home/logs/boot_error.log 并重装依赖。",
        )),
    )

    def __init__(self, parent: Optional[QtWidgets.QWidget]) -> None:
        super().__init__(parent)
        self.setObjectName("ModalDialog")
        self.setWindowTitle("卷见 · 操作指南")
        self.setModal(True)
        self.resize(760, 640)
        self.setMinimumSize(620, 480)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(8)
        self.text_view = QtWidgets.QTextBrowser()
        self.text_view.setOpenLinks(False)
        self.text_view.setHtml(self._build_html())
        root.addWidget(self.text_view, 1)
        foot = QtWidgets.QHBoxLayout()
        tip = QtWidgets.QLabel("Esc 关闭 · 右上角「菜单」/ 命令面板（Ctrl+K）里搜「指南」可再次打开")
        tip.setProperty("role", "muted")
        foot.addWidget(tip, 1)
        self.close_btn = AppButton("关闭", variant="primary", size="small")
        self.close_btn.clicked.connect(self.accept)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

    @classmethod
    def _build_html(cls) -> str:
        parts = ["<h2>卷见 · 操作指南</h2>",
                 "<p>下面按功能模块列出主要操作；更细的快捷键见「菜单 → 快捷键帮助」（F1）。</p>"]
        for title, paras in cls.SECTIONS:
            parts.append("<h3>%s</h3>" % _html_escape(title))
            for para in paras:
                parts.append("<p style=\"margin:4px 0;line-height:150%%;\">%s</p>"
                             % _html_escape(para))
        return "".join(parts)

    def plain_text(self) -> str:
        return self.text_view.toPlainText()


# ====================================================================== 模型辅助询问
class ModelAssistPromptDialog(ModalDialog):
    """点「预览改动」时问一句：是否开启模型辅助（默认不勾）。

    只负责收集选择，不碰任何业务 / 预览逻辑；返回 ``(确认, 用模型, 不再提示)``。
    """

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, *,
                 eta_text: str = "") -> None:
        super().__init__(parent, title="先用规则快速预览？", message="", width=480)
        msg = ("规则引擎秒出预览，但可能漏掉没有角色词、不在表格里的人名和地址。\n\n"
               "勾选后：先用规则秒出预览，同时后台用 DeTars 模型补扫人名/地址；"
               "跑完自动刷新预览，可随时停止。机构默认不脱，不在模型辅助范围内。")
        if eta_text:
            msg += "\n" + eta_text
        self.message_label.setText(msg)
        self.use_model_cb = CheckBox("开启模型辅助（后台补人名/地址）")
        self.use_model_cb.setChecked(False)
        self.dont_ask_cb = CheckBox("以后不再提示")
        self.body.addWidget(self.use_model_cb)
        self.body.addWidget(self.dont_ask_cb)
        self.prompt_result: Optional[Tuple[bool, bool, bool]] = None
        self.add_action("取消", variant="ghost", callback=self._on_cancel)
        self.add_action("开始预览", variant="primary", callback=self._on_ok)

    def _on_cancel(self) -> None:
        self.prompt_result = (False, False, False)

    def _on_ok(self) -> None:
        self.prompt_result = (True, bool(self.use_model_cb.isChecked()),
                              bool(self.dont_ask_cb.isChecked()))

    def choice(self) -> Tuple[bool, bool, bool]:
        return self.prompt_result or (False, False, False)

    @classmethod
    def ask(cls, parent: Optional[QtWidgets.QWidget], *,
            eta_text: str = "") -> Tuple[bool, bool, bool]:
        dlg = cls(parent, eta_text=eta_text)
        dlg.exec()
        out = dlg.choice()
        dlg.deleteLater()
        return out
