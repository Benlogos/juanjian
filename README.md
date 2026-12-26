# 卷鉴（JuanJian）

Windows 本地桌面工具，把「PDF / 扫描件 → 可检索 Markdown」和「中文卷宗本地脱敏」缝进同一个界面，
双击一个入口就能用，引擎启停、解析进度、拖拽导入、模型辅助都在里面。

**全部本地运行**：文档不出本机，不联网，不需要任何云端 API Key。

> ⚠️ **先看这段**：仓库里**不含任何真实卷宗**。所有测试语料、评测产物、运行数据都被 `.gitignore`
> 挡在仓库外；`desensitize_core.py` 注释里的示例名称全部是虚构占位值。你可以放心拆规则表，
> 里面没有真实当事人。但拿它处理真实材料前，请先自己确认一遍脱敏效果——**这不是法律意义上的
> 脱敏保证，只是效率工具**。

---

## 它是什么

| 模块 | 干什么 | 引擎 |
|---|---|---|
| 文档解析 | PDF / 扫描件 / 图片 → Markdown（保留版式、表格） | MinerU 4.5.3（ONNX Runtime + Windows ML，独显加速） |
| 信息脱敏 | 文档里的姓名、身份证、案号、电话、地址等 → 替换成虚构值；还可导出 PDF 打码版 | 规则引擎 + DeTars-PII 模型辅助（可选） |

**两个引擎、两个独立 Python 环境**：`env/` 跑 MinerU 主程序，`pii-env/` 跑 DeTars 模型。
两者互不干扰，哪个挂了都不影响另一个。

---

## 硬件要求

- Windows 10 / 11（x64）
- 64 位 **Python 3.11**（安装脚本会检查；没有会提示去下）
- **Git**（用来 clone 仓库；没有 Git 也可以下 ZIP，见下）
- **安装期间需要联网**下载依赖和模型（~4GB）；装完运行完全离线
- **建议** NVIDIA 独显（RTX 20 系及以上）—— 解析速度差 5 倍左右，没有也能跑（退 CPU）
- 磁盘：代码本身 < 1MB，依赖 ~1GB、模型 ~2.6GB（MinerU 4.5 约 1.6GB + DeTars 0.95GB），首次安装共需预留 **约 6GB**
- 内存：8GB 起

---

## 安装

三种方式：

- **A. 离线安装包（推荐给同事）**——自带运行时和模型，不用装 Python，不用联网
- **B. 在线安装**——clone 仓库后联网装（开发者用；需要 Python 3.11 + Git + 网络）
- **C. 让 AI Agent 安装**——把仓库地址丢给 AI 助手，它读 [AGENTS.md](AGENTS.md) 自己装

> 本仓库**只放代码**（模型约 2.6GB 不进 git）；pip 依赖与模型由 `install.ps1` 联网补全。
> 所以「让 agent 读文档安装」是可行的：仓库里已经带了完整安装脚本，外加一份
> 面向 agent 的说明 [AGENTS.md](AGENTS.md)（环境检查 / 步骤 / 验证 / 失败排查）。
> 例：对 Claude Code / Codex / WorkBuddy 说
> 「帮我从 https://github.com/Benlogos/juanjian 读文档并安装这个项目」。

### A. 离线安装包（推荐）

拿到 `卷鉴-v0.4.6-离线安装包.7z`（内含模型）：

1. 解压到任意文件夹（**建议纯英文路径**，如 `D:\JuanJian`）
2. 双击里面的 **`安装.bat`**
3. 等它跑完（写配置 → 建桌面快捷方式 → 21 项自检 → 打开界面）

之后每次用：双击桌面「**卷鉴**」。

- 如果解压到含中文的路径，安装脚本会自动把整个工具复制到
  `%LOCALAPPDATA%\Programs\JuanJian` 再安装（绕开中文路径下模型加载异常）
- 安装/运行全程**不需要联网、不需要 Python、不需要管理员权限**
- 首次安装后，解压出来的那份压缩包可以删掉（安装到 `%LOCALAPPDATA%` 时）

### B. 在线安装（clone 仓库）

