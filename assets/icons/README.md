# 卷见界面图标（assets/icons/*.svg）

本目录 18 个 24×24 线性 SVG 图标取自 **Lucide**（<https://lucide.dev>，`lucide-static@1.97.0`），
按 **ISC License** 使用（原文见 `licenses/lucide-LICENSE-ISC.txt`）：统一 24×24 viewBox、
2px `currentColor` 描边、圆头圆角。文件仅去掉了 `class` 属性并压成单行，图形路径未改动。

> 2026-12-31：替换掉此前自绘的 16×16 占位线性图标（维护者反馈侧栏图标清晰度/画工一般）。
> 同一批里把重复的图标拆开了：OCR 校阅台不再和「文档解析」共用 `file-text`，
> 主体复核台不再和「信息脱敏」共用 `shield`，PDF 打码/输出目录/运行自检也各有专名。

## 文件与对应关系

| 图标名（Lucide） | 用在哪 |
|---|---|
| `home` | 侧栏「今日书案」 |
| `file-text` | 侧栏「文档解析」、脱敏页「添加 Markdown」按钮、空状态占位 |
| `shield` | 侧栏「信息脱敏」、脱敏页「开始脱敏」按钮 |
| `scan-text` | 侧栏「OCR 校阅台」 |
| `users` | 侧栏「主体复核台」 |
| `file-lock` | 侧栏「PDF 打码」 |
| `search` | 侧栏「卷宗速查」、顶栏搜索按钮 |
| `history` | 侧栏「操作记录」 |
| `folder-open` | 侧栏「输出目录」 |
| `shield-check` | 侧栏「运行自检」 |
| `info` | 侧栏「关于卷见」 |
| `folder` | 解析页「添加文件」按钮等通用文件夹图标 |
| `lock` | 通用锁图标 |
| `check` | 解析页「开始解析」等确认类图标 |
| `plus` | 添加类按钮 |
| `x` | 关闭 / 清除 |
| `chevron-right` | 行进箭头 |
| `settings` | 设置入口 |

## 使用方式

- `ui_qt/icons.py` 读取 SVG，把 `currentColor` 替换为主题色后经 QtSvg 渲染成带 DPR 的 `QPixmap`；
  新增/改名只需在 `assets/icons/` 放同名 `.svg` 并在 `ui_qt/main_window.py` 的 `add_item(...)` 里引用。
- 应用/桌面图标（`juanjian.ico`）另见 `assets/icon/README.md`（唐《圭峰禅师碑》宋拓「卷」字，公有领域）。

## 许可

- Lucide 图标：ISC License，Copyright (c) Lucide Icons and Contributors，原文 `licenses/lucide-LICENSE-ISC.txt`。
- 本目录的映射表与说明文字随卷见项目按 Apache-2.0 提供。
