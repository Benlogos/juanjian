# -*- coding: utf-8 -*-
"""案件级脱敏适配层：在独立复核窗口内复用原引擎的抽取与替换。

复核台为单窗口单线程进程；默认 desensitize() 行为不变，扩展点仅在渲染调用期间生效并恢复。
"""
from __future__ import annotations

import os
import sys
import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

ROOT = os.environ.get("JUANJIAN_ROOT") or os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desensitize_core as core  # noqa: E402  (sys.path 调整后导入)
from entity_resolution import CaseRegistry, EntityResolver  # noqa: E402


@dataclass
class CaseDocument:
    doc_id: str
    text: str
    opts: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PreparedCase:
    documents: List[CaseDocument]
    groups: List[Any]
    review_candidates: List[Dict[str, Any]]
    confirmed_candidates: List[Dict[str, Any]]
    doc_entities: Dict[str, List[Any]]
    registry: CaseRegistry

    def entity_for(self, doc_id: str, raw: str) -> Optional[Any]:
        for entity in self.doc_entities.get(doc_id, []):
            if entity.raw == raw or raw in entity.aliases:
                return entity
        return None


class CaseEngine:
    """先整案 prepare，再逐文档 render；不能边渲染边归并。"""

    def __init__(self, registry_path: Optional[str] = None) -> None:
        self.registry_path = registry_path
        self.registry = CaseRegistry.load(registry_path)
        self._extraction_cache: Dict[Any, List[Any]] = {}

    def _cache_key(self, document: CaseDocument) -> Any:
        opts = document.opts or {}
        fingerprint = repr((
            opts.get("mode") or "redact",
            bool(opts.get("mask_judicial")),
            bool(opts.get("mask_gov")),
            self._manual_from_opts(opts),
            opts.get("model_candidates") or [],
        ))
        digest = hashlib.sha256(document.text.encode("utf-8")).hexdigest()
        return document.doc_id, digest, fingerprint

    @staticmethod
    def _manual_from_opts(opts: Dict[str, Any]) -> List[Dict[str, str]]:
        manual = opts.get("manual")
        if manual is not None:
            return manual
        return (
            [{"term": t, "action": "mask"} for t in (opts.get("extra_terms") or [])]
            + [{"term": t, "action": "keep"} for t in (opts.get("keep") or [])]
        )

    def prepare(
        self,
        documents: List[CaseDocument],
        manual_merge_groups: Optional[List[List[str]]] = None,
        manual_separate_pairs: Optional[List[List[str]]] = None,
    ) -> PreparedCase:
        if not documents:
            raise ValueError("至少提供一份文档")
        resolver = EntityResolver()
        for document in documents:
            opts = dict(document.opts or {})
            mode = opts.get("mode") or "redact"
            if mode == "manual":
                raise NotImplementedError("P0 实验暂不接入纯自定义模式")
            cache_key = self._cache_key(document)
            entities = self._extraction_cache.get(cache_key)
            if entities is None:
                entities = core.extract_entities(
                    document.text,
                    mask_judicial=bool(opts.get("mask_judicial")),
                    mask_gov=bool(opts.get("mask_gov")),
                    manual=self._manual_from_opts(opts),
                    model_candidates=opts.get("model_candidates") or [],
                )
                self._extraction_cache[cache_key] = entities
            if opts.get("recall_v2"):
                from review_recall import apply_high_recall
                entities, _applied = apply_high_recall(document.text, entities)
            resolver.add_document(document.doc_id, document.text, entities)
        available_raws = {key[1] for key in resolver.profiles}
        saved_merges = []
        for item in self.registry.data.get("review_decisions", []):
            if item.get("decision") != "merge":
                continue
            if not {item["left"], item["right"]} <= available_raws:
                continue
            merge_group = [item["left"], item["right"]]
            canonical = item.get("canonical") or ""
            if canonical in available_raws:
                merge_group.append(canonical)
            saved_merges.append(merge_group)
        saved_separates = self.registry.review_pairs("separate")
        merges = saved_merges + list(manual_merge_groups or [])
        separates = saved_separates + list(manual_separate_pairs or [])
        groups, review, doc_entities = resolver.resolve(merges, separates)
        identity_done = {
            (item.get("kind") or "person", item["left"], item["right"])
            for item in self.registry.data.get("review_decisions", [])
            if item.get("decision") == "identity_same"
        }
        review = [item for item in review
                  if not (item.get("status") == "split_review"
                          and (item["kind"], item["left"], item["right"]) in identity_done)]
        confirmed = resolver.confirmed_reviews(
            self.registry.data.get("review_decisions", [])
        )
        self.registry.sync(groups)
        document_map = {document.doc_id: document for document in documents}
        templates = {id(entity.p0_group): entity
                     for entities in doc_entities.values() for entity in entities}
        for group in groups:
            canonical = getattr(group, "review_canonical", "") or ""
            if not canonical:
                continue
            for document in documents:
                if canonical not in document.text or document.doc_id in group.documents:
                    continue
                template = templates.get(id(group))
                if template is None:
                    continue
                pos = document.text.find(canonical)
                entity = type(template)(
                    canonical,
                    role=group.primary_role,
                    kind=group.kind,
                    page=core._page_at(core.page_index(document.text), pos),
                    source="confirmed_name",
                )
                entity.aliases = set(group.forms) - {canonical}
                entity.fixed = group.fixed
                entity.p0_group = group
                entity.p0_evidence = list(group.evidence)
                entity.p0_canonical = canonical
                doc_entities[document.doc_id].append(entity)
                templates[id(group)] = template
        for doc_id, entities in doc_entities.items():
            text = document_map[doc_id].text
            for entity in entities:
                canonical = getattr(entity.p0_group, "review_canonical", "") or ""
                if canonical and canonical in text and canonical != entity.raw:
                    entity.aliases.add(canonical)
            entities.sort(key=lambda e: text.find(e.raw) if e.raw in text else 10 ** 9)
        for entities in doc_entities.values():
            for entity in entities:
                group = entity.p0_group
                entity.alias = "" if entity.fixed else group.code
                entity.p0_canonical = getattr(group, "review_canonical", entity.p0_canonical)
        if self.registry_path:
            self.registry.save(self.registry_path)
        return PreparedCase(
            documents=documents,
            groups=groups,
            review_candidates=review,
            confirmed_candidates=confirmed,
            doc_entities=doc_entities,
            registry=self.registry,
        )

    def record_review_decision(
        self, candidate: Dict[str, Any], decision: str,
        canonical: Optional[str] = None,
    ) -> None:
        if candidate.get("status") == "split_review" and decision != "identity_same":
            raise NotImplementedError("证件核对组只能先确认同一主体，或在具体出现位置新建主体")
        self.registry.set_review_decision(
            candidate.get("kind") or "person",
            candidate["left"],
            candidate["right"],
            decision,
            canonical=canonical,
        )
        if self.registry_path:
            self.registry.save(self.registry_path)

    @staticmethod
    def _clone_entity(entity: Any) -> Any:
        clone = type(entity)(
            entity.raw,
            role=entity.role,
            kind=entity.kind,
            page=entity.page,
            source=entity.source,
        )
        clone.aliases = set(entity.aliases)
        clone.fixed = entity.fixed
        clone.alias = entity.alias
        clone.p0_group = entity.p0_group
        clone.p0_evidence = list(entity.p0_evidence)
        clone.p0_canonical = entity.p0_canonical
        return clone

    @staticmethod
    def _keep_preassigned_codes(entities: List[Any]) -> List[Any]:
        # 原 assign_codes 还会派生机构简称；保留这部分，但不能重编稳定代号。
        for entity in entities:
            if entity.kind == "org":
                entity.aliases |= core._strip_org(entity.raw)
        return entities

    def _subject_trims(self) -> Dict[tuple, str]:
        out: Dict[tuple, str] = {}
        for item in self.registry.data.get("subject_trims", []) or []:
            kind = str(item.get("kind") or "")
            raw = str(item.get("raw") or "")
            keep = str(item.get("keep") or "")
            if kind and raw and len(keep) >= 2 and keep != raw and keep in raw:
                out[(kind, raw)] = keep
        return out

    @staticmethod
    def _apply_subject_trims(entity: Any, trims: Dict[tuple, str]) -> None:
        """把被裁剪写法的有效匹配形式换成保留段，原前缀不再被整体替换。"""
        forms = {entity.raw} | set(entity.aliases or ())
        effective = set()
        changed = False
        for form in forms:
            if not form:
                continue
            mapped = trims.get((entity.kind, form), form)
            if mapped != form:
                changed = True
            if mapped:
                effective.add(mapped)
        if not changed or not effective:
            return
        new_raw = trims.get((entity.kind, entity.raw), entity.raw)
        if new_raw not in effective:
            new_raw = max(effective, key=len)
        entity.raw = new_raw
        entity.aliases = effective - {new_raw}

    def render(self, prepared: PreparedCase, doc_id: str) -> Any:
        document = next((d for d in prepared.documents if d.doc_id == doc_id), None)
        if document is None:
            raise KeyError("未知文档 ID: %s" % doc_id)
        opts = dict(document.opts or {})
        opts.setdefault("source", doc_id + ".md")
        trims = self._subject_trims()
        originals = [self._clone_entity(e) for e in prepared.doc_entities.get(doc_id, [])]
        if trims:
            for entity in originals:
                self._apply_subject_trims(entity, trims)

        def extract_hook(*_args: Any, **_kwargs: Any) -> List[Any]:
            return [self._clone_entity(e) for e in originals]

        def target_code(target_variant: str) -> str:
            for group in prepared.groups:
                if (target_variant in group.variants or target_variant in group.forms
                        or getattr(group, "review_canonical", "") == target_variant):
                    return group.code
            for subject in self.registry.data.get("subjects", {}).values():
                if target_variant in (subject.get("variants") or []):
                    return subject.get("code") or ""
            return ""

        def resolve_hook(spans: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            resolved = core._resolve_spans(spans)
            overrides = {
                (item["start"], item["end"]): item
                for item in self.registry.data.get("occurrence_overrides", [])
                if item.get("doc_id") == doc_id
            }
            for span in resolved:
                item = overrides.get((span["s"], span["e"]))
                if not item or document.text[span["s"]:span["e"]] != item["raw"]:
                    continue
                subject_id = item.get("target_subject_id") or ""
                if subject_id:
                    code = (self.registry.data.get("subjects", {}).get(subject_id) or {}).get("code") or ""
                else:
                    code = target_code(item["target_variant"])
                if not code:
                    continue
                span["code"] = code
                span["repl"] = ""
                span["p0_occurrence_override"] = item["target_variant"]
            return resolved

        # 走 desensitize 的原生扩展点，不再猴补丁替换模块函数
        return core.desensitize(
            document.text, opts,
            extract=extract_hook,
            assign=self._keep_preassigned_codes,
            resolve=resolve_hook,
        )

    def render_all(self, prepared: PreparedCase) -> Dict[str, Any]:
        return {document.doc_id: self.render(prepared, document.doc_id)
                for document in prepared.documents}
