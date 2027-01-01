# 2027-01-01 下午/晚间 session 复盘：工程债 P2 ② 收口（Batch 13–19）+ 隐私门禁补漏

- 时段：2027-01-01 14:03 – 19:12（约 5 小时）
- 起点：读路线图 + 交接，判断「先销项隐私黑名单补漏（交接 §4.3），再开 P2 ② 第三刀」
- 结果一句话：**1 件隐私补漏 + 7 刀拆分**——`desensitize_core.py` 3,481 → **148**（纯兼容门面，P2 ② 收口）；`ui_qt/quickfind.py` 3,544 → **2,477**；`ui_qt/main_window.py` 3,243 → **290**；测试 530 → **554**；coverage 80.68% → **80.88%**；**全仓最大文件 3,544 → 2,477（≤3,000 的 3 个月目标达成）**。

## 1. 交付清单（按时间）

| 序 | 批次 | 提交 | 内容 | 关键行数 | 全量测试 | CI run（结果） | 报告 |
|---|---|---|---|---|---|---:|---|---|
| 0 | 隐私门禁补漏 | `1d18ca1` | 核实「第二刀户主姓名示例未进 `_BLOCK_DIGESTS`」为真 → 补 23 条摘要（9 人名：2-gram + 3 字全名），164→187 | — | 530 | `53099536378` ✅ 80.68% | `2027-01-01-privacy-blacklist-backfill.md` |
| 1 | Batch 13 · 第三刀 | `d30a9aa` | 验证/自检层 → `desens_verify.py`（277 行 / 9 名字）；core 加 9 重导出 | core 3,730→3,481 | 533 | `53100651158` ✅ 80.68% | `…-desens-verify.md` |
| 2 | Batch 14 · 第四刀 | `b0b2bbf` | 共享词表/姓名判定 → `desens_vocab.py`（228 行 / 17 名字）；`find_suspects` 并入 `desens_verify.py`（→398） | core 3,481→3,176 | 536 | `53104598855` ✅ 80.72% | `…-desens-vocab-suspects.md` |
| 3 | Batch 15 · 第五刀 | `1980b93` | 抽取层整段 → `desens_extract.py`（2,462 行 / 103 名字） | core 3,176→788 | 539 | `53105673635` ✅ 80.72% | `…-desens-extract.md` |
| 4 | Batch 16 · 第六刀 | `832c539` | 替换层 → `desens_replace.py`（548 行 / 14 名字） | core 788→276 | 542 | `53107785730` ✅ 80.74% | `…-desens-replace.md` |
| 5 | Batch 17 · 第七刀 | `fc23ae9` | 输出层 → `desens_output.py`（155 行 / 3 名字）；core 成**纯兼容门面**（无顶层 def/class） | core 276→**148** | 546 | `53110572601` ✅ 80.72% | `…-desens-output.md` |
| 6 | Batch 18 · 第八刀 | `5fb554b` | `ui_qt/quickfind.py` → `quickfind_util.py`（277/35）+ `quickfind_view.py`（422/6）+ `quickfind_compare.py`（472/1） | 3,544→2,477 | 550 | `53115415316` ✅ 80.81% | `…-quickfind-ui.md` |
| 7 | Batch 19 · 第九刀 | `3f5f1c7` + `98674b7`（CI 修复） | `ui_qt/main_window.py` 157 方法 → 三混入类 `main_window_shell.py`（1,051/41+常量）/ `_tools.py`（963/51）/ `_desens.py`（1,054/58）；本体 `__init__`+6 状态方法+`run_app` | 3,243→**290** | 554 | `53126647698` ❌ → `53127967404` ✅ 80.86% | `…-main-window.md` |

> 每刀还附：契约测试（新的 `tests/test_desens_{verify,vocab,extract,replace,output}_module.py`、`test_qt_quickfind_modules.py`、`test_qt_main_window_modules.py`）、特征快照（quickfind / main_window）、roadmap / 交接 / AGENTS / 记忆同步；各刀「补 CI 数字」的 docs 提交见 `git log`。

## 2. 数字轨迹

