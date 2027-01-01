# 卷见（JuanJian）代码审查报告

- 审查日期：2026-12-29（Asia/Shanghai）
- 审查方式：跨 harness 独立只读审查（AI 工作区 建的现场 → 独立审查工具 审查）
- 审查基线：`<仓库目录>`，`master`，**HEAD `05715cf`**（`chore: v0.9.1 收口…`，2026-12-29 18:42）；工作树干净，与 `origin/master` 同步
- 发布对照：`<发布目录>\JuanJian-v0.9.0`（当前源码已是 v0.9.1，高于该发布物）
- 结论一句话：**“基本能用”属实，“好用”和“可放心外发”还差一层安全/生命周期收口。** 不建议重写；技术选型总体合适，优先修下面 8 条 P1，再加最小工程护栏。

---

## 0. 先说明审查对象与路径差异

你给的 `<工作区目录>` 里是 **P0 原型、RAG 实验、调研文档、验收记录与截图**（`p0_*.py` 等），不是完整成品仓库；其中 `p0_case_adapter.py` 等还通过 `JUANJIAN_ROOT` 反向 `import` `<仓库目录>` 的 `desensitize_core`。真正的产品代码与 Git 历史在 **`<仓库目录>`**，本报告主要审查这里，AI 工作区 目录只作为原型/文档现场对照。

> ⚠️ 时间口径：审查期间另一个并行会话把仓库从 `2470214` 推进了 8 个提交并推到 `05715cf`（新增身份评测补强与 v0.9.1 收口）。本报告所有行号与数据以 **`05715cf`** 为准；之后若再有提交，行号可能漂移。审查前旧基线的 250 项测试也全绿，最终以新基线 259 项复核结果为准。

---

## 1. 实测基线（都是本机真跑，不是照抄项目自述）

| 项目 | 结果 | 备注 |
|---|---|---|
| `env\Scripts\python.exe -m unittest discover -s tests` | **259 项通过，0 失败，0 跳过**；约 67–69s | 退出码 0；但 stderr 有 **69,130 B / 958 行** 噪音：150 行 `invalid command name`、44 行 `application has been destroyed`、84 行 `ttk::ThemeChanged`、19 条 `ResourceWarning` |
| `env\Scripts\python.exe selfcheck.py` | **22 项通过 / 0 失败**，约 1.4s | 文件/双环境/模型/配置/快捷方式 |
| `tools\ui_smoke.py`（真实 Tk 事件） | **16/16 PASS，8.9s** | 但“隔离 home”没生效，见 P1-7；本次生成的含真实文件名截图已删除，未随报告交付 |
| `tools\eval_identity.py`（4 个内置合成案） | 分裂 14.29% / 误并 0% / 跨文件一致 85.71% / 覆盖 100% | 0.2s；`--json` 走管道时是 cp936 非 UTF-8 |
| 代码规模 | tracked Python 56 文件、33,818 行；根目录 31 文件 26,955 行 | `mineru_gui.py` 5,130 行、`workbench_ui.py` 3,259 行、`desensitize_core.py` 4,301 行 |
| 静态质量抽样 | `except Exception/BaseException` **384 处**，其中 **261 处**仅 `pass/continue`；≥100 行函数 27 个 | 裸 except 0；无 `eval/exec/pickle/yaml.load/shell=True`；无硬编码凭据 |
| 类型/依赖/门禁 | 函数完全标注率 13.1%；无 `pyproject.toml`、无 CI、无 ruff/mypy/coverage 配置、无 dev requirements | 运行依赖全部精确 pin |

---

## 2. 总评：好在哪、卡在哪

**做得好的（值得保留）**

- 功能覆盖非常完整：文档解析、主体复核、OCR 图文校阅、规则脱敏 + 可选 DeTars 模型、扫描件/PDF 打码、卷宗速查、操作记录、隐私设置，构成了一个真实可用的本地闭环。
- 产品针对性极强：脱敏规则、主体归并、原文/代号双视图、扫描件兜底涂黑、DPAPI、错误提示与注释都体现了对“律所卷宗场景”的理解，不是套壳 demo。
- 测试投入高于同类小工具：259 项真实 unittest（含真实 Tk、真实 DPAPI、中文路径与临时目录），22 项自检、16 项真实 UI 冒烟、可复现的合成身份评测基线；文档/AGENTS/交接材料完整。
- 技术选型克制：不用 Electron/云服务，全部本地；SQLite FTS5 做中文检索、DPAPI 做敏感产物保护、两个隔离 venv 跑 MinerU 与 DeTars，方向都对。

**核心判断：为什么“谈不上好用”**

不是功能缺，而是四类“信任感”问题：

