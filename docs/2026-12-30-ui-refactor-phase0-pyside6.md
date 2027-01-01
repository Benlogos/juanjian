# 卷见 UI 重构 Phase 0：PySide6 依赖验证与决策记录

- 日期：2026-12-30
- 基线：`master` `0b06393`（工作区干净；本阶段**未**改主环境 `env/`、未升版本、未打包）
- 计划来源：workspace `ui_prototypes/B方案界面重构计划.md`（B 方案 PySide6 / Qt Widgets）。
- 探针脚本：`tools/pyside6_probe.py`（不依赖业务模块）。

## 1. 开工基线（全部门禁通过）

| 门禁 | 结果 |
|---|---|
| `env\Scripts\python.exe -m unittest discover -s tests` | **443 tests OK**（87s） |
| `tools/static_checks.py` | 89 个 `.py`，0 问题 |
| `tools/ui_smoke.py --no-shots` | **19/19 passed** |
| `selfcheck.py` | **44 项通过，0 失败** |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `--check-files` | 一致（0 差异，0 静态问题） |
| `tools/make_hashed_locks.py --check` | env 119 包 / pii 23 包，均有 hash |

环境：开发机 Python 3.11.9（`<仓库目录>\env`），便携包 Python 3.11.15（`<发布目录>\JuanJian-v0.10.0\env`），Windows 10.0.26300 x64；当前显示缩放约 1.10（`QT_SCALE_FACTOR=1.0` 时 screen DPR=1.104）。

## 2. 依赖候选对比（PyPI，2026-12-30 查询）

| 候选 | 版本 | Windows 轮子 | 体积 | 结论 |
|---|---|---|---|---|
| `PySide6`（元包） | 6.12.1 | `cp310-abi3-win_amd64` | 依赖 Essentials + Addons(38.7MB) + WebEngine + Pdf | **不采用**：带入 WebEngine/Pdf/Addons 等大块，违背“不碰 Web 前端/不臃肿” |
| **`PySide6-Essentials` + `shiboken6`** | **6.12.1** | `pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl`（81.9MB）+ `shiboken6-6.12.1-cp310-abi3-win_amd64.whl`（1.3MB） | 安装后 **约 219MB / 2633 文件**；`7z -mx=5` 压缩后约 **48MB**（离线包增量预估） | **推荐**：包含 QtCore/QtGui/QtWidgets/QtSvg/QtSvgWidgets/QtTest 等 Widgets 所需模块；不含 WebEngine（探针确认 `import QtWebEngineWidgets` 失败） |
| 旧退路 | 6.11.3 | 同系列 abi3 | 相近 | 仅当 6.12.1 回归时替换，不作为首发 pin |

- `PySide6-Essentials 6.12.1` 元数据：`Requires-Python: <3.16,>=3.10`；唯一运行时依赖是 `shiboken6==6.12.1`。
- `cp310-abi3` 轮子实测可同时在 **Python 3.11.9** 与 **便携 Python 3.11.15** 加载运行。
- 版本建议：**精确 pin `PySide6-Essentials==6.12.1`**（不写范围；shiboken6 由锁文件钉在 `6.12.1`）。
- 结论：**采用 PySide6-Essentials==6.12.1 + shiboken6==6.12.1**，不安装 `PySide6` 元包。

## 3. 目录内容与打包影响（隔离安装实测）

临时安装到 `<临时目录>\pyside6-spike\site`（不污染 `<仓库目录>\env`）：

- `PySide6/` 约 213MB：包含 Qt6Core/Gui/Widgets/Svg/SvgWidgets 等 DLL、`Qt*.pyd`、类型提示 `.pyi`、QML/Quick（16MB）、translations（14MB）、resources（10MB）、plugins（11MB，46 文件）、`opengl32sw.dll`（20MB）、`qml`/`qmlls` 等工具。
- `shiboken6/` 3.2MB；`bin/` 2.5MB（pyside6-assistant/designer/deploy 等命令行工具，运行期不需要但不影响）。
- 关键插件齐备：`platforms/qwindows.dll`、`qoffscreen.dll`、`qminimal.dll`；`imageformats/qsvg.dll/qico.dll/qjpeg.dll`；`iconengines/qsvgicon.dll`；`styles/qmodernwindowsstyle.dll`。
- 离线包影响：安装体积 **+约 219MB**；按 7z 估算离线包 **+约 48MB**（2.7GB 基础上可接受）。release 打包时继续整包随 `env/` 落盘，不在 Phase 0 做删减；后续如要瘦身（如剔除 QML 工具/文档）另立验证，不能破坏 Qt DLL 可替换性。
- 后续集成清单（待批准后在 Phase 1/2 落地）：
  1. `requirements-env.txt` 增加 `PySide6-Essentials==6.12.1`；
  2. 重生成 `requirements-env.lock.txt`（新增 PySide6-Essentials + shiboken6 两个带 hash 条目）；
  3. 重生成 `release_matrix.json`（直接依赖与锁 SHA 更新）；
  4. `tools/install_offline.py` allowlist 确认包含 `env/Lib/site-packages/PySide6`、`shiboken6`、对应 `bin/`；
  5. CI 静态任务保持不装运行环境；Qt UI 测试另行按需安装同版本（或本地有 PySide6 才跑并明确跳过原因）。

## 4. 许可（LGPLv3）核查与待办

