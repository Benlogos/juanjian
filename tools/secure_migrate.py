# -*- coding: utf-8 -*-
"""一键加密/清理历史明文敏感产物（B1-6）。

用法::

    python tools/secure_migrate.py [--root DIR ...] [--dry-run] [--json]
    python tools/secure_migrate.py --clean-caches [--days 7] [--all-cache]
    python tools/secure_migrate.py --purge-quickfind --root <案卷目录>

做的事：
  1) 在给定根目录（递归，跳过 env/pii-env/models/blobs/.git/__pycache__）里找已知敏感
     产物文件名（映射、校阅记录/报告、操作记录、workbench_state、quickfind_state、
     events.jsonl，以及 DeTars 候选/断点 *.detars.json / *.progress / *.part.jsonl 等），
     把仍是明文的文件**原地转为 DPAPI 密文**并校验解密往返一致；
     已是密文的跳过。
  2) --clean-caches：清理 校阅/速查 的页面缓存（默认只清 7 天前的；--all-cache 全清）。
  3) --purge-quickfind：清理速查索引/文本稿/页面缓存（SQLite 索引无法逐文件 DPAPI
     加密；它是原文敏感级、只落案卷目录，提供显式清理入口；删后重开卷宗会重建）。

输出只含路径/数量，不输出文件内容。退出码 0 表示无错误。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import page_cache  # noqa: E402
import paths  # noqa: E402
import secure_store  # noqa: E402

SENSITIVE_NAMES = {
    "案件级实体映射.json", "案件级敏感映射.json",
    "OCR校阅记录.json", "OCR校阅报告.json", "校阅收藏页签.json",
    "操作记录.jsonl", "workbench_state.json", "quickfind_state.json", "events.jsonl",
}
SKIP_DIRS = {"env", "pii-env", "models", "blobs", ".git", "__pycache__",
             ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _is_sensitive_name(name: str) -> bool:
    if name in SENSITIVE_NAMES:
        return True
    return (name.endswith(".detars.json") or name.endswith(".detars.json.progress")
            or name.endswith(".part.jsonl"))


def _iter_targets(root: str):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        return
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if _is_sensitive_name(name):
                yield os.path.join(cur, name)


def _migrate_part_file(path: str, rel: str, dry_run: bool, res: dict) -> None:
    """DeTars 中间结果 `.part.jsonl`：逐行加密（与 detars_cli 的追加格式一致）。"""
    import base64
    import detars_bridge
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8")
    except OSError as exc:
        res["errors"] += 1
        res["error_details"].append({"path": rel, "error": str(exc)})
        return
    except UnicodeDecodeError:
        res["errors"] += 1
        res["error_details"].append({"path": rel, "error": "非 UTF-8 文本，未处理"})
        return
    prefix = detars_bridge.PART_LINE_PREFIX
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines or all(ln.startswith(prefix) for ln in lines):
        res["already"] += 1
        return
    if dry_run:
        res["encrypted"] += 1
        res["details"].append({"path": rel, "action": "would_encrypt"})
        return
    try:
        import fsutil
        with fsutil.FileLock(path, timeout=10.0):
            with open(path, "rb") as fh:
                raw_now = fh.read()
            cur_lines = [ln for ln in raw_now.decode("utf-8").splitlines() if ln.strip()]
            out_lines = []
            changed = False
            for ln in cur_lines:
                if ln.startswith(prefix):
                    out_lines.append(ln)
                    continue
                json.loads(ln)          # 非法明文行不碰，直接报错
                blob = secure_store.protect_bytes(ln.encode("utf-8"))
                enc = prefix + base64.b64encode(blob).decode("ascii")
                back = secure_store.unprotect_bytes(base64.b64decode(enc[len(prefix):]))
                if back.decode("utf-8") != ln:
                    raise RuntimeError("加密后解密校验不一致")
                out_lines.append(enc)
                changed = True
            if not changed:
                res["already"] += 1
                return
            fsutil.atomic_write_text(path, "\n".join(out_lines) + "\n",
                                     encoding="utf-8", newline="")
        res["encrypted"] += 1
        res["details"].append({"path": rel, "action": "encrypted"})
    except (OSError, ValueError) as exc:  # 兜底：异常降级，继续后续流程
        res["errors"] += 1
        res["error_details"].append({"path": rel, "error": str(exc)})


def migrate_plaintext(root_dirs, dry_run: bool = False) -> dict:
    """把根目录下已知敏感产物里的明文文件原地转为 DPAPI 密文。"""
    res = {"scanned": 0, "encrypted": 0, "already": 0, "errors": 0,
           "details": [], "error_details": []}
    seen = set()
    for root in root_dirs or []:
        for path in _iter_targets(root):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen:
                continue
            seen.add(key)
            res["scanned"] += 1
            rel = os.path.relpath(path, ROOT) if key.startswith(
                os.path.normcase(ROOT) + os.sep) else path
            if path.endswith(".part.jsonl"):
                _migrate_part_file(path, rel, dry_run, res)
                continue
            try:
                with open(path, "rb") as fh:
                    raw = fh.read()
            except OSError as exc:
                res["errors"] += 1
                res["error_details"].append({"path": rel, "error": str(exc)})
                continue
            if secure_store.is_encrypted_bytes(raw):
                res["already"] += 1
                continue
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                res["errors"] += 1
                res["error_details"].append({"path": rel, "error": "非 UTF-8 文本，未处理"})
                continue
            if dry_run:
                res["encrypted"] += 1
                res["details"].append({"path": rel, "action": "would_encrypt"})
                continue
            try:
                import fsutil
                # 读改写必须在同一把跨进程锁里：别的窗口可能刚保存过（已转密文或
                # 换了新内容），不在锁里重读会把它覆盖回旧值（第二轮审查 P3-5）。
                # 注意不能直接调 secure_store.write_text —— 它内部也拿同一把
                # FileLock(path)，嵌套会等锁超时。
                with fsutil.FileLock(path, timeout=10.0):
                    with open(path, "rb") as fh:
                        raw_now = fh.read()
                    if secure_store.is_encrypted_bytes(raw_now):
                        res["already"] += 1
                        continue
                    try:
                        text_now = raw_now.decode("utf-8")
                    except UnicodeDecodeError:
                        res["errors"] += 1
                        res["error_details"].append(
                            {"path": rel, "error": "非 UTF-8 文本，未处理"})
                        continue
                    fsutil.atomic_write_text(path, secure_store.wrap_text(text_now),
                                             encoding="utf-8", newline="")
                    back = secure_store.read_text(path, None)
                    if back != text_now:
                        raise RuntimeError("加密后解密校验不一致")
                res["encrypted"] += 1
                res["details"].append({"path": rel, "action": "encrypted"})
            except (OSError, ImportError) as exc:  # 兜底：异常降级，继续后续流程
                res["errors"] += 1
                res["error_details"].append({"path": rel, "error": str(exc)})
    return res


def clean_caches(root_dirs, days: int = 7, delete_all: bool = False) -> dict:
    dirs = page_cache.find_cache_dirs(list(root_dirs or []))
    res = page_cache.clean(dirs, days=days, delete_all=delete_all)
    res["target_dirs"] = len(dirs)
    return res


def purge_quickfind(root_dirs) -> dict:
    """清理速查索引/文本稿/页面缓存（不可逆，重开卷宗会重建索引）。

    只读卷宗（光盘/U 盘/归档盘）的速查数据在本机回退目录
    ``<home>/cache/quickfind/<hash>/``，也要一并清掉（第二轮审查 P2-2）。
    """
    import shutil
    import page_cache
    removed_files = 0
    freed = 0
    targets = []
    for root in root_dirs or []:
        root_abs = os.path.abspath(root)
        candidates = [os.path.join(root_abs, "速查")]
        try:
            candidates.append(page_cache.fallback_cache_dir(root_abs))
        except Exception:  # 兜底：非关键失败忽略
            pass
        for qf_dir in candidates:
            if not os.path.isdir(qf_dir) or qf_dir in targets:
                continue
            for cur, _dirs, files in os.walk(qf_dir):
                for name in files:
                    path = os.path.join(cur, name)
                    try:
                        freed += os.path.getsize(path)
                    except OSError:
                        pass
                    try:
                        os.remove(path)
                        removed_files += 1
                    except OSError:
                        pass
            for name in os.listdir(qf_dir):
                sub = os.path.join(qf_dir, name)
                if os.path.isdir(sub):
                    shutil.rmtree(sub, ignore_errors=True)
            targets.append(qf_dir)
    return {"dirs": len(targets), "removed_files": removed_files, "freed": freed}


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="卷见：一键加密/清理历史明文敏感产物")
    ap.add_argument("--root", action="append", default=[],
                    help="扫描根目录（可多次；缺省为程序根目录 + home 数据目录）")
    ap.add_argument("--dry-run", action="store_true", help="只列出将加密的文件，不改动")
    ap.add_argument("--clean-caches", action="store_true", help="清理页面缓存")
    ap.add_argument("--days", type=int, default=page_cache.DEFAULT_DAYS,
                    help="只清理多少天前的缓存（默认 %d）" % page_cache.DEFAULT_DAYS)
    ap.add_argument("--all-cache", action="store_true", help="忽略天数，清理全部页面缓存")
    ap.add_argument("--purge-quickfind", action="store_true",
                    help="清理速查索引/文本稿/页面缓存（需配合 --root 指定案卷目录）")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)

    roots = list(args.root or [])
    if not roots:
        roots = [ROOT, paths.home_dir()]
    out = {}
    if args.purge_quickfind:
        targets = [r for r in roots if r not in (ROOT, paths.home_dir())] or roots
        out["quickfind"] = purge_quickfind(targets)
    elif args.clean_caches:
        out["caches"] = clean_caches(roots, days=args.days, delete_all=args.all_cache)
    else:
        out["migrate"] = migrate_plaintext(roots, dry_run=args.dry_run)
    if args.as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        if "migrate" in out:
            m = out["migrate"]
            print("敏感产物扫描 %d 个：明文转密文 %d，已密文跳过 %d，错误 %d"
                  % (m["scanned"], m["encrypted"], m["already"], m["errors"]))
            for item in m["details"]:
                print("  [%s] %s" % (item["action"], item["path"]))
            for item in m["error_details"]:
                print("  [error] %s — %s" % (item["path"], item["error"]))
        elif "caches" in out:
            c = out["caches"]
            print("页面缓存清理：%d 个目录，删除 %d 个文件（%s），保留 %d 个"
                  % (c.get("target_dirs", 0), c["removed"],
                     page_cache.human_size(c["freed"]), c["kept"]))
        else:
            q = out["quickfind"]
            print("速查清理：%d 个目录，删除 %d 个文件（%s）"
                  % (q["dirs"], q["removed_files"], page_cache.human_size(q["freed"])))
    errs = out.get("migrate", {}).get("errors", 0)
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