1. **“我改的还在、我看到的 = 最终产物”不可靠**：OCR 段落改动不点“保存本页修正”就翻页/关窗会直接丢失（实测复现）；异步预览/自检与选项变化之间缺请求代际；脱敏说明/复核导出在仍含原文或残留时却按“可外发”口径呈现。
2. **长任务与进程生命周期不严密**：关窗不等待/不取消后台任务；解析取消和超时在子进程无输出时会失效，界面也没有取消入口；停止引擎按进程名识别，可能误杀本机其他 `llama-server`；速查切换卷宗时旧入库任务会写进新库。
3. **敏感数据保护边界有缺口**：DPAPI 只覆盖部分文件；旧明文映射的备份仍按明文留存；速查索引/页面缓存、工作台状态（含案件路径）明文；官方 UI 冒烟会读到真实输出目录。
4. **架构与工程化债让修复成本变高**：工作台是“巨型 Tk 继承类 + 跨模块访问私有符号 + 模块级全局”，核心生命周期几乎无测试；无 CI/lint/typecheck，靠人工回归。

| 维度 | 评分（主观，5 分制） | 依据 |
|---|---|---|
| 技术选型适配度 | 4.0 | 本地、离线、Windows 单机场景匹配；Tk 是合理取舍但代价在 DPI/可访问性/可测性 |
| 功能完成度 | 4.5 | 功能齐全且真的能跑，模板之外有行业细节 |
| 架构可维护性 | 2.5 | `WorkbenchApp(G.App)` + 55 处 `G._*` 私有访问；单文件数千行 |
| 代码质量 | 3.0 | 命名/注释/边界意识好，但宽泛异常吞噬多、超长函数多、状态与生命周期重复实现 |
| 测试质量 | 3.5 | 259 项全绿很难得；但引擎生命周期/安装/CLI 覆盖偏空，测试自身污染真实日志、69KB 噪音 |
| 隐私与安全 | 2.5 | DPAPI/残留自检/兜底涂黑思路好；但“可外发”口径、页覆盖、跨库任务、明文备份有明显的信任缺口 |
| 易用性 | 3.0 | Ctrl+K、F1、阶段条、空状态、操作记录好；但保存语义、长任务可控性、键盘/DPI/可读性拖后腿 |
| 工程化与发布 | 2.5 | 无 CI/pyproject/lint/type；依赖可复现与离线包净化靠手工；版本号多处硬编码 |

---

## 3. P1 高优先级（对外分发/大规模使用前建议先修）

### P1-1 OCR 校阅台：正文框修改不点保存，翻页/关窗静默丢失（已复现）

- 证据：`ocr_review_ui.py:489-523`（`goto_page` 只销毁/重建编辑器，按 `controller.decisions` 回填）、`794-801`（`_on_close` 只 `_finish_cell_editor`）、`847-854`（只有 `save_page`/Ctrl+S 才把段落框写回 controller）。
- 复现：在测试窗口编辑 `p0001-x0001` 后 `goto_page(2); goto_page(1)`，文本回到原值、决策仍为 `None`；编辑后直接关窗同样丢。
- 影响：长文校对改十几处后按 Alt+→ 翻页或关窗，修改全部白做且无提示——主流程数据丢失。
- 建议：抽出 `_commit_all_editors()`，在翻页、关窗、接受本页、标无法辨认、导出前统一提交；加 dirty 标记与关窗确认；补“编辑→翻页/关窗→再进入仍在”的回归测试。

### P1-2 “可外发”口径与脱敏说明/复核导出的真实内容不一致

- 证据：`desensitize_core.py:4043-4047` 顶部称“本文件不含被替换掉的原文，可随脱敏稿一起外发”（虽在下一句对“疑似未脱敏”作了例外说明）；`4132-4140`“点名保留”逐条列原文，`4182-4197`“疑似未脱敏”也列原文。`entity_review_ui.py:951-958` 确认框直接写“脱敏稿与脱敏说明（可外发）”；`review_export.py:73-77, 113-130` 只在“有待确认候选”时拦截，`leaks/residual_hard` 非空仍正式导出，只在 manifest 记 `completed_with_known_residuals`；`entity_review_ui.py:1006-1017` 导出完成仍提示“外发前必看”。
- 已实测：`manual keep` 一个手机号（合成号）后，`build_report()` 含该原号，且仍含“可随脱敏稿一起外发”字样；保留人名同样出现在说明里。
- 影响：用户相信界面“可外发”，把说明随稿发给法院/对方/同事，直接泄露被保留或疑似敏感值；有残留的稿子也能走“正式导出”。
- 建议：
  - 界面与说明统一改为条件口径：“仅当无点名保留、无疑似项、自检通过、无 leaks/residual_hard 时，脱敏稿+说明才可外发”；否则把保留/疑似清单拆成单独的“敏感附件”并强制确认。
  - `export_case` 在 leaks/residual_hard/suspects/kept 存在时默认阻止“正式导出”，或降级到 `待复核导出/` 并要求逐项确认；文件名与 manifest 状态显著标记。
  - 回归测试覆盖 keep、suspect、leaks、residual_hard 四种情况的文案与拦截行为。

### P1-3 扫描件打码不校验页覆盖；`verify()` 只看文字层，抽页/缺页/`style="box"` 都可能报 safe

