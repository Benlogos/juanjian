# 2027-01-02 leak probe 合并 + 覆盖率尾数第一批（Batch 31）

- 时段：2027-01-02 16:47–17:4x（紧接 CI 测试时长治理 session）
- 仓库：`O:\mineru`（`Benlogos/juanjian`，master）；提交：`6936ceb`（leak probe）+ 本批覆盖率提交

## 1. leak probe 去重（§3 第 1 项，最大单点）

背景：CI test job 里 `qt_leak_probe` 会把 90 个模块再跑一遍（101s，比单测 70s 还久）。

做法（同一趟执行）：
- `tools/qt_leak_probe.py`：`--inner <module>` 改为真正跑 unittest（结果输出到 stderr，
  按 `res.wasSuccessful()` 返回 0/1；老版本恒 0 且吞输出），stdout 最后一行打 `PROBE_JSON:`；
  只有该模块加载过 `PySide6.QtWidgets` 才取 `allWidgets()` 计数（非 Qt 模块零额外导入）。
- `tools/test_runner.py`：`--jobs` 子进程改走 `qt_leak_probe.py --inner <module>`
  （带 `--coverage` 时 `coverage run --parallel-mode --source=. tools/qt_leak_probe.py --inner ...`）；
  `build_module_cmd(..., probe=True)`；`parse_leak()` 从子进程输出解析 `PROBE_JSON` 汇总；
  新增 `--leak-threshold N`（默认 0=不门禁），任一模块超阈值 → 退出码 1；
  `parse_args` 返回 5 元组 `(extra, coverage, jobs, timeout, leak_threshold)`。
- `.github/workflows/ci.yml`：删掉独立探针步，改
  `python tools/test_runner.py --coverage --jobs 4 --leak-threshold 200`。
- 离线排查仍用 `tools/qt_leak_probe.py --jobs 4 --top 15`（CLI 保留）。
- 测试：`tests/test_test_runner.py`（探针命令组装 / parse_leak / 门禁正反例 / CI 接线断言）+
  `tests/test_qt_leak_probe.py`（`--inner` 失败必须非零）。

本地实测：并行 90 模块 37.3s（widget max 159 / 合计 631）；带 coverage 50.8s（max 158 / 625）。

## 2. 覆盖率尾数第一批（§3 第 2 项起步）

新增 2 个单测文件、48 tests：
- `tests/test_redact_scan_units.py`（38）：OCR 引擎缓存、`_ocr_image` 归一化、
  `_get_engine`（假模块注入，不加载真实模型）、缓存 LRU、`_norm_map/_raw_to_norm/_char_weight`、
  `_locate_text_block` / `_locate_by_direct_matches` / `_find_occurrences` 二次容错边界、
  旋转/瓦片/裁剪缓存、`_plan_block` 兜底分支、`_retry_unmatched` 空裁剪/片段覆盖/二次读法、
  `scan_plan` lines=None、`redact_scan` 默认输出路径与 `mineru_core` 导入失败兜底。
- `tests/test_review_controller_units.py`（10）：空状态路径、过期候选拒绝、录制器事件、
  保存/载入/备份恢复、前缀裁剪无文档分支、名称建议阈值、出现级改派（跨组/同组/独立主体/
  分配/清除）、渲染成功与异常录制。

结果：
- `redact_scan.py` **82% → 99%**（仅剩 4 行：1 行不可达防御 + 3 行兜底分支）
- `review_controller.py` **82% → 100%**
- 整体 **92.48% → 93.49%**；全量 92 模块全绿 + 新增 48 tests；ResourceWarning 0；widget 泄漏 max 158。
- 棘轮：overall **92 → 93**（`--tighten`），并新增 2 个模块阈值
  `redact_scan.py: 95` / `review_controller.py: 90`（门禁 36 → 38 项）。
- 验证：Ruff / `static_checks` / `coverage_gate --show` 全通过；并行走 `--leak-threshold 200` 通过。

## 2b. 覆盖率尾数第二批：`ui_qt/entity_review.py`

