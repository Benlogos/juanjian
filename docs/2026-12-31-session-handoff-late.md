# 2026-12-31 深夜交接（v0.12.0 发布 + 隐私事故重建 Private + 工程债 P0/P1/P2 全清）

> **2027-01-01 19:xx 后续交接**：14:00–19:10 session（隐私黑名单补漏 + 工程债 Batch 13–19：core 拆分收口、ui_qt/quickfind.py 与 ui_qt/main_window.py 两刀）见 **`docs/2027-01-01-session-handoff.md`**（新 session 先读它）；本文保留为早间/午间交接与口径（隐私事故 / 离线包 / 环境）。

> **2027-01-01 11:xx 更新（最新，先看这条）**：第三轮清理完成——① 复核残留全部占位化、灰区“真实语料统计指纹”清理、门禁扩到 164 条摘要 + 带标签 15 位注册号规则；② 仓库历史**再次重建为单一干净基线提交**（tag **`v0.12.0`**，提交身份统一为 `Benlogos`），旧 hash（`4f99e8f`/`2f45f1e`/`6e6113b` 及更早）全部作废；③ GitHub Release 同步；④ 离线包/发布目录已于 13:xx 按新基线重打并全项复验通过（31,642 文件 / 3,622,683,741 字节；7z 2,598,602,943 字节、SHA-256 `6058ffb6…6c17`），旧 tag 版已删除；⑤ 仓库已恢复 **Public**。详见 `docs/2027-01-01-clean-history-rebuild.md` 与 `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`。
>
> 给新 session 接手。**先读本文，再读任务书 + `docs/2027-01-01-privacy-incident-retrospective.md` + `docs/2026-12-31-engineering-debt-roadmap.md`**（偿债框架 + 基线 + 看板）与 `docs/2026-12-31-v0.12.0-release-notes.md`。
> 一句话现状：仓库 `<仓库目录>`（Private `https://github.com/Benlogos/juanjian`），`master == origin`（tag **`v0.12.0`** → 新基线提交，hash 见 `git log -1` 与重建记录）；`version.py` = **v0.12.0**；**518 tests / coverage 80.67% / ≥200 行函数 0 / mypy 15 模块 / ruff E·W·B·F / 隐私门禁 0 项**；CI 双绿；离线包已按新基线重打；仓库 Public。

---

## 0. 今天最重要的一件事：隐私事故 → 删库重建 Private

- **事故**：旧历史里大量代码注释 / docstring / 文档 / 测试夹带有**真实案件当事人、机构、案号等**信息（历史提交与已分发版本均含）。
- **处置**（由维护者在并行会话完成，本会话知情并配合）：
  1. 仓库删除重建为 **Private**，旧 GitHub 仓库 / Release / tag 全部撤除；**已分发版本全部追回**；
  2. 新历史从 `650ee35 初始化基线（历史已重建）` 重新开始（**旧提交 hash 全部作废**；P2 前四批成果在新基线内）；
  3. 新增隐私门禁 `tools/check_sensitive_content.py`（CI static 跑 `--history`，扫 worktree + HEAD 提交信息 + 全历史 patch）；
  4. 占位名全部改「例一~例九 / 例甲~例癸 / 例十牌…」并天眼查抽检 0 命中；文档路径 / 个人称呼 / 本机路径占位化；
  5. 清理后相关提交：`67d780b`（门禁增强）、`3e934bc`（占位名改例X体系）、`bc5d111`（test_quickfind 同步）、`42917a9`（门禁白名单补合成样例）、`7e1c2bc`（文档占位化）。
  6. **2027-01-01 再清理**：为彻底清除旧历史里仍可能残留的内容，仓库历史**再次重建为极简 3 提交**（`4f99e8f` 基线 → `2f45f1e` tag `v0.12.0` → `6e6113b` 复盘报告），tag / GitHub Release 同步重建；黑名单摘要扩到 151 条、`check_sensitive_content --history` 全绿（244 文件 0 项）。完整复盘见 `docs/2027-01-01-privacy-incident-retrospective.md`（全泛化表述）。
