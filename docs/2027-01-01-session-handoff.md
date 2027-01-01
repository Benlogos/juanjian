# 2027-01-01 晚间交接（下个 session 先读）

> ⚠️ 更晚的续作（Batch 20 · 第十刀：`ui_qt/quickfind.py` 2,477 → 184）见 **`docs/2027-01-01-session-handoff-late.md`**（先读它；本文的 §3 待办 1 已做，现状数字以它为准）。

- 时段：2027-01-01 傍晚收尾（本 session 14:03–19:12，见 `docs/2027-01-01-session-retrospective.md`）
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` = v0.12.0
- 一句话现状：**工程债 P2 ② 核心拆分收口 + UI 两刀完成**——`desensitize_core.py` 4,638 → **148 行（纯兼容门面）**；`ui_qt/quickfind.py` 3,544 → **2,477**；`ui_qt/main_window.py` 3,243 → **290**；**全仓最大文件 = `ui_qt/quickfind.py` 2,477（≤3,000 的 3 个月目标达成）**；**554 tests / coverage 80.88%（CI 80.86%）/ static 162 py / ruff 0 / ≥200 行函数 0 / except Exception 441**。
- 本 session 的开始时间点：`master = ad148c2`；结束 tip 见 `git log -1`（写本文档前为 `8165c08` 的 docs 提交；最后一个代码提交 `98674b7` 的 CI run `53127967404` 绿）。

> 阅读顺序：**本文** → `docs/2027-01-01-session-retrospective.md`（本 session 复盘/踩坑）→ `docs/2026-12-31-engineering-debt-roadmap.md`（§3 P2 行 + §6 Batch 13–19）→ `docs/2026-12-31-session-handoff-late.md`（早间/午间交接：隐私事故与口径）→ 各刀报告 `docs/2027-01-01-p2-large-file-split-*.md`。

---

## 1. 本 session 做了什么（`git log` 可按序看）

| 批次 | 提交 | 一句话 | 报告 |
|---|---|---|---|
| 隐私补漏 | `1d18ca1` | 核实并补 `_BLOCK_DIGESTS` 23 条摘要（第二刀户主姓名示例 9 人名；164→187）；工作树/`--history` 0 项；负样本 9/9 可拦 | `docs/2027-01-01-privacy-blacklist-backfill.md` |
| Batch 13 | `d30a9aa` | 验证/自检层 → `desens_verify.py`（277 行 / 9 名字）；core 3,730→3,481 | `…-desens-verify.md` |
| Batch 14 | `b0b2bbf` | 共享词表/姓名判定 → `desens_vocab.py`（228 行 / 17 名字）；`find_suspects` 并入 `desens_verify.py`（→398） | `…-desens-vocab-suspects.md` |
| Batch 15 | `1980b93` | 抽取层 → `desens_extract.py`（2,462 行 / 103 名字） | `…-desens-extract.md` |
| Batch 16 | `832c539` | 替换层 → `desens_replace.py`（548 行 / 14 名字） | `…-desens-replace.md` |
| Batch 17 | `fc23ae9` | 输出层 → `desens_output.py`（155 行 / 3 名字）；core 成**纯兼容门面**（无顶层 def/class） | `…-desens-output.md` |
| Batch 18 | `5fb554b` | `ui_qt/quickfind.py` → `quickfind_util.py`（277 / 35）+ `quickfind_view.py`（422 / 6）+ `quickfind_compare.py`（472 / 1）；本体 2,477 | `…-quickfind-ui.md` |
| Batch 19 | `3f5f1c7` + `98674b7`（CI 修复） | `ui_qt/main_window.py` 157 方法 → 三混入类 `main_window_shell.py`（1,051 / 41 + 常量）/ `main_window_tools.py`（963 / 51）/ `main_window_desens.py`（1,054 / 58）；本体 290 | `…-main-window.md` |

（每刀均含：切分方案 → 拆前**特征快照**（Qt 两刀）/ 依赖核对 → 逐字搬运 + 显式重导出（同一对象）→ 契约测试 → 子集 + 全量 `--coverage` → 报告 + roadmap / 交接 / AGENTS / 记忆 → commit / push / CI 绿。）

## 2. 当前代码结构速查

```
desensitize_core.py   148   纯兼容门面：7 个 desens_* 重导出块 + __main__ 自测（无顶层 def/class）
  ├─ desens_rules.py     546  规则表 / 校验 / 词表常量 / 表格列扫描
  ├─ desens_report.py    417  说明 / 映射表 + 阻断·范围口径
  ├─ desens_vocab.py     228  共享词表 / 姓名判定（17 名字）
  ├─ desens_verify.py    398  验证 / 自检（verify_residual + find_suspects + 手工清单 / _tolerant_re）
  ├─ desens_extract.py 2,462  抽取层（Entity + scan/通道 + extract_entities / assign_codes 等 103 名字）
  ├─ desens_replace.py   548  替换层（Result / _Desensitizer / desensitize / spans / 标注）
  └─ desens_output.py    155  输出层（run_file / _write_group_atomic / _same_text_file）

