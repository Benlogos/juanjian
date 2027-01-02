# 覆盖率低分模块攻坚 · 第五批（Batch 26）：`juanjian_app/` 服务层 12 模块全 100%，整体 91.17% → 91.98%

- 日期：2027-01-02
- 前置：`docs/2027-01-02-coverage-batch25-widgets-ui.md`（Batch 25，91.17% / 21 模块门禁）；`docs/2027-01-02-session-handoff-batch25.md` 待办 1（Batch 26 = 服务层）
- 一句话：扩展 `tests/test_app_services.py`（+18）并新增 `tests/test_app_services_edges.py`（16），**34 个新测试**把 `juanjian_app/` 12 个模块从 68–97% 全部拉到 **100%**（未命中 179 → 0）；整体覆盖率 **91.17% → 91.98%**（未命中 1,941 → 1,762 / 21,973 stmts）；测试 762 → **796**；棘轮新增 **7 个服务层模块**阈值（门禁 21 → **28**）。顺带删掉 `detars_service.parse_event_line` 的 2 行不可达分支。

## 1. 前后对照

| 模块 | stmts | 之前 | 之后 | 未命中 | 新增测试 |
|---|---:|---:|---:|---:|---|
| `juanjian_app/config.py` | 127 | 88%（16） | **100%** | 16 → 0 | `test_app_services.py`（+3） |
| `juanjian_app/desens_service.py` | 153 | 88%（19） | **100%** | 19 → 0 | `test_app_services.py`（+5） |
| `juanjian_app/detars_service.py` | 173 → **171** | 78%（38） | **100%** | 38 → 0 | `test_app_services_edges.py`（7） |
| `juanjian_app/engine_service.py` | 78 | 97%（2） | **100%** | 2 → 0 | 既有用例补 1 条断言 |
| `juanjian_app/lifecycle.py` | 98 | 79%（21） | **100%** | 21 → 0 | `test_app_services.py`（+5） |
| `juanjian_app/manual_rules.py` | 147 | 88%（17） | **100%** | 17 → 0 | `test_app_services_edges.py`（4） |
| `juanjian_app/palette_search.py` | 91 | 91%（8） | **100%** | 8 → 0 | `test_app_services_edges.py`（2） |
| `juanjian_app/parse_service.py` | 113 | 87%（15） | **100%** | 15 → 0 | `test_app_services.py`（+3） |
| `juanjian_app/selfcheck_service.py` | 38 | 68%（12） | **100%** | 12 → 0 | `test_app_services.py`（+2） |
| `juanjian_app/single_instance.py` | 37 | 76%（9） | **100%** | 9 → 0 | `test_app_services_edges.py`（3） |
| `juanjian_app/tool_windows.py` | 71 | 69%（22） | **100%** | 22 → 0 | `test_app_services.py`（+2） |
| **`juanjian_app/` 合计** | 1,134 | 84% | **100%** | **179 → 0** | 2 文件 / +34 tests |
| **TOTAL** | 21,975 → **21,973** | 91.17% | **91.98%** | 1,941 → **1,762** | 测试 762 → **796** |

## 2. 测了什么

- **`test_app_services.py` 扩展（+18）**：
  - `config`：`save_gui_config` 写失败静默；`get_close_action/get_model_prompt` 收到非映射（`.get` 抛错）回落默认；`read_theme_setting` 设置文件坏 JSON → 回落默认；`write_theme_setting` 旧文件坏 JSON / 非 dict → 重置、旧 dict → 保留其它键；`sanitize_workbench_state` 跳过非 dict 条目（files / d_files）。
  - `parse_service`：`format_progress` 排队 / 生成 Markdown / 有 total 无 sub_total / 无 total 四分支；`run_parse_batch` 的 `on_file_start` 抛错被吞 + 解析中途置取消（首份完成后其余标「已取消」）；`ProgressTracker.apply_tick` 坏 `percent` 与无总页数文案、`elapsed_tick` 心跳坏 `percent`。
  - `desens_service`：`opts_fingerprint` 循环引用 → `repr` 兜底；`preview_result_decision` 的 `current_sig_fn` 抛错 → `show`；`run_desens_worker` 默认动态导入模块（空计划）；`format_stat_messages` 的 mark 三行、自定义 0 处/非 0 处、`scope_gaps`、`suspects`、`kept`、产物改名行；`stat_summary` 的 `scope_gaps` 分支。
  - `engine_service`：`apply_state` 的 `mem_mb` 非数字 → 0。
  - `tool_windows`：`format_elapsed` 坏值 `?` / 小时档；`log_tail` 空路径 / 缺文件 / 过滤 `===`·`--` 行取最后一条 / 只有分隔线 → 空 / `open` 抛 OSError → 空；`poll_windows` 的 `poll` 抛错当未结束、记录自带 `log_path` 读文件尾（不走 `tail_fn`）、`tail_fn` 抛错尾巴空、`on_closed` 抛错被吞仍计结束；`startup_failure_message` 带/不带日志路径与默认 label。
  - `lifecycle`：`busy_description` 的 `active_review_windows` 抛错当 0；`request_graceful_tool_close`：`None` → True、已退出/`poll` 抛错 → True、Windows `taskkill` 成功 + `wait` 正常 → True、`wait` 超时 → False、`taskkill` 抛错 → False、非 Windows 走 `terminate` → True、`terminate` 抛错 → False；`cleanup_for_close`：`evt.set` 抛错、模型 `core._kill` 与 `terminate` 都失败、工具记录 `proc=None` / 已退出跳过、优雅关闭失败 → 告警（含 label 与 grace）+ 强杀失败、`tray.stop` 抛错、`persist_close_action` 保存抛错被吞。
  - `selfcheck_service`：`hidden_process_kwargs` 在 `STARTUPINFO` 阶段失败 → 撤掉 `creationflags` 返回 `{}`；`selfcheck_command` / `run_selfcheck` 的 `root=None` 两路（`mineru_core.MINERU_ROOT` 与导入失败按仓库根）。
