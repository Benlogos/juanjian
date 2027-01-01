# PySide6-Essentials 6.12.1 / shiboken6 6.12.1 / Qt 6.12.1 许可与源码说明

- 归档日期：2026-12-30（UI 重构 Phase 2）
- 用途：为卷见主界面迁移到 Qt Widgets 提供的 Python 绑定（动态链接 Qt 共享库）。
- 安装来源：PyPI `PySide6-Essentials==6.12.1`（`pyside6_essentials-6.12.1-cp310-abi3-win_amd64.whl`）与依赖 `shiboken6==6.12.1`（`shiboken6-6.12.1-cp310-abi3-win_amd64.whl`），未安装也不分发 `PySide6` 元包（Addons / WebEngine / Pdf）。

## 组件与许可

| 组件 | 版本 | 元数据许可声明 | 卷见采用 | 说明 |
|---|---|---|---|---|
| PySide6-Essentials | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | **LGPL-3.0**（仅） | Python 绑定与 Qt 6.12.1 运行库（QtCore / QtGui / QtWidgets / QtSvg / QtSvgWidgets 等 Essentials 模块） |
| shiboken6 | 6.12.1 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | **LGPL-3.0**（仅） | PySide6 绑定生成运行库 |
| Qt | 6.12.1 | 随 PySide6-Essentials 分发；开源版 LGPL-3.0 / GPL-3.0 | **LGPL-3.0** | 实际被主界面使用的模块：QtCore、QtGui、QtWidgets、QtSvg、QtSvgWidgets；随 wheel 分发的其他 Essentials 模块不主动加载 |

## 许可原文归档

- `PySide6-6.12.1-LICENSE-LGPL-3.0.txt`：GNU LGPL-3.0 全文（来源 `qtproject/pyside-pyside-setup` 标签 `v6.12.1` 的 `LICENSES/LGPL-3.0-only.txt`）。
- `PySide6-6.12.1-LICENSE-GPL-3.0.txt`：GNU GPL-3.0 全文（同上仓库 `LICENSES/GPL-3.0-only.txt`；LGPL-3.0 以 GPL-3.0 为基础补充条款，需一并提供）。
- wheel 自带的 `LicenseRef-Qt-Commercial.txt`（仅商业许可指引）已原样保存在
  `licenses/transitive/env/pyside6-essentials-6.12.1/` 与 `licenses/transitive/env/shiboken6-6.12.1/`；
  开源使用依 LGPL-3.0，不适用商业许可。
- 传递依赖清单与元数据见 `licenses/TRANSITIVE-LICENSES.md`。

## LGPL-3.0 合规措施（动态链接）

1. **动态链接、不静态链接、不修改**：Qt 与 PySide6/shiboken6 以独立 DLL / `.pyd` 形式安装在
   `env/Lib/site-packages/PySide6/`、`env/Lib/site-packages/shiboken6/`，卷见自身为 Apache-2.0；
   卷见未修改 Qt / PySide6 / shiboken6 二进制或源码。
2. **可替换性**：用户可自行用兼容构建的 `Qt6*.dll` / `PySide6/*.pyd` 替换对应文件（安装目录内保持原始文件名与目录结构，未改名、未加壳、未剥离许可声明）。
3. **源码获取**：对应版本源码可从以下官方标签获取（卷见不随离线包分发 Qt 源码，体积原因；按 LGPL-3.0 第 4/6 条以**书面要约**形式随本说明提供，**自 2026-12-30 起 3 年内有效（至 2029-12-30）**）：
   - PySide6 / shiboken6 6.12.1：<https://github.com/qtproject/pyside-pyside-setup/tree/v6.12.1>
   - Qt 6.12.1（qtbase 等模块）：<https://github.com/qt/qtbase/tree/v6.12.1>、<https://github.com/qt/qtsvg/tree/v6.12.1>
   - 官方入口：<https://code.qt.io/cgit/pyside/pyside-setup.git/>、<https://download.qt.io/official_releases/QtForPython/>
   - 书面索取联系方式：项目仓库 <https://github.com/Benlogos/juanjian/issues>（或仓库根 `NOTICE` 所载作者联系方式）；索取范围为上述标签对应的 Qt/PySide6/shiboken6 源码存档（或等价的可下载副本指引）。
