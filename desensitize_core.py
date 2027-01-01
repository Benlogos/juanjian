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
from functools import lru_cache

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

# ------------------------------------------------------------------
# 无冒号形态：「被告人王某亮犯诈骗罪」
#
# 这是判决书/裁定书里人名的主要出现方式。只做「角色：姓名」的话，
# 实测刑事案卷人名召回直接是 0（一个都没抽到，全部漏网）。
#
# 难处是名字在哪里结束——没有冒号也没有逗号。解法是「姓氏白名单 +
# 最长且全文重复出现」：
#   被告人王某亮兄弟二人 → 候选 王某(高频)/王某亮(6次)/王某亮兄(1次)
#      → 取「出现>=2次」里最长的 = 王某亮 ✓
#   被告人到案后如实供述 → 「到」不是姓 → 直接排除，不用维护人名词典
#

# 复姓：这类名字 3-4 字
SURNAMES2 = ("欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "尉迟", "公孙",
             "慕容", "长孙", "宇文", "司徒", "司空", "令狐", "夏侯", "万俟",
             "闻人", "赫连", "澹台", "濮阳", "公冶", "申屠", "轩辕", "端木",
             "独孤", "南宫", "西门")

# 姓氏开头的常用词，必须挡掉。这张表是按上面 100 个姓氏逐字过出来的，
# 每一条都是真实会出现在案卷里的高频词（不做这一步，「万元」「余额」
# 「任何」「严重」「陈述」全会被当人名替换）。
_NOT_NAME = set("""
万元 余额 任何 付款 钱款 严重 严格 严厉 陈述 高于 高级 金额 金融 方式
方法 方向 方面 由于 于是 曾经 白色 顾问 程序 感谢 向上 向本 陆续 何时
任何 许可 许多 范围 严格 武力 毛利 田间 史记 龙眼 钟头 杜绝 防止
""".split())

# find_suspects 里"姓氏开头候选"的前置上下文白名单。
#
# 为什么需要它：不加这层，「请陈述你方」「鉴于乙方」「你方基本情况」都会被
# 当成漏掉的人名报出来（"陈""于""方"都是姓）。真正的人名前面，几乎总是
# 标点、行首，或者「人/工/同」这类人物指称——线索不在名字本身，在它前面那个字。
_SUS_CTX = set("人同员伴伙" "与和及向由经被将把对为在"
               "、，。；;：:（()）【】“”\"' \n\t\u3000-—…")

# 复姓首字索引：find_suspects 要对全文每个姓氏字扫一遍，原来逐字都对
# SURNAMES2 做 startswith，2 万个位置 × 27 个复姓 = 50 万次调用。先按首字
# 建索引，只有首字属于复姓的才继续比。结果与原来完全一致。
_SURNAMES2_BY_FIRST = {}
for _s2 in SURNAMES2:
    _SURNAMES2_BY_FIRST.setdefault(_s2[0], []).append(_s2)

#: 「后面跟着行政区划骨架」= 这是个地名，不是人名。
#: 「白沙」是姓白开头，「白沙黎族自治县」却是县名；只看姓氏和重复次数
#: 分不开这两件事，但看成名之后紧跟的那个词就一目了然。
_ADMIN_LOOK = re.compile(
    r"^[\u4e00-\u9fa5]{2,6}(?:省|市|自治区|自治州|自治县|县|区|镇|乡|族)")

# 能直接接人名的角色词（判决书里绝大多数是这种无冒号形态）# 不含 甲乙方：合同里的「甲方向乙方」后面跟的是虚词不是人名，
# 真名在冒号那边（甲方:张三），那一路由 _ANCHOR_RE 负责。
_ROLE_NC = [
    "被告人", "被害人", "犯罪嫌疑人", "自诉人", "上诉人", "原审被告人",
    "原审原告", "附带民事诉讼原告人", "附带民事诉讼被告人", "罪犯",
    "被不起诉人", "证人", "报案人", "举报人", "申请人", "被申请人",
    "原告", "被告", "第三人", "法定代表人", "委托代理人", "辩护人",
    "负责人",
    # 庭审笔录里发言人标注是「原告代理人张某某：」，没有冒号接在角色词后面，
    # 靠冒号锚点抓不到，必须让无冒号扫描认识这两个角色。
    "原告代理人", "被告代理人", "第三人代理人", "上诉人代理人",
    "委托诉讼代理人", "诉讼代理人", "审判长", "审判员", "人民陪审员",
    "书记员", "法官助理",
    # 判决书里"另一名同案人"的常见引法：「同案人吴某某的供述」。不认这类
    # 角色词，吴某某只能靠"姓氏+重复"被报成疑似，全文两处都脱不掉。
    "同案人", "同案犯", "共犯", "同伙",
    # 证据清单/情况说明里常见「被告员工孙某某的微信记录」——
    # 这里没有像样的角色词，但「员工」后面接的确实是自然人。
    "员工", "职工",
    # 笔录类（见 ROLE_WORDS 同一段的说明）。笔录里的人名几乎全是
    # 「讯问人 XXX」「被讯问人 XXX」这种无冒号形态，冒号锚点够不着。
    "讯问人", "被讯问人", "询问人", "被询问人", "记录人",
    "侦查人员", "办案人", "持有人", "辨认人", "被辨认人",
    "检查人", "提取人", "搜查人", "清点人", "见证人",
    # 卷内目录的签署栏（「立卷人」「审核人」）。这两个字段的值是空格
    # 分隔的人名列表，压在 <td> 里，抽不到就等于目录那一页白脱。
    "立卷人", "审核人", "装订人", "归档人", "保管人", "制作人",
]

#: 签署类字段。格子里填的**就是**人名，没有「姓名」二字引导，
#: 也往往只出现一次（卷内目录只有一页），`_pick_name` 的
#: 「全文出现 ≥2 次才认」在这批名字上必然失守。
_SIGN_FIELD_ROLE = frozenset((
    "立卷人", "审核人", "装订人", "归档人", "保管人", "制作人",
    "讯问人", "被讯问人", "询问人", "被询问人", "记录人", "见证人",
    "持有人", "辨认人", "检查人", "提取人", "移交人", "接收人", "签收人",
))


def _pick_sign_name(run):
    """签署栏里的名字：只出现一次，靠全文频次认不出来。

    判据收到最紧：2~3 个汉字、姓开头，而且**必须把 run 用完** ——
    run 是 `[\\u4e00-\\u9fa5]{2,4}`，用完就说明右边紧邻的是空格/标签/行尾，
    是个干净的词边界。不用完说明后面还粘着汉字，那多半是
    「被告人王五在案发后」这类动词粘连，宁可漏。
    """
    for n in (3, 2):
        if len(run) == n:
            c = run[:n]
            if c in _NOT_NAME or c in _ROLE_SET or _is_junk_name(c):
                return ""
            if not _looks_like_name(c):
                return ""
            return c
    return ""

# (?<![本该]) 是为了挡「本申请人郑重承诺」「该被告人」这类——
# 前面加个「本」说明它是在指代自己，不是在引出一个名字。
_RE_ROLE_NC = re.compile(
    r"(?<![本该])"
    r"(?:" + "|".join(sorted(_ROLE_NC, key=len, reverse=True)) + r")" + _ROLE_TAIL)

# 冒号捕获里经常抓到的是"下一个字段名"而不是人名：
#   「乙方:\n\n签订时间:2017年」→ 抓到 签订时间
#   「甲方:\n\n乙方（借款人2）:某甲」→ 抓到 乙方（借款人2）
# 这些必须以字段名开头，认出来直接丢。
_JUNK_LABELS = (
    "甲方", "乙方", "丙方", "丁方", "签订时间", "签署时间", "签订日期",
    "日期", "时间", "地址", "住址", "住所", "电话", "手机", "传真", "邮箱",
    "邮编", "开户", "账号", "帐号", "户名", "签名", "签字", "盖章", "备注",
    "联系人", "联系方式", "编号", "合同编号", "案号", "事由", "金额",
    "借款金额", "利率", "期限", "用途", "担保", "保证", "见证", "审核",
    "经办", "承办", "书记员", "审判员", "审判长", "本页", "附件", "注",
    # 笔录表头的身份字段。OCR 出来的笔录是「被讯问人 性别 男 年龄 64
    # 民族 汉 学历 初中 工作单位 …」一路平铺，冒号锚点一旦跨行捕获，
    # 抓到的就是这些字段名本身。实测：一份多页卷宗里抽出了 raw 为
    # 「性别」「性别男」「性别女」「工作单位」四个"人"，于是正文成了
    # 「记录人【被询问人甲】\_年龄64」「【记录人甲】及职务无」。
    "性别", "年龄", "民族", "学历", "籍贯", "国籍", "职务", "职业",
    "文化程度", "婚姻状况", "政治面貌", "工作单位", "所在单位", "现住",
    "户籍", "证件", "身份证", "出生", "出生日期", "照片", "签名捺印",
)


def _is_junk_name(name):
    """捕获到的"名字"其实是字段名/占位符"""
    if not name:
        return True
    for lab in _JUNK_LABELS:
        if name.startswith(lab):
            return True
    return False


#: 中文姓名里绝对不会出现的身份字段词。判据用 `in`（出现即可）而不是
#: `startswith`：表头被切下来的碎片常常**不含开头**的字 ——
#: 「工作单位及职务无」被裁掉前面一截，剩下「作单位」。
_FIELD_IN_NAME = ("单位", "性别", "年龄", "民族", "学历", "籍贯", "国籍",
                  "职务", "职业", "证件", "婚姻", "程度", "号码", "号码为",
                  "出生", "住址", "地址", "电话", "手机")


# 姓名里几乎不会出现的字。
#
# 为什么必须要这一关：庭审笔录里「审判长：现在开庭。」「审判长：被告，请陈述」
# 会让冒号锚点抽出「现在开庭」「被告」当人名 —— 而实体一旦登记，就**全文替换**，
# 实测「被告」被抽出后，整篇 9 处「被告」全变成【审判长甲】，正文直接不能读。
# 这类错误是"一错全错"，比漏脱更难发现（预览里看着挺正常，因为满屏都是代号）。
#
# 【踩过的坑】第一版用单字黑名单，把「年/月/日」也列了进去，结果
# 「审判员：张某月」这种真名因为带「月」被整条丢掉。**姓名用字和虚词
# 大面积重叠**，逐字判断注定误伤。改成只看"开头是不是明显的非姓名短语"。
_NAME_PREFIX_BAN = (
    "现在", "今天", "刚才", "以上", "以下", "本案", "双方", "根据", "依照",
    "经查", "综上", "此外", "另外", "是否", "关于", "对于", "由于", "据此",
    "现本", "本院", "本庭", "请", "无异议", "同意", "不同", "有异议",
)

# 这些是"角色词本身"，不是名字（`审判长：被告，请陈述` 里的「被告」）
_ROLE_SET = set(ROLE_WORDS)


def _looks_like_name(name):
    """这个捕获结果像不像一个中文姓名。

    只用来挡"明显不是名字"的，不追求把姓名识别全——宁可放过可疑的，
    也不要因为姓氏表不全把真名（贺某某、阿卜杜拉）挡在门外。
    """
    if not name or len(name) < 2:
        return False
    if name in _ROLE_SET:
        return False
    if "·" in name:                       # 少数民族姓名的间隔号
        return len(name) <= 12
    if len(name) > 6:                     # 中文姓名极少超过 6 字
        return False
    # 名字里带着身份字段的词，一定不是名字，而是表头被切下来的一截：
    # 「工作单位及职务无」被削成「作单位」、「性别男\_年龄64」被切成
    # 「性别男」。这类碎片一旦当成人名，正文就成了
    # 「工【讯问人甲】及职务无」——比漏脱更让人看不懂。
    if any(w in name for w in _FIELD_IN_NAME):
        return False
    return not any(name.startswith(p) for p in _NAME_PREFIX_BAN)

# 地名形态：省/市/县/区 + 村/镇/街/号…（刑事案卷里往往能定位到具体人）
_RE_PLACE = re.compile(
    r"[\u4e00-\u9fa5]{2,6}(?:省|自治区|市)?"
    r"[\u4e00-\u9fa5]{2,6}(?:市|县|区)"
    r"[\u4e00-\u9fa5]{1,12}(?:村|镇|乡|街道|社区|小区|大厦|花园|广场|"
    r"路|街|巷|号|工业园|开发区)")

# 地址锚点：住址 / 住所 / 户籍地 后面到句号
#
# 两条经验都是从真实裁定书上打出来的：
#  1. 「住所地」后面**通常不带冒号**（`住所地广东省广州市白云区…`），
#     原来强制要求冒号，结果整份裁定书一处地址都没抽到。
#  2. 地址几乎必然被 PDF 硬换行切断（`…广州市白云\n区鹤龙一路…`）。
#     所以要允许跨行，但只接「以区/县/路/街…开头」的下一行——
#     无脑接下去会把下一条当事人信息也吃进地址里。
_ADDR_RE = re.compile(
    r"(?P<label>住址|住所地|住所|户籍所在地|户籍地|所在地|地址|现住址|经常居住地|送达地址)"
    r"[\s\u3000]*[:：]?[\s\u3000]*"
    r"(?P<addr>[^。；;，,\n]{5,60}"
    r"(?:\n[\s\u3000]*(?=[区县路街号镇村巷弄苑园])[^。；;，,\n]{1,60}){0,2})"
)

