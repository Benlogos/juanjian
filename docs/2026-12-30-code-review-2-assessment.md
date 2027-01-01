# 卷见第二轮代码审查 · 评析与改进路线

- 审查报告：`卷见-代码审查报告-第二轮-2026-12-30.md`（基线 `b11fddd`，`<仓库目录>` master）
- 本文不是复述报告，只写三件事：**我复跑了什么、哪里同意哪里不同意、这一轮改了什么/还留着什么**
- 本轮产出（`<仓库目录>` master，本地 3 个提交，未 push）：
  - `f3b62b5` fix(core)：P1-1/2/3 + 导出半截回滚
  - `6f6360d` fix(qt)：P1-4~P1-10
  - `1fb8a4e` fix(release)：P1-11 + paths 统一 + main.py Qt 回退

## 0. 一句话评析

报告的证据链是这一轮最值钱的东西：合成探针能复跑、行号对得上、连「已修好的」也逐条核过。我复跑了 core 线的 6 个探针（`report2` / `export_mark` / `export_partial` / `partial_parse` / `watermark` + 读码），**结论全部复现**；11 条 P1 全部认账并已修。

对报告**「怎么修」的建议有 3 处不同意**（P1-2 只做残留校验打不到根因、P1-3 建议的「按可靠映射还原页号」没有数据依据、P1-6 建议的「取消后不落盘」在线性渲染管线上做不到），对 **P1-1 的判断标准** 也换了口径（报告的「硬敏感规则」标准自相矛盾）。具体见下。

## 1. P1 逐条评析与处理

### P1-1 导出/说明闸门对模式与档位失明 —— 确认，但换了判定标准

- **复跑**：`probe_report2.py` 四条场景与报告一致（entity / hard / manual 的 `residual_off` 分别为 6 / 2 / 6，`report_blockers` 全 0，说明仍写「可与脱敏稿一起对外提供」）；`probe_export_mark.py` 走 `export_case` 得到 `manifest.status=verified`。
- **不同意的地方**：报告建议「只有 `mode==redact` 且本次档位覆盖全部**硬敏感规则**时才允许」。按字面，`level=hard` 时所有 hard 规则都是启用的 → 会被判成「覆盖了硬敏感规则」，与报告自己列出的「hard 档仍留车牌/案号」缺陷矛盾。真正要守的是**覆盖范围**，不是规则等级。
- **本轮修法**：`Result` 记录 `level` 与被关掉的硬/软规则；新增 `scope_gaps(res)`；`report_blockers` 增 `scope` 项（仅标注 / 仅主体 / 自定义清单 / 轻度档 / 手动关规则）；说明头改**三态**（核心阻断 / 仅限当前范围 / 全范围通过）；`export_case` 对 mark 阻断并用 `.标注` 命名；`preview_summary / stat_summary / format_stat_messages` 同步「仅限当前范围」；轻度档提示文案改对（原来写「姓名单位不换」，实际照样换）。

### P1-2 斜排水印 [115,120) 灰阶假擦除 —— 确认，但只做残留校验不够

- **复跑**：0.46/0.45 时 `wm_erased=4, wm_fallback=0, verify=True`，水印区仍留 3698/3884 个非白像素；0.44 才回退黑块。
- **不同意的地方**：报告建议「擦后框内残留≈0 校验，不满足回退黑块」。**只这么做的话，0.45–0.48 这段常见灰阶的水印会全部退回黑块**（安全，但把好端端的浅灰水印盖成黑块，可读性倒退）。根因是 `_WM_GRAY_LO=120` 与 `_WM_DARK=115` 之间留了一条缝。
- **本轮修法**：两件都做——① 下界并到深色阈值（`_WM_GRAY_LO = _WM_DARK`，不留缝）；② 采纳前做框内顽固残墨复核（彩色等擦不掉的像素超标就整条回退）；③ `verify` 增回退块落盘校验；④ 说明与 Qt 打码结果改报实际「擦净 / 回退黑块」数，不再报计划数。
- **实测**：0.45–0.48 全部擦净、水印区残留 0；0.44 及更暗稳定回退黑块。已写成连续灰阶单测。

