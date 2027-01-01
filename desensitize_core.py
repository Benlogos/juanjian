# -*- coding: utf-8 -*-
"""
MinerU 本地脱敏核心
====================
把 OCR 出来的 Markdown 里的敏感信息替换成代号，输出三份文件。

设计原则（为什么不用语言模型）：
    脱敏是「宁可误杀、不可放过」的任务。正则错了是误杀（看得见），
    模型错了是漏网（看不见）。所以这里全部用确定性规则，
    唯一的"智能"是文书结构锚点（原告:/被告:/申请人:），
    在中文案卷里比通用 NER 还准。

三层规则（见 desensitize()）：
    1. 确定性规则：身份证 / 手机 / 银行卡 / 案号 / 邮箱 / 地址 —— 带校验位
    2. 结构锚点：从「角色:姓名」抽出实体，全文一致替换（人名的真正解法）
    3. 自定义词典：用户手工补漏

对外接口：
    desensitize(text, opts) -> Result
    run_file(src_md, opts)  -> dict      读文件、写三份输出
"""

import os

import fsutil

from desens_rules import (  # noqa: F401  （规则表/校验/词表常量/表格列扫描拆到 desens_rules.py；显式重导出保持 core.* 访问不变）
    CN_NUM as CN_NUM, LEVELS as LEVELS, MODES as MODES, RULES as RULES,
    ROLE_WORDS as ROLE_WORDS, SURNAMES as SURNAMES,
    _ADDR_COL as _ADDR_COL, _ANCHOR_RE as _ANCHOR_RE, _KIND_CN as _KIND_CN,
    _NAME_COL as _NAME_COL, _NAME_TAG as _NAME_TAG, _RE_MDROW as _RE_MDROW,
    _RE_TABLE as _RE_TABLE, _RE_TAG as _RE_TAG, _RE_TD as _RE_TD, _RE_TR as _RE_TR,
    _ROLE_TAIL as _ROLE_TAIL, _TABLE_HEAD as _TABLE_HEAD,
    _TABLE_NAME_RE as _TABLE_NAME_RE, _cell_text as _cell_text,
    _check_id15 as _check_id15, _norm_phone as _norm_phone,
    _valid_date as _valid_date, check_idcard as check_idcard, check_uscc as check_uscc,
    output_tag as output_tag, scan_md_tables as scan_md_tables,
    scan_table_cols as scan_table_cols,
)

from desens_report import (  # noqa: F401  （输出层拆到 desens_report.py；显式重导出保持 core.* 公开 API）
    CLOSE as CLOSE, OPEN as OPEN,
    _BLOCKER_LABELS as _BLOCKER_LABELS, _KIND_CN_ROW as _KIND_CN_ROW,
    _ReportBuilder as _ReportBuilder, _code_table as _code_table,
    blocker_text as blocker_text, build_map as build_map, build_report as build_report,
    has_report_blockers as has_report_blockers, report_blockers as report_blockers,
    scope_gaps as scope_gaps, scope_text as scope_text,
)

from desens_vocab import (  # noqa: F401  （共享词表/姓名判定拆到 desens_vocab.py；显式重导出保持 core.* 访问不变）
    KEEP_BANKS as KEEP_BANKS, ORG_GOV as ORG_GOV, ORG_JUDICIAL as ORG_JUDICIAL,
    SURNAMES2 as SURNAMES2, _ADMIN_LOOK as _ADMIN_LOOK, _HEAD_BAN as _HEAD_BAN,
    _JUNK_LABELS as _JUNK_LABELS, _NAME_TAIL_BAN as _NAME_TAIL_BAN,
    _NOT_NAME as _NOT_NAME, _RE_PLACE as _RE_PLACE, _RE_ROLE_NC as _RE_ROLE_NC,
    _ROLE_NC as _ROLE_NC, _ROLE_SET as _ROLE_SET,
    _SURNAMES2_BY_FIRST as _SURNAMES2_BY_FIRST, _SUS_CTX as _SUS_CTX,
    _is_junk_name as _is_junk_name, _pick_name as _pick_name,
)

