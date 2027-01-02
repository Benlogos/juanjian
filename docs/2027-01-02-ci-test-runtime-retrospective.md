# 2027-01-02 CI 测试优化 session 复盘（10:05–15:05）

> 本 session 主题：把 CI `test` job 从「单测 15 分 45 秒、偶发 40 分钟超时」做到「单测 ~1 分钟、test job 3–5 分钟」，
> 乘势收掉覆盖率尾数（91.98% → 92.48%，36 模块门禁）并推进 P3（except 审计 → 注记清零 → 收窄 248 → 日志统一/轮转）。
> 下个 session 继续 CI 测试模块请看 `docs/2027-01-02-ci-test-runtime-handoff.md`（交接）。

## 1. 一句话

CI 慢的根子不是单个慢测试，而是**单进程 `unittest discover` 下 Qt 测试的累积退化**（3 万+ 存活 widget 让
`setStyleSheet` 单次 16 秒）；一文件一进程并行 + `ThemeManager.apply` 幂等短路后，CI 单测 15m45s → 60–76s，
test job 19m → 2m39s–4m46s。顺带查明历史「偶发 40 分钟超时」的元凶（一个未打桩的 `os.startfile`）。

## 2. 本次提交（`805a243..45833fd`，22 个；`4e969ef` 来自并行会话）

| 批次 | 提交 | 内容 |
|---|---|---|
| P4-T 主方案 | `bb38bf7` | `test_runner --jobs`（一文件一进程 + coverage combine + `--timeout`）+ `ci.yml --coverage --jobs 4` + `cache: pip` |
| P4-T 根因 | `c6e56c7` | `ThemeManager.apply` 幂等短路（QSS 一致就不 `setStyleSheet`）→ 单进程 581→127s |
| P4-T 工具 | `fccd750` | `tools/qt_leak_probe.py`（widget 泄漏探针）+ `test_runner` 超时诊断（临时文件保输出 + `-v` 定位） |
| P4-T 报告 | `ab2d2b3` / `1db255f` | 报告 `docs/2027-01-02-ci-test-runtime-optimization.md` + AGENTS 索引 + CI 实测回填 |
| T1 偶发挂起 | `a9dd425` | `test_qt_main_window_desens_units` 两处未打桩 `os.startfile` → 类 `setUp` 统一 mock `mineru_core.open_path` |
| T2 泄漏收敛 | `7e9b83f` | `tests/qt_cleanup.py`（只删新增顶层窗口）+ 9 个测试文件接入；泄漏 33,529→628；单进程 127→54.5s |
| T3 门禁 | `ea20740` | `ci.yml` test job 加 `qt_leak_probe --jobs 4 --threshold 200` |
| CI 修 | `891a738` / `c78aa87` | phase4b 引擎状态断言竞态；`qt_leak_probe` cp1252 stdout（`reconfigure`） |
| 报告 | `e372d1a` / `b682d4f` | 报告 §9 施工回填 + CI 复核 |
| Batch 27 | `1152853` / `f1fe414` / `f35f69f` | 覆盖率尾数（theme/chrome/progress/table/desens_report 等 8 模块 → 100，92.24%）；P3 开篇：`except_audit` + 基线 + CI 步 + 首批 32 条注记 |
| Batch 28 | `feaf2d0` / `9f5c859` / `f503c41` | P3-2 未注记清零（374→0）；main_window_tools / quickfind_window_library / quickfind_util → 100；92.48%；阈值 35 |
| Batch 29 | `ab90f67` / `8a1ba08` | P3-3 收窄 443 → **248**（≤250 达标） |
| Batch 30 | `45833fd` | P3-4 `log_files.py`（统一日志路径 + 512KiB×3 轮转 + 工具日志保留 30 个）接入 4 个写入方；阈值 36 |

## 3. 数字轨迹

| 指标 | 起点 | 终点 |
|---|---|---|
| CI 单测（`test_runner.py --coverage --jobs 4`） | **15m45s**（run 53225584044） | **60–76s**（4 次实测：60 / 63 / 76 / 70s） |
| CI `test` job 总时长 | 18m37s（19m） | **2m39s – 4m46s**（含后来加的 leak probe ~63–101s） |
| 本地单进程全量 discover | 581s（796 tests） | 127s（短路后）→ 54.5s（清泄漏后，803 tests）→ 74s（854 tests，测试变多） |
| 本地并行 4 路 | — | ~34–45s（803–854 tests） |
| 存活 widget（探针合计） | 33,529（max 单模块 8,097） | 628（max 158） |
| 覆盖率整体 | 91.98%（21,973 stmts / 1,762 miss） | **92.48%**（22,031 / 1,656） |
| 100% 覆盖文件（skip_covered） | 27 | 38（另加 `log_files.py`） |
| 覆盖率阈值模块 | 28 | **36** |
| `except Exception`（AST） | 443 | **248**（-195） |
| 未注记 except Exception | 406 | **0**（P3-2 清零后基线 0） |
| 测试函数 / 测试模块 | 796 / 85 | 854 / 90 |

## 4. 可复用做法

