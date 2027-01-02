# CI 单测时长治理报告（2027-01-02）

> 结论：CI 的 19 分钟里 **15 分 45 秒**花在全量单测上，而根子不是某个慢测试，是
> **单进程 discover 下 Qt 测试的进程内累积退化**。改为「一文件一进程、4 路并发」后，
> CI 单测 **15m45s → 53s–1m16s**（约 12–18 倍），test job 总时长 **19m → 3m29s**；
> 再叠加一行幂等短路，本地单进程全量 **581s → 127s**；同时抓出了历史「偶发 40 分钟超时」的元凶。

## 1. 问题与账

CI（`.github/workflows/ci.yml`）两个 job：`static`（~30–40s）与 `test`。改前 `test`
（run `53225584044`，commit `60dbf26`，成功）：

| 步骤 | 耗时 | 占比 |
|---|---|---|
| 装锁定运行时依赖（121 包，hashed lock） | 2m22s | 12% |
| **全量单测（coverage，ResourceWarning 门禁）** | **15m45s** | **85%** |
| coverage report + 门禁 | 4s | — |
| Qt smoke / release check | 5s | — |
| **test job 总** | **18m37s** | |

历史上多次「同代码重跑就绿 / 偶发 40 分钟被取消」：`53225497564`、`53174441996`、
`53153027386`、`53228397440`（attempt1 30m 卡住取消、attempt2 40m 超时取消、attempt3 21m44s 绿）。
本轮定位见 §4.3。

## 2. 诊断：不是慢测试，是单进程累积退化

同机同 env（`O:\mineru\env`，i7-14700K/Windows，默认 windows 平台插件，`PYTHONDONTWRITEBYTECODE=1`）：

| 跑法 | 耗时 | 备注 |
|---|---:|---|
| 单进程 `unittest discover -s tests`（改前 CI 跑法） | **581s** | 796 tests |
| 逐文件独立进程、串行（85 文件） | **116s** | 85/85 rc=0；`test_qt_ui.py` 单跑 1.44s |
| 逐文件独立进程、4 路并发（`--jobs 4`） | **34–42s** | 无 coverage |
| 同上 + coverage（`--parallel-mode` + combine） | **48–56s** | 覆盖率仍 91.98%，28 模块阈值全过 |
| 单进程 discover（`ThemeManager.apply` 幂等短路后） | **127s** | 801 tests |
| 并行 4 路（短路后） | **34s** | — |

同一个 `test_qt_ui.py`：单跑 **1.44s**，放进全量序列后 **131s**（其中
`test_theme_manager_apply_switch_and_persist` 36s、`test_modal_dialog_and_gallery_shot` 34.6s）。
它的用例体本身不耗时，时间花在 `setUpClass` → `create_application`。

### 2.1 累积曲线：widget 只增不减，`setStyleSheet` 超线性

单进程按 discover 顺序跑文件、每文件后量 `len(QApplication.allWidgets())` 并连测 3 次
`app.setStyleSheet()`（light/dark/light）：

| 位置 | 存活 widget | 3 次 setStyleSheet |
|---|---:|---:|
| test_privacy_boundary 后 | 18 | 0.002s |
| test_qt_entity_review 后 | 1,904 | 1.09s |
| test_qt_main_window 后 | 4,433 | 3.66s |
| test_qt_ocr_review 后 | 9,391 | 6.99s |
| test_qt_phase4 后 | 15,371 | 13.38s |
| test_qt_phase4b 后 | 22,915 | 23.72s |
| test_qt_quickfind 后 | 31,010 | 48.74s |

`setStyleSheet` 的成本随存活 widget 数超线性增长（4,433→31,010 是 7 倍，耗时 13 倍）。
实测**重复设同一份 QSS 与首次一样贵**（1500 widget：首次 0.037s，重复 0.069s/0.070s；
`setFont`/`setPalette` 均 ~0.000s）——所以每次 `create_application()`（每个测试类
`setUpClass`）与 `tearDown` 复位都真的在重设样式表，越往后越贵。

### 2.2 谁在漏（`tools/qt_leak_probe.py` 全量，85 模块，4 路 39s）

