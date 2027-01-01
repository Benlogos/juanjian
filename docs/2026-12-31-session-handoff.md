# 2026-12-31 上午交接文档（v0.11.1 发布 + 剩余收口 + 公共基类 + Tk 退役 + 安全边界）

> 给新 session 接手。**先读本文，再读 `docs/2026-12-31-code-review-2-special-report.md`**（第二轮评审整改总报告，含怎么改/为什么/自评）。
> **一句话现状**：仓库 `<仓库目录>`，当前 HEAD = 本交接文档提交（以 `git log -1` 为准），`version.py` 仍是 **v0.11.1**；v0.11.1 已发布（tag/Release = `53c0a08`），其后本地有 **7 个未 push 提交**（6 个功能/报告提交 + 本交接文档）；工作区另有**并行会话未提交的图标/Lucide 改动**，题材外勿动。

---

## 1. 仓库与发布状态（接手先核对）

- 仓库：`<仓库目录>`；当前 `HEAD = master 最新`（本交接文档提交，`git log -1` 可查）；`master` 领先 `origin/master` **7 个提交**（本地已 push 到 `53c0a08` 后新增）：
  1. `e7472f4` fix(ui): 侧栏品牌标改用新版应用图标（juanjian.ico），缺图回退文字占位（并行提交，在本次之前）
  2. `96f5753` feat: v0.11.1 后剩余收口——Qt 其余模块归属归档、主体复核后台保存/恢复、脱敏成组提交+唯一名、TYPE_CHECKING 检查
  3. `7e215b8` refactor(qt): 三工具窗公共基类 `ToolWindowBase`
  4. `ec052f9` feat(retire-tk): 旧 Tk 退役第一阶段（保留代码、入口不拉起 Tk）
  5. `8874b0e` feat(security): DeTars 候选/断点 DPAPI 透明加密 + user_keep.txt 可选加密开关
  6. `5f3d2c8` docs: 第二轮代码评审专项整改报告
  7. 本交接文档提交（docs，含 AGENTS 索引；`git log -1` 可查）
- **v0.11.1 已发布**：tag `v0.11.1` = `53c0a08`；GitHub Release <https://github.com/Benlogos/juanjian/releases/tag/v0.11.1>（Latest）；CI master run `52782942707` / tag run `52782950851` 全绿。
  - 发布目录 `<发布目录>\JuanJian-v0.11.1`（667 跟踪文件 0 mismatch；便携 env 3.11.15 selfcheck 51/51、test_runner 646 OK、qt_smoke 37/37、ui_smoke 19/19、matrix 一致、release_check package 通过）。
  - 离线包 `<发布目录>\卷见-v0.11.1-离线安装包.7z`：2,753,583,141 B，SHA-256 `7cb96a3029bd0eda74497f2972c6d2bcf4f75275a21e1ee5177d28f5896dd932`；`.sha256`、`<发布目录>\v0.11.1-release-manifest.json` 同目录；`7z t` 与解压副本 release_check 通过。
  - 注意：**当前 7 个未 push 提交、以及并行图标改动都不在 v0.11.1 离线包内**；下个版本应发 **v0.11.2**，不要复用/强推 v0.11.1 tag。
- **工作区脏（并行会话未提交）**——接手先 `git status`，不要 `git add -A` / 不要回退：
  - `assets/icons/*.svg` 从自绘 16×16 换成 **Lucide 24×24**（新增 `file-lock / folder-open / scan-text / shield-check / users` 5 个），`assets/icons/README.md`、`licenses/lucide-LICENSE-ISC.txt`、`licenses/README.md`、`THIRD_PARTY_NOTICES.md`、`ui_qt/main_window.py`（侧栏图标名）同步改动。
  - 这批改动**未经本次 664 测试验证**；先确认它是否完成、跑相关测试（`test_qt_ui` / `test_qt_license_archive` / `qt_smoke`）后再单独提交。
- 残留：`<发布目录>\_stage_v0.11.1`、`<发布目录>\_verify_v0.11.1` 两个打包/校验暂存目录（约 7.7GB）因安全删除门禁未删，可手动清理。

---

## 2. 本 session（12-30 22:10 之后 → 12-31 10:40）做了什么

