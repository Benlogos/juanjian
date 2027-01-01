# 卷见本 Session 交接文档（代码审查整合 → 换证 → B0/B1/B2 收口）

- 日期：2026-12-29 晚
- 用途：本 session 上下文接近用满，本文件给下一个 session 接手；**只记工程状态与下一步，不含真实卷宗/当事人/映射内容**。
- 当前基线：`<仓库目录>` `master`，**HEAD `ec18c17`**（B2 文档收口），工作树干净，**未 push**（本地领先 `origin/master`）；`APP_VER` 仍为 `v0.9.1`（`version.py` 单一来源，未升版）。

---

## 1. 先读什么、先跑什么

阅读顺序：`AGENTS.md` → 本文件 → `docs/2026-12-29-v0.9.2-roadmap.md`（主路线）→ 分报告
`docs/2026-12-29-code-review.md`（审查原文）、`docs/2026-12-29-b0-hotfix.md`、`docs/2026-12-29-b1-lifecycle.md`、`docs/2026-12-29-b2-guardrails.md`。

接手先跑（仓库根，约 1.5 分钟）：

```bash
cd /o/mineru
./env/Scripts/python.exe -m unittest discover -s tests          # 期望 339 项 OK
./env/Scripts/python.exe selfcheck.py                            # 期望 28/28
./env/Scripts/python.exe tools/static_checks.py                  # 期望 76 py / 0 问题
./env/Scripts/python.exe tools/ui_smoke.py --no-shots            # 期望 19/19
./env/Scripts/python.exe tools/release_check.py                  # repo profile 通过
./env/Scripts/python.exe tools/eval_identity.py --json           # 4 合成案；分裂 14.29% / 误并 0%
```

- 反测试污染：全量测试/冒烟前后真实 `home/` 应 0 变化（B0/B1 已实测）。
- 临时文件一律 `F:/tmp/workbuddy/<任务>`，结束清空；真实标注集在 `eval/identity_real/`（gitignored，绝不入库/外发）。

---

## 2. 本 Session 做了什么（按时间/主题）

