# AGENTS.md —— 给 AI 编码代理的安装说明

本仓库是 Windows 桌面工具 **卷见（JuanJian）**：本地卷宗解析（MinerU 4.5.3）+ 信息脱敏
（规则引擎 + DeTars-PII 模型）+ PDF 打码。仓库里**只有代码**；pip 依赖（~1.3GB，含 Qt 6.12.1 运行库约 220MB）和模型
（MinerU 4.5 ~1.6GB + DeTars ~954MB）由安装脚本联网下载，不需要把模型放进仓库。

用户说「帮我从 https://github.com/Benlogos/juanjian 读文档并安装这个项目」时，按下面执行。

## 环境要求（先检查）

- Windows 10 / 11 x64，PowerShell 5.1+
- **不要装进 agent 的沙箱/工作区目录**（如 xxx\default-workspace\...，这类目录默认给 Authenticated Users 写权限，MinerU 的凭据保护会拒绝启动）。建议克隆到 `C:\JuanJian` 或 `D:\JuanJian` 这类普通目录
- Git（没有 Git 可让用户下 Release 的 Source ZIP 解压）
- **Python 3.11 x64，必须有**（`mineru 4.5.3` 的元数据要求 `>=3.11,<3.15`，但本项目只在 3.11 上验证过）
  - 检查：`py -3.11 --version` 或 `python --version`
  - 没有就装（任选其一，需要能提权 / 用户级安装权限）：
    - `winget install -e --id Python.Python.3.11`
    - 或 `uv python install 3.11`，再把那份 `python.exe` 所在目录加进 PATH
  - 注意：只装了 3.12 不算，install.ps1 会直接退出（这是有意的前置检查）
- 磁盘 ≥ 10GB；安装期需要联网（PyPI、HuggingFace 或 ModelScope）
- NVIDIA 独显可选，没有会退回 CPU 跑（慢约 5 倍）

## 安装步骤（PowerShell，仓库根目录）

```powershell
git clone https://github.com/Benlogos/juanjian.git
cd juanjian
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

- 全程**不需要交互**；退出码 `0` = 装完且自检全过，非 `0` = 失败（看最后一行 `[install] ...`）
- 可选参数：`-SkipModels`（模型已下过）、`-Source modelscope`（强制国内源）
- 耗时：pip 5–10 分钟 + 模型下载（国内网络下 MinerU 走 ModelScope 约 1 分钟，DeTars 要约 1 分钟起）
- 不要中途 Ctrl+C：DeTars 是按文件下载的，中途停会缺文件（重跑会补齐）

## 验证（必做）

```powershell
.\env\Scripts\python.exe selfcheck.py
```

期望：退出码 0，输出包含 `结果：48 项通过，0 项失败`（含 `pip check`、已装 == 依赖锁 / 发布矩阵；加 `--check-hashes` 会再全量校验 2.6GB 模型 SHA-256）。
装完桌面会有「卷见」快捷方式，`.\卷见.bat` 也能启动界面。

## 常见失败与处理

| 现象 | 处理 |
|---|---|
| `没找到 Python 3.11` | 装 3.11 后重跑；确认 `python --version` 是 3.11.x |
| pip 很慢 / 超时 | 先设镜像再重跑：`$env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"`（install.ps1 已会自动按 默认源→清华→阿里云 重试） |
| `Failed to build installable wheels ... jieba` | 不是本机路径问题。jieba 只发源码包，pip 要现构建 wheel（还会临时下 setuptools）；多为默认源/构建依赖下载超时。重跑 `install.ps1` 即可（自动换源；已装的会跳过），或先设上面镜像再跑 |
| HuggingFace 不可达 | 不用管，脚本自动回退 `hf-mirror.com`/ModelScope；或加 `-Source modelscope` |
| DeTars 下载 502 / 缺文件 | 重跑 `install.ps1`（`make_pii_model.py` 逐文件重试 3 次、齐全才算完） |
| `selfcheck.py` 有 `[!!]` 项 | 按提示修完重跑；常见是移动过目录后重跑 `install.ps1` 修 `home/config.yaml` |
| `Credential configuration ... not writable` | 重跑 `install.ps1`（会调用 `fix_acl` 收紧 `home` 目录权限） |
| 没有网络 / 内网 | 改用离线安装包：`卷见-v0.x-离线安装包.7z`（Release 页/网盘），解压后双击 `安装.bat` |

## 不要做

- 不要把真实卷宗、真实当事人数据提交进仓库（`.gitignore` 已忽略 `eval/` `_backup/` `home/` `output/` 等）
- 不要把 `env/` `pii-env/` `models/` `home/` `blobs/` `output/` 提交
- 不要在 agent 里把用户真实卷宗内容贴进公开 issue

## 仓库导览

> 旧 Tk 界面（`mineru_gui.py` / `workbench_ui.py` / `ui_theme.py` / `ui_kit.py` / `tray.py` / `drop_target.py` / `*_ui.py` / `tools/ui_smoke.py`）已于 2026-12-31 退役第二阶段删除；详见 `docs/2026-12-31-tk-retirement-phase2.md`。

