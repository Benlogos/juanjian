# 2026-12-31 session 复盘（v0.11.2/v0.11.3 发布 → 旧 Tk 退场 → 工程债框架与 P0/P1/P2 首战）

- 时间带：约 11:00 – 16:40（承接 10:40 上午交接 `docs/2026-12-31-session-handoff.md`）
- 起点：`master` 在 `37f38bf`（上午交接），之后并行会话补了 Lucide 图标 `85a3487`；未 push 共 8 个提交，version 仍 v0.11.1
- 终点：`master == origin == 409f22f`；共 **20 个新提交**（含并行会话的图标 2 个），**2 个发布**（v0.11.2 / v0.11.3），**9 份文档**，测试 664 → 501（先删 Tk 180 条再补 17 条）
- 主线：把「跟着交接清单跑」和「工程债偿债框架」两件事一起做完：发两个版 → 旧 Tk 彻底删除 → 搭偿债框架 → 把 P0/P1 全部还掉 → 开了 P2 第一刀

---

## 1. 交付总览（按时间顺序）

| 阶段 | 提交 | 内容 | 当时验证 |
|---|---|---|---|
| v0.11.2 发布 | `2358806` | 升版 + 发布说明 + 矩阵 + README/AGENTS；9 提交 push + tag + Release；发布目录 `JuanJian-v0.11.2`（705 跟踪文件 0 mismatch）+ 离线包 2,753,407,229 B + manifest | 664 tests、CI 双绿（master 52891574437 / tag 52891853573）、便携全套 |
| Tk 退役第二阶段 | `6c3a833` | 删旧 Tk 源码 10 文件 + 纯 Tk 测试 11 文件（180 用例）；14 个混合测试去 Tk 用例保留核心；selfcheck 51→48；static 146→125 | 484 tests OK、static 125/0、qt_smoke 37、CI 52895121562 绿 |
| 下午交接 | `902becf` | `docs/2026-12-31-session-handoff-pm.md` | — |
| v0.11.3 发布 | `13da63a` | 升版 + 发布说明；发布目录（687 跟踪文件；较上版**删掉 21 个旧 Tk 文件**）+ 离线包 2,753,434,027 B + manifest；CI 双绿（master 52900956673 / tag 52900962068） | 484 tests、便携全套 |
| 偿债框架 | `cddff72`、`38c97a2` | `docs/2026-12-31-engineering-debt-roadmap.md`（度量→分级→还款→防新增+棘轮；P0–P5；看板）+ `tools/debt_report.py` + `tests/test_debt_report.py`；修 cp1252 stdout 崩溃 + 回归测试 | 487 tests、CI 52905775707 绿 |
| P0 coverage 入 CI | `976905a` | `requirements-dev.txt` 加 coverage；`test_runner.py --coverage`；ci.yml test job 跑 `--coverage` → `coverage report`；omit 过滤 shiboken 虚拟源；`tests/test_test_runner.py` | 492 tests、CI 52911815462 绿 |
| P1 mypy | `5bd29f7` | `[tool.mypy].files` 3→15（`juanjian_app/` 12 模块）+ `juanjian_app.*` `disallow_untyped_defs`；修 5 处类型；棘轮测试 | mypy 0 错/15 文件、493 tests、CI 52915684914 绿 |
| P1 coverage 棘轮 | `728c5c9`、`a1bd288` | `tools/coverage_gate.py` + `coverage_thresholds.json`（overall 79；4 个关键模块 90/88/92/89；`--tighten` 只升不降）；omit 7 个入口脚本（513 stmts）→ 口径 77.76%→79.65%；CI 加 gate 步；`tests/test_coverage_gate.py`；修 ci.yml YAML 冒号 + YAML 解析测试 | 498/499 tests、gate 通过、CI 52921238670 绿 8m55s |
| P1 ruff | `4856111` | `select = ["E","W","B","F"]` + `tests/*` 忽略 E402；清 147 条（含 2 条 F821 `ocr_reader` 漏 `Optional`）；`docs/2026-12-31-p1-ruff-rules.md` | ruff 0、499 tests、CI 52925134750 绿 8m48s |
| P2 首拆 | `409f22f` | `extract_entities` 426→37 行（`_EntityBag` + `_cut_addr` + 5 个通道函数，全 ≤91 行）；特征测试 18 条快照；真实集数十 md / 数千实体 before==after | 501 tests、static 131/0、ruff 0、CI 52929834192 绿 11m9s |

