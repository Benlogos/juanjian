# -*- coding: utf-8 -*-
"""脱敏规则层：规则表 RULES、校验位函数、角色词/锚点/表格词表常量、表格列扫描、姓氏表。

从 ``desensitize_core.py`` 拆出（P2 ② 大文件拆模块第二刀）。**单向依赖**：只
``import datetime`` / ``import re``，不 import ``desensitize_core``；
``desensitize_core`` 在顶部 import 并显式重导出（28 个名字，与 core 命名空间里的
是同一对象），``core.RULES / core.LEVELS / core.output_tag / core.scan_md_tables /
core.SURNAMES`` 等既有访问不变。

搬出的常量 / 函数逐字未改（含注释与文案）；原注释里残留的历史真实户主姓名已按隐私
口径改为泛指（行为零变化，详见 docs 报告）。
"""
import datetime
import re

# 姓氏表（无冒号姓名扫描与表格卡号兜底共用；原在 desensitize_core「无冒号形态」小节，
# 随规则词表一起搬来）
# 姓氏表只取现代最常见的 100 个。刻意剔掉了「和/成/明/时/强/路/全/
# 文/常/平/国/水/云/利/解/应/关/费」这类与常用词首字撞车的姓——
# 留着它们，「被告人陈述」会被当成一个叫「陈述」的人，把全文几十处
# 「陈述」替换成【被告人甲】，属于灾难性误杀。
# 姓氏表只取现代最常见的 100 个。刻意剔掉了两类：
#   a) 与常用词首字撞车的：和/成/明/时/强/路/全/文/常/平/国/水/云/利/
#      解/应/关/费 —— 留着它们，「被告人陈述」会被当成一个叫「陈述」的
#      人，把全文几十处「陈述」替换成【被告人甲】，属于灾难性误杀。
#   b) 合同/诉状里的高频虚词首字：向/任 —— 「被申请人向申请人借款」
#      会抽出「向申请」，「乙方任一次未按」会抽出「任一」。这两个姓氏
#      换来的召回远小于造成的误杀，直接不要。
SURNAMES = set("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩"
               "冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁沈姚卢姜"
               "崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯"
               "龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔汤"
               # 生僻/少见姓。并列传递要用姓氏卡两端，缺一个就整对作废 ——
               # 实测「财务部的冯某某、杨某某」因为「刁」不在表里，
               # 旁边的真名「杨某某」（13 次）跟着一起漏了。
               "刁佘逯卞都郜郗逄缑亢戎秋冷沃边燕冀烟官帅闻党翟"
               "荣瓮母佴俎但勾敬伊宫宁仇栾暴甘钭历戎祖武符刘景詹束")


# ------------------------------------------------------------------ 常量

# 敏感度分级：
#   hard  必脱（硬敏感，必须替换）
#   soft  可脱（默认脱，可关）
#   keep  保语义（默认不脱，脱了 AI 就没法分析了）
LEVELS = ("hard", "soft", "keep")

# 产出模式：
#   redact  正常脱敏（姓名/单位/地址 + 按档位选号码规则）
#   entity  仅主体名称和地址——只换人/单位/地址，号码一律不动
#   mark    仅标注——一个字都不改，只把涉敏处加粗，交给人眼核验
MODES = ("redact", "entity", "mark")

# 档位 → 输出文件名里的标记。
# 用户明确要求"命名时标注脱敏强度"：同一个案卷跑了三个档位的话，
# 三个 .脱敏.md 会互相覆盖，事后根本看不出哪份是哪档。
_NAME_TAG = {"hard": "轻度", "soft": "标准", "keep": "最严"}


def output_tag(opts):
    """算出输出文件名里的档位标记：「标准」/「轻度」/「仅主体」/「标注」/「自定义」"""
    mode = (opts or {}).get("mode") or "redact"
    if mode == "mark":
        return "标注"
    if mode == "entity":
        return "仅主体"
    if (opts or {}).get("custom"):
        # 自定义模式（开关全由用户勾）虽然走 redact 管道，但产物必须
        # 和「最严」分开命名 —— 不然同一份源文件跑两种会被覆盖。
        return "自定义"
    if mode == "manual":
        # 必须和别的档位区分开：自定义模式常常只改了三五处，产物跟标准档
        # 差了十万八千里。混在同一个「标准」名底下，事后根本认不出哪份
        # 是"只按我的清单改的"。
        return "自定义"
    return _NAME_TAG.get((opts or {}).get("level", "soft"), "标准")

