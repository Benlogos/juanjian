# 卷见 B1 安全与生命周期批交付报告（v0.9.3 前置）

- 日期：2026-12-29 晚
- 依据：`docs/2026-12-29-v0.9.2-roadmap.md` 第 1 批 **B1-1 ~ B1-6**
- 基线：B0 后 `8fde309`；本批提交见文末
- 隐私：本文只记工程结论与聚合数字，不含真实卷宗内容、当事人信息或映射内容。

## 一句话

把审查报告里最危险的六处“安全/生命周期边界”补齐：**扫不出/抽页解析的打码会整页涂黑并告警、box 核验版永不算安全、引擎只认自己的进程且取消/超时/失败判定不再看旧文件、速查切库不串案且排序不被预截断、关窗三选并收尾子进程（含托盘）、多进程写入有锁、DPAPI 边界覆盖备份/状态/事件/页面缓存**。

## 各项交付

### B1-1 扫描/影像打码页覆盖 + verify + 流式渲染

- `redact_scan.scan_plan`：
  - 先对 PDF 全部页做**覆盖校验**：解析结果缺页（抽页解析/解析缺失）或该页没有可用文字块 → 记入 `meta["coverage_gaps"]` 并**整页涂黑**（同一页只涂一次），说明文件追加「整块遮盖告警」；
  - 命中落到无可用块/无尺寸的页 → 整页涂黑兜底并告警；
  - `add_line_hits`：行级矩形为空/被裁空计入残差 `meta["clipped_rects"]`，该行命中交回未定位流程 → 走整块兜底并写告警。
- `redact_pdf.render`：
  - **流式写出**：一次只保留当前页位图（单页临时 PDF → pypdfium2 导入输出文档再释放），不再把所有页 RGB 位图攒在内存里；写入临时文件后 `os.replace` 原子替换；
  - 完全在页外 / 裁剪后不足 1px 的矩形记为 `stats["clipped"]`（不再压成 1px 贴边假块）；`stats={"drawn","clipped","pages"}` 回传。
- `redact_pdf.verify(out_pdf, style, expect_pages, planned_rects, drawn_rects)`：
  - `style="box"`（红框核验版）**强制 safe=False**，说明明确“只画框未遮挡，仅供人工核验，不得外发”；
  - 页数必须与计划一致；计划遮挡块数必须等于实际绘制块数（未落全即不安全）；
  - 文字层清空检查保留。
- 回归 `tests/test_redact_guard.py`（7 项）+ 原有 24 项全部通过（box 不安全、缺页整页涂黑、无可解析块、空矩形残差、页数/块数校验、页外矩形裁剪、多页流式渲染）。
- 边界：整页涂黑会让缺页卷可读性变差但不会漏脱；建议先整本解析再打码（说明与告警已写明）。

### B1-2 引擎进程识别 / 取消 / 结果新鲜度

- `mineru_core`：
  - `engine_processes()` 只认**本安装自有进程**：exe/命令行必须落在 `MINERU_ROOT`/`MINERU_ENV` 下，且带 MinerU/llama 标记，或监听本引擎端口；不再因通用 `llama-server`/`llama_server` 字样认领 LM Studio 或其他 MinerU 安装，`stop()` 只终止这些自有进程树；
  - `state()["running"]` 只以自有进程为准（端口被别的程序占用不再谎报运行中；无 psutil 的旧环境保留保守回退）。
- `parse_file`：
  - 读取子进程输出改队列 + **看门狗**：即使子进程无任何输出，取消/超时也会在 ~0.2s 内触发，杀死整棵自有进程树并 `wait()`；
  - 输出先写唯一临时文件 `*.parsing-<pid>-<ms>.md`；仅当 **退出码 == 0 且本次临时产物存在** 才原子 `os.replace` 到目标 `out_md`；失败/取消/超时/无输出都保留旧稿、清理临时文件，不再把旧文件当本次成功；
  - 失败日志仍带 CLI 最后错误行与退出码。
- GUI：文档解析页新增「取消解析」按钮（解析中可用），worker 传 `cancel=Event`，取消后当前文件终止、剩余文件标「已取消」；解析中关窗先取消。
- 回归 `tests/test_engine_lifecycle.py`（8 项）：自有/外部 MinerU 与无关 llama 过滤、GUI 取消事件、成功原子替换与临时文件清理、非零退出但旧稿存在仍失败、退出码 0 无输出失败、无输出子进程取消/超时仍及时终止进程树。