| 主题 | 提交/产物 | 关键内容 |
|---|---|---|
| v0.11.1 发布 | `6132f72` → `046b593` → `fb13709` → `53c0a08` | 升版/发布说明/矩阵；CI 首跑三轮修复：英文 locale 下中文 `strftime` 崩溃（改数字拼接）、小屏 1024×768 测试假设（抽屉/Tk、速查分栏比例、窗口尺寸夹紧）、ruff 2 项未用、mypy `FileLock._handle` 局部 handle、`clean(days=0)` 改 `delete_all=True`；重打离线包；push + tag + Release |
| Qt 其余模块归属归档 | `96f5753` | qtdeclarative 8 条/qttools 2 条/qtlottie 11 条（v6.12.1）；合计 **106 条 / SPDX 32 / components 48 / attribution 89 / 169 文件**；新增 `test_qt_license_archive` 对账；选择补全不剥离 62 个未加载 DLL |
| 其它剩余收口 | `96f5753` | 主体复核保存映射/恢复备份后台化（BusyDialog + saved/restored 事件）；`desensitize_core.run_file` 主稿+说明+映射表成组提交（失败回滚）+ 重跑内容不同整组 `-2/-3` 唯一名；`static_checks` 查 `if TYPE_CHECKING:` import；真实多案评测复跑与基线一致 |
| 三工具窗公共基类 | `7e215b8` | 新增 `ui_qt/tool_window_base.py`：`ToolWindowBase` + `BusyDialog` + `get_clipboard`；统一轮询（`_start_poll/_poll_events/_on_poll`）、清理（`_cleanup/_on_cleanup`）、状态、剪贴板、忙碌窗、主题回调（`changeEvent→_on_theme_changed`）；三窗删 195 行重复；`tests/test_tool_window_base.py` 5 项 |
| 旧 Tk 退役第一阶段 | `ec052f9` | 保留旧 Tk 代码/测试但**无入口**：`main.py` 不再 import `mineru_gui`，恒 Qt；`--ui tk`/`JUANJIAN_UI=tk`/`JUANJIAN_TOOL_UI=tk` 被忽略（仅 stderr 提示）；启动失败写 `home/logs/boot_error.log` + `MessageBoxW` + 退出码 1（不回退 Tk）；主窗删 `_tool_script`，三工具窗恒拉 `*_qt.py`；`install_offline` 只启 `main.py`；提示/README/AGENTS 同步 |
| 安全边界 | `8874b0e` | DeTars 候选/进度整文件 DPAPI 透明信封、`.part.jsonl` 逐行 `JJENC1:` 加密（可追加、旧明文混合续跑）、失败退回明文、`secure_migrate` 支持旧明文迁移；`user_keep.txt` **默认明文** + 独立开关 `encrypt_user_keep`（隐私对话框复选框，切换即时转换、不跟随总开关）；新增 `tests/test_encryption_boundaries.py` 7 项 |
| 专项报告 | `5f3d2c8` | `docs/2026-12-31-code-review-2-special-report.md`（11 P1 改法/理由、P2/P3 主题、8 处分歧取舍、验证证据链、八维自评综合 8.3/10、后续建议） |

