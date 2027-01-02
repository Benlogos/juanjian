# -*- coding: utf-8 -*-
"""应用服务层边界分支（Batch 26 覆盖率）：manual_rules / palette_search /
single_instance / detars_service。全部无头（不启 Qt / Tk），合成数据 + 打桩。"""
from __future__ import annotations

import os
import queue
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import paths
from juanjian_app import detars_service, manual_rules, palette_search, single_instance


class ManualRulesEdgeTests(unittest.TestCase):
    def test_default_path_with_explicit_root(self):
        self.assertEqual(manual_rules.default_path("F:/某根"),
                         os.path.join("F:/某根", "user_keep.txt"))

    def test_load_save_convert_failures(self):
        # 读文件抛错 → 空列表，且必须留痕到 gui 日志（P3-5：清单静默失效会让脱敏漏项）
        with mock.patch.object(manual_rules.secure_store, "read_text",
                               side_effect=RuntimeError("x")), \
                mock.patch("log_files.append_log") as ap:
            self.assertEqual(manual_rules.load_rules("不存在路径"), [])
        ap.assert_called_once()
        self.assertEqual(ap.call_args[0][0], "gui")
        self.assertIn("[手工清单] 读取失败", ap.call_args[0][1])
        # 文件不存在是正常路径 → 不写日志
        with mock.patch("log_files.append_log") as ap2:
            self.assertEqual(manual_rules.load_rules("不存在路径"), [])
        ap2.assert_not_called()
        # 写文件阶段抛错 → False
        with mock.patch.object(manual_rules.os, "makedirs", side_effect=OSError("ro")):
            self.assertFalse(manual_rules.save_rules(
                [{"term": "甲", "action": "keep"}],
                os.path.join("F:/某处", "user_keep.txt")))
        with tempfile.TemporaryDirectory() as tmp:
            # 文件不存在视为成功
            self.assertTrue(manual_rules.convert_storage(True, os.path.join(tmp, "缺席.txt")))
            p = os.path.join(tmp, "user_keep.txt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("甲 | keep\n")
            # 读回 None → 视为无需转换
            with mock.patch.object(manual_rules.secure_store, "read_text", return_value=None):
                self.assertTrue(manual_rules.convert_storage(True, p))
            # 读/解密抛错 → False
            with mock.patch.object(manual_rules.secure_store, "read_text",
                                   side_effect=RuntimeError("bad")):
                self.assertFalse(manual_rules.convert_storage(False, p))

    def test_upsert_rule_and_rule_for_edges(self):
        items = [{"term": "甲", "action": "keep"}]
        # 空词：原样规范化返回（补齐 repl 字段）
        self.assertEqual(manual_rules.upsert_rule(items, "  ", "keep"),
                         [{"term": "甲", "action": "keep", "repl": ""}])
        # 非法动作回落 keep；repl 被清空
        got = manual_rules.upsert_rule(items, "乙", "奇怪动作", repl="某字")
        self.assertEqual(got[-1], {"term": "乙", "action": "keep", "repl": ""})
        # as 无替换词 → mask
        got2 = manual_rules.upsert_rule(got, "丙", "as", repl="  ")
        self.assertEqual(got2[-1], {"term": "丙", "action": "mask", "repl": ""})
        # 空词查询 → None
        self.assertIsNone(manual_rules.rule_for(items, "   "))

    def test_extract_entity_rows_import_failure_and_empty_raw(self):
        with mock.patch.dict(sys.modules, {"desensitize_core": None}):
            self.assertEqual(manual_rules.extract_entity_rows("正文"), [])
        fake = SimpleNamespace(extract_entities=lambda *a, **k: [
            SimpleNamespace(raw="", kind="person"),
            SimpleNamespace(raw="张三", kind="person"),
            SimpleNamespace(raw="甲", kind="custom"),
            SimpleNamespace(raw="乙", kind="org"),
            SimpleNamespace(raw="丙", kind="addr"),
        ])
        rows = manual_rules.extract_entity_rows("正文", desens_module=fake)
        # 空 raw 跳过；排序：人员 → 单位/机构 → 自定义 → 地址
        self.assertEqual([r["raw"] for r in rows], ["张三", "乙", "甲", "丙"])
        self.assertTrue(all(r["count"] == 1 for r in rows))
        self.assertEqual([r["kind"] for r in rows], ["person", "org", "custom", "addr"])


class PaletteSearchEdgeTests(unittest.TestCase):
    def test_load_search_text_missing_dir_and_cache_clear(self):
        self.assertIsNone(palette_search.load_search_text(
            os.path.join(tempfile.gettempdir(), "缺失-%d.md" % os.getpid()), {}))
        with tempfile.TemporaryDirectory() as tmp:
            # 目录：stat 成功但 open 抛 OSError → None
            self.assertIsNone(palette_search.load_search_text(tmp, {}))
            p = os.path.join(tmp, "甲.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("第一份正文")
            cache = {i: "x" for i in range(palette_search.MAX_CACHE_ENTRIES)}
            text = palette_search.load_search_text(p, cache)
            self.assertEqual(text, "第一份正文")
            # 缓存满 → 清空后只留这一条
            self.assertEqual(len(cache), 1)
            # 第二次命中缓存
            self.assertEqual(palette_search.load_search_text(p, cache), "第一份正文")

    def test_search_text_limit_and_worker_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths_ = []
            for name in ("一.md", "二.md", "三.md"):
                p = os.path.join(tmp, name)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("关键词 在这里出现，关键词 出现两次")
                paths_.append(p)
            hits = palette_search.search_text("关键词", paths_, {}, limit=2)
            self.assertEqual(len(hits), 2)
            self.assertEqual(hits[0]["count"], 2)
            self.assertIn("命中 2 处", hits[0]["label"])
            # 单字符查询 → 空
            self.assertEqual(palette_search.search_text("关", paths_, {}), [])
        q = queue.Queue()
        with mock.patch.object(palette_search, "search_text",
                               side_effect=RuntimeError("炸")), \
                mock.patch("log_files.append_log") as ap:
            palette_search.search_worker("关键词", ["a.md"], {}, 7, q)
        # P3-5：异常不再伪装成「无命中」，回传一条 error 项让命令面板显式显示
        gen, query, hits = q.get_nowait()
        self.assertEqual((gen, query), (7, "关键词"))
        self.assertEqual(len(hits), 1)
        self.assertIn("error", hits[0])
        self.assertIn("RuntimeError: 炸", hits[0]["error"])
        ap.assert_called_once()
        self.assertIn("[正文检索]", ap.call_args[0][1])


class SingleInstanceEdgeTests(unittest.TestCase):
    def tearDown(self):
        single_instance.release()

    def test_non_nt_always_true(self):
        with mock.patch.object(single_instance.os, "name", "posix"):
            self.assertTrue(single_instance.acquire("Local\\JuanJian-Test-X"))

    def test_mutex_failure_paths(self):
        # CreateMutexW 返回 NULL → 放行 True
        k32 = mock.Mock()
        k32.CreateMutexW.return_value = 0
        with mock.patch("ctypes.WinDLL", return_value=k32), \
                mock.patch("ctypes.get_last_error", return_value=0):
            self.assertTrue(single_instance.acquire("Local\\JuanJian-Test-X"))
        # ERROR_ALREADY_EXISTS 且 CloseHandle 抛错 → False（吞掉异常）
        k32 = mock.Mock()
        k32.CreateMutexW.return_value = 123
        k32.CloseHandle.side_effect = RuntimeError("close")
        with mock.patch("ctypes.WinDLL", return_value=k32), \
                mock.patch("ctypes.get_last_error", return_value=183):
            self.assertFalse(single_instance.acquire("Local\\JuanJian-Test-X"))
        # WinDLL 加载失败 → 放行
        with mock.patch("ctypes.WinDLL", side_effect=OSError("no kernel32")):
            self.assertTrue(single_instance.acquire("Local\\JuanJian-Test-X"))

    def test_handle_and_release_close_failure(self):
        single_instance._HANDLE = 4321
        self.assertEqual(single_instance.handle(), 4321)
        fake_windll = SimpleNamespace(kernel32=SimpleNamespace(
            CloseHandle=mock.Mock(side_effect=OSError("x"))))
        with mock.patch("ctypes.windll", fake_windll):
            single_instance.release()
        self.assertIsNone(single_instance.handle())


class DetarsServiceEdgeTests(unittest.TestCase):
    def test_bridge_module_import_failure(self):
        with mock.patch.dict(sys.modules, {"detars_bridge": None}):
            self.assertIsNone(detars_service.bridge_module())

    def test_candidate_info_edge_paths(self):
        # 桥接不可用
        with mock.patch.object(detars_service, "bridge_module", return_value=None):
            info = detars_service.candidate_info("a.md")
        self.assertFalse(info["has_bridge"])
        self.assertIn("未加载", info["env_msg"])
        # 空 md 路径：env 正常直接返回，不查候选
        b = mock.Mock()
        b.env_status.return_value = (True, "ok")
        b.candidate_path.return_value = ""
        b.load_for.return_value = None
        info2 = detars_service.candidate_info("", bridge_obj=b)
        self.assertEqual(info2["env_msg"], "ok")
        self.assertFalse(info2["has_candidates"])
        b.candidate_path.assert_not_called()
        # candidate_path / load_for 抛错 → 走降级
        b2 = mock.Mock()
        b2.env_status.return_value = (True, "ok")
        b2.candidate_path.side_effect = RuntimeError("path")
        b2.load_for.side_effect = RuntimeError("load")
        with mock.patch.object(detars_service.os.path, "isfile", return_value=False):
            info3 = detars_service.candidate_info("a.md", bridge_obj=b2)
        self.assertEqual(info3["candidate_path"], "")
        self.assertFalse(info3["has_candidates"])
        # 有候选但 auto_only 抛错 → auto_n=0，review 计数照常
        b3 = mock.Mock()
        b3.env_status.return_value = (True, "ok")
        b3.candidate_path.return_value = "c.json"
        b3.load_for.return_value = {"review": [{"x": 1}, {"x": 2}]}
        b3.auto_only.side_effect = RuntimeError("auto")
        info4 = detars_service.candidate_info("a.md", bridge_obj=b3)
        self.assertTrue(info4["has_candidates"])
        self.assertEqual(info4["auto_n"], 0)
        self.assertEqual(info4["review_n"], 2)
        self.assertEqual(info4["pct"], 100)
        # 进度断点损坏 → progress_pct 归 0
        with tempfile.TemporaryDirectory() as tmp:
            part = os.path.join(tmp, "c.json.progress")
            with open(part, "w", encoding="utf-8") as fh:
                fh.write("{坏 json")
            b4 = mock.Mock()
            b4.env_status.return_value = (True, "ok")
            b4.candidate_path.return_value = os.path.join(tmp, "c.json")
            b4.load_for.return_value = None
            info5 = detars_service.candidate_info("a.md", bridge_obj=b4)
            self.assertEqual(info5["progress_pct"], 0)

    def test_model_candidates_edges(self):
        with mock.patch.object(detars_service, "bridge_module", return_value=None):
            self.assertEqual(detars_service.model_candidates("a.md"), [])
        self.assertEqual(detars_service.model_candidates("", bridge_obj=mock.Mock()), [])
        b = mock.Mock()
        b.load_for.side_effect = RuntimeError("坏")
        self.assertEqual(detars_service.model_candidates("a.md", bridge_obj=b), [])
        b2 = mock.Mock()
        b2.load_for.return_value = {"auto": ["甲"]}
        b2.auto_only.return_value = ["甲"]
        self.assertEqual(detars_service.model_candidates("a.md", bridge_obj=b2), ["甲"])

    def test_build_generate_command_edges(self):
        with mock.patch.object(detars_service, "bridge_module", return_value=None):
            self.assertEqual(
                detars_service.build_generate_command("a.md"),
                ([], "模型桥接模块未加载（detars_bridge.py 缺失）"))
        # env 未就绪（带原因 / 空原因）
        b = mock.Mock()
        b.env_status.return_value = (False, "GPU 不可用")
        self.assertEqual(detars_service.build_generate_command("a.md", bridge_obj=b),
                         ([], "GPU 不可用"))
        b_blank = mock.Mock()
        b_blank.env_status.return_value = (False, "")
        self.assertEqual(detars_service.build_generate_command("a.md", bridge_obj=b_blank),
                         ([], "模型运行环境未就绪"))
        # runtime_python 抛错 / 返回空 → 没找到环境
        b2 = mock.Mock()
        b2.env_status.return_value = (True, "ok")
        b2.runtime_python.side_effect = RuntimeError("no py")
        cmds, err = detars_service.build_generate_command("a.md", bridge_obj=b2)
        self.assertEqual(cmds, [])
        self.assertIn("没找到模型运行环境", err)
        b3 = mock.Mock()
        b3.env_status.return_value = (True, "ok")
        b3.runtime_python.return_value = ""
        cmds, err = detars_service.build_generate_command("a.md", bridge_obj=b3)
        self.assertIn("没找到模型运行环境", err)
        # md 不存在
        b4 = mock.Mock()
        b4.env_status.return_value = (True, "ok")
        b4.runtime_python.return_value = "py.exe"
        cmds, err = detars_service.build_generate_command("不存在文件.md", bridge_obj=b4)
        self.assertEqual((cmds, err), ([], "先在列表里选中一个 md 文件，再生成模型候选"))
        with tempfile.TemporaryDirectory() as tmp:
            md = os.path.join(tmp, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("正文")
            # candidate_path 抛错 → 可读原因
            b5 = mock.Mock()
            b5.env_status.return_value = (True, "ok")
            b5.runtime_python.return_value = "py.exe"
            b5.candidate_path.side_effect = ValueError("路径非法")
            cmds, err = detars_service.build_generate_command(md, bridge_obj=b5)
            self.assertEqual(cmds, [])
            self.assertIn("无法确定候选文件路径", err)
            # 缺 CLI 脚本
            b6 = mock.Mock()
            b6.env_status.return_value = (True, "ok")
            b6.runtime_python.return_value = "py.exe"
            b6.candidate_path.return_value = os.path.join(tmp, "c.json")
            with mock.patch.object(paths, "root_dir", return_value=tmp):
                cmds, err = detars_service.build_generate_command(md, bridge_obj=b6)
            self.assertEqual(cmds, [])
            self.assertIn("缺少模型订阅脚本", err)
            # 正常路径；有 .progress 断点 → 追加 --resume
            cli = os.path.join(tmp, "detars_cli.py")
            with open(cli, "w", encoding="utf-8") as fh:
                fh.write("# cli")
            with mock.patch.object(paths, "root_dir", return_value=tmp):
                cmd, err = detars_service.build_generate_command(md, bridge_obj=b6)
            self.assertEqual(err, "")
            self.assertEqual(cmd[:4], ["py.exe", "-u", cli, md])
            self.assertNotIn("--resume", cmd)
            with open(os.path.join(tmp, "c.json.progress"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            with mock.patch.object(paths, "root_dir", return_value=tmp):
                cmd2, err2 = detars_service.build_generate_command(md, bridge_obj=b6)
            self.assertEqual(err2, "")
            self.assertIn("--resume", cmd2)

    def test_parse_event_line_edges(self):
        self.assertEqual(detars_service.parse_event_line('{"t":'), ("log", '{"t":'))
        self.assertEqual(detars_service.parse_event_line("[1, 2]"), ("log", "[1, 2]"))
        self.assertEqual(detars_service.parse_event_line('{"t": "未知"}'),
                         ("log", '{"t": "未知"}'))
        self.assertEqual(detars_service.parse_event_line('{"t": "log", "msg": "行"}'),
                         ("log", "行"))
        self.assertEqual(detars_service.parse_event_line('{"t": "err"}'),
                         ("err", "模型生成失败"))
        self.assertEqual(detars_service.parse_event_line('{"t": "p", "pct": 5}'),
                         ("progress", {"t": "p", "pct": 5}))
        self.assertEqual(detars_service.parse_event_line('{"t": "ok"}'), ("ok", {"t": "ok"}))
        self.assertEqual(detars_service.parse_event_line(""), ("log", ""))
        self.assertEqual(detars_service.parse_event_line("普通输出"), ("log", "普通输出"))

    def test_start_generation_popen_failure_and_reader(self):
        b = mock.Mock()
        b.env_status.return_value = (True, "ok")
        b.runtime_python.return_value = "py.exe"
        with tempfile.TemporaryDirectory() as tmp:
            md = os.path.join(tmp, "a.md")
            with open(md, "w", encoding="utf-8") as fh:
                fh.write("x")
            cli = os.path.join(tmp, "detars_cli.py")
            with open(cli, "w", encoding="utf-8") as fh:
                fh.write("#")
            b.candidate_path.return_value = os.path.join(tmp, "c.json")
            # Popen 抛错 → (None, 可读错误)
            q = queue.Queue()
            with mock.patch.object(paths, "root_dir", return_value=tmp):
                proc, err = detars_service.start_generation(
                    md, q, bridge_obj=b, popen=mock.Mock(side_effect=OSError("无权限")))
            self.assertIsNone(proc)
            self.assertIn("启动模型进程失败", err)

            class _SyncThread:
                def __init__(self, target=None, daemon=None, **kw):
                    self._t = target

                def start(self):
                    self._t()

            lines = iter(['{"t":"p","pct":1}\n', '{"t":"log","msg":"日志"}\n',
                          '{"t":"ok"}\n', '{"t":"err","msg":"失败"}\n', '\n', "裸行\n"])

            class _FakeOut:
                def __iter__(self):
                    return self

                def __next__(self):
                    return next(lines)

            class _FakeProc:
                stdout = _FakeOut()

                def wait(self):
                    return 0

            with mock.patch.object(paths, "root_dir", return_value=tmp), \
                    mock.patch.object(detars_service.threading, "Thread", _SyncThread):
                proc, err = detars_service.start_generation(
                    md, q, bridge_obj=b, popen=mock.Mock(return_value=_FakeProc()))
            self.assertEqual(err, "")
            self.assertIsNotNone(proc)
            evs = []
            while not q.empty():
                evs.append(q.get_nowait())
            self.assertEqual([e[0] for e in evs],
                             ["model_progress", "model_line", "model_ok",
                              "model_err", "model_line", "model_exit"])
            self.assertEqual(evs[4], ("model_line", "裸行"))
            self.assertEqual(evs[-1], ("model_exit", 0))

            # 读流出错 + wait 抛错 → model_line 报错 + model_exit -1
            class _BadOut:
                def __iter__(self):
                    return self

                def __next__(self):
                    raise RuntimeError("流坏")

            class _BadProc:
                stdout = _BadOut()

                def wait(self):
                    raise RuntimeError("wait 坏")

            with mock.patch.object(paths, "root_dir", return_value=tmp), \
                    mock.patch.object(detars_service.threading, "Thread", _SyncThread):
                proc2, err2 = detars_service.start_generation(
                    md, q, bridge_obj=b, popen=mock.Mock(return_value=_BadProc()))
            self.assertEqual(err2, "")
            self.assertIsNotNone(proc2)
            evs2 = []
            while not q.empty():
                evs2.append(q.get_nowait())
            self.assertEqual(evs2[0][0], "model_line")
            self.assertIn("读取进程输出失败", evs2[0][1])
            self.assertEqual(evs2[-1], ("model_exit", -1))

    def test_stop_process_edges(self):
        self.assertFalse(detars_service.stop_process(None))
        p = mock.Mock()
        p.poll.return_value = 0
        self.assertFalse(detars_service.stop_process(p))
        p2 = mock.Mock()
        p2.poll.return_value = None
        self.assertTrue(detars_service.stop_process(p2))
        p2.terminate.assert_called_once()
        p3 = mock.Mock()
        p3.poll.return_value = None
        p3.terminate.side_effect = RuntimeError("no")
        self.assertFalse(detars_service.stop_process(p3))


if __name__ == "__main__":
    unittest.main()