ui_qt/quickfind.py    2,477  QuickFindWindow + CLI（build_parser / run_app / main）+ 42 重导出
  ├─ quickfind_util.py   277  常量（19）+ 纯函数（16：snippet_segments / fmt_progress / …）
  ├─ quickfind_view.py   422  ClickableFrame / ResultItem / ReadingTextEdit / CompareTextEdit / PageView / render_reading
  └─ quickfind_compare.py 472 CompareWindow

ui_qt/main_window.py  290    MainWindow（__init__ + 6 状态方法）+ run_app + 重导出
  ├─ main_window_shell.py 1,051  41 方法（构建 UI / 事件 / 导航 / 命令面板 / 其他窗口）+ VIEW_TITLES/LEVEL_ITEMS/TAG_COLORS
  ├─ main_window_tools.py   963  51 方法（工具窗启动 / 拖放 / 解析 / 引擎 / 轮询 / 关闭托盘）
  └─ main_window_desens.py 1,054 58 方法（脱敏页 / 规则 / 模型辅助 / 预览 / 刷新）
```

依赖全部单向、无环；旧名字 `core.X` / `quickfind.X` / `main_window.X` 全部同对象重导出。`run_app`/`main` 等入口不变。

**文件 Top 10（debt_report）**：`ui_qt/quickfind.py` 2,477 → `desens_extract.py` 2,462 → `quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,244 → `ui_qt/dialogs.py` 1,102 → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051。

**覆盖率（本地 `--coverage`）**：整体 **80.88%**；高的：`desens_report` 99% / `desens_replace` 96% / `quickfind_view` 92% / `quickfind_util` 90% / `desens_output` 90% / `desens_verify` 88% / `main_window.py` 88% / `ui_qt/quickfind` 83% / `desens_vocab` 82% / `desens_extract` 81%；中低：`desens_rules` 75% / `main_window_shell` 75% / `main_window_desens` 77% / `main_window_tools` 66% / `redact_pdf` 72% / `ocr_review` 55% / `detars_bridge` 52% / `mineru_core` 36% / `detars_cli` 33%。`desensitize_core` 42%（纯门面）。

## 3. 待办（按优先级）

0. **先确认收尾 CI**：写本文前 tip 的 docs-only 提交（`8165c08`）的 CI 可能刚跑完/在跑——`gh run list --limit 2` 看一眼；若红只可能是 static（docs 不动代码）。上文代码提交 `98674b7` 的 run `53127967404` 已 **success**（554 tests / 80.86% / 279 文件 0 项）。
1. **Batch 20（可选，≤2,000 长期目标）**——两选一：
   - `ui_qt/quickfind.py` 2,477：再拆 `QuickFindWindow`（117 方法；比 Batch 18 难：类内方法拆混入类，可参考 Batch 19 的 `ui_qt/main_window.py` 做法：先 AST 分组 → 特征快照 → 混入/拆分 → 契约）；
   - `desens_extract.py` 2,462：二次拆（scan 层 / 抽取通道；`quickfind.py` 1,957 / `ocr_review` 1,875 已 <2,000）。
