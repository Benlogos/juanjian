# -*- coding: utf-8 -*-
"""多进程写入安全（B1-5）：唯一临时名、原子写、跨进程文件锁、并发操作记录、失败可见、单实例。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import activity_log
import fsutil
import secure_store


def _rb(path):
    with open(path, "rb") as _fh:
        return _fh.read()


def _rt(path, encoding="utf-8"):
    with open(path, encoding=encoding) as _fh:
        return _fh.read()


class FsUtilTests(unittest.TestCase):
    def test_unique_tmp_paths_are_unique_and_same_dir(self):
        target = os.path.join("F:", "x", "file.json")
        paths = {fsutil.unique_tmp_path(target) for _ in range(50)}
        self.assertEqual(len(paths), 50)
        for path in paths:
            self.assertEqual(os.path.dirname(path), os.path.dirname(target))
            self.assertTrue(path.endswith(".tmp"))

    def test_atomic_write_leaves_no_tmp_on_success_or_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "a.json")
            fsutil.atomic_write_text(target, "one")
            self.assertEqual(_rt(target), "one")
            self.assertEqual([n for n in os.listdir(tmp) if n.endswith(".tmp")], [])
            with patch("os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    fsutil.atomic_write_text(target, "two")
            self.assertEqual(_rt(target), "one")
            self.assertEqual([n for n in os.listdir(tmp) if n.endswith(".tmp")], [])

    def test_atomic_write_retries_transient_permission_error(self):
        """WinError 5/杀软短时占用：重试后写成功，不把瞬时冲突弹成报错。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "OCR校阅记录.json")
            fsutil.atomic_write_text(target, "old")
            real_replace = os.replace
            calls = {"n": 0}

            def flaky(src, dst):
                calls["n"] += 1
                if calls["n"] <= 2:
                    raise PermissionError(13, "Access is denied")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=flaky), \
                    patch("fsutil.time.sleep") as sleep:
                fsutil.atomic_write_text(target, "new")
            self.assertEqual(_rt(target), "new")
            self.assertEqual(calls["n"], 3)
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual([n for n in os.listdir(tmp) if n.endswith(".tmp")], [])

    def test_atomic_write_gives_up_and_cleans_tmp_after_persistent_permission_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "a.json")
            fsutil.atomic_write_text(target, "old")
            calls = {"n": 0}

            def denied(src, dst):
                calls["n"] += 1
                raise PermissionError(13, "Access is denied")

            with patch("os.replace", side_effect=denied), \
                    patch("fsutil.time.sleep"), \
                    self.assertRaises(PermissionError):
                fsutil.atomic_write_text(target, "new")
            self.assertEqual(calls["n"], fsutil.REPLACE_ATTEMPTS)
            self.assertEqual(_rt(target), "old")
            self.assertEqual([n for n in os.listdir(tmp) if n.endswith(".tmp")], [])

    def test_file_lock_blocks_other_threads_until_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "x.json")
            first_has = threading.Event()
            release = threading.Event()
            result = {}

            def holder():
                with fsutil.FileLock(target, timeout=3):
                    first_has.set()
                    release.wait(3)

            t = threading.Thread(target=holder)
            t.start()
            self.assertTrue(first_has.wait(2))
            t0 = time.time()
            with self.assertRaises(TimeoutError):
                with fsutil.FileLock(target, timeout=0.2):
                    pass
            self.assertLess(time.time() - t0, 2.0)
            release.set()
            t.join(2)
            with fsutil.FileLock(target, timeout=2):
                result["ok"] = True
            self.assertTrue(result.get("ok"))

    def test_file_lock_is_cross_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = os.path.join(tmp, "lock_worker.py")
            with open(worker, "w", encoding="utf-8") as handle:
                handle.write(
                    "import sys, time\n"
                    "sys.path.insert(0, %r)\n"
                    "from fsutil import FileLock\n"
                    "target, mode, marker = sys.argv[1:4]\n"
                    "if mode == 'hold':\n"
                    "    with FileLock(target, timeout=5):\n"
                    "        open(marker, 'w').write('1')\n"
                    "        time.sleep(0.9)\n"
                    "else:\n"
                    "    try:\n"
                    "        with FileLock(target, timeout=0.2):\n"
                    "            print('ok')\n"
                    "    except TimeoutError:\n"
                    "        print('timeout')\n" % ROOT)
            target = os.path.join(tmp, "shared.json")
            marker = os.path.join(tmp, "held.txt")
            holder = subprocess.Popen([sys.executable, worker, target, "hold", marker])
            try:
                deadline = time.time() + 5
                while time.time() < deadline and not os.path.exists(marker):
                    time.sleep(0.02)
                self.assertTrue(os.path.exists(marker))
                out = subprocess.check_output([sys.executable, worker, target, "try", marker],
                                              text=True).strip()
                self.assertEqual(out, "timeout")
            finally:
                holder.wait(timeout=10)
            out2 = subprocess.check_output([sys.executable, worker, target, "try", marker],
                                           text=True).strip()
            self.assertEqual(out2, "ok")


