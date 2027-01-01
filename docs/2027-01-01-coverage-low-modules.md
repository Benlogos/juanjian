# 覆盖率低分模块攻坚（Batch 22）：mineru_core 36→92 / detars_cli 33→95 / detars_bridge 52→95 / ocr_review 55→99，整体 80.95% → 84.80%

- 日期：2027-01-01
- 前置：`docs/2027-01-01-p2-large-file-split-desens-extract-scan.md`（Batch 21）；路线图 §4 覆盖率行 / 待办「coverage 低分模块」
- 一句话：新增 4 个单测文件（**67 个测试**，全合成数据 + 桩对象，不加载真模型、不启引擎），把四个最低覆盖模块拉到 92–99%；整体覆盖率 **80.95% → 84.80%**（未命中语句 4,187 → 3,340 / 21,977，**+3.85pt**）；覆盖率棘轮 **overall 80 → 84**，并新增 4 个模块阈值（`mineru_core` 92 / `detars_cli` 95 / `detars_bridge` 94 / `ocr_review` 98；门禁模块 4 → 8）。顺带修 2 个潜伏小问题（§3）。

## 1. 前后对照

| 模块 | stmts | 之前 | 之后 | 未命中 | 新增测试 |
|---|---:|---:|---:|---:|---|
| `mineru_core.py` | 774 | 36% | **92%** | 495 → 59 | `tests/test_mineru_core_units.py`（27 tests） |
| `detars_cli.py` | 222 | 33% | **95%** | 147 → 10 | `tests/test_detars_cli_units.py`（13 tests） |
| `detars_bridge.py` | 399 | 52% | **95%** | 193 → 20 | `tests/test_detars_bridge_units.py`（19 tests） |
| `ocr_review.py`（根） | 229 | 55% | **99%** | 103 → 2 | `tests/test_ocr_review_units.py`（8 tests） |
| **TOTAL** | 21,977 | 80.95% | **84.80%** | 4,187 → 3,340 | 4 files / 67 tests（561 → 628） |

## 2. 覆盖内容（测什么）

- **`tests/test_mineru_core_units.py`**（27）：配置（`ensure_home_config` 新建 / 匹配 / 改错 base_dir / 插入 / 追加 / 失败）；`_mineru_argv` / `mineru_ready` / `child_env` / `_startupinfo` / `_run`（nt 与 posix）；`_is_engine_cmd` 变体；`_port_listener_pids` / `port_in_use`（psutil 与 netstat 回退）；`engine_processes` 全分支（自有过滤 / 一次性子命令 / 子进程树 / 种类 / 内存异常 / 按内存倒序）；`status_text` / `gpu_name`（取最长）/ `known_gpu_name` / `state`（detail 两路）；ACL（`_principal_trusted` / `_acl_untrusted_writers` 解析 / `acl_is_safe` / `fix_acl`）；`clear_logs` / `_ensure_managed_mode` / `_tail_lines`；`start`（已在运行 GPU/CPU、冷启动、`returncode=1` 权限提示重试、命令超时、等待超时 + managed 补设）；`_kill`（定时超时强杀 / taskkill 回退）；`stop` / `restart` 全分支；输出目录（`custom_output_dir` / `set_custom_output_dir` / `output_dir_for` / `remember_output_dir` / `last_output_dir` / `ensure_output_dir` / `default_out_path` / `open_path`）；`_popen_stream`；**`ProgressTail`**（`_feed` 全套：page_count / window / Layout / OCR-det / Table / OCR-seal / OCR-rec / finished / `\r` 多段 / 半行缓存 / 单调不倒退 / 上限 99；`_read_new` 截断重置；真线程 run / stop / **join**）；`parse_file` 补充（早退分支、`progress` 回调、`--pages` / `--force`、`_popen_stream` 异常、`os.replace` 失败）。
- **`tests/test_detars_bridge_units.py`**（19）：`_strip_place` / `_org_core` / `classify_org` 全判据（skip / generic / gov / review）；`clean_person` / `clean_addr` / `clean_email`；`build_candidates`（auto / review / dropped、`min_person_count`、manual core 字段）；`encode_part_line` / `decode_part_line`（明文 / DPAPI / 加密失败回退）；`write_text_secure`；`save` / `load` / `candidate_path` / `load_for` / `auto_only`；`run_model`（注入假 `detars_pii.Detector`，跨页跨块偏移映射）；`ascii_safe_path`（ASCII / 8.3 短路径 / 复制到 LOCALAPPDATA / 无目录 / 失败 / 非 nt）；`find_python` / `find_main_python` / `pii_site_packages` / `main_env_has_dml`；`gpu_enabled` / `runtime_python` / `runtime_label`；`default_chunk_chars`；`provider_plan` / `describe_provider_plan` / `configure_device`（已包装幂等 / DML 失败回退）；`env_status` 全分支。
- **`tests/test_detars_cli_units.py`**（13）：`split_chunks`（有/无页标记、换行切、硬切、空）；`_md_sha256`；`_write_progress` / `_read_progress` 坏格式；`_load_resumed` 11 种校验（哈希 / 分段 / 段数 / 记录损坏 / done=0 / 超总段 / part 缺失 / 行数不符 / 半截行 / 越界 / 坏字段 / 成功）；`emit`；`main()` 全流程（缺文件 2、成功 0 用假 Detector + `--device cpu`、默认 `--out`、`KeyboardInterrupt` → 130 → `--resume` 续跑、改稿续跑作废重跑、`detars_pii` 导入失败 3、ASCII 模型日志 / 回退、`_dev_mode=gpu` 兜底、追加 pii site-packages）。
- **`tests/test_ocr_review_units.py`**（8）：`OcrDocument` 解析 / 块 ID / 空页占位 / 前缀 / `corrected_text` / 错误；`OcrAnomalyDetector` 7 条规则 + severity 合并 + 排序 + 空；`OcrReviewController`（`decide` 同文→accepted / 非法状态 / 缺失块、`clear`、`_load` 哈希 / 块失效 / 缺失、`review_items` manual 注入、`stats`、`export`、事件写失败不影响主流程、无 store_path）；`PdfPageRenderer` 缓存命中 / 渲染（注入假 `pypdfium2`）/ 锁内二次命中 / save 失败清 tmp / close 容错 / `page_cache.clean` 抛错吞掉。