| 主题 | 内容 | 关键文件 / 提交 |
|---|---|---|
| 审查报告落地 | 把外部审查（基线 `05715cf`，8 条 P1 + P2 + 注解）与既有待办整合成 B0–B3 四批主路线；四项决策 D1–D4 由维护者拍板 | `docs/2026-12-29-code-review.md`、`docs/2026-12-29-v0.9.2-roadmap.md`；`a08f4a8`、`ed8afcb` |
| 开源协议 | 卷见自 **v0.9.2 起改为 Apache-2.0**（v0.9.1 及更早保持 AGPL-3.0，不追溯）；核实 MinerU 自 3.1.0 起为基于 Apache-2.0 的 MinerU Open Source License；新增 `LICENSE`/`NOTICE`/`THIRD_PARTY_NOTICES.md` 初版；README/关于页同步 | `24595f4` |
| **B0 止血** | ①根 `案件级实体映射.json` 转 DPAPI 密文、`_backup/*/eval` 重复语料副本清理、`.gitignore` 扩到任意子目录、`tools/release_check.py`；②`build_report` 条件口径 + `export_case` 默认阻断/显式强制导出（标 `【未通过自检】`落 `待复核导出/`，UI 回归；顺带修 `_poll_events` return 停轮询 bug）；③残留自检 keep 豁免 + 重叠命中归 hard；④OCR 校阅翻页/关窗/接受本页/无法辨认/导出/ Ctrl+Enter 自动提交，接受不覆盖已修正/无法辨认；⑤`paths.py` 统一 `MINERU_HOME` 语义、`ui_smoke` 隔离 19 项、测试隔离真实 home | `6d5a021`、`acbf4c5`、`209759b`；报告 `docs/2026-12-29-b0-hotfix.md` |
| **B1 安全与生命周期** | ①打码页覆盖校验（缺页/无可用块整页涂黑+告警）、空矩形计残差、流式渲染、`verify` 校验页数/块数且 `box` 强制不安全；②引擎只认自有进程 + `parse_file` 看门狗取消/超时 + `returncode==0` 且新临时产物才原子替换 + GUI「取消解析」；③速查切库快照/取消/join/代际、`sort=page` SQL 下推、原样包含独立第一轮 SQL、表格定位文本校验、`doc_id` 净化、页面缓存 7 天自动过期；④关窗三选（停止引擎并退出/保持后台（托盘）/取消）+ 子进程收尾 + 新增 `tray.py`；⑤`fsutil.py` 唯一临时名/原子写/跨进程锁、`secure_store.update_text`、操作记录并发不丢+错误可见、单实例 Mutex；⑥DPAPI 边界（明文映射备份转密文、workbench/quickfind 状态加密、校阅 events 加密且写失败不影响决策）、`tools/secure_migrate.py` + 隐私面板「加密历史明文…」 | `cbc60f1`、`f641d96`、`61c81d8`；报告 `docs/2026-12-29-b1-lifecycle.md` |
| **B2 工程护栏** | ①`main.py` 单入口、`ui_kit.py` 公开组件、脱敏选项主线程快照、预览 `request_id+opts 指纹` 过期/变更重算、自检代际、不抢用户已切视图、App `after` 统一登记取消；②`pyproject.toml`/`requirements-dev.txt`/`.github/workflows/ci.yml`、`tools/static_checks.py`（76 py 0 问题）、清 22 处未用 import、测试 ResourceWarning 22→0（stderr 69KB→1.2KB）；③`version.py` 单一来源、`requirements-*.lock.txt`（119/23 项）、`tools/detars_sha256.json` + `make_pii_model.py` 全量 SHA-256 校验、`install_offline` allowlist/备份/自检失败返回非 0、`install.ps1` 去无约束升级 pip、`make_shortcut` 引号转义、`卷见.bat` `chcp 65001`+`main.py`、`ui_smoke` 默认系统 temp、`THIRD_PARTY_NOTICES` 更新；④`main()` 仅 ImportError 回退、其余启动异常落 `gui_errors.log`+弹窗+抛出、轮询异常可见；⑤`eval_identity` 管道 UTF-8 | `3f46833`；报告 `docs/2026-12-29-b2-guardrails.md`；`ec18c17` 文档 |

**验证快照**：`tests/` **339 OK**、`selfcheck` **28/28**、`static_checks` 76 py 0 问题、`ui_smoke` **19/19**、`release_check(repo)` 通过、`eval_identity` 4 合成案基线一致、真实 home 全量测试前后 0 变化。

---

## 3. 当前状态 / 未做完的事项（重要）

### 3.1 未 push、未发版
- 本地 `master` 自 `v0.9.1`（`05715cf`，tag 已 push）之后新增多个提交（换证、决策、B0/B1/B2 共 10+ 个），**全部未 push**；`<发布目录>\JuanJian-v0.9.1` 与离线包仍是旧代码（AGPL 版本），与仓库 HEAD 不一致。
- `APP_VER` 仍为 `v0.9.1`；发版时统一升版并重打 release/离线包（建议在 B3 或发版窗口决定版本号：把 B0+B1+B2 打包成 `v0.10.0`「安全与工程护栏」较顺，或按路线拆 v0.9.2/v0.9.3/v0.10.0——由维护者定）。

