# 隐私门禁黑名单补漏：户主姓名示例摘要（2027-01-01 下午）

- 日期：2027-01-01（下午）
- 前置：第二刀报告 `docs/2026-12-31-p2-large-file-split-desens-rules.md` §1「顺带清理（隐私）」；交接 `docs/2026-12-31-session-handoff-late.md` §0 / §4.3
- 结论：**此前未补**（复核清单那批 13 条摘要不含这批姓名）；本次补入 **23 条摘要**（9 个姓名：3 字名 7 个各 3 条 2-gram/全名，2 字名 2 个各 1 条），`_BLOCK_DIGESTS` **164 → 187**；工作树 / `--history` 门禁 0 项；本文件不写明文。

## 1. 核实（为什么说此前没补）

- 线索：第二刀拆 `desens_rules.py` 时发现原 `desensitize_core.py` 注释里有「实测…户名」示例（约 10 个姓名，5 处注释已改泛指：某户名 / 一批户名 / 数十个户名 / 三十多个户名），当时记「已告知维护者补门禁黑名单」。
- 对照：2027-01-01 上午三轮清理把 `_BLOCK_DIGESTS` 151 → 164 的新增 13 条是复核清单（H/M/L 组）那批——人名 1 个、字号 2 个、地址片段、15 位注册号、样本文件名、评测目录拼音名等；**不含**第二刀这批户主姓名。
- 实测：取旧版备份（`O:/JuanJian-quarantine-20261231/repo-data/_backup/desensitize_core.py`，清理前的版本，含「实测…户名」注释原文）里的 9 个示例姓名，逐个算 n-gram（2..8）摘要比对 `_BLOCK_DIGESTS`：**9 个全部未命中**（整名 / 子串均 0 命中）。→ 交接里挂着的「黑名单补漏」确实是未办。

## 2. 处理

- 只改 `tools/check_sensitive_content.py` 的 `_BLOCK_DIGESTS`（+23 行 hex 常量，按字典序插入）：9 个姓名取全部 2-gram 摘要 + 3 字名的全名 3-gram 摘要 = 7×3 + 2×1 = **23 条**；164 → **187**。
- 摘要由临时脚本在内存中从旧备份原文计算后写入（脚本在 `F:/tmp/workbuddy/`，未入库、用完即删）；仓库/文档/提交信息均不出现明文。

## 3. 验证

| 项 | 结果 |
|---|---|
| `tools/check_sensitive_content.py`（工作树） | 249 文件 / **0 项**（无误伤） |
| `tools/check_sensitive_content.py --history` | 249 文件 / **0 项**（单一基线提交，CI static 同口径） |
| 负样本（9 个示例姓名） | 9/9 均能被 `_block_hit` 命中（此前 0/9） |
| `tools/static_checks.py` | 142 个 `.py` / 0 项 |
| 全量测试 `tools/test_runner.py` | **530 tests OK**，ResourceWarning 0（435.7s） |

> 注：离线包（`O:\release`，13:xx 重打）的 `tools/` 只随 5 个最小集工具，**不含** `check_sensitive_content.py`（门禁是仓库/CI 侧工具），故本次补漏**无需**重打离线包，tag `v0.12.0` 与发布产物不变。

## 4. 待办销项

- 交接 `docs/2026-12-31-session-handoff-late.md` §0「仍待补」与 §4 第 3 条 → 标为已办（本文件）。
- 至此 2026-12-31 交接 §4 列表里「隐私门禁黑名单补漏」一项关闭；下一步回到路线图的工程债主线（Batch 13 / P2 ② 第三刀：`desensitize_core.py`）。