# 类别 → 统计口径的名字
_KIND_CN = {"person": "姓名", "org": "单位名称", "addr": "地址",
            "custom": "自定义词条",
            "judicial": "裁判机构", "gov": "国家机关"}
# 中文数字，用于角色序号
CN_NUM = "甲乙丙丁戊己庚辛壬癸"


# ------------------------------------------------------------------ 校验

def check_idcard(s):
    """18 位身份证校验（GB 11643 加权因子）。

    OCR 经常错一位，校验不通过的不代表不是身份证——所以要分两档，
    这部分见 RULE_IDCARD 的 loose 模式。
    """
    if len(s) != 18:
        return False
    weight = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check = "10X98765432"
    try:
        total = sum(int(s[i]) * weight[i] for i in range(17))
    except ValueError:
        return False
    return check[total % 11] == s[17].upper()


def check_uscc(s):
    """统一社会信用代码校验（GB 32100）"""
    charset = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    weight = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
    if len(s) != 18:
        return False
    try:
        total = sum(charset.index(s[i]) * weight[i] for i in range(17))
    except ValueError:
        return False
    return charset[(31 - total % 31) % 31] == s[17]


# ------------------------------------------------------------------ 规则集

def _valid_date(y, m, d):
    """年月日是否真实存在（2 月 30 日、13 月这类要挡掉）"""
    try:
        datetime.date(y, m, d)
        return True
    except ValueError:
        return False


def _check_id15(s):
    """15 位旧身份证：6 位地区 + YYMMDD + 3 位顺序，**没有校验位**。

    所以唯一能挡误报的门槛就是生日段是否真实存在。不加这一步，
    任何 15 位数字（金额、流水号、两个字段被 OCR 粘在一起）都会被
    当成身份证，而这条规则一开就是默认开的。

    年份按 19YY 还原：15 位证在 1999 年就停发了，不可能有 20YY 的出生年。
    """
    if len(s) != 15 or not s.isdigit() or s[0] == "0":
        return False
    return _valid_date(1900 + int(s[6:8]), int(s[8:10]), int(s[10:12]))


def _norm_phone(v):
    """手机号归一化：+86 / 0086 / 86 前缀，以及空格、短横线全部剥掉。

    不归一化的后果不是漏脱，是**同一个号码被分成好几个代号**——
    「+86 139 1234 5678」和「13912345678」在映射表里成了两个手机1/手机2，
    回溯时以为是两个不同的人。
    """
    d = re.sub(r"\D", "", v)
    if d.startswith("0086"):
        d = d[4:]
    elif d.startswith("86") and len(d) == 13:
        d = d[2:]
    return d


