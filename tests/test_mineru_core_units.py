# -*- coding: utf-8 -*-
"""mineru_core 单元测试（覆盖率提升）：配置 / 进程识别 / 状态 / ACL / 启停 / 输出目录 / 进度尾读 / 解析补充。

全部用桩对象与临时目录，不启动真引擎、不调真 CLI；合成文本。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mineru_core as core


class _PsutilBase:
    class NoSuchProcess(Exception):
        pass

    class AccessDenied(Exception):
        pass

    class TimeoutExpired(Exception):
        pass

    CONN_LISTEN = "LISTEN"

    @staticmethod
    def net_connections(kind="inet"):
        return []


class _FakeProcess:
    def __init__(self, pid, name="python.exe", cmd="", exe="", children=None,
                 mem_mb=10, cmd_raise=False, mem_raise=False, exe_raise=False,
                 children_raise=False):
        self.pid = pid
        self.info = {"pid": pid, "name": name}
        self._cmd = cmd
        self._exe = exe
        self._children = children or []
        self._mem = mem_mb
        self._cmd_raise = cmd_raise
        self._mem_raise = mem_raise
        self._exe_raise = exe_raise
        self._children_raise = children_raise
        self.killed = False
        self.terminated = False

    def cmdline(self):
        if self._cmd_raise:
            raise _PsutilBase.NoSuchProcess()
        return self._cmd.split(" ") if self._cmd else []

    def exe(self):
        if self._exe_raise:
            raise _PsutilBase.AccessDenied()
        return self._exe

    def children(self, recursive=True):
        if self._children_raise:
            raise _PsutilBase.AccessDenied()
        return self._children

    def memory_info(self):
        if self._mem_raise:
            raise _PsutilBase.AccessDenied()
        return SimpleNamespace(rss=self._mem * 1024 * 1024)

    def kill(self):
        self.killed = True

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


class MineruConfigTests(unittest.TestCase):
    def test_first_file_and_argv_and_ready(self):
        with tempfile.TemporaryDirectory() as td:
            a = os.path.join(td, "a")
            b = os.path.join(td, "b")
            open(a, "wb").close()
            open(b, "wb").close()
            self.assertEqual(core._first_file(os.path.join(td, "no"), a, b), a)
            self.assertIsNone(core._first_file(os.path.join(td, "no")))
        with patch.object(core, "MINERU_EXE", "exe"), patch.object(core, "MINERU_PY", "py"):
            self.assertEqual(core._mineru_argv("x"), ["exe", "x"])
            self.assertTrue(core.mineru_ready())
        with patch.object(core, "MINERU_EXE", None), patch.object(core, "MINERU_PY", "py"):
            self.assertEqual(core._mineru_argv("x"), ["py", "-m", "mineru.cli.main", "x"])
            self.assertTrue(core.mineru_ready())
        with patch.object(core, "MINERU_EXE", None), patch.object(core, "MINERU_PY", None):
            self.assertEqual(core._mineru_argv("x"),
                             [os.path.join(core.MINERU_ENV, "Scripts", "mineru.exe"), "x"])
            self.assertFalse(core.mineru_ready())

    def test_ensure_home_config_branches(self):
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            cfg = os.path.join(home, "config.yaml")
            with patch.object(core, "MINERU_HOME", home):
                self.assertTrue(core.ensure_home_config())     # 新建
                with open(cfg, encoding="utf-8") as fh:
                    self.assertIn("base_dir:", fh.read())
                self.assertFalse(core.ensure_home_config())    # 已匹配
                want_s = os.path.join(home, "models").replace("\\", "/")
                # 改错 base_dir → 重写
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write("model:\n  base_dir: D:/old/models\n  onnx_device: gpu\n")
                self.assertTrue(core.ensure_home_config())
                with open(cfg, encoding="utf-8") as fh:
                    txt = fh.read()
                self.assertIn("base_dir: " + want_s, txt)
                self.assertNotIn("D:/old", txt)
                # 有 model: 但没 base_dir → 插入
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write("model:\n  onnx_device: gpu\n")
                self.assertTrue(core.ensure_home_config())
                with open(cfg, encoding="utf-8") as fh:
                    self.assertIn("base_dir: " + want_s, fh.read())
                # 没有 model: → 追加
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write("other: 1\n")
                self.assertTrue(core.ensure_home_config())
                with open(cfg, encoding="utf-8") as fh:
                    self.assertIn("model:\n  base_dir: " + want_s, fh.read())
            # 失败路径：HOME 是文件下的子路径 → makedirs 抛异常
            bad = os.path.join(td, "afile")
            open(bad, "wb").close()
            with patch.object(core, "MINERU_HOME", os.path.join(bad, "home")):
                self.assertFalse(core.ensure_home_config())

    def test_child_env_and_startupinfo_and_run(self):
        with patch.object(core, "MINERU_HOME", "H"), patch.object(core, "MINERU_ENV", "E"):
            env = core.child_env()
        self.assertEqual(env["MINERU_HOME"], "H")
        self.assertIn("E", env["PATH"])
        self.assertIn(os.path.join("E", "Scripts"), env["PATH"])
        if os.name == "nt":
            si = core._startupinfo()
            self.assertEqual(si.wShowWindow, 0)
            self.assertTrue(si.dwFlags & subprocess.STARTF_USESHOWWINDOW)
        calls = []

        def fake_run(args, **kw):
            calls.append((args, kw))
            return SimpleNamespace(returncode=0, stdout="o", stderr="")

        with patch.object(core.subprocess, "run", side_effect=fake_run):
            core._run(["x"], timeout=5, env={"A": "1"})
        self.assertEqual(calls[0][1]["env"], {"A": "1"})
        self.assertEqual(calls[0][1]["timeout"], 5)
        if os.name == "nt":
            self.assertIn("creationflags", calls[0][1])
        with patch.object(core.subprocess, "run", side_effect=fake_run), \
                patch.object(core.os, "name", "posix"):
            core._run(["y"])
        self.assertNotIn("creationflags", calls[1][1])

    def test_norm_cmd_and_engine_cmd_variants(self):
        self.assertEqual(core._norm_cmd_text(None), "")
        self.assertEqual(core._norm_cmd_text("C:/A/B"), "c:\\a\\b")
        own = os.path.join(core.MINERU_ENV, "python.exe")
        self.assertTrue(core._is_own_process(own, ""))
        self.assertFalse(core._is_own_process("C:/other/python.exe", "C:/other/python.exe"))
        self.assertFalse(core._is_engine_cmd(None))
        self.assertFalse(core._is_engine_cmd("mineru.cli.main bogus"))
        self.assertTrue(core._is_engine_cmd("mineru.cli.main \"serve\""))
        self.assertTrue(core._is_engine_cmd("mineru.cli.main server start"))
        self.assertFalse(core._is_engine_cmd("mineru.cli.main --help"))
        self.assertTrue(core._is_engine_cmd("xxx mineru.parser.api_server"))


class MineruProcessTests(unittest.TestCase):
    def _fake_psutil(self, procs, conns=None, process_factory=None):
        class _P(_PsutilBase):
            @staticmethod
            def process_iter(attrs=None):
                return list(procs)

            @staticmethod
            def net_connections(kind="inet"):
                return list(conns or [])

            @staticmethod
            def Process(pid):
                if process_factory is not None:
                    return process_factory(pid)
                raise _PsutilBase.NoSuchProcess()

        return _P

    def test_port_listener_pids(self):
        with patch.object(core, "psutil", None):
            self.assertEqual(core._port_listener_pids(), set())
        conns = [
            SimpleNamespace(laddr=SimpleNamespace(port=core.PORT), status="LISTEN", pid=42),
            SimpleNamespace(laddr=SimpleNamespace(port=1), status="LISTEN", pid=43),
            SimpleNamespace(laddr=None, status="LISTEN", pid=44),
        ]

        class _BadConn:
            @property
            def laddr(self):
                raise RuntimeError("boom")

        conns.append(_BadConn())

        class _Denied(_PsutilBase):
            @staticmethod
            def net_connections(kind="inet"):
                raise _PsutilBase.AccessDenied()

        with patch.object(core, "psutil", self._fake_psutil([], conns)):
            self.assertEqual(core._port_listener_pids(), {42})
        with patch.object(core, "psutil", _Denied):
            self.assertEqual(core._port_listener_pids(), set())

    def test_port_in_use_psutil_and_netstat_fallback(self):
        conns = [SimpleNamespace(laddr=SimpleNamespace(port=core.PORT), status="LISTEN", pid=1)]
        with patch.object(core, "psutil", self._fake_psutil([], conns)):
            self.assertTrue(core.port_in_use())
        with patch.object(core, "psutil", self._fake_psutil([], [])):
            self.assertFalse(core.port_in_use())

        class _Denied(_PsutilBase):
            @staticmethod
            def net_connections(kind="inet"):
                raise _PsutilBase.AccessDenied()

        line = "  TCP    0.0.0.0:%d    0.0.0.0:0    LISTENING    123" % core.PORT
        with patch.object(core, "psutil", _Denied):
            with patch.object(core, "_run", return_value=SimpleNamespace(stdout=line)):
                self.assertTrue(core.port_in_use())
            with patch.object(core, "_run", return_value=SimpleNamespace(stdout="other")):
                self.assertFalse(core.port_in_use())
            with patch.object(core, "_run", side_effect=OSError("no netstat")):
                self.assertFalse(core.port_in_use())

    def test_engine_processes_branch_paths(self):
        own = os.path.join(core.MINERU_ENV, "python.exe")
        me = os.getpid()
        dead = _FakeProcess(900, cmd=own + " -m mineru.parser.api_server")
        child_api = _FakeProcess(301, cmd="python -m mineru.parser.api_server", mem_mb=30)
        child_llama = _FakeProcess(302, name="llama-server.exe",
                                   cmd="llama-server.exe --port 1", mem_mb=80)
        child_doclib = _FakeProcess(303, cmd="python -m mineru.doclib.app", mem_mb=50,
                                    mem_raise=True)
        child_other = _FakeProcess(304, cmd="python something", mem_mb=5, cmd_raise=True)
        child_me = _FakeProcess(me, cmd=own + " -m mineru.parser.api_server")
        root1 = _FakeProcess(101, name="python.exe",
                             cmd=own + " -m mineru.doclib.app", exe=own,
                             children=[child_api, child_llama, child_doclib, child_other, child_me],
                             mem_mb=200)
        root_bad_exe = _FakeProcess(102, cmd=own + " -m mineru.parser.api_server",
                                    exe_raise=True, children_raise=True, mem_mb=40)
        root_listener = _FakeProcess(103, cmd=own + " -m unittest", mem_mb=1)
        foreign = _FakeProcess(104, cmd=r"C:\other\python.exe -m mineru.parser.api_server",
                               exe=r"C:\other\python.exe")
        skipped_name = _FakeProcess(105, name="notepad.exe", cmd="notepad")
        skipped_me = _FakeProcess(me, name="python.exe", cmd=own + " -m mineru.doclib.app")
        procs = [dead, root1, root_bad_exe, root_listener, foreign, skipped_name, skipped_me]
        ps = self._fake_psutil(procs,
                               conns=[SimpleNamespace(
                                   laddr=SimpleNamespace(port=core.PORT),
                                   status="LISTEN", pid=103)])
        dead.info["pid"] = 900
        with patch.object(core, "psutil", ps):
            found = core.engine_processes()
        by_pid = {pid: (mem, kind) for pid, mem, kind in found}
        self.assertEqual(by_pid[101], (200, "主服务"))
        self.assertEqual(by_pid[102], (40, "解析引擎"))
        self.assertEqual(by_pid[103], (1, "模型进程"))
        self.assertEqual(by_pid[301], (30, "解析引擎"))
        self.assertEqual(by_pid[302], (80, "VLM 引擎"))
        self.assertEqual(by_pid[303], (0, "主服务"))
        self.assertEqual(by_pid[304], (5, "模型进程"))
        self.assertNotIn(me, by_pid)
        self.assertNotIn(104, by_pid)
        self.assertNotIn(105, by_pid)
        # 按内存倒序
        self.assertEqual(found[0][0], 101)
        with patch.object(core, "psutil", None):
            self.assertEqual(core.engine_processes(), [])

    def test_engine_processes_process_iter_errors(self):
        class _RaisingProc:
            pid = 1
            info = {"pid": 1, "name": "python.exe"}

            def cmdline(self):
                raise _PsutilBase.NoSuchProcess()

        class _P(_PsutilBase):
            @staticmethod
            def process_iter(attrs=None):
                return [_RaisingProc()]

        with patch.object(core, "psutil", _P):
            self.assertEqual(core.engine_processes(), [])

    def test_status_gpu_and_state(self):
        with patch.object(core, "_run", return_value=SimpleNamespace(stdout="S\n", stderr="E")):
            out = core.status_text(timeout=1)
        self.assertEqual(out, "S\nE")
        self.assertEqual(core._last_status, "S\nE")
        with patch.object(core, "_run", side_effect=OSError("fail")):
            self.assertEqual(core.status_text(), "")
        text = "\n".join([
            "name='NVIDIA        │",
            "name='NVIDIA GeForce RTX 3080 Ti'",
            "name='AMD Radeon RX 7900 XT'",
            "name='Intel Arc A770'",
            "name='Intel UHD'",
            "no name here",
        ])
        self.assertEqual(core.gpu_name(text), "NVIDIA GeForce RTX 3080 Ti")
        self.assertEqual(core.gpu_name("name='Radeon RX 6800'"), "Radeon RX 6800")
        self.assertEqual(core.gpu_name(""), "")
        with patch.object(core, "_last_status", "name='Intel Arc A770'"):
            self.assertEqual(core.known_gpu_name(), "Intel Arc A770")

        with patch.object(core, "engine_processes", return_value=[]), \
                patch.object(core, "port_in_use", return_value=False):
            st = core.state(detail=False)
        self.assertFalse(st["running"])
        self.assertIsNone(st["gpu_ready"])
        self.assertEqual(st["raw"], "")
        with patch.object(core, "engine_processes", return_value=[(1, 9, "主服务")]), \
                patch.object(core, "port_in_use", return_value=False):
            self.assertTrue(core.state(detail=False)["running"])
        with patch.object(core, "engine_processes", return_value=[]), \
                patch.object(core, "port_in_use", return_value=True), \
                patch.object(core, "psutil", None):
            self.assertTrue(core.state(detail=False)["running"])
        out_text = "未在运行\nDmlExecutionProvider name='NVIDIA GeForce RTX 3080 Ti'"
        with patch.object(core, "engine_processes", return_value=[]), \
                patch.object(core, "port_in_use", return_value=False), \
                patch.object(core, "status_text", return_value=out_text):
            st2 = core.state(detail=True)
        self.assertFalse(st2["running"])
        self.assertTrue(st2["gpu_ready"])
        self.assertEqual(st2["gpu_name"], "NVIDIA GeForce RTX 3080 Ti")


class MineruAclTests(unittest.TestCase):
    def test_principal_trusted(self):
        self.assertFalse(core._principal_trusted(""))
        with patch.dict(os.environ, {"USERDOMAIN": "DOM", "USERNAME": "user"}):
            self.assertTrue(core._principal_trusted("DOM\\user"))
            self.assertTrue(core._principal_trusted("user"))
            self.assertTrue(core._principal_trusted("NT AUTHORITY\\SYSTEM"))
            self.assertTrue(core._principal_trusted("X\\Administrators"))
            self.assertFalse(core._principal_trusted("Everyone"))

    def test_acl_untrusted_writers_parsing(self):
        home = core.MINERU_HOME
        lines = [
            home + " DOM\\user:(OI)(CI)(F)",
            home + " Everyone:(OI)(CI)(M)",
            "   BUILTIN\\Administrators:(F)",
            "   DOM\\user:(DENY)(W)",
            "   :(F)",
            "   DOM\\user:(R)",
            "   g garbage line",
        ]

        with patch.dict(os.environ, {"USERDOMAIN": "DOM", "USERNAME": "user"}), \
                patch.object(core, "_run", return_value=SimpleNamespace(stdout="\n".join(lines))):
            self.assertEqual(core._acl_untrusted_writers(), ["Everyone"])
        with patch.object(core, "_run", side_effect=OSError("icacls missing")):
            self.assertEqual(core._acl_untrusted_writers(), [])

    def test_acl_is_safe_and_fix_acl(self):
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            with patch.object(core, "MINERU_HOME", home):
                self.assertTrue(core.acl_is_safe())    # 目录不存在 → 视为安全
                os.makedirs(home)
                with patch.object(core, "_acl_untrusted_writers", return_value=[]):
                    self.assertTrue(core.acl_is_safe())
                with patch.object(core, "_acl_untrusted_writers", return_value=["Bad"]):
                    self.assertFalse(core.acl_is_safe())
            calls = []
            logs = []

            with patch.object(core, "MINERU_HOME", td), \
                    patch.object(core, "_run",
                                 side_effect=lambda args, **kw: calls.append(args)), \
                    patch.object(core, "_acl_untrusted_writers",
                                 side_effect=[["Bad"], []]), \
                    patch.object(core, "acl_is_safe", return_value=True):
                self.assertTrue(core.fix_acl(log=logs.append))
            self.assertTrue(any("/inheritance:r" in c for c in calls))
            self.assertTrue(any("/remove:g" in c and "Bad" in c for c in calls))
            logs2 = []
            with patch.object(core, "MINERU_HOME", td), \
                    patch.object(core, "_run", side_effect=OSError("denied")):
                self.assertFalse(core.fix_acl(log=logs2.append))
            self.assertTrue(any("修复权限失败" in x for x in logs2))

    def test_clear_logs(self):
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "a.log"), "w", encoding="utf-8") as fh:
                fh.write("x")
            with open(os.path.join(td, "a.log.1"), "w", encoding="utf-8") as fh:
                fh.write("rotated")
            with open(os.path.join(td, "b.txt"), "w", encoding="utf-8") as fh:
                fh.write("keep")
            tools = os.path.join(td, "tools")
            os.makedirs(tools, exist_ok=True)
            with open(os.path.join(tools, "qd-1.log"), "w", encoding="utf-8") as fh:
                fh.write("tool")
            with patch.object(core, "LOG_DIR", td):
                core.clear_logs()
            self.assertEqual(os.path.getsize(os.path.join(td, "a.log")), 0)
            self.assertEqual(os.path.getsize(os.path.join(td, "a.log.1")), 0)
            self.assertEqual(os.path.getsize(os.path.join(tools, "qd-1.log")), 0)
            self.assertEqual(os.path.getsize(os.path.join(td, "b.txt")), 4)
            with patch.object(core, "LOG_DIR", os.path.join(td, "missing")):
                core.clear_logs()      # 不报错

    def test_ensure_managed_mode_and_tail_lines(self):
        with patch.object(core, "_run", return_value=SimpleNamespace(returncode=0)):
            self.assertTrue(core._ensure_managed_mode())
        logs = []
        with patch.object(core, "_run", return_value=SimpleNamespace(
                returncode=1, stdout="a\n最后一行失败\n", stderr="")):
            self.assertFalse(core._ensure_managed_mode(logs.append))
        self.assertIn("设置本地解析模式失败", logs[0])
        self.assertIn("最后一行失败", logs[0])
        with patch.object(core, "_run", side_effect=OSError("x")):
            self.assertFalse(core._ensure_managed_mode())
            self.assertFalse(core._ensure_managed_mode(lambda m: None))
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "log.txt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("  one  \n\n two %s \n" % ("x" * 400))
            with patch.object(core, "LOG_DIR", td):
                lines = core._tail_lines(p, 6)
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0], "  one")
            self.assertEqual(len(lines[1]), 300)
            self.assertEqual(core._tail_lines(os.path.join(td, "missing.log"), 3), [])


class _FakeProcStart:
    def __init__(self, pid=1):
        self.pid = pid
        self.returncode = 0
        self.stdout = None


class MineruStartStopTests(unittest.TestCase):
    def _run_start(self, log, **kw):
        return core.start(log=log, **kw)

    def test_start_not_ready_and_running_gpu_cpu(self):
        logs = []
        with patch.object(core, "mineru_ready", return_value=False):
            self.assertFalse(core.start(log=logs.append))
        self.assertIn("找不到 MinerU 运行时", logs[0])
        # 已在运行 + GPU 就绪
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 0}), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value=(
                    "DmlExecutionProvider name='NVIDIA GeForce RTX 3080 Ti'")), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs.append, wait=3))
        self.assertTrue(any("GPU 加速" in x for x in logs))
        logs2 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 0}), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value="CPUExecutionProvider"), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs2.append, wait=3))
        self.assertTrue(any("CPU 模式" in x for x in logs2))

    def test_start_cold_paths_and_failures(self):
        logs = []
        calls = []

        def fake_run(args, **kw):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout="已启动\n", stderr="")

        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=False), \
                patch.object(core, "fix_acl") as fix, \
                patch.object(core, "state", return_value={"running": False, "mem_mb": 0}), \
                patch.object(core, "clear_logs"), \
                patch.object(core, "_run", side_effect=fake_run), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value="CPUExecutionProvider"), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs.append, wait=3))
        self.assertTrue(fix.called)
        self.assertTrue(any("server" in c for c in calls))

        # returncode=1 + 权限提示 → fix_acl + 重试一次
        logs2 = []
        calls2 = []

        def fake_run2(args, **kw):
            calls2.append(args)
            return SimpleNamespace(returncode=1, stdout="fail\n", stderr="detail\n")

        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "fix_acl") as fix2, \
                patch.object(core, "state", return_value={"running": False, "mem_mb": 0}), \
                patch.object(core, "clear_logs"), \
                patch.object(core, "_run", side_effect=fake_run2), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value="CPUExecutionProvider"), \
                patch.object(core, "_tail_lines", return_value=["Credential configuration x"]), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs2.append, wait=3))
        self.assertGreaterEqual(len(calls2), 2)
        self.assertTrue(any("权限过宽" in x for x in logs2))
        self.assertTrue(fix2.called)

        # 启动命令超时 → 继续等待
        logs3 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "state", return_value={"running": False, "mem_mb": 0}), \
                patch.object(core, "clear_logs"), \
                patch.object(core, "_run", side_effect=subprocess.TimeoutExpired("x", 1)), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value="CPUExecutionProvider"), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs3.append, wait=3))
        self.assertTrue(any("启动命令超时" in x for x in logs3))

        # 超时未就绪 + 首次 managed 失败后补设成功
        logs4 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 0}), \
                patch.object(core, "_ensure_managed_mode", side_effect=[False, True]) as em, \
                patch.object(core, "status_text", side_effect=["", "", "DmlExecutionProvider"]), \
                patch.object(core, "_tail_lines", return_value=["l1", "l2"]), \
                patch.object(core, "LOG_DIR", "L"), \
                patch.object(core.time, "sleep"):
            self.assertTrue(self._run_start(logs4.append, wait=9))
        self.assertEqual(em.call_count, 2)

        logs5 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "acl_is_safe", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 0}), \
                patch.object(core, "_ensure_managed_mode", return_value=True), \
                patch.object(core, "status_text", return_value=""), \
                patch.object(core, "_tail_lines", return_value=["last line"]), \
                patch.object(core, "LOG_DIR", "L"), \
                patch.object(core.time, "sleep"):
            self.assertFalse(self._run_start(logs5.append, wait=3))
        self.assertTrue(any("仍未就绪" in x for x in logs5))
        self.assertTrue(any("last line" in x for x in logs5))

    def test_kill_paths(self):
        proc = _FakeProcess(7, cmd="x")

        def make_ps(proc_obj, timeout_raise=False):
            class _P(_PsutilBase):
                @staticmethod
                def Process(pid):
                    if timeout_raise:
                        def _wait(timeout=None):
                            raise _PsutilBase.TimeoutExpired()
                        proc_obj.wait = _wait
                    return proc_obj

            return _P

        with patch.object(core, "psutil", make_ps(proc)):
            self.assertTrue(core._kill(7))
        self.assertTrue(proc.terminated)
        proc2 = _FakeProcess(8, cmd="x")
        with patch.object(core, "psutil", make_ps(proc2, timeout_raise=True)):
            self.assertTrue(core._kill(8))
        self.assertTrue(proc2.killed)

        class _Deny(_PsutilBase):
            @staticmethod
            def Process(pid):
                raise _PsutilBase.AccessDenied()

        with patch.object(core, "psutil", _Deny), \
                patch.object(core, "_run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(core._kill(9))
        self.assertIn("taskkill", run.call_args[0][0][0])
        with patch.object(core, "psutil", None), \
                patch.object(core, "_run", side_effect=OSError("no taskkill")):
            self.assertFalse(core._kill(9))

    def test_stop_and_restart(self):
        logs = []
        with patch.object(core, "mineru_ready", return_value=False):
            self.assertFalse(core.stop(log=logs.append))
        # running + 残留清理成功 → True
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 50}), \
                patch.object(core, "_run", return_value=SimpleNamespace(
                    returncode=0, stdout="stopped\n", stderr="")), \
                patch.object(core, "port_in_use", side_effect=[True, False, False]), \
                patch.object(core, "engine_processes",
                             side_effect=[[(5, 10, "引擎")], [], []]), \
                patch.object(core, "_kill", return_value=True), \
                patch.object(core.time, "sleep"):
            self.assertTrue(core.stop(log=logs.append))
        joined = "\n".join(logs)
        self.assertIn("正在停止服务", joined)
        self.assertIn("引擎已完全停止", joined)
        self.assertIn("已清理残留", joined)
        # 未运行 + 无残留
        logs2 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "state", return_value={"running": False, "mem_mb": 0}), \
                patch.object(core, "port_in_use", return_value=False), \
                patch.object(core, "engine_processes", return_value=[]), \
                patch.object(core.time, "sleep"):
            self.assertTrue(core.stop(log=logs2.append))
        self.assertIn("服务未在运行", "\n".join(logs2))
        # 停止命令超时 + 杀不掉 → False（端口仍占用）
        logs3 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "state", return_value={"running": True, "mem_mb": 10}), \
                patch.object(core, "_run", side_effect=subprocess.TimeoutExpired("x", 1)), \
                patch.object(core, "port_in_use", return_value=True), \
                patch.object(core, "engine_processes",
                             side_effect=[[(5, 1, "引擎")], [(5, 1, "引擎")], [(5, 1, "引擎")]]), \
                patch.object(core, "_kill", return_value=False), \
                patch.object(core.time, "sleep"):
            self.assertFalse(core.stop(log=logs3.append))
        joined3 = "\n".join(logs3)
        self.assertIn("停止命令超时", joined3)
        self.assertIn("无法结束", joined3)
        self.assertIn("端口仍被占用", joined3)
        # 端口已释放但仍有进程 → False
        logs4 = []
        with patch.object(core, "mineru_ready", return_value=True), \
                patch.object(core, "state", return_value={"running": False, "mem_mb": 0}), \
                patch.object(core, "port_in_use", return_value=False), \
                patch.object(core, "engine_processes",
                             side_effect=[[(5, 1, "引擎")], [(5, 1, "引擎")],
                                          [(5, 1, "引擎")]]), \
                patch.object(core, "_kill", return_value=True), \
                patch.object(core.time, "sleep"):
            self.assertFalse(core.stop(log=logs4.append))
        self.assertIn("仍有进程存活", "\n".join(logs4))
        # restart 顺序
        order = []
        with patch.object(core, "stop", side_effect=lambda log=None: order.append("stop")), \
                patch.object(core, "start", side_effect=lambda log=None: (order.append("start"), True)[1]):
            self.assertTrue(core.restart(log=lambda m: None))
        self.assertEqual(order, ["stop", "start"])


class MineruOutputDirTests(unittest.TestCase):
    def test_custom_output_dir_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            out_file = os.path.join(home, "output_dir.txt")
            fixed = os.path.join(td, "固定输出")
            with patch.object(core, "MINERU_HOME", home), \
                    patch.object(core, "_OUT_FILE", out_file), \
                    patch.object(core, "_LAST_OUT_DIR", ""):
                self.assertEqual(core.custom_output_dir(), "")
                self.assertTrue(core.set_custom_output_dir(fixed))
                self.assertEqual(core.custom_output_dir(), os.path.abspath(fixed))
                self.assertTrue(os.path.isdir(fixed))
                self.assertTrue(core.set_custom_output_dir(""))
                self.assertEqual(core.custom_output_dir(), "")
            # 失败：目标路径被同名文件占住 → makedirs 抛错
            occupy = os.path.join(td, "occupied")
            open(occupy, "wb").close()
            with patch.object(core, "_OUT_FILE", os.path.join(td, "x.txt")):
                self.assertFalse(core.set_custom_output_dir(occupy))

    def test_output_dir_for_and_last_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            out_file = os.path.join(home, "output_dir.txt")
            src = os.path.join(td, "卷宗", "a.pdf")
            os.makedirs(os.path.dirname(src))
            compress = os.path.join(td, "固定")
            with patch.object(core, "MINERU_HOME", home), \
                    patch.object(core, "_OUT_FILE", out_file), \
                    patch.object(core, "_LAST_OUT_DIR", ""), \
                    patch.object(core, "OUTPUT_DIR", os.path.join(td, "global_out")):
                # 未设固定目录 → 源旁 output
                d = core.output_dir_for(src)
                self.assertEqual(d, os.path.join(os.path.dirname(src), "output"))
                self.assertEqual(core._LAST_OUT_DIR, d)
                self.assertEqual(core.default_out_path(src), os.path.join(d, "a.md"))
                # 设固定目录 → 用它
                core.set_custom_output_dir(compress)
                self.assertEqual(core.output_dir_for(src), os.path.abspath(compress))
                self.assertEqual(core.default_out_path(src),
                                 os.path.join(os.path.abspath(compress), "a.md"))
                self.assertEqual(core.last_output_dir(), os.path.abspath(compress))
                self.assertEqual(core.ensure_output_dir(), os.path.abspath(compress))
                # 最近目录不存在 → 回退固定目录；remember
                core.remember_output_dir(os.path.join(td, "不存在"))
                self.assertEqual(core.last_output_dir(), os.path.abspath(compress))
                core.remember_output_dir(os.path.abspath(compress))
                self.assertEqual(core.last_output_dir(), os.path.abspath(compress))
                core.remember_output_dir("")
                self.assertEqual(core._LAST_OUT_DIR, os.path.abspath(compress))
                # 清掉固定目录 → 回退旧全局 OUTPUT_DIR
                core.set_custom_output_dir("")
                core.remember_output_dir(os.path.join(td, "不存在"))
                d2 = core.last_output_dir()
                self.assertEqual(d2, os.path.join(td, "global_out"))
                self.assertTrue(os.path.isdir(d2))
                # makedirs 抛 OSError 不阻断
                with patch.object(core.os, "makedirs", side_effect=OSError("ro")):
                    self.assertEqual(core.output_dir_for(src),
                                     os.path.join(os.path.dirname(src), "output"))

    def test_open_path_and_popen_stream(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(core.open_path(os.path.join(td, "missing")))
            f = os.path.join(td, "f.txt")
            open(f, "wb").close()
            with patch.object(core.os, "startfile", create=True) as sf:
                self.assertTrue(core.open_path(f))
            self.assertTrue(sf.called)
            with patch.object(core.os, "startfile", create=True, side_effect=OSError("no")):
                self.assertFalse(core.open_path(f))
        calls = []

        def fake_popen(args, **kw):
            calls.append((args, kw))
            return SimpleNamespace(pid=1)

        with patch.object(core.subprocess, "Popen", side_effect=fake_popen), \
                patch.object(core, "child_env", return_value={"E": "1"}):
            core._popen_stream(["x"])
            core._popen_stream(["y"], env={"X": "2"})
        self.assertEqual(calls[0][1]["env"], {"E": "1"})
        self.assertEqual(calls[1][1]["env"], {"X": "2"})
        with patch.object(core.subprocess, "Popen", side_effect=fake_popen), \
                patch.object(core, "child_env", return_value={"E": "1"}), \
                patch.object(core.os, "name", "posix"):
            core._popen_stream(["z"])
        self.assertNotIn("creationflags", calls[2][1])


class ProgressTailTests(unittest.TestCase):
    def test_feed_progress_lines(self):
        snaps = []
        tail = core.ProgressTail(snaps.append, path="ignored.log", interval=0.05)
        tail._feed("page_count=60, window_size=30\n")
        self.assertEqual(tail.total, 60)
        tail._feed("Hybrid processing window 1/2: pages 1-30/60 (30 pages)\n")
        self.assertEqual((tail.win_start, tail.total, tail.phase), (1, 60, "版面分析"))
        tail._feed("Layout Predict:  10%|█         | 3/30 [00:01<00:09, 3.3it/s]\n")
        self.assertEqual((tail.done, tail.sub_done, tail.sub_total), (3, 3, 60))
        self.assertGreater(tail._pct, 0)
        # 不完整行先缓存，凑齐后再解析
        tail._feed("Layout Predict:  50%|██")
        self.assertEqual(tail.done, 3)
        tail._feed("        | 15/30 [00:02<00:02, 3.3it/s]\n")
        self.assertEqual(tail.done, 15)
        # n=0 不推进
        tail._feed("Layout Predict: 0%| | 0/0 [00:00<00:00]\n")
        self.assertEqual(tail.done, 15)
        # 其他任务 → 阶段与子计数
        tail._feed("OCR-det: 45%|████▌ | 352/781 [00:06<00:07, 55it/s]\n")
        self.assertEqual(tail.phase, "文字检测")
        self.assertEqual((tail.sub_done, tail.sub_total), (352, 781))
        pct_after_det = tail._pct
        # 同一阶段内分子倒退（跨窗口重置）不倒退
        tail._feed("OCR-det:  5%|▌ | 10/781 [00:01<00:09, 10it/s]\n")
        self.assertEqual(tail.sub_done, 352)
        self.assertEqual(tail._pct, pct_after_det)
        tail._feed("Table-wireless Predict: 50%| | 5/10 [00:01<00:01]\n")
        self.assertEqual(tail.phase, "表格识别")
        tail._feed("Table orientation det: 50%| | 1/2 [00:01<00:01]\n")
        self.assertEqual(tail.phase, "表格识别")
        self.assertEqual(tail.sub_done, 5)
        tail._feed("OCR-seal: 50%| | 1/2 [00:01<00:01]\n")
        self.assertEqual(tail.phase, "印章识别")
        tail._feed("OCR-rec Predict: 83%| | 1182/1430 [00:04<00:01, 139it/s]\n")
        self.assertEqual(tail.phase, "文字识别")
        self.assertEqual(tail.sub_done, 1182)
        tail._feed("OCR-rec Predict: 10%| | 5/1430 [00:04<00:01, 139it/s]\n")
        self.assertEqual(tail.sub_done, 1182)
        pct_before_fin = tail._pct
        tail._feed("model_list infer finished, pages=60, cost=1.0\n")
        self.assertEqual(tail.phase, "生成 Markdown")
        self.assertGreaterEqual(tail._pct, 94.0)
        self.assertGreater(tail._pct, pct_before_fin)
        # \r 在同一块里挤多条
        tail2 = core.ProgressTail(lambda info: None, path="ignored.log")
        tail2._feed("page_count=20, window_size=10\rLayout Predict: 50%| | 5/10 [00:00<00:00]\r")
        self.assertEqual((tail2.total, tail2.done), (20, 5))
        # 未知/空行与超上限
        tail2._feed("\n   \n")
        tail2._bump_pct(150)
        self.assertEqual(tail2._pct, 99.0)
        snap = tail2.snapshot()
        for key in ("done", "total", "percent", "phase", "sub_done", "sub_total", "elapsed"):
            self.assertIn(key, snap)
        self.assertIsInstance(snap["percent"], int)
        tail2.stop()
        self.assertTrue(tail2._stop_evt.is_set())

    def test_read_new_and_run_thread(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "parse.log")
            tail = core.ProgressTail(lambda info: None, path=p)
            self.assertEqual(tail._read_new(), "")        # 文件不存在
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write("line1\n")
            self.assertEqual(tail._read_new(), "line1\n")
            self.assertEqual(tail._read_new(), "")        # 无新内容
            with open(p, "w", encoding="utf-8", newline="") as fh:   # 截断变小 → 重置偏移重读
                fh.write("x")
            self.assertEqual(tail._read_new(), "x")
            # 真实线程：启动后追加日志，应收到至少一次回调
            got = []
            t = core.ProgressTail(got.append, path=p, interval=0.05)
            t.start()
            try:
                with open(p, "a", encoding="utf-8") as fh:
                    fh.write("\npage_count=9, window_size=9\n")
            finally:
                deadline = time.time() + 3.0
                while time.time() < deadline and not got:
                    time.sleep(0.02)
                t.stop()
                t.join(timeout=2)
            self.assertTrue(got)
            self.assertFalse(t.is_alive())
            # 缺文件时 run 也能心跳并退出
            got2 = []
            t2 = core.ProgressTail(got2.append, path=os.path.join(td, "none.log"),
                                   interval=0.01)
            t2.start()
            try:
                deadline = time.time() + 3.0
                while time.time() < deadline and not got2:
                    time.sleep(0.02)
            finally:
                t2.stop()
                t2.join(timeout=2)
            self.assertTrue(got2)


class _Lines:
    def __init__(self, lines):
        self.lines = list(lines or [])
        self.closed = False

    def readline(self):
        return self.lines.pop(0) if self.lines else ""

    def close(self):
        self.closed = True


class _ProcOk:
    def __init__(self, pid=123, code=0, lines=None):
        self.pid = pid
        self.returncode = code
        self.stdout = _Lines(lines)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode


class MineruParseExtraTests(unittest.TestCase):
    def test_parse_file_early_failures(self):
        logs = []
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(core.parse_file(os.path.join(td, "no.pdf"), log=logs.append),
                             (False, "文件不存在"))
            src = os.path.join(td, "a.pdf")
            open(src, "wb").close()
            with patch.object(core, "mineru_ready", return_value=False):
                self.assertEqual(core.parse_file(src, log=logs.append)[1],
                                 "找不到 MinerU 运行时")
            with patch.object(core, "mineru_ready", return_value=True), \
                    patch.object(core, "state", return_value={"running": False}), \
                    patch.object(core, "start", return_value=False):
                self.assertEqual(core.parse_file(src, log=logs.append)[1],
                                 "引擎启动失败，无法解析")

    def test_parse_file_success_with_progress_and_flags(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "卷.pdf")
            open(src, "wb").close()
            out = os.path.join(td, "output", "卷.md")
            captured = {}

            def fake_popen(args):
                captured["args"] = args
                target = args[args.index("-o") + 1]
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("# 稿\n")
                return _ProcOk(lines=["解析完成\n", "warning: x\n"])

            stops = []

            class _FakeTail:
                def __init__(self, cb):
                    self.cb = cb

                def start(self):
                    pass

                def stop(self):
                    stops.append(True)

            with patch.object(core, "mineru_ready", return_value=True), \
                    patch.object(core, "state", return_value={"running": True}), \
                    patch.object(core, "_popen_stream", side_effect=fake_popen), \
                    patch.object(core, "ProgressTail", _FakeTail):
                ok, msg = core.parse_file(src, out_md=out, force=True,
                                          progress=lambda info: None, log=lambda m: None)
            self.assertTrue(ok, msg)
            self.assertIn("--pages", captured["args"])
            self.assertIn("--force", captured["args"])
            self.assertTrue(stops)

    def test_parse_file_popen_exception_and_replace_failure(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "a.png")
            open(src, "wb").close()
            out = os.path.join(td, "output", "a.md")
            logs = []
            with patch.object(core, "mineru_ready", return_value=True), \
                    patch.object(core, "state", return_value={"running": True}), \
                    patch.object(core, "_popen_stream", side_effect=RuntimeError("boom")):
                ok, msg = core.parse_file(src, out_md=out, log=logs.append)
            self.assertEqual((ok, msg), (False, "解析异常"))
            self.assertTrue(any("解析异常" in x for x in logs))

            def fake_popen(args):
                target = args[args.index("-o") + 1]
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("# 稿\n")
                return _ProcOk()

            with patch.object(core, "mineru_ready", return_value=True), \
                    patch.object(core, "state", return_value={"running": True}), \
                    patch.object(core, "_popen_stream", side_effect=fake_popen), \
                    patch.object(core.os, "replace", side_effect=OSError("locked")):
                ok, msg = core.parse_file(src, out_md=out, log=logs.append)
            self.assertEqual((ok, msg), (False, "写入失败"))
            self.assertTrue(any("写入失败" in x for x in logs))

    def test_parse_file_pdf_args_exclude_pages_for_image(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "x.png")
            open(src, "wb").close()
            out = os.path.join(td, "output", "x.md")
            seen = []

            def fake_popen(args):
                seen.append(list(args))
                target = args[args.index("-o") + 1]
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("ok")
                return _ProcOk()

            with patch.object(core, "mineru_ready", return_value=True), \
                    patch.object(core, "state", return_value={"running": True}), \
                    patch.object(core, "_popen_stream", side_effect=fake_popen):
                ok, _msg = core.parse_file(src, out_md=out, log=lambda m: None)
            self.assertTrue(ok)
            self.assertNotIn("--pages", seen[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