新增 `tests/test_qt_entity_review_units.py`（25 tests，合成演示数据 + 弹窗全部打桩）：
- 早期守卫（裸对象调用 `_refresh_decision_buttons/_apply_filters`）、详情无样本/偏移回退/无匹配链接、
  裁剪前后缀展示、证件证据为空提示、出现级菜单（建议项/已建独立主体）与 `occ:` 链接点击；
- 出现级改派成功/同组文案/忙碌守卫/异常降级、独立主体新建/分配/清除各分支；
- 候选右键菜单（无选择/正常/其他近似名称子菜单动作触发）、列表右键菜单（忙碌/无效/越界/正常）；
- 批量保留（忙碌/证件核对跳过/候选消失/单条异常）；
- 打开卷宗、载入/保存/恢复映射的忙碌、二次确认取消、空选择、取消选择、标签异常、worker 异常；
- `_ask_trim_dialog` 本体与裁剪只保存/合并/异常降级；预览旧窗关闭与信号连接异常兜底；
  导出守卫/取消/目录为空/worker 异常/预检阻断强制导出异常；`_open_dir` 三分支；
- 操作记录（无变化提前返回、取消裁剪防御分支、写盘异常吞掉）；身份核对/合并/自定义名/拆分守卫与取消；
- `closeEvent` 忙碌/未保存/确认三分支、`_on_cleanup` 录制器异常；`build_controller` 映射/试验目录；
  `run_app`/`main` 入口（打桩应用与主窗）。

结果：`ui_qt/entity_review.py` **83% → 99%**（仅剩 `if __name__ == "__main__"` 1 行）；
整体 **93.49% → 94.39%**；全量 93 模块绿灯（50.5s，widget max 158/625）；
棘轮 overall **93 → 94**，新增模块阈值 `ui_qt/entity_review.py: 98`（门禁 38 → 39 项）。

## 2c. 覆盖率尾数第三批：`ui_qt/ocr_review.py`（+ 修 main_window_shell 自检用例抖动）

新增 `tests/test_qt_ocr_review_units.py`（32 tests，合成 Markdown + FakeRenderer，弹窗全部打桩）：
- `_ocr_page_lines_for_quality` 包装调用；`ClickableCard/Label` 鼠标/键盘事件、`OcrTextEdit.focusInEvent`；
- 抽查样本缺失元素、质量线索已存在/元素缺失跳过；视图状态摘要不符、落盘异常；质量线索无提示、
  异步页不存在、取消事件已置位/计算完发现取消；收藏读写解析脏值、落盘异常、取消收藏、清旧页签 hide 异常；
- 列表选择越界、选中行触发定位；阅读区 hide 异常与同步尺寸异常；表格已修正单元格显示、伪表格元信息只读卡；
  表头 labels 与 Shift 滚轮 delta=0；单元格双击守卫/内联编辑分支；`eventFilter` 早退与失效回调；
  Tab 相邻格缺失/空矩形回退；销毁编辑框两处异常；`_finish_cell_editor` 文本读取失败/正常提交；
  改回原稿撤销、无法辨认原样确认；`_commit_all_editors` / `_has_unsaved_edits` 读取异常与元素缺失兜底；
- 热键当前项守卫、`_cell_id_at` 三个早退、`_focus_element` 元信息/同元素、`_advance_to_next_pending`
  跨页与列表异常、`_goto_first_pending` 跨页/异常、列表标题无控件/无线索、`on_sample` 无元素、
  `goto_element` 缺失/跨页、`_note_sample` 初始化与统计异常/不抹平已修正结论、`mark_illegible` 守卫、
  `clear_current` 守卫/编辑框恢复异常；
- 操作记录无法辨认明细/无变化/写盘异常；导出结果旧窗关闭异常；`open_export_dir` 兜底与失败；
  轮询质量按钮异常与清理 join/旧导出窗异常；`build_controller` 坐标层异常；`run_app` / `main` 入口。