# 「住」这个字在文书里也常引地址（`，住广东省广州市…`），但它同时也是
# 「居住/住宅/住房/住所」的首字，不能无条件当锚点。
#
# 负向前瞻是必须的：不加的话 `住所地广东省…` 会被这条抢走，label 只吃掉
# 一个「住」，剩下的「所地广东省广州市白」变成实体名 —— 实测真实裁定书里
# 地址全成了这种碎片，替换后正文出现 `住【地址甲】云区…`。
_ADDR_WEAK_RE = re.compile(
    r"(?P<label>住)(?![址所宅房户建])"
    r"[\s\u3000]*[:：]?[\s\u3000]*"
    r"(?P<addr>[^。；;，,\n]{5,60}"
    r"(?:\n[\s\u3000]*(?=[区县路街号镇村巷弄苑园])[^。；;，,\n]{1,60}){0,2})"
)

_ADDR_HINT = ("省", "市", "区", "县", "路", "街", "道", "号", "镇", "村",
              "巷", "弄", "苑", "园", "大厦", "广场", "工业园", "开发区", "巷")

# 「住」这种弱锚点必须再加一道结构关：光看"前面几个字里有没有区/路/号"不行，
# 因为「居住地 的 社区矫正机构…」里有一个「区」（社区），于是整段政策原文
# 被当成地址脱掉。地址是有固定骨架的：**行政区划 + 街道/路/门牌**。
_ADDR_LOOKS = re.compile(
    r"^(?:[\u4e00-\u9fa5]{2,6}(?:省|自治区|市|区|县|镇|乡|街道|村))"
    r"|^(?:[\u4e00-\u9fa5]{2,8}(?:路|街|大道|大道|巷|弄|村|苑|园|大厦|广场|"
    r"工业园|开发区|小区|花园))"
)


def _looks_like_addr(addr):
    """地址得有个地址的样子，否则不认。

    这一关是拿来挡「居住地 的 社区矫正机构或者有关社会组织进行调查评估」
    这类政策原文的——它们含「区」字，能骗过"前 7 字里有特征词"的旧判据，
    但开头并不是行政区划，骨架不对。
    """
    return bool(_ADDR_LOOKS.match(addr.strip()))

# 判决书/裁定书落款：「审判长　蒋某某」「审 判 员 蒋某某」。
# 角色词本身会被排版拆成单字（分散对齐），所以每个字之间都要允许空白。
# 这种形态下名字后面就是行尾，边界比别处清楚得多，可以放心收 2-4 字。
_SIGN_ROLE = ("代理审判员", "人民陪审员", "首席仲裁员", "法官助理",
              "审判长", "审判员", "书记员", "执行员", "检察员", "公诉人",
              "仲裁员", "速录员")


def _role_spaced(role):
    return r"[\s\u3000]*".join(role)


_SIGN_RE = re.compile(
    r"(?:" + "|".join(sorted((_role_spaced(r) for r in _SIGN_ROLE),
                             key=len, reverse=True)) + r")"
    r"[\s\u3000]+"
    r"(?P<name>[\u4e00-\u9fa5·]{2,4})"
    r"(?=[\s\u3000]*(?:\n|$))",
    re.M,
)

# 单位名：以这些词结尾的视为机构
_ORG_SUFFIX = ("有限公司", "股份有限公司", "有限责任公司", "有限司", "公司", "厂",
               "研究院", "研究所", "事务所", "律师事务所", "医院", "学校",
               "大学", "银行", "支行", "分行", "合作社", "中心", "集团")

# ------------------------------------------------------------------
# 普通单位的独立扫描
#
# 这是真实裁定书打出来的缺口。原来普通公司/律所**只作为"某个角色的值"**
# 被抽到（`原告：XX公司`），一旦出现在没有角色锚点的位置就整条漏掉：
#     「，广东例癸律师事务所律师」
#     「由福建省例州市建筑工程有限公司负担」
# 真实裁定书里两家律所全部漏脱，就是死在这里。
#
# 所以单开一条扫描。左边界直接复用 _org_left（地名链 + 字号），
# 不另造一套解析——那套是踩过"吃穿整句"的坑之后才收敛出来的。
#
# 刻意不收的单字/短后缀：单独的「公司」「厂」「中心」。
# 「中心」尤其危险（购物中心、服务中心、调解中心），
# 而「XX有限公司」已经能被「有限公司」覆盖，没必要冒险。
ORG_CIVIL = ("股份有限公司", "有限责任公司", "集团有限公司", "有限公司",
             "税务师事务所有限公司", "会计师事务所有限公司", "有限司",
             "律师事务所", "会计师事务所", "税务师事务所", "专利代理事务所",
             "资产评估事务所", "知识产权代理事务所", "事务所",
             "研究院", "研究所", "设计院", "医院", "学校", "大学",
             "专业合作社", "合作社", "集团")

# 指代自己的说法，不是机构名
_ORG_PRONOUN = ("本公司", "该公司", "贵公司", "我公司", "你公司", "其公司",
                "本单位", "该单位", "贵所", "本所", "该所")

#: 角色词的末字集合（告/人/员/方/长…）。机构名左边界吃到这些字，
#: 说明已经咬进「原告」「代理人」「甲方」这类角色词里了。
_ROLE_TAIL_CHARS = {r[-1] for r in ROLE_WORDS}

_PAREN_PAIR = {")": "(", "）": "（"}

#: 序数词单字。判断「第」后面是不是接序数用。
_ORD_CHARS = set("一二三四五六七八九十")


_RE_NEWLINE = re.compile(r"[\r\n]")


class _FlatIndex:
    """`_flatten` 的位置映射：按需把扁平下标换算回原文下标。

    以前 `_flatten` 逐字符 append 一个 Python 列表当映射，100 万字光建这个
    列表就要几百毫秒；其实下游只在「给命中的机构名换回原文位置」时读几个
    下标。改成只记换行位置，换算时二分，接口保持不变（len / 下标）。"""
    __slots__ = ("n", "shifts")

    def __init__(self, n, shifts):
        self.n = n
        self.shifts = shifts

    def __len__(self):
        return self.n

    def __getitem__(self, i):
        if i < 0:
            i += self.n
        if i < 0 or i >= self.n:
            raise IndexError(i)
        return i + bisect.bisect_right(self.shifts, i)


def _flatten(text):
    """去掉硬换行，返回 (扁平文本, 一维位置映射)。

    PDF 硬换行几乎必然把实体切断——真实裁定书里满是
    `原告广州例一科技有限\\n公司`。在带换行的原样文本上，任何正则
    都接不起来，于是整条实体漏脱；而漏脱是静默的（自检也按字面找）。

    所以：**扫描在扁平文本上做，位置用映射表换回原文取页码**。
    检测与排版解耦，这个坑只解决一次。
    """
    if "\r" not in text and "\n" not in text:
        return text, _FlatIndex(len(text), [])
    shifts = [m.start() - j for j, m in enumerate(_RE_NEWLINE.finditer(text))]
    flat = _RE_NEWLINE.sub("", text)
    return flat, _FlatIndex(len(flat), shifts)


def _skip_paren(text, pos):
    """pos 左边紧邻右括号时，跳过整个括号组，返回左括号的位置。

    「例十牌(广州)钟表有限公司」——半角括号把名字切成两段，
    `_take_brand` 走到 '(' 就停，只肯给「钟表有限公司」。
    替换后正文成了「例十牌(广州)【公司丁】」：看着"处理过了"，
    实质前半截真名原样留在纸面上，比完全不脱更危险。

    【但有一种括号绝对不能跨】「河源市例三投资集团有限公司（下称例三
    集团）欠河源市例四建材有限公司」——括号里是**别名的定义**，括号
    后面还跟着"欠…的款"，那是另一个主体。把它当"名字的一部分"跨过去，
    会得到 33 个字、包含两个公司名的幽灵实体。
    判据：括号里有「下称/简称/又称/又名/原名/曾用名/别名/以下简称」这类
    定义词 → 它定义了别名，不是在补充这个公司的地名，停在这里不跨。
    """
    if pos <= 0 or text[pos - 1] not in _PAREN_PAIR:
        return pos
    close = text[pos - 1]
    open_ = _PAREN_PAIR[close]
    depth = 1
    j = pos - 2
    start = -1
    while j >= 0:
        c = text[j]
        if c == close:
            depth += 1
        elif c == open_:
            depth -= 1
            if depth == 0:
                start = j
                break
        elif c == "\n":
            return pos            # 括号跨行、已经不成对了，别冒险
        j -= 1
    if start < 0:
        return pos
    inner = text[start + 1:pos - 1]
    if any(k in inner for k in _DEF_ALIAS_WORDS):
        return pos            # 这是"以下简称"式的别名定义，不是名字的一部分
    return start


#: 形如「（下称XX）」「（以下简称XX）」的括号 —— 别名定义。
_DEF_ALIAS_WORDS = ("下称", "以下简称", "以下称", "简称", "又称", "又名",
                    "原名", "曾用名", "别名")


#: 括号深度表缓存（按文本对象身份命中，最近 3 份）。
#: `_inside_paren` 原来每调一次就从 pos 往左扫到行首；`_expand_org_left`
#: 每向左扩一个字就调一次，遇到没有换行的长行（表格/流水账）会退化成 O(n²)——
#: 实测数万字卷宗光这一处就占 0.2s+。改为一次 O(n) 预计算「每个位置是否
#: 在某段未闭合括号内」，之后 O(1) 查表。只留最近 3 份，不会长期占内存。
_INSIDE_PAREN_CACHE = []


def _inside_paren_map(text):
    """预计算 inside[pos]：pos 左边（同一行内）是否有未闭合的左括号。"""
    for cached_text, cached_map in _INSIDE_PAREN_CACHE:
        if cached_text is text:
            return cached_map
    n = len(text)
    marks = bytearray(n + 1)
    stack = 0
    for i, ch in enumerate(text):
        if ch == "(" or ch == "（":
            stack += 1
        elif ch == ")" or ch == "）":
            if stack > 0:
                stack -= 1
        elif ch == "\n":
            stack = 0
        if stack > 0:
            marks[i + 1] = 1
    _INSIDE_PAREN_CACHE.insert(0, (text, marks))
    del _INSIDE_PAREN_CACHE[3:]      # 留最近 3 份（机构/经营主体各自扁平稿）
    return marks


def _inside_paren(text, pos):
    """pos 是不是落在某段括号的**内部**（左边最近的括弧未闭合）。

    只做一件小事：从 pos 往左数括弧，遇到左括号（未配对）就返回 True。
    用于 `_expand_org_left` 停下：名字不能横穿括号去咬括号里的别名词。
    """
    if pos <= 0 or pos > len(text):
        return False
    return bool(_inside_paren_map(text)[pos])


#: 句子残留的末字。机构名左边界被向左扩穿时，紧贴地名前面那截通常
#: 以这些字收尾：「另查明李四**系**广州…」「本案**由**深圳市…**办理**」。
#: 中文公司名不会以它们结尾，所以拿它们当切点很安全。
_STOP_TAIL = set("系为是由的与和及在向从对于等称即其该本此据经查因故")


def _snap_place(text, pos, end):
    """把机构名的左边界快照到地名上。

    【为什么需要这条】`_take_brand` 判断"能不能再往左吃"的唯一证据是
    「这一截在全文出现过 ≥2 次」。可机构名一旦在文书里反复出现，
    **它的任何前缀（连「告广州例一」都算）重复次数完全一样**，
    证据彻底失效，于是一路吃穿到「原告广州例一科技有限公司」——
    替换后正文变成「原【公司甲】」，把"原告"咬掉半个字。
    这比漏脱更难发现：满屏都是代号，看着挺正常。

    中文机构名是「地名 + 字号 + 行业 + 组织形式」，地名几乎总在最外层，
    而且地名可以穷举（_PLACE_PREFIX）。所以用白名单替掉那个失效的
    重复次数判据：名字里若在地名之前还剩一小截，且那一小截 ≤2 字
    （「告」「张某」）或末字是角色词末字（「…人」「…员」「…方」），
    就认定它是吃穿的残留，从地名处重新起算。
    """
    if pos <= 0:
        return pos
    name = text[pos:end]
    best = -1
    for p in _PLACE_PREFIX:
        i = name.find(p)
        if i >= 0 and (best < 0 or i < best):
            best = i
    if best < 0:
        return pos
    head = name[:best]
    if not any("\u4e00" <= c <= "\u9fa5" for c in head):
        return pos          # 左边只是括号/标点，不是"吃穿残留"，别把左括号切掉
    if len(head) <= 2 or head[-1] in _ROLE_TAIL_CHARS:
        return pos + best
    # 地名前面那截的末字是虚词/系动词 → 它是上一句的残留，不是字号。
    #
    # 「另查明李四系广州例一科技有限公司」：`_expand_org_left` 向左扩到
    # 标点，把「另查明李四系」整段吃了进来。这条幽灵实体比真的公司名更长，
    # 于是消歧时它赢 —— 正文印成「【公司乙】法定代表人」，把「另查明李四系」
    # 一起涂掉；更糟的是用户在手工清单里点名处理「广州例一科技有限公司」
    # 时，命中的是幽灵那一条，用户的指令等于没生效。
    #
    # 中文公司名不会以「系」「为」「是」这类字结尾再接地名，这条判据很窄。
    if head and head[-1] in _STOP_TAIL:
        return pos + best
    # 地名出现在前 4 个字之内，几乎不可能是"字号里的字"——
    # 「遂组织例乙建工集团」这种，前面那截是上一句的动词短语（向左扩展
    # 时吃进来的），从地名处重新起算才是对的。
    # 但括号里的地名不算：「例十牌(广州)钟表有限公司」的「广州」是括号
    # 补充说明，从它起算会得到「广州)钟表有限公司」——括号还断了一只。
    if best <= 4 and "(" not in head and "（" not in head:
        return pos + best
    return pos


