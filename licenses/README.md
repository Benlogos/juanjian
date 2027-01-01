# 第三方许可原文归档

本目录存放卷见 v0.11.0 分发的第三方组件/模型许可原文与清单（v0.10.0 于 2026-12-29 核对定稿；2026-12-30 v0.11.0 增补 Qt 内含第三方组件归档）：

- `MinerU-4.5.3-LICENSE.md`：MinerU 4.5.3 分发包内许可原文（MinerU Open Source License，基于 Apache-2.0 + 附加条款）。
- `PP-OCRv6-PaddleOCR-LICENSE.txt`：PaddleOCR / PP-OCRv6 官方模型 Apache-2.0 许可原文（来源 `PaddlePaddle/PaddleOCR` 仓库 `LICENSE`）。
- `PP-OCRv6-MODEL-NOTICE.md`：PP-OCRv6 模型文件清单、来源、许可核对结论与归档说明。
- `DeTars-PII-LICENSE.md`：`models/detars-pii/LICENSE.md` 副本（Apache-2.0 底座 + 归属说明）。
- `PySide6-6.12.1-LICENSE-LGPL-3.0.txt` / `PySide6-6.12.1-LICENSE-GPL-3.0.txt`：PySide6 6.12.1 仓库 `LICENSES/` 的 LGPLv3 / GPLv3 原文（UI 重构 Phase 2 起）。
- `PySide6-6.12.1-NOTICE.md`：PySide6-Essentials / shiboken6 / Qt 6.12.1 的版本、许可选择（LGPL-3.0 动态链接）、源码获取与可替换性说明。
- `Qt-6.12.1-ThirdPartyNotices.md`：Qt 6.12.1 **qtbase 内含第三方组件逐项清单**（85 项，按 `qt/qtbase@v6.12.1` 的 `qt_attribution.json` 归档；qtsvg 无内置第三方组件）。
- `qt-6.12.1-thirdparty/`：Qt 内含组件的许可原文与原始 attribution 归档——`SPDX/` 32 份文本、`components/` 48 份组件自带许可文件、`attribution/` 89 份原始 `qt_attribution.json`（覆盖 qtbase 85 条 + qtdeclarative 8 条 + qttools 2 条 + qtlottie 11 条 = 106 条，共用 89 份原件；合计 169 份文件；2026-12-30 Phase 6 归档并复核 qtbase 27/43/79，2026-12-31 补齐其余三模块后更新为 32/48/89）。
- `TRANSITIVE-LICENSES.md`：`env/`（121 包）与 `pii-env/`（23 包）**传递依赖逐项许可清单**（包名、版本、声明许可、归档文件）。
- `transitive/`：逐包归档的许可原文（`env/` 116 包 / `pii-env/` 22 包，共 273 份文件，约 2.2MB）；其余 6 个包仅发行包元数据声明（清单中标明）。
- `lucide-LICENSE-ISC.txt`：界面图标库 **Lucide**（lucide-static 1.97.0，<https://lucide.dev>）的 ISC License 原文（`assets/icons/*.svg` 18 个图标取自该库，2026-12-31 替换原自绘占位图标）。

核对结论摘要：无 GPL/AGPL 组件被卷见使用；**LGPL-3.0 仅 PySide6-Essentials / shiboken6 / Qt 6.12.1（Phase 2 起，按 LGPL-3.0 动态链接、未修改、可替换 DLL、已归档原文与源码要约）**；MPL-2.0 仅 `certifi`、`orjson`（三选一 MPL/Apache/MIT）、`tqdm`（MPL/MIT）为文件级弱 copyleft，均未修改并已归档原文；其余为 MIT / BSD / Apache-2.0 / ISC / PSF / MIT-0 等宽松许可。
