# -*- coding: utf-8 -*-
"""自检子进程封装（Qt-free / 无 Tk）。

要点：
  - 调 ``selfcheck.py`` 时在 Windows 上必须带 ``CREATE_NO_WINDOW`` + 隐藏
    ``STARTUPINFO``，否则 pythonw 下会闪黑框；
  - 统一 UTF-8 环境与超时；失败信息由调用方展示。
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Any, Callable, Dict, Optional, Tuple


def hidden_process_kwargs(os_name: Optional[str] = None,
                          subprocess_mod: Any = subprocess) -> Dict[str, Any]:
    """Windows 下不弹控制台窗口的 Popen/run 关键字参数。"""
    kw: Dict[str, Any] = {}
    if (os_name or os.name) == "nt":
        kw["creationflags"] = getattr(subprocess_mod, "CREATE_NO_WINDOW", 0x08000000)
        try:
            si = subprocess_mod.STARTUPINFO()
            si.dwFlags |= subprocess_mod.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            kw["startupinfo"] = si
        except Exception:  # 兜底：异常降级，继续后续流程
            kw.pop("creationflags", None)
    return kw


def selfcheck_command(root: Optional[str] = None,
                      python_exe: Optional[str] = None) -> list:
    if root is None:
        try:
            import mineru_core as core
            root = core.MINERU_ROOT
        except (ImportError, AttributeError):  # 兜底：异常降级，继续后续流程
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [python_exe or sys.executable, "-u", os.path.join(root, "selfcheck.py")]


def run_selfcheck(root: Optional[str] = None, python_exe: Optional[str] = None,
                  timeout: int = 240,
                  runner: Optional[Callable[..., Any]] = None,
                  env: Optional[Dict[str, str]] = None
                  ) -> Tuple[str, int]:
    """同步跑 selfcheck.py，返回 (输出 stdout+stderr, 退出码)。"""
    run = runner or subprocess.run
    if root is None:
        try:
            import mineru_core as core
            root = core.MINERU_ROOT
        except (ImportError, AttributeError):  # 兜底：异常降级，继续后续流程
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    child_env = dict(env if env is not None else os.environ)
    child_env["PYTHONIOENCODING"] = "utf-8"
    kw = hidden_process_kwargs()
    r = run(selfcheck_command(root, python_exe),
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", cwd=root, timeout=timeout, env=child_env, **kw)
    return ((r.stdout or "") + (r.stderr or ""), int(r.returncode))
