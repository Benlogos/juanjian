# 速查三栏默认 1:1 可拖 + Qt 自动冒烟（qt_smoke）（2026-12-30 晚）

- 触发：维护者 20:49 —— ① 速查页面「纯文字区太大、原页太窄」，要求文字:原页默认回到 1:1，或干脆三个工作区（搜索结果 / 纯文字 / 原页）之间都能拖（旧 Tk 能调）；② 继续做 `qt_smoke`。

## 一、速查三栏：默认 1:1 + 三条分隔条都能拖

### 原来为什么不一比一

`_build_main` 用的是 `QHBoxLayout`：左检索栏 `setFixedWidth(304)`、右原页栏 `setFixedWidth(304)`、中间摘录 `addWidget(mid, 1)` —— 左右写死，中间把窗口剩余宽度全吃掉。宽屏（2000px+）下摘录能到 ~1400px、原页还是 304px，正是截图里的比例。

### 改成

- `main_frame` 换成水平 `QSplitter`（`main_splitter`，handleWidth 5，不可折叠），三栏挂进去：检索（min 220 / max 520）、摘录（min 320）、原页（min 280）；**不设 stretch 因子**（设成相等会被 QSplitter 布局时按等分重排，把 setSizes 的比例冲掉——踩过一次）。
- **默认比例** `DEFAULT_MAIN_SPLIT = (0.18, 0.41, 0.41)`：检索占 18%，摘录与原页 **1:1**。
- 比例规整 `_clamp_main_split`：每栏下限 `MIN_MAIN_RATIOS = (0.12, 0.25, 0.22)`；先抬到下限，再把「高出下限的部分」按比例缩放到剩余空间（保证规整后仍 ≥ 下限）；和已≈1（±0.01）就原样保留（避免 0.2/0.5515/0.2486 读回来变另一串小数）。
- 拖动任一分隔条：`splitterMoved → _on_main_splitter_moved` 算占比，写 `state["main_split"]`（4 位小数）并 `_save_state()`；无实质变化（<0.004）不写盘。
- 显示/缩放窗口/从空态切回主框架都会按比例重排：`showEvent` + 防抖 60ms 的 `resizeEvent` + `open_library` 切栈后 `singleShot(0, _apply_main_split)`。
- 状态文件读写 `main_split`（`_load_state` 里按 `_clamp_main_split` 规整；旧状态没有该键给默认值，不破坏旧 `quickfind_state.json`）。
- 对外 `set_main_split(values, save=True)` 便于脚本/测试设置比例。

### 回归

`tests/test_qt_quickfind.py::Review2QuickFindTests.test_main_columns_default_half_half_and_draggable`：
默认三栏都在且摘录/原页差 ≤ 窗口 3%；分隔条句柄存在；拖动后 `state["main_split"]` 更新；新窗口读同一状态文件恢复自定义比例；极端输入被夹回下限（`[0.02,0.96,0.02]` → 每栏 ≥ 下限）。

## 二、`tools/qt_smoke.py`：Qt 全链路离屏冒烟

- 背景：`tools/ui_smoke.py` 只覆盖旧 Tk；Qt（v0.11.0 起默认入口）此前只有单测里的 `processEvents()`，没有「真 show + 真 `app.exec()` + QTimer 轮询真跑起来」的冒烟。
- 结构：父进程逐个场景起**子进程**（各自全新 `QApplication` + 真 `app.exec()`，免单例/事件循环互相污染），默认 `QT_QPA_PLATFORM=offscreen`（可 `--platform windows`）；`MINERU_HOME`/状态文件/合成 PDF 全隔离在临时目录（默认 `WB_TMP/qt_smoke`，不动真实 home）。
- 四场景 37 项检查（本机 6s）：
  - `main`（12）：启动落今日书案；四视图切换 + 顶栏面包屑；日志按钮开合；主题切换即时生效并切回；轮询一轮不抛错；随后 `shutdown_now()`。
  - `entity`（9）：`demo_documents` 载入、候选表行数、点选候选、右键菜单、**忙碌态菜单全部停用 / 忙碌等待窗 X·Esc 关不掉 / 结束后等待窗关闭**（第二轮 P1-9 回归）、轮询不抛错、`shutdown(force=True)`。
  - `ocr`（7）：两页样本 + 合成原页图；正文+表格编辑框建好；改字 `save_page` 写入校阅记录；`clear_current` 撤销且不被自动提交复活（P1-7 回归）；翻页后当前项清空（P2）；轮询不抛错。
  - `quickfind`（9）：合成 PDF + 假解析器走完**入库队列**→搜索命中→结果控件→**三栏都挂且摘录/原页≈1:1**（本批改动）→进/出编辑校正稿→轮询不抛错→关窗收尾。
- CI：`ci.yml` 的 `test` job 在 `test_runner.py` 之后加一步 `python tools/qt_smoke.py`。
- 回归：`tests/test_review2_qt_regressions.py::QtSmokeEntryTests`（子进程跑 `--case main` 必须 0 退出，防脚本被改坏）。

## 三、验证

| 项 | 结果 |
|---|---|
| `tools/qt_smoke.py` | **37/37**（main 12 / entity 9 / ocr 7 / quickfind 9），~6s |
| 相关单测 | test_qt_quickfind + test_review2_qt_regressions + test_dependency_governance = 56 项 OK |
| static_checks | 140 个 `.py`，0 问题 |
| 全量 unittest | 见收口日志（本轮新增 2 项回归：三栏分栏 + qt_smoke 入口） |