2. **coverage 低分模块提升 + `--tighten`**：`mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55% / `redact_pdf` 72% / `main_window_tools` 66% / `main_window_shell` 75% / `main_window_desens` 77%；有提升跑 `python tools/coverage_gate.py --tighten`（只升不降）。
3. **P3 健壮性**：`except Exception` **441** 分类（边界兜底 / 真吞异常 / 预期失败；先 `ui_qt` 前 ~150 条）。
4. **P4 性能**：`tools/perf_bench.py`（启动 / 解析 / 检索 / 脱敏吞吐 / 内存）+ 测试时长（本轮全量 7.7–15.6 min 波动；CI 11–17 min）。
5. **P5 合规/依赖**：法务确认（62 个未加载 Qt DLL、LGPL 要约至 2029-12-30、MinerU 条款）；依赖升级演练（一次一组件 + hashed lock + matrix + licenses 重生成）。
6. **真实卷宗走查**（主窗 + 三工具窗；本轮全是合成数据 + 自动测试）。
7. **杂项**：
   - 仓库根 `user_keep.txt`（明文 1027B、gitignored、10:22 生成）还在——待确认清掉（`release_check --profile repo` 会报 1 项 FAIL）。
   - `docs/2026-12-31-v0.12.0-release-notes.md` / `docs/2026-12-31-session-handoff-late.md §2` 里的 518/423/2,920 是清史前数字；现状以 `tools/debt_report.py` 实测为准（554 / 441 / 最大文件 2,477）。
   - **未发版**：本 session 改动全在 `master`、未打 tag、未改 version.py；`O:\release\` 的离线包仍是 v0.12.0 基线 `7a4a7ed` 的（不含本 session 改动）。要发布需另起版本号（如 v0.12.1 / v0.13.0）：version.py + `make_release_matrix.py` → 全量验证 → release notes + 交接 → tag + GitHub Release → 重打离线包（参考 `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md` 流程：`git archive` 白名单 + 便携 Python 3.11.15 + 双门禁 + 7z + 解压复验）。
   - 离线包 >2GB 传不上 GitHub Release 附件（放 `O:\release\` + `.sha256` + manifest）。

## 4. 关键口径 / 踩坑（别改回去）

- **隐私**：真实名称连注释 / docstring / docs / 测试夹具都不许出现（示例用「某某 / 例X / 示例」）。CI static 跑 `check_sensitive_content.py --history`（worktree + 提交信息 + 全历史）。新增合成 PII 样例若被拦 → 加 `_ALLOW_*` 白名单。黑名单只存 SHA-256 前 16 位摘要。**门禁补漏教训**：只改注释占位还不够，要同步把实体摘要补进 `_BLOCK_DIGESTS`（本轮补了 23 条到 187）。
- **拆分铁律**：先 AST 依赖分析定方案 → （Qt 类/大文件）先写**特征快照** → 逐字搬运（脚本断言首末行）→ 父模块顶部**显式重导出**（`X as X`、`# noqa: F401`、同一对象）→ 契约测试（同对象 / import 白名单 / 父模块自有定义守门）→ 子集 + 全量 + debt_report → 报告 + roadmap + 交接 + AGENTS。
- **Qt 特征快照**：**别锁** `minW/maxW/minH/maxH`（`setFixedWidth` / 字体度量跨机器差 1px：本地 185 CI 186）→ 只锁结构 / 文案 / 动态属性 / 对齐 / 布局 / QSplitter / QScrollArea 等；夹具生成：`python tests/test_<x>.py --write`。
- **混入类拆大类前提**：全类只有 `__init__` 一处 `super()`、无 Signal / 类级属性；`class MainWindow(ShellMixin, ToolsMixin, DesensMixin, QtWidgets.QMainWindow)`；契约锁方法数快照 + MRO。
- **打桩面**：`mock.patch("模块.名字")` 是 **name-rebind**，函数搬走后必须改到函数所在模块（本轮：`ui_qt.main_window_desens.RuleEditorDialog`、`desens_verify.RULES`、`fsutil.replace_with_retry` 等）；`patch.object(模块.类, "方法")` / `patch("模块.QtWidgets.X")` 是改类/模块对象属性，通常不用改（前提：模块还 import 着 `QtWidgets` 等名）。
- **AST 类小坑**：取顶层名字要处理 `Assign`（含 Tuple target）**和 `AnnAssign`**（`KIND_FILTERS` / `SORT_OPTS` 带注解）；`from __future__ import annotations` 下跨模块字符串注解（`"QuickFindWindow"` / `"Image.Image"`）在独立模块会 F821（改 `Any` 或补 import）；ruff 规则 `B009`（`getattr(x, "常量")`）、`E501`（docstring 长行）都得注意。
- **环境**：便携 Python = `O:\mineru\env\Scripts\python.exe`（没有 `env\python.exe`）；dev 工具（ruff / coverage）不在 `env`：`env\Scripts\python.exe -m pip install --quiet --target F:/tmp/workbuddy/<task>/site -i https://pypi.tuna.tsinghua.edu.cn/simple ruff==0.17.8 coverage==7.18.1`，再 `PYTHONPATH=<site>` 跑 `python -m ruff check .` / `test_runner.py --coverage`。
- **临时文件**：`F:/tmp/workbuddy/<task>/`，用完清；`python -c "..."` 里嵌引号在 Git Bash 易挂——脚本写文件再跑。
- **CI**：Windows runner、英文 locale / **cp1252 stdout**（打印中文前 `reconfigure(encoding="utf-8")`）、约 1024×768；ResourceWarning 零门禁；`ci.yml` step name 别带未加引号的「: 」；push 后 `gh run watch <id> --exit-status`（约 11–17 分钟）；`git push` 偶发超时重试即可。
- **文档编号**：`docs/2027-01-01-p2-large-file-split-*.md`（verify → vocab-suspects → extract → replace → output → quickfind-ui → main-window）是逐刀记录；roadmap §3 / §6 是总账。
- 旧 Tk 已删、`main.py` 唯一 Qt 入口；`user_keep.txt` 默认明文 + `encrypt_user_keep` 开关；脱敏闸门三态；导出仅 `verified`；这些老口径见 `docs/2026-12-31-session-handoff-late.md §5`。

