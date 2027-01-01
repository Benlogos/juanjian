# B3 好用与能力批（B3-1 / B3-2 / B3-3 / B3-5 收口；B3-4 / B3-6 / B3-7 评估记录）

- 日期：2026-12-29 晚
- 基线：`<仓库目录>` `master`（接在 B3-8 依赖治理 `8e53782` 之后）
- 说明：本批不改版本号、不同步 release/离线包、未 push。

---

## 1. B3-1 可访问性与高 DPI（`eb124fb`）

| 项 | 落地 |
|---|---|
| 自绘控件键盘可达 | `ui_theme.make_focusable`（takefocus + FocusIn/Out 焦点标志 + Enter/KP_Enter/Space 激活）与 `focus_ring`；`_Pill` / `_TabChip` / `_Toggle` / `_Choice` / `_Select` / `_TermChip`（Enter/Delete 移除）/ `_NavItem` / `_StageChip` 全部接入；`_Select` 激活时动态取 `_pop`；`_Card` 是纯容器不设焦点 |
| 疑似项键盘操作 | 疑似未脱敏画布/行支持 Enter / 菜单键弹出处理菜单（`_pv_suspect_key_menu`），`_pv_suspect_menu` 支持键盘坐标 |
| PerMonitorV2 | `ui_theme.enable_dpi_awareness()`：`SetProcessDpiAwarenessContext(-4)` → `SetProcessDpiAwareness(2)` → `SetProcessDPIAware` 逐级回退；主进程与 OCR 校阅/主体复核/卷宗速查三个子窗 `main()` 统一调用 |
| 按字体测量 | `_StageChip` / `_NavItem` / `_TabChip` 用 `ui_theme.measure_text` 实测字宽定尺寸（`tk scaling` 200% 时自动变宽，不截断）；`_Pill` / `_Toggle` / `_Choice` / `_TermChip` 原本已按 Font.measure |
| 抽屉 | `_wb_drawer_factory` 跟随主窗 `<Configure>` 重算位置与尺寸（540–620 宽、贴右、小窗不越界）；`winfo_viewable` 时 `grab_set()` 模态；Esc 与 Configure 绑定登记 funcid，销毁时逐个 `unbind(seq, funcid)` 精确解绑（删掉会误伤其它弹层的 `unbind_all`）；打开后焦点移入抽屉 |
| WCAG 对比度 | `ui_theme.relative_luminance/contrast_ratio/wcag_pass`；深色 `ON_ACCENT` 改深色字 `#0F1115`（白字在 ACCENT/GREEN 上仅 2.98/1.92:1 → 现 6.33/9.83:1）；浅色 `DIM_FG #8A94A6→#64708A`（2.95→4.8+）、`GREEN→#0B7A5A`、`NAV_IDLE_FG→#586478`；`test_theme.py` 对两套主题各 20 组 token 对断言 ≥4.5:1 |
| 主题即时生效 | `ui_theme.sync_loaded_modules` 同步已加载界面模块 token 副本 + `retheme_widget_tree` 就地换色（控件选项/Canvas 图元/Text 标签/自绘控件重绘，颜色值歧义按 surface 优先消歧）→ 空闲时 `on_set_theme` 即时重绘当前窗（不重建、不丢状态）；忙碌/有抽屉弹层时回退“重启生效”并提示。`_Pill._styles()` / `_StageChip._colors()` 改为每次绘制现取模块 token |

测试：`tests/test_accessibility.py` 16 项（8 个自绘控件键盘+焦点环、Tab 遍历、字宽随 scaling、DPI 函数、抽屉缩放/Esc 精确解绑/实时换肤/忙碌回退），`test_theme.py` +2 对比度类 4 项；顺带修 `workbench_ui.py` 两处非法转义 docstring。`ui_smoke` 19/19（含 Tab 控件的真实窗口点击流程）。

## 2. B3-2 体验细节（`e5a0d12`）