### P1-3 抽页解析 page_idx 重排被当整本页号 —— 确认，但「按映射还原」没有数据依据

- **复跑**：3 页 PDF + `is_full_document=False` 的 2 页 layout → layout 第 1 页涂到 PDF 第 1 页（涂错块）、真正含敏感词的 PDF 第 2 页 `rects=[]`、第 3 页整页涂黑，`safe=True`。
- **不同意的地方**：报告建议「按可靠映射还原原页号」。查了 MinerU 4.5 的 JSON：`metadata.document.page_count` 是**重写后**的页数，没有 source page 字段——没有数据可还原。
- **本轮修法**：`LayoutDocument` 保留 `is_full_document`；`find_parse_json` 只认整本结果（只有抽页结果时返回 None，GUI 的 `needs_parse_guide` 会自动引导重新整本解析）；`align` 对非整本不画框；`scan_plan` 对非整本按「未覆盖」处理 → **全部页整页涂黑 + 告警**（`reason=partial_layout`）；`scan_candidates` 明确拒绝。

### P1-4 托盘恢复后再关窗隐身 / 日志按钮打不开 —— 确认，修法同报告

- `_ensure_tray` 每次进入托盘都 `show()`；`log_btn.clicked` 改接 `lambda`（`clicked` 带的 `False` 被当成「隐藏」）。补了托盘状态机（close→restore→close）与日志按钮点击回归。

### P1-5 规则编辑窗丢失已保存开关 —— 确认，修法同报告

- 构造末尾 `_sync_rules_for_level` 之后用 snapshot 回填**可交互**的勾选框；切档仍取档位默认（测试覆盖两条路径）。

### P1-6 PDF 打码窗取消是假的 —— 确认，但语义换了

- **复跑**：渲染中 `reject()` → 窗口关、busy 仍 True、输出 PDF 已写出、`on_done` 0 次。
- **不同意的地方**：报告建议「取消后不落盘」。`redact_pdf()` 是一次性 pypdfium 渲染循环，没有取消点——要真取消得把渲染重写成可中断的分页管线，属于大改，这一轮不做。
- **本轮修法（诚实语义）**：渲染中**禁用**取消 / 编辑规则；关窗走确认「关闭窗口（后台继续）」→ 窗口隐藏、后台跑完、结果**照常回调主窗**记 `_last_redact` / 日志 / 状态（失败也回传留痕）；任务代际丢弃旧事件。堵掉的是「以为取消了其实没有、还不留记录」，不是造一个假取消。

### P1-7 OCR 校阅台三条正确性回归 —— 确认，三条都修

1. `clear_current`：先丢内联编辑框、把正文框文本恢复原稿，再在 `_suppress_commit` 下重建阅读区与列表 —— 撤销后翻页 / 提交 / 关闭都不再复活改字；
2. 表格单击落到**具体单元格 id**（`_cell_id_at`），`_focus_element` 拒绝表容器 / 元信息 / 未知 id；
3. `accept_page` 只对真正 `accepted` 的样本记 `correct`，`_note_sample` 同时保护 `corrected` 与 `illegible`。
- 顺带修了同文件的 P2：翻页清「当前项」、已标 illegible 的格子显示「【无法辨认】」、同文本确认不把 illegible 归一为 accepted。

### P1-8 速查编辑中切库丢稿 / 同名卷串卷 —— 确认，修法同报告（+ 切库关对比窗）

- `open_library` 编辑中先 `_confirm_leave_edit()`；卷下拉改 `itemData` 存 `doc_id`，重名显示相对路径。
- 顺手做了 P2-13：切库时关闭对比窗（投屏泄露面）。
- 只改 Qt 版；Tk 回退版 `quickfind_ui.py` 的同源问题留给退役前统一（或随旧栈删除）。

### P1-9 主体复核忙碌态仍可改决策 —— 确认，用「禁改」封住快照错位

