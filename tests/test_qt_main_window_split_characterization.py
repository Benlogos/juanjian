# -*- coding: utf-8 -*-
"""ui_qt/main_window.py 拆分特征测试（P2 拆模块前锁行为）。

在拆分前（MainWindow 还是一个 157 方法的单类时）构建真实 MainWindow（不跑引擎、不写真实
状态），把 `centralWidget` 控件树 + 窗口属性序列化成快照：

- `tree`：centralWidget 起的完整控件/布局树（类名 / objectName / 动态属性 / 文案 /
  对齐 / 尺寸约束 / 显隐 / QSplitter / QScrollArea / 布局边距·间距·items·spacer）；
- `attrs`：窗口标题 / 最小尺寸 / 尺寸 / 当前视图 / 导航栈；
- `views`：依次 `show_view("parse" | "desens" | "history" | "home")` 后的
  `_view_key` / `_nav_pos` / `_nav_history` 与状态栏文案（验证导航仍工作）。

拆完（方法搬进 main_window_shell / _tools / _desens 三个混入类）该快照必须逐字相等。
若有意改界面/行为，须同步更新 `tests/fixtures/main_window_split_snapshot.json` 并在报告里说明。

用法（生成夹具，拆分前跑一次）::

    python tests/test_qt_main_window_split_characterization.py --write

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt）。
"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "main_window_split_snapshot.json")


def _enum_name(value):
    return getattr(value, "name", str(value))


def _plugin_default_max():
    return 16777215  # QWIDGETSIZE_MAX


def _dyn_props(widget):
    out = {}
    for raw in widget.dynamicPropertyNames():
        key = bytes(raw).decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        out[key] = widget.property(key)
    return out


def _serialize_layout(layout_):
    margins = layout_.contentsMargins()
    info = {
        "cls": type(layout_).__name__,
        "margins": [margins.left(), margins.top(), margins.right(), margins.bottom()],
        "spacing": layout_.spacing(),
        "items": [],
    }
    for i in range(layout_.count()):
        item = layout_.itemAt(i)
        w = item.widget()
        if w is not None:
            info["items"].append(_serialize_widget(w))
            continue
        sub = item.layout()
        if sub is not None:
            info["items"].append(_serialize_layout(sub))
            continue
        hint = item.sizeHint()
        info["items"].append({"spacer": [hint.width(), hint.height()]})
    return info


def _serialize_widget(widget):
    node = {"cls": type(widget).__name__}
    if widget.objectName():
        node["objectName"] = widget.objectName()
    props = _dyn_props(widget)
    if props:
        node["props"] = props
    if widget.isHidden():
        node["hidden"] = True
    # 不序列化 minW/maxW/minH/maxH：这些值来自 setFixedWidth/字体度量，跨机器/字体差 1px
    # （CI 上 185 vs 本地 186），只锁结构 / 文案 / 属性 / 对齐 / 布局即可。
    if widget.testAttribute(QtCore.Qt.WA_StyledBackground):
        node["styledBg"] = True
    if isinstance(widget, QtWidgets.QScrollArea):
        node["widgetResizable"] = widget.widgetResizable()
        node["frameShape"] = _enum_name(widget.frameShape())
        if widget.widget() is not None:
            node["content"] = _serialize_widget(widget.widget())
        return node
    if isinstance(widget, QtWidgets.QTabWidget):
        node["count"] = widget.count()
        node["current"] = widget.currentIndex()
        node["tabs"] = [widget.tabText(i) for i in range(widget.count())]
    if isinstance(widget, QtWidgets.QStackedWidget):
        node["count"] = widget.count()
        node["current"] = widget.currentIndex()
    if isinstance(widget, QtWidgets.QSplitter):
        node["orientation"] = _enum_name(widget.orientation())
        node["childrenCollapsible"] = widget.childrenCollapsible()
        node["handleWidth"] = widget.handleWidth()
        node["widgets"] = [
            _serialize_widget(child) for child in widget.children()
            if isinstance(child, QtWidgets.QWidget)
            and not isinstance(child, QtWidgets.QSplitterHandle)
        ]
        return node
    if isinstance(widget, QtWidgets.QLabel):
        node["text"] = widget.text()
        if widget.wordWrap():
            node["wordWrap"] = True
        node["align"] = int(getattr(widget.alignment(), "value", widget.alignment()))
    elif isinstance(widget, QtWidgets.QAbstractButton):
        node["text"] = widget.text()
        if widget.isCheckable():
            node["checkable"] = True
            node["checked"] = widget.isChecked()
    elif isinstance(widget, QtWidgets.QComboBox):
        node["items"] = [widget.itemText(i) for i in range(widget.count())]
        node["current"] = widget.currentIndex()
    elif isinstance(widget, QtWidgets.QLineEdit):
        node["placeholder"] = widget.placeholderText()
    elif isinstance(widget, QtWidgets.QTextEdit):
        node["readOnly"] = widget.isReadOnly()
        node["contextMenu"] = _enum_name(widget.contextMenuPolicy())
    elif isinstance(widget, QtWidgets.QPlainTextEdit):
        node["readOnly"] = widget.isReadOnly()
        node["plain"] = widget.toPlainText()
    layout_ = widget.layout()
    if layout_ is not None:
        node["layout"] = _serialize_layout(layout_)
    return node


def _build_window():
    from unittest import mock
    import ui_qt.main_window as mw
    tmp = tempfile.mkdtemp(prefix="mw_split_snap_")
    os.environ["MINERU_HOME"] = os.path.join(tmp, "home")
    os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
    state_patch = mock.patch.object(__import__("mineru_core"), "state",
                                    return_value={"running": False, "gpu_ready": None,
                                                  "gpu_name": "", "mem_mb": 0})
    state_patch.start()
    try:
        win = mw.MainWindow(auto_engine_probe=False,
                            manual_rules_path=os.path.join(tmp, "user_keep.txt"),
                            output_dir=os.path.join(tmp, "out"),
                            persist_state=False)
    finally:
        state_patch.stop()
    return win, tmp


def build_snapshot():
    win, tmp = _build_window()
    try:
        attrs = {
            "title": win.windowTitle(),
            "minimum": [win.minimumWidth(), win.minimumHeight()],
            "size": [win.width(), win.height()],
            "view_key": win._view_key,
            "nav_history": list(win._nav_history),
            "nav_pos": win._nav_pos,
        }
        views = {}
        for name in ("parse", "desens", "history", "home"):
            win.show_view(name)
            QtWidgets.QApplication.processEvents()
            views[name] = {
                "view_key": win._view_key,
                "nav_pos": win._nav_pos,
                "nav_history": list(win._nav_history),
            }
        tree = _serialize_widget(win.centralWidget())
        return {"attrs": attrs, "views": views, "tree": tree}
    finally:
        try:
            win.shutdown_now()
        except Exception:
            pass
        try:
            QtWidgets.QApplication.processEvents()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def _ensure_app():
    from ui_qt import app as qt_app
    return qt_app.create_application([sys.argv[0]], enable_exception_hook=False)


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


#: 首页日期文案（「2027年01月01日 · 本地离线…」）随当天变化：对比前统一掩码，
#: 否则过零点/换时区必红（2027-01-02 本地 00:13 实测踩到）。
_DATE_RE = re.compile(r"\d{4}年\d{1,2}月\d{1,2}日")
#: 版本号文案（「卷见 v0.13.0」「v0.13.0」）随发版变化：同样掩码，夹具写占位 vX.Y.Z。
_VER_RE = re.compile(r"v\d+\.\d+\.\d+")


def _mask_dates(obj):
    if isinstance(obj, str):
        return _VER_RE.sub("vX.Y.Z", _DATE_RE.sub("YYYY年MM月DD日", obj))
    if isinstance(obj, dict):
        return {k: _mask_dates(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_mask_dates(v) for v in obj]
    return obj


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class MainWindowSplitCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()
        cls._qt_snapshot = snapshot_widgets()

    def tearDown(self):
        cleanup_new_widgets(self._qt_snapshot)

    def test_split_snapshot_locked(self):
        got = _mask_dates(json.loads(
            json.dumps(build_snapshot(), ensure_ascii=False, sort_keys=True)))
        self.assertEqual(got, _mask_dates(_expected()))


if __name__ == "__main__":
    _ensure_app()
    snap = build_snapshot()
    text = json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        with open(_SNAPSHOT_PATH, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("wrote", _SNAPSHOT_PATH, len(text))
    else:
        print(text[:1500])
