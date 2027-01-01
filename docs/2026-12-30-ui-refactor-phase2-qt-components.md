# 卷见 UI 重构 Phase 2：PySide6 接入、设计系统与组件画廊

- 日期：2026-12-30
- 前置：Phase 0（`d249627`）、Phase 1 无头服务层（`79563d0`）
- 范围：依赖落盘与治理 + LGPL 许可归档 + `ui_qt/` 主题/组件 MVP + 组件画廊 + 测试；**尚未替换旧 Tk 主窗**（默认入口仍为 Tk，Phase 3 再做 Qt 主窗与三视图）。

## 1. 依赖落盘与治理

- 主环境 `<仓库目录>\env` 安装 `PySide6-Essentials==6.12.1`（依赖 `shiboken6==6.12.1`），`pip check` 无冲突。
- `requirements-env.txt` 增加 `PySide6-Essentials==6.12.1`；`requirements-env.lock.txt` 重生成：**121 包**（119 + 2，均带 sha256 hash；旧包 hash 未变，仅新增两包）。
- `release_matrix.json` 重生成并校验通过（env 121 包 / pii 23 包 / 直接依赖含 PySide6-Essentials / 锁 SHA 更新）。
- `licenses/` 归档：
  - `PySide6-6.12.1-LICENSE-LGPL-3.0.txt`、`PySide6-6.12.1-LICENSE-GPL-3.0.txt`（来源 PySide6 仓库 `v6.12.1` 的 `LICENSES/`）；
  - `PySide6-6.12.1-NOTICE.md`（版本/许可选择 LGPL-3.0 动态链接/源码获取要约/可替换性说明/Qt 内含第三方组件指引）；
  - `licenses/transitive/env/pyside6-essentials-6.12.1/`、`shiboken6-6.12.1/`（LGPL/GPL 原文 + wheel 自带 `LicenseRef-Qt-Commercial.txt`）；
  - 更新 `licenses/README.md`、`licenses/TRANSITIVE-LICENSES.md`（144 包：env 121 + pii 23，归档 138 包 / 273 份文件）、`THIRD_PARTY_NOTICES.md`、`docs/dependency-policy.md` 变更记录。
- 离线安装 `tools/install_offline.py` 按整目录复制 `env/`，PySide6 随环境自动带入，无需改白名单脚本。

## 2. `ui_qt/` 设计系统与组件

| 文件 | 内容 |
|---|---|
| `ui_qt/theme.py` | 浅色「云白 Indigo」/ 深色「深夜石墨」两套 token（BG/CARD/SIDEBAR/TEXT/MUTED/ACCENT/SUCCESS/WARN/DANGER/软底/边框/焦点环等）；`build_qss()` 全组件 QSS；`ThemeManager`（读取/保存 `界面设置.json`，即时切换全局样式表+调色板，信号 `themeChanged`）；`contrast_ratio/wcag_pass`；系统字体解析（Microsoft YaHei UI / Consolas） |
| `ui_qt/icons.py` + `assets/icons/*.svg` | 13 个 16×16 线性 SVG 图标（home/file-text/shield/search/check/lock/history/info/chevron-right/x/settings/plus/folder），`currentColor` 按主题色替换，按 DPR 2x 渲染 QPixmap/QIcon |
| `ui_qt/app.py` | `create_application()`：Qt6 高 DPI（PassThrough）、应用身份/图标/字体、ThemeManager 应用、异常钩子写 `logs/gui_errors.log`（可选弹窗）、`single_instance` 接入辅助 |
| `ui_qt/widgets/buttons.py` | `AppButton`（primary/default/soft/ghost/subtle/danger + small/medium/large + 图标）、`IconButton` |
| `ui_qt/widgets/cards.py` | `Card`（标题/说明/右侧动作/body 布局/flat）、`SectionHeader`、`Divider` |
| `ui_qt/widgets/inputs.py` | `Input`（invalid 态）、`Select`、`ToggleSwitch`（自绘胶囊开关，键盘焦点环）、`CheckBox` |
| `ui_qt/widgets/chips.py` | `Pill`（neutral/accent/success/warn/danger）、`StatusDot`（idle/run/ok/warn/err/now/done/...） |
| `ui_qt/widgets/progress.py` | `LinearProgress`、`StagePipeline`（六阶段 done/now/ready/todo 自绘 + 点击阶段信号）、`StepList` |
| `ui_qt/widgets/table.py` | `TableModel`（QAbstractTableModel，状态色 role）+ `DataTable`（行选择/空态文字绘制） |
| `ui_qt/widgets/feedback.py` | `InfoBar`（info/success/warn/danger）、`EmptyState`（跟随主题换图标色）、`Toast`、`ModalDialog`（含 `confirm`）、`Drawer`、`CommandPalette`（筛选/↑↓/Enter/Esc/回调） |
| `ui_qt/widgets/chrome.py` | `Sidebar`（分组导航 + active 态 + 底部入口 + 离线提示）、`TopBar`（面包屑/文档/搜索/主题）、`StatusBar` |
| `tools/qt_gallery.py` | 组件画廊窗口（侧栏/顶栏/状态栏/流水线/表格/步骤清单/按钮/提示/表单/空态）；`--theme light|dark`、`--shot PNG`、`--width/--height`；`run_gallery()` 可编程调用 |

