# 2027-01-02 Batch 26 交接（下个 session 先读）

- 承接：`docs/2027-01-02-session-handoff-batch25.md`（Batch 25）；本 session 连做 **Batch 25（UI 组件/对照窗/基类/启动辅助/规则层）** + **Batch 26（`juanjian_app/` 服务层）** 两批覆盖率攻坚
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public）；`version.py` 仍 v0.12.0（未动）
- 报告：`docs/2027-01-02-coverage-batch25-widgets-ui.md`、`docs/2027-01-02-coverage-batch26-services.md`
- 一句话现状：**两批共 75 个新测试，19 个模块全部 100%**（UI 组件层 8 + 服务层 11）；整体覆盖率 **89.78% → 91.98%**（21,973 stmts / 1,762 miss）；**796 tests OK（587.5s，ResourceWarning 0）/ static 186 py / ruff 0 / mypy 15 ok / 敏感门禁 315 文件 0 / `except Exception` 441 / ≥200 行函数 0 / 最大文件 1,957**；棘轮 **overall 91 + 28 模块**；顺手修 `size` 动态属性真缺陷（→ `btnSize`）。

## 1. 提交与 CI

| 批次 | 提交 | 内容 | 全量测试 | 覆盖率 | CI |
|---|---|---|---:|---:|---|
| Batch 25 | `26a9bde` + `60dbf26`(docs) | UI 组件/对照窗/基类/启动辅助/规则层 8 模块 → 100 + `btnSize` 修复 + 4 份特征快照/QSS 快照 | 762 | 91.17% | `53225584044`（docs 提交含全部代码）**success** 18m41s；`53225497564`（代码单独那次）又遇 test 步慢（24min+）已取消 |
| Batch 26 | `02445b5` + `805a243`(docs) | `juanjian_app/` 11 模块 → 100（+engine_service 100）+ 7 服务层阈值 | **796** | **91.98%** | `53228397440`（docs 提交，树含代码）attempt3 **success** 21m44s（attempt1 30m 卡住取消 / attempt2 40m 超时取消，期间无代码改动 → 判 runner 当日偶发慢） |

## 2. 现状数字（Batch 26 后）

- 覆盖率：整体 **91.98%**（21,973 stmts / 1,762 miss）；`juanjian_app/` 12 文件 **全部 100%**；本轮 19 模块全部 100%：`quickfind_compare / tool_window_base / widgets{inputs,cards,buttons,feedback} / ui_qt/app / desens_rules` + `config / desens_service / detars_service / lifecycle / manual_rules / palette_search / parse_service / selfcheck_service / single_instance / tool_windows / engine_service`。
- 门禁 `tools/coverage_thresholds.json`：`overall_min 91` + **28 模块**（新增 4 UI 类 + 7 服务类；ocr_review 98、quickfind_window_search 99、desens_rules 97 等仍人工留余量，理由在两份报告 §棘轮）。
- `debt_report`：生产 100 文件 38,586~38,587 行；tests 85 文件 26,514 行 / **796** 测试函数；`except Exception` 441；≥200 行函数 0 / ≥100 行 21；最大文件 1,957（`quickfind.py`）不变。
- 测试增量：Batch 25 = 41（`test_qt_widgets_units` 9 / `test_ui_app_startup` 7 / `test_qt_quickfind_compare_units` 9 / `test_desens_rules_units` 9 / `test_tool_window_base` +7）→ 762；Batch 26 = 34（`test_app_services` +18 / `test_app_services_edges` 16）→ 796。

## 3. 必须记住的口径 / 修复