### 3.2 遗留边界（不是 bug，接手别误修）
- 速查 SQLite FTS 索引（原文块）无法逐文件 DPAPI 加密：靠“只落案卷目录 + 不打包/不写入库 + 页面缓存自动过期 + `tools/secure_migrate.py --purge-quickfind`”兜底；若需静态加密要评估 SQLCipher。
- B2 的 **ruff / mypy 未在本机跑**（`env/` 不装开发工具，避免塞离线包）；CI 配置已就位，首次 CI 跑可能要按真实输出微调忽略项/标注。
- 测试 stderr 还剩 3 行多根 Tk 测试 teardown 的 `ThemeChanged` + 1 行 onnxruntime 原生提示 + unittest 汇总（共 ~1.2 KB）；生产单根不受影响。
- 依赖锁 `requirements-*.lock.txt` 是 `pip freeze`（只锁版本、无 hash）；`THIRD_PARTY_NOTICES` 的传递依赖逐项许可与 MinerU/PP-OCRv6 模型卡仍待维护者定稿。
- 全仓宽泛 `except` 只收口了关键路径（启动/轮询/敏感写/解析/日志）；其余留待按模块渐进。
- 本 session 未重跑 **多案真实评测**（B0/B1/B2 未改实体抽取/归并核心，但 B2-1 改过 `on_d_run`/预览路径，仍走合成回归；发版前建议按旧口径跑一次多案确认不退化）。
- 隐私面板「加密历史明文…」按钮未写专门 UI 测试（底层 `tools/secure_migrate.py` 与迁移回归已测）。

---

## 4. 下一步：B3 路线（下个 session 的直接任务）

主清单见 `docs/2026-12-29-v0.9.2-roadmap.md` §4 第 3 批（B3-1 ~ B3-7），**并新增（维护者 2026-12-29 提议，已写入 B3-8）**：

### 4.1 优先：依赖治理与升级通道（B3-8，新并入）
维护者确认：**依赖会随 MinerU 等上游更新而更新**，需要“发布锁 vs 升级通道”分离。已在路线文档加入 B3-8，要落地的件：
1. `docs/dependency-policy.md`：依赖分层（进程内库 = 精确锁+hash / 独立进程运行时 MinerU·DeTars = 各自 venv+契约锁 / 模型权重 = revision+SHA256 / 解释器+平台 = 已验证矩阵）；发布锁与升级通道分离；一次只升一个组件 + 门禁（tests→selfcheck→ui_smoke→static_checks→release_check→多页扫描基准→涉及抽取/归并时多案评测）；回滚用旧 release/旧包，不做程序内双引擎；传递依赖不手维护、`pip check` 进自检、constraints 仅在冲突/安全通告时用；Python 大版本升级走“引擎轨”新 env 不原地改。
2. `tools/make_release_matrix.py` + `release_matrix.json`（卷见版本、Python、mineru、detars-pii、onnxruntime providers、模型 revision + 文件 SHA256、锁文件 SHA256、验证过的系统/驱动下限）；`selfcheck`/`release_check` 增校验“已装 == 矩阵”。
3. 下次重建环境把 `requirements-*.lock` 换成 **hashed lock**（`uv pip compile --generate-hashes` 或 pip-tools；工具装在临时环境，不塞 `env/`）；`pip check` 纳入自检/CI。
4. MinerU 模型 SHA-256 清单（像 `tools/detars_sha256.json`；`--check` 可按需校验，避免每次启动算 1.6GB）。
5. MinerU 解析 JSON 契约 fixture 测试（2–3 个 fixture 覆盖 `ocr_layout`/速查/打码对上游 schema 的依赖）。

### 4.2 B3 原有项（按维护者反馈排序挑选）
- **B3-1 可访问性 / 高 DPI / 对比度**：自绘控件 `takefocus`/Enter·Space/焦点环；PerMonitorV2（含子窗）；按字体测量尺寸；抽屉缩放/模态化；深色 `ON_ACCENT`/`ACCENT`/`GREEN`、浅色 `DIM_FG` 对比度达 WCAG 并加断言；主题即时生效/重绘。
- **B3-2 体验细节**：OCR 表格首行不再既表头又数据行；命令面板搜索防抖+后台+按 `(path,mtime,size)` 缓存；OCR 质量线索后台化；子窗接管 `report_callback_exception`；`drop_target` 失败恢复 WndProc；工具窗正常早退不误报（已修 `_check` 码 0，但仍需补测试）。
- **B3-3 速查 v1.2**：带框截图复制、近似错字提示/F3 查找下一个、页码范围语法、实体别名、解析缓存命中进度文案。
- **B3-4 OCR/扫描尾巴**：扫描多页并发（前置 B1-1/B1-2 已就绪，先测 GPU 争用）；行列带缩小；字符级置信度受数据源限制保持观察。
- **B3-5 DeTars 深化**：pii-env/主环境兼容矩阵与升级冒烟；量化/定向推理/细 chunk。
- **B3-6 身份评测**：剩余 3 个无候选 OCR 异写（先同 `cases.json` 前後对比，卡候选噪音、误并 0、只出候选）；扩真实案件/深标注（仅本地 `eval/identity_real/`）。
- **B3-7 可选低优先**：独立校阅/复核/速查窗口收编；Toplevel 自绘标题栏。

