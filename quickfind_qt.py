# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版独立进程入口，UI 重构 Phase 5）。

入口参数：--dir <案卷目录> --pdf <PDF 可多次> --state <状态文件，默认 home/quickfind_state.json>

旧 Tk 版已删除（退役）；本脚本由主窗拉起或直接运行。
"""
from __future__ import annotations

import sys

from ui_qt.quickfind import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
