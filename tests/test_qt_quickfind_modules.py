# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第八刀（Batch 18）：ui_qt/quickfind 拆 3 个原子模块的契约测试。

锁三件事：
1. `ui_qt.quickfind` 仍暴露全部旧名字，且与三个原子模块（`quickfind_util` /
   `quickfind_view` / `quickfind_compare`）里的是同一对象（既有调用方无感）；
2. 原子模块不反向依赖 `ui_qt.quickfind`：import 白名单固定（stdlib / PIL / PySide6 /
   核心引擎 quickfind / 本包内已有模块）；
3. `quickfind.py` 只保留 QuickFindWindow + CLI 入口（自有定义 4 个：QuickFindWindow、
   build_parser、run_app、main）。

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt）。
"""
import ast
import importlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except Exception:
    HAS_QT = False

_ALLOWED = {
    "quickfind_util.py": [
        "__future__", "PIL", "PySide6", "activity_log", "os", "paths",
        "quickfind", "re", "typing", ".tool_window_base",
    ],
    "quickfind_view.py": [
        "__future__", "PIL", "PySide6", "quickfind", "typing", ".",
        ".quickfind_util",
    ],
    "quickfind_compare.py": [
        "__future__", "PySide6", "typing", ".", ".quickfind_util",
        ".quickfind_view", ".widgets",
    ],
}


def _own_names(path):
    """模块里自己定义的顶层名字（函数 / 类 / 赋值，含元组拆包与注解赋值）。"""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out.append(node.name)
        elif isinstance(node, ast.Assign):
            for tg in node.targets:
                if isinstance(tg, ast.Name):
                    out.append(tg.id)
                elif isinstance(tg, ast.Tuple):
                    out.extend(e.id for e in tg.elts if isinstance(e, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.append(node.target.id)
    return sorted(set(out))


def _imports(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    mods = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.append("." * node.level + (node.module or ""))
    return mods


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QuickFindSplitModulesTests(unittest.TestCase):
    def test_core_reexports_atomic_module_names(self):
        import ui_qt.quickfind as qf
        counts = {}
        for fname in ("quickfind_util.py", "quickfind_view.py", "quickfind_compare.py"):
            mod = importlib.import_module("ui_qt." + fname[:-3])
            names = _own_names(os.path.join(ROOT, "ui_qt", fname))
            counts[fname] = len(names)
            for name in names:
                self.assertTrue(hasattr(qf, name), name)
                self.assertIs(getattr(qf, name), getattr(mod, name), name)
        self.assertGreaterEqual(counts["quickfind_util.py"], 30)
        self.assertEqual(counts["quickfind_view.py"], 6)
        self.assertEqual(counts["quickfind_compare.py"], 1)

    def test_atomic_modules_import_only_allowed(self):
        for fname, allowed in _ALLOWED.items():
            got = sorted(set(_imports(os.path.join(ROOT, "ui_qt", fname))))
            self.assertEqual(got, sorted(allowed), fname)

    def test_quickfind_keeps_only_window_and_cli(self):
        names = _own_names(os.path.join(ROOT, "ui_qt", "quickfind.py"))
        self.assertEqual(names, ["QuickFindWindow", "build_parser", "main", "run_app"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
