# P2 第三批：拆 `ui_qt/theme.build_qss`（工程债偿债 Batch 6）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-scan-plan-split.md`
- 一句话：241 行的 `build_qss`（单个 QSS f-string 大模板）按 QSS 注释章节拆成 **9 个段落构建函数**（13–60 行）+ 17 行的 `build_qss` 拼装；**输出逐字节一致**（浅色/深色各 9,296 字节、sha256 不变；7 种入参原实现与拆分后全等）；503 tests OK。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `build_qss` 模板里对应的段 |
|---|---:|---|
| `_qss_base(t)` | 25 | `/* base */`：`QWidget`（含 `font_family()`）、`QMainWindow/QDialog/QWidget#Root`、`QLabel` 与 10 个 `QLabel[role=...]`（h1/h2/h3/body/secondary/muted/mono/field/danger/success，含 `mono_family()`） |
| `_qss_buttons(t)` | 46 | `/* buttons */`：`QPushButton` 默认态 + primary/soft/ghost/subtle/danger 及 `:hover/:pressed/:focus/:disabled` + 多 variant disabled 合并规则 + `size=small/large` |
| `_qss_inputs(t)` | 33 | `/* inputs */`：`QLineEdit/QTextEdit/QPlainTextEdit/QSpinBox/QComboBox`（focus/disabled/invalid/drop-down/下拉视图）+ `QCheckBox/QRadioButton` |
| `_qss_containers(t)` | 20 | `/* cards / containers */`：`QFrame#Card`、`Card[flat]`、`Sidebar`、`TopBar`、`StatusBar`、`Divider`、`InfoBar`（info/success/warn/danger） |
| `_qss_pills(t)` | 21 | `/* chips / pills */`：`QLabel#Pill` + variant（accent/success/warn/danger/neutral） |
| `_qss_progress(t)` | 16 | `/* progress */`：`QProgressBar` + `::chunk` + variant（success/warn） |
| `_qss_table(t)` | 30 | `/* table */`：`QTableView` 及 item/hover/selected、`QHeaderView::section`、`QTableCornerButton::section`、`QAbstractScrollArea` |
| `_qss_scrollbars(t)` | 13 | `/* scrollbars */`：`QScrollBar` 纵/横（handle、hover、add-line/sub-line、add-page/sub-page） |
| `_qss_menus(t)` | 60 | `/* menus / tooltip / dialogs */`：`QMenu`、`QToolTip`、`QDialog` / `ModalDialog` / `CommandPalette`、`QFrame#Drawer`、`QListWidget`、`QSplitter::handle`、`QPushButton#NavItem`、`QFrame#Toast`（+variant）、`QFrame#EmptyWell` |
| `build_qss(theme="light")` | **17** | 签名/文档不变；`t = tokens(theme)` → `"".join((9 段))` |

- 切分边界 = QSS 注释章节标题行（`/* ========== xxx ========== */`）；每段保留原注释、`{{`/`}}` 转义、token 占位与行内空白，逐字未改。
- 段间空行靠「每段首 `\n` + 尾 `\n`」还原（原模板为 `\n/* base...` + 段间 `\n\n` + 末尾 `\n`）；拆分的生成脚本带断言 `rebuilt == body`（把 9 段拼回与原模板逐字相等），不是手抄。
- `font_family()` / `mono_family()` 仍各只调用 1 次（都在 `_qss_base` 内，占位顺序不变）。
- 原 `build_qss` 文件内位置：`ui_qt/theme.py` 514 → 572 行（+58，来自 9 个函数签名/文档/返回行）。

## 2. 特征测试（先写，后拆）

新增 `tests/test_theme_qss_characterization.py`（1 项；缺 PySide6 时整文件跳过，同 `test_qt_ui`；`setUpClass` 用 `ui_qt.app.create_application`）：

- 锁 `build_qss` 6 种入参的输出：`default`（无参）/ `light` / `dark` / `DARK`（大写归一）/ `unknown`（未知主题回落 light）/ `""` → `len` + UTF-8 字节数 + `sha256`；
- 锁 9 个段落标题文本与顺序（`/* ========== ... ========== */`）；
- 快照由未改动的原实现生成；拆前先跑通，拆后一字不改继续通过；
- 现有断言全部原样通过：`test_qt_ui` 的 `QPushButton[variant="primary"]` / `QFrame#Card` 子串、`test_qt_polish_widgets` 的 soft/danger hover **单行规则文本**子串（拆段不拆行，行文本逐字不变）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 1 test **OK**（原实现、拆分后各一次） |
| 原实现备份副本 vs 拆分后 直接对照（7 种入参：default / light / dark / DARK / Light / unknown / `""`） | 输出**逐字节相等** `True`；两主题各 **9,296** 字符（light `sha256 07d639ff…`、dark `sha256 5a815c04…`） |
| 全量 `tools/test_runner.py --coverage` | **503 tests OK**（原 502 + 新增 1），ResourceWarning 0（358.5s ≈ 6m） |
| `tools/static_checks.py` | **133 个 `.py` / 0**（132 + 新增测试） |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.45%** ≥ 80（+0.01pt；21,267 stmts / 4,157 miss）；四模块不变（92.15/89.96/88.55/90.45）；`ui_qt/theme.py` 88% |
| `tools/coverage_gate.py --tighten` | 无需变更（`floor(80.45)=80` 与现阈值一致；模块下限不变） |
| `tools/debt_report.py` | `build_qss` 241 → **17 行**；≥200 行函数 **5 → 4**；≥100 行 **26 → 25**；生产 81 文件 36,617 → 36,675 行；tests 50 → 51 文件 14,633 → 14,746 行（测试函数 503）；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52943143443`（`08ec4d0`）**success**（static + test 双绿）；CI 侧 503 tests、TOTAL **80.45% ≥ 80%**、4 模块达标 |

## 4. 后续

- P2 继续（每个都「先写特征测试 → before/after 对照 → 全量回归」）：`desensitize_core.build_report`(221) → `ui_qt/quickfind._build_main`(211) → `ui_qt/dialogs.__init__`(210) → `desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)……
- 之后 P2 ② 大文件拆模块（`desensitize_core.py` 4.5k、`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k…）。
- 下个版本建议 v0.12.0（收 v0.11.3 后提交；版本号待维护者确认）。
