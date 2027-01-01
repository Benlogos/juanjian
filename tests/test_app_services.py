# -*- coding: utf-8 -*-
"""应用服务层（juanjian_app）无头测试：不启动 Tk / 不依赖 Qt。"""
from __future__ import annotations

import os
import queue
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths
import mineru_core
from juanjian_app import (config as app_cfg, desens_service as app_desens,
                          engine_service, lifecycle, parse_service,
                          selfcheck_service, tool_windows)


class ConfigTests(unittest.TestCase):
    def test_gui_config_and_close_action_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "home_dir", return_value=tmp):
                self.assertEqual(app_cfg.load_gui_config(), {})
                app_cfg.save_gui_config({"win_w": 1200, "close_action": "exit"})
                got = app_cfg.load_gui_config()
                self.assertEqual(got["win_w"], 1200)
                self.assertEqual(app_cfg.get_close_action(got), "exit")
                self.assertEqual(app_cfg.get_close_action({"close_action": "bogus"}), "tray")
                self.assertEqual(app_cfg.get_close_action(None), "tray")
                cfg = {}
                self.assertEqual(app_cfg.set_close_action(cfg, "EXIT"), "exit")
                self.assertEqual(cfg["close_action"], "exit")

    def test_model_prompt_pref_roundtrip_and_normalize(self):
        self.assertEqual(app_cfg.get_model_prompt(None), "ask")
        self.assertEqual(app_cfg.get_model_prompt({}), "ask")
        self.assertEqual(app_cfg.get_model_prompt({"model_prompt": "bogus"}), "ask")
        self.assertEqual(app_cfg.get_model_prompt({"model_prompt": "never"}), "never")
        cfg = {}
        self.assertEqual(app_cfg.set_model_prompt(cfg, "NEVER"), "never")
        self.assertEqual(cfg["model_prompt"], "never")
        self.assertEqual(app_cfg.set_model_prompt(cfg, "ask"), "ask")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "home_dir", return_value=tmp):
                app_cfg.save_gui_config({"model_prompt": "never"})
                self.assertEqual(app_cfg.get_model_prompt(app_cfg.load_gui_config()), "never")

    def test_theme_setting_read_write_and_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(paths, "home_dir", return_value=tmp):
                with mock.patch.dict(os.environ, {"JUANJIAN_THEME": ""}):
                    self.assertEqual(app_cfg.read_theme_setting(), "light")
                    self.assertEqual(app_cfg.write_theme_setting("dark"), "dark")
                    self.assertEqual(app_cfg.read_theme_setting(), "dark")
                    with self.assertRaises(ValueError):
                        app_cfg.write_theme_setting("neon")
                with mock.patch.dict(os.environ, {"JUANJIAN_THEME": "light"}):
                    self.assertEqual(app_cfg.read_theme_setting(), "light")

    def test_workbench_payload_and_sanitize(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, "卷一.pdf")
            out_md = os.path.join(tmp, "卷一.md")
            missing = os.path.join(tmp, "gone.pdf")
            for p in (pdf, out_md):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("x")
            payload = app_cfg.build_workbench_payload(
                view="parse",
                files=[{"path": pdf, "status": "完成", "out": out_md},
                       {"path": missing, "status": "完成", "out": ""},
                       {"path": pdf + "2", "status": "完成", "out": out_md}],
                d_files=[{"path": out_md, "status": "完成"},
                         {"path": missing, "status": "待脱敏"}],
                last_redact={"pdf": pdf}, last_tool={"label": "OCR 校阅台"},
                saved_at="2026-12-30 12:00:00")
            self.assertEqual(len(payload["files"]), 3)   # 按 path 非空保留，清洗时再验文件
            self.assertEqual(payload["version"], 1)
            cleaned = app_cfg.sanitize_workbench_state(payload)
            self.assertEqual(len(cleaned["files"]), 1)
            self.assertEqual(cleaned["files"][0]["status"], "完成")
            self.assertEqual(cleaned["d_files"], [{"path": out_md, "status": "完成"}])
            self.assertEqual(cleaned["last_redact"], {"pdf": pdf})
            self.assertEqual(cleaned["last_tool"], {"label": "OCR 校阅台"})
            self.assertEqual(cleaned["view"], "parse")
            # 文件在但 out 丢了 → 完成态回退待解析；未知 view → home
            bad = app_cfg.sanitize_workbench_state({
                "view": "hack", "files": [{"path": pdf, "status": "完成", "out": missing}],
                "d_files": [{"path": out_md, "status": "完成"}],
                "last_redact": {"pdf": missing}, "last_tool": {"foo": 1}})
            self.assertEqual(bad["files"][0], {"path": pdf, "status": "待解析", "out": ""})
            self.assertEqual(bad["d_files"], [{"path": out_md, "status": "完成"}])
            self.assertIsNone(bad["last_redact"])
            self.assertIsNone(bad["last_tool"])
            self.assertEqual(bad["view"], "home")
            self.assertIsNone(app_cfg.sanitize_workbench_state(["not", "dict"]))


