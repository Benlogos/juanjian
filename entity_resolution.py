# -*- coding: utf-8 -*-
"""P0 实验：案件级实体解析与稳定代号。

本文件不修改原项目。输入是 desensitize_core.Entity，输出是归并后的同类对象，
因此可以先用适配器验证思路，再决定是否值得进入正式项目。

安全边界：
- 相同身份证等强证据、明确的又名/曾用名、用户确认的合并组才自动归并。
- 单纯一字相似或截断只生成 review candidate，不自动归并。
- 所有候选仍由原引擎替换，身份不确定不影响遮蔽覆盖。
- 同名不同人的 occurrence 级拆分需要更早的 Mention 数据，本轮不假装支持。
"""
from __future__ import annotations

import os
import re
import copy
import datetime as dt
import difflib
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import secure_store

BACKUP_DIR_NAME = "备份"
BACKUP_KEEP = 10

#: 复核确认名称（canonical / 主写法）的合法字符：汉字、字母数字与机构名常见符号
#: （中英文括号、间隔点、书名号、连字符、下划线、&、点号、空格）。
#: 旧口径只允许 ``[汉字·]`` 2–20 —— 把「北京例癸（广州）律师事务所」这类
#: 带括号的真实机构名挡在裁剪/合并之外（维护者 2026-12-30：裁剪对话框点确定没反应）。
CANONICAL_RE = re.compile(
    r"[0-9A-Za-z\u4e00-\u9fa5·•()（）\[\]【】《》〈〉\-_&＆.．・ ]{2,40}")
CANONICAL_HINT = "确认名称需为 2–40 个字符（汉字、字母、数字、括号、间隔点等）"


def normalize_canonical(name: Any) -> str:
    """主写法/确认名称规范化：去首尾空白、连续空格压成一个；含换行/制表符视为非法（返回空串）。"""
    text = str(name or "").replace("\u3000", " ").strip()
    if any(ch in text for ch in "\r\n\t"):
        return ""
    return re.sub(r" {2,}", " ", text)


def is_valid_canonical(name: Any) -> bool:
    text = normalize_canonical(name)
    return bool(text) and bool(CANONICAL_RE.fullmatch(text))


def check_canonical(name: Any) -> str:
    """校验并返回规范化后的确认名称；不合法抛 ValueError（统一提示）。"""
    text = normalize_canonical(name)
    if not is_valid_canonical(text):
        raise ValueError(CANONICAL_HINT)
    return text


def _backup_dir(path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR_NAME)


