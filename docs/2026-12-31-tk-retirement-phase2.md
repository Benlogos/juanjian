# 2026-12-31：旧 Tk 退役第二阶段（删除旧 Tk 源码与测试）

- 前置：`docs/2026-12-31-tk-retirement-phase1.md`（第一阶段：保留代码、入口彻底不拉起 Tk）
- 维护者拍板：**直接删除**（git 历史与 v0.11.2 离线包保留旧代码）
- 本批把旧 Tk 栈从仓库彻底移除：源码 10 个文件、纯 Tk 测试 11 个文件，混合测试去掉 Tk 用例保留核心逻辑；`selfcheck` 51 → 48 项、`static_checks` 146 → 125 个 `.py`；测试 664 → 484。

## 1. 删除的旧 Tk 源码（10 个）

`mineru_gui.py`、`workbench_ui.py`、`ui_theme.py`、`ui_kit.py`、`tray.py`、`drop_target.py`、`entity_review_ui.py`、`ocr_review_ui.py`、`quickfind_ui.py`、`tools/ui_smoke.py`

- 删除前确认：非测试代码中只有旧 Tk 栈自身互相引用（`ui_kit` ← `workbench_ui`；`ui_theme` ← `*_ui.py`；`drop_target`/`tray` ← `mineru_gui`），`juanjian_app/`、`ui_qt/`、`*_qt.py`、`main.py` 均不依赖；`eval/` 为 gitignored 的本地试验目录，不在仓库内。
- 删除后 `ui_qt/*` / `juanjian_app/*` / `main.py` 无任何 tkinter 导入（`test_qt_ui.test_no_tkinter_import_in_qt_or_services` 继续把守）。

## 2. 删除的纯 Tk 测试（11 个文件，180 个用例）

| 文件 | 用例数 |
|---|---|
| `tests/test_workbench_ui.py` | 41 |
| `tests/test_quickfind_ui.py` | 20 |
| `tests/test_ocr_review.py` | 19 |
| `tests/test_review_entry.py` | 14 |
| `tests/test_entity_review_ui.py` | 13 |
| `tests/test_accessibility.py` | 10 |
| `tests/test_close_protocol.py` | 10 |
| `tests/test_ocr_editor_commit.py` | 6 |
| `tests/test_theme.py` | 6（Qt 主题对比度/持久化由 `test_qt_ui` / `test_qt_polish_widgets` 覆盖） |
| `tests/test_b3_7_titlebar.py` | 5 |
| `tests/test_privacy_ui.py` | 3 |

## 3. 混合测试：去掉 Tk 用例、保留核心逻辑

| 文件 | 删除 | 保留 / 改写 |
|---|---|---|
| `test_activity_log.py` | OcrReviewOplog / MainHooksOplog / EntityReviewOplog（3） | 操作记录核心 9 项 |
| `test_b3_2_details.py` | PaletteAsync（3）/ SubwindowErrorHandler（2）/ DropTargetRecovery（1） | MakeShortcutTests 2 项（重写文件，只留快捷方式） |
| `test_ocr_layout.py` | `test_ui_highlights_selected_element_and_degrades`（1） | OCR 坐标层 6 项 |
| `test_quickfind_b1.py` | QuickSwitchIsolationTests（1，Tk 切库） | 排序下推 / 表格定位 / 缓存路径 5 项 |
| `test_quickfind_v12.py` | QuickFindV12UiTests（5） | PageRangeSyntaxTests 1 项 |
| `test_report_gate.py` | EntityReviewGateUiTests（1） | 闸门口径 14 项；`demo_documents` 改从 `ui_qt.entity_review` 导入 |
| `test_review_enhancements.py` | OcrUiEnhancement（5）/ EntityReviewEnhancement（5） | TableStructureTests 3 + QualityHintTests 1（重写文件） |
| `test_privacy_boundary.py` | Tk 版 QuickFindStateProtection（1） | 改为 secure_store 层同口径测试（write_json 密文 + 旧明文可读） |
| `test_b2_guardrails.py` | AsyncGenerationTests（4）/ RunOptionsSnapshotTests（1，Tk App 方法） | 版本单一来源改为扫顶层模块；其余护栏不变 |
| `test_fsutil_locks.py` | `mineru_gui._acquire_single_instance` | 改测 `juanjian_app.single_instance`（acquire/release/DEFAULT_MUTEX） |
| `test_engine_lifecycle.py` | `test_gui_cancel_sets_event_and_disables_button`（1，Tk App） | 引擎生命周期其余不变 |
| `test_secure_store.py` / `test_review_export.py` | `from entity_review_ui import demo_documents` | 改从 `ui_qt.entity_review` 导入（逐字一致） |
| `test_release_check.py` | 合成包里的 `tools/ui_smoke.py` | 改 `tools/qt_smoke.py`（文件名） |

- Qt 侧覆盖说明：复核台筛选/批量/备份恢复/导出确认、速查切库代际、OCR 校阅、主题对比度等已有 `test_qt_*` / `test_app_services` 覆盖（不改）。
- 删掉的 Tk App 专属逻辑（`_flush_desens` 代际、`on_d_run` 主线程快照、`on_parse_cancel`）在服务层已有等价实现与测试：`juanjian_app.desens_service.preview_result_decision` / `opts_fingerprint` / `run_desens_worker`（`test_app_services` 覆盖）。

## 4. 其它同步

- `selfcheck.py`：移除 3 个文件检查（mineru_gui.py / tray.py / ui_kit.py）与「复核台模块」元组里的 5 个旧 Tk 文件 → **51 → 48 项**。
- 代码 docstring 清理：`main.py`、`*_qt.py`、`quickfind.py`、`tools/qt_smoke.py`、`ui_qt/__init__.py`、`ui_qt/theme.py`、`ui_qt/entity_review.py`、`ui_qt/ocr_review.py`、`ui_qt/quickfind.py`（不再写「旧 Tk 代码暂留仓库」等过期表述）。
- `README.md`：目录树删除 6 行旧 Tk 文件、自检计数 51 → 48。
- `AGENTS.md`：仓库导览删除旧 Tk 文件行并加退役说明；`selfcheck` 计数 51 → 48；文档索引加本报告。

## 5. 验证快照（2026-12-31）

| 门禁 | 结果 |
|---|---|
| `tools/test_runner.py`（开发机） | **484 tests OK**，ResourceWarning **0**（约 5.5 分钟；原 664 减 180 个 Tk 用例） |
| `tools/static_checks.py` | 125 个 `.py`，0 问题（原 146，减 21 个文件） |
| `tools/qt_smoke.py` | **37/37** |
| `selfcheck.py` | **48/48** |
| `tools/release_check.py --profile repo` | 通过 |
| `tools/make_release_matrix.py --check` / `make_hashed_locks.py --check` | 一致 / 通过 |

- 本批未改核心算法、未升版；v0.11.2 已发布（tag `2358806`），本批改动随下个版本发布。
- 历史报告（`docs/` 下带日期的旧文档）里提到旧 Tk 文件属历史记录，保留不改。
