# -*- coding: utf-8 -*-
"""数据目录解析统一（B0-5）：MINERU_HOME 唯一语义。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import activity_log
import paths
import secure_store


class PathsTests(unittest.TestCase):
    def test_home_prefers_env_and_root_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = os.path.join(tmp, "root")
            home_dir = os.path.join(tmp, "custom-home")
            with patch.dict(os.environ, {"MINERU_ROOT": root_dir, "MINERU_HOME": home_dir},
                            clear=False):
                self.assertEqual(paths.root_dir(), root_dir)
                self.assertEqual(paths.home_dir(), home_dir)
                self.assertEqual(paths.log_dir(), os.path.join(home_dir, "logs"))

    def test_home_falls_back_to_root_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = os.path.join(tmp, "root")
            env = {"MINERU_ROOT": root_dir}
            with patch.dict(os.environ, env, clear=False):
                os.environ.pop("MINERU_HOME", None)
                self.assertEqual(paths.home_dir(), os.path.join(root_dir, "home"))

    def test_callers_share_the_same_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home_dir = os.path.join(tmp, "home")
            with patch.dict(os.environ, {"MINERU_HOME": home_dir,
                                         "MINERU_ROOT": os.path.join(tmp, "root")},
                            clear=False):
                self.assertEqual(activity_log.home_dir(), home_dir)
                self.assertTrue(activity_log.log_path().startswith(home_dir))
                self.assertTrue(secure_store.settings_path().startswith(home_dir))

    def test_mineru_core_respects_home_env_at_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            home_dir = os.path.join(tmp, "isolated-home")
            env = dict(os.environ)
            env["MINERU_HOME"] = home_dir
            env["MINERU_ROOT"] = ROOT
            code = ("import mineru_core, json; "
                    "print(json.dumps({'home': mineru_core.MINERU_HOME, "
                    "'log': mineru_core.LOG_DIR}))")
            out = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT,
                                          env=env, text=True).strip().splitlines()[-1]
            import json
            data = json.loads(out)
            self.assertEqual(os.path.normcase(os.path.abspath(data["home"])),
                             os.path.normcase(os.path.abspath(home_dir)))
            self.assertEqual(os.path.normcase(os.path.abspath(data["log"])),
                             os.path.normcase(os.path.join(home_dir, "logs")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