1. **先量再改**：同一台机、同一 env 对比「单进程 / 逐文件串行 / 逐文件 4 路并行」，差 5–16 倍 → 直接指向"进程隔离"而非"优化某个测试"。
2. **探针化根因**：`qt_leak_probe.py` 按模块统计跑完后的 `allWidgets()`，把「累积退化」量化成数字（18 → 31,010 个 widget；`setStyleSheet` 3 次 0.002s → 48.7s）。
3. **幂等短路**：`app.styleSheet() != qss` 才 `setStyleSheet`（重复设同一份 QSS 与首次同贵）——4 行代码换 4.6 倍。
4. **一文件一进程**：`test_runner --jobs N` 用线程池调度子进程，各进程独立解释器 → 累积归零；coverage 用 `--parallel-mode` 各写分片、最后 `coverage combine`。
5. **超时即诊断**：子进程输出写**临时文件**（PIPE 在超时被杀时输出会丢）+ 超时自动 `-v` 短超时重跑定位卡住的测试名。
6. **测试卫生**：任何真实的 `os.startfile` / 模态弹窗在无桌面 CI 上都会卡死 → 类 `setUp` 统一打桩（全量 spy 校验过一次 = 0）。
7. **widget 回收一刀切要小心**：`deleteLater` 「所有新增 widget」+ `processEvents()` 会让 `IngestUiStormTests` 原生崩溃 0xC0000409；收敛为「只删新增**顶层窗口** + `sendPostedEvents(None, DeferredDelete)`，不 `processEvents`」。
8. **账面化 + 棘轮**：`except_audit`（AST 分类 + baseline `--check`）和 `qt_leak_probe --threshold` 都接进 CI，规则"只降不升"。
9. **收窄先看 try 体**：按 `import`/`int/float`/`json`/文件 IO/`subprocess`/ctypes 等语义分三批批量定类型，再逐个处理测试里"用 RuntimeError 当任意异常替身"的用例。

## 5. 踩坑（根因 + 修法）

| 现象 | 根因 | 修法 |
|---|---|---|
| CI 单测 15m45s、越跑越慢 | 单进程 `discover` 累积 3 万+ widget，`setStyleSheet` 超线性 | `--jobs` 一文件一进程（`bb38bf7`）+ `apply` 幂等短路（`c6e56c7`） |
| 同一 `test_qt_ui.py` 单跑 1.44s、全量序列 131s | 同上（`setUpClass` 重复 `apply` 重设 QSS） | 同上 |
| CI 偶发 900s 卡死（历史 40min 超时元凶） | `test_desens_rows_and_menus` 两处未打桩 `_on_desens_item_double_clicked()` → `os.startfile`；无 `.md` 关联的 runner 弹「打开方式」阻塞；该测试字母序第一个 → 零输出 | 类 `setUp` mock `mineru_core.open_path`（`a9dd425`） |
| 队列/渲染分支删错 | 收窄 `except Exception` 后，测试用 `RuntimeError("x")` 触发兜底 → 未捕获 | 测试改 `OSError` 等被捕获类型，或元组补 `RuntimeError`；`page_image` 包 pypdfium2 回退 `Exception` |
| `qt_leak_probe` 在 CI 崩 | Windows runner cp1252 stdout，`print(中文)` → `UnicodeEncodeError` | `main()` 开头 `reconfigure(encoding="utf-8")` + 子进程回归测试 |
| `test_qt_phase4b` 偶发红 | `core.state` mock 恒 `running=False`，启动成功后 `_engine_tick` 的后台 probe 把「运行中」盖回「已停止」 | 该用例 with 里 `core.state` 改 `running=True, gpu_ready=True` |
| 清理 widget 后 0xC0000409 | 「删全部新增 widget + `processEvents()`」 | 只删新增顶层窗口 + `sendPostedEvents(DeferredDelete)`（不 `processEvents`） |
| `git push` 偶发 `Connection was reset` | GitHub 连接抖动 | 重试几次即可（`git ls-remote` / `gh` 可用来判连通） |

## 6. 不足 / 没做完（留到 Batch 31+）

- **CI leak probe 与单测重复跑一遍全部模块**：现在是第二个耗时大头（CI 101s）；可把它并进 `test_runner` 或缩小范围（只跑"重模块"）。
- **覆盖率尾数大模块未动**：`quickfind_window_reading 90 / quickfind_window_shell 92 / desens_extract 93 / desens_scan 90 / quickfind_view 92 / review_controller 82 / entity_review 83 / ui_qt/ocr_review 89 / redact_scan 82` 等。
- **P3-3 续**：余下 248 条 `except Exception`（UI 回调里包自有/第三方方法）仍需逐文件确认降级语义。
- **P3-5 未做**：关键路径失败可见性（状态栏/日志）盘点。
- P4 `perf_bench` 未做；P5 合规/依赖未动；**未发版**（master 未打 tag；`O:\release\` 仍是 v0.12.0 基线 `7a4a7ed`）。
- 本 session 对 `tests/` 改动较多（`qt_cleanup`、注记、测试异常类型调整），下个 session 改前先看交接里的口径。
