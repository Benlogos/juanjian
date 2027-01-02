# -*- coding: utf-8 -*-
"""P0 案件级复核结果导出。敏感映射与脱敏说明严格分文件。

导出闸门（D1）：脱敏稿/说明命中「点名保留 / 疑似未脱敏 / 原值泄漏 / 启用规则残留」
时**默认阻断正式导出**；只有调用方显式传 ``force_unverified=True`` 才允许导出，
且文件、目录与清单显著标注 ``【未通过自检】``，只作本机复核用，不得外发。
"""
from __future__ import annotations

import fsutil

import datetime as dt
import hashlib
import json
import os
import re
from typing import Any, Dict

from case_adapter import core

#: 未通过自检时附加在目录/文件名/清单上的显著标记
UNVERIFIED_TAG = "【未通过自检】"
#: 强制导出默认落入的子目录名
FORCE_DIRNAME = "待复核导出"


class ExportBlockedError(ValueError):
    """预检未通过、正式导出被阻断。details 供界面展示逐项原因。"""

    def __init__(self, details: Dict[str, Any]) -> None:
        self.details = details
        self.total = details.get("total") or {}
        super().__init__(
            "导出被阻断：%s。如确需导出，请显式确认按“未通过自检”导出。"
            % (core.blocker_text(self.total) or "存在未通过自检项"))


def check_export(controller: Any) -> Dict[str, Any]:
    """只摇不改：渲染全部文书并汇总阻断项（导出口径与 export_case 完全一致）。"""
    if not controller.prepared:
        raise ValueError("没有可导出的复核案件")
    rendered, errors = [], []
    for document in controller.documents:
        try:
            rendered.append((document, controller.render(document.doc_id)))
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            errors.append({"doc_id": document.doc_id, "error": str(exc)})
    details = {"documents": [], "total": {}, "errors": errors}
    totals: Dict[str, int] = {}
    for document, result in rendered:
        blockers = core.report_blockers(result)
        for key, value in blockers.items():
            totals[key] = totals.get(key, 0) + int(value or 0)
        if any(blockers.values()):
            details["documents"].append({
                "doc_id": document.doc_id,
                "blockers": {k: v for k, v in blockers.items() if v},
                "text": core.blocker_text(blockers),
            })
    details["total"] = totals
    details["blocked"] = bool(details["documents"])
    details["_rendered"] = rendered
    return details


def _sha(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _atomic(path: str, text: str) -> None:
    fsutil.atomic_write_text(path, text, encoding="utf-8", newline="")


def _cell(value: Any) -> str:
    return re.sub(r"[\r\n]+", " ", str(value if value is not None else "")).replace("|", "\\|")


def _sensitive_map(controller: Any) -> str:
    registry = controller.engine.registry.data
    lines = [
        "# 案件级敏感映射（含原文，切勿外发）", "",
        "> 本文件包含原始姓名、变体、证件核对和出现级决定，等同敏感卷宗材料。", "",
        "## 主体与变体", "",
        "| 主体ID | 代号 | 规范名称 | 全部变体 | 角色 | 文档 | 出现级独立主体 |",
        "|---|---|---|---|---|---|---|",
    ]
    subjects = sorted(registry.get("subjects", {}).items(),
                      key=lambda item: item[1].get("created_order", 0))
    for subject_id, subject in subjects:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            _cell(subject_id), _cell(subject.get("code")), _cell(subject.get("canonical")),
            _cell("、".join(subject.get("variants") or [])),
            _cell("、".join(subject.get("roles") or [])),
            _cell("、".join(subject.get("documents") or [])),
            "是" if subject.get("occurrence_only") else "否",
        ))
    lines += ["", "## 组级复核决定", "",
              "| 左写法 | 右写法 | 决定 | 确认名称 |", "|---|---|---|---|"]
    for item in registry.get("review_decisions", []):
        lines.append("| %s | %s | %s | %s |" % (
            _cell(item.get("left")), _cell(item.get("right")),
            _cell(item.get("decision")), _cell(item.get("canonical") or "-"),
        ))
    lines += ["", "## 出现级覆盖", "",
              "| 文档 | 起点 | 终点 | 原写法 | 目标写法 | 目标主体 | 模式 |",
              "|---|---|---|---|---|---|---|"]
    for item in registry.get("occurrence_overrides", []):
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            _cell(item.get("doc_id")), item.get("start"), item.get("end"),
            _cell(item.get("raw")), _cell(item.get("target_variant")),
            _cell(item.get("target_subject_id") or "-"), _cell(item.get("target_mode")),
        ))
    return "\n".join(lines) + "\n"


def _safe_stem(value: str) -> str:
    stem = os.path.splitext(value or "reviewed.md")[0]
    return re.sub(r'[<>:"/\\|?*]+', "_", stem).strip(" .") or "reviewed"


