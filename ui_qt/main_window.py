# -*- coding: utf-8 -*-
"""卷见 Qt 主窗（UI 重构 Phase 3/4）：今日书案 / 文档解析 / 信息脱敏 / 操作记录。

- 业务走 juanjian_app 无头服务层（EngineController / run_parse_batch /
  ProgressTracker / desens_service / lifecycle / selfcheck_service）；
- 线程只碰队列，Qt 控件只在主线程由 QTimer 轮询更新；
- 工具窗（OCR 校阅台 / 主体复核台 / 卷宗速查）均为独立 Qt 子进程（`*_qt.py`），
  由本窗通过文件选择 + 子进程拉起并轮询退出状态；PDF 打码为内置 Qt 入口。旧 Tk 入口已退役。

模块结构（2027-01-01，P2 ② 拆分）：`MainWindow` 的方法按职责拆到三个混入类——
`main_window_shell`（视图构建 / 导航 / 命令面板 / 其他窗口）、
`main_window_tools`（工具窗启动 / 解析 / 引擎 / 轮询 / 关闭）、
`main_window_desens`（脱敏 / 规则 / 模型辅助 / 预览 / 刷新）；
本模块保留 `__init__` 与状态方法、`run_app` 入口，并显式重导出常量与混入类（同一对象）。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import queue
import sys
import threading
from typing import Any, Callable, Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import log_files
import mineru_core as core
import paths
import secure_store
from juanjian_app import config as app_cfg
from juanjian_app import desens_service as app_desens
from juanjian_app import engine_service as app_engine
from juanjian_app import manual_rules
from juanjian_app import parse_service as app_parse
from juanjian_app import single_instance as _single

from .app import APP_ICON, APP_NAME, create_application
from .pdf_redact_dialog import PdfRedactDialog
from .preview import PreviewDialog

from .main_window_shell import (  # noqa: F401  （壳层混入 + 常量拆到 main_window_shell.py；显式重导出保持 main_window.* 访问不变）
    LEVEL_ITEMS as LEVEL_ITEMS, TAG_COLORS as TAG_COLORS, VIEW_TITLES as VIEW_TITLES,
    MainWindowShellMixin as MainWindowShellMixin,
)
from .main_window_tools import (  # noqa: F401  （工具/引擎混入拆到 main_window_tools.py）
    MainWindowToolsMixin as MainWindowToolsMixin,
)
from .main_window_desens import (  # noqa: F401  （脱敏/模型混入拆到 main_window_desens.py）
    MainWindowDesensMixin as MainWindowDesensMixin,
)


class MainWindow(MainWindowShellMixin, MainWindowToolsMixin, MainWindowDesensMixin,
                 QtWidgets.QMainWindow):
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
        except (ImportError, AttributeError):  # 兜底：失败时走默认分支（返回/继续）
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
        except (TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
            return
        if w < 1040 or h < 660:
            return
        try:
            scr = QtGui.QGuiApplication.primaryScreen()
            if scr is not None:
                avail = scr.availableGeometry()
                w = min(w, max(1040, avail.width()))
                h = min(h, max(660, avail.height()))
        except Exception:  # 兜底：保存/写入失败不阻断主流程
            pass
        self.resize(w, h)

    def _save_window_size(self) -> None:
        try:
            if not self.isMinimized():
                self._cfg["win_w"] = int(self.width())
                self._cfg["win_h"] = int(self.height())
            app_cfg.save_gui_config(self._cfg)
        except (OSError, TypeError, ValueError) as exc:  # 兜底：保存/写入失败不阻断主流程，但留痕（P3-5）
            log_files.append_log("gui", "[窗口尺寸] 保存失败：%r" % (exc,), stamp=True)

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
        except Exception as exc:  # 兜底：保存/写入失败不阻断主流程，但留痕到 gui_errors.log（P3-5）
            log_files.append_log("gui", "[工作现场] 保存失败：%r" % (exc,), stamp=True)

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
        except (OSError, ValueError) as exc:  # 兜底：保存/写入失败不阻断主流程，但留痕（P3-5）
            log_files.append_log("gui", "[工作现场] 恢复失败，按空现场启动：%r" % (exc,),
                                 stamp=True)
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
