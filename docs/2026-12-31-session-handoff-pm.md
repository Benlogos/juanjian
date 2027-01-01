# 2026-12-31 下午交接（v0.11.2 发布收口 + 旧 Tk 退役第二阶段）

> 给新 session 接手。先读本文，再读 `docs/2026-12-31-tk-retirement-phase2.md` 与 `docs/2026-12-31-v0.11.2-release-notes.md`。
> **一句话现状**：仓库 `<仓库目录>`；`version.py` 仍是 **v0.11.2**（已发布，tag `v0.11.2` = `2358806`）；`master` = 本交接文档提交（其下 `6c3a833` 旧 Tk 退役第二阶段已 push，CI 全绿）；本交接文档提交未 push（随下个版本一起）；工作区干净。

---

## 1. 本 session 做了什么

### 1.1 v0.11.2 发布收口（tag `2358806`）

- 升版提交 `2358806`：`version.py` → v0.11.2、`release_matrix.json` 重新生成、`docs/2026-12-31-v0.11.2-release-notes.md`、README/AGENTS 发布链接与离线包名。
- 9 个提交 push（`e7472f4`…`2358806`，含并行会话的 Lucide 图标 `85a3487`）；tag `v0.11.2` = `2358806`；GitHub Release <https://github.com/Benlogos/juanjian/releases/tag/v0.11.2>（离线包 >2GB 未传附件）。
- CI 双绿：master run `52891574437`（12m43s）/ tag run `52891853573`（11m20s）。
- 发布目录 `<发布目录>\JuanJian-v0.11.2`：v0.11.1 目录 robocopy + `git archive HEAD` 覆盖 + `home/config.yaml` base_dir 改新目录；**705 跟踪文件 0 missing / 0 mismatch**；便携 selfcheck 51/51、matrix 一致、release_check package、qt_smoke 37/37、test_runner **664 OK**。
- 离线包 `<发布目录>\卷见-v0.11.2-离线安装包.7z`：2,753,407,229 B，sha256 `4c5787e19fff1c4366cb08412280bf9abeece0be5f7a2981fd80d27233cfac15`；`7z t` Folders 3630 / Files 31958 / Size 3854406014；解压副本 `<发布目录>\_verify_v0.11.2` release_check package 通过；manifest `<发布目录>\v0.11.2-release-manifest.json`。
- 暂存 `<发布目录>\_stage_v0.11.2` / `_verify_v0.11.2` 未删（安全删除门禁拦批量删，可手动清）。

### 1.2 旧 Tk 退役第二阶段（`6c3a833`，已 push）

- 维护者拍板：**直接删除**（git 历史与 v0.11.2 离线包保留旧代码）。
- 删旧 Tk 源码 10 文件（`mineru_gui.py` / `workbench_ui.py` / `ui_theme.py` / `ui_kit.py` / `tray.py` / `drop_target.py` / `entity_review_ui.py` / `ocr_review_ui.py` / `quickfind_ui.py` / `tools/ui_smoke.py`）+ 纯 Tk 测试 11 文件（180 个用例）。
- 14 个混合测试去 Tk 用例、保留核心逻辑（`demo_documents` → `ui_qt.entity_review`；单实例 → `juanjian_app.single_instance`；速查状态加密 → secure_store 层；`test_theme.py` 删，Qt 主题测试已有）。
- `selfcheck.py` **51 → 48 项**；`static_checks` **146 → 125 个 `.py`**；README/AGENTS/代码 docstring 同步；报告 `docs/2026-12-31-tk-retirement-phase2.md`。
- 验证：**484 tests OK**（ResourceWarning 0，约 5.5 分钟）、static 125/0、qt_smoke 37/37、selfcheck 48/48、release_check repo、matrix/locks 通过。提交 50 文件 +137/−21533 行。

---

