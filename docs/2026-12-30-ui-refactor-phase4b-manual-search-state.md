# 卷见 UI 重构 Phase 4（下）：逐条点名 / 模型辅助 / 命令面板正文搜索 / 工作现场恢复

- 日期：2026-12-30
- 前置：Phase 4（上）`ce56bf0` / `6d87d78`（报告 `docs/2026-12-30-ui-refactor-phase4-views-and-dialogs.md`）
- 入口仍为 `main.py` 默认 Qt 主窗；`--ui tk` / `JUANJIAN_UI=tk` 回退完整旧 Tk 工作台
- 版本仍 `v0.10.0`：未升版本、未重新打包、未 push

## 1. 本批交付

| 能力 | 实现 | 说明 |
|---|---|---|
| 手工清单（逐条点名）服务 | `juanjian_app/manual_rules.py` | `user_keep.txt` 完整兼容旧 Tk（老格式裸词=keep、`对象 \| mask/keep/as/hide \| 替换词`）；`parse_line / load_rules / dump_rules / save_rules / upsert_rule / normalize_items / rule_for / action_label`；保存走原子写；`extract_entity_rows` 供清单展示 |
| 规则窗手工清单管理 | `RuleEditorDialog`（改为滚动内容 + 固定底部按钮） | 新增「手工清单（对所有文件生效）」：对象 + 处理方式（自动处理/保留不动/隐去/自动编号脱敏/换成我写的字）+ 替换词，加入/移除列表；「模型辅助」开关；`collect_state` 增 `keep` / `model` |
| 预览逐条点名（右键） | `ui_qt/preview.py` + 主窗 | `PreviewDialog` 疑似条/对照行右键菜单：在预览中定位、不脱敏（保留原文）、自动脱敏、自定义代号…、隐去（遮蔽符）、恢复自动（移出手工清单）；主窗新增「逐条点名…」按钮；`MainWindow._set_manual_rule` 写手工清单、移出同名自定义词、立即重算预览并持久化 |
| 模型辅助（DeTars-PII） | `juanjian_app/detars_service.py` + 主窗脱敏右栏 | 「信息脱敏」右栏新增模型辅助区：开关「补人名/地址（DeTars）」、状态文案、进度条、「生成候选… / 继续生成… / 重新生成…」与「终止」；子进程 `detars_cli.py`（`CREATE_NO_WINDOW`，`--resume` 续跑）JSON 行 → 队列事件 → 主线程 QTimer 更新；成功后自动勾选并让预览带上 `model_candidates`（仅 person/addr）；`_desens_opts` 传 `d_keep` + `model_candidates`；关闭收尾沿用 `lifecycle.cleanup_for_close` 终止 `_model_proc` |
| 命令面板完整化 | `juanjian_app/palette_search.py` + `CommandPalette` + 主窗 | 空查询展示全部命令 + 最近文件（解析产出优先、其次脱敏队列）+ 视图历史；输入 ≥2 字触发 90ms 防抖 + 后台线程正文搜索（单文件 ≤3MB、按 `(path, mtime_ns, size)` 缓存、最多 8 候选 / 6 命中）；每次打开新队列 + 代际校验，过期结果丢弃；动态「正文」条目与命令同列可 ↑↓ Enter 执行（命中打开文件）；命令补引擎启停/重启、日志目录、清空日志、浅/深色主题显式项、返回/前进视图 |
| 工作现场恢复 | `MainWindow._save_state / _restore_state` + `juanjian_app.config` | 沿用旧 Tk `workbench_state.json`（`paths.home_dir()`，`secure_store` DPAPI 加密）：恢复 `files / d_files / last_redact / last_tool / view`，磁盘上不存在的文件丢弃、半截状态回退待处理；`_refresh_views` / 工具窗关闭 / 退出时保存（内容签名去重）；`persist_state=False` 供测试隔离 |
| 窗口尺寸记忆 | `MainWindow._apply_saved_window_size / _save_window_size` | `gui.json` 的 `win_w / win_h` 沿用并兼容旧值；夹在最小尺寸与屏幕可用范围内 |
| 首页引擎启停 + 命令 | 主窗引擎卡 + 命令面板 | 引擎卡新增「启动 / 停止 / 重启」按钮（后台线程跑 `core.start/stop/restart`，`busy` 防重入，完成后即时状态 + 异步探测纠正）；命令面板同步提供三动作 |
| 敏感运行期文件忽略 | `.gitignore` | `/user_keep.txt`（含真实姓名/单位的手工清单）、`*.detars.json`、`*.detars.json.progress` 不入库 |

