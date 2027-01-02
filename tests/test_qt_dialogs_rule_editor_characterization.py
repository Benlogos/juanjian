# -*- coding: utf-8 -*-
"""RuleEditorDialog.__init__ 特征测试（P2 拆函数前锁行为）。

真实构建 `RuleEditorDialog`（合成规则表 + 3 组 state），快照锁：
  1) 对话框自身属性 + 整个控件/布局树（类名 / objectName / 动态属性 role/variant/size /
     文案 / 下拉项 / 占位符 / 显隐 / 可交互 / 尺寸约束 / 布局 margins+spacing+子项顺序）；
  2) __init__ 属性绑定（各控件与 rule_checks 每个规则 id → 节点 id）；
  3) __init__ 末尾同步后的状态（下拉当前项、规则勾选/可用、机构/模型勾选、
     自定义词列表、手工清单渲染、替换词输入启用态、collect_state() 结果）。
拆函数只允许行为逐字等价；若有意改界面结构或默认勾选，须同步更新
`tests/fixtures/rule_editor_dialog_snapshot.json` 并在报告里说明。

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt，同 test_qt_ui）。
"""
import json
import os
import sys
import unittest
from unittest import mock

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

_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "rule_editor_dialog_snapshot.json")

#: 合成规则表（规则 id 与档位；不依赖真实 desensitize_core.RULES）
SYNTH_RULES = [
    {"id": "idcard", "name": "身份证号", "level": "hard"},
    {"id": "phone", "name": "手机号", "level": "hard"},
    {"id": "caseno", "name": "案号", "level": "soft"},
    {"id": "email", "name": "邮箱", "level": "soft"},
    {"id": "postcode", "name": "邮编", "level": "keep"},
]

_ATTRS = [
    "level_select", "level_hint", "judicial_cb", "gov_cb", "model_cb",
    "term_input", "add_term_btn", "term_list", "remove_term_btn",
    "manual_term_input", "manual_action_select", "manual_repl_input",
    "manual_add_btn", "manual_remove_btn", "manual_list", "cancel_btn", "apply_btn",
]


def _enum_name(value):
    return getattr(value, "name", str(value))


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
    if isinstance(layout, QtWidgets.QGridLayout):
        info["grid"] = {
            "hSpacing": layout.horizontalSpacing(),
            "vSpacing": layout.verticalSpacing(),
            "positions": [
                [layout.getItemPosition(i)[0], layout.getItemPosition(i)[1]]
                for i in range(layout.count())
            ],
        }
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
    if not isinstance(widget, QtWidgets.QDialog):
        if not widget.isEnabled():
            node["disabled"] = True
    else:
        if not widget.isModal():
            node["modal"] = False
    sizes = {}
    if widget.minimumWidth():
        sizes["minW"] = widget.minimumWidth()
    if widget.maximumWidth() != 16777215:
        sizes["maxW"] = widget.maximumWidth()
    if widget.minimumHeight():
        sizes["minH"] = widget.minimumHeight()
    if widget.maximumHeight() != 16777215:
        sizes["maxH"] = widget.maximumHeight()
    if sizes:
        node["sizes"] = sizes
    if isinstance(widget, QtWidgets.QScrollArea):
        node["widgetResizable"] = widget.widgetResizable()
        node["frameShape"] = _enum_name(widget.frameShape())
        if widget.widget() is not None:
            node["content"] = _serialize_widget(widget.widget(), ids)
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
    elif isinstance(widget, QtWidgets.QListWidget):
        node["count"] = widget.count()
        node["maxHeight"] = widget.maximumHeight()
    layout = widget.layout()
    if layout is not None:
        node["layout"] = _serialize_layout(layout, ids)
    return node