## 5. 常用命令（仓库根）

```powershell
.\env\Scripts\python.exe tools\debt_report.py                    # 债务仪表（现状优先看这个）
.\env\Scripts\python.exe tools\test_runner.py tests.test_xxx     # 子集（unittest 模块名）
.\env\Scripts\python.exe tools\test_runner.py                    # 全量 554 tests（~8–15 min）
# coverage / ruff：先装到 F:/tmp/workbuddy/<task>/site，再设 PYTHONPATH 跑
.\env\Scripts\python.exe tools\static_checks.py                  # 162 py
.\env\Scripts\python.exe tools\check_sensitive_content.py --history
.\env\Scripts\python.exe tools\coverage_gate.py --show
.\env\Scripts\python.exe tools\qt_smoke.py                       # 37/37
.\env\Scripts\python.exe selfcheck.py                            # 48/48
python tests\test_qt_quickfind_split_characterization.py         # 打印快照（--write 重生成夹具）
python tests\test_qt_main_window_split_characterization.py --write
gh run list --limit 3 ; gh run watch <id> --exit-status
```

## 6. 相关文档索引

- 复盘：`docs/2027-01-01-session-retrospective.md`（本 session 交付表 / 数字轨迹 / 可复用做法 / 踩坑 / 不足）
- 路线图：`docs/2026-12-31-engineering-debt-roadmap.md`（§3 P2、§4 看板、§6 Batch 13–19）
- 早间/午间交接（隐私事故、离线包、口径）：`docs/2026-12-31-session-handoff-late.md`
- 各刀报告：`docs/2027-01-01-p2-large-file-split-desens-{verify,vocab-suspects,extract,replace,output}.md`、`…-quickfind-ui.md`、`…-main-window.md`
- 隐私：`docs/2027-01-01-privacy-blacklist-backfill.md`、`docs/2027-01-01-privacy-incident-retrospective.md`
- 发布/离线包：`docs/2026-12-31-v0.12.0-release-notes.md`、`docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`
- 特征快照夹具：`tests/fixtures/quickfind_split_snapshot.json`（≈15KB）、`tests/fixtures/main_window_split_snapshot.json`（≈88KB）、`tests/fixtures/quickfind_build_main_snapshot.json`
