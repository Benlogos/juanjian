# PP-OCRv6 模型权重与 PaddleOCR 许可归档说明

- 归档日期：2026-12-29（v0.10.0 发版）
- 结论：**PP-OCRv6 代码与官方模型权重均为 Apache-2.0**，无 GPL/AGPL 等 copyleft 义务；与卷见自身 Apache-2.0 兼容，可随离线包分发。分发时随包附许可原文、保留版权声明、不修改原模型文件、不使用 PaddleOCR/百度名义背书。

## 1. 卷见随包使用的 PP-OCRv6 相关文件

由 MinerU 4.5.3 模型仓库 `opendatalab/MinerU-4.5_models_onnx`（HuggingFace / ModelScope；MinerU 包内 `mineru/model/registry.py` 指定）随 `home/models/MinerU-4.5_models_onnx/` 分发，存放于 `OCR/paddleocr/`：

| 文件 | 用途 |
|---|---|
| `OCR/paddleocr/ch_PP-OCRv6_small_det_infer.onnx` + `ch_PP-OCRv6_small_det_inference.yml` | 表格/文本行检测（small det） |
| `OCR/paddleocr/ch_PP-OCRv6_small_rec_infer.onnx` + `ch_PP-OCRv6_small_rec_inference.yml` | 行识别（small rec，中英日及拉丁语系） |
| `OCR/paddleocr/ch_PP-OCRv6_tiny_det_infer.onnx` + `ch_PP-OCRv6_tiny_det_inference.yml` | 轻量检测（tiny det） |
| `OCR/paddleocr/seal_PP-OCRv4_det_infer.onnx` + `seal_PP-OCRv4_det_inference.yml` | 印章检测（PP-OCRv4 det，MinerU 沿用） |

- 上述文件（含 `.onnx` / `.yml`）的大小与 SHA-256 逐文件固定在仓库 `tools/mineru_sha256.json`（17 个 MinerU 模型文件之一），`tools/verify_models.py --check mineru` 可全量校验。
- MinerU 4.5.3 通过 `mineru/model/ocr/pp_ocr_v6_onnx.py`（ONNX Runtime 本地推理，`© Opendatalab`）加载这些模型；字符表 `ppocrv6_dict.txt` 在 MinerU 发行包内（`env/Lib/site-packages/mineru/model/ocr/data/`），随 `mineru` 包（MinerU Open Source License）分发。
- 卷见**未修改**任何模型权重、配置文件或 MinerU 的 PP-OCRv6 推理源码，仅调用。

## 2. 许可来源核对（2026-12-29 实测）

1. PaddleOCR 代码仓库 `https://github.com/PaddlePaddle/PaddleOCR`：`LICENSE` 为标准 Apache License 2.0，版权行 “Copyright (c) 2016 PaddlePaddle Authors”；GitHub API 元数据 `license.spdx_id = Apache-2.0`。
2. PP-OCRv6 官方模型卡（ModelScope `PaddlePaddle/PP-OCRv6_*`、HuggingFace `PaddlePaddle/PP-OCRv6_*`）声明 `license: apache-2.0`（含 PP-OCRv6 small/tiny det/rec 等档位）。
3. MinerU 4.5.3 模型仓库 `opendatalab/MinerU-4.5_models_onnx` 随 MinerU 官方分发；MinerU 自身许可为基于 Apache-2.0 的 MinerU Open Source License（见 `licenses/MinerU-4.5.3-LICENSE.md`），卷见为本地桌面工具，不触发其在线标注/商业门槛条款。

## 3. 归档文件

- `licenses/PP-OCRv6-PaddleOCR-LICENSE.txt`：PaddleOCR 仓库 `LICENSE` 原文副本（Apache-2.0，11,376 B，2026-12-29 取自 `raw.githubusercontent.com/PaddlePaddle/PaddleOCR/main/LICENSE`）。
- `licenses/MinerU-4.5.3-LICENSE.md`：MinerU 4.5.3 包内许可原文。
- 本说明 `licenses/PP-OCRv6-MODEL-NOTICE.md`。
