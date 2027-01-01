# -*- coding: utf-8 -*-
"""发布前敏感产物检查（B0-1）：release_check 与子目录 .gitignore 规则。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import release_check as rc


def _write(path: str, text: str = "x") -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class PackageCheckTests(unittest.TestCase):
    def test_clean_package_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "README.md"))
            _write(os.path.join(tmp, "home", "config.yaml"))
            _write(os.path.join(tmp, "tools", "qt_smoke.py"))
            self.assertEqual(rc.check_package(tmp), [])

    def test_package_flags_sensitive_artifacts_and_dev_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "案A", "校阅", "卷宗一", "OCR校阅记录.json"))
            _write(os.path.join(tmp, "案A", "复核", "待复核导出", "卷.脱敏说明-标准【未通过自检】.md"))
            _write(os.path.join(tmp, "home", "操作记录.jsonl"), "x")
            _write(os.path.join(tmp, "home", "logs", "review_ui.log"), "x")
            _write(os.path.join(tmp, "eval", "corpus_real", "a.gold.json"))
            _write(os.path.join(tmp, "x", "foo.gold.json"))
            issues = rc.check_package(tmp)
            paths = "\n".join(i["path"] for i in issues)
            self.assertIn("案A/校阅/", paths)
            self.assertIn("案A/复核/", paths)
            self.assertIn("home/操作记录.jsonl", paths)
            self.assertIn("home/logs/", paths)
            self.assertIn("eval/", paths)
            self.assertIn("foo.gold.json", paths)

    def test_package_flags_home_runtime_and_candidates(self):
        """第二轮审查 P1-11：home 状态/缓存/索引/DeTars 候选/校正稿不得随包。"""
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, "home", "config.yaml"), "ok")
            _write(os.path.join(tmp, "home", "quickfind_state.json"), "{}")
            _write(os.path.join(tmp, "home", "workbench_state.json"), "{}")
            _write(os.path.join(tmp, "home", "events.jsonl"), "x")
            _write(os.path.join(tmp, "home", "cache", "quickfind", "abc", "文本", "a.md"), "y")
            _write(os.path.join(tmp, "home", "doclib", "parsed", "a", "ocr.txt"), "y")
            _write(os.path.join(tmp, "home", "案件材料", "OCR校正稿.md"), "y")
            _write(os.path.join(tmp, "案A", "卷.detars.json"), "{}")
            _write(os.path.join(tmp, "案A", "卷.detars.json.part.jsonl"), "{}")
            _write(os.path.join(tmp, "案A", "events.jsonl"), "x")
            _write(os.path.join(tmp, "案A", "速查", "索引.sqlite"), "x")
            issues = rc.check_package(tmp)
            paths = "\n".join(i["path"] for i in issues)
            for expect in ("home/quickfind_state.json", "home/workbench_state.json",
                           "home/events.jsonl", "home/cache/", "home/doclib/",
                           "home/案件材料", "卷.detars.json",
                           "卷.detars.json.part.jsonl", "events.jsonl", "速查/"):
                self.assertIn(expect, paths, expect)

    def test_package_flags_encrypted_sensitive_file_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "案件级实体映射.json"), "wb") as handle:
                handle.write(b"JUANJIAN-DPAPI-1\nAAAA")
            issues = rc.check_package(tmp)
            self.assertTrue(any("案件级实体映射.json" in i["path"] for i in issues))


class RepoCheckTests(unittest.TestCase):
    def _git(self, cwd, *args):
        subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True)

    def test_repo_check_passes_clean_and_flags_tracked_or_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._git(tmp, "init")
            self._git(tmp, "config", "user.email", "t@example.com")
            self._git(tmp, "config", "user.name", "t")
            shutil.copy2(os.path.join(ROOT, ".gitignore"), os.path.join(tmp, ".gitignore"))
            _write(os.path.join(tmp, "README.md"), "ok")
            self._git(tmp, "add", ".gitignore", "README.md")
            self._git(tmp, "commit", "-m", "init")
            self.assertEqual(rc.check_repo(tmp), [])

            # .gitignore 必须覆盖任意子目录里的敏感产物（探针逐条校验）
            for probe in rc.GITIGNORE_PROBES:
                proc = subprocess.run(
                    ["git", "-C", tmp, "check-ignore", "-q", "--no-index", "--", probe],
                    capture_output=True)
                self.assertEqual(proc.returncode, 0, probe)

            # 用 -f 强行跟踪敏感文件 → 必须报
            _write(os.path.join(tmp, "案A", "校阅", "卷宗一", "OCR校阅记录.json"), "{}")
            self._git(tmp, "add", "-f", "案A/校阅/卷宗一/OCR校阅记录.json")
            self._git(tmp, "commit", "-m", "bad")
            issues = rc.check_repo(tmp)
            self.assertTrue(any("OCR校阅记录.json" in i["path"] for i in issues))

    def test_plaintext_mapping_flagged_but_encrypted_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._git(tmp, "init")
            self._git(tmp, "config", "user.email", "t@example.com")
            self._git(tmp, "config", "user.name", "t")
            shutil.copy2(os.path.join(ROOT, ".gitignore"), os.path.join(tmp, ".gitignore"))
            _write(os.path.join(tmp, "README.md"), "ok")
            self._git(tmp, "add", ".gitignore", "README.md")
            self._git(tmp, "commit", "-m", "init")
            mapping = os.path.join(tmp, "案件级实体映射.json")
            _write(mapping, '{"subjects": {}}')
            issues = rc.check_repo(tmp)
            self.assertTrue(any(i["path"] == "案件级实体映射.json" for i in issues))
            with open(mapping, "wb") as handle:
                handle.write(b"JUANJIAN-DPAPI-1\nAAAA")
            notes = []
            issues = rc.check_repo(tmp, notes)
            self.assertEqual(issues, [])
            self.assertTrue(any("DPAPI" in n["note"] for n in notes))


if __name__ == "__main__":
    unittest.main(verbosity=2)