# 注意：所有涉及数字的规则都必须加 (?<!\d) / (?!\d) 边界。
# 实测坑：身份证 11010119900101123X 中间含 19900101123，
# 会被手机号 1[3-9]\d{9} 命中——不先切干净就会把一个身份证拆成两半替换。
RULES = [
    {
        "id": "idcard", "name": "身份证号", "level": "hard",
        "pattern": r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}"
                   r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)",
        "validate": check_idcard, "prefix": "身份证",
    },
    {
        "id": "idcard15", "name": "旧证(15位)", "level": "soft",
        # 必须排在 bizno 前面：两者都是 15 位裸数字，但这里多了生日
        # 合法性校验，能过的一定比 bizno 更像身份证。
        "pattern": r"(?<!\d)[1-9]\d{14}(?!\d)",
        "validate": _check_id15, "prefix": "身份证",
    },
    {
        "id": "uscc", "name": "统一社会信用代码", "level": "hard",
        "pattern": r"(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}"
                   r"[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Z])",
        "validate": check_uscc, "prefix": "信用代码",
    },
    {
        "id": "bankcard", "name": "银行卡号", "level": "hard",
        # 16-19 位；前面必须不是数字，避免吃身份证/长金额
        "pattern": r"(?<!\d)(?:\d{4}[ -]?){3,4}\d{3,4}(?!\d)",
        "validate": None, "prefix": "银行卡",
        "min_digits": 16,
    },
    {
        "id": "phone", "name": "手机号", "level": "hard",
        # 四种写法都要认：裸 11 位 / +86 / 86 / 0086，且允许空格与短横线
        # 分隔（+86 139 1234 5678）。原来只写了裸 11 位，实测带国际区号的
        # 三种写法**全部漏网**——而这恰恰是合同、往来函件、涉外卷宗里
        # 最常见的写法。漏在这里是没有提示的，属于最危险的那种漏。
        "pattern": r"(?<!\d)(?:(?:\+|00)?86[\s\-]*)?"
                   r"1[3-9]\d(?:[\s\-]?\d{4}){2}(?!\d)",
        "validate": None, "prefix": "手机",
        "key_fn": _norm_phone,
    },
    {
        "id": "tel", "name": "固定电话", "level": "hard",
        # 横线允许 - – — 三种（OCR 经常把连字符认成破折号）
        "pattern": r"(?<![\d\-–—])0\d{2,3}[\-–—]\d{7,8}"
                   r"(?:-\d{1,4})?(?![\d\-–—])",
        "validate": None, "prefix": "电话",
        "key_fn": lambda v: re.sub(r"\D", "", v),
    },
    {
        "id": "telnodash", "name": "座机(无横线)", "level": "soft",
        # 01012345678 这种不写横线的座机。裸的 10-12 位 0 开头数字太容易
        # 撞上金额和编号，所以必须靠前面的标签兜住才认——这是拿召回换
        # 精确率，但座机本来就不如手机敏感，值得。
        "pattern": r"(?<!\d)0\d{9,11}(?!\d)",
        "validate": None, "prefix": "电话",
        "require_label": ("电话", "总机", "传真", "座机", "联系", "Tel",
                          "TEL", "tel"),
        "key_fn": lambda v: re.sub(r"\D", "", v),
    },
    {
        "id": "email", "name": "邮箱", "level": "hard",
        "pattern": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "validate": None, "prefix": "邮箱",
    },
    {
        "id": "caseno", "name": "案号", "level": "soft",
        # （2021）示例刑初181号 / （2019）示例仲字第3-5505号
        # 真实 PDF 抽出来的案号常带排版空格：「（2025）粤 0101 民初 12345 号」，
        # 原来用 [^\s…] 把空格排除在外，整条案号一处都匹配不到。
        "pattern": r"[（(]\s*(?:19|20)\d{2}\s*[）)][^\n，。；、]{2,26}?号",
        "validate": None, "prefix": "案号",
    },
    {
        "id": "bizno", "name": "执照/注册号", "level": "soft",
        # 「原执照注号:440106000000000」这种 15 位工商注册号，
        # 既不是 18 位统一社会信用代码，也不是 15-19 位银行卡，两头都不占
        "pattern": r"(?<![\dA-Za-z])\d{15}(?![\dA-Za-z])",
        "validate": None, "prefix": "执照号",
        "require_label": ("注册号", "执照", "注号", "工商", "登记号"),
    },
    {
        "id": "license", "name": "执业证号（带标注）", "level": "hard",
        # 律师执业证号是 17 位（`14604202511999999`）：既不在 15 位工商
        # 注册号上，也不在 18 位身份证上，原来的规则一条都盖不住它。
        # 而它偏偏出现在**水印横幅**里——真实卷宗的那条水印重复了 420 次，
        # 等于整份文书的"已脱敏"结论被一句水印推翻。
        "pattern": r"(?<![\dA-Za-z])\d{15,19}(?![\dA-Za-z])",
        "validate": None, "prefix": "证号",
        "require_label": ("执业证", "执业号", "证号", "资格证", "律师证", "工作证"),
    },
    {
        "id": "wmlicense", "name": "执业证号（水印）", "level": "hard",
        # 水印横幅里的执业证号（`郑某某14401202110999999`）：号码前面紧贴的
        # 就是那个人名，中间**没有**「执业证」三个字，上面那条规则的
        # require_label 永远匹配不到 —— 实测多页卷宗就是这么漏的：
        # 姓名被当成人名抽走了，紧跟着的 17 位数字原样留在成品里。
        #
        # 只认 17 位：律师执业证号的法定长度。身份证 18 位、工商注册号 15 位、
        # 银行卡 16~19 位各有自己的规则，而且都有校验位先行拦截；剩下裸的
        # 17 位数字基本只有它。放宽到 15~19 会把大量无校验的账号卷进来。
        "pattern": r"(?<=[\u4e00-\u9fa5])\d{17}(?!\d)",
        "validate": None, "prefix": "证号",
    },
    {
        "id": "longnum", "name": "长数字串", "level": "soft",
        # 20 位以上连续数字：银行流水号、回单编号、账号串。
        # 真实数据里常见两字段被 OCR 粘成一串（26 位），不可能符合任何
        # 证件格式，只能按"长数字就是标识"兜底。
        "pattern": r"(?<!\d)\d{20,}(?!\d)",
        "validate": None, "prefix": "流水号",
    },
    {
        "id": "plate", "name": "车牌号", "level": "soft",
        "pattern": r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏"
                   r"川宁琼使领][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]",
        "validate": None, "prefix": "车牌",
    },
    {
        "id": "postcode", "name": "邮编", "level": "keep",
        "pattern": r"(?<!\d)\d{6}(?!\d)",
        "validate": None, "prefix": "邮编",
    },
]