- 元数据：`License-Expression: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`。卷见按 **LGPL-3.0** 使用（动态链接）。
- 实测轮子内**只带** `LicenseRef-Qt-Commercial.txt`（商业许可指引），**没有** LGPLv3 / GPLv3 全文。合规必须自行补齐并归档：
  1. 在 `licenses/` 补 PySide6-Essentials 6.12.1、shiboken6 6.12.1 的许可原文（LGPL-3.0 + 所引用的 GPL-3.0）与版权声明；
  2. 更新 `THIRD_PARTY_NOTICES.md`、`licenses/TRANSITIVE-LICENSES.md` 与传递依赖清单（新增 2 个 PyPI 包，无其他 PyPI 依赖）；
  3. 额外梳理 Qt 6.12.1 二进制内第三方组件归属（Qt 自带 `qt_attribution` 清单；打包前与 Qt 许可文档核对）；
  4. 保持动态链接、不改名/不静态链接 Qt DLL，保留用户可替换 Qt 共享库的能力（`env/Lib/site-packages/PySide6/Qt6*.dll` 独立文件）；
  5. 安装/关于页或 `THIRD_PARTY_NOTICES.md` 给出 Qt/PySide6 源码获取方式（精确版本对应源码归档链接），履行 LGPLv3 的 source offer 义务。
- 结论：许可可行，但**必须在第一个包含 Qt 的发布版本前完成**上述归档；不能直接把 wheel 扔进离线包就算完。

## 5. 最小探针运行结果

命令（隔离 target，不写主环境）：

```bash
set PYTHONPATH=<临时目录>\pyside6-spike\site
<仓库目录>\env\Scripts\python.exe tools\pyside6_probe.py --json --png <临时目录>\...\probe.png
<发布目录>\JuanJian-v0.10.0\env\python.exe tools\pyside6_probe.py --json
```

| 项 | 开发 Python 3.11.9 · 原生 windows | 便携 Python 3.11.15 · 原生 windows | 3.11.9 · offscreen |
|---|---|---|---|
| PySide6 / Qt | 6.12.1 / 6.12.1 | 6.12.1 / 6.12.1 | 6.12.1 / 6.12.1 |
| 平台插件 | `qwindows` | `qwindows` | `qoffscreen` |
| 系统字体 | YaHei UI / YaHei / Consolas 全部可见 | 同左 | 只见 Consolas；YaHei 不可见、中文渲染成方框（见下） |
| 中文度量 | `今日书案 · 文档解析` = 141px（12pt） | 同左 | fallback 176px（不可用） |
| QtSvg | valid，着色像素 OK | valid | valid |
| QWidget/样式表 | 可构造 | 可构造 | 可构造 |
| QSystemTrayIcon API | 有 | 有 | 有 |
| QtWebEngine | 不存在（符合预期） | 不存在 | 不存在 |

补充实测：
- **离屏字体坑**：Windows `offscreen` 平台不枚举系统 TTC 字体（`msyh.ttc` 存在但 `QFontDatabase.families()` 无 YaHei UI/YaHei；即使设 `QT_QPA_FONTDIR=C:\Windows\Fonts` 只识别出 Consolas）。→ **Phase 2 的 Qt UI 冒烟测试必须用真实 `windows` 平台**，或在测试启动时显式 `QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")`；不能拿 offscreen 截图判断中文版面。
- 原生探针渲染截图（`probe_windows.png`）：中文标题/正文/按钮/SVG 全部正常，无缺字、无方框。
- 高 DPI：原生 `QT_SCALE_FACTOR=1.0/1.25/1.5` 下 screen DPR 分别 1.104/1.38/1.656，逻辑字号度量保持 141px，Qt6 自动缩放正常；100%/125%/150% 实机走查留待 Phase 2 组件画廊。
- 启动耗时（3 次）：`import PySide6.QtWidgets, QtSvg` 约 **0.21s**；创建 `QApplication` 约 **0.30–0.36s**（不含主窗构建），可接受。

## 6. 风险与对策记录

| 风险 | 本次实测/对策 |
|---|---|
| 误装 `PySide6` 元包带入 WebEngine | 只用 `PySide6-Essentials`；探针确认 `QtWebEngineWidgets` 不存在 |
| 便携 Python 3.11.15 兼容 | 3.11.9 与 3.11.15 都实测通过（abi3 轮子） |
| 离线包体积 | 安装 +219MB / 7z +48MB，可接受；不在 Phase 0 瘦身 |
| LGPL 合规遗漏 | 轮子不带 LGPL/GPL 原文 → 列入 Phase 2/发布前必办清单（§4） |
| 离屏测试中文成方框 | 使用真实 windows 平台或显式加字体，写入 Phase 2 测试约定 |
| 旧主界面/业务回归 | 本阶段未改任何业务代码；基线 443 tests + 19 ui_smoke 全绿 |

## 7. 交付物与待拍板

- 交付：本记录 + `tools/pyside6_probe.py` + 隔离验证结果（未改主环境依赖）。
- 建议决策：**采用 `PySide6-Essentials==6.12.1`（精确 pin，含 `shiboken6==6.12.1`）**，走 LGPLv3 动态链接合规路线。
- 请维护者确认两件事后再进入下一阶段：
  1. 同意上述依赖选型与 pin 版本（或指示退回 6.11.3）；
  2. 是否现在就把依赖装进 `<仓库目录>\env` 并同步锁/矩阵/CI（或先做 Phase 1 无头 controller 抽取，装依赖等 Phase 2 前再落）。
