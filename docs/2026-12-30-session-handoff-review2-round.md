# 2026-12-30 深夜交接：第二轮代码审查处理（19:15–22:10）

> 给下一个 session 看。先读本文，再按 §7 的顺序看三份主文档。
> **一句话现状**：第二轮审查 11 条 P1 + 用户反馈 5 项 + CI/Qt 冒烟/core P2 一批全部落地并本地提交（10 个提交），
> 全量 629 tests / qt_smoke 37 / static 140 / selfcheck 51 全绿；**没有 push、没有发版、CI test job 还没真跑过**。

## 1. 仓库现状

- 仓库 `<仓库目录>`，基线（接手时 HEAD）`b11fddd`（= v0.11.0 `175f4b5` + 图标 2 提交 + 复盘 1 提交）；`version.py` 仍是 **v0.11.0**。
- 当前 HEAD `731d82c`，`master` 领先 `origin/master` **13 个提交**（图标 2 + 复盘 1 + 本 session 10），**未 push**（维护者明确说"攒着一起推"）。
- 工作树干净；发布目录 `<发布目录>\JuanJian-v0.11.0` 与离线包 `卷见-v0.11.0-离线安装包.7z` 仍是旧代码（未重打）。
- 本 session 改动量：`git diff --stat b11fddd..HEAD` → 68 files, +4314 / −493。

### 本 session 提交（按时间）

| 提交 | 内容 | 对应文档 |
|---|---|---|
| `f3b62b5` | core：P1-1 导出闸门范围口径、P1-2 水印残墨+并档、P1-3 抽页解析防护、review_export 半截回滚 | `2026-12-30-code-review-2-assessment.md` |
| `6f6360d` | qt：P1-4~P1-10（托盘/日志按钮、规则回显、打码窗取消语义、OCR 校阅三条、速查切库/同名卷、复核忙碌态、退出协议） | 同上 |
| `1fb8a4e` | release：P1-11（安装器真白名单、release_check home allowlist、selfcheck Qt 44→51、单实例测试隔离）+ paths 统一 + main.py Qt 回退 | 同上 |
| `46a4982` | docs：审查评析 + 路线 | 同上 |
| `a292942` | quickfind：`on_refresh` 真重建索引（修「编辑校正稿无法保存→刷新→又叫放弃编辑」死循环） | `2026-12-30-ci-test-job-and-quickfind-refresh-fix.md` |
| `cac2242` | CI 护栏：ci.yml 新增 test job、`tools/test_runner.py`、ResourceWarning 零门禁（清 16 条）、static_checks 去假通过、锁覆盖直接依赖 | 同上 |
| `4bde555` | quickfind：主界面三栏改可拖 `QSplitter`（摘录:原页默认 1:1，比例持久化） | `2026-12-30-quickfind-main-split-and-qt-smoke.md` |
| `7be61bc` | `tools/qt_smoke.py`（主窗+三工具窗离屏真事件循环 37 项）+ CI 接入 | 同上 |
| `d7cdc07` | core P2 批次：DeTars 续跑校验、只读回退缓存清理/purge、一次性 CLI 不认引擎、OCR 缓存键带 scale+LRU、TrialRecorder 容错、迁移加锁、PdfPageRenderer 加锁+质量线索可取消 | `2026-12-30-core-p2-batch.md` |
| `731d82c` | 用户 5 项：canonical 放宽（修裁剪对话框点确定无效）、关于页作者+GitHub、侧栏「其他」贴底、操作指南弹窗、品牌副标题版本号 | `2026-12-30-user-fixes-canonical-guide-sidebar.md` |

### 验证基线（本轮收口，2026-12-30 22:00 本机）