顺手修 `tests/test_qt_main_window_shell_units.py` 自检用例的固定 sleep 竞态：改为轮询等待
「全部通过」文案（原 `time.sleep(0.25)` 在并行负载下偶发漏掉 200ms 定时器 tick，导致
`main_window_shell.py:1035` 偶发未覆盖、100% 阈值门禁抖动）。

结果：`ui_qt/ocr_review.py` **89% → 99%**（仅剩 `if __name__ == "__main__"` 1 行）；
整体 **94.39% → 95.12%**；全量 94 模块绿灯（52.1s，widget max 158/625）；
棘轮 overall **94 → 95**，新增模块阈值 `ui_qt/ocr_review.py: 98`（门禁 39 → 40 项）。

## 2d. 覆盖率尾数第四批：`ui_qt/dialogs.py`

新增 `tests/test_qt_dialogs_units.py`（8 tests，合成规则表 + 假 secure/cache/core 模块）：
- `RuleEditorDialog`：删除选中自定义词、手工清单空词/空输入早退、`apply` 回调与结果状态；
- `OutputDirDialog`：`core_module=None` 延迟导入分支、当前固定目录读取异常、浏览目录回填、
  保存写入异常提示；
- `PrivacyDialog`：用户清单加密状态读取异常（初始化 + 刷新两处兜底）、已开启文案、
  DPAPI 不可用两处提示与点击早退、缺 `set_user_keep_encrypted` 能力、开关保存失败回退与提示、
  转换失败 + 回退失败组合、缓存目录扫描异常、空缓存 `clean_all`、历史明文迁移取消/成功/
  含错误/底层 OSError；
- `AboutDialog`：版本号空时导入模块、链接 toString 异常、`webbrowser.open` 异常、非 http 忽略；
- `ModelAssistPromptDialog.ask` 执行与销毁。

结果：`ui_qt/dialogs.py` **89% → 100%**；整体 **95.12% → 95.50%**；
全量 95 模块绿灯（50.1s，widget max 158/625）；新增模块阈值 `ui_qt/dialogs.py: 100`（门禁 40 → 41 项）。

## 2e. 覆盖率尾数第五批：`ui_qt/pdf_redact_dialog.py`

新增 `tests/test_qt_pdf_redact_dialog_units.py`（9 tests，假 redact/scan 模块 + 关闭单次定时扫描）：
- `redact_module=None` 延迟导入、`_launch` 线程异常回传、扫描三类失败（OCR 失败/通用异常/无扫描模块）；
- 保留切换（忙碌、无选中、空 raw、加入/移除）、`clear_kept` 守卫、编辑规则忙碌/回调；
- `start_redact` 忙碌/无候选守卫、确认取消、worker 异常；
- 轮询旧代际丢弃、空候选提示、失败事件；隐藏态完成/失败回调异常兜底；
- 水印擦净+回退计数展示与 repolish 异常；`done` 定时器停止异常；渲染中 `reject` 转 `close`、
  普通 `reject` 作废任务；`closeEvent` 已允许关闭分支。

结果：`ui_qt/pdf_redact_dialog.py` **81% → 100%**；整体 **95.50% → 95.81%**；
全量 96 模块绿灯（60.4s，widget max 158/625）；新增模块阈值 `ui_qt/pdf_redact_dialog.py: 100`（门禁 41 → 42 项）。

## 2f. 覆盖率尾数第六批：`ui_qt/preview.py`

新增 `tests/test_qt_preview_units.py`（12 tests）：
- `preview_summary`：desensitize_core 导入失败兜底、scope_gaps 非空（仅限当前范围 + 范围未全覆盖）；
  `suspects_lines` 跳过坏条目；`alias_rows` 标注模式 spans 不足/空原文/回退 originals（含坏条目、
  空原文、×n 计数）；`preview_markers` 零宽命中与重复命中去重；`cell_text` 非空元组；
  `locate_in_edit` / `locate_any` 空针与未命中守卫；
- `PreviewDialog`：非 dict 疑似条目归一化、实体/疑似选中守卫、`apply_rule_action` 空词、
  疑似菜单（无控件/无命中/空词/正常 exec 收尾）、实体菜单空 raw 与右键事件（无效索引/菜单空/正常）、
  编辑规则回调与无回调。