# 锚点：从「角色:姓名」里抽实体。这是人名的真正解法。
# 案卷天然有这个结构，而且同一实体全文反复出现，抽一次就能一致替换。
ROLE_WORDS = [
    # 诉讼角色（民事/行政）
    "申请人", "被申请人", "原告", "被告", "第三人", "上诉人", "被上诉人",
    "原审原告", "原审被告", "原审第三人", "再审申请人", "再审被申请人",
    "申请执行人", "被执行人", "申请保全人", "被保全人",
    # 刑事
    "被告人", "被害人", "犯罪嫌疑人", "自诉人", "附带民事诉讼原告人",
    "附带民事诉讼被告人", "罪犯", "被不起诉人",
    # 参与人
    "证人", "委托诉讼代理人", "诉讼代理人", "代理人", "委托代理人",
    "法定代表人", "主要负责人", "负责人", "辩护人", "鉴定人", "翻译人员",
    "审判长", "审判员", "人民陪审员", "书记员", "仲裁员", "首席仲裁员",
    # 审判组织与书记人员的其他称谓（真实裁定书里逐行签名用的就是这些）
    "法官助理", "代理审判员", "执行员", "检察员", "公诉人",
    "原告代理人", "被告代理人", "第三人代理人", "上诉人代理人",
    # 文书首尾的具名角色：「具状人：张某某」「提交人：陈某某」
    "具状人", "提交人", "起诉人", "控告人", "申诉人",
    "被申诉人", "答辩人", "反诉人", "被反诉人", "见证人", "经办人", "承办人",
    "签收人", "代收人", "所有权人", "使用权人", "权利人", "义务人",
    # 合同
    "甲方", "乙方", "丙方", "丁方", "出卖人", "买受人", "出租人", "承租人",
    "出借人", "借款人", "担保人", "保证人", "抵押权人", "抵押人",
    "出让方", "受让方", "委托方", "受托方", "用人单位", "劳动者",
    # 笔录类（刑事卷宗的主体）。整本多页的证据卷里，「讯问笔录」
    # 「询问笔录」「辨认笔录」占了一多半，正文里的人名全靠这几个字段
    # 引出。原来一个都没收，实测十余名不同的真实姓名（含两名侦查人员）
    # 原样留在成品上 —— 这不是漏一条，是"打开笔录第一页就看见人名"。
    "讯问人", "被讯问人", "询问人", "被询问人", "记录人", "翻译人",
    "侦查人员", "办案人", "侦办人", "持有人", "辨认人", "被辨认人",
    "检查人", "提取人", "搜查人", "清点人", "拍摄人", "移交人",
    "接收人", "送达人", "签收人", "见证人", "提取见证人",
]