合计净留 **33,529** 个 widget；前 7 个文件占 **96.6%**：

| 模块 | 净留 widget | 顶层窗口 |
|---|---:|---:|
| test_qt_quickfind | 8,097 | 1,653 |
| test_qt_phase4b | 7,544 | 140 |
| test_qt_phase4 | 5,980 | 113 |
| test_qt_ocr_review | 4,651 | 170 |
| test_qt_main_window | 2,763 | 45 |
| test_review2_qt_regressions | 1,673 | 34 |
| test_qt_entity_review | 1,670 | 78 |
| 其余 78 个文件 | 1,151 | — |

### 2.3 机制

1. 每个测试类 `setUpClass` 调 `create_application()` → `apply_app_identity` + `ThemeManager(app, initial=...)`
   + `apply(theme)` → `app.setStyleSheet(build_qss(theme))`；
2. 测试创建 `MainWindow`/面板/控件后大多不释放（局部变量消失但 Qt 对象仍挂在
   `allWidgets()`；只有部分文件 tearDown 做了 `deleteLater + sendPostedEvents(DeferredDelete)`）；
3. 每次 `setStyleSheet` 要遍历**全部**存活 widget 重新匹配样式 → 单个进程里
   `N` 个测试之后越来越贵（实测 `test_qt_ui` 的 10 个用例从 1.4s 涨到 131s）；
4. 单进程 discover 把 85 个文件塞进同一个进程 → 累积到 3 万+ widget → 581s。

## 3. 处置（已落地）

### 3.1 主方案：一文件一进程并行（`tools/test_runner.py --jobs N`）

- `--jobs N`：`tests/test_*.py` 每个文件一个独立解释器，N 路线程池调度
  （`ThreadPoolExecutor` + `subprocess.run`）；文件间互不共享 Qt / 全局状态，累积归零。
- `--coverage`：每个子进程 `coverage run --parallel-mode --source=.`，全部结束后
  `coverage combine` 合成一份 `.coverage`（`coverage report` / `coverage_gate.py` 不变）。
- `--timeout S`（默认 900）：单模块超时 → `rc=124`，只记该模块失败并回显，不再拖垮整个 job。
- ResourceWarning 门禁保留（按模块报出）；失败模块完整输出回显、按模块名排序。
- `ci.yml`：test job 改 `python tools/test_runner.py --coverage --jobs 4`；两 job 的
  `setup-python` 加 `cache: pip`（装依赖 2m22s → 1m42s）。
- 兼容：不传 `--jobs`（默认 1）走原 `discover` 单进程路径，`build_cmd` 不变。

### 3.2 根因侧：`ThemeManager.apply` 幂等短路（`ui_qt/theme.py`）

```python
qss = build_qss(name)
if app.styleSheet() != qss:      # QSS 已一致（同主题重复 apply）→ 跳过 setStyleSheet
    app.setStyleSheet(qss)
app.setFont(app_font(13))        # 实测 ~0s，不动
```

- 覆盖「每个测试类 `setUpClass` 的 `create_application`」「`tearDown` 复位同主题」两类重复调用。
- 效果：**单进程全量 581s → 127s**（即使不用并行也快了 4.6 倍）。
- 测试：`tests/test_qt_ui.py::QtThemeTests.test_apply_same_theme_skips_setstylesheet`
  （同主题再 apply 不调 `setStyleSheet`；切主题必须调 1 次）。

### 3.3 超时诊断（`tools/test_runner.py`）

- 子进程输出改为写**临时文件**（原来 `PIPE`：超时被 kill 时 `TimeoutExpired.output` 常为 None，
  卡住前的输出全丢）；
- `--timeout` 触发后自动以 `-v` 短超时重跑该模块，输出「超时定位：<模块> 最后一个输出 → <测试名>」。

## 4. 验证数据

### 4.1 本地（`O:\mineru\env\Scripts\python.exe`）