- 证据：`ocr_layout.py:240-266` `find_parse_json` 在没有全本结果时会采用抽页解析；`redact_scan.py:1020-1028, 1118-1127` 只遍历 `hits_by_block`，从不校验 `layout.pages` 是否覆盖 PDF 全部页，缺失页不会进入任何处理；整本仍被栅格化后输出；`redact_pdf.py:443-463` `verify()` 只看“可提取字符数==0”；`redact_pdf.py:355-390` 的 `style="box"` 只画红框仍栅格化，文字层也被清空，却同样 `safe=True`。
- 影响：只做过抽页解析、或解析结果缺页的卷宗，未被解析的页面原文完整可见，但自检结论是“通过/安全”，拿到的是一份“带自检章”的漏打码文件；`box` 核验版在 API 层也会被当成 safe 成品。当前 GUI 只用 black 路径，但核心 API 没有护栏。
- 建议：打码前断言 layout 页集合 ⊇ PDF 1..N 且每页有可用块；缺失页报错或整页涂黑并告警；`verify` 接收 style/plan，确认每个命中至少落成一条已绘制矩形或整块兜底；`box` 模式强制 `safe=False` 并在说明/文件名显著标“未脱敏，仅核验”；`add_line_hits` 中矩形被裁空时计入残差并告警。

### P1-4 引擎进程识别过宽、解析取消/超时失效、成功判定看旧文件

- 证据：
  - `mineru_core.py:116-122` 的 `ROOT_MARKERS` 含通用 `"llama-server" / "llama_server"`；`178-217` 遍历所有名字含 `python`/`llama` 的进程，按 cmdline 子串匹配并收整棵子进程树；`313-316` 有匹配进程即判 `running=True`；`614-622` `stop()` 把 `engine_processes()` 的结果全部 `_kill`。本机若同时跑 LM Studio/llama.cpp 或其他 MinerU 安装，会被“停止/重启引擎”误杀；也可能被误判为“引擎运行中”导致解析连不上端口。
  - `mineru_core.py:1017-1038` 在 `for line in proc.stdout` 阻塞循环里才检查 `cancel` 与 `deadline`，子进程无输出时会永久阻塞；取消/超时只 `proc.kill()` 直接子进程，不杀树、不 `wait()`。`1059-1070` 以“输出文件是否存在”判成功：非零退出但旧 `out_md` 还在时仍返回成功，陈旧稿会被下游当本次结果。
  - `mineru_gui.py:2132-2160` 调用 `core.parse_file(...)` 未传 `cancel`，且解析期间禁用“开始解析”并锁住引擎启停，界面没有“取消解析”入口（核心其实已支持 `threading.Event`）。
- 影响：可能误杀用户其他推理服务；解析卡死或结果陈旧时界面无退出路径；一次 200+ 页首次 OCR 可长达约 5 分钟，用户只能干等或强关。
- 建议：按本安装的 exe 路径 + 端口监听 PID（或启动时落 PID 文件/进程组）识别与终止，只杀自己拥有的进程树；用独立 watchdog 检查取消/超时并终止进程树 + `wait`；要求 `returncode == 0` 且输出为新生成的唯一临时文件再原子替换；主界面增加“取消解析”并传递 Event。

### P1-5 卷宗速查切换库时的跨案污染风险与后台任务关闭问题

- 证据：`quickfind_ui.py:976-1017` 的 `open_library()` 只换 `self.lib`、关 UI 连接、清缓存，不取消/等待旧 `_ingest_worker`，也不清空 `jobs`；`1172-1202` worker 对每个任务读取**当前**的 `self.lib["root"]/["index_path"]`；`quickfind.py:993-994` 路径超出新 root 时回落到 basename。于是 A 库排队中的 PDF 会在切到 B 库后被写入 B 的索引与文本目录。
- 另：`quickfind_ui.py:1190` 取消参数写成 `self._cancel_evt if not self._cancel_evt.is_set() else None`，首次取消后后续任务收到 `None`，取消只生效一次；`1885-1922` `close()` 不 `set` 取消、不 `join` worker 就关 DB/缓存。
- 影响：跨案件内容污染/泄密（A 案文件出现在 B 案检索结果中）；关窗时后台线程仍可能写 SQLite/文本稿，进程退出被硬杀。
- 建议：每个入库任务入队时绑定库快照（root/index/text_dir）或 worker 代际 token；切换库前取消并 `join`（限时）旧任务、清空队列；始终传 cancel Event；`close()` 先取消 + 等待再关闭连接与缓存；补“切库时旧任务不写新库”的并发测试。

### P1-6 DPAPI 的保护边界不完整：旧明文备份、速查索引/页面缓存、工作台状态

