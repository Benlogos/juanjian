# 卷见 UI 重构 Phase 4（上）：脱敏完整预览、规则抽屉、操作记录、设置弹层与 PDF 打码入口

- 日期：2026-12-30
- 前置：Phase 0~3（见 `docs/2026-12-30-ui-refactor-phase3-qt-main-window.md` 与 `2026-12-30-session-handoff-ui-refactor.md`）
- 入口仍为 `main.py` 默认 Qt 主窗；`--ui tk` / `JUANJIAN_UI=tk` 回退完整旧 Tk 工作台
- 版本仍 `v0.10.0`：未升版本、未重新打包、未 push

## 1. 本批交付（全部在 Qt 主窗内）

| 能力 | 实现 | 说明 |
|---|---|---|
| 脱敏富文本预览 | `ui_qt/preview.py` + 主窗「信息脱敏」 | 代号 `【…】` / 标注 `**…**` 高亮；残留原文（`leaks`/`residual_hard`）标红加波浪线；点名保留标黄；自检徽标红/绿/琥珀分色（`残留自检未通过：残留 N 项 / 启用规则漏换 M 处`，无感叹号/⚠️） |
| 完整预览窗 | `PreviewDialog` | 旧 Tk `_show_preview` 的 Qt 版：左富文本 + 右「代号 ← 原文」/「类型 · 原文」对照表 + 疑似未脱敏列表 + 编辑规则；Ctrl+Enter / Esc 关闭；滚轮/长文正常 |
| 逐条定位 | `locate_in_edit` | 主窗对照表、预览窗对照表与疑似条均可点击/选中后在正文中选中并滚动定位 |
| 预览代际与重算 | 主窗 `_on_desens_opts_changed` / 既有 `preview_result_decision` | 模式/规则/选项变更：空闲则按新选项重算预览；计算中则置待重算，旧请求结果按代际丢弃；切换主题按新 token 重绘内嵌预览 |
| 脱敏选项与规则 | `RuleEditorDialog` + `juanjian_app.desens_service`（`LEVELS`/`rule_state`/`default_rule_enables`） | 六种模式（标准/轻度/仅主体/仅标注/最严/自定义）、15 条规则开关按档位默认勾选与灰显、机构脱敏（裁判/调解、其他国家机关）、自定义词增删；「信息脱敏」右栏模式下拉与规则摘要同步 |
| 操作记录页 | `ui_qt/history_view.py` | 独立栈视图（侧栏「操作记录」）：类型/案件/日期（YYYY-MM-DD）筛选、列表+详情（明细 JSON）、刷新、导出（明文先提醒）、删除选中（确认）、清空（确认）；解析/脱敏完成后自动刷新 |
| 关于卷见 | `AboutDialog` | 可滚动完整版：版本/许可、Qt 能力、数据目录/输出目录、本地与隐私、外发注意、第三方组件、回退方式 |
| 快捷键帮助 | `ShortcutsDialog` + `ui_qt/shortcuts.py` | F1 / Ctrl+/ 打开；分组列出 Qt 主窗快捷键 |
| 输出目录设置 | `OutputDirDialog` | 跟随原文件 / 固定目录 + 浏览；空目录与写失败提示；调用 `mineru_core.set_custom_output_dir` |
| 隐私与缓存 | `PrivacyDialog` | DPAPI 开关（读 `secure_store`，不可用时禁用并说明）、页面缓存统计、清理 N 天前、全部清理（确认）、刷新、加密历史明文（确认后走 `tools.secure_migrate`） |
| 顶栏菜单 | `TopBar.menu_btn` + `_build_top_menu` | 「关闭窗口时」单选（隐藏托盘/直接退出，写入 `gui.json`）、添加文件、编辑规则、输出目录设置/打开、隐私与缓存、快捷键帮助、自检、关于、退出；菜单状态按配置正确勾选 |
| 快捷键 / 导航历史 | `MainWindow._install_shortcuts` / `_nav_history` | Ctrl+K、F1、Ctrl+/、Ctrl+O、F5、Alt+←/→；前进/后退截断语义正确 |
| 命令面板 | `MainWindow._commands` | 覆盖视图、工具、解析、脱敏、设置、外观、帮助共 25 项（含关键词，如 `privacy`/`dpapi`/`history`/`pdf`） |
| 独立工具窗入口 | 主窗 `_start_ocr_review` / `_start_entity_review` / `_on_desens_entity_review` | 迁移期继续以独立 Tk 子进程（`CREATE_NO_WINDOW`）运行：OCR 校阅台两步选稿 + PDF 可读性校验，主体复核台可多选同案 md（沿用 `复核/` 映射路径与旧 `案件级实体映射.json` 兼容）；脱敏页「主体复核」用选中的待脱敏稿直接拉起 |
| PDF 打码入口 | `ui_qt/pdf_redact_dialog.py` + 主窗 `_open_pdf_redact` | 「先列候选 → 逐条设保留不动 → 确认渲染 → 显示自检」：调用 `redact_pdf.candidates/redact_pdf`（扫描件无文字层时走 `redact_scan.scan_candidates/redact_scan`）；未解析扫描件先引导去解析；工作线程只投队列、主线程 QTimer 消费；结果展示命中/遮挡块/斜排水印擦除数与「自检通过 / 自检未通过——…」（红字、无感叹号） |
| 今日书案流水线 | 主窗 `_refresh_home` | 解析/校阅/脱敏/复核/打码阶段随状态推进；PDF 打码完成后记录 `_last_redact`，自检通过=done、未通过=now |