| 项 | 数值 | 变化 |
|---|---|---|
| 全量 unittest（`tools/test_runner.py`） | **629 tests OK**，ResourceWarning **0** | 587 → 629（+42 回归），警告 16 → 0 |
| `tools/qt_smoke.py`（离屏，四场景子进程） | **37/37**（main 12 / entity 9 / ocr 7 / quickfind 9） | 新增 |
| `selfcheck.py` | **51/51** | 44 → 51（Qt 文件/PySide6/qwindows.dll/建窗） |
| `tools/static_checks.py` | 140 个 `.py`，0 问题 | 136 → 140；规则加强（字符串常量不算使用、函数内局部 import 也查、noqa） |
| `tools/release_check.py` repo / package | 通过（旧 v0.11.0 发布目录用新 package 口径也通过） | 黑名单+home allowlist 加强 |
| `tools/make_hashed_locks.py --check` | env 121 / pii-env 23，直接依赖全覆盖 | 新增覆盖校验 |
| `tools/make_release_matrix.py --check-files` | 通过 | 不变 |

## 2. 本 session 做了什么（按主题）

### A. 第二轮审查评析与 P1 全量处理（`f3b62b5` / `6f6360d` / `1fb8a4e` / `46a4982`）

- 复跑了报告 core 线 5 个探针（`review2-tmp/core/probe_*.py`），结论全部复现；11 条 P1 全部处理。
- **3 处修法与报告建议不同（评析文档 §1 有详述，别改回去）**：
  - P1-1 按「覆盖范围」判（`scope_gaps`：仅标注/仅主体/自定义清单/轻度档/手动关规则），不是报告的「硬敏感规则」；
  - P1-2 既并档（`_WM_GRAY_LO = _WM_DARK = 115`）又加残墨复核 + verify 查回退块；只做复核会让 0.45–0.48 灰阶全退黑块；
  - P1-3 没有 source-page 映射可还原 → 整本以外一律全页涂黑 + 告警；P1-6 渲染不可中断 → 禁取消 + 关窗确认「后台继续」+ 结果必回传。
- 顺手：导出半截回滚（exporting 占位+旧文件/旧清单恢复）、run_file/打码说明原子写、paths 统一（`ocr_layout.default_home`/`redact_scan._home_dir`/quickfind 状态路径走 `paths.home_dir()`）、`main.py` Qt 启动失败写 `home/logs/boot_error.log` 回退 Tk、工具子进程 stderr 落 `home/logs/tools/` 尾行回传。

### B. CI / 门禁护栏（`cac2242`）

- `.github/workflows/ci.yml` 新增 **`test` job**（windows-latest 40min）：`pip install --require-hashes -r requirements-env.lock.txt` → `pip check` → `python tools/test_runner.py` → `python tools/qt_smoke.py` → `release_check`。`static` job 原样。
- `tools/test_runner.py`：跑全量 unittest 并原样转出；失败或输出出现 `ResourceWarning` → 退出 1。
- `tools/static_checks.py` 加强：字符串常量不再算「用了导入」（只认 `__all__` 与注解字符串）；函数内（不钻嵌套 def）局部 import 也查；支持 `# noqa`。当场清掉 `install_offline._copy_one_dir` 一处多余 `fnmatch`。
- `tools/make_hashed_locks.py`：`--check` 增加 `check_direct_coverage`（锁必须覆盖 `requirements-*.txt` 每条直接依赖且版本一致）。
- `requirements-dev.txt` 加范围上界 `ruff>=0.6,<1.0` `mypy>=1.10,<2.0` 并注明未入锁；`docs/dependency-policy.md` 口径同步。

### C. 速查「刷新」真重建索引（`a292942`）

- 根因：`on_refresh` 只 `_reload_docs()` 从不重建；4 条保存拦截提示却都叫「点刷新重建索引」，编辑中刷新还走 `run_search→_confirm_leave_edit` 问放弃编辑 → 死循环。
- 修法：`_stale_index_plan()`（md sha 与索引不符 / 有更该用的稿（校阅台校正稿优先）/ doc_status 非 ok）+ `_rebuild_stale_indexes()`（关连接后逐卷 `index_document(force=True)`，只重切块不重跑 OCR）；编辑中先确认且文案说明会重建；4 条提示改成可落地指引；状态栏把重建结果与搜索拼在一起；`_confirm_leave_edit(reason)`。

### D. 速查三栏可拖 + 默认 1:1（`4bde555`）

