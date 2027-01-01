# P2 第二批：拆 `redact_scan.scan_plan`（工程债偿债 Batch 5）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-extract-entities-split.md`
- 一句话：254 行的 `scan_plan` 拆成 **3 个模块函数**（`_fill_page_px` / `_plan_coverage` / `_lines_inside`）+ 状态类 **`_ScanPlanner`**（12 个方法，最大 35 行）；公共入口缩到 **29 行**、全部子单元 ≤35 行；**行为逐字等价**（12 场景特征快照 + 原实现/拆分后输出 JSON 逐字相等，502 tests OK）；顺带把覆盖了 `scan_plan` 缺口的特征测试变成整体覆盖率增量 **79.65% → 80.44%**，棘轮上调 79 → **80**。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `scan_plan` 里对应的段 |
|---|---:|---|
| `_fill_page_px(src, scale, page_px)`（模块级） | 18 | `import pypdfium2` + 打开文档取总页数 + 缺页渲染补 `page_px`（`finally: doc.close()` 原样） |
| `_plan_coverage(layout, total, page_px, pages)`（模块级） | 33 | 页覆盖校验：抽页解析（`partial_layout`，并把 layout 置空）/ 缺页（`missing_layout`）/ 无可用块（`no_usable_blocks`）+ 缺口整页涂黑 + 返回 `(layout, coverage_gaps, blackout_pages)` |
| `_lines_inside(bbox, lines_pool, margin=0.01)`（模块级） | 6 | 原循环体内的 `inside` 闭包（行框中点落在块 bbox 内） |
| `_ScanPlanner.__init__` | 27 | 状态初始化：`lines_by_page`（原循环前建好）、`seen_notes` / `fallback_blocks` / `hit_blocks` / `page_dir_votes` / `tile_cache` / `crop_cache` / `second_tried` / `second_helped` / `clipped_rects` / `blackout_pages` |
| `_ScanPlanner.run(hits_by_block)` | 3 | 原 `for (page, block_index), hits in sorted(hits_by_block.items())` 循环 |
| `_ScanPlanner.close()` | 3 | 原结尾的 `if crop_cache is not None: crop_cache.close()` |
| `_ScanPlanner.meta(coverage_gaps)` | 5 | 原结尾的 `meta = {...}` 组装（`page_dirs` 仍按 `_direction_order(v)[0]`） |
| `_ScanPlanner.add_note(page, code, label, raw)` | 8 | 原 `add_note` 闭包（同页 `(code, raw)` 去重、页号越界不记） |
| `_ScanPlanner._blackout_page(page, block_index, kind, hits)` | 10 | 原 `add_full_page_blackout` 闭包（同页只整页涂黑一次 + `fallback_blocks` + notes） |
| `_ScanPlanner.add_line_hits(page, per_line, width, height) -> unplaced` | 25 | 原 `add_line_hits` 闭包（页内裁剪落框、`clipped_rects` 计数、备注）；返回原本通过出参 `unplaced` 交回的未落框命中 |
| `_ScanPlanner._plan_block(page, block_index, hits)` | 33 | 原循环体前半：页/块/bbox/页尺寸校验（不通过走整页涂黑）+ `hit_blocks += 1` + 行级定位 + 重识别 + 未落框残差合并（去重）+ 触发整块兜底 |
| `_ScanPlanner._fallback_block(page, block, unmatched)` | 14 | 原循环体末尾的整块涂黑兜底（pad 2.0、`fallback_blocks` 追加、notes） |
| `_ScanPlanner._retry_unmatched(page, block, unmatched, width, height, local_unplaced)` | 35 | 原 `if unmatched and tile_retry:` 块：注入的 `tile_ocr` 分支 / 建 `_PageCropCache` + 调 `_best_direction` + 方向投票 + 逐方向结果落框 + 触发 `_second_read` |
| `_ScanPlanner._best_direction(page, block, engine, crop, rem_in, width, height)` | 25 | 原 `for rot in dirs:` 循环：`tile_cache` 读写、`_locate_block` + `_locate_by_pieces`、按残余最少选最优方向、清空即停 |
| `_ScanPlanner._second_read(page, block, engine, unmatched, width, height, local_unplaced, best_rot)` | 29 | 原二次读法（2.6 倍）：缓存键、`alt_crop` 裁剪、残余更少才采纳并落框；`second_tried` 在进入时 +1（与原一致） |
| `scan_plan(...)` | **29** | 参数/签名/返回值不变；只做：`_require_layout` →（`lines is None` 时 `recognize_pages`）→ `_fill_page_px` → `_plan_coverage` → `_detect` → 建 `_ScanPlanner` → `run` → `close` → `meta` |

- 原逻辑与注释逐字保留（仅把闭包改方法、`local_unplaced` 出参改为 `add_line_hits` 返回值由调用方立即 `extend`，顺序不变）。
- 易错的语义点全部按原样保留：`hits_by_block` 按 `sorted` 顺序处理；`unmatched` 少于 `rem_in` 才投票；`_PageCropCache` 惰性创建；`crop_cache.close()` 只在结束时调用（不在 `finally`）；`local_unplaced` 并入残差时 `list()` 拷贝 + 去重保序；`_second_read` 的 `second_tried` 先加再判断 `alt_lines`。
- 子单元可独立单测（后续 P3 若动 `except`/边界可针对性补）；`_fallback_section` 未动。