- **`btnSize`**：`AppButton`/Drawer 关闭钮/`NavItem` 的尺寸动态属性叫 `btnSize`（不是 `size` —— 撞 `QWidget.size` Q_PROPERTY 会 `setProperty` 返回 False 静默失败）；QSS 选择器 `QPushButton[btnSize="small"/"large"]`。Qt 控件动态属性以后一律避开 Qt 既有属性名，用 `dynamicPropertyNames()` 断言写入。
- **行为变化（有意）**：`small` 按钮的 `min-height: 14px` 规则开始生效 → 4 份特征快照里 small 按钮 `minH 32→24`；`theme` QSS 快照 len 9,296→9,302；`main_window_split_snapshot.json` 首页日期写成占位 `YYYY年MM月DD日`。
- **删 2 处不可达分支**：`desens_rules.scan_md_tables` 的 `if not any(cells)`、`detars_service.parse_event_line` 的 `if not isinstance(obj, dict)`（均在更早的前缀/生成器判据下恒不可达，行为零变化，tests/模块契约仍绿）。
- 新测试专属：`mock.patch.object(PySide6 控件实例/类, "method", ...)` 可用、`QDialog.exec` 可类级打桩；假宿主给 `CompareWindow` 必须是 `QWidget` 子类；打桩掉 Qt 控件关闭逻辑的测试**要自己 `timer.stop()` + 定向 `sendPostedEvents(obj, DeferredDelete)`**，否则进程退出原生崩溃（0xC0000409 / bash 127）。
- 夹具：4 个 `*_snapshot.json` + `theme_qss_characterization` 内嵌 JSON 是行为锁，有意改 UI/QSS 要同步重生成（脚本 `--write` 或 `__main__` 输出）并逐键 diff 核对（本次只有 `ADD btnSize` / `CHG minH` / 日期占位）。`--write` 写回后记得把首页日期归一为 `YYYY年MM月DD日`、并把重定向产生的 CRLF 转 LF。
- 敏感门禁：`_ALLOW_PHONE` 新增 `13900000000`（`test_desens_rules_units` `_norm_phone` 占位号）。

## 4. 踩坑（本 session 新）

- **原生崩溃两型**：① 退出时 `0xC0000409`（bash 127）→ 某测试把 `dlg.close` 打桩成抛错，`closeEvent` 没跑、100ms 定时器还活着、只 `deleteLater()` 没处理事件；修法见 §3。② 全量跑一半 `0xC0000005`（5m22s）→ 立刻带 `PYTHONFAULTHANDLER=1` 重跑全绿 exit 0 → 判为已知的本地偶发 Qt 回收竞态（Batch 24 也记过），非本批引入；遇此先重跑确认，不要盲改。
- **CI 偶发慢**：`53225497564`（26a9bde 单独 run）test 步 24min+ 未完成；而 `53225584044`（60dbf26 docs，代码相同）18m41s 绿 → 继续按「同代码再次 run 绿即 runner 卡顿」处理；卡住的 run 可 `gh run cancel` 清板。
- **`git push` 偶发连接失败**（`Failed to connect` / `Connection was reset`）：`timeout 90 git push` 重试即可。
- Git Bash 多行 `-c` / heredoc 带中文引号仍易 `unexpected EOF` → 写 `F:/tmp/workbuddy/<task>/*.py` 再跑。

## 5. 待办（按优先级）

1. **覆盖率尾数（可选，收益递减）**：`quickfind_window_reading 90 / quickfind_window_shell 91 / desens_scan 90 / desens_extract 93 / main_window_tools 98 / quickfind_window_library 97`、`ui_qt/widgets/chrome 95 / progress 95 / table 96`、`ui_qt/theme 88%`（未设门禁）、`quickfind.py 90`；`make_shortcut.py 52%` 评审是否 omit；`desensitize_core.py` 42% 纯门面不追。
2. **P3 健壮性**：`except Exception` 441 分类（先 `ui_qt` 前 ~150 条）——**覆盖率大题已基本做完，P3 是下一项主线**。
3. **P4 性能**：`tools/perf_bench.py`（启动 / 解析 / 检索 / 脱敏吞吐 / 内存）+ 测试时长治理（本地 796 tests 587.5s；CI 正常 18–20min，贴 40min 超时）。
4. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约至 2029-12-30 / MinerU 条款）+ 依赖升级演练。
5. **真实卷宗走查**未跑（仍全是合成数据 + 自动测试）。
6. **未发版**：`master` 自 v0.12.0（`7a4a7ed`）后累计 Batch 20–26 全部未发、未打 tag；`O:\release\` 离线包仍是 v0.12.0 基线（不含 `desens_scan.py` 等）。发版流程见 `docs/2027-01-02-session-handoff.md` §3.7；发版前记得 `git diff --diff-filter=D 旧tag..HEAD` 清删除文件、重生成快照/离线包并校验。

## 6. 相关文档

- 报告：`docs/2027-01-02-coverage-batch25-widgets-ui.md`、`docs/2027-01-02-coverage-batch26-services.md`
- 上一版交接：`docs/2027-01-02-session-handoff-batch25.md`；更早：`docs/2027-01-02-session-handoff.md`（Batch 20–24 汇总与常用命令）
- 路线图：`docs/2026-12-31-engineering-debt-roadmap.md`（§4 实测、§6 已加 Batch 25/26 交付、下一批改「覆盖率尾数 / P3」）
- 门禁：`tools/coverage_thresholds.json`（overall 91 + 28 模块）