- 所有决策入口 `if self.busy: return`；busy 时表格禁用、右键菜单只给一条停用提示；`BusyDialog` 不能再被 X/Esc 关掉（只有 `_set_busy(False)` 放行）；busy 时关窗要确认。
- 没有另做 controller 深拷贝快照：既然 busy 期间改不了决策，导出渲染与敏感映射读的就是同一状态，「快照错位」的窗口已被封死。

### P1-10 退出绕过工具窗保存 / 退出确认漏项 / 停引擎卡界面 —— 确认，三层都改

- 退出确认改用 `lifecycle.busy_description`（补上 `desensing`、引擎 `busy`、DeTars 进程；原来主窗自己数漏了两项）；
- `cleanup_for_close` 对工具窗**先发 WM_CLOSE**（让 OCR 校阅台走 `closeEvent` 提交当前页、复核台写收尾记录），超时才强杀并把告警返回；
- Qt 主窗改成**后台线程收尾**（隐藏窗口 → 后台关工具窗 / 停引擎 / join 解析线程 → 完成后 `app.quit()`），告警写 `home/logs/shutdown.log`；
- 工具子进程 stderr 落 `home/logs/tools/`，异常退出把尾行带进日志/状态栏；`lifecycle.py` 补 `typing.Any`。

### P1-11 安装器块名单 / 发布检查可绕过 —— 确认，两处都改

- 复跑：`_copy_tree` 确实复制了 `案件材料/笔录.docx`、`home/cache`、`home/doclib`、`home/logs`。
- **install_offline**：顶层改**真白名单**（`_TOP_ALLOW_DIRS` + 根文件模式）；`home/` 只复制 `models` + 白名单配置；`user_keep.txt`、DeTars 候选 / part、校正稿、`索引.sqlite` 列入敏感名；复制后残留复核失败**直接判失败**（原来只 warn）；备份改为**所有路径都做**，清单补 `user_keep.txt`、操作记录、workbench_state。
- **release_check**：`home/` 改目录级 allowlist（只许 `models` + `config.yaml`/界面设置/保护设置/gui.json），`quickfind_state`/`workbench_state`/`events.jsonl`/`索引.sqlite`/`OCR校正稿.md`/`*.detars.json*`/`*.part.jsonl` 全进黑名单；`.gitignore` 补 `*.detars.json.part.jsonl`。
- **selfcheck**：文件清单补 `ui_qt/`、`juanjian_app/`、`*_qt.py`、`assets/icons`、`licenses`；环境补 PySide6 import、`qwindows.dll`、真建一次窗口；44 → **51 项**。
- **单实例测试**：`_acquire_single_instance(name=...)` 可传名，测试用独立 Mutex —— 机器上开着卷见不再把全量测试带红。
- **没做的**：`static_checks` 的「字符串常量就算使用」与锁只验格式，本轮没动——它们属于「门禁信号强度」，建议跟 CI test job 一起做（见 §3）。这点报告说得对，我认，只是排到下一批。

## 2. 顺手做掉的 P2 / P3

- 导出半截：`review_export` 改「exporting 清单占位 + 全量回滚 + 旧文件/旧清单原样恢复」；`run_file` 主稿/说明、打码说明改原子写；
- 路径统一：`ocr_layout.default_home`、`redact_scan._home_dir`、`quickfind(_ui/_qt)` 状态默认路径全部走 `paths.home_dir()`（MINERU_HOME）；顺带把 `test_redact_scan` 里还在用 `JUANJIAN_HOME` 的 3 处改掉；
- `main.py`：Qt 启动失败（PySide6 缺失/损坏）写 `home/logs/boot_error.log` 并回退 Tk；
- 工具子进程 stderr 落盘 + 尾行回传（tool_windows 支持每条记录自带 `log_path`）；
- OCR / 速查 / 复核的 P2 细节：见 §1 各条末尾。

## 3. 留给下一批（建议顺序，按「别再靠人肉门禁」优先）

