# -*- coding: utf-8 -*-
"""卷见 Qt 主窗（UI 重构 Phase 3/4）：今日书案 / 文档解析 / 信息脱敏 / 操作记录。

- 业务走 juanjian_app 无头服务层（EngineController / run_parse_batch /
  ProgressTracker / desens_service / lifecycle / selfcheck_service）；
- 线程只碰队列，Qt 控件只在主线程由 QTimer 轮询更新；
- 工具窗（OCR 校阅台 / 主体复核台 / 卷宗速查）均为独立 Qt 子进程（`*_qt.py`），
  由本窗通过文件选择 + 子进程拉起并轮询退出状态；PDF 打码为内置 Qt 入口。旧 Tk 入口已退役。
"""
from __future__ import annotations

import datetime as dt
import html as _html
import json
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

import activity_log as oplog
import mineru_core as core
import secure_store
from juanjian_app import config as app_cfg
from juanjian_app import desens_service as app_desens
from juanjian_app import detars_service as app_detars
from juanjian_app import engine_service as app_engine
from juanjian_app import lifecycle as app_lifecycle
from juanjian_app import manual_rules
from juanjian_app import palette_search as app_palette
from juanjian_app import parse_service as app_parse
from juanjian_app import selfcheck_service as app_selfcheck
from juanjian_app import tool_windows as app_tools
from juanjian_app import single_instance as _single
import paths

from . import icons, theme
from .app import APP_ICON, APP_NAME, create_application
from .dialogs import (AboutDialog, GuideDialog, ModelAssistPromptDialog, OutputDirDialog,
                      PrivacyDialog, RuleEditorDialog, ShortcutsDialog)
from .history_view import HistoryView
from .pdf_redact_dialog import PdfRedactDialog
from .preview import (PreviewDialog, alias_rows, apply_preview_formats, cell_text,
                      entity_needles, locate_any, preview_summary, rule_action_label)
from .theme import ThemeManager, app_font, mono_font
from .widgets import (AppButton, Card, CommandPalette, DataTable, Divider,
                      InfoBar, LinearProgress, ModalDialog, Select, Sidebar,
                      StagePipeline, StatusBar, StatusDot, StepList, ToggleSwitch,
                      TopBar)

VIEW_TITLES = {
    "home": "今日书案",
    "parse": "文档解析",
    "desens": "信息脱敏",
    "history": "操作记录",
}
LEVEL_ITEMS = (
    ("soft", "标准（推荐）"),
    ("hard", "轻度（只脱号码）"),
    ("entity", "仅主体（号码保留）"),
    ("mark", "仅标注（不改原文）"),
    ("keep", "最严（含邮编等）"),
    ("manual", "自定义（规则全开）"),
)

