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
import re
import bisect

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

# ------------------------------------------------------------------ 替换

class Result:
    def __init__(self):
        self.text = ""
        self.hits = []          # [{type, code, page, rule}]
        self.entities = []
        self.stats = {}
        self.suspects = []      # 疑似未脱敏
        self.source = ""        # 原始文件名（仅映射表里用）
        self.safe_source = ""   # 实体已替换的文件名（说明文件里用）
        # 残留自检：脱敏稿里还能找到的原文值
        self.originals = []     # [(类型, 原文)] 我们声称已经替换掉的值
        self.leaks = []         # [(类型, 原文)] 自检发现其实还在文中的
        self.leak_rate = 0.0
        self.residual_hard = [] # 生效规则在脱敏稿上还命中的（真缺陷）
        self.residual_off = []  # 未生效规则命中的（按档位/开关跳过的，属正常）
        self.checked = False
        self.mode = "redact"    # redact / entity / mark
        # 本次运行的覆盖范围（说明/导出闸门判断「是否全范围脱敏」用）：
        #   level    实际档位（hard 轻度 / soft 标准 / keep 最严）
        #   disabled 被用户手动关掉的硬/软规则 id（keep 档位规则默认不开，不计入）
        self.level = "soft"
        self.disabled = []
        # 用户点名保留、且确实在文中出现过的条目。说明文件里要单列一节：
        # 不写的话，读者看到「XX公司」还是明文，只会以为这里漏脱了。
        self.kept = []
        # [(s, e, code, label, raw)] —— 原文坐标的最终落点，消歧、编号之后的那一批。
        #
        # 【为什么单独导出】影像打码要把黑块盖在 PDF 原页的对应位置上，它需要的
        # 不是"脱敏稿长什么样"，而是"原文第 s~e 个字被判定成了什么"。这个信息
        # 只在 _resolve_spans 之后存在一瞬，之后就被拼进脱敏稿、丢掉了。
        # 靠 hits 反推不行：hits 里没有位置；靠 originals 反推也不行：它没有代号。
        # 让下游去文档里重新找一遍原文更不行 —— 找回来的位置未必是当初判定的那一处，
        # 那样"说明文件说改了 16 处、页面上却盖了 15 个块"，核验的人没法对账。
        self.spans = []

    def count(self, typ):
        return self.stats.get(typ, 0)


def _is_stretched(matched, body):
    """匹配里夹的空白多得像「排版拉伸」，这种不认。

    「广 东 省 广 州 市 …」每个字之间都有空格，夹缝数几乎等于字数；
    而真正的换行切断全文也就那么几处。用比例区分这两件事。
    """
    ws = len(matched) - len(body)
    return ws >= 3 and ws >= len(body) * 0.5


#: 区间认领的优先级表：数字越大越优先。
#:
#: 【排序键为什么是"长度 > 优先级"】
#: 脱敏要保证的是"这段原文一个字都别露"，而替换一个区间会把区间里的一切
#: 都藏掉。所以 A 包含 B 时，替换 A 已经达成了 B 的目标 —— **覆盖优先**。
#: 「广州市白云区例丁建筑集团有限公司院内」这么一段地址里嵌着公司名，
#: 留长的那个既脱了地址也脱了公司，留短的那个就把地址剩下的字留在纸上。
#: 长度打平才是这张表出场的时候。
#:
#: 【表里的次序只有一条依据】谁能自证自己是敏感信息。身份证/统一社会信用
#: 代码有校验位、案号有法院代字、车牌有省份简称，这些规则误报率极低；
#: 而人名/机构名是启发式抽出来的，宽泛，所以排在号码类之后。
_PRIO = {
    "idcard": 90,     # 有校验位，几乎不会误认
    "uscc": 88,       # 有校验位
    "caseno": 86,     # 法院代字 + 年份，结构固定
    "plate": 84,
    "license": 82,
    "bankcard": 80,
    "regno": 78,
    "phone": 76,
    "tel": 74,
    "email": 72,
    "postcode": 70,
    "org": 60,
    "judicial": 60,
    "gov": 60,
    "custom": 58,     # 用户自己加的，可能是个短词，别压过号码
    "addr": 50,
    "person": 30,     # 人名最容易是启发式的误报，排在最后
}