## 2. 新增 / 修改文件

- 新增：`ui_qt/preview.py`、`ui_qt/dialogs.py`、`ui_qt/history_view.py`、`ui_qt/pdf_redact_dialog.py`、`ui_qt/shortcuts.py`、`tests/test_qt_phase4.py`
- 修改：`ui_qt/main_window.py`、`ui_qt/widgets/chrome.py`（TopBar 菜单按钮）、`juanjian_app/desens_service.py`（模式/规则状态纯函数）
- 未引入新依赖，未改版本号与许可/锁/矩阵文件

## 3. 验证快照

| 门禁 | 结果 |
|---|---|
| `tests.test_qt_phase4`（新增 20 项：5 项纯函数 + 15 项 Qt） | 20/20 通过 |
| `tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4` | 36/36 通过 |
| `unittest discover -s tests`（全量） | **497 tests**：496 通过；唯一失败 `test_fsutil_locks.SingleInstanceTests.test_second_acquire_in_same_session_is_rejected` 仍是本机旧 Tk 卷见实例占用 `Local\JuanJian-Main-v1`（与开工基线 477/476 同因，非回归） |
| `tools/static_checks.py` | 123 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `tools/make_hashed_locks.py --check` | 一致 / 121+23 包均有 hash |
| `tools/ui_smoke.py --no-shots`（旧 Tk） | 18/19；唯一失败「仓库真实 home/ 未被写入」同因旧实例写 home（此前基线 19/19） |

### 真实数据走查（临时脚本，temp `MINERU_HOME`，不写真实产物）

- 用本机已解析的一份真实卷宗 Markdown（约 0.8MB）在 Qt 主窗走「添加 → 预览改动」：
  - 标准档预览 21.4s：9,654 处替换、212 个实体、15 条疑似未脱敏，自检结果按核心返回如实显示为「残留 5 项 / 启用规则漏换 1 处」（红字徽标 + 疑似条 + 对照表均正常，212 行对照可点选定位）；
  - 切「仅标注」自动重算 12.6s：5,414 处标注，徽标「仅标注：原文未改」；
  - 未打印、未保存任何真实卷宗正文；真实产物写入与 PDF 实际打码未执行。
- 视觉走查（合成数据，浅色/深色）：信息脱敏三栏、完整预览窗、规则编辑窗、操作记录页、快捷键帮助、关于页布局无截断；发现并修复「深色主题下内嵌预览仍用浅色字符底色」与「日期输入占位符截断」。截图在 `F:/tmp/workbuddy/phase4_shots`，交付前清空。

## 4. 明确未做 / 留给后续（Phase 4B / 5）

1. **残留与漏换逐条处理**：Qt 预览目前支持高亮/疑似列表/定位；旧 Tk 的右键逐条处理（不脱敏 / 自定义代号 / 隐去）、手工清单持久化（`user_keep.txt`）与模型辅助候选（DeTars，`d_model`）尚未接进 Qt 规则窗；旧 Tk `--ui tk` 仍完整保留。
2. **命令面板文档正文搜索**：当前覆盖全部命令/视图/工具（含关键词筛选）；旧 Tk 的防抖 + 后台文档搜索 / 最近文件 / 视图历史尚未搬入。
3. **工作现场恢复与历史/项目页**：`workbench_state.json` 恢复、窗口尺寸记忆与项目/历史聚合页未接。
4. **真实 MinerU OCR 全流程与真实 PDF 渲染**：本批用合成 parse 注入验证队列/取消/进度，用真实已解析稿验证脱敏预览；为免覆盖既有多页真实产物、未启动引擎重跑全卷 OCR，也未对真实 PDF 实际写打码件。建议关掉旧实例后 `python main.py` 手动走一卷并核对产物。
5. **发版收口**（同交接文档）：Qt 第三方组件归属归档、离线包重建（含 PySide6）、`release_check --profile package`、push。

## 5. 开工/验证命令（新 session）

```powershell
cd <仓库目录>
git status --short
git log --oneline -3
.\env\Scripts\python.exe -m unittest tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
```

> 开工前确认没有旧卷见/速查实例在跑（单实例测试与 `ui_smoke` home 断言会受影响）。