- **`test_app_services_edges.py`（新，16）**：
  - `manual_rules`：`default_path` 显式根；`load_rules` 读抛错 → `[]`；`save_rules` `makedirs` 抛错 → `False`；`convert_storage` 文件不存在 → True、`read_text` 返 None → True、读/解密抛错 → False；`upsert_rule` 空词规范化返回、非法动作回落 keep 且清 repl、`as` 无替换词转 mask；`rule_for` 空词 → None；`extract_entity_rows` 导入 `desensitize_core` 失败 → `[]`、空 `raw` 跳过与排序（人员→单位→自定义→地址）。
  - `palette_search`：`load_search_text` 路径不存在 / 传目录（`open` OSError）→ None；缓存满 32 条清空；`search_text` 达到 `limit` 提前 break、单字符查询空；`search_worker` 内部异常降级为空命中。
  - `single_instance`：非 Windows 恒 True；`CreateMutexW` 返回 NULL → True；`ERROR_ALREADY_EXISTS` 且 `CloseHandle` 抛错 → False；`WinDLL` 加载失败 → True；`handle()` 返回值与 `release()` 里 `CloseHandle` 抛错被吞。
  - `detars_service`：`bridge_module` 导入失败 → None；`candidate_info` 无桥接 / 空 md 路径早退 / `candidate_path`·`load_for` 抛错降级 / 有候选但 `auto_only` 抛错（review 计数照常）/ `.progress` 断点坏 JSON → `progress_pct=0`；`model_candidates` 无桥接·`load_for` 抛错·成功；`build_generate_command` 无桥接 / env 未就绪（带原因、空原因）/ `runtime_python` 抛错·空 / md 不存在 / `candidate_path` 抛错 / 缺 CLI 脚本 / 正常 + `--resume`；`parse_event_line` 坏 JSON、未知 `t`、log/err 缺 msg、p/ok、空串与裸文本；`start_generation` Popen 抛错、同步读线程消费 progress/log/ok/err/空行/裸行 → 事件顺序与 `model_exit 0`、读流异常 + `wait` 抛错 → `model_line` 报错 + `model_exit -1`；`stop_process` None / 已退出 / 正常 terminate / terminate 抛错。

## 3. 顺带清理

- `juanjian_app/detars_service.py::parse_event_line` 删 2 行不可达分支 `if not isinstance(obj, dict): return "log", raw`：函数已先要求 `raw.startswith("{")`，且能 `json.loads` 成功，JSON 对象语法必为 `dict`。行为零变化（`[1, 2]` 这类不以 `{` 开头的输入在更早的分支已按裸文本处理）。
- 与 Batch 25 的 `desens_rules` 一样：**这类「先判前缀再判类型」的守卫在覆盖率里必现为不可达行**，以后写解析守卫先确认前缀条件是否已排除了其它类型。

## 4. 棘轮与门禁