def _rule_prio(rule):
    return _PRIO.get(rule["id"], 50)


def _push_entity_spans(text, ents, out):
    """实体 → 候选区间（原文坐标，容忍空白）。"""
    for ent in ents:
        label = _KIND_CN.get(ent.kind, "姓名")
        prio = _PRIO.get(ent.kind, 40)
        forms = {ent.raw} | set(ent.aliases)
        forms.discard("")
        for raw in forms:
            # 容忍空白：实体被 PDF 换行切断时字面 find 找不到，
            # 那一处就会安静地漏掉 —— 自检也按字面比，同样查不出。
            pat = _tolerant_re(raw)
            if pat is None:
                continue
            cont = {g[len(raw)] for g in forms
                    if g.startswith(raw) and len(g) > len(raw)}
            for m in pat.finditer(text):
                if _is_stretched(m.group(0), raw):
                    continue
                # 后面还接着更长写法（「示例」+「牌」）→ 让给更长的那个。
                # 覆盖优先本来也会挡住这种情况，但这里挡更便宜，而且
                # 能保住"代号落在最长写法上"这个可读性。
                if cont and m.end() < len(text) and text[m.end()] in cont:
                    continue
                s, e = m.start(), m.end()
                while s < e and text[s] in " \t\r\n\u3000":
                    s += 1
                while e > s and text[e - 1] in " \t\r\n\u3000":
                    e -= 1
                if e > s:
                    out.append({"s": s, "e": e, "prio": prio, "label": label,
                                "code": ent.alias, "kind": ent.kind,
                                "raw": raw, "rule": "",
                                # 用户指定的替换文本。渲染时优先于 code。
                                "repl": ent.fixed})


def _push_rule_spans(text, rules, opts, out, keep=None):
    """号码/格式类规则 → 候选区间。代号留到消歧之后再编，见 _number_spans。

    `keep` 必须传进来。号码类**不经过 `add()`**（它不走实体抽取那条路），
    所以 `_kept_by_user` 那个闸门只挡得住姓名和单位，挡不住手机号、身份证。
    用户点名「这个手机号投标要用，别打」，跑完照样是【手机1】——
    这在简历/投标件上是致命的：联系方式被打掉，材料直接作废。
    """
    enable = opts.get("enable") or {}
    level = opts.get("level", "soft")
    for rule in rules:
        rid = rule["id"]
        if not enable.get(rid, True):
            continue
        if rule["level"] == "keep" and level != "keep":
            continue
        if rule["level"] == "soft" and level == "hard":
            continue
        for m in re.finditer(rule["pattern"], text):
            val = m.group(0)
            need = rule.get("min_digits")
            if need and sum(ch.isdigit() for ch in val) < need:
                continue
            # 必须靠标签兜住才认（「注册号:440106000000000」），
            # 否则裸的 15 位数字会把金额、期限一起吃掉
            labels = rule.get("require_label")
            if labels:
                head = text[max(0, m.start() - 12): m.start()]
                if not any(lb in head for lb in labels):
                    continue
            validator = rule.get("validate")
            if validator is not None and not validator(val):
                # 校验不过：可能是 OCR 错位，不吞掉，留给"疑似"去提示
                continue
            if _kept_by_user(val, keep):
                continue
            out.append({"s": m.start(), "e": m.end(), "prio": _rule_prio(rule),
                        "label": rule["name"], "code": "", "kind": "number",
                        "raw": val, "rule": rule})


def _collect_spans(text, ents, opts, with_rules=True, keep=None):
    """收集所有候选区间（未消歧）。

    这是全流程**唯一**的"找位置"环节：标注和替换都从这里取。
    以前是两条路各找一遍——标注先在原文上定位置再画 `**`，替换边走边改。
    后果是两边认的是不同的东西：标注稿标出来的位置，和脱敏稿真正改掉的
    位置，可能根本不是同一批。人拿着标注稿逐条核验，核验的其实不是同一件事。
    """
    out = []
    _push_entity_spans(text, ents, out)
    if with_rules:
        _push_rule_spans(text, RULES, opts, out, keep=keep)
    return out