#: 行业词 / 通用词。机构名 = 地名 + 字号 + 行业 + 组织形式。
#: 只有地名+行业、没有字号的名字是**不完整的**：
#: 「建设工程有限公司」「建筑工程有限公司」「建设有限公司」——
#: 这种半脱比不脱更糟：看着"处理过了"，真正的字号（人无二名的那个
#: 真名）还整整齐齐留在纸面上。
_ORG_GENERIC = (
    "建设", "建筑", "建工", "工程", "科技", "技术", "贸易", "实业", "电子",
    "信息", "网络", "医疗", "医药", "机械", "化工", "装饰", "安装", "市政",
    "交通", "水利", "电力", "通信", "物流", "咨询", "管理", "服务", "置业",
    "房地产", "文化", "传媒", "教育", "投资", "控股", "集团", "发展",
    "制造", "食品", "农业", "环保", "能源", "材料", "设备", "器材", "物资",
    "供应链", "设计", "勘察", "监理", "劳务", "人力", "资源", "国际", "联合",
    "有限", "股份", "责任", "公司", "企业", "事务所", "研究院", "研究所",
    "医院", "学校", "大学", "合作社", "中心", "律师", "会计师", "税务师",
    "专利代理", "资产评估", "知识产权代理", "第一", "第二", "第三", "第四",
    "第五", "第六", "第七", "第八", "第九", "第十",
    # 序数词单字：「例甲省第六工程有限公司」左边界卡在「第」上（"第"是虚词），
    # 只能给到「六工程有限公司」；把单字序数也算进行业词，这段就能被判成
    # "没有字号"，从而退回向左扩展。
    "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
)
_ORG_GENERIC_SORTED = sorted(_ORG_GENERIC, key=len, reverse=True)

#: 名字前面常见但不是名字一部分的标签词。和角色词一样要削掉：
#: 「执业机构海南例癸律师事务所」里的「执业机构」是字段名。
_LABEL_PREFIX = ("执业机构", "工作单位", "所在单位", "所属单位", "挂靠单位",
                 "用人单位", "服务单位", "所在公司", "任职单位", "委托单位")

#: 字段名。这类词只可能出现在机构名的**后面**，另起一行开始下一个字段，
#: 绝不可能出现在机构名内部。它有两个用处：
#:   a) 拦住"跨行接续"——`原告：深圳市例二电子科技有限公司\n法定代表人：顾某某`
#:      这条锚点如果把下一行接进来，就得到「深圳市例二电子科技有限公司法定
#:      代表人」这么个机构名，替换后正文里「法定代表人」四个字没了，而
#:      说明文件里凭空多一家不存在的公司。
#:   b) 机构名尾部一旦出现，就地截断（`_cut_org_tail`）。
_FIELD_LABEL = ("法定代表人", "主要负责人", "法定代理人", "委托诉讼代理人",
                "委托代理人", "诉讼代理人", "负责人", "案号", "案由",
                "职务", "住所地", "住址", "地址", "户籍地", "联系电话",
                "联系方式", "电话", "身份证", "统一社会信用代码", "注册号",
                "成立日期", "注册资本", "经营范围", "原告", "被告",
                "第三人", "上诉人", "被上诉人", "申请人", "被申请人",
                "提交人", "提交日期", "证据名称", "证明目的", "页码", "备注",
                "审判长", "审判员", "书记员")


def _left_ok(text, start):
    """这个左边界是不是"切干净了"。

    `_org_left` 解析不动就返回，返回的位置可能停在半个名字中间
    （「成都例十三科」→ 被截断，给出「例十三科技有限公司」）。
    判据看**左边那个字**：
      · 标点/空白/数字 → 边界天然成立
      · 虚词（的了在…） → 左边不可能是名字的一部分
      · 角色词末字（告/人/员/方） → 已经咬到「原告」「代理人」里了
    其余都说明名字还没到头，得继续向左找。
    """
    if start <= 0:
        return True
    c = text[start - 1]
    if not ("\u4e00" <= c <= "\u9fa5"):
        return True
    if c in _EXPAND_STOP:
        return True
    if c in _ROLE_TAIL_CHARS:
        return True
    return False


def _has_brand(name):
    """名字里到底有没有"字号"（真名），还是只剩地名 + 行业词。

    `_org_left` 只肯吃到有"重复出现"证据的地方。字号在整份文书里
    只出现一次时，它常常停在行业词边上，给出「建设工程有限公司」这种
    残缺名。这里做一次体检：把地名、组织形式、行业词全剥掉，还剩字
    就是字号；一个字都不剩，说明名字是残的，得退回向左扩展再捞一次。
    """
    core = name
    for suf in sorted(set(_ORG_SUFFIX) | set(ORG_CIVIL), key=len, reverse=True):
        if core.endswith(suf) and len(core) > len(suf):
            core = core[: -len(suf)]
            break
    for pre in _PLACE_PREFIX:
        if core.startswith(pre) and len(core) - len(pre) >= 2:
            core = core[len(pre):]
            break
    i = 0
    while i < len(core):
        for g in _ORG_GENERIC_SORTED:
            if core.startswith(g, i):
                i += len(g)
                break
        else:
            return True          # 还剩不能归入行业词的字 → 这就是字号
    return False                 # 整段都能拆成行业词 → 没有字号


def _trim_role_prefix(cand):
    """削掉扩展时误吃进来的「原告」「被告」「执业机构」这类前缀。"""
    changed = True
    while changed and len(cand) > 6:
        changed = False
        for r in sorted(set(_ROLE_SET) | set(_LABEL_PREFIX), key=len, reverse=True):
            if cand.startswith(r) and len(cand) - len(r) >= 5:
                cand = cand[len(r):]
                changed = True
                break
    return cand


def _expand_org_left(text, start, limit=14):
    """左边界解析失败时的退路：向左扩到标点/虚词/行首。

    什么时候会走到这儿：机构名在整份文书里**只出现一次**。
    `_take_brand` 的核心证据是"这个字号全文出现≥2次"，只出现一次时
    证据不成立，`_org_left` 就只肯给到后缀本身（「律师事务所」），
    于是「广东例癸律师事务所」整条漏脱——真实裁定书里两家律所正是这么漏的。

    扩展有风险（会吃进「原告」「由」这类引导字），所以分两步收口：
    遇虚词就停，剩下的再交给 _trim_role_prefix 削角色词前缀。
    """
    j = start
    floor = 0
    crossed = False
    while j > 0 and start - j < limit:
        c = text[j - 1]
        # 「被告：成都例十三科技有限公司」——冒号右边是字段值，名字从冒号
        # 右边开始。不跨过这个冒号，就只能在「远海」停下，得到
        # 「例十三科技有限公司」，把「成都」两个字留在外面（半脱）。
        # 只放行一次，而且跨过之后仍受虚词/角色词末字的约束。
        if c in "：:" and not crossed:
            j -= 1
            floor = j + 1
            crossed = True
            continue
        if not ("\u4e00" <= c <= "\u9fa5"):
            break
        # 「例甲省第六工程有限公司」：左边界卡在「第」上（"第"是虚词），
        # 只能给到「六工程有限公司」。序号前的「第」必须放行，
        # 否则整家公司的名字就少了一个字，看着像残本。
        if c == "第" and j < len(text) and text[j] in _ORD_CHARS:
            j -= 1
            continue
        if c in _EXPAND_STOP:
            break
        # 【"（下称例三集团）"的"下称"不是名字的一部分】实测「…（下称例三
        # 集团）欠…」：`_org_left` 正确只给了「例三集团」，但它的长度 4<6
        # 触发了本函数的退路，一路往左扩，吃进「下称」，实体变成
        # 「下称例三集团」——它还会把别名「下称」挂上，于是**全文每一处
        # 「下称」都被替换成公司代号**（「下称」这两个字直接没了）。
        #
        # 判法不是"遇到括号就停"（那要靠 j 的落点，中文括号一碰就错位），
        # 而是**回头看一眼**：如果当前这个 j 落在一段括号里（`text[j-1]`
        # 到最近的左括号之间，没有把括号组完整绕过），就说明名字正在
        # 横穿括号，停住。具体实现：j 左边紧邻的字符若属于括号组内部——
        # 用 _skip_paren 的逆推：从 j 往左找最近的 `（` 而没有 `）`——
        # 找到了就说明 j 位于某括号组的内部，停。
        if _inside_paren(text, j):
            break
        # 【实测踩坑】只看虚词不够。`原告广州例一科技有限公司` 里
        # 「告」不是虚词，会被一路吃进来，得到「告广州例一科技有限公司」，
        # 于是替换后正文变成 `原【公司甲】` —— "原告"被吃掉半个字。
        # 判据换成：这个字如果是某个角色词的末字，再往左就是角色词了，停。
        if any(r.endswith(c) for r in _ROLE_SET):
            break
        j -= 1
    return max(j, floor)


def scan_civil_orgs(text):
    """扫普通单位名（公司/律所/事务所/医院/学校…）。

    返回 [(机构名, 原文位置)]。位置要带出来给页码用——扫描是在扁平
    文本上做的，扁平文本的下标不能直接拿去分页。

    只有在**抽不出完整名字**时才应该放弃，绝不允许"脱一半"——
    `广州例一科技有限公司` 只换掉"科技有限公司"、留下"广州例一"，
    比完全不脱更糟：自检会认为"这处已经处理过了"，实质仍在泄漏。
    """
    flat, idx = _flatten(text)
    out, seen = [], set()
    pat = re.compile("|".join(sorted(ORG_CIVIL, key=len, reverse=True)))
    for m in pat.finditer(flat):
        start = _org_left(flat, m.start(), flat)
        # 左边界吃到角色词里了就快照回地名（「告广州例一…」→「广州例一…」）
        start = _snap_place(flat, start, m.start())
        name = flat[start:m.end()]

        # 三种情况下 `_org_left` 给的名字是残的，必须退回"向左扩到标点"：
        #   a) 太短（连后缀都快没了）
        #   b) 只有地名 + 行业词，没有字号（「建设工程有限公司」）
        #   c) 左边界停在一个实字上（「例十三科技有限公司」，左边还残留「成都」二字）
        #   d) 括号只带了右半边（「河源）税务师事务所有限公司」），说明左边界
        #      跨进了括号里，向左扩把「例九（河源）…」补全
        unmatched_paren = (")" in name or "）" in name)
        has_left_paren = ("(" in name or "（" in name)
        leading_paren = name.startswith(("（", "("))
        if (len(name) < 6 or not _has_brand(name) or not _left_ok(flat, start)
                or (unmatched_paren and not has_left_paren) or leading_paren):
            j = _expand_org_left(flat, start)
            # 扩展同样要"快照到地名"：「遂组织例乙建工集团」里的
            # 「遂组织」是上一句的动词尾巴，不是名字。
            j = _snap_place(flat, j, m.start())
            cand = _trim_role_prefix(flat[j:m.end()])
            # 扩展出来的名字要么真有字号，要么明确以地名开头（「湖南省第六
            # 工程有限公司」按行业词逻辑会被判成"没有字号"，但它是对的）。
            ok = (6 <= len(cand) <= 26 and len(cand) > len(name)
                  and (_has_brand(cand)
                       or any(cand.startswith(p) and len(cand) - len(p) >= 4
                              for p in _PLACE_PREFIX)))
            if ok:
                name, start = cand, j
        # 字段名（「执业机构XX律师事务所」）不是名字的一部分
        trimmed = _trim_role_prefix(name)
        if len(trimmed) >= 6:
            start += name.find(trimmed) if trimmed in name else 0
            name = trimmed
        if len(name) < 6:
            continue
        if name in seen:
            continue
        if name in _ORG_PRONOUN or any(name.startswith(p) for p in _ORG_PRONOUN):
            continue
        seen.add(name)
        pos = idx[start] if 0 <= start < len(idx) else 0
        out.append((name, pos))
    return out


def scan_biz_orgs(text):
    """个体户 / 门店类经营主体：「福鼎市例辛茶叶店」「…示例仓库」。

    单开一条通道，不并进 `scan_civil_orgs`：那条通道的后缀表是
    「有限公司 / 事务所 / 研究院」这类硬结构，一旦把「店」这种单字
    后缀塞进去，`_has_brand` 判据对它就失灵了（「这家店」「本店」
    「门店地址」在它眼里都像"字号 + 店"）。

    闸门换成 `_is_biz_org`：剥掉后缀之后必须剩得出一个像名字的东西
    （含行政区划字，或够长，或是白名单地名），否则不收。

    为什么值得单开：简历、工商登记表、租赁合同里，当事人本人常常就是
    个体工商户。「福鼎市例辛茶叶店」在表格里没有字段名、也没有冒号，
    锚点通道够不着；后缀表又匹配不上，于是整条漏掉 —— 而它常常是
    整份材料里唯一能定位到本人经营活动的信息。
    """
    flat, idx = _flatten(text)
    out, seen = [], set()
    pat = re.compile("|".join(sorted(_BIZ_SUFFIX, key=len, reverse=True)))
    for m in pat.finditer(flat):
        start = _org_left(flat, m.start(), flat)
        start = _snap_place(flat, start, m.start())
        name = flat[start:m.end()]
        # 字号只在本文出现一次时 `_org_left` 给不出东西（它靠"全文重复
        # 出现"当证据），只会返回后缀本身。这时向左扩一段再判。
        if not _is_biz_org(name):
            j = _expand_org_left(flat, start)
            j = _snap_place(flat, j, m.start())
            cand = _trim_role_prefix(flat[j:m.end()])
            if len(cand) > len(name) and _is_biz_org(cand) and len(cand) <= 26:
                name, start = cand, j
        if not _is_biz_org(name):
            continue
        if name in seen:
            continue
        if name in _ORG_PRONOUN or any(name.startswith(p) for p in _ORG_PRONOUN):
            continue
        seen.add(name)
        pos = idx[start] if 0 <= start < len(idx) else 0
        out.append((name, pos))
    return out

