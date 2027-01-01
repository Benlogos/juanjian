# 2026-12-31 上午：旧 Tk 退役（第一阶段：保留代码、入口彻底不拉起 Tk）

> 维护者拍板：「旧 Tk 退役按你的建议来，先做」——即先做「保留代码、默认入口彻底不拉起 Tk、启动提示改掉」，旧 Tk 源码暂留仓库，后续再决定归档/删除。

## 1. 入口与启动逻辑（`main.py`）

- **唯一 Qt 入口**：`main.py` 不再 import `mineru_gui`，只走 `ui_qt/main_window.py:run_app`。
- `choose_ui()` 兼容旧调用方，一律返回 `"qt"`；新增 `legacy_tk_requested(argv)` 仅用于提示。
- `--ui tk` / `--ui=tk` / `JUANJIAN_UI=tk` / `JUANJIAN_TOOL_UI=tk` 均被**忽略**：仍启动 Qt，stderr 打印一行「旧 Tk 界面已退役，不再生效」。
- **Qt 启动失败不再回退 Tk**：写 `home/logs/boot_error.log`、stderr 输出、Windows 弹原生 `MessageBoxW` 提示（`JUANJIAN_QT_NO_DIALOG=1` 时不弹框，便于自动化），`run()` 返回 1，进程以退出码 1 结束。
- `run(argv)` 抽出便于测试；`__main__` 改为 `raise SystemExit(run(sys.argv))`。

## 2. 主窗与安装器

- `ui_qt/main_window.py`：删除 `_tool_script(qt_script, tk_script)` 与 `JUANJIAN_TOOL_UI=tk` 分支；OCR 校阅台 / 主体复核台 / 卷宗速查一律拉起 `ocr_review_qt.py` / `entity_review_qt.py` / `quickfind_qt.py`。相关注释改「独立工具窗（Qt 子进程）」。
- `tools/install_offline.py`：安装完成后只启动 `main.py`，删掉找不到时回退 `mineru_gui.py` 的旧逻辑。
- `卷见.bat` / `make_shortcut.py` 注释里的 `mineru_gui.py` 改 `main.py`（启动链路本来就是 main.py，无行为变化）。

## 3. 启动提示与文档

- `ui_qt/dialogs.py`：关于页「回退」段与操作指南第八节改为「当前为 Qt 界面；旧 Tk 界面已退役，不再提供回退入口；如启动失败查看 home/logs/boot_error.log」。
- `entity_review_qt.py` / `ocr_review_qt.py` / `quickfind_qt.py` 头部 docstring 删「迁移期回退 JUANJIAN_TOOL_UI=tk」。
- `README.md` / `AGENTS.md`：主窗/入口/工具窗/目录说明与常见问答改 Qt 唯一界面；旧 Tk 文件（`mineru_gui.py`、`workbench_ui.py`、`ui_theme.py`、`ui_kit.py`、`tray.py`、`drop_target.py`、`*_ui.py`、`tools/ui_smoke.py`）标注「已退役：无入口，代码暂留仓库」。

## 4. 保留未删（第二阶段再定）

- 旧 Tk 源码与旧 Tk 测试、`tools/ui_smoke.py` 全部保留；直接运行 `mineru_gui.py` 仍可跑（仅供对照/回归），但**默认入口与安装器不会拉起**。
- `selfcheck.py` 仍检查旧 Tk 文件存在（51 项不变）；后续删除旧 Tk 代码时同步缩减自检与测试。

## 5. 测试与验证

- 更新：`test_b2_guardrails`（`main.py` 仅 Qt、安装器不含旧入口回退、`choose_ui`/`legacy_tk_requested`）；`test_qt_main_window`（`--ui tk`/环境变量被忽略、启动失败返回 1 并提示且不回退 Tk）；`test_qt_phase4`（三个工具窗 `JUANJIAN_TOOL_UI=tk` 被忽略仍拉起 Qt 版）。
- 全量 `tools/test_runner.py`：**657 tests OK**，ResourceWarning **0**；`static_checks` 145 个 `.py` 0 问题；`qt_smoke` 37/37；`selfcheck` 51/51；`release_check` repo / locks / matrix 通过。
- 本批不升版、不重打离线包（v0.11.1 仍为 `53c0a08` 版本产物；这些改动随下个版本发布）。
