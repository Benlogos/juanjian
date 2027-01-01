# 卷见（JuanJian）第三方组件与模型许可声明

- 初版：2026-12-29（随 v0.9.2 起换证 Apache-2.0 建立）；**补充：2026-12-29 B2-3**（依赖锁、模型权重 hash 清单与传递依赖基线）；**复核：2026-12-29 v0.10.0 发版**（锁升级带 hash、MinerU 模型 17 文件 SHA-256 清单、原始许可文本归档到 `licenses/`）；**增补：2026-12-30 UI 重构 Phase 2**（新增 PySide6-Essentials / shiboken6 6.12.1，LGPL-3.0 动态链接，归档 LGPLv3/GPLv3 原文与 Qt 源码要约）；**增补：2026-12-30 UI 重构 Phase 6 / v0.11.0 发版**（Qt 6.12.1 内含第三方组件逐项归档：`licenses/Qt-6.12.1-ThirdPartyNotices.md` + `licenses/qt-6.12.1-thirdparty/`）；**复核：2026-12-30 深夜第二轮审查 P2**（Qt 归档实物计数更正为 components 43 / attribution 79；补 Qt6 DLL 实物清单 76 个与源码书面要约有效期/联系方式；补界面图标与桌面图标资产出处）；**补齐：2026-12-31**（Qt 6.12.1 其余模块归属归档：qtdeclarative 8 条 / qttools 2 条 / qtlottie 11 条，合计 106 条；归档 SPDX 32 / components 48 / attribution 89，共 169 份文件）；**替换：2026-12-31**（界面图标 `assets/icons/*.svg` 由自绘 16×16 改为 Lucide 24×24 线性图标，ISC License，原文归档 `licenses/lucide-LICENSE-ISC.txt`）
- 状态：基于当前 `requirements-env.txt` / `requirements-pii.txt` 与实际安装元数据整理；版本成分锁定见同目录 `requirements-env.lock.txt`（121 项）/ `requirements-pii.lock.txt`（23 项）；DeTars 模型权重已按 `tools/detars_sha256.json` 做全量 SHA-256 校验（`make_pii_model.py --check` 与下载后自动核验）。**v0.10.0 定稿（2026-12-29）**：PP-OCRv6 许可核对为 Apache-2.0 并归档原文；传递依赖 144 包逐项许可清单见 `licenses/TRANSITIVE-LICENSES.md`，其中 138 个包的许可原文已归档至 `licenses/transitive/`（其余 6 个包仅有元数据声明，见该清单）。**无 GPL/AGPL 组件被卷见使用；LGPL-3.0 仅 PySide6-Essentials / shiboken6 / Qt 6.12.1（Phase 2 起，动态链接、未修改、可替换 DLL、原文与源码要约已归档）；MPL-2.0 仅文件级弱 copyleft（certifi / orjson / tqdm），未修改且附原文；其余为宽松许可。**
- 本文件不是法律意见；如与各组件原始许可文本不一致，以原始许可文本为准。

## 卷见自身

- 自 **v0.9.2** 起（含 v0.10.0）：**Apache License 2.0**（见 `LICENSE`、`NOTICE`）。
- v0.9.1 及更早版本按 AGPL-3.0 发布，不追溯变更（已发布版本的接收者仍可依 AGPL-3.0 使用该版本）。

## 卷见自制资产（非第三方）

| 资产 | 出处与许可 | 说明 |
|---|---|---|
| 界面图标 `assets/icons/*.svg`（18 个 24×24 线性图标） | 取自 **Lucide**（lucide-static 1.97.0，<https://lucide.dev>），**ISC License**（Copyright (c) Lucide Icons and Contributors）；原文 `licenses/lucide-LICENSE-ISC.txt` | 统一 24×24 viewBox、2px `currentColor` 描边；仅去掉 `class` 属性并压成单行，路径未改；2026-12-31 替换原自绘 16×16 占位图标；对应关系见 `assets/icons/README.md` |
| 应用/桌面图标 `juanjian.ico`、`assets/icon/`（碑帖「巻」+ 淡墨「見」两层） | 唐·裴休《圭峰禅师碑》宋拓本「巻」（「凡九十餘巻」）与「見」（「皆明如來知見而善說法要」）两字（公有领域）+ 自绘底板、白晕与合成，随项目按 **Apache-2.0** 提供 | 拓片扫描来源、裁切页位、处理流程与版式参数见 `assets/icon/README.md`；2026-12-31 由「巻 + 放大镜」版换成「巻 + 淡墨見」版（稿 3 深叠·墨韵） |

## 直接依赖

