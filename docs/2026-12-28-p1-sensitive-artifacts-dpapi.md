# P1.2 敏感产物保护（DPAPI）与页面缓存清理 — 2026-12-28

对应 `docs/v0.85-changelog-and-backlog-2026-12-28.md`「后续工程任务 · P1 · 2. 敏感产物保护」。

隐私：本文只记录设计、聚合指标与工程结论，不含真实卷宗内容、当事人信息或本机路径。

## 结论

按「DPAPI 透明加密」方向落地，核心是新增 `secure_store.py`：加密文件用
`JUANJIAN-DPAPI-1` 魔数 + base64(DPAPI blob) 的文本信封，读端按魔数自动识别
明文/密文，写端按开关决定。DPAPI 为当前 Windows 账户范围（带应用熵），
换账户或换机器解不开。

| 产物 | 落盘位置 | 处理 |
|---|---|---|
| 案件级实体映射 | `案件级实体映射.json` | DPAPI 密文（旧明文兼容读，写回迁移） |
| OCR 校阅记录 / 报告 | 校阅工作目录与 `导出/` 下的 `OCR校阅记录.json`、`OCR校阅报告.json` | DPAPI 密文（同上） |
| 操作记录 | `home/操作记录.jsonl` | DPAPI 密文（整文件信封；追加 = 解密→追加→原子写回） |
| 复核试验记录 | `复核/reports/events.jsonl` 与快照 `*.json` | DPAPI 密文（同上） |
| 页面缓存 | `校阅/<文书>/页面缓存/page_*.png` | 不逐张加密；走过期清理（保留 7 天/全部/选目录） |

明确**不做**：口令加密（依赖、忘记即丢数据、每次解锁，体验最差）；逐文件 ACL
收紧（同账户无效，网络盘/FAT 不可用）；页面图加密（渲染前还得落临时明文，收益低）。

## 交互

- **默认开启**；设置存 `home/保护设置.json`（`protect_artifacts`）。
- 入口：菜单 **隐私与缓存…** / 命令面板（Ctrl+K 搜「隐私」）。面板内：
  - 敏感产物保护开关（即时生效并写设置）；不可用系统（非 Windows）自动禁用并说明；
  - 页面缓存统计（缓存目录数 / 文件数 / 占用）与「清理 7 天前」「全部清理…」
    「选择目录清理…」「刷新」。已知目录来自工作台当前文件与输出目录，
    自动识别 `校阅/<文书>/页面缓存`（含上一层案件目录结构）。
- **导出敏感映射提醒**：主体复核台导出完成后，弹窗标题与正文明确提示
  「含敏感映射文件（案件级敏感映射.md，含原始姓名/变体/复核决定，切勿随脱敏稿外发）」。
- 边界写在面板与文档里：同账户下运行的程序、已打开界面里的内容（内存原文）
  不受保护；不是对抗恶意软件的机制。**忘记/丢失 Windows 账户或换机后，密文无法恢复**；
  需要明文副本时可用 `secure_store.decrypt_file_text(path)` 或关闭开关后另存。

## 实现要点

- `secure_store.py`：ctypes 调 `crypt32.CryptProtectData/CryptUnprotectData`
  （`CRYPTPROTECT_UI_FORBIDDEN`，用户范围，应用熵 `JuanJian.SecureStore.v1`），
  零新依赖；`read_text/write_text/read_json/write_json/append_text/append_jsonl`
  统一原子写；解密失败抛 `SecureStoreError` 并给出「其他账户/电脑或损坏」的提示。
- 调用点：`entity_resolution.CaseRegistry.load/save`、`ocr_reader.ReadableReviewController`
  （load/save/export）、`ocr_review.OcrReviewController`（load/save/export）、
  `activity_log`（record/load_records）、`review_recorder.TrialRecorder`（record/snapshot）。
- `page_cache.py`：`find_cache_dirs / cache_stats / clean / human_size`；只碰
  `.png`/`.tmp`，保留其它文件；`delete_all` 与按天数双模式；返回删除数/释放字节/保留数。
- 设置与测试可用：`secure_store.FORCE_ENABLED` 强制开关（测试用），
  `dpapi_available()` 判断平台；`selfcheck.py` 模块清单加入两个新模块。

## 验证

- 新增测试 15 项：
  - `tests/test_secure_store.py`（9）：DPAPI 往返与信封、明文兼容与写回迁移、
    篡改/坏 base64/换熵失败、设置开关持久化与关时明文、追加/JSONL、
    CaseRegistry / OCR 记录与导出 / activity_log（含旧明文）/ TrialRecorder 密文落盘与读取；
  - `tests/test_page_cache.py`（3）：目录结构识别与去重、按龄清理/清空/保留非缓存文件、大小格式化；
  - `tests/test_privacy_ui.py`（3）：命令入口与面板文本、面板内开关切换（写设置）、
    清理 7 天前只删旧图、主体复核导出提醒文案。
- 全量 `tests/` **146/146** 通过（加密开关开、旧用例经明文兼容路径照常通过）；
  `selfcheck.py` **22/22** 通过。
- 发布目录同步后同跑 146/146 与 22/22。

## 已知边界

- 密文与 Windows 账户/机器绑定，不可跨机迁移；重装系统/换账户前应自行另存明文（谨慎保管）。
- 关闭开关只影响之后写入；已有密文文件仍可读、下次保存会按当前开关转为明文。
- `home/操作记录.jsonl` 整文件信封：外部追加纯文本会破坏信封（应用会拒绝覆盖保护旧文件，
  读取返回空并在下次写入前需人工处理）；正常使用只走 `activity_log.record`。
- 页面缓存清理只删 `page_*.png`/`.tmp`；不影响校阅记录与导出。
