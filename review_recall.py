# -*- coding: utf-8 -*-
"""P0 候选召回增强：只补结构化证据，不做全文模糊滑窗。"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from case_adapter import core

FAMILY_RE = re.compile(
    r"(父亲|母亲|儿子|女儿|丈夫|妻子|前夫|前妻|配偶|哥哥|弟弟|姐姐|妹妹|兄长|嫂嫂)"
    r"\s*[:：]?\s*([\u4e00-\u9fa5·]{2,4})(?=\s*(?:\d{1,3}\s*岁|[，,。；;]))"
)
JOB_RE = re.compile(
    r"(公司文员|文员|财务主管|财务经理|主管|会计|出纳|经理|业务员|司机|仓管|员工)"
    r"\s*([\u4e00-\u9fa5·]{2,4})(?=\s*(?:负责|安排|对数|对账|在[公岗]))"
)
JOB_LOOSE_RE = re.compile(
    r"(公司文员|文员|财务主管|财务经理|主管|会计|出纳|经理|业务员|司机|仓管|员工)"
    r"\s*([\u4e00-\u9fa5·]{2,4})(?=\s*(?:[，,。；;\n]|$))"
)
BOSS_JOB_RE = re.compile(
    r"老板\s*(司机|文员|会计|出纳|经理|财务主管)\s*"
    r"([\u4e00-\u9fa5·]{2,4})(?=\s*[，,。；;])"
)
ALIAS_RE = re.compile(
    r"(?:又叫|也叫|亦称|又称|俗称|简称)\s*[\"'“”‘’]?"
    r"([^，。；;、\s\"'“”‘’]{2,30}?(?:公司|店|厂|集团|中心|商行|经营部))"
)
ORG_SUFFIX_RE = re.compile(r"有限公司|有公司")
INDUSTRY = ("贸易", "进出口", "科技", "实业", "投资", "建筑", "冻品", "物流",
            "电子", "商务", "发展", "食品", "供应链")


def _valid_person(name: str, require_surname: bool = True) -> bool:
    if not name or core._is_junk_name(name) or not core._looks_like_name(name):
        return False
    if not require_surname:
        return True
    return name[0] in core.SURNAMES or name[:2] in core.SURNAMES2 or "·" in name


def _page(text: str, marks: List[Tuple[int, int]], pos: int) -> int:
    return core._page_at(marks, pos)


def _candidate(text: str, marks: List[Tuple[int, int]], raw: str, kind: str,
               role: str, start: int, end: int, confidence: str, rule: str) -> Dict[str, Any]:
    return {
        "raw": raw, "kind": kind, "role": role, "start": start, "end": end,
        "page": _page(text, marks, start), "confidence": confidence, "rule": rule,
        "source": "recall_v2", "context": text[max(0, start - 40):min(len(text), end + 40)],
    }


def _damaged_org(text: str, marks: List[Tuple[int, int]], match: re.Match) -> Optional[Dict[str, Any]]:
    left = max(0, match.start() - 32)
    best = -1
    for place in core._PLACE_PREFIX:
        pos = text.rfind(place, left, match.start())
        if pos >= 0 and (best < 0 or pos > best):
            best = pos
    if best < 0:
        return None
    raw = text[best:match.end()]
    if not re.fullmatch(r"[\u4e00-\u9fa5]{6,40}", raw):
        return None
    if not any(word in raw for word in INDUSTRY):
        return None
    return _candidate(text, marks, raw, "org", "单位", best, match.end(),
                      "high", "damaged_org_suffix")


def scan_recall(text: str) -> List[Dict[str, Any]]:
    marks = core.page_index(text)
    found: List[Dict[str, Any]] = []
    for match in FAMILY_RE.finditer(text):
        name = match.group(2)
        if _valid_person(name, require_surname=False):
            found.append(_candidate(text, marks, name, "person", match.group(1),
                                    match.start(2), match.end(2), "high", "family_relation"))
    for match in JOB_RE.finditer(text):
        name = match.group(2)
        if _valid_person(name):
            found.append(_candidate(text, marks, name, "person", match.group(1),
                                    match.start(2), match.end(2), "high", "job_name_action"))
    for match in BOSS_JOB_RE.finditer(text):
        name = match.group(2)
        if _valid_person(name):
            found.append(_candidate(text, marks, name, "person", "老板" + match.group(1),
                                    match.start(2), match.end(2), "high", "boss_job_name"))
    for match in JOB_LOOSE_RE.finditer(text):
        name = match.group(2)
        if _valid_person(name):
            found.append(_candidate(text, marks, name, "person", match.group(1),
                                    match.start(2), match.end(2), "review", "job_name_loose"))
    for match in ALIAS_RE.finditer(text):
        raw = match.group(1)
        found.append(_candidate(text, marks, raw, "org", "单位",
                                match.start(1), match.end(1), "high", "declared_org_alias"))
    for match in ORG_SUFFIX_RE.finditer(text):
        candidate = _damaged_org(text, marks, match)
        if candidate:
            found.append(candidate)
    unique: Dict[Tuple[int, int, str], Dict[str, Any]] = {}
    for item in found:
        key = (item["start"], item["end"], item["kind"])
        old = unique.get(key)
        if old is None or (old["confidence"] != "high" and item["confidence"] == "high"):
            unique[key] = item
    return sorted(unique.values(), key=lambda x: (x["start"], x["end"]))


def uncovered_candidates(text: str, result: Any) -> List[Dict[str, Any]]:
    spans = [(s, e) for s, e, _c, _l, _r in result.spans]
    uncovered = []
    for item in scan_recall(text):
        if not any(item["start"] < end and start < item["end"] for start, end in spans):
            uncovered.append(item)
    return uncovered


def _nearest_org(text: str, entities: List[Any], pos: int) -> Optional[Any]:
    best_pos, best = -1, None
    for entity in entities:
        if entity.kind != "org":
            continue
        for raw in {entity.raw} | set(entity.aliases):
            current = text.rfind(raw, max(0, pos - 250), pos)
            if current > best_pos:
                best_pos, best = current, entity
    return best


def apply_high_recall(text: str, original_entities: List[Any]) -> Tuple[List[Any], List[Dict[str, Any]]]:
    entities = copy.deepcopy(original_entities)
    applied: List[Dict[str, Any]] = []
    for item in scan_recall(text):
        if item["confidence"] != "high":
            continue
        raw = item["raw"]
        if any(e.raw == raw or raw in e.aliases for e in entities):
            continue
        if item["kind"] == "org" and item["rule"] == "declared_org_alias":
            target = _nearest_org(text, entities, item["start"])
            if target is not None:
                target.aliases.add(raw)
                if raw.endswith("冻肉店") and len(raw) >= 5:
                    short = raw[:-3] + "公司"
                    if short in text:
                        target.aliases.add(short)
                applied.append(item)
                continue
        entity = core.Entity(raw, role=item["role"], kind=item["kind"],
                             page=item["page"], source="recall_v2")
        entities.append(entity)
        applied.append(item)
    entities.sort(key=lambda e: text.find(e.raw) if e.raw in text else 10 ** 9)
    return entities, applied