def list_backups(path: str) -> List[str]:
    """映射文件的历史备份（新 → 旧）。每次 save 覆盖前自动备份上一版。"""
    if not path:
        return []
    folder = _backup_dir(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    ext = os.path.splitext(path)[1] or ".json"
    try:
        names = [n for n in os.listdir(folder)
                 if n.startswith(stem + ".") and n.endswith(ext)]
    except OSError:
        return []
    paths = [os.path.join(folder, n) for n in names]
    return sorted(paths, key=lambda p: (os.path.getmtime(p), p), reverse=True)


def backup_existing(path: str) -> Optional[str]:
    """把当前已存在的映射文件备份到 备份/<名>.<时间戳>.json，并只留最近 10 份。

    备份的安全口径（B1-6）：
      · 旧文件已是 DPAPI 密文 → 原样复制密文字节；
      · 旧文件是历史明文且开启保护 → **备份也写成密文**（绝不把明文复制进 备份/）；
      · 关闭保护 → 按当前明文形态复制。
    """
    if not path or not os.path.isfile(path):
        return None
    folder = _backup_dir(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    ext = os.path.splitext(path)[1] or ".json"
    os.makedirs(folder, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(folder, "%s.%s%s" % (stem, stamp, ext))
    n = 1
    while os.path.exists(dst):
        dst = os.path.join(folder, "%s.%s-%d%s" % (stem, stamp, n, ext))
        n += 1
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    if secure_store.is_encrypted_bytes(raw):
        with open(dst, "wb") as fh:
            fh.write(raw)
    elif secure_store.is_enabled():
        # 旧明文 + 保护开启：备份转密文；转不了就不留明文备份（宁可没备份）
        try:
            secure_store.write_text(dst, raw.decode("utf-8"), encrypt=True)
        except Exception:  # 兜底：异常降级，继续后续流程
            try:
                if os.path.exists(dst):
                    os.remove(dst)
            except OSError:
                pass
            return None
    else:
        with open(dst, "wb") as fh:
            fh.write(raw)
    for old in list_backups(path)[BACKUP_KEEP:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return dst

CN_NUM = ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸")
ID_RE = re.compile(r"(?<!\d)(\d{15}|\d{17}[0-9Xx])(?!\d)")
PAGE_RE = re.compile(r"<!--\s*page\s+(\d+)\s+of\s+\d+\s*-->")
PERSON_ALIAS_RE = re.compile(
    r"([\u4e00-\u9fa5·]{2,4})\s*[（(]\s*"
    r"(?:又名|曾用名|别名|绰号)\s*[:：]?\s*"
    r"([\u4e00-\u9fa5·]{2,4})\s*[）)]"
)
COORD_JOIN = "(?:与|和|、|及)"
SOURCE_RANK = {
    "anchor": 6,
    "table": 6,
    "tablecol": 5,
    "sign": 5,
    "orgscan": 5,
    "suffix": 4,
    "model": 3,
    "coord": 2,
    "watermark": 1,
}

#: 机构相似候选只看常见组织形式结尾，避免把纯泛称（"有限公司"等）跟所有公司配成候选
_ORG_CAND_SUFFIX = (
    "股份有限公司", "有限责任公司", "集团有限公司", "有限公司", "有限司", "公司",
    "律师事务所", "会计师事务所", "税务师事务所", "事务所",
    "银行", "分行", "支行", "集团", "医院", "学校", "大学",
    "研究院", "研究所", "合作社", "厂", "店",
)
_ORG_GENERIC_FORMS = frozenset({
    "股份有限公司", "有限责任公司", "有限公司", "公司", "分公司", "分行",
    "支行", "营业部", "事务所", "律师事务所", "会计师事务所", "税务师事务所",
    "银行", "集团", "研究院", "研究所", "医院", "学校", "大学", "合作社",
})

#: B3-6 模糊候选可认的组织形式后缀（含商会/协会/委员会/办事处等，最长优先匹配）
_ORG_FUZZY_SUFFIX = tuple(sorted(set(_ORG_CAND_SUFFIX) | {
    "商会", "协会", "委员会", "办事处", "分公司",
}, key=len, reverse=True))


def _org_suffix_of(name: str) -> str:
    """机构名最长的组织形式后缀（没有返回空串）。"""
    for suf in _ORG_FUZZY_SUFFIX:
        if name.endswith(suf):
            return suf
    return ""


def _lev_distance_le(a: str, b: str, limit: int = 2) -> bool:
    """长度差 <= limit 的短字符串编辑距离是否 <= limit（小矩阵 DP）。"""
    if abs(len(a) - len(b)) > limit:
        return False
    dp = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nd = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            nd[j] = min(dp[j] + 1, nd[j - 1] + 1, dp[j - 1] + (x != y))
        dp = nd
    return dp[-1] <= limit


def _edit_distance_one(a: str, b: str) -> bool:
    """标准 Levenshtein 距离恰好为 1（等长替换 1 字，或一多一少 1 字）。"""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(1 for x, y in zip(a, b, strict=False) if x != y) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = j = diff = 0
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        else:
            diff += 1
            if diff > 1:
                return False
            j += 1
    return True


@dataclass
class VariantProfile:
    raw: str
    kind: str
    first_order: Tuple[int, int]
    roles: List[str] = field(default_factory=list)
    sources: Set[str] = field(default_factory=set)
    documents: Set[str] = field(default_factory=set)
    refs: List[Tuple[str, Any]] = field(default_factory=list)
    forms: Set[str] = field(default_factory=set)
    identifiers: Set[str] = field(default_factory=set)
    occurrence_count: int = 0

    @property
    def key(self) -> Tuple[str, str]:
        return self.kind, self.raw

    def add(self, doc_id: str, text: str, entity: Any) -> None:
        self.documents.add(doc_id)
        self.refs.append((doc_id, entity))
        self.forms.add(entity.raw)
        self.forms.update(getattr(entity, "aliases", set()) or set())
        role = (getattr(entity, "role", "") or "").strip()
        if role and role not in self.roles:
            self.roles.append(role)
        source = getattr(entity, "source", "") or ""
        if source:
            self.sources.add(source)
        self.occurrence_count += text.count(entity.raw)

    def source_score(self) -> int:
        return max((SOURCE_RANK.get(s, 0) for s in self.sources), default=0)


@dataclass
class ResolvedGroup:
    profiles: List[VariantProfile]
    evidence: List[Dict[str, str]] = field(default_factory=list)
    subject_id: str = ""
    code: str = ""

    @property
    def kind(self) -> str:
        return self.profiles[0].kind

    @property
    def first_order(self) -> Tuple[int, int]:
        return min(p.first_order for p in self.profiles)

    @property
    def variants(self) -> Set[str]:
        return {p.raw for p in self.profiles}

    @property
    def forms(self) -> Set[str]:
        out: Set[str] = set()
        for p in self.profiles:
            out.update(p.forms)
        return {x for x in out if x}

    @property
    def documents(self) -> Set[str]:
        out: Set[str] = set()
        for p in self.profiles:
            out.update(p.documents)
        return out

    @property
    def roles(self) -> List[str]:
        out: List[str] = []
        for p in sorted(self.profiles, key=lambda x: x.first_order):
            for role in p.roles:
                if role not in out:
                    out.append(role)
        return out

    @property
    def primary_role(self) -> str:
        roles = self.roles
        return roles[0] if roles else ""

    @property
    def fixed(self) -> str:
        for p in sorted(self.profiles, key=lambda x: x.first_order):
            for _doc, entity in p.refs:
                fixed = getattr(entity, "fixed", "") or ""
                if fixed:
                    return fixed
        return ""

    @property
    def canonical_variant(self) -> str:
        def rank(p: VariantProfile) -> Tuple[int, int, int, int, int]:
            length_score = len(p.raw) if 2 <= len(p.raw) <= 4 else 0
            return (
                1 if p.identifiers else 0,
                p.source_score(),
                length_score,
                p.occurrence_count,
                -p.first_order[0],
            )

        return max(self.profiles, key=rank).raw


class _DSU:
    def __init__(self, items: Iterable[Tuple[str, str]]):
        self.parent = {x: x for x in items}

    def find(self, x: Tuple[str, str]) -> Tuple[str, str]:
        parent = self.parent[x]
        if parent != x:
            self.parent[x] = self.find(parent)
        return self.parent[x]

    def union(self, a: Tuple[str, str], b: Tuple[str, str]) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        self.parent[rb] = ra


class EntityResolver:
    """把多个表面形式归成主体，并输出尚未决定的相似候选。"""

    def __init__(self) -> None:
        self.profiles: Dict[Tuple[str, str], VariantProfile] = {}
        self.documents: List[str] = []
        self.texts: Dict[str, str] = {}
        self.doc_keys: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
        self.page_marks: Dict[str, List[Tuple[int, int]]] = {}
        self.explicit_pairs: Set[Tuple[Tuple[str, str], Tuple[str, str]]] = set()

    def add_document(self, doc_id: str, text: str, entities: List[Any]) -> None:
        if doc_id in self.texts:
            raise ValueError("重复文档 ID: %s" % doc_id)
        doc_index = len(self.documents)
        self.documents.append(doc_id)
        self.texts[doc_id] = text
        self.page_marks[doc_id] = [(m.start(), int(m.group(1))) for m in PAGE_RE.finditer(text)]
        local: List[VariantProfile] = []
        for entity_index, entity in enumerate(entities):
            raw = (entity.raw or "").strip()
            kind = entity.kind or "person"
            if not raw:
                continue
            key = (kind, raw)
            if key not in self.profiles:
                self.profiles[key] = VariantProfile(
                    raw=raw, kind=kind, first_order=(doc_index, entity_index)
                )
            profile = self.profiles[key]
            profile.add(doc_id, text, entity)
            self.doc_keys[doc_id].add(key)
            if profile not in local:
                local.append(profile)
        self._collect_line_identifiers(text, local)
        for match in PERSON_ALIAS_RE.finditer(text):
            left, right = match.group(1), match.group(2)
            self.explicit_pairs.add((("person", left), ("person", right)))

    @staticmethod
    def _collect_line_identifiers(text: str, profiles: List[VariantProfile]) -> None:
        """只在整行唯一对应一个变体时绑定证件，避免把同栏多人串成一人。"""
        for line in text.splitlines():
            present = [p for p in profiles if p.raw in line]
            if len(present) != 1:
                continue
            values = {x.upper() for x in ID_RE.findall(line)}
            present[0].identifiers.update(values)

    def _conflict(self, a: VariantProfile, b: VariantProfile) -> str:
        if a.identifiers and b.identifiers and not (a.identifiers & b.identifiers):
            return "证件标识冲突"
        for doc_id in a.documents & b.documents:
            text = self.texts[doc_id]
            forward = re.escape(a.raw) + r"\s*" + COORD_JOIN + r"\s*" + re.escape(b.raw)
            backward = re.escape(b.raw) + r"\s*" + COORD_JOIN + r"\s*" + re.escape(a.raw)
            if re.search(forward, text) or re.search(backward, text):
                return "两个写法并列出现，可能是不同主体"
        return ""

    @staticmethod
    def _similarity(a: VariantProfile, b: VariantProfile) -> str:
        """只生成人工复核候选，绝不据此自动合并（安全口径）。"""
        if a.kind != b.kind:
            return ""
        short, long_ = sorted((a.raw, b.raw), key=len)
        if a.kind == "person":
            if len(a.raw) == len(b.raw) and len(a.raw) in (3, 4):
                if a.raw[0] == b.raw[0] and sum(x != y for x, y in zip(a.raw, b.raw, strict=False)) == 1:
                    return "同姓同长且仅一字不同"
            if len(short) >= 2 and len(long_) <= 4 and len(long_) - len(short) == 1:
                if long_.startswith(short):
                    return "姓名前部截断候选"
            # 截断/字段粘连/重复输入（例：全名与去掉姓、姓名+性别、姓名重复两遍）
            if len(short) >= 2 and len(long_) <= 8 and short in long_:
                extra = len(long_) - len(short)
                if long_ == short * 2 or extra <= 2:
                    return "姓名写法包含候选（截断/粘连/重复）"
            # 尊称候选（「X总」与同姓人物；只出候选，不动代号）
            if re.fullmatch(r"[\u4e00-\u9fa5]总", a.raw) or re.fullmatch(r"[\u4e00-\u9fa5]总", b.raw):
                hon = a.raw if a.raw.endswith("总") else b.raw
                other = b.raw if hon == a.raw else a.raw
                if len(other) >= 2 and other.startswith(hon[0]):
                    return "尊称候选（某总）"
            return ""
        if a.kind == "org":
            # 机构名缺省/多字/简称：短形式本身须是像样的机构名（有组织形式结尾，
            # 不是纯泛称），且多出来的部分不超过 4 个字（只覆盖缺地名/多字/OCR 残字，
            # 不把整句前缀和机构名配成一对）。
            if (len(short) >= 4 and short in long_
                    and short not in _ORG_GENERIC_FORMS
                    and short.endswith(_ORG_CAND_SUFFIX)):
                extra = len(long_) - len(short)
                if 0 < extra <= 4:
                    return "机构名包含候选（缺字/多字/简称）"
            # OCR 一字之差（仅长机构名，至少 8 字）
            if len(a.raw) >= 8 and len(b.raw) >= 8 and _edit_distance_one(a.raw, b.raw):
                return "机构名仅一字之差"
            # 机构名高度相似（OCR 缺字/多字/错字，编辑距离 <=2 且同组织形式结尾、
            # 字符相似度 >=0.88）：只进复核候选，不自动合并
            if len(a.raw) >= 8 and len(b.raw) >= 8 and abs(len(a.raw) - len(b.raw)) <= 2:
                if (any(a.raw.endswith(suf) for suf in _ORG_CAND_SUFFIX)
                        and any(b.raw.endswith(suf) for suf in _ORG_CAND_SUFFIX)
                        and _lev_distance_le(a.raw, b.raw, 2)
                        and difflib.SequenceMatcher(None, a.raw, b.raw).ratio() >= 0.88):
                    return "机构名高度相似（OCR/缺字候选）"
            # OCR 残本/简称补充规则（B3-6）：只在同一文书共现时出候选（压噪音），
            # 依然只进人工复核候选、绝不自动合并。
            if a.documents & b.documents:
                sa, sb = a.raw, b.raw
                short, long_ = sorted((sa, sb), key=len)
                if len(short) >= 6:
                    suf_a, suf_b = _org_suffix_of(sa), _org_suffix_of(sb)
                    # ① 同组织形式后缀 + 高相似（覆盖 7–9 字商会/公司等 OCR 少字/简称）
                    if (suf_a and suf_a == suf_b and len(long_) - len(short) <= 3
                            and _lev_distance_le(sa, sb, 2)
                            and difflib.SequenceMatcher(None, sa, sb).ratio() >= 0.85):
                        return "同后缀高相似候选（OCR/简称）"
                    # ② OCR 残本包含：短写法几乎全部字符按序出现在长写法里（非连续），
                    #    如「…发展银股份有限公司」对「…发展银行股份有限公司…分行」
                    if suf_a and suf_b:
                        sm = difflib.SequenceMatcher(None, short, long_, autojunk=False)
                        matched = sum(blk.size for blk in sm.get_matching_blocks())
                        if matched / float(len(short)) >= 0.95 and short[:3] in long_:
                            return "机构 OCR 残本包含候选（同文书共现）"
        return ""

    @staticmethod
    def _page_at(marks: List[Tuple[int, int]], pos: int, fallback: int = 0) -> int:
        page = fallback
        for start, number in marks:
            if start <= pos:
                page = number
            else:
                break
        return page

    def _samples(self, profile: VariantProfile, limit: int = 4) -> List[Dict[str, Any]]:
        samples: List[Dict[str, Any]] = []
        for doc_id, entity in profile.refs:
            text = self.texts[doc_id]
            start = 0
            while len(samples) < limit:
                pos = text.find(profile.raw, start)
                if pos < 0:
                    break
                left = max(0, pos - 56)
                right = min(len(text), pos + len(profile.raw) + 56)
                context = text[left:right]
                samples.append({
                    "doc_id": doc_id,
                    "raw": profile.raw,
                    "page": self._page_at(
                        self.page_marks.get(doc_id, []), pos,
                        getattr(entity, "page", 0) or 0,
                    ),
                    "role": getattr(entity, "role", "") or "",
                    "source": getattr(entity, "source", "") or "",
                    "context": context,
                    "context_start": left,
                    "start": pos,
                    "end": pos + len(profile.raw),
                })
                start = pos + len(profile.raw)
            if len(samples) >= limit:
                break
        return samples

    def _identifier_samples(self, profile: VariantProfile, limit: int = 12) -> List[Dict[str, Any]]:
        samples: List[Dict[str, Any]] = []
        for doc_id in sorted(profile.documents):
            text = self.texts[doc_id]
            for match in ID_RE.finditer(text):
                identifier = match.group(1).upper()
                if identifier not in profile.identifiers:
                    continue
                left, right = max(0, match.start() - 56), min(len(text), match.end() + 56)
                samples.append({
                    "doc_id": doc_id,
                    "identifier": identifier,
                    "start": match.start(),
                    "end": match.end(),
                    "page": self._page_at(self.page_marks.get(doc_id, []), match.start()),
                    "context": text[left:right],
                    "context_start": left,
                })
                if len(samples) >= limit:
                    return samples
        return samples

    def confirmed_reviews(self, decisions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        confirmed: List[Dict[str, Any]] = []
        for decision in decisions:
            kind = decision.get("kind") or "person"
            left, right = decision["left"], decision["right"]
            a = self.profiles.get((kind, left))
            b = self.profiles.get((kind, right))
            if not a or not b:
                continue
            action = decision.get("decision") or "separate"
            canonical = decision.get("canonical") or (left if action == "merge" else "")
            if action == "merge":
                confirmation = "复核为%s" % canonical
            elif action == "identity_same":
                confirmation = "证件已核对·同一主体"
            else:
                confirmation = "保留冲突"
            confirmed.append({
                "left": left,
                "right": right,
                "kind": kind,
                "reason": self._similarity(a, b) or "用户已处理候选",
                "status": "confirmed",
                "conflict": self._conflict(a, b),
                "decision": action,
                "canonical": canonical,
                "confirmation": confirmation,
                "identifier_evidence": self._identifier_samples(a) if left == right else [],
                "documents": sorted(a.documents | b.documents),
                "left_samples": self._samples(a),
                "right_samples": self._samples(b),
            })
        confirmed.sort(key=lambda x: (x["left"], x["right"]))
        return confirmed

    def resolve(
        self,
        manual_merge_groups: Optional[List[List[str]]] = None,
        manual_separate_pairs: Optional[List[List[str]]] = None,
    ) -> Tuple[List[ResolvedGroup], List[Dict[str, Any]], Dict[str, List[Any]]]:
        keys = sorted(self.profiles, key=lambda k: self.profiles[k].first_order)
        dsu = _DSU(keys)
        audits: List[Dict[str, str]] = []
        separate_keys: Set[frozenset] = set()
        for pair in manual_separate_pairs or []:
            linked = [key for key in keys if key[1] in set(pair)]
            for a, b in combinations(linked, 2):
                separate_keys.add(frozenset((a, b)))

        def try_union(a: Tuple[str, str], b: Tuple[str, str], reason: str, manual: bool = False) -> None:
            if a not in self.profiles or b not in self.profiles or dsu.find(a) == dsu.find(b):
                return
            pa, pb = self.profiles[a], self.profiles[b]
            if pa.kind != pb.kind:
                return
            if not manual and frozenset((a, b)) in separate_keys:
                return
            conflict = "" if manual else self._conflict(pa, pb)
            if conflict:
                return
            older, newer = sorted((a, b), key=lambda k: self.profiles[k].first_order)
            dsu.union(older, newer)
            audits.append({"left": a[1], "right": b[1], "reason": reason})

        for a, b in sorted(self.explicit_pairs):
            try_union(a, b, "原文明示又名/曾用名")

        by_identifier: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for key, profile in self.profiles.items():
            for identifier in profile.identifiers:
                by_identifier[identifier].append(key)
        for _identifier, linked in by_identifier.items():
            for a, b in combinations(sorted(set(linked)), 2):
                try_union(a, b, "同一强证件标识")

        for group in manual_merge_groups or []:
            linked = [key for key in keys if key[1] in set(group)]
            if len({key[1] for key in linked}) != len(set(group)):
                missing = sorted(set(group) - {key[1] for key in linked})
                raise ValueError("人工合并组包含未抽取写法: %s" % ", ".join(missing))
            if len({key[0] for key in linked}) > 1:
                raise ValueError("人工合并组不能跨实体类别")
            for a, b in combinations(linked, 2):
                try_union(a, b, "用户确认合并", manual=True)

        grouped: Dict[Tuple[str, str], List[VariantProfile]] = defaultdict(list)
        for key in keys:
            grouped[dsu.find(key)].append(self.profiles[key])
        groups = [ResolvedGroup(profiles=sorted(ps, key=lambda p: p.first_order))
                  for ps in grouped.values()]
        groups.sort(key=lambda g: g.first_order)
        for group in groups:
            group.evidence = [
                a for a in audits
                if ("person", a["left"]) in self.profiles
                and ("person", a["right"]) in self.profiles
                and dsu.find(("person", a["left"])) == dsu.find(("person", a["right"]))
                and ("person", a["left"]) in {p.key for p in group.profiles}
            ]

        review: List[Dict[str, Any]] = []
        for profile in self.profiles.values():
            if len(profile.identifiers) > 1:
                review.append({
                    "left": profile.raw,
                    "right": profile.raw,
                    "kind": profile.kind,
                    "reason": "同一写法关联多个证件，需核对证件及出现位置",
                    "status": "split_review",
                    "conflict": "可能是证件OCR误识、同人不同证，或同名不同人",
                    "identifier_evidence": self._identifier_samples(profile),
                    "documents": sorted(profile.documents),
                    "left_samples": self._samples(profile),
                    "right_samples": self._samples(profile),
                })
        for a, b in combinations(keys, 2):
            if dsu.find(a) == dsu.find(b) or frozenset((a, b)) in separate_keys:
                continue
            pa, pb = self.profiles[a], self.profiles[b]
            similarity = self._similarity(pa, pb)
            if not similarity:
                continue
            conflict = self._conflict(pa, pb)
            review.append({
                "left": a[1],
                "right": b[1],
                "kind": a[0],
                "reason": similarity,
                "status": "blocked" if conflict else "review",
                "conflict": conflict,
                "documents": sorted(pa.documents | pb.documents),
                "left_samples": self._samples(pa),
                "right_samples": self._samples(pb),
            })
        review.sort(key=lambda x: (x["status"] != "blocked", x["left"], x["right"]))

        doc_entities = self._build_doc_entities(groups)
        return groups, review, doc_entities

    def _build_doc_entities(self, groups: List[ResolvedGroup]) -> Dict[str, List[Any]]:
        out: Dict[str, List[Any]] = {doc_id: [] for doc_id in self.documents}
        for group in groups:
            forms = group.forms
            for doc_id in group.documents:
                refs = []
                for profile in group.profiles:
                    refs.extend((d, e) for d, e in profile.refs if d == doc_id)
                if not refs:
                    continue
                text = self.texts[doc_id]
                first_doc, first = min(
                    refs,
                    key=lambda de: text.find(de[1].raw) if de[1].raw in text else 10 ** 9,
                )
                entity = type(first)(
                    first.raw,
                    role=group.primary_role,
                    kind=group.kind,
                    page=min((getattr(e, "page", 0) or 0 for _d, e in refs), default=0),
                    source=getattr(first, "source", "") or "p0",
                )
                entity.aliases = set(forms) - {entity.raw}
                entity.fixed = group.fixed
                entity.p0_group = group
                entity.p0_evidence = list(group.evidence)
                entity.p0_canonical = group.canonical_variant
                out[first_doc].append(entity)
        for doc_id, entities in out.items():
            text = self.texts[doc_id]
            entities.sort(key=lambda e: text.find(e.raw) if e.raw in text else 10 ** 9)
        return out


class CaseRegistry:
    """持久化案件级代号。文件包含原文，只能进入私密映射区，不能外发。"""

    VERSION = 1

    def __init__(self, data: Optional[Dict[str, Any]] = None) -> None:
        self.data = data or {
            "version": self.VERSION,
            "counters": {},
            "subjects": {},
            "next_subject": 1,
            "next_order": 1,
        }
        if self.data.get("version") != self.VERSION:
            raise ValueError("不支持的案件映射版本")
        self.data.setdefault("review_decisions", [])
        self.data.setdefault("occurrence_overrides", [])
        self.data.setdefault("subject_trims", [])

    @classmethod
    def load(cls, path: Optional[str]) -> "CaseRegistry":
        if not path or not os.path.isfile(path):
            return cls()
        return cls(secure_store.read_json(path))

    @staticmethod
    def _code_key(group: ResolvedGroup) -> str:
        if group.kind == "addr":
            return "地址"
        if group.kind == "custom":
            return "词条"
        if group.kind == "org":
            return "公司"
        if group.kind == "judicial":
            return "裁判机构"
        if group.kind == "gov":
            return "机关"
        role = re.sub(r"[一二三四五六七八九十\d]+$", "", group.primary_role)
        return role or "人物"

    def _new_code(self, group: ResolvedGroup) -> str:
        if group.fixed:
            return ""
        key = self._code_key(group)
        n = self.data["counters"].get(key, 0)
        self.data["counters"][key] = n + 1
        suffix = CN_NUM[n] if n < len(CN_NUM) else str(n + 1)
        return key + suffix

    def sync(self, groups: List[ResolvedGroup]) -> None:
        subjects = self.data["subjects"]
        for group in sorted(groups, key=lambda g: g.first_order):
            variants = set(group.variants)
            matches = []
            for subject_id, subject in subjects.items():
                if subject.get("occurrence_only"):
                    continue
                if subject["kind"] != group.kind:
                    continue
                if variants & set(subject.get("variants") or []):
                    matches.append(subject_id)
            if matches:
                target = min(matches, key=lambda sid: subjects[sid]["created_order"])
                subject = subjects[target]
                for other in matches:
                    if other == target:
                        continue
                    old = subjects[other]
                    subject["variants"] = sorted(set(subject["variants"]) | set(old["variants"]))
                    subject["roles"] = list(dict.fromkeys(subject["roles"] + old.get("roles", [])))
                    subject["documents"] = sorted(set(subject["documents"]) | set(old.get("documents", [])))
                    if old.get("code") and old["code"] != subject.get("code"):
                        subject["retired_codes"] = sorted(set(subject.get("retired_codes", [])) | {old["code"]})
                    del subjects[other]
            else:
                target = "S%05d" % self.data["next_subject"]
                self.data["next_subject"] += 1
                subject = {
                    "kind": group.kind,
                    "code": self._new_code(group),
                    "variants": [],
                    "roles": [],
                    "documents": [],
                    "canonical": "",
                    "created_order": self.data["next_order"],
                    "retired_codes": [],
                }
                self.data["next_order"] += 1
                subjects[target] = subject
            subject["variants"] = sorted(set(subject["variants"]) | variants | group.forms)
            subject["roles"] = list(dict.fromkeys(subject.get("roles", []) + group.roles))
            subject["documents"] = sorted(set(subject.get("documents", [])) | group.documents)
            override = ""
            for item in self.data.get("review_decisions", []):
                if (item.get("decision") == "merge"
                        and item.get("kind") == group.kind
                        and {item.get("left"), item.get("right")} <= group.forms):
                    override = item.get("canonical") or item["left"]
            if override:
                subject["variants"] = sorted(set(subject["variants"]) | {override})
                subject["canonical"] = override
                subject["canonical_source"] = "user"
            elif subject.get("canonical_source") != "user" or subject.get("canonical") not in group.forms:
                subject["canonical"] = group.canonical_variant
                subject["canonical_source"] = "auto"
            group.review_canonical = subject["canonical"]
            group.subject_id = target
            group.code = "" if group.fixed else subject["code"]

    def _snapshot(self, kind: str, raw: str) -> Optional[Dict[str, Any]]:
        for subject_id, subject in self.data["subjects"].items():
            if subject.get("kind") == kind and raw in (subject.get("variants") or []):
                return {"id": subject_id, "data": copy.deepcopy(subject)}
        return None

    def _new_subject_id(self) -> str:
        subject_id = "S%05d" % self.data["next_subject"]
        self.data["next_subject"] += 1
        return subject_id

    def _split_pair(self, item: Dict[str, Any]) -> None:
        subjects = self.data["subjects"]
        left, right, kind = item["left"], item["right"], item["kind"]
        current_id = next((sid for sid, subject in subjects.items()
                           if subject.get("kind") == kind
                           and {left, right} <= set(subject.get("variants") or [])), None)
        if current_id is None:
            return
        snapshots = item.get("before_subjects") or []
        if len(snapshots) != 2:
            raise NotImplementedError("旧合并记录缺少拆分快照，请重新载入合并前映射")
        current = subjects[current_id]
        keep_index = next((i for i, snap in enumerate(snapshots)
                           if snap["data"].get("code") == current.get("code")), 0)
        detach_index = 1 - keep_index
        keep = snapshots[keep_index]
        detach = snapshots[detach_index]
        detach_variants = set(detach["data"].get("variants") or [])
        current["variants"] = sorted(
            (set(current.get("variants") or []) - detach_variants)
            | set(keep["data"].get("variants") or [])
        )
        current["retired_codes"] = sorted(set(current.get("retired_codes") or [])
                                          - {detach["data"].get("code")})
        new_id = detach["id"]
        if new_id == current_id or new_id in subjects:
            new_id = self._new_subject_id()
        subjects[new_id] = copy.deepcopy(detach["data"])
        item["split_restored"] = True

    def set_review_decision(
        self, kind: str, left: str, right: str, decision: str,
        canonical: Optional[str] = None,
    ) -> None:
        if decision not in ("merge", "separate", "identity_same"):
            raise ValueError("未知复核决策: %s" % decision)
        left, right = sorted((left, right))
        if canonical is not None:
            canonical = check_canonical(canonical)
        decisions = self.data.setdefault("review_decisions", [])
        item = next((x for x in decisions
                     if (x["kind"], x["left"], x["right"]) == (kind, left, right)), None)
        if item is None:
            item = {"kind": kind, "left": left, "right": right}
            decisions.append(item)
        if decision == "merge":
            snapshots = [self._snapshot(kind, left), self._snapshot(kind, right)]
            if all(snapshots) and snapshots[0]["id"] != snapshots[1]["id"]:
                item["before_subjects"] = snapshots
            elif not item.get("before_subjects"):
                item["before_subjects"] = []
            item["canonical"] = canonical or item.get("canonical") or left
            item.pop("split_restored", None)
        elif decision == "separate":
            if item.get("decision") == "merge" or any(
                    subject.get("kind") == kind
                    and {left, right} <= set(subject.get("variants") or [])
                    for subject in self.data["subjects"].values()):
                self._split_pair(item)
            item.pop("canonical", None)
        else:
            item.pop("canonical", None)
        item["decision"] = decision

    def review_pairs(self, decision: str) -> List[List[str]]:
        return [[item["left"], item["right"]]
                for item in self.data.get("review_decisions", [])
                if item.get("decision") == decision]

    def create_occurrence_subject(self, kind: str, role: str, doc_id: str, raw: str) -> Tuple[str, Dict[str, Any]]:
        key = re.sub(r"[一二三四五六七八九十\d]+$", "", role or "") or "人物"
        n = self.data["counters"].get(key, 0)
        self.data["counters"][key] = n + 1
        suffix = CN_NUM[n] if n < len(CN_NUM) else str(n + 1)
        subject_id = self._new_subject_id()
        subject = {
            "kind": kind,
            "code": key + suffix,
            "variants": [raw],
            "roles": [role] if role else [],
            "documents": [doc_id],
            "canonical": raw,
            "canonical_source": "occurrence",
            "created_order": self.data["next_order"],
            "retired_codes": [],
            "occurrence_only": True,
        }
        self.data["next_order"] += 1
        self.data["subjects"][subject_id] = subject
        return subject_id, subject

    def remove_occurrence_subject_if_unused(self, subject_id: str) -> None:
        if any(item.get("target_subject_id") == subject_id
               for item in self.data.get("occurrence_overrides", [])):
            return
        subject = self.data.get("subjects", {}).get(subject_id)
        if subject and subject.get("occurrence_only"):
            del self.data["subjects"][subject_id]

    def set_occurrence_override(self, record: Dict[str, Any]) -> None:
        key = (record["doc_id"], record["start"], record["end"], record["raw"])
        overrides = self.data.setdefault("occurrence_overrides", [])
        for index, old in enumerate(overrides):
            old_key = (old["doc_id"], old["start"], old["end"], old["raw"])
            if old_key == key:
                overrides[index] = copy.deepcopy(record)
                break
        else:
            overrides.append(copy.deepcopy(record))

    def subject_trim_for(self, kind: str, raw: str) -> Optional[Dict[str, Any]]:
        """某个抽取写法的前缀裁剪规则（只保留 keep 这一段用于替换）。"""
        for item in self.data.get("subject_trims", []) or []:
            if item.get("kind") == kind and item.get("raw") == raw:
                return copy.deepcopy(item)
        return None

    def set_subject_trim(self, kind: str, raw: str, keep: str) -> Optional[Dict[str, Any]]:
        """保存/清除一个写法的裁剪规则：raw 里只取连续的 keep 段做替换，其余前缀/后缀原样保留。

        keep 等于 raw（或为空）表示清除裁剪；keep 必须至少 2 个字且是 raw 的连续子串。
        """
        kind = kind or "person"
        raw = (raw or "").strip()
        keep = (keep or "").strip()
        if not raw:
            raise ValueError("原写法不能为空")
        trims = self.data.setdefault("subject_trims", [])
        trims[:] = [item for item in trims
                    if not (item.get("kind") == kind and item.get("raw") == raw)]
        if not keep or keep == raw:
            return None
        if len(keep) < 2:
            raise ValueError("保留的主体写法至少需要 2 个字")
        pos = raw.find(keep)
        if pos < 0:
            raise ValueError("保留写法必须是原写法里的连续片段")
        item: Dict[str, Any] = {"kind": kind, "raw": raw, "keep": keep}
        if pos > 0:
            item["removed_prefix"] = raw[:pos]
        tail = raw[pos + len(keep):]
        if tail:
            item["removed_suffix"] = tail
        trims.append(item)
        return copy.deepcopy(item)

    def remove_occurrence_override(self, record: Dict[str, Any]) -> None:
        key = (record["doc_id"], record["start"], record["end"], record["raw"])
        self.data["occurrence_overrides"] = [
            old for old in self.data.get("occurrence_overrides", [])
            if (old["doc_id"], old["start"], old["end"], old["raw"]) != key
        ]

    def occurrence_override_for(self, sample: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        key = (sample["doc_id"], sample["start"], sample["end"], sample["raw"])
        for old in self.data.get("occurrence_overrides", []):
            if (old["doc_id"], old["start"], old["end"], old["raw"]) == key:
                return copy.deepcopy(old)
        return None

    def save(self, path: str) -> None:
        # 覆盖前先备份上一版（映射含原文，备份保持当前密文/明文形态）
        backup_existing(path)
        # 映射含原文：默认 DPAPI 加密落盘（旧明文文件仍可读，写回自动迁移）
        secure_store.write_json(path, self.data, indent=2, sort_keys=True)