结果：`ui_qt/preview.py` **87% → 100%**；整体 **95.81% → 96.11%**；
全量 97 模块绿灯（61.5s，widget max 158/631）；
棘轮 overall **95 → 96**，新增 `ui_qt/preview.py: 100`（门禁 42 → 43 项）。

## 2g. 覆盖率尾数第七批（四模块打包）：`desens_scan` / `entity_resolution` / quickfind shell+reading

新增 3 个单测文件共 40 tests：
- `tests/test_desens_scan_units.py`（17）：姓名/括号定义词、地名快照停尾字、左扩（序数「第」/括号内）、
  普通机构/经营主体重复与代词跳过、`_take_brand/_loose` 边界、`_org_left` 顶层前缀、`scan_orgs`
  短名/括号写法补记/原文不存在（自定义 `str.__contains__`）与特殊机构跳过、跨行修复机构名、
  机构头尾裁剪、`_alias_ok` 国名/地名/行政区拒收、`_strip_org` 国名残渣、地址后缀别名、
  `_prune_risky_alias` 空/标点/机构续字/高频词剔除、后置称谓与 17 位证号水印扫描跳过、
  无冒号角色词（表格标签/签署兜底/顿号并列/400 条上限）。
- `tests/test_entity_resolution_units.py`（13）：备份列表空路径/目录缺失、备份读失败、加密写失败清理、
  明文复制与超额备份清理、后缀/编辑距离、`ResolvedGroup.fixed`、DSU 同根、重复文档/空 entity、
  证件冲突、证件样本跳过与上限、`confirmed_reviews` 缺档案跳过、`resolve` 跨 kind/分离/冲突/
  人工合并错误、`_build_doc_entities` 无 refs、`CaseRegistry` 版本/代号类别/fixed、
  `_split_pair` 无主体/缺快照/新 id、非法决策、空裁剪、出现级主体被引用不删。
- `tests/test_qt_quickfind_tail_units.py`（10）：状态读写异常与防抖非法值、空态最近列表 hide 异常、
  三栏比例默认/守卫/拖动/保存、query_input 下键与主窗快捷键/拖入拖放、轮询关闭守卫、
  closeEvent 对比窗异常；阅读混入取消守卫/警告弹窗/保存校正稿全部分支（文件缺失、PDF 缺失、
  空行不匹配、无改动、读失败、摘要变、索引异常/表格行/文本不符、写回失败、命名失败、写盘失败、
  重建索引失败、成功后搜索异常）与显示原页图异常兜底。

顺带再次稳定 `test_qt_main_window_shell_units` 自检用例：按 gen1 先放行并等一个 tick 丢弃、
再放行 gen2，消除两个 worker 入队顺序竞态（此前 `main_window_shell.py:1035` 偶发漏覆盖）。

结果：
- `desens_scan.py` **90% → 99%**（仅剩 1 行防御性不可达）；`entity_resolution.py` **93% → 100%**；
  `ui_qt/quickfind_window_shell.py` **92% → 100%**；`ui_qt/quickfind_window_reading.py` **90% → 100%**
- 整体 **96.11% → 97.05%**；全量 100 模块绿灯（61.9s，widget max 158/637）
- 棘轮：overall **96 → 97**，`desens_scan 90→99` / `entity_resolution 92→100` /
  `quickfind_window_reading 89→100`，新增 `quickfind_window_shell:100`（门禁 43 → 44 项）。

## 3. 下一步（§3 剩余）

1. 覆盖率尾数：`quickfind_window_reading` 已 100；剩余少量：`desens_extract`（28 miss）/
   `review_export`（19）/ `quickfind_window_*` 其他已高覆盖；可考虑 P3-5 或 `perf_bench`。
2. CI 观察：leak probe 合并后 run 已绿（3m32s，原 4m46s）；后续 run 确认新阈值稳定。
3. P3-5 关键路径失败可见；P4 `perf_bench`；P5 合规演练；未发版（离线包仍 v0.12.0 基线）。