- `main_frame` 从 `QHBoxLayout`（左右 `setFixedWidth(304)`）改 `QSplitter`（`main_splitter`）；左 min220/max520、摘录 min320、原页 min280；**不设 stretch 因子**；`DEFAULT_MAIN_SPLIT=(0.18,0.41,0.41)`、`MIN_MAIN_RATIOS=(0.12,0.25,0.22)`；`_clamp_main_split` 先抬下限再按 slack 缩放、和≈1(±0.01) 原样保留；`state["main_split"]` 持久化；`set_main_split`；`showEvent`/防抖 `resizeEvent`/`open_library` 后 `_apply_main_split`。

### E. `tools/qt_smoke.py`（`7be61bc`）

- 四场景独立子进程 + 真 `app.exec()`，默认 `QT_QPA_PLATFORM=offscreen`（可 `--platform windows`），`MINERU_HOME`/状态/合成 PDF 隔离在 `WB_TMP/qt_smoke`。
- 场景：`main`（视图/面包屑/日志按钮/主题/轮询/`shutdown_now`）、`entity`（demo 载入/候选/菜单/忙碌态守卫）、`ocr`（编辑保存/撤销不复活/翻页清当前项）、`quickfind`（入库→搜索→三栏≈1:1→进出编辑）。CI 已接入；`test_review2_qt_regressions.QtSmokeEntryTests` 到子进程跑 `--case main` 防脚本改坏。

### F. core P2 批次（`d7cdc07`）

- P2-5 DeTars 续跑校验（`.progress` 原子 JSON 快照 `{version,md_sha256,chunk_chars,total,done,part_lines}`；`_load_resumed` 核对，不符/旧格式作废重跑并告警；`detars_service.candidate_info` 兼容 JSON/旧数字）。
- P2-2 只读回退缓存：`page_cache.fallback_cache_root/fallback_cache_dir` 唯一口径（quickfind 委托）；`find_cache_dirs` 含 `<fallback>/页面缓存/<doc_id>`；`purge_quickfind` 清 `<root>/速查` + 回退目录。
- P2-6 `mineru_core._is_engine_cmd`：`mineru.cli.main` 只认 `server start` / `serve`，`parse/status/stop/config/show/list/info/version` 一次性子命令不算引擎。
- P3-1 `redact_scan` 缓存键 `(sha, scale)` + `OrderedDict` LRU 6；P3-2 `review_recorder` 全方法吞异常记 `last_error`；P3-5 `migrate_plaintext` 锁内重读（不能嵌套调 `secure_store.write_text`，同锁会超时）。
- 顺手 qt-tools #4：`ocr_review.PdfPageRenderer` 加锁+`close()`；`ui_qt/ocr_review` 质量线索线程代际/取消 Event，`_cleanup` 先取消再 join(3s)。

### G. 用户 5 项（`731d82c`）

- canonical 放宽：`entity_resolution.CANONICAL_RE` 2–40 字符（汉字/字母数字/中英文括号/间隔点/书名号/`- _ & .`/空格；换行制表非法）+ `normalize_canonical/is_valid_canonical/check_canonical`；`set_review_decision`、Qt `TrimSubjectDialog.confirm`/`on_custom_name`、Tk 两处统一；修「裁剪对话框点确定没反应」。
- 关于页：`version.py` 增 `AUTHOR="张清斌律师（Benlogos）"`、`REPO_URL="https://github.com/Benlogos/juanjian"`；AboutDialog 显示并可点（`anchorClicked→仅 http(s)`）。
- 侧栏「其他」：`Sidebar.add_footer_section()` 标题挂 `footer_layout`（贴底）；`main_window` 改调用。
- 操作指南：`ui_qt/dialogs.GuideDialog`（八节 HTML）；右上角菜单 + 命令面板「操作指南」；`_open_guide_dialog`。
- 侧栏副标题「本地 · 离线」→ 版本号（`version.__version__`）；`sidebar.brand_tag` 暴露给测试。

## 3. 关键口径（代码注释里也有，**别改回去**）

