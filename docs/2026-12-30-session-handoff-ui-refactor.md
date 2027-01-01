# 2026-12-30 Session 交接文档（真实测试修复 + UI 重构 Phase 0~3）

> 注：本文件是上午 session 的 Phase 0~3 交接；后续 Phase 4（上/下）与 Phase 5（一）已完成，
> **最新交接请看 `docs/2026-12-30-session-handoff-phase4-5.md`**。

- 日期：2026-12-30（本 session 约 11:33 ~ 15:06）
- 仓库：`<仓库目录>`（`master`）；工作区：`<工作区目录>`
- 版本：仍 `v0.10.0`（未升版本、未重新打包、**未 push**；所有提交只在本地 master）
- 当前 HEAD：**`7ed46b9`** `feat(ui): Phase 3 Qt 主窗（三视图/拖放/托盘/主题）并默认切到 Qt 入口（--ui tk 可回退）`
- **一句话状态**：真实测试反馈的一批修复已收口；卷宗速查补了对比窗缩放/预览编辑校正稿；UI 重构 Phase 0~3 已完成，**`main.py` 默认入口已切到 Qt 主窗**（`--ui tk` 可回退），旧 Tk 壳仍保留；下一步 Phase 4 补齐 Qt 侧其余视图/弹层/预览/工具，并做真实卷宗走查。

---

## 1. 本 session 提交清单

| 提交 | 内容 |
|---|---|
| `e915546` | 真实卷宗测试反馈修复收口（此前 19 个未提交文件：OCR 表格/元信息、主体前缀裁剪、速查分栏/加载提示/整行点击、文案与隐私清理） |
| `38f3f39` | `docs/2026-12-30-session-retrospective.md` 复盘收录（更新收口状态） |
| `9c3e31e` | 打码：斜排浅灰水印改为**直接擦除墨迹**（正文不再被水印黑块连坐）；页外 OCR 幽灵矩形跳过；verify 增加水印处理完整性；新增 `tests/test_redact_watermark.py` |
| `98196b3` | 打码自检未通过文案去「！」「⚠️」保持红字并统一为「自检未通过——遮挡块未落全：…如未人工核对请勿外发」；单实例提示补充退出等待 |
| `45282e4` | 速查对比窗整体缩放（左文+右原页同步、适应/−/100%/+、Ctrl+滚轮、滚动条/拖拽平移、`compare_zoom` 持久化） |
| `0b06393` | 对比窗缩放/游标修复：原页画布不再继承 PanedWindow 的左右拖拽游标；打开强制聚焦并置前；Toplevel 滚轮按指针路由 |
| `6f7592f` | 速查预览里「编辑校正稿」：原地删改 → 写回 `OCR校正稿.md` → 重建本卷索引；`apply_preview_edits` 行对齐保真；守卫未保存切换/表格/过期索引 |
| `d249627` | UI 重构 Phase 0：PySide6 依赖验证/决策记录 `docs/2026-12-30-ui-refactor-phase0-pyside6.md` + `tools/pyside6_probe.py` |
| `79563d0` | UI 重构 Phase 1：新增 `juanjian_app/` 无头服务层（config/engine/parse/desens/selfcheck/tool_windows/lifecycle），旧 Tk 壳改调服务；`docs/2026-12-30-ui-refactor-phase1-services.md` |
| `87c05b9` | UI 重构 Phase 2：`env` 装 `PySide6-Essentials==6.12.1`；重锁 121 包/矩阵/许可归档（LGPL-3.0+GPL-3.0 原文、PySide6 NOTICE、transitive 273 文件）；新增 `ui_qt/` 主题/图标/组件 + `tools/qt_gallery.py` + `tests/test_qt_ui.py`；`docs/2026-12-30-ui-refactor-phase2-qt-components.md` |
| `7ed46b9` | UI 重构 Phase 3：`ui_qt/main_window.py` Qt 主窗三视图接入真实服务（解析/脱敏/引擎/自检/托盘/拖放/主题/日志）；`main.py` 默认 qt、`--ui tk` 回退；新增 `tests/test_qt_main_window.py`；`docs/2026-12-30-ui-refactor-phase3-qt-main-window.md` |

---

## 2. 当前功能状态（真实使用视角）

