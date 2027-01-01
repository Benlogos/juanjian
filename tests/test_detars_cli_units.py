# -*- coding: utf-8 -*-
"""DeTars CLI 单元测试（覆盖率提升）：切块 / 断点核对 / 续跑 / 主流程（注入假 detars_pii，不加载真模型）。

主流程测试用 `--device cpu` 避开 onnxruntime，并把 `detars_pii` 换成内存里的假模块。
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import detars_bridge as B
import detars_cli as C


def _events(captured):
    out = []
    for line in captured.getvalue().splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


class DetarsCliSplitTests(unittest.TestCase):
    def test_split_chunks_with_page_markers(self):
        text = "甲<!-- page 1 of 2 -->乙<!-- page 2 of 2 -->丙"
        chunks = C.split_chunks(text, 10)
        self.assertEqual("".join(chunks), text)
        self.assertEqual(len(chunks), 3)
        chunks2 = C.split_chunks(text, 1000)
        self.assertEqual(chunks2, [text])
        self.assertEqual(C.split_chunks(text, 10), chunks)   # 确定性

    def test_split_chunks_without_markers_cuts_at_newline_or_hard(self):
        text = "行一内容\n行二内容\n行三内容\n"
        chunks = C.split_chunks(text, 8)
        self.assertEqual("".join(chunks), text)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(chunk.endswith("\n") or i == len(chunks) - 1
                            for i, chunk in enumerate(chunks)))
        hard = "abcdefghijklmnopqrstuvwxyz"
        chunks_h = C.split_chunks(hard, 6)
        self.assertEqual(chunks_h, ["abcdef", "ghijkl", "mnopqr", "stuvwx", "yz"])
        self.assertEqual(C.split_chunks("", 10), [""])

    def test_md_sha256(self):
        self.assertEqual(C._md_sha256("abc"), hashlib.sha256(b"abc").hexdigest())


class DetarsCliProgressTests(unittest.TestCase):
    def test_progress_roundtrip_and_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            prog = os.path.join(td, "p.progress")
            self.assertIsNone(C._read_progress(prog))
            C._write_progress(prog, {"a": 1, "中文": "值"})
            self.assertEqual(C._read_progress(prog), {"a": 1, "中文": "值"})
            _write(prog, "{broken")
            self.assertIsNone(C._read_progress(prog))
            _write(prog, "[1, 2]")
            self.assertIsNone(C._read_progress(prog))
            _write(prog, "123")
            self.assertIsNone(C._read_progress(prog))

    def _setup(self, td, info, part_lines=None, text="0123456789"):
        prog = os.path.join(td, "p.progress")
        part = os.path.join(td, "p.jsonl")
        for p in (prog, part):
            if os.path.exists(p):
                os.remove(p)
        if info is not None:
            C._write_progress(prog, info)
        if part_lines is not None:
            _write(part, "".join(part_lines))
        return prog, part

    def test_load_resumed_validations(self):
        base = {"version": 2, "md_sha256": "h", "chunk_chars": 10, "total": 2,
                "done": 1, "part_lines": 1}
        span = {"label": "PERSON", "text": "01", "start": 0, "end": 2}
        with tempfile.TemporaryDirectory() as td:
            # 无断点
            prog, part = self._setup(td, None)
            self.assertEqual(C._load_resumed(prog, part, md_sha="h", chunk=10,
                                             total=2, text="0123456789"),
                             (0, [], "没有可用的断点记录"))
            # 哈希不一致
            prog, part = self._setup(td, base, [json.dumps(span) + "\n"])
            self.assertIn("哈希不一致",
                          C._load_resumed(prog, part, md_sha="x", chunk=10,
                                          total=2, text="0123456789")[2])
            # 分段字数不同
            self.assertIn("分段字数不同",
                          C._load_resumed(prog, part, md_sha="h", chunk=11,
                                          total=2, text="0123456789")[2])
            # 段数不同
            self.assertIn("段数不同",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=3, text="0123456789")[2])
            # 断点记录损坏
            bad = dict(base)
            bad["done"] = "不是数字"
            prog, part = self._setup(td, bad, [])
            self.assertEqual(C._load_resumed(prog, part, md_sha="h", chunk=10,
                                             total=2, text="0123456789")[2],
                             "断点记录损坏")
            # done <= 0 → 合法空
            prog, part = self._setup(td, dict(base, done=0), [])
            self.assertEqual(C._load_resumed(prog, part, md_sha="h", chunk=10,
                                             total=2, text="0123456789"), (0, [], ""))
            # done > total
            prog, part = self._setup(td, dict(base, done=3,
                                              part_lines=3), [])
            self.assertIn("超过总段数",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=2, text="0123456789")[2])
            # part 文件不在
            prog, part = self._setup(td, base, None)
            self.assertIn("不在了",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=2, text="0123456789")[2])
            # part 行数不符（含空行跳过）
            prog, part = self._setup(td, dict(base, part_lines=2),
                                     [json.dumps(span) + "\n", "\n"])
            self.assertIn("不一致",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=2, text="0123456789")[2])
            # 末尾半截行
            prog, part = self._setup(td, base, [json.dumps(span) + "\n", "{half"])
            msg = C._load_resumed(prog, part, md_sha="h", chunk=10,
                                  total=2, text="0123456789")[2]
            self.assertIn("半截行", msg)
            # 越界 span
            oob = dict(span, end=99)
            prog, part = self._setup(td, base, [json.dumps(oob) + "\n"])
            self.assertIn("越界",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=2, text="0123456789")[2])
            # 损坏的 span 字段
            bad_span = {"start": "abc", "end": 1}
            prog, part = self._setup(td, base, [json.dumps(bad_span) + "\n"])
            self.assertIn("损坏的 span",
                          C._load_resumed(prog, part, md_sha="h", chunk=10,
                                          total=2, text="0123456789")[2])
            # 成功
            prog, part = self._setup(td, base, [json.dumps(span) + "\n"])
            done, spans, reason = C._load_resumed(prog, part, md_sha="h", chunk=10,
                                                  total=2, text="0123456789")
            self.assertEqual((done, spans, reason), (1, [span], ""))


class _FakeDetector:
    """假模型：每次 detect 把 chunk 里最后一小段标成 PERSON；可配置中途 KeyboardInterrupt。"""

    state = {"calls": 0, "interrupt_at": None, "spans_by_chunk": None,
             "providers": None, "init": []}

    def __init__(self):
        self._calls = 0
        if self.state["providers"] is not None:
            self._engine = types.SimpleNamespace(
                session=types.SimpleNamespace(get_providers=lambda: list(self.state["providers"])))

    @classmethod
    def from_pretrained(cls, model_path, threads=8):
        cls.state["init"].append((model_path, threads))
        return cls()

    def detect(self, chunk):
        self._calls += 1
        _FakeDetector.state["calls"] += 1
        if (self.state["interrupt_at"] is not None
                and _FakeDetector.state["calls"] >= self.state["interrupt_at"]):
            raise KeyboardInterrupt
        i = chunk.find("甲")
        if i < 0:
            return []
        return [{"start": i, "end": i + 1, "category": "PERSON", "score": 0.9}]


def _fake_pii():
    mod = types.ModuleType("detars_pii")
    mod.Detector = _FakeDetector
    return mod


class DetarsCliMainTests(unittest.TestCase):
    def setUp(self):
        _FakeDetector.state = {"calls": 0, "interrupt_at": None, "spans_by_chunk": None,
                               "providers": None, "init": []}
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.td = self._tmp.name
        self.model = os.path.join(self.td, "model")
        os.makedirs(self.model, exist_ok=True)
        self.md = os.path.join(self.td, "卷.md")
        _write(self.md, "甲<!-- page 1 of 2 -->甲<!-- page 2 of 2 -->甲")

    def _run(self, argv, fake_pii="__default__"):
        if isinstance(fake_pii, str) and fake_pii == "__default__":
            fake_pii = _fake_pii()
        buf = io.StringIO()
        with patch.object(C.sys, "argv", ["detars_cli.py"] + argv), \
                contextlib.redirect_stdout(buf), \
                patch.dict(sys.modules, {"detars_pii": fake_pii}):
            code = C.main()
        return code, _events(buf)

    def test_emit_writes_one_json_line(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            C.emit({"t": "log", "msg": "中文"})
        self.assertTrue(buf.getvalue().endswith("\n"))
        self.assertEqual(json.loads(buf.getvalue()), {"t": "log", "msg": "中文"})

    def test_main_missing_file(self):
        code, ev = self._run([os.path.join(self.td, "没有.md"), "--device", "cpu"])
        self.assertEqual(code, 2)
        self.assertEqual(ev[0]["t"], "err")
        self.assertIn("找不到文件", ev[0]["msg"])

    def test_main_success_full_flow(self):
        out = os.path.join(self.td, "候选.json")
        code, ev = self._run([self.md, "--out", out, "--model", self.model,
                              "--device", "cpu", "--chunk", "10", "--threads", "3"])
        self.assertEqual(code, 0, ev)
        kinds = [e["t"] for e in ev]
        self.assertIn("p", kinds)
        self.assertEqual(kinds[-1], "ok")
        self.assertIn("推理设备：CPU", "\n".join(e.get("msg", "") for e in ev if e["t"] == "log"))
        ok = ev[-1]
        self.assertEqual(ok["out"], out)
        self.assertGreaterEqual(ok["spans"], 2)
        self.assertEqual(ok["device"], "CPU")
        self.assertEqual(_FakeDetector.state["init"][0], (self.model, 3))
        cand = B.load(out)
        self.assertIn("meta", cand)
        self.assertEqual(cand["meta"]["md"], self.md)
        self.assertGreaterEqual(cand["meta"]["spans"], 2)
        # 成功后中间件清掉
        self.assertFalse(os.path.exists(out + ".part.jsonl"))
        self.assertFalse(os.path.exists(out + ".progress"))
        # 默认 --out 与默认 --chunk（省略时走 default_chunk_chars）
        code2, ev2 = self._run([self.md, "--model", self.model, "--device", "cpu"])
        self.assertEqual(code2, 0)
        default_out = os.path.splitext(self.md)[0] + ".detars.json"
        self.assertEqual(ev2[-1]["out"], default_out)
        self.assertTrue(os.path.isfile(default_out))

    def test_main_interrupt_then_resume(self):
        out = os.path.join(self.td, "断点.json")
        _FakeDetector.state["interrupt_at"] = 2   # 第二段中途被 Ctrl+C
        code, ev = self._run([self.md, "--out", out, "--model", self.model,
                              "--device", "cpu", "--chunk", "10"])
        self.assertEqual(code, 130)
        self.assertEqual(ev[-1], {"t": "err", "msg": "已中断"})
        self.assertTrue(os.path.exists(out + ".part.jsonl"))
        prog = C._read_progress(out + ".progress")
        self.assertEqual(prog["done"], 1)
        # 续跑：前 1 段已完成，从第 2 段接着跑
        _FakeDetector.state["interrupt_at"] = None
        _FakeDetector.state["calls"] = 0
        code2, ev2 = self._run([self.md, "--out", out, "--model", self.model,
                                "--device", "cpu", "--chunk", "10", "--resume"])
        self.assertEqual(code2, 0, ev2)
        logs = "\n".join(e.get("msg", "") for e in ev2 if e["t"] == "log")
        self.assertIn("续跑：前 1 段已完成", logs)
        self.assertGreaterEqual(ev2[-1]["spans"], 2)

    def test_main_resume_invalid_reruns_from_scratch(self):
        out = os.path.join(self.td, "改动.json")
        _FakeDetector.state["interrupt_at"] = 2
        self._run([self.md, "--out", out, "--model", self.model,
                   "--device", "cpu", "--chunk", "10"])
        # 改稿 → 哈希不一致 → 续跑作废、从头重跑
        _write(self.md, "改过的稿子<!-- page 1 of 2 -->丙")
        _FakeDetector.state["interrupt_at"] = None
        _FakeDetector.state["calls"] = 0
        code, ev = self._run([self.md, "--out", out, "--model", self.model,
                              "--device", "cpu", "--chunk", "10", "--resume"])
        self.assertEqual(code, 0, ev)
        logs = "\n".join(e.get("msg", "") for e in ev if e["t"] == "log")
        self.assertIn("续跑作废", logs)

    def test_main_pii_import_failure(self):
        code, ev = self._run([self.md, "--model", self.model, "--device", "cpu"],
                             fake_pii=None)
        self.assertEqual(code, 3)
        self.assertEqual(ev[-1]["t"], "err")
        self.assertIn("加载 detars_pii 失败", ev[-1]["msg"])

    def test_main_ascii_model_log_and_fallback_and_device_logs(self):
        # 模型路径被换成 ASCII 副本 → 打日志
        _FakeDetector.state["providers"] = ["DmlExecutionProvider"]
        with patch.object(C._B, "ascii_safe_path", return_value="C:/ascii/model"):
            code, ev = self._run([self.md, "--model", self.model, "--device", "cpu",
                                  "--chunk", "10"])
        self.assertEqual(code, 0)
        logs = "\n".join(e.get("msg", "") for e in ev if e["t"] == "log")
        self.assertIn("ASCII 副本", logs)
        self.assertIn("GPU（DirectML）", logs)
        # ascii_safe_path 抛错 → 用原 model 路径（并走 `_dev_mode == "gpu"` 兜底）
        _FakeDetector.state["providers"] = None
        with patch.object(C._B, "ascii_safe_path", side_effect=RuntimeError("boom")), \
                patch.object(C._B, "configure_device", return_value="gpu"):
            code2, ev2 = self._run([self.md, "--model", self.model, "--device", "cpu",
                                    "--chunk", "10"])
        self.assertEqual(code2, 0)
        logs2 = "\n".join(e.get("msg", "") for e in ev2 if e["t"] == "log")
        self.assertIn("GPU（DirectML）", logs2)
        self.assertEqual(_FakeDetector.state["init"][-1][0], self.model)

    def test_main_appends_pii_site_packages_when_missing(self):
        site = os.path.join(self.td, "pii-site")
        os.makedirs(site, exist_ok=True)
        added = []
        with patch("detars_cli.importlib.util.find_spec", return_value=None), \
                patch.object(C._B, "pii_site_packages", return_value=site):
            try:
                code, _ev = self._run([self.md, "--model", self.model, "--device", "cpu",
                                       "--chunk", "10"])
                self.assertEqual(code, 0)
                added = site in sys.path
            finally:
                if site in sys.path:
                    sys.path.remove(site)
        self.assertTrue(added)


if __name__ == "__main__":
    unittest.main(verbosity=2)
