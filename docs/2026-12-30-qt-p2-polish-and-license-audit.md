# 第二轮审查 P2 交互补丁批 + 许可口径对齐（2026-12-30 深夜）

> 接 `docs/2026-12-30-session-handoff-review2-round.md`（基线 `3e44bee` = `731d82c` + 交接文档）。
> 本批只做审查报告 §4.2 / §4.3 / §4.4 里**不涉及产品拍板**的 P2 项 + 许可归档对账；**未 push、未升版**（仍 v0.11.0）。

## 1. 主题与可访问性（`ui_qt/theme.py`、`widgets/chrome.py`、`widgets/feedback.py`、`widgets/progress.py`、`ocr_review.py`、`quickfind.py`）

- **hover 对比度达 AA**：新增 token `ACCENT_SOFT_HOVER` / `ACCENT_SOFT_HOVER_FG` / `DANGER_ON`；`soft:hover` 浅色 `#DCE2FD`+`#4F46E5`（4.89）、深色 `#3B4678`+`#C7D2FE`（6.03）；`danger:hover` 深色改深字 `#0F1115`（6.83，原白字 2.39 不达 AA）。测试把 hover/dot 组纳入 4.5 断言。
- **侧栏 logo / InfoBar 圆点随主题**：`Sidebar.refresh_theme()`、`InfoBar.refresh_theme()` + `changeEvent`（PaletteChange/StyleChange）重刷内联样式；圆点文字统一用 `ON_ACCENT`（浅色白字 / 深色深字）。`main_window._apply_theme_icons` 同步按钮文案（启动即深色时显示「浅色」）。
- **键盘可达**：`StagePipeline` 加 `StrongFocus`、`←/→/Home/End` 移动、`Enter/空格` 打开、聚焦环绘制、`accessibleName/Description`；`StepList.set_detail()` 真更新说明（主窗今日书案 `_refresh_home` 调用）；`ocr_review.ClickableCard/ClickableLabel` 与 `quickfind.ClickableFrame`（含 `ResultItem` 继承）支持 Enter/空格激活。
- **Dialog / 菜单释放**：`_open_preview_dialog` 结束 `deleteLater` 并清 `_preview_dialog`；顶层菜单、预览/主体复核/速查的右键菜单 `exec` 后 `deleteLater`；主体复核 `PreviewResultDialog` 替换时关旧并 `deleteLater`。

## 2. 主窗脱敏交互（`ui_qt/main_window.py`）

- **批量脱敏/预览进行中锁定选项开关**：`_set_desens_controls` 禁用 `desens_map_switch` / `desens_model_switch`；`_refresh_model_ui` 在 `desensing` 时禁用「生成候选」；`_on_map_toggled` / `_on_model_toggled` 在忙碌时回退状态防绕过。
- **结束后自动重算预览**：新增 `_preview_needs_recompute()`（pending / 目标文件变了 / 当前选项指纹 ≠ 预览时指纹）与 `_resume_pending_preview()`，在批量 `done` / `idle` 后调用（`desensing` 中不重入）。
- **表格刷新保留选中**：`_refresh_desens_table` / `_refresh_parse_table` 重建行后按原行号恢复选中（`blockSignals` 包裹，不触发状态栏覆盖）。

## 3. 卷宗速查（`ui_qt/quickfind.py`、`quickfind.py`）

