# -*- coding: utf-8 -*-
"""脱敏「替换层」（工程债 P2 ② 第六刀，自 desensitize_core 拆出）。

`Result` / span 收集与编号（`_push_entity_spans` / `_push_rule_spans` /
`_collect_spans` / `_resolve_spans` / `_number_spans`）/ 标注模式
（`collect_mark_spans` / `render_marks`）/ `_Desensitizer` 九阶段 / `desensitize`：
把抽取层找到的实体与规则命中的片段，按优先级解决重叠并写成代号的「换掉」那一步。

单向依赖：stdlib `re` / `bisect` + `desens_rules` + `desens_report` +
`desens_verify` + `desens_extract`；不 import `desensitize_core`。core 顶部显式
重导出本模块全部顶层名字（同一对象）。
"""

import bisect
import re

from desens_rules import RULES, _KIND_CN

from desens_report import CLOSE, OPEN

from desens_verify import (
    _kept_by_user, _manual_keep, _norm_manual, _tolerant_re, find_suspects,
    verify_residual,
)

from desens_extract import (
    _addr_core_aliases, _entities_from_manual, _page_at, _prune_risky_alias,
    assign_codes, collect_def_aliases, extract_entities, page_index,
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
