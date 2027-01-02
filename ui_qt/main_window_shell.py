# -*- coding: utf-8 -*-
"""主窗（壳层混入）：视图构建 / 导航 / 主题 / 命令面板 / 其他窗口（自 ui_qt/main_window.py 拆出）。

模块化（P2 ②，2027-01-01）：原 `MainWindow` 的「构建 UI」「事件接线」「导航 / 命令」
「其他窗口 / 自检」几段方法（41 个）与常量 `VIEW_TITLES` / `LEVEL_ITEMS` / `TAG_COLORS`
整体搬到此，由 `MainWindow` 继承（`MainWindowShellMixin`）——所有方法只经 `self.*`
访问实例状态，无 `super()` 协作链。

单向依赖：stdlib / PySide6 / `juanjian_app` 服务层 / `.dialogs` / `.widgets` / `.preview` / `.history_view`
/ `.theme` / `.icons`；不 import `ui_qt.main_window`。
"""

from __future__ import annotations

import datetime as dt
import os
import queue
import threading
from typing import Any, Callable, Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import mineru_core as core
import paths
from juanjian_app import config as app_cfg
from juanjian_app import palette_search as app_palette
from juanjian_app import selfcheck_service as app_selfcheck

from . import icons, theme
from .dialogs import (AboutDialog, GuideDialog, OutputDirDialog, PrivacyDialog,
                      ShortcutsDialog)
from .history_view import HistoryView
from .preview import apply_preview_formats, preview_summary
from .theme import ThemeManager, app_font, mono_font
from .widgets import (AppButton, Card, CommandPalette, DataTable, Divider, InfoBar,
                      LinearProgress, Select, Sidebar, StagePipeline, StatusBar,
                      StatusDot, StepList, ToggleSwitch, TopBar)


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


class MainWindowShellMixin:
    """主窗壳层混入：视图构建 / 导航 / 主题 / 命令面板 / 其他窗口（自 MainWindow 拆出，2027-01-01）。"""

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
        except Exception:  # 兜底：非关键失败忽略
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
        except OSError as exc:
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
                if h.get("error"):
                    # P3-5：检索线程失败 → 在命令面板里显式给一条失败提示（不伪装成无命中）
                    items.append({
                        "group": "正文",
                        "label": "正文检索失败：%s" % str(h.get("error")),
                        "keywords": q, "dynamic": True,
                    })
                    continue
                path = h.get("path", "")
                items.append({
                    "group": "正文", "label": str(h.get("label", "")),
                    "keywords": q, "dynamic": True,
                    "callback": lambda path=path: self._open_file_path(path),
                })
            try:
                dlg.set_extra_items(items)
            except Exception:  # 兜底：非关键失败忽略
                pass

        def on_query(text: str) -> None:
            state["gen"] = int(state["gen"]) + 1
            state["pending_query"] = text or ""
            debounce.stop()
            try:
                dlg.set_extra_items([])
            except Exception:  # 兜底：非关键失败忽略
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
            except Exception:  # 兜底：异常降级，继续后续流程
                d = getattr(core, "OUTPUT_DIR", "")
        try:
            if d:
                os.makedirs(d, exist_ok=True)
                core.open_path(d)
                self._write_status("已打开输出目录：" + d)
                return
        except OSError as exc:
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
                except Exception:  # 兜底：失败时走默认分支（返回/继续）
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

    # ============================================================ 其他窗口 / 自检
    def _open_about_dialog(self) -> None:
        out_dir = ""
        try:
            out_dir = core.custom_output_dir() or ""
        except Exception:  # 兜底：异常降级，继续后续流程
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
                except Exception as exc:  # 兜底：异常降级，继续后续流程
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
