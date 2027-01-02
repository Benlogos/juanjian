# 覆盖率低分模块攻坚 · 第四批（Batch 25）：组件层 + 对照窗 + 基类 + 启动辅助 + 规则层，整体 89.78% → 91.17%

- 日期：2027-01-02
- 前置：`docs/2027-01-01-coverage-batch24.md`（Batch 24，89.78% / 17 模块门禁）；`docs/2027-01-02-session-handoff.md` 待办 2（Batch 25）
- 一句话：新增 **4 个单测文件 + 扩展 1 个**（**41 个测试**），把 UI 组件层与规则层剩余低覆盖模块全部拉满：`quickfind_compare` **84→100%**、`tool_window_base` **77→100%**、`widgets/{inputs 60, feedback 74, cards 69, buttons 70}` **→100%**、`ui_qt/app` **65→100%**、`desens_rules` **75→100%**；整体覆盖率 **89.78% → 91.17%**（未命中 2,246 → 1,941）；测试 721 → **762**；棘轮 overall **89 → 91**、门禁模块 17 → **21**。
- 顺手修掉 1 个真实缺陷：**按钮尺寸动态属性 `size` 与 `QWidget.size`（Q_PROPERTY）撞名**，`setProperty("size", ...)` 一直静默失败、QSS `QPushButton[size="small"/"large"]` 从未生效；改用 `btnSize` 并同步 QSS + 4 份特征快照。

## 1. 前后对照

| 模块 | stmts | 之前 | 之后 | 未命中 | 新测试 |
|---|---:|---:|---:|---:|---|
| `ui_qt/quickfind_compare.py` | 379 | 84% | **100%** | 59 → 0 | `tests/test_qt_quickfind_compare_units.py`（9 tests，新） |
| `ui_qt/tool_window_base.py` | 193 | 77% | **100%** | 45 → 0 | `tests/test_tool_window_base.py`（+7，共 12） |
| `ui_qt/widgets/feedback.py` | 266 | 74% | **100%** | 70 → 0 | `tests/test_qt_widgets_units.py`（9 tests 共用，新） |
| `ui_qt/widgets/inputs.py` | 82 | 60% | **100%** | 33 → 0 | 同上 |
| `ui_qt/widgets/cards.py` | 75 | 69% | **100%** | 23 → 0 | 同上 |
| `ui_qt/widgets/buttons.py` | 33 | 70% | **100%** | 10 → 0 | 同上 |
| `ui_qt/app.py` | 65 | 65% | **100%** | 23 → 0 | `tests/test_ui_app_startup.py`（7 tests，新） |
| `desens_rules.py` | 160 → **158** | 75% | **100%** | 40 → 0 | `tests/test_desens_rules_units.py`（9 tests，新） |
| **TOTAL** | 21,977 → 21,975 | 89.78% | **91.17%** | 2,246 → 1,941 | 4 新文件 + 1 扩展 / 41 tests（721 → 762） |

> 未命中减少 305 = 上述 8 模块 303 条 + `desens_rules.py` 删掉的 2 行死代码（见 §2）。

## 2. 做法与覆盖内容（测什么）

- **`test_qt_widgets_units.py`**（9；inputs / cards / buttons / feedback）：
  - inputs：`Input` 占位/初值/`set_invalid` 动态属性；`Select` 占位项 + `set_items` 的 `keep_index` 正常/越界/负值/清空；`CheckBox`；`ToggleSwitch` 未选/选中/带聚焦环（mock `hasFocus`）离屏 `grab()` 走完整 `paintEvent`（含带文字宽度分支）、`sizeHint`/固定尺寸、`hitButton` 内/外。
  - cards：`Card` 标题/说明显隐与 `set_title`/`set_description` 空串回落、`add`/`add_action` 返回原控件、`Card()` 静默头部、`flat` 属性；`SectionHeader` 有无说明；`Divider` 高度/objectName。
  - buttons：`AppButton` 正常 variant/size、非法值回落、`set_variant`/`set_size` 触发 repolish、danger+自定义图标色、无图标；`IconButton` 图标/tooltip/尺寸/objectName；并断言 `theme.build_qss("light")` 含 `QPushButton[btnSize="small"/"large"]`。
  - feedback：`InfoBar.refresh_theme` 在 `setStyleSheet` 抛错时吞吐；`EmptyState._refresh_icon` 与 `changeEvent(StyleChange)` 在 `icons.pixmap` 抛错时吞吐；`Toast` 构造（单次定时器/属性）+ `Toast.show_message`（定位 ≥0）；`ModalDialog.add_action` 有/无 callback、`confirm` 的确定/取消两路（打桩 `exec` 点按钮，danger 变体）；`Drawer` 宽度/标题/`btnSize`/`closed` 信号/隐藏/`add`；`CommandPalette` 行恢复（`set_extra_items`）、`_on_activated_item`→`_run`、`exec` 复位输入/附加项、输入框 `eventFilter` 的 ↑↓ 循环 / Enter / Esc / 空列表守卫。