def export_case(controller: Any, outdir: str,
                force_unverified: bool = False) -> Dict[str, Any]:
    """导出复核结果。

    默认要求预检通过（无点名保留/疑似/泄漏/启用规则残留，且本轮覆盖了全部
    敏感范围），否则抛 ``ExportBlockedError`` 阻断正式导出；显式传
    ``force_unverified=True`` 时允许写入待复核通道，并在文件名、清单与说明中
    显著标注 ``【未通过自检】``。

    成组写入：先落一份 status=exporting 的清单占位，全部写完再原子替换成最终
    清单；中途抛错会回滚本次写出的文件并恢复旧清单，绝不留「半截导出」。
    """
    if controller.candidates:
        raise ValueError("仍有 %d 项待确认候选，不能正式导出" % len(controller.candidates))
    check = check_export(controller)
    if check["blocked"] and not force_unverified:
        details = {k: v for k, v in check.items() if not k.startswith("_")}
        raise ExportBlockedError(details)
    rendered = check["_rendered"]
    totals = dict(check["total"] or {})
    os.makedirs(outdir, exist_ok=True)
    manifest_path = os.path.join(outdir, "导出清单.json")
    old_manifest = None
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as handle:
                old_manifest = handle.read()
        except OSError:
            old_manifest = None
    manifest: Dict[str, Any] = {
        "created_at": dt.datetime.now().astimezone().isoformat(),
        "status": "exporting",
        "documents": [],
        "errors": list(check["errors"]),
        "sensitive_mapping": "",
        "forced_unverified": False,
        "unverified_tag": UNVERIFIED_TAG,
        "blockers": {k: v for k, v in totals.items() if v},
        "warning": "",
        "privacy": "目录内含敏感映射，不得整体外发",
    }
    written: list = []
    backups: Dict[str, str] = {}

    def _remember(path):
        """覆盖同名旧文件前记一份原文，回滚时原样还回去。"""
        if path not in backups and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    backups[path] = handle.read()
            except OSError:
                pass

    def _drop(paths):
        for path in paths:
            try:
                if path in backups:
                    _atomic(path, backups[path])
                elif os.path.isfile(path):
                    os.remove(path)
            except OSError:
                pass
            if path in written:
                written.remove(path)

    try:
        # 先占位：导出中途崩溃/断电时，目录里看到的是 status=exporting 的清单，
        # 而不是一份旧清单配着半套新稿。
        _atomic(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2))
        used_stems = set()
        for document, result in rendered:
            doc_paths: list = []
            try:
                stem = _safe_stem(result.safe_source or document.doc_id)
                if stem in used_stems:
                    stem += "_" + _sha(document.doc_id)[:8]
                used_stems.add(stem)
                blockers = core.report_blockers(result)
                doc_blocked = any(blockers.values())
                tag = UNVERIFIED_TAG if doc_blocked else ""
                mode = getattr(result, "mode", "redact") or "redact"
                if mode == "mark":
                    main_path = os.path.join(outdir, stem + ".标注" + tag + ".md")
                    note_path = os.path.join(outdir, stem + ".标注说明" + tag + ".md")
                else:
                    kind = "仅主体" if mode == "entity" else "标准"
                    main_path = os.path.join(outdir, stem + ".脱敏-" + kind + tag + ".md")
                    note_path = os.path.join(outdir, stem + ".脱敏说明-" + kind + tag + ".md")
                note = core.build_report(result)
                _remember(main_path)
                _atomic(main_path, result.text)
                doc_paths.append(main_path)
                written.append(main_path)
                _remember(note_path)
                _atomic(note_path, note)
                doc_paths.append(note_path)
                written.append(note_path)
                with open(main_path, encoding="utf-8") as handle:
                    verified = handle.read()
                if verified != result.text:
                    raise IOError("脱敏稿写出后校验不一致")
                manifest["documents"].append({
                    "doc_id": document.doc_id,
                    "source_sha256": _sha(document.text),
                    "main": main_path,
                    "note": note_path,
                    "main_sha256": _sha(result.text),
                    "note_sha256": _sha(note),
                    "entities": len(result.entities),
                    "replacements": sum(result.stats.values()),
                    "leaks": len(result.leaks),
                    "residual_hard": len(result.residual_hard),
                    "blockers": {k: v for k, v in blockers.items() if v},
                    "scope_gaps": core.scope_gaps(result),
                    "forced_unverified": bool(doc_blocked),
                    "status": "unverified_forced" if doc_blocked else "verified",
                })
            except Exception as exc:
                # 这一篇中途失败：撤掉它已经写出的半个文件，避免留下没清单的成品。
                _drop(doc_paths)
                manifest["errors"].append({"doc_id": document.doc_id, "error": str(exc)})
        map_path = os.path.join(outdir, "案件级敏感映射.md")
        sensitive = _sensitive_map(controller)
        _remember(map_path)
        _atomic(map_path, sensitive)
        written.append(map_path)
        manifest["sensitive_mapping"] = map_path
        manifest["sensitive_mapping_sha256"] = _sha(sensitive)
        manifest["registry_snapshot_sha256"] = _sha(json.dumps(
            controller.engine.registry.data, ensure_ascii=False, sort_keys=True))
        any_forced = any(doc.get("forced_unverified") for doc in manifest["documents"])
        manifest["forced_unverified"] = bool(any_forced)
        if any_forced:
            manifest["warning"] = (
                "本目录为未通过自检的手动导出（%s）：文件名/清单已标注%s，"
                "仅限本机复核，不得外发。" % (core.blocker_text(totals), UNVERIFIED_TAG))
        if manifest["errors"]:
            manifest["status"] = "partial"
        elif any_forced:
            manifest["status"] = "forced_unverified"
        elif any(doc["leaks"] or doc["residual_hard"] for doc in manifest["documents"]):
            manifest["status"] = "completed_with_known_residuals"
        else:
            manifest["status"] = "verified"
        _atomic(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2))
    except Exception:
        # 整体失败：删掉本次写出的所有文件，恢复旧清单（没有旧清单就删占位），
        # 让目录回到导出之前的样子。
        _drop(tuple(written))
        try:
            if old_manifest is not None:
                _atomic(manifest_path, old_manifest)
            elif os.path.isfile(manifest_path):
                os.remove(manifest_path)
        except OSError:
            pass
        raise
    return manifest