### 验证基线（当前 HEAD `5f3d2c8`，工作区并行图标改动之前本机实测）

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` | **664 tests OK**，ResourceWarning **0**（约 6.5 分钟） |
| `tools/static_checks.py` | **146 个 `.py`，0 问题** |
| `tools/qt_smoke.py` | **37/37** |
| `selfcheck.py` | **51/51** |
| `tools/release_check.py --profile repo` | 通过 |
| `tools/make_release_matrix.py --check` / `make_hashed_locks.py --check` | 一致 / 通过 |
| 真实多案评测（`eval_identity.py --cases eval/identity_real/cases.json --json`） | coverage 0.9440 / split 0.0936 / false_merge 0 / 跨文件 0.9044 / 增量 0.9976 / 决策 0.9991，与基线一致 |
| 维护者真实卷宗走查 | 已亲自逐一实验一轮，暂未发现明显 bug |

---

## 3. 关键口径 / 铁律（别改回去）

1. **旧 Tk 入口已断**：`main.py` 是唯一 Qt 入口，永远不要重新加 `mineru_gui` 回退；`choose_ui()` 恒 `"qt"`，`legacy_tk_requested()` 只用于 stderr 提示；启动失败只写日志+弹框+退出 1。旧 Tk 代码（`mineru_gui.py`/`workbench_ui.py`/`*_ui.py`/`ui_theme.py`/`ui_kit.py`/`tray.py`/`drop_target.py`）与旧 Tk 测试/`tools/ui_smoke.py` 暂留，第二阶段再删。
2. **工具窗继承 `ToolWindowBase`**：轮询/清理/状态栏/剪贴板/忙碌窗/主题回调走基类；新逻辑只写 `_on_poll/_on_cleanup/_on_theme_changed/_on_busy_changed`，不要再复制样板；`tests/test_tool_window_base.py` 会断言三窗复用基类方法。
3. **DeTars 加密格式**：候选 `.detars.json`、断点 `.progress` 是 `secure_store` 密文信封（旧明文可读，`secure_store.read_text`）；`.part.jsonl` 每行独立 DPAPI+`JJENC1:` 前缀（可继续追加）；`write_text_secure` 直接 `fsutil.atomic_write_text` 不建 `.lock`，DPAPI 失败/总开关关闭退回明文保证不中断；`secure_migrate` 能迁移旧明文（含 part 逐行）。
4. **`user_keep.txt`**：默认明文（可手改/可迁移）；加密只看 `secure_store.is_user_keep_encrypted()`（`保护设置.json` 的 `encrypt_user_keep`，默认 false），**不要**跟随 `protect_artifacts` 总开关；`manual_rules.load_rules` 走 `secure_store.read_text` 兼容两态；开关切换用 `manual_rules.convert_storage` 原地转换。
5. **脱敏成组提交**：`run_file` 三份产物先写临时文件再统一 `replace`；失败清理回滚；同名旧成品内容相同幂等覆盖、不同则整组 `-2/-3` 唯一名。
6. **许可归档口径**：Qt 6.12.1 四模块 **106 条 / SPDX 32 / components 48 / attribution 89 / 169 文件**（`test_qt_license_archive` 对账）；76 个 Qt6 DLL 清单（14 加载 + 62 未加载）在 `licenses/PySide6-6.12.1-NOTICE.md`；LGPL 书面要约至 2029-12-30。**注意**：并行图标改动把 `assets/icons` 换成 Lucide ISC，会改动 `THIRD_PARTY_NOTICES.md` / `licenses/README.md` 中自制资产段，接手时与许可归档测试/口径一并核对。
7. **v0.11.1 tag 已是最终 `53c0a08`**：CI 修复期间曾强制更新标签，现在不要再动 `v0.11.1`；下个版本走 `v0.11.2`。
8. **CI 环境特征（踩过的坑）**：Windows runner 是**英文 locale**（禁止 `strftime` 带中文格式串，用数字拼接）；屏幕约 **1024×768**（窗口尺寸/测试不要假设宽屏大窗口）；mypy 对新版依赖可能更严（`fsutil` 已改局部 handle）；`tests/test_runner.py` 卡 `ResourceWarning` 零（测试里 `open()` 一律 `with`）；`qt_smoke` 用 offscreen 真事件循环。
9. **安全边界不变**：导出可外发仅 `verified` 成立；打码自检未通过文案保持红字、无符号；真实卷宗/姓名不进仓库/测试/文档/提交；临时文件在 `F:/tmp/workbuddy/<任务>` 并清空。

---

## 4. 待办清单（按优先级）

1. **处理并行未提交的图标改动**：确认 Lucide 替换完成度；更新/核对 `assets/icons/README.md`、`THIRD_PARTY_NOTICES.md`、`licenses/README.md`、`licenses/lucide-LICENSE-ISC.txt`；跑 `tests/test_qt_ui.py`、`test_qt_license_archive.py`、`qt_smoke.py`；单独提交（不要混进别的主题）。
2. **push 7 个本地提交**（`e7472f4`、`96f5753`、`7e215b8`、`ec052f9`、`8874b0e`、`5f3d2c8`、本交接文档提交）+ **发 v0.11.2**（建议）：
   - 升版 `version.py`、`release_matrix.json` 重生成、README/AGENTS/发布说明（`docs/2026-12-31-v0.11.2-release-notes.md`）；
   - 重打发布目录/离线包/清单（流程见 `docs/2026-12-30-ui-refactor-phase6-release.md` 与上份交接：复制上一版目录 → `home/config.yaml` `base_dir` 改新目录 → `git -c core.autocrlf=false archive --format=zip HEAD` 解压覆盖 → 逐文件 git blob 比对 0 mismatch → 便携 python `env\python.exe` 跑 selfcheck/matrix/release_check/test_runner/qt_smoke/ui_smoke → 净化暂存（排除 `home` 除 `models`、`output/eval/_backup/_rt/__pycache__/*.pyc/*.pyo`）→ `E:\7-Zip\7z.exe a -t7z -mx=5 -mmt=on` → `7z t` + sha256 + `<发布目录>\v0.11.2-release-manifest.json`）。
   - 注意安全删除门禁阻止批量删除，stage 用新目录名；老模板 payload 的 `home/config.yaml` 含 MinerU token，不要打印/入库。
3. **旧 Tk 退役第二阶段**：删除/归档旧 Tk 源文件（`mineru_gui.py`、`workbench_ui.py`、`ui_theme.py`、`ui_kit.py`、`tray.py`、`drop_target.py`、`*_ui.py`）与旧 Tk 测试/`tools/ui_smoke.py`；同步缩减 `selfcheck.py`（51 项中与旧 Tk 文件相关项）与 README/AGENTS；预计测试从 664 明显变轻，且消除双栈残留。删除前确认没有外部脚本/旧版文档依赖，`git mv` 归档或直接删按维护者拍板。
4. **并行图标 / 许可**：若 Lucide 替换导致旧 `tests/test_qt_ui.py` 的图标名断言/宽高/许可文档不一致，顺手修正；`assets/icon/README.md` 拓片来源保持。
5. **真实走查与性能**：维护者已完成一轮无明显 bug；建议再跑一遍 `python main.py` + 三工具窗真实长卷（含 DeTars 加密后生成/续跑、user_keep 开关转换、Tk 退役后启动链路）；真实多页扫描基准未重跑（核心未改，可留观察）。
6. **工程债**：无覆盖率门禁；mypy 仅 3 个小模块；`except Exception` 仍多；大文件 `ui_qt/quickfind.py` (~3.5k 行)/`main_window.py` (~2.9k)/`entity_review.py` (~1.6k) 可继续拆；全量测试约 6.5 分钟（旧 Tk 测试占一部分，第二阶段删除后应下降）。
7. **许可/法务**：法务最终确认（Qt 62 个未加载 DLL、LGPL 要约、MinerU 条款）；如要求再评估剥离未加载 DLL；新增/升级依赖时重生成 `licenses/` 与 `licenses/TRANSITIVE-LICENSES.md`。
8. **旧竞态/已知边界**：速查 SQLite 索引/页面缓存 PNG 仍为明文敏感级（靠目录隔离/清理/7 天清理，未做逐文件加密）；DeTars/user_keep DPAPI 都绑定当前 Windows 账户+机器；DeTars 加密在用户关闭「敏感产物保护」总开关时退回明文（有意保留可关闭）。
9. **记忆文件更新**：新 session 开始时读 `MEMORY.md` 与 `2026-12-31.md`；收尾时把新提交/结论补进 `.workbuddy/memory/`。

---

## 5. 接手阅读顺序

1. 本文
2. `docs/2026-12-31-code-review-2-special-report.md`（**总报告，最高信息密度**）
3. `docs/2026-12-31-tool-window-base.md`
4. `docs/2026-12-31-tk-retirement-phase1.md`
5. `docs/2026-12-31-security-boundaries-detars-and-user-keep.md`
6. `docs/2026-12-31-license-archive-and-p2-leftovers.md`
7. `docs/2026-12-30-v0.11.1-release-notes.md`
8. 需要背景时再读 `docs/2026-12-30-session-handoff-review2-round.md` / `docs/2026-12-30-ui-refactor-phase6-release.md`

## 6. 常用验证命令（仓库根）

```powershell
cd <仓库目录>
git status --short
.\env\Scripts\python.exe tools\static_checks.py          # 146 py / 0
.\env\Scripts\python.exe tools\test_runner.py            # 664 OK，ResourceWarning 0（~6.5 min）
.\env\Scripts\python.exe tools\qt_smoke.py               # 37/37
.\env\Scripts\python.exe selfcheck.py                    # 51/51
.\env\Scripts\python.exe tools\release_check.py --profile repo
.\env\Scripts\python.exe tools\release_check.py --profile package --target <发布目录>\JuanJian-v0.11.1
.\env\Scripts\python.exe tools\make_release_matrix.py --check
.\env\Scripts\python.exe tools\make_hashed_locks.py --check
```

常用路径：仓库 `<仓库目录>`；发布 `/<发布目录>`；7z `E:\7-Zip\7z.exe`；临时目录 `<临时目录>\<任务>`（结束清空）。Git Bash 多行中文/引号脚本易 `unexpected EOF`，用 Write 写 `.py` 脚本到 F 盘再跑或用 Edit 工具。安全删除门禁拦 >50 文件批量删（`shutil.rmtree`/PowerShell `Remove-Item`），打包用新 stage 目录名、不删旧目录。