- **`test_ui_app_startup.py`**（7）：
  - `_error_log_path`/`log_error` 追加写与 `makedirs` 失败吞吐；`_qt_excepthook` 写日志 + `QMessageBox.critical` 弹窗（打桩）、`JUANJIAN_QT_NO_DIALOG=1` 静音、弹窗自身抛错吞吐；`install_exception_hook` 替换并还原 `sys.excepthook`；`setup_high_dpi` 正常/抛错（打桩避免已有 QApplication 时的 Qt 警告噪音）；`apply_app_identity` 正常/图标缺失跳过/`setWindowIcon` 抛错；`create_application` 复用已有实例 + 默认开启异常钩子；`acquire_single_instance` 委托 `juanjian_app.single_instance.acquire`。
- **`test_tool_window_base.py`**（+7，共 12）：
  - `BusyDialog`：`update_message`（含空/None）、`_tick` 更新时间、未放行 `close()` 被忽略、`allow_close()` 后关闭置 `closed` 且 `_tick` 空操作；`closeEvent` 里 `_timer.stop()` 抛错吞吐。
  - `get_clipboard`：缓存包装（二次返回同一对象、挂到 `QApplication._jj_clipboard`，测试后清理）、无 QApplication、`app.clipboard()` 抛错三路。
  - `ToolWindowBase`：基类 `_clipboard_instance()` 默认实现；`_stop_poll` timer.stop 抛错；`_poll_events` 吞 `_on_poll` 异常；`_set_status` 标签抛错/无标签；`_set_clipboard` 无剪贴板/写剪贴板抛错/无 note；`_apply_busy_controls` 控件/表格无 `setEnabled` 抛错；重复 `_set_busy(True, ...)` 更新等待窗文案；`_set_busy(False)` 时 `setCursor` 抛错、等待窗 `close` 抛错；`_cleanup` 时关闭仍开着的等待窗、`dlg.allow_close` 抛错 + `setCursor` 抛错吞吐；`changeEvent` 里 `_on_theme_changed` 抛错吞吐且标志复位。
- **`test_qt_quickfind_compare_units.py`**（9）：离屏真 `CompareWindow` + 假宿主（`QWidget` 子类模拟 `QuickFindWindow` 接口：state/文档/原页渲染/状态栏/剪贴板/开 PDF），每例定向 `deleteLater + sendPostedEvents(w, DeferredDelete)` 回收。
  - 构造：`state` 里比例/缩放/几何为坏值时的回落与勾选框初值；`_clamp_split/_clamp_zoom` 全分支（含 None/越界）；
  - 分栏：`_apply_split_ratio` 宽度过小/取宽度抛错复位标志；`set_split_ratio` 清洗+写状态/`save=False`；`_on_splitter_moved` 调整中·关闭中忽略、宽度过小/仅一栏忽略、正常更新与阈值内不重复写、`sizes()` 抛错吞吐；
  - 缩放：同值只刷标签、无命中走 `PageView.set_zoom`、`_apply_text_zoom` 字体抛错吞吐、桶上下界不越界、滚轮 ±/0、`zoom_fit`；
  - 显示：`show_hit` 单页/跨页（`第 x-y 页`）/空查询隐藏标签/文档缺失退回命中自带名；`show_page` 的 `page_view_data` 抛错（why=none）、无页数回退命中页、页码夹取、`show_image` 抛错显占位、`keep_view` 缩放、`flip_page` 边界；`set_zoom` 在已有命中时走 `show_page(keep_view=True)`；
  - 守卫/操作：无命中时 `show_page/flip_page/copy_*/open_pdf` 早退与状态提示；`copy_this_sentence`/`copy_citation`（按 `hit.page` 引用）/`open_pdf`（`self.page`）；`build_text_menu` 动作与回调；`_show_text_menu` 正常与 `exec` 抛错都 `deleteLater`；
  - 勾选/关闭：`apply_topmost` 写状态、可见时切换重新 `show`、`setWindowFlag` 抛错吞吐；`follow_cb` 写状态；`close()` 记几何 + 清 `app.compare` + 存状态、`_handle_close` 二次调用早退、`_save_state` 抛错吞吐。
