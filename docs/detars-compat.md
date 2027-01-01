# DeTars-PII 兼容矩阵与升级冒烟（B3-5）

- 日期：2026-12-29
- 范围：`detars_bridge.py` / `detars_cli.py` 的跨 venv 运行方式、已验证组合、升级步骤与冒烟工具 `tools/detars_smoke.py`。

## 1. 运行方式（为什么跨 venv）

DeTars-PII 模型跑在**子进程** `detars_cli.py` 里，有两条路径：

| 路径 | 解释器 | onnxruntime 来源 | provider | 说明 |
|---|---|---|---|---|
| GPU（默认/auto） | 主环境 `env\Scripts\python.exe` | 主环境 `onnxruntime-windowsml`（1.30.1，含 DirectML.dll） | `DmlExecutionProvider` → 失败回退 `CPUExecutionProvider` | `detars_cli` 启动时把 `pii-env\Lib\site-packages` 追加到 `sys.path` 末尾，纯 Python 的 `detars_pii` 与编译包 `sentencepiece` 在主环境 Python 里加载；主环境自带 onnxruntime 排在前面优先使用 |
| CPU（强制） | `pii-env\Scripts\python.exe` | `pii-env` 的 `onnxruntime`（1.32.0） | `CPUExecutionProvider`（另有 `AzureExecutionProvider` 但不使用） | 原行为，`JUANJIAN_DETARS_DEVICE=cpu` 或 `--device cpu` |

风险点：GPU 路径要求两个环境的 **CPython 小版本一致**（当前均 3.11.9，`cp311` ABI），且 `detars_pii` / `sentencepiece` 只依赖主环境 Python 能加载的 ABI。换 Python 小版本、换 `detars-pii` 大版本、换 `sentencepiece` 或换 onnxruntime 都可能打破这条链，必须跑冒烟。

## 2. 已验证矩阵（2026-12-29 本机，Windows 10 x64 / RTX 3080 Ti）

| 组件 | env（主环境） | pii-env |
|---|---|---|
| Python | 3.11.9 x64 | 3.11.9 x64 |
| onnxruntime | `onnxruntime-windowsml 1.30.1.202610302006`（模块 1.30.1，providers: Dml, CPU；`capi/DirectML.dll` 存在） | `onnxruntime 1.32.0`（providers: Azure, CPU） |
| DeTars 包 | —（不装） | `detars-pii 3.1.1`（另有 `sentencepiece 0.2.3`、`numpy 2.4.6`） |
| 模型权重 | — | `models/detars-pii` 10 个文件，`tools/detars_sha256.json` 全量 SHA-256 通过（`make_pii_model.py --check`） |
| 冒烟结果 | `tools/detars_smoke.py` 12/12 通过：GPU / CPU 候选逐条一致（合成文本 auto 2 条；耗时受模型加载主导：GPU 4.0s / CPU 2.9s） | |

> provider 计划：`detars_bridge.provider_plan(device)` 显式给出 `{requested, selected, available, reason}`，`detars_cli` 启动日志会打一行 `provider 计划：请求 … → 采用 …（原因）`，不再只是静默换设备。

## 3. 升级步骤（DeTars 侧）

1. **一次只动一个组件**（先看 `docs/dependency-policy.md` §3）：
   - 升 `detars-pii` / `sentencepiece`：改 `requirements-pii.txt` → 重锁 → 装进 `pii-env` → `tools/make_release_matrix.py` → 门禁；
   - 升主环境 onnxruntime：改 `requirements-env.txt` → 重锁 → 装进 `env` → 重生成矩阵 → 门禁；
   - 升 Python 小版本：**两个 venv 一起重建**（走引擎轨新 env，不原地升），再跑冒烟。
2. 跑兼容冒烟：

```bash
env\Scripts\python.exe tools\detars_smoke.py             # 静态兼容 + GPU/CPU 推理逐条对比
env\Scripts\python.exe tools\detars_smoke.py --static-only  # 不加载模型，只查版本/ABI/模型齐全
```

3. 门禁：`tests/` → `selfcheck.py` → `ui_smoke.py --no-shots` → `static_checks.py` → `release_check.py` → 涉抽取/归并时多案真实评测（不退化线见 dependency-policy §3）。
4. 若只有 GPU 路径坏而 CPU 正常：`JUANJIAN_DETARS_DEVICE=cpu` 可临时降级（`detars_bridge.runtime_python` 自动退回 pii-env）；修复后重跑冒烟确认 GPU 恢复。

## 4. 细 chunk 开关

- `detars_cli --chunk N` 或环境变量 `JUANJIAN_DETARS_CHUNK`（`detars_bridge.default_chunk_chars()`，默认 4000，夹在 800–12000）。
- 调小（如 1600–2000）可降低单段显存峰值、让进度更细；结果偏移与切法只依赖 `(文本, chunk_chars)`，改 chunk 后同一文件候选应一致（升级/调参后用 `detars_smoke` + 合成评测确认）。

## 5. 量化 / 定向推理（观察项，未改权重）

- 当前模型为官方 ONNX（fp32/外部数据），量化（int8）会改变候选召回与精度，**未在本版启用**；若后续做，须单独走升级通道：新模型权重放新目录、更新 `tools/detars_sha256.json`、跑多案真实评测与 GPU/CPU 逐条对比，通过前不进发布矩阵。
- 定向推理（按规则命中结果只跑需要的段落）会改变上下文窗口，属行为变更，同样要评测兜底。
