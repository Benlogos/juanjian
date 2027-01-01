# 卷见依赖治理与升级通道（B3-8）

- 生效：2026-12-29（v0.9.2 前置批次 B3-8）
- 目的：把「**发布锁**（用户拿到的这一版装什么、必须能复现）」与「**升级通道**（上游更新后怎么升、怎么验、怎么退）」分开写清楚，避免两类改动互相污染。
- 配套文件：`release_matrix.json`、`tools/make_release_matrix.py`、`tools/verify_models.py`、`tools/mineru_sha256.json`、`tools/detars_sha256.json`、`requirements-env*.txt`、`requirements-pii*.txt`。

---

## 1. 依赖分层

| 层 | 内容 | 锁什么 | 落在哪 |
|---|---|---|---|
| 进程内库 | `env/`（界面 + 规则引擎 + MinerU 的 pip 包）、`pii-env/`（DeTars 运行时） | **精确版本锁 + hash**（`requirements-*.lock.txt`，每行 `==` 且带 `--hash`；直接依赖清单 `requirements-env.txt` / `requirements-pii.txt` 只列直接依赖） | `env/`、`pii-env/` |
| 独立进程运行时 | MinerU（解析引擎，CLI 子进程）、DeTars-PII（`detars_cli.py` 子进程） | 各自 venv 内精确版本；跨进程只依赖**契约**（见 §5） | 分别在 `env/`、`pii-env/` |
| 模型权重 | MinerU 4.5 basic（15 文件）+ 标准档 GGUF（2 文件）；DeTars-PII 10 文件 | **revision + 文件级 SHA-256**（`tools/mineru_sha256.json`、`tools/detars_sha256.json`） | `home/models/`、`models/detars-pii/` |
| 解释器 + 平台 | CPython 3.11 x64、Windows 10/11 x64；独显 NVIDIA（DirectML）可选 | **已验证矩阵**（`release_matrix.json`：python / 平台 / 各环境直接依赖 / 锁文件 SHA-256 / provider / 模型清单 SHA-256） | 仓库根 `release_matrix.json` |

要点：
- **模型不进仓库**，但「这一版模型的每个文件应该是什么」写在清单里；离线包/发布目录凭清单验件。
- **`release_matrix.json` 是发布快照的唯一摘要**：`selfcheck.py` 拿本机已装去对矩阵与锁，`tools/release_check.py` 拿发布包/仓库文件去对矩阵。
- 传递依赖**不手维护**：只由锁文件生成工具产出；直接依赖清单（`requirements-*.txt`）人工维护，锁文件（`requirements-*.lock.txt`）用工具生成。

## 2. 发布锁怎么生成与校验

仓库自带生成器（只读 PyPI JSON 元数据取 hash，不下载包体、不本地构建）：

```bash
# 常规重锁（版本没变，只刷新/补齐 hash）
env\Scripts\python.exe tools\make_hashed_locks.py

# 升级/重建环境后：改 requirements-env.txt → 装进 env → freeze → 生成新锁
env\Scripts\python.exe -m pip freeze > <临时目录>\freeze-env.txt
env\Scripts\python.exe tools\make_hashed_locks.py --from-freeze <临时目录>\freeze-env.txt --out requirements-env.lock.txt
# pii-env 同理（pii-env\Scripts\python.exe；requirements-pii.txt / requirements-pii.lock.txt）

# 离线格式校验（CI 也跑）
env\Scripts\python.exe tools\make_hashed_locks.py --check
```