## 2. 新增 / 修改文件

- 新增：`juanjian_app/manual_rules.py`、`juanjian_app/detars_service.py`、`juanjian_app/palette_search.py`、`tests/test_qt_phase4b.py`
- 修改：`ui_qt/dialogs.py`、`ui_qt/preview.py`、`ui_qt/main_window.py`、`ui_qt/widgets/feedback.py`、`tests/test_qt_main_window.py`、`tests/test_qt_phase4.py`（测试 `_make_window` 传隔离 `manual_rules_path`；一处分窗 `persist_state=False`）、`.gitignore`
- 新增测试：`tests/test_qt_phase4b.py` 15 项（8 项纯逻辑：手工清单 3 / 模型服务 3 / 面板搜索 2；7 项 Qt：规则窗手工清单、主窗逐条点名落盘重算、预览右键菜单回调、模型辅助全流程、命令面板异步/过期结果、工作现场恢复与窗口尺寸、引擎操作与日志命令）

## 3. 验证快照

| 门禁 | 结果 |
|---|---|
| `tests.test_qt_phase4b` | 15/15 通过 |
| `tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4 tests.test_qt_phase4b` | 52/52 通过 |
| `unittest discover -s tests`（全量） | **512 tests OK（0 失败）**；旧 Tk 实例已退出，`SingleInstanceTests` 恢复通过 |
| `tools/static_checks.py` | 127 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `tools/make_hashed_locks.py --check` | 一致（0 差异）/ 121+23 包均有 hash |
| `tools/ui_smoke.py --no-shots`（旧 Tk） | **19/19 全部通过** |

- 视觉走查（合成数据）：更新后的信息脱敏页（含模型辅助区、逐条点名按钮）与规则编辑窗顶部/滚到底（滚动区 + 固定底部按钮、手工清单与模型辅助段）浅色截图人工检查无截断；截图在临时目录已清空。
- 测试期间发现并修正：`_model_candidates` 改走 `detars_service`（避免硬编码 import，便于测试与统一口径）；`RuleEditorDialog` 内容改滚动区防止新增段落在小屏被挤出。

## 4. 尚未做 / 下一阶段（Phase 5 起）

1. **三个独立工具窗迁 Qt（Phase 5）**：OCR 校阅台、主体复核台、卷宗速查当前仍以独立 Tk 子进程由主窗拉起（功能完整、可回退）；逐窗迁到 `ui_qt` 是下一大块，按计划先迁一个验证流程。
2. **真实卷宗全流程手动走查**：本机已用真实已解析稿验证 Qt 脱敏预览（见 Phase 4 上报告）；真实 MinerU 重跑全卷 OCR、真实 PDF 打码写成品、真实模型候选生成（DeTars）仍建议维护者亲自用 `python main.py` 走一遍并核对产物（模型候选会写在 md 旁的 `*.detars.json`，已 gitignore）。
3. **发版收口（Phase 6）**：Qt 第三方组件归属归档、离线包重建（含 PySide6）、`release_check --profile package`、版本号/发布/push 严格等维护者指令。
4. 可选小项：旧 Tk「机构候选…」逐条选择面板尚未搬到 Qt（模型候选生成只展示 auto 数量与 review 数量）；按需在 Phase 5 或后续补。

## 5. 验证命令

```powershell
cd <仓库目录>
git status --short
git log --oneline -4
.\env\Scripts\python.exe -m unittest tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4 tests.test_qt_phase4b
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
```
