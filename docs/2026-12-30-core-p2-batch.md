# core P2 批次（第二轮审查）：保留项收口（2026-12-30 晚）

按维护者 21:20「先做 core P2」执行。范围 = 评析 §3 第 2 项（core P2 剩余）+ 审查
qt-tools #4（质量线索线程共享渲染器，属核心渲染线程安全，顺手一起做）。

## 1. P2-5 DeTars 续跑校验（`detars_cli.py`、`juanjian_app/detars_service.py`）

- **原来**：`--resume` 只看 `.progress` 里的一个数字；md 改了 / 丢 part / 换过 `--chunk`
  都静默把旧 spans 拼上接着跑 → 改过或丢掉的前半段漏扫，旧候选还可能错配到不存在的名字。
- **现在**：
  - `.progress` 改为原子写的 JSON 快照：`{version:2, md_sha256, chunk_chars, total, done, part_lines}`；
  - 新增 `_load_resumed()`：续跑前核对 md 哈希 / 分段字数 / 总段数 / part 文件存在 / part 可读行数 == 记录行数 / span 坐标不越界；**任一不符就作废断点、从头重跑并 emit log 说明原因**（旧版纯数字断点同样作废重跑）；
  - 循环里同步维护 `part_lines`（每段落盘 flush 后再原子写 progress）；结束时删 part/prog 照旧；
  - `detars_service.candidate_info` 读 progress 兼容 JSON（`done`）与旧纯数字。
- **复跑探针**（`review2-tmp/core/probe_detars_resume.py`）：改稿续跑 → `auto=['王五','赵六']`（原来漏「王五」带旧「李四」）；缺 part + 旧断点 → 同样全量重跑 `['王五','赵六']`。
- **测试**：`tests/test_detars_runtime.py::DetarsResumeGuardTests` 4 项（合法续跑 / 改稿作废 / 缺 part·截断作废 / 换 chunk·旧格式作废）。

## 2. P2-2 只读卷宗回退缓存纳入清理与 purge（`page_cache.py`、`quickfind.py`、`tools/secure_migrate.py`）

- **原来**：只读源（光盘/U 盘/归档盘）的速查索引/文本稿/页面缓存落在 `<home>/cache/quickfind/<hash>/`，`find_cache_dirs([root])` 只认案卷目录内的 `速查/页面缓存` → 7 天过期清理、一键清理、`purge_quickfind` 都够不着。
- **现在**：
  - `page_cache.fallback_cache_root()` / `fallback_cache_dir(root)` 作为唯一实现（`QUICKFIND_CACHE` > `<home>/cache/quickfind`；key = sha256(normcase(root))[:12]，与 `quickfind.library_paths` 同口径）；`quickfind.default_cache_root/library_paths` 改为委托它（口径只有一份）；
  - `find_cache_dirs(roots)` 对每个根追加 `<fallback>/页面缓存/<doc_id>`；隐私对话框的过期清理/清全部随之覆盖；
  - `secure_migrate.purge_quickfind` 同时清 `<root>/速查` 与回退目录（索引/文本/页面缓存）。
- **测试**：`tests/test_quickfind.py::LibraryTests.test_readonly_fallback_cache_is_cleaned_and_purged`。

## 3. P2-6 本安装一次性 CLI 子命令不算引擎进程（`mineru_core.py`）

- **原来**：`ROOT_MARKERS` 含 `mineru.cli.main`，GUI 每轮 `state(detail=True)` 起的 `server status`、以及用户同时触发的 `parse`/`config set` 都被当引擎根进程 → `state(detail=False)["running"]=True` → `parse_file` 跳过 `start()` → 报「服务未运行」。
- **现在**：`_is_engine_cmd()`：常驻模块标记（`mineru.doclib.app`/`mineru.parser.api_server`/`mineru.parse_worker`/`llama-server`）照认；`mineru.cli.main` 只认 `server start` / `serve` 系常驻子命令，一次性子命令（`parse/status/stop/config/show/list/info/version/-h`）一律排除；监听端口的自有进程仍认。
- **复跑探针**（`probe_engine_cli.py`）：`engine_processes=[]`、`state(detail=False).running=False`。
- **测试**：`tests/test_engine_lifecycle.py::test_one_shot_cli_subcommands_are_not_engine_processes`（含假 psutil 三个一次性进程不被列为引擎）。