def _resolve_spans(spans):
    """重叠消歧：按「长的优先 → 优先级高者优先 → 靠前的优先」贪心占位。

    返回按位置排序的、互不重叠的区间列表。
    """
    spans.sort(key=lambda d: (-(d["e"] - d["s"]), -d["prio"], d["s"]))
    taken_s = []                      # 已占位区间的起点，用来二分查重
    taken = []
    for d in spans:
        i = bisect.bisect_left(taken_s, d["e"])      # 第一个起点 >= d.e 的
        if i > 0 and taken[i - 1]["e"] > d["s"]:
            continue                                  # 被前一个占位区间压住了
        if i < len(taken) and taken[i]["s"] < d["e"]:
            continue                                  # 压住了后面那个
        taken_s.insert(i, d["s"])
        taken.insert(i, d)
    return taken


def _number_spans(spans):
    """给消歧后幸存的号码区间编代号（按出现顺序）。

    必须放在消歧之后：先编号再消歧，被丢掉的那些会留下空号，
    说明文件里就会出现「手机号1、手机号3」这种断档。
    """
    maps, counters = {}, {}
    for d in spans:
        rule = d["rule"]
        if not rule:
            continue
        rid = rule["id"]
        keyer = rule.get("key_fn")
        # 归一化后再当去重键。手机号尤其重要：同一个号码写成
        # 「+86 139 1234 5678」和「13912345678」必须拿到同一个代号，
        # 否则映射表里会凭空多出一个人。
        key = keyer(d["raw"]) if keyer else re.sub(r"[\s\-]", "", d["raw"])
        m = maps.setdefault(rid, {})
        if key not in m:
            counters[rid] = counters.get(rid, 0) + 1
            m[key] = "%s%d" % (rule["prefix"], counters[rid])
        d["code"] = m[key]
    return spans


def collect_mark_spans(text, ents, opts, keep=None):
    """仅标注模式用：收集所有涉敏片段的区间（互不重叠），返回 [[s,e,类别]]。

    评测脚本也走这个入口 —— 它不经过替换，偏移天然和原文对齐，
    可以直接和人工标注的 offset 比。

    `keep` 不传就从 opts 里的 manual 推。标注模式同样要尊重"点名保留"：
    用户说这个号别动，结果它被标红，人还得逐条解释为什么标了不改。
    """
    if keep is None:
        keep = _manual_keep((opts or {}).get("manual"))
    spans = _number_spans(_resolve_spans(
        _collect_spans(text, ents, opts, keep=keep)))
    return [[d["s"], d["e"], d["label"]] for d in spans]


def render_marks(text, spans):
    """把 span 区间用 ** 加粗包起来。原文一个字都不动。"""
    out = []
    cur = 0
    for s, e, _typ in spans:
        out.append(text[cur:s])
        # 已经加过粗的地方不再套一层——MinerU 的输出里本来就有 **标题**，
        # 再包一次会得到 ****文字****，渲染出来是坏的。
        if text[max(0, s - 2):s] == "**" and text[e:e + 2] == "**":
            out.append(text[s:e])
        else:
            out.append("**" + text[s:e] + "**")
        cur = e
    out.append(text[cur:])
    return "".join(out)


MARK_HEADER = (
    "<!-- 仅标注稿：内容与原文完全一致，只是把涉敏处加粗；切勿外发 -->\n\n"
    "> ⚠️ **本文件是「仅标注」稿 —— 内容与原文完全一致，一个字都没改，"
    "只是把涉敏处加了粗。**\n"
    ">\n"
    "> 用途：人工逐条核验「该脱的有没有被标出来」。\n"
    "> **请勿外发** —— 这份文件里的原文全都还在。\n\n"
    "---\n\n"
)