- **放大后拖拽平移修复**：`PageView` 的事件过滤器改挂 `viewport()`（label 设了 `WA_TransparentForMouseEvents`，事件根本不会到 label），按下/移动/释放走 viewport 坐标。
- **进度卡控件不再泄漏**：`_clear_layout` 递归清理嵌套 `addLayout` 子布局里的控件并 `setParent(None)+deleteLater`；重复刷新控件数稳定、取消按钮只剩 1 个。
- **命中超 50 条文案**：`meta` 加「（仅显示前 50 条）」，分页标签写「显示前 50 / 共 N 条」，不再把总命中说成 50。
- **切库/关窗不卡 UI + 代际彻底**：`_cancel_all_jobs` 不在 UI 线程 `join`（只取消 + 推进 `_lib_gen`，旧 worker 记入 `_retired_workers` 自行退出）；所有 `job/progress/job_done` 事件带 gen，`_drain_queue` 统一丢弃旧代际事件；`ingest_pdf` 新增 `cancel` 检查（解析后若已取消不再建索引）和可选 `index_lock`（索引写入与保存校正稿/刷新重建串行，RLock）。
- **校正稿保存**：重搜沿用原始查询串（保留 `p:3-5` 范围，`_search_raw_query`）；保存/重建后清 `_layouts`；`_layout_for` 不缓存 `None`（解析稿补上后刷新可命中）；拖动分栏 `_schedule_save_state` 250ms 防抖写状态文件（内存 `state` 仍立即更新）。

## 4. 许可与资产口径对齐（`licenses/*`、`THIRD_PARTY_NOTICES.md`、`assets/icon/README.md`、`assets/icons/README.md`）

- **归档计数按实物更正**：`licenses/qt-6.12.1-thirdparty/` 实际 = `SPDX/` 27 份、`components/` 43 份、`attribution/` 79 份（qtbase 85 个条目共用 79 份 `qt_attribution.json`；合计 149 份不变）。同步修正 `Qt-6.12.1-ThirdPartyNotices.md`、`PySide6-6.12.1-NOTICE.md`、`licenses/README.md`、`THIRD_PARTY_NOTICES.md`、`docs/dependency-policy.md`、Phase 6 报告/复盘/v0.11.0 发布说明（备注更正）。
- **76 个 Qt6 DLL 实物清单**：`PySide6-6.12.1-NOTICE.md` 补分组清单——qtbase+qtsvg 14（实际加载）、qtdeclarative 55、qttools 4、qtlottie 3（未主动导入/加载）；另 13 个非 Qt6 运行库；保留 wheel 自带 `pyside6_essentials-6.12.1.dist-info/licenses/` 与 `sboms/`。**待办**：下一版剥离未加载的 62 个 DLL 或补齐对应 attribution（对外分发前法务确认）。
- **LGPL 书面要约**：补有效期（自 2026-12-30 起 3 年至 2029-12-30）与联系方式（GitHub Issues / NOTICE）。
- **自制资产出处**：新增 `assets/icons/README.md`（13 个 SVG 自绘、Apache-2.0、未抄第三方图标库）；`THIRD_PARTY_NOTICES.md` 增「卷见自制资产」节；`assets/icon/README.md` 补具体来源（书法空间《圭峰禅师碑》宋拓 `g_16.jpg` 第 16 页裁切矩形 (588,1500)–(780,1664)）。

## 5. 验证

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` 全量 | **646 tests OK**，ResourceWarning **0**（原 629 + 17 新增回归） |
| `tools/qt_smoke.py` | **37/37** |
| `tools/static_checks.py` | 141 个 `.py`，**0 问题** |
| `tools/release_check.py` repo / package（旧 v0.11.0 发布目录） | 均通过 |
| 新增测试 | `tests/test_qt_polish_widgets.py`（5）、`test_qt_quickfind.PolishUiTests`（7）、`test_quickfind.IngestTests` +2、`test_qt_main_window` +3 |

## 6. 本批未做 / 仍留

- 同构三窗抽公共基类；主体复核恢复备份/保存映射后台化（仍主线程同步）。
- Qt 未加载模块 attribution 归档或剥离（见 §4 待办）。
- 真实卷宗 `python main.py` / 三工具窗人工走查（尤其本轮改的 drag pan、主题切换、键盘流水线）。
- push 与 v0.11.1 补丁版（待维护者拍板）；CI test job 首次真实运行仍待 push 后观察。