# ------------------------------------------------------------------
# 裁判机构 / 其他国家机关
#
# 这两类**默认保留**，有法律依据：最高法《关于人民法院在互联网公布裁判
# 文书的规定》要求上网文书保留法院名称与案号，2026 年初还专门通报整改过
# 一批把法院、法官一起隐去的法院。所以不能替用户默认脱掉。
#
# 但确实有场景需要脱：把案卷丢给外部模型做分析、做教学案例库、
# 或者当事人本身就是"某区市场监督管理局"（知产、涉税案件很常见）。
# 所以做成两个独立开关，脱不脱由用户当场决定——这是 pii-guard 那句话的
# 意思：把它加进名单，是你亲自决定这个值可以保留，不是工具替你判断。
#
# 两个元组同时承担"保留名单"和"抓取锚点"两种用途，所以里面的词必须是
# 完整的机构后缀（≥3 字）。刻意**不收**单独一个「法院」：
# 「原审法院」「一审法院」「本院」都会撞上，把指代词脱成【裁判机构甲】。
ORG_JUDICIAL = ("人民法院", "中级法院", "高级法院", "海事法院",
                "铁路运输法院", "知识产权法院", "互联网法院", "金融法院",
                "仲裁委员会", "仲裁院", "仲裁中心",
                "人民调解委员会", "调解委员会", "调解中心")

ORG_GOV = ("市场监督管理局", "知识产权局", "税务局", "财政局", "公安局",
           "派出所", "人民政府", "人大常委会", "司法局", "发改委", "海关",
           "证监会", "银保监", "人民银行", "监狱", "看守所", "公证处",
           "司法鉴定", "人民检察院")

# 当事人之外的第三方银行：永远是"读文档需要它"，不进任何开关
KEEP_BANKS = ("工商银行", "建设银行", "农业银行", "中国银行", "交通银行",
              "招商银行", "民生银行", "兴业银行", "浦发银行", "中信银行",
              "光大银行", "华夏银行", "广发银行", "平安银行", "邮政储蓄")

# 机构名前常见的行政区划前缀。剥掉它才能得到真正的字号（例十二）。
# 白名单而不是正则，是因为中文公司名经常省掉「省/市」——
# 「广东例十二信息技术有限公司」里广东后面直接跟字号，正则无从下手。
_PLACE_PREFIX = (
    "广东", "广西", "广州", "深圳", "北京", "上海", "天津", "重庆", "河北",
    "河南", "山东", "山西", "江苏", "浙江", "安徽", "福建", "江西", "湖北",
    "湖南", "辽宁", "吉林", "黑龙江", "四川", "贵州", "云南", "陕西", "甘肃",
    "青海", "海南", "宁夏", "新疆", "西藏", "内蒙", "香港", "澳门", "台湾",
    "东莞", "佛山", "珠海", "中山", "惠州", "汕头", "江门", "湛江", "肇庆",
    "长沙", "武汉", "成都", "杭州", "南京", "苏州", "无锡", "宁波", "温州",
    "合肥", "福州", "厦门", "泉州", "南昌", "郑州", "济南", "青岛", "沈阳",
    "大连", "长春", "哈尔滨", "西安", "昆明", "贵阳", "南宁", "海口", "太原",
    "石家庄", "兰州", "银川", "西宁", "乌鲁木齐", "呼和浩特", "拉萨",
    # 【2026-12 补：广东地级市 + 常见县区】原来只有 79 个城市，
    # 连「河源」「梅州」这类地级市都缺，于是本地公司的简称派生全部落空。
    # 实测一份大卷：
    #   当事人简称残留上千次 ——
    #   原因就是地级市不在白名单，`_strip_org` 派不出字号。
    # 把地名补全只会**更安全**：白名单的两处反向用法（`_alias_ok` 里
    # 「别名本身是地名 → 不留」、`_has_brand` 里「纯地名不算字号」）
    # 都因为多知道了一个地名而变强，不会变弱。
    "河源", "梅州", "汕尾", "云浮", "揭阳", "潮州", "茂名", "阳江", "清远", "韶关",
    "东源", "龙川", "紫金", "连平", "和平", "源城", "福田", "罗湖",
)

#: 「XX市/县」式的**通用**地名识别 —— 不在上面的白名单里、但带行政区划后缀的
#: 地名，同样能当锚点。单独一个函数而不是把县名全塞进白名单：
#: 全国 2800 多个县级区划全量放进白名单，碰出「和平」「建设」「友谊」这种
#: 常见词的几率太大（它们确实是县名，也是日常词）。而真正出现在
#: 「XX市某某有限公司」语境里的地名，几乎都是带后缀的完整形式。
#:
#: 用法只在**判定边界**的地方（`_snap_place` 里允许把左边界往地名上剪）。
#: 不参与 `_alias_ok` 的"别名是地名就不留"——那里必须只认白名单，
#: 否则「建邺」「平安」这种县名/街道名会把正常字号一并否掉。
_ADMIN_SPLIT = re.compile(r"^(.{2,4}?)(?:省|市|县|区|自治县|自治州)")


def _admin_place_head(word):
    """从「河源市例五房地产有限公司」里剥出「河源」，没有返回 ""。"""
    m = _ADMIN_SPLIT.match(word or "")
    if not m:
        return ""
    head = m.group(1)
    if len(head) < 2 or any(c in _NOT_PLACE or c in _HEAD_BAN for c in head):
        return ""
    return head

#: 全国性泛称前缀。它们不是字号，剥掉之后剩下的才是：
#:     中国民生银行 → 民生银行 → 民生
#: 不剥的话，`_strip_org` 的 4/3/2 字前缀会一路切出「中国民生」「中国民」
#: 「中国」——最后那个别名拿去全文替换，等于把每一处「中国」都涂成代号。
#: 单独一张表、**不并进 `_PLACE_PREFIX`**：那张表另外几处用法是把
#: "整个 core 就是个地名"的机构否掉（`core.startswith(p)`），
#: 把「中国」塞进去会连「中国银行」这类正经机构一起误伤。
_COUNTRY_HEAD = ("中国", "中华", "全国", "国家", "我国", "中央")


def _strip_country_head(bare):
    """剥掉开头的国名/泛称，剩下的才能当字号用。"""
    for pre in _COUNTRY_HEAD:
        if bare.startswith(pre) and len(bare) - len(pre) >= 3:
            return bare[len(pre):]
    return bare


# ------------------------------------------------------------------ 实体

class Entity:
    """一个待脱敏实体（人 / 机构 / 地址）"""

    def __init__(self, raw, role="", kind="person", page=0, source="anchor"):
        self.raw = raw.strip()
        self.role = role
        self.kind = kind
        self.page = page
        self.source = source
        self.alias = ""        # 分配到的代号（不含括号）
        self.aliases = set()   # 全文可能出现的变体（简称等）
        # 用户指定的最终替换文本（原文照此替换，不再包【】、不参与编号）。
        # 「隐去」也走这里，填的是遮蔽符。
        #
        # 【为什么要留这个口子而不是把 fixed 加到 alias 里】alias 是代号，
        # 【】由渲染统一加。用户填「某供应商」时想要的是原样四个字，
        # 不是「【某供应商】」；填「██」时更不能多一层括号。硬塞进 alias
        # 的话，两处渲染都得特判，迟早漏一处。
        self.fixed = ""

    def __repr__(self):
        return f"<Entity {self.raw!r} role={self.role} code={self.alias}>"


_ANNOT_TAIL = re.compile(r"[（(]([^（）()]{0,14})[）)]\s*$")
_ANNOT_KEYS = ("以下简称", "以下称", "简称", "原名", "曾用名", "别名", "又名", "即")


#: 笔录/表格里字段之间**没有标点**时，冒号锚点会把下一个字段名一起抓进来：
#:     「记录人:丁某某工作单位: 示例海关缉私分局」→ 抓到「丁某某工作单位」
#: 这个串既不是机构也不像姓名，`_looks_like_name` 一票否决 → 这个人
#: 既不脱敏、也不报错，**直接消失**。实测多页卷宗就漏了这么一位。
#:
#: 只收**不会出现在人名里**的字段名，而且要求切割点 ≥2（第一个字是姓，
#: 不能从姓后面切）。不收「单位」「民族」这种可能是机构名一部分的词 ——
#: 「广东省事业单位登记管理局」会被截成「广东省事业单」。
_FIELD_TAIL = ("工作单位", "所在单位", "户籍地址", "户籍地", "现住址",
               "出生日期", "身份证号", "公民身份号码", "联系电话",
               "联系方式", "文化程度", "性别", "年龄", "职务", "住址",
               "地址", "电话", "手机")


def _cut_field_tail(name):
    """把冒号捕获里粘在姓名后面的下一个字段名削掉。

    只用在人名通道上，不碰机构通道 —— 机构名里出现「工作单位」这类词
    的概率极低，但出现「单位」的概率不低，宁可不在那边动刀。
    """
    if not name:
        return name
    for _ in range(3):                    # 连续粘两个字段时也能剥干净
        cut = len(name)
        for lab in _FIELD_TAIL:
            i = name.find(lab)
            if 2 <= i < cut:
                cut = i
        if cut == len(name):
            break
        name = name[:cut].rstrip(" 　、，,。；;：:")
    return name



def _clean_name(s):
    """清掉锚点捕获里的噪声：尾部括号注释、首尾空格、尾部标点。

    【不能"见括号就删"】机构名里的括号是名字本身的一部分：
    「例十牌(广州)钟表有限公司」删掉括号就成了「例十牌钟表有限公司」，
    这个名字在原文里根本不存在，替换自然一处都命中不了 —— 正文留下
    「【公司丁】牌(广州)钟表有限公司」，看着处理过了，真名还在一半。
    所以只删**结尾**的括号注释（「（以下简称XX）」「（男）」），
    而且要求注释短、或带"简称/原名"这类关键词。
    """
    s = s.strip()
    while True:
        m = _ANNOT_TAIL.search(s)
        if not m:
            break
        body = m.group(1)
        if len(body) <= 4 or any(k in body for k in _ANNOT_KEYS):
            s = s[:m.start()]
            continue
        break
    s = s.strip(" 　\t、，,。；;：:")
    return s.strip()


#: 个体工商户 / 门店类经营主体后缀。
#:
#: 单独一张表、且**只认 endswith**，不并进 `_ORG_SUFFIX`：那张表用的是
#: `s.endswith(x) or x in name`，一旦把「店」加进去，「该店铺」「门店地址」
#: 「本店」全会被当成机构名涂掉 —— 换个更长的后缀也一样，因为 `in name`
#: 这一半根本不看位置。
#:
#: 简历、工商登记、租赁合同里，「福鼎市例辛茶叶店」这种个体户就是当事人
#: 本人的另一张脸，漏了它等于没脱干净。
_BIZ_SUFFIX = ("商行", "经营部", "门市部", "工作室", "专卖店", "连锁店",
               "茶叶店", "食品店", "便利店", "超市", "药店", "饭店", "酒店",
               "仓库", "作坊", "养殖场", "种植场", "农场", "加工厂",
               # 社会组织/基层单位。「广州市基督教两会」「XX协会」「XX基金会」
               # 这类在文书里就是当事人，但既不是公司、也不是个体户。
               "协会", "学会", "基金会", "商会", "联合会", "促进会", "研究会",
               "委员会", "居委会", "村委会", "居委会", "街道办事处",
               "教堂", "寺庙", "道观", "医院", "卫生院", "诊所",
               "幼儿园", "小学", "中学", "高中", "大学",
               # 「堂」单独一个后缀，看着危险（食堂/课堂/礼堂/学堂），
               # 但 `_is_biz_org` 要求剥掉后缀之后必须含行政区划字或够长：
               # 「广州市番禺区基督教云市堂」→「广州市番禺区基督教云市」含市✓
               # 「食堂」→「食」、「课堂」→「课」、「礼堂」→「礼」全部挡掉。
               "堂",
               "店", "厂")


def _is_biz_org(name):
    """个体户/门店形态的经营主体。

    判据是"去掉后缀之后还得像个名字"——留 3 字门槛，且要求剩下的部分
    里出现行政区划字（省市县区镇乡街道）或本身够长。
    「福鼎市例辛茶叶店」→「福鼎市示例茶叶」命中市字 ✓
    「该店」→「该」1 字 ✗
    「连锁店」→「连锁」2 字 ✗
    「工厂」「出厂」「酒店」同理都过不去。
    """
    if len(name) < 4:
        return False
    for suf in _BIZ_SUFFIX:
        if not name.endswith(suf):
            continue
        core = name[: -len(suf)]
        if len(core) < 3:
            # 「北京饭店」剥完只剩「北京」两个字。纯地名的也算 ——
            # 但只认白名单，不然「这家店」剥出「这家」、「连锁店」剥出
            # 「连锁」都会变成机构名，正文里满篇「这家店」被涂掉。
            if any(core == p or core.startswith(p) for p in _PLACE_PREFIX):
                return True
            continue
        if re.search(r"[省市县区镇乡州盟旗]", core) or len(core) >= 5:
            return True
    return False


def _is_org(name):
    return (any(name.endswith(s) or s in name for s in _ORG_SUFFIX)
            or _is_biz_org(name))


def _is_kept_org(name, mask_judicial=False, mask_gov=False):
    """这个名字是不是要保留。

    三层判断，从硬到软：
      1. 银行一律保留 —— 换成代号之后资金流向就断了，文档失去分析价值
      2. 裁判机构 / 国家机关 默认保留，只有用户勾了才脱
      3. 其余（普通公司）从来不保留，一律脱
    """
    if any(k in name for k in KEEP_BANKS):
        return True
    if any(k in name for k in ORG_JUDICIAL):
        return not mask_judicial
    if any(k in name for k in ORG_GOV):
        return not mask_gov
    return False


