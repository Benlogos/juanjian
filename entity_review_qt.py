# -*- coding: utf-8 -*-
"""主体复核台（Qt 版独立进程入口，UI 重构 Phase 5）。

入口参数：--demo / --md <文件...> / --registry <映射.json> / --trial-dir <目录> / --recall-v2

旧 Tk 版已删除（退役）；本脚本由主窗拉起或直接运行。
"""
from __future__ import annotations

import sys

from ui_qt.entity_review import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