- **口径**：**真实案件 / 当事人 / 机构名称连注释、docstring、docs、测试夹具都不许出现**；示例一律用「示例 / 某某 / 例X」。新增合成 PII 样例（邮箱 / 案号 / 手机 / 证件 / 银行卡）若被门禁拦下 → 同步加 `tools/check_sensitive_content.py` 的 `_ALLOW_*` 白名单。
- **已补（2027-01-01 下午）**：第二刀拆 `desens_rules.py` 时发现 `desensitize_core` 注释里残留约 10 个历史真实户主姓名（当时 `_BLOCK_DIGESTS` 未覆盖）——先随搬迁改为泛指 + 2027-01-01 清史；2027-01-01 下午再核实"黑名单确未补"后补入 **23 条摘要**（9 个姓名，仅 hex 无明文），`_BLOCK_DIGESTS` **164 → 187**，工作树 / `--history` 0 项，详见 `docs/2027-01-01-privacy-blacklist-backfill.md`。`<发布目录>` 的离线包已按新基线重打（§6）。

---

## 1. 今日交付总览（2026-12-31 全天）

### 1.1 上午 ~ 傍晚（重建前，历史已作废，成果均在基线内）

- **v0.11.2 / v0.11.3 发布**（旧 tag 已随重建撤除）：DeTars 透明加密 / user_keep 可选加密、工具窗公共基类、旧 Tk 退役第一/二阶段（删旧 Tk 源码 10 + 纯 Tk 测试 11，界面唯一栈 Qt）
- **工程债框架**：`docs/2026-12-31-engineering-debt-roadmap.md` + `tools/debt_report.py`；P0 coverage 入 CI；P1 mypy 15 模块 + coverage 棘轮 + ruff E·W·B·F
- **P2 ① 前 5 批**：`extract_entities`(426→37)、`scan_plan`(254→29)、`build_qss`(241→17)、`build_report`(221→30)、`_build_main`(211→17)
- 复盘与交接：`docs/2026-12-31-session-retrospective.md`、`…-handoff-night.md`（回滚参考价值：记录旧基线）

### 1.2 傍晚 ~ 深夜（重建后新历史；以下 hash 是 2027-01-01 二次清史前的旧历史，已作废，仅作脉络参考）

| 主题 | 提交 | 报告 |
|---|---|---|
| P2 第五批拆 `ui_qt/quickfind._build_main`（211→17 行；左/中/右三栏 77/70/50） | `56fe545`、`db5da39` | `docs/2026-12-31-p2-quickfind-build-main-split.md` |
| P2 第六批拆 `ui_qt/dialogs.RuleEditorDialog.__init__`（210→31 行；`_build_ui` + 6 分区 + footer；代码随 `bc5d111` 落库） | `bc5d111`、`beb844f`、`3b60251` | `docs/2026-12-31-p2-rule-editor-dialog-split.md` |
| P2 第七批拆 `desensitize_core.desensitize`（207→48 行；`_Desensitizer` 9 阶段；**≥200 行函数 1→0 清零**） | `d19a8d9`、`b97cd1d`、`889d193` | `docs/2026-12-31-p2-desensitize-split.md` |
| 隐私门禁白名单补新合成样例 + 文档占位化 | `42917a9`、`7e1c2bc` | — |
| **P2 ② 第一刀**：输出层拆 `desens_report.py`（417 行 / 248 stmts；core 4,638→4,249；单向依赖 + 重导出 13 名字） | `2b9e19f`、`1d86c9b`、`b662e1f` | `docs/2026-12-31-p2-large-file-split-desens-report.md` |
| **P2 ② 第二刀**：规则层拆 `desens_rules.py`（546 行 / 160 stmts；core 4,249→**3,731**；重导出 28 名字；顺带清理注释残留真实户主名） | `e1cde03`、`7307029`、`de2f953` | `docs/2026-12-31-p2-large-file-split-desens-rules.md` |
| **速查入库 UI 卡死 + 小窗弹跳修复**（并行会话收尾，本会话核验并提交）：`_clear_layout` 先 hide、`_drain_queue` 一轮只刷一次、`sha256_file` 记忆化、`ocr_review` 同类清理；回归 +6 | `9d327b1` | `docs/2026-12-31-quickfind-ingest-ui-storm-fix.md` |
| **v0.12.0 发版**：version.py → v0.12.0、release_matrix 重生成、发布说明、本交接、tag + GitHub Release | 见 tag `v0.12.0` | `docs/2026-12-31-v0.12.0-release-notes.md`、本文件 |

