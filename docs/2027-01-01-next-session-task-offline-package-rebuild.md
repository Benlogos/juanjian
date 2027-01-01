# 下一 session 第一任务：从干净树重建 v0.12.0 离线安装包 / 发布目录（隐私安全第一）

> **2027-01-01 11:xx 状态更新**：离线包/发布目录已按旧 tag 重建过一版，但随后完成复核残留修复 + 语料统计指纹清理 + 历史重建为单基线（tag `v0.12.0` 已移动）→ **旧包作废**，须按新基线重打；流程参考本任务书与 `docs/2027-01-01-clean-history-rebuild.md`。

> **状态：✅ 已完成（2027-01-01）** —— 发布目录 31,643 文件 / 3,622,655,075 字节；离线包 2,598,441,445 字节，SHA-256 `7d30b0526ed81c40929654d816e3ab5b764bc5d49a2223ee5f5fcc05e6fc89a0`；发布检查 / 隐私门禁 / `7z t` / 解压复验 / 安装器冒烟（48/48）全通过。做法、口径取舍（白名单优先、开发面 162 文件不随包、`home` 仅 `models`、`tools` 最小集 5 文件）与验证快照见 `docs/2027-01-01-v0.12.0-offline-package-release.md`。**⚠️ 对外分发前先看该报告 §8**：并行只读隐私复核提示 tag 内 `desensitize_core.py` / `desens_rules.py` 注释仍有疑似真实残片（随包），修复/定案前不建议分发。以下为原任务书正文（留档）。

