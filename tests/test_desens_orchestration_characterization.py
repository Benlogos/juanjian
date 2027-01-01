# -*- coding: utf-8 -*-
"""desensitize 特征测试（P2 拆函数前锁行为）。

用一份合成语料 + 12 组 opts / 扩展点，把 `desensitize` 的完整 Result 序列化为快照：
正文、mode/level、stats、hits、spans、originals/leaks/residual_hard/residual_off、
suspects、kept、checked/leak_rate、disabled、source/safe_source、entities 摘要；
钩子场景另记调用轨迹。覆盖：默认标准档 / 轻度 / 最严、仅主体、仅标注、纯自定义、
手工清单（mask/as/hide/keep 混合）、老接口 extra_terms+keep、裁判机构+机关开关、
关规则、extract/assign/resolve 原生扩展点、空文本 + opts=None。

拆函数只允许行为逐字等价；若有意改脱敏行为，须同步更新
`tests/fixtures/desensitize_snapshot.json` 并在报告里说明。
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desensitize_core as core

_SNAPSHOT_PATH = os.path.join(ROOT, "tests", "fixtures", "desensitize_snapshot.json")

SOURCE_NAME = "张某某与广州例一科技有限公司纠纷材料.md"

TEXT_MAIN = (
    "原告：张某某，男，1980年1月1日出生，公民身份号码 110101199001011234，"
    "住广州市天河区体育西路1号，联系电话 13800138000。\n"
    "被告：广州例一科技有限公司，住所地广州市天河区体育西路1号。\n"
    "委托诉讼代理人：李某某，广州例甲律师事务所律师。\n"
    "案号：（2024）粤01民初123号，审理法院：广州市天河区人民法院。\n"
    "广州市市场监督管理局作出行政处罚决定。\n"
    "涉案银行卡号 6222021234567890123，邮箱 test@example.com，"
    "车牌号 粤B12345，邮编 510000。\n"
)


def _snap(res):
    return {
        "text": res.text,
        "mode": res.mode,
        "level": res.level,
        "stats": res.stats,
        "hits": res.hits,
        "spans": [list(sp) for sp in res.spans],
        "originals": [list(x) for x in res.originals],
        "leaks": [list(x) for x in res.leaks],
        "residual_hard": [list(x) for x in res.residual_hard],
        "residual_off": [list(x) for x in res.residual_off],
        "suspects": res.suspects,
        "kept": res.kept,
        "checked": res.checked,
        "leak_rate": res.leak_rate,
        "disabled": res.disabled,
        "source": res.source,
        "safe_source": res.safe_source,
        "entities": [[e.raw, e.kind, e.role, e.page, e.alias, sorted(e.aliases), e.fixed]
                     for e in res.entities],
    }


def _main(opts):
    return lambda: (core.desensitize(TEXT_MAIN, opts), None)


def _hook_scenario():
    calls = []

    def extract(text, **kwargs):
        calls.append(["extract", kwargs.get("mask_judicial"), kwargs.get("mask_gov"),
                      len(kwargs.get("manual") or []),
                      len(kwargs.get("model_candidates") or [])])
        return [core.Entity("张某某", role="原告", kind="person")]

    def assign(entities):
        calls.append(["assign", len(entities)])
        for ent in entities:
            ent.alias = "姓名01"
        return entities

    def resolve(spans):
        out = core._resolve_spans(spans)
        calls.append(["resolve", len(out)])
        return out

    res = core.desensitize("张某某到庭。张某某提交材料。", {"source": "张某某案.md"},
                           extract=extract, assign=assign, resolve=resolve)
    return res, calls


def _scenarios():
    return {
        "default_soft_redact": _main({"source": SOURCE_NAME}),
        "level_hard": _main({"level": "hard"}),
        "level_keep": _main({"level": "keep"}),
        "entity_mode": _main({"mode": "entity"}),
        "mark_mode": _main({"mode": "mark"}),
        "manual_mode": _main({"mode": "manual", "manual": [
            {"term": "例一科技", "action": "mask"},
            {"term": "广州例甲律师事务所", "action": "as", "repl": "某律所"},
            {"term": "粤B12345", "action": "hide"},
            {"term": "张某某", "action": "keep"},
        ]}),
        "manual_redact_mixed_actions": _main({"manual": [
            {"term": "例一科技", "action": "mask"},
            {"term": "李某某", "action": "keep"},
            {"term": "13800138000", "action": "as", "repl": "某号码"},
        ]}),
        "old_api_extra_terms_keep": _main({"extra_terms": ["体育西路"],
                                            "keep": ["张某某"]}),
        "mask_judicial_and_gov": _main({"mask_judicial": True, "mask_gov": True}),
        "disable_phone_rule": _main({"enable": {"phone": False}}),
        "hooks_extract_assign_resolve": _hook_scenario,
        "empty_text_none_opts": lambda: (core.desensitize("", None), None),
    }


def run_scenarios():
    out = {}
    for name, build in _scenarios().items():
        res, extra = build()
        snap = _snap(res)
        if extra is not None:
            snap["extra"] = extra
        out[name] = json.loads(json.dumps(snap, ensure_ascii=False, sort_keys=True))
    return out


def _expected():
    with open(_SNAPSHOT_PATH, encoding="utf-8") as handle:
        return json.load(handle)


class DesensitizeCharacterizationTests(unittest.TestCase):
    def test_desensitize_snapshot_locked(self):
        got = run_scenarios()
        expected = _expected()
        self.assertEqual(sorted(got), sorted(expected))
        for name in sorted(expected):
            self.assertEqual(got[name], expected[name], name)


if __name__ == "__main__":
    print(json.dumps(run_scenarios(), ensure_ascii=False, indent=1, sort_keys=True))