| 项 | 落地 |
|---|---|
| OCR 表格首行不重复 | `_table_header_plan` 返回 (列标题, 是否用首行当表头)；首行当表头时跳过数据行（数据先行表仍保留两行）；`_table_header_labels` 保持兼容 |
| 命令面板搜索 | 按键立即出命令/最近/历史（不读盘）；正文搜索 90ms 防抖 + 后台线程 + 队列轮询回填；`_wb_load_search_text` 按 `(path, mtime_ns, size)` 缓存全文（≤32 份）；过时请求按代际丢弃；窗口销毁清理定时器 |
| 质量线索后台化 | 拆分 `_quality_compute`（纯计算，可后台）与 `_quality_apply`（主线程写状态/刷新列表）；按钮走 `run_quality_check_async`（禁用按钮 + “正在生成…” + 40ms 轮询），同步 `run_quality_check` 保留给脚本/测试 |
| 子窗异常接管 | `ui_theme.install_error_handler(root, app_name)`：写 `<home>/logs/gui_errors.log` + `showerror` 提示；OCR 校阅/主体复核/卷宗速查 `main()` 安装 |
| make_shortcut | 路径参数化 `build_spec(root, desktop, pythonw, lnk_name, icon)` + CLI `--root/--desktop-dir/--lnk-name/--pythonw/--icon/--dry-run`；PowerShell 改 `-EncodedCommand`（UTF-16LE Base64），中文/单引号路径不被拆坏；`_psq` 单引号双写 |
| drop_target | `_DropTarget.restore()` 回写原 WndProc；`enable_drop` 钩子校验失败或抛错都先恢复再返回 False，不留半接管状态 |
| 工具窗早退不误报 | 既有 `_check` 退出码 0 记“已关闭”逻辑保留；`test_workbench_ui` 已覆盖（卷宗速查 已关闭）；本批未改逻辑 |

测试：新增 `tests/test_b3_2_details.py` 7 项（缓存键、防抖后台回填、异常日志、子窗接线、EncodedCommand 往返、dry-run、拖放恢复），`test_ocr_review.py` +2（表头不重复/数据先行），`test_review_enhancements.py` +1（异步质量线索不阻塞 <120ms）。

## 3. B3-3 卷宗速查 v1.2（`e5f1d0f`）

- **页码范围语法**：`quickfind.extract_page_range` 支持 `p:3` / `p:3-5` / `页：3-5` / `page 2`（多片段取并集，只留范围无关键词给提示）；命中元信息/状态栏显示 `p:3-5`。
- **近似错字提示**：`quickfind.near_hits` 依次去掉 1 字/2 字取相邻子串做原样重搜；0 命中时结果区列出近似写法条目（可点重搜）；部分匹配（mode=or）时在结果顶部加“稿里可能是「…」/按此重搜”提示条，不覆盖原结果。
- **F3 查找下一个**：`F3` / `Shift+F3` 在结果里循环跳下一条/上一条命中。
- **带框截图复制**：`make_hit_crop` 按块级 bbox 裁图并画琥珀框（无框整页，超 1800 缩略）；`copy_image_to_clipboard` 纯 ctypes 写 CF_DIB；摘录工具条新增「复制带框截图」按钮。
- **解析缓存命中进度文案**：P2 已实现（“读取缓存稿（已有解析稿，直接建索引）”），本批确认无需再改。
- 实体别名：依赖案件级实体映射与速查库的稳定关联（当前速查不读映射、跨案隔离），本版不做。

测试：`tests/test_quickfind_v12.py` 6 项；quickfind 全套 65 项通过。

## 4. B3-5 DeTars 深化（`3283f3e`）

- `detars_bridge.provider_plan/describe_provider_plan`：显式给出请求设备、采用 provider、可用列表与原因；`detars_cli` 启动日志打印 `provider 计划：请求 … → 采用 …`。
- `default_chunk_chars()`：`JUANJIAN_DETARS_CHUNK`（800–12000，默认 4000），`detars_cli --chunk` 默认跟随；`run_model(chunk_chars=None)` 取默认。
- `tools/detars_smoke.py` + `docs/detars-compat.md`：静态 11 项（双环境 Python 小版本一致、主/辅环境 onnxruntime 与 provider、DirectML.dll、pii 包、主环境 Python 加载 detars_pii+sentencepiece 的 ABI、模型 10 文件齐全、provider 计划）+ 合成文本 GPU/CPU 推理逐条对比。本机实跑 **12/12 通过**（auto 2 条逐条一致；耗时受模型加载主导：GPU 4.0s / CPU 2.9s）。
- 量化 / 定向推理：属权重与行为变更，记为观察项（见 compat 文档 §5），未启用。