### 真实测试反馈修复
- **斜排水印打码**：`redact_pdf.plan` 识别「斜排 + 全文重复」的敏感 span，记逐字擦除框 `pages[i]["wm"]`；`render` 在字符框内擦除浅灰/中性水印像素（保护紧邻深色正文笔画，纸白背景估计回填），擦不动（深/彩水印）自动回退黑块；`verify` 校验水印全部处理；说明文件标「水印擦除」。
  - 实测多页真实样本：数百块 + 擦除上千处，`safe=True`，耗时约 60s；水印里姓名/执业证号消失，正文保持可读。
- **速查对比窗**：右上「适应/−/百分比/＋」缩放 75%~300%（1.0=适应窗口），Ctrl+滚轮任意位置/快捷键；放大后滚动条+拖拽平移；左侧文字字号同步；`compare_zoom` 持久化；原页游标正常箭头（分隔条仍左右箭头）。
- **速查预览改校正稿**：中间按钮「编辑校正稿」→ 原地删改 → 保存到 `OCR校正稿.md`（原地更新；无则按 `校阅/<名>/导出` 生成）→ `index_document(force=True)` 重建本卷索引并重跑搜索。保留未改行/空行/Markdown 标记；表格行/偏移不符/外部修改（md_sha256）拒绝保存。**注意**：以后在 OCR 校阅台重新导出校正稿会覆盖这里的修改（编辑态有提示）。
- **打码自检失败文案**：红字、无感叹号/⚠️；内容格式如上。说明文件同步弱化。

### Qt 主窗（Phase 3，当前默认入口）
- 启动：`python main.py`（默认 Qt）；回退旧 Tk：`python main.py --ui tk` 或 `JUANJIAN_UI=tk`。
- `ui_qt/main_window.py` MainWindow：原生标题栏 + `Sidebar`（工作台三视图 / 工具 / 其他）+ `TopBar` + `StatusBar` + 可折叠日志面板。
- **今日书案**：六阶段 `StagePipeline`、最近文书 `DataTable`、引擎状态卡（`EngineController` 异步探测）、阶段 `StepList`。
- **文档解析**：添加 PDF/图片（QFileDialog/拖放）、基础/精细档位、开始/取消、进度条+文案、日志、选中文书检查器；后台 `run_parse_batch` + `ProgressTracker`，QTimer 轮询队列。
- **信息脱敏**：待脱敏表、预览区、标准/轻度、生成映射表开关+明文告警、预览/开始脱敏；后台 `run_preview_worker`/`run_desens_worker`，保留过期忽略/选项变化重算。
- 其它：浅/深主题即时切换（`界面设置.json`）；Ctrl+K 基础命令面板；运行自检对话框；关于；输出目录；卷宗速查子进程；关闭隐藏托盘/`close_action=exit` 确认退出；拖放文件/文件夹；日志按 tag 上色。
- **当前仅为 Phase 3 MVP**：OCR 校阅台/主体复核台/PDF 打码目前是过渡提示（Phase 4/5）；信息脱敏复杂预览（别名高亮/残留标红/逐条处理）、操作记录页、历史页、完整命令面板/快捷键帮助、设置/隐私/规则抽屉等仍在旧 Tk 壳（`--ui tk` 可用）。

### 无头服务层（Phase 1）
- `juanjian_app/config.py`：`gui.json`、`界面设置.json`、`workbench_state.json` 构建/清洗；`get_close_action/set_close_action`。
- `juanjian_app/engine_service.py`：`EngineController` 探测节流/合并/状态合并。
- `juanjian_app/parse_service.py`：`pending_paths/format_progress/ProgressTracker/run_parse_batch`。
- `juanjian_app/desens_service.py`：`opts_fingerprint/build_desens_opts/preview_result_decision/run_preview_worker/run_desens_worker/format_stat_messages/stat_summary`。
- `juanjian_app/selfcheck_service.py`：隐藏控制台自检子进程。
- `juanjian_app/tool_windows.py`：子进程记录/轮询/退出日志/回调。
- `juanjian_app/lifecycle.py`：`busy_description/cleanup_for_close/close_action`。
- `juanjian_app/single_instance.py`：Windows 命名 Mutex helper（Phase 2 新增，Qt 入口使用）。
- 旧 `mineru_gui.py` / `workbench_ui.py` / `ui_theme.py` 已改调上述服务，行为保持；旧 Tk 测试全绿。

---

## 3. 依赖 / 许可 / 打包状态