| 时点 | tests | coverage | static | 最大文件 | desensitize_core |
|---|---:|---:|---:|---|---:|
| 本 session 开始（实测，文档写的是清史前旧数 518/423/2,920） | 530 | 80.68% | 142 py | `ui_qt/quickfind.py` 3,544 | 3,730 |
| Batch 13 后 | 533 | 80.68% | 144 | 3,544 | 3,481 |
| Batch 14 后 | 536 | 80.74%（CI 80.72%） | 145 | 3,544 | 3,176 |
| Batch 15 后 | 539 | 80.75%（CI 80.72%） | 147 | 3,544 | 788 |
| Batch 16 后 | 542 | 80.77%（CI 80.74%） | 149 | 3,544 | 276 |
| Batch 17 后 | 546 | 80.77%（CI 80.72%） | 151 | 3,544 | **148**（门面） |
| Batch 18 后 | 550 | 80.84%（CI 80.81%） | 157 | 3,544 → **2,477** | 148 |
| Batch 19 后 | **554** | **80.88%**（CI 80.86%） | 162 | **2,477** | 148 |

最终结构（`tools/debt_report.py`，2027-01-01 晚）：生产 **95 文件 38,387 行**；tests 66 文件 17,546 行 / **554 测试函数**；`except Exception` **441**（bare 0）；≥200 行函数 0、≥100 行 21。
文件 Top：`ui_qt/quickfind.py` 2,477 / `desens_extract.py` 2,462 / `quickfind.py` 1,957 / `ui_qt/ocr_review.py` 1,875 / `ui_qt/entity_review.py` 1,525 / `redact_scan.py` 1,450 / `mineru_core.py` 1,244 / `ui_qt/dialogs.py` 1,102 / `ui_qt/main_window_desens.py` 1,054 / `ui_qt/main_window_shell.py` 1,051。

拆分后的 `desensitize_core` 家族（旧 `core.*` 名字全部同一对象重导出）：

```
desensitize_core.py   148  ← 纯兼容门面（7 个重导出块 + __main__ 自测，无顶层 def/class）
desens_rules.py       546   规则表 / 校验 / 词表常量 / 表格列扫描
desens_report.py      417   说明 / 映射表生成 + 阻断·范围口径
desens_vocab.py       228   共享词表 / 姓名判定（17 名字）
desens_verify.py      398   验证 / 自检（verify_residual + find_suspects + 手工清单 / _tolerant_re）
desens_extract.py   2,462   抽取层（Entity + scan/通道 + extract_entities / assign_codes 等 103 名字）
desens_replace.py     548   替换层（Result / _Desensitizer / desensitize / spans / 标注）
desens_output.py      155   输出层（run_file / _write_group_atomic / _same_text_file）
```

UI 两刀：

```
ui_qt/quickfind.py 2,477（QuickFindWindow + CLI + 42 重导出） + quickfind_util.py 277 / quickfind_view.py 422 / quickfind_compare.py 472
ui_qt/main_window.py 290（MainWindow(__init__+6 状态方法) + run_app + 重导出） + main_window_shell.py 1,051 / main_window_tools.py 963 / main_window_desens.py 1,054
```

## 3. 可复用做法（这次跑顺了）

1. **AST 定方案**：解析模块 → 顶层 `FunctionDef/ClassDef/Assign/AnnAssign` → 对每个候选组求「free globals（方法里加载、非局部）」→ 分组间依赖一目了然，再决定切法（顺序很关键：先依赖分析再动手，避免返工）。
2. **逐字搬运 + 行区间脚本**：切块脚本里对每个块的**首末行做断言**（内容）再切片；块间空行用 `collapse(≤2)` 归一；机器搬运比手写可靠（7 刀 core + 2 刀 UI 全走脚本）。
3. **显式重导出保兼容**：父模块顶部 `from .子模块 import (X as X, ...)` + `# noqa: F401`；契约测试断言 `core.X is 子模块.X`（同类对象）。
4. **契约测试三件套**：① 名字同一对象；② 子模块 import 白名单（防反向依赖 / 防环）；③ 「父模块自有定义」守门（如 `core` 无顶层 def/class、`quickfind.py` 只剩 4 个、`main_window.py` 只剩 `MainWindow`+`run_app`）。
5. **Qt 特征快照**：拆分前先在原实现上生成（`_serialize_widget` 序列化控件树 + 窗口属性 + 导航态），拆后原样通过——把「结构等价」变成可重复断言。
6. **混入类拆大类的三个前提**：全类只有 `__init__` 一处 `super()`；无 Signal / 类级属性；方法只走 `self.*`。然后 `class MainWindow(ShellMixin, ToolsMixin, DesensMixin, QtWidgets.QMainWindow)`，MRO 自动找到 `QMainWindow.__init__`。
7. **打桩面核对清单**：grep tests 里 `patch("ui_qt.main_window.X")` / `mock.patch.object(mod, "X")`——区分两类：**name-rebind patch 必须打在函数所在模块**（如 `RuleEditorDialog` 的 patch 改到 `main_window_desens`）；**对象属性 patch 不受迁移影响**（`QtWidgets.QFileDialog.*`、`ModalDialog.confirm` 都是改类/模块对象属性；只要模块还 import `QtWidgets` 即可）。
8. **每刀收尾**：子集测试 → 全量 `--coverage` → `debt_report` → 写报告（含验证快照表 + CI 数字占位）→ roadmap（§3 / §6）/ 交接 / AGENTS 索引 → `git commit` → `git push` → `gh run watch` → 补 CI 数字（小 docs 提交）。