- 证据：
  - `entity_resolution.py:53-76, 855-859`：保存时先 `shutil.copy2` 原样备份，再写密文。历史明文映射第一次加密保存时，正式文件变密文，但复制进 `备份/` 的最多 10 份仍是明文；界面文案（`workbench_ui.py:2578-2593`）称“旧明文文件下次保存自动转密文”，未提备份。
  - `quickfind.py:625-661, 790-800` 的速查索引 SQLite 存 `chunks.text` 等原文；`quickfind.py:579-604` + `page_cache.py:114-138` 的页面缓存 PNG 明文；`clean()` 只在“隐私与缓存”手动触发（`workbench_ui.py:2626-2680`），默认过期不会自动清。`secure_store.py:4-21` 的加密清单未覆盖它们。
  - `workbench_ui.py:1294-1314` 的 `workbench_state.json` 明文保存 `files/d_files` 全路径、`last_redact`（含 map/note 等）；`quickfind_ui.py:561-568, 583-599` 的状态明文保存 `recent_roots` 案卷目录。
  - 现场核查：`<仓库目录>\案件级实体映射.json`（159,766 B，2026-12-27）当前是**明文 JSON**（被 `.gitignore` 忽略，但真实躺在仓库根目录）；`_backup/` 还留有旧版明文 `eval/corpus_real/*.gold.json` 等真实评测资料（只查类型/大小/密文魔数，未读内容）。
- 影响：开启 DPAPI 后仍可能在同机其他账户、网盘同步、误拷 U 盘或整目录打包时泄露原文或案件路径；与用户对“默认加密”的预期不一致。
- 建议：备份前检测明文并在开启保护时转密文/跳过明文备份；速查索引/页面缓存纳入保护或自动过期清理；工作台/速查状态只存基名/哈希或用 `secure_store`；提供“一键加密/清理历史明文产物”的迁移工具并把边界写进 README；`.gitignore` 规则从仅根目录扩大到任意子目录的敏感文件名；发布/安装脚本用 allowlist 而不是手工排除。

### P1-7 官方 UI 冒烟/部分测试的隔离不成立，会读真实数据、写真实日志

- 证据：`mineru_core.py:27-30` 固定 `MINERU_HOME = os.path.join(MINERU_ROOT, "home")`，不读环境变量 `MINERU_HOME`；`tools/ui_smoke.py:40-48` 却只设 `MINERU_HOME=临时 home`、`MINERU_ROOT=仓库根`；`mineru_gui.py:1747` 构建脱敏页时自动 `on_d_scan(silent=True)`，扫描真实输出目录。探针：`core_home=<仓库目录>\home`，启动时 `d_files=8`，首屏截图列出了真实 `.md` 文件名（本次生成的截图目录已删除，未带入交付物）。
- 另：`tests/test_review_entry.py:63-71, 168-188, 254-258` 只 mock `Popen`，经 `mineru_gui.py:2587-2610` 实际打开并追加 `home/logs/review_ui.log`；本次测试窗口内该文件 mtime/大小发生变化（被 `.gitignore` 忽略，所以 `git status` 看不到）。
- 影响：分享 demo/评审截图时可能泄露真实案件文件名；测试/CI 会碰真实运行数据，并行测试互相干扰；跨环境时 `gui.json`/`workbench_state.json`/日志分散在两个 home，用户会丢现场。
- 建议：统一数据目录解析（单独 `paths.py`，明确 `MINERU_ROOT`/`MINERU_HOME` 语义并全模块一致）；冒烟/测试用隔离根（在 import 前设置）并禁用自动扫描真实输出；加断言“启动队列只含合成数据”“仓库目录（含 ignored 路径）无新增/无 mtime 变化”；清理或打码已有含真实文件名的截图。

### P1-8 主窗/子窗关闭无收尾：活跃任务被强杀、子进程可能遗留；长任务无取消

- 证据：`mineru_gui.py` 与 `workbench_ui.py` 全文没有 `WM_DELETE_WINDOW` 钩子（只有 OCR/复核/速查三个独立窗有）；`workbench_ui.py:3014` 菜单“退出”直接 `root.destroy()`；解析 worker 为 daemon（`mineru_gui.py:2141-2172`），DeTars 模型进程 `_model_proc` 只在“终止”按钮里终止（`mineru_gui.py:3980-4040`）；实体复核导出/载入 worker 也是 daemon（`entity_review_ui.py:940-946, 968-974, 1026-1045`）。
- 体验层面：底部状态栏写着“引擎常驻后台运行，关闭本窗口不会停止服务”（`workbench_ui.py:795-796`）——但只说了引擎，没有说明当前解析/脱敏/导出会被中断；引擎本身占内存很大（成品截图显示约 2.6GB），却**没有系统托盘，也没有桌面“停止引擎”快捷方式**（`make_shortcut.py` 只建“卷见.lnk”）。普通用户只能重新打开应用点“停止”或手工运行 `stop_launcher.py`。
- 影响：解析/导出中关窗会留下半截文件或孤儿进程；关窗后内存/GPU 仍长期被占，用户不知道为什么电脑变慢；这是“好用”层面最直接的扣分项之一。
- 建议：增加关闭协议：busy 时确认并说明影响；先取消/等待解析、终止并等待 DeTars 进程树、处理复核子进程；保存状态后再 destroy。产品上二选一：关窗时询问“停止引擎并退出 / 保持后台（托盘）”；若保留常驻，补托盘图标、停止快捷方式与显存/内存提示。

---

## 4. P2 中优先级（按主题归纳，细节在 `review-notes/`）

