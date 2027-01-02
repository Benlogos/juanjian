# -*- coding: utf-8 -*-
"""真实卷宗 P0 试验记录器。输出包含敏感信息，只能写本地私密试验目录。

【容错】试验记录是旁路：写盘失败（磁盘满 / DPAPI 不可用 / 文件锁超时）只能
记到 ``last_error``，**不能把复核主流程打断**（第二轮审查 P3-2：record()/
record_prepared() 未捕获异常时 decide() 会在已落决策后抛错，界面报失败、dirty
也不更新）。所有方法内部吞掉异常并留存最后一条错误。"""
from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from collections import Counter
from typing import Any, Dict

import secure_store


class TrialRecorder:
    def __init__(self, trial_dir: str) -> None:
        self.trial_dir = os.path.abspath(trial_dir)
        self.reports_dir = os.path.join(self.trial_dir, "reports")
        os.makedirs(self.reports_dir, exist_ok=True)
        self.events_path = os.path.join(self.reports_dir, "events.jsonl")
        self.session_id = uuid.uuid4().hex
        self.prepare_count = 0
        #: 最近一条写入错误（空串 = 一切正常）；供界面/诊断读取，不抛出
        self.last_error = ""

    def _note_error(self, exc: Exception) -> None:
        self.last_error = "%s: %s" % (type(exc).__name__, exc)

    @staticmethod
    def _now() -> str:
        return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")

    def record(self, event: str, **data: Any) -> None:
        """追加一条事件；写失败只记 last_error，绝不打断调用方。"""
        try:
            row = {
                "timestamp": self._now(),
                "session_id": self.session_id,
                "event": event,
                **data,
            }
            # 事件与快照含候选原文/写法：走 secure_store（默认 DPAPI 密文）
            secure_store.append_jsonl(
                self.events_path, json.dumps(row, ensure_ascii=False, default=str))
        except (OSError, TypeError, ValueError) as exc:  # 兜底：保存/写入失败不阻断主流程
            self._note_error(exc)

    def snapshot(self, name: str, data: Any) -> str:
        path = os.path.join(self.reports_dir, name + ".json")
        try:
            secure_store.write_json(path, data, indent=2, default=str)
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._note_error(exc)
        return path

    def prepared_summary(self, controller: Any) -> Dict[str, Any]:
        stats = controller.stats()
        kind_counts = Counter()
        if controller.prepared:
            for group in controller.prepared.groups:
                kind_counts[group.kind] += 1
        return {
            **stats,
            "groups_by_kind": dict(kind_counts),
            "occurrence_overrides": len(
                controller.engine.registry.data.get("occurrence_overrides", [])
            ),
            "cache_entries": len(controller.engine._extraction_cache),
        }

    def record_prepared(self, controller: Any, reason: str) -> None:
        try:
            self.prepare_count += 1
            summary = self.prepared_summary(controller)
            self.record("prepared", reason=reason, **summary)
            if self.prepare_count == 1 and controller.prepared:
                initial_path = os.path.join(self.reports_dir, "initial_candidates.json")
                if not os.path.exists(initial_path):
                    self.snapshot("initial_candidates", {
                        "summary": summary,
                        "pending": controller.candidates,
                        "confirmed": controller.confirmed_candidates,
                    })
        except Exception as exc:  # 兜底：保存/写入失败不阻断主流程
            self._note_error(exc)

    def finalize(self, controller: Any, status: str) -> None:
        try:
            summary = self.prepared_summary(controller)
            self.record("session_finalized", status=status, **summary)
            self.snapshot("latest_session_summary", {
                "session_id": self.session_id,
                "timestamp": self._now(),
                "status": status,
                "summary": summary,
                "registry_path": controller.registry_path,
            })
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            self._note_error(exc)
