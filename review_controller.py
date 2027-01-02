# -*- coding: utf-8 -*-
"""P0 复核台控制器：所有决策逻辑都可脱离 Tkinter 测试。"""
from __future__ import annotations

import os
import difflib
import time
import hashlib
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from case_adapter import CaseDocument, CaseEngine


class ReviewController:
    def __init__(self, registry_path: Optional[str] = None, recorder: Any = None) -> None:
        self.engine = CaseEngine(registry_path)
        self.recorder = recorder
        self.documents: List[CaseDocument] = []
        self.prepared = None
        self.dirty = False

    @property
    def registry_path(self) -> str:
        return self.engine.registry_path or ""

    @property
    def candidates(self) -> List[Dict[str, Any]]:
        return list(self.prepared.review_candidates) if self.prepared else []

    @property
    def confirmed_candidates(self) -> List[Dict[str, Any]]:
        return list(self.prepared.confirmed_candidates) if self.prepared else []

    @property
    def all_candidates(self) -> List[Dict[str, Any]]:
        return self.candidates + self.confirmed_candidates

    @property
    def decision_count(self) -> int:
        return len(self.engine.registry.data.get("review_decisions", []))

    def stats(self) -> Dict[str, int]:
        counts = Counter(item["status"] for item in self.candidates)
        return {
            "pending": len(self.candidates),
            "review": counts.get("review", 0),
            "blocked": counts.get("blocked", 0),
            "split_review": counts.get("split_review", 0),
            "decisions": self.decision_count,
            "confirmed": len(self.confirmed_candidates),
            "documents": len(self.documents),
        }

    @staticmethod
    def documents_from_paths(paths: List[str]) -> List[CaseDocument]:
        documents: List[CaseDocument] = []
        used: Dict[str, int] = {}
        for path in paths:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            stem = os.path.splitext(os.path.basename(path))[0]
            used[stem] = used.get(stem, 0) + 1
            doc_id = stem if used[stem] == 1 else "%s_%d" % (stem, used[stem])
            documents.append(CaseDocument(
                doc_id=doc_id,
                text=text,
                opts={"level": "standard", "source": os.path.basename(path)},
            ))
        return documents

    def set_documents(self, documents: List[CaseDocument]) -> None:
        self.documents = list(documents)
        if self.recorder:
            self.recorder.record("documents_loaded", documents=[{
                "doc_id": d.doc_id,
                "chars": len(d.text),
                "sha256": hashlib.sha256(d.text.encode("utf-8")).hexdigest(),
            } for d in self.documents])
        self.prepare("documents_loaded")

    def prepare(self, reason: str = "recalculate") -> None:
        if not self.documents:
            self.prepared = None
            return
        self.prepared = self.engine.prepare(self.documents)
        if self.recorder:
            self.recorder.record_prepared(self, reason)

    def decide(
        self, candidate: Dict[str, Any], decision: str,
        canonical: Optional[str] = None,
    ) -> None:
        if candidate not in self.all_candidates:
            raise ValueError("候选已过期，请先刷新")
        started = time.monotonic()
        before = self.candidate_codes(candidate)
        self.engine.record_review_decision(candidate, decision, canonical=canonical)
        self.prepare("group_decision")
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record(
                "group_decision",
                left=candidate["left"], right=candidate["right"],
                decision=decision, canonical=canonical,
                before_codes=before, after_codes=self.candidate_codes(candidate),
                elapsed_seconds=round(time.monotonic() - started, 4),
                **self.recorder.prepared_summary(self),
            )

    def save_registry(self, path: str) -> None:
        self.engine.registry.save(path)
        self.engine.registry_path = path
        self.dirty = False
        if self.recorder:
            self.recorder.record("registry_saved", path=path,
                                 **self.recorder.prepared_summary(self))

    def load_registry(self, path: str) -> None:
        # 打开已有映射时不在 prepare 阶段回写；等用户做决策或显式保存。
        engine = CaseEngine(path)
        engine.registry_path = None
        self.engine = engine
        self.prepare("registry_loaded")
        engine.registry_path = path
        self.dirty = False
        if self.recorder:
            self.recorder.record("registry_loaded", path=path,
                                 **self.recorder.prepared_summary(self))

    def restore_registry(self, backup_path: str, target_path: Optional[str] = None) -> None:
        """从备份载入映射（只改内存，保存路径仍指回原映射；保存后才会覆盖原文件）。"""
        if not backup_path or not os.path.isfile(backup_path):
            raise ValueError("备份文件不存在：%s" % backup_path)
        target = target_path or self.registry_path
        engine = CaseEngine(backup_path)
        engine.registry_path = None
        self.engine = engine
        self.prepare("registry_restored")
        engine.registry_path = target
        self.dirty = True
        if self.recorder:
            self.recorder.record("registry_restored", backup=backup_path,
                                 target=target or "",
                                 **self.recorder.prepared_summary(self))

    def code_for(self, doc_id: str, raw: str) -> str:
        if not self.prepared:
            return ""
        entity = self.prepared.entity_for(doc_id, raw)
        return getattr(entity, "alias", "") if entity else ""

    def candidate_codes(self, candidate: Dict[str, Any]) -> Tuple[List[str], List[str]]:
        left_codes, right_codes = set(), set()
        for document in self.documents:
            left = self.code_for(document.doc_id, candidate["left"])
            right = self.code_for(document.doc_id, candidate["right"])
            if left:
                left_codes.add(left)
            if right:
                right_codes.add(right)
        return sorted(left_codes), sorted(right_codes)

    def subject_trim(self, kind: str, raw: str) -> Optional[Dict[str, Any]]:
        if not self.prepared:
            return None
        return self.engine.registry.subject_trim_for(kind, raw)

    @staticmethod
    def guess_subject_keep(raw: str, kind: str = "org") -> str:
        """给裁剪对话框一个初始建议：取常见叙述动作词之后的部分。"""
        raw = (raw or "").strip()
        if not raw or kind == "person":
            return raw
        for sep in ("入住", "到达", "前往", "抵达", "来到", "住在", "赴", "到", "至", "在", "于"):
            idx = raw.rfind(sep)
            if idx >= 0:
                keep = raw[idx + len(sep):].strip(" ，,。；;：:")
                if len(keep) >= 2 and keep != raw:
                    return keep
        return raw

    def set_subject_trims(self, items: List[Tuple[str, str, str]]) -> List[Dict[str, Any]]:
        """批量保存/清除前缀裁剪规则；随后重新计算视图（不改变归并关系）。"""
        changed = []
        for kind, raw, keep in list(items or []):
            record = self.engine.registry.set_subject_trim(kind, raw, keep)
            if record:
                changed.append(record)
        if self.documents:
            self.prepare("subject_trim")
        elif self.registry_path:
            self.engine.registry.save(self.registry_path)
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record(
                "subject_trims_set",
                trims=changed,
                items=[{"kind": k, "raw": r, "keep": v} for k, r, v in list(items or [])],
            )
        return changed

    def name_suggestions(self, candidate: Dict[str, Any], limit: int = 8) -> List[str]:
        if not self.prepared:
            return []
        excluded = {candidate["left"], candidate["right"]}
        scored: Dict[str, Tuple[float, int, int]] = {}
        for group in self.prepared.groups:
            if group.kind != "person":
                continue
            for profile in group.profiles:
                name = profile.raw
                if name in excluded:
                    continue
                score = max(
                    difflib.SequenceMatcher(None, name, candidate["left"]).ratio(),
                    difflib.SequenceMatcher(None, name, candidate["right"]).ratio(),
                )
                if name[0] in (candidate["left"][0], candidate["right"][0]):
                    score += 0.08
                if score < 0.45:
                    continue
                scored[name] = (score, profile.occurrence_count, len(name))
        return sorted(scored, key=lambda name: scored[name], reverse=True)[:limit]

    def _group_for_variant(self, raw: str) -> Optional[Any]:
        if not self.prepared:
            return None
        for group in self.prepared.groups:
            if (raw in group.variants or raw in group.forms
                    or getattr(group, "review_canonical", "") == raw):
                return group
        return None

    def occurrence_state(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        override = self.engine.registry.occurrence_override_for(sample)
        target_code = ""
        if override:
            subject_id = override.get("target_subject_id") or ""
            if subject_id:
                target_code = (self.engine.registry.data.get("subjects", {}).get(subject_id) or {}).get("code") or ""
            else:
                group = self._group_for_variant(override["target_variant"])
                target_code = getattr(group, "code", "") if group else ""
        return {
            "override": override,
            "target_code": target_code,
            "group_code": self.code_for(sample["doc_id"], sample["raw"]),
        }

    def set_occurrence_override(self, sample: Dict[str, Any], target_variant: str) -> None:
        document = next((d for d in self.documents if d.doc_id == sample["doc_id"]), None)
        if document is None or document.text[sample["start"]:sample["end"]] != sample["raw"]:
            raise ValueError("原文位置已变化，不能应用这次出现级改派")
        target_group = self._group_for_variant(target_variant)
        if target_group is None:
            raise ValueError("目标名称尚未形成可识别主体，请先通过组级确认建立")
        current_entity = self.prepared.entity_for(sample["doc_id"], sample["raw"])
        current_group = getattr(current_entity, "p0_group", None)
        same_group = current_group is not None and target_group.subject_id == current_group.subject_id
        record = {
            "doc_id": sample["doc_id"],
            "start": sample["start"],
            "end": sample["end"],
            "raw": sample["raw"],
            "kind": sample.get("kind") or "person",
            "target_variant": target_variant,
            "target_subject_id": target_group.subject_id,
            "target_mode": "same_group_name" if same_group else "cross_group_subject",
        }
        self.engine.registry.set_occurrence_override(record)
        if self.registry_path:
            self.engine.registry.save(self.registry_path)
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record("occurrence_override_set", **record)

    def create_independent_occurrence(self, sample: Dict[str, Any]) -> Dict[str, Any]:
        subject_id, subject = self.engine.registry.create_occurrence_subject(
            sample.get("kind") or "person", sample.get("role") or "姓名",
            sample["doc_id"], sample["raw"],
        )
        record = {
            "doc_id": sample["doc_id"], "start": sample["start"], "end": sample["end"],
            "raw": sample["raw"], "kind": sample.get("kind") or "person",
            "target_variant": sample["raw"], "target_subject_id": subject_id,
            "target_mode": "new_independent_subject",
        }
        self.engine.registry.set_occurrence_override(record)
        if self.registry_path:
            self.engine.registry.save(self.registry_path)
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record("occurrence_override_set", **record)
        return subject

    def occurrence_subject_options(self, sample: Dict[str, Any]) -> List[Dict[str, str]]:
        return [
            {"subject_id": sid, "code": subject.get("code") or ""}
            for sid, subject in self.engine.registry.data.get("subjects", {}).items()
            if subject.get("occurrence_only") and sample["raw"] in (subject.get("variants") or [])
        ]

    def assign_occurrence_subject(self, sample: Dict[str, Any], subject_id: str) -> None:
        subject = self.engine.registry.data.get("subjects", {}).get(subject_id)
        if not subject or not subject.get("occurrence_only"):
            raise ValueError("目标不是出现级独立主体")
        record = {
            "doc_id": sample["doc_id"], "start": sample["start"], "end": sample["end"],
            "raw": sample["raw"], "kind": sample.get("kind") or "person",
            "target_variant": sample["raw"], "target_subject_id": subject_id,
            "target_mode": "existing_independent_subject",
        }
        self.engine.registry.set_occurrence_override(record)
        if self.registry_path:
            self.engine.registry.save(self.registry_path)
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record("occurrence_override_set", **record)

    def clear_occurrence_override(self, sample: Dict[str, Any]) -> None:
        previous = self.engine.registry.occurrence_override_for(sample)
        self.engine.registry.remove_occurrence_override(sample)
        if previous and previous.get("target_subject_id"):
            self.engine.registry.remove_occurrence_subject_if_unused(previous["target_subject_id"])
        if self.registry_path:
            self.engine.registry.save(self.registry_path)
        self.dirty = not bool(self.registry_path)
        if self.recorder:
            self.recorder.record("occurrence_override_cleared",
                                 doc_id=sample["doc_id"], start=sample["start"],
                                 end=sample["end"], raw=sample["raw"])

    def render(self, doc_id: str) -> Any:
        if not self.prepared:
            raise ValueError("请先载入卷宗")
        started = time.monotonic()
        if self.recorder:
            self.recorder.record("preview_started", doc_id=doc_id)
        try:
            result = self.engine.render(self.prepared, doc_id)
        except Exception as exc:  # 兜底：刷新/绘制失败不阻断响应
            if self.recorder:
                self.recorder.record("preview_error", doc_id=doc_id, error=str(exc))
            raise
        if self.recorder:
            self.recorder.record(
                "preview_finished", doc_id=doc_id,
                elapsed_seconds=round(time.monotonic() - started, 4),
                entities=len(result.entities), replacements=sum(result.stats.values()),
                leaks=len(result.leaks), residual_hard=len(result.residual_hard),
            )
        return result