class _Desensitizer:
    """一次脱敏运行：持 opts / 回调 / 结果，按阶段推进（实体 → 代号 → 替换/标注 → 自检）。"""

    def __init__(self, text, opts, manual, keep, mode, extract_fn, assign_fn, resolve_fn):
        self.text = text
        self.opts = opts
        self.manual = manual
        self.keep = keep
        self.mode = mode
        self.extract_fn = extract_fn
        self.assign_fn = assign_fn
        self.resolve_fn = resolve_fn
        self.mask_judicial = bool(opts.get("mask_judicial"))
        self.mask_gov = bool(opts.get("mask_gov"))
        self.model_candidates = opts.get("model_candidates") or []
        res = Result()
        res.source = opts.get("source", "")
        res.level = opts.get("level", "soft") or "soft"
        if (opts.get("mode") or "redact") == "redact":
            _enable = opts.get("enable") or {}
            res.disabled = [r["id"] for r in RULES
                            if r.get("level") in ("hard", "soft")
                            and not _enable.get(r["id"], True)]
        self.res = res
        self.marks = []

    def run(self):
        res = self.res
        ents = self.extract_entities()
        pairs = self.replacement_pairs(ents)
        self.apply_safe_source(pairs)
        self.marks = page_index(self.text)
        spans = self.collect_spans(ents)

        # ---- 1.6) 仅标注：一个字都不改，只把涉敏处加粗，交给人眼核验
        if self.mode == "mark":
            return self.finish_mark(spans, ents)

        work = self.render_text(spans)

        # ---- 4) 疑似未脱敏提示（人机协同，不自动改）
        res.text = work
        # 点名保留的东西不能再出现在"疑似"里：那里是待办清单，
        # 用户已经做了决定的事不该反复催他。
        #
        # 纯自定义模式不跑「疑似」：这个清单是拿启发式去扫"看起来像但没脱"，
        # 而该模式下我们本来就没抽任何东西，扫出来会是一整页"疑似未脱敏"，
        # 全是噪音。用户要的是"只改我点的那几处"，得让结果真的是那几处。
        if self.mode != "manual":
            res.suspects = [s for s in find_suspects(work, ents)
                            if not _kept_by_user(s["text"], self.keep)]

        # ---- 5) 残留自检：这是唯一的验收环节，见 verify_residual 的注释
        verify_residual(res, self.opts)
        return res

    def extract_entities(self):
        # ---- 1) 实体：先抽，因为人名是文本，必须在数字规则之前占位
        #
        # 「纯自定义」模式不抽任何东西：用户已经用别的办法审过一遍，
        # 只想按自己给的名单补几处。跑启发式会把没点名的也脱掉——
        # 那不是他要的结果，而且会把"只改这几处"的可预期性毁掉。
        if self.mode == "manual":
            ents = self.assign_fn(_entities_from_manual(self.text, self.manual))
        else:
            ents = self.assign_fn(self.extract_fn(
                self.text, mask_judicial=self.mask_judicial, mask_gov=self.mask_gov,
                manual=self.manual, model_candidates=self.model_candidates))
            # 【作者亲手定义的简称】「东源例七建筑工程有限公司（以下简称
            # 例七公司）」—— 括号里的简称是权威的，必须当成别名一起脱。
            # 必须在 _prune_risky_alias 之前：它相当于给别名集补料，
            # 而闸门是对整张别名表做检查（宁可把补进来的也筛一遍）。
            collect_def_aliases(self.text, ents)
            # 别名派生的最后一道闸门：把"其实是普通词"的两字简称砍掉。
            # 必须在 assign_codes 之后（代号已经编好、不受影响），而在
            # 替换/标注/自检之前（三条路用的是同一份别名表）。
            _prune_risky_alias(self.text, ents)
        # 地址的"去行政层级核心"别名。同一个住址在扫描件里有好几种 OCR 写法，
        # 字面各不相同、最长匹配一个都盖不住，当事人的门牌号就原样留着。
        for e in ents:
            if e.kind == "addr" and e.raw:
                e.aliases |= _addr_core_aliases(e.raw, self.text)
        self.res.entities = ents

        # 说明文件里只列"确实出现在本文里"的保留条目。列全部会把别的案子的
        # 保留名单带过来——那份清单本身也是敏感信息（它写着某公司叫什么）。
        for k in self.keep:
            pat = _tolerant_re(k)
            if pat and pat.search(self.text):
                self.res.kept.append(k)
        return ents

    def replacement_pairs(self, ents):
        # 实体替换表：原文 + 别名 → 代号
        # 必须按长度降序，否则「李某」会先吃掉「朱某某」的一段
        pairs = []
        for ent in ents:
            forms = {ent.raw} | set(ent.aliases)
            forms.discard("")
            for f in forms:
                # 「续字表」：这个写法后面如果紧跟着某个字，能接成同一实体的
                # 更长写法（「示例」+「牌」→「例十牌…」），那这一处就该让给
                # 更长的写法去替换，不能就地换掉。
                # 不加这一条，简称会把全称咬掉一半：文件名「例一诉例十牌…」
                # 被写成「例一诉【公司丙】牌…」——代号进去了，真名还剩个"牌"。
                cont = {g[len(f)] for g in forms
                        if g.startswith(f) and len(g) > len(f)}
                pairs.append((f, ent.alias, ent.kind, ent.page, cont))
        pairs.sort(key=lambda x: -len(x[0]))
        return pairs

    def apply_safe_source(self, pairs):
        # 说明文件里要用的"安全文件名"：把文件名里的实体也换成代号。
        # 「张某某与朱某某例十二公司仲裁案材料.md」→「【申请人甲】与【被申请人丙】
        # 【公司甲】仲裁案材料.md」，这样说明文件才能真的外发。
        # 必须走 pairs 而不是只看 ent.raw——文件名里写的是简称（例十二公司），
        # 不是全称（广东例十二信息技术有限公司），只换全称会漏。
        res = self.res
        if not res.source:
            return
        safe = res.source
        for raw, code, _k, _p, cont in pairs:
            if not raw:
                continue
            if cont:
                pat = re.compile(re.escape(raw) +
                                 r"(?![" + "".join(sorted(cont)) + "])")
                safe = pat.sub(OPEN + code + CLOSE, safe)
            else:
                safe = safe.replace(raw, OPEN + code + CLOSE)
        res.safe_source = safe

    def record(self, typ, code, pos, rule="", raw=""):
        res = self.res
        res.hits.append({
            "type": typ, "code": code, "page": _page_at(self.marks, pos),
            "rule": rule,
        })
        res.stats[typ] = res.stats.get(typ, 0) + 1
        if raw:
            res.originals.append((typ, raw))

    def collect_spans(self, ents):
        # ---- 1.5) 定位置 + 消歧（只做一次，标注和替换共用这一批区间）
        # 「仅主体名称和地址」模式不扫号码规则：用户要的就是"只换人和单位，
        # 号码一个别动"，通常是拿去外部做案情分析，号码留着不影响判断但极敏感。
        # 「纯自定义」同理不再扫规则 —— 否则用户点名的三个词旁边，
        # 会连带冒出十几个他自己没要求的替换。
        with_rules = self.mode not in ("entity", "manual")
        return _number_spans(self.resolve_fn(
            _collect_spans(self.text, ents, self.opts, with_rules=with_rules, keep=self.keep)))

    def finish_mark(self, spans, ents):
        # ---- 1.6) 仅标注：一个字都不改，只把涉敏处加粗，交给人眼核验
        res = self.res
        res.mode = "mark"
        for d in spans:
            self.record(d["label"], self.text[d["s"]:d["e"]], d["s"])
            # 标注模式下没有代号（正文一个字都不改），code 留空。
            res.spans.append((d["s"], d["e"], "", d["label"], d["raw"]))
        res.text = MARK_HEADER + render_marks(
            self.text, [(d["s"], d["e"], d["label"]) for d in spans])
        res.suspects = [s for s in find_suspects(self.text, ents)
                        if not _kept_by_user(s["text"], self.keep)]
        # 不跑残留自检：这里的"原文还在"不是缺陷，是设计。
        return res

    def render_text(self, spans):
        res = self.res
        res.mode = "entity" if self.mode == "entity" else (
            "manual" if self.mode == "manual" else "redact")

        # ---- 2) 一次性拼出脱敏稿
        #
        # 【为什么不再"边找边替换"】区间里的位置全部是**原文**坐标，numbering
        # 和页码也就全对。以前是串行 sub，`work` 越换越短，而 page_index 的
        # 分页标记是按原文算的 —— 两者一混用，前半篇每替换一处，后半篇的页码
        # 就往前飘一点。几万字的卷宗跑下来，第 30 页的东西会被写成第 3 页，
        # 说明文件里的页码整篇是假的，人工按页码去核验根本找不到。
        #
        # 首现处也统一用完整代号，不做"只填序号"的优化。试过「申请人:甲」，
        # 结果「申请人:甲」和「法定代表人:甲」撞成同一个人 —— 尾字在不同
        # 角色组各自从甲开始，一撞就分不清谁是谁。宁可略显重复，也要一致、
        # 无歧义、可搜索。
        out, cur = [], 0
        for d in spans:
            out.append(self.text[cur:d["s"]])
            # 用户点名指定过替换文本的，原样写入，不再包【】也不再走后缀。
            # 说明文件和命中记录里仍然记代号 —— 那是给人核对用的账，
            # 不能因为正文长得不一样就对不上。
            shown = d.get("repl") or (OPEN + d["code"] + CLOSE)
            out.append(shown)
            self.record(d["label"], d.get("repl") or d["code"], d["s"],
                        d["rule"]["id"] if d["rule"] else "", d["raw"])
            res.spans.append((d["s"], d["e"], d.get("repl") or d["code"],
                              d["label"], d["raw"]))
            cur = d["e"]
        out.append(self.text[cur:])
        return "".join(out)