- 7 批大函数拆分 + 2 刀模块拆分的**共同做法**：先写特征快照（拆前在原实现上跑通）→ 拆 → 原实现备份 vs 拆分后 vs 快照逐字相等 → 全量回归 + CI。特征测试与夹具：`test_extract_entities_characterization.py`、`test_redact_scan_plan_characterization.py`、`test_theme_qss_characterization.py`、`test_build_report_characterization.py`(+`fixtures/build_report_snapshot.json`)、`test_qt_quickfind_build_characterization.py`(+fixture)、`test_qt_dialogs_rule_editor_characterization.py`(+fixture)、`test_desens_orchestration_characterization.py`(+fixture)、`test_desens_report_module.py`、`test_desens_rules_module.py`。
- 模块结构现状（脱敏核心）：`desensitize_core.py` 3,731 行（规则映射/抽取/替换/自检/`run_file`）+ `desens_rules.py` 546 行（规则层，只 import datetime/re）+ `desens_report.py` 417 行（输出层，只 import datetime）；core 顶部显式重导出两模块名字（同一对象）。

---

## 2. 当前验证基线（v0.12.0，2026-12-31 发版前实测）

| 项 | 结果 |
|---|---|
| `tools/test_runner.py --coverage`（`env\Scripts\python.exe`，3.11.9） | **518 tests OK**，ResourceWarning **0**（385.5s ≈ 6.4m） |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.67%** ≥ 80；quickfind 89.94 / entity_resolution 92.15 / review_export 88.55 / secure_store 90.45 |
| `tools/static_checks.py` | **142 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `mypy` | **15 模块** 0 错（`juanjian_app.*` 严格） |
| `tools/release_check.py --profile repo` / `make_release_matrix.py --check` / `make_hashed_locks.py --check` | 通过 / 一致 / 通过（env 121 包、pii-env 23 包） |
| `tools/check_sensitive_content.py --history` | 通过（242 文件，0 项） |
| `tools/qt_smoke.py` / `selfcheck.py` | **37/37** / **48/48** |
| `tools/debt_report.py` | 生产 **84 文件 37,294 行**；tests **57 文件 15,821 行**（518 测试函数）；**≥200 行函数 0**、≥100 行 **21**；最大文件 `desensitize_core.py` 3,731 / `ui_qt/quickfind.py` 3,544 / `ui_qt/main_window.py` 2,920 / `quickfind.py` 1,957；`except Exception` **423**（bare 0） |
| 覆盖率低分模块 | mineru_core 36%、detars_cli 33%、detars_bridge 52%、ocr_review 55%、redact_pdf 72%、main_window 74%；desensitize_core 83%、desens_rules 75%、desens_report 99% |
| CI（master / tag `v0.12.0`） | 见 §6 发布补记 |

---

## 3. 路线图状态（`docs/2026-12-31-engineering-debt-roadmap.md`）

| 期 | 状态 |
|---|---|
| **P0** 基座 | ✅ coverage 入 CI + `debt_report.py` |
| **P1** 门禁纵深 | ✅ mypy 15 严格 / coverage 棘轮（thresholds：overall 80 + 4 模块）/ ruff E·W·B·F |
| **P2 ①** 大函数 | ✅ **≥200 行 7 → 0**（7 批）；≥100 行剩 **21** 个（最大 `mineru_core.parse_file` 186） |
| **P2 ②** 大文件拆模块 | ✅ **九刀**：core 七刀收口（→148 纯门面）+ 第八刀 `ui_qt/quickfind.py` 3,544→**2,477**（拆 util/view/compare）+ **第九刀 `ui_qt/main_window.py` 3,243→290**（三混入类 shell 1,051 / tools 963 / desens 1,054 + 特征快照）；**最大文件 = quickfind 2,477（≤3,000 达成）** |
| **P3** 健壮性 | ⏳ `except Exception` 423 条分类（先 `ui_qt`：quickfind 56 / main_window 44 / ocr_review 27…）、错误日志 |
| **P4** 性能 | ⏳ `tools/perf_bench.py` + 测试时长治理（全量 ~6.4min / CI ~13min） |
| **P5** 合规/依赖 | ⏳ 法务确认（62 未加载 Qt DLL / LGPL / MinerU 条款）、依赖升级演练、离线包重建 |

---

## 4. 待办（按优先级）