## 3. 顺带修复（写测试时暴露）

- `detars_bridge.run_model` 与 `detars_cli.main`：`io.open(...).read()` 没关句柄（触发 ResourceWarning，test_runner 零门禁会拦）→ 改 `with` 块。
- `mineru_core.ProgressTail`：`self._stop = threading.Event()` 遮住了 `threading.Thread._stop()`（Python 3.11 内部方法），任何 `join()` 抛 `TypeError: 'Event' object is not callable` → 改名 `_stop_evt`（应用内只调 `stop()` 未触发，属潜伏 bug）。

## 4. 棘轮与门禁

- `tools/coverage_thresholds.json`：`overall_min` **80 → 84**（`coverage_gate.py --tighten`，floor(84.80)）；新增模块阈值 `detars_bridge.py 94` / `detars_cli.py 95` / `mineru_core.py 92` / `ocr_review.py 98`（实际 94.99 / 95.50 / 92.38 / 99.13；ocr_review 仅 229 stmts、1 行≈0.44pt，留 ~1.1pt 余量）；门禁项 **4 → 8** 全部达标。
- 验证：全量 **628 tests OK**（470.0s，ResourceWarning 0）；整体 **84.80%**；`coverage_gate --show` 8 项全 OK；`ruff check .` 0；`tools/static_checks.py` **173 个 `.py` / 0**；`check_sensitive_content` 290 文件 / 0；`debt_report`：生产 **100 文件 38,584 行**；tests 72 文件 19,979 行（**628 测试函数**）；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变。
- CI（master run `53142132143`，`1804491`）**success**（static 37s / test ~13.7m）：628 tests（721.8s，ResourceWarning 0）、`coverage_gate` 整体 **84.80%** ≥ 84（8 模块达标）、static 173 py / 0、ruff 0、敏感门禁 294 文件 / 0 项、qt_smoke 37/37、release_check(repo) 0 项。注：前一提交 `31c8db0` 的 CI（`53141908691`）static 红——新测试里合成占位 `a@example.com` / `13800000000` 被 `--history` 敏感门禁拦下 → `1804491` 补 `_ALLOW_EMAIL` / `_ALLOW_PHONE` 白名单后绿。

## 5. 剩余低覆盖模块（下一步候选）

- `ui_qt/main_window_tools.py` 66% / `redact_pdf.py` 72% / `ui_qt/quickfind_window_reading.py` 73% / `ui_qt/main_window_shell.py` 75% / `ui_qt/main_window_desens.py` 77% / `desens_extract.py` 78% / `quickfind_window_search.py` 82% / `desens_scan.py` 83% / `quickfind_window_library.py` 84%。
- 多为 Qt 交互分支（文件对话框 / 关闭托盘 / 引擎轮询）与 PDF 渲染/异常路径；建议分批：① `redact_pdf.py` 用合成 PDF / 假 pdfium；② 三个 main_window 混入 + quickfind 四个混入用现有 Qt 测试夹具补交互分支；③ `desens_scan` / `desens_extract` 边缘分支直接单测。
- 其余待办不变：P3 `except Exception` 441 分类；P4 `tools/perf_bench.py`；P5 法务/依赖演练；真实卷宗走查；未发版提醒（`O:\release\` 离线包仍是 v0.12.0 基线）。
