# 卷见 UI 重构 Phase 3：Qt 主窗与三视图接入

- 日期：2026-12-30
- 前置：Phase 0（`d249627`）、Phase 1 服务层（`79563d0`）、Phase 2 Qt 设计系统与组件（`87c05b9`）
- 入口变化：**`main.py` 默认切到 Qt 主窗**；`--ui tk` 或 `JUANJIAN_UI=tk` 回退旧 Tk 工作台（完整功能仍保留）。

## 1. `ui_qt/main_window.py`（MainWindow）

原生 `QMainWindow`（系统标题栏/最小化/最大化/贴靠全部原生）：

- **侧栏**（`Sidebar`）：工作台（今日书案 / 文档解析 / 信息脱敏）+ 工具（OCR 校阅台 / 主体复核台 / PDF 打码 / 卷宗速查）+ 其他（操作记录 / 输出目录 / 运行自检 / 关于卷见）。
- **顶栏**（`TopBar`）：当前视图面包屑、文档副标题、`搜索命令 Ctrl K`（基础命令面板）、主题切换（即时生效并写 `界面设置.json`）。
- **状态栏**（`StatusBar`）：左侧当前状态、右侧版本/日志开关；底部可折叠运行日志（按 tag 上色）。
- **今日书案**：标题/日期、六阶段 `StagePipeline`（随队列状态推进）、最近文书 `DataTable`、右侧引擎状态卡（`EngineController` 异步探测）+ 阶段 `StepList`。
- **文档解析**：文件队列表、档位选择（基础/精细）、添加文件（QFileDialog）、开始/取消解析、`LinearProgress` + 进度文案、选中文书检查器（状态/产物）；后台走 `juanjian_app.parse_service.run_parse_batch` + `ProgressTracker`，日志/状态/产物经队列回主线程。
- **信息脱敏**：待脱敏文件表、预览中间区、选项（标准/轻度、生成映射表开关 + 明文告警）、预览/开始脱敏；后台走 `juanjian_app.desens_service.run_preview_worker / run_desens_worker`，预览代际/选项变更重算逻辑与旧壳一致，成功后在日志里输出统计/残留自检/产物名。
- **拖放**：整窗接受文件/文件夹拖入（PDF/图片 → 解析队列，`.md` → 脱敏队列）；自动切到对应视图并状态提示。
- **关闭/托盘**：默认关闭隐藏到系统托盘（`QSystemTrayIcon`，双击/菜单恢复），`gui.json` 的 `close_action=exit` 则确认后退出；解析/脱敏/工具窗进行中退出先确认；退出时 `juanjian_app.lifecycle.cleanup_for_close` 取消解析、终止子进程、清理工具窗口。
- **自检/关于**：自检对话框后台跑 `selfcheck_service.run_selfcheck`（隐藏控制台）；关于页显示版本/许可摘要。
- **工具窗**：卷宗速查可独立拉起（`quickfind_ui.py`，隐藏控制台 + `tool_windows.record_launch` 记录）；OCR 校阅台/主体复核台/PDF 打码在 Phase 3 先显示过渡提示（Phase 4/5 接入），`--ui tk` 回退可用完整旧功能。

## 2. 入口切换（`main.py`）

- 解析 `--ui qt|tk` / `--ui=qt|tk`，其次环境变量 `JUANJIAN_UI`；默认 **Qt**，`tk` 可回退。
- Qt 分支才导入 `ui_qt`/PySide6；`mineru_gui` 改为惰性访问（`main.mineru_gui` 仍兼容旧测试/调用），Qt 进程不加载旧 UI 模块。
- Qt 入口 `ui_qt.main_window.run_app()`：创建 QApplication → 命名 Mutex 单实例检查（重复启动弹提示，含托盘入口与退出等待提示）→ 显示主窗；退出 `aboutToQuit` 释放 Mutex。

## 3. 兼容性与验证

| 门禁 | 结果 |
|---|---|
| `unittest discover -s tests`（新增 `tests/test_qt_main_window.py` 7 项） | **477 tests**：476 通过；仅 `SingleInstanceTests.test_second_acquire_in_same_session_is_rejected` 失败 —— 本机仍有 14:28 启动的旧卷见实例占用单实例 mutex（非回归，测试 `shutdown_now` 后已确认） |
| `tests.test_b2_guardrails` / `tests.test_qt_ui` / `tests.test_qt_main_window` | 29 项全过 |
| `tools/static_checks.py` | 117 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `--check-files` | 一致（0 差异 / 0 静态问题） |
| `tools/make_hashed_locks.py --check` | env 121 包 + pii 23 包，均有 hash |
| `tools/ui_smoke.py --no-shots` | 18/19：唯一失败「仓库真实 home 未被写入」是运行中的旧卷见实例写 home 所致（关闭旧实例后此前基线为 19/19） |

Qt 主窗三视图浅色/深色截图人工核对通过（今日书案/文档解析/信息脱敏布局无截断；深色主题 token/日志色正常）。截图在临时目录，未入库。

## 4. 已知边界 / 下一步（Phase 4 起）

- 首期只替换工作台三视图；OCR 校阅台 / 主体复核台 / PDF 打码工具、信息脱敏完整预览页（别名高亮/残留标红/逐条处理）、操作记录页、输出目录/隐私/规则抽屉、完整命令面板、快捷键帮助、历史页在旧 Tk 中保留；Qt 侧逐项在 Phase 4/5 补齐。
- 真实 MinerU 引擎解析/打码尚未在 Qt 主窗实测跑完一整卷（本轮用合成 parse/脱敏注入测试了队列、取消、异常、进度、主题与关闭协议）；下一步用 `--ui qt` 做真实卷宗走查并修体验问题。
- 回退方式：`python main.py --ui tk` 或设 `JUANJIAN_UI=tk` 即回到完整旧 Tk 工作台。