1. **【维护者 2027-01-01 指示 · 第一优先】重建 v0.12.0 离线安装包 / 发布目录（隐私安全第一）**——完整任务书：**`docs/2027-01-01-next-session-task-offline-package-rebuild.md`**（开工前先读）。要点：
   - **只从干净树构建**：`git -c core.autocrlf=false archive v0.12.0` 解到 stage；**不许**用工作区（当前有并行会话未提交改动）/ 旧发布目录 / 隔离目录；**不许**把并行改动带进 v0.12.0（要收就走新版本号，别动已发 tag）。
   - **零本机数据**：`home` 只留 `models/`（`home/config.yaml` 含 `doclib.auth.token` + 本机路径，绝不入包）；不带 `output/eval/_backup/_rt/blobs/doclib.db/logs/状态/操作记录/导出/脱敏产物/待复核导出/user_keep.txt/索引.sqlite`；不带 `.git`、`__pycache__`、`*.pyc`、`.coverage*`、`.pytest_cache/.mypy_cache/.ruff_cache`、`desktop.ini`、`_安装备份_*`。
   - **可移植 env**：env / pii-env 必须用**便携 Python 3.11.15** 按 `requirements-*.lock.txt` 重装（+ PySide6-Essentials 6.12.1 / shiboken6 6.12.1）；**不能拷开发机 3.11.9 venv**（`pyvenv.cfg` 写死本机路径）。来源/网络先确认，拿不到如实交接卡点。
   - **构建后对“包本身”过双门禁**：`release_check --profile package --target` + `check_sensitive_content --root`（注意 `--root` 跳过 `env/pii-env/models/home`，这些要单独核）+ 包内 `.md/.txt/.json` 复扫 + `7z t` + 解压副本复验；manifest/sha256/文档不写本机路径用户名。
   - **产物**：`<发布目录>\JuanJian-v0.12.0\`、`卷见-v0.12.0-离线安装包.7z` + `.sha256`、`v0.12.0-release-manifest.json`；`<发布目录>` 目前为空，旧包已追回不可复用；结束清 `_stage_*`/`_verify_*`。
2. **P2 ② 第三～九刀 ✅ 已办（2027-01-01 下午）**：core 七刀（`desens_verify`/`desens_vocab`/`desens_extract`/`desens_replace`/`desens_output`；core → 148 纯门面）；`ui_qt/quickfind.py` 3,544 → 2,477（`quickfind_util/view/compare`）；`ui_qt/main_window.py` 3,243 → **290**（`main_window_shell` / `_tools` / `_desens` 三混入类 + 特征快照 `main_window_split_snapshot.json`）。报告 `docs/2027-01-01-p2-large-file-split-*.md`。**≤3,000 达成**（最大 `ui_qt/quickfind.py` 2,477）。**下一刀（Batch 20，可选）**：
   - ≤2,000 长期目标：`ui_qt/quickfind.py`（2,477，再拆 `QuickFindWindow`）或 `desens_extract.py`（2,462，二次拆 scan 层 / 抽取通道）；
   - coverage 低分模块（`mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55%）+ `--tighten`；P3 `except Exception` 441 分类；
   - 目标：最大文件 ≤3,000（3 月，✅）/ ≤2,000（6–12 月）。
