# -*- coding: utf-8 -*-
"""卷宗速查（Qt 版，UI 重构 Phase 5 第三个 / 最后一个迁移的工具窗）。

与旧 Tk 版同口径：
  - 命令行参数 ``--dir <案卷目录> --pdf <PDF 可多次> --state <状态文件>`` 完全沿用；
  - 状态文件默认仍为仓库根 ``home/quickfind_state.json``（DPAPI：recent_roots / geometry /
    compare_geometry / compare_split / compare_zoom / compare_follow / compare_topmost）；
  - 引擎全部沿用 ``quickfind``（取稿链 / FTS5 检索 / 上下文扩展 / 坐标层定位 / 页面缓存），不重写算法；
  - 入库 worker 线程只投 ``queue.Queue``，主线程 QTimer 轮询；切库推进 ``_lib_gen`` 代际并限时
    收掉旧 worker，任务入队即绑定库快照（root / index_path），旧库任务不会写进新库；
  - 预览里直接改校正稿：写回 ``OCR校正稿.md`` → ``index_document(force=True)`` 重建本卷索引 → 重跑搜索；
  - 独立对比窗（Ctrl+P）：左原文 + 右原页，分栏比例 / 整体缩放 / 跟随 / 置顶全部持久化。

模块结构（2027-01-01，P2 ② 拆分）：常量与纯函数 → `quickfind_util`；通用小组件 / `PageView` /
摘录渲染 → `quickfind_view`；独立对比窗 → `quickfind_compare`；`QuickFindWindow` 的方法按职责拆到
四个混入类——`quickfind_window_shell`（状态文件 / 三栏构建 / 比例 / 键盘·主题·拖放 / 消息循环·关闭）、
`quickfind_window_library`（库管理 / 入库任务）、`quickfind_window_search`（检索 / 结果分页 / 近似词）、
`quickfind_window_reading`（预览校正稿 / 选中命中与原页 / 复制打开 / 对比窗）。本模块保留 `__init__`
与 CLI 入口（`build_parser` / `run_app` / `main`），并在顶部显式重导出全部旧名字（同一对象）。
"""
from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6 import QtGui, QtWidgets

from .app import create_application
from .tool_window_base import ToolWindowBase

from .quickfind_util import (  # noqa: F401  （quickfind_util 拆分；显式重导出保持 quickfind.* 访问不变）
    BOX_COLOR as BOX_COLOR, DEFAULT_COMPARE_GEOMETRY as DEFAULT_COMPARE_GEOMETRY,
    DEFAULT_COMPARE_SPLIT as DEFAULT_COMPARE_SPLIT, DEFAULT_GEOMETRY as DEFAULT_GEOMETRY,
    DEFAULT_MAIN_SPLIT as DEFAULT_MAIN_SPLIT, KIND_FILTERS as KIND_FILTERS,
    KIND_LABELS as KIND_LABELS, SORT_OPTS as SORT_OPTS,
    MAX_SPLIT_RATIO as MAX_SPLIT_RATIO, MAX_ZOOM as MAX_ZOOM,
    MIN_MAIN_RATIOS as MIN_MAIN_RATIOS, MIN_SPLIT_RATIO as MIN_SPLIT_RATIO,
    MIN_ZOOM as MIN_ZOOM, RESULTS_LIMIT as RESULTS_LIMIT,
    RESULT_PAGE_SIZE as RESULT_PAGE_SIZE, SOURCE_LABELS as SOURCE_LABELS,
    WHY_LABELS as WHY_LABELS, ZOOM_BUCKETS as ZOOM_BUCKETS, _REPO_ROOT as _REPO_ROOT,
    _clipboard as _clipboard, _default_state_path as _default_state_path,
    _format_geometry as _format_geometry, _hex_rgb as _hex_rgb,
    _open_pdf_at_page as _open_pdf_at_page, _parse_geometry as _parse_geometry,
    _pil_to_qimage as _pil_to_qimage, _record_oplog as _record_oplog,
    _take_head_units as _take_head_units, _take_tail_units as _take_tail_units,
    _units_width as _units_width, citation_text as citation_text,
    copy_image_to_clipboard as copy_image_to_clipboard, fmt_progress as fmt_progress,
    make_hit_crop as make_hit_crop, snippet_segments as snippet_segments,
)

from .quickfind_view import (  # noqa: F401  （quickfind_view 拆分；显式重导出保持 quickfind.* 访问不变）
    ClickableFrame as ClickableFrame, CompareTextEdit as CompareTextEdit,
    PageView as PageView, ReadingTextEdit as ReadingTextEdit, ResultItem as ResultItem,
    render_reading as render_reading,
)

from .quickfind_compare import (  # noqa: F401  （quickfind_compare 拆分；显式重导出保持 quickfind.* 访问不变）
    CompareWindow as CompareWindow,
)

