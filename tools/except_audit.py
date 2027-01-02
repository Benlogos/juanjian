# -*- coding: utf-8 -*-
"""except Exception 审计与棘轮门禁（P3 健壮性 / 可观测）。

背景（路线图 P3，2026-12-31 工程债）：生产代码里有数百条 ``except Exception``，里面混着
"吞异常"：静默 pass、无日志的 return/continue。P3 的处置口径（docs/2026-12-31-engineering-debt-roadmap.md §4）：

- **边界兜底**：保留，但要**有注记**——handler 内有日志调用，或源码里有注释说明为什么可以吞；
- **真吞异常**：改窄成具体异常类型，或补日志；
- **预期失败**：注释豁免。

本工具做三件事：
1. 按上述口径给每条 ``except Exception`` 分类（``annotated_log`` / ``annotated_comment`` /
   ``unannotated_pass`` / ``unannotated_exit`` / ``unannotated_other``）；
2. ``--check``：**棘轮门禁**——未注记条数（总数 / 每文件）不得高于 ``tools/except_baseline.json``，
   也就是"新增未注记的 except Exception"会被 CI 拦下；清理之后用 ``--write-baseline`` 把基线调低（只降不升）；
3. 出清单：``--top`` / ``--json`` / ``--list --file F``，给后续逐批清理用。

统计范围与 ``tools/debt_report.py`` 一致：根目录模块 + ``ui_qt/`` + ``juanjian_app/`` + ``tools/``
（生产代码；``tests/`` 不计）。

用法（仓库根）::

    python tools/except_audit.py                    # 汇总 + Top 文件
    python tools/except_audit.py --top 20 --json
    python tools/except_audit.py --check            # 门禁（CI static job）
    python tools/except_audit.py --write-baseline   # 清理后下调基线
    python tools/except_audit.py --list --file ui_qt/ocr_review.py

退出码：``--check`` 不通过 1，其余 0（参数/IO 错误 2）。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_FILE = os.path.join(ROOT, "tools", "except_baseline.json")

SKIP_DIRS = {"env", "pii-env", "models", "blobs", "home", "output", "eval",
             "_backup", "_rt", "build", "dist", ".git", "licenses", "assets",
             "__pycache__"}
GROUPS = ("", "ui_qt", "juanjian_app", "tools")

# 判定"有日志"的调用名：现有代码里出现过的日志/状态写入方式
# （note_error：activity_log 公共上报口；append_log：log_files 统一日志 / gui/boot/oplog/shutdown）
LOG_ATTRS = {"_log", "log", "warning", "warn", "debug", "info", "error",
             "exception", "critical", "_write_status", "write_status", "print",
             "note_error", "append_log"}
LOG_NAME_HINTS = ("log", "print")


def _py_files(root: str, folder: str) -> list:
    base = os.path.join(root, folder) if folder else root
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS and not d.startswith("."))
        if not folder and dirpath != root:
            continue  # 根组只看仓库根目录的顶层模块
        for name in sorted(filenames):
            if name.endswith(".py"):
                out.append(os.path.join(dirpath, name))
    return out


def prod_files(root: str = ROOT) -> list:
    out = []
    for g in GROUPS:
        out.extend(_py_files(root, g))
    return sorted(out)


def _has_log(body) -> bool:
    for stmt in body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call):
                f = sub.func
                if isinstance(f, ast.Name) and f.id in LOG_ATTRS:
                    return True
                if isinstance(f, ast.Name) and any(h in f.id.lower() for h in LOG_NAME_HINTS):
                    return True
                if isinstance(f, ast.Attribute) and f.attr in LOG_ATTRS:
                    return True
    return False


def _body_kind(node) -> str:
    """handler 体的形状分类（首语句）。"""
    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
        return "pass"
    first = node.body[0]
    if isinstance(first, ast.Pass):
        return "pass"
    if isinstance(first, ast.Return):
        return "exit"
    if isinstance(first, (ast.Continue, ast.Break)):
        return "exit"
    if isinstance(first, ast.Raise):
        return "raise"
    return "other"


def scan(root: str = ROOT) -> list:
    """扫描全部生产文件的 except Exception / bare except → 记录列表。"""
    out = []
    for path in prod_files(root):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        lines = src.splitlines()
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            t = node.type
            is_exc = isinstance(t, ast.Name) and t.id == "Exception"
            is_bare = t is None
            if not (is_exc or is_bare):
                continue
            end = node.end_lineno or node.lineno
            span = lines[node.lineno - 1:end]
            has_comment = any("#" in ln for ln in span)
            has_log = _has_log(node.body)
            kind = _body_kind(node)
            if has_log:
                category = "annotated_log"
            elif has_comment:
                category = "annotated_comment"
            elif kind == "pass":
                category = "unannotated_pass"
            elif kind == "exit":
                category = "unannotated_exit"
            else:
                category = "unannotated_other"
            out.append({
                "file": rel, "line": node.lineno, "kind": "bare" if is_bare else "Exception",
                "category": category, "body": kind,
                "annotated": category.startswith("annotated_"),
            })
    return out


def summarize(items) -> dict:
    """→ 汇总字典（total / unannotated / 分类计数 / 每文件未注记）。"""
    cats = Counter(it["category"] for it in items)
    by_file = Counter(it["file"] for it in items if not it["annotated"])
    return {
        "total": len(items),
        "bare": sum(1 for it in items if it["kind"] == "bare"),
        "unannotated": sum(1 for it in items if not it["annotated"]),
        "categories": dict(sorted(cats.items())),
        "unannotated_by_file": dict(sorted(by_file.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def baseline_payload(summary: dict) -> dict:
    return {
        "schema": 1,
        "note": "P3 未注记 except Exception 的棘轮基线（只降不升）：清理后跑 "
                "tools/except_audit.py --write-baseline 下调；新增未注记会被 --check 拦下。",
        "total": summary["total"],
        "unannotated": summary["unannotated"],
        "unannotated_by_file": summary["unannotated_by_file"],
    }


def load_baseline(path: str = BASELINE_FILE) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def check(summary: dict, baseline: dict) -> list:
    """对照基线 → 违规描述列表（空 = 通过）。"""
    problems = []
    b_total = int(baseline.get("total", summary["total"]))
    b_un = int(baseline.get("unannotated", summary["unannotated"]))
    if summary["total"] > b_total:
        problems.append("except Exception 总数 %d 超过基线 %d（新增了；P3 口径只降不升）"
                        % (summary["total"], b_total))
    if summary["unannotated"] > b_un:
        problems.append("未注记 except Exception %d 超过基线 %d" % (summary["unannotated"], b_un))
    base_by = baseline.get("unannotated_by_file") or {}
    for f, n in summary["unannotated_by_file"].items():
        allowed = int(base_by.get(f, 0))
        if n > allowed:
            problems.append("%s: 未注记 %d > 基线 %d" % (f, n, allowed))
    return problems


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="except Exception 审计与棘轮门禁（P3）")
    ap.add_argument("--json", action="store_true", help="输出机器可读汇总")
    ap.add_argument("--top", type=int, default=15, help="按文件列出未注记最多的前 N 个")
    ap.add_argument("--check", action="store_true", help="棘轮门禁：对照 tools/except_baseline.json")
    ap.add_argument("--write-baseline", action="store_true", help="把当前计数写为基线（只应在下降后使用）")
    ap.add_argument("--list", action="store_true", help="逐条列出（配合 --file / --category）")
    ap.add_argument("--file", default="", help="--list 时过滤文件（子串匹配）")
    ap.add_argument("--category", default="", help="--list 时过滤分类")
    args = ap.parse_args(argv)

    items = scan()
    summary = summarize(items)

    if args.json:
        print(json.dumps({"summary": summary}, ensure_ascii=False, indent=1))
        return 0

    if args.list:
        for it in items:
            if args.file and args.file not in it["file"]:
                continue
            if args.category and it["category"] != args.category:
                continue
            print("%-42s %5d  %-20s %s" % (it["file"], it["line"], it["category"], it["body"]))
        return 0

    if args.write_baseline:
        payload = baseline_payload(summary)
        with open(BASELINE_FILE, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("[except_audit] 基线已写入 %s（total=%d unannotated=%d）"
              % (BASELINE_FILE, summary["total"], summary["unannotated"]))
        return 0

    if args.check:
        try:
            base = load_baseline()
        except (OSError, ValueError) as exc:
            sys.stderr.write("[except_audit] 读基线失败：%r\n" % (exc,))
            return 2
        problems = check(summary, base)
        if problems:
            print("[except_audit] 未通过：")
            for p in problems:
                print("  - " + p)
            print("  修法：给 except Exception 加日志或注释（边界兜底/预期失败），或改窄成具体异常。")
            return 1
        print("[except_audit] 通过：except Exception %d（基线 %d）；未注记 %d（基线 %d）"
              % (summary["total"], base.get("total", summary["total"]),
                 summary["unannotated"], base.get("unannotated", summary["unannotated"])))
        return 0

    cats = summary["categories"]
    print("[except_audit] 生产代码 except Exception %d 条（bare %d）" % (summary["total"], summary["bare"]))
    for k in ("annotated_log", "annotated_comment", "unannotated_pass",
              "unannotated_exit", "unannotated_other"):
        print("  %-20s %d" % (k, cats.get(k, 0)))
    print("  未注记合计 %d；已注记 %d" % (summary["unannotated"], summary["total"] - summary["unannotated"]))
    print("按文件（未注记 Top %d）：" % args.top)
    for f, n in list(summary["unannotated_by_file"].items())[:args.top]:
        print("  %4d  %s" % (n, f))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