class MultiProcessWriteTests(unittest.TestCase):
    def test_activity_log_concurrent_appends_from_processes_do_not_lose_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = os.path.join(tmp, "oplog_worker.py")
            with open(worker, "w", encoding="utf-8") as handle:
                handle.write(
                    "import os, sys\n"
                    "sys.path.insert(0, %r)\n"
                    "os.environ['MINERU_HOME'] = sys.argv[1]\n"
                    "os.environ['MINERU_ROOT'] = sys.argv[2]\n"
                    "import activity_log\n"
                    "tag, n = sys.argv[3], int(sys.argv[4])\n"
                    "for i in range(n):\n"
                    "    rec = activity_log.record('解析', 'p%%s-%%d' %% (tag, i), 'ok')\n"
                    "print(activity_log.last_error())\n" % ROOT)
            home = os.path.join(tmp, "home")
            env = dict(os.environ)
            env["MINERU_HOME"] = home
            env["MINERU_ROOT"] = os.path.join(tmp, "root")
            procs = [subprocess.Popen([sys.executable, worker, home, env["MINERU_ROOT"],
                                       str(k), "8"], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, env=env)
                     for k in range(3)]
            for p in procs:
                out, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 0, err)
                self.assertEqual(out.strip(), "", err)
            old_home, old_root = os.environ.get("MINERU_HOME"), os.environ.get("MINERU_ROOT")
            os.environ["MINERU_HOME"] = home
            os.environ["MINERU_ROOT"] = env["MINERU_ROOT"]
            try:
                recs = activity_log.load_records(limit=0)
            finally:
                if old_home is None:
                    os.environ.pop("MINERU_HOME", None)
                else:
                    os.environ["MINERU_HOME"] = old_home
                if old_root is None:
                    os.environ.pop("MINERU_ROOT", None)
                else:
                    os.environ["MINERU_ROOT"] = old_root
            titles = {r["title"] for r in recs}
            self.assertEqual(len(recs), 24)
            self.assertEqual(len(titles), 24)
            self.assertEqual([n for n in os.listdir(home) if n.endswith(".tmp")], [])

    def test_activity_log_write_failure_is_recorded_not_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            old_home, old_root = os.environ.get("MINERU_HOME"), os.environ.get("MINERU_ROOT")
            os.environ["MINERU_HOME"] = home
            os.environ["MINERU_ROOT"] = os.path.join(tmp, "root")
            old_enabled = activity_log.ENABLED
            activity_log.ENABLED = True
            try:
                with patch.object(secure_store, "update_text", side_effect=OSError("disk full")):
                    rec = activity_log.record("解析", "x.pdf", "ok")
                self.assertTrue(rec["id"])
                self.assertIn("disk full", activity_log.last_error())
                errlog = os.path.join(home, "logs", "oplog_errors.log")
                self.assertTrue(os.path.isfile(errlog))
                with open(errlog, encoding="utf-8") as handle:
                    self.assertIn("disk full", handle.read())
            finally:
                activity_log.ENABLED = old_enabled
                activity_log.LAST_ERROR = ""
                if old_home is None:
                    os.environ.pop("MINERU_HOME", None)
                else:
                    os.environ["MINERU_HOME"] = old_home
                if old_root is None:
                    os.environ.pop("MINERU_ROOT", None)
                else:
                    os.environ["MINERU_ROOT"] = old_root

    def test_secure_store_update_text_holds_lock_across_read_modify_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f.txt")
            secure_store.write_text(path, "a", encrypt=False)
            seen = []

            def transform(old):
                seen.append(old)
                return old + "b"

            secure_store.update_text(path, transform, encrypt=False)
            self.assertEqual(seen, ["a"])
            self.assertEqual(secure_store.read_text(path), "ab")


class SingleInstanceTests(unittest.TestCase):
    def test_second_acquire_in_same_session_is_rejected(self):
        if os.name != "nt":
            self.skipTest("仅 Windows 命名 Mutex")
        from juanjian_app import single_instance as si
        # 用独立 Mutex 名：机器上真跑着卷见/另开一套测试时不能把全量测试带红
        name = "Local\\JuanJian-Test-%d-%d" % (os.getpid(), time.time_ns())
        self.assertTrue(si.acquire(name))
        try:
            self.assertFalse(si.acquire(name))
        finally:
            si.release()
            # 生产互斥体名仍是同一个
            self.assertEqual(si.DEFAULT_MUTEX, "Local\\JuanJian-Main-v1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