class EngineServiceTests(unittest.TestCase):
    def test_probe_throttling_detail_request_merges(self):
        q = queue.Queue()
        started = []

        class FakeThread:
            def __init__(self, target, args, daemon):
                self.target, self.args, self.daemon = target, args, daemon
                started.append(self)

            def start(self):
                pass

        calls = []

        def probe(detail):
            calls.append(detail)
            return {"running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0}

        ec = engine_service.EngineController(probe, q)
        with mock.patch.object(engine_service.threading, "Thread", FakeThread):
            self.assertTrue(ec.refresh(busy=False))      # 首轮 detail
            self.assertEqual(started[-1].args, (True,))
            self.assertTrue(ec.refresh(busy=True) is False)  # busy 时不探测
        ec.probing = True
        with mock.patch.object(engine_service.threading, "Thread", FakeThread):
            self.assertFalse(ec.spawn_probe(detail=True))    # 已有探测在跑 → 记下 detail
            self.assertTrue(ec.want_detail)
            ec.probing = False
            self.assertTrue(ec.spawn_probe(detail=False))    # 补跑时带上 detail
            self.assertEqual(started[-1].args, (True,))
        # 执行线程体，把结果放回队列
        started[-1].target(*started[-1].args)
        self.assertEqual(calls, [True])
        self.assertEqual(q.get_nowait()["running"], False)
        self.assertFalse(ec.probing)
        # probe 抛异常 → error 事件，界面不崩
        ec2 = engine_service.EngineController(lambda _d: (_ for _ in ()).throw(RuntimeError("boom")),
                                              queue.Queue())
        with mock.patch.object(engine_service.threading, "Thread", FakeThread):
            ec2.spawn_probe(False)
            started[-1].target(*started[-1].args)
        self.assertIn("error", ec2.state_q.get_nowait())

    def test_apply_state_transitions_and_busy_ignore(self):
        ec = engine_service.EngineController(lambda _d: {}, queue.Queue())
        self.assertIsNone(ec.apply_state({"running": True}, busy=True))
        res = ec.apply_state({"running": True, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self.assertEqual(res["status_key"], "running_checking")
        res = ec.apply_state({"running": True, "gpu_ready": False, "gpu_name": "", "mem_mb": 12})
        self.assertEqual(res["status_key"], "running_loading")
        self.assertEqual(res["mem_mb"], 12)
        res = ec.apply_state({"running": True, "gpu_ready": True, "gpu_name": "NVIDIA RTX", "mem_mb": 77})
        self.assertEqual(res["status_key"], "running_gpu")
        self.assertEqual(res["gpu_text"], "NVIDIA RTX")
        # 快路径不带 gpu 信息：沿用上次已知，不降级
        res = ec.apply_state({"running": True, "gpu_ready": None, "gpu_name": "", "mem_mb": 77})
        self.assertEqual(res["status_key"], "running_gpu")
        self.assertEqual(res["gpu_text"], "NVIDIA RTX")
        # 停止：gpu 信息作废
        res = ec.apply_state({"running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self.assertEqual(res["status_key"], "stopped")
        self.assertIsNone(ec.gpu_ready)
        self.assertEqual(ec.gpu_name, "")
        self.assertEqual(ec.apply_state({"error": "x"}), {"error": True})
        ec.note_gpu("RTX 3080 Ti")
        self.assertTrue(ec.gpu_ready)
        self.assertEqual(ec.subtitle_parts(lambda n: n[:3]), ["RTX", "DirectML 加速"])
        ec.mark_stopped()
        self.assertFalse(ec.running)
        self.assertEqual(ec.subtitle_parts(lambda n: n), [])


class ParseServiceTests(unittest.TestCase):
    def test_pending_and_progress_text(self):
        files = [{"path": "a", "status": "待解析"}, {"path": "b", "status": "完成 · 1.0s"},
                 {"path": "c", "status": "失败 · x"}]
        self.assertEqual(parse_service.pending_paths(files), ["a", "c"])
        self.assertEqual(parse_service.format_progress(None, 3), "排队中 … · 3s")
        self.assertIn("3/10", parse_service.format_progress(
            {"phase": "版面分析", "done": 3, "total": 10, "elapsed": 5}, 5))
        self.assertIn("文字识别 12/40", parse_service.format_progress(
            {"phase": "文字识别", "sub_done": 12, "sub_total": 40, "total": 10,
             "done": 3, "elapsed": 5}, 5))

    def test_progress_tracker_marks_and_elapsed(self):
        tr = parse_service.ProgressTracker()
        tr.reset(now=100.0)
        self.assertTrue(tr.active)
        self.assertIsNone(tr.apply_tick({"percent": 10, "phase": "版面分析",
                                         "done": 1, "total": 10, "elapsed": 1}))
        line = tr.apply_tick({"percent": 26, "phase": "版面分析",
                              "done": 3, "total": 10, "elapsed": 2})
        self.assertIn("进度 26%", line)
        self.assertIn("3/10 页", line)
        self.assertIsNone(tr.apply_tick({"percent": 27, "phase": "版面分析",
                                         "done": 3, "total": 10, "elapsed": 3}))
        self.assertIsNotNone(tr.elapsed_tick(100.5, parsing=True))
        self.assertIsNone(tr.elapsed_tick(101.0, parsing=True))
        got = tr.elapsed_tick(101.6, parsing=True)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 27)
        tr.finish()
        self.assertFalse(tr.active)
        self.assertIsNone(tr.elapsed_tick(200.0, parsing=True))

    def test_run_parse_batch_success_failure_progress_and_done(self):
        pq, gq = queue.Queue(), queue.Queue()

        def fake_parse(path, out_md, tier, log, cancel, progress):
            if os.path.basename(path) == "bad.pdf":
                raise RuntimeError("boom")
            progress({"percent": 50, "phase": "版面分析", "done": 1, "total": 2, "elapsed": 1})
            log("ok-log", "dim")
            return True, "9.0s"

        logs = []
        n = parse_service.run_parse_batch(
            ["F:/案/good.pdf", "F:/案/bad.pdf"], "basic", threading.Event(),
            pq, gq, log_fn=lambda m, t="info": logs.append((m, t)),
            parse_fn=fake_parse, out_path_fn=lambda p: p.replace(".pdf", ".md"))
        self.assertEqual(n, 1)
        events = []
        while not pq.empty():
            events.append(pq.get_nowait())
        statuses = [e for e in events if e[0] == "status"]
        self.assertEqual(statuses[0][2], "解析中")
        self.assertTrue(any(e[0] == "status" and e[2].startswith("完成 ·") for e in events))
        self.assertTrue(any(e[0] == "status" and e[2] == "失败 · 异常" for e in events))
        self.assertTrue(any(e[0] == "out" and e[1] == "F:/案/good.pdf" and e[2].endswith(".md")
                            for e in events))
        self.assertEqual(events[-1], ("done", 1, 2))
        self.assertTrue(any("解析异常" in x[0] for x in logs))
        g_events = []
        while not gq.empty():
            g_events.append(gq.get_nowait())
        self.assertIn(("reset",), g_events)
        self.assertTrue(any(x[0] == "tick" for x in g_events))
        self.assertIn(("finish",), g_events)

    def test_run_parse_batch_cancel_marks_remaining(self):
        pq, gq = queue.Queue(), queue.Queue()
        evt = threading.Event()
        evt.set()
        n = parse_service.run_parse_batch(
            ["a.pdf", "b.pdf"], "basic", evt, pq, gq,
            parse_fn=lambda *a, **k: (True, "x"),
            out_path_fn=lambda p: p + ".md")
        self.assertEqual(n, 0)
        statuses = [pq.get_nowait() for _ in range(pq.qsize())]
        self.assertEqual([e[2] for e in statuses if e[0] == "status"], ["已取消", "已取消"])
        self.assertEqual(statuses[-1], ("done", 0, 2))


class DesensServiceTests(unittest.TestCase):
    def test_build_opts_modes_and_manual_merge(self):
        opts = app_desens.build_desens_opts(
            level="manual", enable={"a": True},
            d_keep=[{"term": "甲", "action": "keep", "repl": ""}],
            d_terms=["乙", "甲"], mask_judicial=True, gen_map=True,
            source="F:/x.md", model_candidates=["甲"])
        self.assertEqual(opts["mode"], "redact")
        self.assertEqual(opts["level"], "keep")
        self.assertTrue(opts["custom"])
        self.assertEqual([m["term"] for m in opts["manual"]], ["甲", "乙"])
        self.assertEqual(opts["enable"], {"a": True})
        self.assertTrue(opts["mask_judicial"])
        self.assertTrue(opts["gen_map"])
        self.assertEqual(opts["model_candidates"], ["甲"])
        self.assertEqual(app_desens.build_desens_opts(level="mark", enable={})["mode"], "mark")
        self.assertEqual(app_desens.build_desens_opts(level="hard", enable={})["mode"], "redact")
        self.assertEqual(app_desens.build_desens_opts(level="hard", enable={})["level"], "hard")

    def test_fingerprint_stable(self):
        self.assertEqual(app_desens.opts_fingerprint({"b": 1, "a": 2}),
                         app_desens.opts_fingerprint({"a": 2, "b": 1}))
        self.assertNotEqual(app_desens.opts_fingerprint({"a": 1}),
                            app_desens.opts_fingerprint({"a": 2}))

    def test_preview_result_decision_stale_recompute_show(self):
        item = ("preview", {"ok": 1}, "F:/a.md", 2, "S1")
        self.assertEqual(app_desens.preview_result_decision(
            item, current_req_id=3, target_path="F:/a.md",
            current_sig_fn=lambda _p: "S1"), ("stale", None))
        self.assertEqual(app_desens.preview_result_decision(
            item, current_req_id=2, target_path="F:/a.md",
            current_sig_fn=lambda _p: "S2"), ("recompute", "F:/a.md"))
        action, payload = app_desens.preview_result_decision(
            item, current_req_id=2, target_path="F:/a.md",
            current_sig_fn=lambda _p: "S1")
        self.assertEqual(action, "show")
        self.assertEqual(payload, ({"ok": 1}, "F:/a.md"))
        # 不是当前预览目标 → 不做选项重算检查
        self.assertEqual(app_desens.preview_result_decision(
            item, current_req_id=2, target_path="F:/b.md",
            current_sig_fn=lambda _p: "CHANGED"), ("show", ({"ok": 1}, "F:/a.md")))

    def test_preview_worker_success_and_error(self):
        q = queue.Queue()

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                return {"text": txt + "!", "opts": opts}

        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "a.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("原文")
            app_desens.run_preview_worker(p, {"m": 1}, 5, "SIG", q, desens_module=FakeDes)
            kind, res, path, req, sig = q.get_nowait()
            self.assertEqual((kind, res["text"], path, req, sig), ("preview", "原文!", p, 5, "SIG"))
            logs = []
            app_desens.run_preview_worker(os.path.join(tmp, "nope.md"), {}, 6, "S",
                                          q, desens_module=FakeDes,
                                          log_fn=lambda m, t="info": logs.append(m))
            events = [q.get_nowait(), q.get_nowait()]
            self.assertEqual(events[0][0], "preview_fail")
            self.assertEqual(events[0][2], 6)
            self.assertEqual(events[1], ("idle", 6))
            self.assertTrue(any("预览失败" in m for m in logs))

    def test_desens_worker_events_and_stat_messages(self):
        q = queue.Queue()
        calls = []

        class FakeDes:
            @staticmethod
            def run_file(path, opts=None, outdir=None):
                if path.endswith("bad.md"):
                    raise RuntimeError("nope")
                return {"total": 2, "mode": "redact", "tag": "标准", "stats": {"姓名": 2},
                        "main": path + ".out.md", "leaks": 0, "residual_hard": 0}

        class FakeCore:
            @staticmethod
            def remember_output_dir(d):
                calls.append(d)

        logs = []
        n = app_desens.run_desens_worker(
            [("F:/a.md", {"x": 1}), ("F:/bad.md", {"x": 1}), ("F:/c.md", None)], "out",
            q, desens_module=FakeDes, core_module=FakeCore,
            log_fn=lambda m, t="info": logs.append((m, t)))
        self.assertEqual(n, 1)
        self.assertEqual(calls, ["out"])
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        self.assertEqual(events[-1], ("done", 1, 3))
        self.assertTrue(any(e == ("status", "F:/a.md", "完成") for e in events))
        self.assertTrue(any(e == ("status", "F:/bad.md", "失败") for e in events))
        self.assertTrue(any(e[0] == "stat" for e in events))
        msgs = app_desens.format_stat_messages("a.md", {
            "total": 2, "mode": "redact", "tag": "标准", "stats": {"姓名": 2},
            "main": "a.脱敏.md", "leaks": 1, "residual_hard": 0})
        self.assertTrue(any("残留自检未通过" in m for m, _ in msgs))
        self.assertTrue(any("产物已按脱敏名保存" in m for m, _ in msgs))
        self.assertIn("残留自检通过", app_desens.stat_summary(
            {"total": 2, "mode": "redact", "tag": "标准", "leaks": 0, "residual_hard": 0}))
        self.assertIn("残留自检未通过", app_desens.stat_summary(
            {"total": 2, "mode": "redact", "tag": "标准", "leaks": 1}))


class ToolWindowAndLifecycleTests(unittest.TestCase):
    def test_tool_window_registry_and_polling(self):
        class Proc:
            def __init__(self, code):
                self.code = code

            def poll(self):
                return self.code

        procs = []
        p1 = Proc(None)
        rec1 = tool_windows.record_launch(procs, p1, label="速查", script="quickfind_ui.py",
                                          args=["--x"], now=100.0)
        self.assertEqual(tool_windows.active_windows(procs), [rec1])
        self.assertEqual(tool_windows.poll_windows(procs, lambda *a: None, lambda: "", lambda r: None,
                                                   now=101.0), [])
        p1.code = 0
        logs, closed = [], []
        done = tool_windows.poll_windows(
            procs, lambda m, t="info": logs.append((m, t)), lambda: " · tail",
            lambda r: closed.append(r), now=102.5)
        self.assertEqual(len(done), 1)
        self.assertTrue(rec1["done"])
        self.assertEqual(rec1["code"], 0)
        self.assertIn("速查 已关闭（用时 2 秒）", logs[0][0])
        self.assertEqual(closed[0], rec1)
        self.assertEqual(tool_windows.active_windows(procs), [])
        self.assertEqual(tool_windows.last_window(procs), rec1)
        p2 = Proc(3)
        rec2 = tool_windows.record_launch(procs, p2, label="校阅台", script="x", args=[], now=1.0)
        logs2, closed2 = [], []
        tool_windows.poll_windows(
            procs, lambda m, t="info": logs2.append((m, t)), lambda: " · boom",
            lambda r: closed2.append(r), now=2.0)
        self.assertTrue(rec2["done"])
        self.assertIn("异常退出（退出码 3", logs2[0][0])
        self.assertIn("boom", logs2[0][0])
        self.assertEqual(tool_windows.format_elapsed(75), "1 分 15 秒")
        # 超过 20 条只保留最近 20 条
        many = []
        for i in range(25):
            tool_windows.record_launch(many, Proc(0), label=str(i), script="s", args=[])
        self.assertEqual(len(many), 20)

    def test_lifecycle_busy_description_cleanup_and_prompt(self):
        class Proc:
            def __init__(self, pid, code=None):
                self.pid, self.code = pid, code
                self.waited = 0

            def poll(self):
                return self.code

            def terminate(self):
                self.code = -1

            def wait(self, timeout=None):
                self.waited += 1
                return 0

        class ToolProc:
            def __init__(self, pid, code=None):
                self.pid, self.code = pid, code

            def poll(self):
                return self.code

        class Tray:
            stopped = 0

            def stop(self):
                self.stopped += 1

        evt = threading.Event()
        tray = Tray()
        model = Proc(9001)
        tool = ToolProc(9002)
        app = types.SimpleNamespace(
            parsing=True, busy=False, _parse_cancel=evt, _model_proc=model,
            _review_procs=[{"proc": tool, "done": False},
                           {"proc": ToolProc(9003, 0), "done": True}],
            _tray=tray,
            active_review_windows=lambda: [{"proc": tool}])
        desc = lifecycle.busy_description(app)
        self.assertIn("正在解析文档", desc)
        self.assertIn("1 个工具窗口", desc)
        self.assertIn("DeTars 模型进程", desc)
        self.assertNotIn("后台脱敏", desc)
        killed = []
        with mock.patch.object(mineru_core, "_kill", side_effect=lambda pid: killed.append(pid)):
            lifecycle.cleanup_for_close(app, stop_tools=True)
        self.assertTrue(evt.is_set())
        self.assertEqual(sorted(killed), [9001, 9002])
        self.assertEqual(model.waited, 1)
        self.assertEqual(tray.stopped, 1)
        self.assertIsNone(app._tray)
        self.assertIsNone(lifecycle.request_exit_prompt(""))
        title, text = lifecycle.request_exit_prompt("正在解析文档")
        self.assertIn("仍有任务", title)
        self.assertIn("确定要退出", text)
        cfg = {}
        saved = []
        self.assertEqual(lifecycle.persist_close_action(cfg, "bogus", saved.append), "tray")
        self.assertEqual(cfg["close_action"], "tray")
        self.assertEqual(saved, [cfg])
        self.assertEqual(lifecycle.close_action({"close_action": "EXIT"}), "exit")


class SelfcheckServiceTests(unittest.TestCase):
    def test_hidden_kwargs_and_run_selfcheck(self):
        kw_nt = selfcheck_service.hidden_process_kwargs("nt")
        self.assertIn("creationflags", kw_nt)
        self.assertIn("startupinfo", kw_nt)
        self.assertEqual(kw_nt["startupinfo"].wShowWindow, 0)
        self.assertEqual(selfcheck_service.hidden_process_kwargs("posix"), {})
        seen = {}

        class Result:
            stdout = "out\n"
            stderr = "err\n"
            returncode = 0

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            seen["kw"] = kw
            return Result()

        out, code = selfcheck_service.run_selfcheck(root="F:/root", runner=fake_run,
                                                    env={"PATH": "x"})
        self.assertEqual((out, code), ("out\nerr\n", 0))
        self.assertEqual(seen["cmd"][1:], ["-u", os.path.join("F:/root", "selfcheck.py")])
        self.assertEqual(seen["kw"]["cwd"], "F:/root")
        self.assertEqual(seen["kw"]["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(seen["kw"]["timeout"], 240)


if __name__ == "__main__":
    unittest.main()