from desens_verify import (  # noqa: F401  （验证/自检层拆到 desens_verify.py；显式重导出保持 core.* 访问不变）
    _HIDE_FILL as _HIDE_FILL, _MANUAL_ACTIONS as _MANUAL_ACTIONS,
    _NUMISH as _NUMISH, _kept_by_user as _kept_by_user,
    _manual_keep as _manual_keep, _norm_manual as _norm_manual,
    _still_present as _still_present, _tolerant_re as _tolerant_re,
    find_suspects as find_suspects, verify_residual as verify_residual,
)

from desens_extract import (  # noqa: F401  （抽取层拆到 desens_extract.py；显式重导出保持 core.* 访问不变）
    Entity as Entity, ORG_CIVIL as ORG_CIVIL, _ADDR_ADMIN_TAIL as _ADDR_ADMIN_TAIL,
    _ADDR_HINT as _ADDR_HINT, _ADDR_LOOKS as _ADDR_LOOKS, _ADDR_RE as _ADDR_RE,
    _ADDR_STOP as _ADDR_STOP, _ADDR_WEAK_RE as _ADDR_WEAK_RE, _ADMIN_HEAD as _ADMIN_HEAD,
    _ADMIN_NEXT as _ADMIN_NEXT, _ADMIN_RESIDUE as _ADMIN_RESIDUE, _ADMIN_SPLIT as _ADMIN_SPLIT,
    _ADMIN_SUF as _ADMIN_SUF, _ADMIN_TAIL as _ADMIN_TAIL,
    _ALIAS_COMMON_MIN as _ALIAS_COMMON_MIN, _ANNOT_KEYS as _ANNOT_KEYS,
    _ANNOT_TAIL as _ANNOT_TAIL, _BIZ_SUFFIX as _BIZ_SUFFIX, _BRAND_OK as _BRAND_OK,
    _COORD_MIN as _COORD_MIN, _COUNTRY_HEAD as _COUNTRY_HEAD, _DEF_ALIAS as _DEF_ALIAS,
    _DEF_ALIAS_WORDS as _DEF_ALIAS_WORDS, _EXPAND_STOP as _EXPAND_STOP,
    _EntityBag as _EntityBag, _FIELD_IN_NAME as _FIELD_IN_NAME, _FIELD_LABEL as _FIELD_LABEL,
    _FIELD_TAIL as _FIELD_TAIL, _FlatIndex as _FlatIndex,
    _INSIDE_PAREN_CACHE as _INSIDE_PAREN_CACHE, _LABEL_PREFIX as _LABEL_PREFIX,
    _NAME_PREFIX_BAN as _NAME_PREFIX_BAN, _NOT_PLACE as _NOT_PLACE, _ORD_CHARS as _ORD_CHARS,
    _ORG_CONT as _ORG_CONT, _ORG_GENERIC as _ORG_GENERIC,
    _ORG_GENERIC_SORTED as _ORG_GENERIC_SORTED, _ORG_PRONOUN as _ORG_PRONOUN,
    _ORG_SUFFIX as _ORG_SUFFIX, _PAREN_PAIR as _PAREN_PAIR, _PLACE_PREFIX as _PLACE_PREFIX,
    _RE_COORD as _RE_COORD, _RE_NEWLINE as _RE_NEWLINE, _RE_SUFFIX_LAWYER as _RE_SUFFIX_LAWYER,
    _RE_WM_LICENSE as _RE_WM_LICENSE, _ROLE_TAIL_CHARS as _ROLE_TAIL_CHARS,
    _SIGN_FIELD_ROLE as _SIGN_FIELD_ROLE, _SIGN_RE as _SIGN_RE, _SIGN_ROLE as _SIGN_ROLE,
    _STOP_TAIL as _STOP_TAIL, _TOP_PREFIX as _TOP_PREFIX,
    _add_partner_tail_aliases as _add_partner_tail_aliases,
    _addr_core_aliases as _addr_core_aliases, _admin_place_head as _admin_place_head,
    _alias_ok as _alias_ok, _bare_place_before as _bare_place_before,
    _clean_name as _clean_name, _coord_names as _coord_names, _cut_addr as _cut_addr,
    _cut_field_tail as _cut_field_tail, _cut_org_head as _cut_org_head,
    _cut_org_tail as _cut_org_tail, _entities_from_manual as _entities_from_manual,
    _expand_org_left as _expand_org_left, _extract_addr_channels as _extract_addr_channels,
    _extract_anchor_channels as _extract_anchor_channels,
    _extract_dict_channels as _extract_dict_channels,
    _extract_org_channels as _extract_org_channels, _flatten as _flatten,
    _has_brand as _has_brand, _inside_paren as _inside_paren,
    _inside_paren_map as _inside_paren_map, _is_biz_org as _is_biz_org,
    _is_kept_org as _is_kept_org, _is_org as _is_org, _left_ok as _left_ok,
    _looks_like_addr as _looks_like_addr, _looks_like_name as _looks_like_name,
    _org_left as _org_left, _page_at as _page_at, _pick_sign_name as _pick_sign_name,
    _prune_risky_alias as _prune_risky_alias, _repair_split_org as _repair_split_org,
    _role_spaced as _role_spaced, _skip_paren as _skip_paren, _snap_place as _snap_place,
    _strip_country_head as _strip_country_head, _strip_org as _strip_org,
    _strip_person as _strip_person, _take_admin as _take_admin, _take_brand as _take_brand,
    _take_brand_loose as _take_brand_loose, _trim_role_prefix as _trim_role_prefix,
    assign_codes as assign_codes, collect_def_aliases as collect_def_aliases,
    extract_entities as extract_entities, page_index as page_index,
    scan_biz_orgs as scan_biz_orgs, scan_civil_orgs as scan_civil_orgs,
    scan_names_nc as scan_names_nc, scan_orgs as scan_orgs,
    scan_suffix_names as scan_suffix_names, scan_wm_banner as scan_wm_banner,
)

