# -*- coding: utf-8 -*-
"""卷见单入口（B2-1 / UI 重构；旧 Tk 入口已退役）。

卷见.bat / 桌面快捷方式 / 离线安装器统一从这里启动 Qt 主窗
`ui_qt/main_window.py:run_app`。旧 Tk 界面代码已删除（退役），**不再有入口**：

- `--ui tk` / `JUANJIAN_UI=tk` / `JUANJIAN_TOOL_UI=tk` 均被忽略（仍启动 Qt，stderr 提示）；
- Qt 启动失败不再回退 Tk：写 home/logs/boot_error.log，弹原生提示框（或无对话框模式只写日志），
  以退出码 1 结束，避免用旧界面把真实问题藏起来。
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def legacy_tk_requested(argv=None) -> bool:
    """是否传了已退役的 --ui tk 或设置过旧 Tk 环境变量（仅用于提示，不改变启动目标）。"""
    args = list(argv if argv is not None else sys.argv[1:])
    val = ""
    for i, arg in enumerate(args):
        if arg == "--ui" and i + 1 < len(args):
            val = str(args[i + 1])
        elif str(arg).startswith("--ui="):
            val = str(arg).split("=", 1)[1]
    if val.strip().lower() == "tk":
        return True
    for key in ("JUANJIAN_UI", "JUANJIAN_TOOL_UI"):
        if os.environ.get(key, "").strip().lower() == "tk":
            return True
    return False


def choose_ui(argv=None) -> str:
    """兼容旧调用方：旧 Tk 回退已退役，一律返回 ``"qt"``。"""
    return "qt"


def _log_boot_error(text: str) -> None:
    """启动失败写 home/logs/boot_error.log（pythonw 无控制台，不留痕用户只会以为双击没反应）。"""
    try:
        import datetime
        import paths
        folder = paths.log_dir()
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "boot_error.log"), "a", encoding="utf-8") as handle:
            handle.write("[%s] %s\n" % (
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:  # 兜底：非关键失败忽略
        pass


def _show_boot_failure(message: str) -> None:
    """写日志 + stderr + 原生提示框（JUANJIAN_QT_NO_DIALOG=1 时不弹框，便于自动化测试）。"""
    _log_boot_error(message)
    try:
        sys.stderr.write(message + "\n")
    except Exception:  # 兜底：非关键失败忽略
        pass
    if os.environ.get("JUANJIAN_QT_NO_DIALOG") == "1":
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None,
                "卷见界面启动失败：\n%s\n\n请重新安装依赖或查看日志后重试。\n"
                "（旧 Tk 界面已退役，不再自动回退）" % str(message)[:1200],
                "卷见启动失败", 0x10)
        except (ImportError, OSError, AttributeError):  # 兜底：非关键失败忽略
            pass


def _run_qt(argv) -> int:
    from ui_qt.main_window import run_app as _qt_run_app
    return _qt_run_app(list(argv))


def run(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv)
    if legacy_tk_requested(args[1:]):
        try:
            sys.stderr.write(
                "提示：旧 Tk 界面已退役，--ui tk / JUANJIAN_UI=tk / JUANJIAN_TOOL_UI=tk "
                "不再生效；本次仍启动 Qt 界面。\n")
        except Exception:  # 兜底：非关键失败忽略
            pass
    try:
        return int(_run_qt(args))
    except SystemExit:
        raise
    except Exception as exc:  # 兜底：异常降级，继续后续流程
        import traceback
        _show_boot_failure(
            "Qt 界面启动失败：" + repr(exc) + "\n" + traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(run(sys.argv))
