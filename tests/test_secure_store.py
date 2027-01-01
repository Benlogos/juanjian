# -*- coding: utf-8 -*-
"""敏感产物保护（DPAPI 透明加密）：加解密、开关、兼容明文与各调用点集成。"""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import activity_log
import secure_store
from secure_store import SecureStoreError


def _rb(path):
    with open(path, "rb") as _fh:
        return _fh.read()


def _rt(path, encoding="utf-8"):
    with open(path, encoding=encoding) as _fh:
        return _fh.read()


class _Base(unittest.TestCase):
    def setUp(self):
        self._force = secure_store.FORCE_ENABLED
        self._root = os.environ.get("MINERU_ROOT")
        self._home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        secure_store.FORCE_ENABLED = True
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        secure_store.FORCE_ENABLED = self._force
        for key, val in (("MINERU_ROOT", self._root), ("MINERU_HOME", self._home)):
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val


class CryptoUnitTests(_Base):
    def test_dpapi_roundtrip_and_envelope(self):
        if not secure_store.dpapi_available():
            self.skipTest("DPAPI 仅 Windows 可用")
        plain = "原告：张三，身份证号 440106199001011237\n第二行。"
        env = secure_store.wrap_text(plain)
        self.assertTrue(env.startswith(secure_store.MAGIC_TEXT))
        self.assertNotIn("张三", env)
        self.assertEqual(secure_store.unwrap_text(env), plain)
        self.assertEqual(secure_store.unwrap_text("普通明文"), "普通明文")

    def test_file_roundtrip_plaintext_compat_and_migration(self):
        path = os.path.join(self.tmp.name, "a.json")
        obj = {"姓名": "张三", "n": 1}
        self.assertTrue(secure_store.write_json(path, obj))
        raw = _rb(path)
        self.assertTrue(secure_store.is_encrypted_bytes(raw))
        self.assertNotIn("张三".encode("utf-8"), raw)
        self.assertEqual(secure_store.read_json(path), obj)

        # 旧明文文件直接读；再写一次自动迁移成密文
        legacy = os.path.join(self.tmp.name, "legacy.json")
        with open(legacy, "w", encoding="utf-8") as fh:
            json.dump({"old": "原文"}, fh, ensure_ascii=False)
        self.assertEqual(secure_store.read_json(legacy), {"old": "原文"})
        self.assertTrue(secure_store.write_json(legacy, {"old": "原文", "new": 2}))
        raw2 = _rb(legacy)
        self.assertTrue(secure_store.is_encrypted_bytes(raw2))
        self.assertEqual(secure_store.read_json(legacy), {"old": "原文", "new": 2})
        self.assertIsNone(secure_store.read_json(os.path.join(self.tmp.name, "missing.json")))

    def test_tamper_corrupt_and_entropy_failures(self):
        if not secure_store.dpapi_available():
            self.skipTest("DPAPI 仅 Windows 可用")
        env = secure_store.wrap_text("重要原文 12345")
        body = env[len(secure_store.MAGIC_TEXT):]
        # 改坏密文（保持 base64 合法）→ 解密失败
        chars = list(body)
        idx = next(i for i, ch in enumerate(chars) if ch not in "\n\r" and ch.isalnum())
        chars[idx] = "A" if chars[idx] != "A" else "B"
        with self.assertRaises(SecureStoreError):
            secure_store.unwrap_text(secure_store.MAGIC_TEXT + "".join(chars))
        with self.assertRaises(SecureStoreError):
            secure_store.unwrap_text(secure_store.MAGIC_TEXT + "!!!notbase64!!!")
        # 换熵（模拟别的程序/版本）→ 解不开
        with patch.object(secure_store, "ENTROPY", b"another-app-entropy"):
            other = secure_store.wrap_text("另一个熵加密的")
        with self.assertRaises(SecureStoreError):
            secure_store.unwrap_text(other)

    def test_settings_toggle_persist_and_plaintext_mode(self):
        env_home = os.path.join(self.tmp.name, "home")
        os.environ["MINERU_HOME"] = env_home
        secure_store.FORCE_ENABLED = None
        if secure_store.dpapi_available():
            self.assertTrue(secure_store.is_enabled())        # 默认开
        self.assertTrue(secure_store.set_enabled(False))
        data = json.loads(_rt(secure_store.settings_path()))
        self.assertIs(data["protect_artifacts"], False)
        self.assertFalse(secure_store.is_enabled())
        path = os.path.join(self.tmp.name, "plain.json")
        self.assertFalse(secure_store.write_json(path, {"k": "明文内容"}))
        raw = _rb(path)
        self.assertFalse(secure_store.is_encrypted_bytes(raw))
        self.assertIn("明文内容".encode("utf-8"), raw)
        self.assertEqual(secure_store.read_json(path), {"k": "明文内容"})
        self.assertTrue(secure_store.set_enabled(True))
        if secure_store.dpapi_available():
            self.assertTrue(secure_store.is_enabled())
            self.assertTrue(secure_store.write_json(path, {"k": "明文内容"}))
            self.assertTrue(secure_store.is_encrypted_bytes(_rb(path)))
            self.assertEqual(secure_store.read_json(path), {"k": "明文内容"})

    def test_append_text_and_jsonl(self):
        path = os.path.join(self.tmp.name, "log.jsonl")
        self.assertTrue(secure_store.append_text(path, "第一行"))
        self.assertTrue(secure_store.append_jsonl(path, {"a": "张三"}))
        self.assertEqual(secure_store.read_text(path), '第一行\n{"a": "张三"}\n')
        self.assertTrue(secure_store.is_encrypted_bytes(_rb(path)))


