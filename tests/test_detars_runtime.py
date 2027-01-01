# -*- coding: utf-8 -*-
"""P2.7 DeTars 加速：GPU/CPU 选路与 DirectML provider 包装（不加载真模型）。"""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import detars_bridge as B


class _FakeOrt:
    def __init__(self, providers, fail_dml=False):
        self._providers = providers
        self.fail_dml = fail_dml
        self.calls = []
        outer = self

        class InferenceSession:
            def __init__(self, path, sess_options=None, providers=None):
                outer.calls.append(list(providers or []))
                if outer.fail_dml and providers and "DmlExecutionProvider" in providers:
                    raise RuntimeError("no dml")
                self.providers = list(providers or [])

        self.InferenceSession = InferenceSession

    def get_available_providers(self):
        return list(self._providers)


class DetarsRuntimeTests(unittest.TestCase):
    def _layout(self, td, with_dml=True):
        root = os.path.join(td, "app")
        env_py = os.path.join(root, "env", "Scripts", "python.exe")
        os.makedirs(os.path.dirname(env_py), exist_ok=True)
        open(env_py, "wb").close()
        capi = os.path.join(root, "env", "Lib", "site-packages", "onnxruntime", "capi")
        os.makedirs(capi, exist_ok=True)
        open(os.path.join(root, "env", "Lib", "site-packages", "onnxruntime",
                          "__init__.py"), "w").close()
        if with_dml:
            open(os.path.join(capi, "DirectML.dll"), "wb").close()
        pii_site = os.path.join(root, "pii-env", "Lib", "site-packages")
        os.makedirs(pii_site, exist_ok=True)
        pii_py = os.path.join(root, "pii-env", "Scripts", "python.exe")
        os.makedirs(os.path.dirname(pii_py), exist_ok=True)
        open(pii_py, "wb").close()
        return root, env_py, pii_py, pii_site

    def test_runtime_python_prefers_main_env_with_directml(self):
        with tempfile.TemporaryDirectory() as td:
            root, env_py, pii_py, pii_site = self._layout(td, with_dml=True)
            with patch.object(B, "_ROOT", root), \
                    patch.object(B, "PII_ENV", os.path.join(root, "pii-env")), \
                    patch.object(B, "_PY_CANDIDATES", (pii_py,)), \
                    patch.dict(os.environ, {}, clear=False):
                os.environ.pop("JUANJIAN_DETARS_DEVICE", None)
                self.assertTrue(B.main_env_has_dml(env_py))
                self.assertEqual(B.runtime_python(), env_py)
                self.assertIn("GPU", B.runtime_label(env_py))
                # 强制 CPU
                os.environ["JUANJIAN_DETARS_DEVICE"] = "cpu"
                try:
                    self.assertEqual(B.runtime_python(), pii_py)
                    self.assertIn("CPU", B.runtime_label(pii_py))
                finally:
                    os.environ.pop("JUANJIAN_DETARS_DEVICE", None)

    def test_runtime_python_falls_back_without_directml(self):
        with tempfile.TemporaryDirectory() as td:
            root, env_py, pii_py, pii_site = self._layout(td, with_dml=False)
            with patch.object(B, "_ROOT", root), \
                    patch.object(B, "PII_ENV", os.path.join(root, "pii-env")), \
                    patch.object(B, "_PY_CANDIDATES", (pii_py,)):
                self.assertFalse(B.main_env_has_dml(env_py))
                self.assertEqual(B.runtime_python(), pii_py)

    def test_configure_device_patches_providers_and_falls_back(self):
        fake = _FakeOrt(["DmlExecutionProvider", "CPUExecutionProvider"])
        self.assertEqual(B.configure_device("cpu", ort_module=fake), "cpu")
        self.assertEqual(fake.calls, [])
        self.assertEqual(B.configure_device("auto", ort_module=fake), "gpu")
        sess = fake.InferenceSession("m.onnx", None, providers=["CPUExecutionProvider"])
        self.assertEqual(sess.providers[0], "DmlExecutionProvider")
        # 二次调用不重复包装
        first = fake.InferenceSession
        self.assertEqual(B.configure_device("auto", ort_module=fake), "gpu")
        self.assertIs(fake.InferenceSession, first)
        # DML 建会话失败 → 自动退回 CPU providers
        fake2 = _FakeOrt(["DmlExecutionProvider", "CPUExecutionProvider"], fail_dml=True)
        B.configure_device("auto", ort_module=fake2)
        sess2 = fake2.InferenceSession("m.onnx", None, providers=["CPUExecutionProvider"])
        self.assertEqual(sess2.providers, ["CPUExecutionProvider"])

    def test_configure_device_cpu_only_runtime_and_gpu_request(self):
        fake = _FakeOrt(["CPUExecutionProvider"])
        logs = []
        self.assertEqual(B.configure_device("gpu", ort_module=fake, log=logs.append), "cpu")
        self.assertTrue(any("DirectML" in x for x in logs))
        self.assertEqual(fake.calls, [])

    def test_provider_plan_explicit(self):
        fake = _FakeOrt(["DmlExecutionProvider", "CPUExecutionProvider"])
        plan = B.provider_plan("auto", ort_module=fake)
        self.assertEqual(plan["selected"], "gpu")
        self.assertEqual(plan["requested"], "auto")
        self.assertIn("DmlExecutionProvider", plan["reason"])
        self.assertIn("GPU", B.describe_provider_plan(plan))
        fake2 = _FakeOrt(["CPUExecutionProvider"])
        self.assertEqual(B.provider_plan("auto", ort_module=fake2)["selected"], "cpu")
        plan_g = B.provider_plan("gpu", ort_module=fake2)
        self.assertEqual(plan_g["selected"], "cpu")
        self.assertIn("DirectML", plan_g["reason"])
        plan_c = B.provider_plan("cpu", ort_module=fake)
        self.assertEqual(plan_c["selected"], "cpu")
        self.assertIn("指定 CPU", plan_c["reason"])

        class Broken:
            pass
        self.assertEqual(B.provider_plan("auto", ort_module=Broken())["selected"], "cpu")

    def test_default_chunk_chars_env(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JUANJIAN_DETARS_CHUNK", None)
            self.assertEqual(B.default_chunk_chars(), 4000)
            os.environ["JUANJIAN_DETARS_CHUNK"] = "200"
            self.assertEqual(B.default_chunk_chars(), 800)
            os.environ["JUANJIAN_DETARS_CHUNK"] = "99999"
            self.assertEqual(B.default_chunk_chars(), 12000)
            os.environ["JUANJIAN_DETARS_CHUNK"] = "abc"
            self.assertEqual(B.default_chunk_chars(), 4000)
            os.environ["JUANJIAN_DETARS_CHUNK"] = "1600"
            self.assertEqual(B.default_chunk_chars(), 1600)
            os.environ.pop("JUANJIAN_DETARS_CHUNK", None)


class DetarsResumeGuardTests(unittest.TestCase):
    """第二轮审查 P2-5：续跑必须核对断点属于这份稿（哈希/分段/段数/part 行数）。"""

    TEXT = ("李四" + "甲" * 90 + "\n") * 3
    CHUNK = 80

    def _setup(self, td, part_lines=2, done=1, chunk=CHUNK, md_text=None, write_meta=True):
        import json
        import detars_cli as CLI
        text = md_text or self.TEXT
        chunks = CLI.split_chunks(text, chunk)
        md_sha = CLI._md_sha256(text)
        prog = os.path.join(td, "a.progress")
        part = os.path.join(td, "a.part.jsonl")
        spans = [{"label": "PERSON", "text": "李四", "start": 0, "end": 2,
                  "score": 0.9, "seg": 0} for _ in range(part_lines)]
        with open(part, "w", encoding="utf-8") as fh:
            for sp in spans:
                fh.write(json.dumps(sp, ensure_ascii=False) + "\n")
        if write_meta:
            CLI._write_progress(prog, {"version": 2, "md_sha256": md_sha,
                                       "chunk_chars": chunk, "total": len(chunks),
                                       "done": done, "part_lines": part_lines})
        return CLI, prog, part, text, chunks

    def test_valid_resume_returns_done_and_spans(self):
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, chunks = self._setup(td)
            done, spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(text), chunk=self.CHUNK,
                total=len(chunks), text=text)
            self.assertEqual(invalid, "")
            self.assertEqual(done, 1)
            self.assertEqual(len(spans), 2)

    def test_md_edit_invalidates_resume(self):
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, _chunks = self._setup(td)
            edited = text.replace("李四", "王五")
            done, spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(edited), chunk=self.CHUNK,
                total=len(CLI.split_chunks(edited, self.CHUNK)), text=edited)
            self.assertEqual(done, 0)
            self.assertEqual(spans, [])
            self.assertIn("稿件内容已改动", invalid)

    def test_missing_or_truncated_part_invalidates_resume(self):
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, chunks = self._setup(td, part_lines=3)
            os.remove(part)
            done, _spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(text), chunk=self.CHUNK,
                total=len(chunks), text=text)
            self.assertEqual((done, invalid), (0, invalid))
            self.assertIn("不在了", invalid)
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, chunks = self._setup(td, part_lines=3)
            with open(part, "w", encoding="utf-8") as fh:      # 只剩 1 行（记录是 3 行）
                fh.write('{"label":"PERSON","text":"李四","start":0,"end":2,"seg":0}\n')
            done, _spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(text), chunk=self.CHUNK,
                total=len(chunks), text=text)
            self.assertEqual(done, 0)
            self.assertIn("不一致", invalid)

    def test_chunk_or_total_change_and_legacy_progress_invalidate(self):
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, _chunks = self._setup(td)
            done, _spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(text), chunk=self.CHUNK + 10,
                total=len(CLI.split_chunks(text, self.CHUNK + 10)), text=text)
            self.assertEqual(done, 0)
            self.assertIn("分段字数不同", invalid)
        with tempfile.TemporaryDirectory() as td:
            CLI, prog, part, text, chunks = self._setup(td, write_meta=False)
            with open(prog, "w", encoding="utf-8") as fh:      # 旧版纯数字断点
                fh.write("1")
            done, _spans, invalid = CLI._load_resumed(
                prog, part, md_sha=CLI._md_sha256(text), chunk=self.CHUNK,
                total=len(chunks), text=text)
            self.assertEqual(done, 0)
            self.assertIn("没有可用的断点记录", invalid)


if __name__ == "__main__":
    unittest.main()
