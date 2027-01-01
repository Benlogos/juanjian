# 卷见 B2 工程护栏批交付报告（v0.10 前置）

- 日期：2026-12-29 晚
- 依据：`docs/2026-12-29-v0.9.2-roadmap.md` 第 2 批 **B2-1 ~ B2-5**
- 基线：B1 后 `3930f5a`；本批提交见文末
- 隐私：本文只记工程结论与聚合数字，不含真实卷宗内容、当事人信息或映射内容。

## 一句话

把「能跑」补成「可维护、可复现、可发版」：**单入口去双载、选项主线程快照与预览代际校验、自检代际与 after 可取消、静态门禁与干净测试输出、版本号单一来源、离线安装 allowlist/备份/自检退出码、模型 SHA-256 与依赖锁、废弃导入清零**。

## 各项交付

### B2-1 单入口 / 线程快照 / 异步代际

- **单入口**：新增 `main.py`（只 import 一次 `mineru_gui.main()`）；`卷见.bat`、`make_shortcut.py`（快捷方式）、`tools/install_offline.py` 启动链路统一指向 `main.py`；旧 `mineru_gui.py` 直跑兼容保留。
- **ui_kit**：新增 `ui_kit.py` 公开 `Pill / Card / Tooltip`；`workbench_ui.py` 中 47 处 `G._Pill/_Card/_Tooltip` 私有访问全部改为 `ui_kit.*`（实现类仍是同一对象，`ui_smoke` 类型判断不受影响）。
- **线程快照**：
  - `App.on_d_run`：在主线程按文件调用 `_d_opts(path)` 生成 plans 再交 worker；worker 不再触碰 Tk 变量（回归断言 `_d_opts` 只在主线程、`run_file` 在后台线程）。
  - `on_d_preview`：主线程算 `opts` 与 `opts_fingerprint`；事件带 `request_id + sig`；`preview_fail/idle` 也带 `request_id`。
- **异步代际**：
  - `_flush_desens`：旧 `request_id` 结果丢弃（提示“已忽略过期预览结果”并解锁）；计算期间选项变化（当前指纹 ≠ 结果指纹）不展示旧口径，自动按最新选项重算；失败/空闲事件同样过滤旧代。
  - `workbench._show_preview`：预览算完时若用户已切去别的页面（非 preview/desens 且非发起页）**不抢视图**，只写日志“切回预览即可查看”；直接调用（测试/内部）仍按原语义切预览。
  - `on_selfcheck`：每次运行 `gen+1`、取消上一轮 `after`、销毁/被替代的旧轮询直接返回，控件 `winfo_exists` 检查 + `TclError` 兜底，不再写已销毁 Text。
- **after 与 Tk 清理**：`App` 登记所有 `after`（轮询/启动拖放/刷新/尺寸/自检/计时），`<Destroy>` 时统一取消；`_TermChips`/`_Tooltip`/进度条销毁时取消自身定时；加载卡进度条改为静态 determinate（不再用 ttk `start/Autoincrement` 的内部 after）；主题仅在当前不是 `clam` 时切换并立即 `update_idletasks` 刷新事件。
- 回归 `tests/test_b2_guardrails.py` 异步/快照 5 项（含旧请求忽略、选项变更重算、匹配展示、失败/空闲代际过滤、主线程快照）。

### B2-2 质量门禁与测试输出

- `pyproject.toml`：项目元数据（version 指向 `version.__version__`）、ruff（F401/F841/E9，排除运行/大目录）、mypy（渐进核心 `paths/fsutil/version`）、coverage（趋势基线，fail_under=0）；`requirements-dev.txt`（ruff/mypy）。
- `.github/workflows/ci.yml`（Windows + Python 3.11）：`tools/static_checks.py` → `compileall` → `ruff check .` → `mypy` → `release_check.py`。
- 新增 `tools/static_checks.py`（零依赖本地门禁）：全仓语法编译 + 模块顶层未使用 import（AST）；当前 **76 个 .py 通过 0 问题**。
- 清理 22 处未使用 import（含 `desensitize_core`/`entity_resolution`/`ocr_review`/`quickfind`/`quickfind_ui`/`redact_pdf`/`redact_scan`/`review_export`/`review_recorder` 及 6 个测试）。
- 测试噪音：**ResourceWarning 22 → 0**（测试内未关闭文件改 `_rb/_rt` 上下文助手）；Tk 噪音 `69 KB → ~1.2 KB`（剩余 3 行多根 Tk 测试 teardown 的 `ttk::ThemeChanged` + 1 行 onnxruntime 原生库提示 + unittest 汇总；生产单根不受影响，已记边界）。
- 说明：本机 `env/` 未装 ruff/mypy（避免把开发工具塞进离线运行包），本地以 `static_checks` 作等价冒烟；ruff/mypy 由 CI 执行（配置已固化，首次 CI 可能需按实际报错微调规则/标注）。

