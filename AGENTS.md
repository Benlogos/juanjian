# AGENTS.md —— 给 AI 编码代理的安装说明

本仓库是 Windows 桌面工具 **卷鉴（JuanJian）**：本地卷宗解析（MinerU 4.5.3）+ 信息脱敏
（规则引擎 + DeTars-PII 模型）+ PDF 打码。仓库里**只有代码**；pip 依赖（~1GB）和模型
（MinerU 4.5 ~1.6GB + DeTars ~954MB）由安装脚本联网下载，不需要把模型放进仓库。

用户说「帮我从 https://github.com/Benlogos/juanjian 读文档并安装这个项目」时，按下面执行。

## 环境要求（先检查）

- Windows 10 / 11 x64，PowerShell 5.1+
- **不要装进 agent 的沙箱/工作区目录**（如 xxx\default-workspace\...，这类目录默认给 Authenticated Users 写权限，MinerU 的凭据保护会拒绝启动）。建议克隆到 `C:\JuanJian` 或 `D:\JuanJian` 这类普通目录
- Git（没有 Git 可让用户下 Release 的 Source ZIP 解压）
- **Python 3.11 x64，必须有**（`mineru 4.5.3` 的元数据要求 `>=3.11,<3.15`，但本项目只在 3.11 上验证过）
  - 检查：`py -3.11 --version` 或 `python --version`
  - 没有就装（任选其一，需要能提权 / 用户级安装权限）：
    - `winget install -e --id Python.Python.3.11`
    - 或 `uv python install 3.11`，再把那份 `python.exe` 所在目录加进 PATH
  - 注意：只装了 3.12 不算，install.ps1 会直接退出（这是有意的前置检查）
- 磁盘 ≥ 10GB；安装期需要联网（PyPI、HuggingFace 或 ModelScope）
- NVIDIA 独显可选，没有会退回 CPU 跑（慢约 5 倍）

## 安装步骤（PowerShell，仓库根目录）

```powershell
git clone https://github.com/Benlogos/juanjian.git
cd juanjian
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

- 全程**不需要交互**；退出码 `0` = 装完且自检全过，非 `0` = 失败（看最后一行 `[install] ...`）
- 可选参数：`-SkipModels`（模型已下过）、`-Source modelscope`（强制国内源）
- 耗时：pip 5–10 分钟 + 模型下载（国内网络下 MinerU 走 ModelScope 约 1 分钟，DeTars 要约 1 分钟起）
- 不要中途 Ctrl+C：DeTars 是按文件下载的，中途停会缺文件（重跑会补齐）

## 验证（必做）

```powershell
.\env\Scripts\python.exe selfcheck.py
```

期望：退出码 0，输出包含 `结果：21 项通过，0 项失败`。
装完桌面会有「卷鉴」快捷方式，`.\卷鉴.bat` 也能启动界面。

## 常见失败与处理

| 现象 | 处理 |
|---|---|
| `没找到 Python 3.11` | 装 3.11 后重跑；确认 `python --version` 是 3.11.x |
| pip 很慢 / 超时 | 先设镜像再重跑：`$env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"`（install.ps1 已会自动按 默认源→清华→阿里云 重试） |
| `Failed to build installable wheels ... jieba` | 不是本机路径问题。jieba 只发源码包，pip 要现构建 wheel（还会临时下 setuptools）；多为默认源/构建依赖下载超时。重跑 `install.ps1` 即可（自动换源；已装的会跳过），或先设上面镜像再跑 |
| HuggingFace 不可达 | 不用管，脚本自动回退 `hf-mirror.com`/ModelScope；或加 `-Source modelscope` |
| DeTars 下载 502 / 缺文件 | 重跑 `install.ps1`（`make_pii_model.py` 逐文件重试 3 次、齐全才算完） |
| `selfcheck.py` 有 `[!!]` 项 | 按提示修完重跑；常见是移动过目录后重跑 `install.ps1` 修 `home/config.yaml` |
| `Credential configuration ... not writable` | 重跑 `install.ps1`（会调用 `fix_acl` 收紧 `home` 目录权限） |
| 没有网络 / 内网 | 改用离线安装包：`卷鉴-v0.x-离线安装包.7z`（Release 页/网盘），解压后双击 `安装.bat` |

## 不要做

- 不要把真实卷宗、真实当事人数据提交进仓库（`.gitignore` 已忽略 `eval/` `_backup/` `home/` `output/` 等）
- 不要把 `env/` `pii-env/` `models/` `home/` `blobs/` `output/` 提交
- 不要在 agent 里把用户真实卷宗内容贴进公开 issue

## 仓库导览

| 路径 | 作用 |
|---|---|
| `mineru_gui.py` | Tkinter 界面（v0.4 设计语言） |
| `mineru_core.py` | MinerU 引擎启停 / 解析 / 进度 / 权限与配置自愈 |
| `desensitize_core.py` | 脱敏规则引擎（规则表 + 角色映射） |
| `detars_bridge.py` / `detars_cli.py` | DeTars-PII 模型桥接与子进程入口 |
| `redact_pdf.py` | PDF 打码 |
| `install.ps1` / `install.bat` | 在线安装（本文件描述的方式） |
| `tools/install_offline.py` + `安装.bat` | 离线包安装入口 |
| `selfcheck.py` | 21 项安装自检 |
| `docs/ui-review-2026-12-25.md` | 界面评审 + 设计 token |