- **`test_desens_rules_units.py`**（9）：`output_tag` 的 custom/manual/未知档/None 与优先级；`check_idcard`/`check_uscc` 长度错、前 17 位非数字/字母表外字符（ValueError 吞吐）、合法校验位；`_valid_date`/`_check_id15` 四道闸门；`_norm_phone` 的 +86/0086/86 | 长度 13 才剥 86；`scan_md_tables` 全空行/无表头、两列表头重置、冒号标签、列数差 >1 串表、短行越界、超长值、地址列、卡号兜底户名；`scan_table_cols` 单行表、空 `<tr>`、竖排两格重置、串表闸门、列号越界、超长值、卡号兜底。
- **`desens_rules.py` 删 2 行死代码**：`scan_md_tables` 里 `if not any(cells): continue` 永远到不了——全空行会让上一行 `all(... for c in cells if c)` 对空生成器恒为 `True` 直接 `continue`；删除并在注释里说明（行为零变化，`test_desens_rules_module` 契约仍绿）。

## 3. 顺手修复的缺陷：`size` 动态属性静默失败 → `btnSize`

- 现象（写 `AppButton` 单测时发现）：`b.property("size")` 返回 `QSize(640, 480)` 而不是 `"small"`，`dynamicPropertyNames()` 只有 `variant`。原因：`QWidget` 自带 `Q_PROPERTY(QSize size)`，`setProperty("size", "small")` 类型转换失败返回 `False` **不抛异常**，动态属性根本没设上；主题里 `QPushButton[size="small"] {{ padding: 4px 10px; min-height: 14px; }}`、`[size="large"]` 两条规则因此**从未命中**（`AppButton` 的 `size="small"/"large"` 只改了构造参数，界面尺寸没变）。
- 修复（4 个源文件）：`ui_qt/widgets/buttons.py`（`__init__`/`set_size`，加注释说明为何不能叫 `size`）、`ui_qt/widgets/chrome.py`（NavItem 设 `btnSize="medium"`）、`ui_qt/widgets/feedback.py`（Drawer 关闭按钮设 `btnSize="small"`）、`ui_qt/theme.py` 两条选择器改为 `QPushButton[btnSize="small"/"large"]`。
- 连带更新（均为该修复的预期投影）：
  - `tests/test_theme_qss_characterization.py`：QSS 全文快照 len/bytes **9,296 → 9,302**、6 份 sha256 更新（QSS 有意变更，按该文件约定同步）。
  - 4 份特征快照：`tests/fixtures/quickfind_build_main_snapshot.json`（15 处 `btnSize` + 15 处 `minH 32→24`）、`quickfind_split_snapshot.json`（8 + 5）、`main_window_split_snapshot.json`（36 + 1 日期占位）、`rule_editor_dialog_snapshot.json`（18 + 12）。`minH 32→24` 正是 `[btnSize="small"] { min-height: 14px }` 开始生效的结果（按钮最小高度变小）；其余键无变化（逐键 diff 核对过：只有 `ADD b'btnSize'` 与 `CHG minH`）。
  - `main_window_split_snapshot.json` 里首页问候语日期按既有 `_mask_dates` 约定写成占位符 `YYYY年MM月DD日`（之前夹具留的是具体某天，跨天重生成会漂）。

## 4. 棘轮与门禁

- `coverage_gate.py --tighten`：`overall_min` **89 → 91**（floor(91.17)）；自动上调 4 项：`ocr_review 98→99`、`main_window_desens 98→99`、`main_window_shell 98→99`、`quickfind_window_library 95→97`、`quickfind_window_search 98→100`。
- 人工回调 2 项（小余量，理由同 Batch 23/24，不降低实质）：
  - `ocr_review` 99 → **98**（实测 99.13，229 stmts 1 行≈0.44pt，余量 0.13pt；连续第三次回调，保持 98）；
  - `quickfind_window_search` 100 → **99**（实测 100.00 恰好零余量；442 stmts 给 1 行≈0.23pt 缓冲，98 以来一直满分）。
- 新增 4 个模块阈值（贴合实测留余量）：`ui_qt/quickfind_compare.py 98`（100.00）、`ui_qt/tool_window_base.py 97`（100.00）、`ui_qt/widgets/feedback.py 95`（100.00）、`desens_rules.py 97`（100.00）；**门禁模块 17 → 21**。小文件（`widgets/inputs 82`、`cards 75`、`buttons 33`、`ui_qt/app 65`）暂不设阈值以免一行≈1–3pt 的低余量误伤（已 100%，由 overall 兜底；若后续要加建议 ≤90）。
- 验证：
  - 全量 **762 tests OK**（582.771s，ResourceWarning 0）；整体 **91.17%**（21,975 stmts / 1,941 miss）；`coverage_gate --show` 21 项全达标；
  - `tools/static_checks.py` **185 个 `.py` / 0 项**；`check_sensitive_content.py --history` **314 文件 / 0 项**（新增测试里 `_norm_phone` 的合成占位号 `13900000000` 被拦，按既有口径加进 `_ALLOW_PHONE`；其余无合成 PII 样例；`13912345678` 本就已白名单）；
  - `ruff check ui_qt desens_rules.py tests` 0；`mypy`（15 源文件）`Success: no issues found`；
  - `debt_report`：生产 100 文件 38,587 行（+1 行为 `buttons.py` 的注释）；tests 80 → **84 文件** / 24,539 → 25,724 行 / **762** 测试函数；`except Exception` 441 不变；≥200 行函数 0；最大文件 Top 10 不变（`quickfind.py` 1,957 等）。

