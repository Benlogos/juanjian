# 卷见 UI 重构 Phase 5（一）：主体复核台迁 Qt

- 日期：2026-12-30
- 前置：Phase 4（上/下）已完成（报告 `docs/2026-12-30-ui-refactor-phase4-views-and-dialogs.md`、`docs/2026-12-30-ui-refactor-phase4b-manual-search-state.md`）
- 策略：按计划逐窗迁移——本批先把 **主体复核台** 独立迁到 Qt；旧 Tk `entity_review_ui.py` 保留，主窗默认拉起新 Qt 版，设 `JUANJIAN_TOOL_UI=tk` 可回退旧 Tk 版（至少保留一个发布周期）

## 1. 本批交付

| 项 | 实现 | 说明 |
|---|---|---|
| Qt 主体复核台 | `ui_qt/entity_review.py`（`EntityReviewWindow`） | 独立 `QMainWindow`（原生标题栏，1180×760）；左「待确认候选」表 + 右「候选详情与证据」富文本；复用 `ui_qt/theme` 与 `widgets`（AppButton/Card/DataTable/InfoBar/Input/ModalDialog/Select/CheckBox） |
| 独立进程入口 | `entity_review_qt.py` | 命令行参数与旧 `entity_review_ui.py` 完全一致：`--demo / --md ... / --registry / --trial-dir / --recall-v2`；走 `ui_qt.app.create_application`（主题/字体/高 DPI/异常钩子），退出由 `aboutToQuit` 正常释放 |
| 候选列表 | `DataTable`（扩展多选）+ 搜索/状态筛选 | 状态色（待复核/有冲突/证件核对/已确认）、两写法、候选理由；搜索写法/理由/确认名；状态下拉；统计行与旧版同口径（卷宗/待复核/冲突/证件核对/已确认，筛选时显示「显示 X/Y」）；列宽：状态自适应、写法 168、理由拉伸 |
| 详情与证据 | `QTextBrowser`（禁用外链，自定义 `occ:` 链接） | 候选依据/当前决定/冲突提示/涉及文档/已裁剪前缀/左右出现证据（最多 4 处）；原文出现位置为红色下划线链接，点击弹出出现级菜单；证件核对候选显示「关联证件证据」并可定位滚动；主题 token 着色 |
| 出现级改派 | 菜单与控制器直连 | 改归 A / B / 其他候选 C（`name_suggestions`）/ 独立为新主体（二次确认）/ 改归已新建独立主体 / 恢复组级决定；语义与提示文案沿用旧版 |
| 复核决策 | 合并 A/B、自定义确认名称 C、保留/拆分冲突、证件核对同一主体 | 全部经 `ReviewController.decide`；二次确认文案沿用旧版；名称校验 `[\u4e00-\u9fa5·]{2,20}`；已合并项可「拆分为原写法」；批量保留为不同主体（证件核对待单独处理会跳过并提示） |
| 裁剪前缀 | `TrimSubjectDialog` | A/B 两栏填「保留写法」+ 实时预览（未裁剪/只替换哪段/保留前后文/非法提示）；可同时合并为同一主体（主写法用 A 验证 2–20 汉字/间隔点）；写入 `set_subject_trims` 并可选 `decide(...merge)`；详情显示已裁剪规则 |
| 候选右键菜单 | `build_candidate_menu` + 表格右键 | 证件核对项：核验并确认同一主体 / 查看关联证件证据；普通项：合并为 A/B、合并并确认其他近似名称（子菜单）、自定义确认名称…、裁剪前缀…、拆分为原写法/保留冲突 |
| 后台任务与等待窗 | `BusyDialog` + `queue.Queue` + QTimer 100ms | 打开卷宗/载入映射/生成预览/导出均在工作线程；主线程轮询队列，不跨线程碰控件；等待窗动态进度条（0..0）+「已等待 N 秒 · 不是界面死机」，完成自动关闭 |
| 打开/载入/保存/恢复备份/预览/导出 | 全链路沿用旧口径 | 选择 md（脏决策先确认）→ `documents_from_paths` + `set_documents`；载入映射；保存映射（默认 `案件级实体映射.json`，含敏感内容二次确认）；恢复备份（新→旧列表、确认后 `restore_registry`）；预览窗（只读文本 + 实体/替换/原值残留/启用规则残留摘要，不写文件）；导出（确认 → `export_case`；`ExportBlockedError` 阻断时显示阻断原因并可显式改导「待复核导出」`force_unverified=True`；完成后提示敏感映射并询问打开目录） |
| 操作记录 / 录制 / 关闭 | `_record_oplog` + `shutdown/closeEvent` | 合并/改派/裁剪/批量/保存/恢复/导出/关闭写入 `activity_log`（主体复核）；`TrialRecorder.finalize` 在关闭时按 `closed` / `closed_with_unsaved_changes` 落记录；有未保存决策时关窗先确认；`shutdown(force=True)` 供测试/强制收尾 |
| 主窗拉起切换 | `MainWindow._launch_entity_review` + `_tool_script` | 默认拉起 `entity_review_qt.py`（参数不变）；`JUANJIAN_TOOL_UI=tk` 回退 `entity_review_ui.py`；脱敏页「主体复核」与侧栏/命令面板入口共用同一路径 |