### 4.3 发版收口清单（B3 后或独立窗口做）
1. 定版本号（建议 `v0.10.0`），改 `version.py` 一处；同步 `README`/`AGENTS`/`tools/install_offline.py` 文案/关于页（关于页读 `APP_VER` 自动跟）。
2. 重跑全量：`tests`（≥339）、`selfcheck`（28）、`ui_smoke`（19）、`static_checks`、`release_check`、`eval_identity`；发版前跑一次多案真实评测同口径对比（覆盖率 94.40%、误并 0/12428、分裂 9.36% 不退化）。
3. 同步 `<发布目录>\JuanJian-vX`：**用 `git archive --format=zip HEAD` 解压覆盖，不要 copy 工作树**；便携 `env\python.exe` 跑测试与 selfcheck；确认 config `base_dir` 指向新版 `home\models`。
4. 打离线包：净化副本排除 `home` 除 models 外全部 + `output` + `__pycache__`/`*.pyc`；7z 在 `E:\7-Zip\7z.exe`；写 `.sha256` 与 `vX-release-manifest.json`；`7z t` 校验；旧包保留回滚。
5. `git push origin master --tags`（含 v0.9.1→新版本 tag；需维护者确认）；GitHub Release/说明如需更新同步。
6. `THIRD_PARTY_NOTICES.md` 定稿（传递依赖许可与 MinerU/PP-OCRv6 模型卡归档），公开 Release 随包带 `LICENSE`/`NOTICE`/`THIRD_PARTY_NOTICES.md`。
7. CI 首跑：观察 ruff/mypy 实际输出并微调（或把 CI 结果贴回本文件）。

---

## 5. 踩坑与铁律（接手必看）

- 临时文件一律 `F:/tmp/workbuddy/<任务>`，结束清空；真实卷宗/标注只本地、只记聚合指标，不进测试/文档/提交。
- Git Bash 里带中文/引号的多行命令容易触发 `unexpected EOF`：用 Write 写临时 `.py`/消息文本到 F 盘再运行，少用内联 heredoc/`-m` 长中文串（本次提交信息用 `git commit -F` 文件绕开）。
- **Tk 测试**：多个 `tk.Tk()` 反复创建/销毁会互相污染（PhotoImage `image "pyimageN" doesn't exist`、`ThemeChanged` 噪音、`invalid command name`）。测试里务必 `destroy` 根窗口（或 `addCleanup`）；应用侧 `App._on_root_destroyed` 已统一取消 after，保留这个机制。
- `_poll_events`/`_poll` 等轮询回调里**不要 `return` 跳过末尾重排**（B0 修过一次轮询停摆）；取消/停止用标志位或 `after_cancel`。
- 改核心（抽取/打码/速查/引擎）先量基线、同口径对照（可用 `git worktree add --detach F:/tmp/... HEAD` 跑旧代码）；改完跑全量 `tests` + 对应真实/合成评测。
- 发布 `release` 同步必须 `git archive`（只含已提交快照）；离线包前清 `__pycache__`；不要让真实 home/eval 进包。
- 后端/编码：`MINERU_HOME` 语义只走 `paths.home_dir()`（`MINERU_ROOT`/`MINERU_HOME`）；`secure_store` 读写是 DPAPI 透明兼容明文，新增敏感产物必须走它或明确记录边界。
- 安全边界：打码宁多盖不漏盖；候选相似绝不接 `try_union` 自动合并；导出闸门“可外发”仅在 `verified` 才成立。

*本文件为 session 交接；下个 session 完成后可把本文件并入新交接文档。*
