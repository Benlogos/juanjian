# -*- coding: utf-8 -*-
"""操作记录：落盘/筛选/裁剪。"""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import activity_log


def _rb(path):
    with open(path, "rb") as _fh:
        return _fh.read()


def _rt(path, encoding="utf-8"):
    with open(path, encoding=encoding) as _fh:
        return _fh.read()


class _EnvMixin(unittest.TestCase):
    def setUp(self):
        self._old_enabled = activity_log.ENABLED
        self._old_root = os.environ.get("MINERU_ROOT")
        self._old_home = os.environ.get("MINERU_HOME")
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MINERU_ROOT"] = self.tmp.name
        os.environ["MINERU_HOME"] = os.path.join(self.tmp.name, "home")
        activity_log.ENABLED = True

    def tearDown(self):
        activity_log.ENABLED = self._old_enabled
        if self._old_root is None:
            os.environ.pop("MINERU_ROOT", None)
        else:
            os.environ["MINERU_ROOT"] = self._old_root
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        self.tmp.cleanup()


class ActivityLogTests(_EnvMixin):
    def test_record_and_load_newest_first_and_filter(self):
        activity_log.record("解析", "a.pdf", "完成", {"源文件": "x/a.pdf"}, ts="2026-12-28T10:00:00+08:00")
        activity_log.record("脱敏", "a.md", "2 处替换", {"产物": "out/a.md"}, ts="2026-12-28T10:05:00+08:00")
        activity_log.record("OCR校阅", "a", "本次修正 1 处",
                            {"修改明细": ["第 1 页 e1：原「张」→ 改「章」"]},
                            ts="2026-12-28T10:10:00+08:00")
        records = activity_log.load_records()
        self.assertEqual([r["kind"] for r in records], ["OCR校阅", "脱敏", "解析"])
        self.assertEqual(records[0]["details"]["修改明细"][0], "第 1 页 e1：原「张」→ 改「章」")
        self.assertEqual([r["kind"] for r in activity_log.load_records(kind="脱敏")], ["脱敏"])
        # 往记录内容里塞一行坏 JSON（经 secure_store 写回，明文/密文模式都成立）
        import secure_store
        raw = secure_store.read_text(activity_log.log_path(), "") or ""
        secure_store.write_text(activity_log.log_path(), raw + "{bad json\n")
        self.assertEqual(len(activity_log.load_records()), 3)

    def test_disabled_writes_nothing(self):
        activity_log.ENABLED = False
        activity_log.record("解析", "a.pdf", "完成")
        self.assertFalse(os.path.isfile(activity_log.log_path()))

    def test_trim_keeps_latest_lines(self):
        for i in range(8):
            activity_log.record("解析", "f%d.pdf" % i, "ok",
                                ts="2026-12-28T10:00:0%d+08:00" % i)
        with patch.object(activity_log, "_MAX_BYTES", 10), \
                patch.object(activity_log, "_KEEP_LINES", 3):
            activity_log.record("解析", "last.pdf", "ok", ts="2026-12-28T11:00:00+08:00")
        recs = activity_log.load_records()
        self.assertEqual(len(recs), 3)
        self.assertEqual(recs[0]["title"], "last.pdf")


