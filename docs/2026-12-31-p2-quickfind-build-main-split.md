# P2 第五批：拆 `ui_qt/quickfind._build_main`（工程债偿债 Batch 8）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-build-report-split.md`
- 一句话：211 行的 `_build_main`（速查主界面三栏搭建）拆成 **17 行骨架** + 3 个栏方法 `_build_main_left`(77) / `_build_main_mid`(70) / `_build_main_right`(50)；**控件树逐字等价**（真实 Qt 构建后的控件/布局树 + 40 个属性绑定快照，原实现与拆分后全等）；506 tests OK。
- 注：本批基于仓库隐私事件重建后的基线 `67d780b`（历史已重建，私有仓库）；P2 前四批成果已在基线内。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `_build_main` 里对应的段 |
|---|---:|---|
| `_build_main` | **17** | `main_frame` + `QVBoxLayout(ml)`（margins 0 / spacing 0）+ `main_splitter`（`MainSplitter`、`childrenCollapsible=False`、`handleWidth=5`、`splitterMoved` 连接）+ `ml.addWidget(splitter, 1)` → 依次调用 `_build_main_left()` / `_build_main_mid()` / `_build_main_right()` → 尾部「不设 stretch 因子」注释 |
| `_build_main_left` | 77 | `# ---- 左：检索`：`left`（minW 220 / maxW 520 / `Sidebar`）→ 检索行（`query_input` 回车搜索、`search_btn` primary small）→ 过滤行（`doc_combo` 全部卷、`kind_combo` `KIND_FILTERS`、`sort_combo` `SORT_OPTS`）→ `meta_label`（muted、wordWrap）→ `results_scroll`（NoFrame、横向滚动条关）+ `results_inner`/`results_layout`（margins 0、spacing 4、`AlignTop`）→ `pager`（`pager_prev`/`pager_label`/`pager_next`，初始隐藏）→ `tip_label` → `main_splitter.addWidget(left)` |
| `_build_main_mid` | 70 | `# ---- 中：摘录`：`mid`（minW 320）→ `head`（`where_label` h2、`source_chip` Pill accent 隐藏）→ `crumb_label` → `reading_note`（muted、wordWrap）→ `job_card`（`Card` + `WA_StyledBackground`、`_job_layout`、隐藏）→ `reading`（`ReadingTextEdit`、`_style_reading(editing=False)`、`_theme_callback`、右键菜单）→ 操作行（复制这句话 / 复制引用 / 复制带框截图 / 弹出对比窗 soft / 编辑校正稿 / 取消校正 ghost 隐藏 / stretch / `edit_hint`）→ `main_splitter.addWidget(mid)` |
| `_build_main_right` | 50 | `# ---- 右：原页`：`right`（minW 280 / `Sidebar`）→ `rhead`（`page_title` h2、`page_sub` 创建但未挂布局（原样保留）、stretch、适应/＋/− 三个缩放按钮）→ `page_view` → `page_caption`（muted、wordWrap、minH 32）→ `nav`（上一页 / `page_pos` mono 居中 / 下一页）→ `open_reader_btn` → `main_splitter.addWidget(right)` |

- 原语句、注释、空行、控件创建顺序逐字保留（脚本按「左/中/右」注释标记切分原函数文本并断言边界，非手抄）；方法名避开已有的 `_build_topbar` / `_build_statusbar` / `_build_empty` / `_build_result_item`。
- 行数 77 / 70 / 50 均 < 100；`ui_qt/quickfind.py` 3,505 → 3,511 行（+6，来自 3 个方法签名与空行）。

## 2. 特征测试（先写，后拆）

新增 `tests/test_qt_quickfind_build_characterization.py`（1 项；缺 PySide6 时整文件跳过，同 `test_qt_ui`；`setUpClass` 用 `ui_qt.app.create_application`，`setUp/tearDown` 临时 `MINERU_HOME`、关 `activity_log`、关窗 `deleteLater`、清临时目录）+ 夹具 `tests/fixtures/quickfind_build_main_snapshot.json`（16,578 B）：

- 构建真实 `QuickFindWindow`（不打开库、不显示窗口），把 `_build_main` 建出的结构序列化成快照：
  - **控件**：类名、`objectName`、动态属性（`role`/`variant`/`size`）、`QLabel` 文案 + wordWrap + alignment、按钮文案（含 checkable/checked）、`QComboBox` 下拉项、`Input` 占位符、`ReadingTextEdit` 只读/右键策略/`_theme_callback` 标记、`hidden`、显式尺寸约束（minW/maxW/minH/maxH 仅非默认）、`WA_StyledBackground`；
  - **布局**：类名、四边 margins、spacing、对齐、子项顺序（widget / 子 layout / spacer 尺寸）；
  - **复合控件**：`QScrollArea`（widgetResizable/frameShape/hScroll + `content` 子树）、`QSplitter`（orientation/childrenCollapsible/handleWidth + 三栏子控件顺序）；
  - **`attrs`**：40 个窗口属性 → `[节点 id, 类名]`，锁绑定目标；`page_sub` 记 `[null, "QLabel"]` 保留「创建了但没挂进布局」的现状。
- 快照由未改动原实现生成，拆前先跑通；拆后一字不改继续通过。
- 信号连接（clicked/returnPressed/currentIndexChanged/splitterMoved 等）在 PySide6 里不可内省，不单独枚举——由既有 `tests/test_qt_quickfind.py` 41 项 UI 流程测试 + 全量回归 + 对照快照共同看护。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 1 test **OK**（原实现、拆分后各一次） |
| 原实现备份副本 vs 拆分后 直接对照 | `orig == new == snap` 全 **True**（16,578 B 控件树 JSON 逐字相等） |
| 既有 `tests.test_qt_quickfind` | 41 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **506 tests OK**（原 505 + 新增 1），ResourceWarning 0（383.0s ≈ 6.4m） |
| `tools/static_checks.py` | **136 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.51%** ≥ 80（+0.03pt）；四模块不变（92.15/89.96/88.55/90.45）；`ui_qt/quickfind.py` 84% |
| `--tighten` | 无需变更（`floor(80.51)=80` 与现阈值一致） |
| `tools/debt_report.py` | `_build_main` **211 → 17 行**（+ `_build_main_left` 77 / `_build_main_mid` 70 / `_build_main_right` 50）；≥200 行函数 **3 → 2**；≥100 行 **24 → 23**；生产 82 文件 37,107 → 37,113 行；tests 52 → 53 文件 14,950 → 15,181 行（测试函数 506）；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52964177528`（`56fe545`）**success**（static + test 双绿；CI 侧 506 tests、TOTAL **80.50% ≥ 80%**、4 模块达标） |

## 4. 后续

- P2 继续（每个都「先写特征测试 → before/after 对照 → 全量回归」）：`ui_qt/dialogs.__init__`(210) → `desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)。
- 之后 P2 ② 大文件拆模块（`desensitize_core.py` 4.6k、`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k…）。
- 下个版本号待维护者确认（原建议 v0.12.0）。
