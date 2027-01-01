# 覆盖率低分模块攻坚 · 第二批（Batch 23）：redact_pdf 72→96 / desens_scan 83→90 / desens_extract 78→93 / quickfind_window_reading 73→90，整体 84.80% → 86.26%

- 日期：2027-01-01
- 前置：`docs/2027-01-01-coverage-low-modules.md`（Batch 22）；路线图 §4 覆盖率行 / §6 待办「Batch 23」
- 一句话：新增 3 个单测文件（**40 个测试**）补齐上轮剩下的低分模块：`redact_pdf.py` **72→96%**、`desens_scan.py` **83→90%**、`desens_extract.py` **78→93%**、`ui_qt/quickfind_window_reading.py` **73→90%**；整体覆盖率 **84.80% → 86.26%**（未命中语句 3,340 → 3,020 / 21,977）；测试 628 → **668**；覆盖率棘轮 **overall 84 → 86**，新增 4 个模块阈值（门禁模块 8 → 12）。

## 1. 前后对照

| 模块 | stmts | 之前 | 之后 | 未命中 | 新测试 |
|---|---:|---:|---:|---:|---|
| `redact_pdf.py` | 508 | 72% | **96%** | 144 → 19 | `tests/test_redact_pdf_units.py`（17 tests） |
| `desens_scan.py` | 702 | 83% | **90%** | 119 → 67 | `tests/test_desens_scan_extract_edges.py`（14，共用） |
| `desens_extract.py` | 397 | 78% | **93%** | 87 → 28 | 同上 |
| `ui_qt/quickfind_window_reading.py` | 422 | 73% | **90%** | 115 → 43 | `tests/test_qt_quickfind_reading_units.py`（9 tests） |
| **TOTAL** | 21,977 | 84.80% | **86.26%** | 3,340 → 3,020 | 3 files / 40 tests（628 → 668） |

## 2. 覆盖内容（测什么）

- **`tests/test_redact_pdf_units.py`**（17）——用假 `pdfium`（`_FakeDoc` / `_FakeTextPage` / `_FakePage`）与合成位图驱动，不碰真 PDF：
  - 文字层判定：`_page_offsets`、`_is_stamp_layer`（<3 页 / 去重 >2 种 / 重复水印）、`_has_image`（int 3 / `.name` / 异常回退）、`_assert_real_text`（水印 + 图像 → `NoTextLayer` 带样本串）；
  - 几何：`_glyph_boxes`（零宽跳过）、`_is_slanted_line`（单框 / dx≤0 / 平排 / 左倾 / 斜率不足 / 斜排）、`_char_boxes`（多行合并 / 全零宽 / 越界索引）、`_touches_page`；
  - 清单与方案：`has_real_text_layer` 三态；`candidates` 分组/排序/`_lbl2kind` 回退/`bare` 选项（不含 manual/keep）；`plan` 普通 span / 跨页切分 / 重复斜排水印（`wm` + `notes.method=watermark` + 回退框）/ 零宽或页外框被裁空；`NoTextLayer` 两处；
  - 水印擦除 `_erase_watermark_layer`（真 numpy + PIL 合成图）：全黑早退 / 浅灰擦净 / 小块不足 / 彩色 stubborn 复核不过 / 深色正文保护（near_dark）/ 无可擦目标 / 空 boxes；
  - 渲染 `render`（假 pdfium + 假 PIL 位图）：普通块 + 裁边块 + 水印回退块（`wm_erased/wm_fallback/wm_fallback_rects/wm_removed_px` 统计）/ `style="box"` 走 fallback 框不擦水印 / 空页 `ValueError` / bmp 与 img `close()` 抛错被吞 / 流式临时 PDF 导入；
  - 自检 `verify` 全分支（box 有字/无字、页数不符、块数未落全、水印擦除未完成、水印回退块未落全、全过、仍有字）；`_unique_path` 递增加序号；`build_note`（水印处理/水印擦除、通过/未通过、`|` 转义、去重、`method=watermark` 标注、空 stats）；
  - 一步到位 `redact_pdf()`：默认输出目录（`mineru_core.output_dir_for` 与异常回退 `_OUT_DIR`）、`_打码` / `_标注` 命名、同名加序号、`note_path`、水印 `wm_handled=erased+fallback` 传入 `verify`。
- **`tests/test_desens_scan_extract_edges.py`**（14）：
  - 扫描层：`_pick_sign_name`（3/2 字、停用词、不像名字、其它长度）、`_looks_like_name`（空/单字/黑名单前缀/身份字段/超长/· 少数民族名）、`_flatten`（`\n` / `\r\n` 与负索引）、`_skip_paren`（不跨/嵌套/跨行/不成对/简称定义/正常）、`_inside_paren` 缓存、`_snap_place` 全分支、`_left_ok`、`_trim_role_prefix`、`_has_brand`、`_admin_place_head`、`_strip_country_head`、`Entity.__repr__`、`_cut_field_tail`、`_clean_name`（短注/简称/长注保留）、`_is_biz_org`/`_is_org`/`_is_kept_org`（银行/司法/政府 + 开关）、`_cut_org_tail`/`_cut_org_head`、`_strip_org`/`_addr_core_aliases`；10 段边角合成文本跑 `scan_civil_orgs`/`scan_biz_orgs`/`scan_orgs`/`scan_suffix_names`/`scan_wm_banner`/`scan_names_nc` + `_prune_risky_alias`；
  - 编排层：`_entities_from_manual`（换行容忍 / 重复 / 空词 / 不存在 / `as` 固定替换）、`_coord_names`（重复对 / 单边已知扩散 / 三字左截断 / 普通词对 / 单边常见 / 自对）、`_cut_addr` 全分支（剥 HTML/残缺尖括号/纯空白/长数字开头/字段前缀/「址」/归一化前缀/停词/括号内冒号/7 位数字/尾部问答）、`_EntityBag.add`（过短/保留/junk/机构保留/残本并入/前缀并合/同实体补 role·fixed/新建 fixed）、`extract_entities` 选项矩阵（`mask_judicial/mask_gov/keep/extra_terms/manual(as/hide/keep)/model_candidates`）、`assign_codes` + `collect_def_aliases`（简称/重名/过短/无归属）。