> 并行会话的 2 个提交：`85a3487`（Lucide 图标，含在 v0.11.2）、`7d633ce`（碑帖「巻」+ 淡墨「見」图标，**在 v0.11.3 之后、尚未发布**）。

## 2. 关键数字变化

| 指标 | 起点（上午交接） | 终点（409f22f） |
|---|---|---|
| 测试数 | 664 | **501**（删 Tk 180 条 → 484；再补 17 条：仪表 3 + test_runner 5 + mypy 棘轮 1 + coverage 门禁 5 + YAML 1 + extract 特征 2） |
| `static_checks` 扫 `.py` | 146 | 131（删 21 个旧 Tk 文件 + 新增 6 个工具/测试文件） |
| 覆盖率（进程内） | 78%（21,693 stmts）| **79.65%**（新口径 21,180 stmts，omit 7 入口脚本；阈值 overall 79） |
| mypy 覆盖面 | 3 模块 | **15 模块**（+`juanjian_app.*` 严格） |
| ruff 规则 | F401/F841/E9 | **E/W/B/F 全组**（147 条存量清零） |
| 大函数（≥200 行 / ≥100 行） | 7 / 28 | **6 / 27**（`extract_entities` 426→37） |
| 版本 / 发布 | v0.11.1（`53c0a08`） | **v0.11.2**（`2358806`）、**v0.11.3**（`13da63a`）；之后 7 个提交未发版 |

## 3. 可复用的做法（下次照抄）

1. **先量基线再动手**：mypy/ruff/coverage 都把 dev 工具隔离装到 F 盘临时目录（`pip install --target`）现算数字，不动 `env/`（避免污染矩阵/自检）；ruff 先 `--select` 试跑数条数，再决定一次性清 145 条还是分批。
2. **拆函数先写特征测试 + 真实集快照对照**：18 条快照覆盖全部通道，先跑通再重构；另外拿本地 `eval/identity_real` 数十个 md × 2 模式给数千实体做 before/after 快照（`before.json == after.json`），比单测更有说服力。可作后续 P2 拆 `scan_plan` 等的模板。
3. **棘轮（只紧不松）**：coverage 阈值文件 + `--tighten`（`max(旧, floor(实际))`）；mypy 名单/严格 override 写进测试；ruff select 只加不减。防止「修完又长回去」。
4. **小步自包含复现**：`pyscript` 虚拟源只 `import PySide6 + QApplication` 就出现；`debt_report` 中文乱码用 `PYTHONIOENCODING=cp1252` 复现；YAML 冒号问题加 PyYAML 解析测试锁死。
5. **发布用脚本收口**：v0.11.3 从上一版目录 robocopy + `git archive HEAD` 覆盖 + `git diff --diff-filter=D 旧tag..HEAD` 清已删文件 + `-c core.quotepath=false` 比对中文路径；7z 在 stage 目录用 `.` 才含点文件；发布后跑便携 selfcheck/matrix/release_check/qt_smoke/test_runner。
6. **每批一份报告 + 路线图状态更新 + AGENTS 索引**；commit message 写清验证数字。

## 4. 踩坑清单（本轮新增，写进记忆了）