class IntegrationTests(_Base):
    def test_case_registry_encrypted_at_rest_and_loads_legacy(self):
        from entity_resolution import CaseRegistry
        path = os.path.join(self.tmp.name, "案件级实体映射.json")
        reg = CaseRegistry()
        reg.data["subjects"]["s1"] = {"canonical": "张三", "variants": ["张三"],
                                      "kind": "person", "code": "人物甲"}
        reg.save(path)
        raw = _rb(path)
        self.assertTrue(secure_store.is_encrypted_bytes(raw))
        self.assertNotIn("张三".encode("utf-8"), raw)
        loaded = CaseRegistry.load(path)
        self.assertEqual(loaded.data["subjects"]["s1"]["canonical"], "张三")
        # 旧明文映射照常读；再存转密文
        legacy = os.path.join(self.tmp.name, "legacy_map.json")
        with open(legacy, "w", encoding="utf-8") as fh:
            json.dump(reg.data, fh, ensure_ascii=False)
        again = CaseRegistry.load(legacy)
        self.assertEqual(again.data["subjects"]["s1"]["canonical"], "张三")
        again.save(legacy)
        self.assertTrue(secure_store.is_encrypted_bytes(_rb(legacy)))

    def test_ocr_store_and_export_encrypted(self):
        from ocr_reader import ReadableDocument, ReadableReviewController
        sample = ("<!-- page 1 of 1 -->\n"
                  "<table><tr><td>姓名</td><td>金额</td></tr>"
                  "<tr><td>张三</td><td>100元</td></tr></table>\n正文一段。\n")
        store = os.path.join(self.tmp.name, "校阅", "卷宗一", "OCR校阅记录.json")
        ctrl = ReadableReviewController(ReadableDocument(sample), store)
        table = next(e for e in ctrl.document.pages[1] if e["type"] == "table")
        cell = next(c for c in table["cells"] if c["display"] == "张三")
        ctrl.decide(cell["id"], "corrected", "李四")
        raw = _rb(store)
        self.assertTrue(secure_store.is_encrypted_bytes(raw))
        self.assertNotIn("张三".encode("utf-8"), raw)
        reopened = ReadableReviewController(ReadableDocument(sample), store)
        self.assertEqual(reopened.decisions[cell["id"]]["corrected"], "李四")
        out = os.path.join(self.tmp.name, "导出")
        reopened.export(out)
        for name in ("OCR校阅记录.json", "OCR校阅报告.json"):
            self.assertTrue(secure_store.is_encrypted_bytes(
                _rb(os.path.join(out, name))), name)
        report = secure_store.read_json(os.path.join(out, "OCR校阅报告.json"))
        self.assertEqual(report["corrected"], 1)
        # 旧明文校阅记录兼容读
        legacy = os.path.join(self.tmp.name, "legacy_store.json")
        with open(legacy, "w", encoding="utf-8") as fh:
            json.dump({"source_sha256": ctrl.document.sha256, "decisions": {}}, fh)
        old = ReadableReviewController(ReadableDocument(sample), legacy)
        self.assertEqual(old.decisions, {})

    def test_activity_log_encrypted_and_legacy_plaintext(self):
        os.environ["MINERU_ROOT"] = self.tmp.name
        os.environ["MINERU_HOME"] = os.path.join(self.tmp.name, "home")
        old_enabled = activity_log.ENABLED
        activity_log.ENABLED = True
        try:
            activity_log.record("解析", "案卷.pdf", "完成", {"原文": "张三"})
            path = activity_log.log_path()
            raw = _rb(path)
            self.assertTrue(secure_store.is_encrypted_bytes(raw))
            self.assertNotIn("张三".encode("utf-8"), raw)
            recs = activity_log.load_records()
            self.assertEqual(recs[0]["title"], "案卷.pdf")
            # 旧明文记录：照常读；追加新记录后转密文并保留旧条目
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"kind": "脱敏", "title": "旧.md", "summary": "",
                                     "details": {}, "time": "1"}) + "\n")
                fh.write("{bad\n")
            legacy_recs = activity_log.load_records()
            self.assertEqual([r["title"] for r in legacy_recs], ["旧.md"])
            activity_log.record("OCR校阅", "卷宗一", "已导出")
            self.assertTrue(secure_store.is_encrypted_bytes(_rb(path)))
            titles = [r["title"] for r in activity_log.load_records()]
            self.assertIn("旧.md", titles)
            self.assertIn("卷宗一", titles)
        finally:
            activity_log.ENABLED = old_enabled

    def test_trial_recorder_encrypted(self):
        from review_recorder import TrialRecorder
        rec = TrialRecorder(os.path.join(self.tmp.name, "复核"))
        rec.record("session_started", md="案卷.md", note="张三")
        p = rec.snapshot("initial_candidates", {"pending": [{"left": "张三"}]})
        raw_ev = _rb(rec.events_path)
        raw_snap = _rb(p)
        self.assertTrue(secure_store.is_encrypted_bytes(raw_ev))
        self.assertTrue(secure_store.is_encrypted_bytes(raw_snap))
        self.assertNotIn("张三".encode("utf-8"), raw_ev + raw_snap)
        line = json.loads(secure_store.read_text(rec.events_path).strip())
        self.assertEqual(line["event"], "session_started")
        self.assertEqual(secure_store.read_json(p)["pending"][0]["left"], "张三")

    def test_trial_recorder_write_failure_never_raises(self):
        """第二轮审查 P3-2：试验记录是旁路，写失败只记 last_error，不打断复核主流程。"""
        from review_recorder import TrialRecorder
        rec = TrialRecorder(os.path.join(self.tmp.name, "复核"))
        with patch.object(secure_store, "append_jsonl", side_effect=OSError("disk full")), \
                patch.object(secure_store, "write_json", side_effect=SecureStoreError("dpapi down")):
            rec.record("group_decision", left="甲", right="乙")     # 不抛
            self.assertIn("disk full", rec.last_error)
            p = rec.snapshot("x", {"a": 1})                          # 不抛，仍返回目标路径
            self.assertTrue(p.endswith("x.json"))
            self.assertIn("dpapi down", rec.last_error)
        # 控制器层面：记录器坏掉时 decide() 照常完成并更新 dirty
        from ui_qt.entity_review import demo_documents
        from review_controller import ReviewController
        ctrl = ReviewController(recorder=rec)
        ctrl.set_documents(demo_documents())
        while ctrl.candidates:
            cand = ctrl.candidates[0]
            decision = "identity_same" if cand["status"] == "split_review" else "separate"
            with patch.object(secure_store, "append_jsonl", side_effect=OSError("disk full")), \
                    patch.object(secure_store, "write_json", side_effect=OSError("disk full")):
                ctrl.decide(cand, decision)
        self.assertIsNotNone(ctrl.prepared)
        self.assertEqual(ctrl.candidates, [])


if __name__ == "__main__":
    unittest.main()
