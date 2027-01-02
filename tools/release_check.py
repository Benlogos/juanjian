# -*- coding: utf-8 -*-
"""发布前敏感产物检查（B0-1）。

用法（仓库根目录）::

    python tools/release_check.py                       # 检查当前仓库（profile=repo）
    python tools/release_check.py --profile package --target <发布目录/离线包解压目录>
    python tools/release_check.py --json

检查口径：
  repo（源代码仓库）
    1. git 已跟踪文件不得命中敏感文件名 / 导出目录 / 脱敏产物；
    2. 工作树（跳过 gitignored 的开发/运行目录）不得有明文敏感产物或导出目录；
    3. 运行目录 ``home/`` 里残留的敏感文件必须是 DPAPI 密文（密文放行并计为提示）；
    4. ``.gitignore`` 必须忽略**任意子目录**里的敏感产物（git check-ignore 探针）。
  package（发布目录 / 离线包解压目录）
    1. 整棵树不得命中敏感文件名 / 导出目录（连密文也不允许随包分发）；
    2. 不得带入 ``eval/`` ``_backup/`` ``_rt/`` ``output/`` 等开发/运行目录；
    3. ``home/`` 不得带运行现场（操作记录、workbench_state、非空 logs 等）。

退出码：0 通过；1 发现问题；2 用法/环境错误。输出为 UTF-8。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DPAPI_MAGIC = b"JUANJIAN-DPAPI-1\n"
try:  # 同目录脚本 / 作为包导入两种跑法
    from tools import make_release_matrix as _matrix
except ImportError:  # pragma: no cover - 直接脚本运行
    import make_release_matrix as _matrix

#: 敏感产物目录（出现在仓库工作树或发布包即失败）
SENSITIVE_DIRS = {"速查", "导出", "待复核导出", "复核", "校阅"}
#: 敏感文件名（精确匹配）
SENSITIVE_NAMES = {
    "案件级实体映射.json", "案件级敏感映射.md",
    "OCR校阅记录.json", "OCR校阅报告.json",
    "校阅收藏页签.json", "导出清单.json", "操作记录.jsonl",
    "案件级实体映射.md",
    # 第二轮审查 P2-4：这些运行现场/状态文件以前会被放行
    "quickfind_state.json", "workbench_state.json", "events.jsonl",
    "索引.sqlite", "user_keep.txt",
    "OCR校正稿.md",
}
#: 敏感文件模式（脱敏产物 / 评测金标 / DeTars 候选与断点 / 校正稿）
SENSITIVE_FILE_RE = re.compile(
    r"(?:\.脱敏(?:说明)?-[^/\\]*\.md$|\.脱敏\.md$|\.标注\.md$"
    r"|\.标注说明\.md$|\.gold\.json$"
    r"|\.detars\.json(?:\.part\.jsonl)?$|\.part\.jsonl$"
    r"|\.detars\.json\.progress$|OCR校正稿\.md$)")
#: 仓库 profile 跳过的顶层目录（gitignored 的开发/运行/依赖目录）
REPO_SKIP_TOP = {"env", "pii-env", "models", "blobs", "output", "eval",
                 "_backup", "_rt", ".git"}
#: 任何层级都跳过的目录
SKIP_ANY = {".git", "__pycache__", "env", "pii-env", "models", "doclib",
            "parsed", "cache", "logs", "blobs", ".pytest_cache", ".mypy_cache"}
#: 发布包不得出现的顶层目录
PKG_FORBIDDEN_TOP = {"eval", "_backup", "_rt", "output"}
#: 发布包 home/ 下不得出现的运行现场文件
PKG_HOME_RUNTIME = {"workbench_state.json", "操作记录.jsonl", "output_dir.txt",
                    "复核试验记录.jsonl"}
#: 发布包 home/ 只允许这两类：models 子树 + 白名单配置（设置文件）
PKG_HOME_ALLOW_FILES = {"config.yaml", "界面设置.json", "保护设置.json", "gui.json"}
PKG_HOME_ALLOW_DIRS = {"models"}
#: .gitignore 探针（任意子目录）
GITIGNORE_PROBES = [
    "任意子目录/案件级实体映射.json",
    "任意子目录/案件级敏感映射.json",
    "任意子目录/校阅/OCR校阅记录.json",
    "任意子目录/校阅/OCR校阅报告.json",
    "任意子目录/导出/导出清单.json",
    "任意子目录/待复核导出/导出清单.json",
    "任意子目录/复核/导出/卷.脱敏-标准.md",
    "任意子目录/复核/待复核导出/卷.脱敏说明-标准【未通过自检】.md",
    "任意子目录/速查/索引.sqlite",
    "任意子目录/案例.gold.json",
    "任意子目录/卷.detars.json",
    "任意子目录/卷.detars.json.part.jsonl",
    "任意子目录/卷.detars.json.progress",
]


def _is_sensitive_name(name: str) -> bool:
    return name in SENSITIVE_NAMES or bool(SENSITIVE_FILE_RE.search(name))


def _looks_encrypted(path: str) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(len(DPAPI_MAGIC)) == DPAPI_MAGIC
    except OSError:
        return False


def _git(target: str, args):
    try:
        proc = subprocess.run(["git", "-C", target, *args], capture_output=True)
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _add(issues, seen, rel: str, reason: str) -> None:
    key = (rel.replace("\\", "/"), reason)
    if key in seen:
        return
    seen.add(key)
    issues.append({"path": key[0], "reason": reason})


def _matrix_issues(target: str, require: bool, issues, seen) -> None:
    """发布矩阵（B3-8）：release_matrix.json 存在（或必需）时校验其与版本/锁/模型清单一致。"""
    mpath = os.path.join(target, _matrix.MATRIX_FILE)
    if not os.path.isfile(mpath):
        if require:
            _add(issues, seen, _matrix.MATRIX_FILE, "缺少发布矩阵")
        return
    try:
        with open(mpath, encoding="utf-8") as handle:
            matrix = json.load(handle)
    except (OSError, ValueError) as exc:  # 兜底：异常降级，继续后续流程
        _add(issues, seen, _matrix.MATRIX_FILE, "发布矩阵无法解析：%r" % (exc,))
        return
    for item in _matrix.static_issues(target, matrix):
        _add(issues, seen, item["path"], "发布矩阵不一致：" + item["reason"])


def check_repo(target: str, notes=None, require_matrix: bool = False) -> list:
    """检查源代码仓库。返回失败项列表（空 = 通过）。"""
    issues, seen = [], set()
    target = os.path.abspath(target)
    raw = _git(target, ["ls-files", "-z"])
    if raw is None:
        return [{"path": target, "reason": "不是 Git 仓库，无法校验已跟踪文件"}]
    for rel in raw.decode("utf-8", "replace").split("\0"):
        if not rel:
            continue
        parts = rel.replace("\\", "/").split("/")
        if _is_sensitive_name(parts[-1]) or any(p in SENSITIVE_DIRS for p in parts[:-1]):
            _add(issues, seen, rel, "敏感文件/目录被 git 跟踪")
        if parts[0] in {"eval", "_backup", "_rt"}:
            _add(issues, seen, rel, "开发/运行目录被 git 跟踪")

    for probe in GITIGNORE_PROBES:
        if _git(target, ["check-ignore", "-q", "--no-index", "--", probe]) is None:
            _add(issues, seen, probe, ".gitignore 未忽略该子目录路径")

    for cur, dirs, files in os.walk(target):
        relcur = os.path.relpath(cur, target).replace("\\", "/")
        if relcur == ".":
            relcur = ""
        top = relcur.split("/")[0] if relcur else ""
        if top in REPO_SKIP_TOP:
            dirs[:] = []
            continue
        kept = []
        for d in dirs:
            if d in SKIP_ANY:
                continue
            if d in SENSITIVE_DIRS:
                _add(issues, seen, os.path.join(relcur, d), "工作树含敏感产物目录")
                continue
            kept.append(d)
        dirs[:] = kept
        for name in files:
            if not _is_sensitive_name(name):
                continue
            rel = os.path.join(relcur, name).replace("\\", "/")
            full = os.path.join(cur, name)
            if _looks_encrypted(full):
                if notes is not None:
                    notes.append({"path": rel, "note": "DPAPI 密文（已保护，允许留在本机）"})
                continue
            _add(issues, seen, rel, "工作树含明文敏感产物")
    _matrix_issues(target, require_matrix, issues, seen)
    return issues


def check_package(target: str, notes=None, require_matrix: bool = False) -> list:
    """检查发布目录 / 离线包解压目录。返回失败项列表（空 = 通过）。"""
    issues, seen = [], set()
    target = os.path.abspath(target)
    if not os.path.isdir(target):
        return [{"path": target, "reason": "目标目录不存在"}]
    for cur, dirs, files in os.walk(target):
        relcur = os.path.relpath(cur, target).replace("\\", "/")
        if relcur == ".":
            relcur = ""
        kept = []
        for d in dirs:
            rel_d = os.path.join(relcur, d).replace("\\", "/")
            if relcur == "" and d in PKG_FORBIDDEN_TOP:
                if d != "output" or any(os.scandir(os.path.join(cur, d))):
                    _add(issues, seen, rel_d + "/", "发布包含开发/运行目录")
                continue
            if d in SENSITIVE_DIRS:
                _add(issues, seen, rel_d + "/", "发布包含敏感产物目录")
                continue
            if relcur == "home":
                # 第二轮审查 P1-11：home/ 改成目录级 allowlist —— 只许 models
                # 与白名单配置文件；cache/doclib/logs/案件材料… 一律拦下并按下钻。
                if d not in PKG_HOME_ALLOW_DIRS:
                    _add(issues, seen, rel_d + "/",
                         "发布包 home/ 只允许 models 与白名单配置，禁止运行现场/缓存")
                continue
            if d in SKIP_ANY and d not in ("logs",):
                continue
            kept.append(d)
        dirs[:] = kept
        for name in files:
            rel = os.path.join(relcur, name).replace("\\", "/")
            if _is_sensitive_name(name):
                _add(issues, seen, rel, "发布包含敏感文件（连密文也不得随包）")
                continue
            parts = rel.split("/")
            if parts[0] == "home":
                if len(parts) == 2 and name not in PKG_HOME_ALLOW_FILES:
                    _add(issues, seen, rel,
                         "发布包 home/ 只允许 models 与白名单配置（禁止运行现场文件）")
                elif len(parts) >= 3:
                    _add(issues, seen, rel, "发布包 home/ 子目录不得含运行文件")
    _matrix_issues(target, require_matrix, issues, seen)
    return issues


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    parser = argparse.ArgumentParser(description="卷见发布前敏感产物检查")
    parser.add_argument("--profile", choices=("repo", "package"), default="repo")
    parser.add_argument("--target", default=ROOT)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    notes: list = []
    if args.profile == "repo":
        issues = check_repo(args.target, notes, require_matrix=True)
    else:
        issues = check_package(args.target, notes, require_matrix=True)
    if args.as_json:
        print(json.dumps({"profile": args.profile, "target": args.target,
                          "ok": not issues, "issues": issues, "notes": notes},
                         ensure_ascii=False, indent=2))
    else:
        for note in notes:
            print("[OK] %s — %s" % (note["path"], note["note"]))
        for issue in issues:
            print("[FAIL] %s — %s" % (issue["path"], issue["reason"]))
        print("release_check(%s): %s（%d 项问题）" % (
            args.profile, "通过" if not issues else "未通过", len(issues)))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