# 机构名左边界解析：从后缀往左一层层吃，只吃「确定像名字」的片段。
#
# 这里踩过一个很典型的坑：最初写成"向左最多回看 14 个汉字，遇标点即停"，
# 结果中文没有词间空格，一路吃进整句：
#   各方同意提交例甲国际仲裁院 → 整个短语成了机构名
#   会管理秩序罪等罪的规定和最高人民法院 → 同上
# 替换之后是一大段正文消失，属于最严重的误杀。教训是：**中文机构名的
# 左边界不能靠"回看多远"来定，只能靠结构（地名链 + 字号）来定。**
#
# 现在按两段解析：
#   1. 地名链：紧邻左边是不是「XX省 / XX市 / XX区县」，能接几层接几层
#   2. 字号：地名链左边再取 2-4 字，但要求它**在全文出现 >=2 次**
#      （和 _pick_name 用的是同一招：真名字会反复出现，动词短语不会）
#
# 解析结果如果不在原文里（count==0），直接丢弃——说明边界切错了。

# 行政区划层级后缀。省 > 市 > 区/县 > 镇/街道，实际最多 3-4 层。
_ADMIN_SUF = ("自治区", "自治州", "自治县", "地区", "省", "市", "区", "县",
              "盟", "旗")

# 地名里绝不会出现的字。「日向广东省」如果不挡，会把"日向"当地名吃掉。
# 收的是高频虚词/动词/量词，宁可漏掉个别含这些字的生僻地名。
_NOT_PLACE = set("的了在与和及或则均将把被由经从对为是有无已未须应系并且等"
                 "所其该此本向至按依据因而也都就还又才只很更最日月年元第各每"
                 "某们致同约提选")

# 地名专名里不该出现的字（行政区划字本身）。用来挡"多切一个字"的切分错误。
_HEAD_BAN = set("省市区县盟旗")

#: 向左扩展时的"停"字表。
#:
#: 【为什么不用 `_NOT_PLACE`】那张表是为"从后缀往左切字号"设计的，
#: 里面混着大量**会出现在名字里**的字（都/同/和/有/本/所/元/向…）。
#: 拿它当扩展的停字表，实测把「成都例十三科技有限公司」停在「都」上，
#: 得到「例十三科技有限公司」—— 字号里两个字被留在纸面上，成了半脱。
#: 这里只留真正不可能出现在字号里的虚词，宁可多扩一个字（难看）
#: 也不能少扩（泄漏）。
_EXPAND_STOP = set("的了是在与及或则均将把被由经从对为须应并且等其该此至按依据因"
                   "就还又才很更位")

# 机构名的固定前缀 / 法院系统特有的层级词，一律可信，不看重复次数。
# _BRAND_OK 里可以出现 _NOT_PLACE 里的字（"最高"的"最"），所以它在字符
# 过滤之前先查。
_BRAND_OK = {"最高", "中级", "高级", "基层", "专门", "海事", "铁路", "知产",
             "中国", "国家", "中华", "全国", "中央", "人民",
             # 「示例市第一中级人民法院」的"第一"，含"第"，会被虚词表挡掉
             "第一", "第二", "第三", "第四", "第五"}


def _take_admin(text, pos):
    """从 pos 往左吃一个行政区划片段（如「广州市」「广东省」），返回 (新pos, 片段)。"""
    for n in (4, 3, 2):
        for suf in _ADMIN_SUF:
            start = pos - n - len(suf)
            if start < 0:
                continue
            seg = text[start:pos]
            if not seg.endswith(suf):
                continue
            head = seg[:n]
            if len(head) != n or not all("\u4e00" <= c <= "\u9fa5" for c in head):
                continue
            # head 里一个虚词都不能有，且不能出现行政区划字。
            #
            # 只查首字是不够的，实测「申请人向广州市天河区人民法院」里
            # n=4 会切出 head="人向广州"（首字"人"没事，"向"藏在第 3 位），
            # 于是机构名变成「人向广州市天河区人民法院」，替换后正文里
            # 凭空少了一个"申请人"。必须逐字过。
            #
            # 行政区划字也要挡：n=4 会把「广州市天河区」切成 head="州市天河"，
            # 地名链丢掉"广"，正文变成「广【裁判机构乙】」。
            if any(c in _NOT_PLACE or c in _HEAD_BAN for c in head):
                continue
            return start, seg
    return None


def _take_brand(text, pos, full):
    """从 pos 往左吃一个字号（「北海国际」「国家」「中级」），返回 (新pos, 片段)。"""
    # 白名单词先查，且不看字符集——「最高」里的"最"在 _NOT_PLACE 里，
    # 若一起过滤就永远取不到「最高人民法院」。
    for n in (4, 3, 2):
        start = pos - n
        if start < 0:
            continue
        seg = text[start:pos]
        if len(seg) != n:
            continue
        if seg in _BRAND_OK:
            return start, seg
        if not all("\u4e00" <= c <= "\u9fa5" for c in seg):
            continue
        # 【"下称/简称"这类定义词不是字号】实测「…（下称例三集团）欠…」：
        # 「下称」在全文出现 6 次，过了"重复 >= 2"那道闸，于是被当成字号
        # 吃进来，实体变成「下称例三集团」。它永远不会是一个公司名的一部分。
        if seg in _DEF_ALIAS_WORDS:
            continue
        # 字号里不能有行政区划字。不查这条，「广州市国家税务局」里
        # n=4 会切出 "州市国家"（它在文中出现两次，能过 count 门槛），
        # 于是地名链丢掉"广"，正文变成「广【机关庚】」。
        if any(c in _NOT_PLACE or c in _HEAD_BAN for c in seg):
            continue
        # 其余候选必须在全文重复出现。这一条是挡住「各方同意提交」的
        # 唯一屏障：动词短语不会在卷宗里反复出现，机构字号会。
        if full.count(seg) >= 2:
            return start, seg
    return None


def _take_brand_loose(text, pos):
    """放宽版字号提取：不要求全文重复出现，但必须由调用方再接地名链核实。

    专治「示例市第一中级人民法院」——"第一"在全文只出现一次，严格版会
    把它丢掉，结果只剩「中级人民法院」，全国几百个中院分不清是哪一个。
    这类词（第一/第二/开发区…）单独看很危险，但**左边紧邻着地名**时
    就几乎不可能是动词，所以把判断依据从"重复次数"换成"有没有地名背书"。
    """
    for n in (2, 3):
        start = pos - n
        if start < 0:
            continue
        seg = text[start:pos]
        if len(seg) != n:
            continue
        if seg in _BRAND_OK:
            return start, seg
        if not all("\u4e00" <= c <= "\u9fa5" for c in seg):
            continue
        if seg in _DEF_ALIAS_WORDS:
            continue
        if any(c in _NOT_PLACE or c in _HEAD_BAN for c in seg):
            continue
        return start, seg
    return None


#: 顶层前缀：吃到它们说明已经到机构名的最外层了，不必再往外吃普通词
_TOP_PREFIX = {"中国", "国家", "中华", "全国", "中央", "人民"}


def _org_left(text, suffix_start, full):
    """从后缀左端出发，向左解析出完整机构名。解析不动了就返回。

    最多 4 轮，防止极端文本里一路吃穿全文。

    "顶层前缀"那一层判断是为「2015年获得国家税务局」这类准备的：
    "国家"是机构名的固定开头，吃到它就该停；不设这道闸，会继续往外
    吃成「获得国家税务局」，正文替换后变成「…年【机关己】认定」——
    虽然没泄漏，但读起来已经不像人话了。
    """
    pos = suffix_start
    saw_top = False
    for _ in range(4):
        # 括号把名字切成两段时，先整个跨过括号组再继续往左解析，
        # 否则「例十牌(广州)钟表有限公司」只能取到「钟表有限公司」。
        pos = _skip_paren(text, pos)
        got = _take_admin(text, pos)
        if got is not None:
            pos = got[0]
            continue
        got = _take_brand(text, pos, full)
        if got is not None:
            if saw_top and got[1] not in _BRAND_OK:
                break
            if got[1] in _TOP_PREFIX:
                saw_top = True
            pos = got[0]
            continue
        # 宽版字号只在"它左边还能接上地名链"时才认。
        #
        # 【2026-12 补：裸地名也要算地名链】`_take_admin` 只认带「省/市/区/县」
        # 后缀的地名（「广东省」「河源市」），可中文公司名里的省名经常光秃秃
        # 地放前面：「山东例丙建设工程有限公司」「广东例十二信息技术有限公司」。
        # 实测某卷宗：「山东例丙」「山东例丙例丁」这类字号在全文
        # **只出现一次**（名字只在名单里列了一回），`_take_brand` 的
        # 「全文重复 ≥2」门槛直接落空；`_take_brand_loose` 勉强能认出尾部
        # （「示例」/「例丁」），但下一轮 `_take_admin` 接不上「山东」——
        # 地名链断掉，整段原名就留在输出里了：
        #   「…（【公司甲】、山东例丙【公司戊】、山东例丙例丁【公司戊】、…」
        # 这两处字号是**真泄漏**，而且自检一声不响（名字根本没成实体，
        # 没法拿它去比对）。
        #
        # 修法：`_take_brand_loose` 拿到字号后，若紧左边不是带后缀的行政区划，
        # 就看能不能往左剥到「紧挨白名单裸地名」为止（吃 1~3 个字），
        # 剥到了就认这一轮，继续上一级的循环。
        loose = _take_brand_loose(text, pos)
        if loose is not None:
            nxt = _take_admin(text, loose[0])
            if nxt is not None:
                pos = loose[0]
                continue
            bare = _bare_place_before(text, loose[0])
            if bare:
                pos = loose[0] - bare
                continue
        break
    return pos


def _bare_place_before(text, pos):
    """pos 紧左边「剥几个字就挨到白名单裸地名」（山东、广东…）时该往左退多少。

    返回**要往左退的总字数**（地名 + 中间的字，0 = 不成立）。上限：中间
    最多 3 个字。「山东例丙例丁」从「例丁」往左退 2 字即挨到
    「山东」→ 返回 2+2=4，恰好把整段「山东例丙例丁」都圈进来。
    「山东例丙」从「例丙」往左退 0 字就紧挨「山东」→ 返回 2。

    只认白名单，中间那段必须是纯汉字、不吃虚词、不跨标点，免得把
    「原告…」这类前缀带进来。
    """
    for pl in sorted(_PLACE_PREFIX, key=len, reverse=True):
        for k in range(0, 4):
            i = pos - k - len(pl)
            if i < 0:
                continue
            if text[i:i + len(pl)] != pl:
                continue
            if k == 0:
                return len(pl)
            seg = text[i + len(pl):pos]
            if len(seg) == k and all("\u4e00" <= c <= "\u9fa5" for c in seg):
                if any(c in _NOT_PLACE or c in _HEAD_BAN for c in seg):
                    continue
                return k + len(pl)
    return 0


def scan_orgs(text, judicial=True, gov=True):
    """从全文里找出裁判机构 / 国家机关的全称。

    返回 [(机构名, 类别, 带括号写法)]，类别是 "judicial" / "gov"。
    第三个元素是形如「【例甲国际仲裁院】」的原样写法，没有就是空串。
    """
    groups = []
    if judicial:
        groups.append((ORG_JUDICIAL, "judicial"))
    if gov:
        groups.append((ORG_GOV, "gov"))
    if not groups:
        return []

    out = []
    seen = {}          # name -> kind（保持首次出现顺序）
    wraps = {}         # name -> set(带括号写法)
    for words, kind in groups:
        # 长词优先，避免「仲裁委员会」被「仲裁中心」之类截断
        pat = re.compile("|".join(sorted(words, key=len, reverse=True)))
        for m in pat.finditer(text):
            start = _org_left(text, m.start(), text)
            end = m.end()
            # 原文常把机构名括起来突出重点：「同意提交【例甲国际仲裁院】仲裁」。
            # 这种要单独记下带括号的写法当别名——只换名字的话，正文会变成
            # 「【【裁判机构甲】】」，一眼看出是机器改的。
            wrapped = ""
            if start > 0 and end < len(text) and text[start - 1] == "【" \
                    and text[end] == "】":
                wrapped = text[start - 1:end + 1]
            name = text[start:end]
            if len(name) < 4:
                continue
            # 注意：同一家机构第一次出现时可能不带括号、第二次带，
            # 所以重复出现时不能一 continue 了之，得把括号写法补记进去。
            if name in seen:
                if wrapped:
                    wraps.setdefault(name, set()).add(wrapped)
                continue
            # 边界切错了会得到一个原文里不存在的串（「此致例甲仲裁院」），
            # 这种既替换不到任何位置，又白占一个代号，直接丢。
            # 不影响召回：同一家机构在别处的正确写法会另外被抓到。
            if name not in text:
                continue
            if name in ("本院", "该院", "原审法院", "一审法院", "二审法院"):
                continue
            seen[name] = kind
            if wrapped:
                wraps.setdefault(name, set()).add(wrapped)
            out.append((name, kind))
    # 括号写法是边扫边发现的，必须在扫完之后才拼，否则第一次出现时
    # 还不知道后面有没有带括号的版本，会白白漏掉。
    return [(n, k, sorted(wraps.get(n, ()))) for n, k in out]