- `coverage_gate.py --tighten`：`overall_min` 保持 **91**（91.98 未跨整点）；自动把 Batch 25 新加且实测 100% 的 5 项（`desens_rules` / `quickfind_compare` / `quickfind_window_search` / `tool_window_base` / `widgets/feedback`）与 `ocr_review` 推到 100/99 —— 按 Batch 25 报告口径**人工回调保持原留余量值**（`desens_rules 97 / quickfind_compare 98 / quickfind_window_search 99 / tool_window_base 97 / widgets/feedback 95 / ocr_review 98`）。
- 新增 **7 个服务层模块阈值**（贴合实测 100% 留余量）：`juanjian_app/config 92`、`desens_service 94`、`detars_service 94`、`lifecycle 93`、`manual_rules 93`、`palette_search 90`、`parse_service 93`；**门禁模块 21 → 28**，全部达标。小模块（`engine_service 78` / `tool_windows 71` / `selfcheck_service 38` / `single_instance 37`）未设阈值以免一行≈1–3pt（已 100%，由 overall 兜底）。
- 验证：全量 **796 tests OK**（587.508s，ResourceWarning 0）；整体 **91.98%**（21,973 stmts / 1,762 miss）；`coverage_gate --show` 28 项全达标；`tools/static_checks.py` **186 个 `.py` / 0 项**；`check_sensitive_content.py --history` **315 文件 / 0 项**；`ruff check ui_qt juanjian_app tests` 0；`mypy`（15 源文件）`Success: no issues found`；`debt_report`：生产 100 文件 38,587 行、`juanjian_app` 1,772 行；tests **85 文件** / 26,514 行 / **796** 测试函数；`except Exception` 441 不变；≥200 行函数 0；最大文件 1,957 不变。

## 5. 踩坑 / 观察

- **本地全量首跑原生崩溃（0xC0000005，5m22s）**：同一份代码立即重跑（带 `PYTHONFAULTHANDLER=1`）**796 tests 全绿、exit 0**，无 Python 层 traceback → 与 Batch 24 记录过的「本地偶发 native crash（Qt 对象回收竞态）」同性质，非本批代码引入（本批只改纯 Python 服务层单测 + 删 2 行不可达分支；Qt 相关文件零改动）。遇此情况：加 `PYTHONFAULTHANDLER=1` 重跑确认是否 Python 层可定位；若是纯 C++ 崩溃且不复现，以再次全量通过为准并记录。
- **单测桩对象要点**：`candidate_info` 的假 bridge 要把 `candidate_path` 返回 `""`、`load_for` 返回 `None`，否则 `Mock` 的真值会让 `list(mock.auto_only(...))` 在 `try` 外抛 `TypeError`；`parse_event_line` 的「非 dict」用例不能用 `[1, 2]`（不满足 `startswith("{")` 早退），测不到目标行——也正是它暴露了该分支不可达。
- `lifecycle.request_graceful_tool_close` 的「非 Windows」分支用 `mock.patch.object(lifecycle.os, "name", "posix")` 测；Windows 分支把 `lifecycle.subprocess.run` 打桩，避免真跑 `taskkill`。

## 6. 提交与 CI

- 代码提交 `02445b5`（Batch 26：tests + thresholds + detars_service 死代码）；本报告随文档提交。
- Batch 25 验证：`60dbf26`（docs，含 `26a9bde` 全部代码）的 CI run **`53225584044` success**（18m41s）；`26a9bde` 单独那次 run `53225497564` 又出现 test 步 24min 未完成（同类偶发慢），已取消（其代码已被 `53225584044` 覆盖验证）。
- Batch 26 CI：代码 `02445b5` + docs `805a243` 一并推送（触发的是 docs 提交的 run **`53228397440`**，树含两提交全部改动）。**attempt 1**：test 步 30m+ 未完成，手动取消；**attempt 2**：test 步跑到 job 40 分钟上限被超时取消（日志里 test 步自 01:50:17 到 02:28:40 无任何输出——`test_runner` 全缓冲看不到进度，且**期间无任何代码改动**）；**attempt 3**：**success**（static 33s / test 21m44s，**796 tests**）。同一批时段 `6f789ee` 的 run 也曾 31m 卡住、`53225497564` 24m 卡住，判为 GitHub Windows runner 当日间歇性变慢，非本批代码问题（本地同树 2 次全量均在 9m50s 左右）。
- 建议（Batch 27 可选）：给 `tools/test_runner.py` 加 `--stream`（实时转发子进程输出）或给 Qt 测试子集拆 job，否则 CI 卡住时日志完全空白，只能看耗时猜。

## 7. 剩余低覆盖（后续候选）

- 尾数：`quickfind_window_reading 90 / quickfind_window_shell 91 / desens_scan 90 / desens_extract 93 / main_window_tools 98 / quickfind_window_library 97`、`ui_qt/widgets/chrome 95 / progress 95 / table 96`、`ui_qt/theme 88%`（未设门禁）。
- `make_shortcut.py 52%` 评审是否 omit；`desensitize_core.py` 42% 纯门面不追。
- 非覆盖率：P3 `except Exception` 441 分类、P4 `tools/perf_bench.py` + 测试时长治理、P5 法务/依赖演练、真实卷宗走查、**未发版**（`master` 已累计 Batch 20–26 未发；`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`）。
