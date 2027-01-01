# -*- coding: utf-8 -*-
"""脱敏「抽取编排层」（工程债 P2 ② 第五刀自 desensitize_core 拆出；Batch 21 再拆扫描层）。

本模块保留页码映射（`page_index` / `_page_at`）+ 实体收集袋 `_EntityBag` + 各抽取通道
（锚点 `_extract_anchor_channels` / 机构 `_extract_org_channels` / 地址 `_extract_addr_channels` /
坐标与词典 `_extract_dict_channels`）+ 抽取编排（`extract_entities` / `assign_codes` /
`collect_def_aliases` / `_entities_from_manual` / `_coord_names` / `_cut_addr`）。

名字 / 机构 / 地址的模式扫描与实体清洗（`Entity` 等 85 个名字）在 `desens_scan.py`，
本模块顶部显式重导出（同一对象）。

单向依赖：stdlib（`re`）+ `desens_rules` + `desens_vocab` + `desens_verify` + `desens_scan`；
不 import `desensitize_core`。core 顶部显式重导出本模块全部顶层名字（同一对象）。
"""

import re

from desens_rules import (
    CN_NUM, SURNAMES, _ANCHOR_RE, _ROLE_TAIL, _TABLE_HEAD, _TABLE_NAME_RE, scan_md_tables,
    scan_table_cols,
)
from desens_vocab import SURNAMES2, _NOT_NAME, _ROLE_SET, _is_junk_name
from desens_verify import _kept_by_user, _norm_manual, _tolerant_re

from desens_scan import (  # noqa: F401  （扫描/清洗层拆到 desens_scan.py；显式重导出保持既有访问不变）
    Entity as Entity, ORG_CIVIL as ORG_CIVIL, _ADDR_ADMIN_TAIL as _ADDR_ADMIN_TAIL,
    _ADDR_HINT as _ADDR_HINT, _ADDR_LOOKS as _ADDR_LOOKS, _ADDR_RE as _ADDR_RE,
    _ADDR_WEAK_RE as _ADDR_WEAK_RE, _ADMIN_HEAD as _ADMIN_HEAD, _ADMIN_NEXT as _ADMIN_NEXT,
    _ADMIN_RESIDUE as _ADMIN_RESIDUE, _ADMIN_SPLIT as _ADMIN_SPLIT, _ADMIN_SUF as _ADMIN_SUF,
    _ADMIN_TAIL as _ADMIN_TAIL, _ALIAS_COMMON_MIN as _ALIAS_COMMON_MIN,
    _ANNOT_KEYS as _ANNOT_KEYS, _ANNOT_TAIL as _ANNOT_TAIL, _BIZ_SUFFIX as _BIZ_SUFFIX,
    _BRAND_OK as _BRAND_OK, _COUNTRY_HEAD as _COUNTRY_HEAD, _DEF_ALIAS_WORDS as _DEF_ALIAS_WORDS,
    _EXPAND_STOP as _EXPAND_STOP, _FIELD_IN_NAME as _FIELD_IN_NAME, _FIELD_LABEL as _FIELD_LABEL,
    _FIELD_TAIL as _FIELD_TAIL, _FlatIndex as _FlatIndex,
    _INSIDE_PAREN_CACHE as _INSIDE_PAREN_CACHE, _LABEL_PREFIX as _LABEL_PREFIX,
    _NAME_PREFIX_BAN as _NAME_PREFIX_BAN, _NOT_PLACE as _NOT_PLACE, _ORD_CHARS as _ORD_CHARS,
    _ORG_CONT as _ORG_CONT, _ORG_GENERIC as _ORG_GENERIC,
    _ORG_GENERIC_SORTED as _ORG_GENERIC_SORTED, _ORG_PRONOUN as _ORG_PRONOUN,
    _ORG_SUFFIX as _ORG_SUFFIX, _PAREN_PAIR as _PAREN_PAIR, _PLACE_PREFIX as _PLACE_PREFIX,
    _RE_NEWLINE as _RE_NEWLINE, _RE_SUFFIX_LAWYER as _RE_SUFFIX_LAWYER,
    _RE_WM_LICENSE as _RE_WM_LICENSE, _ROLE_TAIL_CHARS as _ROLE_TAIL_CHARS,
    _SIGN_FIELD_ROLE as _SIGN_FIELD_ROLE, _SIGN_RE as _SIGN_RE, _SIGN_ROLE as _SIGN_ROLE,
    _STOP_TAIL as _STOP_TAIL, _TOP_PREFIX as _TOP_PREFIX,
    _addr_core_aliases as _addr_core_aliases, _admin_place_head as _admin_place_head,
    _alias_ok as _alias_ok, _bare_place_before as _bare_place_before, _clean_name as _clean_name,
    _cut_field_tail as _cut_field_tail, _cut_org_head as _cut_org_head,
    _cut_org_tail as _cut_org_tail, _expand_org_left as _expand_org_left, _flatten as _flatten,
    _has_brand as _has_brand, _inside_paren as _inside_paren,
    _inside_paren_map as _inside_paren_map, _is_biz_org as _is_biz_org,
    _is_kept_org as _is_kept_org, _is_org as _is_org, _left_ok as _left_ok,
    _looks_like_addr as _looks_like_addr, _looks_like_name as _looks_like_name,
    _org_left as _org_left, _pick_sign_name as _pick_sign_name,
    _prune_risky_alias as _prune_risky_alias, _repair_split_org as _repair_split_org,
    _role_spaced as _role_spaced, _skip_paren as _skip_paren, _snap_place as _snap_place,
    _strip_country_head as _strip_country_head, _strip_org as _strip_org,
    _strip_person as _strip_person, _take_admin as _take_admin, _take_brand as _take_brand,
    _take_brand_loose as _take_brand_loose, _trim_role_prefix as _trim_role_prefix,
    scan_biz_orgs as scan_biz_orgs, scan_civil_orgs as scan_civil_orgs,
    scan_names_nc as scan_names_nc, scan_orgs as scan_orgs,
    scan_suffix_names as scan_suffix_names, scan_wm_banner as scan_wm_banner,
)


