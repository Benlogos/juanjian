# P1 第一批：mypy 扩到服务层 `juanjian_app/`（工程债偿债 Batch 2）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P1「门禁纵深」① + `docs/2026-12-31-p0-coverage-ci.md`
- 一句话：`[tool.mypy].files` 从 3 个模块扩到 **15**（新增 `juanjian_app/` 全 12 个无头服务层模块），并对 `juanjian_app.*` 开启 `disallow_untyped_defs`（与 paths/fsutil/version 同级严格）；修 5 处类型问题，**mypy 0 错**。

## 1. 先量基线（mypy 1.20.2，隔离装在临时目录）

- `mypy juanjian_app`（现有配置，非严格）：**3 errors** / 12 files
  - `manual_rules.py:233`：`rows` 元素是异构 dict（str/int），推断成 `dict[str, object]` → `order.get(r["kind"], 9)` 与 `-r["count"]` 报 `call-overload` / `operator`
  - `lifecycle.py:125`：`request_exit_prompt(desc) -> tuple` 实际 `if not desc: return None` → `return-value`
- 再加 `--disallow-untyped-defs`：多 **2 处**
  - `lifecycle.persist_close_action(..., save_fn)` 参数无注解 → `no-untyped-def`
  - `detars_service.bridge_module()` 缺返回注解 → `no-untyped-def`
- 结论：改动极小（5 处、无行为变化）→ 直接一次性让 `juanjian_app.*` 也上严格模式，而不是只做「入 files」。

## 2. 改动

| 文件 | 改法 | 为什么 |
|---|---|---|
| `pyproject.toml` | `[tool.mypy].files` 列出 `juanjian_app/` 12 个模块（3 → 15）；新增 `[[tool.mypy.overrides]] module = ["juanjian_app", "juanjian_app.*"] disallow_untyped_defs = true` | 服务层是 Qt-free/Tk-free 的纯逻辑层；严格模式防止新代码出现无注解函数 |
| `juanjian_app/manual_rules.py` | `rows: List[Dict[str, Any]] = [...]` | 异构 dict 列表显式标注，`order.get` / `-count` 恢复类型正确 |
| `juanjian_app/lifecycle.py` | `request_exit_prompt(desc: str) -> Optional[tuple]`；`persist_close_action(..., save_fn: Callable[[dict], Any])`；import `Callable`/`Optional` | 返回值客观可为 None；`save_fn` 是回调，补签名 |
| `juanjian_app/detars_service.py` | `bridge_module() -> Any` | 延迟导入的桥接模块，返回 Any（None 表示失败） |
| `tests/test_b2_guardrails.py` | 新增 `test_mypy_covers_service_layer_files`（棘轮：名单包含服务层 12 个模块 + `juanjian_app.*` 严格 override） | 「名单只加不减」防回退 |
| `tests/test_debt_report.py` | `mypy_files` 断言加 `juanjian_app/lifecycle.py` | 仪表与配置同步 |
| 文档 | 本报告；路线图 P1 ① 标 ✅；AGENTS 文档索引 | 记录与导航 |

## 3. 验证快照

| 项 | 结果 |
|---|---|
| `mypy`（新配置、无参数 → 读 pyproject 15 files） | **Success: no issues found in 15 source files**（mypy 1.20.2） |
| `tools/static_checks.py` | 128 个 `.py` / 0 |
| `tests.test_b2_guardrails` + `tests.test_debt_report` + `tests.test_app_services` | 31 OK |
| `tools/debt_report.py` | `[mypy 覆盖] 15 个模块`（之前 3） |
| 全量 `tools/test_runner.py` | **493 tests OK**（原 492 + 新增 1 项棘轮测试），ResourceWarning 0 |
| CI | push 后由 GitHub Actions 验证（static job 跑 mypy） |

## 4. 边界与后续

- `ignore_missing_imports = true` + `follow_imports = "silent"` 保持：服务层 import 的 `mineru_core` / `desensitize_core` 等大模块暂不作类型检查对象（`Any` 透传），错误仅限被检文件。
- 路线图 P1 还剩：② ruff 扩规则（E/W → B，先看数量）；③ coverage 棘轮（安全关键模块 per-file 不降阈值、整体每版 +2pt）；④ 入口脚本纳入统计或显式 omit。
- 下一批建议：先做 **coverage 棘轮**（把刚接入的 CI 覆盖率变成"只涨不降"），再做 ruff 扩规则，再进 P2 拆 `extract_entities`。
