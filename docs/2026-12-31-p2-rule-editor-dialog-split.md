# P2 第六批：拆 `ui_qt/dialogs.RuleEditorDialog.__init__`（工程债偿债 Batch 9）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-quickfind-build-main-split.md`
- 一句话：210 行的 `RuleEditorDialog.__init__`（编辑规则弹窗搭建 + 初始状态同步）拆成 **31 行入口** + `_build_ui`(33) + 6 个分区方法 + `_build_footer`(17)；**控件树 / 属性绑定 / 初始同步状态逐字等价**（3 组 state 快照；原实现与拆分后全等）；507 tests OK。
- 提交说明：本批代码在 `bc5d111`（并行会话「同步查询词」提交时把我的工作区改动一并提交并推送，内容完整：`ui_qt/dialogs.py` + 特征测试 + 夹具）；其后的文档提交补记本报告与路线图。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `RuleEditorDialog.__init__` 里对应的段 |
|---|---:|---|
| `__init__` | **31** | 参数 / 状态初始化（原 28–48：窗口属性 `ModalDialog` / 标题 / modal / resize 680×700 / min 580×520、`_on_apply`、`result_state`、`rules is None` 时延迟导入 `desensitize_core.RULES`、`_rules` 浅拷贝、`rule_levels`、`_terms`、`_enables`、`_saved_enables`、`_manual` 归一化）→ `self._build_ui(state)` → 末尾 5 个同步调用（`_render_terms` / `_render_manual` / `_sync_manual_repl` / `_sync_rules_for_level` / `_restore_saved_enables`，顺序不变） |
| `_build_ui(self, state)` | 33 | `outer` + `scroll`（widgetResizable、NoFrame）+ `holder` + `root`（margins 18/14/18/12、spacing 8）+ 标题 `h2` + 提示（muted、wordWrap）+ 按原顺序调用 6 个分区方法（三条 `Divider` 仍在原位置）+ `root.addStretch(1)` + `_build_footer(outer, scroll)` |
| `_build_level_section(root, state)` | 19 | `# ---- 模式`：`lv_row`、`lv_lab`（field）、`level_select`（`LEVEL_LABELS` 顺序）、state 的 level 非法回退 `soft`、`currentIndexChanged → _on_level_changed`、`level_hint`（`LEVEL_HINTS`） |
| `_build_rules_section(root)` | 23 | `# ---- 规则开关（3 列网格）`：`r_head`（规则开关 + 灰显说明 + stretch）、`rules_wrap` + `QGridLayout`（margins 0,2,0,2 / hSpacing 12 / vSpacing 4）、`rule_checks` 每规则一个 `CheckBox` 按 `i // 3, i % 3` 落格 |
| `_build_org_section(root, state)` | 18 | `# ---- 机构`：`org_lab`、`org_row`（`judicial_cb` / `gov_cb` 初值取 `bool((state or {}).get(...))` + stretch）、`org_hint` |
| `_build_model_section(root, state)` | 13 | `# ---- 模型辅助`：`model_lab`、`model_cb`（初值 `bool((state or {}).get("model"))`）、`model_hint` |
| `_build_terms_section(root)` | 23 | `# ---- 自定义词`：`t_lab`、`t_row`（`term_input` 占位符 + 回车 → `add_term_from_input`、`add_term_btn` ghost small）、`term_list`（maxH 92）、`rm_row`（stretch + `remove_term_btn`） |
| `_build_manual_section(root)` | 38 | `# ---- 手工清单`：`m_lab`、`m_row`（`manual_term_input`、`manual_action_select` 动作标签、连接 `_sync_manual_repl`、`manual_repl_input` 初始禁用）、`m_btns`（加入清单 / 移除选中 + stretch + `m_hint`）、`manual_list`（maxH 110）、`m_tip` |
| `_build_footer(outer, scroll)` | 17 | `# ---- 底部（固定在滚动区外）`：`outer.addWidget(scroll, 1)` + `foot_wrap`（margins 18/8/18/12）+ `foot`（stretch + `cancel_btn`→`reject` + `apply_btn` primary→`apply`）+ `outer.addWidget(foot_wrap)` |

- 原语句、注释、控件创建顺序逐字保留（切分脚本按行边界断言后搬运）；读 `state` 的分区方法显式收 `state` 参数（表达式仍是原样的 `(state or {}).get(...)`），其余分区方法不碰 `state`。
- 行数全 ≤38；`ui_qt/dialogs.py` 1,043 → 1,057 行（+14，来自方法签名/空行）。

