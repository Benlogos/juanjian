# 2026-12-31 卷宗速查「添加文件夹时窗口卡死 + 小窗弹跳 + Python 未响应」修复

## 现象（用户反馈）

在卷宗速查里点「打开文件夹…」选一个 18 份 PDF（约 470 MB）的案卷目录后：

- 主窗口不再响应（Windows 标「未响应」，状态栏停在「正在入库 18 份 PDF…」）；
- 屏幕上反复冒出几个标题为「卷见」、只有几十像素高的小窗，不停弹跳；
- 后台 `mineru parse` 仍在跑（日志照常推进），说明卡的是界面线程，不是解析。

## 根因

**1）进度卡清空时「先摘父、没先隐藏」→ 旧控件变成顶层小窗（主因）**

`QuickFindWindow._refresh_jobs_ui()` 每次刷新都 `_clear_layout(self._job_layout)` 把旧控件
`setParent(None)` + `deleteLater()` 再重建一整张进度卡（标题、取消按钮、每卷一行名/文案/进度条、提示）。

`_clear_layout` 只调了 `setParent(None)`，没先 `hide()`。如果控件刚 `add` 进布局、Qt 还没
来得及显示（`WA_WState_Hidden` 未置位），摘掉父级后它就成了一个「没被显式隐藏」的顶层窗口；
排队的 Show/Layout 事件一到，它就带着默认标题（Qt 用 `applicationName` → 「卷见」）弹出来。
`_drain_queue` 以前**每条事件**都调一次 `_refresh_jobs_ui()`：一轮事件里连来
`job`/`progress`/`job_done` 时就会连刷多次，上一轮的控件正好卡在「还没显示就被摘掉」的窗口期
→ 一串小窗反复弹跳。

**2）每轮事件重复重建 + 逐卷重算 sha256（放大器）**

- 每轮 `_drain_queue` 对每条进度事件都重建整张进度卡（18 个任务时一轮 ~60 个新控件），
  大量原生窗口的创建/销毁把界面线程埋在 C++ 事件处理里（实测 100ms 定时器被饿到 15 秒只跳 2 次）；
- `job_done` 每次都 `_reload_docs()` → `doc_status()` 对库里**每一卷**重算 `sha256_file`；
  18 卷 470 MB 时每完成一卷就把 UI 线程阻塞几百毫秒到数秒（越往后越慢）。

## 修法

| 位置 | 改动 |
| --- | --- |
| `ui_qt/quickfind.py::_clear_layout` | 清控件前先 `w.hide()` 再 `setParent(None)` + `deleteLater()`，杜绝「没被显式隐藏」的顶层小窗 |
| `ui_qt/quickfind.py::_refresh_recent` | 同上（空态切走后重建「最近打开的卷宗」行是同一个陷阱） |
| `ui_qt/quickfind.py::_drain_queue` | 一轮事件只在收尾重建一次进度卡、重读一次卷列表；进度文案/百分比没变不重建；`worker_done` 前先把 `docs_dirty` 落掉（「库内共 N 卷」要读最新） |
| `ui_qt/ocr_review.py::_render_bookmarks` / `_clear_reader` | 同 `_clear_layout`：先 `hide()` 再摘父（同类隐患，一并收掉） |
| `quickfind.py::sha256_file` | 按 `(规范化绝对路径, 字节数, mtime_ns)` 记忆化（最多 64 条），文件没动不再重复读盘算哈希；大小/时间变了自动失效 |

## 验证

- **最小复现**：仿 `_refresh_jobs_ui`（含嵌套 `addLayout`）连刷两次不跑事件循环 → 修复前
  `processEvents()` 后冒出 12 个可见顶层 `QLabel/QProgressBar/QPushButton`，修复后为 0。
- **整窗复现**（真实 `QuickFindWindow` + 18 份合成 PDF + 假解析器每 250ms 报进度）：
  修复前 100ms 心跳定时器从 10 次/秒掉到 15 秒 2 次（事件循环卡 5s + 43s），
  `topLevelWidgets()` 里同时挂着几十个 `AppButton/QLabel/QProgressBar` 可见顶层窗；
  修复后心跳稳定 10 次/秒、CPU 0.05s/s、顶层窗口只剩主窗本身。
- **回归测试**（新增 6 条）：`tests/test_qt_quickfind.py::IngestUiStormTests`
  （同一轮连刷不留顶层小窗 / 一轮只重建一次 + 只重读一次 / 文案没变不重建 /
  「最近卷宗」重建不留小窗）+ `tests/test_quickfind.py::ShaCacheTests`（命中缓存、改动后失效）。
- 全量单测：`python tools/test_runner.py` → **513 tests OK，ResourceWarning 0**；
  `tools/qt_smoke.py` 37/37；`tools/static_checks.py` 0 问题；ruff（E/W/B/F）通过。