def _repair_split_org(text, m, name):
    """锚点值被 PDF 换行切断时，把下一行接回来。

    `被告：成都例十三科\\n技有限公司` —— 锚点只吃到「成都例十三科」。
    不接的后果很隐蔽：这半截会被当成**人名**登记（六个汉字、姓氏开头），
    同时机构通道又抽出完整的公司名，说明文件里就凭空多出一个叫
    「成都例十三科」的自然人，而且两个实体各占一个代号。

    只在"接上之后确实成了机构名"时才接，绝不无条件跨行——跨行的
    字段值绝大多数情况下本来就不该连。
    """
    if not name or m.end() >= len(text):
        return name
    m2 = re.match(r"[ \t\u3000]*\r?\n[ \t\u3000]*([^\n，,。；;：:]{1,20})",
                  text[m.end():])
    if not m2:
        return name
    tail = m2.group(1)
    # 下一行是**下一个字段的名字**，不是这个机构名的续行。
    # `提交人：广州例一科技有限公司\n案号：（2025）粤0101民初12345号`
    # 不设这一关就会接出「广州例一科技有限公司案号」，正文里「案号」
    # 两个字被代号吃掉，报告里还多出一家奇怪的公司。
    if tail.startswith(_FIELD_LABEL):
        return name
    merged = name + tail
    return merged if _is_org(merged) else name


def _cut_org_tail(name):
    """机构名尾部沾上字段名时截断。

    截断点的判据是"截断处正好落在机构名结尾"——这决定了它不会误伤
    名字里本来就含这些字的机构：「广州例一电话设备有限公司」截到
    「广州例一」不是机构名，于是不动；而「广州例一科技有限公司案号」
    截到「广州例一科技有限公司」是机构名，才截。
    """
    best = len(name)
    for w in _FIELD_LABEL:
        i = name.find(w)
        if 0 >= i or i >= best:
            continue
        if _is_org(name[:i]):
            best = i
    return name[:best].strip()


def _cut_org_head(name):
    """机构名**开头**粘着接续碎屑时剥掉——`_cut_org_tail` 的镜像。

    表格类材料（简历、工商登记、股权表）里，单元格之间没有分隔符，
    抽取时上一格的尾巴会粘到下一格的机构名上：

        2018.01.15-至今 | 福鼎市例十四茶业有限公司

    连起来读就是「至今福鼎市例十四茶业有限公司」。它不是任何一家真实
    公司，会和真正的「福建省福鼎市例十四茶业有限公司」各占一个代号；
    更要命的是替换时把「今」也吃掉，正文印成「2018.01.15-至【公司乙】」，
    改动了本不该动的字。

    判据是"剥完剩下的部分以行政区划开头"。这决定了它不会误伤名字里
    本来就以这些字开头的机构：「今例戊酒业有限公司」剥掉「今」得到
    「例戊酒业有限公司」，前三字里没有省市县区，于是不动。
    """
    if len(name) < 5:
        return name
    for w in ("至今", "至", "今", "自", "现任", "任职"):
        if not name.startswith(w):
            continue
        rest = name[len(w):]
        if len(rest) < 4:
            continue
        # 「福鼎市例十四茶业有限公司」→ 前三字「福鼎市」命中市字
        if re.match(r".{1,3}[省市县区州盟旗]", rest):
            return rest
    return name


#: 剥掉地名之后可能露出来的行政区划残渣（「福建」+「省」里的那个「省」）。
_ADMIN_RESIDUE = re.compile(
    r"^(?:壮族|回族|维吾尔|特别)?(?:自治区|自治州|自治县|特别行政区|省|市|区|县)")

#: 一个别名是不是"从行政区划上切下来的一截"。
_ADMIN_HEAD = re.compile(r"^(?:[省市县区镇乡州]|壮族|回族|维吾尔|特别|自治)")
_ADMIN_TAIL = re.compile(r"(?:省|市|区|县|镇|乡|州|街道|自治区|自治县)$")
#: 紧跟在前缀后面的这个字。若是行政区划字，说明前缀本身就是地名，不是字号。
_ADMIN_NEXT = set("省市县区镇乡州旗")


def _alias_ok(alias, bare):
    """这个简称候选能不能用。

    简称是拿去做**全文无差别替换**的，所以判据不是"像不像品牌"，而是
    "它要是出现在别的上下文里，会不会咬到不该咬的东西"。

    「福建省例州市建筑工程有限公司」曾生成出「省建」「省例州市」两个别名：
    前者会让任何一份提到「省建设厅」的文书被替换成【公司戊】。这类别名
    的共性是——它从行政区划上切下来，本身就还是一段地名。
    """
    if len(alias) < 2:
        return False
    # 国名/全国性泛称一律不当简称。实测：一份多页卷宗里
    # 「中国民生行厂」（银行二字的 OCR 残）派生出别名「中国」，
    # 于是全篇每一处国籍「中国」都变成了【公司43】——
    # 「国籍:【公司43】」这种句子，比漏脱更让人不敢相信成品。
    if alias in _COUNTRY_HEAD:
        return False
    # 以国名开头的派生前缀也不要（「中国民」「中国民生行」）。
    # 它们只可能来自「中国 + 行业词」，落到正文里替换的就是一堆
    # 跟本案无关的机构（「中国民航」「中国民生」）。全称本身照脱。
    if alias != bare and alias.startswith(_COUNTRY_HEAD):
        return False
    if _ADMIN_HEAD.match(alias) or _ADMIN_TAIL.search(alias):
        return False
    # 别名本身就是一个地名 → 一律不留。
    #
    # 「东莞理工学校」的 core 是「东莞理工」，砍两字得到「东莞」——它正好
    # 是地名词典里的一条。于是全篇所有「东莞」都被替换成【单位名称甲】，
    # 包括「东莞理工学院采购项目」这种跟这家学校无关的上下文。
    #
    # 这条和下面那条（"短前缀后面紧跟行政区划字"）是一对：那条查的是
    # 前缀**之后**的字，这条查前缀**本身**。少任何一条都会漏。
    if alias in _PLACE_PREFIX:
        return False
    # 短前缀后面紧跟行政区划字 → 这个前缀是地名，不是字号。
    # 「例州市建筑工程」砍两字得到「例州」，紧接着就是「市」：
    # 说明例州是个市名，把「例州」当品牌去全文替换必然咬到地址。
    # 而「例十三科技」砍两字得到「例十」，后面是「三」，是字号，留着。
    if alias != bare and len(alias) <= 4:
        rest = bare[len(alias):]
        if rest and rest[0] in _ADMIN_NEXT:
            return False
    return True


def _strip_org(name):
    """机构全称 → 简称候选：广东例十二信息技术有限公司 → 例十二信息技术 / 例十二

    这里踩过两个坑，都是致命的：
      a) 原来用正则剥「XX省/XX市」，可中文公司名常常不写「省」——
         「广东例十二」里广东后面直接跟字号，正则匹配不上，于是简称没剥出来，
         全文的「例十二公司」一处都没替换（漏得干干净净，还不报警）。
      b) 剥完把「广东」「广州」本身当成了简称收进去，于是全省地名
         都被替换成【公司甲】。现在改成只从白名单里剥，且绝不把前缀当简称。
    """
    core = ""
    suf_hit = ""
    # 后缀按长度降序试，先长后短。原表里「有限公司」排在「股份有限公司」
    # 前面，于是「XX股份有限公司」先被「有限公司」命中，core 截成「XX股份
    # —— 而「XX股份」不是任何一家公司的写法，派出来的简称全部落空。
    for suf in sorted(_ORG_SUFFIX, key=len, reverse=True):
        if name.endswith(suf) and len(name) > len(suf):
            core = name[: -len(suf)]
            suf_hit = suf
            break
    if not core:
        return set()

    out = {core}
    # 带括号的名字（「例十牌(广州)钟表有限公司」）不截前缀：
    # 截到「例十牌(」这种半截括号，替换后正文剩「广州)钟表有限公司」，
    # 真名和被吃掉一半的括号一起留在纸面上。
    paren = re.sub(r"[（(][^（）()]*[）)]", "", core)
    if paren != core and len(paren) >= 2:
        out.add(paren)
    bare = core if paren == core else paren
    for pre in _PLACE_PREFIX:
        if bare.startswith(pre) and len(bare) - len(pre) >= 3:
            bare = bare[len(pre):]
            # 剥完必须再剥一层行政区划残留。白名单里存的是「福建」不带「省」，
            # 于是「福建省例州市建筑工程有限公司」剥完得到「省例州市建筑工程」，
            # 后面生成的前缀就是「省建」「省例州市」——这类别名会去替换
            # 任何一篇提到「省建设厅」「省例州市」的文书，危害远超漏脱。
            bare = _ADMIN_RESIDUE.sub("", bare) or bare
            break
    # 国名前缀不是字号（「中国民生银行」的「中国」）——见 _COUNTRY_HEAD。
    _b2 = _strip_country_head(bare)
    if _b2 != bare:
        bare = _ADMIN_RESIDUE.sub("", _b2) or _b2
    if bare != core:
        out.add(bare)
        # 剥掉地名之后，把原来的企业后缀**拼回去**。
        #
        # 这是同一家公司在别处最常见的另一种写法，而原来的派生完全漏了它：
        # 只生成「福鼎市例十四茶业」这种砍掉后缀的简称，从不生成
        # 「福鼎市例十四茶业有限公司」这种砍掉地名、留着后缀的全称。
        # 结果是一份简历里「现工作单位」写全称、「工作经历」写省掉省份的
        # 全称，后者只命中简称，正文留下「【公司甲】有限公司」——
        # 企业性质还在纸上，而自检一声不响（详见 check_halfmask）。
        if suf_hit:
            out.add(bare + suf_hit)

    if len(bare) >= 4:
        out.add(bare[:4])
    if len(bare) >= 3:
        # 3 字前缀：「例十牌(广州)钟表有限公司」的品牌其实只有「例十牌」，
        # 少了这一截，文件名「例一诉例十牌-撤诉裁定…」里的品牌名就
        # 一处都换不掉（2 字前缀倒是能命中，但只咬掉「示例」，剩个「牌」，
        # 反而更难看，所以那条由"续字保护"挡住，交给这里）。
        out.add(bare[:3])
    if len(bare) >= 4:
        # 2 字简称只在 bare 本身不长的时候取。
        #
        # 「例十二信息技术」取「例十二」是对的，那是这家公司的字号；但一个
        # 21 字的名字（`印章缴销回执号收到广东例乙信息技术有限公司`，
        # 表格单元格粘连出来的）取前两字得到「印章」，而「印章」在卷宗里
        # 满篇都是（「印章缴销回执」），一替换就是大面积误杀。
        #
        # 判据用的是"名字越长、前两字越不代表字号"——中文公司名的字号
        # 总在开头 2~4 字，剩下的全是行业词和修饰语，没理由长到 9 字以上。
        if len(bare) <= 8:
            out.add(bare[:2])
    # 「例十二公司」「例十二信息技术公司」这类口语简称也一起收，
    # 否则会替换成「【公司甲】公司」这种夹生的写法。
    # 先过滤再派生：「例州」这种地名前缀被否掉之后，它的「例州公司」也不该存在，
    # 否则会替换「例州公司承建」之类跟本案无关的表述。
    valid = {a for a in out if len(a) >= 2 and _alias_ok(a, bare)}
    extra = {a + "公司" for a in valid}
    return {a for a in (valid | extra) if _alias_ok(a, bare)}


def _strip_person(name):
    """人名简称：朱某某 → 小明？（不生成，太容易误伤正文）"""
    return set()


#: 两字简称后面"像机构名"的续字。判断一个两字截断到底是字号还是普通词，
#: 唯一不依赖词典的办法就是看正文里它后面最常跟什么字。
_ORG_CONT = set("公有机集厂行分总所部店院学贸科实商医中省市县区镇村纺电建"
                "造工程物流输运网络信息科技开发管理服务咨询实业营业")

#: 两字别名要被怀疑成"普通词"，正文里至少得出现这么多次。
#: 一份文书里只出现一两次的两字串，是某家公司的字号，不是日常用语。
#: 实测边界：「甲牌」1 次、「乙牌」1 次、「丙牌」11 次 → 都保留；
#: 「支付」「民生」这类高频通用词（出现数百次）→ 剔除。
_ALIAS_COMMON_MIN = 30

#: 行政层级的收尾字。剥掉一层，剩下的才可能是"街道+门牌"核心。
_ADDR_ADMIN_TAIL = r"(?:省|自治区|市|区|县|镇|乡|街道)"


def _addr_core_aliases(raw, text=""):
    """从一条地址派生"去掉行政层级"的核心别名。

    【为什么地址也需要别名】同一个住址在扫描件里会被 OCR 写成好几种：
    `广东省广州市番禺区示例路一街三幢5号701房`（全称）、
    `N 东省广州市…`（「广」被认成「N」）、
    `广州市白云区示例镇示例路297号` 与
    `广东省广州市白云区示例路297号`（少一个镇）。
    字面各不相同，最长匹配一个都盖不住 —— 实测一份多页刑事卷宗，
    当事人的**户籍门牌号**就这样原样留在成品上 4 处。
    这不是"看着像没脱"，是住址明明白白印着。

    【判据收到最紧】剥完之后必须
      · 还剩 ≥6 字（太短就是「5号」这种碎片，全篇替换会出事）；
      · 含门牌（`数字+号/栋/幢/房/室`）—— 有门牌才算"这一户"，
        没有门牌的 `示例路` 是公共道路，不能当别名。

    【为什么还要 `text` 参数】有的写法会多带一个尾巴字：
    实体是 `…三栋5号701`，正文却是 `…三栋5号701房` —— 别名只到 `701`，
    替换完正文变成「户籍所在地:广州市番禺区【地址22】房」，那个「房」
    孤零零挂在代号后面，读着像错字。所以候选串如果在正文里确实带着
    房/室/号/栋，就连它一起收，替换才是一个完整的门牌。

    与机构别名同一个思路：全称 → 逐层剥前缀 → 每层都留一个别名。
    """
    out = set()
    s = raw or ""
    for _ in range(4):
        m = re.match(r"^[\u4e00-\u9fa5]{2,6}?" + _ADDR_ADMIN_TAIL, s)
        if not m:
            break
        rest = s[m.end():]
        if (len(rest) >= 6
                and re.search(r"\d{1,4}\s*[号栋幢房室]", rest)
                and rest != raw):
            out.add(rest)
            for suf in ("房", "室", "号", "栋"):
                if rest + suf in text:
                    out.add(rest + suf)
        s = rest
    return out