| 组件 | 版本 | 许可 | 用途 / 备注 |
|---|---|---|---|
| MinerU（`mineru`） | 4.5.3 | **MinerU Open Source License**（Apache-2.0 + 附加条款，`LicenseRef-MinerU-Open-Source-License`） | 文档解析引擎。附加条款：① 关联方合并口径 MAU > 1 亿或月总收入 > 2000 万美元须另取得商业许可；② 基于 MinerU 向第三方提供在线服务须在界面或公开文档显著标注使用 MinerU；③ 违反上述条款许可自动终止。原文：`env/Lib/site-packages/mineru-4.5.3.dist-info/licenses/LICENSE.md` |
| `onnxruntime-windowsml` | 1.30.1.202610302006 | MIT | 推理运行时（主环境，Windows ML/DirectML） |
| `onnxruntime-ep-webgpu` | 0.6.0 | MIT | 推理运行时（主环境） |
| `onnxruntime` | 1.32.0 | MIT | 推理运行时（`pii-env`） |
| `pypdfium2` | 5.15.2 | BSD-3-Clause / Apache-2.0 及依赖许可 | PDF 渲染与打码；含 PDFium 等第三方代码，详见 `pypdfium2` 分发包内许可文件 |
| `Pillow` | 13.0.0 | MIT-CMU（HPND） | 图像处理 |
| `numpy` | 2.4.6 | BSD-3-Clause 及若干宽松许可（0BSD / MIT / Zlib / CC0-1.0） | 数值计算 |
| `psutil` | 7.2.2 | BSD-3-Clause | 进程管理 |
| `PyYAML` | 6.0.4 | MIT | 配置读写 |
| `requests` | 2.34.2 | Apache-2.0 | 安装/维护脚本联网下载 |
| `detars-pii` | 3.1.1 | Apache-2.0 | DeTars-PII 模型推理 |
| `sentencepiece` | 0.2.3 | Apache-2.0 | 分词（`pii-env`） |
| `huggingface_hub` | 2.7.0 | Apache-2.0 | 模型下载 |
| **PySide6-Essentials**（含 Qt 6.12.1 运行库） | 6.12.1 | **LGPL-3.0-only**（元数据三选一，卷见选 LGPL-3.0） | UI 重构 Phase 2 起主界面 Qt Widgets 绑定；动态链接；原文 `licenses/PySide6-6.12.1-LICENSE-LGPL-3.0.txt` / `GPL-3.0`；说明与源码要约 `licenses/PySide6-6.12.1-NOTICE.md` |
| `shiboken6` | 6.12.1 | **LGPL-3.0-only**（元数据三选一，卷见选 LGPL-3.0） | PySide6 绑定运行库；同 PySide6 说明 |

> **LGPL-3.0 合规说明（PySide6 / Qt）**：卷见未修改 Qt/PySide6/shiboken6 源码或二进制；Qt DLL 与 `.pyd` 以独立文件随 `env/Lib/site-packages/PySide6/`、`shiboken6/` 分发，保留原文件名与目录结构，用户可自行替换兼容构建；LGPL-3.0 / GPL-3.0 原文与对应版本源码获取方式见 `licenses/PySide6-6.12.1-NOTICE.md`。**Qt 内含第三方组件已逐项归档**（2026-12-30 Phase 6 + 2026-12-31 补齐）：qtbase 85 条 + qtdeclarative 8 条 + qttools 2 条 + qtlottie 11 条，合计 **106 个组件条目**（qtsvg 无内置第三方组件），清单见 `licenses/Qt-6.12.1-ThirdPartyNotices.md`；SPDX 许可全文 32 份、组件许可文件 48 份、原始 `qt_attribution.json` 89 份归档在 `licenses/qt-6.12.1-thirdparty/`（共 169 份文件）。

## 模型权重

