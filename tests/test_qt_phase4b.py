# -*- coding: utf-8 -*-
"""Phase 4B 测试：手工清单/逐条点名、模型辅助、命令面板正文搜索、工作现场恢复、引擎操作。

纯逻辑测试不依赖 PySide6；Qt 测试缺 PySide6 时整类跳过。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.qt_cleanup import snapshot_widgets, cleanup_new_widgets

try:
    import PySide6  # noqa: F401
    from PySide6 import QtWidgets
    HAS_QT = True
except Exception:
    HAS_QT = False

import activity_log
import mineru_core as core
import secure_store
from juanjian_app import config as app_cfg
from juanjian_app import detars_service as app_detars
from juanjian_app import manual_rules
from juanjian_app import palette_search as app_palette


class ManualRulesTests(unittest.TestCase):
    def test_parse_line_formats(self):
        self.assertEqual(manual_rules.parse_line("赵某某"),
                         {"term": "赵某某", "action": "keep", "repl": ""})
        self.assertEqual(manual_rules.parse_line("赵某某 | keep"),
                         {"term": "赵某某", "action": "keep", "repl": ""})
        self.assertEqual(manual_rules.parse_line("张三 | as | 某甲"),
                         {"term": "张三", "action": "as", "repl": "某甲"})
        self.assertEqual(manual_rules.parse_line("某公司 | hide"),
                         {"term": "某公司", "action": "hide", "repl": ""})
        self.assertEqual(manual_rules.parse_line("某茶业 | mask"),
                         {"term": "某茶业", "action": "mask", "repl": ""})
        # 动作词不合法按老格式整行当保留
        self.assertEqual(manual_rules.parse_line("奇怪行 | whatever"),
                         {"term": "奇怪行", "action": "keep", "repl": ""})
        # as 没写替换词降级为自动编号
        self.assertEqual(manual_rules.parse_line("某人 | as |"),
                         {"term": "某人", "action": "mask", "repl": ""})
        self.assertIsNone(manual_rules.parse_line(""))
        self.assertIsNone(manual_rules.parse_line("# comment"))
        self.assertIsNone(manual_rules.parse_line("  | keep"))

    def test_upsert_normalize_and_roundtrip(self):
        items = manual_rules.upsert_rule([], "张三", "keep")
        items = manual_rules.upsert_rule(items, "某公司", "as", "某单位")
        items = manual_rules.upsert_rule(items, "某银行", "hide")
        self.assertEqual([m["term"] for m in items], ["张三", "某公司", "某银行"])
        # 覆盖同词
        items = manual_rules.upsert_rule(items, "张三", "mask")
        z = manual_rules.rule_for(items, "张三")
        self.assertEqual(z["action"], "mask")
        # 同词 as 空替换 → mask
        items = manual_rules.upsert_rule(items, "张三", "as", "")
        self.assertEqual(manual_rules.rule_for(items, "张三")["action"], "mask")
        # auto / 空动作移除
        items = manual_rules.upsert_rule(items, "张三", "auto")
        self.assertIsNone(manual_rules.rule_for(items, "张三"))
        items = manual_rules.upsert_rule(items, "某银行", "")
        self.assertEqual([m["term"] for m in items], ["某公司"])
        # 重复/空项规范化
        norm = manual_rules.normalize_items([
            {"term": " a ", "action": "bogus"}, {"term": "a", "action": "hide"},
            {"term": ""}, "bad", {"term": "b", "action": "as", "repl": ""}])
        self.assertEqual(norm, [
            {"term": "a", "action": "hide", "repl": ""},
            {"term": "b", "action": "mask", "repl": ""}])

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "user_keep.txt")
            self.assertTrue(manual_rules.save_rules(items, path))
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("某公司 | as | 某单位", text)
            self.assertIn("# 手工清单", text)
            self.assertEqual(manual_rules.load_rules(path), items)
            # 老格式（只有词名 / 混合）兼容读取
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# c\n老词\n某人 | keep\n某人2 | as | 代号甲\n")
            loaded = manual_rules.load_rules(path)
            self.assertEqual([(m["term"], m["action"], m["repl"]) for m in loaded], [
                ("老词", "keep", ""), ("某人", "keep", ""), ("某人2", "as", "代号甲")])
            self.assertEqual(manual_rules.load_rules(os.path.join(td, "none.txt")), [])

    def test_extract_entity_rows(self):
        class FakeDes:
            @staticmethod
            def extract_entities(text, **kw):
                return [types.SimpleNamespace(raw="张三", kind="person"),
                        types.SimpleNamespace(raw="北京市某路1号", kind="addr"),
                        types.SimpleNamespace(raw="张三", kind="person"),
                        types.SimpleNamespace(raw="某公司", kind="org")]

        rows = manual_rules.extract_entity_rows("text", desens_module=FakeDes)
        self.assertEqual([r["raw"] for r in rows], ["张三", "某公司", "北京市某路1号"])
        self.assertEqual(rows[0]["count"], 2)
        self.assertEqual(manual_rules.extract_entity_rows("x", desens_module=object()), [])


class _FakeBridge:
    PII_ENV = "pii-env"

    def __init__(self, cand=None):
        self.cand = cand

    def env_status(self):
        return True, ""

    def runtime_python(self):
        return "fake-python"

    def candidate_path(self, md_path):
        return md_path + ".detars.json"

    def load_for(self, md_path):
        return self.cand

    def auto_only(self, cand):
        return [c for c in (cand or {}).get("auto") or [] if c.get("kind") in ("person", "addr")]


class _FakeStdout:
    def __init__(self, lines):
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)


class _FakeProc:
    def __init__(self, lines=(), rc=0):
        self.stdout = _FakeStdout(lines)
        self._rc = rc
        self._running = True
        self.terminated = False

    def wait(self):
        self._running = False
        return self._rc

    def poll(self):
        return None if self._running else self._rc

    def terminate(self):
        self.terminated = True
        self._running = False


class DetarsServiceTests(unittest.TestCase):
    def test_candidate_info_and_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            md = os.path.join(td, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("x")
            b = _FakeBridge()
            info = app_detars.candidate_info(md, b)
            self.assertTrue(info["env_ok"])
            self.assertFalse(info["has_candidates"])
            self.assertEqual(info["progress_pct"], 0)
            with open(md + ".detars.json.progress", "w", encoding="utf-8") as fh:
                fh.write("3")
            self.assertEqual(app_detars.candidate_info(md, b)["progress_pct"], 3)
            b2 = _FakeBridge({"auto": [{"kind": "person", "raw": "张三"},
                                       {"kind": "org", "raw": "某公司"}],
                              "review": [{"raw": "某公司"}]})
            info2 = app_detars.candidate_info(md, b2)
            self.assertTrue(info2["has_candidates"])
            self.assertEqual(info2["auto_n"], 1)
            self.assertEqual(info2["review_n"], 1)
            self.assertEqual(info2["pct"], 100)
            self.assertEqual(app_detars.model_candidates(md, b2),
                             [{"kind": "person", "raw": "张三"}])
            self.assertEqual(app_detars.model_candidates("", b2), [])
            self.assertEqual(app_detars.model_candidates(md, None), [])

    def test_build_command_and_parse_events(self):
        with tempfile.TemporaryDirectory() as td:
            md = os.path.join(td, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("x")
            b = _FakeBridge()
            cmd, err = app_detars.build_generate_command(md, b)
            self.assertEqual(err, "")
            self.assertEqual(cmd[0], "fake-python")
            self.assertEqual(cmd[1:4], ["-u", os.path.join(ROOT, "detars_cli.py"), md])
            self.assertIn("--out", cmd)
            self.assertNotIn("--resume", cmd)
            with open(md + ".detars.json.progress", "w", encoding="utf-8") as fh:
                fh.write("2")
            cmd2, _ = app_detars.build_generate_command(md, b)
            self.assertIn("--resume", cmd2)
            # 环境/文件缺失
            class BadBridge(_FakeBridge):
                def env_status(self):
                    return False, "缺少 pii-env"
            self.assertEqual(app_detars.build_generate_command(md, BadBridge()),
                             ([], "缺少 pii-env"))
            self.assertEqual(app_detars.build_generate_command(
                os.path.join(td, "missing.md"), b), ([], "先在列表里选中一个 md 文件，再生成模型候选"))
            ok, why = app_detars.env_status(object())
            self.assertFalse(ok)
            self.assertIn("检查失败", why)
            with mock.patch.object(app_detars, "bridge_module", return_value=None):
                self.assertEqual(app_detars.env_status(None),
                                 (False, "模型桥接模块未加载（detars_bridge.py 缺失）"))

        self.assertEqual(app_detars.parse_event_line('{"t":"p","pct":12.5}')[0], "progress")
        self.assertEqual(app_detars.parse_event_line('{"t":"ok","auto":3}')[0], "ok")
        self.assertEqual(app_detars.parse_event_line('{"t":"err","msg":"坏了"}'), ("err", "坏了"))
        self.assertEqual(app_detars.parse_event_line('{"t":"log","msg":"hi"}'), ("log", "hi"))
        self.assertEqual(app_detars.parse_event_line("plain text"), ("log", "plain text"))
        self.assertEqual(app_detars.parse_event_line("not-json-but-{"), ("log", "not-json-but-{"))
        self.assertEqual(app_detars.parse_event_line(""), ("log", ""))

    def test_start_generation_events(self):
        import queue as qmod
        with tempfile.TemporaryDirectory() as td:
            md = os.path.join(td, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("x")
            lines = ['{"t":"p","pct":50,"done":1,"total":2}\n',
                     "模型日志一行\n",
                     '{"t":"ok","auto":2,"review":1}\n']
            captured = {}

            def fake_popen(cmd, **kw):
                captured["cmd"] = cmd
                captured["kw"] = kw
                return _FakeProc(lines, rc=0)

            out_q = qmod.Queue()
            proc, err = app_detars.start_generation(md, out_q, bridge_obj=_FakeBridge(),
                                                    popen=fake_popen)
            self.assertIsNotNone(proc)
            self.assertEqual(err, "")
            self.assertGreater(int(captured["kw"].get("creationflags", 0)), 0)
            events = []
            deadline = time.time() + 3
            while time.time() < deadline:
                try:
                    ev = out_q.get(timeout=0.1)
                except Exception:
                    continue
                events.append(ev)
                if ev[0] == "model_exit":
                    break
            kinds = [e[0] for e in events]
            self.assertEqual(kinds.count("model_progress"), 1)
            self.assertIn("model_line", kinds)
            self.assertEqual(kinds.count("model_ok"), 1)
            self.assertEqual(events[-1], ("model_exit", 0))
            # 失败路径（无桥接对象 / 环境不满足）
            proc2, err2 = app_detars.start_generation(md, qmod.Queue(), bridge_obj=object())
            self.assertIsNone(proc2)
            self.assertTrue(err2)
            self.assertTrue(app_detars.stop_process(_FakeProc()))
            self.assertFalse(app_detars.stop_process(None))


class PaletteSearchTests(unittest.TestCase):
    def test_recent_and_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            md1 = os.path.join(td, "a.md")
            md2 = os.path.join(td, "b.md")
            txt = os.path.join(td, "c.txt")
            pdf = os.path.join(td, "d.pdf")
            for p in (md1, md2, txt, pdf):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("x")
            files = [{"path": "/nope/x.pdf", "out": md1, "status": "完成"}]
            d_files = [{"path": md2}, {"path": txt}, {"path": pdf}, {"path": md1}]
            rec = app_palette.recent_files(files, d_files, limit=8)
            self.assertEqual([r["path"] for r in rec], [md1, pdf, txt, md2])
            self.assertEqual(rec[0]["label"], "解析 · a.md")
            self.assertEqual(rec[1]["label"], "脱敏 · d.pdf")
            self.assertEqual(rec[3]["label"], "脱敏 · b.md")
            self.assertEqual(app_palette.recent_files(files, d_files, limit=2),
                             rec[:2])
            cand = app_palette.search_candidates(files, d_files)
            self.assertEqual(cand, [md1, md2, txt])
            self.assertEqual(app_palette.search_candidates(files, d_files, limit=1), [md1])

    def test_search_snippet_cache_and_limits(self):
        with tempfile.TemporaryDirectory() as td:
            md = os.path.join(td, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("前文" * 30 + "原告张三起诉被告李四，" + "后文" * 30 + "张三再次出现")
            other = os.path.join(td, "b.md")
            with open(other, "w", encoding="utf-8") as fh:
                fh.write("无关内容")
            cache = {}
            self.assertEqual(app_palette.search_text("张", [md], cache), [])  # <2 字
            hits = app_palette.search_text("张三", [md, other], cache)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["count"], 2)
            self.assertIn("张三", hits[0]["snippet"])
            self.assertTrue(hits[0]["label"].startswith("a.md · 命中 2 处 · "))
            self.assertEqual(len(cache), 2)  # 两份候选都读过（other 无命中）
            # 缓存命中：同样 mtime/size 不再读盘
            with mock.patch("builtins.open", side_effect=AssertionError("不应重读")):
                hits2 = app_palette.search_text("原告", [md], cache)
            self.assertEqual(len(hits2), 1)
            # 文件改动后 (mtime_ns/size 变) 自动失效
            time.sleep(0.01)
            with open(md, "a", encoding="utf-8") as fh:
                fh.write("追加内容改变大小")
            hits3 = app_palette.search_text("追加内容", [md], cache)
            self.assertEqual(len(hits3), 1)
            # 超过 3MB 跳过
            big = os.path.join(td, "big.txt")
            with open(big, "w", encoding="utf-8") as fh:
                fh.write("张三" + "x" * (app_palette.MAX_FILE_BYTES + 10))
            self.assertIsNone(app_palette.load_search_text(big, {}))
            self.assertEqual(app_palette.search_text("张三", [big], {}), [])
            # 摘要与空输入
            self.assertEqual(app_palette.snippet("abc", "zzz"), "")
            self.assertEqual(app_palette.snippet("", "a"), "")


@unittest.skipUnless(HAS_QT, "未安装 PySide6")
class QtPhase4BTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def setUp(self):
        self._qt_snapshot = snapshot_widgets()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self._old_home = os.environ.get("MINERU_HOME")
        os.environ["MINERU_HOME"] = os.path.join(self.root, "home")
        os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
        self._old_enabled = activity_log.ENABLED
        activity_log.ENABLED = True
        self._old_out_file = core._OUT_FILE
        os.makedirs(os.path.join(self.root, "home"), exist_ok=True)
        core._OUT_FILE = os.path.join(self.root, "home", "output_dir.txt")
        self._old_core_home = getattr(core, "MINERU_HOME", None)
        core.MINERU_HOME = os.path.join(self.root, "home")
        self.old_state = mock.patch.object(core, "state", return_value={
            "running": False, "gpu_ready": None, "gpu_name": "", "mem_mb": 0})
        self.old_state.start()
        self._windows = []
        self._dialogs = []

    def tearDown(self):
        for w in self._windows:
            try:
                w.shutdown_now()
            except Exception:
                pass
        for d in self._dialogs:
            try:
                d.close()
            except Exception:
                pass
        self.old_state.stop()
        core._OUT_FILE = self._old_out_file
        if self._old_core_home is not None:
            core.MINERU_HOME = self._old_core_home
        activity_log.ENABLED = self._old_enabled
        if self._old_home is None:
            os.environ.pop("MINERU_HOME", None)
        else:
            os.environ["MINERU_HOME"] = self._old_home
        self.tmp.cleanup()
        cleanup_new_widgets(self._qt_snapshot)

    def _make_window(self, **kw):
        from ui_qt.main_window import MainWindow
        kw.setdefault("manual_rules_path", os.path.join(self.root, "user_keep.txt"))
        win = MainWindow(auto_engine_probe=False, **kw)
        self._windows.append(win)
        return win

    def _track(self, dlg):
        self._dialogs.append(dlg)
        return dlg

    def _wait(self, pred, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            QtWidgets.QApplication.processEvents()
            for w in self._windows:
                try:
                    if not getattr(w, "_closing", False):
                        w._poll()
                except Exception:
                    pass
            if pred():
                return True
            time.sleep(0.01)
        return False

    @staticmethod
    def _fake_res(suspects=None):
        return types.SimpleNamespace(
            text="原告【姓名甲】，被告李四，手机 13800138000。",
            stats={"姓名": 1, "手机号": 1}, mode="redact",
            entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person"),
                      types.SimpleNamespace(alias="手机1", raw="13800138000", kind="phone")],
            originals=[("姓名", "张三")], leaks=[], residual_hard=[],
            suspects=list(suspects if suspects is not None else
                          [{"text": "李四", "count": 1, "why": "只出现 1 次"}]),
            kept=[], spans=[])

    # ------------------------------------------------------------ 1. 手工清单 / 逐条点名
    def test_rule_editor_manual_list_and_model_checkbox(self):
        from ui_qt.dialogs import RuleEditorDialog
        win = self._make_window(persist_state=False)
        state = {"level": "soft", "enable": dict(win.d_rule_enable),
                 "judicial": False, "gov": False, "terms": ["某自定义词"],
                 "keep": [{"term": "老客户", "action": "keep", "repl": ""}],
                 "model": True}
        dlg = self._track(RuleEditorDialog(win, state, rules=win._rule_meta))
        self.assertEqual(dlg.manual_list.count(), 1)
        self.assertIn("老客户", dlg.manual_list.item(0).text())
        self.assertIn("保留不动", dlg.manual_list.item(0).text())
        self.assertTrue(dlg.model_cb.isChecked())
        # 默认 action 自动处理时 repl 禁用
        self.assertFalse(dlg.manual_repl_input.isEnabled())
        dlg.manual_action_select.setCurrentIndex(
            [dlg.manual_action_select.itemText(i) for i in range(
                dlg.manual_action_select.count())].index("隐去（██）"))
        dlg.manual_term_input.setText("某公司")
        dlg.add_manual_from_input()
        self.assertEqual(dlg.manual_list.count(), 2)
        self.assertIn("某公司 → 隐去", dlg.manual_list.item(1).text())
        self.assertTrue(dlg.manual_term_input.text() == "")
        # 自定义替换词
        idx_as = [dlg.manual_action_select.itemText(i) for i in range(
            dlg.manual_action_select.count())].index("换成我写的字")
        dlg.manual_action_select.setCurrentIndex(idx_as)
        self.assertTrue(dlg.manual_repl_input.isEnabled())
        dlg.manual_term_input.setText("张三")
        dlg.manual_repl_input.setText("某甲")
        dlg.add_manual_from_input()
        self.assertIn("张三 → 换成我写的字「某甲」", dlg.manual_list.item(2).text())
        # 移除选中（第一行 老客户）
        dlg.manual_list.setCurrentRow(0)
        dlg.remove_selected_manual()
        self.assertEqual(dlg.manual_list.count(), 2)
        st = dlg.collect_state()
        self.assertEqual(st["keep"], [
            {"term": "某公司", "action": "hide", "repl": ""},
            {"term": "张三", "action": "as", "repl": "某甲"}])
        self.assertTrue(st["model"])
        self.assertEqual(st["terms"], ["某自定义词"])

    def test_manual_rule_mainwindow_persist_and_recompute(self):
        md = os.path.join(self.root, "卷宗.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("张三与李四，手机13800138000")
        seen_opts = []

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                seen_opts.append(dict(opts))
                return self._fake_res()

        win = self._make_window(desens_module=FakeDes, persist_state=False)
        win.add_desens_files([md])
        win.d_terms = ["张三"]
        win.on_desens_preview()
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 1))
        # 逐条点名：保留李四
        win._set_manual_rule("李四", "keep")
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 2))
        opts = seen_opts[-1]
        self.assertIn({"term": "李四", "action": "keep", "repl": ""}, opts["manual"])
        self.assertTrue(os.path.isfile(win._manual_path))
        self.assertEqual(manual_rules.load_rules(win._manual_path),
                         [{"term": "李四", "action": "keep", "repl": ""}])
        self.assertIn("手工 1 条", win.desens_rule_label.text())
        # 自定义代号 + 移出自定义词
        win._set_manual_rule("张三", "as", "某甲")
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 3))
        self.assertNotIn("张三", win.d_terms)
        manual = {m["term"]: m for m in seen_opts[-1]["manual"]}
        self.assertEqual(manual["张三"], {"term": "张三", "action": "as", "repl": "某甲"})
        self.assertEqual(manual["李四"]["action"], "keep")
        # 恢复自动：从清单移除
        win._set_manual_rule("李四", "auto")
        self.assertTrue(self._wait(lambda: not win.desensing and len(seen_opts) >= 4))
        manual = {m["term"]: m for m in seen_opts[-1]["manual"]}
        self.assertNotIn("李四", manual)
        self.assertEqual(manual_rules.load_rules(win._manual_path),
                         [{"term": "张三", "action": "as", "repl": "某甲"}])

    def test_preview_dialog_rule_menus_and_callback(self):
        from ui_qt.preview import PreviewDialog

        def act(menu, text):
            return [a for a in menu.actions() if a.text() == text][0]

        win = self._make_window(persist_state=False)
        res = self._fake_res()
        calls = []
        dlg = self._track(PreviewDialog(win, res, "卷宗.md",
                                        on_set_rule=lambda t, a, r="": calls.append((t, a, r))))
        menu = dlg.build_suspect_menu("李四")
        texts = [a.text() for a in menu.actions() if a.text()]
        for want in ("不脱敏（保留原文）", "自动脱敏（按敏感词脱掉）", "自定义代号…",
                     "隐去（遮蔽符）", "恢复自动（从手工清单移除）"):
            self.assertIn(want, texts)
        act(menu, "不脱敏（保留原文）").trigger()
        self.assertEqual(calls[-1], ("李四", "keep", ""))
        # 决定后窗口不关：疑似条目变绿并标出已设状态
        from PySide6 import QtCore, QtGui
        from ui_qt import theme
        self.assertNotEqual(dlg.result(), QtWidgets.QDialog.Accepted)
        item0 = dlg.suspect_list.item(0)
        self.assertIn("已设为：不脱敏（保留原文）", item0.text())
        self.assertEqual(item0.data(QtCore.Qt.ForegroundRole).name(),
                         QtGui.QColor(theme.active_tokens()["SUCCESS"]).name())
        self.assertIn("已记入手工清单", dlg.status_label.text())

        dlg2 = self._track(PreviewDialog(win, res, "卷宗.md",
                                         on_set_rule=lambda t, a, r="": calls.append((t, a, r))))
        menu2 = dlg2.build_entity_menu(1)  # 第二行：手机1 ← 13800138000
        self.assertEqual(menu2.property("term"), "13800138000")
        act(menu2, "隐去（遮蔽符）").trigger()
        self.assertEqual(calls[-1], ("13800138000", "hide", ""))
        self.assertNotEqual(dlg2.result(), QtWidgets.QDialog.Accepted)
        row1 = dlg2.entity_table._model.row(1)
        self.assertEqual(row1[0], ("手机1", "success"))
        self.assertIn("✓ 隐去（遮蔽符）", row1[1][0])
        # 标了状态以后右键菜单仍拿干净的原文词
        self.assertEqual(dlg2.build_entity_menu(1).property("term"), "13800138000")

        dlg3 = self._track(PreviewDialog(win, res, "卷宗.md",
                                         on_set_rule=lambda t, a, r="": calls.append((t, a, r))))
        menu3 = dlg3.build_suspect_menu("李四")
        with mock.patch("ui_qt.preview.QtWidgets.QInputDialog.getText",
                        return_value=("某代号", True)):
            act(menu3, "自定义代号…").trigger()
        self.assertEqual(calls[-1], ("李四", "as", "某代号"))
        self.assertNotEqual(dlg3.result(), QtWidgets.QDialog.Accepted)
        self.assertIn("已设为：自定义「某代号」", dlg3.suspect_list.item(0).text())
        self.assertIsNone(dlg3.build_entity_menu(99))

        # 主窗预览窗的逐条点名接到 _set_manual_rule
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("李四")
        seen = []

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                seen.append(dict(opts))
                return self._fake_res()

        w2 = self._make_window(desens_module=FakeDes, persist_state=False)
        w2.add_desens_files([md])
        w2.on_desens_preview()
        self.assertTrue(self._wait(lambda: not w2.desensing and w2._last_preview is not None))
        pd = w2._build_preview_dialog()
        self.assertIsNotNone(pd)
        pd.apply_rule_action("李四", "hide")
        self.assertNotEqual(pd.result(), QtWidgets.QDialog.Accepted)
        self.assertTrue(self._wait(lambda: not w2.desensing and len(seen) >= 2))
        self.assertIn({"term": "李四", "action": "hide", "repl": ""}, seen[-1]["manual"])
        self.assertEqual(manual_rules.load_rules(w2._manual_path)[0]["term"], "李四")

    def test_preview_dialog_apply_failure_keeps_open_and_reports(self):
        from ui_qt.preview import PreviewDialog
        win = self._make_window(persist_state=False)
        res = self._fake_res()
        # 回调返回 False（手工清单写盘失败）：窗口不关，窗内红字说明「仅本次生效、重启会丢」
        dlg = self._track(PreviewDialog(win, res, "卷宗.md", on_set_rule=lambda *a: False))
        dlg.apply_rule_action("李四", "keep")
        self.assertNotEqual(dlg.result(), QtWidgets.QDialog.Accepted)
        self.assertIn("写入手工清单失败", dlg.status_label.text())
        self.assertIn("已设为：不脱敏（保留原文）", dlg.suspect_list.item(0).text())

        def boom(*_a):
            raise RuntimeError("disk full")

        dlg2 = self._track(PreviewDialog(win, res, "卷宗.md", on_set_rule=boom))
        dlg2.apply_rule_action("李四", "hide")
        self.assertNotEqual(dlg2.result(), QtWidgets.QDialog.Accepted)
        self.assertIn("写入手工清单失败", dlg2.status_label.text())
        self.assertIn("disk full", dlg2.status_label.text())

    def test_preview_dialog_stays_open_and_refreshes_with_new_result(self):
        from ui_qt.preview import PreviewDialog  # noqa: F401  (确认可导入)
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三，被告李四，手机 13800138000。")
        first = self._fake_res()
        second = types.SimpleNamespace(
            text="原告【姓名甲】，被告李四，手机【手机1】。",
            stats={"姓名": 1, "手机号": 1}, mode="redact",
            entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person")],
            originals=[("姓名", "张三")], leaks=[], residual_hard=[], suspects=[],
            kept=[], spans=[])
        seq = [first, second]

        class QueueDes:
            @staticmethod
            def desensitize(txt, opts):
                return seq.pop(0) if seq else second

        win = self._make_window(desens_module=QueueDes, persist_state=False)
        win.add_desens_files([md])
        win.show_view("desens")
        win.desens_table.select_row(0)
        win.on_desens_preview()
        self.assertTrue(self._wait(lambda: not win.desensing and win._last_preview is not None))
        dlg = self._track(win._build_preview_dialog())
        win._preview_dialog = dlg
        dlg.show()
        self.assertEqual(dlg.suspect_list.count(), 1)
        self.assertEqual(dlg.entity_table.row_count(), 2)
        # 在窗内做决定 → 窗口保持打开，主窗重算后把新结果回填进来
        dlg.apply_rule_action("李四", "keep")
        self.assertTrue(dlg.isVisible())
        self.assertNotEqual(dlg.result(), QtWidgets.QDialog.Accepted)
        self.assertTrue(self._wait(lambda: not win.desensing and dlg.res is second))
        self.assertEqual(dlg.suspect_list.count(), 0)
        self.assertTrue(dlg.suspect_list.isHidden())
        self.assertEqual(dlg.entity_table.row_count(), 1)
        self.assertIn("疑似未脱敏 0 条", dlg.summary_label.text())
        self.assertEqual(manual_rules.rule_for(win.d_keep, "李四")["action"], "keep")
        win._preview_dialog = None
        win._last_preview = None

    def test_preview_dialog_locate_fixes_and_all_suspects(self):
        from ui_qt.preview import PreviewDialog, locate_in_edit
        res = types.SimpleNamespace(
            text="原告【姓名甲】，手机 13800138000，住址【地址甲】。",
            stats={"姓名": 1, "手机号": 1}, mode="redact",
            entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person"),
                      types.SimpleNamespace(alias="手机1", raw="13800138000", kind="phone"),
                      types.SimpleNamespace(alias="地址甲", raw="某地址原文", kind="addr")],
            originals=[], leaks=[], residual_hard=[], kept=[], spans=[],
            suspects=[{"text": "条目%d" % i, "count": 1, "why": "x"} for i in range(8)])
        win = self._make_window(persist_state=False)
        dlg = self._track(PreviewDialog(win, res, "卷宗.md"))
        # 疑似条不再只列前 6 条
        self.assertEqual(dlg.suspect_list.count(), 8)

        def act(menu, text):
            return [a for a in menu.actions() if a.text() == text][0]

        edit = dlg.text_edit
        # 代号行右键「在预览中定位」→ 定位到代号（不是跳回文首）
        act(dlg.build_entity_menu(0), "在预览中定位").trigger()
        self.assertEqual(edit.textCursor().selectedText(), "姓名甲")
        # 代号不在正文（漏脱仍留原文）→ 退回原文定位，也不回文首
        act(dlg.build_entity_menu(1), "在预览中定位").trigger()
        self.assertEqual(edit.textCursor().selectedText(), "13800138000")
        act(dlg.build_entity_menu(2), "在预览中定位").trigger()
        self.assertEqual(edit.textCursor().selectedText(), "地址甲")

        # locate_in_edit：找不到时不动光标；advance=True 找下一处并回绕
        edit2 = QtWidgets.QTextEdit()
        edit2.setPlainText("张三写张三，张三又写张三")
        self.assertTrue(locate_in_edit(edit2, "张三"))
        self.assertEqual(edit2.textCursor().selectionStart(), 0)
        self.assertTrue(locate_in_edit(edit2, "张三", advance=True))
        self.assertEqual(edit2.textCursor().selectionStart(), 3)
        pos = edit2.textCursor().position()
        self.assertFalse(locate_in_edit(edit2, "查无此词"))
        self.assertEqual(edit2.textCursor().position(), pos)
        edit2.deleteLater()

        # 主窗右侧对照表：代号不在正文时退回原文，不跳到文首；两按钮已合并
        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                return res

        md = os.path.join(self.root, "b.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("x")
        w2 = self._make_window(desens_module=FakeDes, persist_state=False)
        w2.add_desens_files([md])
        w2.show_view("desens")
        w2.on_desens_preview()
        self.assertTrue(self._wait(lambda: not w2.desensing and w2._last_preview is not None))
        w2.desens_alias_table.select_row(1)
        self.assertEqual(w2.desens_preview.textCursor().selectedText(), "13800138000")
        self.assertFalse(hasattr(w2, "desens_pick_btn"))
        self.assertIn("放大预览", w2.desens_zoom_btn.text())
        self.assertIn("逐条点名", w2.desens_zoom_btn.text())
        self.assertIn("逐条点名", w2.desens_suspect_bar._text.text())

    def test_preview_repeat_click_cycles_occurrences(self):
        from ui_qt.preview import PreviewDialog
        text = "原告【姓名甲】与【姓名甲】，被告李四；证人【姓名甲】，李四再次陈述。"
        res = types.SimpleNamespace(
            text=text, stats={"姓名": 3}, mode="redact",
            entities=[types.SimpleNamespace(alias="姓名甲", raw="张三", kind="person"),
                      types.SimpleNamespace(alias="姓名乙", raw="李四", kind="person")],
            originals=[], leaks=[], residual_hard=[], kept=[], spans=[],
            suspects=[{"text": "李四", "count": 2, "why": "只出现 2 次"}])
        win = self._make_window(persist_state=False)
        dlg = self._track(PreviewDialog(win, res, "卷宗.md"))
        edit = dlg.text_edit

        def start():
            c = edit.textCursor()
            return c.selectionStart() if c.hasSelection() else -1

        p1 = text.find("姓名甲")
        p2 = text.find("姓名甲", p1 + 1)
        p3 = text.find("姓名甲", p2 + 1)
        self.assertGreater(p3, p2)
        q1 = text.find("李四")
        q2 = text.find("李四", q1 + 1)
        idx0 = dlg.entity_table.model().index(0, 0)
        idx1 = dlg.entity_table.model().index(1, 0)

        dlg.entity_table.select_row(0)
        self.assertEqual(start(), p1)
        # 同一条目再点一次 → 下一处，到底绕回第一处
        dlg.entity_table.pressed.emit(idx0)
        dlg.entity_table.clicked.emit(idx0)
        self.assertEqual(start(), p2)
        dlg.entity_table.pressed.emit(idx0)
        dlg.entity_table.clicked.emit(idx0)
        self.assertEqual(start(), p3)
        dlg.entity_table.pressed.emit(idx0)
        dlg.entity_table.clicked.emit(idx0)
        self.assertEqual(start(), p1)
        # 换一行：从第一处开始（代号不在正文时退回原文定位）
        dlg.entity_table.select_row(1)
        self.assertEqual(start(), q1)
        self.assertEqual(edit.textCursor().selectedText(), "李四")
        # 新行第一次点击不误跳：按下时选中的还是旧行
        dlg.entity_table.pressed.emit(idx0)
        dlg.entity_table.select_row(0)
        dlg.entity_table.clicked.emit(idx0)
        self.assertEqual(start(), p1)
        # 行 1 重复点击循环
        dlg.entity_table.select_row(1)
        dlg.entity_table.pressed.emit(idx1)
        dlg.entity_table.clicked.emit(idx1)
        self.assertEqual(start(), q2)

        # 疑似清单同样循环：新条目从第一处，重复点跳到下一处再绕回
        item = dlg.suspect_list.item(0)
        dlg.suspect_list.itemClicked.emit(item)
        self.assertEqual(start(), q1)
        dlg.suspect_list.itemClicked.emit(item)
        self.assertEqual(start(), q2)
        dlg.suspect_list.itemClicked.emit(item)
        self.assertEqual(start(), q1)

        # 主窗右侧对照表：同样支持重复点击循环
        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                return res

        md = os.path.join(self.root, "c.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(text)
        w2 = self._make_window(desens_module=FakeDes, persist_state=False)
        w2.add_desens_files([md])
        w2.show_view("desens")
        w2.on_desens_preview()
        self.assertTrue(self._wait(lambda: not w2.desensing and w2._last_preview is not None))
        pe = w2.desens_preview

        def wstart():
            c = pe.textCursor()
            return c.selectionStart() if c.hasSelection() else -1

        w2.desens_alias_table.select_row(0)
        self.assertEqual(wstart(), p1)
        widx = w2.desens_alias_table.model().index(0, 0)
        w2.desens_alias_table.pressed.emit(widx)
        w2.desens_alias_table.clicked.emit(widx)
        self.assertEqual(wstart(), p2)
        w2.desens_alias_table.pressed.emit(widx)
        w2.desens_alias_table.clicked.emit(widx)
        self.assertEqual(wstart(), p3)
        w2.desens_alias_table.pressed.emit(widx)
        w2.desens_alias_table.clicked.emit(widx)
        self.assertEqual(wstart(), p1)
        # 换行从第一处；新行第一次点击不误跳
        w2.desens_alias_table.select_row(1)
        self.assertEqual(wstart(), q1)
        w2.desens_alias_table.pressed.emit(widx)
        w2.desens_alias_table.select_row(0)
        w2.desens_alias_table.clicked.emit(widx)
        self.assertEqual(wstart(), p1)

    def test_desens_file_list_double_click_and_context_menu(self):
        from PySide6 import QtCore
        md1 = os.path.join(self.root, "待处理.md")
        md2 = os.path.join(self.root, "已完成.md")
        for p in (md1, md2):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("原告张三。")
        win = self._make_window(persist_state=False)
        # 「主体复核」按钮有悬停说明（可选步骤 + 做什么）
        self.assertIn("主体复核台", win.desens_review_btn.toolTip())
        self.assertIn("可选", win.desens_review_btn.toolTip())

        win.add_desens_files([md1, md2])
        win.d_files[1]["status"] = "完成"
        win.show_view("desens")
        win._refresh_desens_table()
        self.assertEqual(win.desens_table.contextMenuPolicy(), QtCore.Qt.CustomContextMenu)

        def act(menu, text):
            return [a for a in menu.actions() if a.text() == text][0]

        # 双击：用系统默认程序打开该行文件（待脱敏/已完成都一样）
        opened = []
        idx0 = win.desens_table.model().index(0, 0)
        idx1 = win.desens_table.model().index(1, 0)
        with mock.patch.object(core, "open_path",
                               side_effect=lambda p: opened.append(p) or True):
            win.desens_table.doubleClicked.emit(idx0)
            self.assertEqual(opened, [md1])
            self.assertIn("已用默认程序打开", win.status.left.text())
            win.desens_table.doubleClicked.emit(idx1)
            self.assertEqual(opened[-1], md2)
        with mock.patch.object(core, "open_path", return_value=False):
            win.desens_table.doubleClicked.emit(idx0)
            self.assertIn("打不开文件", win.status.left.text())

        # 待脱敏行右键菜单：四项；已完成行：只有「打开文件所在目录」
        menu = win.build_desens_menu(0)
        self.assertEqual([a.text() for a in menu.actions() if a.text()], [
            "主体复核…", "预览改动", "模型辅助补人名/地址", "打开文件所在目录"])
        menu_done = win.build_desens_menu(1)
        self.assertEqual([a.text() for a in menu_done.actions() if a.text()],
                         ["打开文件所在目录"])
        self.assertIsNone(win.build_desens_menu(99))

        # 主体复核：先切到该行，再拉起复核台
        seen = []
        win.desens_table.select_row(1)
        with mock.patch.object(win, "_on_desens_entity_review",
                               side_effect=lambda: seen.append(win._selected_desens_row())):
            act(menu, "主体复核…").trigger()
        self.assertEqual(seen, [0])

        # 预览改动：切到该行再走预览入口
        previews = []
        with mock.patch.object(win, "_on_preview_clicked",
                               side_effect=lambda: previews.append(win._selected_desens_row())):
            act(menu, "预览改动").trigger()
        self.assertEqual(previews, [0])

        # 打开文件所在目录：打开的是该文件所在目录
        opened.clear()
        with mock.patch.object(core, "open_path",
                               side_effect=lambda p: opened.append(p) or True):
            act(menu, "打开文件所在目录").trigger()
            act(menu_done, "打开文件所在目录").trigger()
        self.assertEqual(opened, [self.root, self.root])

        # 模型辅助：没候选 + 环境就绪 → 勾上开关并后台生成
        b = _FakeBridge()
        proc = _FakeProc()
        started = []

        def fake_start(path, out_q, **kw):
            started.append(path)
            return proc, ""

        with mock.patch.object(app_detars, "bridge_module", return_value=b), \
                mock.patch.object(app_detars, "start_generation", side_effect=fake_start):
            act(menu, "模型辅助补人名/地址").trigger()
        self.assertEqual(started, [md1])
        self.assertTrue(win.d_model)
        self.assertTrue(win._model_running())
        self.assertIn(win._file_key(md1), win._model_asked)
        win._model_proc = None
        proc._running = False

        # 模型正为别的文件跑：不重复启动，只提示
        p3 = _FakeProc()
        win._model_proc = p3
        win._model_path = md2
        with mock.patch.object(app_detars, "start_generation",
                               side_effect=AssertionError("在跑就不该再起")), \
                mock.patch.object(app_detars, "bridge_module", return_value=b):
            act(menu, "模型辅助补人名/地址").trigger()
            self.assertIn("正在为", win.status.left.text())
        win._model_proc = None
        p3._running = False

        # 已有候选：不重跑模型，直接打开开关
        b.cand = {"auto": [{"kind": "person", "raw": "张三"}], "review": []}
        win.d_model = False
        with mock.patch.object(app_detars, "bridge_module", return_value=b), \
                mock.patch.object(app_detars, "start_generation",
                                  side_effect=AssertionError("已有候选不该重跑")):
            act(menu, "模型辅助补人名/地址").trigger()
        self.assertTrue(win.d_model)

        # 环境不就绪：不启动、不开开关，状态栏说明原因
        class BadEnvBridge(_FakeBridge):
            def env_status(self):
                return False, "缺模型"

        b.cand = None
        win.d_model = False
        with mock.patch.object(app_detars, "bridge_module", return_value=BadEnvBridge()), \
                mock.patch.object(app_detars, "start_generation",
                                  side_effect=AssertionError("环境不就绪不该启动")):
            act(menu, "模型辅助补人名/地址").trigger()
        self.assertFalse(win.d_model)
        self.assertIn("模型辅助不可用", win.status.left.text())

        # 忙碌（预览/脱敏中）：三个针对内容的动作禁用，打开所在目录仍可用
        win.desensing = True
        menu_busy = win.build_desens_menu(0)
        for t in ("主体复核…", "预览改动", "模型辅助补人名/地址"):
            self.assertFalse(act(menu_busy, t).isEnabled())
        self.assertTrue(act(menu_busy, "打开文件所在目录").isEnabled())
        win.desensing = False

    # ------------------------------------------------------------ 2. 模型辅助
    def test_model_assist_flow(self):
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("x")
        b = _FakeBridge()
        with mock.patch.object(app_detars, "bridge_module", return_value=b):
            win = self._make_window(persist_state=False)
            win.add_desens_files([md])
            win.show_view("desens")
            win.desens_table.select_row(0)
            self.assertIn("还没跑过模型", win.desens_model_status.text())
            self.assertTrue(win.desens_model_gen_btn.isEnabled())
            self.assertEqual(win.desens_model_gen_btn.text(), "生成候选…")
            # 启动生成（假进程一直运行）
            proc = _FakeProc(lines=(), rc=0)
            started = {}

            def fake_start(path, out_q, **kw):
                started["path"] = path
                started["q"] = out_q
                return proc, ""
            with mock.patch.object(app_detars, "start_generation", side_effect=fake_start):
                win._on_model_generate()
            self.assertEqual(started["path"], md)
            self.assertTrue(win._model_running())
            self.assertFalse(win.desens_model_gen_btn.isEnabled())
            self.assertTrue(win.desens_model_stop_btn.isEnabled())
            self.assertIn("生成中", win.desens_model_gen_btn.text())
            # 进度事件
            win._model_q.put(("model_progress", {"pct": 40}))
            win._poll()
            self.assertEqual(win._model_progress, 40)
            self.assertIn("40%", win.desens_model_status.text())
            # 完成事件：候选就绪，自动勾上模型辅助
            b.cand = {"auto": [{"kind": "person", "raw": "何某某"}], "review": [{"raw": "某公司"}]}
            proc._running = False
            proc._rc = 0
            win._model_q.put(("model_ok", {"auto": 1, "review": 1}))
            win._model_q.put(("model_exit", 0))
            win._poll()
            self.assertTrue(win.d_model)
            self.assertTrue(win.desens_model_switch.isChecked())
            self.assertIn("模型候选生成完成：1 个人名/地址、1 个机构候选",
                          win.status.left.text())
            self.assertIn("已有候选：1 个人名/地址", win.desens_model_status.text())
            self.assertIn("1 个机构候选", win.desens_model_status.text())
            opts = win._desens_opts(md)
            self.assertEqual(opts["model_candidates"], [{"kind": "person", "raw": "何某某"}])
            # 关闭模型辅助开关 → 不再带候选
            win.desens_model_switch.setChecked(False)
            self.assertFalse(win.d_model)
            self.assertEqual(win._desens_opts(md)["model_candidates"], [])
            # 终止流程
            proc2 = _FakeProc()
            win._model_proc = proc2
            with mock.patch.object(app_detars, "stop_process",
                                   side_effect=lambda p: (setattr(p, "_running", False), True)[1]):
                win._on_model_stop()
            win._flush_log()
            self.assertFalse(win._model_running())
            self.assertIn("正在终止模型进程", win.log_panel.toPlainText())

    # ------------------------------------------------------------ 2b. 预览前的模型辅助询问
    def test_model_assist_prompt_dialog_defaults_and_choice(self):
        from ui_qt.dialogs import ModelAssistPromptDialog
        dlg = self._track(ModelAssistPromptDialog(None, eta_text="本机估算：约 9 秒"))
        # 默认不勾模型辅助、不勾「以后不再提示」
        self.assertFalse(dlg.use_model_cb.isChecked())
        self.assertFalse(dlg.dont_ask_cb.isChecked())
        dlg._on_cancel()
        self.assertEqual(dlg.choice(), (False, False, False))
        dlg.use_model_cb.setChecked(True)
        dlg._on_ok()
        self.assertEqual(dlg.choice(), (True, True, False))
        dlg.dont_ask_cb.setChecked(True)
        dlg._on_ok()
        self.assertEqual(dlg.choice(), (True, True, True))

    def _fake_des_res(self):
        return types.SimpleNamespace(
            text="原告【姓名甲】，被告李四。", stats={"姓名": 1}, mode="redact", total=1,
            originals=[("姓名", "张三")], leaks=[], residual_hard=[], suspects=[],
            kept=[], entities=[], spans=[])

    def test_preview_prompt_rules_only_once_per_file(self):
        md = os.path.join(self.root, "a.md")
        md2 = os.path.join(self.root, "b.md")
        for p in (md, md2):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("原告张三，被告李四。")
        seen = []

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                seen.append(dict(opts))
                return self._fake_des_res()

        b = _FakeBridge()

        def no_start(*_a, **_k):
            raise AssertionError("没勾模型辅助就不该启动模型进程")

        with mock.patch.object(app_detars, "bridge_module", return_value=b), \
                mock.patch.object(app_detars, "start_generation", side_effect=no_start):
            win = self._make_window(desens_module=FakeDes, persist_state=False)
            win.add_desens_files([md, md2])
            win.show_view("desens")
            win.desens_table.select_row(0)
            with mock.patch.object(win, "_ask_model_assist",
                                   return_value=(True, False, False)) as ask:
                win._on_preview_clicked()
                self.assertTrue(self._wait(lambda: not win.desensing and len(seen) >= 1))
                self.assertEqual(ask.call_count, 1)
                self.assertFalse(win.d_model)
                self.assertEqual(seen[-1]["model_candidates"], [])
                # 同一个文件第二次点预览：不再询问
                win._on_preview_clicked()
                self.assertTrue(self._wait(lambda: not win.desensing and len(seen) >= 2))
                self.assertEqual(ask.call_count, 1)
            # 另一份文件：点「取消」不预览、也不记住已问过
            win.desens_table.select_row(1)
            with mock.patch.object(win, "_ask_model_assist",
                                   return_value=(False, False, False)) as ask2:
                win._on_preview_clicked()
                self.assertEqual(ask2.call_count, 1)
                self.assertFalse(win.desensing)
                self.assertNotIn(win._file_key(md2), win._model_asked)

    def test_preview_prompt_use_model_background_then_refresh(self):
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三，老板是何某某。")
        seen = []

        class FakeDes:
            @staticmethod
            def desensitize(txt, opts):
                seen.append(dict(opts))
                return self._fake_des_res()

        b = _FakeBridge()
        proc = _FakeProc()
        started = []

        def fake_start(path, out_q, **kw):
            started.append(path)
            return proc, ""

        with mock.patch.object(app_detars, "bridge_module", return_value=b), \
                mock.patch.object(app_detars, "start_generation", side_effect=fake_start):
            win = self._make_window(desens_module=FakeDes, persist_state=False)
            win.add_desens_files([md])
            win.show_view("desens")
            win.desens_table.select_row(0)
            with mock.patch.object(win, "_ask_model_assist",
                                   return_value=(True, True, False)):
                win._on_preview_clicked()
            # 勾了模型辅助：开关同步勾上、后台进程已拉起、规则预览照常先出
            self.assertTrue(win.d_model)
            self.assertTrue(win.desens_model_switch.isChecked())
            self.assertEqual(started, [md])
            self.assertTrue(win._model_running())
            self.assertIn("可停止", win.desens_model_status.text())
            self.assertTrue(self._wait(lambda: not win.desensing and len(seen) >= 1))
            self.assertEqual(seen[-1]["model_candidates"], [])
            # 模型跑完：候选并入后预览自动重算一遍
            b.cand = {"auto": [{"kind": "person", "raw": "何某某"}], "review": []}
            proc._running = False
            win._model_q.put(("model_ok", {"auto": 1, "review": 0}))
            win._model_q.put(("model_exit", 0))
            self.assertTrue(self._wait(
                lambda: any(o.get("model_candidates") for o in seen)))
            self.assertEqual(seen[-1]["model_candidates"],
                             [{"kind": "person", "raw": "何某某"}])
            self.assertTrue(win.d_model)
            win._flush_log()
            self.assertIn("模型候选已并入，预览自动刷新", win.log_panel.toPlainText())

    def test_model_prompt_skip_conditions_toggle_autostart_and_never_again(self):
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三。")
        b = _FakeBridge()

        class BadEnvBridge(_FakeBridge):
            def env_status(self):
                return False, "缺模型"

        # 环境不就绪：不弹窗、也不启动
        with mock.patch.object(app_detars, "bridge_module", return_value=BadEnvBridge()), \
                mock.patch.object(app_detars, "start_generation",
                                  side_effect=AssertionError("环境不就绪不该启动")):
            win0 = self._make_window(persist_state=False)
            win0.add_desens_files([md])
            self.assertFalse(win0._should_prompt_model(md))

        proc = _FakeProc()
        started = []

        def fake_start(path, out_q, **kw):
            started.append(path)
            return proc, ""

        with mock.patch.object(app_detars, "bridge_module", return_value=b), \
                mock.patch.object(app_detars, "start_generation", side_effect=fake_start):
            win = self._make_window(persist_state=False)
            win.add_desens_files([md])
            win.show_view("desens")
            win.desens_table.select_row(0)
            # 已有候选：不再询问
            b.cand = {"auto": [{"kind": "person", "raw": "何某某"}], "review": []}
            self.assertFalse(win._should_prompt_model(md))
            # 没候选：右栏直接打开开关 → 自动后台生成
            b.cand = None
            self.assertTrue(win._should_prompt_model(md))
            win.desens_model_switch.setChecked(True)
            self.assertTrue(win.d_model)
            self.assertEqual(started, [md])
            self.assertTrue(win._model_running())
            win._model_proc = None
            proc._running = False
            # 勾「以后不再提示」：写进 gui.json，之后不再弹
            with mock.patch.object(win, "_ask_model_assist",
                                   return_value=(True, False, True)):
                win.desens_model_switch.setChecked(False)
                win._on_preview_clicked()
                self.assertTrue(self._wait(lambda: not win.desensing))
            self.assertEqual(win._model_prompt_mode(), "never")
            self.assertEqual(app_cfg.load_gui_config().get("model_prompt"), "never")
            self.assertFalse(win._should_prompt_model(md))

    def test_desens_run_guarded_while_model_still_generating(self):
        md = os.path.join(self.root, "a.md")
        with open(md, "w", encoding="utf-8") as fh:
            fh.write("原告张三。")

        class FakeDes:
            @staticmethod
            def run_file(path, opts=None, outdir=None):
                return {"total": 1, "mode": "redact", "tag": "标准", "stats": {"姓名": 1},
                        "main": os.path.join(outdir or os.path.dirname(path), "out.md"),
                        "map": "", "leaks": 0, "residual_hard": 0, "suspects": 0, "kept": 0}

        b = _FakeBridge()
        with mock.patch.object(app_detars, "bridge_module", return_value=b):
            win = self._make_window(desens_module=FakeDes, persist_state=False)
            win.add_desens_files([md])
            win.show_view("desens")
            win.desens_table.select_row(0)
            proc = _FakeProc()
            win._model_proc = proc
            win._model_path = md
            win._model_progress = 30
            # 选「否」：等模型跑完，不开始脱敏
            with mock.patch.object(QtWidgets.QMessageBox, "question",
                                   return_value=QtWidgets.QMessageBox.No) as ask:
                win.on_desens_run()
                self.assertEqual(ask.call_count, 1)
                self.assertFalse(win.desensing)
                self.assertEqual(win.d_files[0]["status"], "待脱敏")
            # 选「是」：照常脱敏（不带模型候选）
            with mock.patch.object(QtWidgets.QMessageBox, "question",
                                   return_value=QtWidgets.QMessageBox.Yes):
                win.on_desens_run()
                self.assertTrue(self._wait(lambda: not win.desensing))
                self.assertEqual(win.d_files[0]["status"], "完成")
            # 已有旧候选（重新生成中）：不拦
            win.d_files[0]["status"] = "待脱敏"
            b.cand = {"auto": [{"kind": "person", "raw": "张三"}], "review": []}
            with mock.patch.object(QtWidgets.QMessageBox, "question",
                                   side_effect=AssertionError("已有候选不该拦")) as ask3:
                win.on_desens_run()
                self.assertTrue(self._wait(lambda: not win.desensing))
                self.assertEqual(ask3.call_count, 0)

    # ------------------------------------------------------------ 3. 命令面板搜索
    def test_palette_recent_history_and_async_search(self):
        from ui_qt.widgets import CommandPalette
        md1 = os.path.join(self.root, "甲案.md")
        md2 = os.path.join(self.root, "乙案.md")
        with open(md1, "w", encoding="utf-8") as fh:
            fh.write("原告张三起诉被告，张三重复出现。")
        with open(md2, "w", encoding="utf-8") as fh:
            fh.write("无关内容，只有李四。")
        win = self._make_window(persist_state=False)
        win.add_desens_files([md1, md2])
        win.show_view("desens")
        win.show_view("history")
        base = win._palette_base_items()
        labels = [it["label"] for it in base]
        self.assertIn("脱敏 · 甲案.md", labels)
        self.assertIn("返回 · 信息脱敏", labels)
        self.assertIn("启动引擎", labels)
        self.assertIn("打开日志目录", labels)
        rec = [it for it in base if it["group"] == "最近"]
        self.assertEqual([it["label"] for it in rec], ["脱敏 · 乙案.md", "脱敏 · 甲案.md"])

        dlg = self._track(CommandPalette(win))
        dlg.set_items(base)
        state = win._bind_palette_search(dlg)
        self.assertIn("queue", state)
        # 输入 → 防抖启动 → 后台搜到正文命中
        dlg.input.setText("张三")
        self.assertTrue(state["debounce"].isActive())
        self.assertTrue(self._wait(lambda: any(
            it.get("group") == "正文" for it in dlg.filtered_items()), timeout=3.0))
        hits = [it for it in dlg.filtered_items() if it.get("group") == "正文"]
        self.assertEqual(len(hits), 1)
        self.assertIn("甲案.md", hits[0]["label"])
        self.assertIn("命中 2 处", hits[0]["label"])
        # 新查询覆盖旧结果
        dlg.input.setText("李四")
        self.assertEqual([it for it in dlg.filtered_items() if it.get("group") == "正文"], [])
        # 旧代际结果到达 → 丢弃
        state["debounce"].stop()
        gen_now = state["gen"]
        state["queue"].put((gen_now - 1, "张三", [{
            "label": "旧结果", "path": md1, "name": "甲案.md", "count": 1, "snippet": "旧"}]))
        state["drain"]()
        self.assertFalse(any(it.get("label") == "旧结果" for it in dlg.filtered_items()))
        # 当前代际结果到达 → 展示
        before = len(dlg.filtered_items())
        state["queue"].put((gen_now, "李四", [{
            "label": "新结果", "path": md2, "name": "乙案.md", "count": 1, "snippet": "新"}]))
        state["drain"]()
        self.assertTrue(any(it.get("label") == "新结果" for it in dlg.filtered_items()))
        self.assertGreater(len(dlg.filtered_items()), before)
        # 输入不足 2 字 → 清空动态结果且不启动搜索
        dlg.input.setText("李")
        self.assertFalse(any(it.get("group") == "正文" for it in dlg.filtered_items()))
        self.assertFalse(state["debounce"].isActive())
        state["stop"]()
        self.assertFalse(state["poll"].isActive())

    # ------------------------------------------------------------ 4. 工作现场 / 窗口尺寸
    def test_workbench_state_restore_and_window_size(self):
        md = os.path.join(self.root, "卷宗.md")
        pdf = os.path.join(self.root, "卷宗.pdf")
        for p in (md, pdf):
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("x")
        win = self._make_window()
        win.add_parse_files([pdf])
        win.add_desens_files([md])
        win.files[0]["status"] = "完成"
        win.files[0]["out"] = md
        win.show_view("parse")
        win.resize(1200, 760)
        win._save_state(force=True)
        win._save_window_size()
        self.assertEqual(app_cfg.load_gui_config().get("win_w"), 1200)
        state_path = win._state_path()
        self.assertTrue(os.path.isfile(state_path))
        data = secure_store.read_json(state_path, None)
        self.assertIsInstance(data, dict)
        self.assertEqual(data["view"], "parse")
        self.assertEqual(data["files"][0]["out"], md)
        win.shutdown_now()

        # 新窗恢复：文件仍在、视图回 parse、窗口尺寸恢复
        win2 = self._make_window()
        self.assertEqual(win2._view_key, "parse")
        self.assertEqual(win2.stack.currentIndex(), 1)
        self.assertEqual(len(win2.files), 1)
        self.assertEqual(win2.files[0]["status"], "完成")
        self.assertEqual(len(win2.d_files), 1)
        # 窗口尺寸恢复会按屏幕可用区夹紧（CI 小屏 1024 宽 → 夹到 1040×720）
        from PySide6 import QtGui
        scr = QtGui.QGuiApplication.primaryScreen()
        avail = scr.availableGeometry() if scr is not None else None
        exp_w = min(1200, max(1040, avail.width())) if avail is not None else 1200
        exp_h = min(760, max(660, avail.height())) if avail is not None else 760
        self.assertEqual((win2.width(), win2.height()), (exp_w, exp_h))
        win2._flush_log()
        self.assertIn("已恢复上次工作现场：解析 1 份、脱敏 1 份", win2.log_panel.toPlainText())
        win2.shutdown_now()

        # 文件被删后恢复：丢掉不存在项，半截状态回退
        os.remove(md)
        os.remove(pdf)
        win3 = self._make_window()
        self.assertEqual(win3.files, [])
        self.assertEqual(win3.d_files, [])
        win3.shutdown_now()

        # persist_state=False 不写状态
        os.remove(state_path)
        win4 = self._make_window(persist_state=False)
        win4.add_desens_files([os.path.join(self.root, "x.md")])
        win4._refresh_views()
        win4.shutdown_now()
        self.assertFalse(os.path.isfile(state_path))

    # ------------------------------------------------------------ 5. 引擎 / 日志命令
    def test_engine_actions_and_log_commands(self):
        win = self._make_window(persist_state=False)
        calls = []

        def fake_start(log=None):
            calls.append("start")
            if log:
                log("fake engine starting", "dim")
            return True

        def fake_stop(log=None):
            calls.append("stop")
            return False

        with mock.patch.object(core, "start", side_effect=fake_start), \
                mock.patch.object(core, "stop", side_effect=fake_stop), \
                mock.patch.object(core, "state", return_value={
                    "running": True, "gpu_ready": True, "gpu_name": "Fake GPU", "mem_mb": 1024}):
            # 探测结果要和「启动成功」一致：否则 _engine_tick 起的后台 probe（setUp 里
            # core.state 默认返回 running False）会在下一次轮询把「运行中」覆盖成「已停止」，
            # 断言随 poll 时序时好时坏（CI 上偶发红）。
            win.eng_start_btn.click()
            self.assertTrue(win.busy)
            self.assertTrue(self._wait(lambda: not win.busy))
            win._flush_log()
            self.assertEqual(calls, ["start"])
            self.assertIn("=== 启动引擎 ===", win.log_panel.toPlainText())
            self.assertIn("fake engine starting", win.log_panel.toPlainText())
            self.assertEqual(win.status.left.text(), "已启动引擎")
            self.assertIn("运行中", win.eng_status.text())
            win.eng_stop_btn.click()
            self.assertTrue(self._wait(lambda: not win.busy))
            self.assertEqual(calls, ["start", "stop"])
            self.assertIn("未达成预期", win.status.left.text())
        labels = [c["label"] for c in win._commands()]
        for must in ("启动引擎", "停止引擎", "重启引擎", "打开日志目录",
                     "清空运行日志", "外观主题：浅色（云白 Indigo）",
                     "外观主题：深色（深夜石墨）"):
            self.assertIn(must, labels)
        win._log("一条测试日志", "info")
        win._flush_log()
        win._clear_log()
        self.assertEqual(win.log_panel.toPlainText(), "")
        self.assertIn("已清空", win.status.left.text())


if __name__ == "__main__":
    unittest.main()
