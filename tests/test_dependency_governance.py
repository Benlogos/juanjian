# -*- coding: utf-8 -*-
"""依赖治理（B3-8）：hashed lock / 发布矩阵 / 模型清单 / release_check 矩阵一致性。"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import make_hashed_locks as mhl  # noqa: E402
from tools import make_release_matrix as mrm  # noqa: E402
from tools import release_check as rc  # noqa: E402
from tools import verify_models as vm  # noqa: E402

H = lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()  # noqa: E731


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _read(path: str, mode: str = "r") -> str:
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as handle:
        return handle.read()


def _sha_file(path: str) -> str:
    return hashlib.sha256(_read(path, "rb")).hexdigest()


class HashedLockTests(unittest.TestCase):
    def test_repo_locks_are_hashed_and_valid(self):
        for rel, n in (("requirements-env.lock.txt", 121), ("requirements-pii.lock.txt", 23)):
            path = os.path.join(ROOT, rel)
            self.assertEqual(mhl.check_hashed_lock(path), [], rel)
            pins = mhl.read_pins(_read(path))
            self.assertEqual(len(pins), n, rel)
            text = _read(path)
            self.assertGreaterEqual(text.count("--hash=sha256:"), n)

    def test_repo_locks_cover_installed_freeze_and_direct(self):
        env_pins = {mrm.canonical(k): v for k, v in
                    mrm.read_pins(os.path.join(ROOT, "requirements-env.lock.txt")).items()}
        direct = mrm.read_pins(os.path.join(ROOT, "requirements-env.txt"))
        for name, ver in direct.items():
            self.assertEqual(env_pins.get(mrm.canonical(name)), ver, name)

    def test_check_lock_text_flags_missing_hash_and_junk(self):
        good = "foo==1.0 \\\n    --hash=sha256:%s\n" % ("a" * 64)
        self.assertEqual(mhl.check_lock_text(good), [])
        self.assertTrue(mhl.check_lock_text("foo==1.0\n"))
        self.assertTrue(mhl.check_lock_text("foo>=1.0\n"))
        self.assertTrue(mhl.check_lock_text("foo==1.0 \\\n    --hash=sha256:xyz\n"))
        self.assertTrue(mhl.check_lock_text(""))
        self.assertTrue(mhl.check_lock_text(good + good))  # 重复包

    def test_build_and_render_roundtrip(self):
        def fake_fetcher(name, version):
            return sorted([H(name + version + "a"), H(name + version + "b")]), ["x.whl"]

        pins = [("Zeta_Pkg", "1.0"), ("alpha", "2.0")]
        text = mhl.build_lock(pins, ["# header"], fetcher=fake_fetcher)
        self.assertEqual(mhl.check_lock_text(text), [])
        self.assertIn("# header", text)
        got = mhl.read_pins(text)
        self.assertEqual(sorted(got), [("Zeta_Pkg", "1.0"), ("alpha", "2.0")])
        self.assertEqual(text.count("--hash=sha256:"), 4)
        # 固定行按包名排序（输出稳定）
        self.assertLess(text.index("alpha==2.0"), text.index("Zeta_Pkg==1.0"))

    def test_read_pins_ignores_bootstrap_and_options(self):
        text = ("# c\n-r other.txt\npip==24.0\nsetuptools==70\nwheel==0.1\n"
                "foo==1.0 \\\n  --hash=sha256:%s\nFoo_Bar==2.0\n") % ("b" * 64)
        self.assertEqual(mhl.read_pins(text), [("foo", "1.0"), ("Foo_Bar", "2.0")])


class ReleaseMatrixTests(unittest.TestCase):
    def test_committed_matrix_consistent_with_files(self):
        matrix = mrm.load_matrix(ROOT)
        self.assertIsNotNone(matrix, "缺少 release_matrix.json")
        self.assertEqual(matrix["schema"], mrm.SCHEMA)
        self.assertEqual(mrm.static_issues(ROOT, matrix), [])
        self.assertIn("environments", matrix)
        for env in mrm.ENVS:
            info = matrix["environments"][env]
            self.assertTrue(info["python"].startswith("3.11"))
            self.assertEqual(info["pip_check"], "ok")
            self.assertTrue(info["onnxruntime"]["providers"])
            self.assertEqual(info["lock_packages"], len(mrm.read_pins(
                os.path.join(ROOT, info["lock"]))))

    def test_static_issues_detect_tamper(self):
        base = mrm.load_matrix(ROOT)
        m = copy.deepcopy(base)
        m["juanjian_version"] = "v0.0.0"
        self.assertTrue(any("juanjian_version" in i["reason"] for i in mrm.static_issues(ROOT, m)))
        m = copy.deepcopy(base)
        m["environments"]["env"]["lock_sha256"] = "0" * 64
        self.assertTrue(any(i["path"] == "requirements-env.lock.txt"
                            for i in mrm.static_issues(ROOT, m)))
        m = copy.deepcopy(base)
        m["components"]["mineru"]["model_manifest_sha256"] = "0" * 64
        self.assertTrue(any(i["path"] == "tools/mineru_sha256.json"
                            for i in mrm.static_issues(ROOT, m)))
        m = copy.deepcopy(base)
        m["environments"]["env"]["direct"]["mineru"] = "0.0.1"
        self.assertTrue(any(i["path"] == "requirements-env.txt"
                            for i in mrm.static_issues(ROOT, m)))
        m = copy.deepcopy(base)
        m["components"]["mineru"]["model_files"] = 1
        self.assertTrue(any("模型文件数" in i["reason"] for i in mrm.static_issues(ROOT, m)))
        self.assertTrue(mrm.static_issues(ROOT, {"schema": 99}))

    def test_compare_live(self):
        base = mrm.load_matrix(ROOT)
        self.assertEqual(mrm.compare_live(base, copy.deepcopy(base)), [])
        live = copy.deepcopy(base)
        live["environments"]["env"]["direct"]["mineru"] = "4.6.0"
        live["environments"]["pii-env"]["python"] = "3.12.0"
        live["components"]["detars-pii"]["revision"] = "deadbeef"
        live["python"]["tested"] = "3.12.0"
        diffs = mrm.compare_live(base, live)
        joined = "\n".join(diffs)
        self.assertIn("environments.env.direct", joined)
        self.assertIn("environments.pii-env.python", joined)
        self.assertIn("components.detars-pii.revision", joined)
        self.assertIn("python.tested", joined)
        self.assertEqual(len(diffs), 4)

    def test_canonical(self):
        self.assertEqual(mrm.canonical("PyYAML"), "pyyaml")
        self.assertEqual(mrm.canonical("Foo_Bar.baz"), "foo-bar-baz")
        self.assertEqual(mrm.python_series("3.11.9"), "3.11")
        self.assertEqual(mrm.python_series("3.11.15"), "3.11")
        self.assertEqual(mrm.python_series(""), "")
        # 同一 3.11 系列不同补丁（开发机 3.11.9 vs 便携包 3.11.15）视为一致
        base = mrm.load_matrix(ROOT)
        live = copy.deepcopy(base)
        live["python"]["tested"] = "3.11.15"
        live["environments"]["env"]["python"] = "3.11.15"
        live["environments"]["pii-env"]["python"] = "3.11.15"
        self.assertEqual(mrm.compare_live(base, live), [])


class VerifyModelsTests(unittest.TestCase):
    def _fake_root(self):
        tmp = tempfile.mkdtemp(prefix="vm_test_")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        os.makedirs(os.path.join(tmp, "home", "models", "MinerU-4.5_models_onnx"), exist_ok=True)
        os.makedirs(os.path.join(tmp, "models", "detars-pii"), exist_ok=True)
        _write(os.path.join(tmp, "home", "models", "MinerU-4.5_models_onnx", "a.onnx"), "AAA")
        _write(os.path.join(tmp, "models", "detars-pii", "c.bin"), "CCC")
        return tmp

    def test_real_manifests_shape(self):
        base, files = vm.load_manifest("mineru", ROOT)
        self.assertEqual(len(files), 17)
        self.assertTrue(all(len(v) == 64 and all(c in "0123456789abcdef" for c in v)
                            for v in files.values()))
        self.assertTrue(any(k.endswith(".gguf") for k in files))
        _b, dfiles = vm.load_manifest("detars", ROOT)
        self.assertEqual(len(dfiles), 10)

    def test_verify_detects_ok_missing_and_mismatch(self):
        tmp = self._fake_root()
        _write(os.path.join(tmp, "tools", "mineru_sha256.json"), json.dumps({
            "root": "home/models",
            "files": {"MinerU-4.5_models_onnx/a.onnx": H("AAA")}}))
        _write(os.path.join(tmp, "tools", "detars_sha256.json"), json.dumps({
            "revision": "r1", "files": {"c.bin": H("CCC")}}))
        self.assertEqual(vm.verify("mineru", tmp), [])
        self.assertEqual(vm.verify("detars", tmp), [])
        # --basic 只看 MinerU-4.5_models_onnx/ 前缀
        _write(os.path.join(tmp, "tools", "mineru_sha256.json"), json.dumps({
            "root": "home/models",
            "files": {"MinerU-4.5_models_onnx/a.onnx": H("AAA"),
                      "MinerU2.5-Pro-2605-1.2B-GGUF/b.gguf": H("BBB")}}))
        self.assertEqual(vm.verify("mineru", tmp, basic=True), [])
        self.assertEqual(len(vm.verify("mineru", tmp)), 1)  # 缺 b.gguf
        _write(os.path.join(tmp, "home", "models", "MinerU2.5-Pro-2605-1.2B-GGUF", "b.gguf"), "BBB")
        self.assertEqual(vm.verify("mineru", tmp), [])
        _write(os.path.join(tmp, "home", "models", "MinerU2.5-Pro-2605-1.2B-GGUF", "b.gguf"), "TAMPER")
        probs = vm.verify("mineru", tmp)
        self.assertEqual(len(probs), 1)
        self.assertIn("sha256", probs[0]["reason"])
        self.assertIn("未知模型清单", vm.verify("nope", tmp)[0]["reason"])


class _FakeRepo:
    """最小发布目录/矩阵夹具，用于 release_check 矩阵一致性测试。"""

    def __init__(self, tmp: str):
        self.root = tmp
        _write(os.path.join(tmp, "version.py"), '__version__ = "v9.9.9"\n')
        _write(os.path.join(tmp, "requirements-env.txt"), "foo==1.0\nPyYAML==6.0.4\n")
        _write(os.path.join(tmp, "requirements-pii.txt"), "foo==1.0\n")
        _write(os.path.join(tmp, "requirements-env.lock.txt"),
               "foo==1.0 \\\n    --hash=sha256:%s\n" % ("a" * 64))
        _write(os.path.join(tmp, "requirements-pii.lock.txt"),
               "foo==1.0 \\\n    --hash=sha256:%s\n" % ("a" * 64))
        _write(os.path.join(tmp, "tools", "mineru_sha256.json"),
               json.dumps({"version": "4.5.3", "files": {"a": H("a")}}))
        _write(os.path.join(tmp, "tools", "detars_sha256.json"),
               json.dumps({"revision": "r1", "files": {"b": H("b")}}))
        env_dir = os.path.join(tmp, "env")
        os.makedirs(env_dir, exist_ok=True)
        self.matrix = {
            "schema": mrm.SCHEMA,
            "juanjian_version": "v9.9.9",
            "python": {"tested": "3.11.9"},
            "environments": {},
            "components": {},
        }
        for env, lock in (("env", "requirements-env.lock.txt"),
                          ("pii-env", "requirements-pii.lock.txt")):
            req = "requirements-env.txt" if env == "env" else "requirements-pii.txt"
            self.matrix["environments"][env] = {
                "python": "3.11.9",
                "direct_requirements": req,
                "lock": lock,
                "lock_sha256": _sha_file(os.path.join(tmp, lock)),
                "lock_packages": 1,
                "direct": mrm.read_pins(os.path.join(tmp, req)),
                "onnxruntime": {"distribution": "x", "version": "1", "module_version": "1",
                                "providers": ["CPUExecutionProvider"]},
                "pip_check": "ok",
            }
        self.matrix["components"]["mineru"] = {
            "version": "4.5.3", "model_manifest": "tools/mineru_sha256.json",
            "model_manifest_sha256": _sha_file(os.path.join(tmp, "tools", "mineru_sha256.json")),
            "model_files": 1,
        }
        self.matrix["components"]["detars-pii"] = {
            "version": "3.1.1", "revision": "r1", "model_manifest": "tools/detars_sha256.json",
            "model_manifest_sha256": _sha_file(os.path.join(tmp, "tools", "detars_sha256.json")),
            "model_files": 1,
        }

    def write(self):
        _write(os.path.join(self.root, "release_matrix.json"),
               json.dumps(self.matrix, ensure_ascii=False, indent=2))


class ReleaseCheckMatrixTests(unittest.TestCase):
    def test_package_ok_and_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _FakeRepo(tmp)
            # 缺矩阵（require_matrix=True）→ 必须报
            issues = rc.check_package(tmp, require_matrix=True)
            self.assertTrue(any(i["path"] == "release_matrix.json" for i in issues))
            fake.write()
            self.assertEqual(rc.check_package(tmp, require_matrix=True), [])
            # 默认（不要求矩阵）保持旧行为：不因矩阵报错
            self.assertEqual(rc.check_package(tmp), [])
            # 锁文件被改 → 矩阵不一致
            _write(os.path.join(tmp, "requirements-env.lock.txt"),
                   "foo==1.1 \\\n    --hash=sha256:%s\n" % ("a" * 64))
            issues = rc.check_package(tmp, require_matrix=True)
            self.assertTrue(any("发布矩阵不一致" in i["reason"] and
                                i["path"] == "requirements-env.lock.txt" for i in issues))
            # 矩阵本身被弄坏 → 报无法解析/不一致
            _write(os.path.join(tmp, "release_matrix.json"), "{not json")
            issues = rc.check_package(tmp, require_matrix=True)
            self.assertTrue(any("发布矩阵无法解析" in i["reason"] for i in issues))

    def test_repo_profile_has_matrix_check_wired(self):
        src = _read(os.path.join(ROOT, "tools", "release_check.py"))
        self.assertIn("require_matrix=True", src)

    def test_lock_direct_coverage_rejects_missing_or_drifted_direct_dep(self):
        """第二轮审查：锁只验形状会放过「新增直接依赖没重锁」或「版本漂了」。"""
        with tempfile.TemporaryDirectory() as tmp:
            lock = os.path.join(tmp, "requirements-env.lock.txt")
            req = os.path.join(tmp, "requirements-env.txt")
            _write(lock, "foo==1.0 \\\n    --hash=sha256:%s\n" % ("a" * 64))
            _write(req, "foo==1.0\n")
            self.assertEqual(mhl.check_direct_coverage(lock, req), [])
            _write(req, "foo==1.0\nbar==2.0\n")
            issues = mhl.check_direct_coverage(lock, req)
            self.assertTrue(any("bar" in i for i in issues), issues)
            _write(req, "foo==1.1\n")
            issues = mhl.check_direct_coverage(lock, req)
            self.assertTrue(any("版本不一致" in i for i in issues), issues)

    def test_ci_wires_dependency_governance(self):
        ci = _read(os.path.join(ROOT, ".github", "workflows", "ci.yml"))
        self.assertIn("tools/make_hashed_locks.py --check", ci)
        self.assertIn("tools/make_release_matrix.py --check-files", ci)
        self.assertIn("pip check", ci)

    def test_ci_has_unit_test_job_with_hashed_runtime_lock(self):
        """第二轮审查 CI 护栏：除静态 job 外必须有跑单测的 job（hashed lock 装运行时依赖）。"""
        ci = _read(os.path.join(ROOT, ".github", "workflows", "ci.yml"))
        self.assertIn("  test:", ci)
        self.assertIn("--require-hashes -r requirements-env.lock.txt", ci)
        self.assertIn("python tools/test_runner.py", ci)
        self.assertIn("python tools/qt_smoke.py", ci)
        self.assertIn("tools/release_check.py", ci)


if __name__ == "__main__":
    unittest.main()