def _prune_risky_alias(text, ents):
    """砍掉"其实是普通词"的两字简称。

    「例甲甲（中国）网络技术有限公司」按 2 字截断得到「支付」。实测一份
    大卷：「支付」出现数百次，其中只有一部分是「例甲甲」的截断，其余
    大多是「支付货款」「支付方式」「支付人」—— 一替换就把正文里
    "支付"两个字全涂成公司代号，整份文件没法读。而「例甲甲」自己的
    后继字符很少（`(`、`（`、`<` 全是边界），是个干净的词。

    判据：正文里这个两字串后面最常跟的那个字，长得像机构名的一部分
    （公司/集团/银行/厂…），说明它就是字号；跟着的是「宝」（例甲甲）、
    「银」（民生银行）这类，说明真正完整的是更长的词，两字只是半个词。

    **还要够常见才动手**。一份文书里出现不到 30 次的词，不可能是通用词
    —— 「甲牌」「乙牌」只出现一两次，那是真字号，砍掉就是漏脱。
    而「支付」「民生」这种数百次量级的"两字串"几乎必然是
    日常用语，才值得怀疑。
    """
    for e in ents:
        if not e.aliases:
            continue
        drop = set()
        for a in e.aliases:
            if len(a) != 2 or len(e.raw) <= 3:
                continue
            cnt = {}
            for m in re.finditer(re.escape(a), text):
                i = m.end()
                ch = text[i] if i < len(text) else ""
                cnt[ch] = cnt.get(ch, 0) + 1
            if not cnt:
                continue
            total = sum(cnt.values())
            if total < _ALIAS_COMMON_MIN:
                continue
            ch = max(cnt, key=cnt.get)
            if not ch:
                continue
            # 后面是标点/空白/字母 → 它本身就是一个完整的词，留着
            if not ("\u4e00" <= ch <= "\u9fa5"):
                continue
            if ch in _ORG_CONT:
                continue
            drop.add(a)
        if drop:
            e.aliases -= drop#: 姓名末字不可能是这些虚词。用来剥掉「彭某在案发后」里被一起捕进来的
#: 「在」——名字多带一个字，替换后句子就断了（【甲】案发后）。
_NAME_TAIL_BAN = set("在的于是与和向对为把被也都就还又才将等及并或而但则其之者"
                     "了的着过很更最所由经从即均")


def _pick_name(run, text):
    """从一个汉字串里挑出人名，挑不出就返回 ""。

    run 是角色词后面紧跟的 2-4 个汉字（可能含名字后面的动词），
    所以候选只能从它的前缀里取。挑选优先级：
      1. 必须姓开头（单姓 2-3 字，复姓 3-4 字）
      2. 在「全文出现 >=2 次」的候选里取最长的
         —— 取最长是为了「王某亮兄弟」不退化成「王某」；
            要求重复出现是为了挡掉「被告人认罪认罚」这种偶尔撞姓氏的动词。
      3. 一次都没重复的，只有紧跟分隔符时才认（「被告人李某，男」）
    """
    for name in _NOT_NAME:
        if run.startswith(name):
            return ""
    if _is_junk_name(run):
        return ""

    cands = []
    if run[:2] in SURNAMES2:
        for n in (4, 3):
            if len(run) >= n:
                cands.append(run[:n])
    elif run[0] in SURNAMES:
        for n in (3, 2):
            if len(run) >= n:
                cands.append(run[:n])
    else:
        return ""

    for c in cands:                       # cands 已按长 → 短排好
        if c in _NOT_NAME:
            continue
        # 「被告人彭某在案发后」——run 是「彭某在案发」，取最长会得到
        # 「彭某在」：名字后面那句的虚词被一起娶进来，于是全文所有
        # 「彭某在…」变成【甲】「案发后」，句子断了。末尾是虚词的候选
        # 一律不要，交给更短的候选（「彭某」）。
        if len(c) > 2 and c[-1] in _NAME_TAIL_BAN:
            continue
        if text.count(c) >= 2:
            return c

    # 全文只出现一次：只有后面跟分隔符时才认，否则宁可漏
    c = cands[0]
    if len(c) > 2 and c[-1] in _NAME_TAIL_BAN:
        return ""
    tail = run[len(c): len(c) + 1]
    if tail and tail in "，,。、；;：: \n" and c not in _NOT_NAME:
        return c
    return ""


# 「姓氏 + 律师」：真实卷宗的水印横幅是「供韩某某律师阅卷用」——
# 名字在角色词的**前面**，没有任何冒号/角色词引导，两条现有通道都抓不到。
# 420 次重复一个字都没脱，自检也查不出来（压根没进"已替换"清单）。
_RE_SUFFIX_LAWYER = re.compile(r"律师(?!事务所)")


def scan_suffix_names(text):
    """扫「姓名 + 律师」这种后置称谓，返回 [(name, pos)]。

    这类写法在阅卷水印、授权委托书、送达回证上到处都是。
    判据比无冒号扫描更严：必须是姓开头（名字在「律师」**前面**，
    左边界不确定，只能靠姓氏白名单兜）。
    """
    out = []
    for m in _RE_SUFFIX_LAWYER.finditer(text):
        i = m.start()
        for n in (4, 3, 2):
            s = i - n
            if s < 0:
                continue
            seg = text[s:i]
            if not all("\u4e00" <= c <= "\u9fa5" or c == "·" for c in seg):
                continue
            if not (seg[0] in SURNAMES or seg[:2] in SURNAMES2):
                continue
            if seg in _NOT_NAME or seg in _ROLE_SET or _is_junk_name(seg):
                continue
            if not _looks_like_name(seg):
                continue
            out.append((seg, s))
            break
    return out


# 「姓名 + 17 位执业证号」：扫描件的水印横幅长这样 ——
#     东莞市院_郑某某14401202110999999
# 这是**代理律师的完整身份**，姓名和执业证号贴在一起、中间没有「执业证」
# 三个字，license 规则的 require_label 一个字都匹配不到；姓名这边也没有
# 任何角色词，`scan_suffix_names` 又只认后置的「律师」二字。
# 实测多页卷宗：正文脱得很干净，成品上却原样留着
# 「郑某某14401202110999999」—— 最刺眼的是它压在表格里，一眼就能看到。
_RE_WM_LICENSE = re.compile(r"(?<!\d)\d{17}(?!\d)")


def scan_wm_banner(text):
    """扫「姓名紧贴 17 位执业证号」的水印横幅，返回 [(name, pos)]。

    判据取 17 位数字：律师执业证号就是 17 位，而身份证 18、工商注册号 15、
    银行卡 16~19 各有自己的规则先抓走，剩下的 17 位裸数字基本只有它。
    向前贴着的 2~4 个汉字必须姓开头 —— 水印里证件号前面永远就是那个人名。

    【为什么和 scan_suffix_names 几乎一样还单写一份】锚点不同：那个锚在
    后面的「律师」，这个锚在前面的证件号。合成一个函数要么传一堆分支，
    要么两个锚都当可选，最后两边都判不准。
    """
    out = []
    for m in _RE_WM_LICENSE.finditer(text):
        i = m.start()
        for n in (4, 3, 2):
            s = i - n
            if s < 0:
                continue
            seg = text[s:i]
            if not all("\u4e00" <= c <= "\u9fa5" or c == "·" for c in seg):
                continue
            if not (seg[0] in SURNAMES or seg[:2] in SURNAMES2):
                continue
            if seg in _NOT_NAME or seg in _ROLE_SET or _is_junk_name(seg):
                continue
            if not _looks_like_name(seg):
                continue
            out.append((seg, s))
            break
    return out


def scan_names_nc(text):
    """扫「角色词直接接人名」的形态，返回 [(role, name, pos)]。

    除了单个锚点，还顺手处理顿号并列：
    「被告人王某亮、王某全兄弟二人」后半截没有角色词，靠顿号接着抽。
    """
    out = []
    for m in _RE_ROLE_NC.finditer(text):
        pos = m.end()
        # 【角色词和名字之间隔着一层表格标签】MinerU 把表格识别成 HTML，
        # 卷内目录长这样：
        #     <td>立卷人</td><td colspan=3>刘某某    秦某</td>
        # 角色词后面紧跟的是 `</td><td ...>`，不是人名。不跳过标签，这条
        # 通道在整类「表格型」材料上等于瞎的 —— 实测多页卷宗里
        # 「立卷人 秦某」「审核人 胡某某」两位一个都没抽到。
        head = re.match(r"(?:\s*<[^<>]{0,40}>\s*)+", text[pos: pos + 80])
        if head:
            pos += head.end()
        raw = text[pos: pos + 30]
        seg = raw.lstrip(" 　")
        pos += len(raw) - len(seg)          # 页码归到真正的名字上
        if not seg or not re.match(r"[\u4e00-\u9fa5]{2}", seg):
            continue
        run = re.match(r"[\u4e00-\u9fa5]{2,4}", seg)
        if not run:
            continue
        run = run.group(0)
        name = _pick_name(run, text)
        if not name and m.group(0) in _SIGN_FIELD_ROLE:
            name = _pick_sign_name(run)
        if not name:
            continue
        out.append((m.group(0), name, pos))
        # 「A、B」并列 —— 也认空格和逗号：同一个字段里并列几个人是常态
        # （「立卷人 刘某某 秦某」「见证人 赵一、钱二」）。
        # 起点取 seg 而非 run：run 只有 4 个字，名字占满之后分隔符就落在
        # run 外面了，原来那样写循环根本进不去。
        rest = seg[len(run):]
        while True:
            sep = re.match(r"[\s　、，,]+", rest)
            if not sep:
                break
            rest = rest[sep.end():]
            run2 = re.match(r"[\u4e00-\u9fa5]{2,4}", rest)
            if not run2:
                break
            n2 = _pick_name(run2.group(0), text)
            if not n2 and m.group(0) in _SIGN_FIELD_ROLE:
                n2 = _pick_sign_name(run2.group(0))
            if not n2:
                break
            out.append((m.group(0), n2, text.find(n2, pos)))
            rest = rest[len(run2.group(0)):]
        if len(out) > 400:                # 兜底，防止正文异常时失控
            break
    return out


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

#: 「隐去」用的遮蔽符。长度固定，不随原词长度变。
#:
#: 原词有几个字本身也是信息：「某厂」两个字和「某某某科技发展有限公司」
#: 十二个字，后者一眼能猜出是企业名。按原长补等量的 █ 就把这个信息
#: 漏回去了。两格方块足够表达"这里被隐去了"。
_HIDE_FILL = "██"

#: 手工动作。四选一，语义见 `_norm_manual`。
_MANUAL_ACTIONS = ("mask", "keep", "as", "hide")


def _norm_manual(items):
    """手工清单归一化 → [{"term": str, "action": str, "repl": str}]。

    手工清单是「保留清单」和「自定义词条」合并之后的形态。原来这是
    两个独立功能：一个点名不脱，一个点名要脱，共用同一份实体表却
    各存一份清单 —— 用户会反复问"这个词我该加到哪一栏"，而且两边
    冲突时（同一个词既在保留清单又在自定义词里）行为无定义。

    合并成一张表后，每个词只需要回答一个问题：**它该怎么处理**。

      mask  自动脱敏，由引擎编号（「公司甲」「姓名乙」）
      keep  保留不动（原「保留清单」的全部语义）
      as    你自己指定替换成什么（`repl`）
      hide  直接隐去，不留代号（填 `_HIDE_FILL`）

    兼容两种输入：
      · `["赵某某", ...]`                  纯字符串 = keep（老清单格式）
      · `[{"term": .., "action": ..}, ..]` 新格式
    老格式必须继续认，因为 `user_keep.txt` 可能还在用户硬盘上。
    """
    out = []
    for it in (items or []):
        if isinstance(it, str):
            term, action, repl = it.strip(), "keep", ""
        elif isinstance(it, dict):
            term = str(it.get("term") or "").strip()
            action = str(it.get("action") or "mask").strip().lower()
            repl = str(it.get("repl") or "")
        else:
            continue
        if not term:
            continue
        if action not in _MANUAL_ACTIONS:
            action = "mask"
        if action == "hide":
            repl = _HIDE_FILL
        if action == "as" and not repl:
            # 说要「自定义替换」却没填内容 —— 退化成自动编号，而不是
            # 替换成空。替换成空会把前后文粘起来（「原告张三诉」→
            # 「原告诉」），读起来像病句，比留个代号糟得多。
            action = "mask"
        out.append({"term": term, "action": action, "repl": repl})
    return out


def _manual_keep(items):
    """手工清单里「保留」的那些词。"""
    return [m["term"] for m in _norm_manual(items) if m["action"] == "keep"]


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