- **`tests/test_qt_quickfind_reading_units.py`**（9）——真实构建 `QuickFindWindow`（不打开卷宗、不弹真窗）后直接调混入方法：
  - 右键菜单（普通 3 项 / 编辑态 2 项）、`_show_reading_menu`（`exec`/`deleteLater`）、Ctrl+S / Esc 快捷键（非编辑无操作、编辑态转保存/取消）；
  - `_confirm_leave_edit`（非编辑 True / 带原因文案 / 确认结果）；`begin_edit_reading` 五道守卫（已在编辑/无命中/无 blocks/无稿/无索引）+ 正常进入编辑态 + `cancel_edit_reading` 退出；`toggle_edit_reading`；
  - `select_hit`（编辑态同索引 / 拒绝放弃 / 确认放弃后越界 / 负索引 / 越界 / 跨分页页签重渲染 + `expand_context` 异常走兜底块单条 / 来源芯片 / 状态文案）；`_show_page`（无命中 / 页码夹紧）；`page_view_data`（无 PDF / 渲染失败 / 非命中页）；
  - `page_caption_text` 三分支；`boxes_for`（无坐标 / 未定位 / 命中）；`_layout_for`（缓存 / 无 PDF / 加载异常 / 成功入缓存）；`page_image`（无 PDF / 无缓存 / 正常读取 / 渲染异常）；`flip_page`；
  - `copy_selection`（控件异常 / 无选区回落 / 有选区）、`copy_this_sentence` / `copy_citation`、`copy_hit_image`（无命中 / 无 PDF / 渲染失败 / 裁剪异常 / 剪贴板失败 / 成功）、`open_pdf_reader` / `on_open_pdf_reader`；`compare_alive`+`open_compare`（复用已开窗并吞 `showNormal` 异常 / 新建对比窗）、`_on_theme_changed`。

## 3. 棘轮与门禁

- `coverage_gate.py --tighten`：`overall_min` **84 → 86**（floor(86.26)）；`ocr_review.py` 被自动上调到 99 后**人工回调为 98**——它只有 229 stmts，1 行≈0.44pt，实测 99.13 对 99 只余 0.13pt，跨环境风险大；阈值不低于 Batch 22 的 98，实质仍收紧（理由按规则记录于此）。
- 新增 4 个模块阈值（贴合实测留 ~1pt 余量）：`redact_pdf.py 95`（实际 96.26）、`desens_scan.py 89`（90.46）、`desens_extract.py 92`（92.95）、`ui_qt/quickfind_window_reading.py 88`（89.81）；**门禁模块 8 → 12**，全部达标。
- **敏感门禁小插曲**：新测试里的合成案号 `（2024）示例刑初1号` 被 `check_sensitive_content.py --history` 拦下（门禁只扫 git 跟踪文件，提交前跑 `--history` 看不到未跟踪文件 → `1177fc6` 的 CI static 红）；`6d1886b` 把它加进 `_ALLOW_CASENO` 白名单后绿。
- 验证：全量 **668 tests OK**（483.5s，ResourceWarning 0）；整体 **86.26%**；`ruff check .` 0；`tools/static_checks.py` **176 个 `.py` / 0**；`check_sensitive_content.py --history` 299 文件 / 0 项；`debt_report`：生产 100 文件 38,585 行；tests 75 文件 21,392 行 / **668 测试函数**；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变。
- CI（master run `53147459902`，`6d1886b`）**success**（static 30s / test 18m52s）：**668 tests**（983.1s，ResourceWarning 0）、`coverage_gate` 整体 **86.26%** ≥ 86（**12 模块全达标**：新增 4 项实际 92.95 / 90.46 / 96.26 / 89.81）、static 176 py / 0、ruff 0、敏感门禁 299 文件 / 0 项、qt_smoke 37/37、release_check(repo) 0 项。

## 4. 剩余低覆盖模块（Batch 24 候选）

- **Qt 主窗三混入**：`ui_qt/main_window_tools.py` 66% / `ui_qt/main_window_shell.py` 75% / `ui_qt/main_window_desens.py` 77% —— 缺的多是文件对话框 / 托盘 / 引擎轮询 / 脱敏页交互分支，可用现有 `MainWindow` 测试夹具（`test_qt_main_window.py` 的构建方式）直接调方法补齐。
- **速查余下两混入**：`ui_qt/quickfind_window_search.py` 82% / `ui_qt/quickfind_window_library.py` 85%。
- 其余 ≥90%：`redact_pdf` 96 / `desens_extract` 93 / `desens_scan` 90 / `quickfind_window_reading` 90。
- 非覆盖率待办不变：P3 `except Exception` 441 分类、P4 `tools/perf_bench.py`、P5 法务/依赖演练、真实卷宗走查、**未发版提醒**（本轮改动全在 `master` 未打 tag，`O:\release\` 离线包仍是 v0.12.0 基线）。