def desensitize(text, opts=None, *, extract=None, assign=None, resolve=None):
    """主函数：抽实体 → 分配代号 → 按规则替换 → 残留自检 → 返回结果。

    三个可选关键字参数是给案件级复核（主体归并 / 出现级改派）用的原生扩展点，
    默认各自走本模块实现，不需要调用方再 monkey-patch 模块函数：
        extract(text, *, mask_judicial, mask_gov, manual, model_candidates)
            -> 实体列表（抽取阶段）
        assign(entities) -> 实体列表（代号分配阶段）
        resolve(spans) -> spans（区间消歧阶段）

    opts:
        enable         dict  各规则开关 {"phone": True, ...}
        manual         list  手工清单（取代 extra_terms / keep，见 _norm_manual）
        extra_terms    list  自定义词条（老接口，等价于 manual 里的 mask 项）
        keep           list  点名保留（老接口，等价于 manual 里的 keep 项）
        mode           str   redact（默认）/ entity（仅主体）/ mark（仅标注）
                             / manual（只按手工清单脱，不抽任何东西）
        level          str   "hard" 只脱硬敏感 / "soft" 连软敏感一起（默认）
        mask_judicial  bool  是否脱敏裁判机构（法院/仲裁/调解），默认否
        mask_gov       bool  是否脱敏其他国家机关（市监局/知产局/税务局…），默认否
        model_candidates list 本地小模型（DeTars-PII）给出的人名/地址候选，
                             形如 [{"raw": "何某某", "kind": "person"}]。
                             由 detars_bridge.build_candidates() 产出，
                             只含 auto 档——机构默认不脱，走人工清单。
    """
    opts = opts or {}
    extract_fn = extract or extract_entities
    assign_fn = assign or assign_codes
    resolve_fn = resolve or _resolve_spans
    mode = opts.get("mode") or "redact"

    # 手工清单：新接口优先，没有就把两个老参数拼出来。
    manual = opts.get("manual")
    if manual is None:
        manual = ([{"term": t, "action": "mask"}
                   for t in (opts.get("extra_terms") or [])]
                  + [{"term": t, "action": "keep"}
                     for t in (opts.get("keep") or [])])
    manual = _norm_manual(manual)
    if mode == "manual":
        # 纯自定义模式下「保留」没有意义：没被点名的词本来就不动。
        # 留着它反倒会在说明文件里列出一串"你保留了 X"，而 X 之所以
        # 是明文，是因为**根本不扫规则**，不是因为被保留。
        manual = [m for m in manual if m["action"] != "keep"]
    keep = [m["term"] for m in manual if m["action"] == "keep"]

    return _Desensitizer(text, opts, manual, keep, mode,
                         extract_fn, assign_fn, resolve_fn).run()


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