def snapshot(dlg):
    ids = {}
    tree = _serialize_widget(dlg, ids)
    attrs = {}
    for name in _ATTRS:
        obj = getattr(dlg, name, None)
        attrs[name] = [ids.get(id(obj)), type(obj).__name__ if obj is not None else None]
    attrs["rule_checks"] = {
        rid: [ids.get(id(cb)), type(cb).__name__] for rid, cb in dlg.rule_checks.items()}
    rules_state = {}
    for rid, cb in dlg.rule_checks.items():
        rules_state[rid] = {"text": cb.text(), "checked": cb.isChecked(),
                            "enabled": cb.isEnabled()}
    terms = [dlg.term_list.item(i).text() for i in range(dlg.term_list.count())]
    manual_items = [dlg.manual_list.item(i).text() for i in range(dlg.manual_list.count())]
    manual_data = [dlg.manual_list.item(i).data(QtCore.Qt.UserRole)
                   for i in range(dlg.manual_list.count())]
    state = {
        "title": dlg.windowTitle(),
        "modal": dlg.isModal(),
        "size": [dlg.width(), dlg.height()],
        "min_size": [dlg.minimumWidth(), dlg.minimumHeight()],
        "level_items": [dlg.level_select.itemText(i) for i in range(dlg.level_select.count())],
        "level_index": dlg.level_select.currentIndex(),
        "level_text": dlg.level_select.currentText(),
        "level_hint": dlg.level_hint.text(),
        "rules": rules_state,
        "judicial": [dlg.judicial_cb.isChecked(), dlg.judicial_cb.isEnabled()],
        "gov": [dlg.gov_cb.isChecked(), dlg.gov_cb.isEnabled()],
        "model": [dlg.model_cb.isChecked(), dlg.model_cb.isEnabled()],
        "term_input_placeholder": dlg.term_input.placeholderText(),
        "term_input_text": dlg.term_input.text(),
        "terms": terms,
        "manual_term_placeholder": dlg.manual_term_input.placeholderText(),
        "manual_action_items": [dlg.manual_action_select.itemText(i)
                                for i in range(dlg.manual_action_select.count())],
        "manual_action_index": dlg.manual_action_select.currentIndex(),
        "manual_repl_placeholder": dlg.manual_repl_input.placeholderText(),
        "manual_repl_enabled": dlg.manual_repl_input.isEnabled(),
        "manual_items": manual_items,
        "manual_data": manual_data,
        "result_state": dlg.result_state,
        "collect_state": dlg.collect_state(),
    }
    return {"tree": tree, "attrs": attrs, "state": state}


def _build(state, *, rules=None):
    from ui_qt.dialogs import RuleEditorDialog
    kwargs = {}
    if rules is not None:
        kwargs["rules"] = rules
    return RuleEditorDialog(None, state, **kwargs)


def _scenarios():
    """返回 {场景名: 构建函数}；每次调用重新构建，互不影响。"""
    return {
        "manual_state_explicit_rules": lambda: _build(
            {"level": "manual",
             "enable": {"idcard": False, "phone": True, "caseno": False,
                        "email": True, "postcode": True},
             "judicial": True, "gov": False, "model": True,
             "terms": ["某某公司", "某某项目"],
             "keep": [{"term": "某某银行", "action": "keep"},
                      {"term": "某某号码", "action": "as", "repl": "某号码"}]},
            rules=[dict(r) for r in SYNTH_RULES]),
        "defaults_rules_none_soft": lambda: _build_default_rules(),
        "bad_level_saved_enables": lambda: _build(
            {"level": "bogus", "enable": {"caseno": True, "idcard": False},
             "judicial": 1, "gov": 0},
            rules=[dict(r) for r in SYNTH_RULES]),
    }


def _build_default_rules():
    import desensitize_core
    with mock.patch.object(desensitize_core, "RULES", [dict(r) for r in SYNTH_RULES]):
        return _build({})


def run_scenarios():
    out = {}
    for name, build in _scenarios().items():
        dlg = build()
        try:
            out[name] = json.loads(json.dumps(snapshot(dlg), ensure_ascii=False, sort_keys=True))
        finally:
            dlg.close()
            dlg.deleteLater()
    return out


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class RuleEditorDialogCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)
        cls._qt_snapshot = snapshot_widgets()

    def tearDown(self):
        cleanup_new_widgets(self._qt_snapshot)

    def test_rule_editor_init_snapshot_locked(self):
        got = run_scenarios()
        expected = _expected()
        self.assertEqual(sorted(got), sorted(expected))
        for name in sorted(expected):
            self.assertEqual(got[name], expected[name], name)


if __name__ == "__main__":
    from ui_qt import app as qt_app
    qt_app.create_application([sys.argv[0]], enable_exception_hook=False)
    print(json.dumps(run_scenarios(), ensure_ascii=False, indent=1, sort_keys=True))