# 角色词后面跟的编号：「被申请人一」「被告二」「第三人三」
_ROLE_TAIL = r"[一二三四五六七八九十]?"

# 冒号到第一个分隔符之间就是实体名。
# 实测：「申请人:张某某，男，汉族，身份证号:...」→ 取到「张某某」为止，
# 正好避开后面那一串身份信息。
#
# `(?:[（(][^）)]{1,10}[）)])?` 是合同里极常见的写法：
#   「甲方（出借人）：张某某」「乙方（借款人）：深圳市例二电子科技有限公司」
# 少了这一段，整份借款合同的甲乙方一个都抽不到。
_ANCHOR_RE = re.compile(
    r"(?P<role>(?:" + "|".join(sorted(ROLE_WORDS, key=len, reverse=True)) + r")"
    + _ROLE_TAIL + r")"
    r"(?:[（(][^）)\n]{1,10}[）)])?"
    r"[\s\u3000]*[:：][\s\u3000]*"
    r"(?P<name>[^，,。；;：:\n]{2,40})"
)

#: 表格类材料的姓名字段。简历、当事人信息表、授权委托书里，
#: 「姓名」和它的值之间**只有一个空格**，没有冒号：
#:
#:     姓名 赵某某 性别 女
#:
#: `_ANCHOR_RE` 要求冒号，这类材料一条都抽不到 —— 一份简历里最该脱的
#: 那个字段整版漏掉。这不是"少抽了一条"，是"打开成品第一眼就能看到
#: 姓名还在纸上"，性质比漏一个手机号严重。
#:
#: 值后面必须是空白或行尾，否则中文连排时会把下一格的名字吃进来
#: （「姓名赵某某性别女」→ 名字被截成「赵某某性别」）。
_TABLE_NAME_RE = re.compile(
    r"(?:姓名|名字|曾用名|真实姓名)[\s\u3000]*[:：]?[\s\u3000]*"
    r"(?P<name>[\u4e00-\u9fa5·]{2,5})(?=[\s\u3000]|$|[\r\n])")

#: 表头词。这一格没填的时候，「姓名」后面紧跟的就是下一格的表头
#: （「姓名 性别 女」），不挡掉就会把「性别」当成一个人涂黑。
#: `_looks_like_name` 拦不住它们 —— 它刻意做得很宽，靠锚点定位，
#: 「性别」「民族」「执行董事」在它眼里全都是合法的三字姓名。
_TABLE_HEAD = {
    "性别", "民族", "年龄", "籍贯", "学历", "学位", "专业", "职务", "职称",
    "电话", "手机", "邮箱", "住址", "地址", "出生", "出生年月", "出生日期",
    "婚否", "婚姻状况", "政治面貌", "健康状况", "身份证", "身份证号",
    "身份证号码", "照片", "本人", "户籍", "户籍地", "工作单位", "毕业院校",
    "现居住地址", "联系方式", "身高", "血型", "工种", "岗位", "部门",
    "起止时间", "单位名称", "起始时间", "终止时间", "家庭成员", "主要成员",
}


#: 表头里这些列装的**是自然人姓名**。银行流水、话单、清单全是这个结构：
#:
#:     <td>线索号码</td><td>客户名称</td><td>证件类型</td><td>通讯地址</td>…
#:     <td>6228480000000000001</td><td>钱某某</td><td>居民身份证</td>…
#:
#: 值那一格**没有任何标签** —— 冒号锚点要求冒号、无冒号锚点要求角色词，
#: 两条都够不着。实测一份多页卷宗，光这一张流水表就漏了一百多个不同的
#: 真人姓名（多名户主的姓名各出现数十次…），是把整案户主名单原样交出去。
_NAME_COL = ("客户名称", "客户姓名", "户名", "账户名", "帐户名", "开户名称",
             "开户人", "持卡人", "收款人", "付款人", "对方户名", "对方名称",
             "姓名", "当事人", "所有人", "权利人")

#: 表头是这些的列装的是地址，同样一格标签都没有。
#: 「通讯地址」那一列在一张流水表里就有几百行真实住址。
_ADDR_COL = ("通讯地址", "联系地址", "现住址", "住址", "地址", "户籍地址",
             "送达地址", "居住地址", "注册地址", "经营地址", "开户地址")