class ActivityLogP2Tests(_EnvMixin):
    def test_case_inference_from_details_paths(self):
        self.assertEqual(activity_log._case_from_path("F:/案A/卷宗一.pdf"), "案A")
        self.assertEqual(activity_log._case_from_path("F:/案A/output/卷宗一.md"), "案A")
        self.assertEqual(
            activity_log._case_from_path("F:/案A/校阅/卷宗一/OCR校阅记录.json"), "案A")
        self.assertEqual(
            activity_log._case_from_path("F:/案A/复核/案件级实体映射.json"), "案A")
        self.assertEqual(activity_log.infer_case({"记录文件": "F:/案B/校阅/卷/OCR校阅记录.json"}), "案B")
        self.assertEqual(activity_log.infer_case({}), "")

    def test_quickfind_kind_listed(self):
        self.assertIn("卷宗速查", activity_log.KINDS)

    def test_case_and_date_filters(self):
        c1 = activity_log.record("解析", "a.pdf", "完成", {"源文件": "F:/案A/a.pdf"},
                                 ts="2026-12-27T10:00:00+08:00")
        c2 = activity_log.record("脱敏", "b.md", "2 处替换", {"产物": "F:/案B/output/b.md"},
                                 ts="2026-12-28T10:00:00+08:00")
        c3 = activity_log.record("解析", "c.pdf", "完成", {"源文件": "F:/案B/c.pdf"},
                                 ts="2026-12-29T10:00:00+08:00")
        self.assertEqual(c1["case"], "案A")
        self.assertEqual(c2["case"], "案B")
        self.assertEqual(activity_log.list_cases(), ["案A", "案B"])
        self.assertEqual([r["id"] for r in activity_log.load_records(case="案B")],
                         [c3["id"], c2["id"]])
        self.assertEqual([r["id"] for r in activity_log.load_records(case="案A")], [c1["id"]])
        self.assertEqual([r["id"] for r in activity_log.load_records(
            date_from="2026-12-28", date_to="2026-12-28")], [c2["id"]])
        self.assertEqual([r["id"] for r in activity_log.load_records(
            kind="解析", case="案B", date_from="2026-12-28")], [c3["id"]])
        self.assertEqual(len(activity_log.load_records(limit=0)), 3)

    def test_legacy_record_without_case_infers_on_load(self):
        import json
        import secure_store
        legacy = {"id": "x1", "time": "2026-12-28T10:00:00+08:00", "kind": "解析",
                  "title": "a.pdf", "summary": "完成",
                  "details": {"源文件": "F:/旧案/a.pdf"}}
        secure_store.write_text(activity_log.log_path(),
                                json.dumps(legacy, ensure_ascii=False) + "\n")
        self.assertEqual(activity_log.list_cases(), ["旧案"])
        recs = activity_log.load_records(case="旧案")
        self.assertEqual(len(recs), 1)

    def test_policy_config_and_trim(self):
        pol = activity_log.get_policy()
        self.assertEqual(pol["max_bytes"], activity_log._MAX_BYTES)
        self.assertEqual(pol["keep_lines"], activity_log._KEEP_LINES)
        setp = activity_log.set_policy(max_bytes=10, keep_lines=999999)
        self.assertEqual(setp["max_bytes"], activity_log._MIN_BYTES)   # 夹到下界
        self.assertEqual(setp["keep_lines"], activity_log._MAX_LINES_LIMIT)
        self.assertEqual(activity_log.get_policy()["max_bytes"], activity_log._MIN_BYTES)
        activity_log.set_policy(max_bytes=50_000, keep_lines=20)
        for i in range(30):
            activity_log.record("解析", "f%d.pdf" % i, "x" * 2500,
                                ts="2026-12-28T10:00:%02d+08:00" % i)
        recs = activity_log.load_records(limit=0)
        self.assertEqual(len(recs), 20)
        self.assertEqual(recs[0]["title"], "f29.pdf")

    def test_delete_clear_and_export(self):
        a = activity_log.record("解析", "a.pdf", "完成",
                                {"源文件": "F:/案A/a.pdf", "产出原稿": "F:/案A/output/a.md"},
                                ts="2026-12-28T10:00:00+08:00")
        b = activity_log.record("OCR校阅", "卷宗一", "本次修正 1 处",
                                {"修改明细": ["第 1 页 e1：原「张三」→ 改「李四」"]},
                                ts="2026-12-28T11:00:00+08:00")
        self.assertTrue(activity_log.delete_record(a["id"]))
        self.assertFalse(activity_log.delete_record("not-exist"))
        self.assertEqual([r["id"] for r in activity_log.load_records()], [b["id"]])

        jpath = os.path.join(self.tmp.name, "out", "log.json")
        n = activity_log.export_records(jpath)
        self.assertEqual(n, 1)
        import json
        payload = json.loads(_rt(jpath))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["records"][0]["id"], b["id"])
        tpath = os.path.join(self.tmp.name, "out", "log.txt")
        self.assertEqual(activity_log.export_records(tpath), 1)
        txt = _rt(tpath)
        self.assertIn("本文件为明文", txt)
        self.assertIn("原「张三」→ 改「李四」", txt)

        self.assertTrue(activity_log.clear_records())
        self.assertEqual(activity_log.load_records(), [])
        self.assertEqual(activity_log.list_cases(), [])


if __name__ == "__main__":
    unittest.main()
