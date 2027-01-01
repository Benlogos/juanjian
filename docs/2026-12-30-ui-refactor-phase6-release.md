# 卷见 UI 重构 Phase 6（发版收口）：v0.11.0

- 日期：2026-12-30
- 前置：Phase 5 三工具窗全部迁 Qt（`docs/2026-12-30-ui-refactor-phase5-1-entity-review.md`、`phase5-2-ocr-review.md`、`phase5-3-quickfind.md`）
- 维护者拍板：**版本号 v0.11.0 + 全套发版**（升版 + 重建 release 目录 + 离线包 + 校验 + push master/tag + GitHub Release）
- 本批把 Phase 0~5 的 UI 重构与 v0.10.0 之后的真实反馈修复、速查增强一起收口为 **v0.11.0**

## 1. 本批交付

| 项 | 实现 | 说明 |
|---|---|---|
| Qt 内含第三方组件逐项归档 | `licenses/Qt-6.12.1-ThirdPartyNotices.md` + `licenses/qt-6.12.1-thirdparty/` | 按 Qt 官方 `qt/qtbase` 标签 `v6.12.1` 的 `qt_attribution.json` 与 `LICENSES/` 逐项读取（经 GitHub API）：qtbase **85 个组件条目**（FreeType / HarfBuzz / libpng / libjpeg-turbo / PCRE2 / zlib / double-conversion / md4c / SQLite / libpng 等）；**qtsvg 无 `qt_attribution.json`（无内置第三方组件）**。归档 149 份文件：`SPDX/` 27 份（Qt `LICENSES/` 被引用文本）、`components/` 43 份（组件自带许可文件）、`attribution/` 79 份（原始 `qt_attribution.json` 扁平化；85 个条目共用 79 份原件，2026-12-30 复核按实物更正原记 45/85）。同步更新 `THIRD_PARTY_NOTICES.md`、`licenses/PySide6-6.12.1-NOTICE.md` §4、`licenses/README.md`、`docs/dependency-policy.md` 变更记录 |
| 离线安装 allowlist / 便携 env | `tools/install_offline.py` + 便携 env 补装 PySide6 | 修复 `_copy_tree`：顶层就是敏感产物目录（速查/导出/复核/校阅/待复核导出）时也一律不带（此前 robocopy `/XD` 只排除子目录）；新增测试 `test_install_offline_allowlist_keeps_pyside6_and_qt_plugins`（allowlist 保留 `PySide6`/`shiboken6` 与 `qwindows.dll`/`qsvg.dll`/`qmodernwindowsstyle.dll`/`QtCore.pyd`/`QtWidgets.pyd`/`QtSvg.pyd`，排除敏感产物与 `eval/`）。便携 env（Python 3.11.15）补装 `PySide6-Essentials==6.12.1` + `shiboken6==6.12.1`（与开发机同版本 wheel 目录），实测 offscreen + windows 原生平台、QtSvg 渲染、插件路径指向便携 env |
| 便携 3.11.15 测试稳定性 | 17 个 Tk 测试模块补 `tearDownModule` | 便携 Python 3.11.15 跑全量测试时旧 Tk 测试遗留的 Tcl 解释器在后台线程被 GC 回收 → `Tcl_AsyncDelete: async handler deleted by the wrong thread` 崩溃（开发机 3.11.9 仅时序侥幸）；给所有创建 `tk.Tk()` 的测试模块补 `tearDownModule(): gc.collect()`（主线程回收）。便携 587 tests OK |
| 升版与发布矩阵 | `version.py` → `v0.11.0`；`release_matrix.json` 重新生成 | 依赖版本/锁未变（env 121 / pii-env 23），仅版本号变化；`make_release_matrix.py --check` 开发机与便携均一致 |
| `.gitattributes` | `*.svg text eol=lf` | 避免 `core.autocrlf=true` 下 `git archive` 把 SVG 图标转成 CRLF（发布目录逐文件 blob 比对 0 mismatch） |
| 文档同步 | `README.md` / `AGENTS.md` / `licenses/README.md` / `docs/dependency-policy.md` / 发布说明 / 本报告 | README：工作台引擎改 PySide6/Qt 6.12.1（`--ui tk` 回退）、目录结构补 `ui_qt/` `juanjian_app/` `*_qt.py` `main.py`、离线包文件名 v0.11.0、外观主题即时生效、依赖/磁盘/许可段；AGENTS：依赖体积、`ui_theme`/`main.py` 行说明、Phase 6 报告与发布说明索引；发布说明 `docs/2026-12-30-v0.11.0-release-notes.md` |
| 发布目录 | `<发布目录>\JuanJian-v0.11.0` | 以 v0.10.0 目录为基（便携 env/pii-env 3.11.15、模型、home/models）+ 便携 env 补装 PySide6 + `home/config.yaml` base_dir 指向 v0.11.0 + `git -c core.autocrlf=false archive HEAD` 解压覆盖；逐文件 git blob sha1 比对 **648 跟踪文件 / 0 missing / 0 mismatch**；便携 `selfcheck.py` **44/44**、`make_release_matrix --check` 一致、`release_check --profile package` 通过 |
| 离线包 | `<发布目录>\卷见-v0.11.0-离线安装包.7z` + `.sha256` + `v0.11.0-release-manifest.json` | 净化暂存副本：排除 `home` 除 `models` 外全部、`output`/`eval`/`_backup`/`_rt`、`_安装备份_*`、`__pycache__`/`*.pyc`/`*.pyo`；7z `-mx=5 -mmt=on`（`E:\7-Zip\7z.exe`）；体积约 **2.75 GB**（较 v0.10.0 +约 50MB，PySide6/Qt 约 +220MB 原始、压缩后约 +50MB）；`7z t` 通过；解压副本再跑 `release_check --profile package` 通过；旧包（v0.10.0 及更早）保留回滚 |
| 推送与 Release | `git push origin master` + tag `v0.11.0` + GitHub Release | Release 页用 `docs/2026-12-30-v0.11.0-release-notes.md` 作说明；离线包超 2GB 附件上限，与 v0.10.0 一样不上传附件（本地/网盘分发） |