| 命令 | 结果 |
|---|---|
| `test_runner.py`（单进程，改前） | 796 tests / 581s |
| `test_runner.py --jobs 4` | 85 模块 / 0 失败 / 34–42s |
| `test_runner.py --coverage --jobs 4` | 85 模块 / 48–56s；coverage 91.98%（21,973 stmts / 1,762 miss），28 项阈值全过 |
| `test_runner.py`（幂等短路后，单进程） | 801 tests / 127s |
| `qt_leak_probe.py --jobs 4` | 85 模块 / 38.9s / 合计净留 33,529 widget |
| ruff / static_checks | 通过（186 py） |

### 4.2 CI 实测

| run | commit | 单测步骤 | test job 总 | 结论 |
|---|---|---|---|---|
| `53225584044`（改前） | `60dbf26` | 15m45s | 18m37s | ✅ |
| `53237448667` attempt1 | `bb38bf7` | **15m11s** | ~17m | ❌ 84/85 模块 **68s** 跑完；`tests.test_qt_main_window_desens_units` 卡满 900s 被 `--timeout` 杀 |
| `53237448667` attempt2（rerun） | `bb38bf7` | **53s** | — | ✅ |
| `53238262875` | `4e969ef`（含 `bb38bf7`） | **1m16s** | **3m29s** | ✅ 装依赖 1m42s；static 30s |
| `53240406220` | `ab2d2b3`（全部 4 提交） | **60s** | **2m39s** | ✅ 装依赖 1m08s（pip cache 命中）；static 39s |

### 4.3 顺带破案：历史「偶发 40 分钟超时」

- attempt1 卡死的模块 `tests.test_qt_main_window_desens_units`：**本地 1.6s、CI rerun 53s 通过**
  → **偶发挂起**，不是稳定故障。历史 `53228397440` attempt1/2 超时、`53174441996` 40m、
  `53153027386` 34m 等「同代码重跑就绿」的形态与它一致（旧跑法单进程 discover 遇到它
  一直挂到 `timeout-minutes: 40` 被取消）。后续 `--timeout` + `-v` 定位会直接报出卡住的测试名。
- 已知「卡死」不代表「慢」：本案尝试时间轴里 84 个模块 1 分钟内全部完成，只有它跑满 900s。

## 5. 度量框架：`tools/qt_leak_probe.py`

```text
python tools/qt_leak_probe.py                      # 全部 tests/test_*.py，按净增 widget 排序
python tools/qt_leak_probe.py --module tests.test_qt_quickfind
python tools/qt_leak_probe.py --jobs 4 --json out.json
python tools/qt_leak_probe.py --threshold 2000     # 任一模块净增超阈值 → 退出 1（可选门禁）
```

一模块一子进程（避免互染），跑完 `unittest` 后报告 `len(allWidgets())` 与顶层窗口数。
用途：① 收「`setStyleSheet` 成本」的度量基线；② T2 收敛时逐文件验收；③ 未来 CI 可选门禁。

## 6. 测试性能优化路线图（P4-T，接在工程债路线图 P4 下）

| 编号 | 事项 | 状态 | 动作 / 验收 |
|---|---|---|---|
| **T0** | CI 单测并行隔离 + 幂等短路 + 超时诊断 + pip cache | ✅ 本轮 | 单测 ≤ 2min；test job ≤ 6min；`--jobs 4` 全绿（CI: 53s–1m16s） |
| **T1** | `test_qt_main_window_desens_units` CI 偶发挂起 | ✅ 已修（§9） | 根因 = 测试里 2 处未打桩的 `_on_desens_item_double_clicked()` → `mineru_core.open_path` → `os.startfile`（无 `.md` 关联的 CI runner 弹「打开方式」模态阻塞；字母序第一个测试 → 零输出卡满 900s）；修：该类 `setUp` 统一 mock `open_path`；spy 验证全量无未打桩模态 |
| **T2** | widget 泄漏收敛（top 9 文件） | ✅ 已做（§9） | 新增 `tests/qt_cleanup.py`（快照 + 只删新增顶层窗口）；9 个文件接入；合计 33,529 → **628**（-98.1%），最大单模块 158；单进程全量 127s → **54.5s**（≤60s 达标） |
| **T3** | 泄漏门禁 | ✅ 已接（§9） | `ci.yml` test job 加 `python tools/qt_leak_probe.py --jobs 4 --top 5 --threshold 200`（任一模块净留 > 200 退出 1） |
| **T4** | 观察项 | ⏳ | ① coverage 分片「Combined 78 files, skipped 7」确认无数据丢失（覆盖率与改前一致 91.98% ✅）；② 单模块 import 开销（85 次解释器启动 ≈ 116s 中的 ~20s）；③ `--jobs` 在 CI 4 vCPU 上取 4，若 runner 规格变化重测 |
| **T5** | 文档/回归 | ✅ 本轮 | 本报告 + `AGENTS.md` 索引 + 交接 + `tests/test_test_runner.py`（10→14 例）+ `qt_leak_probe` 自测 |

