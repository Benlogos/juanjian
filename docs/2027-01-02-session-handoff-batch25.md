# 2027-01-02 Batch 25 交接（下个 session 先读）

- 承接：`docs/2027-01-02-session-handoff.md`（上午交接，Batch 20–24 汇总）；本 session 只做 **Batch 25（覆盖率第四批：组件层 + 对照窗 + 基类 + 启动辅助 + 规则层）**
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` 仍 v0.12.0（未动）
- 报告：`docs/2027-01-02-coverage-batch25-widgets-ui.md`
- 一句话现状：**Batch 25 交付**（代码提交 `26a9bde`）：新增 4 个单测文件 + 扩展 `test_tool_window_base.py`（**41 tests**），8 个目标模块全部 **100%**，整体覆盖率 **89.78% → 91.17%**；顺手修掉真实缺陷「按钮尺寸动态属性 `size` 撞 `QWidget.size` → QSS 从未生效」（改 `btnSize`）；**762 tests OK（582.8s，ResourceWarning 0）/ static 185 py / ruff 0 / mypy 15 ok / 敏感门禁 313 文件 0 / `except Exception` 441 / ≥200 行函数 0 / 最大文件 1,957**。

## 1. 本时段交付（Batch 25，`26a9bde`）

| 模块 | stmts | 前 | 后 | 新测试 |
|---|---:|---:|---:|---|
| `ui_qt/quickfind_compare.py` | 379 | 84% | **100%** | `tests/test_qt_quickfind_compare_units.py`（9，新；离屏真 CompareWindow + 假宿主 QWidget 子类） |
| `ui_qt/tool_window_base.py` | 193 | 77% | **100%** | `tests/test_tool_window_base.py`（+7，共 12） |
| `ui_qt/widgets/feedback.py` | 266 | 74% | **100%** | `tests/test_qt_widgets_units.py`（9，新；inputs/cards/buttons/feedback 共用） |
| `ui_qt/widgets/inputs.py` | 82 | 60% | **100%** | 同上 |
| `ui_qt/widgets/cards.py` | 75 | 69% | **100%** | 同上 |
| `ui_qt/widgets/buttons.py` | 33 | 70% | **100%** | 同上 |
| `ui_qt/app.py` | 65 | 65% | **100%** | `tests/test_ui_app_startup.py`（7，新） |
| `desens_rules.py` | 160→158 | 75% | **100%** | `tests/test_desens_rules_units.py`（9，新） |
| **TOTAL** | 21,975 | 89.78% | **91.17%** | 未命中 2,246 → 1,941（-305）|

- 测试：721 → **762**（+41）；tests 文件 80 → 84，行数 24,539 → 25,724；生产 38,587 行（+1 注释）。
- 棘轮 `tools/coverage_thresholds.json`：`overall_min` **89 → 91**；新增 4 模块 `quickfind_compare 98 / tool_window_base 97 / widgets/feedback 95 / desens_rules 97`（门禁 17 → **21**）；`--tighten` 自动上调 `ocr_review 99 / main_window_desens 99 / main_window_shell 99 / quickfind_window_library 97 / quickfind_window_search 100`，其中 **`ocr_review` 人工回调 98**（实测 99.13 余量 0.13pt，连续第三次）、**`quickfind_window_search` 人工回调 99**（实测 100.00 零余量，442 stmts 留 1 行缓冲）。小文件（inputs 82 / cards 75 / buttons 33 / app 65）未设阈值，理由写报告 §4。
- 敏感门禁白名单：`tools/check_sensitive_content.py::_ALLOW_PHONE` 加 `13900000000`（`test_desens_rules_units` 的 `_norm_phone` 占位号）。

## 2. 顺带修复的真实缺陷：`size` 动态属性 → `btnSize`

- **问题**：`AppButton`/`Drawer` 关闭按钮/`NavItem` 调 `setProperty("size", "small"/"medium")`，但 `QWidget` 自带 `Q_PROPERTY(QSize size)` → `setProperty` 返回 `False` **静默失败**；`theme.py` 里 `QPushButton[size="small"] {…}`、`[size="large"] {…}` 从未匹配，按钮 small/large 尺寸规则形同虚设（单测 `b.property("size")` 拿到的是 `QSize(640,480)` 才暴露）。
- **修复**：动态属性改名 **`btnSize`**（`ui_qt/widgets/buttons.py`、`chrome.py`、`feedback.py`、`ui_qt/theme.py` 两条选择器）；`theme.build_qss` 全文快照 len 9,296→9,302 与 6 个 sha 更新（`tests/test_theme_qss_characterization.py`）；4 份特征快照同步（`quickfind_build_main` 15 `btnSize` + 15 `minH 32→24`；`quickfind_split` 8 + 5；`main_window_split` 36 + 日期占位；`rule_editor_dialog` 18 + 12）——`minH 32→24` 正是 `[btnSize="small"] { min-height: 14px }` 开始生效的投影。
- **口径**：以后给 Qt 控件加动态属性，**避开 QWidget/QObject 已有属性名**（`size`、`width`、`height`、`layoutDirection` 等）；用 `dynamicPropertyNames()` 断言写入成功。

## 3. 踩坑（已验证）

- **测试进程退出原生崩溃（exit 3221226525 / Git Bash 127）**：`test_busy_control_errors_and_repeat_busy` 打桩 `dlg2.close` 抛错 → `closeEvent` 没跑、100ms `QTimer` 还活着、只 `deleteLater()` 没处理事件 → 测试 12/12 绿但进程退出崩。修法：**打桩掉 Qt 自带关闭逻辑的测试要自己 `dlg._timer.stop()`，再 `deleteLater()` + 定向 `sendPostedEvents(dlg, DeferredDelete)`，最后 `processEvents()`**。排查法：逐用例跑看 `echo $?`（127/非 0 即定位）。
- **Qt 警告噪音**：已有 QApplication 后真调 `setHighDpiScaleFactorRoundingPolicy` 会打印 "must be called before creating the QGuiApplication instance"；`test_ui_app_startup` 成功路径改打桩断言调用，不真调。
- **夹具带日期**：`main_window_split_snapshot.json` 测试对比有 `_mask_dates`，但 `--write` 写回原样；重生成后手动把 `2027年01月02日` 归一为 `YYYY年MM月DD日`（脚本替换），否则夹具跨天漂。
- **改控件动态属性/QSS 会红 4 个特征快照测试**：`test_qt_dialogs_rule_editor_characterization`、`test_qt_main_window_split_characterization`、`test_qt_quickfind_build_characterization`、`test_qt_quickfind_split_characterization`；用各自 `--write` 或 `__main__` 重生成，逐键 diff 核对只有预期键再更新（本次核对：仅 `ADD btnSize` + `CHG minH`）。
- **Git Bash heredoc/多行 `-c` 带中文引号易 `unexpected EOF`**：脚本一律 `Write` 到 `F:/tmp/workbuddy/<task>/` 再跑（本次 `diff_snap.py` 即如此）。

## 4. CI 状态

- 本批代码 `26a9bde` 已 push → run **`53225497564`**（查询：`gh run view 53225497564 --json status,conclusion,jobs`）。
- 前时段遗留：`53174441996`（`6f789ee` rerun）卡 test 步 31 分钟已手动取消；`53221017710`（`757d225` 最新 docs）**success**（18m51s）。
- 若本批 CI 再遇 test 步异常慢/超时：先看是否又出现原生崩溃或窗口/定时器泄漏（见 §3），不要只归因 GitHub runner。

## 5. 待办（按优先级）

1. **Batch 26 = `juanjian_app/` 服务层**（本批未动，覆盖率缺口集中处）：`selfcheck_service` 68%（12 miss）/ `tool_windows` 69%（22）/ `single_instance` 76%（9）/ `detars_service` 78%（38）/ `lifecycle` 79%（21）/ `config` 88%（16）/ `manual_rules` 88%（17）/ `parse_service` 87%（15）/ `desens_service` 88%（19）/ `palette_search` 91%（8）；扩展 `tests/test_app_services.py`（无头、无需 Qt）。另有尾数：`quickfind_window_reading 90 / shell 91 / desens_scan 90 / desens_extract 93`、`widgets/chrome 95 / progress 95`、`theme 88%`（未设门禁）；`make_shortcut.py 52%` 评审是否 omit；`desensitize_core.py` 42% 纯门面不追。
2. **P3 健壮性**：`except Exception` 441 分类（先 `ui_qt` 前 ~150 条）。
3. **P4 性能**：`tools/perf_bench.py` + 测试时长治理（本地 762 tests 582.8s；CI 正常 18–20min，贴 40min 超时）。
4. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约至 2029-12-30 / MinerU 条款）+ 依赖升级演练。
5. **真实卷宗走查**未跑（仍全是合成数据 + 自动测试）。
6. **未发版**：`master` 自 v0.12.0（`7a4a7ed`）后累计 Batch 20–25 全部未发；`O:\release\` 离线包仍是 v0.12.0 基线（不含 `desens_scan.py` 等）。发版流程见上午交接 §3.7；发版前记得重生成快照/离线包按 `git diff --diff-filter=D` 清删除文件。

## 6. 关键口径（补充本批）

- Qt 动态属性勿用 Qt 既有属性名；按钮尺寸属性是 **`btnSize`**（`small/medium/large`，QSS 选择器 `QPushButton[btnSize="…"]`）。
- 特征快照（4 个 `*_snapshot.json` + `theme_qss_characterization` 内嵌 JSON）是行为锁，**有意改 UI/QSS 时同步更新并在报告说明**。
- 新测试专属经验：`mock.patch.object(PySide6 控件实例/类, "method", ...)` 可用；`QDialog.exec` 可类级打桩；假宿主给 `CompareWindow` 必须是 `QWidget` 子类（`QMainWindow(parent)` 要求）。
- 其余（Qt 窗口定向 DeferredDelete、敏感门禁白名单、中文文件 `encoding="utf-8"`、`coverage_gate` 口径）同上午交接 §4。

## 7. 相关文档

- 报告：`docs/2027-01-02-coverage-batch25-widgets-ui.md`（前后对照 / 覆盖内容 / btnSize 修复 / 棘轮 / 踩坑）
- 上一版交接：`docs/2027-01-02-session-handoff.md`；复盘：`docs/2027-01-02-session-retrospective.md`
- 路线图：`docs/2026-12-31-engineering-debt-roadmap.md`（§6 已加 Batch 25 交付、下一批改 Batch 26）