| 模型 | 来源 | 许可 | 状态 |
|---|---|---|---|
| MinerU 4.5 模型（basic ONNX：Layout / MFR / OCR / Table；标准档 `MinerU2.5-Pro-2605-1.2B-GGUF` Q8_0 + mmproj） | HuggingFace / ModelScope `opendatalab/MinerU-4.5_models_onnx` 与 `jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF`（MinerU 4.5.3 随包分发，离线包内含） | **MinerU Open Source License**（Apache-2.0 + 附加条款，同 MinerU 引擎；原文 `licenses/MinerU-4.5.3-LICENSE.md`） | 已归档：17 个模型文件大小 + SHA-256 固定于 `tools/mineru_sha256.json`，`verify_models.py --check mineru` 校验；卷见未修改模型文件 |
| PP-OCRv6 ONNX（`ch_PP-OCRv6_small_det/rec_infer.onnx`、`ch_PP-OCRv6_tiny_det_infer.onnx`、`seal_PP-OCRv4_det_infer.onnx` 及 yml；随 MinerU 模型分发，用于行框/印章检测与识别） | PaddleOCR 项目（`PaddlePaddle/PaddleOCR` 官方模型；经 `opendatalab/MinerU-4.5_models_onnx` 随 MinerU 分发） | **Apache-2.0**（PaddleOCR 仓库 LICENSE 与 PP-OCRv6 官方模型卡均声明 Apache-2.0，2026-12-29 核对） | **已归档定稿**：原文 `licenses/PP-OCRv6-PaddleOCR-LICENSE.txt`；来源/文件清单/核对记录 `licenses/PP-OCRv6-MODEL-NOTICE.md`；文件哈希在 `tools/mineru_sha256.json` |
| DeTars-PII（`DeTars/DeTars-PII`，revision `26496c8f…`） | HuggingFace snapshot，`make_pii_model.py` 固定 revision 下载 | Apache-2.0（底座 `fastino/gliner2-privacy-filter-PII-multi` Apache-2.0；多语言 LoRA 用到 Ai4Privacy `pii-masking-openpii-1.5m` CC-BY-4.0 数据，归属说明见 `LICENSE.md`） | 已归档 `licenses/DeTars-PII-LICENSE.md`；10 个权重文件的 SHA-256 固定在 `tools/detars_sha256.json`，下载与 `--check` 均校验 |

## 传递依赖

- 各直接依赖的传递依赖版本已由 `requirements-env.lock.txt`（121 个发行包）与 `requirements-pii.lock.txt`（23 个发行包）锁定到 2026-12-29 基线（2026-12-30 增补 PySide6-Essentials / shiboken6 6.12.1）；v0.10.0 起锁文件升级为 **hashed lock**（每包带 PyPI 全部发布文件 `--hash=sha256`，`pip install --require-hashes -r` 可复现；`tools/make_hashed_locks.py --check` 校验格式；离线包以随包 `env/`/`pii-env/` 的实际文件为准，`selfcheck.py` 逐包比对已装==锁）。
- **逐项清单**：`licenses/TRANSITIVE-LICENSES.md`（v0.10.0 基线 + 2026-12-30 Phase 2 增补）——`env/` 121 包 + `pii-env/` 23 包，逐包列出包名、版本、声明许可与归档文件。其中 138 个包在分发包内自带许可文件/已补官方原文，已归档到 `licenses/transitive/<env>/<包名-版本>/`（共 273 份文件）；6 个包分发包未带许可文件，仅以发行包元数据声明（`cobble` BSD / `gradio_client` Apache-2.0 / `jieba` MIT / `latex2mathml` MIT / `tokenizers` Apache-2.0 / `sentencepiece` Apache-2.0）。
- **风险核对结论**：全部 144 个包中**无 GPL/AGPL 被使用**；**LGPL-3.0 仅 `PySide6-Essentials` / `shiboken6` / 随附 Qt 6.12.1（Phase 2 起，动态链接合规，已归档原文与源码要约）**；MPL-2.0 仅 3 个项目——`certifi`（MPL-2.0）、`orjson`（`MPL-2.0 AND (Apache-2.0 OR MIT)`，三份许可原文均归档）、`tqdm`（`MPL-2.0 AND MIT`）——均为**文件级弱 copyleft**，卷见未修改其源码，仅原样随依赖分发，已附许可原文与声明，不要求卷见开源自身代码；其余为 MIT / BSD / Apache-2.0 / ISC / MIT-0 / PSF 等宽松许可（`mineru-llama-cpp` 元数据未声明但随包 `LICENSE` 为 MIT）。部分二进制包（onnxruntime、Pillow、pypdfium2、numpy、lxml、shapely、PySide6/Qt 等）内含第三方组件声明，已随其许可文件一并归档（`ThirdPartyNotices.txt` / `BUILD_LICENSES/` / `LICE*` 等；Qt 6.12.1 内含组件逐项清单见 `licenses/Qt-6.12.1-ThirdPartyNotices.md` 与 `licenses/qt-6.12.1-thirdparty/`，2026-12-30 Phase 6 归档）。

## 维护要求（B2-3 起）

1. 每次新增/升级依赖（改 `requirements-env.txt` / `requirements-pii.txt`）同步更新本文件；
2. 公开 Release 的离线包根目录随附本文件、`LICENSE`、`NOTICE`；
3. README「许可」与软件「关于」页引用本文件；
4. 模型卡片 / 许可原文归档在仓库 `licenses/`（v0.10.0 已归档 MinerU、DeTars、PaddleOCR/PP-OCRv6 许可原文与 142 个传递依赖逐项清单；新增/升级依赖时同步重生成 `licenses/transitive/` 与 `licenses/TRANSITIVE-LICENSES.md`）。