_RE_TABLE = re.compile(r"<table[^<>]*>(.*?)</table>", re.S | re.I)
_RE_TR = re.compile(r"<tr[^<>]*>(.*?)</tr>", re.S | re.I)
_RE_TD = re.compile(r"<t[dh][^<>]*>(.*?)</t[dh]>", re.S | re.I)
_RE_TAG = re.compile(r"<[^<>]{0,60}>")


def _cell_text(s):
    return _RE_TAG.sub("", s).replace("&nbsp;", " ").strip()


#: markdown 管道表的一行：`| a | b | c |`
_RE_MDROW = re.compile(r"^[ \t]*\|(.+)\|[ \t]*$", re.M)


def scan_md_tables(text):
    """markdown 管道表（`| a | b |`）的表头列取值，返回 [(kind, val, pos)]。

    【为什么单独一份】MinerU 的版面模型对**一部分**表格输出 HTML `<table>`，
    对**另一部分**输出 markdown 管道表 —— 同一份卷宗里两种并存。
    实测一份多页卷宗：数十张 HTML 表 + 数百行管道表，而
    「账户名称」「交易对方户名」这两个表头恰好都在管道表里 ——
    只认 `<table>` 的话这些户名一个都收不到（某户名多次原样留着）。

    竖排「标签-值」表单同样要挡（`| 户名: | 张某某 |`），判据与 HTML 版一致。
    """
    out = []
    cols = None
    acols = None
    hdr_n = 0
    for m in _RE_MDROW.finditer(text):
        raw = m.group(1)
        cells = [c.strip() for c in raw.split("|")]
        # markdown 表的分隔行 `| --- | --- |` 直接跳过，别当成数据。
        # （全空行 `|  |  |` 也落在这里：生成器为空时 all() 为 True，同样跳过。）
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        hit = [j for j, t in enumerate(cells)
               if any(k in t for k in _NAME_COL)]
        ahit = [j for j, t in enumerate(cells)
                if any(k in t for k in _ADDR_COL)]
        if hit or ahit:
            clean = [t for t in cells if t]
            if len(clean) < 3 or any(t.endswith((":", "：")) for t in clean):
                cols = acols = None
                continue
            if hit:
                cols = hit
            if ahit:
                acols = ahit
            hdr_n = len(cells)
            continue
        if not cols and not acols:
            continue
        if hdr_n and abs(len(cells) - hdr_n) > 1:
            continue
        for kind, jj in (("name", cols or []), ("addr", acols or [])):
            for j in jj:
                if j >= len(cells):
                    continue
                val = cells[j]
                if not val or len(val) > 60:
                    continue
                out.append((kind, val, m.start(1) + sum(
                    len(c) + 1 for c in cells[:j])))
        # 兜底：行内有 16~19 位卡号 → 2~3 字、姓开头的那一格是户名
        if any(re.fullmatch(r"\d{16,19}", t.replace(" ", "")) for t in cells):
            for j, t in enumerate(cells):
                if 2 <= len(t) <= 3 and t[0] in SURNAMES:
                    out.append(("name", t, m.start(1) + sum(
                        len(c) + 1 for c in cells[:j])))
    return out