1. 导出闸门 `report_blockers` 含 `scope` 项；说明头三态（核心阻断 / 仅限当前范围 / 全范围通过）；`Result.level/disabled`。
2. 水印：`_WM_GRAY_LO = _WM_DARK = 115`；采纳前 `stubborn` 残墨复核；`verify` 查回退块落盘。
3. `LayoutDocument.is_full_document`；`find_parse_json` 只认整本；`scan_plan` 非整本→全页涂黑 `partial_layout`。
4. 打码窗：渲染不可中断 → 禁取消、关窗确认（后台继续）、代际丢弃旧事件、`on_done` 必回传（失败回 `{pdf:""}`）。
5. 退出：`_begin_shutdown` 后台线程（`cleanup_for_close`→join 解析线程→`core.stop`）→ `_check_shutdown_done`→`_finish_quit`；`cleanup_for_close` 先 WM_CLOSE 超时才 kill 并返回 warnings。
6. 安装器顶层白名单 `_TOP_ALLOW_DIRS`（assets/juanjian_app/licenses/ui_qt/env/pii-env/models/home）+ 根文件模式；home 只 `models` + 白名单配置；残留失败返回 False。`release_check` package 的 home 改目录级 allowlist；`user_keep.txt`/detars 候选/part/`索引.sqlite`/`OCR校正稿.md` 入敏感名。
7. 速查：`on_refresh` 必须真重建（`_stale_index_plan`/`_rebuild_stale_indexes`）；三栏 `main_splitter` 不设 stretch 因子；`DEFAULT_MAIN_SPLIT=(0.18,0.41,0.41)`。
8. DeTars `.progress` 是 JSON 快照（版本 2），`_load_resumed` 不认旧纯数字；`candidate_info` 两种都读。

## 4. 踩坑 / 可复用做法（下一个 session 少走弯路）

- **Git Bash heredoc 带中文/引号必炸**（`unexpected EOF`）：多行脚本/提交信息一律 Write 到 `F:/tmp/workbuddy/<任务>/` 再跑；或直接用 Edit/Write 工具改文件。`python -c` 里带中文+转义也易翻车，改用脚本文件。
- **Edit 工具对含中文的精确字符串替换很稳**；大段替换用 Write 落 patch 脚本再跑也行，但要断言 anchor 存在。
- `unittest discover` 不能加 `-t .`（tests 无 `__init__.py`）；全量跑用 `tools/test_runner.py`（自动设 `PYTHONDONTWRITEBYTECODE=1` 并卡 ResourceWarning）。
- 改 `paths.home_dir()` 口径后，测试里旧 `JUANJIAN_HOME` 补丁要改 `MINERU_HOME`（`test_redact_scan` 3 处已改）。
- `QSplitter` 设了相等 `setStretchFactor` 会在布局时等分重排，冲掉 `setSizes` 的默认比例；要按比例就**不设**或差异化设。
- 速查三栏比例 `_clamp_main_split` 不能只做「归一化」：先抬下限再按 slack 缩放；和≈1（±0.01）要原样保留，否则 `[0.2,0.5515,0.2486]` 读回来比对不上（测试踩过）。
- `secure_store.write_text` 内部自己拿 `FileLock(path)`：迁移工具里已在锁内时不要嵌套调它（会超时），用 `wrap_text + atomic_write_text`。
- `mineru.cli.main` 不能整体算引擎标记；按子命令区分（`server start`/`serve` 才算）。
- `static_checks` 现在会抓「函数内未用局部 import」和「只有字符串常量引用」；`# noqa` 可豁免。
- 离屏（offscreen）下中文字体显示为方块，是平台插件不加载系统 msyh 所致（预期）；要中文渲染用 `--platform windows` 真窗口。
- 抓离屏截图/校验位置：脚本里 `os.environ["QT_QPA_PLATFORM"]="offscreen"` + `MINERU_HOME` 指到临时目录，`QTimer.singleShot` 里 `win.grab().save(...)` 再 `app.quit()`。
- `pip install --require-hashes -r requirements-env.lock.txt` 本机沙箱不通 PyPI **未实测**（CI 首跑见真章）；ruff/mypy 本机没装（CI static job 跑）。

## 5. 待处理 / 未完成清单（按优先级）

