# -*- coding: utf-8 -*-
"""安全边界：DeTars 候选/断点 DPAPI 透明加密 + user_keep.txt 可选加密（默认明文）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except Exception:
    HAS_QT = False

import detars_bridge as B
import detars_cli as CLI
import secure_store
from juanjian_app import detars_service as app_detars
from juanjian_app import manual_rules


class _HomeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home, exist_ok=True)
        self._env = mock.patch.dict(os.environ, {"MINERU_HOME": self.home})
        self._env.start()
        secure_store.FORCE_ENABLED = None

    def tearDown(self):
        secure_store.FORCE_ENABLED = None
        self._env.stop()
        self.tmp.cleanup()


class DetarsEncryptionTests(_HomeBase):
    def test_candidate_save_load_encrypted_and_legacy_plaintext(self):
        out = os.path.join(self.tmp.name, "卷宗.detars.json")
        spans = [{"label": "PERSON", "text": "张三丰", "start": 0, "end": 3, "score": 0.9}]
        if secure_store.dpapi_available():
            self.assertTrue(secure_store.set_enabled(True))
            B.save(spans, out)
            with open(out, "rb") as fh:
                raw = fh.read()
            self.assertTrue(secure_store.is_encrypted_bytes(raw), "候选文件应 DPAPI 加密")
            self.assertNotIn("张三丰".encode("utf-8"), raw)
            cand = B.load(out)
            self.assertIsInstance(cand, dict)
            self.assertEqual(cand["auto"][0]["raw"], "张三丰")
        # 旧明文候选兼容读取
        legacy = os.path.join(self.tmp.name, "旧.detars.json")
        with open(legacy, "w", encoding="utf-8") as fh:
            json.dump({"auto": [{"raw": "李四", "kind": "person"}], "review": []}, fh,
                      ensure_ascii=False)
        self.assertEqual(B.load(legacy)["auto"][0]["raw"], "李四")
        # 关闭保护：写明文，读仍正常
        self.assertTrue(secure_store.set_enabled(False))
        out2 = os.path.join(self.tmp.name, "明文.detars.json")
        B.save(spans, out2)
        with open(out2, "rb") as fh:
            raw2 = fh.read()
        self.assertFalse(secure_store.is_encrypted_bytes(raw2))
        self.assertIn("张三丰".encode("utf-8"), raw2)
        self.assertEqual(B.load(out2)["auto"][0]["raw"], "张三丰")
        self.assertIsNone(B.load(os.path.join(self.tmp.name, "nope.detars.json")))

    def test_part_line_and_progress_encrypted_with_legacy_mix_resume(self):
        span = {"label": "PERSON", "text": "李四", "start": 0, "end": 2, "score": 0.9, "seg": 0}
        if secure_store.dpapi_available():
            self.assertTrue(secure_store.set_enabled(True))
            enc = B.encode_part_line(span)
            self.assertTrue(enc.startswith(B.PART_LINE_PREFIX))
            self.assertNotIn("李四", enc)
            self.assertEqual(B.decode_part_line(enc), span)
        # 旧明文行始终可读（与密文行混用）
        self.assertEqual(B.decode_part_line(json.dumps(span, ensure_ascii=False)), span)
        self.assertIsNone(B.decode_part_line("   "))

        td = self.tmp.name
        text = ("李四" + "甲" * 90 + "\n") * 3
        chunk = 80
        chunks = CLI.split_chunks(text, chunk)
        md_sha = CLI._md_sha256(text)
        prog = os.path.join(td, "a.progress")
        part = os.path.join(td, "a.part.jsonl")
        with open(part, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(span, ensure_ascii=False) + "\n")   # 旧明文行
            fh.write(B.encode_part_line(span))                        # 新（可能密文）行
        CLI._write_progress(prog, {"version": 2, "md_sha256": md_sha,
                                   "chunk_chars": chunk, "total": len(chunks),
                                   "done": 1, "part_lines": 2})
        if secure_store.dpapi_available():
            with open(prog, "rb") as fh:
                self.assertTrue(secure_store.is_encrypted_bytes(fh.read()))
            self.assertIn("md_sha256", secure_store.read_text(prog))
        done, spans, invalid = CLI._load_resumed(
            prog, part, md_sha=md_sha, chunk=chunk, total=len(chunks), text=text)
        self.assertEqual(invalid, "")
        self.assertEqual(done, 1)
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["text"], "李四")

        # candidate_info 也能读加密断点进度
        md = os.path.join(td, "卷宗.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(text)
        prog2 = md[:-3] + ".detars.json.progress"
        CLI._write_progress(prog2, {"version": 2, "md_sha256": md_sha,
                                    "chunk_chars": chunk, "total": len(chunks),
                                    "done": 3, "part_lines": 0})

        class _Bridge:
            def env_status(self):
                return True, ""

            def candidate_path(self, md_path):
                return md_path[:-3] + ".detars.json"

            def load_for(self, md_path):
                return None

        info = app_detars.candidate_info(md, _Bridge())
        self.assertEqual(info["progress_pct"], 3)

    def test_progress_plaintext_when_protection_off(self):
        prog = os.path.join(self.tmp.name, "b.progress")
        self.assertTrue(secure_store.set_enabled(False))
        CLI._write_progress(prog, {"version": 2, "done": 2})
        with open(prog, encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith("{"))
        self.assertEqual(CLI._read_progress(prog)["done"], 2)

    def test_migrate_plaintext_encrypts_old_detars_files(self):
        if not secure_store.dpapi_available():
            self.skipTest("DPAPI 仅 Windows 可用")
        from tools import secure_migrate
        self.assertTrue(secure_store.set_enabled(False))
        root = os.path.join(self.tmp.name, "案卷")
        os.makedirs(root)
        cand_path = os.path.join(root, "卷.detars.json")
        prog_path = cand_path + ".progress"
        part_path = cand_path + ".part.jsonl"
        with open(cand_path, "w", encoding="utf-8") as fh:
            json.dump({"auto": [{"raw": "李四", "kind": "person"}], "review": []},
                      fh, ensure_ascii=False)
        with open(prog_path, "w", encoding="utf-8") as fh:
            json.dump({"version": 2, "md_sha256": "x", "chunk_chars": 80,
                       "total": 2, "done": 1, "part_lines": 1}, fh)
        with open(part_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"label": "PERSON", "text": "李四"}, ensure_ascii=False) + "\n")
        res = secure_migrate.migrate_plaintext([root])
        self.assertEqual((res["encrypted"], res["errors"]), (3, 0), res)
        with open(cand_path, "rb") as fh:
            self.assertTrue(secure_store.is_encrypted_bytes(fh.read()))
        self.assertEqual(B.load(cand_path)["auto"][0]["raw"], "李四")
        self.assertEqual(CLI._read_progress(prog_path)["done"], 1)
        with open(part_path, encoding="utf-8") as fh:
            line = fh.readline()
        self.assertTrue(line.startswith(B.PART_LINE_PREFIX))
        self.assertEqual(B.decode_part_line(line)["text"], "李四")
        res2 = secure_migrate.migrate_plaintext([root])
        self.assertEqual((res2["encrypted"], res2["already"], res2["errors"]), (0, 3, 0), res2)


class UserKeepEncryptionTests(_HomeBase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.tmp.name, "user_keep.txt")
        self.items = manual_rules.normalize_items([
            {"term": "张三", "action": "keep"},
            {"term": "某公司", "action": "as", "repl": "某单位"},
        ])

    def _raw(self, path=None):
        with open(path or self.path, "rb") as fh:
            return fh.read()

    def test_default_plaintext_even_when_artifact_protection_on(self):
        self.assertTrue(secure_store.set_enabled(True))
        self.assertFalse(secure_store.is_user_keep_encrypted(), "手工清单默认不加密")
        self.assertTrue(manual_rules.save_rules(self.items, self.path))
        raw = self._raw()
        self.assertFalse(secure_store.is_encrypted_bytes(raw))
        self.assertIn("张三".encode("utf-8"), raw)
        self.assertEqual(manual_rules.load_rules(self.path), self.items)

    def test_optional_encryption_toggle_converts_file_and_roundtrips(self):
        if not secure_store.dpapi_available():
            self.skipTest("DPAPI 仅 Windows 可用")
        self.assertTrue(manual_rules.save_rules(self.items, self.path))
        self.assertTrue(secure_store.set_user_keep_encrypted(True))
        self.assertTrue(secure_store.is_user_keep_encrypted())
        # 即使通用「保护产物」总开关关着，手工清单独立加密开关仍生效
        self.assertTrue(secure_store.set_enabled(False))
        self.assertTrue(manual_rules.convert_storage(True, self.path))
        raw = self._raw()
        self.assertTrue(secure_store.is_encrypted_bytes(raw))
        self.assertNotIn("张三".encode("utf-8"), raw)
        self.assertEqual(manual_rules.load_rules(self.path), self.items)
        # 开启状态下后续保存仍写密文
        self.assertTrue(manual_rules.save_rules(self.items[:1], self.path))
        self.assertTrue(secure_store.is_encrypted_bytes(self._raw()))
        self.assertEqual(manual_rules.load_rules(self.path), self.items[:1])
        # 关闭加密并转回明文
        self.assertTrue(secure_store.set_user_keep_encrypted(False))
        self.assertTrue(manual_rules.convert_storage(False, self.path))
        raw2 = self._raw()
        self.assertFalse(secure_store.is_encrypted_bytes(raw2))
        self.assertIn("张三".encode("utf-8"), raw2)
        self.assertEqual(manual_rules.load_rules(self.path), self.items[:1])


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class PrivacyDialogUserKeepTests(_HomeBase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def test_dialog_toggle_encrypts_and_restores_user_keep_file(self):
        if not secure_store.dpapi_available():
            self.skipTest("DPAPI 仅 Windows 可用")
        from ui_qt.dialogs import PrivacyDialog
        path = os.path.join(self.tmp.name, "user_keep.txt")
        items = manual_rules.normalize_items([{"term": "王五", "action": "keep"}])
        self.assertTrue(manual_rules.save_rules(items, path))
        with mock.patch.object(manual_rules, "default_path", return_value=path):
            dlg = PrivacyDialog(None)
            self.assertTrue(dlg.user_keep_check.isEnabled())
            self.assertFalse(dlg.user_keep_check.isChecked())
            self.assertIn("未加密", dlg.user_keep_state.text())
            dlg.user_keep_check.setChecked(True)
            dlg._on_user_keep_clicked()
            self.assertTrue(secure_store.is_user_keep_encrypted())
            self.assertTrue(secure_store.is_encrypted_bytes(self._raw(path)))
            self.assertIn("已开启", dlg.last_message)
            self.assertEqual(manual_rules.load_rules(path), items)
            dlg.user_keep_check.setChecked(False)
            dlg._on_user_keep_clicked()
            self.assertFalse(secure_store.is_user_keep_encrypted())
            self.assertFalse(secure_store.is_encrypted_bytes(self._raw(path)))
            self.assertIn("已关闭", dlg.last_message)
            self.assertEqual(manual_rules.load_rules(path), items)
            dlg.close()
            dlg.deleteLater()

    def _raw(self, path):
        with open(path, "rb") as fh:
            return fh.read()


if __name__ == "__main__":
    unittest.main()