| 主题 | 问题与证据 | 影响 / 建议 |
|---|---|---|
| 多进程并发写 | 主窗与 OCR/复核/速查是独立进程（`mineru_gui.py:2619`），都写 `activity_log`；`activity_log.py:163-176` 是整文件读-改-写，`secure_store.py:223-235` 固定 `path + ".tmp"`，锁只是进程内 `RLock`；入口 `卷见.bat:17` 用 `start` 无单实例互斥 | 多开/同时操作会丢操作记录或 `.tmp` 互踩；建议单实例 Mutex + 跨进程文件锁（msvcrt/lockfile）+ 唯一临时名 + 原子替换，关键写入失败要提示而非静默吞掉 |
| 线程触碰 Tk / 预览过期 | 脱敏 worker 内调用 `self._d_opts(path)` 读取 Tk StringVar/BooleanVar（`mineru_gui.py:4637, 4447-4501`），运行中仍可改选项；异步预览完成无条件 `show_view("preview")`（`workbench_ui.py:2264`）且不校验请求代际；自检“重新运行”旧轮询写已销毁控件（`workbench_ui.py:2274-2336`，探针捕获 TclError） | 可能导致线程异常、界面切走被抢回、显示的是旧选项预览而实际脱敏用新选项（“看到的≠导出的”）。建议主线程快照 opts；结果带 request_id/opts 指纹；选项变更标 stale；自检/预览 after 可取消并校验控件存活 |
| 残留自检口径错误 | `desensitize_core.py:3820-3870` `verify_residual` 重扫不应用 keep，点名保留的手机号会被报成 `residual_hard`；`3869-3870` 的 `hard_hit - off_hit` 与注释“同时命中算真残留”相反，实测重叠命中时两个列表都被减空 | 制造假警报/漏报真残差；改为 keep 过滤 + `residual_hard = hard_hit`、`residual_off = off_hit - hard_hit`，补回归 |
| 速查排序漏结果 | `quickfind.py:1186-1211` 先 BM25 `LIMIT fetch=max(limit*5,80)`，再按页码/原样包含重排后截断 | 命中多时早页低 BM25 命中/应优先的原样命中被丢掉，`total` 与列表不一致；按页排序直接 SQL `ORDER BY rel_path,page,seq` 并分页，相关度模式把“原样包含”做成独立第一轮查询 |
| 打码内存峰值 | `redact_pdf.py:361-390` 把每页 RGB 位图都收进 `imgs` 最后一次性 `save`；A4 scale=2.0 约 6MB/页，多页原始像素约 1.3GB，编码峰值更高 | 长卷宗易 OOM/假死；改逐页写临时单页 PDF 后合并或分批写出，并给大页数提示/进度 |
| 安装与可复现 | `install.ps1:92-94, 108-118, 159-170` 无约束升级 pip、镜像重试无 hash、模型完整性只看单文件；`tools/install_offline.py:47-64, 117-137, 162-169, 187` 非 ASCII 路径整目录 `/E` 合并覆盖、无备份/确认，自检失败仍 return 0；`make_pii_model.py:53-60` 依赖锁 revision 但下载无 hash | 可能装出半截模型/不可复现依赖/覆盖旧 `home`，并可能把非净化目录里的真实案卷带进分发物；用锁文件 + hash、显式 allowlist、覆盖前备份、原样返回 selfcheck 退出码 |
| 异常吞噬与入口结构 | 384 处 `except Exception`，261 处仅 `pass/continue`；`mineru_gui.py:5088-5099` 用 `except Exception` 包住 `WorkbenchApp(root)` 的任何初始化错误并静默回退旧 UI（无日志）；`卷见.bat:17` 以脚本运行 `mineru_gui.py`，`workbench_ui.py:33` 又 `import mineru_gui as G`，生产中模块被加载两份（`__main__.App` 与 `mineru_gui.App`） | 真故障被伪装成旧界面；生产与测试类身份/全局状态不一致；`poll_review_windows` 每 120ms 的异常也被吞（`mineru_gui.py:5062-5065`）。建议单一入口（`main.py`/包入口）、只在 `ImportError` 时回退、错误写日志/弹窗；核心路径收窄异常并落日志 |
| 测试/门禁 | 69KB teardown 噪音、19 条未关闭文件 `ResourceWarning`（`tests/test_secure_store.py` 15 条等）、`workbench_ui.py` 9 处 `after(`/0 处 `after_cancel`；无 CI/pyproject/ruff/mypy/coverage/dev requirements；`mineru_core.py`、`ocr_review.py`、launcher、安装脚本无直接测试；`eval_identity --json` 走管道非 UTF-8 | 失败信息被噪音淹没，回归靠人工；建议最小 Windows CI + 零 stderr 断言 + ruff/compileall + 核心模块渐进 mypy + 封装隔离夹具 + 发布检查脚本 |
| 复杂度和可维护性 | 27 个函数 ≥100 行：`desensitize_core.py:2719-3144 extract_entities` 426 行、`mineru_gui.py:1417-1747 _build_desens` 331 行、`workbench_ui.py:1971-2271 _show_preview` 301 行、`mineru_gui.py:4213-4418 _manual_dialog` 206 行；`_now` 重复 4 份、`_sha/_atomic` 重复 3 份且实现有漂移 | 大函数拆成可测小块、抽 `fsutil.py`；设 Top 10 行数/复杂度只减不增预算 |
| 可访问性与高 DPI | `mineru_gui.py:265-380` 的 `_Pill` 是 `tk.Canvas` 只绑鼠标事件，无 `takefocus`/键盘激活/焦点环；`workbench_ui.py:92-194` `_NavItem/_StageChip` 同样；疑似项处理只右键/双击（`workbench_ui.py:2246-2262`）；仅主进程设 `SetProcessDpiAwareness(1)`（`mineru_gui.py:5082`），三个子窗 main 未设；`_StageChip` 200% 缩放时内容溢出 24px；主题对比度：深色 `ON_ACCENT #FFFFFF` on `ACCENT #818CF8`=2.98:1、on `GREEN #34D399`=1.92:1，浅色 `DIM_FG #8A94A6` on `NAV_BG`=2.95:1 | 键盘/读屏用户无法到达启动、添加文书、导航等主操作；高缩放/多屏下窗口发糊/截断。主操作改用可聚焦控件或给 Canvas 加 `takefocus`+Enter/Space+焦点框；统一 PerMonitorV2（含子进程）、按 DPI 算尺寸、调高对比度 token 并加 WCAG 断言 |
| 体验与细节 | OCR 表格首行既被当表头又被当数据行插入（`ocr_review_ui.py:533, 542-548, 577-598`，现有测试只断言 heading）；主题切换需重启（`mineru_gui.py:2884-2896`）；命令面板逐键同步读最多 8×3MB 文件（`workbench_ui.py:3062-3105, 3241`，合成热缓存探针 45–71ms/键）；质量线索在主线程跑整页 OCR（`ocr_review_ui.py:273-302`）；`make_shortcut.py:118-130` 路径直接拼进 PowerShell 单引号串；`drop_target.py:128-148` 失败分支可能留下已替换的 WndProc 未恢复；`mineru_gui.py:2640-2665` 工具窗 2.5s 内正常关闭会被报“启动失败（退出码 0）” | 与“好用”直接相关的低成本打磨：表头去重、主题即时生效/少重启、搜索防抖+后台线程+按(path,mtime,size)缓存、OCR 质量线索后台化、快捷方式路径转义用参数化/`EncodedCommand`、drop 失败先恢复旧过程、子窗正常退出判 `code==0` 记为“已关闭” |

