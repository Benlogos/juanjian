# -*- coding: utf-8 -*-
"""Qt 测试公共清理：防止顶层 widget 跨测试累积。

为什么需要：``QApplication.setStyleSheet`` 的成本与存活 widget 数**超线性**相关
（实测 18 个 0.002s / 4,433 个 3.66s / 31,010 个 48.7s；三次调用合计），单进程
``unittest discover`` 下 Qt 测试创建的 MainWindow/面板若不释放会一路累积到 3 万+，
把测试拖到 581s（详见 docs/2027-01-02-ci-test-runtime-optimization.md）。

用法（测试类 setUp/tearDown 各一行，tearDown 放在已有清理逻辑之后）::

    from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()

    def tearDown(self):
        ...
        cleanup_new_widgets(self._qt_snapshot)

``snapshot_widgets()`` 记录进入时存活的 QWidget（按底层 C++ 指针去重，避免 PySide6
wrapper 回收后 id 复用），``cleanup_new_widgets`` 把新增的 widget 全部 deleteLater
并立刻处理 DeferredDelete。未装 PySide6 时两个函数都是安全的空操作。
"""
from __future__ import annotations

try:
    from PySide6 import QtCore, QtWidgets
except Exception:  # pragma: no cover - 未装 PySide6（CI static job）
    QtCore = None
    QtWidgets = None


def _pyside():
    """延迟取 PySide6（模块导入期尚未装/尚未 import 时不炸）。"""
    global QtCore, QtWidgets
    if QtWidgets is None:
        try:
            from PySide6 import QtCore as _qc, QtWidgets as _qw
            QtCore, QtWidgets = _qc, _qw
        except Exception:
            return None, None
    return QtCore, QtWidgets


def _cpp_key(w):
    """同一个 QWidget 的稳定标识：底层 C++ 指针（无 shiboken 时退回 id）。"""
    try:
        import shiboken6
        return int(shiboken6.getCppPointer(w)[0])
    except Exception:
        return id(w)


def snapshot_widgets():
    """当前进程里已存在的 QWidget 标识集合（无 QApplication 时返回空集合）。"""
    _qc, qw = _pyside()
    if qw is None:
        return frozenset()
    app = qw.QApplication.instance()
    if app is None:
        return frozenset()
    return frozenset(_cpp_key(w) for w in app.allWidgets())


def cleanup_new_widgets(before):
    """销毁快照之后新增的 widget；返回销毁个数。"""
    qc, qw = _pyside()
    if qw is None:
        return 0
    app = qw.QApplication.instance()
    if app is None:
        return 0
    new = [w for w in app.allWidgets() if _cpp_key(w) not in before and w.isWindow()]
    for w in new:
        try:
            w.deleteLater()
        except Exception:
            pass
    if qc is not None:
        qc.QCoreApplication.sendPostedEvents(None, qc.QEvent.DeferredDelete)
    return len(new)