## 2. 特征测试（先写，后拆）

新增 `tests/test_qt_dialogs_rule_editor_characterization.py`（1 项；缺 PySide6 时整文件跳过，同 `test_qt_ui`；`setUpClass` 用 `ui_qt.app.create_application`）+ 夹具 `tests/fixtures/rule_editor_dialog_snapshot.json`（52,356 B）：

- 合成规则表 5 条（`idcard/phone` hard、`caseno/email` soft、`postcode` keep），3 组 state 各构建一次真实 `RuleEditorDialog(None, state, rules=...)`：
  - `manual_state_explicit_rules`：`level=manual` + 保存的开启状态（idcard/caseno 关、其余开）+ `judicial=True`/`model=True` + 2 个自定义词 + 2 条手工清单（`keep` 与 `as`+替换词）→ 锁「自定义档全放开后 `_restore_saved_enables` 回填」、词条/清单渲染与 `UserRole` 数据；
  - `defaults_rules_none_soft`：`rules=None`（patch `desensitize_core.RULES` 为合成规则）+ `state={}` → 锁延迟导入分支 + 标准档默认勾选（postcode 灰显未勾）；
  - `bad_level_saved_enables`：非法 level 回退 `soft` + 保存开关回填 + `judicial: 1` / `gov: 0` 的 `bool()` 语义。
- 快照内容：
  - 对话框自身属性（标题、modal、680×700、min 580×520）+ 整棵控件/布局树（类名、`objectName`、动态属性 `role/variant/size`、文案/下拉项/占位符、`hidden`/`disabled`、尺寸约束、spacer、`QScrollArea` 内容子树、`QGridLayout` 单元格坐标与横纵间距）；
  - 17 个属性绑定 + `rule_checks` 每个规则 id → 节点 id；
  - `__init__` 末尾同步后的状态：下拉项/当前项/提示文案、每条规则 `text/checked/enabled`、机构/模型勾选、词条列表、手工清单渲染文本与 `UserRole` 数据、替换词输入启用态、`result_state`、`collect_state()` 结果。
- 快照由未改动原实现生成，拆前先跑通；拆后一字不改继续通过。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 1 test **OK**（原实现、拆分后各一次） |
| 原实现备份副本 vs 拆分后 直接对照（3 场景） | `orig == new == snap` 全 **True** |
| 相关既有测试 `test_qt_phase4` / `test_qt_phase4b` / `test_review2_qt_regressions` / `test_qt_ui` | 55 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **507 tests OK**（原 506 + 新增 1），ResourceWarning 0（368.6s ≈ 6.1m） |
| `tools/static_checks.py` | **137 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.53%** ≥ 80（+0.02pt）；四模块不变（92.15/89.96/88.55/90.45）；`ui_qt/dialogs.py` 90% |
| `--tighten` | 无需变更（`floor(80.53)=80` 与现阈值一致） |
| `tools/debt_report.py` | `RuleEditorDialog.__init__` **210 → 31 行**（`_build_ui` 33 / level 19 / rules 23 / org 18 / model 13 / terms 23 / manual 38 / footer 17）；≥200 行函数 **3 → 1**（只剩 `desensitize` 207）；≥100 行 **23 → 22**；生产 82 文件 37,113 → 37,127 行；tests 53 → 54 文件 15,181 → 15,451 行（测试函数 507）；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52972120131`（`beb844f`，含 `bc5d111`）**success**（static + test 双绿）；CI 侧 507 tests、TOTAL **80.52% ≥ 80%**、4 模块达标 |

> 过程备注：首轮全量跑出现 1 条与本批无关的失败（`test_quickfind.SearchTests.test_card_number_mid_and_full`，查询词仍是旧占位名「开户行例甲」而 DOC2 已被 `3e934bc` 改成「开户行例甲」——并行会话改名的遗漏，已由其在 `bc5d111` 补上）；重跑全量 507 tests 全绿。

## 4. 后续

- P2 继续：`desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)（≥200 行函数只剩这 1 个 207 的，186 为 ≥100 行最大的）。
- 之后 P2 ② 大文件拆模块（`desensitize_core.py` 4.6k、`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k…）。
- 下个版本号待维护者确认（原建议 v0.12.0）。
