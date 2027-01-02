# -*- coding: utf-8 -*-
"""卷见 Qt 组件画廊（UI 重构 Phase 2 验收工具）。

用法（仓库根）::

    env\\Scripts\\python.exe tools\\qt_gallery.py
    env\\Scripts\\python.exe tools\\qt_gallery.py --theme dark --shot F:\\tmp\\gallery_dark.png
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6 import QtCore, QtWidgets  # noqa: E402

from ui_qt import theme as qt_theme  # noqa: E402
from ui_qt.app import create_application  # noqa: E402
from ui_qt.widgets import (AppButton, Card, CheckBox, CommandPalette, DataTable,  # noqa: E402
                           EmptyState, InfoBar, Input, LinearProgress,
                           ModalDialog, Pill, Select, Sidebar,
                           StagePipeline, StatusBar, StepList, Toast, ToggleSwitch, TopBar)


class GalleryWindow(QtWidgets.QMainWindow):
    def __init__(self, theme_name: str = "light") -> None:
        super().__init__()
        self.setWindowTitle("卷见 · Qt 组件画廊")
        self.resize(1280, 900)
        self._theme_name = theme_name
        self._build()
        self.theme_btn.setText("切换浅色" if theme_name == "dark" else "切换深色")
        self.topbar.theme_btn.setText("浅色" if theme_name == "dark" else "深色")

    def _build(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QtWidgets.QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.add_section("工作台")
        for key, text, ic in (("home", "今日书案", "home"), ("parse", "文档解析", "file-text"),
                              ("desens", "信息脱敏", "shield")):
            self.sidebar.add_item(key, text, ic)
        self.sidebar.add_section("工具")
        for key, text, ic in (("ocr", "OCR 校阅台", "file-text"), ("entity", "主体复核台", "shield"),
                              ("redact", "PDF 打码", "lock"), ("quickfind", "卷宗速查", "search")):
            self.sidebar.add_item(key, text, ic)
        self.sidebar.add_section("其他")
        self.sidebar.add_item("history", "操作记录", "history", footer=True)
        self.sidebar.add_item("selfcheck", "运行自检", "check", footer=True)
        self.sidebar.add_item("about", "关于卷见", "info", footer=True)
        self.sidebar.set_active("home")
        self.sidebar.itemClicked.connect(self.sidebar.set_active)
        outer.addWidget(self.sidebar)

        right = QtWidgets.QWidget()
        outer.addWidget(right, 1)
        col = QtWidgets.QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.topbar = TopBar()
        self.topbar.set_crumb("今日书案", "组件画廊 · Phase 2")
        col.addWidget(self.topbar)
        self.topbar.theme_btn.clicked.connect(self._toggle_theme)
        self.topbar.search_btn.clicked.connect(self._show_palette)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        content = QtWidgets.QWidget()
        content.setContentsMargins(0, 0, 0, 0)
        lay = QtWidgets.QVBoxLayout(content)
        lay.setContentsMargins(18, 14, 18, 18)
        lay.setSpacing(12)
        scroll.setWidget(content)
        col.addWidget(scroll, 1)
        self.status = StatusBar()
        self.status.set_left("就绪 · 本地离线")
        self.status.set_right("卷见 v%s · PySide6 %s" % (
            getattr(__import__("version"), "__version__", ""),
            getattr(__import__("PySide6"), "__version__", "")))
        col.addWidget(self.status)

        # ---- 页头
        head = QtWidgets.QHBoxLayout()
        title_col = QtWidgets.QVBoxLayout()
        title_col.setSpacing(2)
        title = QtWidgets.QLabel("今日书案")
        title.setProperty("role", "h1")
        sub = QtWidgets.QLabel("组件画廊 · 浅/深主题即时切换 · 100% / 125% / 150% DPI 走查")
        sub.setProperty("role", "muted")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        head.addLayout(title_col, 1)
        self.theme_btn = AppButton("切换深色", variant="subtle", size="small")
        self.theme_btn.clicked.connect(self._toggle_theme)
        head.addWidget(self.theme_btn)
        lay.addLayout(head)

        # ---- 流水线卡片
        card = Card("案件处理进度",
                    "六阶段流水线：导入 → 解析 → 校阅 → 脱敏 → 复核 → 打码导出；当前停在「脱敏」",
                    pad=16)
        self.pipeline = StagePipeline(states=["done", "done", "done", "now", "ready", "todo"])
        card.add(self.pipeline)
        lay.addWidget(card)

        # ---- 表格 + 步骤清单
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(12)
        table_card = Card("最近文书", "真实队列接入 Phase 3；此处展示表格密度、状态色与空态", pad=14)
        table_card.setMinimumHeight(250)
        self.table = DataTable(
            ["文书", "阶段", "状态", "更新时间"],
            [["诉讼文书卷.pdf", "脱敏", ("进行中 · 42%", "accent"), "14:02"],
             ["证据材料卷.pdf", "校阅", ("已完成", "success"), "13:48"],
             ["证据卷 2.pdf", "解析", ("已完成", "success"), "13:30"],
             ["补充材料.pdf", "解析", ("排队中", "muted"), "13:29"],
             ["庭审笔录.pdf", "导入", ("待处理", "muted"), "13:28"]],
            empty_text="暂无文书 — 把 PDF 拖进来开始")
        self.table.select_row(0)
        table_card.add(self.table, 1)
        row2.addWidget(table_card, 3)

        side_card = Card("阶段清单", "每步状态与说明", pad=14)
        side_card.setMinimumWidth(270)
        steps = StepList()
        steps.add_item("导入", "5 份文书已进入队列", "done")
        steps.add_item("解析", "MinerU 本地引擎 · 4 份完成", "done")
        steps.add_item("校阅", "OCR 校阅台 · 1 份已接受", "done")
        steps.add_item("脱敏", "规则 + 本地模型辅助", "now")
        steps.add_item("复核", "主体归并 / 逐条确认", "todo")
        steps.add_item("打码导出", "栅格化覆盖 + 自检", "todo")
        side_card.add(steps)
        row2.addWidget(side_card, 1)
        lay.addLayout(row2)

        # ---- 按钮与状态
        btn_card = Card("按钮、状态与提示", "主操作每屏一个；危险操作需二次确认", pad=14)
        brow = QtWidgets.QHBoxLayout()
        brow.setSpacing(8)
        for text, variant in (("开始解析", "primary"), ("预览改动", "default"),
                              ("复制引用", "subtle"), ("取消", "ghost"),
                              ("查看", "soft"), ("清空队列", "danger")):
            brow.addWidget(AppButton(text, variant=variant))
        brow.addStretch(1)
        brow.addWidget(AppButton("次要操作", variant="subtle", size="small"))
        btn_card.add(self._wrap(brow))
        prow = QtWidgets.QHBoxLayout()
        prow.setSpacing(8)
        for text, variant in (("已完成", "success"), ("进行中", "accent"),
                              ("待处理", "neutral"), ("需注意", "warn"),
                              ("有风险", "danger")):
            prow.addWidget(Pill(text, variant))
        prow.addStretch(1)
        btn_card.add(self._wrap(prow))
        btn_card.add(InfoBar("解析完成：4 份文书已生成 Markdown；1 份失败可重试。",
                             title="解析队列", variant="info"))
        btn_card.add(InfoBar("残留自检未通过：原值仍可检出 1 项，详见说明文件。",
                             title="安全自检", variant="warn"))
        btn_card.add(InfoBar("文字层已清空，自检通过；建议人工复核后再外发。",
                             title="打码自检", variant="success"))
        lay.addWidget(btn_card)

        # ---- 表单 + 进度
        row3 = QtWidgets.QHBoxLayout()
        row3.setSpacing(12)
        form_card = Card("表单与控件", "输入框 / 下拉 / 开关 / 复选 / 进度", pad=14)
        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignLeft)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        lbl = QtWidgets.QLabel("检索词")
        lbl.setProperty("role", "field")
        self.input = Input("输入原话、人名、金额、卡号…")
        form.addRow(lbl, self.input)
        lbl2 = QtWidgets.QLabel("输出档位")
        lbl2.setProperty("role", "field")
        self.select = Select(["基础（快）· 清晰印刷体", "精细（慢）· 版面复杂时用"])
        form.addRow(lbl2, self.select)
        self.toggle = ToggleSwitch("解析完成后自动打开输出目录", checked=True)
        form.addRow(QtWidgets.QLabel(""), self.toggle)
        self.check = CheckBox("保留法院 / 检察院等机构名（勾上才脱敏）", checked=False)
        form.addRow(QtWidgets.QLabel(""), self.check)
        self.progress = LinearProgress(42)
        form.addRow(QtWidgets.QLabel("当前进度"), self.progress)
        form_card.body.addLayout(form)
        row3.addWidget(form_card, 2)

        empty_card = Card("空态与反馈", "空列表提示、Toast、Dialog/Drawer 入口", pad=14)
        empty_wrap = QtWidgets.QFrame()
        empty_wrap.setObjectName("EmptyWell")
        empty_wrap.setMinimumHeight(150)
        ew = QtWidgets.QVBoxLayout(empty_wrap)
        ew.addWidget(EmptyState("还没有待脱敏文件", "把 Markdown 或 PDF 拖进窗口即可开始", "file-text"))
        empty_card.add(empty_wrap)
        ab = QtWidgets.QHBoxLayout()
        ab.setSpacing(8)
        b_toast = AppButton("显示 Toast", variant="subtle", size="small")
        b_toast.clicked.connect(self._show_toast)
        b_modal = AppButton("确认对话框", variant="subtle", size="small")
        b_modal.clicked.connect(self._show_modal)
        ab.addWidget(b_toast)
        ab.addWidget(b_modal)
        ab.addStretch(1)
        empty_card.add(self._wrap(ab))
        row3.addWidget(empty_card, 1)
        lay.addLayout(row3)
        lay.addStretch(1)

    @staticmethod
    def _wrap(layout: QtWidgets.QLayout) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        w.setLayout(layout)
        return w

    def _toggle_theme(self) -> None:
        target = "dark" if self._theme_name == "light" else "light"
        self._apply_theme(target)

    def _apply_theme(self, name: str) -> None:
        self._theme_name = name
        manager = getattr(QtWidgets.QApplication.instance(), "_theme_manager", None)
        if manager is not None:
            manager.apply(name, save=False)
        self.theme_btn.setText("切换浅色" if name == "dark" else "切换深色")
        self.topbar.theme_btn.setText("浅色" if name == "dark" else "深色")

    def _show_toast(self) -> None:
        Toast.show_message(self, "已复制引用：《诉讼文书卷》第 34 页", variant="success", ms=1600)

    def _show_modal(self) -> None:
        ModalDialog.confirm(self, "清空队列？", "队列中 3 份待处理文书会被移除，已完成的产物不受影响。",
                            ok_text="清空", cancel_text="取消", danger=True)

    def _show_palette(self) -> None:
        dlg = CommandPalette(self)
        dlg.set_items([
            {"group": "视图", "label": "今日书案", "shortcut": "G H", "callback": lambda: None},
            {"group": "文档解析", "label": "添加文件…", "shortcut": "Ctrl O", "callback": lambda: None},
            {"group": "信息脱敏", "label": "预览改动", "shortcut": "", "callback": lambda: None},
            {"group": "工具", "label": "打开卷宗速查", "shortcut": "", "callback": lambda: None},
        ])
        dlg.exec()


def run_gallery(theme_name: str = "light", shot_path: str = "",
                width: int = 1280, height: int = 900) -> dict:
    app = create_application([sys.argv[0]], theme_name=theme_name,
                             enable_exception_hook=False)
    win = GalleryWindow(theme_name)
    win.resize(width, height)
    info = {"theme": theme_name, "size": [width, height],
            "dpr": float(app.primaryScreen().devicePixelRatio()) if app.primaryScreen() else 0,
            "platform": app.platformName(),
            "font": qt_theme.font_family()}
    if shot_path:
        win.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        win.show()
        for _ in range(4):
            app.processEvents()
        pix = win.grab()
        os.makedirs(os.path.dirname(os.path.abspath(shot_path)), exist_ok=True)
        info["shot"] = os.path.abspath(shot_path)
        info["saved"] = bool(pix.save(shot_path))
        info["shot_size"] = [pix.width(), pix.height()]
        win.close()
        app.processEvents()
    return info


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="卷见 Qt 组件画廊")
    ap.add_argument("--theme", choices=("light", "dark"), default="light")
    ap.add_argument("--shot", default="", help="保存整窗截图到 PNG")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.shot:
        info = run_gallery(args.theme, args.shot, args.width, args.height)
        print(info)
        return 0 if info.get("saved") else 1
    app = create_application([sys.argv[0]], theme_name=args.theme,
                             enable_exception_hook=False)
    win = GalleryWindow(args.theme)
    win.resize(args.width, args.height)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