# ------------------------------------------------------------------ 页码

def page_index(text):
    """返回 [(起始偏移, 页码)]，用于把替换位置映射回原文页码。

    MinerU 的 Markdown 里有 <!-- page N of M --> 标记，正好可以精确定位。
    """
    marks = []
    for m in re.finditer(r"<!--\s*page\s+(\d+)\s+of\s+\d+\s*-->", text):
        marks.append((m.end(), int(m.group(1))))
    if not marks or marks[0][0] > 0:
        marks.insert(0, (0, 1))
    return marks


def _page_at(marks, pos):
    page = marks[0][1]
    for start, p in marks:
        if start <= pos:
            page = p
        else:
            break
    return page


# ------------------------------------------------------------------ 抽取


def _entities_from_manual(text, manual):
    """纯自定义模式：只把用户点名的词变成实体，一条都不多抽。

    【为什么另起一条路，而不是把 enable 全关掉跑 extract_entities】
    关开关关得掉号码规则，关不掉启发式：锚点、表格姓名、无冒号姓名、
    机构扫描、地址正则全都在 `extract_entities` 里无条件跑。想靠参数
    把它们全禁掉，等于要给每个通道加一个开关，加漏一个就"只脱我点名的"
    变成了"还顺手脱了一堆"。这里干脆不走那条路。

    顺序按在文中首次出现的位置排，用户核对时好对着正文往下看。
    """
    ents = []
    seen = set()
    marks = page_index(text)

    def _first_pos(term):
        """词在文中第一次出现的位置，容忍换行切断。

        【必须容忍】用 `term in text` 判断的话，用户点名要处理的
        「东莞市例十七科技有限公司」在 PDF 里被断成
        「东莞市例十七科技\\r\\n有限公司」，字面查不到 —— 这条指令就
        静默失效了，跑完一个字没变，用户只会以为工具没反应。
        """
        pat = _tolerant_re(term)
        if pat is None:
            return -1
        m = pat.search(text)
        return m.start() if m else -1

    pos_of = {m["term"]: _first_pos(m["term"]) for m in manual}
    ordered = sorted(manual,
                     key=lambda m: (pos_of.get(m["term"], -1) < 0,
                                    max(0, pos_of.get(m["term"], -1))))
    for m in ordered:
        term = m["term"]
        pos = pos_of.get(term, -1)
        if not term or term in seen or pos < 0:
            continue
        seen.add(term)
        ent = Entity(term, role="", kind="custom",
                     page=_page_at(marks, pos), source="manual")
        if m["action"] in ("as", "hide"):
            ent.fixed = m["repl"]
        ents.append(ent)
    return ents


# 「A、B」「A和B」「A与B」「A及B」——中文里并列人名的四种写法。
#
# 右边界为什么要放「等/的/说」这几个字：卷宗里最常见的写法是
# 「张某某、李某某等人就是货主」——名字后面紧跟一个「等」，
# 卡死"后面不能是汉字"的话整个匹配直接失败，李某某就漏了。
_RE_COORD = re.compile(
    r"([\u4e00-\u9fa5]{2,3})[、和与及]([\u4e00-\u9fa5]{2,3})"
    r"(?=$|等|的|说|讲|[^\u4e00-\u9fa5])")

#: 并列传递里，"两边都陌生"的一对要各自在正文里出现这么多次才认。
_COORD_MIN = 3


