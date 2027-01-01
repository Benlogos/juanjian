# 2026-12-31 上午：三工具窗公共基类 `ToolWindowBase`（同构抽取）

> 维护者指令：真实卷宗已亲自逐一实验、暂未发现明显 bug；剩下先做「同构三窗公共基类」（DeTars 明文 + user_keep 加密放一起处理；Tk 退役在基类之后）。

## 1. 抽了什么（`ui_qt/tool_window_base.py`，新增 220 行）

`ui_qt/tool_window_base.py` 提供 `ToolWindowBase(QtWidgets.QMainWindow)` + 迁入的 `BusyDialog` + 公共 `get_clipboard()`：

| 公共能力 | 基类实现 | 三窗原来 |
|---|---|---|
| 后台事件轮询 | `_start_poll(interval=100)` / `_stop_poll()` / `_poll_events()` 统一判 `_destroyed` 并 `try/except`；子类实现 `_on_poll()` | 三窗各自 new QTimer、各自 guard |
| 生命周期清理 | `_cleanup()` 统一：置 `_destroyed`、停轮询、`allow_close` 后关等待窗、恢复箭头光标、调 `_on_cleanup()`；重复调用幂等 | entity/ocr 各写一份；quickfind closeEvent 里手写 |
| 状态栏 / 剪贴板 | `_set_status(text)`（写 `status_label`，安全空判）、`_set_clipboard(text, note="")`（走 `_clipboard_instance()`，默认 `get_clipboard()` 缓存包装对象） | 三窗重复；quickfind 的 `_clipboard()` 保留为模块别名并委托 `get_clipboard()`（测试仍可 patch `ui_qt.quickfind._clipboard`） |
| 忙碌等待窗 | `BusyDialog` 迁入基类模块；`_set_busy(value, message)` 统一禁/启 `_busy_controls` 与 `table`、显隐等待窗、切换光标、调 `_on_busy_changed()` | 只有 entity 有（整段 70 行 + `_set_busy` 34 行） |
| 主题切换回调 | `changeEvent` 统一在 PaletteChange/StyleChange 时触发 `_on_theme_changed()`（带 `_theme_refreshing` 防重入） | 只有 quickfind 自己接 `changeEvent` 链路，另两窗没有统一入口 |

## 2. 三窗改动

- **`EntityReviewWindow`**：继承 `ToolWindowBase`；删除本地 `BusyDialog` 类与 `_set_busy` / `_set_status` 重复实现；`_on_poll` 保留原事件消费；`_on_cleanup` 只留 `TrialRecorder.finalize`；`_on_busy_changed` 调 `_refresh_decision_buttons()`；`__init__` 不再手写 `busy/wait_dialog/_busy_controls/_destroyed/_allow_close` 与 QTimer。
- **`OcrReviewWindow`**：继承基类；`_on_poll` 留质量线索事件队列；`_on_cleanup` 留质量线索线程取消/join + 关导出结果窗；`_set_status` 重复实现删除；轮询/清理/`_destroyed` 走基类。
- **`QuickFindWindow`**：继承基类；`_on_poll` 留 `_closing` 判断 + `_drain_queue()`；`closeEvent` 用 `_stop_poll()` 并在末尾 `_cleanup()`；删除重复 `_set_status` / `_set_clipboard`，新增 `_clipboard_instance`（调模块 `_clipboard()`）与 `_on_theme_changed`（调 `_refresh_theme`）。
- 删除重复约 **195 行**（三窗合计 +28/−195），基类 +220 行 + 测试 +120 行；业务逻辑、快捷键、关闭前确认、各自事件队列语义不变。

## 3. 测试

- 新增 `tests/test_tool_window_base.py` 5 项：
  1. 轮询定时器启动/销毁后 `_poll_events` 空操作/`_cleanup` 幂等；
  2. 状态栏与剪贴板 helper；
  3. `BusyDialog` 不能被用户关闭 + `_set_busy` 禁/启控件与 `table` + 释放后恢复；
  4. `StyleChange` 事件触发 `_on_theme_changed`；
  5. 三窗均继承 `ToolWindowBase`，且 `_poll_events/_cleanup/_start_poll/_set_status/_set_clipboard/_set_busy` 复用基类实现（防再复制回去）。

## 4. 验证

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` 全量 | **657 tests OK**，ResourceWarning **0**（原 652 + 5 新增） |
| `tools/static_checks.py` | 145 个 `.py`，0 问题 |
| `tools/qt_smoke.py` | 37/37 |
| `selfcheck.py` | 51/51 |
| `tools/release_check.py --profile repo` | 通过 |
| `tools/make_release_matrix.py --check` / `make_hashed_locks.py --check` | 一致 / 通过 |

## 5. 下一步（按维护者排的序）

1. **Tk 退役**（公共基类之后）：旧 Tk 主窗/三工具窗回退路径收口（`--ui tk` / `JUANJIAN_TOOL_UI=tk` 与 `mineru_gui.py` 归档，具体范围再确认）。
2. **安全边界一起处理**：DeTars 候选/断点文件（`.detars.json` / `.part.jsonl` / `.progress`）明文加密方案（`detars_bridge` / `detars_cli` 两侧同步协议）+ `user_keep.txt` 是否加密（产品口径）。
3. 真实卷宗人工走查维护者已完成一轮、暂未发现明显 bug。