## 4. P3-1 扫描 OCR 缓存键加 scale + LRU（`redact_scan.py`）

- 缓存键由文件 sha 改为 `(sha, scale)`（`cache_key()`）；`OrderedDict` LRU 上限 6（`_LINE_CACHE`/`_PAGE_PX_CACHE` 同步淘汰）。此前先 scale=2.0 再 3.0 会拿回 2.0 的像素尺寸，矩形按错尺寸落位（偏小=漏盖）。
- **测试**：`tests/test_scan_concurrency.py::test_cache_key_includes_scale_and_evicts_lru`（2.0/3.0 各跑一次、(80,120)→(120,180)、同倍率命中缓存、LRU 上限）。

## 5. P3-2 TrialRecorder 写失败不阻断复核（`review_recorder.py`）

- `record()/snapshot()/record_prepared()/finalize()` 全部内部捕获异常并记 `last_error`（空串=正常），不再让 DPAPI/磁盘/文件锁错误从 `decide()` 冒出来打断主流程；`snapshot` 失败仍返回目标路径。
- **测试**：`tests/test_secure_store.py::test_trial_recorder_write_failure_never_raises`（含控制器层：append_jsonl/write_json 全抛错时 `decide()` 照常跑完）。

## 6. P3-5 一键迁移加锁（`tools/secure_migrate.py::migrate_plaintext`）

- 每个明文敏感文件在 `fsutil.FileLock(path)` 内**重读**再转密文（锁内发现已是密文就记 `already` 跳过），避免与运行中的应用并发保存互相覆盖。注意不能直接调 `secure_store.write_text`（它内部也拿同一把 `FileLock(path)`，嵌套会等锁超时），改为锁内 `fsutil.atomic_write_text(path, secure_store.wrap_text(text))` + 读回解密校验。

## 7. 顺手：质量线索线程与主线程共享渲染器（审查 qt-tools P2 #4）

- `ocr_review.PdfPageRenderer` 加 `threading.Lock`（pypdfium2 非线程安全）：缓存未命中才进锁，锁内二次检查；新增 `close()` 与后台渲染串行。
- `ui_qt/ocr_review.py` 质量线索后台线程带代际 + 可取消 Event（换页重算/关窗后结果不回头写），`_cleanup()` 先 set cancel 再 `join(timeout=3)`。

## 8. 本轮验证

| 项 | 结果 |
|---|---|
| 探针复跑 | `probe_detars_resume`（两场景全量重跑、不漏不错）、`probe_engine_cli`（[] / running=False） |
| 相关单测 | detars_runtime 10、engine_lifecycle 10、ocr_review+qt_ocr+ocr_layout 61、quickfind+privacy 等、scan_concurrency 5、secure_store 10 全过 |
| 全量 unittest（`tools/test_runner.py`） | 见提交说明（本批新增 9 项回归） |
| qt_smoke / static_checks / release_check / locks | 收口统一复跑 |

## 9. 本批未做（仍留清单）

- DeTars 候选/断点文件（`.detars.json`、`.part.jsonl`、`.progress`）仍是 md 旁明文：`detars_bridge.load_for` 直接按 JSON 读、CLI 跑在 pii-env，改走 `secure_store` 需要两侧协议同步（属改动面较大的项，先靠 `.gitignore` + `release_check` 拦随包分发）；
- `user_keep.txt`（程序根目录明文点名单）是否加密：它是用户可手改的文本清单（旧 Tk 同样直接读），加密会改交互口径，需产品拍板；
- 脱敏主稿与说明的「成组提交 / 同名唯一名」：单文件已原子写，成组一致性与重跑同名保护牵连产物命名约定，另开；
- Qt 交互 P2 剩余、许可归档、Tk 退役。