- `env/` 已安装 `PySide6-Essentials==6.12.1` + `shiboken6==6.12.1`；未装 `PySide6` 元包（无 WebEngine/Addons）。
- `requirements-env.txt` 已加 `PySide6-Essentials==6.12.1`；`requirements-env.lock.txt` **121 包**（旧 119 + 2，旧包 hash 不变）；`release_matrix.json` 已重生成并通过 `--check`/`--check-files`；`selfcheck.py` 44/44（含 pip check、已装==锁/矩阵）。
- 新增 `licenses/PySide6-6.12.1-LICENSE-{LGPL-3.0,GPL-3.0}.txt`、`licenses/PySide6-6.12.1-NOTICE.md`（LGPL-3.0 选择、动态链接、可替换 DLL、源码要约、Qt 内含第三方组件指引）；`licenses/transitive/env/pyside6-essentials-6.12.1/`、`shiboken6-6.12.1/`（LGPL/GPL 原文 + wheel 自带 `LicenseRef-Qt-Commercial.txt`）；更新 `THIRD_PARTY_NOTICES.md`（144 包/138 归档包/273 文件）、`licenses/TRANSITIVE-LICENSES.md`、`licenses/README.md`、`docs/dependency-policy.md`、`AGENTS.md`。
- 未改版本号、未重打离线包；发版前仍需：
  - 视需要补 Qt 内含第三方组件逐项归属（`licenses/PySide6-6.12.1-NOTICE.md` 已有获取口径；从 Qt 源码 `qt_attribution.json`/`LICENSES` 归档）。
  - 离线包打入新 `env/` 后预计增约 +219MB 安装体积 / 7z 约 +48MB；按 `docs/dependency-policy.md` 重生成矩阵/自检并跑 `release_check --profile package`。

---

## 4. 验证基线（新 session 开工先跑）

```powershell
cd <仓库目录>
git status --short
git log --oneline -3
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\make_release_matrix.py --check
.\env\Scripts\python.exe tools\make_hashed_locks.py --check
.\env\Scripts\python.exe -m unittest tests.test_qt_ui tests.test_qt_main_window
```

- 本 session 最后已知结果：
  - **477 tests**（Phase 3 后）：476 通过；唯一失败 `test_fsutil_locks.SingleInstanceTests.test_second_acquire_in_same_session_is_rejected` 是因为**维护者本机还开着一个 14:28 启动的旧 Tk 卷见实例**占着 `Local\JuanJian-Main-v1` Mutex，不是回归。
  - `ui_smoke --no-shots`：18/19，唯一失败「仓库真实 home/ 未被写入」同因该旧实例写 home；关闭旧实例后此前基线是 19/19。
  - `static_checks` 117 个 `.py` 0 问题；`selfcheck` 44/44；`release_check(repo)` 通过；矩阵/锁校验通过。
  - Phase 2 时全量 470 tests OK（Qt 测试安装后；`tests/test_qt_ui.py` 缺 PySide6 会自动 skip）。
- **开工前请确认没有旧卷见/速查实例在跑**（任务管理器/托盘退出），否则单实例测试与 `ui_smoke` 的 home 断言会失败。

---

## 5. 关键坑 / 经验（避免重踩）

