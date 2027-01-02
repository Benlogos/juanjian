# -*- coding: utf-8 -*-
"""多案件身份级评测：分裂率 / 误并率 / 跨文件代号一致率 / 增量复核稳定率。

定位：给案件级实体归并（entity_resolution + CaseEngine）一把可重复的尺子。
仓库内只放**合成**多文书案件（不含真实卷宗），后续可用 --cases 传入同格式 JSON 评测真实标注集。

指标口径：
- 分裂率 split_rate：真值里同一个主体有多个写法时，落到超过 1 个代号的占比（越低越好）。
- 误并率 false_merge_rate：真值里不同主体被分到同一代号的占比（越低越好；安全上更重）。
- 跨文件代号一致率 cross_file_consistency：在 ≥2 份文书中出现的主体，各文书里代号完全一致的占比（越高越好）。
- 增量复核稳定率：
  * incremental_stability：逐份增量加入文书时，前后都出现的主体代号保持不变的占比；
  * decision_stability：按真值逐条处理复核候选（同主体 merge / 不同主体 separate）时，
    与本次决定无关的主体代号保持不变的占比。
- 覆盖率：真值写法中有多少能被抽取/归并链路看到（coverage）。

用法：
    env\\Scripts\\python.exe tools\\eval_identity.py [--cases cases.json] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from case_adapter import CaseDocument, CaseEngine  # noqa: E402


def _doc_text(doc):
    """取文书正文：优先内联 text；否则从本机 path 读取（真实标注集只引用本地路径，不入库）。"""
    if doc.get("text") is not None:
        return doc["text"]
    path = doc.get("path") or ""
    if not path:
        raise ValueError("文档缺少 text/path: %r" % (doc.get("id"),))
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _case_documents(case):
    return [CaseDocument(d["id"], _doc_text(d), {"level": "soft"}) for d in case["docs"]]


def _code_maps(prepared):
    """返回 (form -> code, doc_id -> {form -> code})。"""
    form_code = {}
    doc_map = {}
    for doc_id, entities in prepared.doc_entities.items():
        local = {}
        for ent in entities:
            code = getattr(ent, "alias", "") or ""
            if not code:
                group = getattr(ent, "p0_group", None)
                code = getattr(group, "code", "") or ""
            if not code:
                continue
            forms = {getattr(ent, "raw", "")}
            forms |= set(getattr(ent, "aliases", set()) or set())
            for form in forms:
                if form:
                    form_code[form] = code
                    local[form] = code
        doc_map[doc_id] = local
    return form_code, doc_map


def _subject_codes(form_code, truth, docs=None):
    """真值主体 -> 代号集合（只计映射到的写法）；docs 给定时按该文书子集过滤。"""
    out = {}
    for sid, variants in truth.items():
        if docs is not None:
            variants = [v for v in variants if v in docs]
        codes = {form_code[v] for v in variants if v in form_code}
        if codes:
            out[sid] = codes
    return out


def _subject_truth_sid(truth, raw):
    for sid, variants in truth.items():
        if raw in variants:
            return sid
    return ""


def _metrics_from_prepared(case, prepared):
    truth = case["truth"]
    docs = [d["id"] for d in case["docs"]]
    form_code, doc_map = _code_maps(prepared)
    present = _subject_codes(form_code, truth)

    split_subjects = [sid for sid, codes in present.items() if len(codes) > 1]
    evaluated_subjects = len(present)
    split_rate = len(split_subjects) / evaluated_subjects if evaluated_subjects else 0.0

    sids = sorted(present)
    pairs = merged_pairs = 0
    for i in range(len(sids)):
        for j in range(i + 1, len(sids)):
            pairs += 1
            if present[sids[i]] & present[sids[j]]:
                merged_pairs += 1
    false_merge_rate = merged_pairs / pairs if pairs else 0.0

    multi_doc = consistent = 0
    for _sid, variants in truth.items():
        doc_codes = []
        for doc_id in docs:
            local = doc_map.get(doc_id) or {}
            codes = {local[v] for v in variants if v in local}
            if codes:
                doc_codes.append(codes)
        if len(doc_codes) >= 2:
            multi_doc += 1
            if all(len(c) == 1 for c in doc_codes) and len(set().union(*doc_codes)) == 1:
                consistent += 1
    cross_file_consistency = consistent / multi_doc if multi_doc else 0.0

    truth_variants = [v for variants in truth.values() for v in variants]
    covered = sum(1 for v in truth_variants if v in form_code)
    coverage = covered / len(truth_variants) if truth_variants else 0.0

    return {
        "subjects_evaluated": evaluated_subjects,
        "split_subjects": split_subjects,
        "split_count": len(split_subjects),
        "split_rate": round(split_rate, 4),
        "false_merge_pairs": merged_pairs,
        "pairs_compared": pairs,
        "false_merge_rate": round(false_merge_rate, 4),
        "multi_doc_subjects": multi_doc,
        "consistent_subjects": consistent,
        "cross_file_consistency": round(cross_file_consistency, 4),
        "variants_total": len(truth_variants),
        "variants_covered": covered,
        "coverage": round(coverage, 4),
    }


def _incremental_stability(case):
    """逐份增量加入文书：前后都出现的主体，代号保持不变的比例。"""
    truth = case["truth"]
    docs = case["docs"]
    total = same = 0
    prev = None
    engine = CaseEngine(None)      # 复用抽取缓存，避免大卷宗前缀重复抽取
    for k in range(1, len(docs) + 1):
        sub_docs = _case_documents({"docs": docs[:k]})
        prep = engine.prepare(sub_docs)
        fc, _ = _code_maps(prep)
        cur = {sid: next(iter(codes)) for sid, codes in _subject_codes(fc, truth).items()
               if len(codes) == 1}
        if prev is not None:
            for sid in set(prev) & set(cur):
                total += 1
                if prev[sid] == cur[sid]:
                    same += 1
        prev = cur
    return (same / total if total else 1.0), total, same


def _decision_stability(case, max_decisions=12):
    """按真值逐条复核候选（同主体合并 / 不同主体分开），观察无关主体代号是否稳定。

    真实大卷宗复核候选可能上百条，默认只模拟前 12 条可判定候选（按候选顺序），
    控制评测耗时；合成小样通常全部覆盖。
    """
    truth = case["truth"]
    docs = _case_documents(case)
    engine = CaseEngine(None)
    prepared = engine.prepare(docs)
    candidates = list(prepared.review_candidates)
    total = same = applied = 0
    seen = set()
    for cand in candidates:
        key = (cand.get("kind"), cand.get("left"), cand.get("right"))
        if key in seen:
            continue
        seen.add(key)
        left, right = cand.get("left", ""), cand.get("right", "")
        lsid, rsid = _subject_truth_sid(truth, left), _subject_truth_sid(truth, right)
        if not lsid or not rsid:
            continue        # 真值里没有的写法，不把它当决策模拟输入
        decision = "merge" if lsid == rsid else "separate"
        fc, _ = _code_maps(prepared)
        before = _subject_codes(fc, truth)
        try:
            engine.record_review_decision(cand, decision)
            prepared = engine.prepare(docs)
        except Exception:  # 兜底：失败时走默认分支（返回/继续）
            continue
        fc2, _ = _code_maps(prepared)
        after = _subject_codes(fc2, truth)
        affected = {lsid, rsid}
        for sid in (set(before) & set(after)) - affected:
            total += 1
            if before[sid] == after[sid]:
                same += 1
        applied += 1
        if applied >= max_decisions:
            break
    return (same / total if total else 1.0), total, applied, same


def evaluate_case(case):
    docs = _case_documents(case)
    prepared = CaseEngine(None).prepare(docs)
    out = _metrics_from_prepared(case, prepared)
    inc, inc_n, inc_same = _incremental_stability(case)
    dec, dec_n, decisions, dec_same = _decision_stability(case)
    out.update({
        "incremental_stability": round(inc, 4),
        "incremental_pairs": inc_n,
        "incremental_same": inc_same,
        "decision_stability": round(dec, 4),
        "decision_pairs": dec_n,
        "decision_same": dec_same,
        "decisions_simulated": decisions,
    })
    return out


def evaluate_cases(cases):
    rows = []
    for case in cases:
        row = evaluate_case(case)
        row["case"] = case.get("name", "case")
        rows.append(row)
    def ratio(num_key, den_key, empty=0.0):
        """按各案样本量加权汇总（单卷案没有跨文件指标时不会拉低总均值）。"""
        den = sum(int(r.get(den_key, 0) or 0) for r in rows)
        if not den:
            return empty
        num = sum(int(r.get(num_key, 0) or 0) for r in rows)
        return round(num / den, 4)

    summary = {
        "cases": len(rows),
        "split_rate": ratio("split_count", "subjects_evaluated", 0.0),
        "false_merge_rate": ratio("false_merge_pairs", "pairs_compared", 0.0),
        "cross_file_consistency": ratio("consistent_subjects", "multi_doc_subjects", 0.0),
        "incremental_stability": ratio("incremental_same", "incremental_pairs", 1.0),
        "decision_stability": ratio("decision_same", "decision_pairs", 1.0),
        "coverage": ratio("variants_covered", "variants_total", 0.0),
        "per_case": rows,
    }
    return summary


def builtin_cases():
    """内置合成案例：只含虚构姓名与合成文本，不含任何真实卷宗内容。"""
    return [
        {
            "name": "合成-相似姓名分属两人",
            "docs": [
                {"id": "卷一", "text": "原告：张某甲。\n被告：张某乙。\n证人：赵某。\n张某甲向张某乙付款十万元。"},
                {"id": "卷二", "text": "证人：张某甲。\n被告：张某乙。\n赵某陈述。\n张某甲称张某乙未按期交货。"},
                {"id": "卷三", "text": "原告：张某甲。\n赵某到庭。\n张某乙辩称已履行合同。"},
            ],
            "truth": {"P1": ["张某甲"], "P2": ["张某乙"], "P3": ["赵某"]},
        },
        {
            "name": "合成-同一人跨卷别名",
            "docs": [
                {"id": "卷一", "text": "原告：陈某乙。\n陈某乙（曾用名：陈某丙）提交证据。"},
                {"id": "卷二", "text": "证人：陈某丙。\n陈某丙确认收到通知。"},
                {"id": "卷三", "text": "原告：陈某乙。\n陈某丙出庭作证。"},
            ],
            "truth": {"P1": ["陈某乙", "陈某丙"]},
        },
        {
            "name": "合成-同一人异写待复核",
            "docs": [
                {"id": "卷一", "text": "原告：王某甲。\n被讯问人：王某乙。"},
                {"id": "卷二", "text": "原告：王某甲。\n王某乙到庭。"},
            ],
            "truth": {"P1": ["王某甲", "王某乙"]},
        },
        {
            "name": "合成-单位与自然人混排",
            "docs": [
                {"id": "卷一", "text": "原告：广东例七建筑工程有限公司。\n法定代表人：罗某某。"},
                {"id": "卷二", "text": "被告：广东例七建筑工程有限公司。\n罗某某代表公司应诉。"},
            ],
            "truth": {"P1": ["广东例七建筑工程有限公司"], "P2": ["罗某某"]},
        },
    ]


def main(argv=None):
    try:
        if not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="卷见 · 多案件身份级评测（合成基线）")
    ap.add_argument("--cases", default="", help="JSON 案件集（缺省用内置合成案例）")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args(argv)
    if args.cases:
        with open(args.cases, "r", encoding="utf-8") as fh:
            cases = json.load(fh)
    else:
        cases = builtin_cases()
    summary = evaluate_cases(cases)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    print("多案件身份级评测：%d 个案件" % summary["cases"])
    print("  分裂率            %.2f%%" % (summary["split_rate"] * 100))
    print("  误并率            %.2f%%" % (summary["false_merge_rate"] * 100))
    print("  跨文件代号一致率  %.2f%%" % (summary["cross_file_consistency"] * 100))
    print("  增量文档稳定率    %.2f%%" % (summary["incremental_stability"] * 100))
    print("  增量复核稳定率    %.2f%%" % (summary["decision_stability"] * 100))
    print("  写法覆盖率        %.2f%%" % (summary["coverage"] * 100))
    for row in summary["per_case"]:
        print("  - %s：分裂 %.0f%% / 误并 %.0f%% / 跨文件一致 %.0f%% / 复核稳定 %.0f%%（模拟复核 %d 条）" % (
            row["case"], row["split_rate"] * 100, row["false_merge_rate"] * 100,
            row["cross_file_consistency"] * 100, row["decision_stability"] * 100,
            row["decisions_simulated"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
