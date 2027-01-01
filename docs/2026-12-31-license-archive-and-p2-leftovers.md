# 2026-12-31 凌晨：Qt 其余模块归属归档 + 剩余 P2 收口

> 接 v0.11.1 发布（`53c0a08`）之后的剩余待办。本批不升版、不重打离线包（如需随下个版本发布）。

## 1. Qt 6.12.1 其余模块第三方归属归档（关闭审查 P2「76 个 Qt6 DLL 归属补全或剥离」）

- 来源：GitHub 官方仓库 `qt/qtdeclarative`、`qt/qttools`、`qt/qtlottie` 标签 **`v6.12.1`**（经 GitHub API 读取 `qt_attribution.json` / 本地许可文件 / `LICENSES/`）。
- 归档到 `licenses/qt-6.12.1-thirdparty/`：
  - `attribution/` 新增 10 份（`qtdeclarative__...` 5、`qttools__...` 2、`qtlottie__...` 3），合计 **89 份**；
  - `SPDX/` 新增 5 份（`CC-BY-3.0`、`CC-BY-4.0`、`OFL-1.1`、`LLVM-exception`、`LicenseRef-Lottie-Simple-License-9.13.21`），合计 **32 份**；
  - `components/` 新增 5 份（masm/yoga/AngularJS 影子值/Catch2/LLVM），合计 **48 份**；
  - 总计 **169 份文件**，覆盖 **106 个条目**（qtbase 85 + qtdeclarative 8 + qttools 2 + qtlottie 11；qtsvg 无）。
- 口径说明（已写进清单）：qtdeclarative 仅 `src/3rdparty/masm`、`src/3rdparty/yoga`、`src/quickcontrols/material` 3 条与随包 DLL 源码相关；examples 的 5 条、qttools 的 qdoc 2 条（qdoc 不在 wheel 内）、qtlottie 11 条（examples/tests）均为未编入 DLL 的源码/示例素材，一并归档供完整追溯。**选择「归属补全」而非剥离 62 个未加载 DLL**；后续如法务要求再评估剥离。
- 文档同步：`licenses/Qt-6.12.1-ThirdPartyNotices.md`（标题/来源/覆盖范围/计数/新增 21 行补充清单 86–106）、`licenses/PySide6-6.12.1-NOTICE.md`（§4/§5 待办改为已归档）、`THIRD_PARTY_NOTICES.md`、`licenses/README.md`、`docs/dependency-policy.md`。

## 2. 主体复核台：保存映射 / 恢复备份后台化

- `ui_qt/entity_review.py`：`on_save_registry` / `on_restore_backup` 确认后改在后台线程执行 `controller.save_registry` / `restore_registry`，走现有 BusyDialog/忙碌态与事件队列（新增 `saved` / `restored` 事件，回主线程后 `refresh` + 操作记录 + 状态文案）；不再在界面线程同步写 DPAPI/大 JSON。
- 测试 `test_open_files_load_and_save_restore_registry` 改为等待后台完成，并断言调用后 `busy=True`（不阻塞界面）。

## 3. 脱敏产物成组提交 + 重跑同名唯一名（审查 P2 剩余）

- `desensitize_core.run_file`：
  - 主稿 + 说明（+ 映射表）先全部写入同目录临时文件，全部成功后再逐个 `replace`（`_write_group_atomic`）；任一失败清理临时文件并回滚本次新建产物，不留半截；映射表也改走原子写（原为普通 `open("w")`）。
  - 重跑保护：若同名旧成品不存在或内容完全相同 → 幂等覆盖同一组文件名；内容不同 → 主稿/说明/映射表整组改用 `-2`/`-3`… 唯一名，旧成品原样保留。
- 新增 `tests/test_desens_group_commit.py` 3 项（首次/幂等重跑、不同内容唯一名整组一致且旧稿保留、replace 中途失败无残留）。

## 4. 工程小项

- `tools/static_checks.py`：顶层 `if TYPE_CHECKING:` / `if typing.TYPE_CHECKING:` 块内的 import 也纳入未使用导入检查（此前整块跳过）；`test_b2_guardrails` 补对应断言。
- 新增 `tests/test_qt_license_archive.py` 3 项：清单里的链接必须存在、SPDX/components 归档文件必须都在清单列出、头部计数（32/48/89）必须与实物一致、条目编号连续；防止许可口径再漂移。

## 5. 真实多案身份级评测复跑（未改抽取/归并核心，确认无回归）

`tools/eval_identity.py --cases eval/identity_real/cases.json --json`（约 36s）：

| 指标 | 结果 | 与 v0.10.0 基线 |
|---|---|---|
| coverage | 0.9440 | 一致 |
| split_rate | 0.0936 | 一致 |
| false_merge_rate | 0.0 | 一致 |
| cross_file_consistency | 0.9044 | 一致 |
| incremental_stability | 0.9976 | 一致 |
| decision_stability | 0.9991 | 一致 |

## 6. 验证

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` | **652 tests OK**，ResourceWarning 0（原 646 + 6 新增） |
| `tools/static_checks.py` | 143 个 `.py`，0 问题 |
| `tools/qt_smoke.py` | 37/37 |
| `selfcheck.py` | 51/51 |
| `tools/release_check.py`（repo） | 通过 |
| `tools/make_hashed_locks.py --check` / `make_release_matrix.py --check` | 通过 / 一致 |

## 7. 仍留待办

- 真实卷宗人工走查（`python main.py` + 三工具窗；建议维护者亲自过一遍）。
- 同构三窗公共基类抽取（大重构，暂缓）。
- 旧 Tk 退役（`--ui tk` 回退至少保留一个发布周期）。
- DeTars 候选/断点明文（维护者已明确暂缓）；`user_keep.txt` 是否加密待产品拍板。
- 本批未升版：需要发 v0.11.2 时再统一切版本号/重打离线包。