## 2. 本批修掉的两个问题

1. **离线安装 allowlist 顶层敏感目录漏排除**：`_copy_tree` 顶层循环只跳过 `_TOP_SKIP` 与 `_` 开头项，若源目录顶层存在 `速查/导出/复核/校阅` 目录会整目录复制（robocopy `/XD` 只排除源内的子目录，不排除源根本身）；已补 `if name in _SENSITIVE_DIRS: continue`，并用测试锁住。
2. **便携 Python 3.11.15 全量测试 `Tcl_AsyncDelete` 崩溃**：旧 Tk 测试的根窗口销毁后 Tk 对象带循环引用，后续后台线程（`test_engine_lifecycle` 等）分配内存触发 GC 在错误线程回收 Tcl 解释器；给 17 个创建 `tk.Tk()` 的测试模块加 `tearDownModule` 主线程 `gc.collect()` 后便携全量 587 tests OK（开发机同样 587 OK）。

## 3. 新增 / 修改文件

- 新增：`licenses/Qt-6.12.1-ThirdPartyNotices.md`、`licenses/qt-6.12.1-thirdparty/`（SPDX 27 / components 43 / attribution 79；2026-12-30 复核按实物更正原记 45/85）、`docs/2026-12-30-v0.11.0-release-notes.md`、本报告
- 修改：`version.py`、`release_matrix.json`、`README.md`、`AGENTS.md`、`THIRD_PARTY_NOTICES.md`、`licenses/README.md`、`licenses/PySide6-6.12.1-NOTICE.md`、`docs/dependency-policy.md`、`tools/install_offline.py`（文案 + 顶层敏感目录排除）、`.gitattributes`、`tests/test_b2_guardrails.py`（+1 项 allowlist 测试）、17 个 Tk 测试模块（`tearDownModule`）
- 未改：核心引擎/业务算法（抽取/归并/打码/速查引擎/OCR 校阅核心）与旧 Tk 界面代码

