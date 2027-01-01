# -*- coding: utf-8 -*-
"""P2 ② 模块拆分第九刀（Batch 19）：ui_qt/main_window.py 拆三个混入类的契约测试。

锁四件事：
1. 三个混入类（shell / tools / desens）各自的方法名都能在 `MainWindow` 上取到，且
   `MainWindow.__mro__` 含这三个混入类（原 157 个方法一个不少）；
2. 混入模块不反向依赖 `ui_qt.main_window`（不得 import `ui_qt.main_window` / `.main_window`）；
3. `ui_qt/main_window.py` 自有顶层定义只剩 `MainWindow` + `run_app`（`MainWindow` 类体只
   含 7 个 __init__/状态方法）；常量与混入类经显式重导出仍在 `ui_qt.main_window` 上；
4. 方法数快照（shell 41 / tools 51 / desens 58 / 本体 7）——回流即失败。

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
    ("main_window_shell.py", "MainWindowShellMixin", 41),
    ("main_window_tools.py", "MainWindowToolsMixin", 51),
    ("main_window_desens.py", "MainWindowDesensMixin", 58),
)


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
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out.append(node.name)
    return out


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class MainWindowModulesTests(unittest.TestCase):
    def test_mixins_methods_all_on_mainwindow(self):
        import ui_qt.main_window as mw
        MainWindow = mw.MainWindow
        self.assertIs(getattr(mw, "MainWindowShellMixin"), mw.MainWindowShellMixin)
        for fname, cls_name, expected in _MIXINS:
            tree = _parse(fname)
            methods = _class_methods(tree, cls_name)
            self.assertEqual(len(methods), expected, cls_name)
            self.assertIn(getattr(mw, cls_name), MainWindow.__mro__, cls_name)
            for name in methods:
                self.assertTrue(hasattr(MainWindow, name), name)
        # 本体 7 个方法（含 __init__ + 状态方法）
        self.assertEqual(len(_class_methods(_parse("main_window.py"), "MainWindow")), 7)
        # 旧模块属性重导出仍在
        for name in ("VIEW_TITLES", "LEVEL_ITEMS", "TAG_COLORS"):
            self.assertTrue(hasattr(mw, name), name)

    def test_mixins_do_not_import_main_window(self):
        for fname, _cls, _n in _MIXINS:
            mods = _import_mods(_parse(fname))
            self.assertNotIn("ui_qt.main_window", mods, fname)
            self.assertNotIn(".main_window", mods, fname)

    def test_main_window_keeps_only_window_class_and_run_app(self):
        tree = _parse("main_window.py")
        self.assertEqual(_own_defs(tree), ["MainWindow", "run_app"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
