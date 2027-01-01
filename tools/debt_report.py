# -*- coding: utf-8 -*-
"""工程债仪表（静态指标快照，零第三方依赖、只读）。

用法（仓库根）::

    python tools/debt_report.py             # 文本表
    python tools/debt_report.py --json      # 机器可读
    python tools/debt_report.py --top 15 --func-threshold 120

口径与 ``docs/2026-12-31-engineering-debt-roadmap.md`` §1 一致：
- 规模：根目录模块 / ui_qt / juanjian_app / tools / tests 的文件数与行数；
- 大文件 / 大函数（AST 行跨度）/ 大类（方法数）；
- 异常：生产代码 ``except Exception`` 与 bare except 计数（按文件 Top N）；
- 标记：注释开头的 TODO/FIXME/HACK/XXX、type: ignore、# noqa；
- mypy 覆盖：pyproject ``[tool.mypy].files`` 的模块数；
- 测试函数数：``tests/`` 下 ``def test_`` 计数（静态，不跑测试）。

只做统计不改仓库；覆盖率需跑测试，由 CI（P0 接入）产出，不在本工具内跑。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"env", "pii-env", "models", "blobs", "home", "output", "eval",
             "_backup", "_rt", "build", "dist", ".git", "licenses", "assets",
             "__pycache__"}
GROUP_LABELS = {"core_root": "根目录模块", "ui_qt": "ui_qt", "juanjian_app": "juanjian_app",
                "tools": "tools", "tests": "tests"}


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


def _rel(root: str, path: str) -> str:
    return os.path.relpath(path, root).replace(os.sep, "/")


def collect(root: str = ROOT, top: int = 10, func_threshold: int = 100) -> dict:
    """扫描仓库并返回指标字典（不做 I/O 之外的事情）。"""
    groups = {
        "core_root": _py_files(root, ""),
        "ui_qt": _py_files(root, "ui_qt"),
        "juanjian_app": _py_files(root, "juanjian_app"),
        "tools": _py_files(root, "tools"),
        "tests": _py_files(root, "tests"),
    }
    prod_files = groups["core_root"] + groups["ui_qt"] + groups["juanjian_app"] + groups["tools"]

    file_loc = {}
    for path in prod_files + groups["tests"]:
        with open(path, encoding="utf-8", errors="replace") as fh:
            file_loc[path] = fh.read().count("\n")

    group_stats = {}
    for key, files in groups.items():
        group_stats[key] = {"files": len(files), "loc": sum(file_loc[p] for p in files)}

    largest_files = sorted(
        ({"loc": file_loc[p], "path": _rel(root, p)} for p in prod_files),
        key=lambda x: (-x["loc"], x["path"]),
    )

    funcs = []
    classes = []
    exc_counts = {}
    total_exc = total_bare = 0
    marks = {"todo": 0, "type_ignore": 0, "noqa": 0}
    test_funcs = 0
    for path in prod_files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        rel = _rel(root, path)
        n_exc = len(re.findall(r"except\s+Exception", src))
        n_bare = len(re.findall(r"except\s*:", src))
        if n_exc or n_bare:
            exc_counts[rel] = {"except_exception": n_exc, "bare": n_bare}
        total_exc += n_exc
        total_bare += n_bare
        marks["todo"] += len(re.findall(r"#\s*(?:TODO|FIXME|HACK|XXX)\b", src))
        marks["type_ignore"] += len(re.findall(r"type:\s*ignore", src))
        marks["noqa"] += len(re.findall(r"#\s*noqa", src))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = (node.end_lineno or node.lineno) - node.lineno + 1
                if span >= func_threshold:
                    funcs.append({"lines": span, "path": rel, "name": node.name,
                                  "lineno": node.lineno})
            elif isinstance(node, ast.ClassDef):
                n_methods = sum(1 for x in node.body
                                if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)))
                span = (node.end_lineno or node.lineno) - node.lineno + 1
                classes.append({"lines": span, "methods": n_methods,
                                "path": rel, "name": node.name})

    for path in groups["tests"]:
        with open(path, encoding="utf-8", errors="replace") as fh:
            test_funcs += len(re.findall(r"^\s*def test_", fh.read(), re.M))

    funcs.sort(key=lambda x: (-x["lines"], x["path"], x["name"]))
    classes.sort(key=lambda x: (-x["lines"], x["path"], x["name"]))
    exc_rank = sorted(exc_counts.items(), key=lambda kv: (-kv[1]["except_exception"], kv[0]))

    mypy_files = []
    try:
        with open(os.path.join(root, "pyproject.toml"), "rb") as fh:
            cfg = tomllib.load(fh)
        mypy_files = list((cfg.get("tool", {}).get("mypy", {}) or {}).get("files", []) or [])
    except (OSError, tomllib.TOMLDecodeError):
        pass

    return {
        "groups": group_stats,
        "largest_files": largest_files[:top],
        "large_functions": funcs[:top],
        "large_functions_count": len(funcs),
        "large_functions_200": sum(1 for f in funcs if f["lines"] >= 200),
        "func_threshold": func_threshold,
        "largest_classes": classes[:top],
        "except_exception_total": total_exc,
        "bare_except_total": total_bare,
        "except_by_file": [{"path": k, "except_exception": v["except_exception"],
                            "bare": v["bare"]} for k, v in exc_rank[:top]],
        "marks": marks,
        "test_functions": test_funcs,
        "mypy_files": mypy_files,
    }


def render_text(d: dict) -> str:
    """人类可读文本表。"""
    lines = ["== 卷见工程债仪表（静态指标快照） ==", ""]
    g = d["groups"]
    prod_files = g["core_root"]["files"] + g["ui_qt"]["files"] + g["juanjian_app"]["files"] + g["tools"]["files"]
    prod_loc = g["core_root"]["loc"] + g["ui_qt"]["loc"] + g["juanjian_app"]["loc"] + g["tools"]["loc"]
    lines.append("[规模] 生产代码 %d 文件 %d 行；测试 %d 文件 %d 行（测试函数 %d）"
                 % (prod_files, prod_loc, g["tests"]["files"], g["tests"]["loc"], d["test_functions"]))
    for key in ("core_root", "ui_qt", "juanjian_app", "tools", "tests"):
        lines.append("  %-12s %3d 文件 %7d 行" % (GROUP_LABELS[key], g[key]["files"], g[key]["loc"]))

    lines.append("")
    lines.append("[大文件 Top %d]" % len(d["largest_files"]))
    for f in d["largest_files"]:
        lines.append("  %5d  %s" % (f["loc"], f["path"]))

    lines.append("")
    lines.append("[大函数 >=%d 行 Top %d]（共 %d 个；>=200 行 %d 个）"
                 % (d["func_threshold"], len(d["large_functions"]),
                    d["large_functions_count"], d["large_functions_200"]))
    for f in d["large_functions"]:
        lines.append("  %4d  %s:%s (L%d)" % (f["lines"], f["path"], f["name"], f["lineno"]))

    lines.append("")
    lines.append("[大类（方法数）Top %d]" % len(d["largest_classes"]))
    for c in d["largest_classes"]:
        lines.append("  %4d 行 %3d 方法  %s:%s" % (c["lines"], c["methods"], c["path"], c["name"]))

    lines.append("")
    lines.append("[异常处理] 生产代码 except Exception=%d，bare except=%d"
                 % (d["except_exception_total"], d["bare_except_total"]))
    for e in d["except_by_file"]:
        lines.append("  %3d  %s" % (e["except_exception"], e["path"]))

    m = d["marks"]
    lines.append("")
    lines.append("[标记] TODO/FIXME/HACK/XXX=%d  type: ignore=%d  # noqa=%d"
                 % (m["todo"], m["type_ignore"], m["noqa"]))

    lines.append("")
    lines.append("[mypy 覆盖] %d 个模块：%s"
                 % (len(d["mypy_files"]), ", ".join(d["mypy_files"]) or "（无）"))
    return "\n".join(lines)


def main(argv=None) -> int:
    # Windows 英文 locale / CI（cp1252 stdout）直接 print 中文表头会 UnicodeEncodeError；
    # 与 tools/test_runner.py 同一做法：先尝试把 stdout 切到 UTF-8（失败不拦）。
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="卷见工程债仪表（只读静态指标）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--top", type=int, default=10, help="榜单条数（默认 10）")
    parser.add_argument("--func-threshold", type=int, default=100, help="大函数行数阈值（默认 100）")
    parser.add_argument("--root", default=ROOT, help="仓库根（默认脚本所在仓库）")
    args = parser.parse_args(argv)
    data = collect(args.root, top=args.top, func_threshold=args.func_threshold)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render_text(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
