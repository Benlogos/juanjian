# 卷见 UI 重构 Phase 1：无头应用服务层抽取

- 日期：2026-12-30
- 基线：Phase 0 结束提交（`d249627` 后工作区干净）
- 依赖：**按选型 B，本阶段未安装 PySide6、未改 `env/` / requirements / 打包**；旧 Tk 界面继续默认入口。
- 新增包：`juanjian_app/`（Qt-free / 无 Tk，不导入 tkinter 或 PySide6）
- 新增测试：`tests/test_app_services.py`（17 个无头测试，不启动 Tk）

## 1. 交付模块与职责

| 模块 | 内容 |
|---|---|
| `juanjian_app/config.py` | `gui.json` 读写、`close_action` 规范化/读写、`界面设置.json` 主题读取/写入、`workbench_state.json` 载荷构建与清洗（丢失文件剔除、半截状态退回待处理、未知视图回 home、last_redact/last_tool 校验） |
| `juanjian_app/engine_service.py` | `EngineController`：探测节流（首轮/未知 GPU 才 detail）、detail 请求合并、后台探测线程/异常兜底、状态合并（快路径保留上次 GPU、停止作废 GPU、status_key/mem/gpu_text 产出）、动作后状态反馈辅助 |
| `juanjian_app/parse_service.py` | `pending_paths`、进度文案 `format_progress`、`ProgressTracker`（25% 日志节流 + 每秒心跳 + reset/finish）、`run_parse_batch` 后台批量 worker（多文件、取消剩余标已取消、异常转「失败 · 异常」、进度/结果/完成队列协议） |
| `juanjian_app/desens_service.py` | `opts_fingerprint`、`build_desens_opts`（模式/层级/开关/手工清单+自定义词合并）、`preview_result_decision`（过期请求 / 选项变更重算 / 展示）、`run_preview_worker`、`run_desens_worker`（主线程快照 opts → 后台执行 → status/stat/done 事件）、`format_stat_messages`、`stat_summary` |
| `juanjian_app/selfcheck_service.py` | `selfcheck.py` 命令构造、Windows 隐藏子进程参数（`CREATE_NO_WINDOW` + 隐藏 `STARTUPINFO`）、UTF-8 环境、`run_selfcheck` 同步封装 |
| `juanjian_app/tool_windows.py` | 校阅台/复核台/速查子进程记录（最近 20 条）、结束标记、轮询日志/异常退出提示、回调 `on_closed`、`format_elapsed`、`log_tail` |
| `juanjian_app/lifecycle.py` | 关闭行为读取/持久化、`busy_description`、`cleanup_for_close`（取消解析 → 终止 DeTars 进程树 → 关闭工具子进程 → 停托盘）、退出确认文案 |

`juanjian_app/__init__.py` 统一导出以上入口；旧壳通过 `import juanjian_app.xxx as app_xxx` 调用，新 Qt 壳可直接复用同一层。

## 2. 旧 Tk 壳的接入（行为不变）

- `mineru_gui.py`
  - 配置函数 `_cfg_path/_load_cfg/_save_cfg` 转调 `app_cfg`；`ui_theme` 的主题读写（`settings_path/get_theme/set_theme`）下沉到 `juanjian_app.config` 后由旧函数转调（Tk token/主题即时重绘保留在 `ui_theme`）。
  - 引擎探测/状态合并：`_refresh_async/_spawn_probe/_probe/_apply_state/_sync_subtitle/_done` 改用 `EngineController`，旧 `_probing/_gpu_*` 属性移除。
  - 解析：`on_parse` 的 worker 循环与进度跟踪迁移到 `run_parse_batch` / `ProgressTracker`；`_flush_parse` 的队列消费与界面渲染仍在壳层（属 UI 事件映射）。
  - 脱敏：`_d_opts` 改用 `build_desens_opts`；预览/批量 worker 改用 `run_preview_worker/run_desens_worker`；`_flush_desens` 的预览代际判定改用 `preview_result_decision`，stat 日志文本改用 `format_stat_messages/stat_summary`。
  - 自检：`on_selfcheck` 的 subprocess 调用改用 `run_selfcheck`（隐藏窗口标志保持）。
  - 工具窗口：`_launch_review_window` 记录、`poll_review_windows`、`active_review_windows/last_review_window`、超时检查改用 `tool_windows`。
  - 关闭：`_close_busy_description/_cleanup_for_close/_close_action/set_close_action/request_exit` 转调 `lifecycle`；托盘/窗口显示交互保留在壳层。
- `workbench_ui.py`
  - `_wb_save_state/_wb_restore_state` 改用 `build_workbench_payload/sanitize_workbench_state`。
  - `on_selfcheck` worker 改用 `run_selfcheck(runner=subprocess.run)`（保留测试对 `workbench_ui.subprocess.run` 的 patch 点）。
- 解析/启动/关闭的线程、队列、Tk `after` 消费方式保持不变；`--ui tk` 仍为默认入口。
- 未改业务核心算法与安全口径（`desensitize_core`/`redact_pdf`/`quickfind` 等零改动）。

## 3. 验证结果

| 门禁 | 结果 |
|---|---|
| `unittest discover -s tests` | **460 tests OK**（原 443 + 新增 17，全部通过） |
| `tests/test_app_services.py` | 17 tests OK（无 Tk；配置/工作现场、引擎状态机、解析批量与取消/异常/进度、脱敏选项/代际/worker/日志、自检隐藏参数、工具窗轮询、关闭清理） |
| `tools/ui_smoke.py --no-shots` | **19/19 passed** |
| `selfcheck.py` | **44 项通过，0 失败** |
| `tools/static_checks.py` | 99 个 `.py`，0 问题 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| 依赖锁/矩阵 | 未改依赖，无需重锁/重生成矩阵（仍通过） |

## 4. 当前边界与下一阶段

- 已抽出的逻辑覆盖引擎、解析队列/进度、脱敏选项快照/异步 worker/代际判定、自检、工具窗生命周期、关闭清理、配置/主题/工作现场。
- 仍留在旧 Tk 壳里的 UI 编排/视图渲染（预览页绘制、命令面板、抽屉、关于/历史页、菜单状态、托盘菜单、拖放等）属于**展示层**，待 Phase 2/3/4 在 `ui_qt` 中重新实现；Phase 1 不强行把 Tk 控件逻辑搬进 controller。
- 下一步（Phase 2 前置，待维护者指令）：安装 `PySide6-Essentials==6.12.1` 到 `env/`、重生成锁/矩阵、补 LGPL 许可归档，再建 `ui_qt/` 主题与组件；或先继续补 controller 的纯逻辑（如预览结果渲染数据构造）再装依赖。