> **路径请用纯 ASCII**（例如 `C:\juanjian`，别用 `卷鉴` 这种中文目录）。
> DeTars 模型里的 SentencePiece 在中文路径下会加载失败（程序会做兜底：自动把模型
> 复制到 `%LOCALAPPDATA%\mineru-detars-model`），但最省事的是直接装到 ASCII 目录。

#### 方式一：一条命令

```powershell
# 前置：Git + Python 3.11（python.org 下载，安装时勾选 "Add python.exe to PATH"）
git clone https://github.com/Benlogos/juanjian.git
cd juanjian
powershell -ExecutionPolicy Bypass -File install.ps1
```

### 方式二：双击 `install.bat`

给不熟 PowerShell 的同学用，等同方式一。

### 方式三：没有 Git，下载 Release 的源码 ZIP

1. 去 [Releases 页面](https://github.com/Benlogos/juanjian/releases) 下载 Source ZIP（或页面上
   `Code → Download ZIP`）
2. 解压到**纯 ASCII 路径**（`C:\juanjian`）
3. 进目录双击 `install.bat`（或 `powershell -ExecutionPolicy Bypass -File .\install.ps1`）

### 安装脚本会做什么

1. 检查 Python 3.11（找不到就报错退出，不会瞎装）
2. 建两个虚拟环境：`env/`、`pii-env/`
3. `pip install -r requirements-env.txt` / `requirements-pii.txt`（约 5-10 分钟）
4. 下载模型：MinerU 4.5（basic 小模型 ~414MB；standard 另加 GGUF ~1.2GB）、DeTars-PII（~954MB）
   - HuggingFace 不可达时自动改用 `hf-mirror.com`（国内网络常见），并关掉 xet 直连
   - DeTars 逐文件重试 3 次；完成判定 = 10 个文件全在，不是看单个 marker
5. 写 `home/config.yaml`
6. 在桌面建「卷鉴」快捷方式
7. 跑 `selfcheck.py` 自检，**21 项**全绿才算装好

**可加参数**：

```powershell
# 跳过模型下载（模型已下过，或离线环境）
powershell -ExecutionPolicy Bypass -File install.ps1 -SkipModels

# 换模型下载源（自动优先国内镜像；可强制 huggingface / modelscope）
powershell -ExecutionPolicy Bypass -File install.ps1 -Source modelscope
```

### 装完怎么确认

```powershell
.\env\Scripts\python.exe selfcheck.py
```

应看到 21 项 `[OK]`，0 项 `[!!]`。如果有红的，按它提示的那一项去查。

---

## 用起来

桌面双击 **「卷鉴」**（或双击项目根目录的 `卷鉴.bat`）—— 没有黑框。

界面左侧两个页签：

- **文档解析**：把 PDF / 扫描件 / 图片直接拖进列表（或点「添加文件」），点「开始解析」。
  引擎停着会自动拉起。结果统一落在 `output/<原文件名>.md`，图片另存 `output/`。
  支持 `.pdf .png .jpg .jpeg .bmp .tif .tiff .webp`。
  进度条走两段：先按页数（版面分析），再按阶段加权（OCR/表格/生成），不会假卡死。
- **信息脱敏**：选模式 → 选文件 → 看预扫描结果 → 确认脱敏。
  默认不脱机构名（法院/银行/公安机关等），要么手动勾、要么走「机构建议」逐个看——
  裁判文书里「本院认为」被涂掉整段就废了。

右上角是引擎状态和 **启动 / 停止 / 重启** 按钮。超时或卡住就点「重启」。

最右上角是 **「菜单 ▾」**：引擎启停、打开输出/程序/日志目录、运行自检，以及「关于」（内含操作指南、环境依赖、开源许可和作者信息）。
- **输出目录**：默认写到「原文档所在目录\output\」；右上角「菜单 → 输出目录设置…」可改成固定目录（解析 / 脱敏 / 打码统一落那里）。
- **打开映射表**：勾「同时生成映射表」跑完脱敏后，旁边「打开映射表」可直接查看（含原文，切勿外发）。
- **预览里改规则**：PDF 打码的候选清单和脱敏预览窗里都有「编辑规则…」，改完按新规则自动重算。

> 第一次在脱敏页点「模型辅助」会多等几秒（加载 954MB 模型），正常。

---

## 目录结构

```
juanjian/
├── mineru_gui.py         主界面（Tkinter）
├── mineru_core.py        MinerU 引擎启停 / 解析 / 进度
├── desensitize_core.py   脱敏规则引擎（规则表 + 角色映射 + 导出）
├── detars_bridge.py      DeTars 模型 → 脱敏候选的桥接层
├── detars_cli.py         pii-env 里的模型子进程入口
├── redact_pdf.py         PDF 打码（画黑块）
├── drop_target.py        拖拽支持（Win32 WM_DROPFILES）
├── launcher.py / stop_launcher.py / make_shortcut.py   快捷方式与启停包装
├── juanjian.ico
├── 卷鉴.bat              双击启动（等价桌面快捷方式）
├── 安装.bat / tools/install_offline.py   离线安装入口
├── install.ps1 / install.bat   在线安装
├── selfcheck.py          装完自检（21 项）
├── make_pii_model.py     下载 DeTars 模型（含镜像回退/重试/全量校验）
├── requirements-env.txt / requirements-pii.txt
├── .gitignore            隐私红线 + 体积大户（必须看）
├── .gitattributes        强制 .bat 保留 CRLF（ZIP 下载才会对）
│
├── env/                  虚拟环境（装完才有）
├── pii-env/              虚拟环境（装完才有）
├── home/                 MinerU 运行数据：config.yaml、doclib.db、logs、models
├── models/detars-pii/    DeTars 权重
├── output/               解析 / 脱敏结果
└── blobs/                MinerU 解析缓存
```

---

## 模型来源

| 模型 | 来源 | 许可 |
|---|---|---|
| MinerU 4.5 模型系列（basic ONNX ~414MB / standard 加 GGUF ~1.2GB） | 由 `mineru-models-download` 从 HuggingFace / ModelScope 下载 | 见模型卡片 |
| DeTars-PII（`DeTars/DeTars-PII`，revision `26496c8f…`） | HuggingFace snapshot，固定 revision 保证可复现 | Apache-2.0（底座 `fastino/gliner2-privacy-filter-PII-multi`，见 `models/detars-pii/manifest.json`） |

`make_pii_model.py` 里 revision 是写死的，不会悄悄漂到新版本。

---

## 许可

本仓库用户侧程序以 **AGPL-3.0** 发布（因为依赖的 MinerU 是 AGPL）：
你可以自由使用、修改、再分发；但如果你把它做成对外提供的服务，需要开源你的改动。

第三方依赖各自保留原许可（MinerU = AGPL-3.0，PyYAML = MIT，pypdfium2 = BSD/Apache，等）。
**如果你只是自己用 / 团队内部用，AGPL 基本不约束你**；要商用前请先过一遍 `pip list` 的许可清单。

---

## 常见问题

**Q：双击快捷方式没反应 / 弹一下就没了？**
A：手动跑 `env\Scripts\python.exe mineru_gui.py` 看报错。多半是 `env/` 没装好或被杀毒删了。

**Q：解析到一半进度条不动了？**
A：先看界面右侧的运行日志。引擎停在解析前会失败，点「启动」再试；还不行就「重启」。

**Q：装到最后 selfcheck 红了一项？**
A：按红的那项提示处理。常见是 `home/config.yaml` 的 `base_dir` 不是本机路径（移动过目录重跑
`install.ps1` 即可，它会自动改写），或者桌面快捷方式被重定向。

**Q：换电脑 / 挪目录会坏吗？**
A：不会。**路径运行时推导**（在 ASCII 路径下），`pyvenv.cfg` 里的绝对路径是 venv 自己的机制，
搬走后重跑 `install.ps1` 会重建；日常挪目录不需要重装。**别装到中文目录**：DeTars 的
SentencePiece 在中文路径下会加载失败（程序有自动复制到 `%LOCALAPPDATA%\mineru-detars-model`
的兜底，但建议直接用 ASCII 路径）。

**Q：脱敏能保证不漏吗？**
A：不能。规则 + 模型都尽力，但**绝不静默成功** —— 拿不准的会标黄/标红让你看。请把它当
「快速初筛」，最终确认还是人。
