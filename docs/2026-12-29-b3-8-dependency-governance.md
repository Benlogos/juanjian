# B3-8 依赖治理与升级通道 —— 交付报告

- 日期：2026-12-29 晚
- 基线：`<仓库目录>` `master` @ `96f3e17`（B0/B1/B2 收口、未 push）
- 范围：路线 `docs/2026-12-29-v0.9.2-roadmap.md` B3-8（维护者 2026-12-29 提议并入）；不含 B3-1~B3-7，不升版本号，不同步 release/离线包。
- 策略正文：`docs/dependency-policy.md`

---

## 1. 交付件

| 件 | 内容 |
|---|---|
| `docs/dependency-policy.md` | 依赖分层（进程内库=精确锁+hash / 独立进程 MinerU·DeTars=venv+契约 / 模型=revision+SHA-256 / 解释器+平台=已验证矩阵）；**发布锁 vs 升级通道分离**；一次只升一个组件 + 七道门禁（tests → selfcheck → ui_smoke → static_checks → release_check → 多页扫描基准 → 涉抽取/归并加多案评测）；回滚=旧 release/旧包、不做程序内双引擎；传递依赖不手维护；`constraints` 仅冲突/安全通告临时用；Python 大版本走“引擎轨”新 env；跨进程契约清单 |
| `tools/make_hashed_locks.py` | 生成/刷新/离线校验 hashed lock：读现锁固定版本或 `pip freeze` 输出 → 查 PyPI JSON API 取该版本全部非撤回文件 sha256（8 线程并发）→ `pip-compile --generate-hashes` 兼容文本（`name==ver \` + 每行 `--hash=sha256:`）。`--check` 离线校验（固定行必须续行、每条至少 1 个合法 hash、无重复包、无未知行） |
| `requirements-env.lock.txt` / `requirements-pii.lock.txt` | 由 pip freeze 升级为 **hashed lock**：env 119 包（2217 行）、pii-env 23 包（412 行），版本与升级前 `pip freeze` 完全一致（未动任何版本）；`pip install --require-hashes --no-index --dry-run -r` 用各自 env python 验证通过（全部 “Requirement already satisfied”，零网络） |
| `release_matrix.json` + `tools/make_release_matrix.py` | 发布矩阵：卷见版本、Python（requires/tested/implementation/platform_tag）、平台、两个环境的 python/直接依赖/锁 SHA-256/锁包数/onnxruntime 发行包+模块版本+providers/pip_check、MinerU 与 DeTars-PII 版本（+DeTars revision）/模型清单 SHA-256/文件数。CLI：默认重写、`--check` 实测已装==矩阵、`--check-files` 静态校验（不需 venv）、`--json` |
| `tools/mineru_sha256.json` + `tools/verify_models.py` | MinerU 模型 17 文件（basic 15 + GGUF 2，≈1.67GB）SHA-256 清单（含 sizes；实测全量哈希 1.2s）；`verify_models.py --check mineru\|detars\|all [--basic] [--json]`，`--basic` 只校验 414MB 的 basic 目录；哈希与已有 `detars_sha256.json` 一样不进启动路径，按需跑 |
| `selfcheck.py` | 28 → **44 项**（新增 16 项，见 §2）；`--check-hashes` 追加“模型文件 SHA-256 全量校验”（17+10 文件）变 45 项；新增 `pip check`（两个环境） |
| `tools/release_check.py` | repo/package 两个 profile 都接入矩阵静态一致性（`release_matrix.json` 必需；校验 版本/锁 SHA-256 与包数/直接依赖清单/模型清单 SHA-256 与文件数/DeTars revision）；`check_repo/check_package` 新增 `require_matrix=False` 参数（默认保持旧语义，直接脚本运行传 `True`，不破坏旧测试夹具） |
| `.github/workflows/ci.yml` | 新增 `pip check`、`tools/make_hashed_locks.py --check`、`tools/make_release_matrix.py --check-files`；`release_check` 步骤含矩阵校验 |
| `tests/fixtures/mineru/*.json` + `tests/test_mineru_contract.py` | 3 个合成 MinerU 解析 JSON fixture（4.5.3 basic 双页含横页/反转 bbox；4.5.3 standard 含 header/标题/行内公式+超链接/续表+表题+表注/脚注/页脚/page_number/chart/aside_text；4.4.4 旧版兼容）与 12 项契约测试，覆盖 `ocr_layout.LayoutDocument`（解析/坐标丢弃/HTML 表格文本/对齐）、`quickfind.locate_hit`（window/table/不猜/页范围守卫/横页/脚注）、`redact_scan._detect`（文本块+HTML 表格块命中归块、图片块不参与） |
| `tests/test_dependency_governance.py` | 14 项：hashed lock 格式/条数/覆盖直接依赖、缺 hash/垃圾行/重复包拦截、render/build 往返、bootstrap 与选项忽略；矩阵静态一致性与 5 种篡改、`compare_live`、包名规范化；模型清单形状与 `verify` 正常/缺失/篡改/`--basic`/未知模型；`release_check` 缺矩阵/正常/锁被改/矩阵坏与 CI 接线 |
| 文档 | `README.md`/`AGENTS.md` 自检项数 28→44、工具与文档索引、hashed lock 说明；`install.ps1` 注释说明在线安装仍走直接依赖清单、锁用于复现安装 |

## 2. selfcheck 新增 16 项（3/4 依赖锁与发布矩阵）

1. 发布矩阵 `release_matrix.json` 可读且 schema 对
2. 矩阵版本 == `version.py`
3. 锁文件 SHA-256 == 矩阵（两环境）
4. 模型清单 SHA-256 == 矩阵（MinerU + DeTars）
5. 直接依赖清单 == 矩阵直接依赖（requirements-*.txt ↔ 矩阵）
6. MinerU 模型清单覆盖自检内置 `_M45_BASIC` + `_M45_GGUF`（防清单漏项/过期）
7–11. `env`：直接依赖 == 矩阵 / Python 版本 == 矩阵 / **已装全部发行包 == 锁文件**（忽略 pip/setuptools/wheel，规范化包名）/ onnxruntime 发行包+模块版本+providers == 矩阵 / `pip check`
12–16. `pii-env`：同上 5 项

（实测本机：`env` 119 包、`pii-env` 23 包与锁逐一相等；providers：env `DmlExecutionProvider`+`CPUExecutionProvider` @1.30.1（发行包 1.30.1.202610302006），pii-env `AzureExecutionProvider`+`CPUExecutionProvider` @1.32.0。）

## 3. 验证快照（本机，2026-12-29 晚）

| 项 | 结果 |
|---|---|
| `tests/` | **365 项 OK**（339 + 12 合同 + 14 治理；stderr 干净） |
| `selfcheck.py` | **44/44**；`--check-hashes` 45/45 |
| `tools/static_checks.py` | 81 个 .py，0 问题（新增 tools 3 + tests 2） |
| `tools/ui_smoke.py --no-shots` | 19/19 |
| `tools/release_check.py`（repo） | 通过（0 问题；含矩阵静态一致） |
| `tools/make_release_matrix.py --check` / `--check-files` | 一致（0 差异 / 0 问题） |
| `tools/verify_models.py --check mineru --basic` / `detars` | 15/15、10/10 文件 SHA-256 一致（各 ≈1.2s / 1.5s） |
| `tools/eval_identity.py`（4 合成案） | 分裂 14.29% / 误并 0% / 覆盖 100% / 跨文件 85.71% / 增量 100% / 复核 100%（与基线一致；未改抽取/归并核心） |
| 真实 `home/` | 测试与冒烟全程只读/隔离，无新敏感产物 |
| 多案真实评测 / 多页基准 | 本批未改核心，未重跑（发版前按旧口径补跑） |

## 4. 踩坑与决策记录

- **uv 生成 hashed lock 在本机慢网卡死**：`uv pip compile --generate-hashes` 解析阶段要下载并构建 `jieba` 源码包取元数据，files.pythonhosted 单文件下载在本机 >90s，uv 静默卡 8 分钟无输出。改用自写 `tools/make_hashed_locks.py`：直接查 `https://pypi.org/pypi/<name>/<ver>/json` 取该版本全部文件 sha256（并发 8，全量 144 包秒级），不下载包体、不本地构建；输出与 pip-compile 同格式，pip `--require-hashes` 实测接受。
- **hashed lock 的 hash 列表包含该版本 PyPI 上全部非撤回文件**（全平台 wheel + sdist），pip 只会命中与当前平台匹配的那个并校验；比只列 win_amd64 更通用、也便于跨平台核对。
- **矩阵校验开关**：`release_check` 的矩阵检查走 `require_matrix` 参数（脚本入口传 True），避免旧测试里“最小干净目录”夹具被迫补矩阵文件；同时新增了缺矩阵必须报的用例。
- **verify_models 未知清单种类**：`verify()` 先判 kind 再读清单，避免异常分支里再次 KeyError。
- **JSON 行尾会动摇矩阵 hash**：矩阵按文件字节记 `tools/*_sha256.json` 的 SHA-256，而 `.gitattributes` 原先只把 `.py/.md/.txt/...` 钉成 LF；`core.autocrlf=true` 下 JSON 检出会变 CRLF 导致矩阵校验误报。已给 `.gitattributes` 补 `*.json text eol=lf`（及自身 LF），清单规范为 LF 后重算矩阵（提交 `430441a`）。
- Git Bash 带中文引号的 heredoc / 长 `-c` 依旧会 `unexpected EOF`：改文档用 Write 写临时 `.py` 到 `F:/tmp/workbuddy/b38_lock` 再跑。

## 5. 未做 / 边界

- **在线安装脚本仍用 `requirements-*.txt` 直接依赖 + 多镜像重试**（`install.ps1`），未切到 `--require-hashes`：install 流程要考虑默认源/清华/阿里云镜像与 jieba 源码构建，切 hashed lock 需在干净机器实测后再做；锁文件目前用于“复现安装 / CI / 重建环境 / 矩阵核对”。
- **hashed lock 未含 `pip/setuptools/wheel`**（venv 引导包，随安装器走），自检的“已装 == 锁”也排除这三个。
- **CI 只跑静态门禁**（未跑单测/未装运行时依赖），ruff/mypy 仍待首次 CI 实跑校调；矩阵 `--check`（已装 == 矩阵）需完整 env，只在本地 selfcheck 跑，CI 只跑 `--check-files` 与 release_check 静态部分。
- `release_matrix.json` 由本机（Windows 10 10.0.26300、RTX 3080 Ti）生成；换机发布需重跑 `make_release_matrix.py` 或接受 `platform.os_tested` 差异（静态校验不比对 os_tested）。
- 多案真实评测与多页基准本批未重跑；`THIRD_PARTY_NOTICES.md` 传递依赖许可与模型卡仍待维护者定稿。
