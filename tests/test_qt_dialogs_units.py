# -*- coding: utf-8 -*-
"""ui_qt/dialogs.py 单元覆盖补充（覆盖率尾数：规则编辑器动作 / 输出目录 / 隐私缓存 / 关于 / 模型询问）。"""
from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets  # noqa: E402

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except Exception:
    HAS_QT = False

RULES = [
    {"id": "idcard", "name": "身份证号", "level": "hard"},
    {"id": "phone", "name": "手机号", "level": "hard"},
    {"id": "email", "name": "邮箱", "level": "soft"},
]


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtDialogsUnitsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._dialogs = []

    def tearDown(self):
        for dlg in self._dialogs:
            try:
                dlg.close()
            except Exception:
                pass
        self._dialogs = []
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _track(self, dlg):
        self._dialogs.append(dlg)
        return dlg

    # ------------------------------------------------------------ RuleEditorDialog
    def test_rule_editor_term_manual_and_apply(self):
        from ui_qt.dialogs import RuleEditorDialog
        applied = []
        dlg = self._track(RuleEditorDialog(None, {"level": "soft", "terms": ["已存在词"],
                                      "keep": [{"term": "保留某", "action": "keep"}]},
                               rules=RULES, on_apply=applied.append))
        self.assertTrue(dlg.add_term("新增词"))
        dlg.term_list.setCurrentRow(len(dlg._terms) - 1)
        dlg.remove_selected_term()               # 删除选中词
        self.assertNotIn("新增词", dlg._terms)
        self.assertFalse(dlg.add_manual("", "keep"))      # 空词拒绝
        dlg.manual_term_input.setText("   ")
        dlg.add_manual_from_input()                        # 空输入早退
        dlg.apply()
        self.assertIsNotNone(dlg.result_state)
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["level"], dlg.result_state["level"])

    # ------------------------------------------------------------ OutputDirDialog
    def test_output_dir_import_branch_browse_and_failure(self):
        from ui_qt.dialogs import OutputDirDialog
        fake_core = types.SimpleNamespace(
            custom_output_dir=lambda: "",
            set_custom_output_dir=lambda _p: True)
        with mock.patch.dict(sys.modules, {"mineru_core": fake_core}):
            dlg = self._track(OutputDirDialog(None))          # core_module=None → 延迟导入分支
        self.assertIs(dlg._core, fake_core)
        with mock.patch("ui_qt.dialogs.QtWidgets.QFileDialog.getExistingDirectory",
                        return_value=self.root):
            dlg._browse()
        self.assertEqual(dlg.mode_select.currentIndex(), 1)
        self.assertEqual(dlg.path_input.text(), self.root)
        # 读取当前固定目录抛异常 → 走默认空值
        bad_core = types.SimpleNamespace(
            custom_output_dir=mock.Mock(side_effect=RuntimeError("read fail")),
            set_custom_output_dir=mock.Mock(side_effect=RuntimeError("write fail")))
        dlg2 = self._track(OutputDirDialog(None, core_module=bad_core))
        self.assertEqual(dlg2.path_input.text(), "")
        dlg2.save()
        self.assertIn("写入设置失败", dlg2.msg_label.text())

    # ------------------------------------------------------------ PrivacyDialog
    @staticmethod
    def _fake_cache(*, dirs=None, files=0, find_raises=False):
        def find(_roots):
            if find_raises:
                raise RuntimeError("scan fail")
            return list(dirs or [])

        def stats(_dirs):
            return {"dirs": 0 if files else 0, "files": files, "bytes": 0}

        def clean(_dirs, days=None, delete_all=False):
            return {"removed": 0, "freed": 0, "kept": 0}

        return types.SimpleNamespace(
            DEFAULT_DAYS=7, find_cache_dirs=find, cache_stats=stats,
            human_size=lambda n: "%d B" % n, clean=clean)

    @staticmethod
    def _fake_secure(*, available=True, enabled=False, keep_encrypted=False,
                     keep_raises=False, uk_supported=True, set_enabled=None,
                     set_keep=None):
        obj = types.SimpleNamespace(
            dpapi_available=lambda: available,
            is_enabled=lambda: enabled,
            set_enabled=set_enabled or (lambda want: True),
        )

        def is_keep():
            if keep_raises:
                raise RuntimeError("read fail")
            return keep_encrypted

        obj.is_user_keep_encrypted = is_keep
        if uk_supported:
            obj.set_user_keep_encrypted = set_keep or (lambda want: True)
        return obj

    def test_privacy_user_keep_state_branches(self):
        from ui_qt.dialogs import PrivacyDialog
        # 已开启（init 里 _refresh_user_keep_state 走 on 分支）
        dlg = self._track(PrivacyDialog(None, secure_module=self._fake_secure(keep_encrypted=True),
                                        cache_module=self._fake_cache()))
        self.assertIn("已开启", dlg.user_keep_state.text())
        # 读取抛异常 → 两处兜底（init + refresh）
        dlg2 = self._track(PrivacyDialog(None, secure_module=self._fake_secure(keep_raises=True),
                                         cache_module=self._fake_cache()))
        self.assertIn("未加密", dlg2.user_keep_state.text())
        # 系统不支持 DPAPI → 两个可用态提示 + 点击直接返回
        dlg3 = self._track(PrivacyDialog(None, secure_module=self._fake_secure(available=False),
                                         cache_module=self._fake_cache()))
        self.assertIn("不支持 DPAPI", dlg3.state_label.text())
        self.assertIn("不支持 DPAPI", dlg3.user_keep_state.text())
        dlg3._on_dpapi_clicked()
        dlg3._on_user_keep_clicked()
        # 缺少 set_user_keep_encrypted 能力
        dlg4 = self._track(PrivacyDialog(None, secure_module=self._fake_secure(uk_supported=False),
                                         cache_module=self._fake_cache()))
        dlg4._on_user_keep_clicked()

    def test_privacy_dpapi_click_failure(self):
        from ui_qt.dialogs import PrivacyDialog

        def broken(_want):
            raise RuntimeError("write fail")

        dlg = self._track(PrivacyDialog(None, secure_module=self._fake_secure(set_enabled=broken),
                                        cache_module=self._fake_cache()))
        dlg.dpapi_check.setChecked(True)
        dlg._on_dpapi_clicked()
        self.assertFalse(dlg.dpapi_check.isChecked())
        self.assertIn("保存设置失败", dlg.state_label.text())

    def test_privacy_user_keep_click_failures(self):
        from ui_qt.dialogs import PrivacyDialog

        # set_user_keep_encrypted 抛异常 → 回退开关并提示
        def broken(_want):
            raise RuntimeError("write fail")

        dlg = self._track(PrivacyDialog(None, secure_module=self._fake_secure(set_keep=broken),
                                        cache_module=self._fake_cache()))
        dlg.user_keep_check.setChecked(True)
        dlg._on_user_keep_clicked()
        self.assertFalse(dlg.user_keep_check.isChecked())
        self.assertIn("保存设置失败", dlg.user_keep_state.text())

        # 转换抛异常 + 回退也抛异常 → 外层失败分支仍收口
        calls = []

        def flaky(want):
            calls.append(want)
            if len(calls) == 1:
                return True
            raise RuntimeError("rollback fail")

        dlg2 = self._track(PrivacyDialog(None, secure_module=self._fake_secure(set_keep=flaky),
                                         cache_module=self._fake_cache()))
        dlg2.user_keep_check.setChecked(True)
        with mock.patch("ui_qt.dialogs.manual_rules.convert_storage",
                        side_effect=RuntimeError("convert fail")):
            dlg2._on_user_keep_clicked()
        self.assertEqual(calls, [True, False])
        self.assertFalse(dlg2.user_keep_check.isChecked())
        self.assertIn("保存设置失败", dlg2.user_keep_state.text())

    def test_privacy_cache_edge_and_migrate(self):
        from ui_qt.dialogs import PrivacyDialog
        # 扫描缓存目录抛异常 → 返回空列表
        dlg = self._track(PrivacyDialog(None, secure_module=self._fake_secure(),
                                        cache_module=self._fake_cache(find_raises=True)))
        self.assertEqual(dlg.cache_dirs(), [])
        res = dlg.clean_all()                      # 没有缓存文件 → 提示并返回 None
        self.assertIsNone(res)
        self.assertIn("没有可清理的缓存文件", dlg.cache_label.text())
        # 迁移：取消
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=False):
            dlg.migrate_plaintext()
        # 迁移：成功（含错误计数分支）
        ok_res = {"scanned": 3, "encrypted": 2, "already": 1, "errors": 0}
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=True), \
                mock.patch("tools.secure_migrate.migrate_plaintext",
                           return_value=ok_res):
            dlg.migrate_plaintext()
        self.assertIn("转密文 2 个", dlg.last_message)
        err_res = {"scanned": 1, "encrypted": 0, "already": 0, "errors": 1}
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=True), \
                mock.patch("tools.secure_migrate.migrate_plaintext",
                           return_value=err_res):
            dlg.migrate_plaintext()
        self.assertIn("错误 1 个", dlg.last_message)
        # 迁移：底层 OSError
        with mock.patch("ui_qt.dialogs.ModalDialog.confirm", return_value=True), \
                mock.patch("tools.secure_migrate.migrate_plaintext",
                           side_effect=OSError("disk fail")):
            dlg.migrate_plaintext()
        self.assertIn("加密失败", dlg.msg_label.text())

    # ------------------------------------------------------------ About / Guide / 模型询问
    def test_about_version_import_link_errors(self):
        from ui_qt.dialogs import AboutDialog
        dlg = self._track(AboutDialog(None))      # version="" → 导入 version 模块
        self.assertEqual(dlg.windowTitle(), "关于卷见")

        class _BadUrl:
            def toString(self):
                raise RuntimeError("bad url")

        AboutDialog._open_link(_BadUrl())         # toString 抛异常 → 返回
        with mock.patch("webbrowser.open", side_effect=RuntimeError("no browser")):
            AboutDialog._open_link("https://example.invalid/x")
        AboutDialog._open_link("file:///etc/passwd")   # 非 http(s) 忽略

    def test_model_assist_prompt_ask(self):
        from ui_qt.dialogs import ModelAssistPromptDialog
        with mock.patch.object(ModelAssistPromptDialog, "exec", lambda self: 0):
            result = ModelAssistPromptDialog.ask(None, eta_text="预计 3 秒")
        self.assertEqual(result, (False, False, False))


if __name__ == "__main__":
    unittest.main()
