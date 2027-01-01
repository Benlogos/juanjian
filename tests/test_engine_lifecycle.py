# -*- coding: utf-8 -*-
"""引擎进程识别与解析生命周期（B1-2）：自有进程过滤、看门狗取消/超时、成功判定与原子替换。"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mineru_core as core


class _Stdout:
    def __init__(self, lines=None, release=None):
        self.lines = list(lines or [])
        self.release = release
        self.closed = False

    def readline(self):
        if self.lines:
            return self.lines.pop(0)
        if self.release is not None:
            self.release.wait(timeout=10)
        return ""

    def close(self):
        self.closed = True


class _Proc:
    def __init__(self, pid=4242, code=0, lines=None, release=None):
        self.pid = pid
        self.code = code
        self.returncode = code
        self.stdout = _Stdout(lines, release=release)

    def poll(self):
        if self.stdout.release is not None and not self.stdout.release.is_set():
            return None
        return self.code

    def wait(self, timeout=None):
        return self.code


class EngineProcessFilterTests(unittest.TestCase):
    def test_is_own_process_only_accepts_this_install(self):
        own_exe = os.path.join(core.MINERU_ENV, "python.exe")
        self.assertTrue(core._is_own_process(
            own_exe, own_exe + " -m mineru.parser.api_server --port 15980"))
        self.assertFalse(core._is_own_process(
            r"C:\OtherMinerU\env\python.exe",
            r"C:\OtherMinerU\env\python.exe -m mineru.parser.api_server"))
        self.assertFalse(core._is_own_process(
            r"C:\tools\llama.cpp\llama-server.exe",
            r"C:\tools\llama.cpp\llama-server.exe --port 8080"))
        # 路径归属与"是不是引擎命令"分开判断：本安装的 python 跑别的脚本
        # 属于自有路径但不带引擎标记，engine_processes 会跳过它（见下一条测试）
        self.assertTrue(core._is_own_process(
            own_exe, own_exe + " -m unittest discover -s tests"))

    def test_engine_processes_skips_foreign_llama_and_other_mineru(self):
        own_exe = os.path.join(core.MINERU_ENV, "python.exe")

        class _FakeProc:
            def __init__(self, pid, name, cmd, exe):
                self.pid = pid
                self.info = {"pid": pid, "name": name}
                self._cmd = cmd
                self._exe = exe

            def cmdline(self):
                return [self._cmd]

            def exe(self):
                return self._exe

            def children(self, recursive=True):
                return []

            def memory_info(self):
                return SimpleNamespace(rss=100 * 1024 * 1024)

        procs = [
            _FakeProc(101, "python.exe", own_exe + " -m mineru.parser.api_server", own_exe),
            _FakeProc(102, "llama-server.exe", r"C:\other\llama-server.exe --port 8080",
                      r"C:\other\llama-server.exe"),
            _FakeProc(103, "python.exe",
                      r"C:\OtherMinerU\env\python.exe -m mineru.doclib.app",
                      r"C:\OtherMinerU\env\python.exe"),
            _FakeProc(104, "python.exe", own_exe + " -m unittest", own_exe),
        ]

        class _FakePsutil:
            NoSuchProcess = Exception
            AccessDenied = Exception
            CONN_LISTEN = "LISTEN"

            @staticmethod
            def process_iter(attrs=None):
                return procs

            @staticmethod
            def net_connections(kind="inet"):
                return []

        with patch.object(core, "psutil", _FakePsutil):
            found = core.engine_processes()
        self.assertEqual([pid for pid, _mem, _kind in found], [101])

    def test_one_shot_cli_subcommands_are_not_engine_processes(self):
        """第二轮审查 P2-6：本安装的一次性 CLI 子命令不能算引擎进程。"""
        own = os.path.join(core.MINERU_ENV, "python.exe") + " -m mineru.cli.main "
        self.assertFalse(core._is_engine_cmd(own + "server status"))
        self.assertFalse(core._is_engine_cmd(own + "parse x.pdf"))
        self.assertFalse(core._is_engine_cmd(own + "config set model.base_dir C:/x"))
        self.assertFalse(core._is_engine_cmd(own + "server stop"))
        self.assertFalse(core._is_engine_cmd(own + "show --json"))
        # 常驻型仍认
        self.assertTrue(core._is_engine_cmd(own + "server start"))
        self.assertTrue(core._is_engine_cmd(own + "serve"))
        self.assertTrue(core._is_engine_cmd(own + "-m mineru.doclib.app"))
        self.assertTrue(core._is_engine_cmd("llama-server.exe --port 8080"))
        self.assertFalse(core._is_engine_cmd(own))

        class _FakeProc:
            def __init__(self, pid, cmd):
                self.pid = pid
                self.info = {"pid": pid, "name": "python.exe"}
                self._cmd = cmd
                self._exe = os.path.join(core.MINERU_ENV, "python.exe")

            def cmdline(self):
                return [self._cmd]

            def exe(self):
                return self._exe

            def children(self, recursive=True):
                return []

            def memory_info(self):
                return SimpleNamespace(rss=1024)

        procs = [
            _FakeProc(201, os.path.join(core.MINERU_ENV, "python.exe")
                      + " -m mineru.cli.main server status"),
            _FakeProc(202, os.path.join(core.MINERU_ENV, "python.exe")
                      + " -m mineru.cli.main parse x.pdf"),
            _FakeProc(203, os.path.join(core.MINERU_ENV, "python.exe")
                      + " -m mineru.cli.main config set a b"),
        ]

        class _FakePsutil:
            NoSuchProcess = Exception
            AccessDenied = Exception
            CONN_LISTEN = "LISTEN"

            @staticmethod
            def process_iter(attrs=None):
                return procs

            @staticmethod
            def net_connections(kind="inet"):
                return []

        with patch.object(core, "psutil", _FakePsutil):
            found = core.engine_processes()
        self.assertEqual(found, [])

class ParseLifecycleTests(unittest.TestCase):
    def _run(self, tmp, fake_popen, **kwargs):
        out = os.path.join(tmp, "output", "卷.md")
        logs = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "state", return_value={"running": True}), \
                patch.object(core, "_popen_stream", side_effect=fake_popen):
            ok, msg = core.parse_file(os.path.join(tmp, "卷.pdf"), out_md=out,
                                      log=logs.append, **kwargs)
        return ok, msg, out, logs

    def test_tier_log_uses_chinese_label_instead_of_raw_key(self):
        self.assertEqual(core.tier_label("basic"), "基础（快）")
        self.assertEqual(core.tier_label("standard"), "精细（慢）")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()

            def fake_popen(args):
                target = args[args.index("-o") + 1]
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write("# 稿\n")
                return _Proc(code=0, lines=["完成\n"])

            ok, _msg, _out, logs = self._run(tmp, fake_popen, tier="standard")
            self.assertTrue(ok)
            joined = "\n".join(logs)
            self.assertIn("档位 精细（慢）", joined)
            self.assertNotIn("standard", joined)

    def test_success_requires_zero_exit_and_replaces_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()
            calls = []

            def fake_popen(args):
                calls.append(args)
                target = args[args.index("-o") + 1]
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write("# 新稿\n正文")
                return _Proc(code=0, lines=["解析完成\n"])

            ok, msg, out, logs = self._run(tmp, fake_popen)
            self.assertTrue(ok, msg)
            self.assertIn("s", msg)
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "# 新稿\n正文")
            # -o 指向唯一临时文件而非目标本身；完成后无 .parsing- 残留
            o_arg = calls[0][calls[0].index("-o") + 1]
            self.assertNotEqual(o_arg, out)
            self.assertIn(".parsing-", os.path.basename(o_arg))
            leftovers = [n for n in os.listdir(os.path.dirname(out)) if ".parsing-" in n]
            self.assertEqual(leftovers, [])

    def test_nonzero_exit_with_stale_output_is_failure_and_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()
            out = os.path.join(tmp, "output", "卷.md")
            os.makedirs(os.path.dirname(out))
            with open(out, "w", encoding="utf-8") as handle:
                handle.write("旧稿不能被当成本次结果")

            def fake_popen(args):
                return _Proc(code=1, lines=["解析失败\nError: boom\n"])

            ok, msg, out2, logs = self._run(tmp, fake_popen)
            self.assertFalse(ok)
            self.assertEqual(msg, "解析失败")
            self.assertEqual(out2, out)
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "旧稿不能被当成本次结果")
            self.assertTrue(any("退出码 1" in line for line in logs))

    def test_zero_exit_without_new_output_is_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()
            out = os.path.join(tmp, "output", "卷.md")
            os.makedirs(os.path.dirname(out))
            with open(out, "w", encoding="utf-8") as handle:
                handle.write("旧稿")

            def fake_popen(args):
                return _Proc(code=0, lines=["解析结束\n"])

            ok, msg, _out, _logs = self._run(tmp, fake_popen)
            self.assertFalse(ok)
            self.assertEqual(msg, "无输出")
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "旧稿")

    def test_cancel_terminates_tree_while_child_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()
            release = threading.Event()
            proc = _Proc(pid=5150, code=0, lines=[], release=release)
            killed = []

            def fake_popen(args):
                return proc

            cancel = threading.Event()
            threading.Timer(0.15, cancel.set).start()
            t0 = time.time()

            with patch.object(core, "_kill", side_effect=lambda pid: (killed.append(pid), release.set())):
                ok, msg, _out, _logs = self._run(tmp, fake_popen, cancel=cancel, wait=30)
            self.assertLess(time.time() - t0, 3.0)
            self.assertFalse(ok)
            self.assertEqual(msg, "已取消")
            self.assertEqual(killed, [5150])

    def test_timeout_terminates_tree_while_child_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "卷.pdf")
            open(src, "wb").close()
            release = threading.Event()
            proc = _Proc(pid=6160, code=0, lines=[], release=release)
            killed = []

            class _FakeTime:
                def __init__(self):
                    self.n = 0

                def time(self):
                    self.n += 500
                    return self.n

            def fake_popen(args):
                return proc

            with patch.object(core, "_kill", side_effect=lambda pid: (killed.append(pid), release.set())), \
                    patch.object(core, "time", _FakeTime()):
                ok, msg, _out, _logs = self._run(tmp, fake_popen, wait=0)
            self.assertFalse(ok)
            self.assertEqual(msg, "解析超时")
            self.assertEqual(killed, [6160])


if __name__ == "__main__":
    unittest.main(verbosity=2)
