# -*- coding: utf-8 -*-
"""B3-2 体验细节：快捷方式参数化 + EncodedCommand。"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import make_shortcut


class MakeShortcutTests(unittest.TestCase):
    def test_spec_parameterized_and_script_encoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "卷'见 安装 目录")
            os.makedirs(os.path.join(root, "env", "Scripts"))
            pyw = os.path.join(root, "env", "Scripts", "pythonw.exe")
            open(pyw, "wb").close()
            open(os.path.join(root, "main.py"), "w").close()
            spec = make_shortcut.build_spec(root=root, desktop=tmp, lnk_name="卷'见.lnk")
            self.assertEqual(spec["target"], pyw)
            self.assertEqual(spec["lnk"], os.path.join(tmp, "卷'见.lnk"))
            script = make_shortcut.build_ps_script(spec)
            self.assertIn("卷''见.lnk", script)          # 单引号双写转义
            self.assertIn("卷''见 安装 目录", script)
            enc = make_shortcut.encode_ps(script)
            self.assertEqual(base64.b64decode(enc).decode("utf-16le"), script)
            captured = {}

            def fake_run(cmd, **kw):
                captured["cmd"] = cmd
                captured["kw"] = kw
                return SimpleNamespace(stdout="OK", stderr="", returncode=0)

            make_shortcut.run_ps_script(script, runner=fake_run)
            cmd = captured["cmd"]
            self.assertIn("-EncodedCommand", cmd)
            idx = cmd.index("-EncodedCommand")
            self.assertEqual(base64.b64decode(cmd[idx + 1]).decode("utf-16le"), script)
            self.assertNotIn("-Command", cmd)            # 不走易被拆坏的内联 -Command

    def test_main_dry_run_is_side_effect_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "安装")
            os.makedirs(os.path.join(root, "env", "Scripts"))
            open(os.path.join(root, "env", "Scripts", "pythonw.exe"), "wb").close()
            open(os.path.join(root, "main.py"), "w").close()
            import contextlib
            import io
            with patch("make_shortcut.create_shortcut") as create, \
                    contextlib.redirect_stdout(io.StringIO()):
                rc = make_shortcut.main(["--root", root, "--desktop-dir", tmp, "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertFalse(create.called)


if __name__ == "__main__":
    unittest.main(verbosity=2)