4. **Qt 内含第三方组件（已逐项归档，2026-12-30 Phase 6 + 2026-12-31 补齐其余模块）**：Qt 6.12.1 二进制内含若干第三方组件（PCRE2、zlib、libpng、libjpeg-turbo、FreeType、HarfBuzz、double-conversion、md4c、SQLite 等）。已按 Qt 官方源码标签 `v6.12.1` 逐项归档：**qtbase 85 条**（`qt/qtbase`）、**qtdeclarative 8 条**（`qt/qtdeclarative`：src/3rdparty/masm、yoga、src/quickcontrols/material 3 条与源码相关；examples 5 条为示例素材）、**qttools 2 条**（`qt/qttools`：qdoc 的 Catch2 / QualTypeNames，qdoc 不在 wheel 内）、**qtlottie 11 条**（`qt/qtlottie`：examples/tests 素材）；合计 **106 个条目**，**qtsvg 无内置第三方组件**。清单见 `licenses/Qt-6.12.1-ThirdPartyNotices.md`；许可原文与原始 attribution 归档在 `licenses/qt-6.12.1-thirdparty/`（`SPDX/` 32 份、`components/` 48 份、`attribution/` 89 份；106 个条目共用 89 份 attribution 原件；合计 169 份文件）。这些组件随 Qt 原样分发，未修改。
5. **随 wheel 分发的 Qt6 DLL 实物清单（2026-12-30 复核）**：`release` 环境 `env/Lib/site-packages/PySide6/` 共 76 个 `Qt6*.dll`（另有 13 个非 Qt6 运行库：MSVC 运行时、`opengl32sw.dll`、`pyside6.abi3.dll`、`pyside6qml.abi3.dll` 等），全部来自 `PySide6-Essentials==6.12.1` 官方 wheel 原样文件、未改名未修改，均按 LGPL-3.0 分发：
   - **qtbase + qtsvg（14 个，卷见实际加载）**：`Qt6Core`、`Qt6Gui`、`Qt6Widgets`、`Qt6Svg`、`Qt6SvgWidgets`、`Qt6Network`、`Qt6DBus`、`Qt6Sql`、`Qt6Test`、`Qt6PrintSupport`、`Qt6OpenGL`、`Qt6OpenGLWidgets`、`Qt6Concurrent`、`Qt6Xml`；
   - **qtdeclarative（55 个，未主动导入/加载）**：`Qt6Qml*`、`Qt6Quick*`、`Qt6Labs*`；
   - **qttools（4 个，未主动导入/加载）**：`Qt6Designer`、`Qt6DesignerComponents`、`Qt6UiTools`、`Qt6Help`；
   - **qtlottie（3 个，未主动导入/加载）**：`Qt6Lottie`、`Qt6LottieVectorImageGenerator`、`Qt6LottieVectorImageHelpers`。
   卷见只 `import PySide6.QtCore / QtGui / QtWidgets / QtSvg`（以及 shiboken6）；其余模块随 wheel 原样分发，不主动导入、不加载。wheel 自带的 `pyside6_essentials-6.12.1.dist-info/licenses/`（`LicenseRef-Qt-Commercial.txt`）与 `sboms/`（SPDX / CycloneDX 物料清单）原样保留在环境目录中。**归属归档已覆盖全部 4 个源码模块**（qtbase / qtdeclarative / qttools / qtlottie，见上条与 `Qt-6.12.1-ThirdPartyNotices.md`）；未加载的 62 个 DLL 仍原样随包（本次选择「归属补全」而非剥离；如后续对外分发前法务要求进一步精简，可再评估剥离方案）。
5. **无担保声明**：本软件按 LGPL-3.0 第 15/16 条“原样”提供，不附带任何明示或默示担保。