from .quickfind_window_shell import (  # noqa: F401  （壳层混入拆到 quickfind_window_shell.py）
    QuickFindWindowShellMixin as QuickFindWindowShellMixin,
)
from .quickfind_window_library import (  # noqa: F401  （库管理/入库混入拆到 quickfind_window_library.py）
    QuickFindWindowLibraryMixin as QuickFindWindowLibraryMixin,
)
from .quickfind_window_search import (  # noqa: F401  （检索混入拆到 quickfind_window_search.py）
    QuickFindWindowSearchMixin as QuickFindWindowSearchMixin,
)
from .quickfind_window_reading import (  # noqa: F401  （阅读/原页/复制混入拆到 quickfind_window_reading.py）
    QuickFindWindowReadingMixin as QuickFindWindowReadingMixin,
)


# =========================================================================
# 主窗口（本体：__init__ + CLI；方法见四个混入类）
# =========================================================================

class QuickFindWindow(QuickFindWindowShellMixin, QuickFindWindowLibraryMixin,
                      QuickFindWindowSearchMixin, QuickFindWindowReadingMixin,
                      ToolWindowBase):
    """卷宗速查主窗口（三栏）。测试时可注入 parse_fn / state_path 驱动。"""

    def __init__(self, *, root_dir: Optional[str] = None, pdfs: Optional[List[str]] = None,
                 state_path: Optional[str] = None, cache_root: Optional[str] = None,
                 parse_fn: Optional[Callable[..., Any]] = None, auto_scan: bool = True,
                 parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.state_path = state_path or ""
        self.cache_root = cache_root
        self.parse_fn = parse_fn
        self._confirm_switch = True
        self.state = self._load_state()
        self.lib: Optional[Dict[str, Any]] = None
        self.con: Any = None
        self.docs: List[Dict[str, Any]] = []
        self.doc_status: List[Dict[str, Any]] = []
        self.result: Any = None
        self.hits: List[Any] = []
        self.current_index = -1
        self.current_hit: Any = None
        self.current_page = 0
        self.current_blocks: Optional[List[Dict[str, Any]]] = None
        self.current_query = ""
        self.boxes: List[Dict[str, Any]] = []
        self._layouts: Dict[str, Any] = {}
        self.page_cache: Any = None
        self.render_scale = 2.0
        self.jobs: List[Dict[str, Any]] = []
        self._job_seq = 0
        self._ui_q: "queue.Queue[Tuple[Any, ...]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        # 切库/关窗时被取消但还没退出的旧 worker：不 join 卡 UI 线程，由 gen 隔离其事件
        self._retired_workers: List[threading.Thread] = []
        self._cancel_evt = threading.Event()
        # 索引写盘串行锁：后台入库写索引 vs 校正稿保存/刷新重建同一库时互斥
        self._index_lock = threading.RLock()
        self._lib_gen = 0          # 库代际：切库后旧 worker 的事件/任务不再影响新库
        self._search_raw_query = ""
        self._closing = False
        self.compare: Optional[CompareWindow] = None
        self._jobs_visible = False
        self._result_widgets: List[Dict[str, Any]] = []
        self._result_page = 0
        self._result_page_start = 0
        self._pager_visible = False
        self._filter_guard = False
        self._near_banner_label: Optional[QtWidgets.QLabel] = None
        self.reading_matches: List[str] = []
        # 预览里直接校正稿（写回 OCR校正稿.md 并重建本卷索引）
        self._edit_mode = False
        self._edit_doc_id = ""
        self._edit_blocks: List[Dict[str, Any]] = []
        self._edit_note_before = ""
        self.near_suggest: Any = None
        self._page_range: Tuple[Optional[int], Optional[int]] = (None, None)
        self._shortcuts: Dict[str, QtGui.QShortcut] = {}
        self._main_split = self._clamp_main_split(
            self.state.get("main_split") or DEFAULT_MAIN_SPLIT)
        self._main_split_adjusting = False

        self.setWindowTitle("卷见 · 卷宗速查")
        gw, gh = _parse_geometry(self.state.get("geometry") or DEFAULT_GEOMETRY, (1360, 860))
        self.resize(gw, gh)
        self.setMinimumSize(1040, 660)
        self.setAcceptDrops(True)
        self._build()
        self._bind_keys()
        self._start_poll()

        if root_dir or pdfs:
            base = root_dir or os.path.dirname(os.path.abspath(pdfs[0]))
            self.open_library(base, add_pdfs=(pdfs or None),
                              scan=(bool(root_dir) and not pdfs and auto_scan))


# ====================================================================== 入口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="卷宗速查（无文字层 PDF 卷宗的快速检索与定位）")
    parser.add_argument("--dir", default="", help="案卷目录：打开并扫描其下 PDF 入库")
    parser.add_argument("--pdf", action="append", default=[], help="PDF 路径（可多次）")
    parser.add_argument("--state", default="", help="状态文件路径（默认 home/quickfind_state.json）")
    return parser


def run_app(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else sys.argv[1:])
    app = create_application([sys.argv[0]], enable_exception_hook=True)
    win = QuickFindWindow(root_dir=(args.dir or None), pdfs=(args.pdf or None),
                          state_path=(args.state or _default_state_path()))
    win.show()
    return int(app.exec())


def main(argv: Optional[List[str]] = None) -> int:
    return run_app(argv)


if __name__ == "__main__":
    raise SystemExit(main())