测试：`test_detars_runtime.py` +2（provider_plan / chunk 环境变量）、`tests/test_detars_smoke.py` +3。

## 5. 本批评估后暂缓的项

| 项 | 状态与原因 |
|---|---|
| B3-4 OCR/扫描尾巴 | **已后续单独完成**：多页并发落地并真卷实测（OCR 85.49s→44.21s，1.93×，两万余行逐条一致）；行列带缩小按 P1.3 标定结论继续不启用（数百条条带全高）；字符级置信度保持观察。详见 `docs/2026-12-29-b3-4-scan-concurrency.md`。 |
| B3-6 身份评测驱动 | **已后续单独完成**：新增 2 条同文书共现候选规则（同后缀高相似 / OCR 残本包含），候选 185→204，有候选分裂主体 31/32（剩 1 个严重 OCR 异写姓名），误并仍 0；详见 `docs/2026-12-29-b3-6-identity-candidates.md`。 |
| B3-7 可选低优先 | **已按反馈完成自绘标题栏**：新增 `ui_theme.TitledToplevel` 并接入 9 个自定义弹窗/浮层；独立三窗收编（维护者选不做）与 XLSX/图片未列需求不做；详见 `docs/2026-12-29-b3-7-titlebar.md`。 |

## 6. 验证快照（2026-12-29 晚）

| 项 | 结果 |
|---|---|
| `tests/` | **399 项 OK**（B3-8 时 365 → +16 可访问性 + 7 体验 + 6 速查 + 3 DeTars 等；含既有全套） |
| `selfcheck.py` | 44/44（`--check-hashes` 45/45；未改依赖/锁，矩阵不变） |
| `tools/static_checks.py` | 86 个 .py，0 问题 |
| `tools/ui_smoke.py --no-shots` | 19/19 |
| `tools/release_check.py` | 通过（0 问题） |
| `tools/make_release_matrix.py --check` | 一致（0 差异 / 0 静态问题） |
| `tools/detars_smoke.py` | 12/12（GPU/CPU 候选逐条一致） |
| 真实多案身份评测 | 覆盖率 94.40%、分裂 9.36%、误并 0、跨文件 90.44%、增量 99.76%、复核 99.91%（与 B3-8 前同口径一致） |
| 多页扫描基准 / 多案重跑 | B3 未改抽取/打码/归并核心；多案已复测；多页基准未重跑 |

## 7. 踩坑备忘

- Tk 多根测试里 `ImageTk.PhotoImage` 依赖 `_default_root`：任何创建了 `tk.Tk()` 却未 `destroy` 的用例会让后续模块报 `image "pyimageN" doesn't exist`（本批 `test_quickfind_v12` 一个纯 PIL 用例忘了销毁 setUp 里的 root 就触发）。有 root 的 TestCase 一律 tearDown 销毁。
- `event_generate` 发键盘事件需要窗口 mapped 且有焦点：隐藏测试窗口用 `attributes("-alpha", 0.0)` + `deiconify()`，按键前 `focus_force()`；`<KP_Enter>` 合成事件在 Windows Tk 上不可靠（绑定存在即可，测试改用 Return/Space）。
- 实时换肤按颜色值反查会撞同名 token（浅色 `#FFFFFF` 同时是 CARD/ON_ACCENT/TRACK_KNOB；深色 `#0F1115` 同时是 BG/ON_ACCENT），必须按 surface 优先优先级消歧。
- 部分匹配（OR 回退）不会产生 0 命中，所以近似错字提示必须同时挂在 `mode == "or"` 分支上。
- 测试里 patch 自绘控件的回调要确保绑定调用的是 `lambda: self._pop()` 而不是提前捕获的 bound method，否则 patch 不生效会弹出真菜单阻塞事件循环。
