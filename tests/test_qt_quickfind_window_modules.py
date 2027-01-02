# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第十刀（Batch 20）：ui_qt/quickfind.py 拆四个混入类的契约测试。

锁四件事：
1. 四个混入类（shell / library / search / reading）各自的方法名都能在 `QuickFindWindow`
   上取到，且 `QuickFindWindow.__mro__` 含这四个混入类（原 117 个方法一个不少）；
2. 混入模块不反向依赖 `ui_qt.quickfind`（不得 import `ui_qt.quickfind` / `.quickfind`），
   且 import 白名单固定（stdlib / PIL / PySide6 / 核心引擎 quickfind / 本包已有原子模块）；
3. `ui_qt/quickfind.py` 自有顶层定义只剩 `QuickFindWindow` + CLI 三函数，`QuickFindWindow`
   类体只含 `__init__`（1 个方法）；混入类经显式重导出仍在 `ui_qt.quickfind` 上（同一对象）；
4. 方法数快照（shell 29 / library 30 / search 23 / reading 34 / 本体 1）——回流即失败。

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt）。
"""
import ast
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

_MIXINS = (
    ("quickfind_window_shell.py", "QuickFindWindowShellMixin", 29),
    ("quickfind_window_library.py", "QuickFindWindowLibraryMixin", 30),
    ("quickfind_window_search.py", "QuickFindWindowSearchMixin", 23),
    ("quickfind_window_reading.py", "QuickFindWindowReadingMixin", 34),
)

_ALLOWED = {
    "quickfind_window_shell.py": [
        ".", ".quickfind_util", ".quickfind_view", ".widgets", "PySide6", "__future__",
        "log_files", "os", "quickfind", "secure_store", "typing",
    ],
    "quickfind_window_library.py": [
        ".", ".quickfind_util", ".widgets", "PySide6", "__future__", "os", "page_cache",
        "queue", "quickfind", "threading", "time", "typing",
    ],
    "quickfind_window_search.py": [
        ".", ".quickfind_util", ".quickfind_view", ".widgets", "PySide6", "__future__",
        "quickfind", "typing",
    ],
    "quickfind_window_reading.py": [
        ".", ".quickfind_compare", ".quickfind_util", ".quickfind_view", ".widgets", "PIL",
        "PySide6", "__future__", "fsutil", "log_files", "ocr_layout", "os", "quickfind",
        "typing",
    ],
}


def _parse(fname):
    path = os.path.join(ROOT, "ui_qt", fname)
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), filename=path)


def _import_mods(tree):
    mods = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.append("." * node.level + (node.module or ""))
    return mods


def _class_methods(tree, cls_name):
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            return [m.name for m in node.body if isinstance(m, ast.FunctionDef)]
    return []


def _own_defs(tree):
    return [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))]


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QuickFindWindowModulesTests(unittest.TestCase):
    def test_mixins_methods_all_on_quickfindwindow(self):
        import ui_qt.quickfind as qf
        QuickFindWindow = qf.QuickFindWindow
        total = 0
        for fname, cls_name, expected in _MIXINS:
            methods = _class_methods(_parse(fname), cls_name)
            self.assertEqual(len(methods), expected, cls_name)
            total += len(methods)
            mixin = getattr(qf, cls_name)
            self.assertIn(mixin, QuickFindWindow.__mro__, cls_name)
            self.assertIs(mixin, getattr(__import__("ui_qt." + fname[:-3], fromlist=[cls_name]),
                                         cls_name), cls_name)
            for name in methods:
                self.assertTrue(hasattr(QuickFindWindow, name), name)
        # 本体 1 个方法（__init__）+ 四个混入 = 117
        own = _class_methods(_parse("quickfind.py"), "QuickFindWindow")
        self.assertEqual(own, ["__init__"])
        self.assertEqual(total + len(own), 117)

    def test_mixins_import_whitelist_and_no_quickfind_window_import(self):
        for fname, _cls, _n in _MIXINS:
            mods = _import_mods(_parse(fname))
            self.assertNotIn("ui_qt.quickfind", mods, fname)
            self.assertNotIn(".quickfind", mods, fname)
            self.assertEqual(sorted(set(mods)), sorted(_ALLOWED[fname]), fname)

    def test_quickfind_keeps_only_window_class_and_cli(self):
        self.assertEqual(sorted(_own_defs(_parse("quickfind.py"))),
                         ["QuickFindWindow", "build_parser", "main", "run_app"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