1. **push 与 CI 首跑**（等维护者发话）：13 个提交未 push；push 后看 `test` job 能否装通 hashed lock 并跑过 629 tests + qt_smoke 37；留意 `test_dependency_governance` 里「已装 == 锁」在 actions/setup-python 环境下是否干净。
2. **发版**：维护者说"这轮任务做完再发"。建议 **v0.11.1 补丁版**并重打离线包（安装器/发布检查/自检口径/版本号都变了；离线包 2.75GB 仍超 GitHub 2GB 附件上限，走目录发布）。
3. **DeTars 候选/断点文件明文**（维护者已明确**暂缓**，留作待处理事项）：`.detars.json` / `.part.jsonl` / `.progress` 仍在 md 旁明文；改 `secure_store` 要 `detars_bridge`/pii-env 里的 CLI 两侧同步协议，面较大，等研究方案。当前靠 `.gitignore` + `release_check` 拦随包分发。
4. **user_keep.txt 是否加密**：程序根目录明文点名单（旧 Tk 同样直接读、用户可手改），需产品拍板；`secure_migrate`/`release_check` 已把它列敏感名。
5. **脱敏主稿+说明「成组提交/同名唯一名」**：单文件已原子写；成组一致性与重跑同名保护牵连产物命名约定，未做。
6. **Qt 交互 P2 剩余**（审查 qt-main/qt-tools 未做项）：批量脱敏时禁用映射/模型开关（或完成后自动重算）；`PreviewDialog`/菜单 `deleteLater`；主题 logo/InfoBar 点随主题；hover 对比度（`soft:hover`/`danger:hover` 深色不达 AA）；`StagePipeline` 键盘可达 + accessibleName；速查 UI 线程 join / 事件代际 / 分页文案 >50 条 / 对比窗放大后拖拽平移 / 进度卡控件泄漏 / 校正稿保存与入库串行；同构三窗抽公共基类。
7. **许可与资产归档**（审查中-9）：Qt 第三方归档计数与实物对齐（实际 27/43/79 ≠ 文档 27/45/85）、76 个 Qt6 DLL 归属补全或剥离未用模块、PySide6 NOTICE 书面要约期限/联系方式、图标资产出处入 THIRD_PARTY_NOTICES；对外分发前法务确认。
8. **Tk 退役**：`mineru_gui.py` 改名/归档、旧 Tk 同源问题（`quickfind_ui.py` 等）不再单独修。
9. **真实走查**（未做）：`python main.py` + 三工具窗真实卷宗手动过一遍（含本轮改的速查三栏拖拽比例、操作指南弹窗、关于页链接、裁剪合并带括号机构名）；真实 MinerU/DeTars 全流程未重跑。
10. 其他小项：`tools/ui_smoke.py` 仍只测旧 Tk（新 Qt 走 `qt_smoke.py`）；`static_checks` 不查 `if TYPE_CHECKING` 内的 import；`.progress` 旧格式迁移只读兼容。

## 6. 风险 / 限制

- CI `test` job 的 pip 装包步骤、qt_smoke 在 GitHub runner 上 offscreen 表现、`ruff/mypy` 新版规则——三项都只在本地逻辑上确认，**首次 push 才知道**。
- 离屏冒烟/截图不能替代真机视觉走查（字体、DPI 1.25/1.5、系统托盘交互）。
- 本 session 所有测试数字都是开发机（Python 3.11.9）结果；便携 3.11.15 未复跑。

## 7. 下个 session 接手顺序

1. 读本文 → `docs/2026-12-30-code-review-2-assessment.md`（评析/分歧/路线）→ `docs/2026-12-30-ci-test-job-and-quickfind-refresh-fix.md` → `docs/2026-12-30-quickfind-main-split-and-qt-smoke.md` → `docs/2026-12-30-core-p2-batch.md` → `docs/2026-12-30-user-fixes-canonical-guide-sidebar.md`（细节按需查）。
2. `cd <仓库目录> && git status && git log --oneline -12` 确认基线仍是 `731d82c` 或更新。
3. 快速自检：`./env/Scripts/python.exe tools/static_checks.py`、`./env/Scripts/python.exe tools/qt_smoke.py`；全量用 `./env/Scripts/python.exe tools/test_runner.py`（~5 分钟）。
4. 等维护者指令：push / 发 v0.11.1 / 继续 Qt P2 / 许可归档 / 真实走查。
5. 记忆文件：本 session 已更新 `MEMORY.md` 与 `2026-12-30.md`（含各批提交与口径）。