3. **隐私门禁黑名单补漏** ✅ 已办（2027-01-01 下午：9 个历史真实户主姓名示例 → 23 条摘要，`_BLOCK_DIGESTS` 164→187，`docs/2027-01-01-privacy-blacklist-backfill.md`）；保持 `--history` 0 项；新增合成 PII 样例时同步 `_ALLOW_*`。
4. **coverage 提升 + `--tighten`**：低分模块 `mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55% / `redact_pdf` 72% / `main_window` 74%；有提升跑 `python tools/coverage_gate.py --tighten`（只升不降）。
5. **P3**：`except Exception` 423 分类（边界兜底 / 真吞异常 / 预期失败），先 `ui_qt` 前 ~150 条；**P4**：`perf_bench` + 测试时长；**P5**：法务结论、依赖升级演练。
6. 真实卷宗走查（主窗 + 三工具窗真实任务）建议维护者亲自再跑一遍（本会话仅合成数据 + 自动测试）。
7. `<发布目录>` 目前为空；重建离线包（第 1 项）完成后确认只剩：发布目录 + 7z + `.sha256` + manifest，`_stage_*`/`_verify_*` 已清。

---

## 5. 关键口径 / 铁律 / 踩坑（别改回去）

1. **仓库是 Private、历史已重建（2027-01-01 11:xx 第三次清理：单一基线提交）**：tag `v0.12.0` → 新基线（提交身份 `Benlogos`，见 `docs/2027-01-01-clean-history-rebuild.md`）；**此前所有 hash（`4f99e8f`/`2f45f1e`/`6e6113b`/`e3186ee` 等）与旧 tag 全部作废**；不要尝试找旧历史/旧发布目录/quarantine 当基线。
2. **隐私**：真实名称连注释/docstring/docs/测试夹具都不许出现（示例：「某某 / 例一~例九 / 例甲~例癸」）；CI static 跑 `python tools/check_sensitive_content.py --history`（全历史 + 提交信息 + worktree）；新合成 PII 样例被拦 → 加 `_ALLOW_ID/_PHONE/_EMAIL/_CARD/_CASENO`；提交信息也会被扫。
3. **环境**：便携 Python 是 `<仓库目录>\env\Scripts\python.exe`（**没有** `env\python.exe`；`pii-env` 同）。dev 工具（ruff / mypy / coverage）不在 `env`：`pip install --quiet --target F:/tmp/<任务>/site ruff coverage` 后 `PYTHONPATH=...` 跑；用 `pyproject` 固定版本（ruff 0.17.8 / coverage 7.18.1）。
4. **CI**：Windows runner 英文 locale / **cp1252 stdout**（打中文前先 `reconfigure(encoding="utf-8")`）；约 1024×768；ResourceWarning 零门禁；**ci.yml step name 别带未加引号的「: 」**；coverage 跑 `tools/test_runner.py --coverage`（omit 7 个入口脚本 + `*/pyscript`、`*/signature_bootstrap.py`、`*/shibokensupport/*` 是虚拟源别删）；棘轮 `tools/coverage_gate.py`；push 后在 `gh run list` 看 run，`gh run view <id> --log | grep coverage_gate` 取数。
5. **并行会话**：会直接在同一工作区改文件并提交。**每次 commit 前先 `git status`/`git log -1`；只 `git add` 自己的文件**；自己的改动**做完立刻 commit**（曾发生未提交改动被并行会话提交一并扫入 `bc5d111`）；不要 reset/覆盖他人改动；并行会话在改 quickfind 系文件时避开这些文件。
6. **P2 拆分做法**：先特征测试/快照（原实现生成）→ 拆 → 直接对照「原实现备份 vs 拆分后 vs 快照」逐字相等 → 全量回归 → 报告 + 路线图 + AGENTS 索引 + 本类交接。模块拆分**单向依赖**（子模块不 import core，只 import stdlib），core 顶部 `from X import (... as ...)` 显式重导出一批名字（`# noqa: F401`，`X is` 同一对象），契约测试锁「重导出同一性 + 单向 import」。`staticmethod`/typing：`desensitize_core` 无 typing 导入，新方法不加注解。
7. **Git Bash 坑**：中文/引号 **heredoc**（`cat <<'EOF'`）易 `unexpected EOF` → 提交信息/多行脚本一律用 Write 写临时文件再 `git commit -F`；临时脚本别用标准库同名（`inspect.py` 会遮蔽标准库）。
8. **GitHub 连接偶发 reset/timeout**：push 失败就 `git ls-remote` 探活后重试；`gh run watch` 可在后台等，`TaskStop` 用于卡住的 push（>3 分钟）。
9. **发版口径（本次）**：`version.py` 单一来源 + `python tools/make_release_matrix.py`（重生成 `release_matrix.json`）→ 全量验证（见 §2 表）→ 发布说明 + 交接 → commit → 轻量注释 tag **annotated** `git tag -a v0.12.0 -m ...` → push master + tag → `gh release create v0.12.0 --title ... --notes-file docs/...` → CI 补记。**离线包本版未重建**（旧基线目录已清空）→ **下一 session 第一任务重建**，见任务书 `docs/2027-01-01-next-session-task-offline-package-rebuild.md`（只从干净树；包本身过 `release_check --profile package` + `check_sensitive_content --root` + 解压复验；manifest 不写本机路径）。
10. **临时文件**：`F:/tmp/workbuddy/<任务>`，用完清（C 盘紧张）；交付文档进仓库 `docs/`。
11. **工程债仪表**：`python tools/debt_report.py`（`--json`/`--top`）；度量口径见 `tools/debt_report.py`。

---

## 6. v0.12.0 发布收口记录（2027-01-01 二次清史后）

- 升版：`version.py` `v0.11.3` → **`v0.12.0`**；`release_matrix.json` 重新生成（仅版本号变化，env 121 / pii-env 23 未变）。
- **历史（2027-01-01 11:xx 第三次清理后：单一基线提交）**：新基线 `release: 卷见 v0.12.0 代码基线（隐私与语料指纹清理后的干净历史）`（**tag `v0.12.0`**，annotated；提交身份 `Benlogos`）；其后仅有文档记录提交（tip 以 `git log -1` 为准）。旧历史（`4f99e8f`/`2f45f1e`/`6e6113b` 等）全部作废。
- GitHub Release：`https://github.com/Benlogos/juanjian/releases/tag/v0.12.0`（Private；说明用清洗后的 `docs/2026-12-31-v0.12.0-release-notes.md` 重建；未上传附件）。
- 离线安装包 / 发布目录：已按新基线重打（2027-01-01 13:xx；旧 tag 版已删除，详见 `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`）。
- 验证基线（清史后不变）：518 tests OK / ResourceWarning 0；coverage 80.67% ≥ 80（4 模块达标）；static 142 py / 0；ruff 0；release_check repo 通过；matrix / locks 通过；`check_sensitive_content --history` 244 文件 0 项；qt_smoke 37/37；selfcheck 48/48。
- 复盘报告：`docs/2027-01-01-privacy-incident-retrospective.md`（全泛化表述，含根因/教训/遗留事项——§六.1 即离线包重建）。
- 发版后：工作区当时干净；之后并行会话又开始改 `juanjian_app/config.py`、`ui_qt/dialogs.py`、`ui_qt/main_window.py` 等（2027-01-01 早晨未提交，非本交接内容，构建离线包**不要带入**）。

---

## 7. 阅读顺序

1. 本文
2. `docs/2026-12-31-v0.12.0-release-notes.md`（本版内容 + 验证快照 + 边界）
3. `docs/2026-12-31-engineering-debt-roadmap.md`（基线、看板、P0–P5、Batch 0–12）
4. 模块拆分报告：`p2-large-file-split-desens-report.md` → `…-desens-rules.md`；大函数 7 批：`p2-extract-entities-split.md` → `p2-scan-plan-split.md` → `p2-theme-build-qss-split.md` → `p2-build-report-split.md` → `p2-quickfind-build-main-split.md` → `p2-rule-editor-dialog-split.md` → `p2-desensitize-split.md`
5. 速查修复：`docs/2026-12-31-quickfind-ingest-ui-storm-fix.md`
6. 历史背景（重建前）：`…-session-retrospective.md`、`…-session-handoff-night.md`、`…-code-review-2-special-report.md`

---

## 8. 常用命令（仓库根 `<仓库目录>`）

```powershell
.\env\Scripts\python.exe tools\test_runner.py              # 全量 518 tests（~6.4 min，ResourceWarning 0）
.\env\Scripts\python.exe tools\test_runner.py --coverage   # + .coverage（需 coverage：F:/tmp/<任务>/site）
.\env\Scripts\python.exe tools\coverage_gate.py --show     # 覆盖率棘轮门禁（overall 80 + 4 模块）
.\env\Scripts\python.exe tools\coverage_gate.py --tighten  # 覆盖率提升后上调阈值（只升不降）
.\env\Scripts\python.exe tools\static_checks.py            # 142 py / 0
.\env\Scripts\python.exe tools\debt_report.py [--json]     # 债务仪表
.\env\Scripts\python.exe tools\check_sensitive_content.py --history   # 隐私门禁（242 文件 0 项）
.\env\Scripts\python.exe tools\qt_smoke.py                 # 37/37
.\env\Scripts\python.exe selfcheck.py                      # 48/48
.\env\Scripts\python.exe tools\release_check.py --profile repo
.\env\Scripts\python.exe tools\make_release_matrix.py --check
.\env\Scripts\python.exe tools\make_hashed_locks.py --check
```

- 仓库 `<仓库目录>`；临时目录 `<临时目录>\<任务>`（用完清）；tag 在私有仓库 `https://github.com/Benlogos/juanjian`。