- 来源：维护者 2027-01-01 指示——「**重建离线包，但是要确保离线包相关文件也不发生可能的信息泄露事故**」；对应 `docs/2027-01-01-privacy-incident-retrospective.md` §六.1。
- 当前状态：`version.py` = **v0.12.0**；`release_matrix.json` 已对齐（仅版本号变化）；tag `v0.12.0`（新历史 `4f99e8f` 基线 → `2f45f1e` tag v0.12.0 → `6e6113b` 复盘报告，tip 以 `git log -1` 为准）；GitHub Release `v0.12.0` 已有（无附件）；**`<发布目录>` 为空**（旧发布目录 / 离线包在隐私追回中已清除，`<隔离目录>` 里只剩 `home-state` 23MB + `repo-data` 36MB，**不是发布基线、不可复用**）。
- 源码侧验证已全绿（发版时实测）：518 tests / coverage 80.67% / static 142 py 0 / ruff 0 / release_check repo 通过 / matrix·locks 通过 / 隐私门禁 `--history` 0 项 / qt_smoke 37/37 / selfcheck 48/48。
- 目标产物（全部放 `<发布目录>\`）：
  - 发布目录：`<发布目录>\JuanJian-v0.12.0\`
  - 离线包：`<发布目录>\卷见-v0.12.0-离线安装包.7z` + `<发布目录>\卷见-v0.12.0-离线安装包.7z.sha256`
  - 清单：`<发布目录>\v0.12.0-release-manifest.json`（提交号 / tag、文件数、字节数、sha256、验证快照、排除项）

---

## 1. 硬约束（隐私安全，第一位；任何一条不满足就不算完成）

1. **只从干净 git 树构建**：代码一律来自 `git -c core.autocrlf=false archive --format=zip v0.12.0`（解到 stage 后展开）。**不许**从工作区直接拷代码 / 缓存 / 旧发布目录 / quarantine 复用（工作区当前可能带着并行会话未提交改动：`juanjian_app/config.py`、`ui_qt/dialogs.py`、`ui_qt/main_window.py` 等 5 个文件，**不得带入**；若维护者要求收新改动应走新版本号，不要动已发 tag）。
2. **只带白名单内容**：顶层白名单参照 `tools/install_offline.py` 的 `_TOP_ALLOW_DIRS`（`assets` / `juanjian_app` / `licenses` / `ui_qt` / `env` / `pii-env` / `models` / `home`）+ 白名单散文件（`*.py` / `*.bat` / `*.cmd` / `*.ps1` / `*.ico` / `*.toml` / `*.txt` / `*.md` / `release_matrix.json`）。
3. **严禁带入任何本机 / 用户数据**：
   - `home/` 在包里**只保留 `models/`**——`home/config.yaml` 里有 `doclib.auth.token`、指向本机 `<仓库目录>\home\models` 的 `model.base_dir`，**绝不入包**（安装器 `install_offline.py` 会在目标机重写 config）；
   - 不得入包：`output/`、`eval/`、`_backup/`、`_rt/`、`blobs/`、`doclib.db`、`logs/`、`*.log`、`gui.json`、`界面设置.json`、`保护设置.json`、`quickfind_state.json`、`workbench_state.json`、`操作记录*`、`events.jsonl`、`*.gold.json`、`速查/`、`导出/`、`复核/`、`校阅/`、`待复核导出/`、`待脱敏/`、`user_keep.txt`、`*.脱敏*.md`、`*.标注*.md`、`OCR校阅*`、`OCR校正稿.md`、`索引.sqlite`、`*.detars.json*`、`_安装备份_*`、`desktop.ini`；
   - 不得入包：`.git/`、`.gitignore`、`.gitattributes` 以外的隐藏开发文件如无需要可不带、`__pycache__/`、`*.pyc` / `*.pyo`、`.coverage*`、`.mypy_cache/`、`.ruff_cache/`、`.pytest_cache/`、`env/`/`pii-env/` 内残留的测试/日志缓存。
4. **env / pii-env 必须可移植且干净**：**不能直接拷开发机 venv**（`env\pyvenv.cfg` 指系统 Python 3.11.9、绝对路径写死）。用**便携 Python 3.11.15**（3.11/cp311 系列，与 `release_matrix.json` 的「便携 3.11.15 / 开发机 3.11.9」口径一致）+ 按 `requirements-env.lock.txt` / `requirements-pii.lock.txt`（`--require-hashes`）装出 `env/`、`pii-env/`；`env/` 另需 `PySide6-Essentials==6.12.1` + `shiboken6==6.12.1`（见 `licenses/` 与 `docs/2026-12-30-ui-refactor-phase6-release.md`）。`pyvenv.cfg` 不得含本机绝对路径（便携包用包内相对/可搬结构，参考旧版便携目录做法），装完清 `__pycache__`。
   - **来源需先确认**：便携 Python 3.11.15（python.org 3.11.15 embeddable/安装包 或本机缓存）、wheel（`%LOCALAPPDATA%\pip\cache` 或 PyPI）。若网络/来源拿不到：**如实记录卡点并交接**，不要退回用开发机 3.11.9 venv 硬改路径冒充便携包。
5. **构建后必须对“包本身”做隐私 / 发布双重扫描**（不能只扫仓库）：
   - `env\python.exe tools\release_check.py --profile package --target <发布目录或 stage>`；
   - `env\python.exe tools\check_sensitive_content.py --root <发布目录或 stage>`（非 git 目录走目录遍历；注意其 `_SKIP_DIRS` 会跳过 `env` / `pii-env` / `models` / `home` / `output` / `eval` 等目录——这些目录要**单独核**：只允许官方分发物/模型文件，逐目录列表确认无自建 `.py/.md/.txt/.json` 说明、日志、manifest 混入；`home/` 只能有 `models/`，`env`/`pii-env` 查 `pyvenv.cfg`）；
   - 对包内所有 `.md` / `.txt` / `.json`（含 `licenses/`、README、manifest、说明）再跑一遍 PII 正则/历史摘要抽查（等价于门禁的 `scan_text`），并 `grep`：不得出现 `O:\`、`C:\Users\`、本机用户名、`doclib` token、`eval/` 路径、`quarantine`；
   - `7z t` 通过；**从 7z 解压出的副本再跑一次** `release_check --profile package` + 门禁（确认压缩包本身不夹带）。
6. **manifest / sha256 / 说明文档不写本机隐私**：路径用相对名或 `<发布目录>` 占位；`.sha256` 只含哈希与文件名；发布说明 / 交接里的「未重建」改为「已重建」时写清字节数、sha256、7z 统计、验证结果（门禁也会扫提交信息与文档）。
7. **临时目录要清**：stage / 解压验证目录用 `<发布目录>\_stage_v0.12.0`、`<发布目录>\_verify_v0.12.0`（或 `<临时目录>/<任务>`），结束清掉（`<发布目录>` 最终只留：发布目录 + 7z + `.sha256` + manifest）。

---

## 2. 建议步骤（前版流程见 `docs/2026-12-30-ui-refactor-phase6-release.md`、`docs/2026-12-31-v0.11.3-release-notes.md`）

1. **读料**：`docs/2027-01-01-privacy-incident-retrospective.md`（§2.4 / §2.5 / §六）、`docs/2026-12-30-ui-refactor-phase6-release.md`、`tools/install_offline.py`、`install.ps1` / `install.bat`、`tools/release_check.py`、`tools/check_sensitive_content.py`、`tools/make_release_matrix.py`、`release_matrix.json`。
2. **备料**：取得便携 Python 3.11.15 + 两份 lock 对应 wheel；确认 `home/models`（MinerU，17 文件，`tools/mineru_sha256.json`）与 `models/detars-pii`（10 文件，`tools/detars_sha256.json`）完整——模型来自本机仓库工作区（模型是官方权重、不是用户数据，但**不要带 `home` 其它任何文件**）；先核对模型文件 sha256（`tools/verify_models.py` 或清单）。
3. **搭 stage**（`<发布目录>\JuanJian-v0.12.0`）：
   - `git -c core.autocrlf=false archive --format=zip v0.12.0` → 解压到 stage（代码 = tag 快照，含 `README.md` / `AGENTS.md` / `docs/`？**建议不把 `docs/`、`tests/`、`tools/` 这些开发面带进发布目录**——前版发布目录是“净化 stage”：不含 `tests/`、`eval/`、`output/`、`_backup/`、`_rt/`；`tools/` 里至少 `install_offline.py` 等安装所需保留？参照 `install_offline.py` 的 `_TOP_ALLOW_DIRS`（不含 tools/tests/docs）与 `install.ps1` 的依赖，逐文件比对前版清单口径）；
   - 依 lock 装 `env` / `pii-env`（3.11.15）→ 拷 `PySide6-Essentials` / `shiboken6`（如适用）→ 拷模型到 `home/models`、`models/detars-pii` → `home` 只留 `models`；
   - 清 `__pycache__` / `*.pyc` / `*.pyo` / `.coverage*` / `.pytest_cache` / `.mypy_cache` / `.ruff_cache` / `desktop.ini` / `_安装备份_*`。
4. **便携验证**（stage 内 `env\python.exe`）：
   - `selfcheck.py` 48/48；
   - `tools/make_release_matrix.py --check`（便携环境应与矩阵一致，允许 3.11.15 vs 3.11.9 的 major.minor 系列口径）；
   - `tools/qt_smoke.py` 37/37（native windows 平台；如仅 offscreen 需说明）；
   - `release_check.py --profile package --target <stage>` 通过；
   - `check_sensitive_content.py --root <stage>` 0 项 + 对跳过目录单独核；
   - 逐文件 git blob 比对（`git ls-tree -r v0.12.0` 的 tracker 文件 vs stage：0 missing / 0 mismatch；使用 `-c core.quotepath=false`）。
5. **打包**：在 stage 目录内 `<7z 路径>\7z.exe a -t7z -mx=5 -mmt=on <发布目录>\卷见-v0.12.0-离线安装包.7z .`（用 `.` 以包含点文件；确认不含上条禁止清单）。`7z t` 测试；`certutil -hashfile ... SHA256`（或 python hashlib）写 `.sha256`。
6. **解压复验**：解到 `<发布目录>\_verify_v0.12.0` → 再跑 `release_check --profile package --target` + 门禁 + `env\python.exe selfcheck.py`（或用安装器 `install.bat` 冒烟：安装到临时目录 → 启动检查）。
7. **manifest**：`<发布目录>\v0.12.0-release-manifest.json`（schema 参考前版：版本/提交/tag/生成时间/发布目录文件数/7z 字节数/sha256/7z 统计/验证快照/排除项清单/回滚说明；不写本机路径与用户名）。
8. **文档 + 提交**：更新 `docs/2026-12-31-v0.12.0-release-notes.md` §3/§5（「未重建」→「已重建」+ 产物校验值）、本任务书状态；新增 `docs/2027-01-01-v0.12.0-offline-package-release.md`（做法/隐私清单/验证快照/产物）、`AGENTS.md` 索引；`git add` 仅相关文件 → commit → push（docs-only，CI 走一遍）；可选 `gh release edit v0.12.0 --notes-file docs/...`（**不上传 >2GB 附件**）。
9. **收尾**：清 `_stage_*` / `_verify_*` / 临时目录；确认 `<发布目录>` 最终 = `JuanJian-v0.12.0\` + `卷见-v0.12.0-离线安装包.7z` + `.sha256` + `v0.12.0-release-manifest.json`；把实测结果写进交接。

---

## 3. 验收清单

| 项 | 期望 |
|---|---|
| 来源纯洁 | 代码 = `git archive v0.12.0`；无工作区未提交内容；无旧发布目录/quarantine 复用；无 `.git` |
| 数据零带入 | `home/` 仅 `models/`；包内无 `home/config.yaml`、无 `doclib.db`/日志/状态/操作记录/导出/脱敏产物/`eval`/`output`/`gold.json`/`user_keep.txt` |
| 缓存零带入 | 无 `__pycache__`/`*.pyc`/`*.pyo`/`.coverage*`/`.pytest_cache`/`.mypy_cache`/`.ruff_cache` |
| 便携环境 | `env`/`pii-env` = Python 3.11.15 便携构建；`pyvenv.cfg` 无本机绝对路径；依赖按 lock（env 121 / pii-env 23）+ PySide6-Essentials 6.12.1 |
| 模型完整 | `home/models` 17 文件与 `tools/mineru_sha256.json` 一致；`models/detars-pii` 10 文件与 `tools/detars_sha256.json` 一致 |
| 便携验证 | `selfcheck` 48/48；`make_release_matrix --check` 一致；`qt_smoke` 37/37（或说明 offscreen 口径）；`release_check --profile package` 通过 |
| 包隐私门禁 | `check_sensitive_content --root <stage>` 0 项；跳过目录单独核 0 违规；`grep` 无 `O:\`/`C:\Users\`/用户名/`doclib` token；7z 解压副本复验通过 |
| 产物 | `<发布目录>\JuanJian-v0.12.0\`、`卷见-v0.12.0-离线安装包.7z` + `.sha256`、`v0.12.0-release-manifest.json`；manifest 无本机隐私；`_stage_*`/`_verify_*` 已清 |
| 文档与提交 | 发布说明/报告/AGENTS 更新并 push；CI docs-only 通过；未改动 tag `v0.12.0` 与已发 Release 的代码指向（如要去掉 Release 上「离线包未重建」的说明用 `gh release edit`） |

---

## 4. 风险与坑（优先看）

- **`home/config.yaml` 含 `doclib.auth.token`** 和本机路径：`home` 只带走 `models/`；`install_offline.py` 的 `_HOME_ALLOW_FILES` 里有 `config.yaml` 是**安装时**从包内复制到目标机的白名单，不等于打包时要把开发机的 config 放进去。
- **git archive 不含 `.gitignore` 里的 `home/`、`output/`、`eval/` 等**，别手滑从工作区 `robocopy` 整个 `home`；模型要单独从 `home/models` 拷。
- **`.gitattributes`**：`*.svg text eol=lf`；archive / 解压用 `-c core.autocrlf=false`，避免 SVG 变 CRLF 导致逐文件 blob 比对 mismatch。
- **7z 在 stage 目录内用 `.` 打包**（否则漏点文件）；7z 版本 `<7z 路径>\7z.exe`。
- **门禁 `--root` 对非 git 目录会跳过 `env` / `pii-env` / `models` / `home` / `output` / `eval` / `_backup` / `_rt`**：不能只看「0 项」就放心——必须对这些目录单独核（列表 + 无自建文本 + `home` 仅 models）；`release_check --profile package` 是另一道（查敏感产物/树形）。
- **并行会话仍在动工作区**（当前 5 个未提交文件）：构建只认 tag；不要把并行改动带进包；也不要 `git add` 它们的文件。
- **`portable Python 3.11.15` 与 wheel 来源是最大不确定项**：先确认来源/网络；拿不到就如实交接收卡点，不要用开发机 3.11.9 venv 冒充便携包（`pyvenv.cfg` 指系统 Python 的包到别人机器跑不起来，且 `<仓库目录>\env` 含本机绝对路径）。
- 发布目录/说明/manifest/提交信息都不能写本机用户名或绝对路径（隐私门禁会拦，也会随包分发）。
- 临时 stage/解压目录别留在 `<发布目录>`；结束清干净（前版 `_stage_*` 每份 ~3.7GB）。

---

## 5. 参考

- `docs/2027-01-01-privacy-incident-retrospective.md`（事故复盘、隐私规则、§六.1 本任务）
- `docs/2026-12-30-ui-refactor-phase6-release.md`（前版发版收口：发布目录/离线包/校验/清单）
- `docs/2026-12-31-v0.11.3-release-notes.md`（前版发布说明「产物与校验」口径）
- `docs/2026-12-31-session-handoff-late.md`（本 session 交接、口径、命令）
- `tools/install_offline.py`、`install.ps1`、`install.bat`、`tools/release_check.py`、`tools/check_sensitive_content.py`、`tools/make_release_matrix.py`
