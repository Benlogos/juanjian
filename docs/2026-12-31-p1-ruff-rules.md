# P1 第三批：ruff 扩规则（工程债偿债 Batch 4）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P1 ②（P1 最后一项）
- 一句话：`[tool.ruff.lint] select` 从 `["F401", "F841", "E9"]` 扩到 **`["E", "W", "B", "F"]`** 全组；按「先统计 → 分类 → 自动修 → 人工审」清掉 **145 条** E/W/B 存量违规 + **2 条** F821，ruff **0 错**。

## 1. 基线（ruff 0.17.8，隔离装在临时目录实测）

改动前 `ruff check .`（原 select）0 错。试跑扩组后：

- `--select E,W`：**101** 条——E402 61、E501 28、E702 7、E741 4、W291 1
- `--select B`：**44** 条——B905 14、B023 11、B007 10、B904 4、B008 3、B026 2
- `--select F`：多出 **2** 条 **F821**——`ocr_reader.py` 用了 `Optional` 但 typing import 漏了（`from __future__ import annotations` 让运行期不炸，是真实隐患）
- 合计 **147 条**

## 2. 处置

| 规则 | 数量 | 处置 | 说明 |
|---|---:|---|---|
| E402 | 61 | `per-file-ignores = {"tests/*" = ["E402"]}`；`case_adapter.py` 2 处加 `# noqa: E402` | 测试在 import 前插 `sys.path` 属既定写法；case_adapter 是 `sys.path` 调整后的导入，保留并注记 |
| E501 | 28 | 逐条折行（29 处补丁） | 超长行折行/拆表达式；QSS 模板 5 行拆成多行规则（CSS 空白合法）；无行为变化 |
| E702 | 7 | 分号行拆成多行 | `test_identity_candidates` |
| E741 | 4 | `l` → `x` / `lv` | 歧义变量名（测试 2、make_release_matrix 2） |
| W291 | 1 | 自动修 | desensitize_core 行尾空白 |
| B905 | 14 | 自动加 `strict=False`（等价默认行为） | zip 显式化，不改变截断语义 |
| B007 | 10 | 自动重命名 `_x`；3 处手动：删掉 qt_gallery 里的死循环、entity_review 用 `.values()` | 未用循环变量 |
| B023 | 11 | 闭包用默认参数绑定循环变量（quickfind `emit_until` / redact_scan `inside` / test_qt_polish_widgets 的 lambda） | 三处都是同一轮内立即调用，行为不变；消除晚绑定隐患 |
| B904 | 4 | `raise ... from exc`（fsutil / redact_scan / secure_store ×2） | 保留异常链 |
| B008 | 3 | main_window 列表推导的 lambda 默认改循环变量绑定（`path = h.get("path","")`）；`table.py` 的 `QModelIndex()` 默认改 `None` + 判空 | callback 是无参调用；Qt 调用 rowCount 时总会传 parent |
| B026 | 2 | detars_bridge 的 `providers` 改位置参数 | star-arg 不再放在关键字参数后 |
| F821 | 2 | `ocr_reader.py` 补 `Optional` 导入 | 消除注解求值隐患 |

配置（`pyproject.toml`）：

```toml
[tool.ruff.lint]
select = ["E", "W", "B", "F"]
ignore = []

[tool.ruff.lint.per-file-ignores]
# 测试在 import 前插 sys.path（仓库根/模块路径），属既定写法
"tests/*" = ["E402"]
```

## 3. 验证快照

| 项 | 结果 |
|---|---|
| `ruff check .`（0.17.8，新 select） | **All checks passed!** |
| `tools/static_checks.py` | 130 个 `.py` / 0 |
| `tools/test_runner.py` | **499 tests OK**，ResourceWarning 0 |
| `tools/qt_smoke.py` | 37/37 |
| `selfcheck.py` | 48/48 |
| CI | push 后由 GitHub Actions 验证（static job 跑 ruff 新规则） |

## 4. 边界与后续

- `requirements-dev.txt` 的 `ruff>=0.6,<1.0` 不变（CI 装范围内最新 0.17.8）；若将来新版新增规则造成误报，按该文件注释先收窄范围。
- **P1 三项全部完成**（mypy 15 模块严格 / coverage 棘轮 / ruff E·W·B·F）。
- 下一步进入 **P2 结构拆分**：首拆 `desensitize_core.extract_entities`（426 行）。
