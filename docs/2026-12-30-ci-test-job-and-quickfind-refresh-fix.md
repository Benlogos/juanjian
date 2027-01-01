# CI 测试门禁 + 卷宗速查「刷新」真重建索引（2026-12-30）

- 触发：维护者 20:24 三条指令 —— ① 上一轮 4 个提交先不 push（攒着一起）；② 先做 **CI 护栏**，顺带修卷宗速查的 bug；③ 这轮任务（含后续几批）做完再发版。
- 范围：第二轮审查评析 §3「下一批」的第 1 项（CI / 门禁护栏）+ 速查保存死循环修复。

## 一、卷宗速查：编辑校正稿无法保存（死循环）

### 现象（维护者反馈）

在卷宗速查里编辑校正稿后点保存 → 弹窗提示「请先点『刷新』重建索引…」→ 点「刷新」→ 弹框问「是否放弃校正（退出编辑）」。

### 根因

1. `ui_qt/quickfind.py` 的 `on_refresh()` 只做 `_reload_docs()`（重读索引表），**从来不重建索引**；
2. 但保存校正稿被拦的 4 条提示（`校正稿已变化` / `已有校正稿` / `索引已过期`×2）全都叫用户「请先点『刷新』并重建索引后再校正」；
3. `on_refresh()` 末尾 `run_search()` 在编辑模式下会走 `_confirm_leave_edit()` → 弹「放弃校正？」，于是变成：**保存被拦 → 叫刷新 → 刷新叫放弃编辑 → 放弃后索引还是旧的 → 再改再保存还是被拦**。
4. 最常见的触发是「这卷已经由 OCR 校阅台导出过校正稿，但速查索引还是旧解析稿」：`docs` 的 `md_source` 不是 `corrected`，保存时命中「已有校正稿」拦截；刷新又只显示 `hint="有校正稿，可重建"` 而不真重建。

### 修法

- `on_refresh()` 改成**真重建**：
  - 编辑中先 `_confirm_leave_edit("刷新索引（按磁盘现状重建过期的卷）")`，取消则什么都不动（保留编辑）；确认后退出编辑再刷新；
  - `_stale_index_plan()`：逐卷判定是否需要重建 —— 索引记的稿内容变了（`md_sha256` 与磁盘不一致）/ 有更该用的稿（`resolve_source_md` 优先取校阅台导出的校正稿）/ 索引版本过期或原 PDF 变了（`doc_status` 非 ok）；
  - `_rebuild_stale_indexes()`：关掉界面持有的读连接后逐卷 `index_document(..., force=True)`（只重切块建索引，不重跑 OCR/解析）；失败逐卷报原因不拖垮其它卷；
  - 状态栏把重建结果与搜索结果拼在一起（不被搜索状态盖掉）：`刷新完成：已按磁盘现状重建 N 卷索引（…）；…`。
- 4 条保存拦截提示改成能落地的指引：**点上方「刷新」（会按磁盘现状重建索引，已有校正稿会直接切换过去）→ 刷新后再点「编辑校正稿」重新改**。
- `_confirm_leave_edit(reason)` 支持带原因文案（刷新/切结果/切库/关窗沿用），让「退出编辑」前用户知道丢掉的是哪一步。
- 效果：刷新后索引切到已有校正稿（或重切最新稿），重新进入编辑再保存即可成功；「有校正稿，可重建」的 hint 不再要用户手动做不存在的事。

### 回归

`tests/test_qt_quickfind.py::Review2QuickFindTests.test_refresh_rebuilds_index_and_unblocks_save_after_corrected_export`
（索引仍是旧稿 → 保存被拦「已有校正稿」→ 刷新先确认、取消则保持编辑且不动索引 → 确认后重建、`md_source=corrected` → 能搜到校正稿内容 → 再编辑保存成功、校正稿写入磁盘）
和 `test_refresh_without_stale_docs_does_not_rewrite_index`（没有过期卷时刷新不重写索引）。

## 二、CI 护栏

### 1. CI 新增 `test` job（`.github/workflows/ci.yml`）

