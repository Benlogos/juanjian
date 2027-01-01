# -*- coding: utf-8 -*-
"""QuickFindWindow._build_main 特征测试（P2 拆函数前锁行为）。

用真实 Qt 构建主窗（不打开库、不显示窗口），把 `_build_main` 建出的三栏控件树
序列化成快照：控件类名 / objectName / 动态属性（role/variant/size）/ 文案 /
下拉项 / 占位符 / 显隐 / 显式尺寸约束 / 布局（边距、间距、对齐、spacer）/
`_main_splitter` 三栏顺序，以及窗口上 40 个属性绑定的节点（`page_sub` 保持
「创建但未挂进布局」的现状）。拆函数只允许行为逐字等价；若有意改界面结构，
须同步更新 `tests/fixtures/quickfind_build_main_snapshot.json` 并在报告里说明。

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt，同 test_qt_ui）。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "quickfind_build_main_snapshot.json")

#: `_build_main` 应绑定的窗口属性（顺序固定，快照里按这个顺序输出）
_ATTRS = [
    "main_frame", "main_splitter", "query_input", "search_btn", "doc_combo",
    "kind_combo", "sort_combo", "meta_label", "results_scroll", "results_inner",
    "results_layout", "pager", "pager_prev", "pager_label", "pager_next", "tip_label",
    "where_label", "source_chip", "crumb_label", "reading_note", "job_card", "_job_layout",
    "reading", "copy_sentence_btn", "copy_citation_btn", "copy_image_btn", "compare_btn",
    "edit_btn", "cancel_edit_btn", "edit_hint", "page_title", "page_sub", "page_fit_btn",
    "page_zoom_in_btn", "page_zoom_out_btn", "page_view", "page_caption", "page_pos",
    "page_prev_btn", "page_next_btn", "open_reader_btn",
]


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


def _serialize_layout(layout, ids):
    margins = layout.contentsMargins()
    info = {
        "cls": type(layout).__name__,
        "margins": [margins.left(), margins.top(), margins.right(), margins.bottom()],
        "spacing": layout.spacing(),
        "items": [],
    }
    align = getattr(layout, "alignment", None)
    if align is not None:
        info["align"] = int(getattr(align(), "value", align()))
    ids[id(layout)] = len(ids)
    for i in range(layout.count()):
        item = layout.itemAt(i)
        widget = item.widget()
        if widget is not None:
            info["items"].append(_serialize_widget(widget, ids))
            continue
        sub = item.layout()
        if sub is not None:
            info["items"].append(_serialize_layout(sub, ids))
            continue
        hint = item.sizeHint()
        info["items"].append({"spacer": [hint.width(), hint.height()]})
    return info


def _serialize_widget(widget, ids):
    node = {"cls": type(widget).__name__}
    ids[id(widget)] = len(ids)
    if widget.objectName():
        node["objectName"] = widget.objectName()
    props = _dyn_props(widget)
    if props:
        node["props"] = props
    if widget.isHidden():
        node["hidden"] = True
    sizes = {}
    if widget.minimumWidth():
        sizes["minW"] = widget.minimumWidth()
    if widget.maximumWidth() != _plugin_default_max():
        sizes["maxW"] = widget.maximumWidth()
    if widget.minimumHeight():
        sizes["minH"] = widget.minimumHeight()
    if widget.maximumHeight() != _plugin_default_max():
        sizes["maxH"] = widget.maximumHeight()
    if sizes:
        node["sizes"] = sizes
    if widget.testAttribute(QtCore.Qt.WA_StyledBackground):
        node["styledBg"] = True
    if isinstance(widget, QtWidgets.QScrollArea):
        node["widgetResizable"] = widget.widgetResizable()
        node["frameShape"] = _enum_name(widget.frameShape())
        node["hScroll"] = _enum_name(widget.horizontalScrollBarPolicy())
        if widget.widget() is not None:
            node["content"] = _serialize_widget(widget.widget(), ids)
        return node
    if isinstance(widget, QtWidgets.QSplitter):
        node["orientation"] = _enum_name(widget.orientation())
        node["childrenCollapsible"] = widget.childrenCollapsible()
        node["handleWidth"] = widget.handleWidth()
        node["widgets"] = [
            _serialize_widget(child, ids) for child in widget.children()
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
    elif isinstance(widget, QtWidgets.QLineEdit):
        node["placeholder"] = widget.placeholderText()
    elif isinstance(widget, QtWidgets.QTextEdit):
        node["readOnly"] = widget.isReadOnly()
        node["contextMenu"] = _enum_name(widget.contextMenuPolicy())
        if getattr(widget, "_theme_callback", None) is not None:
            node["themeCallback"] = True
    layout = widget.layout()
    if layout is not None:
        node["layout"] = _serialize_layout(layout, ids)
    return node


def snapshot(window):
    """把 main_frame 控件树 + 窗口属性绑定序列化成可 JSON 化的字典。"""
    ids = {}
    tree = _serialize_widget(window.main_frame, ids)
    attrs = {}
    for name in _ATTRS:
        obj = getattr(window, name, None)
        attrs[name] = [ids.get(id(obj)), type(obj).__name__ if obj is not None else None]
    return {"tree": tree, "attrs": attrs}


def build_window():
    """不打开卷宗、不写真实状态地构建一个 QuickFindWindow；返回 (window, 临时目录)。"""
    import activity_log
    import ui_qt.quickfind as qf
    tmp = tempfile.mkdtemp(prefix="qf_build_snap_")
    os.environ["MINERU_HOME"] = os.path.join(tmp, "home")
    os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
    old_enabled = activity_log.ENABLED
    activity_log.ENABLED = False
    try:
        win = qf.QuickFindWindow(state_path=os.path.join(tmp, "state.json"))
    finally:
        activity_log.ENABLED = old_enabled
    return win, tmp


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QuickFindBuildCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._old_home = os.environ.get("MINERU_HOME")
        self._wins = []
        self._tmps = []

    def tearDown(self):
        for win in self._wins:
            try:
                win._allow_close = True
                win.close()
                win.deleteLater()
            except Exception:
                pass
        self.app.processEvents()
        for path in self._tmps:
            shutil.rmtree(path, ignore_errors=True)
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home

    def test_build_main_snapshot_locked(self):
        win, tmp = build_window()
        self._wins.append(win)
        self._tmps.append(tmp)
        got = json.loads(json.dumps(snapshot(win), ensure_ascii=False, sort_keys=True))
        expected = _expected()
        self.assertEqual(sorted(got), sorted(expected))
        self.assertEqual(got, expected)


if __name__ == "__main__":
    from ui_qt import app as qt_app
    qt_app.create_application([sys.argv[0]], enable_exception_hook=False)
    window, tmp_dir = build_window()
    print(json.dumps(snapshot(window), ensure_ascii=False, indent=1, sort_keys=True))
    window._allow_close = True
    window.close()
    shutil.rmtree(tmp_dir, ignore_errors=True)