## 4. 踩坑（这次新踩的）

1. **特征快照别放字体度量尺寸**：`main_window` 快照首版把 `minW/maxW` 写进夹具 → 本地 185、CI 186（`setFixedWidth`/字体 meter 差 1px）→ CI 红。**修法**：序列化器不锁 `sizes`（minW/maxW/minH/maxH），只锁结构 / 文案 / 属性 / 对齐 / 布局；夹具重生成。
2. **ruff B009**：`getattr(mw, "MainWindowShellMixin")` 常量属性 → 改 `mw.MainWindowShellMixin.__name__` 断言；另 `docstring` 里一行过长触发 **E501**（>120）→ 手动换行。
3. **`AnnAssign` 常量**：`KIND_FILTERS: List[...] = ...` / `SORT_OPTS: ...` 是带注解的赋值，AST 取顶层名字时**不是 `ast.Assign`**——`top_names` 漏了它俩 → 重导出清单短 2 个（`quickfind.KIND_FILTERS` `AttributeError`）。取名字工具要同时处理 `Assign`（含 `Tuple` target）/ `AnnAssign`。
4. **`from __future__ import annotations` 下跨模块字符串注解**：`CompareWindow.__init__(app: "QuickFindWindow")` 搬到独立模块后 F821 → 改 `Any`；`_pil_to_qimage(image: "Image.Image")` 需要真的 `from PIL import Image`。
5. **`core.fsutil` 打桩**：`mock.patch.object(core.fsutil, ...)` 依赖 `core` 还有 `fsutil` 属性——输出层搬走后 `core` 不再 import `fsutil` → 测试改 `mock.patch.object(fsutil, ...)`。
6. **行号锚点**：`L(n)` 与 Python 0-based 索引差 1，多次断言差一行（`lines[258]` vs `lines[259]`）；写切块脚本先打印 `repr(lines[i])` 再写断言。
7. **Git Bash heredoc/引号**：`python -c "..."` 里再嵌单引号直接 `unexpected EOF`——把脚本写成文件再跑（本轮开始全程 `Write` 脚本文件）。
8. **CI 耗时波动**：本机全量 7.7 → 15.6 min（coverage 跑）；CI 约 11–17 min（跑完还要 2–3 分钟 `gh` 才刷到状态）；push 偶发 21s 超时重试即可。
9. **文档数字滞后**：`release-notes` / `handoff-late §2` 里的 518/423/2,920 是清史前数字（新基线并入了并行会话 6 提交，实测 530/441/3,243）——判断现状**以 `tools/debt_report.py` 实测为准**。

## 5. 不足 / 没做（留给下一步 / 下个 session）

- **未发版**：本 session 7 个代码提交都在 `master`，未打 tag、未动 `version.py`；`O:\release\` 的离线包仍是 **v0.12.0 基线 `7a4a7ed`** 的产物（不含本 session 改动）——要发布需另起版本（如 v0.12.1 / v0.13.0）→ version + matrix + tag + Release + 重打离线包。
- **≤2,000 长期目标** 未达：`ui_qt/quickfind.py` 2,477、`desens_extract.py` 2,462 仍 >2,000（Batch 20 候选）。
- **coverage 低分模块**没动（mineru_core 36% / detars_cli 33% / detars_bridge 52% / ocr_review 55% / redact_pdf 72% / main_window_tools 66%）——`--tighten` 本轮打完仍是 overall 80（floor(80.88)=80）；**P3/P4/P5 全部未动**。
- **真实卷宗走查**未跑（全为合成数据 + 自动测试）。
- 仓库根 `user_keep.txt`（明文、gitignored，1027B，10:22 生成）仍在，待确认删/迁。
- Batch 19 的 CI 曾红一次（快照 sizes / ruff B009），已修复并绿；`3f5f1c7` 的失败 run 仅作历史。