## 2. 验证基线（当前 HEAD `6c3a833`）

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` | **484 tests OK**，ResourceWarning **0**（约 5.5 分钟） |
| `tools/static_checks.py` | **125 个 `.py`，0 问题** |
| `tools/qt_smoke.py` | **37/37** |
| `selfcheck.py` | **48/48** |
| `tools/release_check.py --profile repo` | 通过 |
| `tools/make_release_matrix.py --check` / `make_hashed_locks.py --check` | 一致 / 通过 |
| CI（`6c3a833`） | **全绿**：master run `52895121562`（11m31s） |

---

## 3. 关键口径 / 铁律（别改回去）

1. **旧 Tk 已彻底删除**（不是暂留）：不要再引入 `tkinter` 导入；`test_qt_ui.test_no_tkinter_import_in_qt_or_services` 把守 `ui_qt/` 与 `juanjian_app/`。
2. **v0.11.2 tag = `2358806` 已发布**，不要动；下个版本（建议 **v0.11.3**）需把 `6c3a833`（Tk 第二阶段）收进发布（升版 + 重打发布目录/离线包/清单）。
3. **计数已变**：自检 **48** 项、测试 **484**、static_checks **125** 个 `.py`（文档/发布说明里引用时别写回 51/664/146）。
4. 其余口径沿用上一份交接 `docs/2026-12-31-session-handoff.md` 第 3 节：闸门三态 `scope_gaps`、水印并档 115 + 残墨复核 + verify、抽页解析全页涂黑、打码窗渲染不可中断、退出协议、DeTars DPAPI 信封 + part 逐行 `JJENC1:`、`user_keep.txt` 默认明文 + `encrypt_user_keep`、脱敏成组提交 + 重跑唯一名、许可 Qt 四模块 106 条 / 169 文件 + LGPL 要约至 2029-12-30、CI 英文 locale（禁中文 strftime）+ 1024×768 屏 + ResourceWarning 零门禁。
5. 安全边界不变：导出可外发仅 `verified` 成立；真实卷宗/姓名不进仓库/测试/文档/提交；临时文件 `F:/tmp/workbuddy/<任务>` 并清空。
6. 发布流程踩坑：GitHub 连接偶发 `Connection reset` / `Could not connect`（重试即可）；7z 打包从 stage 目录用 `7z a ... .` 才会包含点文件（`.github` 等）；`git ls-tree` 中文路径要加 `-c core.quotepath=false`。

---

## 4. 待办清单（按优先级）

1. ~~确认 CI~~（run `52895121562` 已全绿，11m31s）。
2. **发 v0.11.3**（把 `6c3a833` 收进发布）：升版 `version.py`、`release_matrix.json` 重生成、发布说明 `docs/2026-12-31-v0.11.3-release-notes.md`、README/AGENTS 发布链接与计数、发布目录 `<发布目录>\JuanJian-v0.11.3`、离线包 + `.sha256` + manifest（流程同 v0.11.2，见 `docs/2026-12-31-v0.11.2-release-notes.md` 与 `docs/2026-12-30-ui-refactor-phase6-release.md`）。
3. **工程债**：覆盖率门禁；mypy 扩大范围；大文件拆分（`ui_qt/quickfind.py` ~3.5k 行 / `main_window.py` ~2.9k / `entity_review.py` ~1.6k）；`except Exception` 收敛为可观测日志。
4. **法务确认**：62 个未加载 Qt DLL（已补归属未剥离）、LGPL 书面要约、MinerU 条款。
5. **性能与真实走查**：多页真实长卷性能基准；`python main.py` + 三工具窗真实卷宗再走查一轮。
6. **已知边界**：速查 SQLite 索引 / 页面缓存 PNG 仍明文敏感级（目录隔离 + 清理）；DPAPI 同账户同机；关闭「敏感产物保护」总开关时 DeTars 退回明文（有意保留可关闭）。
7. **记忆文件**：`.workbuddy/memory/MEMORY.md` 与 `2026-12-31.md` 已更新。

---

## 5. 常用验证命令（仓库根）

```powershell
cd <仓库目录>
git status --short
.\env\Scripts\python.exe tools\static_checks.py          # 125 py / 0
.\env\Scripts\python.exe tools\test_runner.py            # 484 OK，ResourceWarning 0（~5.5 min）
.\env\Scripts\python.exe tools\qt_smoke.py               # 37/37
.\env\Scripts\python.exe selfcheck.py                    # 48/48
.\env\Scripts\python.exe tools\release_check.py --profile repo
.\env\Scripts\python.exe tools\release_check.py --profile package --target <发布目录>\JuanJian-v0.11.2
.\env\Scripts\python.exe tools\make_release_matrix.py --check
.\env\Scripts\python.exe tools\make_hashed_locks.py --check
```

常用路径：仓库 `<仓库目录>`；发布 `<发布目录>`；7z `E:\7-Zip\7z.exe`；临时目录 `<临时目录>\<任务>`（结束清空）。Git Bash 多行中文/引号脚本易 `unexpected EOF`，用 Write 写 `.py`/提交信息到临时文件再跑。

---

## 6. 12:xx 追加：v0.11.3 已发布 + 工程债路线图（最新状态）

- **v0.11.3 已发布**：tag `v0.11.3` = `13da63a`；Release <https://github.com/Benlogos/juanjian/releases/tag/v0.11.3>；离线包 `<发布目录>\卷见-v0.11.3-离线安装包.7z` 2,753,434,027 B，sha256 `c7014ea936184a166f8101f43af4936a4bde19d6e7b1f6567f14c3c96a6735c6`；发布目录 `<发布目录>\JuanJian-v0.11.3`（687 跟踪文件 0 mismatch；较 v0.11.2 删掉 21 个旧 Tk 文件）；CI 双绿（master 52900956673 / tag 52900962068）。
- **工程债框架已搭**：`docs/2026-12-31-engineering-debt-roadmap.md`（偿债框架 v1.0：度量→分级→还款→防新增+棘轮；P0–P5 路线；指标看板）+ `tools/debt_report.py`（只读静态仪表，`--json`/`--top`）+ `tests/test_debt_report.py`（3 项，测试 484 → **487**）。基线：覆盖率 **78%**（进程内）、`except Exception` 423、≥200 行函数 7、最大文件 4,504 行、mypy 3 模块、全量测试 ~5.5 min。
- 提交：`cddff72`（路线图 + 仪表，已 push，其 CI 因 cp1252 挂 1 项）→ `38c97a2`（修 debt_report 在 cp1252 stdout 下 UnicodeEncodeError + `PYTHONIOENCODING=cp1252` 子进程回归；**当时 GitHub 连接超时未 push**，需 `git push origin master`）。push 后应转绿。
- 下一步：确认 `38c97a2` 的 CI 绿 → P0 剩余（coverage 进 `requirements-dev` + CI 只报告不卡阈值）→ P1 mypy 扩 `juanjian_app/` → P2 拆 `desensitize_core.extract_entities`。
- 当前 `version.py` = v0.11.3（已发布，不要再动）；`master` 最新 = `38c97a2`（如再提交交接/文档则其上）。
