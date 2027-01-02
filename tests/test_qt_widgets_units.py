# -*- coding: utf-8 -*-
"""基础组件（widgets：inputs / cards / buttons / feedback）分支单测（覆盖率提升）。

覆盖纯控件层的绘制、异常吞吐与交互分支（Batch 25 / 1）：
- inputs：Input.set_invalid、Select.set_items、ToggleSwitch 绘制（选中/未选中/聚焦/带文字）与命中；
- cards：Card 标题/说明显隐、SectionHeader、Divider；
- buttons：AppButton 变体/尺寸回落、IconButton；
- feedback：InfoBar/EmptyState 主题刷新异常吞吐、Toast、ModalDialog.confirm、Drawer、
  CommandPalette（行恢复/激活/键盘事件/exec 复位）。
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    from PySide6 import QtCore, QtGui, QtWidgets
    HAS_QT = True
except Exception:  # pragma: no cover - 仅在缺 PySide6 的环境触发
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class WidgetsUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def tearDown(self):
        self.app.processEvents()

    def _delete(self, *widgets):
        for w in widgets:
            try:
                w.deleteLater()
            except Exception:
                pass
        self.app.processEvents()

    # ------------------------------------------------------------ inputs
    def test_input_select_checkbox(self):
        from ui_qt.widgets.inputs import CheckBox, Input, Select
        inp = Input("请输入名称", "初值")
        self.assertEqual(inp.placeholderText(), "请输入名称")
        self.assertEqual(inp.text(), "初值")
        inp.set_invalid(True)
        self.assertEqual(inp.property("invalid"), "true")
        inp.set_invalid(False)
        self.assertEqual(inp.property("invalid"), "false")
        inp2 = Input()
        self.assertEqual(inp2.text(), "")

        sel = Select(["甲", "乙"], placeholder="请选择")
        self.assertEqual(sel.count(), 3)
        self.assertEqual(sel.itemText(0), "请选择")
        sel.set_items(["子", "丑", "寅"], keep_index=2)
        self.assertEqual(sel.count(), 3)
        self.assertEqual(sel.currentIndex(), 2)
        self.assertEqual(sel.currentText(), "寅")
        # keep_index 越界：回落默认第 0 项
        sel.set_items(["只有一项"], keep_index=9)
        self.assertEqual(sel.currentIndex(), 0)
        sel.set_items(["a", "b"], keep_index=-5)
        self.assertEqual(sel.currentIndex(), 0)
        # 清空后没有项可选中
        sel.set_items([])
        self.assertEqual(sel.count(), 0)
        self.assertEqual(sel.currentIndex(), -1)
        sel_empty = Select()
        self.assertEqual(sel_empty.count(), 0)

        cb = CheckBox("记住选择", checked=True)
        self.assertTrue(cb.isChecked())
        self.assertEqual(cb.text(), "记住选择")
        cb2 = CheckBox()
        self.assertFalse(cb2.isChecked())
        self._delete(inp, inp2, sel, sel_empty, cb, cb2)

    def test_toggle_switch_paint_and_hit(self):
        from ui_qt.widgets.inputs import ToggleSwitch
        sw = ToggleSwitch("夜间模式", False)
        self.assertEqual(sw.text(), "夜间模式")
        self.assertTrue(sw.isCheckable())
        self.assertEqual(sw.sizeHint().height(), 22)
        self.assertGreater(sw.width(), 40)
        # 未选中 / 选中 / 聚焦 三种绘制路径（离屏 grab 触发 paintEvent）
        sw.grab()
        sw.setChecked(True)
        sw.grab()
        with mock.patch.object(sw, "hasFocus", return_value=True):
            sw.grab()
        sw.setChecked(False)
        with mock.patch.object(sw, "hasFocus", return_value=True):
            sw.grab()
        # 无文字开关：固定 40x22
        sw_plain = ToggleSwitch()
        self.assertEqual(sw_plain.sizeHint(), QtCore.QSize(40, 22))
        self.assertEqual((sw_plain.width(), sw_plain.height()), (40, 22))
        sw_plain.grab()
        # 命中区域
        self.assertTrue(sw.hitButton(QtCore.QPoint(5, 5)))
        self.assertFalse(sw.hitButton(QtCore.QPoint(sw.width() + 10, 5)))
        self._delete(sw, sw_plain)

    # ------------------------------------------------------------ cards
    def test_card_section_header_divider(self):
        from ui_qt.widgets.cards import Card, Divider, SectionHeader
        card = Card("标题", "描述")
        btn = QtWidgets.QPushButton("操作")
        self.assertIs(card.add_action(btn), btn)
        lbl = QtWidgets.QLabel("正文")
        self.assertIs(card.add(lbl), lbl)
        self.assertFalse(card._title.isHidden())
        self.assertFalse(card._desc.isHidden())
        card.set_title("")
        self.assertTrue(card._title.isHidden())
        self.assertEqual(card._title.text(), "")
        card.set_title("新标题")
        self.assertFalse(card._title.isHidden())
        card.set_description("")
        self.assertTrue(card._desc.isHidden())
        card.set_description("新描述")
        self.assertFalse(card._desc.isHidden())

        bare = Card()
        self.assertTrue(bare._title.isHidden())
        self.assertTrue(bare._desc.isHidden())
        flat = Card("平铺", flat=True)
        self.assertTrue(flat.property("flat"))

        header = SectionHeader("节标题", "节说明")
        hbtn = QtWidgets.QPushButton("右侧")
        self.assertIs(header.add_action(hbtn), hbtn)
        self.assertFalse(header.description.isHidden())
        header_plain = SectionHeader("只有标题")
        self.assertTrue(header_plain.description.isHidden())

        div = Divider()
        self.assertEqual(div.objectName(), "Divider")
        self.assertEqual(div.height(), 1)
        self._delete(card, bare, flat, header, header_plain, div)

    # ------------------------------------------------------------ buttons
    def test_app_button_variants_and_icon_button(self):
        from ui_qt.widgets.buttons import AppButton, IconButton
        b = AppButton("保存", variant="primary", size="large", icon_name="check")
        self.assertEqual(b.property("variant"), "primary")
        # 回归：动态属性不能叫 size（会与 QWidget.size 冲突而静默失效），用 btnSize
        self.assertEqual(b.property("btnSize"), "large")
        self.assertFalse(b.icon().isNull())
        b.set_variant("ghost")
        self.assertEqual(b.property("variant"), "ghost")
        b.set_variant("不存在的变体")
        self.assertEqual(b.property("variant"), "default")
        b.set_size("small")
        self.assertEqual(b.property("btnSize"), "small")
        b.set_size("巨大")
        self.assertEqual(b.property("btnSize"), "medium")
        # danger + 自定义图标色
        b2 = AppButton("删除", variant="danger", size="small",
                       icon_name="x", icon_color="#FF0000")
        self.assertFalse(b2.icon().isNull())
        # 非法 variant / size 在构造时回落，无图标
        b3 = AppButton("普通", variant="bogus", size="bogus")
        self.assertEqual(b3.property("variant"), "default")
        self.assertEqual(b3.property("btnSize"), "medium")
        self.assertTrue(b3.icon().isNull())

        ib = IconButton("search", "查找文件", color="#111827", size=18)
        self.assertEqual(ib.objectName(), "IconButton")
        self.assertEqual(ib.toolTip(), "查找文件")
        self.assertEqual((ib.width(), ib.height()), (30, 30))
        self.assertFalse(ib.icon().isNull())
        # 主题里尺寸选择器与动态属性同名（btnSize），否则 small/large 规则形同虚设
        from ui_qt import theme
        qss = theme.build_qss("light")
        self.assertIn('QPushButton[btnSize="small"]', qss)
        self.assertIn('QPushButton[btnSize="large"]', qss)
        self._delete(b, b2, b3, ib)

    # ------------------------------------------------------------ feedback
    def test_infobar_and_empty_state_theme_exceptions(self):
        from ui_qt.widgets.feedback import EmptyState, InfoBar
        bar = InfoBar("提示正文", title="标题", variant="success")
        self.assertIn("color:", bar._dot.styleSheet())
        bar._dot = mock.Mock()
        bar._dot.setStyleSheet.side_effect = RuntimeError("boom")
        bar.refresh_theme()  # 异常被吞
        bar.set_text("新正文", title="新标题")
        self.assertEqual(bar._text.text(), "新正文")
        es = EmptyState("暂无内容", "换个关键词试试")
        with mock.patch("ui_qt.widgets.feedback.icons.pixmap",
                        side_effect=RuntimeError("no icon")):
            es._refresh_icon()
            es.changeEvent(QtCore.QEvent(QtCore.QEvent.StyleChange))
        self._delete(bar, es)

    def test_toast_and_show_message(self):
        from ui_qt.widgets.feedback import Toast
        parent = QtWidgets.QWidget()
        parent.resize(420, 300)
        t = Toast(parent, "已复制", variant="success", ms=50)
        self.assertTrue(t._timer.isActive())
        self.assertTrue(t._timer.isSingleShot())
        t._timer.stop()
        t2 = Toast.show_message(parent, "保存成功", variant="warn", ms=50)
        self.assertTrue(t2._timer.isActive())
        self.assertGreaterEqual(t2.x(), 0)
        self.assertGreaterEqual(t2.y(), 0)
        t2._timer.stop()
        self._delete(t, t2, parent)

    def test_modal_dialog_add_action_and_confirm(self):
        from ui_qt.widgets.feedback import ModalDialog
        dlg = ModalDialog(None, title="确认", message="确定执行？")
        got = []
        btn = dlg.add_action("确定", variant="primary", callback=lambda: got.append(1))
        btn.click()
        self.assertEqual(got, [1])
        self.assertIsNone(dlg.result_value)
        # 无 callback 的动作也能点
        btn2 = dlg.add_action("取消", variant="ghost")
        btn2.click()
        self._delete(dlg)

        def _click(text, ret):
            def _fake_exec(self):
                for i in range(self.footer.count()):
                    w = self.footer.itemAt(i).widget()
                    if w is not None and w.text() == text:
                        w.click()
                self.deleteLater()
                return ret
            return _fake_exec

        with mock.patch.object(ModalDialog, "exec", _click("确定", 1)):
            self.assertTrue(ModalDialog.confirm(None, "标题", "内容", danger=True))
        with mock.patch.object(ModalDialog, "exec", _click("放弃", 0)):
            self.assertFalse(ModalDialog.confirm(
                None, "标题", "内容", ok_text="继续", cancel_text="放弃"))
        self.app.processEvents()

    def test_drawer_close_and_add(self):
        from ui_qt.widgets.feedback import Drawer
        dr = Drawer("详情", width=320)
        self.assertEqual(dr.width(), 320)
        self.assertEqual(dr.title_label.text(), "详情")
        self.assertEqual(dr.close_btn.property("btnSize"), "small")
        got = []
        dr.closed.connect(lambda: got.append(1))
        lbl = QtWidgets.QLabel("抽屉内容")
        self.assertIs(dr.add(lbl), lbl)
        dr.close_btn.click()
        self.assertEqual(got, [1])
        self.assertTrue(dr.isHidden())
        self._delete(dr)

    def test_command_palette_interactions(self):
        from ui_qt.widgets.feedback import CommandPalette
        pal = CommandPalette()
        pal.set_items([
            {"label": "打开文件", "group": "文件", "shortcut": "Ctrl+O", "keywords": "open"},
            {"label": "保存", "group": "文件"},
        ])
        self.assertEqual(pal.list.count(), 2)
        self.assertEqual(pal.list.currentRow(), 0)
        # 动态结果为空查询时不追加；恢复当前行
        pal.set_extra_items([{"label": "正文命中", "group": "搜索"}])
        self.assertEqual(pal.list.count(), 2)
        self.assertEqual(pal.list.currentRow(), 0)
        got = []
        pal.commandTriggered.connect(lambda grp, lbl: got.append((grp, lbl)))
        pal._on_activated_item(pal.list.item(1))
        self.assertEqual(got[-1], ("文件", "保存"))

        # exec 复位：清空缓存附加项、输入与筛选
        pal._extra = [{"label": "旧"}]
        pal.input.setText("保存")
        with mock.patch.object(QtWidgets.QDialog, "exec", return_value=0) as ex:
            self.assertEqual(pal.exec(), 0)
        self.assertEqual(pal._extra, [])
        self.assertEqual(pal.input.text(), "")
        ex.assert_called_once()

        # 键盘事件：输入框上的 ↑↓ 循环、Enter 执行、Esc 拒绝
        def _key(key):
            ev = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, QtCore.Qt.NoModifier)
            return pal.eventFilter(pal.input, ev)

        self.assertTrue(_key(QtCore.Qt.Key_Down))
        self.assertEqual(pal.list.currentRow(), 1)
        self.assertTrue(_key(QtCore.Qt.Key_Down))
        self.assertEqual(pal.list.currentRow(), 0)
        self.assertTrue(_key(QtCore.Qt.Key_Up))
        self.assertEqual(pal.list.currentRow(), 1)
        n = len(got)
        self.assertTrue(_key(QtCore.Qt.Key_Return))
        self.assertEqual(len(got), n + 1)
        self.assertEqual(got[-1], ("文件", "保存"))
        pal.filter_items("查无此项")
        self.assertEqual(pal.list.count(), 0)
        self.assertTrue(_key(QtCore.Qt.Key_Down))   # 空列表不越界
        self.assertTrue(_key(QtCore.Qt.Key_Up))
        self.assertTrue(_key(QtCore.Qt.Key_Escape))
        self._delete(pal)


if __name__ == "__main__":
    unittest.main()
