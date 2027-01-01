# P0 基座（二）：coverage 接入 CI（工程债偿债 Batch 1）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P0「让债看得见」
- 一句话：CI 的 test job 现在跑 `tools/test_runner.py --coverage` 并输出 `coverage report`（只报告，`fail_under=0`）；口径与路线图 §1 基线一致（**78%**，21,693 stmts）。

## 1. 本批改动

| 文件 | 改法 | 为什么 |
|---|---|---|
| `requirements-dev.txt` | 加 `coverage>=7.6,<8.0`（与 ruff/mypy 同风格范围约束） | 开发期工具，不进运行包 / hashed lock；CI 装范围内最新版（本次实测 7.18.1） |
| `pyproject.toml` `[tool.coverage.run].omit` | 补 `*/pyscript`、`*/signature_bootstrap.py`、`*/shibokensupport/*` | **PySide6/shiboken6 import hook 动态注册的虚拟源**不在磁盘上：coverage 会把 cwd 下 `pyscript` 等记入数据，`coverage report` 直接报 `No source for code` 退出 1。最小复现：只 `from PySide6 import QtWidgets; QApplication([])` 就会出现；3 条 omit 后 report 干净，无需 `--ignore-errors` |
| `tools/test_runner.py` | 新增 `--coverage`：`build_cmd` 在 unittest 前套 `python -m coverage run --source=.`；仍走同一 ResourceWarning 门禁；未装 coverage 时给提示并返回码 2 | 保住唯一单测入口（失败/警告门禁不丢）；CI 与本地同口径 |
| `.github/workflows/ci.yml` test job | 新增 step：`pip install -r requirements-dev.txt` → `python tools/test_runner.py --coverage` → `python -m coverage report` | 覆盖率进 CI 日志（informational，只报告不卡阈值） |
| `.gitignore` | 加 `.coverage`、`.coverage.*`、`htmlcov/` | 防止本地覆盖率产物被误提交 |
| `tests/test_test_runner.py`（新） | 5 项：`build_cmd` 默认 / 透传 / `--coverage`、`parse_args`、CI 接线断言 | 锁住命令组装与 CI 接线 |

## 2. 验证快照

| 项 | 结果 |
|---|---|
| `tests.test_test_runner` + `test_dependency_governance` + `test_b2_guardrails` | 31 OK |
| 端到端（隔离 coverage 7.18.1，不污染 env）：`tools/test_runner.py --coverage` | **492 tests OK**，ResourceWarning 0（341s） |
| 同上 `python -m coverage report` | rc=0，**TOTAL 21,693 stmts / 4,818 miss / 78%**（不再需要 `--ignore-errors`） |
| `tools/static_checks.py` | 128 个 `.py` / 0 |
| `tools/release_check.py --profile repo` | 通过 |
| `tools/make_release_matrix.py --check` | 一致 |
| CI | push 后由 GitHub Actions 验证（coverage 首次在 runner 上跑，关注真实耗时/编码） |

## 3. 边界与后续

- `fail_under=0`：**只报告不卡**；P1 再开棘轮（先给安全关键模块设 per-file 不降阈值，再整体每版 +2pt）。
- coverage 是**进程内**口径：子进程入口（`selfcheck.py` / `launcher.py` / `stop_launcher.py` / `make_pii_model.py` / `*_qt.py`）不计（0% 是统计不到，不是没测）；P1 里给单测入口或显式 omit 注明。
- CI 测试时长：本机 341s vs 平常 ~337s（tracing 开销基本无感）。
- 下一批：P1 第一批——mypy 扩到 `juanjian_app/`（12 模块）。