def _coord_names(text, known):
    """从「A、B」并列里把还没登记的人名接出来。返回 {name: 首次位置}。

    【为什么非要有这一条】卷宗正文里有一大类人 —— 同案犯、上家下家、
    「另案处理」的那几个 —— 从头到尾**只以并列形式出现**：

        例甲公司（高某、周某某通关团伙，已另案处理）
        李某某、王某某
        叶某某、沈某某

    他们前面没有角色词（写的是「通关团伙」不是「犯罪嫌疑人」）、
    后面没有冒号、也不在表格里 —— 冒号锚点、无冒号锚点、列头通道
    全都够不着。实测一份多页刑事证据卷：同案数名被告人的姓名各出现数十次，
    仍**原样留在成品上** —— 而且那还是同一案的同案犯名单。

    【判据为什么敢用"传递"】不是"猜谁像名字"，而是**已经确认的人名**
    旁边并列的那个人 —— 这是有锚的推理，不是无锚的猜测。三道：

      ① 一端必须已确认（可能是多跳：周某某↔沈某某↔叶某某，
         叶某某是笔录里有角色词的），逐轮扩散到不动点；
      ② 候选要过 `_looks_like_name` + 姓开头 + 不是角色词/表头字段/机构；
      ③ **两端都陌生**时，要么这一对反复出现 ≥2 次，要么两边各自在
         正文里都出现 ≥`_COORD_MIN` 次。团伙成员名单总是交叉重复，
         而「方法、手段」「价格、数量」这种普通词对不会。

    【为什么不收单边陌生的"孤对"】「原告、被告」里「原」是姓，
    「原告」能过 `_looks_like_name`。规则 ③ 的门槛（≥5 次）挡得住
    它前面的误判，真正危险的是把「原告」当人名全篇替换。
    """
    def _plaus(s):
        if len(s) < 2 or len(s) > 3:
            return False
        if s in _NOT_NAME or s in _ROLE_SET or _is_junk_name(s) or _is_org(s):
            return False
        return _looks_like_name(s)

    pairs = []
    paircnt = {}
    adj = {}

    def _take(a, b):
        """收一对并列。两端都必须"像人名"且**都姓开头**。

        【为什么必须两端都姓开头】顿号在中文里首先是列举普通名词的标点：
        `债务、债权`、`拍卖、变卖`、`通知、公告`。只要放一端进来，
        「债务」这种出现 50 次的词就会顺着并列边爬进实体表，全篇替换。
        普通名词不以姓氏开头，这条挡得干净。
        """
        if a == b or len(a) < 2 or len(b) < 2:
            return False
        if a[0] not in SURNAMES or b[0] not in SURNAMES:
            return False
        if not (_plaus(a) and _plaus(b)):
            return False
        pairs.append((a, b))
        paircnt[(a, b)] = paircnt.get((a, b), 0) + 1
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
        return True

    for m in _RE_COORD.finditer(text):
        a, b = m.group(1), m.group(2)
        # 【左组会多啃一个字】正则没有左边界，`面板高某、陈健强` 会抓成
        # `板高某`——于是「板高某」12 次原样留在成品上（真名是「高某」）。
        # 所以左边给两种切法，优先取"两端都姓开头"的那个：
        # `板高某` 作废，`高某` 成立。
        if _take(a, b):
            continue
        if len(a) == 3:
            _take(a[-2:], b)
    if not pairs:
        return {}

    got = set()
    # ③-a 两端都陌生，但这一对反复出现
    for (a, b), n in paircnt.items():
        if n >= 2 and a not in known and b not in known:
            got.add(a)
            got.add(b)
    # ③-b 两端都陌生，但各自在正文里都够常见
    for (a, b), n in paircnt.items():
        if n >= 2 or a in known or b in known:
            continue
        if text.count(a) >= _COORD_MIN and text.count(b) >= _COORD_MIN:
            got.add(a)
            got.add(b)
    # ③-c 另一端只在卷宗里露过一两次（「财务部的冯某某、杨某某」——
    #     冯某某全篇 1 次），但不妨碍这一侧是真名。只收**自己够常见**、
    #     而且**自己姓开头**的那一侧，对面那侧宁可不收。
    #
    #     【为什么必须额外要求姓开头】顿号在中文里首先是"列举普通名词"的
    #     标点：`债务、债权`、`拍卖、变卖`、`通知、公告`。「债务」在
    #     「张某某案」语料里出现 50 次，一旦进了并列图就会被当成常见人名
    #     收下来，全篇替换 —— 实测就是这么误伤了一大片。普通名词不以
    #     姓氏开头，这一条挡得干净。
    #     上限 50 是防"普通词"：本案出现最多的「张某某」532 次是当事人，
    #     他早有锚点了，用不着这条通道。
    for s in set(adj):
        if s in known or s in got:
            continue
        if s[0] not in SURNAMES:
            continue
        n = text.count(s)
        if _COORD_MIN <= n <= 50:
            got.add(s)

    # ① 逐轮扩散到不动点
    cur = set(known) | got
    changed = True
    while changed:
        changed = False
        for a, b in pairs:
            ka, kb = a in cur, b in cur
            if ka == kb:
                continue
            new = b if ka else a
            if new not in cur:
                got.add(new)
                cur.add(new)
                changed = True

    return {n: (text.find(n) if n in text else 0) for n in got if n not in known}


#: 地址值里一旦出现这些词，说明已经跨到下一条当事人信息了，就此打住。
#: 扁平化拿掉了换行，这条收口是必须的——否则地址会把
#: 「法定代表人：贺某某」整个吃进去。
_ADDR_STOP = ("法定代表人", "主要负责人", "委托诉讼代理人", "诉讼代理人",
              "负责人", "统一社会信用代码", "身份证", "联系电话",
              "电话", "邮编", "邮政编码", "职务", "原告", "被告",
              "第三人", "上诉人", "被上诉人", "申请人", "被申请人",
              "委托代理人", "审判长", "审判员",
              # 下面这批是"地址后面紧接着的下一段信息"。地址正则的字符
              # 类排除了标点，可这些字段名和它的值之间**没有标点**：
              # 「…C3357-5房联系邮箱：zhangsan@example.com鉴于乙方因…」
              # 一路被吃成一条 50 字的"地址"，真地址反而因此替换不到
              # （另一条更长的地址把它整个盖掉了）。
              "联系邮箱", "电子邮箱", "邮箱", "电子邮件", "传真", "网址",
              "开户行", "开户银行", "账号", "账户", "银行", "鉴于",
              "甲方", "乙方", "丙方", "出生", "民族", "性别", "职业",
              "工作单位", "现住", "联系地址", "合同编号", "签订",
              # 简历/登记表这类表格材料：地址右边那一格是「手机」
              # 「邮箱」「职务」，同样是没标点直接连上。
              "手机", "固话", "座机", "微信", "籍贯", "婚否", "政治面貌",
              "学历", "毕业院校", "工作经历", "社会工作",
              # OCR 产出的卷宗里，地址后面常紧跟叙述或表格下一格。
              # 实测：「…701房联系方式」「…示例巷19号进行搜查」
              # 「…示例村所属派出所」——尾巴粘着不动，地址就成了
              # 一条读起来像病句的长实体。
              # 这里只收**两个汉字以上**的词：单字（并、对、在）在
              # 地址里也可能出现，加了会把正常门牌截断。
              "联系方式", "进行", "所属", "位于", "经查", "当场",
              "现场", "扣押", "查获", "提取",
              "公民身份号码", "身份号码", "身份证号", "开户行", "卡号")