| 路径 | 作用 |
|---|---|
| `juanjian_app/` | 无头应用服务层（Qt-free/无 Tk）：config/engine/parse/desens/selfcheck/tool_windows/lifecycle/single_instance + manual_rules（手工清单）/detars_service（模型候选）/palette_search（命令面板搜索），Qt 壳与服务层共用 |
| `ui_qt/` | PySide6/Qt Widgets 展示层（UI 重构 Phase 2 起：theme/icons/widgets/app + `tools/qt_gallery.py`；Phase 3/4 主窗与视图：`main_window.py` / `preview.py` / `history_view.py` / `dialogs.py` / `pdf_redact_dialog.py` / `shortcuts.py`；Phase 5 起工具窗：`entity_review.py` / `ocr_review.py` / `quickfind.py`（三工具窗 + 公共基类 `tool_window_base.py`）） |
| `mineru_core.py` | MinerU 引擎启停 / 解析 / 进度 / 权限与配置自愈 |
| `paths.py` | 数据目录解析唯一来源：`MINERU_HOME` 优先，否则 `<MINERU_ROOT>/home` |
| `fsutil.py` | 文件系统工具：唯一临时名、原子写文本、跨进程文件锁 |
| `desensitize_core.py` | 脱敏规则引擎（角色映射 + 抽取/替换/自检）；规则层经顶部重导出自 `desens_rules.py`、输出层来自 `desens_report.py` |
| `desens_rules.py` | 脱敏规则层（`RULES` 规则表 + 校验位函数 + 角色词/锚点/表格词表 + `scan_md_tables`/`scan_table_cols` + `SURNAMES`）；单向依赖，只 import datetime / re，不 import core |
| `desens_report.py` | 脱敏输出层（说明 / 标注说明 / 映射表生成 + 阻断·范围口径 + 代号括号/类别短名）；单向依赖，只 import datetime，不 import core |
| `entity_resolution.py` / `case_adapter.py` / `review_controller.py` | 案件级主体归并、出现级改派与复核控制 |
| `entity_review_qt.py` | 主体复核台 Qt 独立进程入口（参数：`--demo / --md / --registry / --trial-dir / --recall-v2`；旧 Tk 入口已退役） |
| `review_recall.py` / `review_export.py` | 候选召回与复核导出（主体复核台在 `ui_qt/entity_review.py`） |
| `ocr_review.py` / `ocr_reader.py` | OCR 原页渲染、连续阅读、表格编辑与校正导出（校阅台在 `ui_qt/ocr_review.py`） |
| `ocr_review_qt.py` | OCR 图文校阅台 Qt 独立进程入口（`--md --pdf --store --outdir --cache-dir [--layout]`；Qt 版在 `ui_qt/ocr_review.py`） |
| `ocr_layout.py` | OCR 坐标层：解析结果块级 bbox、校阅元素对齐、原页定位 |
| `quickfind.py` | 卷宗速查：无文字层扫描 PDF 的检索-定位引擎（切块 / FTS5 / 命中→bbox / 页面缓存）；速查窗口在 `ui_qt/quickfind.py` |
| `quickfind_qt.py` | 卷宗速查 Qt 独立进程入口（`--dir --pdf --state`；Qt 版在 `ui_qt/quickfind.py`） |
| `secure_store.py` | 敏感产物保护：Windows DPAPI 透明加解密、兼容明文的读写入口、开关设置 |
| `page_cache.py` | OCR 校阅页面缓存（原页 PNG）的定位与过期清理 |
| `redact_scan.py` | 扫描件（无文字层）坐标级打码：块文本检测 + 行框定位 + 兜底告警 |
| `tests/` | 合成回归测试，不含真实卷宗；`python -m unittest discover -s tests` |
| `detars_bridge.py` / `detars_cli.py` | DeTars-PII 模型桥接与子进程入口 |
| `redact_pdf.py` | PDF 打码 |
| `install.ps1` / `install.bat` | 在线安装（本文件描述的方式） |
| `tools/install_offline.py` + `安装.bat` | 离线包安装入口 |
| `tools/detars_smoke.py` | DeTars 兼容与升级冒烟（静态 11 项 + GPU/CPU 合成推理逐条对比） |
| `tools/pyside6_probe.py` / `tools/qt_gallery.py` | PySide6 最小探针（Phase 0）/ Qt 组件画廊与浅深主题/DPI 截图（Phase 2） |
| `tools/release_check.py` | 发布前敏感产物检查（`--profile repo` 查仓库 / `--profile package --target DIR` 查发布包） |
| `tools/secure_migrate.py` | 一键加密历史明文敏感产物 / 清理页面缓存 / 清理速查索引（`--dry-run` 只看不改） |
| `version.py` / `main.py` | 版本号单一来源 / 单入口（**唯一 Qt 主窗**；旧 Tk 入口已退役，`--ui tk` / `JUANJIAN_UI=tk` / `JUANJIAN_TOOL_UI=tk` 被忽略；Qt 启动失败写 `home/logs/boot_error.log` 并弹提示后退出，不自动回退 Tk；bat、快捷方式、离线安装器统一从这里进） |
| `tools/static_checks.py` | 零依赖静态门禁（语法编译 + 顶层未使用 import）；CI 另跑 ruff/mypy |
| `tools/check_sensitive_content.py` | 敏感实体防回归门禁（历史真实实体摘要黑名单 + 身份证/手机/邮箱/案号/16–19 位卡号证号白名单 + HEAD 提交信息；`--history` 扫全历史 patch；只存摘要不存明文；CI static job 运行） |
| `tools/debt_report.py` | 工程债仪表（只读静态指标：规模/大文件/大函数/大类/`except Exception`/标记/mypy 覆盖）；`--json` / `--top`；基线见 `docs/2026-12-31-engineering-debt-roadmap.md` |
| `tools/qt_leak_probe.py` | Qt 测试 widget 泄漏探针（P4 测试时长治理）：一模块一子进程，报每文件跑完净留 `allWidgets()` 数；`--module/--jobs/--json/--threshold`；见 `docs/2027-01-02-ci-test-runtime-optimization.md` |
| `tools/coverage_gate.py` + `tools/coverage_thresholds.json` | 覆盖率棘轮门禁：整体 + 安全关键模块 per-file 下限（只升不降）；`--show` 对照表 / `--tighten` 上调；CI test job 末步执行 |
| `tools/detars_sha256.json` | DeTars-PII 模型 10 个文件的 SHA-256 校验清单 |
| `tools/mineru_sha256.json` + `tools/verify_models.py` | MinerU 4.5 模型 17 个文件 SHA-256 清单；`--check mineru|detars|all [--basic]` 按需校验 |
| `release_matrix.json` + `tools/make_release_matrix.py` | 发布矩阵（版本/Python/直接依赖/锁与清单 SHA-256/provider）；`--check` 已装==矩阵、`--check-files` 静态 |
| `tools/make_hashed_locks.py` | 生成/校验 hashed lock（查 PyPI JSON 元数据，不下载包体） |
| `requirements-*.lock.txt` | 带 `--hash` 的完整依赖锁（`tools/make_hashed_locks.py` 生成；`pip install --require-hashes -r` 可复现） |
| `tools/eval_identity.py` | 多案件身份级评测（合成案件基线；分裂率 / 误并率 / 跨文件代号一致率 / 增量复核稳定率） |
| `selfcheck.py` | 48 项安装自检（含 `pip check`、已装 == 锁 / 矩阵；`--check-hashes` 全量模型校验） |
| `docs/2026-12-27-28-session-retrospective.md` | 2026-12-27~28 工作复盘：踩坑经验、残留问题与上手清单 |
| `docs/2026-12-28-p1-session-retrospective.md` | P1 收口复盘：经验、踩坑、边界与下个 session 接手顺序 |
| `docs/2026-12-28-p1-ocr-quality-review-convenience.md` | OCR 校阅质量线索（表格结构校验/双读一致性）与复核台/校阅台便利性增强 |
| `docs/2026-12-28-p1-scan-redaction-closeout.md` | 扫描件打码收口：长数字唯一窗口、二次读法、页级方向与缓存、未解析引导 |
| `docs/2026-12-28-p1-sensitive-artifacts-dpapi.md` | 敏感产物 DPAPI 加密、页面缓存清理与导出提醒的交付与边界 |
| `docs/v0.9.0-quickfind-2026-12-29.md` | v0.9.0 交付：卷宗速查（第 4 个工具，含多页真实卷验收）+ 更名「卷见」 |
| `docs/2026-12-29-p2-session-report.md` | P2 工程任务（原生扩展点 / 操作记录 / 命令面板 / 快捷键与检查器 / ui_smoke / DeTars GPU / 状态回传 / 暗色主题 / 速查 v1.1 / 真实多案评测与补强）|
| `docs/2026-12-29-v0.9.1-p2-eval-improvements.md` | v0.9.1 改进报告：P2 变更、真实多案评测口径与前后对比 |
| `docs/2026-12-29-v0.9.1-handoff.md` | v0.9.1 接手文档：状态、验证命令、评测集使用、发布流程、踩坑与下一步 |
| `docs/2026-12-29-code-review.md` | 跨 harness 独立只读代码审查报告（基线 05715cf）：8 条 P1 + P2 主题 + 质量项 |
| `docs/2026-12-29-v0.9.2-roadmap.md` | **后续改进路线（整合版主清单）**：审查问题 × 既有待办 → B0 止血 / B1 安全与生命周期 / B2 工程护栏 / B3 好用与能力待办 + 待拍板决策 |
| `docs/2026-12-29-b0-hotfix.md` | B0 止血批交付报告：导出闸门与条件口径、残留自检修正、OCR 自动提交、路径/冒烟隔离、明文清理与 `release_check` |
| `docs/2026-12-29-b1-lifecycle.md` | B1 安全与生命周期批交付报告：打码覆盖与流式、引擎看门狗、速查隔离与排序、关闭协议与托盘、多进程锁、DPAPI 边界 |
| `docs/2026-12-29-b2-guardrails.md` | B2 工程护栏批交付报告：单入口与异步代际、静态门禁与测试静音、版本/依赖锁/模型 hash、安装 allowlist 与备份 |
| `docs/2026-12-29-v0.10.0-release-notes.md` | **v0.10.0 发布说明**：版本内容（B0/B1/B2/B3-1~8）、验证快照、产物与校验值、已知边界 |
| `docs/2026-12-29-b3-7-titlebar.md` | B3-7 自绘标题栏：`ui_theme.TitledToplevel`（拖动/缩放/自绘关闭）+ 9 个弹窗接入；收编不做 |
| `docs/2026-12-29-b3-6-identity-candidates.md` | B3-6 机构候选规则补强：同文书共现的同后缀高相似 / OCR 残本包含，多案前后对比（误并仍 0） |
| `docs/2026-12-29-b3-4-scan-concurrency.md` | B3-4 扫描多页并发真卷实测（1.93×，逐条一致）；行列带/字符级置信度边界 |
| `docs/2026-12-29-b3-batch-report.md` | B3 交付报告（B3-1 可访问性/DPI/对比度/主题即时重绘、B3-2 体验细节、B3-3 速查 v1.2、B3-5 DeTars 深化；B3-4/6/7 评估记录） |
| `docs/detars-compat.md` | DeTars-PII 兼容矩阵与升级冒烟（GPU 主环境 + pii site-packages 跨 venv、`tools/detars_smoke.py`） |
| `docs/dependency-policy.md` | 依赖治理与升级通道（B3-8）：分层、发布锁 vs 升级通道、一次只升一个组件的门禁、回滚、契约 |
| `docs/2026-12-29-b3-8-dependency-governance.md` | B3-8 依赖治理批交付报告：hashed lock / 发布矩阵 / 模型 hash 清单 / MinerU JSON 契约 fixture / pip check |
| `docs/2026-12-29-session-handoff.md` | **本 session 交接文档**：审查整合→换证→B0/B1/B2 全貌、未 push 提交清单、遗留边界、B3 下一步（含依赖治理 B3-8）与发版收口清单 |
| `docs/v0.85-changelog-and-backlog-2026-12-28.md` | v0.85 更新日志、工作总结、后续工程任务 |
| `docs/v0.8.0-workbench-ui-2026-12-28.md` | 工作台界面重构交付、验证与边界 |
| `docs/v0.7.0-ocr-layout-scan-redaction-2026-12-27.md` | 坐标层/扫描件打码验收、架构边界与后续计划 |
| `docs/v0.6.0-review-workbenches-2026-12-27.md` | 主体复核/OCR校阅验收、架构边界与后续计划 |
| `docs/ui-review-2026-12-25.md` | 界面评审 + 设计 token |
| `docs/2026-12-30-ui-refactor-phase4-views-and-dialogs.md` | UI 重构 Phase 4（上）：脱敏富文本预览/规则抽屉/操作记录页/输出目录与隐私缓存/快捷键/关于/工具入口/PDF 打码；验证与剩余项 |
| `docs/2026-12-30-ui-refactor-phase4b-manual-search-state.md` | UI 重构 Phase 4（下）：逐条点名/手工清单、模型辅助、命令面板正文搜索、工作现场恢复与窗口尺寸、引擎启停；512 tests 全绿 |
| `docs/2026-12-30-ui-refactor-phase5-1-entity-review.md` | UI 重构 Phase 5（一）：主体复核台迁 Qt（`ui_qt/entity_review.py` + `entity_review_qt.py`，回退 `JUANJIAN_TOOL_UI=tk`）；524 tests 全绿与剩余两工具窗清单 |
| `docs/2026-12-30-ui-refactor-phase5-2-ocr-review.md` | UI 重构 Phase 5（二）：OCR 图文校阅台迁 Qt（`ui_qt/ocr_review.py` + `ocr_review_qt.py`，回退 `JUANJIAN_TOOL_UI=tk`）；修掉旧 Tk 启动阅读区空白与 QScrollArea 滚动范围不更新；556 tests 全绿 |
| `docs/2026-12-30-ui-refactor-phase5-3-quickfind.md` | UI 重构 Phase 5（三 / 收尾）：卷宗速查迁 Qt（`ui_qt/quickfind.py` + `quickfind_qt.py`，三栏检索/原页框选/独立对比窗/校正稿原地编辑/带框截图，回退 `JUANJIAN_TOOL_UI=tk`）；586 tests 全绿，Phase 5 三工具窗全部完成 |
| `docs/2026-12-30-v0.11.0-release-notes.md` | **v0.11.0 发布说明**：UI 重构 Phase 0~6（Qt 主界面 + 三工具窗迁 Qt、默认 Qt 入口、旧 Tk 回退保留）、Qt 内含第三方组件归档、验证快照、产物与校验值 |
| `docs/2026-12-30-ui-refactor-phase6-release.md` | UI 重构 Phase 6 交付报告：v0.11.0 发版收口（Qt 内含组件逐项归档、离线安装/便携 env 验证、升版/矩阵/发布目录/离线包/push） |
| `docs/2026-12-30-v0.11.0-ui-refactor-retrospective.md` | **本次复盘**：UI 重构 Phase 0~6 与 v0.11.0 发布全貌（时间线/量化结果/可复用做法/踩坑根因/不足/后续优化方向） |
| `docs/2026-12-30-session-handoff-phase4-5.md` | **最新交接**：本 session 复盘（Phase 4 上/下 + Phase 5 一）、验证基线、踩坑、剩余 OCR 校阅台 / 卷宗速查两窗迁移要点与 Phase 6 待办 |
| `docs/2026-12-30-session-handoff-ui-refactor.md` | 2026-12-30 交接（真实测试修复 + UI 重构 Phase 0~3，含下一步 Phase 4 清单） |
| `docs/2026-12-30-code-review-2-assessment.md` | **第二轮审查评析与改进路线**：11 条 P1 复跑结论/与报告修法分歧（P1-1/2/3/6）/已做与剩余（P2/P3、CI、许可、Tk 退役） |
| `docs/2026-12-30-ci-test-job-and-quickfind-refresh-fix.md` | CI 护栏（新增 test job + `tools/test_runner.py` 全量单测/ResourceWarning 门禁 + static_checks/锁校验加强 + 清 16 条 ResourceWarning）+ 速查「刷新」真重建索引（修编辑校正稿保存死循环） |
| `docs/2026-12-30-quickfind-main-split-and-qt-smoke.md` | 速查三栏改可拖分栏（默认摘录:原页 = 1:1，比例持久化）+ `tools/qt_smoke.py`（Qt 主窗/三工具窗离屏真事件循环冒烟，37 项） |
| `docs/2026-12-30-core-p2-batch.md` | core P2 批次：DeTars 续跑校验（md 哈希/段数/part 行数）、只读卷宗回退缓存清理/purge、一次性 CLI 子命令不认引擎、OCR 缓存键带 scale+LRU、TrialRecorder 写失败不阻断、迁移加锁、质量线索线程渲染加锁 |
| `docs/2026-12-30-user-fixes-canonical-guide-sidebar.md` | 用户反馈 5 项：主写法允许括号/字母数字（修裁剪对话框点确定无效）、关于页作者与 GitHub 链接、侧栏「其他」贴底、右上角菜单「操作指南」弹窗、品牌副标题改版本号；DeTars 明文候选/断点暂不改（待研究） |
| `docs/2026-12-30-session-handoff-review2-round.md` | **最新交接（19:15–22:10）**：第二轮审查处理全记录——10 提交/629 tests/qt_smoke 37/关键口径/踩坑/待处理（push·v0.11.1·Qt P2·许可·Tk 退役）/下个 session 接手顺序 |
| `docs/2026-12-30-qt-p2-polish-and-license-audit.md` | 第二轮审查 P2 交互补丁批 + 许可口径对齐：hover 对比度/主题跟随/键盘可达/对话框释放/脱敏开关锁定与预览重算/速查拖拽平移·进度卡泄漏·代际·锁·分页文案/Qt 归档计数更正与 DLL 清单（646 tests） |
| `docs/2026-12-30-v0.11.1-release-notes.md` | **v0.11.1 发布说明（补丁版）**：v0.11.0 之后第二轮审查 P1/P2、用户反馈 5 项、CI/Qt 冒烟护栏、许可口径对齐；验证快照与产物校验 |
| `docs/2026-12-31-license-archive-and-p2-leftovers.md` | v0.11.1 后收口：Qt qtdeclarative/qttools/qtlottie 归属归档（106 条/169 文件）、主体复核保存/恢复后台化、脱敏成组提交+重跑唯一名、static_checks TYPE_CHECKING、真实多案评测复跑（652 tests） |
| `docs/2026-12-31-tool-window-base.md` | 三工具窗公共基类 `ToolWindowBase`：轮询/生命周期清理/状态栏/剪贴板/忙碌等待窗/主题回调统一（三窗删重复 195 行，657 tests） |
| `docs/2026-12-31-tk-retirement-phase1.md` | 旧 Tk 退役第一阶段：保留代码、`main.py` 唯一 Qt 入口（`--ui tk`/`JUANJIAN_UI`/`JUANJIAN_TOOL_UI` 忽略、启动失败不再回退 Tk 改为日志+弹窗+退出 1）、主窗/安装器不再拉起 Tk、提示与文档同步（657 tests） |
| `docs/2026-12-31-security-boundaries-detars-and-user-keep.md` | 安全边界：DeTars 候选/断点 DPAPI 透明加密（候选/进度整文件、part 逐行 `JJENC1:`、旧明文兼容、迁移工具支持）+ `user_keep.txt` 默认明文可选加密（独立开关 `encrypt_user_keep` + 隐私对话框即时转换，664 tests） |
| `docs/2026-12-31-code-review-2-special-report.md` | **第二轮代码评审专项整改报告**：11 条 P1 逐条「怎么改/为什么」、P2/P3 主题汇总、与审查建议的分歧取舍、验证证据链、当前项目状态自我评价（8.3/10）与后续优先级 |
| `docs/2026-12-31-session-handoff.md` | 2026-12-31 上午交接：v0.11.1 发布 + 6 个未 push 提交（剩余收口/公共基类/Tk 退役/安全边界/专项报告）、并行未提交图标改动提醒、关键口径、待办与接手顺序（664 tests 基线） |
| `docs/2026-12-31-session-handoff-pm.md` | 2026-12-31 下午交接：v0.11.2 发布收口（tag `2358806`、离线包 2,753,407,229 B、CI 双绿）+ 旧 Tk 退役第二阶段（`6c3a833` 删除旧 Tk 源码/测试，484 tests、selfcheck 48、static 125）+ 待办（发 v0.11.3） |
| `docs/2026-12-31-v0.11.3-release-notes.md` | **v0.11.3 发布说明（旧 Tk 退役收口版）**：删除旧 Tk 源码 10 文件与纯 Tk 测试 11 文件（180 用例）、混合测试去 Tk 用例保留核心逻辑、selfcheck 48 / 测试 484 / static 125；验证快照与产物校验 |
| `docs/2026-12-31-engineering-debt-roadmap.md` | **工程债优化路线图（偿债框架 v1.0）**：债务盘点基线（规模/覆盖率 78%/mypy 3/except Exception 423/大函数 28）、度量→分级→还款→防新增+棘轮四步闭环、P0–P5 分期路线图、指标看板与治理节奏 |
| `docs/2026-12-31-p0-coverage-ci.md` | **P0 基座（二）coverage 接入 CI**：`test_runner.py --coverage`、CI test job 输出 `coverage report`（`fail_under=0`）、pyproject omit 过滤 shiboken 虚拟源（pyscript/signature_bootstrap/shibokensupport）、`tests/test_test_runner.py`（492 tests、78%） |
| `docs/2026-12-31-p1-mypy-juanjian-app.md` | **P1 第一批 mypy 扩到服务层**：`[tool.mypy].files` 3 → 15（`juanjian_app/` 12 模块）+ `juanjian_app.*` 严格模式；修 5 处类型；棘轮测试；mypy 0 错 / 493 tests |
| `docs/2026-12-31-p1-coverage-ratchet.md` | **P1 第二批覆盖率棘轮**：`tools/coverage_gate.py` + `tools/coverage_thresholds.json`（overall 79；secure_store 90 / review_export 88 / entity_resolution 92 / quickfind 89；`--tighten` 只升不降）；omit 7 个入口脚本（口径 79.65%）；CI 加门禁步；498 tests |
| `docs/2026-12-31-p1-ruff-rules.md` | **P1 第三批 ruff 扩规则**：`select = ["E","W","B","F"]` + `tests/*` 忽略 E402；清 145 条 E/W/B + 2 条 F821（`ocr_reader` 漏 `Optional`）；B905/B023/B904/B008 等逐项；**P1 三项全部完成**；499 tests |
| `docs/2026-12-31-p2-extract-entities-split.md` | **P2 第一批拆 `extract_entities`**：426 → 37 行；`_EntityBag` + `_cut_addr` + 5 个通道函数（均 ≤91 行）；特征测试 18 条快照 + 真实集数十 md/数千实体改前后一致；≥200 行函数 7→6；501 tests |
| `docs/2026-12-31-p2-scan-plan-split.md` | **P2 第二批拆 `scan_plan`**：254 → 29 行；`_ScanPlanner`（12 方法，全 ≤35 行）+ `_fill_page_px` / `_plan_coverage` / `_lines_inside`；特征测试 12 场景快照 + 原实现/拆分后输出逐字相等；覆盖率 79.65% → 80.44%（棘轮 79→80）；≥200 行函数 6→5；502 tests |
| `docs/2026-12-31-p2-theme-build-qss-split.md` | **P2 第三批拆 `build_qss`**：241 → 17 行；按 QSS 注释章节拆 9 个 `_qss_*` 段函数（≤60 行）；特征测试 6 种入参 sha256 + 9 段标题；浅色/深色各 9,296 字节逐字节不变；≥200 行函数 5→4；503 tests |
| `docs/2026-12-31-p2-build-report-split.md` | **P2 第四批拆 `build_report`**：221 → 30 行；`_ReportBuilder` 11 方法（全 ≤42 行）；特征测试 10 场景说明全文快照（冻结时间）+ 夹具 json；原实现/拆分后逐字相等；≥200 行函数 4→3；505 tests |
| `docs/2026-12-31-p2-quickfind-build-main-split.md` | **P2 第五批拆 `_build_main`**：211 → 17 行 + `_build_main_left/mid/right`（77/70/50）；特征测试真实 Qt 控件/布局树快照 + 40 属性绑定（夹具 json）；原实现/拆分后逐字相等；≥200 行函数 3→2；506 tests |
| `docs/2026-12-31-p2-rule-editor-dialog-split.md` | **P2 第六批拆 `RuleEditorDialog.__init__`**：210 → 31 行；`_build_ui` + 6 分区方法 + `_build_footer`（全 ≤38 行）；特征测试 3 组 state 控件树/绑定/同步状态快照（夹具 json）；原实现/拆分后逐字相等；≥200 行函数 3→1；507 tests |
| `docs/2026-12-31-p2-desensitize-split.md` | **P2 第七批拆 `desensitize`**：207 → 48 行；`_Desensitizer` 9 阶段方法（全 ≤35 行）；特征测试 12 场景 Result 快照（夹具 json）含扩展点调用轨迹；原实现/拆分后逐字相等；**≥200 行函数 1→0（清零）**；508 tests |
| `docs/2026-12-31-p2-large-file-split-desens-report.md` | **P2 ② 第一刀：输出层拆 `desens_report.py`**：417 行 / 248 stmts（`_ReportBuilder` + `build_report` / `build_map` / 阻断·范围口径）；单向依赖（只 import datetime），core 顶部重导出 13 名字同一对象；`desensitize_core` 4,638 → 4,249 行；新增 `test_desens_report_module`；515 tests |
| `docs/2026-12-31-p2-large-file-split-desens-rules.md` | **P2 ② 第二刀：规则层拆 `desens_rules.py`**：546 行 / 160 stmts（`RULES` 15 条 + 校验位 + `ROLE_WORDS`/锚点/表格词表 + `scan_md_tables`/`scan_table_cols` + `SURNAMES`）；单向依赖（只 import datetime / re），core 重导出 28 名字同一对象；`desensitize_core` 4,249 → 3,731 行；顺带清理注释残留真实户主名；新增 `test_desens_rules_module`；518 tests |
| `docs/2026-12-31-quickfind-ingest-ui-storm-fix.md` | **卷宗速查入库 UI 卡死 + 小窗弹跳修复**：清布局先 `hide()` 再摘父、`_drain_queue` 一轮只重建一次、`sha256_file` 按 (路径,大小,mtime) 记忆化、`ocr_review` 同类清理；回归 +6（`IngestUiStormTests` / `ShaCacheTests`） |
| `docs/2026-12-31-v0.12.0-release-notes.md` | **v0.12.0 发布说明**：隐私重建 Private（门禁/占位名/清理）、工程债 P0/P1 全清、P2 ① ≥200 行清零（7 批）、P2 ② 两刀（`desens_report` / `desens_rules`）、速查卡死修复；验证快照 518 tests / 80.67% / static 142 / 隐私门禁 0；离线包 / 发布目录已于 2027-01-01 重建（校验值见 §3） |
| `docs/2026-12-31-session-retrospective.md` | **本轮复盘**：v0.11.2/v0.11.3 发布 → 旧 Tk 退场 → 偿债框架与 P0/P1/P2 首战的全量交付表、数字变化、可复用做法、12 条踩坑、不足与自评 |
| `docs/2026-12-31-session-handoff-night.md` | 2026-12-31 晚间交接（**重建前**，旧历史）；501 tests / coverage 79.65% / mypy 15 / ruff E·W·B·F；v0.11.3 后 7 提交未发版；历史背景参考 |
| `docs/2026-12-31-session-handoff-late.md` | **最新交接（2027-01-01 更新）**：v0.12.0 已发布（历史二次清理为 3 提交：`4f99e8f` 基线 → `2f45f1e` tag `v0.12.0` → `6e6113b` 复盘）；隐私重建 + 门禁；全天交付（P2 ① 7 批清零 + P2 ② 两刀 + 速查卡死修复）；基线 518 tests / 80.67% / static 142 / 隐私门禁 0；**第一待办＝重建离线包（见任务书）**；其后 P2 ② 第三刀、门禁黑名单补漏、P3/P4/P5 与口径 |
| `docs/2027-01-01-privacy-incident-retrospective.md` | **2026-12-31 隐私事故复盘与整改报告**（全泛化表述）：触发/问题性质/处置（删库重建 Private、全仓清洗、占位名核验、缓存隔离、历史重建、门禁建设）/根因教训/固化规则/遗留事项（§六.1 离线包重建、§六.2 并行流程门禁） |
| `docs/2027-01-01-next-session-task-offline-package-rebuild.md` | **下一 session 第一任务书：从干净树重建 v0.12.0 离线安装包 / 发布目录（隐私安全第一）**——只认 `git archive v0.12.0`、零本机数据（`home` 仅 `models`）、便携 Python 3.11.15 重建 env/pii-env、构建后对包本身 `release_check --profile package` + `check_sensitive_content --root` + `7z t` + 解压复验、manifest 不写本机路径、验收清单与坑（**已完成 2027-01-01**，见下行报告） |
| `docs/2027-01-01-v0.12.0-offline-package-release.md` | **v0.12.0 发布目录 / 离线安装包重建报告（已完成）**：只认 `git archive v0.12.0` 白名单净化；发布目录 31,643 文件 / 3,622,655,075 字节；离线包 2,598,441,445 字节 SHA-256 `7d30b052…6fc89a0`；便携 Python 3.11.15 的 env/pii-env（hash 锁 121/23 包）+ 模型 17+10；`home` 仅 `models`、`tools` 最小集 5 文件、`docs/tests` 等开发面 162 文件不随包；验证：selfcheck 48/48（--check-hashes 49/49）、matrix 一致、qt_smoke 37/37、release_check package 0 项、隐私门禁 85 文件 0 项、7z 解压复验 + 安装器冒烟 48/48 |
| `docs/2027-01-01-clean-history-rebuild.md` | **2027-01-01 第三轮清理与历史重建**：复核残留占位化（字号/地址/15 位注册号/样本文件名/评测目录拼音名等）+ 真实语料统计指纹定性化（52 文件，仅注释/文档）+ 门禁扩容（164 摘要 + 带标签 15 位注册号规则）+ 历史重建为**单一基线**（tag `v0.12.0`，提交身份 `Benlogos`）；旧 hash 全部作废；旧离线包作废，已按新基线重打（见 `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`） |
| `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md` | **v0.12.0 离线包按第三次清史新基线重打（最终版）**：发布目录 31,642 文件 / 3,622,683,741 字节；7z 2,598,602,943 字节、SHA-256 `6058ffb6…6c17`；566/566 blob 一致；selfcheck 48/48 + 49/49、matrix、qt_smoke 37/37、release_check package、门禁 85/0、标记扫描 0、7z 解压复验、安装冒烟 48/48；旧 tag 版已删除；仓库恢复 Public |
| `docs/2027-01-01-privacy-blacklist-backfill.md` | **隐私门禁黑名单补漏（2027-01-01 下午）**：核实第二刀注释里 9 个历史真实户主姓名示例此前未进黑名单 → 补 23 条摘要（2-gram + 全名 3-gram），`_BLOCK_DIGESTS` 164→187；工作树 / `--history` 0 项、误伤 0；仅摘要无明文 |
| `docs/2027-01-01-p2-large-file-split-desens-verify.md` | **P2 ② 第三刀（Batch 13）：验证/自检层拆出 `desens_verify.py`**（277 行）：`_HIDE_FILL`/`_MANUAL_ACTIONS`/`_norm_manual`/`_manual_keep`/`_kept_by_user`/`_tolerant_re`/`_NUMISH`/`_still_present`/`verify_residual`；core 重导出 9 名字（同一对象）、单向依赖；`desensitize_core.py` 3,730 → **3,481** 行；契约测试 `tests/test_desens_verify_module.py`；全量 533 tests OK |
| `docs/2027-01-01-p2-large-file-split-desens-vocab-suspects.md` | **P2 ② 第四刀（Batch 14）：共享词表/姓名判定拆出 `desens_vocab.py`（228 行 / 17 名字）+ `find_suspects` 并入 `desens_verify.py`（→398 行）**；core 3,481 → **3,176** 行（-305）；单向依赖 `core → desens_verify → desens_vocab → desens_rules`；契约测试 `tests/test_desens_vocab_module.py`；全量 536 tests OK |
| `docs/2027-01-01-p2-large-file-split-desens-extract.md` | **P2 ② 第五刀（Batch 15）：抽取层整体拆出 `desens_extract.py`**（2,462 行 / 103 顶层名字：`Entity` + scan/通道 + `extract_entities`/`assign_codes`/`collect_def_aliases`）；单向依赖（re/bisect + desens_rules/vocab/verify）；core 3,176 → **788** 行；契约测试 `tests/test_desens_extract_module.py`；全量 539 tests OK |
| `docs/2027-01-01-p2-large-file-split-desens-replace.md` | **P2 ② 第六刀（Batch 16）：替换层拆出 `desens_replace.py`**（548 行 / 14 名字：`Result`/`_Desensitizer`/`desensitize`/spans/`collect_mark_spans`/`render_marks`）；单向依赖（bisect/re + desens_rules/report/verify/extract）；core 788 → **276** 行；契约测试 `tests/test_desens_replace_module.py`；全量 542 tests OK |
| `docs/2027-01-01-p2-large-file-split-desens-output.md` | **P2 ② 第七刀（Batch 17）：输出层拆出 `desens_output.py`**（155 行 / 3 名字：`run_file` / `_write_group_atomic` / `_same_text_file`）；`desensitize_core.py` 276 → **148** 行 = 纯兼容门面（7 个重导出块 + `__main__`，无顶层 def/class）；契约测试 `tests/test_desens_output_module.py`（4 项）；全量 546 tests OK |
| `docs/2027-01-01-p2-large-file-split-quickfind-ui.md` | **P2 ② 第八刀（Batch 18）：`ui_qt/quickfind.py` 3,544 → 2,477**；拆 `quickfind_util.py`（277 / 35 名字）/ `quickfind_view.py`（422 / 6）/ `quickfind_compare.py`（472 / CompareWindow）；本体 `QuickFindWindow` + CLI + 42 重导出；特征快照 `tests/fixtures/quickfind_split_snapshot.json` + `test_qt_quickfind_split_characterization.py`；契约 `test_qt_quickfind_modules.py`；全量 550 tests OK |
| `docs/2027-01-01-p2-large-file-split-main-window.md` | **P2 ② 第九刀（Batch 19）：`ui_qt/main_window.py` 3,243 → 290**；157 方法拆三混入类 `main_window_shell.py`（1,051 / 41 方法+常量）/ `main_window_tools.py`（963 / 51）/ `main_window_desens.py`（1,054 / 58）；本体 `__init__`+6 状态方法+`run_app`+重导出；特征快照 `tests/fixtures/main_window_split_snapshot.json` + `test_qt_main_window_split_characterization.py`；契约 `test_qt_main_window_modules.py`；**最大文件降到 quickfind 2,477（≤3,000 达成）**；全量 554 tests OK |
| `docs/2027-01-01-p2-large-file-split-quickfind-window.md` | **P2 ② 第十刀（Batch 20）：`ui_qt/quickfind.py` 2,477 → 184**；117 方法拆四混入类 `quickfind_window_shell.py`（722 / 29 方法）/ `quickfind_window_library.py`（737 / 30）/ `quickfind_window_search.py`（442 / 23）/ `quickfind_window_reading.py`（527 / 34）；本体 `__init__` + CLI 三函数 + 重导出；沿用 Batch 18 特征快照（夹具零改动）；契约 `test_qt_quickfind_window_modules.py`（方法数/MRO/白名单）；全量 557 tests OK；**>2,000 行只剩 `desens_extract.py` 2,462** |
| `docs/2027-01-01-p2-large-file-split-desens-extract-scan.md` | **P2 ② 第十一刀（Batch 21）：`desens_extract.py` 2,462 → 859**；扫描/清洗层 85 名字拆出 `desens_scan.py`（1,662 行：`Entity` + 姓名/机构/地址扫描与清洗）；编排层留 18 名字 + 顶部重导出 85 名（同一对象）；契约 `test_desens_scan_module.py` + 重写 `test_desens_extract_module.py`；**最大文件 1,957（≤2,000 达成）**；全量 561 tests OK；coverage 80.95% |
| `docs/2027-01-01-coverage-low-modules.md` | **Batch 22 覆盖率攻坚**：4 个新单测文件 / 67 tests（`test_mineru_core_units` 27 / `test_detars_cli_units` 13 / `test_detars_bridge_units` 19 / `test_ocr_review_units` 8）；`mineru_core` 36→92%、`detars_cli` 33→95%、`detars_bridge` 52→95%、`ocr_review` 55→99%；整体 **80.95 → 84.80%**；棘轮 overall 80→84 + 4 新模块阈值（门禁 4→8）；顺修 `ProgressTail._stop` 遮 `Thread._stop()`、两处 `io.open` 未关句柄；敏感门禁白名单 +2 占位；全量 628 tests OK |
| `docs/2027-01-01-coverage-batch23.md` | **Batch 23 覆盖率第二批**：3 新单测文件 / 40 tests（`test_redact_pdf_units` 17 / `test_desens_scan_extract_edges` 14 / `test_qt_quickfind_reading_units` 9）；`redact_pdf` 72→96%、`desens_scan` 83→90%、`desens_extract` 78→93%、`ui_qt/quickfind_window_reading` 73→90%；整体 **84.80 → 86.26%**；棘轮 overall 84→86 + 4 新模块阈值（门禁 8→12）；全量 668 tests OK |
| `docs/2027-01-01-coverage-batch24.md` | **Batch 24 覆盖率第三批**：5 个新单测文件 / 53 tests（`test_qt_main_window_tools_units` 19 / `shell` 7 / `desens` 12 / `test_qt_quickfind_search_units` 5 / `library` 10）；`main_window_tools` 66→98%、`shell` 75→99%、`desens` 77→99%、`quickfind_window_search` 82→100%、`quickfind_window_library` 85→97%；整体 **86.26 → 89.78%**；棘轮 overall 86→89 + 5 新模块阈值（门禁 12→17）；全量 721 tests OK |
| `docs/2027-01-02-coverage-batch25-widgets-ui.md` | **Batch 25 覆盖率第四批（最新报告）**：4 新单测文件 + 扩展 `test_tool_window_base`（41 tests）；`quickfind_compare` 84→100%、`tool_window_base` 77→100%、`widgets/{inputs,feedback,cards,buttons}` 60–74→100%、`ui_qt/app` 65→100%、`desens_rules` 75→100%；整体 **89.78 → 91.17%**；棘轮 overall 89→91 + 4 新模块（门禁 21）；修 `size` 动态属性撞 `QWidget.size` → `btnSize`（QSS 9296→9302 + 4 份特征快照）；全量 762 tests OK |
| `docs/2027-01-02-coverage-batch26-services.md` | **Batch 26 覆盖率第五批（最新报告）**：`juanjian_app/` 服务层 12 模块全部 100%（`test_app_services` +18 / `test_app_services_edges` 新 16，共 34 tests）；整体 **91.17 → 91.98%**；棘轮 +7 服务层模块（门禁 28）；`detars_service.parse_event_line` 删 2 行不可达分支；全量 796 tests OK |
| `docs/2027-01-02-session-handoff-batch26.md` | **2027-01-02 Batch 26 交接（下个 session 先读）**：Batch 25+26 汇总（75 新测试 / 19 模块 100% / 91.98% / 796 tests / 棘轮 91+28）；`btnSize` 口径与行为变化、2 处死代码、原生崩溃两型与处理、CI 偶发慢、待办（尾数可选 / P3 主线） |
| `docs/2027-01-02-ci-test-runtime-optimization.md` | **CI 单测时长治理报告 + 测试性能路线图（P4-T）**：根因 = 单进程 discover 下 Qt 测试累积 3 万+ widget，`setStyleSheet` 成本超线性（18→0.002s / 31010→48.7s）→ `test_runner.py --jobs 4` 一文件一进程 + `ThemeManager.apply` 幂等短路（单进程 581s→127s）+ `--timeout` 诊断；CI 单测 **15m45s → 53s–1m16s**、test job 19m→3m29s；`qt_leak_probe` 泄漏排行（top7 占 96.6%）；顺带定位偶发 900s 卡住模块 `test_qt_main_window_desens_units` |
| `docs/2027-01-02-coverage-tail-and-p3-except-audit.md` | **Batch 27–30 报告**：覆盖率尾数收口（整体 91.98→92.48%，100% 文件 27→38，阈值 28→36）；P3-1~P3-4：`except_audit` 审计/棘轮 → 未注记 374→0 → 收窄 443→**248**；`log_files` 统一日志路径+轮转 |
| `docs/2027-01-02-ci-test-runtime-retrospective.md` | **本次 session 复盘（10:05–15:05）**：22 提交交付表、数字轨迹（CI 单测 15m45s→60–76s、test job 19m→2m39s–4m46s、单进程 581→74s、widget 33,529→628、coverage 91.98→92.48%、except Exception 443→248）、9 条可复用做法、9 条踩坑、不足与下一步 |
| `docs/2027-01-02-ci-leakprobe-merge-and-coverage-batch31.md` | **leak probe 去重 + 覆盖率尾数第一~七批**：`qt_leak_probe --inner` 并入 `test_runner --jobs` 同一趟（`--leak-threshold 200`，CI 删独立探针步）；新增 10 个单测文件共 174 tests；`redact_scan` 82→99%、`review_controller` 82→100%、`ui_qt/{entity_review,ocr_review,preview}`→99–100%、`ui_qt/{dialogs,pdf_redact_dialog}`→100%、`desens_scan`→99%、`entity_resolution`→100%、`quickfind_window_{shell,reading}`→100%、整体 **92.48 → 97.05%**；棘轮 overall 92→97 + 10 模块（门禁 44）；顺修自检用例竞态 |
| `docs/2027-01-02-v0.13.0-release-notes.md` | **v0.13.0 发布说明（最新发布）**：2027-01-02 发布；v0.12.0 后 69 提交——P2 ② 拆模块收官（最大文件 1,957）、覆盖率 80.67→97.10%（44 门禁 / 1,036 tests）、P3 三项（except 443→248 / `log_files` 轮转 / 关键路径失败可见）、CI/测试提速（test job ~19m→2m48s）、`btnSize` QSS 修复；验证快照 + 产物校验（tag `v0.13.0` → `6b7ce3b`，离线包 SHA-256 `4f5ed3fb…17fb`） |
| `docs/2027-01-02-v0.13.0-offline-package.md` | **v0.13.0 离线包/发布目录构建与校验报告**：`JuanJian-v0.13.0\` 31,659 文件 / 3,622,756,879 B（随包源码 583 个与 tag 0 mismatch）；`卷见-v0.13.0-离线安装包.7z` 2,598,647,966 B；tag archive + 复用 v0.12.0 已校验 env/模型（依赖未变）+ 增量覆盖；selfcheck 48/48 & 49/49、qt_smoke 37/37、matrix 一致、release_check package 0 项（目录/解压）、敏感门禁 102 文件 0 项、7z t/解压一致；未重跑安装器冒烟（installer 未改）与 2 处既有注释标记 |
| `docs/2027-01-02-p3-5-failure-visibility.md` | **Batch 38 / P3-5 关键路径失败可见（P3 收口报告）**：248 条盘点→**9 处静默失败补出口**（`activity_log.note_error` 公共上报 + 5 处 oplog 包裹 / 历史页「读取失败」/ 主窗与速查状态保存恢复写 `gui_errors.log` / 手工清单读取失败留痕 / 命令面板检索失败显式条目 / 校正稿保存后刷新失败状态栏）；`except_audit LOG_ATTRS +note_error/append_log`；+5 tests→1,036；覆盖率 97.10% / 44 门禁过；**P3 三项验收全达成**；附并行会话 CI 优化的实测收益（全量+coverage 582.8s→55s，≈10.5×） |
| `docs/2027-01-02-p3-5-handoff.md` | **2027-01-02 P3-5 收口交接（最新，下个 session 先读）**：P3 全达成（248 / 日志轮转 / 9 处失败可见）；当前数字（1,036 tests、`--jobs 4` 39.5s、coverage 97.10%/44 门禁）；P3-5 改动清单与「失败可见」判断口径、lint/测试坑；待办（P4 `perf_bench` 主线 / P5 合规依赖 / 覆盖率尾数可选 / 未发版提醒） |
| `docs/2027-01-02-ci-test-runtime-handoff.md` | CI 测试模块交接（已被 `docs/2027-01-02-p3-5-handoff.md` 取代）：CI test job 现状（run 53262787047 4m46s，leak probe 101s 为第二大耗时）、已落地机制（test_runner --jobs / qt_leak_probe / qt_cleanup / theme 短路 / except_audit / log_files）、继续优化待办（probe 去重、覆盖率尾数大模块、P3-5、perf_bench、未发版）、口径与命令 |
| `docs/2027-01-02-session-handoff-batch25.md` | 2027-01-02 Batch 25 交接（上一版）：Batch 25 交付 + `btnSize` 修复口径 + 3 条新踩坑 + CI 状态 + 待办（Batch 26） |
| `docs/2027-01-02-session-handoff.md` | **2027-01-02 上午交接（Batch 20–24 汇总）**：P2 ② 十一刀收官（最大文件 1,957）/ 覆盖率 80.92→89.78%（棘轮 89 + 17 模块）/ 721 tests / static 181 py；CI 间歇超时风险、Batch 25 候选、未发版提醒、Qt 测试回收口径、常用命令 |
| `docs/2027-01-02-session-retrospective.md` | **2027-01-01 晚 – 01-02 凌晨 session 复盘**：5 批交付表（Batch 20 四混入类 / 21 desens_scan / 22–24 覆盖率三轮 67+40+53 tests）、数字轨迹（557→721 tests / 80.92→89.78%）、6 条可复用做法、9 条踩坑（敏感门禁白名单 / Qt 窗口 DeferredDelete 泄漏 / 快照日期掩码 / cp1252 / CI 超时 / 排障盲区）、不足与下一步 |
| `docs/2027-01-01-session-handoff-late.md` | **Batch 20–24 过程版交接**（已被 `2027-01-02-session-handoff.md` 取代）：逐批明细 + Qt 灰盒/覆盖率单测写法 + 踩坑；现行口径看新交接 |
| `docs/2027-01-01-session-handoff.md` | **2027-01-01 晚间交接（下个 session 先读）**：本 session 完成 Batch 13–19 + 隐私黑名单补漏；现状 **554 tests / coverage 80.88% / static 162 py / 最大文件 `ui_qt/quickfind.py` 2,477（≤3,000 达成）/ `desensitize_core.py` 148 纯门面**；待办（Batch 20 ≤2,000 目标 / coverage 低分 / P3–P5 / 真实卷宗 / 未发版提醒）+ 踩坑（Qt 快照别锁字体尺寸 / 混入类前提 / 打桩随迁 / AnnAssign） |
| `docs/2027-01-01-session-retrospective.md` | **2027-01-01 下午/晚间 session 复盘**：交付表（隐私补漏 + Batch 13–19 共 7 刀）、tests 530→554 / coverage 80.68→80.88% / core 3,481→148 / quickfind 3,544→2,477 / main_window 3,243→290 的数字轨迹、8 条可复用做法、9 条踩坑、未做事项 |
| `docs/2026-12-31-v0.11.2-release-notes.md` | **v0.11.2 发布说明（v0.11.1 后收口版）**：DeTars 透明加密 / user_keep 可选加密、旧 Tk 退役第一阶段、工具窗公共基类、Qt 归属归档补全（106 条/169 文件）、主体复核后台化、脱敏成组提交、Lucide 图标；验证快照与产物校验 |
| `docs/2026-12-31-tk-retirement-phase2.md` | 旧 Tk 退役第二阶段（删除）：旧 Tk 源码 10 个文件、纯 Tk 测试 11 个文件、混合测试去 Tk 用例保留核心逻辑、selfcheck 51→48、static_checks 146→125 个 py |