| 坑 | 现象 | 处置 |
|---|---|---|
| Windows runner stdout 是 cp1252 | `debt_report.py` 打中文表头直接 `UnicodeEncodeError`，CI 红 1 项 | `main()` 里 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`；测试用 `PYTHONIOENCODING=cp1252` 子进程回归 |
| ci.yml step `name` 带未加引号的 `: ` | workflow YAML 非法，run 0 秒失败（52921158143） | 改分号写法；加 `test_ci_workflow_is_valid_yaml_...`（PyYAML 在锁里） |
| PySide6/shiboken 虚拟源 | coverage 记录 `pyscript`/`signature_bootstrap.py`/`shibokensupport/*`（磁盘不存在），report 报 `No source for code` 退出 | pyproject `omit` 加 3 条 |
| coverage `omit` 只在**收集期**生效 | 改完 omit 直接 report 还是旧数字 | 必须重跑 `test_runner.py --coverage` |
| `coverage json` 默认写文件 | 不是 stdout，空输出 | `-o <tmp>` |
| GitHub 网络抖动 | `Connection reset` / 超时 / `git push` 卡 4 分钟 | 重试；卡死的 push 用 TaskStop 停掉再推（3 秒成功） |
| 并行会话提交同一 master | 两次多出对方提交（`85a3487`、`7d633ce`） | 每次 commit/push 前 `git status` + `git log -1`；不 reset、不覆盖；push 时随之带上 |
| Git Bash heredoc 含引号 | `unexpected EOF while looking for matching` | 脚本/提交信息用 Write 写文件，再执行/`git commit -F` |
| `git ls-tree` 中文路径 | 八进制转义误报 MISSING | `-c core.quotepath=false` |
| v0.11.3 发布目录残留已删文件 | 从 v0.11.2 复制后旧 Tk 文件还在 | `git diff --name-only --diff-filter=D 2358806..HEAD` 逐个删除 |
| splice 脚本 0/1 基下标混用 | 断言偏一行 | 断言全部失败早停，改了再跑（无副作用） |

## 5. 不足与遗留

- **v0.11.3 之后 7 个提交还没发版**（碑帖图标 + P0/P1×3/P2 全部）：当前 version 仍 v0.11.3，发布目录/离线包也是旧的 → 下次应发 **v0.12.0**（或 v0.11.4，看口径）。
- **P2 只拆了 1 个**：还有 6 个 ≥200 行函数、6 个 1k+ 行大文件没动。
- **覆盖率 79.65%**：离 3 个月 ≥82% 有距离；低分模块（mineru_core 36%、detars_cli 33%、detars_bridge 52%、ocr_review 55%、redact_pdf 72%、main_window 74%、desensitize_core 75%）没动；`--tighten` 还没跑过（阈值=floor 当前实际）。
- **CI 单次 9–14 分钟**、**全量测试 ~5.5 分钟**：没做慢测治理（P4）。
- **P3/P4/P5 未开始**：except Exception 423 条未分类；无性能基准；法务确认未做。
- **临时目录未清**：`<发布目录>` 下 `_stage_*` 与 `_verify_*`（v0.11.1/2/3 各一份，共约 22GB）仍在——安全删除门禁拦批量删，需要手动清。
- 覆盖率 `fail_under` 仍是 0（门槛由 `coverage_gate.py` 卡；两者并存略绕，下轮可统一）。
- 每次都要等 CI 11 分钟；批次间节奏偏慢（可接受）。

## 6. 自评

- 交付完整性：9/10（两个版本发布 + 框架 + P0/P1 全清 + P2 首刀，全部 CI 验证；扣分在「v0.11.3 后增量未发版」）
- 质量/风险控制：9/10（特征测试 + 真实集 before/after + 全量回归 + CI 真跑；一次 CI 红、一次 YAML 红都快速定位修复）
- 效率：7.5/10（每次 CI 等待 10 分钟级；部分工具临时安装较慢；但总体 5.5 小时做了 20 提交 + 2 发布 + 6 个偿债批次）
- 可维护性：8.5/10（路线图/报告/AGENTS 索引齐全；mypy/ruff/coverage 棘轮落地）