def _cut_addr(addr):
    # 【OCR 产出的 md 里，表格是 HTML】MinerU 把表格识别成
    # `<table><tr><td>地址</td><td>广东省广州市…</td>`，锚点「地址」和
    # 真正的地址值之间只隔一层 `</td><td>`。地址正则的字符类不排除
    # 尖括号，于是整串标签被当成地址内容吃进来 —— 实测多页卷宗
    # 里抽出 `</td></tr><tr><td>`、`</td><td colspan="8"></td>` 这类
    # "地址"，替换时会把表格结构整片涂掉。
    #
    # 必须先剥标签再判长度：纯标签的"地址"剥完是空的，直接丢弃；
    # `</td><td>广东省广州市…` 剥完才是真地址。
    addr = re.sub(r"<[^<>]{0,60}>", "", addr)
    # 剥完还带尖括号的，是残缺标签（被 60 字上限截断的半截）。
    # 地址里不可能有 `<>`，一律不要 —— 留着会把表格结构涂掉。
    if re.search(r"[<>]", addr):
        return ""
    if not addr.strip():
        return ""
    # 以 7 位以上数字开头的一律不是地址，是银行账号、卡号、内部编码。
    # 原来只在"中间"截断（`3 < start`），开头是数字的整条漏了出去：
    # 实测抽出 `50000000000`、`192.168.` 这些被标成【地址乙】，
    # 语义完全错位 —— 看着像"脱了地址"，实际是把账号涂了。
    if re.match(r"\s*\d{7,}", addr):
        return ""
    # 头部也粘东西。表格类材料（简历、登记表）里，地址左边那一格是
    # 「现居住地址」这样的字段名，中间没有标点，抽出来就是
    # 「地址广州市番禺区示例街道示例路 818 号示例小区」。
    # 那个「地址」跟着被涂黑，正文印成「【地址乙】…」，读起来像错字。
    # 留 6 字门槛：剥完还得是个地址，不能把短地址剥空。
    for w in ("现居住地址", "现住地址", "联系地址", "户籍地址", "通讯地址",
              "现住址", "户籍地", "住址", "地址", "住所地"):
        if addr.startswith(w) and len(addr) - len(w) >= 6:
            addr = addr[len(w):].lstrip()
            break
    # OCR 有时把「地址」的头一个字吃掉，剩「址:广东省…」「址是:…」。
    if addr.startswith("址") and len(addr) > 6:
        addr = addr[1:].lstrip()
    # 【归一化前缀】OCR 会把地址前面的标点、箭头、虚词一起带进来：
    # 「·浙江省平阳县水头镇示例村」「\_浙江省平阳县…」
    # 「为浙江省平阳县…」「是:广州市白云区…」。
    # 不归一化的话，**同一个地址会分裂成四五个实体、各占一个代号**，
    # 拿着说明文件核对的人会以为是四五处不同的地方。归一化之后
    # `add()` 天然把它们合并成一条。
    for _ in range(3):
        _before = addr
        addr = re.sub(r"^[\s·•\.\-_\\|/:：,，、\"'“”‘’()（）\[\]【】]+",
                      "", addr)
        # 地址不会以这些单字开头；剥掉它们是为了让变体归一。
        # 门槛 5 字，避免把短地址剥空。
        for _w in ("是", "为", "处", "及", "系", "对", "位于"):
            if addr.startswith(_w) and len(addr) - len(_w) >= 5:
                addr = addr[len(_w):].lstrip()
                break
        if addr == _before:
            break
    if not addr:
        return ""
    cut = len(addr)
    for w in _ADDR_STOP:
        i = addr.find(w)
        if 3 < i < cut:
            cut = i
    # 地址里一般不会有冒号，冒号一出现后面就是下一个字段了 ——
    # 上一条按字段名截断总有漏网的字段（"住址…手机："），
    # 冒号是最后一道兜底。
    # 【但不能无条件切】真实地址里带括号说明的写法很常见：
    # 「…示例路 0 号(部位:0 室)」，那个冒号在括号里，是地址的一部分。
    # 判据就是括号有没有闭合。
    depth = 0
    for i, ch in enumerate(addr):
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        elif ch in "：:" and depth == 0 and 3 < i < cut:
            cut = i
            break
    # 门牌最多四五位（「1428 号」）。地址里出现 7 位以上的连续数字，
    # 那不是门牌，是被地址顺手吞掉的身份证/手机号/账号。这类号码
    # 一旦被"地址"整个盖掉，说明文件里就没有「身份证号」这一条 ——
    # 核对的人会以为卷宗里根本没有身份证号，而它其实只是换了件外套。
    m = re.search(r"\d{7,}", addr)
    if m and 3 < m.start() < cut:
        cut = m.start()
    addr = addr[:cut].strip()
    # 【尾部粘着笔录的问答标记】笔录正文是「户籍所在地:广东省广州市
    # 番禺区示例路一街三栋5号701房问:我们是示例海关缉私分局民警」——
    # 地址字符类不排除汉字，一路吃到冒号；冒号那一刀切完，剩下
    # 「…701房问」。这个值全篇只在这一处出现，而同一地址的常见写法
    # 早被别的实体盖掉了，于是这一处**静默漏脱**，成品里留着当事人
    # 的户籍门牌号。地址不可能以「问」「答」收尾，直接削掉。
    return re.sub(r"[问答][::]?$", "", addr).strip()


