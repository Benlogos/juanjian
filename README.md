# 卷见（JuanJian）

Windows 本地桌面工具：把「PDF / 扫描件 → 可检索 Markdown」、OCR 图文校阅与「中文卷宗本地脱敏」放进同一个工作台，双击一个入口即可使用。

**全部本地运行**：文档不出本机、不联网、不需要任何云端 API Key。

> **隐私说明**：本仓库不包含任何真实卷宗或真实个人信息；代码、测试与文档中的名称、证件号、案号、地址等示例均为虚构占位值。本工具用于提高脱敏效率，**不构成法律意义上的匿名化保证**，处理真实材料后请务必人工复核。

---

## 功能

| 模块 | 说明 | 技术 |
|---|---|---|
| 工作台界面 | 左导航 / 主工作区 / 右检查器、案件阶段条、Ctrl+K 命令面板、可收起运行日志、深浅主题 | PySide6 / Qt 6.12.1 |
| 文档解析 | PDF / 扫描件 / 图片 → Markdown（保留版式、表格）；拖拽导入、解析进度、引擎自动启停 | MinerU 4.5.3（ONNX Runtime，支持 GPU 加速） |
| 信息脱敏 | 姓名、身份证、案号、电话、地址、公司等 → 虚构代号；支持手工清单、自定义规则与 PDF 打码版导出 | 规则引擎 + DeTars-PII 模型辅助（可选） |
| 主体复核台 | 案件级实体归并、出现级改派、候选召回、证件核对与复核导出 | 本地规则 + 人工复核 |
| OCR 图文校阅台 | 原页对照、连续阅读、表格单元格编辑、修订日志与校正稿导出 | 本地 PDF 渲染 |
| 扫描件 OCR 打码 | 无文字层 PDF 按 OCR 行级框定位打码；对不上的按列条带/整块遮盖并告警 | PP-OCR ONNX（随 MinerU 模型分发） |
| 卷宗速查 | 扫描件 PDF 快速检索-定位：原话/人名/金额/卡号 → 原页框选命中块；多卷同库跨卷搜 | SQLite FTS5 + MinerU 坐标层 + pypdfium2 |
| 敏感产物保护 | 案件级映射、校阅记录、操作记录等默认 DPAPI 加密（仅当前 Windows 账户可读） | Windows DPAPI |

程序使用两个独立 Python 环境：`env/` 跑主程序，`pii-env/` 跑 DeTars 模型，互不干扰。

---

## 硬件与系统要求

- Windows 10 / 11（x64）
- 64 位 **Python 3.11**
- **Git**（clone 仓库用；没有可用 ZIP）
- 安装期间需联网下载依赖与模型（约 4GB）；装完后运行完全离线
- 建议 NVIDIA 独显（RTX 20 系及以上），解析与模型推理更快；无独显可跑 CPU
- 磁盘：代码 < 1MB，依赖约 1.3GB，模型约 2.6GB，首次安装共需预留约 7GB
- 内存：8GB 起

---

## 安装

### A. 离线安装包（推荐）

拿到 `卷见-离线安装包.7z`（内含运行时与模型）：

1. 解压到任意纯英文路径（建议 `D:\JuanJian`）
2. 双击里面的 **`安装.bat`**
3. 等待安装完成（写配置 → 建桌面快捷方式 → 自检 → 打开界面）

之后双击桌面「**卷见**」使用。解压到中文路径时，安装脚本会自动复制到 `%LOCALAPPDATA%\Programs\JuanJian` 再安装。安装与运行都不需要 Python、不需要管理员权限。

### B. 在线安装

```powershell
git clone https://github.com/Benlogos/juanjian.git
cd juanjian
powershell -ExecutionPolicy Bypass -File install.ps1
```

也可以双击 `install.bat`，或在 Releases / Code 页面下载 ZIP 解压后运行 `install.bat`。路径请用纯 ASCII（例如 `C:\juanjian`），不要放在中文目录下。

安装脚本可加参数：

```powershell
# 跳过模型下载（模型已下过或离线环境）
powershell -ExecutionPolicy Bypass -File install.ps1 -SkipModels

# 指定模型下载源（huggingface / modelscope）
powershell -ExecutionPolicy Bypass -File install.ps1 -Source modelscope
```

### 安装脚本会做什么

1. 检查 Python 3.11
2. 创建 `env/`、`pii-env/` 两个虚拟环境
3. 按 `requirements-env.txt` / `requirements-pii.txt` 安装依赖
4. 下载 MinerU 与 DeTars-PII 模型（HuggingFace 不可达时自动改用国内镜像）
5. 写入 `home/config.yaml`
6. 创建桌面快捷方式
7. 运行 `selfcheck.py` 自检

### 安装后确认

```powershell
.\env\Scripts\python.exe selfcheck.py
```

全部显示 `[OK]` 即安装成功；若有 `[!!]`，按提示处理。

### C. 让 AI Agent 安装

把仓库地址交给支持读取文档的 AI 助手，参考 [AGENTS.md](AGENTS.md) 完成安装与排障。

---

## 使用

桌面双击「**卷见**」（或运行 `卷见.bat` / `python main.py`）。界面为工作台式：顶栏（当前文书、搜索/命令入口、引擎启停、菜单）、左导航、主工作区、右检查器与底部运行日志。