`juanjian_app/single_instance.py`：Windows 命名 Mutex 单实例 helper（Qt-free，供 `ui_qt.app` 后续主入口使用）。

## 3. 视觉与可访问性验证

- **WCAG 对比度**：浅/深主题 14 组关键色对全部 ≥ 4.5（light 最低 4.61，dark 最低 4.66；`tests/test_qt_ui.py` 固化）。
- **字体与中文**：原生 `windows` 平台解析到 `Microsoft YaHei UI`，`QFontMetrics` 度量正常；`ui_qt` 源码 AST 检查**不含 tkinter / ui_theme / mineru_gui / PySide6-in-services**。
- **DPI 走查**：用 `QT_SCALE_FACTOR=1.0/1.25/1.5` 运行 `qt_gallery.py --shot`，实测 devicePixelRatio=1.104/1.380/1.656（截图 1413×1303 / 1767×1629 / 2120×1954），布局无截断/重叠；浅色、深色截图人工核对通过（截图仅存临时目录，未入库）。
- 主题即时切换：`ThemeManager.apply/toggle` 重刷全局 QSS + 调色板，无需重启。

## 4. 测试与门禁结果

| 门禁 | 结果 |
|---|---|
| `unittest discover -s tests` | **470 tests OK**（原 460 + 新增 Qt 10；约 78s） |
| `tests/test_qt_ui.py` | 10 tests OK（主题对比度/QSS/主题切换持久化/图标/字体/控件/表格/命令面板/弹窗/画廊截图；缺 PySide6 时整类 skip） |
| `tools/static_checks.py` | 115 个 `.py`，0 问题 |
| `tools/ui_smoke.py --no-shots` | 19/19 |
| `selfcheck.py` | 44 项通过，0 失败（含已装==锁 121 包、已装==矩阵、pip check） |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `--check-files` | 一致（0 差异 / 0 静态问题） |
| `tools/make_hashed_locks.py --check` | env 121 包 + pii 23 包，均有 hash |

## 5. 边界与下一步

- 旧 Tk 主窗仍是默认入口；`ui_qt` 尚未接入主窗/三视图（Phase 3）。
- Qt UI 测试在缺 PySide6 的环境自动跳过；CI 静态任务不安装运行环境，保持原状。
- Qt 内第三方组件归属清单（如 PCRE2/zlib 等随 Qt 分发的组件）已在 `licenses/PySide6-6.12.1-NOTICE.md` 说明获取口径，发布前如需逐项归档从 Qt 源码 `qt_attribution.json` 补齐。
- **Phase 3 下一步**：在 `ui_qt` 实现主窗（原生标题栏、侧栏/顶栏/状态栏 + 三视图：今日书案 / 文档解析 / 信息脱敏），接入 `juanjian_app` 的 `EngineController`/`ParseTracker`/`DesensService` 与 `tools/qf` 等；`main.py` 用 `--ui qt|tk` 开关，默认仍 tk。

## 6. 复现命令

```powershell
cd <仓库目录>
.\env\Scripts\python.exe tools\qt_gallery.py --theme light --shot <临时目录>\gallery_light.png
.\env\Scripts\python.exe tools\qt_gallery.py --theme dark  --shot <临时目录>\gallery_dark.png
.\env\Scripts\python.exe -m unittest tests.test_qt_ui
.\env\Scripts\python.exe selfcheck.py
```