class _EntityBag:
    """抽取过程的实体表（原 ``extract_entities`` 里的 ``add()`` 闭包 + found/order）。

    把「收不收 / 并到谁身上 / 新建还是回填」从各条通道里独立出来：点名保留、
    junk 名、机构误判/保留、OCR 残本并本尊、前缀并合、用户指定替换方式（fixed）
    都在 ``add()`` 一处决定；各通道只负责找候选再调它。
    """

    def __init__(self, keep, fixed_of, mask_judicial=False, mask_gov=False):
        self.keep = keep
        self.fixed_of = fixed_of
        self.mask_judicial = mask_judicial
        self.mask_gov = mask_gov
        self.found = {}
        self.order = []

    def add(self, raw, role, kind, page, source):
        raw = _clean_name(raw)
        if not raw or len(raw) < 2:
            return None
        # 机构名尾部粘着的字段名先切掉，再走后面的判断——
        # 否则「广州例一科技有限公司案号」会成为一家独立公司，
        # 跟真正的「广州例一科技有限公司」各占一个代号。
        if kind in ("org", "judicial", "gov") and source != "dict":
            raw = _cut_org_head(_cut_org_tail(raw))
            if not raw:
                return None
        # 点名保留的条目从源头就不进实体表：不进就不会被编号、不会被替换，
        # 也不会在映射表里占一个代号（否则映射表会显示"公司甲 ← 某公司"，
        # 而正文里那家公司明明还是明文）。
        if _kept_by_user(raw, self.keep):
            return None
        if kind == "person" and not re.fullmatch(r"[\u4e00-\u9fa5·]{2,10}", raw):
            return None
        if kind == "person" and _is_junk_name(raw):
            return None
        if kind == "org" and _is_kept_org(raw, self.mask_judicial, self.mask_gov):
            return None
        # 机构名的 OCR 残本并入本尊：同一份卷宗里「广州例丙电子有限公司」
        # 和「州例丙电子有限公司」（少了头一个字）会被当成两家公司，
        # 各分一个代号，读者以为是两个主体。识别出来就挂成别名。
        # 裁判机构/机关的简称也走这条路：「天河区人民法院」并进
        # 「广州市天河区人民法院」，两者共用一个代号，不会把同一家法院
        # 拆成【裁判机构甲】和【裁判机构乙】。
        if kind in ("org", "judicial", "gov") and len(raw) >= 4:
            for e in self.order:
                if e.kind not in ("org", "judicial", "gov"):
                    continue
                if e.raw == raw:
                    continue
                if e.raw.endswith(raw) or raw.endswith(e.raw):
                    e.aliases.add(raw)
                    return e
                # 前缀方向的并合：先抽到「例乙建工集团」，后面又抽到
                # 「例乙建工集团有限责任公司」，两者谁也不 endswith 谁，
                # 于是同一家公司在映射表里占了两个代号，其中一个还一次都
                # 不出现（它的每一处都被全称那个代号盖掉了）—— 报告上就是
                # 一条幽灵。只在"短的那个够长"时并，免得把「广东省」这种
                # 三个字的地名并进一堆公司里。
                short, long_ = (e.raw, raw) if len(e.raw) < len(raw) else (raw, e.raw)
                if (len(short) >= 5 and long_.startswith(short)
                        and len(long_) - len(short) <= 12):
                    e.aliases.add(raw)
                    return e
        key = raw
        if key in self.found:
            ent = self.found[key]
            if role and not ent.role:
                ent.role = role
            # 已经存在的实体也要补上用户的指定。机构扫描通道常常先把
            # 「广州例一科技有限公司」收进来，之后自定义词条再碰到它时
            # 走的就是这个分支 —— 只在新建立时赋 fixed 的话，用户明确说了
            # 「这一条隐去」，跑完还是照常编号替换，等于指令被静默吞掉。
            if not ent.fixed and raw in self.fixed_of:
                ent.fixed = self.fixed_of[raw]
            return ent
        ent = Entity(raw, role=role, kind=kind, page=page, source=source)
        # 用户点名指定了替换方式（含「隐去」）的，把最终替换文本挂上去。
        # 放在这里而不是统一在末尾，是因为同一实体可能被多条通道碰到
        # （先被锚点抽到、又被自定义词条碰到），只有第一次建实体时
        # 赋值才不会把后来的自动通道覆盖掉用户的决定。
        if raw in self.fixed_of:
            ent.fixed = self.fixed_of[raw]
        self.found[key] = ent
        self.order.append(ent)
        return ent