### B1-3 卷宗速查：切库隔离 + 排序下推 + 定位校验

- `quickfind.search`：
  - `sort="page"`：**SQL 直接 ORDER BY rel_path/page/seq + LIMIT**，不再在 BM25 预截断的前 N 条里重排（早页命中不再被挤掉，`total` 与 hits 一致）；
  - 相关度模式：**原样包含第一轮**（SQL 侧 `jf_strip` + `jf_count` 按出现次数→卷/页/块序取满 limit），不足再用 BM25 顺序补齐且排除已选；`total` 仍为全局 FTS 命中数；
- `locate_hit` 表格行：候选表块先用**块文本校验**（包含或字符重叠 ≥0.6），同页混排 HTML/管道表序号错位时按行文本找真正含该行的表；文本对不上不硬猜（继续走 chunk/window 或返回 none）。
- `PageImageCache.path_for`：`doc_id` 白名单校验（安全字符且不含 `..`），其余用哈希代替，防止缓存写到 `cache_dir` 之外。
- `quickfind_ui`：
  - 每个入库任务入队绑定**库快照**（root/index_path）与自己的 cancel Event；worker 只写任务快照指向的库，取消一次不再让后续任务失去取消能力；
  - 切库前 `_cancel_all_jobs()`：置位取消、限时 `join` worker、清空任务与队列，并推进库代际（旧 worker 不再认领新任务、旧 worker_done 事件被忽略）；
  - `close()` 先取消并等待 worker，再关数据库/页面缓存；
  - 页面缓存打开库时按 7 天自动过期清理。
- 回归 `tests/test_quickfind_b1.py`（6 项）：页面排序 >80 命中不丢第 1 页；原样短语在长低 BM25 段落里仍排第一；混合表格按行文本定位/无关行不猜；doc_id 路径净化；切库取消旧任务、旧任务只写旧库且不在新库建索引/文本。原有 53 项速查/UI 测试通过。

### B1-4 关闭协议与子进程收尾（D2）

- `mineru_gui.ask_close_mode(parent)`：自绘模态询问窗，三选 **停止引擎并退出 / 保持后台（托盘）/ 取消**（关闭按钮=取消）。
- `App.on_close_request()`（主窗 `WM_DELETE_WINDOW`）：
  - 有忙碌任务先在状态里说明（解析中/脱敏打码中/工具窗口数/DeTars 模型进程）并确认；
  - **停止引擎并退出**：取消当前解析（`_parse_cancel`）、杀 DeTars 模型进程树并等待、终止已打开的工具子窗口进程、`core.stop()` 停引擎、销毁窗口；
  - **保持后台（托盘）**：新增 `tray.py`（ctypes `Shell_NotifyIconW` + 主窗 WndProc 子类化，WndProc 只入队、Tk 主线程轮询执行），隐藏主窗；托盘双击/「打开主窗」恢复主窗；托盘右键菜单「打开主窗 / 停止引擎并退出」；托盘创建失败则提示并保持窗口打开（不静默隐藏）；
  - 子窗口正常退出（退出码 0，含启动 2.5s 内直接关闭）不再误报「启动失败」，记为「已关闭」并正常回传状态。
- 回归 `tests/test_close_protocol.py`（7 项）：三选返回值、取消不动引擎、停止路径取消任务/杀模型与工具进程/停引擎/销毁窗、忙碌拒绝保留窗口、后台模式隐藏并在托盘打开后恢复、托盘失败保持窗口、真实托盘创建/销毁冒烟。

### B1-5 多进程并发写

- 新增 `fsutil.py`：`unique_tmp_path`（pid+线程+随机，取代固定 `.tmp`）、`atomic_write_text`（唯一临时文件+`os.replace`，失败清理）、`FileLock`（Windows `msvcrt.locking` 字节锁 / POSIX `flock`，支持超时）。
- `secure_store`：`write_text`/`set_enabled` 持跨进程锁 + 唯一临时名；新增 `update_text`（同一把锁里完成读改写，避免丢更新）；`append_text` 改为 `update_text`。
- `activity_log.record`：改用 `secure_store.update_text`（多进程追加不丢记录）；写失败不再静默：`LAST_ERROR` + `home/logs/oplog_errors.log` 落日志（不含内容），旧密文解不开时仍不覆盖旧文件。
- `review_export._atomic` / `ocr_review._atomic` 改用 `fsutil.atomic_write_text`。
- 入口单实例：`mineru_gui._acquire_single_instance()` 用会话级命名 Mutex `Local\JuanJian-Main-v1`，重复启动弹「卷见已在运行」后退出（不抢写状态/日志）。
- 回归 `tests/test_fsutil_locks.py`（8 项）：唯一临时名、原子写成功/失败无残留、线程互斥超时、**跨进程**文件锁、3 个进程并发各写 8 条操作记录 24 条全在且无 `.tmp`、写失败落 `LAST_ERROR`/错误日志、`update_text` 读改写、单实例第二次被拒。

