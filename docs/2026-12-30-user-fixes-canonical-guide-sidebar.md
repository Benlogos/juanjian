# 用户反馈 5 项小修（2026-12-30 21:44）

维护者确认：**DeTars 候选/断点文件明文（`.detars.json` / `.part.jsonl` / `.progress`）改加密面太大，暂不改，保留为待处理事项**（后续再研究方案；当前靠 `.gitignore` + `release_check` 拦随包分发）。随后先处理 5 个需求：

## 1. 主体复核台：裁剪前后缀对话框「确定」点不动（带括号机构名被挡）

- **根因**：合并的主写法（canonical）校验用 `re.fullmatch(r"[\u4e00-\u9fa5·]{2,20}", …)`，只认汉字 + 间隔点；
  「北京例癸（广州）律师事务所」带全角括号 → 对话框红字「主写法需为 2–20 个汉字或间隔点」并
  `return False`，点确定没反应。就算对话框放过，`CaseRegistry.set_review_decision` 用同一条正则还会
  抛「确认名称应为 2–20 个汉字或间隔点」，`on_trim_subject` 里 `decide(merge, canonical=…)` 同样失败。
- **修法**：
  - `entity_resolution.py` 新增 `CANONICAL_RE / CANONICAL_HINT / normalize_canonical / is_valid_canonical / check_canonical`：
    允许 **2–40 个字符**：汉字、字母、数字、`·•`、`()（）`、`[]【】`、`《》〈〉`、`- _ & ＆ . ． ・`、空格；含换行/制表符视为非法；全角空格规整为半角、连续空格压一个；
  - `CaseRegistry.set_review_decision` 统一走 `check_canonical`；
  - Qt `TrimSubjectDialog.confirm`、`on_custom_name` 与 Tk `entity_review_ui.py` 两处改调 `is_valid_canonical`，提示文案同步
    （「确认名称需为 2–40 个字符（汉字、字母、数字、括号、间隔点等）」）；顺手清掉两个文件里不再用的 `import re`。
- **测试**：`tests/test_entity_review.py::TrimSubjectPrefixTests.test_22_merge_canonical_allows_brackets_letters_digits`
  （全/半角括号机构名可合并、`3M 中国有限公司` 可、单字/换行/41 字被拦、`set_review_decision` 接受新名称并拒非法）；
  `tests/test_qt_entity_review.py::test_trim_dialog_accepts_bracket_org_name_as_canonical`
  （对话框填「北京例癸（广州）律师事务所」+ 勾选同时合并 → `confirm()` 成功；含 `#` 的仍拦并给新提示）。

## 2. 「关于卷见」补作者与 GitHub 地址

- `version.py` 增 `AUTHOR = "张清斌律师（Benlogos）"`、`REPO_URL = "https://github.com/Benlogos/juanjian"`（单一来源）。
- `AboutDialog._build_html` 增：「作者：张清斌律师（Benlogos）」「项目主页 / 问题反馈：可点链接」；
  `QTextBrowser` 禁用自动跳转，改 `anchorClicked → _open_link`：只放行 `http(s)://`（`webbrowser.open`），其它协议忽略。
- **测试**：`tests/test_review2_qt_regressions.py::test_about_dialog_has_author_and_github_link`（正文含作者与仓库 URL、HTML 有 href、`javascript:` 不打开）。

## 3. 左侧「其他」分组挪到下面

- **根因**：`main_window` 里 `sidebar.add_section("其他")` 把标题加在导航区 `_nav_layout` 尾部（紧贴「卷宗速查」下面），而下面四项用的是 `footer=True` 放在 `footer_layout`（贴着底部）→ 标题孤零零悬在上面、中间大段空白。
- **修法**：`Sidebar.add_footer_section(text)`（把分组标题加进 `footer_layout`）；`main_window` 改用 `add_footer_section("其他")`，标题紧贴「操作记录」等底部项之上。
- **测试**：`test_sidebar_brand_version_and_other_section_at_bottom`（「其他」在 footer 第一项，导航区不再出现）。
- 离屏抓图核对：`其他` y=676 紧挨 `操作记录` y=699，底部四项依次 699/733/767/801。

## 4. 右上角菜单增「操作指南」

- `ui_qt/dialogs.py` 新增 `GuideDialog`（QTextBrowser，760×640 可滚）：八节——整体流程、文档解析、信息脱敏、
  OCR 校阅台、主体复核台、PDF 打码、卷宗速查、隐私与缓存（按当前界面口径写，包含三栏可拖/刷新重建索引/
  主写法 2–40 字符/导出闸门等）。
- `main_window`：`_build_top_menu` 在「隐私与缓存…」分隔线后、「快捷键帮助 F1」前加「操作指南」；
  命令面板（Ctrl+K）「帮助」组加「操作指南」（关键词 guide/帮助/教程/指南/操作）；`_open_guide_dialog` 记录 `_guide_dialog` 防 GC。
- **测试**：`tests/test_review2_qt_regressions.py::test_top_menu_and_palette_have_guide_dialog_with_content`。

## 5. 侧栏品牌副标题：「本地 · 离线」→ 版本号

- `ui_qt/widgets/chrome.py`：`Sidebar` 品牌下副标题改读 `version.__version__`（显示 `v0.11.0`），标签暴露为 `sidebar.brand_tag`；底部那行「本机离线运行 · 数据不出本机」保持不变。
- **测试**：同上（`brand_tag.text() == version.__version__`、不含「本地」）。

## 验证

| 项 | 结果 |
|---|---|
| 相关单测 | review2_qt_regressions + qt_entity_review + entity_review = 46 项 OK（含 5 项新回归） |
| 离屏抓图 | 主窗侧栏：品牌副标题 `v0.11.0`；「其他」贴底（y=676）紧挨「操作记录」 |
| static_checks | 140 个 `.py` 0 问题（清了两处 `import re`） |
| qt_smoke | 37/37 |
| 全量 unittest（`tools/test_runner.py`） | 见提交说明 |
