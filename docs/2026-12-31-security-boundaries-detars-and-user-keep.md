# 2026-12-31 上午：安全边界补齐——DeTars 候选/断点 DPAPI 透明加密 + user_keep.txt 可选加密

> 按维护者 10:18 拍板：DeTars 候选/断点按建议加密；`user_keep.txt` **默认不加密**，在「隐私与缓存…」设置里保留可选加密入口。

## 1. DeTars 候选 / 断点（`.detars.json` / `.part.jsonl` / `.progress`）

- **候选 `.detars.json`**：`detars_bridge.save()` 与 `detars_cli.py` 落盘改用 `write_text_secure()`（`secure_store.wrap_text` + `fsutil.atomic_write_text`）；`detars_bridge.load()` 用 `secure_store.read_text()`，**旧明文候选自动兼容**，换账户/损坏解不开按无候选处理。
- **断点/进度 `.progress`**：`detars_cli._write_progress()` 走 `write_text_secure()`（DPAPI 信封，旧明文 JSON/纯数字断点仍可读）；`_read_progress()` 与 `juanjian_app/detars_service.candidate_info()` 走 `secure_store.read_text()`。
- **中间结果 `.part.jsonl`**：不能整文件加密后追加，改为**逐行独立加密**：`detars_bridge.encode_part_line()` 保护开启时输出 `JJENC1:` + base64(DPAPI(行 JSON)) + `\n`；`decode_part_line()` 同时识别密文行与旧明文行（续跑时混合可读）；`detars_cli` 追加写与 `_load_resumed()` 都改用它。
- **无感/降级**：读写完全沿用 `保护设置.json` 的「敏感产物保护」总开关（默认开）；DPAPI 不可用/加密失败/总开关关闭时退回明文并在写端保证不中断模型生成；`write_text_secure()` 不建 `.lock` 旁文件（DeTars 每段都写进度）。
- **旧明文迁移**：`tools/secure_migrate.py` 的 `SENSITIVE_NAMES` 扩为 `_is_sensitive_name()`（`*.detars.json` / `*.detars.json.progress` / `*.part.jsonl`）；普通候选/进度走整文件 DPAPI 加密，`.part.jsonl` 专门逐行转换（`_migrate_part_file`，转换前校验 JSON、转换后逐行解密校验；已是密文行跳过）。「隐私与缓存 → 加密历史明文…」确认文案同步提 DeTars 候选/断点。

## 2. `user_keep.txt`：默认明文 + 可选加密开关

- **默认明文不变**：可手改、可复制到别的电脑/账户；读取端 `manual_rules.load_rules()` 改走 `secure_store.read_text()`（明文/密文都认）；`save_rules()` 是否加密只看独立选项 `secure_store.is_user_keep_encrypted()`，**不跟随**「敏感产物保护」总开关（否则默认明文清单会被总开关连带加密）。
- **独立设置项**：`保护设置.json` 新键 `encrypt_user_keep`（默认 `false`）；`secure_store.is_user_keep_encrypted()` / `set_user_keep_encrypted(flag)`（DPAPI 不可用时恒关）。
- **设置入口**：「菜单 → 隐私与缓存…」在总开关下新增复选框「同时加密手工清单 user_keep.txt（默认关闭；开启后记事本不能直接改，换电脑/账户解不开）」+ 状态说明；切换时调用 `manual_rules.convert_storage(encrypt)` 把已有文件**立即原地转密文/转回明文**（缺文件视为成功；转换失败回退开关并提示）。
- **读写语义**：开启后 `save_rules` 写 DPAPI 密文；关闭后下次保存写回明文；`convert_storage` 供开关即时转换（也保留原文本内容，不重新规范化）。

## 3. 新增 / 修改

- 新增 `tests/test_encryption_boundaries.py` 7 项：DeTars 候选密文/旧明文兼容、part 行密文/旧明文混合续跑 + 加密进度读取、关闭保护写明文、历史明文迁移（含 part 逐行）、user_keep 默认明文不受总开关影响、可选加密开关转换往返、隐私与缓存对话框切换加密/明文。
- 修改：`secure_store.py`（`USER_KEEP_KEY` + 手工清单开关读写）、`juanjian_app/manual_rules.py`（透明读、可选写、`convert_storage`）、`detars_bridge.py`（`write_text_secure` / `encode_part_line` / `decode_part_line` / 候选加密读写）、`detars_cli.py`、`juanjian_app/detars_service.py`、`tools/secure_migrate.py`、`ui_qt/dialogs.py`（PrivacyDialog 复选框/状态/确认文案）。

## 4. 验证

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` 全量 | **664 tests OK**，ResourceWarning **0**（原 657 + 7 新增） |
| `tools/static_checks.py` | 146 个 `.py`，0 问题 |
| `tools/qt_smoke.py` | 37/37 |
| `selfcheck.py` | 51/51 |
| `tools/release_check.py --profile repo` / locks / matrix | 通过 / 通过 / 一致 |

## 5. 边界与说明

- DPAPI 仍绑定当前 Windows 账户 + 机器：DeTars 候选/断点是可再生的中间产物，换账户/机器解不开时视为无候选/无断点重跑即可；`user_keep.txt` 默认不加密正是为了不破坏手改与跨机迁移。
- 老版本留下的明文 DeTars 文件不会自动消失：下次生成候选会覆盖；也可用「隐私与缓存 → 加密历史明文…」/`tools/secure_migrate.py` 原地迁移。
- 本批不升版、不重打离线包（v0.11.1 产物仍是 `53c0a08`）。
