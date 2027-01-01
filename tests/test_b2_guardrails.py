# -*- coding: utf-8 -*-
"""B2 工程护栏回归：单入口/版本单一来源/静态门禁/线程快照/异步代际/工具卫生。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import version


def _text(path):
    with open(path, encoding="utf-8") as _fh:
        return _fh.read()


class StaticGateTests(unittest.TestCase):
    def test_static_checks_pass(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "static_checks.py")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=ROOT, timeout=120)
        self.assertEqual(r.returncode, 0, (r.stdout or "") + (r.stderr or ""))
        self.assertIn("通过", r.stdout or "")

    def test_static_checks_reject_string_constant_usage_and_local_unused_import(self):
        """第二轮审查：字符串常量不再算「使用了导入」；函数内未用 import 也查。"""
        import tempfile
        from tools import static_checks as sc
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.py")

            def _w(body):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(body)

            _w('import json\nx = "json"\n')
            issues = sc.check_file(path)
            self.assertTrue(any("json" in i["detail"] for i in issues), issues)
            _w('import json\n__all__ = ["json"]\n')
            self.assertEqual(sc.check_file(path), [])
            _w("def f():\n    import os\n    return 1\n")
            issues = sc.check_file(path)
            self.assertTrue(any("os" in i["detail"] for i in issues), issues)
            _w("def f():\n    import os\n    return os.sep\n")
            self.assertEqual(sc.check_file(path), [])
            _w("def f():\n    import os  # noqa\n    return 1\n")
            self.assertEqual(sc.check_file(path), [])
            # if TYPE_CHECKING 块里的 import 也要查：注解里用到算使用，未用要报
            _w("from typing import TYPE_CHECKING\n"
               "if TYPE_CHECKING:\n    from pathlib import Path\n\n"
               "def f(x: 'Path') -> None:\n    return None\n")
            self.assertEqual(sc.check_file(path), [])
            _w("from typing import TYPE_CHECKING\n"
               "if TYPE_CHECKING:\n    from pathlib import Path\n")
            issues = sc.check_file(path)
            self.assertTrue(any("Path" in i["detail"] for i in issues), issues)

    def test_pyproject_has_quality_gate_config(self):
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as handle:
            cfg = tomllib.load(handle)
        self.assertIn("ruff", cfg.get("tool", {}))
        self.assertIn("mypy", cfg.get("tool", {}))
        self.assertIn("coverage", cfg.get("tool", {}))
        self.assertEqual(cfg["project"]["requires-python"], ">=3.11,<3.15")

    def test_mypy_covers_service_layer_files(self):
        """P1 棘轮：mypy 文件名单只加不减——juanjian_app 服务层 12 个模块在列且严格模式。"""
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as handle:
            cfg = tomllib.load(handle)
        tool = cfg.get("tool", {}).get("mypy", {})
        files = list(tool.get("files", []))
        for mod in ("paths.py", "fsutil.py", "version.py",
                    "juanjian_app/__init__.py", "juanjian_app/lifecycle.py",
                    "juanjian_app/manual_rules.py", "juanjian_app/detars_service.py"):
            self.assertIn(mod, files)
        self.assertGreaterEqual(len([f for f in files if f.startswith("juanjian_app/")]), 12)
        strict = [o for o in tool.get("overrides", [])
                  if "juanjian_app.*" in (o.get("module") or [])]
        self.assertTrue(strict, "缺少 juanjian_app.* 的 mypy override")
        self.assertIs(strict[0].get("disallow_untyped_defs"), True)

    def test_version_single_source(self):
        self.assertRegex(version.__version__, r"^v\d+\.\d+")
        # 版本号只从 version.py 读：其它顶层模块不得另写一份 APP_VER / __version__ 字面量
        for name in os.listdir(ROOT):
            if not name.endswith(".py") or name == "version.py":
                continue
            src = _text(os.path.join(ROOT, name))
            self.assertNotRegex(src, r'(?m)^(?:APP_VER|__version__)\s*=\s*"v', name)

    def test_main_is_qt_only_entry(self):
        src = _text(os.path.join(ROOT, "main.py"))
        self.assertIn("ui_qt.main_window", src)
        self.assertNotIn("import mineru_gui", src)
        self.assertNotIn("mineru_gui.main()", src)
        self.assertNotIn("mineru_gui.py", _text(os.path.join(ROOT, "tools", "install_offline.py")))
        import main as entry
        self.assertEqual(entry.choose_ui(["--ui", "tk"]), "qt")
        self.assertEqual(entry.choose_ui([]), "qt")
        self.assertTrue(entry.legacy_tk_requested(["--ui", "tk"]))
        self.assertFalse(entry.legacy_tk_requested(["--ui", "qt"]))

    def test_eval_identity_pipe_output_is_utf8(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "eval_identity.py"), "--json"],
                           capture_output=True, cwd=ROOT, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = r.stdout.decode("utf-8")            # 严格 UTF-8 解码（旧实现是 cp936）
        self.assertIn('"cases"', text)
        r2 = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "eval_identity.py")],
                            capture_output=True, cwd=ROOT, timeout=120)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("多案件身份级评测", r2.stdout.decode("utf-8"))

    def test_model_hash_manifest_shape(self):
        with open(os.path.join(ROOT, "tools", "detars_sha256.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        files = data["files"]
        self.assertIn("encoder.onnx.data", files)
        for name, digest in files.items():
            self.assertRegex(digest, r"^[0-9a-f]{64}$", name)

    def test_install_offline_sensitive_patterns(self):
        from tools import install_offline
        self.assertTrue(install_offline._is_sensitive_name("案件级实体映射.json"))
        self.assertTrue(install_offline._is_sensitive_name("卷宗.脱敏-标准.md"))
        self.assertTrue(install_offline._is_sensitive_name("a.gold.json"))
        self.assertFalse(install_offline._is_sensitive_name("README.md"))
        # 第二轮审查 P1-11：改成顶层真白名单（只列允许的，eval/未知目录天然不带）
        self.assertNotIn("eval", install_offline._TOP_ALLOW_DIRS)
        self.assertIn("env", install_offline._TOP_ALLOW_DIRS)
        self.assertIn("home", install_offline._TOP_ALLOW_DIRS)
        self.assertTrue(install_offline._is_sensitive_name("user_keep.txt"))
        self.assertTrue(install_offline._is_sensitive_name("卷.detars.json"))
        self.assertTrue(install_offline._is_sensitive_name("卷.detars.json.part.jsonl"))

    def test_install_offline_allowlist_excludes_unknown_and_restricts_home(self):
        """第二轮审查 P1-11：顶层真白名单 + home 只带 models 与白名单配置。"""
        import tempfile
        from tools import install_offline
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            dst = os.path.join(tmp, "dst")

            def _w(rel, data=b"x"):
                full = os.path.join(src, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as handle:
                    handle.write(data)

            _w("main.py")
            _w("home/config.yaml")
            _w("home/界面设置.json")
            _w("home/models/m.onnx")
            _w("home/cache/page.png")
            _w("home/doclib/parsed/ocr.txt")
            _w("home/logs/l.log")
            _w("home/notes.md")
            _w("案件材料/笔录.docx")
            _w("user_keep.txt")
            _w("eval/a.py")
            self.assertTrue(install_offline._copy_tree(src, dst))
            self.assertTrue(os.path.isfile(os.path.join(dst, "main.py")))
            self.assertTrue(os.path.isfile(os.path.join(dst, "home", "config.yaml")))
            self.assertTrue(os.path.isfile(os.path.join(dst, "home", "界面设置.json")))
            self.assertTrue(os.path.isfile(os.path.join(dst, "home", "models", "m.onnx")))
            for bad in ("案件材料", "user_keep.txt", "eval",
                        os.path.join("home", "cache"), os.path.join("home", "doclib"),
                        os.path.join("home", "logs"), os.path.join("home", "notes.md")):
                self.assertFalse(os.path.exists(os.path.join(dst, bad)), bad)

    def test_install_offline_allowlist_keeps_pyside6_and_qt_plugins(self):
        """离线安装 allowlist 必须带上 PySide6 包与 Qt 插件（Phase 6：含 PySide6 的离线包验收）。"""
        import tempfile
        from tools import install_offline
        self.assertIn("env", install_offline._TOP_ALLOW_DIRS)
        for name in ("qwindows.dll", "qsvg.dll", "qmodernwindowsstyle.dll", "QtCore.pyd",
                     "QtWidgets.pyd", "QtSvg.pyd"):
            self.assertFalse(install_offline._is_sensitive_name(name), name)
        self.assertFalse(any(d in install_offline._SENSITIVE_DIRS
                             for d in ("PySide6", "shiboken6", "platforms", "imageformats",
                                       "styles", "iconengines", "plugins")))
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            dst = os.path.join(tmp, "dst")
            for rel in (os.path.join("env", "Lib", "site-packages", "PySide6", "QtCore.pyd"),
                        os.path.join("env", "Lib", "site-packages", "PySide6", "plugins",
                                     "platforms", "qwindows.dll"),
                        os.path.join("env", "Lib", "site-packages", "shiboken6", "__init__.py")):
                full = os.path.join(src, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(b"x")
            # 敏感产物与开发目录不得被复制
            os.makedirs(os.path.join(src, "速查"))
            with open(os.path.join(src, "速查", "索引.sqlite"), "wb") as fh:
                fh.write(b"x")
            with open(os.path.join(src, "案件级实体映射.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            os.makedirs(os.path.join(src, "eval"))
            self.assertTrue(install_offline._copy_tree(src, dst))
            for rel in (os.path.join("env", "Lib", "site-packages", "PySide6", "QtCore.pyd"),
                        os.path.join("env", "Lib", "site-packages", "PySide6", "plugins",
                                     "platforms", "qwindows.dll"),
                        os.path.join("env", "Lib", "site-packages", "shiboken6", "__init__.py")):
                self.assertTrue(os.path.isfile(os.path.join(dst, rel)), rel)
            self.assertFalse(os.path.exists(os.path.join(dst, "速查")))
            self.assertFalse(os.path.exists(os.path.join(dst, "案件级实体映射.json")))
            self.assertFalse(os.path.exists(os.path.join(dst, "eval")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