## 5. 踩坑记录

- **测试进程退出时原生崩溃（exit 3221226525 / bash 127）**：`test_busy_control_errors_and_repeat_busy` 打桩了等待窗 `close()` 让它抛错，等待窗因此没走 `closeEvent`，100ms 的 `QTimer` 仍在跑；测试结束只 `deleteLater()` 没处理事件，解释器退出时 Qt 销毁对象 → 原生崩溃（单测本身 12/12 全绿，但 `test_runner` 退出码非 0）。修法：测试里先 `dlg2._timer.stop()` 再 `deleteLater()` + **定向** `sendPostedEvents(dlg2, DeferredDelete)`，并在 finally 段 `processEvents()`。教训：**凡打桩掉 Qt 控件自带关闭逻辑的测试，要自己停定时器并回收对象**。
- **Qt 警告噪音**：已有 QApplication 时真调 `QGuiApplication.setHighDpiScaleFactorRoundingPolicy` 会打印 "must be called before creating the QGuiApplication instance"（不影响结果但污染 CI 日志）；成功路径改为打桩断言被调用，不再真调。
- **跨天夹具**：`main_window_split_snapshot.json` 虽然测试对比前会 `_mask_dates`，但 `--write` 写回的是未掩码文本；重生成后手动/脚本把日期归一成 `YYYY年MM月DD日`，避免夹具带当天日期漂移。
- 回归发现：改 QSS/组件动态属性后，**4 个特征快照测试会红**（`test_qt_dialogs_rule_editor_characterization`、`test_qt_main_window_split_characterization`、`test_qt_quickfind_build_characterization`、`test_qt_quickfind_split_characterization`）——它们锁了控件树的动态属性名与 `minH`，属预期变更，用各脚本的 `--write`/重生成 + 逐键 diff 核对后再更新。

## 6. CI 过程

- 进入本批时，前一时段遗留两条 docs 提交 CI：`53174441996`（`6f789ee`，rerun）仍卡在 test 步 25+ 分钟；`53221017710`（`757d225`，最新 docs）已 **success**。已取消过期的 `53174441996`。
- 本批提交与 CI 结果见 §7 收尾记录（提交后回填）。

## 7. 提交与 CI 收尾记录

- 提交：`26a9bde`（代码+测试+夹具+阈值+白名单）、`60dbf26`（docs：本报告 + 交接 + 路线图 + AGENTS）。
- 全量本地验证：**762 tests OK**，耗时 582.771s（`test_runner --coverage` 通过，ResourceWarning 0）；`coverage_gate` 通过（overall 91.17% ≥ 91% + 21 模块）。
- CI：`26a9bde` 单独触发的 run `53225497564` 又一次卡在 test 步（24m+ 未完成，已取消）；**docs 提交 `60dbf26` 的 run `53225584044` success**（`static` 27s + `test` 18m41s；该提交包含 `26a9bde` 全部代码与 762 tests）→ Batch 25 代码已由 CI 验证绿。

## 8. 剩余低覆盖模块（Batch 26 候选）

- **`juanjian_app/` 服务层**（本次未动）：`selfcheck_service.py` 68%（12 miss）、`tool_windows.py` 69%（22）、`single_instance.py` 76%（9）、`detars_service.py` 78%（38）、`lifecycle.py` 79%（21）、`config.py` 88%（16）、`manual_rules.py` 88%（17）、`parse_service.py` 87%（15）、`desens_service.py` 88%（19）、`palette_search.py` 91%（8）。
- **尾数**：`quickfind_window_reading.py` 90%、`quickfind_window_shell.py` 91%、`desens_scan/extract` 90/93；`ui_qt/widgets/chrome.py` 95%、`progress.py` 95%；`ui_qt/theme.py` 88%（未被门禁锁定）。
- 入口脚本 `make_shortcut.py` 52%（是否 omit 待评审）；`desensitize_core.py` 42% 纯门面不必追。
- 非覆盖率待办不变：P3 `except Exception` 441 分类、P4 `tools/perf_bench.py` + 测试时长治理、P5 法务/依赖演练、真实卷宗走查、**未发版提醒**（本轮改动全在 `master`，未打 tag，`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`）。
