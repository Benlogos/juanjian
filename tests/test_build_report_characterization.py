# -*- coding: utf-8 -*-
"""build_report 特征测试（P2 拆函数前锁行为）。

把 10 个代表性 Result 的脱敏说明全文（含冻结时间 2026-12-31 18:00）序列化为快照：
脱敏/标注/自定义/仅主体模式、阻断与范围缺口各分支、残留自检各分支、点名保留/疑似、
代号对照（含 fixed 条目提示）、逐页明细（>6 个代号省略号 / 标注模式只报数量）。
拆函数只允许行为逐字等价；若有意改说明文案，须同步更新快照并在报告里说明。
"""
import datetime
import json
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desens_report
import desensitize_core as core


class _FixedDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 31, 18, 0, 0)


class _FixedDatetimeModule:
    datetime = _FixedDatetime


def _entity(raw, kind="person", role="", alias="", fixed=""):
    ent = core.Entity(raw, role=role, kind=kind)
    ent.alias = alias
    ent.fixed = fixed
    return ent


def _result(**kw):
    res = core.Result()
    res.mode = "redact"
    res.text = "正文"
    res.stats = {}
    res.hits = []
    res.entities = []
    res.originals = []
    res.leaks = []
    res.residual_hard = []
    res.residual_off = []
    res.suspects = []
    res.kept = []
    res.checked = True
    res.leak_rate = 0.0
    res.level = "soft"
    res.disabled = []
    for key, value in kw.items():
        setattr(res, key, value)
    return res


def _scenarios():
    out = {}
    # a) 红敏模式全绿：自检通过口径 + 代号对照（含 fixed 条目提示）+ 逐页明细（>6 代号省略号）
    out["a_clean_redact"] = _result(
        stats={"人名": 3, "手机号": 2, "单位": 1},
        originals=[("手机号", "13800138000"), ("手机号", "13800138000"), ("人名", "张三")],
        hits=[
            {"page": 1, "type": "人名", "code": "甲"},
            {"page": 1, "type": "人名", "code": "乙"},
            {"page": 1, "type": "人名", "code": "丙"},
            {"page": 1, "type": "人名", "code": "丁"},
            {"page": 1, "type": "人名", "code": "戊"},
            {"page": 1, "type": "人名", "code": "己"},
            {"page": 1, "type": "人名", "code": "庚"},
            {"page": 1, "type": "人名", "code": "辛"},
            {"page": 1, "type": "人名", "code": "甲"},
            {"page": 1, "type": "手机号", "code": "T1"},
            {"page": 2, "type": "单位", "code": "U1"},
            {"page": 2, "type": "手机号", "code": "T2"},
            {"page": 2, "type": "手机号", "code": "T1"},
        ],
        entities=[
            _entity("张三", "person", "原告", alias="甲"),
            _entity("李四", "person", "", alias="乙"),
            _entity("某某公司", "org", "被告", alias="U1"),
            _entity("某某地址", "addr", "", alias="A1"),
            _entity("某银行", "org", "第三人", alias="T2"),
            _entity("某号码", "custom", "", alias="T1"),
            _entity("定制词", "person", "证人", fixed="某甲"),
            _entity("无代号", "person", "证人"),
        ],
    )

    # b) 自定义清单模式（范围缺口）+ 自检通过分支
    out["b_manual_scope_clean"] = _result(
        mode="manual",
        stats={"手机号": 1},
        hits=[{"page": 1, "type": "手机号", "code": "T1"}],
        entities=[_entity("某号码", "custom", "", alias="T1")],
    )

    # c) 轻度档 + 手动关规则：两条范围缺口用「；」连接
    out["c_hard_level_disabled_scope"] = _result(
        level="hard", disabled=["rule_a", "rule_b"],
        stats={"人名": 1},
        hits=[{"page": 1, "type": "人名", "code": "甲"}],
        entities=[_entity("张三", "person", "原告", alias="甲")],
    )

    # d) 仅主体模式范围缺口
    out["d_entity_scope"] = _result(
        mode="entity",
        stats={"人名": 2},
        hits=[{"page": 1, "type": "人名", "code": "甲"}],
        entities=[_entity("张三", "person", "原告", alias="甲")],
    )

    # e) 标注模式：标注说明 + 标注方式 + 逐页只报数量 + 疑似未标注 + 点名保留
    out["e_mark_mode"] = _result(
        mode="mark",
        stats={"人名": 2, "手机号": 1},
        hits=[
            {"page": 1, "type": "人名", "code": "张三"},
            {"page": 1, "type": "人名", "code": "李四"},
            {"page": 1, "type": "手机号", "code": "13800138000"},
        ],
        entities=[_entity("张三", "person", "原告", alias="甲")],
        kept=["某某保留公司"],
        suspects=[{"text": "疑似号码 138", "count": 2, "why": "看起来像手机号"}],
    )

    # f) 未执行自检
    out["f_unchecked"] = _result(checked=False, stats={"人名": 1})

    # g) 泄漏 + 启用规则残留（else 分支：泄漏率 + 两类明细）
    out["g_leaks_and_residual_hard"] = _result(
        leak_rate=0.1234,
        leaks=[("手机号", "13800138000"), ("手机号", "13900139000"),
               ("身份证号", "110101199001011234")],
        residual_hard=[("手机号", "13900139000"), ("银行卡号", "6222020000000000000")],
        stats={"手机号": 2},
        hits=[{"page": 1, "type": "手机号", "code": "T1"}],
    )

    # h) 通过 + 当前档位/开关不处理的 residual_off 汇总（按数量降序）
    out["h_residual_off_only"] = _result(
        residual_off=[("车牌号", "粤B12345"), ("手机号", "13800138000"),
                      ("手机号", "13900139000")],
        stats={"车牌号": 1},
    )

    # i) 点名保留 + 疑似未脱敏两节（阻断文案含两类）
    out["i_kept_and_suspects"] = _result(
        kept=["某某保留公司", "某某银行"],
        suspects=[{"text": "疑似号码", "count": 1, "why": "测试原因"},
                  {"text": "疑似证件", "count": 3, "why": "另一原因"}],
        stats={"人名": 1},
        hits=[{"page": 1, "type": "人名", "code": "甲"}],
        entities=[_entity("张三", "person", "原告", alias="甲")],
    )

    # j) 自定义模式 + 泄漏：core_blocked 优先于范围缺口横幅；统计自定义说明保留
    out["j_manual_with_leaks"] = _result(
        mode="manual", leak_rate=0.5,
        leaks=[("手机号", "13800138000")],
        stats={"手机号": 1},
    )
    return out


def run_scenarios():
    out = {}
    with patch.object(desens_report, "datetime", _FixedDatetimeModule):
        for name, res in _scenarios().items():
            out[name] = core.build_report(res)
    return out


_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "build_report_snapshot.json")


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


class BuildReportCharacterizationTests(unittest.TestCase):
    def test_build_report_snapshot_locked(self):
        got = run_scenarios()
        expected = _expected()
        self.assertEqual(sorted(got), sorted(expected))
        for name in sorted(expected):
            self.assertEqual(got[name], expected[name], name)

    def test_map_rows_argument_does_not_change_output(self):
        with patch.object(desens_report, "datetime", _FixedDatetimeModule):
            a = core.build_report(_scenarios()["a_clean_redact"])
            b = core.build_report(_scenarios()["a_clean_redact"], map_rows=[{"x": 1}])
        self.assertEqual(a, b)


if __name__ == "__main__":
    print(json.dumps(run_scenarios(), ensure_ascii=False, indent=1, sort_keys=True))
