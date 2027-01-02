# -*- coding: utf-8 -*-
"""Qt 应用启动辅助：高 DPI、图标、字体、主题、异常落盘、单实例。"""
from __future__ import annotations

import os
import sys
import traceback
from typing import List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import paths
import version
from juanjian_app import single_instance as _single

from .theme import ThemeManager, app_font

APP_NAME = "卷见"
ORG_NAME = "JuanJian"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_ICON = os.path.join(REPO_ROOT, "juanjian.ico")


def _error_log_path() -> str:
    return os.path.join(paths.home_dir(), "logs", "gui_errors.log")


def log_error(text: str) -> None:
    """把 Qt/界面异常写进 gui_errors.log（与旧 Tk 壳同一位置约定）。"""
    try:
        p = _error_log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            import time
            fh.write("\n===== %s =====\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except (OSError, ImportError):  # 兜底：非关键失败忽略
        pass


def _qt_excepthook(exc_type, exc, tb) -> None:
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    log_error(text)
    try:
        if os.environ.get("JUANJIAN_QT_NO_DIALOG") != "1" and QtWidgets.QApplication.instance():
            QtWidgets.QMessageBox.critical(
                None, "界面操作出错",
                "界面操作出错：%s: %s\n\n完整堆栈已写入日志。\n规则脱敏等核心功能不受影响。"
                % (getattr(exc_type, "__name__", exc_type), exc))
    except Exception:  # 兜底：非关键失败忽略
        pass


def install_exception_hook() -> None:
    sys.excepthook = _qt_excepthook


def setup_high_dpi() -> None:
    """Qt6 默认启用高 DPI；显式设置 PassThrough 避免 125%/150% 被取整成 1x/2x。"""
    try:
        QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:  # 兜底：非关键失败忽略
        pass


def apply_app_identity(app: QtWidgets.QApplication) -> None:
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setApplicationVersion(str(getattr(version, "__version__", "")))
    if os.path.isfile(APP_ICON):
        try:
            app.setWindowIcon(QtGui.QIcon(APP_ICON))
        except Exception:  # 兜底：非关键失败忽略
            pass
    app.setFont(app_font(13))


def create_application(argv: Optional[List[str]] = None, *,
                       theme_name: Optional[str] = None,
                       enable_exception_hook: bool = True
                       ) -> QtWidgets.QApplication:
    """创建（或复用）QApplication 并应用主题/字体/图标/异常钩子。"""
    existing = QtWidgets.QApplication.instance()
    if existing is not None:
        app = existing
    else:
        setup_high_dpi()
        app = QtWidgets.QApplication(list(argv) if argv is not None else sys.argv[:1])
    apply_app_identity(app)
    manager = ThemeManager(app, initial=theme_name)
    manager.apply(theme_name or manager.theme, save=False)
    # 保留引用，防止 ThemeManager 被回收
    app._theme_manager = manager  # type: ignore[attr-defined]
    if enable_exception_hook:
        install_exception_hook()
    return app


def acquire_single_instance() -> bool:
    return _single.acquire()