1. **真实卷宗信息不进仓库/测试/文档/临时脚本**；临时文件放 `F:/tmp/workbuddy/<任务>`，完成后清空。
2. **水印打码**：OCR 文本层里斜水印每字是旋转方框，按横排行分组会拼出横跨正文的巨块；必须按逐字框擦除浅灰水印像素（保护紧邻深色正文笔画），否者回退黑块；页外幽灵文字矩形跳过，否则自检会因永远画不到坐标的块误报失败。
3. **Tk 对比窗**：`PanedWindow.sashcursor` 会被空游标子窗继承 → 子窗要显式 `cursor="arrow"`；Windows 滚轮事件按焦点窗口发，需要 Toplevel 上按指针位置路由并 `focus_force`/置前；普通滚轮在缩放后要路由到画布/文字区。
4. **速查校正稿**：写回源稿按块原始非空行对齐，保留空行与 Markdown 标记；表格行不支持在速查里改；保存前校验 `md_sha256`；后续校阅台再导出会覆盖手动改稿。
5. **Qt 字体/offscreen**：Windows `offscreen` 平台不枚举系统 `msyh.ttc`，中文渲染成方框；Qt UI 冒烟必须用默认 `windows` 平台，或在测试启动时 `QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")`。
6. **PySide6 许可**：`PySide6-Essentials` wheel 只带 `LicenseRef-Qt-Commercial.txt`，不带 LGPL/GPL 全文；已从 PySide6 `v6.12.1` 仓库 `LICENSES/` 归档，改版本时要重新归档。
7. **`main.py` 入口**：默认 Qt；`mineru_gui` 通过模块 `__getattr__` 惰性导入（老测试 `entry.mineru_gui` 仍通过）；`--ui tk`/`JUANJIAN_UI=tk` 回退。改入口时保留 `mineru_gui.main()` 字面行与既有测试兼容。
8. **Qt 主窗**：所有后台线程只往 `queue.Queue` 投事件，主线程 QTimer 轮询；不要跨线程碰 Qt 控件；`shutdown_now()` 供测试清理（不会调 `core.stop()`）；正常关闭 `closeEvent` 走托盘/退出确认。
9. **QSS 动态属性**：改 `variant`/`active`/`invalid` 后要 `theme.repolish()`；`QPushButton[variant=...]` 规则会覆盖通用 `:disabled`，disabled 规则已补在各 variant 之后。
10. **测试命令**：Git Bash 中文/引号/heredoc 容易 `unexpected EOF`，多行脚本/提交信息写临时文件再跑；PowerShell 工具优于从 bash 调 powershell。

---

## 6. 下一阶段（Phase 4 起）建议顺序

> 总计划仍是 `ui_prototypes/B方案界面重构计划.md`；`docs/2026-12-30-ui-refactor-phase3-qt-main-window.md` 记录 Phase 3 交付。

**Phase 4（Qt 补齐其余视图/弹层）**
1. 先用 Qt 主窗跑真实卷宗走查：`python main.py`（默认 Qt），验证真实 MinerU 解析、脱敏（规则/模型）、长任务取消、日志、托盘、退出确认；发现问题先修。
2. 完整信息脱敏预览视图：别名高亮/残留标红/重算提示/后台线程代际/逐条点名（旧 Tk `_show_preview` 逻辑 + `juanjian_app.desens_service`），以及脱敏选项/规则编辑抽屉。
3. 其余视图/弹层：操作记录页、关于页完整版、快捷键帮助、完整命令面板（搜索防抖+后台+新队列/代际）、输出目录/隐私与缓存/编辑规则/残留处理抽屉、历史/项目界面；补 PDF 打码入口（接 `redact_pdf.redact_pdf` + 水印擦除验证）。
4. 平台验收清单（计划 §6.2）：关闭托盘/退出确认/最小化恢复、启动首帧、命令面板、子进程隐藏、拖放、主题持久化、配置兼容、单实例提示、安全文案不弱化。

**Phase 5（可选/按需）**：三个独立工具窗（OCR 校阅台、主体复核台、卷宗速查）逐窗从 Tk 迁到 `ui_qt`；当前它们在 Qt 主窗仍由独立 Tk 子进程承担（卷宗速查可拉起；OCR/主体/PDF 打码目前是过渡提示）。

**Phase 6**：`--ui tk` 回退至少保留一个发布周期；清理旧 Tk 遗留壳/`mineru_gui.py` 引用，更新文档/发布说明/离线包；版本号/打包/push 严格等维护者指令。

---

## 7. 待维护者拍板 / 注意

- 当前 `main.py` 默认 Qt 是 Phase 3 期间按维护者"Qt 主窗先切上"提前切换的；若希望恢复默认 Tk，只需把 `main.py:choose_ui` 的默认值从 `qt` 改回 `tk`（并同步 `tests/test_qt_main_window.py::test_entry_choose_ui`）。
- 真实卷宗解析/脱敏/打码尚未在 Qt 主窗全体实测过一整卷；先用 `--ui qt` 走一遍，若遇到问题有 `--ui tk` 回退。
- Qt 主窗目前未接：OCR 校阅台、主体复核台、PDF 打码、操作记录完整页、隐私/规则抽屉、快捷键帮助；这些计划 Phase 4/5。
- 发版前待办：Qt 第三方组件归属归档、离线包重建（含 PySide6 ~+48MB 7z 估算）、重新生成矩阵/自检/release_check package、push。
- 本机旧实例若仍开着：先托盘退出并等几秒释放 Mutex，再启动新（Qt）卷见。