## 4. 验证快照

| 门禁 | 结果 |
|---|---|
| `unittest discover -s tests`（开发机 3.11.9） | **587 tests OK** |
| `unittest discover -s tests`（便携 env 3.11.15） | **587 tests OK** |
| Qt 测试 7 模块（ui/main_window/phase4/phase4b/entity_review/ocr_review/quickfind） | 126 项（含在全量 587 中） |
| `selfcheck.py`（开发机 / 便携） | 44/44 / 44/44 |
| `tools/static_checks.py` | 136 个 `.py`，0 问题 |
| `tools/ui_smoke.py --no-shots`（旧 Tk，开发机 / 便携） | 19/19 / 19/19 |
| `tools/release_check.py`（repo / package 发布目录 / package 解压副本） | 通过 / 通过 / 通过 |
| `tools/make_release_matrix.py --check`（开发机 / 便携） | 一致 / 一致 |
| `tools/make_hashed_locks.py --check` | env 121 / pii-env 23，均有 hash |
| 便携 Qt 冒烟（offscreen + windows 原生平台 / QtSvg / 主窗四视图 + 主题即时切换 + 32 命令） | 通过 |
| 发布目录跟踪文件比对 | 648 文件 / 0 missing / 0 mismatch |
| 离线包 `7z t` / 解压后 `release_check --profile package` | 通过 / 通过 |
| 离线包体积 / 校验值 | 约 2.75GB（较 v0.10.0 约 +50MB；最终字节数 / SHA-256 / `7z t` 统计见 `v0.11.0-release-manifest.json`） |

## 5. 产物

- 仓库：`master` 推送至 `origin`，tag **`v0.11.0`**；GitHub Release `v0.11.0`（说明用发布说明文档）。
- 发布目录：`<发布目录>\JuanJian-v0.11.0`（便携 env/pii-env 3.11.15 + PySide6-Essentials 6.12.1 + 模型 + 代码快照 + 许可归档）。
- 离线包：`<发布目录>\卷见-v0.11.0-离线安装包.7z` + `.sha256` + `v0.11.0-release-manifest.json`（含提交清单、校验值、验证快照、排除项、旧包保留清单）。
- 旧版本目录/离线包保留回滚。

## 6. 尚未做 / 后续

- 真实卷宗走查（`python main.py` 主窗 + 三个工具窗真实任务）建议维护者亲自跑一遍（本批只做了合成数据走查与自动测试）。
- `tools/ui_smoke.py` 仍只覆盖旧 Tk 工作台；Qt 主窗/工具窗自动冒烟可后续补。
- 旧 Tk 退役（`mineru_gui.py` 改名/归档）等回退期（至少一个发布周期）结束后再做。
- 真实多案评测与多页扫描基准本版未重跑（核心抽取/归并/打码/速查引擎未改，沿用 v0.10.0 基线）。

## 7. 验证命令

```powershell
cd <仓库目录>
git status --short
git log --oneline -6
.\env\Scripts\python.exe -m unittest discover -s tests        # 587 OK
.\env\Scripts\python.exe selfcheck.py                          # 44/44
.\env\Scripts\python.exe tools\static_checks.py                # 136 py / 0
.\env\Scripts\python.exe tools\release_check.py                # repo 通过
.\env\Scripts\python.exe tools\make_release_matrix.py --check  # 一致
.\env\Scripts\python.exe tools\make_hashed_locks.py --check    # 121 / 23
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots          # 19/19
# 便携发布目录
cd <发布目录>\JuanJian-v0.11.0
.\env\python.exe selfcheck.py                                  # 44/44
.\env\python.exe -m unittest discover -s tests                 # 587 OK
.\env\python.exe tools\release_check.py --profile package --target O:/release/JuanJian-v0.11.0
```
