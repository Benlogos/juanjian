# -*- coding: utf-8 -*-
"""静态门禁（B2-2）：语法编译 + 顶层/函数内未使用 import 检查（不依赖第三方包）。

第二轮审查补强：
- 以前「任意字符串常量」都算引用了这个名字 —— `import json` 旁边写个字符串
  "json" 就能骗过门禁。现在只有真正说明「用到了」的字符串才计入：``__all__``
  里的条目、注解里的前向引用（`'Foo'`）。
- 以前只看模块顶层 import；现在函数体内（含 if/try 块，不钻嵌套 def）的局部
  import 也查。
- 行尾带 ``# noqa`` 的行照旧跳过（与 ruff 习惯一致）。

用法：
    python tools/static_checks.py [--json]

检查范围：仓库内的 .py（跳过 env/pii-env/models/blobs/home/output/eval/_backup/_rt/__pycache__）。
退出码：0 通过；1 发现问题。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"env", "pii-env", "models", "blobs", "home", "output", "eval",
             "_backup", "_rt", "__pycache__", ".git", ".venv", "build", "dist"}
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def iter_py(root: str):
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(cur, name)


def _bindings_in(nodes):
    """给定语句列表里的直接 import 绑定 -> {bound: (lineno, 说明)}。"""
    out = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                out[bound] = (node.lineno, "import " + alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                out[bound] = (node.lineno, "from %s import %s" % (node.module, alias.name))
    return out


def _top_bindings(tree):
    """模块顶层 import 绑定名 -> (行号, 说明)。

    含顶层 ``if TYPE_CHECKING:`` 块里的导入（以前整块跳过会漏查未使用导入）。
    """
    out = _bindings_in(tree.body)
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        is_tc = ((isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
                 or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"))
        if is_tc:
            out.update(_bindings_in(node.body))
    return out


def _annotation_names(node):
    """注解子树里的字符串前向引用（未启用 future annotations 时的 'Type' 写法）。"""
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            out.update(_NAME_RE.findall(sub.value))
    return out


def _used_names(tree):
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            # 属性访问链里的根名字（如 import a.b 后用 a.b.c）
            cur = node
            while isinstance(cur, ast.Attribute):
                cur = cur.value
            if isinstance(cur, ast.Name):
                used.add(cur.id)
    for node in ast.walk(tree):
        # 注解里的字符串前向引用
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                if a.annotation is not None:
                    used |= _annotation_names(a.annotation)
            for a in (args.vararg, args.kwarg):
                if a is not None and a.annotation is not None:
                    used |= _annotation_names(a.annotation)
            if node.returns is not None:
                used |= _annotation_names(node.returns)
        elif isinstance(node, ast.AnnAssign) and node.annotation is not None:
            used |= _annotation_names(node.annotation)
        # __all__ 里点名的符号算「对外导出」，不算未使用
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        used.add(sub.value)
    return used


def _local_imports(func_node):
    """函数体内（含 if/try/for 块，不钻嵌套 def/class）的直接 import 绑定。"""
    out = {}
    stack = list(getattr(func_node, "body", None) or [])
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(cur, (ast.Import, ast.ImportFrom)):
            out.update(_bindings_in([cur]))
            continue
        for child in ast.iter_child_nodes(cur):
            stack.append(child)
    return out


def _has_noqa(lines, lineno: int) -> bool:
    try:
        return "noqa" in lines[lineno - 1].lower()
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def check_file(path: str):
    issues = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src, filename=path)
        compile(tree, path, "exec")
    except SyntaxError as exc:
        issues.append({"file": path, "line": getattr(exc, "lineno", 0),
                       "rule": "syntax", "detail": str(exc)})
        return issues
    lines = src.splitlines()
    try:
        rel = os.path.relpath(path, ROOT)
    except ValueError:          # 不同盘符/挂载点（测试临时目录）→ 用原路径
        rel = path

    def _add(lineno, desc, name):
        if name.startswith("_") or _has_noqa(lines, lineno):
            return
        issues.append({"file": rel, "line": lineno, "rule": "unused-import",
                       "detail": "%s (`%s`)" % (desc, name)})

    used = _used_names(tree)
    for name, (lineno, desc) in _top_bindings(tree).items():
        if name not in used:
            _add(lineno, desc, name)

    # 函数体内的局部 import：看这个名字在该函数（含嵌套）里有没有被用到
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local = _local_imports(node)
        if not local:
            continue
        names = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                names.add(sub.id)
            elif isinstance(sub, ast.Attribute):
                cur = sub
                while isinstance(cur, ast.Attribute):
                    cur = cur.value
                if isinstance(cur, ast.Name):
                    names.add(cur.id)
        for name, (lineno, desc) in local.items():
            if name not in names:
                _add(lineno, desc, name)
    return issues


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="卷见静态门禁")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    files = sorted(iter_py(ROOT))
    issues = []
    for path in files:
        issues.extend(check_file(path))
    for item in issues:
        if "file" in item and not os.path.isabs(item["file"]):
            if item["file"].startswith("."):
                item["file"] = os.path.relpath(item["file"], ".")
    if args.as_json:
        print(json.dumps({"files": len(files), "issues": issues}, ensure_ascii=False, indent=2))
    else:
        for item in issues:
            print("[FAIL] %s:%s  %s  %s" % (item["file"], item["line"], item["rule"], item["detail"]))
        print("static_checks: 扫描 %d 个 .py，%s（%d 项问题）" % (
            len(files), "通过" if not issues else "未通过", len(issues)))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