## 2. 特征测试（先写，后拆）

新增 `tests/test_redact_scan_plan_characterization.py`（1 项 / 12 场景内嵌 JSON 快照，合成 PDF + 注入行数据 / 假瓦片 OCR，不加载真实模型）：

| 场景 | 锁定的行为 |
|---|---|
| s1 `text_line_hit` | 文本块行级命中落框 + 备注；`hit_blocks=1` |
| s2 `table_tile_ocr_retry` | 表格块首次未对上 → 注入 `tile_ocr` 重识别后命中；记录 `tile_ocr` 调用参数 |
| s3 `tile_ocr_unmatched_fallback` | 重识别仍对不上 → 整块涂黑兜底 + `fallback_blocks` + 备注 |
| s4 `tile_retry_disabled` | `tile_retry=False`：不重识别，直接整块兜底 |
| s5 `rotated_votes_and_second_read` | 瓦片 OCR 方向投票（块 2 直接先试 CW）+ 2.0 倍读不出、2.6 倍二次读法救回；锁 crop/ocr/close 全轨迹 |
| s6 `second_read_not_helped` | 二次读法仍救不回：`second_read_tried=1 / helped=0` + 整块兜底；锁轨迹 |
| s7 `coverage_gaps_multipage` | 3 页：第 1 页正常落框、第 2 页 `missing_layout`、第 3 页 `no_usable_blocks`，后两页整页涂黑 |
| s8 `partial_layout_blackout` | `is_full_document=False`：全部页 `partial_layout` 整页涂黑、`hit_blocks=0`、无备注 |
| s9 `zero_page_size_gap` | 页尺寸 0×0 + 无可用块：`blackout=False`、不落框 |
| s10 `unknown_page_and_block_blackout` | 注入命中：页不在解析 / 块序号缺失 / 块 bbox 为 None → 整页涂黑 + 告警（`kind` 分别 `text` / `unknown`）+ notes 去重 |
| s11 `duplicate_notes_dedup` | 同页两块同 `(code, raw)` 命中：rects 各自落框、notes 只记 1 条 |
| s12 `clipped_rect_merge_and_fallback` | 行框被裁空 → `clipped_rects=1` 并交回残差；`tile_ocr` 仍救不回 → 整块兜底，残差不重复计数（`count=1`） |

- 快照内容：每个场景的 `pages`（rects / notes）、`meta`（fallback_blocks / hit_blocks / coverage_gaps / clipped_rects / page_dirs / second_read_*）、`res.spans`、`lines`，以及 s2 / s5 / s6 的调用轨迹；浮点 round 3 位。
- **在未改动的原实现上先跑通**（快照即原实现输出），再拆；拆完一字不改继续通过。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 1 test / 12 场景 **OK**（拆前原实现、拆后新实现各一次） |
| 原实现备份副本 vs 拆分后 直接对照 | `orig == new == snapshot` 全 **True**（12 场景 JSON 逐字相等） |
| 全量 `tools/test_runner.py --coverage` | **502 tests OK**（原 501 + 新增 1），ResourceWarning 0（344.99s ≈ 5m45s） |
| `tools/static_checks.py` | **132 个 `.py` / 0**（131 + 新增测试） |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.44%** ≥ 80；四模块 entity_resolution 92.15 / quickfind 89.96 / review_export 88.55 / secure_store 90.45 不变 |
| `tools/coverage_gate.py --tighten` | TOTAL 阈值 **79 → 80**（`coverage_thresholds.json`；模块下限未变）；`redact_scan.py` 覆盖 82% |
| `tools/debt_report.py` | ≥200 行函数 **6 → 5**；≥100 行 **27 → 26**；`scan_plan` **254 → 29 行**；生产 81 文件 36,543 → 36,617 行；tests 49 → 50 文件 13,529 → 14,633 行；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52938995304`（`5aa574c`）**success 11m12s**（static + test 双绿）；CI 侧 502 tests、TOTAL **80.43% ≥ 80%**、4 模块达标 |

> 覆盖率说明：本机同一口径 `test_runner.py --coverage` 实测 79.65% → **80.44%**（+0.79pt，约 +167 stmts 命中）；增量来自新增的 12 场景特征测试覆盖了原先未触达的兜底/缺口/二次读法分支（`redact_scan.py` 987 stmts / 178 miss / 82%）。按棘轮约定跑 `--tighten`，整体阈值 79 → 80（`floor(80.44)`）。

## 4. 后续

- P2 继续（每个都「先写特征测试 → before/after 对照 → 全量回归」）：`ui_qt/theme.build_qss`(241，QSS 模板注意测试断言子串) → `desensitize_core.build_report`(221) → `ui_qt/quickfind._build_main`(211) → `ui_qt/dialogs.__init__`(210) → `desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)……
- 之后 P2 ② 大文件拆模块（`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k、`desensitize_core.py` 4.5k…）。
- 下个版本建议 v0.12.0（收 v0.11.3 后提交；版本号待维护者确认）。