---

## 5. 架构与技术栈评审

### 5.1 技术选型：总体正确，不建议换栈

| 层次 | 现状 | 评价与建议 |
|---|---|---|
| 语言/运行环境 | Python 3.11；Windows 10/11；便携 Python 运行时 | ✅ 适合单机本地工具；保留。代价是打包体积（离线包 2.7GB 主要来自模型/依赖，不是代码） |
| UI | Tkinter + 自绘 Canvas 控件（`_Pill`、`_Card`、`_StageChip` 等），无 Web 前端 | ✅ 轻量、零额外运行时、与 pythonw 打包简单；⚠️ 自绘控件带来 DPI、键盘可访问、主题即时切换和测试成本。保留 Tk，但把自绘控件收编为 `ui_kit`，补键盘/DPI 能力；不要继续零散写新 Canvas 按钮 |
| 文档解析 | MinerU 4.5.3（ONNX Runtime + Windows ML）+ 独立进程；两个 venv | ✅ 本地 OCR/版面分析能力强，子进程隔离方向对；⚠️ 生命周期管理（识别/取消/关闭/结果新鲜度）是当前最大风险源，优先补测试与协议 |
| 模型辅助 | DeTars-PII 通过独立 `pii-env` 子进程 + 主环境 DirectML 加速回退 CPU；跨 venv 拼 site-packages，全局替换 `ort.InferenceSession`（`detars_bridge.py:497-513, 527-574`） | ✅ 隔离与回退思路好；⚠️ ABI/版本升级脆弱，靠 exact pin 维持；建议维护兼容矩阵与升级冒烟，中期让模型侧显式接受 provider |
| 脱敏引擎 | 规则引擎为主 + 可选模型，纯 Python 单文件 4,301 行 | ✅ 规则可解释、可自检，适合法律场景；⚠️ “可外发”口径与残留自检需先修正；`extract_entities` 426 行建议拆规则族 |
| 检索 | SQLite FTS5 单字 + 二元组，配合 MinerU 坐标层定位原页；无需向量库/模型 | ✅ 对“记得原话找页码”这一核心需求，FTS5 更快更稳；RAG 不应为追潮流仓促上。先修排序截断与索引明文；AI 工作区 目录中的 `p0_rag_*` 仍是实验线，尚未并入产品 |
| 敏感数据保护 | Windows DPAPI（当前用户 + 应用熵）+ 原子替换 + 明文兼容 | ✅ 方向正确且轻量；⚠️ 覆盖范围、历史明文、备份/状态/索引需统一策略；界面“可外发”文案必须比底层更保守 |
| 打包/发布 | 双 venv、便携 Python、7z 离线包、手工同步 release | ⚠️ 工程化最薄弱一环：手工步骤、无依赖 hash、无 allowlist、无版本单一来源；建议脚本化“净化→打包→清单→安装→验证” |