### B2-3 安装 / 版本 / 声明可复现

- **版本号单一来源**：`version.py`（`__version__ = "v0.9.1"`，本轮不升版）；`mineru_gui.APP_VER` 改为 `from version import __version__`；离线安装横幅读 version。
- **依赖锁定**：`requirements-env.lock.txt`（119 项）与 `requirements-pii.lock.txt`（23 项）由 `pip freeze` 生成（版本锁定，未附 PyPI hash；直接安装清单保持原样）。
- **模型完整性**：新增 `tools/detars_sha256.json`（DeTars-PII 10 个文件 SHA-256，基于本机已校验模型生成）；`make_pii_model.py` 在 `--check`、跳过前与下载后都做全量 SHA-256 校验，不一致则视为不完整并重新下载/报错（实测 `--check` 通过）。
- **离线安装** `tools/install_offline.py`：复制改 **allowlist**（跳过 eval/_backup/_rt/output/tests/隐藏目录，任意层级排除 速查/导出/复核/校阅 与敏感文件模式，复制后复核）；覆盖前三类 home 配置/设置自动备份到 `_安装备份_<ts>/`；**自检失败原样返回非 0 并且不启动界面**；启动 `main.py`。
- `install.ps1`：去掉无约束 `pip install --upgrade pip`（改用 venv 自带 pip，并打印版本）；`make_shortcut.py`：PowerShell 单引号参数转义（路径含 `'` 不再拼坏），目标改 `main.py`；`卷见.bat` 加 `chcp 65001 >nul`。
- `tools/ui_smoke.py`：默认临时根从 `F:/tmp/workbuddy` 改为系统临时目录（仍支持 `WB_TMP` 覆盖）。
- `THIRD_PARTY_NOTICES.md` 更新：记录锁文件、DeTars SHA-256 清单与待定稿项；`README/AGENTS` 同步计数与文档链接。

### B2-4 入口异常与日志收窄

- `main()`：仅 `ImportError` 回退旧界面并记日志；其它初始化异常写 `home/logs/gui_errors.log` + 弹窗提示 + 重新抛出（不再静默伪装旧界面）。
- 高频轮询 `poll_review_windows` 异常不再静默吞：记录首次错误日志（恢复后重置，避免刷屏）。
- 说明：全仓 384 处宽泛 `except` 未做一次性重写（风险大）；本批收口入口/启动/高频轮询/敏感写入等关键路径，其余按模块在后续迭代中逐步收窄并配日志。

### B2-5 工具与卫生

- `tools/eval_identity.py`：非 tty 输出强制 UTF-8（管道 `--json`/文本不再 cp936 乱码；已用字节管道严格 UTF-8 解码测试）。
- 未使用 import 清零（见 B2-2）；`fsutil` 复用（secure_store/activity_log/review_export/ocr_review/页面缓存）；测试 stderr 见上。
- 修复 `quickfind.py` 文档字符串 `\*` 的 DeprecationWarning（raw docstring）。

## 验证结果

| 项目 | 结果 |
|---|---|
| `tests/` 全量（discover） | **339 项通过**（B1 为 327，新增 12），0 失败 |
| `tools/static_checks.py` | 76 个 .py **通过**（语法 + 未使用 import 0） |
| `selfcheck.py` | **28 项通过 / 0 失败**（新增 `ui_kit/version/main` 检查，25→28） |
| `tools/ui_smoke.py --no-shots` | **19/19 PASS** |
| `tools/release_check.py`（repo） | 通过 |
| `tools/eval_identity.py --json` | 4 案：分裂 14.29% / 误并 0%（因每次子进程重跑，与基线一致） |
| 测试 stderr | 69,130 B → **1,237 B**（0 ResourceWarning；剩 3 行多根 Tk teardown + 1 行 ORT 原生提示 + unittest 汇总） |

## 边界与遗留

- ruff / mypy 未在本机运行（工具未安装进 `env/`，离线包不塞开发依赖）；CI 工作流已就位，首次跑可能需按真实输出调整忽略项/类型标注。
- 依赖锁文件只锁版本未锁 hash（`--require-hashes` 需联网取 PyPI hash，离线环境未做）；DeTars 模型已有 SHA-256 全量校验。
- `THIRD_PARTY_NOTICES` 的传递依赖逐项许可核对与 MinerU/PP-OCRv6 模型卡归档仍待作者定稿。
- 全量多案真实评测未在本批重跑（本批不涉抽取/归并/打码核心语义）；未升版本号、未同步 release、未重打离线包。