def _extract_anchor_channels(text, marks, bag):
    """通道 1 族（1 / 1.2 / 1.3 / 1.5 / 1.55 / 1.56）：冒号角色锚点、表格姓名字段、
    表格列（HTML/markdown）、无冒号锚点、后置称谓、水印横幅。"""
    # 1) 角色锚点（带冒号：「申请人:张某某，男」）
    for m in _ANCHOR_RE.finditer(text):
        name = _clean_name(m.group("name"))
        # 被换行切断的机构名先接回来，否则半截会被当成人名
        name = _repair_split_org(text, m, name)
        # 字段名被 OCR 粘在姓名后面（「丁某某工作单位」）→ 削掉再判。
        # 不削的话 `_looks_like_name` 直接否决，这个人就从流程里消失了。
        name = _cut_field_tail(name)
        # 抓到的压根就是字段名本身（「被讯问人:性别男」）→ 直接丢。
        # 少了这一关，正文里会出现「记录人【被询问人甲】\_年龄64」
        # 这种把"性别男"当成人名替换掉的句子。
        if _is_junk_name(name):
            continue
        role = m.group("role")
        page = _page_at(marks, m.start())
        # 「申请人:张某某，男」→ name 到逗号截止；若含逗号说明已切开
        if not name:
            continue
        if _is_org(name):
            bag.add(name, role, "org", page, "anchor")
        elif _looks_like_name(name):
            bag.add(name, role, "person", page, "anchor")
        # 既不是机构也不像姓名（「审判长：现在开庭。」）→ 直接丢，
        # 但要进 suspects，让用户知道这里有一处"像是该脱但拿不准"

    # 1.2) 表格类材料的姓名字段（「姓名 赵某某 性别 女」）
    #      必须在无冒号锚点之前：这类材料整篇没有冒号，后面两条通道
    #      一条都不管用，而姓名是它们最该脱的东西。
    for m in _TABLE_NAME_RE.finditer(text):
        name = _clean_name(m.group("name"))
        if not name or name in _TABLE_HEAD or name in _FIELD_LABEL:
            continue
        if _is_org(name) or not _looks_like_name(name):
            continue
        bag.add(name, "姓名", "person", _page_at(marks, m.start()), "table")

    # 1.3) 表格的「姓名列」。列头只写一次，下面几百行的值格没有任何标签，
    #      滚动到第 150 行时「钱某某」和「20170227」在结构上毫无区别 ——
    #      唯一还在的信息是它落在哪一列。见 scan_table_cols。
    for kind, name, pos in list(scan_table_cols(text)) + list(scan_md_tables(text)):
        page = _page_at(marks, pos)
        if kind == "addr":
            # 【列对齐偶尔整体错一格】表头把「传票号」和「客户名称」并进一格
            # 时，数据行却分两格写，列号就整体偏 1：地址列落到日期列上抽出
            # 「20160122」，落到金额列上抽出「100000.00」。实测一份多页
            # 卷宗因此凭空多出数百处"地址"，全是这两个形状。
            # 地址必须有汉字、必须有地址特征字，且不能是纯日期/纯金额。
            if (len(name) >= 6
                    and re.search(r"[\u4e00-\u9fa5]", name)
                    and any(h in name for h in _ADDR_HINT)
                    and not re.fullmatch(r"[\d\s\-./：:年月日]+", name)):
                bag.add(name, "地址", "addr", page, "tablecol")
            continue
        if _is_org(name):
            bag.add(name, "单位", "org", page, "tablecol")
        elif (_looks_like_name(name) and not _is_junk_name(name)
              # 姓名列里还要求姓开头：这一列的值形如「合计」「小计」
              # 「合计:」的汇总行遍地都是，它们同样能通过 _looks_like_name
              # （那个函数只挡"明显不像名字"的），放进来就会把「合计」
              # 两个字当成一个人名，全篇替换。
              and (name[0] in SURNAMES or name[:2] in SURNAMES2 or "·" in name)):
            bag.add(name, "姓名", "person", page, "tablecol")

    # 1.5) 无冒号锚点（「被告人王某亮犯…」）——判决书的主要形态
    for role, name, pos in scan_names_nc(text):
        if _is_org(name) or _is_kept_org(name, bag.mask_judicial, bag.mask_gov):
            continue
        bag.add(name, role, "person", _page_at(marks, pos), "anchor")

    # 1.55) 后置称谓（「韩某某律师」）。阅卷水印、授权委托书上满地都是，
    #       名字在角色词前面，前两条通道都覆盖不到。
    for name, pos in scan_suffix_names(text):
        bag.add(name, "律师", "person", _page_at(marks, pos), "suffix")

    # 1.56) 水印横幅（「郑某某14401202110999999」）。姓名和执业证号贴在一起，
    #       前面那两条通道一条锚角色词、一条锚「律师」二字，都够不着。
    #       姓名登记进来之后，正文里所有「郑某某」都会跟着被替换 ——
    #       实测那处被水印断在句中的「受害情_郑某某况」正是靠这一条才补上。
    for name, pos in scan_wm_banner(text):
        bag.add(name, "律师", "person", _page_at(marks, pos), "watermark")


def _extract_org_channels(text, marks, bag):
    """通道 1.6 / 1.7 / 1.75：裁判机构/机关（受开关控制）、普通单位、个体户/门店。"""
    # 1.6) 裁判机构 / 国家机关——只有用户勾了对应开关才扫，
    #      否则连扫都不扫（扫出来还得再判断要不要保留，白费一遍全篇遍历）
    if bag.mask_judicial or bag.mask_gov:
        for name, kind, wrapped_list in scan_orgs(text, bag.mask_judicial, bag.mask_gov):
            role = "裁判机构" if kind == "judicial" else "机关"
            ent = bag.add(name, role, kind, _page_at(marks, text.find(name)),
                      "orgscan")
            # 「【例甲国际仲裁院】」这种带方括号的写法挂成别名。不挂的话，
            # 带括号那处替换不到（raw 不带括号），正文里就留下一个原文机构名
            # —— 这是真泄漏，不是排版问题。
            if ent is not None:
                for w in wrapped_list:
                    if w != ent.raw:
                        ent.aliases.add(w)

    # 1.7) 普通单位名（公司/律所/事务所/医院/学校）。这条通道没有开关：
    #      当事人单位永远是要脱的，不像法院那样有"保留"的法律依据。
    for name, pos in scan_civil_orgs(text):
        if _is_kept_org(name, bag.mask_judicial, bag.mask_gov):
            continue
        bag.add(name, "单位", "org", _page_at(marks, pos), "orgscan")

    # 1.75) 个体户 / 门店（「福鼎市例辛茶叶店」）。同样没有开关。
    for name, pos in scan_biz_orgs(text):
        if _is_kept_org(name, bag.mask_judicial, bag.mask_gov):
            continue
        bag.add(name, "单位", "org", _page_at(marks, pos), "bizscan")