### 5.2 最大架构债：`WorkbenchApp(G.App)` 的继承式巨类

- `mineru_gui.py` 5,130 行、`App` 125 个方法；`workbench_ui.py` 3,259 行、`WorkbenchApp` 84 个方法、覆盖 23 个基类方法、**55 处访问 `G._*` 私有符号**（`_Pill`×31、`_Card`×12 等）；业务方法（解析/脱敏/预览/导出）与 UI 构建混在同一个类里，测试需 monkeypatch `G.core.state`（如 `tools/ui_smoke.py:52-54`）。
- 生产入口还有模块双载问题：`卷见.bat:17` 运行 `mineru_gui.py` 作为 `__main__`，`workbench_ui` 再 `import mineru_gui as G`，会出现两份模块/两套 `App` 类；测试是先 import `mineru_gui` 再 import workbench，与用户入口不一致。加上 `main()` 把工作台构造异常静默回退旧 UI（`mineru_gui.py:5088-5099`），真实故障被藏起来。
- **这不是“必须重写”的理由**，但建议按增量路径解耦：
  1. 新入口 `main.py`（或包入口）只 import 一次，旧界面回退只捕获 `ImportError` 并记录日志；
  2. 先抽“无 Tk 的纯服务/状态层”：路径解析（`paths.py`）、任务运行器（取消/队列/after 清理）、引擎服务接口（`EngineService`）、文档队列、脱敏报告策略；UI 只订阅状态；
  3. 把 `G._Pill/_Card/_Tooltip` 等收编为公开 `ui_kit`，禁止跨模块访问 `_` 私有名；
  4. 长期让 `WorkbenchApp` 组合这些服务，而不是继续从旧 `App` 继承所有业务方法。先改最痛的 2–3 个流程（解析、预览/脱敏、清理），不要大爆炸式重构。

### 5.3 非功能面评审

- **隐私合规**：仓库 `LICENSE` 是 **AGPL-3.0**；MinerU 包元数据是 `LicenseRef-MinerU-Open-Source-License`（非普通 MIT/Apache）。如果要把工具/修改版分发给律所同事、其他机构或以后商业化，建议让负责人先确认 AGPL 与第三方模型许可证的义务（本报告不是法律意见）。至少补 `THIRD_PARTY_NOTICES` 与“内部使用/对外分发”边界说明。
- **依赖治理**：两份 requirements 顶层版本全部精确 pin 是优点；但传递依赖未锁、无 hash、安装脚本无约束升级 pip，长期不可复现。建议用 `uv.lock`/pip-tools 锁文件 + `--require-hashes`（或内部镜像）并固定构建工具版本；发布包记录依赖清单摘要。
- **性能**：检索本身是 ms 级亮点（验收与探针都支持）；慢点主要在“UI 渲染/同步读盘/整本渲染/主线程 OCR”，不是数据库或 Python 语言问题。优先：命令面板搜索防抖/后台缓存、打码流式渲染、速查按页排序下推 SQL、质量线索后台化。
- **测试**：现有 259 项测试对规则/UI 逻辑保护不错，但恰好**没覆盖这次发现的最危险路径**（`mineru_core` 生命周期、真实 launcher/安装、并发切库、OCR 翻页提交、关闭协议）。这解释了为什么“全绿”和“不好用”能同时成立。建议补“生命周期 + 并发 + 消息循环销毁后无噪音”的测试，比再堆普通单元测试更值钱。

---

## 6. 建议的优化路线图（给下一轮迭代排期）

> 以下是建议顺序与大致体量，不含代码改动（用户本次只要审查结论）。

### 第 0 批：先止血（约 0.5–1 天，风险最高、改动最小）

1. 清理/隔离历史明文敏感产物：根目录 `案件级实体映射.json`、`_backup/` 旧明文、`eval/` 未净化产物；把 `.gitignore` 敏感规则扩到子目录并写发布前检查脚本。
2. 改文案与导出闸门：凡含 kept/suspect/leaks/residual_hard，界面/说明不得称“可外发”；`export_case` 默认拦截或降级为待复核目录。
3. 修 OCR 校阅台：翻页/关窗/接受前自动提交正文框，加 dirty 确认；补回归测试。
4. 修残留自检：keep 过滤 + `hard_hit` 集合运算方向；补测试。
5. 冒烟/测试立即改隔离：`MINERU_HOME`/`MINERU_ROOT` 只指向临时目录、禁自动扫描真实输出；先补“启动队列只含合成数据”断言。

### 第 1 批：安全与生命周期（约 2–4 天）

