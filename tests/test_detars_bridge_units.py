# -*- coding: utf-8 -*-
"""DeTars 桥接层单元测试（覆盖率提升）：判据 / 候选 / 加密行 / 路径 / 环境 / provider 计划 / env_status。

不加载真模型：`detars_pii` 用注入的假模块，`onnxruntime` 用假对象；全部合成文本。
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import detars_bridge as B


class _FakeOrt:
    def __init__(self, providers=("CPUExecutionProvider",), fail_first=False):
        self.providers = list(providers)
        self.fail_first = fail_first
        self.calls = []
        outer = self

        class InferenceSession:
            def __init__(self, path, sess_options=None, providers=None, *a, **kw):
                outer.calls.append(list(providers or []))
                if outer.fail_first and providers and "DmlExecutionProvider" in list(providers):
                    raise RuntimeError("dml boom")
                self.providers = list(providers or [])

        self.InferenceSession = InferenceSession

    def get_available_providers(self):
        return list(self.providers)


class DetarsBridgeClassifyTests(unittest.TestCase):
    def test_strip_place_and_org_core(self):
        self.assertEqual(B._strip_place("广州华信科技有限公司"), "华信科技有限公司")
        self.assertEqual(B._strip_place("中国华信"), "华信")
        self.assertEqual(B._strip_place("华信"), "华信")
        self.assertEqual(B._org_core("广州华信科技有限公司"), "华信科技")
        self.assertEqual(B._org_core("某某有限公司"), "某某")
        self.assertEqual(B._org_core("华信"), "华信")

    def test_classify_org_variants(self):
        self.assertEqual(B.classify_org(""), ("skip", "过短"))
        self.assertEqual(B.classify_org("公司"), ("generic", "整词泛称"))
        self.assertEqual(B.classify_org("华信(北京)科技有限公司"), ("skip", "含标点数字"))
        self.assertEqual(B.classify_org("网上银行"), ("generic", "服务类型"))
        self.assertEqual(B.classify_org("中国工商银行"), ("gov", "银行"))
        self.assertEqual(B.classify_org("广州某某支行"), ("gov", "银行"))
        self.assertEqual(B.classify_org("最高人民法院"), ("gov", "机关/司法"))
        self.assertEqual(B.classify_org("张某某"), ("skip", "无机构后缀"))
        self.assertEqual(B.classify_org("香港公司"), ("generic", "字号即地名"))
        self.assertEqual(B.classify_org("A公司"), ("generic", "字号为空"))
        self.assertEqual(B.classify_org("ABC有限公司"), ("skip", "字号非汉字"))
        self.assertEqual(B.classify_org("某某科技有限公司"), ("review", "字号='某某科技'"))

    def test_clean_person_addr_email(self):
        self.assertEqual(B.clean_person(" 张三 "), "张三")
        self.assertIsNone(B.clean_person("张"))
        self.assertIsNone(B.clean_person("被告人"))
        self.assertIsNone(B.clean_person("张三，李四"))
        self.assertIsNone(B.clean_person("初中"))
        self.assertIsNone(B.clean_person(""))
        self.assertEqual(B.clean_addr("广州市天河区示例路101号"), "广州市天河区示例路101号")
        self.assertIsNone(B.clean_addr("广州"))
        self.assertIsNone(B.clean_addr("no hint address"))
        self.assertIsNone(B.clean_addr("北京市朝阳区"[:5]))
        self.assertEqual(B.clean_addr("示例路101房问:"), "示例路101房")
        self.assertEqual(B.clean_email("a@example.com."), "a@example.com")
        self.assertIsNone(B.clean_email("张三"))
        self.assertIsNone(B.clean_email("a@b"))

    def test_build_candidates_auto_review_dropped(self):
        spans = [
            {"label": "PERSON", "text": "张三"},
            {"label": "person", "text": "张三"},
            {"label": "PERSON", "text": "被告人"},
            {"label": "ADDRESS", "text": "广州市天河区示例路101号"},
            {"label": "ADDRESS", "text": "广州"},
            {"label": "EMAIL", "text": "a@example.com"},
            {"label": "EMAIL", "text": "不是邮箱"},
            {"label": "COMPANY", "text": "某某科技有限公司"},
            {"label": "COMPANY", "text": "某某科技有限公司"},
            {"label": "COMPANY", "text": "张某某"},
            {"label": "COMPANY", "text": "公司"},
            {"label": "PHONE", "text": "13800000000"},
            {"label": "PERSON", "text": "  "},
            {},
        ]
        cand = B.build_candidates(spans)
        self.assertEqual({a["raw"]: a["count"] for a in cand["auto"]},
                         {"张三": 2, "广州市天河区示例路101号": 1})
        self.assertEqual(cand["review"][0]["raw"], "某某科技有限公司")
        self.assertEqual(cand["review"][0]["core"], "'某某科技'")
        self.assertEqual(cand["review"][0]["count"], 2)
        self.assertEqual(cand["dropped"]["person:非人名形状"], 1)
        self.assertEqual(cand["dropped"]["addr:无地址特征"], 1)
        self.assertEqual(cand["dropped"]["email:规则已精确覆盖"], 1)
        self.assertEqual(cand["dropped"]["email:非邮箱形状"], 1)
        self.assertEqual(cand["dropped"]["org:无机构后缀"], 1)
        self.assertEqual(cand["dropped"]["org:generic"], 1)
        self.assertEqual(cand["dropped"]["numeric:PHONE"], 1)
        # min_person_count 过滤
        cand2 = B.build_candidates([{"label": "PERSON", "text": "李四"}], min_person_count=2)
        self.assertEqual(cand2["auto"], [])
        self.assertEqual(B.auto_only(cand2), [])
        self.assertEqual([a["raw"] for a in B.auto_only(cand)][:1], ["张三"])
        self.assertEqual(B.auto_only(None), [])


class DetarsBridgeSerializeTests(unittest.TestCase):
    def test_part_line_plain_roundtrip(self):
        with patch.object(B.secure_store, "is_enabled", return_value=False):
            line = B.encode_part_line({"label": "PERSON", "text": "张三", "start": 0, "end": 2})
        self.assertTrue(line.endswith("\n") and not line.startswith(B.PART_LINE_PREFIX))
        self.assertEqual(B.decode_part_line(line),
                         {"label": "PERSON", "text": "张三", "start": 0, "end": 2})
        self.assertIsNone(B.decode_part_line(""))
        self.assertIsNone(B.decode_part_line("  \n"))

    def test_part_line_encrypted_and_fallback(self):
        blob = b"fake-dpapi-blob"
        with patch.object(B.secure_store, "is_enabled", return_value=True), \
                patch.object(B.secure_store, "protect_bytes", return_value=blob), \
                patch.object(B.secure_store, "unprotect_bytes", return_value=b'{"a": 1}'):
            line = B.encode_part_line({"a": 1})
            self.assertTrue(line.startswith(B.PART_LINE_PREFIX))
            self.assertEqual(B.decode_part_line(line), {"a": 1})
        # 加密失败 → 退回明文
        with patch.object(B.secure_store, "is_enabled", return_value=True), \
                patch.object(B.secure_store, "protect_bytes", side_effect=OSError("no dpapi")):
            line2 = B.encode_part_line({"a": 2})
        self.assertFalse(line2.startswith(B.PART_LINE_PREFIX))
        self.assertEqual(json.loads(line2), {"a": 2})

    def test_write_text_secure_plain_and_encrypted_and_fallback(self):
        def _read(path):
            with io.open(path, encoding="utf-8") as fh:
                return fh.read()

        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "a.txt")
            with patch.object(B.secure_store, "is_enabled", return_value=False):
                self.assertFalse(B.write_text_secure(p, "明文"))
            self.assertEqual(_read(p), "明文")
            with patch.object(B.secure_store, "is_enabled", return_value=True), \
                    patch.object(B.secure_store, "wrap_text", return_value="WRAP"):
                self.assertTrue(B.write_text_secure(p, "原文"))
            self.assertEqual(_read(p), "WRAP")
            with patch.object(B.secure_store, "is_enabled", return_value=True), \
                    patch.object(B.secure_store, "wrap_text", side_effect=OSError("x")):
                self.assertFalse(B.write_text_secure(p, "退回"))
            self.assertEqual(_read(p), "退回")

    def test_save_load_candidate_path_and_load_for(self):
        with tempfile.TemporaryDirectory() as td:
            md = os.path.join(td, "卷.md")
            out = B.candidate_path(md)
            self.assertTrue(out.endswith(".detars.json"))
            self.assertIsNone(B.load(out))
            self.assertIsNone(B.load_for(md))
            with patch.object(B.secure_store, "is_enabled", return_value=False):
                cand = B.save([{"label": "PERSON", "text": "张三"}], out, md_path=md)
            self.assertEqual(cand["meta"]["md"], md)
            self.assertEqual(cand["meta"]["spans"], 1)
            loaded = B.load_for(md)
            self.assertEqual([a["raw"] for a in loaded["auto"]], ["张三"])
            # 坏 json → None
            with open(out, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            self.assertIsNone(B.load(out))
            # read_text 返回 None → None
            with patch.object(B.secure_store, "read_text", return_value=None):
                self.assertIsNone(B.load(out))

    def test_run_model_with_fake_detector(self):
        md = "头<!-- page 1 of 1 -->张三在某地。<!-- page 2 of 2 -->李四也在。"
        calls = []

        class _Detector:
            def __init__(self):
                self.detect_calls = 0

            @classmethod
            def from_pretrained(cls, model_dir, threads=8):
                calls.append((model_dir, threads))
                return cls()

            def detect(self, chunk):
                self.detect_calls += 1
                out = []
                for name in ("张三", "李四"):
                    i = chunk.find(name)
                    if i >= 0:
                        out.append({"start": i, "end": i + len(name),
                                    "category": "PERSON", "score": 0.9})
                return out

        fake = types.ModuleType("detars_pii")
        fake.Detector = _Detector
        logs = []
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "doc.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(md)
            with patch.dict(sys.modules, {"detars_pii": fake}), \
                    patch.object(B, "MODEL_DIR", os.path.join(td, "model")):
                spans = B.run_model(p, threads=2, chunk_chars=25, log=logs.append)
        self.assertEqual(calls[0][0], os.path.join(td, "model"))
        self.assertEqual(calls[0][1], 2)
        self.assertEqual([(s["text"], s["label"]) for s in spans],
                         [("张三", "PERSON"), ("李四", "PERSON")])
        for s in spans:
            self.assertEqual(md[s["start"]:s["end"]], s["text"])
        self.assertTrue(any("模型加载" in x for x in logs))
        self.assertTrue(any("段" in x for x in logs))


class DetarsBridgePathTests(unittest.TestCase):
    def test_ascii_helpers(self):
        self.assertTrue(B._is_ascii("C:/abc"))
        self.assertFalse(B._is_ascii("C:/中文"))
        self.assertFalse(B.path_has_non_ascii(""))
        self.assertFalse(B.path_has_non_ascii("C:/abc"))
        self.assertTrue(B.path_has_non_ascii("C:/中文"))

    def test_ascii_safe_path_ascii_and_empty(self):
        self.assertEqual(B.ascii_safe_path(""), "")
        self.assertEqual(B.ascii_safe_path("C:/ascii/path"), "C:/ascii/path")

    def test_ascii_safe_path_non_ascii_paths(self):
        with tempfile.TemporaryDirectory() as td:
            src_dir = os.path.join(td, "中文目录")
            os.makedirs(src_dir)
            with open(os.path.join(src_dir, "f.txt"), "w", encoding="utf-8") as fh:
                fh.write("x")
            src_file = os.path.join(td, "中文文件.txt")
            with open(src_file, "w", encoding="utf-8") as fh:
                fh.write("y")
            # 1) 8.3 短路径命中
            fake_windll = MagicMock()

            def _fake_short(p, buf, n):
                buf.value = "C:\\SHORT~1"
                return len(buf.value)

            fake_windll.kernel32.GetShortPathNameW.side_effect = _fake_short
            with patch("ctypes.windll", fake_windll, create=True):
                self.assertEqual(B.ascii_safe_path(src_dir), "C:\\SHORT~1")
            # 2) 8.3 拿不到 → 复制到 ASCII 目录（LOCALAPPDATA）
            fake_windll2 = MagicMock()
            fake_windll2.kernel32.GetShortPathNameW.return_value = 0
            dst_root = os.path.join(td, "localapp")
            os.makedirs(dst_root)
            with patch("ctypes.windll", fake_windll2, create=True), \
                    patch.dict(os.environ, {"LOCALAPPDATA": dst_root}):
                out_dir = B.ascii_safe_path(src_dir)
                self.assertEqual(out_dir, os.path.join(dst_root, "mineru-detars-model"))
                self.assertTrue(os.path.isfile(os.path.join(out_dir, "f.txt")))
                # 目录第二次覆盖复制
                out_dir2 = B.ascii_safe_path(src_dir)
                self.assertEqual(out_dir2, out_dir)
                out_file = B.ascii_safe_path(src_file)
                self.assertTrue(out_file.endswith("中文文件.txt"))
                self.assertIn("mineru-detars-model", out_file)
                # 同名同大小 → 跳过复制
                self.assertEqual(B.ascii_safe_path(src_file), out_file)
            # 3) 没有 LOCALAPPDATA/TEMP → 原样
            fake_windll3 = MagicMock()
            fake_windll3.kernel32.GetShortPathNameW.return_value = 0
            with patch("ctypes.windll", fake_windll3, create=True), \
                    patch.dict(os.environ, {"LOCALAPPDATA": "", "TEMP": ""}):
                self.assertEqual(B.ascii_safe_path(src_dir), src_dir)
            # 4) 复制抛错 → 原样
            fake_windll4 = MagicMock()
            fake_windll4.kernel32.GetShortPathNameW.return_value = 0
            with patch("ctypes.windll", fake_windll4, create=True), \
                    patch.dict(os.environ, {"LOCALAPPDATA": dst_root}), \
                    patch("shutil.copytree", side_effect=OSError("denied")):
                self.assertEqual(B.ascii_safe_path(src_dir), src_dir)
            # 5) 非 Windows 原样
            with patch.object(B.os, "name", "posix"):
                self.assertEqual(B.ascii_safe_path("C:/中文"), "C:/中文")

    def test_find_python_and_main_python(self):
        with tempfile.TemporaryDirectory() as td:
            py = os.path.join(td, "pii-env", "python.exe")
            os.makedirs(os.path.dirname(py))
            open(py, "wb").close()
            with patch.object(B, "_PY_CANDIDATES", (py,)), \
                    patch.dict(os.environ, {"DETARS_PYTHON": ""}):
                self.assertEqual(B.find_python(), py)
            with patch.object(B, "_PY_CANDIDATES", (os.path.join(td, "nope.exe"),)), \
                    patch.dict(os.environ, {"DETARS_PYTHON": py}):
                self.assertEqual(B.find_python(), py)
            with patch.object(B, "_PY_CANDIDATES", (os.path.join(td, "nope.exe"),)), \
                    patch.dict(os.environ, {"DETARS_PYTHON": ""}):
                self.assertIsNone(B.find_python())

            main_py = os.path.join(td, "mainenv", "Scripts", "python.exe")
            os.makedirs(os.path.dirname(main_py))
            open(main_py, "wb").close()
            with patch.object(B, "_ROOT", td), \
                    patch.dict(os.environ, {"DETARS_MAIN_ENV": "", "DETARS_MAIN_PYTHON": ""}):
                self.assertIsNone(B.find_main_python())
            main_root = os.path.join(td, "mainenv")
            with patch.object(B, "_ROOT", td), \
                    patch.dict(os.environ, {"DETARS_MAIN_ENV": main_root,
                                            "DETARS_MAIN_PYTHON": ""}):
                self.assertEqual(B.find_main_python(), main_py)
            with patch.object(B, "_ROOT", os.path.join(td, "none")), \
                    patch.dict(os.environ, {"DETARS_MAIN_ENV": "",
                                            "DETARS_MAIN_PYTHON": main_py}):
                self.assertEqual(B.find_main_python(), main_py)

    def test_pii_site_packages_and_dml_detection(self):
        with tempfile.TemporaryDirectory() as td:
            env = os.path.join(td, "pii-env")
            sp = os.path.join(env, "Lib", "site-packages")
            os.makedirs(sp)
            with patch.object(B, "PII_ENV", env):
                self.assertEqual(B.pii_site_packages(), sp)
            with patch.object(B, "PII_ENV", os.path.join(td, "none")):
                self.assertEqual(B.pii_site_packages(),
                                 os.path.join(td, "none", "Lib", "site-packages"))
            # main_env_has_dml
            with patch.object(B, "find_main_python", return_value=None):
                self.assertFalse(B.main_env_has_dml(None))
            env2 = os.path.join(td, "env")
            py = os.path.join(env2, "Scripts", "python.exe")
            capi = os.path.join(env2, "Lib", "site-packages", "onnxruntime", "capi")
            os.makedirs(capi, exist_ok=True)
            os.makedirs(os.path.dirname(py), exist_ok=True)
            open(py, "wb").close()
            self.assertFalse(B.main_env_has_dml(py))
            open(os.path.join(capi, "DirectML.dll"), "wb").close()
            self.assertTrue(B.main_env_has_dml(py))

    def test_device_env_and_runtime_selection(self):
        with patch.dict(os.environ, {"JUANJIAN_DETARS_DEVICE": "cpu"}):
            self.assertFalse(B.gpu_enabled())
        for val in ("off", "0", "false", " CPU "):
            with patch.dict(os.environ, {"JUANJIAN_DETARS_DEVICE": val}):
                self.assertFalse(B.gpu_enabled(), val)
        with patch.dict(os.environ, {"JUANJIAN_DETARS_DEVICE": ""}):
            self.assertTrue(B.gpu_enabled())
        with patch.object(B, "find_python", return_value="pii_py"), \
                patch.object(B, "find_main_python", return_value="main_py"), \
                patch.object(B, "main_env_has_dml", return_value=True), \
                patch.object(B, "pii_site_packages", return_value="/exists"):
            with patch.object(B.os.path, "isdir", return_value=True):
                self.assertEqual(B.runtime_python("cpu"), "pii_py")
                self.assertEqual(B.runtime_python("auto"), "main_py")
                with patch.object(B, "main_env_has_dml", return_value=False):
                    self.assertEqual(B.runtime_python("auto"), "pii_py")
                with patch.dict(os.environ, {"JUANJIAN_DETARS_DEVICE": "cpu"}):
                    self.assertEqual(B.runtime_python("auto"), "pii_py")
        with patch.object(B, "runtime_python", return_value=None):
            self.assertEqual(B.runtime_label(), "未知（未找到解释器）")
        with patch.object(B, "runtime_python", return_value="main_py"), \
                patch.object(B, "find_main_python", return_value="main_py"), \
                patch.object(B, "main_env_has_dml", return_value=True):
            self.assertIn("GPU", B.runtime_label())
        with patch.object(B, "runtime_python", return_value="main_py"), \
                patch.object(B, "find_main_python", return_value="other"):
            self.assertEqual(B.runtime_label(), "CPU")

    def test_default_chunk_chars(self):
        for raw, expect in (("", 4000), ("6000", 6000), ("500", 800), ("99999", 12000),
                            ("abc", 4000), ("  ", 4000)):
            with patch.dict(os.environ, {"JUANJIAN_DETARS_CHUNK": raw}):
                self.assertEqual(B.default_chunk_chars(), expect, raw)


class DetarsBridgeProviderTests(unittest.TestCase):
    def test_provider_plan_variants(self):
        self.assertEqual(B.provider_plan("cpu")["selected"], "cpu")
        self.assertEqual(B.provider_plan("cpu")["reason"], "用户/调用方指定 CPU")
        plan = B.provider_plan("auto", _FakeOrt(["CPUExecutionProvider"]))
        self.assertEqual(plan["selected"], "cpu")
        self.assertIn("不带 DirectML", plan["reason"])
        plan_gpu = B.provider_plan("gpu", _FakeOrt(["CPUExecutionProvider"]))
        self.assertIn("不带 DirectML", plan_gpu["reason"])
        plan_ok = B.provider_plan("auto", _FakeOrt(["DmlExecutionProvider",
                                                    "CPUExecutionProvider"]))
        self.assertEqual(plan_ok["selected"], "gpu")

        class _BrokenOrt:
            def get_available_providers(self):
                raise RuntimeError("broken")

        self.assertEqual(B.provider_plan("auto", _BrokenOrt())["available"], [])
        with patch.dict(sys.modules, {"onnxruntime": None}):
            p = B.provider_plan("auto")
        self.assertEqual(p["selected"], "cpu")
        self.assertIn("未找到 onnxruntime", p["reason"])
        self.assertIn("GPU（DirectML）", B.describe_provider_plan(plan_ok))
        self.assertIn("CPU", B.describe_provider_plan(plan))
        self.assertIn("-", B.describe_provider_plan({"requested": "auto", "selected": "cpu"}))

    def test_configure_device_paths(self):
        self.assertEqual(B.configure_device("cpu"), "cpu")
        logs = []
        with patch.dict(sys.modules, {"onnxruntime": None}):
            self.assertEqual(B.configure_device("auto", log=logs.append), "cpu")
        self.assertTrue(any("未找到 onnxruntime" in x for x in logs))
        # 无 DML
        logs2 = []
        self.assertEqual(B.configure_device("gpu", _FakeOrt(["CPUExecutionProvider"]),
                                            log=logs2.append), "cpu")
        self.assertTrue(logs2)
        # 带 DML：包装 InferenceSession，成功 / 回退（无 providers / 有 providers）
        ort = _FakeOrt(["DmlExecutionProvider", "CPUExecutionProvider"], fail_first=True)
        self.assertEqual(B.configure_device("auto", ort), "gpu")
        wrapped = ort.InferenceSession
        self.assertTrue(getattr(wrapped, "_juanjian_dml_wrapped", False))
        # 已包装：再调直接 gpu
        self.assertEqual(B.configure_device("auto", ort), "gpu")
        # 首次 DML 失败 → 回退原 providers：providers=None 时按 (path, options) 重试
        s1 = wrapped("m.onnx")
        self.assertEqual(s1.providers, [])
        self.assertEqual(ort.calls, [["DmlExecutionProvider", "CPUExecutionProvider"], []])
        # 传入 providers → 回退按传入 providers 重试
        s2 = wrapped("m.onnx", providers=["CPUExecutionProvider"])
        self.assertEqual(s2.providers, ["CPUExecutionProvider"])
        self.assertEqual(ort.calls[-1], ["CPUExecutionProvider"])
        # 成功路径
        ort3 = _FakeOrt(["DmlExecutionProvider"])
        B.configure_device("auto", ort3)
        sess = ort3.InferenceSession("m.onnx")
        self.assertEqual(sess.providers, ["DmlExecutionProvider", "CPUExecutionProvider"])
        # 异常 get_available_providers → 当空
        class _BadAvail:
            class InferenceSession:
                pass
            @staticmethod
            def get_available_providers():
                raise RuntimeError("x")
        self.assertEqual(B.configure_device("auto", _BadAvail()), "cpu")

    def test_env_status_variants(self):
        with patch.object(B, "find_python", return_value=None):
            ok, msg = B.env_status()
        self.assertFalse(ok)
        self.assertIn("没找到模型运行环境", msg)
        with patch.object(B, "find_python", return_value="py"), \
                patch.object(B, "__file__", os.path.join(os.path.dirname(__file__), "nope.py")):
            ok, msg = B.env_status()
        self.assertFalse(ok)
        self.assertIn("缺少 detars_cli.py", msg)
        with tempfile.TemporaryDirectory() as td:
            fake = types.ModuleType("detars_pii")
            fake._FILES = ("a.onnx", "b.onnx")
            with patch.object(B, "find_python", return_value="py"), \
                    patch.object(B, "MODEL_DIR", td), \
                    patch.dict(sys.modules, {"detars_pii": fake}):
                ok, msg = B.env_status()
                self.assertFalse(ok)
                self.assertIn("缺 2/2", msg)
                for fn in fake._FILES:
                    open(os.path.join(td, fn), "wb").close()
                ok, msg = B.env_status()
                self.assertTrue(ok)
                self.assertEqual(msg, "就绪")
            # 无 detars_pii：看 encoder.onnx.data
            with patch.object(B, "find_python", return_value="py"), \
                    patch.object(B, "MODEL_DIR", td), \
                    patch.dict(sys.modules, {"detars_pii": None}):
                ok, msg = B.env_status()
                self.assertFalse(ok)
                self.assertIn("模型权重不完整", msg)
                open(os.path.join(td, "encoder.onnx.data"), "wb").close()
                ok, msg = B.env_status()
                self.assertTrue(ok)
                self.assertEqual(msg, "就绪")


if __name__ == "__main__":
    unittest.main(verbosity=2)