from desens_replace import (  # noqa: F401  （替换层拆到 desens_replace.py；显式重导出保持 core.* 访问不变）
    MARK_HEADER as MARK_HEADER, Result as Result, _Desensitizer as _Desensitizer,
    _PRIO as _PRIO, _collect_spans as _collect_spans, _is_stretched as _is_stretched,
    _number_spans as _number_spans, _push_entity_spans as _push_entity_spans,
    _push_rule_spans as _push_rule_spans, _resolve_spans as _resolve_spans,
    _rule_prio as _rule_prio, collect_mark_spans as collect_mark_spans,
    desensitize as desensitize, render_marks as render_marks,
)

# ------------------------------------------------------------------ 输出

# 说明/映射表生成与阻断·范围口径已拆到 desens_report.py（本模块顶部重导出；
# run_file / review_export / ui_qt 等既有调用名不变）。


def _same_text_file(path, text):
    try:
        with open(path, "rb") as fh:
            return fh.read() == text.encode("utf-8")
    except OSError:
        return False


def _write_group_atomic(entries):
    """成组提交：先把所有产物写成同目录临时文件，全部成功后再逐个 replace。

    任一写失败都不留半截新成品；replace 阶段失败时清掉本次新建的文件
    （原有同名文件只在内容完全相同时才会被覆盖，因此回滚不会丢旧成品）。
    """
    temps = []
    existed = []
    placed = []
    try:
        for path, text in entries:
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
            tmp = fsutil.unique_tmp_path(path)
            with open(tmp, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            temps.append((tmp, path))
            existed.append(os.path.exists(path))
        for tmp, path in temps:
            fsutil.replace_with_retry(tmp, path)
            placed.append(path)
    except Exception:
        for tmp, _path in temps:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
        for i, path in enumerate(placed):
            if not existed[i]:
                try:
                    os.remove(path)
                except OSError:
                    pass
        raise


def run_file(src_md, opts=None, outdir=None):
    """读一个 md，写出脱敏稿 + 说明（+ 可选映射表）。

    输出文件名里带档位标记（`-轻度` / `-标准` / `-最严` / `-仅主体`，标注模式则是
    `.标注.md`）。不带标记的话，同一个案卷跑三个档位，三份 `.脱敏.md`
    会互相覆盖，事后分不清哪份是哪档。

    成组提交（第二轮审查 P2）：主稿/说明/映射表先全部写临时文件再 replace；
    重跑时若同名旧成品内容相同则幂等覆盖，内容不同则整组改用 `-2`/`-3` 唯一名
    保留旧成品，不静默覆盖。
    """
    opts = dict(opts or {})
    src_md = os.path.abspath(src_md)
    with open(src_md, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()

    opts["source"] = os.path.basename(src_md)
    res = desensitize(text, opts)

    outdir = outdir or os.path.dirname(src_md)
    stem = os.path.splitext(os.path.basename(src_md))[0]
    mode = res.mode
    tag = output_tag(opts)

    # 文件名本身就是最容易漏的泄漏点。案卷起名习惯是「张三与李四XX纠纷」，
    # 正文脱得再干净，产物的文件名还挂在资源管理器、邮件附件、网盘列表里，
    # 一眼就是当事人姓名。所以默认用**脱敏后**的文件名（safe_source）。
    #
    # 为什么敢这么改而不担心"找不着文件"：代号名保留了案件性质
    # （`【被告人甲】、【被告人乙】示例案.脱敏-标准.md` 仍然一眼知道是哪案），
    # 而且说明文件里「源文件」那一行写的也是同一个名字，两边对得上。
    # 需要原名的场景留了开关（safe_name=False）。
    if opts.get("safe_name", True):
        stem = os.path.splitext(os.path.basename(
            getattr(res, "safe_source", "") or stem))[0] or stem

    with_map = bool(opts.get("gen_map") and mode != "mark")

    def _paths(st):
        if mode == "mark":
            paths = [os.path.join(outdir, st + ".标注.md"),
                     os.path.join(outdir, st + ".标注说明.md")]
        else:
            paths = [os.path.join(outdir, f"{st}.脱敏-{tag}.md"),
                     os.path.join(outdir, f"{st}.脱敏说明-{tag}.md")]
        if with_map:
            paths.append(os.path.join(outdir, f"{st}.映射表-{tag}.md"))
        return paths

    contents = [res.text, build_report(res)]
    if with_map:
        contents.append(build_map(res))
    base_paths = _paths(stem)
    target_paths = base_paths
    if any(os.path.exists(p) for p in base_paths):
        if not all((not os.path.exists(p)) or _same_text_file(p, t)
                   for p, t in zip(base_paths, contents, strict=False)):
            # 旧成品内容不同：整组改用唯一名，不覆盖旧成品
            for k in range(2, 1000):
                cand = _paths(f"{stem}-{k}")
                if not any(os.path.exists(p) for p in cand):
                    target_paths = cand
                    break
            else:
                raise FileExistsError("同名成品过多，无法生成唯一文件名：" + stem)

    p_main, p_note = target_paths[0], target_paths[1]
    _write_group_atomic(list(zip(target_paths, contents, strict=False)))

    out = {"main": p_main, "note": p_note, "stats": res.stats,
           "total": sum(res.stats.values()), "suspects": len(res.suspects),
           "entities": len(res.entities), "map": "", "mode": mode, "tag": tag,
           "leaks": len(res.leaks), "leak_rate": res.leak_rate,
           "residual_hard": len(res.residual_hard),
           "kept": len(res.kept), "scope_gaps": scope_gaps(res)}

    # 标注模式没有"代号"，映射表无从谈起，直接不生成（也不提示，
    # 因为界面上已经把这个组合挡掉了）
    if with_map:
        out["map"] = target_paths[2]

    return out


# ------------------------------------------------------------------ 自测

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python desensitize_core.py <file.md> [--map]")
        sys.exit(1)

    r = run_file(sys.argv[1], {"gen_map": "--map" in sys.argv})
    print("脱敏稿:", r["main"])
    print("说明  :", r["note"])
    if r["map"]:
        print("映射表:", r["map"])
    print("统计  :", r["stats"])
    print("合计  :", r["total"], "处，实体", r["entities"],
          "个，疑似", r["suspects"])