依赖：T1 需要 CI 侧可复现（本轮 CI 已两次抓不到同模块，必要时在 CI 里对该文件单独加
`--timeout 180` 并保留 `-v` 日志）；T2 与 T1 互不阻塞。

## 7. 复现命令

```text
# 本地并行（推荐，带覆盖率）
O:\mineru\env\Scripts\python.exe tools\test_runner.py --coverage --jobs 4
# 本地单进程（对照）
O:\mineru\env\Scripts\python.exe tools\test_runner.py
# 泄漏排行
O:\mineru\env\Scripts\python.exe tools\qt_leak_probe.py --top 15 --jobs 4
# CI 状态
gh run view 53238262875 --json jobs
```

## 8. 相关

- 报告来源：本轮 session（2027-01-02 10:05–11:40），提交 `bb38bf7`、`c6e56c7`、`fccd750`、`ab2d2b3`（均已推送；CI `53240406220` 全绿：单测 60s / test job 2m39s）。
- 路线图母本：`docs/2026-12-31-engineering-debt-roadmap.md`（P4 性能；P4 原目标「测试时长治理 全量 ≤4min、CI ≤10min」→ 本轮已显著超额，CI ≤6min）。
- 旧交接：`docs/2027-01-02-session-handoff.md`、`docs/2027-01-02-session-handoff-batch26.md`。

## 9. 施工回填（2027-01-02 下午，第二轮：T1 / T2 / T3）

### T1 ✅ `test_qt_main_window_desens_units` 偶发挂起 → 根因 = 未打桩的 `os.startfile`

- **排查手段**：全量 spy —— 把 `QMessageBox.question/warning/information/critical`、`QFileDialog.getOpenFileName/getSaveFileName/getExistingDirectory`、`QInputDialog.getText/getInt`、`QDialog.exec`、`QMenu.exec`、`os.startfile` 全换成记录函数（被测试 `mock.patch` 的调用不落账，只记「未被 mock 的真实调用」）。修后全量 803 tests 报 **0**；修前只有该文件命中 `mineru_core.open_path` 2 次。
- **根因**：`tests/test_qt_main_window_desens_units.py::test_desens_rows_and_menus` 有两处没打桩的
  `_on_desens_item_double_clicked()`：
  ① 无参那次 → `_selected_desens_row()` 取到 `select_row(0)` 的选中行 → `core.open_path(md)`；
  ② `bad_idx`（`index.row()` 抛 `ValueError`）→ 回落到同一个选中行 → 再调一次。
  `open_path` → `os.startfile(md)`。在**没有 `.md` 关联程序**的 Windows（CI runner）上，`os.startfile`
  会弹系统「你要如何打开这个文件？」选择器并阻塞（本地有默认关联 → 1.6s 就过，所以本地永远复现不了）。
  该测试又恰好是类里按字母序的**第一个** → CI 卡住时整个模块零输出、卡满 900s。
- **修复**：该类 `setUp` 统一 `mock.patch.object(mineru_core, "open_path", return_value=False)`
  （`tearDown` stop）；个别用例自己的 `with mock.patch(..., True/False)` 语义不变。
- **验证**：本地 spy `mineru_core.open_path` 调用 2 → **0**；该模块 12 tests 3.8s；全量 803 tests 无未打桩模态；
  `qt_leak_probe` 该模块净留 0。CI 侧待下一轮 run 复核（偶发问题，看连续多轮绿）。