1. 扫描件打码页覆盖校验 + `verify` 接收 style/plan；`box` 强制 `safe=False`；`add_line_hits` 空矩形计入残差。
2. 引擎识别改为“本安装路径 + 端口 PID/进程组”，只终止自有进程树；解析用 watchdog 检查 cancel/deadline，要求 `returncode==0` + 新临时文件原子替换；界面加“取消解析”。
3. 速查：job 绑定库快照；切库前取消/join/清队列；cancel Event 全程携带；`close()` 等待 worker；`sort="page"` 下推 SQL。
4. 关闭协议：主窗 `WM_DELETE_WINDOW` 统一收尾；DeTars/解析子进程终止并 wait；busy 时确认；补系统托盘/“停止引擎”快捷方式与显存/内存提示。
5. 多进程写：单实例 Mutex + 跨进程文件锁 + 唯一临时名；操作记录写入失败要可见。

### 第 2 批：可维护性与工程护栏（约 1 周）

1. 单入口 `main.py`、移除模块双载、`main()` 仅捕获 `ImportError` 并记录 traceback。
2. 抽 `paths.py`、`fsutil.py`、`ui_kit` 与任务运行器；主线程快照 opts；异步结果带 request_id/opts 指纹；取消并登记 after 回调；自检重跑代际校验。
3. Windows CI + `pyproject.toml` + ruff + compileall + 核心模块渐进 mypy + 关键模块 coverage 底线；stderr 零容忍（Tk 报错/ResourceWarning）；发布前 `release_check` 脚本。
4. 安装/离线包：锁文件 + hash；模型按 selfcheck 同清单校验；安装 allowlist、覆盖前备份、selfcheck 失败返回非 0；版本号单一来源（`version.py`）。
5. 打码渲染流式化 / 长任务进度；命令面板搜索防抖与后台化。

### 第 3 批：从“能用”到“好用”（约 1 周，按用户反馈排序）

1. 可访问性：Canvas 控件键盘可聚焦/可激活/焦点环，疑似项 Enter/菜单键操作；Tab 闭环冒烟。
2. DPI：主进程 PerMonitorV2 + 子窗口统一设置，控件按字体测量而不是硬编码像素，150%/200% 截图冒烟。
3. 主题对比度达 WCAG；主题切换即时生效（至少即时重绘当前窗）；抽屉随缩放/模态化；工具窗正常早退不误报。
4. OCR 表格表头去重；行数/列宽与长文本渲染优化；主页“下一步该做什么”更显性、工具间跳转更顺。
5. 若要把 RAG 实验线产品化：先在独立分支用带标注的评测集证明优于 FTS5 速查，再决定是否引入向量检索；不要把 `p0_rag_*` 原型直接混入主仓。

---

## 7. 值得肯定的具体点（评审中核实）

- 线程边界纪律总体清晰：worker 主要经 `queue.Queue` 回主线程，`_poll()` 每 120ms 消费；拖放 `WndProc` 回调只入队；主窗接管 `report_callback_exception` 落盘 `gui_errors.log`（`mineru_gui.py:1013-1043, 5054-5066`）。
- 脱敏核心的“抽取→区间消歧→统一编号渲染→双层自检”方向正确；`secure_store` 的 DPAPI 信封/明文兼容/`os.replace`/锁设计整体扎实；测试数据全部合成，仓库历史中没有真实卷宗被提交（`git ls-files` 无 json/pdf/密钥产物；真实产物都在 ignored 目录，但请看 P1-6/P1-7 的清理建议）。
- 扫描件打码“宁多盖不漏盖”的整块兜底、无文字层/仅水印层拒绝、导出前对敏感映射的确认提示，产品安全意识是好的——问题主要在边界校验与文案口径。
- 工程文档与注释密度高：README/AGENTS/docs 交接清楚，关键取舍写明原因；自检 22 项、UI 冒烟 16 项、合成身份评测可复现，这在单人维护的项目里很难得。
- 性能上速查引擎/切块/FTS5 已是亮点（多页实测重开 <1s、检索 ms 级）；只需修排序语义和索引保护，不必推倒重来。

---

## 8. 附：审查材料与复现

- 详细分项记录（只读，不含真实卷宗内容）：
  - `review-notes/arch.md` — 架构/生命周期/工程化 17 条
  - `review-notes/core.md` — 核心逻辑/隐私安全/性能 12 条
  - `review-notes/ui.md` — UI/UX 12 条与冒烟/探针证据
  - `review-notes/quality.md` — 测试/静态度量/工具链
- 可复现脚本：`review-tmp/core/verify_findings.py`（合成手机号/保留项验证）；原始输出见 `review-tests-latest.log`、`review-selfcheck.log`、`review-tmp/quality/`。
- 说明：本次为遵守“只审查不改代码”，未修改 `<仓库目录>` 任何文件，审查结束时 `git status` 干净；测试/冒烟运行产生的临时文件在 `<工作区目录>\review-tmp` 与 `review-notes`；`review-assets/ui-smoke` 因含真实文件名已删除。
- 评审局限：未用真实卷宗启动完整解析/脱敏模型/扫描打码全流程（避免触碰真实数据）；涉及 GUI 的复现基于真实 Tk 事件循环 + 合成 md，DPI 为 `tk scaling` 模拟；部分多进程/并发/大卷内存结论来自代码路径与数据量估算，修复时建议先用合成大卷做一次真机回归。

*报告完。*
