# -*- coding: utf-8 -*-
"""DPAPI 保护边界（B1-6）：明文备份转密文、状态文件/事件日志加密、一键迁移与清理入口。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import secure_store
import entity_resolution
from tools import secure_migrate


def _rb(path):
    with open(path, "rb") as _fh:
        return _fh.read()


def _rt(path, encoding="utf-8"):
    with open(path, encoding=encoding) as _fh:
        return _fh.read()


class BackupEncryptionTests(unittest.TestCase):
    def test_plaintext_mapping_backup_is_written_encrypted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "案件级实体映射.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"subjects": {"s1": "测试"}}')
            with patch.object(secure_store, "FORCE_ENABLED", True):
                backup = entity_resolution.backup_existing(path)
            self.assertTrue(backup and os.path.isfile(backup))
            with open(backup, "rb") as handle:
                raw = handle.read()
            self.assertTrue(secure_store.is_encrypted_bytes(raw),
                            "旧明文映射的备份不得以明文留在 备份/")
            self.assertEqual(secure_store.read_text(backup),
                             '{"subjects": {"s1": "测试"}}')
            # 原文件不动（备份函数只读原文件）
            with open(path, encoding="utf-8") as handle:
                self.assertIn("测试", handle.read())

    def test_encrypted_mapping_backup_stays_ciphertext(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "案件级实体映射.json")
            with patch.object(secure_store, "FORCE_ENABLED", True):
                secure_store.write_text(path, '{"a": 1}', encrypt=True)
                backup = entity_resolution.backup_existing(path)
            with open(backup, "rb") as handle:
                raw = handle.read()
            self.assertTrue(secure_store.is_encrypted_bytes(raw))
            self.assertEqual(secure_store.read_text(backup), '{"a": 1}')


class OcrEventsProtectionTests(unittest.TestCase):
    SAMPLE = ("<!-- page 1 of 1 -->\n第一段正文。\n<table><tr><td>甲</td><td>乙</td></tr></table>\n")

    def test_events_log_is_encrypted_and_write_failure_does_not_break_decide(self):
        import ocr_review
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "校阅", "OCR校阅记录.json")
            document = ocr_review.OcrDocument(self.SAMPLE)
            controller = ocr_review.OcrReviewController(document, store)
            first = document.pages[0].blocks[0].block_id
            with patch.object(secure_store, "FORCE_ENABLED", True):
                controller.decide(first, "accepted")
                events = controller.events_path
                with open(events, "rb") as handle:
                    self.assertTrue(secure_store.is_encrypted_bytes(handle.read()))
                text = secure_store.read_text(events)
                self.assertIn("block_decision", text)
                # 事件日志写失败不影响已经完成的决策（decide/save 成功）
                with patch.object(secure_store, "append_text",
                                  side_effect=RuntimeError("disk full")):
                    controller.decide(first, "accepted")
                self.assertEqual(controller.decisions[first]["status"], "accepted")
                self.assertTrue(os.path.isfile(store))


class QuickFindStateProtectionTests(unittest.TestCase):
    """Qt 速查的 _save_state/_load_state 走 secure_store.write_json/read_json：密文落盘 + 旧明文兼容。"""

    def test_quickfind_state_is_encrypted_and_legacy_plaintext_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "quickfind_state.json")
            root_dir = os.path.join(tmp, "卷A")
            os.makedirs(root_dir)
            with patch.object(secure_store, "FORCE_ENABLED", True):
                secure_store.write_json(state_path, {
                    "recent_roots": [root_dir], "compare_follow": False})
                with open(state_path, "rb") as handle:
                    self.assertTrue(secure_store.is_encrypted_bytes(handle.read()))
            data = secure_store.read_json(state_path, None)
            self.assertEqual(data["recent_roots"], [root_dir])
            self.assertFalse(data["compare_follow"])
            # 旧明文状态仍能读（迁移零操作）
            legacy = os.path.join(tmp, "legacy_state.json")
            with open(legacy, "w", encoding="utf-8") as handle:
                handle.write('{"recent_roots": ["F:/旧案卷"], "compare_follow": true}')
            old = secure_store.read_json(legacy, None)
            self.assertEqual(old["recent_roots"], ["F:/旧案卷"])
            self.assertTrue(old["compare_follow"])


class MigrateToolTests(unittest.TestCase):
    def test_migrate_plaintext_dry_run_then_encrypt_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "case")
            os.makedirs(os.path.join(root, "sub"))
            p1 = os.path.join(root, "workbench_state.json")
            p2 = os.path.join(root, "sub", "events.jsonl")
            for p, txt in ((p1, '{"view": "parse"}'), (p2, '{"event": "x"}\n')):
                with open(p, "w", encoding="utf-8") as handle:
                    handle.write(txt)
            raw_before = {p: _rb(p).decode("utf-8") for p in (p1, p2)}
            with open(os.path.join(root, "readme.txt"), "w", encoding="utf-8") as handle:
                handle.write("not sensitive name")
            with patch.object(secure_store, "FORCE_ENABLED", True):
                dry = secure_migrate.migrate_plaintext([root], dry_run=True)
                self.assertEqual((dry["scanned"], dry["encrypted"], dry["already"]), (2, 2, 0))
                with open(p1, encoding="utf-8") as handle:
                    self.assertIn('"view"', handle.read())     # dry-run 不改
                res = secure_migrate.migrate_plaintext([root])
                self.assertEqual((res["encrypted"], res["already"], res["errors"]), (2, 0, 0))
                for p in (p1, p2):
                    with open(p, "rb") as handle:
                        self.assertTrue(secure_store.is_encrypted_bytes(handle.read()))
                self.assertEqual(secure_store.read_text(p1), raw_before[p1])
                self.assertEqual(secure_store.read_text(p2), raw_before[p2])
                again = secure_migrate.migrate_plaintext([root])
                self.assertEqual((again["encrypted"], again["already"], again["errors"]),
                                 (0, 2, 0))

    def test_clean_caches_and_purge_quickfind(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 造 校阅/<文书>/页面缓存 与 速查/{索引.sqlite, 文本/x.md, 页面缓存/d/page.png}
            cache_dir = os.path.join(tmp, "案A", "校阅", "卷宗一", "页面缓存")
            os.makedirs(cache_dir)
            cache_file = os.path.join(cache_dir, "page_0001.png")
            with open(cache_file, "wb") as handle:
                handle.write(b"png")
            res = secure_migrate.clean_caches([tmp], days=0, delete_all=True)
            self.assertEqual(res["removed"], 1)
            self.assertFalse(os.path.exists(cache_file))

            qf_dir = os.path.join(tmp, "案B", "速查")
            os.makedirs(os.path.join(qf_dir, "文本"))
            os.makedirs(os.path.join(qf_dir, "页面缓存", "d1"))
            for rel in ("索引.sqlite", os.path.join("文本", "a.md"),
                        os.path.join("页面缓存", "d1", "page_0001@2.0.png")):
                with open(os.path.join(qf_dir, rel), "wb") as handle:
                    handle.write(b"x" * 10)
            q = secure_migrate.purge_quickfind([os.path.join(tmp, "案B")])
            self.assertEqual(q["removed_files"], 3)
            self.assertEqual(os.listdir(qf_dir), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