### T2 ✅ widget 泄漏收敛（33,529 → 628，-98.1%）

- 新增 `tests/qt_cleanup.py`：
  `snapshot_widgets()`（按 shiboken6 的 C++ 指针快照 `app.allWidgets()`，不受 PySide6 wrapper 回收影响）
  + `cleanup_new_widgets(before)`（**只**对「快照之后新增的**顶层窗口**」`deleteLater`，然后
  `sendPostedEvents(None, DeferredDelete)`）。
  **踩坑**：最初实现是「删所有新增 widget + `app.processEvents()`」→ `test_qt_quickfind` 在
  `IngestUiStormTests` 处原生崩溃 `0xC0000409`（递归删子控件 / 立即跑事件循环触发 QTimer 回调）。
  收敛为「只删顶层窗口、不 processEvents」后 45 tests / 9.4s 全绿，净留 0。
- 接入 9 个文件（setUp 快照 / tearDown 末尾清理；特征类只在 setUpClass 快照 + tearDown 清理）：
  `test_qt_quickfind`（基类，45 tests：11.3s→9.4s，8,097→0）、`test_qt_phase4b`（7,544→0）、
  `test_qt_phase4`（5,980→0）、`test_qt_ocr_review`（4,651→0）、`test_qt_main_window`（2,763→0）、
  `test_review2_qt_regressions`（两类；1,673→0）、`test_qt_entity_review`（1,670→0）、
  `test_qt_main_window_split_characterization`（307→0）、`test_qt_dialogs_rule_editor_characterization`（216→0）。
- 数据（`qt_leak_probe --jobs 4`）：合计 **33,529 → 628**；最大单模块 **158**（原 8,097）；top 9 全部 0。
- **单进程全量 discover：581s → 127s（apply 短路）→ 54.5s（本轮，803 tests）**；并行 4 路 33.9s。
- 回归：`tests/test_qt_leak_probe.py`（5 例：探针 discover / 单模块跑 / 阈值门禁过/超 + cleanup helper）。

### T3 ✅ 探针门禁接 CI

- `ci.yml` test job 在 Qt smoke 之后加一步（step name 无未加引号的「: 」）：
  `python tools/qt_leak_probe.py --jobs 4 --top 5 --threshold 200`（任一模块净留 > 200 → 退出 1）。
- 本地验证退出码 0（当前最大 158）；CI 每轮多约 40–60s。

### CI 复核（run `53244688902`，commit `c78aa87`）

- test job 03:53:34 → 03:57:37 = **4m03s**：装依赖 1m22s / 单测 **63s**（86 模块全绿）/
  coverage gate 过（91.98% / 28 模块）/ qt_smoke 37 passed / **探针门禁 63s 通过** / release check。
- 过程中两处 CI-only 红，均已修：
  ① `53243601853`（`e372d1a`）：`test_qt_phase4b.test_engine_actions_and_log_commands` 竞态 ——
     setUp 的 `core.state` mock 恒 `running=False`，启动成功后 `_engine_tick` 的后台 probe
     把「运行中」覆盖成「已停止」→ `891a738` 该用例 with 里 `core.state` 改 `running=True/gpu_ready=True`；
     连跑 10 次 OK。
  ② 同 run 的探针门禁步在 cp1252 stdout 下打印中文 `UnicodeEncodeError`（不是数据超阈值）→
     `c78aa87` `main()` 补 `reconfigure(encoding="utf-8")` + 子进程回归测试（`PYTHONIOENCODING=cp1252`）。

### 提交（均已推送）

| commit | 内容 |
|---|---|
| `a9dd425` | T1：desens_units setUp 统一打桩 `mineru_core.open_path` |
| `7e9b83f` | T2：`tests/qt_cleanup.py` + 9 文件接入 + `tests/test_qt_leak_probe.py` |
| `ea20740` | T3：ci.yml 探针门禁（`--jobs 4 --threshold 200`） |
| `e372d1a` | 报告 §9 + 路线图状态 |
| `891a738` | phase4b 引擎状态断言竞态修复 |
| `c78aa87` | qt_leak_probe cp1252 stdout 修复 + 回归 |