- **今日书案**：快捷动作、阶段清单、最近文书；重启后恢复上次队列。
- **文档解析**：拖入 PDF / 图片或点「＋ 添加文件」；结果写到 `output/<原文件名>.md`（输出目录可改）。支持 `.pdf .png .jpg .jpeg .bmp .tif .tiff .webp`。
- **信息脱敏**：选模式 → 选文件 → 预览 → 确认。预览中可逐条处理「残留/规则漏换」「疑似未脱敏」并实时重算；默认不脱机构名（法院/银行/公安机关等），可手动勾选或走「机构建议」。
- **右侧抽屉**：手工清单、打码候选、编辑规则、输出目录设置、机构候选。
- **输出目录**：默认 `原文档所在目录\output\`，可在「菜单 → 输出目录设置…」中固定为指定目录。
- **外观主题**：浅色 / 深色，切换即时生效；也可用 `JUANJIAN_THEME=light|dark` 指定。
- **操作记录**：查看解析、脱敏、OCR 校阅、主体复核、卷宗速查的本机记录，支持筛选、导出与清理；记录仅存本机并默认加密。
- **主体复核台**：多选同案 Markdown 进入，合并/改派实体、核验证件并导出；映射与记录保存在文书同目录的 `复核\`。
- **OCR 校阅台**：选择 Markdown 与对应的原始 PDF；支持原页对照、连续阅读、单元格编辑、收藏页签、随机抽查与校正稿导出。
- **扫描件打码**：无文字层的 PDF 自动改走 OCR 坐标打码；对不上的命中按条带/整块遮盖并在说明文件中告警。
- **卷宗速查**：把 PDF 或整个案卷文件夹拖入窗口，自动建立本地索引后按原话/人名/金额/卡号检索，原页高亮定位，支持独立对比窗（Ctrl+P）与复制引用；索引与页面缓存只保存在案卷目录的 `速查\` 下，删除即清除。
- **预览里改规则**：脱敏预览与打码候选中的「编辑规则…」修改后自动重算。

---

## 目录结构（主要文件）

```
juanjian/
├── main.py                 程序入口（Qt 主窗口）
├── ui_qt/                  Qt 界面：主窗口、预览/历史、三个工具窗（主体复核 / OCR 校阅 / 卷宗速查）
├── juanjian_app/           无头服务层（配置、引擎、解析、脱敏、自检、工具窗生命周期等）
├── desensitize_core.py     脱敏规则引擎
├── entity_resolution.py / case_adapter.py / review_controller.py / review_recall.py / review_export.py  案件级实体解析与复核
├── ocr_review.py / ocr_reader.py / ocr_layout.py      OCR 校阅与坐标层
├── redact_scan.py / redact_pdf.py                     PDF 打码（含扫描件 OCR 打码）
├── quickfind.py / page_cache.py                       卷宗速查引擎与页面缓存
├── detars_bridge.py / detars_cli.py                   DeTars-PII 模型桥接
├── mineru_core.py          MinerU 引擎启停与解析
├── selfcheck.py / make_pii_model.py / install.ps1 / install.bat   安装与自检
├── tools/                  辅助与校验工具
├── tests/                  回归测试（全部为合成数据）
├── licenses/               第三方许可与 Qt 归属文件
├── env/ pii-env/           两个虚拟环境（安装后生成）
├── home/                   运行数据：config.yaml、doclib.db、logs、models
├── models/                 DeTars-PII 模型
├── output/                 解析 / 脱敏输出（运行时生成）
└── blobs/                  MinerU 解析缓存（运行时生成）
```

`home/`、`output/`、`blobs/` 等运行目录已加入 `.gitignore`，不会进入仓库。

---

## 模型来源

| 模型 | 来源 | 许可 |
|---|---|---|
| MinerU 4.5 模型系列（basic ONNX / standard + GGUF） | HuggingFace / ModelScope | 见模型卡片 |
| DeTars-PII（`DeTars/DeTars-PII`） | HuggingFace snapshot（固定 revision） | Apache-2.0（底座 `fastino/gliner2-privacy-filter-PII-multi`，见 `models/detars-pii/manifest.json`） |

---

## 许可

本项目以 **Apache License 2.0** 发布，可自由使用、修改、再分发（含内部与商业用途），保留版权与许可声明即可。全文见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

第三方组件与模型各自保留原许可：MinerU、DeTars-PII（Apache-2.0）、PySide6-Essentials / shiboken6 / Qt 6.12.1（LGPL-3.0，动态链接、未修改、可替换 DLL；许可原文见 `licenses/`）、PyYAML、pypdfium2、Pillow、onnxruntime 等。逐项清单见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 常见问题

**Q：双击快捷方式没反应 / 弹一下就没了？**
A：手动运行 `env\Scripts\python.exe main.py` 查看报错；Qt 界面启动失败会写 `home\logs\boot_error.log` 并弹提示。多半是 `env/` 未安装完整。

**Q：解析中途进度条不动了？**
A：看右侧运行日志。引擎停在解析前会失败，点「启动」再试；仍不行就「重启」。

**Q：安装后自检有一项是红的？**
A：按红的那项提示处理。常见是 `home/config.yaml` 里的 `base_dir` 与本机路径不一致（移动过目录后重跑 `install.ps1` 即可），或桌面快捷方式失效。

**Q：换电脑或移动目录后还能用吗？**
A：能。路径在运行期推导；移动后重跑 `install.ps1` 重建虚拟环境即可。不要安装到中文目录（DeTars 模型在中文路径下会加载失败，程序会兜底复制到 `%LOCALAPPDATA%\mineru-detars-model`）。

**Q：脱敏能保证不漏吗？**
A：不能。规则与模型都尽量覆盖，拿不准的会标黄/标红让你确认。请把它当作快速初筛工具，最终确认由人工完成。
