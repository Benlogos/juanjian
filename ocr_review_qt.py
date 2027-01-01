# -*- coding: utf-8 -*-
"""OCR 图文校阅台（Qt 版独立进程入口，UI 重构 Phase 5）。

入口参数：--md <Markdown稿> --pdf <原PDF> --store <OCR校阅记录.json> \
    --outdir <导出目录> --cache-dir <页面缓存目录> [--layout <MinerU解析JSON>]

旧 Tk 版已删除（退役）；本脚本由主窗拉起或直接运行。
"""
from __future__ import annotations

import sys

from ui_qt.ocr_review import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