TAG_COLORS = {
    "info": "#374151", "dim": "#6B7280", "muted": "#6B7280",
    "ok": "#0B7A5A", "warn": "#B45309", "err": "#C92A2A",
}


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None, *,
                 parse_fn: Optional[Callable[..., Any]] = None,
                 desens_module: Any = None,
                 output_dir: str = "",
                 auto_engine_probe: bool = True,
                 redact_module: Any = None,
                 redact_scan_module: Any = None,
                 manual_rules_path: Optional[str] = None,
                 persist_state: bool = True) -> None:
        super().__init__(parent)
        self.setWindowTitle("%s — 本地卷宗解析、校阅与脱敏" % APP_NAME)
        if os.path.isfile(APP_ICON):
            self.setWindowIcon(QtGui.QIcon(APP_ICON))
        self.resize(1360, 860)
        self.setMinimumSize(1040, 660)
        self.PERSIST_STATE = bool(persist_state)
        self._state_ready = False
        self._state_sig: Optional[str] = None
        self._last_tool: Optional[Dict[str, Any]] = None
        self._text_cache: Dict[Any, str] = {}
        self.setAcceptDrops(True)

        # ---- 状态与队列（与旧 Tk 壳共用同一服务层协议）
        self.files: List[Dict[str, Any]] = []
        self.d_files: List[Dict[str, Any]] = []
        self.parsing = False
        self.desensing = False
        self.busy = False
        self._parse_cancel: Optional[threading.Event] = None
        self._parse_fn = parse_fn
        self._desens_module = desens_module
        self._output_dir_override = output_dir
        self._pv_req_id = 0
        self._pv_target_path = ""
        self._pv_opts_sig = ""
        self._pv_repreview_pending = False
        self._last_preview: Optional[tuple] = None
        self._preview_dialog: Optional[PreviewDialog] = None
        self._alias_located_row = -1
        self._alias_press_prev_row = -1
        self._pdf_redact_dialog: Optional[PdfRedactDialog] = None
        self._last_redact: Optional[Dict[str, Any]] = None
        self._redact_module = redact_module
        self._redact_scan_module = redact_scan_module
        self._parse_t0 = 0.0
        self._parse_hb = 0.0
        self._review_procs: List[Dict[str, Any]] = []
        self._model_proc = None
        self._tray: Optional[QtWidgets.QSystemTrayIcon] = None
        self._tray_menu: Optional[QtWidgets.QMenu] = None
        self._force_quit = False
        self._closing = False
        self._parse_thread: Optional[threading.Thread] = None
        self._shutdown_started = False
        self._shutdown_done = False
        self._shutdown_finished: Optional[threading.Event] = None
        self._shutdown_thread: Optional[threading.Thread] = None
        self._shutdown_timer: Optional[QtCore.QTimer] = None
        self._shutdown_warnings: List[str] = []
        self._view_key = "home"
        self._nav_history: List[str] = ["home"]
        self._nav_pos = 0
        self._shortcuts: Dict[str, Any] = {}
        self._last_menu: Optional[QtWidgets.QMenu] = None
        self._suppress_opts_change = False
        self._engine_q: "queue.Queue[tuple]" = queue.Queue()

        # 脱敏模式 / 规则 / 自定义词（会话内状态；规则编辑窗读写同一份）
        self._rule_meta = self._load_rule_meta()
        self._rule_levels: Dict[str, str] = {r["id"]: r["level"] for r in self._rule_meta}
        self.d_level = "soft"
        self.d_rule_enable: Dict[str, bool] = app_desens.default_rule_enables(
            self.d_level, self._rule_levels)
        self.d_judicial = False
        self.d_gov = False
        self.d_terms: List[str] = []
        self.d_model = False
        self._manual_path = manual_rules_path or manual_rules.default_path()
        self.d_keep: List[Dict[str, str]] = manual_rules.load_rules(self._manual_path)
        self._model_proc: Any = None
        self._model_path = ""
        self._model_progress = 0
        self._model_message = ""
        self._model_ok = False
        self._model_q: "queue.Queue[tuple]" = queue.Queue()
        self._model_asked: "set[str]" = set()

        self.log_q: "queue.Queue[tuple]" = queue.Queue()
        self.state_q: "queue.Queue[dict]" = queue.Queue()
        self.parse_q: "queue.Queue[tuple]" = queue.Queue()
        self.prog_q: "queue.Queue[tuple]" = queue.Queue()
        self.desens_q: "queue.Queue[tuple]" = queue.Queue()
        self._selfcheck_gen = 0

        self._cfg = app_cfg.load_gui_config()
        self._apply_saved_window_size()
        self._engine = app_engine.EngineController(
            probe_fn=lambda detail: core.state(detail=detail), state_q=self.state_q)
        self._prog = app_parse.ProgressTracker()

        self._build_ui()
        self._connect_events()
        self._apply_theme_icons()
        self._refresh_views()
        self._restore_state()
        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(120)
        self._engine_timer = QtCore.QTimer(self)
        self._engine_timer.timeout.connect(self._engine_tick)
        self._engine_timer.start(3000)
        if auto_engine_probe:
            QtCore.QTimer.singleShot(30, self._engine_tick)
        self._log("卷见已启动（Qt 主窗 · 本地离线运行）", "dim")

    @staticmethod
    def _load_rule_meta() -> List[Dict[str, str]]:
        """规则 id / 显示名 / 档位（来自 desensitize_core.RULES；失败时退化为空）。"""
        try:
            import desensitize_core
            return [{"id": str(r.get("id")), "name": str(r.get("name") or r.get("id")),
                     "level": str(r.get("level") or "hard")}
                    for r in desensitize_core.RULES]
        except Exception:
            return []

    # ============================================================ 工作现场 / 窗口尺寸
    @staticmethod
    def _state_path() -> str:
        return os.path.join(paths.home_dir(), "workbench_state.json")

    def _apply_saved_window_size(self) -> None:
        """恢复上次窗口尺寸（夹在最小尺寸与屏幕可用范围之间；坏值忽略）。"""
        try:
            w = int((self._cfg or {}).get("win_w") or 0)
            h = int((self._cfg or {}).get("win_h") or 0)
        except Exception:
            return
        if w < 1040 or h < 660:
            return
        try:
            scr = QtGui.QGuiApplication.primaryScreen()
            if scr is not None:
                avail = scr.availableGeometry()
                w = min(w, max(1040, avail.width()))
                h = min(h, max(660, avail.height()))
        except Exception:
            pass
        self.resize(w, h)

    def _save_window_size(self) -> None:
        try:
            if not self.isMinimized():
                self._cfg["win_w"] = int(self.width())
                self._cfg["win_h"] = int(self.height())
            app_cfg.save_gui_config(self._cfg)
        except Exception:
            pass

    def _save_state(self, *, force: bool = False) -> None:
        """保存工作现场（DPAPI 加密；含全文路径与最近打码结果）。"""
        if not getattr(self, "PERSIST_STATE", True) or not self._state_ready:
            return
        try:
            view = self._view_key if self._view_key in ("home", "parse", "desens") else "home"
            payload = app_cfg.build_workbench_payload(
                view=view, files=self.files, d_files=self.d_files,
                last_redact=self._last_redact, last_tool=self._last_tool,
                saved_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            sig = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            if not force and sig == self._state_sig:
                return
            secure_store.write_text(self._state_path(), sig)
            self._state_sig = sig
        except Exception:
            pass

    def _restore_state(self) -> None:
        """启动时恢复上次工作现场：只恢复磁盘上仍存在的文件，半截状态回退为待处理。"""
        self._state_ready = False
        if not getattr(self, "PERSIST_STATE", True):
            self._state_ready = True
            return
        data = None
        try:
            path = self._state_path()
            if os.path.isfile(path):
                data = secure_store.read_json(path, None)
        except Exception:
            data = None
        if not isinstance(data, dict):
            self._state_ready = True
            self._save_state()
            return
        cleaned = app_cfg.sanitize_workbench_state(data)
        if not cleaned:
            self._state_ready = True
            return
        files = cleaned.get("files") or []
        d_files = cleaned.get("d_files") or []
        if files:
            self.files = [dict(f) for f in files]
        if d_files:
            self.d_files = [dict(f) for f in d_files]
        if cleaned.get("last_redact") is not None:
            self._last_redact = cleaned["last_redact"]
        if cleaned.get("last_tool") is not None:
            self._last_tool = cleaned["last_tool"]
        self._state_ready = True
        self._state_sig = None
        view = cleaned.get("view") or "home"
        if view != self._view_key:
            self.show_view(view)
        else:
            self._refresh_views()
        if files or d_files:
            self._log("已恢复上次工作现场：解析 %d 份、脱敏 %d 份" % (len(files), len(d_files)), "dim")
        self._save_state()

    # ============================================================ 构建 UI
    def _build_ui(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QtWidgets.QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.add_section("工作台")
        self.sidebar.add_item("home", "今日书案", "home")
        self.sidebar.add_item("parse", "文档解析", "file-text")
        self.sidebar.add_item("desens", "信息脱敏", "shield")
        self.sidebar.add_section("工具")
        self.sidebar.add_item("ocr_review", "OCR 校阅台", "scan-text")
        self.sidebar.add_item("entity_review", "主体复核台", "users")
        self.sidebar.add_item("pdf_redact", "PDF 打码", "file-lock")
        self.sidebar.add_item("quickfind", "卷宗速查", "search")
        # 「其他」分组标题跟着底部区一起贴底（以前 add_section 放在导航位，
        # 标题孤零零悬在「卷宗速查」下面、下面一大片空白）
        self.sidebar.add_footer_section("其他")
        self.sidebar.add_item("history", "操作记录", "history", footer=True)
        self.sidebar.add_item("output_dir", "输出目录", "folder-open", footer=True)
        self.sidebar.add_item("selfcheck", "运行自检", "shield-check", footer=True)
        self.sidebar.add_item("about", "关于卷见", "info", footer=True)
        self.sidebar.set_active("home")
        outer.addWidget(self.sidebar)

        right = QtWidgets.QWidget()
        outer.addWidget(right, 1)
        col = QtWidgets.QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.topbar = TopBar()
        self.topbar.set_crumb("今日书案")
        col.addWidget(self.topbar)

        self.stack = QtWidgets.QStackedWidget()
        col.addWidget(self.stack, 1)
        self.home_view = self._build_home_view()
        self.parse_view = self._build_parse_view()
        self.desens_view = self._build_desens_view()
        self.history_view = HistoryView()
        self.history_view.statusMessage.connect(self._write_status)
        self.stack.addWidget(self.home_view)
        self.stack.addWidget(self.parse_view)
        self.stack.addWidget(self.desens_view)
        self.stack.addWidget(self.history_view)
        self._view_index = {"home": 0, "parse": 1, "desens": 2, "history": 3}

        self.log_panel = QtWidgets.QTextEdit()
        self.log_panel.setObjectName("LogPanel")
        self.log_panel.setReadOnly(True)
        self.log_panel.setMaximumHeight(176)
        self.log_panel.setFont(mono_font(11))
        self.log_panel.setStyleSheet(
            "QTextEdit#LogPanel{background:%s;border-top:1px solid %s;border-radius:0;padding:6px 10px;}"
            % (theme.active_tokens()["CARD"], theme.active_tokens()["BORDER"]))
        self.log_panel.hide()
        col.addWidget(self.log_panel)

        self.status = StatusBar()
        self.status.set_left("就绪 · 本地离线")
        self.status.set_right("卷见 %s" % getattr(__import__("version"), "__version__", ""))
        self.log_btn = AppButton("日志", variant="ghost", size="small")
        self.status.add_right(self.log_btn)
        col.addWidget(self.status)

    def _build_home_view(self) -> QtWidgets.QWidget:
        view = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(view)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(12)
        head = QtWidgets.QHBoxLayout()
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        title = QtWidgets.QLabel("今日书案")
        title.setProperty("role", "h1")
        # 不用 strftime 里的中文格式串：Windows 非中文 locale（CI 英文 runner）下
        # strftime 会用 locale codec 编码失败（UnicodeEncodeError）。直接拼数字。
        _now = dt.datetime.now()
        today = "%d年%02d月%02d日" % (_now.year, _now.month, _now.day)
        self.home_sub = QtWidgets.QLabel("%s · 本地离线 · 解析、脱敏、打码都在本机完成" % today)
        self.home_sub.setProperty("role", "muted")
        tcol.addWidget(title)
        tcol.addWidget(self.home_sub)
        head.addLayout(tcol, 1)
        self.home_add_btn = AppButton("添加文件", variant="primary", icon_name="plus", icon_color="#FFFFFF")
        head.addWidget(self.home_add_btn)
        lay.addLayout(head)

        self.home_pipeline = StagePipeline(states=["ready", "todo", "todo", "todo", "todo", "todo"])
        lay.addWidget(self.home_pipeline)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(12)
        left = Card("最近文书", "解析与脱敏队列的最新状态；点击行可跳到对应页面", pad=14)
        self.home_table = DataTable(["文书", "阶段", "状态", "产出/说明"],
                                    empty_text="还没有文书 — 点右上角「添加文件」或把 PDF / Markdown 拖进窗口")
        self.home_table.setMinimumHeight(240)
        left.add(self.home_table, 1)
        row.addWidget(left, 1)

        right = QtWidgets.QVBoxLayout()
        right.setSpacing(12)
        eng_card = Card("引擎状态", "本地 MinerU 4.5 引擎", pad=14)
        erow = QtWidgets.QHBoxLayout()
        erow.setSpacing(8)
        self.eng_dot = StatusDot("idle", 9)
        erow.addWidget(self.eng_dot)
        self.eng_status = QtWidgets.QLabel("检测中…")
        self.eng_status.setProperty("role", "h3")
        erow.addWidget(self.eng_status)
        erow.addStretch(1)
        eng_card.body.addLayout(erow)
        self.eng_detail = QtWidgets.QLabel("加速设备：— · 内存：—")
        self.eng_detail.setProperty("role", "muted")
        self.eng_detail.setWordWrap(True)
        eng_card.add(self.eng_detail)
        eng_row = QtWidgets.QHBoxLayout()
        eng_row.setSpacing(6)
        self.eng_start_btn = AppButton("启动", variant="soft", size="small")
        self.eng_stop_btn = AppButton("停止", variant="ghost", size="small")
        self.eng_restart_btn = AppButton("重启", variant="ghost", size="small")
        eng_row.addWidget(self.eng_start_btn)
        eng_row.addWidget(self.eng_stop_btn)
        eng_row.addWidget(self.eng_restart_btn)
        eng_row.addStretch(1)
        eng_card.body.addLayout(eng_row)
        right.addWidget(eng_card)

        step_card = Card("阶段清单", "当前案件处理进度", pad=14)
        self.home_steps = StepList()
        for title_s, detail_s in (("导入", "添加待处理文书"), ("解析", "MinerU OCR 生成 Markdown"),
                                  ("校阅", "OCR 校阅台人工核对"), ("脱敏", "规则 + 本地模型辅助"),
                                  ("复核", "主体归并 / 逐条确认"), ("打码导出", "栅格化覆盖 + 自检")):
            self.home_steps.add_item(title_s, detail_s, "todo")
        step_card.add(self.home_steps)
        right.addWidget(step_card)
        right.addStretch(1)
        rwrap = QtWidgets.QWidget()
        rwrap.setFixedWidth(296)
        rwrap.setLayout(right)
        row.addWidget(rwrap)
        lay.addLayout(row, 1)
        return view

    def _build_parse_view(self) -> QtWidgets.QWidget:
        view = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(view)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)
        head = QtWidgets.QHBoxLayout()
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        t = QtWidgets.QLabel("文档解析")
        t.setProperty("role", "h1")
        sub = QtWidgets.QLabel("本地 MinerU OCR · 支持 PDF 与常见图片 · 结果写到原文件旁 output\\")
        sub.setProperty("role", "muted")
        tcol.addWidget(t)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        self.parse_add_btn = AppButton(
            "添加文件", variant="default", icon_name="folder",
            icon_color=theme.active_tokens()["TEXT_SECONDARY"])
        head.addWidget(self.parse_add_btn)
        lay.addLayout(head)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(8)
        lvl = QtWidgets.QLabel("档位")
        lvl.setProperty("role", "field")
        bar.addWidget(lvl)
        self.parse_tier = Select(["基础（快）· 清晰印刷体", "精细（慢）· 版面复杂时用"])
        self.parse_tier.setFixedWidth(240)
        bar.addWidget(self.parse_tier)
        self.parse_hint = QtWidgets.QLabel("把 PDF / 图片拖进窗口，或点「添加文件」")
        self.parse_hint.setProperty("role", "muted")
        bar.addWidget(self.parse_hint, 1)
        self.parse_cancel_btn = AppButton("取消解析", variant="subtle", size="small")
        self.parse_cancel_btn.setEnabled(False)
        bar.addWidget(self.parse_cancel_btn)
        self.parse_start_btn = AppButton("开始解析", variant="primary", icon_name="check", icon_color="#FFFFFF")
        bar.addWidget(self.parse_start_btn)
        lay.addLayout(bar)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(12)
        left = Card("待解析队列", "已完成的不重复跑；解析中可以取消当前文件", pad=14)
        self.parse_table = DataTable(["文件", "状态", "产出"], [],
                                     empty_text="队列为空 — 拖入 PDF 或点上方「添加文件」")
        self.parse_table.setMinimumHeight(260)
        left.add(self.parse_table, 1)
        prow = QtWidgets.QHBoxLayout()
        prow.setSpacing(8)
        self.parse_progress = LinearProgress(0)
        prow.addWidget(self.parse_progress, 1)
        self.parse_progress_label = QtWidgets.QLabel("尚未开始")
        self.parse_progress_label.setProperty("role", "muted")
        self.parse_progress_label.setMinimumWidth(190)
        prow.addWidget(self.parse_progress_label)
        left.add(self._wrap_layout(prow))
        row.addWidget(left, 1)

        inspector = Card("选中文书", "查看状态与产物路径", pad=14)
        inspector.setFixedWidth(296)
        self.parse_ins_name = QtWidgets.QLabel("（未选择）")
        self.parse_ins_name.setProperty("role", "h3")
        self.parse_ins_name.setWordWrap(True)
        inspector.add(self.parse_ins_name)
        self.parse_ins_status = QtWidgets.QLabel("状态：—")
        self.parse_ins_status.setProperty("role", "secondary")
        self.parse_ins_status.setWordWrap(True)
        inspector.add(self.parse_ins_status)
        self.parse_ins_out = QtWidgets.QLabel("产出：—")
        self.parse_ins_out.setProperty("role", "muted")
        self.parse_ins_out.setWordWrap(True)
        inspector.add(self.parse_ins_out)
        inspector.body.addStretch(1)
        row.addWidget(inspector)
        lay.addLayout(row, 1)
        return view

    def _build_desens_view(self) -> QtWidgets.QWidget:
        view = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(view)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        tcol = QtWidgets.QVBoxLayout()
        tcol.setSpacing(2)
        t = QtWidgets.QLabel("信息脱敏")
        t.setProperty("role", "h1")
        sub = QtWidgets.QLabel("建议流程：添加 Markdown → 主体复核 → 预览改动 → 开始脱敏")
        sub.setProperty("role", "muted")
        sub.setWordWrap(True)
        sub.setToolTip(
            "按这个顺序最省心：\n"
            "① 添加 Markdown（解析产物或校正稿）\n"
            "② 主体复核（归并/改派当事人等主体）\n"
            "③ 预览改动（看脱敏稿、逐条点名；怕漏人名/地址时勾模型辅助后台补候选）\n"
            "④ 开始脱敏（生成脱敏稿，产物默认按脱敏名保存，原文不离开本机）")
        tcol.addWidget(t)
        tcol.addWidget(sub)
        head.addLayout(tcol, 1)
        self.desens_add_btn = AppButton("添加 Markdown", variant="default", icon_name="file-text",
                                        icon_color=theme.active_tokens()["TEXT_SECONDARY"])
        head.addWidget(self.desens_add_btn)
        self.desens_review_btn = AppButton("主体复核", variant="ghost")
        self.desens_review_btn.setToolTip(
            "可选一步：打开主体复核台，把同一当事人/单位在不同文书里的写法归并、改派，"
            "再回来预览与脱敏代号更准（直接预览也可以）")
        head.addWidget(self.desens_review_btn)
        self.desens_preview_btn = AppButton("预览改动", variant="soft")
        head.addWidget(self.desens_preview_btn)
        self.desens_run_btn = AppButton("开始脱敏", variant="primary", icon_name="shield", icon_color="#FFFFFF")
        head.addWidget(self.desens_run_btn)
        lay.addLayout(head)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(12)
        left = Card("待脱敏文件", "Markdown 稿（解析产物或校正稿）", pad=12)
        left.setFixedWidth(250)
        self.desens_table = DataTable(["文件", "状态"], [],
                                      empty_text="添加 .md 文件")
        self.desens_table.setMinimumHeight(220)
        self.desens_table.setToolTip(
            "双击用系统默认程序打开该文件；右键可按文件做主体复核 / 预览改动 / "
            "模型辅助补人名地址 / 打开文件所在目录")
        self.desens_table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        left.add(self.desens_table, 1)
        row.addWidget(left)

        mid = Card("脱敏预览", "点「预览改动」查看脱敏稿（只在内存里，不落盘）", pad=12)
        self.desens_badge = QtWidgets.QLabel("")
        self.desens_badge.setVisible(False)
        self.desens_badge.setProperty("role", "secondary")
        mid.add_action(self.desens_badge)
        self.desens_zoom_btn = AppButton("放大预览 / 逐条点名…", variant="ghost", size="small")
        self.desens_zoom_btn.setEnabled(False)
        self.desens_zoom_btn.setToolTip(
            "打开大窗看代号对照与疑似未脱敏，在正文里逐条定位；"
            "右键疑似条/对照行可逐条点名（保留不动 / 自动脱敏 / 自定义代号 / 隐去），改完窗口不关")
        mid.add_action(self.desens_zoom_btn)
        self.desens_preview = QtWidgets.QTextEdit()
        self.desens_preview.setReadOnly(True)
        self.desens_preview.setFont(app_font(13))
        self.desens_preview.setLineWrapMode(QtWidgets.QTextEdit.WidgetWidth)
        self.desens_preview.setPlainText("在左侧添加 Markdown 并选中，再点「预览改动」…")
        mid.add(self.desens_preview, 1)
        self.desens_status = QtWidgets.QLabel("尚未预览")
        self.desens_status.setProperty("role", "muted")
        self.desens_status.setWordWrap(True)
        mid.add(self.desens_status)
        self.desens_suspect_bar = InfoBar("", variant="warn")
        self.desens_suspect_bar.setVisible(False)
        mid.add(self.desens_suspect_bar)
        self.desens_alias_table = DataTable(
            ["代号", "原文"], [],
            empty_text="预览后在这里显示代号对照；点一行可在上方预览定位")
        self.desens_alias_table.setMaximumHeight(132)
        self.desens_alias_table.setMinimumHeight(96)
        self.desens_alias_table.setToolTip("选中一行可在上方预览中定位对应代号 / 原文")
        self.desens_alias_table.setVisible(False)
        mid.add(self.desens_alias_table)
        row.addWidget(mid, 1)

        right = Card("脱敏选项", "模式与规则决定哪些内容会被替换", pad=12)
        right.setFixedWidth(282)
        lvl_row = QtWidgets.QHBoxLayout()
        lvl_row.setSpacing(8)
        lvl = QtWidgets.QLabel("模式")
        lvl.setProperty("role", "field")
        lvl_row.addWidget(lvl)
        self.desens_level = Select([label for _code, label in LEVEL_ITEMS])
        lvl_row.addWidget(self.desens_level, 1)
        right.body.addLayout(lvl_row)
        self.desens_map_switch = ToggleSwitch("生成映射表（含原文）", checked=False)
        right.add(self.desens_map_switch)
        self.desens_map_warn = InfoBar("映射表包含原文，等同未脱敏文件，切勿外发。",
                                       variant="warn")
        self.desens_map_warn.setVisible(False)
        right.add(self.desens_map_warn)
        right.add(Divider())
        self.desens_rule_label = QtWidgets.QLabel("")
        self.desens_rule_label.setProperty("role", "muted")
        self.desens_rule_label.setWordWrap(True)
        right.add(self.desens_rule_label)
        self.desens_rules_btn = AppButton("编辑规则…", variant="soft", size="small")
        right.add(self.desens_rules_btn)
        right.add(Divider())
        self.desens_stat = QtWidgets.QLabel("等待处理")
        self.desens_stat.setProperty("role", "secondary")
        self.desens_stat.setWordWrap(True)
        right.add(self.desens_stat)
        right.add(Divider())
        model_head = QtWidgets.QHBoxLayout()
        model_head.setSpacing(6)
        m_lab = QtWidgets.QLabel("模型辅助")
        m_lab.setProperty("role", "field")
        model_head.addWidget(m_lab)
        model_head.addStretch(1)
        right.body.addLayout(model_head)
        self.desens_model_switch = ToggleSwitch("补人名/地址（DeTars）", checked=False)
        self.desens_model_switch.setToolTip(
            "用本地 DeTars 模型补规则抓不到的人名/地址（机构不自动脱）；"
            "打开后若该文稿还没跑过模型，会在后台先补候选（可停止），跑完自动刷新预览")
        right.add(self.desens_model_switch)
        self.desens_model_status = QtWidgets.QLabel("")
        self.desens_model_status.setProperty("role", "muted")
        self.desens_model_status.setWordWrap(True)
        right.add(self.desens_model_status)
        self.desens_model_progress = LinearProgress(0)
        self.desens_model_progress.setVisible(False)
        right.add(self.desens_model_progress)
        mrow = QtWidgets.QHBoxLayout()
        mrow.setSpacing(6)
        self.desens_model_gen_btn = AppButton("生成候选…", variant="ghost", size="small")
        mrow.addWidget(self.desens_model_gen_btn)
        self.desens_model_stop_btn = AppButton("终止", variant="ghost", size="small")
        self.desens_model_stop_btn.setEnabled(False)
        mrow.addWidget(self.desens_model_stop_btn)
        mrow.addStretch(1)
        right.body.addLayout(mrow)
        right.body.addStretch(1)
        row.addWidget(right)
        lay.addLayout(row, 1)
        self._refresh_rule_summary()
        return view

    @staticmethod
    def _wrap_layout(layout: QtWidgets.QLayout) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        w.setLayout(layout)
        return w

    # ============================================================ 事件接线
    def _connect_events(self) -> None:
        self.sidebar.itemClicked.connect(self._on_nav)
        self.topbar.search_btn.clicked.connect(self._show_palette)
        self.topbar.theme_btn.clicked.connect(self._toggle_theme)
        self.topbar.menu_btn.clicked.connect(self._show_top_menu)
        self.log_btn.clicked.connect(lambda: self._toggle_log())
        self.home_add_btn.clicked.connect(self._on_parse_add)
        self.eng_start_btn.clicked.connect(lambda: self._engine_action("启动", "start"))
        self.eng_stop_btn.clicked.connect(lambda: self._engine_action("停止", "stop"))
        self.eng_restart_btn.clicked.connect(lambda: self._engine_action("重启", "restart"))
        self.home_pipeline.stepClicked.connect(self._on_home_step)
        self.home_table.doubleClicked.connect(lambda _i: self.show_view("parse"))
        self.parse_add_btn.clicked.connect(self._on_parse_add)
        self.parse_start_btn.clicked.connect(self.on_parse)
        self.parse_cancel_btn.clicked.connect(self.on_parse_cancel)
        self.parse_table.selectionModel().selectionChanged.connect(self._update_parse_inspector)
        self.desens_add_btn.clicked.connect(self._on_desens_add)
        self.desens_review_btn.clicked.connect(self._on_desens_entity_review)
        self.desens_preview_btn.clicked.connect(self._on_preview_clicked)
        self.desens_run_btn.clicked.connect(self.on_desens_run)
        self.desens_level.currentIndexChanged.connect(self._on_desens_level_changed)
        self.desens_rules_btn.clicked.connect(self._open_rule_editor)
        self.desens_zoom_btn.clicked.connect(self._open_preview_dialog)
        self.desens_map_switch.toggled.connect(self._on_map_toggled)
        self.desens_model_switch.toggled.connect(self._on_model_toggled)
        self.desens_model_gen_btn.clicked.connect(self._on_model_generate)
        self.desens_model_stop_btn.clicked.connect(self._on_model_stop)
        self.desens_table.selectionModel().selectionChanged.connect(self._update_desens_selection)
        self.desens_table.doubleClicked.connect(self._on_desens_item_double_clicked)
        self.desens_table.customContextMenuRequested.connect(self._desens_menu_at)
        self.desens_alias_table.selectionModel().selectionChanged.connect(self._on_alias_selected)
        self.desens_alias_table.pressed.connect(self._on_alias_pressed)
        self.desens_alias_table.clicked.connect(self._on_alias_clicked)
        self._install_shortcuts()

    def _apply_theme_icons(self) -> None:
        t = theme.active_tokens()
        self.sidebar.refresh_icons(t["MUTED"])
        # 启动即深色时按钮文案也要对（以前固定写「主题」，要点一下才变）
        self.topbar.theme_btn.setText("浅色" if theme.active_theme() == "dark" else "深色")
        self.topbar.search_btn.setIcon(icons.icon("search", t["MUTED"], 14))
        self.parse_add_btn.setIcon(icons.icon("folder", t["TEXT_SECONDARY"], 14))
        self.desens_add_btn.setIcon(icons.icon("file-text", t["TEXT_SECONDARY"], 14))
        try:
            self.log_panel.setStyleSheet(
                "QTextEdit#LogPanel{background:%s;border-top:1px solid %s;border-radius:0;padding:6px 10px;}"
                % (t["CARD"], t["BORDER"]))
        except Exception:
            pass

    # ============================================================ 导航 / 命令
    def _install_shortcuts(self) -> None:
        def add(key: str, fn: Callable[[], None]) -> None:
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.setContext(QtCore.Qt.WindowShortcut)
            sc.activated.connect(fn)
            self._shortcuts[key] = sc

        add("Ctrl+K", self._show_palette)
        add("F1", self._open_shortcuts)
        add("Ctrl+/", self._open_shortcuts)
        add("Ctrl+O", self._on_global_add)
        add("F5", self._on_refresh_shortcut)
        add("Alt+Left", self._nav_back)
        add("Alt+Right", self._nav_forward)

    def _record_nav(self, key: str) -> None:
        if self._nav_history and self._nav_history[self._nav_pos] == key:
            return
        del self._nav_history[self._nav_pos + 1:]
        self._nav_history.append(key)
        self._nav_pos = len(self._nav_history) - 1

    def show_view(self, key: str, *, record: bool = True) -> None:
        if key not in self._view_index:
            return
        if record:
            self._record_nav(key)
        self._view_key = key
        self.stack.setCurrentIndex(self._view_index[key])
        self.sidebar.set_active(key)
        self.topbar.set_crumb(VIEW_TITLES.get(key, key))
        if key == "history":
            self.history_view.reload()
        self._refresh_views()

    def _nav_back(self) -> bool:
        if self._nav_pos <= 0:
            return False
        self._nav_pos -= 1
        self.show_view(self._nav_history[self._nav_pos], record=False)
        return True

    def _nav_forward(self) -> bool:
        if self._nav_pos >= len(self._nav_history) - 1:
            return False
        self._nav_pos += 1
        self.show_view(self._nav_history[self._nav_pos], record=False)
        return True

    def _on_nav(self, key: str) -> None:
        if key in self._view_index:
            self.show_view(key)
            return
        if key == "quickfind":
            self._launch_quickfind()
        elif key == "ocr_review":
            self._start_ocr_review()
        elif key == "entity_review":
            self._start_entity_review()
        elif key == "pdf_redact":
            self._open_pdf_redact()
        elif key == "output_dir":
            self._open_output_dir()
        elif key == "selfcheck":
            self._open_selfcheck_dialog()
        elif key == "about":
            self._open_about_dialog()
        self.sidebar.set_active(self._view_key)

    def _on_global_add(self) -> None:
        if self._view_key == "desens":
            self._on_desens_add()
        else:
            self._on_parse_add()

    def _on_refresh_shortcut(self) -> None:
        self._engine_tick()
        self._refresh_views()
        if self._view_key == "history":
            self.history_view.reload()
        self._write_status("已刷新引擎状态与当前列表")

    def _on_home_step(self, index: int) -> None:
        if index in (0, 1):
            self.show_view("parse")
        elif index in (3, 4, 5):
            self.show_view("desens")

    def _toggle_log(self, show: Optional[bool] = None) -> None:
        # 注意：QPushButton.clicked 会带一个 checked=False 过来，直连会把 False
        # 当成「隐藏」→ 按钮永远打不开日志（第二轮审查 P1-4）。信号改接 lambda，
        # 显式传 bool 的调用方（菜单/测试）仍按传入值处理。
        want = (not self.log_panel.isVisible()) if not isinstance(show, bool) else show
        self.log_panel.setVisible(want)
        self._flush_log()

    def _toggle_theme(self) -> None:
        mgr = getattr(self, "theme_mgr", None)
        if mgr is None:
            mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if mgr is None:
            mgr = ThemeManager(QtWidgets.QApplication.instance())
        name = mgr.toggle(save=True)
        self.theme_mgr = mgr
        self.topbar.theme_btn.setText("浅色" if name == "dark" else "深色")
        self._apply_theme_icons()
        self._repaint_preview_for_theme()
        self._write_status("外观主题已保存为「%s」，已即时生效" % theme.THEME_LABELS.get(name, name))

    def _repaint_preview_for_theme(self) -> None:
        """主题切换后按新 token 重画内嵌预览（富文本字符格式不会自动跟随 QSS）。"""
        if not self._last_preview:
            return
        res, _path = self._last_preview
        apply_preview_formats(self.desens_preview, res)
        summary = preview_summary(res)
        t = theme.active_tokens()
        color = {"ok": t["SUCCESS"], "fail": t["DANGER"], "mark": t["WARN"]}.get(
            summary["selfcheck"], t["MUTED"])
        self.desens_badge.setStyleSheet("color:%s;font-weight:600;" % color)

    def _set_theme_name(self, name: str) -> None:
        mgr = getattr(self, "theme_mgr", None)
        if mgr is None:
            mgr = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if mgr is None:
            mgr = ThemeManager(QtWidgets.QApplication.instance())
        try:
            chosen = mgr.apply(name, save=True)
        except Exception as exc:
            self._log("保存外观主题失败：%r" % (exc,), "err")
            return
        self.theme_mgr = mgr
        self.topbar.theme_btn.setText("浅色" if chosen == "dark" else "深色")
        self._apply_theme_icons()
        self._repaint_preview_for_theme()
        self._write_status("外观主题已保存为「%s」，已即时生效" % theme.THEME_LABELS.get(chosen, chosen))

    def _open_log_dir(self) -> None:
        d = getattr(core, "LOG_DIR", "")
        try:
            if d:
                os.makedirs(d, exist_ok=True)
                core.open_path(d)
                self._write_status("已打开日志目录：" + d)
                return
        except Exception as exc:
            self._write_status("打不开日志目录：%r" % (exc,))
            return
        self._write_status("没有可打开的日志目录")

    def _clear_log(self) -> None:
        self.log_panel.clear()
        self._write_status("已清空本次运行日志")

    # ------------------------------------------------------------ 命令 / 菜单
    def _commands(self) -> List[Dict[str, Any]]:
        return [
            {"group": "视图", "label": "今日书案", "shortcut": "",
             "callback": lambda: self.show_view("home")},
            {"group": "视图", "label": "文档解析", "shortcut": "",
             "callback": lambda: self.show_view("parse")},
            {"group": "视图", "label": "信息脱敏", "shortcut": "",
             "callback": lambda: self.show_view("desens")},
            {"group": "视图", "label": "操作记录", "shortcut": "",
             "keywords": "history log oplog 历史",
             "callback": lambda: self.show_view("history")},
            {"group": "工具", "label": "OCR 校阅台", "keywords": "ocr 校阅",
             "callback": self._start_ocr_review},
            {"group": "工具", "label": "主体复核台", "keywords": "entity 主体 复核",
             "callback": self._start_entity_review},
            {"group": "工具", "label": "PDF 打码", "keywords": "pdf redact 打码 水印",
             "callback": self._open_pdf_redact},
            {"group": "工具", "label": "卷宗速查", "keywords": "quickfind 速查",
             "callback": self._launch_quickfind},
            {"group": "文档解析", "label": "添加文件…", "keywords": "add open",
             "shortcut": "Ctrl+O", "callback": self._on_parse_add},
            {"group": "文档解析", "label": "开始解析", "callback": self.on_parse},
            {"group": "文档解析", "label": "取消解析", "callback": self.on_parse_cancel},
            {"group": "信息脱敏", "label": "添加 Markdown…", "callback": self._on_desens_add},
            {"group": "信息脱敏", "label": "预览改动", "callback": self._on_preview_clicked},
            {"group": "信息脱敏", "label": "开始脱敏", "callback": self.on_desens_run},
            {"group": "信息脱敏", "label": "编辑规则…", "keywords": "rule 规则 模式",
             "callback": self._open_rule_editor},
            {"group": "设置", "label": "输出目录设置…", "keywords": "output dir 输出目录",
             "callback": self._open_output_dir_dialog},
            {"group": "设置", "label": "打开输出目录", "keywords": "output folder",
             "callback": self._open_output_dir},
            {"group": "设置", "label": "隐私与缓存…", "keywords": "privacy dpapi cache 隐私 缓存",
             "callback": self._open_privacy_dialog},
            {"group": "设置", "label": "关闭窗口时：隐藏到系统托盘", "keywords": "tray close 托盘",
             "callback": lambda: self._set_close_action("tray")},
            {"group": "设置", "label": "关闭窗口时：直接退出程序", "keywords": "exit close 退出",
             "callback": lambda: self._set_close_action("exit")},
            {"group": "外观", "label": "切换浅色/深色主题", "callback": self._toggle_theme},
            {"group": "外观", "label": "外观主题：浅色（云白 Indigo）", "keywords": "theme light 浅色",
             "callback": lambda: self._set_theme_name("light")},
            {"group": "外观", "label": "外观主题：深色（深夜石墨）", "keywords": "theme dark 深色",
             "callback": lambda: self._set_theme_name("dark")},
            {"group": "引擎", "label": "启动引擎", "keywords": "engine start",
             "callback": lambda: self._engine_action("启动", "start")},
            {"group": "引擎", "label": "停止引擎", "keywords": "engine stop",
             "callback": lambda: self._engine_action("停止", "stop")},
            {"group": "引擎", "label": "重启引擎", "keywords": "engine restart",
             "callback": lambda: self._engine_action("重启", "restart")},
            {"group": "日志", "label": "打开日志目录", "keywords": "log 日志",
             "callback": self._open_log_dir},
            {"group": "日志", "label": "清空运行日志", "keywords": "clear log 日志",
             "callback": self._clear_log},
            {"group": "帮助", "label": "快捷键帮助", "shortcut": "F1",
             "keywords": "shortcut key 快捷键", "callback": self._open_shortcuts},
            {"group": "帮助", "label": "操作指南",
             "keywords": "guide help 指南 教程 手册 操作 说明",
             "callback": self._open_guide_dialog},
            {"group": "帮助", "label": "运行自检", "keywords": "selfcheck 自检",
             "callback": self._open_selfcheck_dialog},
            {"group": "帮助", "label": "关于卷见", "callback": self._open_about_dialog},
            {"group": "帮助", "label": "退出卷见", "keywords": "quit exit",
             "callback": self._quit_app},
        ]

    def _palette_recent_items(self) -> List[Dict[str, Any]]:
        items = []
        for rec in app_palette.recent_files(self.files, self.d_files, limit=8):
            items.append({
                "group": "最近", "label": rec["label"],
                "keywords": "recent file 最近",
                "callback": lambda p=rec["path"]: self._open_file_path(p),
            })
        return items

    def _palette_history_items(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen = set()
        for key in reversed(self._nav_history):
            if key == self._view_key or key in seen:
                continue
            seen.add(key)
            out.append({
                "group": "历史", "label": "返回 · %s" % VIEW_TITLES.get(key, key),
                "keywords": "history view 历史",
                "callback": lambda k=key: self.show_view(k),
            })
            if len(out) >= 5:
                break
        return out

    def _palette_base_items(self) -> List[Dict[str, Any]]:
        items = self._commands()
        items.extend([
            {"group": "历史", "label": "返回上一视图", "keywords": "back alt+left 历史 返回",
             "callback": self._nav_back},
            {"group": "历史", "label": "前进下一视图", "keywords": "forward alt+right 历史 前进",
             "callback": self._nav_forward},
        ])
        items.extend(self._palette_recent_items())
        items.extend(self._palette_history_items())
        return items

    def _bind_palette_search(self, dlg: CommandPalette) -> Dict[str, Any]:
        """给命令面板挂后台正文搜索：90ms 防抖 + 后台线程 + 新队列/代际。"""
        search_q: "queue.Queue[tuple]" = queue.Queue()
        cache = getattr(self, "_text_cache", None)
        if cache is None:
            cache = self._text_cache = {}
        state: Dict[str, Any] = {
            "gen": 0, "pending_query": "", "queue": search_q, "last_hits": [],
        }
        debounce = QtCore.QTimer(dlg)
        debounce.setSingleShot(True)
        debounce.setInterval(90)
        poll = QtCore.QTimer(dlg)
        poll.setInterval(30)

        def start_search() -> None:
            gen = int(state["gen"])
            q = str(state["pending_query"] or "")
            if len(q.strip()) < 2:
                return
            paths = app_palette.search_candidates(self.files, self.d_files, limit=8)
            threading.Thread(
                target=app_palette.search_worker,
                args=(q, paths, cache, gen, search_q, 6), daemon=True).start()

        def drain_search() -> None:
            found = None
            while True:
                try:
                    g, q, hits = search_q.get_nowait()
                except queue.Empty:
                    break
                if g == state["gen"]:
                    found = (q, hits)
            if found is None:
                return
            q, hits = found
            state["last_hits"] = list(hits or [])
            items = []
            for h in (hits or []):
                path = h.get("path", "")
                items.append({
                    "group": "正文", "label": str(h.get("label", "")),
                    "keywords": q, "dynamic": True,
                    "callback": lambda path=path: self._open_file_path(path),
                })
            try:
                dlg.set_extra_items(items)
            except Exception:
                pass

        def on_query(text: str) -> None:
            state["gen"] = int(state["gen"]) + 1
            state["pending_query"] = text or ""
            debounce.stop()
            try:
                dlg.set_extra_items([])
            except Exception:
                pass
            if len((text or "").strip()) >= 2:
                debounce.start()

        def stop() -> None:
            debounce.stop()
            poll.stop()

        debounce.timeout.connect(start_search)
        poll.timeout.connect(drain_search)
        dlg.queryChanged.connect(on_query)
        poll.start()
        state.update({"debounce": debounce, "poll": poll, "drain": drain_search,
                      "stop": stop, "cache": cache})
        self._palette_search_state = state
        return state

    def _open_file_path(self, path: str) -> None:
        if not path or not os.path.isfile(path):
            self._log("文件不在了：%s" % (path or "（空路径）"), "err")
            self._write_status("文件不在了：" + os.path.basename(str(path or "")))
            return
        try:
            core.open_path(path)
            self._log("已打开：%s" % path, "dim")
            self._write_status("已打开：" + os.path.basename(path))
        except Exception as exc:
            self._log("打不开文件：%r" % (exc,), "err")

    def _show_palette(self) -> None:
        dlg = CommandPalette(self)
        dlg.set_items(self._palette_base_items())
        state = self._bind_palette_search(dlg)
        dlg.exec()
        state["stop"]()

    def _build_top_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        action = app_cfg.get_close_action(self._cfg)
        sub = menu.addMenu("关闭窗口时")
        grp = QtGui.QActionGroup(sub)
        grp.setExclusive(True)
        act_tray = sub.addAction("隐藏到系统托盘（引擎/任务继续）")
        act_tray.setCheckable(True)
        act_tray.setChecked(action == "tray")
        grp.addAction(act_tray)
        act_exit = sub.addAction("直接退出程序")
        act_exit.setCheckable(True)
        act_exit.setChecked(action == "exit")
        grp.addAction(act_exit)
        act_tray.triggered.connect(lambda _c=False: self._set_close_action("tray"))
        act_exit.triggered.connect(lambda _c=False: self._set_close_action("exit"))
        self._menu_close_actions = {"tray": act_tray, "exit": act_exit}
        menu.addSeparator()
        menu.addAction("添加文件…", self._on_global_add)
        menu.addAction("编辑规则…（信息脱敏）", self._open_rule_editor)
        menu.addAction("输出目录设置…", self._open_output_dir_dialog)
        menu.addAction("打开输出目录", self._open_output_dir)
        menu.addAction("隐私与缓存…", self._open_privacy_dialog)
        menu.addSeparator()
        menu.addAction("操作指南", self._open_guide_dialog)
        menu.addAction("快捷键帮助  F1", self._open_shortcuts)
        menu.addAction("运行自检", self._open_selfcheck_dialog)
        menu.addAction("关于卷见", self._open_about_dialog)
        menu.addSeparator()
        menu.addAction("退出卷见", self._quit_app)
        return menu

    def _show_top_menu(self) -> None:
        menu = self._build_top_menu()
        self._last_menu = menu
        pos = self.topbar.menu_btn.mapToGlobal(QtCore.QPoint(0, self.topbar.menu_btn.height()))
        try:
            menu.exec(pos)
        finally:
            # 菜单挂在主窗父下，不释放会随每次打开累计
            menu.deleteLater()
            if self._last_menu is menu:
                self._last_menu = None

    def _set_close_action(self, action: str) -> str:
        chosen = app_cfg.set_close_action(self._cfg, action)
        app_cfg.save_gui_config(self._cfg)
        label = "隐藏到系统托盘" if chosen == "tray" else "直接退出程序"
        self._log("关闭窗口时：" + label, "dim")
        self._write_status("关闭窗口时已设为：" + label)
        return chosen

    def _quit_app(self) -> None:
        if not self._confirm_exit_busy():
            return
        self._force_quit = True
        self._shutdown()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()

    def _open_shortcuts(self) -> None:
        dlg = ShortcutsDialog(self)
        dlg.exec()

    def _open_output_dir(self) -> None:
        d = self._output_dir_override or ""
        if not d:
            try:
                d = core.custom_output_dir() or getattr(core, "OUTPUT_DIR", "")
            except Exception:
                d = getattr(core, "OUTPUT_DIR", "")
        try:
            if d:
                os.makedirs(d, exist_ok=True)
                core.open_path(d)
                self._write_status("已打开输出目录：" + d)
                return
        except Exception as exc:
            self._write_status("打不开输出目录：%r" % (exc,))
            return
        self._write_status("还没有可打开的输出目录")

    def _open_output_dir_dialog(self) -> None:
        dlg = OutputDirDialog(self)
        dlg.exec()
        if dlg.result_dir is not None:
            p = dlg.result_dir
            self._log("输出目录：" + (p if p else "跟随原文件（原文件所在目录下的 output\\）"), "dim")
            self._write_status("输出目录已更新：" + (p or "跟随原文件"))

    def _privacy_cache_roots(self) -> List[str]:
        roots: List[str] = []
        seen = set()

        def add_dir(path: str) -> None:
            if not path:
                return
            d = os.path.abspath(path)
            if os.path.isfile(d):
                d = os.path.dirname(d)
            if d and os.path.isdir(d):
                key = os.path.normcase(d)
                if key not in seen:
                    seen.add(key)
                    roots.append(d)

        for coll in (self.files, self.d_files):
            for f in coll:
                try:
                    add_dir((f or {}).get("path") or "")
                except Exception:
                    continue
        for d in (getattr(core, "OUTPUT_DIR", ""), core.custom_output_dir() or ""):
            add_dir(d)
        return roots

    def _open_privacy_dialog(self) -> None:
        dlg = PrivacyDialog(self, self._privacy_cache_roots)
        dlg.exec()
        if dlg.last_message:
            self._log(dlg.last_message, "dim")
            self._write_status(dlg.last_message)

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
        except Exception:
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
        except Exception:
            return ""
        try:
            doc = pdfium.PdfDocument(pdf_path)
            try:
                pages = len(doc)
            finally:
                try:
                    doc.close()
                except Exception:
                    pass
            if pages < 1:
                return "PDF 里没有页面"
            return ""
        except Exception as exc:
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
            except Exception as exc:
                QtWidgets.QMessageBox.warning(
                    self, "打码不可用",
                    "缺少影像打码模块（redact_pdf.py 或 pypdfium2）。\n\n"
                    "这个功能需要 pypdfium2 来读 PDF 的字符坐标。\n%r" % (exc,))
                return
        scan_mod = self._redact_scan_module
        if scan_mod is None and self._redact_module is None:
            try:
                import redact_scan as scan_mod  # type: ignore[no-redef]
            except Exception:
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
            except Exception:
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
                            except Exception:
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
        except Exception:
            return "ask"

    def _set_model_prompt(self, value: str) -> None:
        try:
            app_cfg.set_model_prompt(self._cfg, value)
            app_cfg.save_gui_config(self._cfg)
        except Exception:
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
        except Exception:
            return ""
        gpu = False
        try:
            import detars_bridge
            gpu = "GPU" in detars_bridge.runtime_label()
        except Exception:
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
        except Exception:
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
        except Exception:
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
        except Exception:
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
        except Exception:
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
        except Exception:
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
        except Exception:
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
        except Exception:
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
                except Exception:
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
                except Exception:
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
            except Exception:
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
                    except Exception:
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
                except Exception:
                    pass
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

    # ============================================================ 其他窗口 / 自检
    def _open_about_dialog(self) -> None:
        out_dir = ""
        try:
            out_dir = core.custom_output_dir() or ""
        except Exception:
            out_dir = ""
        dlg = AboutDialog(self, home_dir=paths.home_dir(), out_dir=out_dir)
        dlg.exec()

    def _open_guide_dialog(self) -> None:
        """操作指南（右上角菜单 / 命令面板「操作指南」）。"""
        dlg = GuideDialog(self)
        self._guide_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._guide_dialog = None

    def _open_selfcheck_dialog(self) -> None:
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("运行自检")
        dlg.setObjectName("ModalDialog")
        dlg.resize(720, 540)
        lay = QtWidgets.QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        st = QtWidgets.QLabel("正在自检（检查文件、两个环境依赖和模型，约 10-20 秒）…")
        st.setProperty("role", "secondary")
        lay.addWidget(st)
        txt = QtWidgets.QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setFont(mono_font(11))
        lay.addWidget(txt, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        close_btn = AppButton("关闭", variant="default", size="small")
        rerun_btn = AppButton("重新运行", variant="primary", size="small")
        row.addWidget(close_btn)
        row.addWidget(rerun_btn)
        lay.addLayout(row)
        q: "queue.Queue[tuple]" = queue.Queue()
        state = {"gen": 0, "timer": None}

        def start_run() -> None:
            state["gen"] += 1
            gen = state["gen"]
            st.setText("正在自检（检查文件、两个环境依赖和模型，约 10-20 秒）…")
            txt.setPlainText("")

            def worker() -> None:
                try:
                    out, code = app_selfcheck.run_selfcheck()
                    q.put((gen, out, code))
                except Exception as exc:
                    q.put((gen, "自检没跑起来：%r" % (exc,), -1))
            threading.Thread(target=worker, daemon=True).start()

        def poll() -> None:
            try:
                gen, out, code = q.get_nowait()
            except queue.Empty:
                return
            if gen != state["gen"]:
                return
            txt.setPlainText(out)
            st.setText("全部通过" if code == 0 else "有未通过项（见下方）")
            st.setStyleSheet("color:%s;font-weight:600;" %
                             (theme.active_tokens()["SUCCESS"] if code == 0 else theme.active_tokens()["WARN"]))
            if state["timer"] is not None:
                state["timer"].stop()

        timer = QtCore.QTimer(dlg)
        timer.timeout.connect(poll)
        state["timer"] = timer
        timer.start(200)
        rerun_btn.clicked.connect(lambda: start_run())
        close_btn.clicked.connect(dlg.reject)
        start_run()
        dlg.exec()
        timer.stop()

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
        except Exception:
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
        except Exception:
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
        except Exception:
            pass
        for timer in (getattr(self, "_poll_timer", None), getattr(self, "_engine_timer", None)):
            try:
                if timer is not None:
                    timer.stop()
            except Exception:
                pass
        tray = self._tray
        if tray is not None:
            try:
                tray.hide()
            except Exception:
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
        except Exception as exc:
            warnings = ["关闭工具窗口时出错：%r" % (exc,)]
        thread = getattr(self, "_parse_thread", None)
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=10.0)
            except Exception:
                pass
            if thread.is_alive():
                warnings.append("解析线程未在 10 秒内退出（后台仍在收尾，已尽力取消）")
        if stop_engine:
            try:
                core.stop()
            except Exception as exc:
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
            except Exception:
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
            except Exception:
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


# ---------------------------------------------------------------- 入口辅助
def run_app(argv: Optional[List[str]] = None) -> int:
    """Qt 主入口（main.py --ui qt 调用）：单实例 → QApplication → MainWindow。"""
    app = create_application(list(argv) if argv is not None else [sys.argv[0]])
    if not _single.acquire():
        QtWidgets.QMessageBox.information(
            None, "卷见已在运行",
            "卷见已经在运行。\n\n如果主窗口不在桌面上，可能已隐藏到系统托盘："
            "请双击任务栏右下角的「卷见」托盘图标打开。\n"
            "如需重启，请先退出旧进程（等几秒释放占用）后再重新打开。")
        return 0
    app.aboutToQuit.connect(_single.release)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_app(sys.argv))