def _kept_by_user(raw, keep):
    """这一条是不是用户点名要保留的。

    allow-list 和已有两个开关（裁判机构 / 其他国家机关）的分工：
    那两个是**按类型**放行（所有法院都不脱），这条是**按条目点名**
    （这批案子里法院要留着、但那家鉴定所要脱）。规则集永远猜不到
    "某某医院在本案里是背景而不是当事人"，所以必须留一个人工入口。

    匹配用「完全相同」或「用户点名的条目是它的前缀」，不用子串：
    用户写「广州例一科技有限公司」，是想连同它广州分公司一起留着；
    但用户写「广州」，绝不该把广州城里所有单位都放出来。

    【为什么要先去空白再比】PDF 抽出来的文字常常在字与字之间留空格
    （「示例街道示例路 818 号」）。用户是从成品里复制一段贴进来的，
    或者照着自己看到的打了一遍 —— 那个空格他既不知道该有、也不知道
    该没有。只在带空格的形态上比，这条规则就有一半时间静默失效：
    用户明明写对了地址，跑完地址还是被打码，只会认为工具坏了。
    """
    if not raw or not keep:
        return False
    def _sq(s):
        return re.sub(r"\s+", "", s or "")
    rq = _sq(raw)
    for k in keep:
        if not k:
            continue
        kq = _sq(k)
        if not kq:
            continue
        if rq == kq:
            return True
        if len(kq) >= 5 and rq.startswith(kq):
            return True
        # 保留全称时，它的简称也得一起留着。否则会出现最难解释的一幕：
        # 正文里「广州例一科技有限公司」是明文，同一段落的「例一科技」
        # 被换成【公司甲】—— 用户会以为工具坏了一半。
        # 门槛设 4 字，是为了别让「公司」「广州」这种碎片被放行。
        if len(rq) >= 4 and rq in kq:
            return True
    return False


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


@lru_cache(maxsize=4096)
def _tolerant_re(raw):
    """实体原文 → 「字与字之间允许一个空白」的正则。

    【为什么必须有】真实 PDF 里实体几乎必然被硬换行切断：

        原告广州例一
        科技有限公司

    按字面 `text.find()` 一定找不到，整条实体就漏脱了——而且漏得静默，
    残留自检也查不出（它同样按字面比）。

    【为什么只许 0~1 个空白】放宽到 `\\s*` 会误伤判决书首部那种
    「广 东 省 广 州 市 白 云 区 人 民 法 院」——每个字之间一个空格，
    那是排版拉伸，不是换行切断。整条吃进来会把本应保留的法院名替换掉。

    【但一个"换行"不等于一个字符】PDF 抽出来的换行是 `\\r\\n` **两个**
    字符。原来卡 `{0,1}`，于是「福鼎市例十四茶业有\\r\\n限公司」这种
    恰好断在中间的全称永远匹配不上，只能退化去命中简称，正文里就留下
    「【公司甲】有限公司」——企业性质还印在纸上，而残留自检一声不响
    （它按字面比 raw，raw 确实已经不在了）。
    所以间隔的定义改成「至多一个换行，两侧各至多一个非换行空白」，
    既覆盖 `\\n` 和 `\\r\\n`，也不会比原来更宽。
    """
    body = re.sub(r"\s+", "", raw or "")
    if not body:
        return None
    gap = r"[^\S\r\n]{0,1}(?:\r?\n[^\S\r\n]{0,1})?"
    return re.compile(gap.join(re.escape(c) for c in body))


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


#: 纯数字（可含分隔符）的值。这类值做"是否还在文中"的检查时必须在边界上比，
#: 否则 6 位邮编 `621792` 会命中 13 位账号 `6217921005254` 的内部，
#: 报一个根本不存在的泄漏。
_NUMISH = re.compile(r"^[\d\s\-–—+()]+$")


def _still_present(final, raw):
    """raw 是否真的还以独立形态存在于 final 里。

    文本类要按「容忍空白」比：实体被 PDF 换行切断后，字面比对查不出来，
    自检就会报「残留 0」——而原文其实还整段躺在纸面上。自检是唯一的
    验收环节，它一旦说谎，整条流水线的结论就都不可信了。
    """
    if not raw:
        return False
    if not _NUMISH.match(raw):
        pat = _tolerant_re(raw)
        return bool(pat and pat.search(final))
    for m in re.finditer(re.escape(raw), final):
        before = final[m.start() - 1] if m.start() else ""
        after = final[m.end()] if m.end() < len(final) else ""
        if not before.isdigit() and not after.isdigit():
            return True
    return False


def verify_residual(res, opts=None):
    """脱敏后自检：两层独立验证，都不信任"我以为我改过了"。

    这是整条流水线唯一的**验收**环节。没有它，工具只能「声称」脱干净了；
    有了它，说明文件里能印出一行「残留 0/320」，是可以拿去交付的凭据。

    第一层｜原值比对：把每一个"我们已经替换掉"的原文值，回脱敏稿里再找一遍。
    按**原值**比对，而不是把规则再跑一遍——重扫必然命中我们自己写进去的
    合成值，那种"命中"是自造的，不是泄漏。

    第二层｜全量重扫：**不看规则开关**，所有规则都跑一遍。跑完按"这条规则
    当前是不是开着"分成两堆：
      · 开着的规则还命中 → `residual_hard`，这是**真缺陷**（规则跑了却没换掉）
      · 关着的规则命中   → `residual_off`，这是**预期内的**（用户主动关的，
                           或者当前档位本来就不处理这类）——只做提示，不报警

    这个分堆是必须的。一开始两层合在一起，后果是选「轻度」档、或选
    「仅主体」模式时，说明文件每次都会跳出一句 ⚠ 重扫仍命中 N 处 ——
    而那些恰恰是用户**故意**不要的。天天误报的告警，第三次就没人看了。

    点名保留（keep）的条目同样豁免：用户明确决定不脱的值，重扫命中不算残留。
    """
    opts = opts or {}
    enable = opts.get("enable") or {}
    level = opts.get("level", "soft")
    final = res.text

    # 标注模式没有"脱没脱干净"这回事——原文一个字都没动，自检只会把
    # 全部原文都算成泄漏。这里直接返回，避免上层任何一处误调后得出
    # 「泄漏 320 项」这种毫无意义的结论。
    if getattr(res, "mode", "redact") == "mark":
        res.checked = True
        return

    # ---- 第一层：原值是否还在文中
    seen = set()
    for typ, raw in res.originals:
        if not raw or (typ, raw) in seen:
            continue
        seen.add((typ, raw))
        if _still_present(final, raw):
            res.leaks.append((typ, raw))

    res.checked = True
    res.leak_rate = (len(res.leaks) / float(len(seen))) if seen else 0.0

    # ---- 第二层：全量重扫，按"规则是否生效"分堆
    # 「点名保留」是用户明确决定不脱的条目：规则重扫时它们本来就还在正文里，
    # 不排除就会把用户自己的决定报成「启用规则残留」的假警报。
    keep_terms = []
    for term in (_manual_keep(opts.get("manual")) + list(opts.get("keep") or [])
                 + list(getattr(res, "kept", None) or [])):
        if term and term not in keep_terms:
            keep_terms.append(term)
    hard_hit = set()
    off_hit = set()
    for rule in RULES:
        rid = rule["id"]
        # 这条规则在当前设置下会不会真的执行？判断口径必须和 desensitize()
        # 里那段完全一致，否则分堆就分错了。
        active = (enable.get(rid, True)
                  and not (rule["level"] == "keep" and level != "keep")
                  and not (rule["level"] == "soft" and level == "hard")
                  and res.mode not in ("entity", "manual"))
        if rule["level"] == "keep" and level != "keep":
            active = False
        need = rule.get("min_digits")
        labels = rule.get("require_label")
        validator = rule.get("validate")
        for m in re.finditer(rule["pattern"], final):
            v = m.group(0)
            if need and sum(ch.isdigit() for ch in v) < need:
                continue
            if labels:
                head = final[max(0, m.start() - 12): m.start()]
                if not any(lb in head for lb in labels):
                    continue
            if validator is not None:
                try:
                    if not validator(v):
                        continue
                except Exception:
                    continue
            if _kept_by_user(v, keep_terms):
                continue
            key = (rule["name"], v)
            if active:
                hard_hit.add(key)
            else:
                off_hit.add(key)

    # 同一处既被"开着"的规则命中、也被"关着"的规则命中时，算真残留：
    # hard 全量保留；off 只报「纯属关闭规则命中」的部分（不让重叠命中把两边都减空）。
    res.residual_hard = sorted(hard_hit)
    res.residual_off = sorted(off_hit - hard_hit)


def find_suspects(text, entities):
    """找出"长得像敏感信息但没被规则覆盖"的东西，只提示不替换。

    这是补正则短板的关键一环：正则漏掉的东西，让用户自己扫一眼。
    比黑盒模型强的地方在于——用户知道自己的案子里有谁。

    注意：这里**不再做全篇 2-4 字滑窗统计**。那版实现报出来的全是
    「被告人王」「福建省建」「贿赂等非」这种跨词边界的碎片，噪音率
    接近 100%，用户看一眼就再也不看了。现在只报三种有结构信号的东西。
    """
    known = {e.raw for e in entities}
    suspects = []
    seen = set()

    def push(kind, value, count, why):
        if value in seen or len(suspects) >= 15:
            return
        seen.add(value)
        suspects.append({"text": value, "count": count, "why": why})

    # a) 角色词后面像人名、但被重复次数门槛挡掉的
    #    这类是真实漏网风险最高的：位置对、形状对，只是全文只出现一两次
    for m in _RE_ROLE_NC.finditer(text):
        seg = text[m.end(): m.end() + 6].lstrip(" 　")
        run = re.match(r"[\u4e00-\u9fa5]{2,4}", seg)
        if not run:
            continue
        run = run.group(0)
        if _pick_name(run, text):
            continue                      # 已识别，不用提示
        for n in (3, 2):
            c = run[:n]
            if len(c) < 2:
                continue
            if c[0] in SURNAMES and c not in _NOT_NAME:
                push("person", c, text.count(c), "角色词后像人名，但全文只出现"
                     " 1 次，未自动替换——确认是否要脱")
                break

    # b) 地名（刑事案卷里村/镇/街道往往能直接定位到人）
    _skip_org = ORG_JUDICIAL + ORG_GOV + KEEP_BANKS
    for m in _RE_PLACE.finditer(text):
        v = m.group(0)
        if any(k in v for k in _skip_org) or v in known:
            continue
        if len(v) < 6:
            continue
        push("place", v, text.count(v),
             "疑似地名，规则默认不脱——刑事/敏感案件建议人工确认")

    # c) 形状像身份证但校验不过的（OCR 错位）
    for m in re.finditer(r"(?<!\d)\d{17}[\dXx](?!\d)", text):
        v = m.group(0)
        if not check_idcard(v):
            push("idcard", v[:6] + "…" + v[-2:], 1,
                 "18 位数字但校验位不符，可能是 OCR 错位")

    # d) 姓氏开头、反复出现，却没有任何角色锚点的名字
    #
    #    「被告人陈某某伙同吴某某」「被告员工孙某某的微信记录」—— 位置在
    #    句子中间，前面不是"证人/辩护人"这类角色词，锚点抓不到；而引擎
    #    为了压误杀，只肯在"角色词后"抽名字。于是这类名字**静默漏脱**：
    #    正文里原样留着，自检也不报（因为它压根没进"已替换"清单）。
    #    实测合成集里这类漏检的 suspects 数是 0 —— 一声不吭，最危险。
    #
    #    为什么这里敢扫全篇：约束比"2-4 字滑窗"严得多。必须以姓氏表里的
    #    姓开头、必须全文出现 >=2 次（2 字名要求 >=3 次，压噪音）、
    #    必须不是已知实体也不是已知实体的片段。当年那版无约束滑窗报出
    #    「被告人王」「贿赂等非」，噪音率近 100%，就是少了这几道关。
    #
    #    另外两道关是实测加上的（不加就会报出「白云区」「陈述你」「于乙方」）：
    #      · 末字不能是行政区划字 —— 挡地名（白云区）
    #      · 前一个字必须是"人/工/同"这类人物上下文或标点/行首 ——
    #        挡跨词碎片（请陈述你方 / 鉴于乙方 / 你方基本情况）
    cand = {}
    ent_texts = set()
    for e in entities:
        ent_texts.add(e.raw)
        ent_texts |= set(e.aliases)
    for i, ch in enumerate(text):
        if ch not in SURNAMES and not (
                ch in _SURNAMES2_BY_FIRST
                and any(text.startswith(s2, i)
                        for s2 in _SURNAMES2_BY_FIRST[ch])):
            continue
        prev = text[i - 1] if i else "\n"
        if prev not in _SUS_CTX:
            continue
        for n in (3, 2):
            seg = text[i:i + n]
            if len(seg) < n or not all("\u4e00" <= c <= "\u9fa5" for c in seg):
                continue
            if seg in _NOT_NAME or seg in _ROLE_SET or seg[-1] in _HEAD_BAN:
                continue
            if any(seg in t for t in ent_texts):
                continue
            # 地名长得也像姓名：「白沙」是姓白，「白沙黎族自治县」整体是县名。
            # 真名后面绝不会紧跟"县/市/族/自治区"，那是行政区划的骨架。
            if _ADMIN_LOOK.match(text[i:i + 8]):
                continue
            cand[seg] = cand.get(seg, 0) + 1
    kept = []
    for seg, cnt in sorted(cand.items(), key=lambda x: (-len(x[0]), -x[1])):
        if (len(seg) == 3 and cnt >= 2) or (len(seg) == 2 and cnt >= 3):
            # 已经报了「张某甲」就别再报一条「张某」：同一个人的前缀，
            # 两条并排出现只会让核验的人多犹豫一次。
            if any(k.startswith(seg) for k in kept):
                continue
            kept.append(seg)
            push("person", seg, cnt,
                 f"姓氏开头、全文出现 {cnt} 次，但没有角色锚点，未自动替换"
                 "——很可能就是漏掉的人名")

    return suspects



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