- 锁文件格式：`pip-compile --generate-hashes` 兼容（`name==ver \` + 多行 `--hash=sha256:...`），可 `pip install --require-hashes -r requirements-env.lock.txt` 复现；`uv pip compile --generate-hashes` / `pip-compile --generate-hashes` 的输出同格式，也可用。
- 为什么不用 uv 生成：uv 解析时要下载并构建 `jieba` 源码包取元数据，慢网下会长时间卡住；只要 hash 的生成器直接查 PyPI JSON 元数据，秒级完成。
- 复现安装用**锁文件**（`--require-hashes`）；`requirements-*.txt` 仅作为「这一版直接依赖有哪些」的人类可读来源与重新解析输入。
- 约束文件 `constraints.txt` **仅在**两类情况临时使用：传递依赖冲突、或收到安全通告需要钉死/排除某版本；用完即删，不长期驻留。
- `pip check`：`selfcheck.py` 对 env / pii-env 两个环境都查；CI 的 `test` job 对「按锁文件装出来的运行时 env」再查一次（CI 不装 pii-env，pii-env 仍由 selfcheck 兜底）。
- `tools/make_hashed_locks.py --check` 除锁格式（每条 pin 挂 sha256、无重名）外，还校验**锁覆盖 requirements-*.txt 的每条直接依赖且版本一致**（第二轮审查补：只验形状会放过「加了直接依赖没重锁」）。
- CI 两个 job：`static`（ruff/mypy/static_checks/锁/矩阵/release_check）+ `test`（`pip install --require-hashes -r requirements-env.lock.txt` 装运行时依赖 → `pip check` → `tools/test_runner.py` 跑全量单测并卡 ResourceWarning 为 0 → `release_check`）。开发工具 `ruff`/`mypy` 不进锁（仅范围约束），CI 每次装范围内最新版。
- 「已装 == 锁」由 `selfcheck.py` 逐包比对（忽略 `pip`/`setuptools`/`wheel` 三个引导包）；「已装 == 矩阵」比对 Python **major.minor 系列**（矩阵记录构建机补丁号；同系列不同补丁如开发机 3.11.9 / 便携包 3.11.15 ABI 同为 cp311）、直接依赖、锁文件 SHA-256、模型清单 SHA-256、provider。

## 3. 升级通道（一次只升一个组件）

一次升级**只动一个组件**（Python 解释器、MinerU、DeTars-PII、某个进程内库），其余保持不动，升完跑完整门禁，结果写进交付说明。

**门禁顺序（全部通过才算完）**：

1. `tests/` 全量
2. `selfcheck.py`
3. `tools/ui_smoke.py --no-shots`
4. `tools/static_checks.py`
5. `tools/release_check.py`
6. 真实多页扫描基准（`某证据卷.pdf`，同口径对照打码定位/速查耗时）
7. **涉及抽取/归并**（规则引擎、实体归并、DeTars 模型/运行时）再加：多案真实评测（口径见 `docs/2026-12-29-p2-session-report.md` §2.11；不退化线：覆盖率 94.40%、误并 0、分裂 9.36%）

**各类组件的升级动作**：

- **进程内库**：改 `requirements-*.txt` 版本 → 重生成 hashed lock → 装进对应 venv → 重生成 `release_matrix.json` → 跑门禁。
- **MinerU**：改 `requirements-env.txt` 的 `mineru==` → 重锁 → 装 → 若模型布局/版本变了，更新 `selfcheck._M45_*` 与 `tools/mineru_sha256.json`（先跑最小样例解析，确认 JSON 契约 fixture 不破）→ 重生成矩阵 → 跑门禁（含多页基准）。
- **DeTars-PII / 模型**：改 `requirements-pii.txt` / `make_pii_model.py` 的 repo·revision → 重锁 → 重新下载模型 → 更新 `tools/detars_sha256.json` → `python tools/verify_models.py --check detars` → 重生成矩阵 → 跑门禁（含多案评测）。
- **Python 大版本**（如 3.12）：**走「引擎轨」新建 env，不在原 env 里原地升**。新 env 装好、门禁全过后再切 `release_matrix.json` 的 `python.tested`，旧 env 保留一份供回滚。
- **模型权重**：只换权重不换代码时同样要更新 manifest 的 SHA-256 并跑对应门禁；禁止「同名替换但清单不更新」。

## 4. 回滚与边界

- **回滚 = 回到旧 release 目录 / 旧离线包**（`<发布目录>\JuanJian-vX` 与 `卷见-vX-离线安装包.7z`，旧包至少保留上一版）。**不做程序内双引擎并存/热切换**：两套 MinerU 或两套 DeTars 同时驻留会把模型路径、端口、显存和凭据目录搞乱，收益抵不过复杂度。
- 回滚动作：解压旧包覆盖安装目录（`安装.bat` 会在覆盖前备份 `home/` 配置）→ `env\python.exe selfcheck.py` 应回到旧矩阵全过。
- 失败处理：升级期间任何门禁红灯 → 不升 `version.py`、不重打离线包；先修或按上一条回滚。

## 5. 契约（跨进程/跨版本只认这些）

- **MinerU 解析 JSON**（`schema: docvortex.middle`，`schema_version: 2.0`，当前 producer `mineru 4.5.3`）：
  `extensions.docvortex_layout.pages[]`（`page_idx`/`width_pt`/`height_pt`）、`pages[].blocks[]`（`type`/`index`/`bbox` 0–1 归一化 4 元组/`content` 列表，表格内容是 HTML 串）、`extensions.mineru.tier`。
  由 `tests/fixtures/mineru/*.json` + `tests/test_mineru_contract.py` 钉住，覆盖 `ocr_layout`（校阅/速查定位）、`quickfind.locate_hit`、`redact_scan._detect` 三条消费路径；上游 schema 漂移时这些测试先红。
- **MinerU 输出 Markdown**：`output/<名>.md` 平铺；速查索引读它。
- **DeTars-PII**：`detars_pii` 的 `MODEL_REPO`/`MODEL_REVISION`/`_FILES` 与 `detars_cli.py` 的行协议（stdin JSON → stdout JSON）。
- **MinerU 模型布局**：`home/models/MinerU-4.5_models_onnx/...`（15 必备文件）与 `home/models/MinerU2.5-Pro-2605-1.2B-GGUF/...`（2 文件），见 `tools/mineru_sha256.json` 与 `selfcheck._M45_*`。
- **onnxruntime provider**：`env` 为 `onnxruntime-windowsml`（`DmlExecutionProvider`/`CPUExecutionProvider`），`pii-env` 为 `onnxruntime`（`AzureExecutionProvider`/`CPUExecutionProvider`）；两包都占 `onnxruntime` 目录，禁止混装同一环境。provider 差异属已验证矩阵内容，变了要重生成矩阵并跑门禁。

## 6. 工具与命令

| 命令 | 作用 |
|---|---|
| `env\Scripts\python.exe tools\make_release_matrix.py` | 按当前已装环境/锁/清单重写 `release_matrix.json` |
| `env\Scripts\python.exe tools\make_release_matrix.py --check` | 实测已装 == 矩阵（不一致退出码 1） |
| `env\Scripts\python.exe tools\make_release_matrix.py --check-files` | 只校验矩阵 vs `version.py` / 锁 / 模型清单（不需要 env） |
| `env\Scripts\python.exe tools\verify_models.py --check all` | 全量校验 MinerU + DeTars 模型文件 SHA-256（约 2.6GB，按需跑） |
| `env\Scripts\python.exe tools\verify_models.py --check mineru --basic` | 只校验 MinerU basic 15 文件（414MB，快） |
| `env\Scripts\python.exe selfcheck.py` | 含 `pip check`、已装 == 锁、已装 == 矩阵；`--check-hashes` 追加全量模型 SHA-256 |
| `env\Scripts\python.exe tools\release_check.py [--profile repo\|package]` | 含发布矩阵静态一致性（矩阵 ↔ 版本/锁/清单） |

## 7. 变更记录

- 2026-12-29：初版（B3-8）。`requirements-*.lock.txt` 从 `pip freeze` 升为 hashed lock；新增 `release_matrix.json`、`tools/make_release_matrix.py`、`tools/mineru_sha256.json`、`tools/verify_models.py`、MinerU JSON 契约 fixture；`pip check` 入自检与 CI。
- 2026-12-30：UI 重构 Phase 2 新增 `PySide6-Essentials==6.12.1`（+ `shiboken6==6.12.1`，env 锁 119→121 包）；LGPL-3.0 动态链接合规，归档 LGPLv3/GPLv3 原文与 `licenses/PySide6-6.12.1-NOTICE.md`，更新传递依赖清单与发布矩阵。
- 2026-12-30（Phase 6 / v0.11.0）：Qt 6.12.1 内含第三方组件逐项归档（`licenses/Qt-6.12.1-ThirdPartyNotices.md` + `licenses/qt-6.12.1-thirdparty/`：qtbase 85 条、SPDX 27 份、组件许可 43 份、原始 attribution 79 份——同日晚复核按实物更正，原记 45/85；qtsvg 无内置第三方组件）；便携 env 补装 PySide6-Essentials / shiboken6（同版本 wheel 目录）；依赖版本与锁未变，`release_matrix.json` 随版本号重生成。
- 2026-12-31：补齐 Qt 6.12.1 随 wheel 分发但未加载模块的归属归档（`qtdeclarative` 8 条、`qttools` 2 条、`qtlottie` 11 条，来源各仓库 `v6.12.1` 标签）：合计 106 条；归档 SPDX 32 / components 48 / attribution 89（169 份文件）；无新增依赖，锁/矩阵不变。