### B1-6 DPAPI 保护边界闭合

- `entity_resolution.backup_existing`：旧映射是明文且保护开启时，**备份也写成 DPAPI 密文**（绝不把明文复制进 `备份/`）；转密文失败则不留明文备份；原文件不动。
- 状态文件加密（透明兼容旧明文）：
  - `workbench_state.json`（含全路径与最近打码结果）读写改走 `secure_store`；
  - `quickfind_state.json`（`recent_roots` 等）读写改走 `secure_store`（旧测试改读解密入口）。
- 校阅事件日志 `events.jsonl`（`ocr_review.py`）：改 `secure_store.append_text`（DPAPI 加密），写入失败被吞并记录，不再让 `decide()` 在已保存后抛错。
- 页面缓存：`quickfind.PageImageCache` 临时名改唯一；`PdfPageRenderer` 改唯一临时文件+原子替换并跳过 0 字节坏缓存；`ocr_review.PdfPageRenderer` 初始化按 7 天清理自身缓存；`quickfind_ui.open_library` 按 7 天清理速查页面缓存。
- 一键入口：新增 `tools/secure_migrate.py`
  - `python tools/secure_migrate.py [--root DIR ...]`：把已知敏感产物（映射/校阅记录/操作记录/workbench_state/quickfind_state/events 等）中仍是明文的文件原地转 DPAPI 密文并校验解密一致（`--dry-run` 只看不改；输出只含路径/数量）；
  - `--clean-caches [--days N|--all-cache]`：清理页面缓存；
  - `--purge-quickfind --root 案卷目录`：清理速查索引/文本稿/页面缓存；
  - 隐私与缓存面板增加「加密历史明文…」按钮（确认后对程序目录+home+已知案件目录执行迁移并显示统计）。
- 回归 `tests/test_privacy_boundary.py`（6 项）：明文映射备份转密文、密文备份保持密文、旧控制器 events 加密且写失败不影响决策、quickfind 状态加密且旧明文仍可读、迁移 dry-run/真加密/幂等、缓存清理与速查清理。
- 已知边界：**速查 SQLite 索引（FTS 原文块）无法逐文件 DPAPI 加密**（SQLite 需要随机访问）；现状是只落案卷目录 `速查/`、不入库/不打包/不记日志，并提供 `--purge-quickfind` 显式清理入口；若未来要求静态加密需引入 SQLCipher 一类方案（留待后续评估）。

## 验证结果

| 项目 | 结果 |
|---|---|
| `tests/` 全量（discover） | **327 项通过**（B0 为 285，新增 42），0 失败 |
| `selfcheck.py` | **25 项通过 / 0 失败**（新增 `fsutil.py`/`tray.py` 文件检查，23→25；README/AGENTS 已同步） |
| `tools/ui_smoke.py --no-shots` | **19/19 PASS**（真实 `home/` 未被写入） |
| 全量测试前后真实 `home/` | 清单/mtime/size **0 变化**（实测对比） |
| `tools/release_check.py`（repo） | 通过（根映射 DPAPI 密文记为提示） |
| `tools/eval_identity.py`（4 合成案） | 与 B0 一致：分裂 14.29% / 误并 0% / 跨文件一致 85.71% / 增量 100% / 覆盖 100% |

## 备注与遗留

- 排障记录：新增的关闭协议测试一度因漏 `destroy` 泄漏一个 Tk 默认根，导致其它模块 `PhotoImage` 报 `image "pyimageN" doesn't exist`；已用 `addCleanup` 兜底，全量 327 项恢复稳定。后续写 Tk 测试记得销毁根窗口（或 `addCleanup`）。
- 全量多案真实评测未在本批重跑：本批未改实体抽取/归并规则；打码/引擎/速查改动有各自合成回归与原有测试覆盖，真实多案可在下一发版前统一回归。
- 未升版本号、未同步 release、未重打离线包（v0.9.3 收口时统一做）。