以前 CI 只有 `static` job（ruff/mypy/static_checks/锁/矩阵/release_check），**没有跑过任何一项单测**；默认 Qt 界面的 126 项测试更只在本机跑过。现在：

```
test (windows-latest, 40min):
  python -m pip install --require-hashes -r requirements-env.lock.txt   # 与 env/ 同版本锁，不装引擎/模型
  python -m pip check
  python tools/test_runner.py                                             # 全量 unittest + ResourceWarning 门禁
  python tools/release_check.py
```

- `static` job 原样保留（开发工具依赖仍在 `requirements-dev.txt`，加了范围上界 `ruff>=0.6,<1.0`、`mypy>=1.10,<2.0` 并注明未进锁）。
- **边界**：本机沙箱不通 PyPI，`pip install --require-hashes` 这一步没有在本机实测；首次 push 后以 CI 首跑为准（若某个 lock 包在 runner 上取不到 wheel 再调）。engine/模型相关测试用 mock/fixture，不依赖 MinerU/DeTars 本体。

### 2. `tools/test_runner.py`：全量单测 + 噪音门禁

- 子进程跑 `python -m unittest discover -s tests`（或透传指定模块），输出原样转出；
- 失败或输出出现 `ResourceWarning` → 退出码 1。第二轮审查指出「16 条 ResourceWarning 淹没真实失败」，这里当硬门禁。
- 本机实测：全量 **614 tests OK**，`ResourceWarning` **0**（清理前 16 处：`tests/test_b3_2_details.py` 2 处、`tests/test_dependency_governance.py` 5 处链式 `open().read()`、`test_b3_2_details.py` 2 处 `open(...).write("")`）。

### 3. `tools/static_checks.py` 去掉「假通过」

- **字符串常量不再算「用了这个导入」**：只认 `__all__` 里的条目与注解里的字符串前向引用（`'Foo'`）；`import json` 旁写个 `"json"` 骗不过了。
- **函数内局部 import 也查**（含 if/try/for 块，不钻嵌套 def）；行尾 `# noqa` 跳过（与 ruff 一致）。
- 当场抓到一处真实问题：`tools/install_offline.py::_copy_one_dir` 里多余的 `import fnmatch`（已删）。138 个 `.py` 0 问题。
- 测试：`test_b2_guardrails.StaticGateTests.test_static_checks_reject_string_constant_usage_and_local_unused_import`。

### 4. `tools/make_hashed_locks.py --check` 补「锁覆盖直接依赖」

只验锁形状会放过「`requirements-env.txt` 加了直接依赖但没重锁」或「锁里版本漂了」：新增 `check_direct_coverage(lock, requirements)`（每条直接依赖必须在锁里且版本一致），`--check` 默认对 env / pii-env 两对都跑。测试 `test_dependency_governance.test_lock_direct_coverage_rejects_missing_or_drifted_direct_dep`、`test_ci_has_unit_test_job_with_hashed_runtime_lock`。

### 5. 文档

`docs/dependency-policy.md`：更正 `pip check` 口径（selfcheck 两环境；CI test job 只对锁装出来的运行时 env）、补 CI 两 job 与直接依赖覆盖校验。

## 三、验证（本机，2026-12-30 20:40）

| 项 | 结果 |
|---|---|
| 全量 unittest（`tools/test_runner.py` 同口径） | **614 项 OK**（609 + 5 新增） |
| ResourceWarning | **0**（原 16 处已清） |
| static_checks | 138 个 `.py` 0 问题（加强后） |
| make_hashed_locks --check | env 121 / pii-env 23 包均有 hash、直接依赖全覆盖 |
| release_check (repo) | 通过 |
| 未做 / 待 CI 验证 | CI `test` job 的 pip 安装步骤本机未实测；ruff/mypy 本机未装（CI static job 跑） |

## 四、没做（仍留给后续批次）

- `tools/qt_smoke.py` 离屏自动冒烟（Qt 主窗/三工具窗真实事件循环）；
- 其余 core P2 / Qt P2 / 许可归档 / Tk 退役（见 `docs/2026-12-30-code-review-2-assessment.md` §3）。