def scan_table_cols(text):
    """按**表头列**取姓名，返回 [(name, pos)]。

    【为什么非要有这条通道】OCR 出来的表格是 HTML，列头只写一次，
    下面几百行的值格里什么标签都没有。滚动到第 150 行的时候，
    「钱某某」和「20170227」在结构上毫无区别 —— 没有任何可用于锚定
    的文字。唯一还在的信息是**它落在哪一列**。

    【为什么按行重扫而不是整张表建矩阵】MinerU 的 `colspan` 很随意
    （表头 `通讯地址` 占 4 列、数据行也只写 1 个 td），真按列号展开
    反而对不齐。实测这份流水表**表头与数据行的 td 个数一致**，
    直接按 td 序号取就对齐了，还省掉一整套 colspan 解析。
    """
    out = []
    cols = None                           # 当前有效的"姓名列"td 序号
    acols = None
    hdr_n = 0                             # 表头行有几格，用来防止串表
    for tb in _RE_TABLE.finditer(text):
        body_start = tb.start(1)
        rows = list(_RE_TR.finditer(tb.group(1)))
        if len(rows) < 2:
            continue
        for r in rows:
            cells = list(_RE_TD.finditer(r.group(1)))
            if not cells:
                continue
            texts = [_cell_text(c.group(1)) for c in cells]
            hit = [j for j, t in enumerate(texts)
                   if t and len(t) <= 8 and any(k == t or k in t for k in _NAME_COL)]
            ahit = [j for j, t in enumerate(texts)
                    if t and len(t) <= 8 and any(k == t or k in t for k in _ADDR_COL)]
            if hit or ahit:
                # 【得先分清两种表】横排列表（`线索号码|客户名称|证件类型`）
                # 与竖排的"标签-值"表单（`户名:|张某某`）。后者里
                # 「户名:」也命中了 _NAME_COL，可它的值在**同一行的右边**，
                # 根本不在下方同一列 —— 按列取会把下一行那个标签本身
                # 当成名字，一路抽出「账号:」「开户行:」「交易日期:」。
                # 判别很稳：竖排表单只有 2 格、且标签以冒号收尾。
                clean = [t for t in texts if t]
                if len(clean) < 3 or any(t.endswith((":", "：")) for t in clean):
                    cols = acols = None
                    continue
                if hit:
                    cols = hit
                if ahit:
                    acols = ahit
                # 【要用原始格子数，不能用非空格子数】表头里常常有一个空格子
                # （首列留白、`<td></td>`），按 "非空" 数下来会比数据行少 1~2 格，
                # 于是 `abs(len(cells) - hdr_n) > 1` 把整行判成"串表"直接跳过 ——
                # 连下面那条不依赖表头的卡号兜底都跑不到。
                # 实测：一份多页卷宗的流水表，表头 10 格（1 格空）→ hdr_n=9，
                # 数据行 11 格，差 2 就被整行丢掉，数十个户名因此一直裸着。
                hdr_n = len(cells)
                continue
            if not cols and not acols:
                continue
            # 【兜底：交易行里的"那个人"】有些流水表连能认的表头都没有
            # （整张是从别的模板截图 OCR 出来的）。但这一行只要有一个
            # 16~19 位的卡号，它就是一笔交易记录，其中 2~3 字、姓开头的
            # 那一格除了户名不可能是别的。
            # 实测这一条把数十个仍然裸着的户名收了回来。
            #
            # 【为什么必须放在"防串表"闸门之前】这条判据只看"这一行里有
            # 没有卡号"，完全不依赖表头，所以不存在串表风险。而闸门是按
            # 格子数比的 —— 同一个账目表的各页 colspan 用量能从 2 狂涨到
            # 13，一页 24 格、下一页 11 格，`abs(...) > 1` 就把整行判死，
            # 连带这条兜底也跑不到。实测十几个交易对手户名就是这么一直裸着的。
            if any(re.fullmatch(r"\d{16,19}", t.replace(" ", ""))
                   for t in texts):
                for j, t in enumerate(texts):
                    if 2 <= len(t) <= 3 and t[0] in SURNAMES:
                        pos = body_start + r.start(1) + cells[j].start(1)
                        out.append(("name", t, pos))
            # 【表头要跨表延续】一份几百页的银行流水，MinerU 是按页切成
            # 一张张独立的 <table> 的：表头只在第一张里有，后面每张
            # 都直接从数据行开始。不给它延续，一批户名在靠后的页里
            # 就又全部裸着了。
            # 格子数差太多说明根本不是同一张表（拿上一张的列号去套会抽出
            # 「余额」「取款」），但允许 ±1：colspan 的写法在各页并不统一。
            if hdr_n and abs(len(cells) - hdr_n) > 1:
                continue
            for kind, jj in (("name", cols or []), ("addr", acols or [])):
                for j in jj:
                    if j >= len(cells):
                        continue
                    val = texts[j]
                    if not val or len(val) > 60:
                        continue
                    pos = body_start + r.start(1) + cells[j].start(1)
                    out.append((kind, val, pos))
    return out