1. **工程护栏**：CI 加 Windows test job（装 PySide6 跑无引擎单测）+ `tools/qt_smoke.py` 离屏冒烟 + 清 32 条 ResourceWarning + `static_checks`/锁校验「假通过」修掉 + 固定 dev 工具版本。（这一轮 609 项全绿仍只是本机证据。）
2. **core P2 剩余**：DeTars 续跑校验 md 哈希 / part 一致性；只读卷宗 fallback 缓存纳入清理与 purge；一次性 CLI 子命令（server status/parse/config）不再认成引擎；脱敏主稿 + 说明成组提交 / 同名保护；TrialRecorder 写失败不阻断；`recognize_pages` 缓存键加 scale；QC 质量线索线程独立渲染器 / 锁。
3. **Qt 交互 P2 剩余**：批量脱敏时禁用映射/模型开关（或完成后自动重算）；`PreviewDialog`/菜单 `deleteLater`；主题 logo/InfoBar 点随主题；hover 对比度；`StagePipeline` 键盘可达 + accessibleName；速查 UI 线程 join / 事件代际 / 分页文案 / 对比窗平移 / 进度卡控件泄漏 / 校正稿保存与入库串行；同构三窗抽公共基类。
4. **许可与资产**：Qt 第三方归档计数与实物对齐（27/43/79）、76 个 Qt6 DLL 的归属补全或剥离未用模块、PySide6 NOTICE 书面要约期限/联系方式、图标资产出处；对外分发前法务确认。
5. **Tk 退役**：定 v0.12 前收口（含 `quickfind_ui.py` 同源问题不再单独修）。

## 4. 本轮验证记录（本机，2026-12-30）

| 项 | 结果 |
|---|---|
| 探针复跑（core 线 5 个） | 修复前全部复现；修复后 report/export_mark/partial_parse/watermark 符合预期（0.45–0.48 擦净、0.44 回退；partial 全页涂黑）；export_partial 回滚后目录为空 |
| 全量 unittest | **609 项 OK**（原 587 + 22 新增回归；单实例用独立 Mutex 名） |
| selfcheck | **51/51**（+7：Qt 文件/服务层/入口/资源许可/PySide6/qwindows.dll/建窗） |
| static_checks | 138 个 `.py`，0 问题 |
| release_check | repo 通过（4 个密文提示）；旧发布目录 `O:/release/JuanJian-v0.11.0` 用新 package 口径仍通过 |
| 未做 | 真实卷宗 / 真实 MinerU 全流程走查；真机托盘点击；ruff/mypy（本机 env 未装）；CI 未跑 |

## 5. 需要拍板的三件事

1. 本地 3 个提交（`f3b62b5` / `6f6360d` / `1fb8a4e`）是否 push（master 将领先 origin 6 个提交，含图标 2 + 复盘 1）。
2. 下一批先做 **CI / 门禁护栏** 还是先做 **core P2**（我建议前者：这一轮所有「修好了」的证据都还只是本机脚本）。
3. 是否以 **v0.11.1 补丁版** 发（安装器、发布检查、自检口径都变了，建议重打离线包再发；否则用户手上的旧包仍走旧的块名单安装器）。

## 6. 补记（同日 20:40）：CI 护栏 + 速查保存修复

- 维护者 20:24 指令：4 个提交先攒着不 push；先做 CI 护栏并修卷宗速查的保存 bug；本批做完再发版。
- §3 第 1 项（工程护栏）已做掉大半：CI 新增 `test` job（hashed lock 装运行时依赖 → 全量单测 → release_check）；`tools/test_runner.py` 全量单测 + ResourceWarning 零门禁（16 处已清）；`static_checks` 不再把字符串常量算使用并查函数内局部 import；`make_hashed_locks --check` 补直接依赖覆盖校验。细节见 `docs/2026-12-30-ci-test-job-and-quickfind-refresh-fix.md`。
- 速查 bug：`on_refresh` 过去只重读索引不重建，而保存拦截提示全叫用户「点刷新重建索引」→ 死循环。现已让刷新真重建（`_stale_index_plan` / `_rebuild_stale_indexes`）、确认文案说明、4 条提示改成可落地指引；补 2 项回归。
- 验证更新：全量 **614 tests OK**、ResourceWarning 0、static 138/0、locks 直接依赖全覆盖通过。
- 仍留后续：`tools/qt_smoke.py`、core/Qt P2 剩余、许可归档、Tk 退役（§3 第 2~5 项）。