## 2. 新增 / 修改文件

- 新增：`ui_qt/entity_review.py`（Qt 窗口 + 等待窗/预览窗/裁剪窗 + CLI 构建）、`entity_review_qt.py`（独立入口）、`tests/test_qt_entity_review.py`（12 项 Qt 测试：候选/详情/筛选、合并/拆分、合并 B/自定义名与非法名、证件核对+独立主体+身份菜单、出现级改派/恢复、批量保留、裁剪窗校验与应用、等待窗/预览、导出/阻断强制导出、打开卷宗/保存恢复备份/载入映射、未保存关闭/录制器 finalize、CLI 入口）
- 修改：`ui_qt/widgets/table.py`（`set_multi_select` / `selected_rows`，保留单选用法）、`ui_qt/main_window.py`（主体复核台默认 Qt 脚本 + 回退开关）、`tests/test_qt_phase4.py`（脚本名断言 + `JUANJIAN_TOOL_UI=tk` 回退用例）
- 旧 `entity_review_ui.py` 与 `tests/test_entity_review_ui.py` 未改，继续作为回退与对照

## 3. 验证快照

| 门禁 | 结果 |
|---|---|
| `tests.test_qt_entity_review`（新增 12 项） | 12/12 通过 |
| `tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4 tests.test_qt_phase4b tests.test_qt_entity_review` | 64/64 通过 |
| `unittest discover -s tests`（全量） | **524 tests OK（0 失败）** |
| `tools/static_checks.py` | 130 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `tools/make_hashed_locks.py --check` | 一致 / 121+23 包均有 hash |
| `tools/ui_smoke.py --no-shots`（旧 Tk 工作台） | 19/19 通过 |

- 视觉走查（合成 demo 数据）：主体复核台主窗（候选表列宽调整后无截断、详情富文本与红色出现链接、操作按钮/提示条布局）与裁剪前缀对话框（双栏 + 实时预览 + 合并勾选）浅色截图人工检查通过；截图临时目录已清理。
- 全程使用合成演示数据；未触碰真实卷宗。

## 4. 尚未做 / 下一步（Phase 5 余下两窗 + Phase 6）

1. **OCR 校阅台**（`ocr_review_ui.py`，约 1340 行）迁 Qt：建议下一批；涉及原页图渲染/缩放、逐条校正稿编辑、表格/伪表格、校阅记录导出（原地写 `OCR校正稿.md`）、书签/抽查/质量线索、`--md/--pdf/--store/--outdir/--cache-dir/--layout` 参数与自动提交/翻页语义，均须逐项对齐。
2. **卷宗速查**（`quickfind_ui.py`，约 3000 行，含 `CompareWindow`）迁 Qt：最大的一块；涉及 FTS5 入库/队列/取消、结果片段、阅读区、对比窗缩放/分栏/滚动、页面缓存与 `quickfind_state.json`。
3. 迁移期行为不变：主窗对未迁的两个工具仍拉起旧 Tk 子进程；主体复核台已切 Qt（`JUANJIAN_TOOL_UI=tk` 回退）。
4. **真实卷宗走查**：真实 MinerU 全卷 OCR、真实 PDF 打码、真实 DeTars 候选、三个工具窗真实任务走查（建议 `python main.py` + 主体复核台真实案卷逐对确认）。
5. **Phase 6 发版收口**（等维护者指令）：Qt 第三方组件归属归档、离线包重建、`release_check --profile package`、版本号/发布/push；`--ui tk` 与 `JUANJIAN_TOOL_UI=tk` 回退至少保留一个发布周期。

## 5. 验证命令

```powershell
cd <仓库目录>
git status --short
git log --oneline -4
.\env\Scripts\python.exe -m unittest tests.test_qt_entity_review
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
# 手工体验：主窗拉起 Qt 主体复核台 / 旧 Tk 回退
python main.py            # 侧栏「主体复核台」→ 选同案 Markdown
$env:JUANJIAN_TOOL_UI="tk"; python main.py   # 回退旧 Tk 版
```
