# P2 ② 第十一刀：`desens_extract.py` 二次拆出扫描 / 清洗层 `desens_scan.py`（工程债偿债 Batch 21）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-quickfind-window.md`
- 一句话：`desens_extract.py` **2,462 → 859 行**；名字 / 机构 / 地址的模式扫描与实体清洗（85 个顶层名字：`Entity` + 常量 / 函数 / `_FlatIndex`）逐字搬进新模块 `desens_scan.py`（1,662 行）；`desens_extract.py` 只留页码映射 + `_EntityBag` + 四个抽取通道 + 编排（18 个自有名字），顶部显式重导出 85 个 scan 名字（同一对象）。
- **里程碑**：**全仓最大文件 1,957 行（`quickfind.py`）—— 路线图「最大文件 ≤2,000（6–12 个月）」长期目标全员达成**。

## 0. 切分方案（先 AST 依赖分析再动手）

`desens_extract.py` 原本是 103 个顶层定义（常量 / 函数 / 类，原文件 5 个段注释）。用 `symtable` 对每个定义求 free globals：

| 段 | 位置 | 名字数 | 内容 | 去向 |
|---|---|---:|---|---|
| 扫描 / 清洗（定义 0–84） | L29–1664 | 85 | 签署栏/无冒号姓名（`_pick_sign_name` / `_looks_like_name` / `scan_names_nc` / `scan_suffix_names` / `scan_wm_banner`）、机构与经营主体（`scan_orgs` / `scan_civil_orgs` / `scan_biz_orgs` / `_FlatIndex` / `_flatten` / `_skip_paren` / `_org_left` / `_take_admin` / `_take_brand`）、地名/别名清洗（`_snap_place` / `_alias_ok` / `_strip_org` / `_addr_core_aliases` / `_prune_risky_alias`）、实体模型 `Entity` | `desens_scan.py` |
| 抽取编排（定义 85–102） | L1669–2462 | 18 | 页码映射 `page_index` / `_page_at`、`_EntityBag`、四个抽取通道（`_extract_anchor_channels` / `_extract_org_channels` / `_extract_addr_channels` / `_extract_dict_channels`）、`_coord_names` / `_cut_addr` / `_entities_from_manual` / `extract_entities` / `assign_codes` / `collect_def_aliases` | `desens_extract.py` |

- **依赖核对**：0–84 **不引用** 85–102 的任何名字（扫描层自洽）；85–102 引用扫描层 23 个名字（`Entity` / `_ADDR_HINT` / `_ADDR_RE` / `_ADDR_WEAK_RE` / `_FIELD_LABEL` / `_SIGN_RE` / `_clean_name` / `_cut_field_tail` / `_cut_org_head` / `_cut_org_tail` / `_flatten` / `_is_kept_org` / `_is_org` / `_looks_like_addr` / `_looks_like_name` / `_repair_split_org` / `_strip_org` / `scan_biz_orgs` / `scan_civil_orgs` / `scan_names_nc` / `scan_orgs` / `scan_suffix_names` / `scan_wm_banner`）。单向无环：`desens_extract → desens_scan → desens_rules / desens_vocab`；scan 不 import `desens_verify` / `desens_extract` / `desensitize_core`。
- 为什么不在 scan 内部再切一刀：0–43 与 44–84 互相引用对方的常量/函数（`scan_civil_orgs → _org_left → _skip_paren`；`_strip_org → _ORG_SUFFIX / _PLACE_PREFIX`；`scan_biz_orgs → _BIZ_SUFFIX / _is_biz_org`）→ 二段互相依赖，硬切需要重排定义或再造一层；本刀先收口 ≤2,000，余额给 Batch 22 覆盖率。
- **逐字搬运**：按原行区间切片（含段注释），`ast.dump` 全量比对 **103 个顶层对象全等**。
- 导入按两部分各自 free-refs 重建：
  - `desens_scan.py`：`import bisect` / `import re` + `desens_rules`（`ROLE_WORDS`, `SURNAMES`）+ `desens_vocab`（10 名）；
  - `desens_extract.py`：`import re` + `desens_rules`（7 名）+ `desens_vocab`（4 名）+ `desens_verify`（3 名）+ `from desens_scan import (...)` 85 名 `X as X` 显式重导出。
- 兼容：`desensitize_core.py` 仍从 `desens_extract` 导入全部 103 个名字（同一对象）；`desens_replace.py` 的 8 个导入（其中 `_addr_core_aliases` / `_prune_risky_alias` 实际属扫描层，经 `desens_extract` 重导出）**零改动**。

## 1. 契约测试

- 重写 `tests/test_desens_extract_module.py`（3 项）：自有 18 名字快照（`_OWN`）+ 与 `core` 同一对象；import 白名单 `["re", "desens_rules", "desens_vocab", "desens_verify", "desens_scan"]`；抽取入口冒烟（保留）。
- 新增 `tests/test_desens_scan_module.py`（4 项）：
  1. `desens_scan.py` 顶层名字快照 == 85 个（硬编码清单，回流 / 漏搬即失败）；
  2. 85 个名字经 `desens_extract` 与 `core` 都能取到且为同一对象，`85 + 18 = 103`；
  3. import 白名单 `["bisect", "re", "desens_rules", "desens_vocab"]`；
  4. 扫描层冒烟：`_clean_name("张三（男）") == "张三"`、`_strip_person`、`scan_orgs`（政府机关）、`scan_civil_orgs`（公司）。

## 2. 验证快照

| 项 | 结果 |
|---|---|
| 逐字搬运（`ast.dump` 全量比对 103 个顶层对象） | 全等 |
| 相关子集（extract / scan / replace modules + orchestration & extract_entities 特征 + fastpaths） | **19 tests OK** |
| 全量 `tools/test_runner.py --coverage`（Batch 21 时点） | **561 tests OK**，ResourceWarning 0（466.8s） |
| 覆盖率（Batch 21 时点） | 整体 **80.95%** ≥ 80；`desens_scan.py` 83%、`desens_extract.py` 78% |
| `ruff check .` | All checks passed |
| `tools/static_checks.py` | **169 个 `.py` / 0** |
| `tools/check_sensitive_content.py` | 288 文件 / 0 项 |
| `tools/debt_report.py` | 生产 **100 文件 38,581 行**；tests 68 文件 17,780 行（561 函数）；Top：`quickfind.py` **1,957** → `ui_qt/ocr_review.py` 1,875 → `desens_scan.py` 1,662 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,244 → …；`desens_extract.py` 859；**全仓最大 1,957（≤2,000 达成）**；≥200 行函数 0、≥100 行 21；`except Exception` 441 |
| CI（master run `53140262171`，`604ade4`） | **success**（static 67s / test ~18m）：561 tests（965.1s，ResourceWarning 0）、`coverage_gate` 整体 **80.92%** ≥ 80（4 模块达标）、static 169 py / 0、ruff 0、敏感门禁 290 文件 / 0 项、release_check(repo) 0 项 |

## 3. 下一步

- Batch 22：覆盖率低分模块攻坚（见 `docs/2027-01-01-coverage-low-modules.md`）。
- 其余待办不变：P3 `except Exception` 441 分类、P4 `perf_bench`、P5 法务/依赖演练、真实卷宗走查、未发版提醒。
