# -*- coding: utf-8 -*-
"""ui_qt/quickfind.py 模块拆分特征测试（P2 拆模块前锁行为）。

把即将搬去 `ui_qt/quickfind_util.py` / `ui_qt/quickfind_view.py` /
`ui_qt/quickfind_compare.py` 的内容在**拆分前**的原始实现上序列化成快照：

1. `helpers`：纯函数 / 几何 / 图像裁切 / 剪贴板转换的输出（选代表性输入）；
2. `widgets`：ClickableFrame / ResultItem / ReadingTextEdit / CompareTextEdit /
   PageView 的状态（含 placeholder / loading / empty / image 四态）+ CompareWindow
   的控件树与窗口属性；
3. 对比窗控件树用 `_serialize_widget`（与 `test_qt_quickfind_build_characterization.py`
   同口径的序列化器）。

拆完必须逐字相等。若有意改界面/行为，须同步更新
`tests/fixtures/quickfind_split_snapshot.json` 并在报告里说明。

用法（生成夹具，拆分前跑一次）::

    python tests/test_qt_quickfind_split_characterization.py --write

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt）。
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PIL import Image
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "quickfind_split_snapshot.json")

# ---- 控件树序列化（与 build characterization 同口径）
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
        widget = item.widget()
        if widget is not None:
            info["items"].append(_serialize_widget(widget))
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
            node["content"] = _serialize_widget(widget.widget())
        return node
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
    elif isinstance(widget, QtWidgets.QLineEdit):
        node["placeholder"] = widget.placeholderText()
    elif isinstance(widget, QtWidgets.QTextEdit):
        node["readOnly"] = widget.isReadOnly()
        node["contextMenu"] = _enum_name(widget.contextMenuPolicy())
        if getattr(widget, "_theme_callback", None) is not None:
            node["themeCallback"] = True
    layout_ = widget.layout()
    if layout_ is not None:
        node["layout"] = _serialize_layout(layout_)
    return node


# ---- 快照组
def _helpers_snapshot(qf):
    out = {}
    out["_units_width"] = {s: qf._units_width(s)
                           for s in ("", "abc", "中文abc", "a，b。c")}
    out["_take_head_units"] = [[s, n, qf._take_head_units(s, n)]
                               for s, n in (("中文abc", 5), ("中文abc", 99), ("", 10), ("abcd", 0))]
    out["_take_tail_units"] = [[s, n, qf._take_tail_units(s, n)]
                               for s, n in (("中文abc", 5), ("中文abc", 99), ("", 10))]

    seg_cases = [
        ("原告：张三于2024年向被告李四借款十万元。", "李四", 24),
        ("短文本", "不存在", 10),
        ("   ", "", 20),
        ("重复词重复词重复词的检索示例", "重复词", 12),
        ("ABC abc 中文 English 混排", "abc", 44),
        ("只有一行没有任何标点的长文本" * 3, "长文本", 16),
        ("", "x", 20),
    ]
    out["snippet_segments"] = [
        {"text": t, "query": q, "max_units": m,
         "out": [list(p) for p in qf.snippet_segments(t, q, m)]}
        for t, q, m in seg_cases
    ]

    prog_cases = [
        None, {}, {"phase": "排队", "elapsed": 12.3}, {"phase": "读取缓存稿"},
        {"phase": "建立索引"}, {"phase": "版面分析", "done": 2, "total": 3, "elapsed": 8.1},
        {"phase": "OCR识别", "sub_done": 1, "sub_total": 4, "elapsed": 2},
        {"phase": "导出", "done": 1, "total": 2, "elapsed": 1.5},
        {"phase": "其他", "elapsed": 3.9},
    ]
    out["fmt_progress"] = [{"info": i, "out": qf.fmt_progress(i)} for i in prog_cases]

    cite_cases = [
        (SimpleNamespace(page=3, doc_name="示例卷", doc_title=""), None),
        (SimpleNamespace(page=7, doc_name="", doc_title=""), {"title": "示例判例"}),
        (SimpleNamespace(page=0), None),
    ]
    out["citation_text"] = [{"hit": {"page": h.page, "doc_name": h.__dict__.get("doc_name", ""),
                                     "doc_title": h.__dict__.get("doc_title", "")},
                             "doc": d, "out": qf.citation_text(h, d)}
                            for h, d in cite_cases]

    geo_cases = [("1360x860+10+20", [100, 100]), ("abc", [100, 100]),
                 ("100x50", [100, 100]), (" 980x620", [100, 100]), (None, [7, 7])]
    out["_parse_geometry"] = [{"value": v, "default": d,
                               "out": list(qf._parse_geometry(v, tuple(d)))}
                              for v, d in geo_cases]

    w = QtWidgets.QWidget()
    w.resize(320, 240)
    w2 = QtWidgets.QWidget()
    w2.resize(1, 1)
    out["_format_geometry"] = [qf._format_geometry(w), qf._format_geometry(w2)]

    out["_hex_rgb"] = [[c, list(qf._hex_rgb(c))]
                       for c in ("#ff8000", "abc", "zzz", "", "#123456")]

    img = Image.new("RGB", (240, 160))
    px = img.load()
    for y in range(160):
        for x in range(240):
            px[x, y] = ((x * 3) % 256, (y * 5) % 256, ((x + y) * 7) % 256)
    crops = []
    for kwargs in ({"boxes": [{"bbox": [0.1, 0.2, 0.5, 0.6]}]},
                   {"boxes": [[0.05, 0.05, 0.2, 0.2], {"bbox": [0.6, 0.5, 0.9, 0.9]}]},
                   {"boxes": None, "max_side": 120}):
        c = qf.make_hit_crop(img, **kwargs)
        crops.append({"size": [c.size[0], c.size[1]],
                      "sha256": hashlib.sha256(c.tobytes()).hexdigest()})
    out["make_hit_crop"] = crops

    small = Image.new("RGB", (20, 10), (1, 2, 3))
    q = qf._pil_to_qimage(small)
    out["_pil_to_qimage"] = {"size": [q.width(), q.height()],
                             "format": _enum_name(q.format()),
                             "rgb0": list(QtGui.QColor(q.pixel(0, 0)).getRgb()[:3])}
    return out


def _pageview_state(pv):
    return {
        "mode": pv.mode, "zoom": pv.zoom,
        "image_size": list(pv.image_size), "fit_size": list(pv.fit_size),
        "label_text": pv._label.text() if pv._label is not None else None,
        "label_role": pv._label_role, "label_bold": pv._label_bold,
        "label_size": list(pv._label_size) if pv._label_size else None,
        "widgetResizable": pv.widgetResizable(), "objectName": pv.objectName(),
        "accessibleName": pv.accessibleName(), "frame": _enum_name(pv.frameShape()),
        "align": int(getattr(pv.alignment(), "value", pv.alignment())),
    }


def _widgets_snapshot(qf):
    out = {}
    ck = qf.ClickableFrame()
    out["ClickableFrame"] = {"cursor": _enum_name(ck.cursor().shape()),
                             "focus": _enum_name(ck.focusPolicy())}
    ri = qf.ResultItem()
    out["ResultItem"] = {"objectName": ri.objectName(), "focus": _enum_name(ri.focusPolicy()),
                         "styledBg": ri.testAttribute(QtCore.Qt.WA_StyledBackground),
                         "cursor": _enum_name(ri.cursor().shape())}
    for name in ("ReadingTextEdit", "CompareTextEdit"):
        e = getattr(qf, name)()
        out[name] = {"readOnly": e.isReadOnly(), "rich": e.acceptRichText(),
                     "frame": _enum_name(e.frameShape()),
                     "wrap": _enum_name(e.wordWrapMode()),
                     "menu": _enum_name(e.contextMenuPolicy()),
                     "docMargin": e.document().documentMargin(),
                     "cursor": _enum_name(e.cursor().shape())}

    pv = qf.PageView()
    pv_snap = {"init": _pageview_state(pv)}
    pv.show_placeholder("占位示例")
    pv_snap["placeholder"] = _pageview_state(pv)
    pv.show_loading("正在载入")
    pv_snap["loading"] = _pageview_state(pv)
    pv.show_empty("没有可显示的页面")
    pv_snap["empty"] = _pageview_state(pv)
    pv2 = qf.PageView()
    pv2.set_forced_size(360, 240)
    pv2.show_image(Image.new("RGB", (100, 140), (200, 210, 220)),
                   [{"bbox": [0.1, 0.1, 0.5, 0.5]}])
    pv_snap["image"] = _pageview_state(pv2)
    out["PageView"] = pv_snap
    return out


def _build_window(qf):
    """不打开卷宗、不写真实状态地构建一个 QuickFindWindow（同 build char）。"""
    import activity_log
    tmp = tempfile.mkdtemp(prefix="qf_split_snap_")
    os.environ["MINERU_HOME"] = os.path.join(tmp, "home")
    os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
    old_enabled = activity_log.ENABLED
    activity_log.ENABLED = False
    try:
        win = qf.QuickFindWindow(state_path=os.path.join(tmp, "state.json"))
    finally:
        activity_log.ENABLED = old_enabled
    return win, tmp


def _compare_snapshot(qf):
    win, tmp = _build_window(qf)
    cw = None
    try:
        cw = qf.CompareWindow(win)
        central = cw.centralWidget()
        return {
            "title": cw.windowTitle(),
            "minimum": [cw.minimumWidth(), cw.minimumHeight()],
            "size": [cw.width(), cw.height()],
            "tree": _serialize_widget(central) if central is not None else None,
        }
    finally:
        try:
            if cw is not None:
                cw.close()
                cw.deleteLater()
        except Exception:
            pass
        try:
            win._allow_close = True
            win.close()
            win.deleteLater()
        except Exception:
            pass
        try:
            from PySide6 import QtWidgets as _QW
            _QW.QApplication.processEvents()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


def build_snapshot():
    import ui_qt.quickfind as qf
    return {"helpers": _helpers_snapshot(qf),
            "widgets": _widgets_snapshot(qf),
            "compare_window": _compare_snapshot(qf)}


def _ensure_app():
    from ui_qt import app as qt_app
    return qt_app.create_application([sys.argv[0]], enable_exception_hook=False)


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class QuickFindSplitCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()

    def test_split_snapshot_locked(self):
        got = json.loads(json.dumps(build_snapshot(), ensure_ascii=False, sort_keys=True))
        self.assertEqual(got, _expected())


if __name__ == "__main__":
    _ensure_app()
    snap = build_snapshot()
    text = json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if "--write" in sys.argv:
        with open(_SNAPSHOT_PATH, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("wrote", _SNAPSHOT_PATH, len(text))
    else:
        print(text[:2000])