def _extract_addr_channels(text, marks, bag):
    """通道 2：地址锚点（_ADDR_RE / _ADDR_WEAK_RE）+ 判决落款（_SIGN_RE）。"""
    # 2) 地址锚点
    #    地址也跑在扁平文本上。真实文书里地址几乎必然被硬换行切断
    #    （`…广州市白云\n区鹤龙一路…`），在原样文本上只能抽到「…市白」，
    #    这半截会作为独立实体把整段"占位"掉，剩下的反而露在外面：
    #    正文成了「【地址乙】云区白云湖街道…」。扁平化之后地址是完整的，
    #    换行交给替换环节的容忍空白去处理。
    flat_addr, flat_idx = _flatten(text)

    def _orig_pos(i):
        return flat_idx[i] if 0 <= i < len(flat_idx) else 0
    for m in _ADDR_RE.finditer(flat_addr):
        addr = _cut_addr(_clean_name(m.group("addr")))
        if len(addr) >= 5:
            bag.add(addr, "地址", "addr",
                _page_at(marks, _orig_pos(m.start())), "anchor")
    # 2.1) 「住」+ 地址：只在地址本身带特征词时才认（见 _ADDR_WEAK_RE 注释）
    for m in _ADDR_WEAK_RE.finditer(flat_addr):
        addr = _cut_addr(_clean_name(m.group("addr")))
        if len(addr) < 5:
            continue
        if not any(h in addr[:7] for h in _ADDR_HINT):
            continue
        if not _looks_like_addr(addr):
            continue
        bag.add(addr, "地址", "addr",
            _page_at(marks, _orig_pos(m.start())), "anchor")

    # 2.5) 判决落款：「审判长　蒋某某」。这类位置的角色词可能被排版拆成
    #      单字，普通角色锚点抓不到；但边界清楚（后面就是行尾），
    #      所以单独一条路，直接收名字，不走"姓氏白名单+重复次数"那一套。
    for m in _SIGN_RE.finditer(text):
        name = _clean_name(m.group("name"))
        if not name or _is_junk_name(name):
            continue
        if _is_org(name) or _is_kept_org(name, bag.mask_judicial, bag.mask_gov):
            continue
        role = re.sub(r"[\s\u3000]", "", m.group(0)[:m.start("name") - m.start()])
        bag.add(name, role or "审判人员", "person",
            _page_at(marks, m.start("name")), "sign")


def _extract_dict_channels(text, marks, bag, extra_terms, model_candidates):
    """通道 3 / 4 / 5：自定义词典、并列传递、模型候选。"""
    # 3) 自定义词典
    for term in (extra_terms or []):
        term = term.strip()
        if not term or term not in text:
            continue
        pos = text.find(term)
        page = _page_at(marks, pos)
        # 自定义词条单独一类：用户补的多半是"某个特定称呼/项目名/内部
        # 简称"，混进"姓名"里会让说明文件读起来莫名其妙（茶山 → 人物甲）
        kind = "custom"
        bag.add(term, "", kind, page, "dict")

    # 4) 并列传递：「高某、周某某」这类从头到尾只在并列里出现的人。
    #    必须放在最后——它要拿前面所有通道攒出来的已确认人名当锚。
    known_names = {e.raw for e in bag.order if e.kind == "person"}
    for name, pos in _coord_names(text, known_names).items():
        bag.add(name, "姓名", "person", _page_at(marks, pos), "coord")

    # 5) 本地小模型（DeTars-PII）的候选。**只收人名和地址**。
    #
    # 【为什么只收这两类】它们是规则的结构性短板：锚点式抽取对"纯叙述性
    # 出现"的人名失明（「老板是何某某」前面没有角色词、后面没有冒号、
    # 也不在表格里），地址则挡不住 OCR 变体。实测模型在这两块补上了
    # 规则漏掉的 5/5 已知残留，而数字类（卡号/身份证/电话）数百处全是噪音、
    # 机构名的精度远不如「后缀+地名」那套。
    #
    # 【为什么机构不进这条路】机构默认不脱（「本院认为」一涂整段就废了），
    # 谁是当事人模型判断不了，只能出建议清单让人勾。见 detars_bridge.py。
    #
    # bag.add() 会照常过全部闸门：点名保留、junk 名过滤、机构误判、
    # OCR 残本并入本尊。所以这里只管把候选递进去。
    for mc in (model_candidates or []):
        raw = (mc.get("raw") or "").strip()
        kind = mc.get("kind") or "person"
        if not raw or len(raw) < 2 or raw not in text:
            continue
        pos = text.find(raw)
        if kind == "person":
            bag.add(raw, "姓名", "person", _page_at(marks, pos), "model")
        elif kind == "addr":
            bag.add(raw, "地址", "addr", _page_at(marks, pos), "model")


def _add_partner_tail_aliases(text, order):
    """合伙制机构全称后缀挂别名（「XX事务所（普通合伙）」）。"""
    # 合伙制机构全称后缀（「XX事务所（普通合伙）」）：抽取时按主名收了，
    # 把紧跟的（普通合伙）/（特殊普通合伙）/（有限合伙）挂成别名，避免
    # 正文里留下括注尾巴、映射表也认不出全称。
    _PARTNER_TAILS = ("（普通合伙）", "(普通合伙)", "（特殊普通合伙）",
                      "(特殊普通合伙)", "（有限合伙）", "(有限合伙)")
    for _e in order:
        if _e.kind == "org" and _e.raw:
            for _tail in _PARTNER_TAILS:
                if (_e.raw + _tail) in text:
                    _e.aliases.add(_e.raw + _tail)


