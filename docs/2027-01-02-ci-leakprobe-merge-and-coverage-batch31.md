# 2027-01-02 leak probe 合并 + 覆盖率尾数第一批（Batch 31）

- 时段：2027-01-02 16:47–17:4x（紧接 CI 测试时长治理 session）
- 仓库：`O:\mineru`（`Benlogos/juanjian`，master）；提交：`6936ceb`（leak probe）+ 本批覆盖率提交

## 1. leak probe 去重（§3 第 1 项，最大单点）

背景：CI test job 里 `qt_leak_probe` 会把 90 个模块再跑一遍（101s，比单测 70s 还久）。

做法（同一趟执行）：
- `tools/qt_leak_probe.py`：`--inner <module>` 改为真正跑 unittest（结果输出到 stderr，
  按 `res.wasSuccessful()` 返回 0/1；老版本恒 0 且吞输出），stdout 最后一行打 `PROBE_JSON:`；
  只有该模块加载过 `PySide6.QtWidgets` 才取 `allWidgets()` 计数（非 Qt 模块零额外导入）。
- `tools/test_runner.py`：`--jobs` 子进程改走 `qt_leak_probe.py --inner <module>`
  （带 `--coverage` 时 `coverage run --parallel-mode --source=. tools/qt_leak_probe.py --inner ...`）；
  `build_module_cmd(..., probe=True)`；`parse_leak()` 从子进程输出解析 `PROBE_JSON` 汇总；
  新增 `--leak-threshold N`（默认 0=不门禁），任一模块超阈值 → 退出码 1；
  `parse_args` 返回 5 元组 `(extra, coverage, jobs, timeout, leak_threshold)`。
- `.github/workflows/ci.yml`：删掉独立探针步，改
  `python tools/test_runner.py --coverage --jobs 4 --leak-threshold 200`。
- 离线排查仍用 `tools/qt_leak_probe.py --jobs 4 --top 15`（CLI 保留）。
- 测试：`tests/test_test_runner.py`（探针命令组装 / parse_leak / 门禁正反例 / CI 接线断言）+
  `tests/test_qt_leak_probe.py`（`--inner` 失败必须非零）。

本地实测：并行 90 模块 37.3s（widget max 159 / 合计 631）；带 coverage 50.8s（max 158 / 625）。

## 2. 覆盖率尾数第一批（§3 第 2 项起步）

新增 2 个单测文件、48 tests：
- `tests/test_redact_scan_units.py`（38）：OCR 引擎缓存、`_ocr_image` 归一化、
  `_get_engine`（假模块注入，不加载真实模型）、缓存 LRU、`_norm_map/_raw_to_norm/_char_weight`、
  `_locate_text_block` / `_locate_by_direct_matches` / `_find_occurrences` 二次容错边界、
  旋转/瓦片/裁剪缓存、`_plan_block` 兜底分支、`_retry_unmatched` 空裁剪/片段覆盖/二次读法、
  `scan_plan` lines=None、`redact_scan` 默认输出路径与 `mineru_core` 导入失败兜底。
- `tests/test_review_controller_units.py`（10）：空状态路径、过期候选拒绝、录制器事件、
  保存/载入/备份恢复、前缀裁剪无文档分支、名称建议阈值、出现级改派（跨组/同组/独立主体/
  分配/清除）、渲染成功与异常录制。

结果：
- `redact_scan.py` **82% → 99%**（仅剩 4 行：1 行不可达防御 + 3 行兜底分支）
- `review_controller.py` **82% → 100%**
- 整体 **92.48% → 93.49%**；全量 92 模块全绿 + 新增 48 tests；ResourceWarning 0；widget 泄漏 max 158。
- 棘轮：overall **92 → 93**（`--tighten`），并新增 2 个模块阈值
  `redact_scan.py: 95` / `review_controller.py: 90`（门禁 36 → 38 项）。
- 验证：Ruff / `static_checks` / `coverage_gate --show` 全通过；并行走 `--leak-threshold 200` 通过。

## 3. 下一步（§3 剩余）

1. 覆盖率尾数第二批：`ui_qt/entity_review`（197 miss）/ `ui_qt/ocr_review`（163）/
   `redact_scan` 收尾 4 行可不管；`desens_scan`（67）/ `ui_qt/preview`（67）/
   `ui_qt/dialogs`（84）/ `ui_qt/pdf_redact_dialog`（68）/ `entity_resolution`（48，93%）/
   `quickfind_window_shell`（50）/ `desens_extract`（28）/ `review_export`（19）。
2. CI 观察：新 run 确认 test job 去掉探针步后耗时（预计再省 ~100s）。
3. P3-5 关键路径失败可见；P4 `perf_bench`；P5 合规演练；未发版（离线包仍 v0.12.0 基线）。
