# -*- coding: utf-8 -*-
"""脱敏选项快照、预览代际判定、后台 worker 事件（Qt-free / 无 Tk）。

展示层在主线程做两件事：
  1. 把界面状态压成纯数据 opts（``build_desens_opts``）；
  2. 消费 `desens_q` 时按代际/选项指纹判断结果是否过期（``preview_result_decision``）。
worker 只读文件、调脱敏引擎、往队列丢事件，不碰任何 Tk/Qt 变量。
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple


def opts_fingerprint(opts: Any) -> str:
    """脱敏选项指纹：异步预览校验「结果对应的是哪份选项」。"""
    try:
        raw = json.dumps(opts, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):  # 兜底：异常降级，继续后续流程
        raw = repr(opts)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]


def build_desens_opts(*, level: str, enable: Dict[str, Any],
                      d_keep: Optional[List[Dict[str, Any]]] = None,
                      d_terms: Optional[List[str]] = None,
                      mask_judicial: bool = False, mask_gov: bool = False,
                      gen_map: bool = False, source: str = "",
                      model_candidates: Optional[List[Any]] = None) -> Dict[str, Any]:
    """把界面单选/勾选状态翻成 desensitize_core 的 opts（纯函数）。

    模式：mark / entity / manual（自定义）/ hard / soft / keep。
    manual = 手工保留/指定清单 + 自定义词输入框（冲突时以手工清单为准）。
    """
    custom = level == "manual"
    if level in ("mark", "entity"):
        mode, lv = level, "soft"
    elif custom:
        mode, lv = "redact", "keep"
    else:
        mode, lv = "redact", level
    manual = [dict(m) for m in (d_keep or [])]
    have = {m.get("term") for m in manual}
    for term in d_terms or []:
        if term and term not in have:
            manual.append({"term": term, "action": "mask", "repl": ""})
    return {
        "enable": dict(enable or {}),
        "mode": mode,
        "level": lv,
        "custom": custom,
        "manual": manual,
        "mask_judicial": bool(mask_judicial),
        "mask_gov": bool(mask_gov),
        "gen_map": bool(gen_map),
        "source": source,
        "model_candidates": list(model_candidates or []),
    }


def run_preview_worker(path: str, opts: Dict[str, Any], req_id: int, sig: str,
                       out_q: Any, *,
                       desens_module: Any = None,
                       log_fn: Optional[Callable[..., None]] = None) -> None:
    """预览 worker：读文件 → 脱敏 → 丢 ("preview", res, path, req_id, sig)。

    异常丢 ("preview_fail", msg, req_id) + ("idle", req_id)。不碰 UI。
    """
    des = desens_module
    if des is None:
        import desensitize_core as des  # type: ignore[no-redef]
    log = log_fn or (lambda *_a, **_k: None)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
        res = des.desensitize(txt, opts)
        out_q.put(("preview", res, path, req_id, sig))
    except Exception as exc:
        log("预览失败: " + repr(exc), "err")
        out_q.put(("preview_fail", str(exc), req_id))
        out_q.put(("idle", req_id))


def preview_result_decision(item: Tuple[Any, ...], *, current_req_id: Any,
                            target_path: Optional[str],
                            current_sig_fn: Callable[[str], str]) -> Tuple[str, Any]:
    """判定一条预览结果该怎么处理：('stale'|'recompute'|'show', payload)。

    - 请求代际不是最新 → stale；
    - 选项在计算期间被改过（且是当前预览目标）→ recompute，由调用方按新选项重算；
    - 否则 show。
    """
    res, path = item[1], item[2]
    req = item[3] if len(item) > 3 else None
    sig = item[4] if len(item) > 4 else None
    if req is not None and req != current_req_id:
        return "stale", None
    if sig is not None and path == target_path:
        try:
            cur_sig = current_sig_fn(path)
        except Exception:  # 兜底：异常降级，继续后续流程
            cur_sig = sig
        if cur_sig != sig:
            return "recompute", path
    return "show", (res, path)


def run_desens_worker(plans: List[Tuple[str, Optional[Dict[str, Any]]]],
                      outdir_cfg: Optional[str], out_q: Any, *,
                      desens_module: Any = None, core_module: Any = None,
                      log_fn: Optional[Callable[..., None]] = None) -> int:
    """批量脱敏 worker：plans 是在主线程快照好的 [(path, opts)]。返回成功数。"""
    des = desens_module
    if des is None:
        import desensitize_core as des  # type: ignore[no-redef]
    if core_module is None:
        import mineru_core as core_module  # type: ignore[no-redef]
    log = log_fn or (lambda *_a, **_k: None)
    ok_n = 0
    for path, opts in plans:
        out_q.put(("status", path, "脱敏中"))
        try:
            if opts is None:
                raise ValueError("脱敏选项快照失败")
            out = des.run_file(path, opts=opts, outdir=outdir_cfg)
            core_module.remember_output_dir(outdir_cfg or os.path.dirname(path))
            ok_n += 1
            out_q.put(("status", path, "完成"))
            out_q.put(("stat", os.path.basename(path), out))
        except Exception as exc:
            log("脱敏失败: " + os.path.basename(path) + " " + repr(exc), "err")
            out_q.put(("status", path, "失败"))
    out_q.put(("done", ok_n, len(plans)))
    return ok_n


def update_file_status(files: List[Dict[str, Any]], path: str, status: str) -> bool:
    """把队列里某路径的状态写回列表（返回是否有变化）。"""
    changed = False
    for f in files:
        if f.get("path") == path:
            f["status"] = status
            changed = True
    return changed


def format_stat_messages(name: str, out: Dict[str, Any]) -> List[Tuple[str, str]]:
    """批量脱敏完成后要写进运行日志的若干行 [(text, tag)]。"""
    lines: List[Tuple[str, str]] = []
    stats = out.get("stats") or {}
    parts = "、".join("%s%s处" % (k, v) for k, v in sorted(stats.items(), key=lambda x: -x[1]))
    mode = out.get("mode", "redact")
    tag = out.get("tag", "")
    total = out.get("total", 0)
    if mode == "mark":
        lines.append(("%s：标出 %s 处（仅标注）" % (name, total), "ok"))
        lines.append(("  明细 " + parts, "dim"))
        lines.append(("  产出 .标注.md —— 原文一字未改，切勿外发", "dim"))
    elif tag == "自定义":
        if total == 0:
            lines.append(("%s：0 处替换（自定义）" % name, "warn"))
            lines.append(("  你的开关一条都没命中 —— 看看规则开关"
                          "是不是关着、清单里的词是否写岔了", "dim"))
        else:
            lines.append(("%s：%s 处替换（自定义）" % (name, total), "ok"))
            lines.append(("  明细 " + parts, "dim"))
            lines.append(("  只按你勾的开关和清单来（没勾的不动）", "dim"))
    else:
        lines.append(("%s：%s 处替换（%s）" % (name, total, tag), "ok"))
        lines.append(("  明细 " + parts, "dim"))
        if out.get("leaks") or out.get("residual_hard"):
            lines.append((
                "  ⚠ 残留自检未通过：原值仍可检出 %s 项、启用规则漏换 %s 处，"
                "详见说明文件第二节" % (out.get("leaks", 0), out.get("residual_hard", 0)),
                "err"))
        else:
            lines.append(("  ✓ 残留自检通过：已替换的原值在稿中检不出", "dim"))
        gaps = list(out.get("scope_gaps") or [])
        if gaps:
            lines.append(("  ⚠ 仅限当前范围：" + "；".join(gaps)
                          + " —— 稿中仍有未处理内容，不可直接外发", "warn"))
        if out.get("suspects"):
            lines.append(("  疑似未脱敏 %s 条，见说明文件（人工确认）"
                          % out["suspects"], "dim"))
        if out.get("kept"):
            lines.append(("  点名保留 %s 条（未脱敏，说明文件里已单列）"
                          % out["kept"], "dim"))
    out_name = os.path.basename(out.get("main") or "")
    if out_name and out_name != name:
        lines.append(("  → 产物已按脱敏名保存：%s" % out_name, "dim"))
    return lines


def stat_summary(out: Dict[str, Any]) -> str:
    """给操作记录用的一句话摘要（残留自检通过/未通过）。"""
    leaks = int(out.get("leaks", 0) or 0)
    residual = int(out.get("residual_hard", 0) or 0)
    gaps = list(out.get("scope_gaps") or [])
    if leaks or residual:
        verdict = "残留自检未通过（原值残留 %d / 规则漏换 %d）" % (leaks, residual)
    elif gaps:
        # 自检只证明「跑到的规则没漏换」，不能替「仅主体/轻度/自定义」背书成
        # 可外发——操作记录里也要留下「仅限当前范围」的痕迹。
        verdict = "残留自检通过（仅限当前范围，范围未全覆盖）"
    else:
        verdict = "残留自检通过"
    mode = out.get("mode", "redact")
    tag = out.get("tag", "")
    return "%d 处替换（%s）· %s" % (out.get("total", 0), tag or mode, verdict)


# ------------------------------------------------------------------ 模式 / 规则状态
#: 六种脱敏模式（与旧 Tk 壳一致）：仅标注 / 仅主体 / 轻度 / 标准 / 最严 / 自定义
LEVELS = ("mark", "entity", "hard", "soft", "keep", "manual")
LEVEL_LABELS = {
    "mark": "仅标注（不改原文，只标出）",
    "entity": "仅主体（只换姓名/单位/地址，号码保留）",
    "hard": "轻度（只脱号码类的硬指标）",
    "soft": "标准（推荐）",
    "keep": "最严（标准 + 邮编等弱特征）",
    "manual": "自定义（规则与机构开关由你勾）",
}
#: 规则 id 的显示顺序按 desensitize_core.RULES 原顺序，这里只给语义提示
LEVEL_HINTS = {
    "mark": "只在原文上标出敏感处，一个字不改；产出 .标注.md，切勿外发。",
    "entity": "只替换姓名/单位/地址，证件号码等数字规则不跑。",
    "hard": "只跑硬指标规则（身份证/银行卡/手机号等），车牌、案号等软规则不跑；"
            "姓名/单位/地址仍会替换。稿件仍含未处理类型，不可直接外发。",
    "soft": "号码 + 姓名/单位/地址，日常用这档。",
    "keep": "在标准基础上再脱邮编等弱特征。",
    "manual": "规则开关全部放开，勾上的才生效；可另行编辑规则集。",
}


def rule_state(level: str, rule_levels: Dict[str, str]) -> Dict[str, Dict[str, bool]]:
    """模式 level + 每条规则自身档位 → {rule_id: {"enabled", "interactive"}}。

    与旧 Tk ``_sync_rules`` 语义一致：
      * 自定义：全部规则放开、默认全勾；
      * 仅标注 / 仅主体：数字规则全部灰掉（不生效）；
      * 轻度 / 标准 / 最严：按规则档位给默认勾法，档位管不到的灰掉；
      * 最严：全部规则启用。
    """
    lv = str(level or "soft")
    custom = lv == "manual"
    numeric_off = lv in ("mark", "entity")
    out: Dict[str, Dict[str, bool]] = {}
    for rid, rl in (rule_levels or {}).items():
        if custom:
            enabled, interactive = True, True
        elif numeric_off:
            enabled, interactive = False, False
        elif rl == "keep" and lv != "keep":
            enabled, interactive = False, False
        elif lv == "hard":
            enabled, interactive = (rl == "hard"), True
        elif lv == "soft":
            enabled, interactive = (rl in ("hard", "soft")), True
        else:  # keep（最严）及未知档位回退：全部启用
            enabled, interactive = True, True
        out[rid] = {"enabled": bool(enabled), "interactive": bool(interactive)}
    return out


def default_rule_enables(level: str, rule_levels: Dict[str, str]) -> Dict[str, bool]:
    """模式默认的规则开关快照（{rule_id: bool}）。"""
    st = rule_state(level, rule_levels)
    return {rid: info["enabled"] for rid, info in st.items()}