def extract_entities(text, extra_terms=None, mask_judicial=False, mask_gov=False,
                     keep=None, manual=None, model_candidates=None):
    """第一遍：从文本里抽实体（不替换）。

    返回 Entity 列表，按首次出现排序（代号分配要按出现顺序，读者才好跟）。

    `manual` 是合并后的手工清单（见 `_norm_manual`）。它取代了原来的
    `extra_terms` + `keep` 两个参数，但两个老参数继续认：外部脚本和
    已有的调用点不用改。

    通道拆分（行为与旧版逐字等价，由 ``tests/test_extract_entities_characterization.py`` 锁死）：
    ``_extract_anchor_channels`` → ``_extract_org_channels`` → ``_extract_addr_channels``
    → ``_extract_dict_channels`` → ``_add_partner_tail_aliases`` → 按首次出现排序。
    """
    if manual is None:
        manual = ([{"term": t, "action": "mask"} for t in (extra_terms or [])]
                  + [{"term": t, "action": "keep"} for t in (keep or [])])
    manual = _norm_manual(manual)
    # 保留项仍走 `_kept_by_user`（含全称/简称联动那些规则），
    # 所以要把它还原成字符串列表喂进去。
    keep = [m["term"] for m in manual if m["action"] == "keep"]
    extra_terms = [m["term"] for m in manual
                   if m["action"] in ("mask", "as", "hide")]
    # as 和 hide 都带 repl（hide 的 repl 在 _norm_manual 里已填成遮蔽符），
    # 两者的区别只在于 repl 是本什么。
    fixed_of = {m["term"]: m["repl"] for m in manual
                if m["action"] in ("as", "hide")}
    marks = page_index(text)
    bag = _EntityBag(keep=keep, fixed_of=fixed_of,
                     mask_judicial=mask_judicial, mask_gov=mask_gov)
    _extract_anchor_channels(text, marks, bag)
    _extract_org_channels(text, marks, bag)
    _extract_addr_channels(text, marks, bag)
    _extract_dict_channels(text, marks, bag, extra_terms, model_candidates)
    _add_partner_tail_aliases(text, bag.order)
    bag.order.sort(key=lambda e: text.find(e.raw) if e.raw in text else 10 ** 9)
    return bag.order


def assign_codes(entities):
    """分配代号：角色 + 甲乙丙（同一角色内按出现顺序）。

    用户选定「角色+序号」，因为它保留了文书逻辑——后续丢给 AI 分析时，
    AI 还分得清谁是原告谁是被告，比纯「人物1/人物2」有用得多。
    """
    counters = {}
    for ent in entities:
        # 用户点名指定了替换词的，不占代号也不编号。占了的话，
        # 后一个真正的实体拿到的序号会往前跳（甲乙之间空一个丙），
        # 说明文件里看着像漏了一条。
        if ent.fixed:
            ent.alias = ""
            continue
        if ent.kind == "addr":
            key = "地址"
        elif ent.kind == "custom":
            key = "词条"
        elif ent.kind == "org":
            key = "公司"
        elif ent.kind == "judicial":
            key = "裁判机构"
        elif ent.kind == "gov":
            key = "机关"
        elif ent.role:
            # 「被申请人一」这类带编号的角色，按基础词归类，
            # 否则「被申请人一/二/三/四」会各占一个序号，甲乙丙丁不够用
            key = re.sub(_ROLE_TAIL + r"$", "", ent.role) or "人物"
        else:
            key = "人物"

        n = counters.get(key, 0)
        counters[key] = n + 1
        # 甲乙丙…用完 10 个就转数字，避免出现奇怪字符
        if n < len(CN_NUM):
            idx = CN_NUM[n]
        else:
            idx = str(n + 1)
        ent.alias = key + idx

        # 机构简称也一起替换，否则「例十二公司」这种简称会漏
        if ent.kind == "org":
            ent.aliases |= _strip_org(ent.raw)

    return entities


#: 「…有限公司（以下简称例七公司）」这类**出处定义**。
#:
#: 【为什么单独做一条规则，而不是靠 _strip_org 派生】
#: 派生只对词典里的地名（深圳/广州/…）有效，一个县级单位（东源）
#: 派不出字号；而文书作者**亲手写下的简称**（例七公司/例五公司）一定
#: 是该主体的合法称呼，作者写的就是答案，不需要猜。
#:
#: 实测一份再审卷宗：当事人简称残留上千次，
#: 换出来的文本里「【公司乙】（下称『例五公司』）」这种句子一大片——
#: 全称认出来了，简称却一处未脱。
_DEF_ALIAS = re.compile(
    r"[（(]\s*(?:以下简称|下称|以下称|简称)\s*[“\"「『]*([^）)“”\"「」『』，。；;、]{2,12})"
    r"\s*[”\"」』]*\s*[）)]")


def collect_def_aliases(text, entities):
    """把原文里作者**亲手定义**的简称（以下简称 X）挂回对应实体。

    关联方式：括号前面紧邻的实体（就是这段定义的主体）。
    兜底：若前面不是实体但 X 能对上某个实体的 raw 或派生别名，
    也认它 —— 有些写法是「甲方 东源例七建筑工程有限公司（以下简称
    例七公司）」，前面的实体就是它。

    返回 (命中数, 未挂上列表) 供测试用。
    """
    if not text or not entities:
        return 0, []
    # 把 text 里每个实体出现区间记下来，方便找"括号前最近的那个"
    occ = []
    for ei, e in enumerate(entities):
        forms = {e.raw} | set(e.aliases or ())
        forms = {f for f in forms if f and len(f) >= 2}
        for f in forms:
            start = 0
            while True:
                p = text.find(f, start)
                if p < 0:
                    break
                occ.append((p, p + len(f), ei))
                start = p + 1
    # 按起点排序后，每次括号去查 start <= m.start() 的最近一条（做个小索引）
    occ.sort()
    n, loose = 0, []
    for m in _DEF_ALIAS.finditer(text):
        alias = m.group(1).strip()
        if not alias or len(alias) < 2:
            continue
        # 它自己不能已经是实体 raw（不然是括号里又出现了一个全称）
        if any(a == alias for a in (e.raw for e in entities)):
            continue
        hit = None
        for _s, e, ei in occ:
            if e <= m.start():
                hit = ei
            else:
                break
        if hit is None:
            loose.append(alias)
            continue
        # 只给机构挂：这个别名听起来像公司/厂（带后缀）或至少形似字号
        tgt = entities[hit]
        if tgt.kind != "org":
            loose.append(alias)
            continue
        tgt.aliases.add(alias)
        n += 1
    return n, loose
