# -*- coding: utf-8 -*-
"""DeTars-PII 模型 → 脱敏候选的桥接层。

【为什么要有这一层】
模型原始输出 43% 是噪音（CARD_DETAIL 全是 `2300`、IP 是 `吴.2023.7.28`、
EMAIL 把「吉安」当邮箱）。直接灌进实体表会把卷宗涂花。这一层的职责是
把「模型觉得像 PII 的东西」变成「规则引擎敢用的实体」，其余全部丢弃。

【两档输出，对应两条完全不同的处置】
  auto  —— 人名 / 地址 / 邮箱。模型补的就是要脱的，自动并入实体表。
           这类没有"是不是当事人"的问题：卷宗里出现的人名、门牌号，
           默认都该遮。
  review —— 机构名。**默认不脱**，只出建议清单。
           理由（用户 2026-12-13 定）："公司/银行/海关/公安机关等很大
           程度上还是默认不脱，因为涉及到要脱的具体语境，除非这些主体
           是当事人或者涉密材料，脱敏操作很可能导致语境错乱。"
           谁是当事人，模型判断不了，必须人看。

【为什么机构默认不脱】
裁判文书里"本院认为"是核心认定部分，把「本院」涂成【机构甲】整段就废了。
同理「东莞海关缉私分局」是办案机关，「中国农业银行广州番禺禺秀支行」
是流水表的账户信息 —— 脱掉之后资金流向断链，文档失去分析价值。
这条和已有 ORG_JUDICIAL / ORG_GOV / KEEP_BANKS 是同一个哲学：
默认保留，要脱的人自己勾。
"""
from __future__ import annotations

import io
import json
import os
import re
import time

# ------------------------------------------------------------------ 判据表

#: 整词即泛称，永远不脱。
GENERIC_ORG = frozenset({
    "公司", "企业", "单位", "银行", "海关", "本院", "法院", "检察院",
    "公安机关", "公安", "人民", "国家", "中华人民共和国", "中华人民共",
    "分行", "支行", "总行", "分局", "支局", "海警", "人民法院", "人民检察院",
    "人民政府", "集团", "犯罪集团", "股份有限公司", "有限公司", "公诉机关",
    "机关", "国家机关", "被告单位", "犯罪嫌疑人单位", "有关机关", "相关部门",
    "上级机关", "主管机关", "监管机关", "本机关", "该单位", "本单位", "贵单位",
})

#: 服务 / 业务类型，不是机构主体。「网上银行」剥掉「银行」剩「网上银」，
#: 光看字号长度会误判成公司；但它是渠道，不是主体。
SERVICE_WORD = ("网上银行", "手机银行", "网银", "分行版", "大额支付", "人行支付",
                "支付中心", "报关行", "转柜", "中转", "冻品", "冻柜", "水漂货",
                "直航", "粤通", "船公司", "生意", "卫生证", "数据中心",
                "保安公司", "物流公司", "快递", "货代")

#: 机构后缀（严格 endswith 才认）。不含单字「院」「所」——
#: 「本院」「该所」会撞上，把指代词当机构。
ORG_END = ("股份有限公司", "有限责任公司", "有限公司", "公司", "厂", "集团",
           "店", "中心", "商会", "协会", "委员会", "办事处", "事务所",
           "律师事务所", "会计师事务所", "支行", "分行", "总行", "银行",
           "看守所", "鉴定所", "合作社", "商行", "贸易行", "门市部")

#: 行政 / 司法 / 执法机关后缀 —— 一律默认不脱。
GOV_END = ("局", "署", "院", "所", "部", "委", "厅", "站", "队", "处", "科",
           "看守所", "监狱", "海关", "派出所", "人民法院", "人民检察院")

#: 地名前缀（剥掉才能得到字号）。白名单，因为中文公司名常省「省/市」。
PLACE = ("广东", "广西", "广州", "深圳", "北京", "上海", "天津", "重庆", "河北",
         "河南", "山东", "山西", "江苏", "浙江", "安徽", "福建", "江西", "湖北",
         "湖南", "辽宁", "吉林", "黑龙江", "四川", "贵州", "云南", "陕西", "甘肃",
         "青海", "海南", "宁夏", "新疆", "西藏", "内蒙", "香港", "澳门", "台湾",
         "东莞", "佛山", "珠海", "中山", "惠州", "汕头", "江门", "湛江", "肇庆",
         "长沙", "武汉", "成都", "杭州", "南京", "苏州", "无锡", "宁波", "温州",
         "合肥", "福州", "厦门", "泉州", "南昌", "郑州", "济南", "青岛", "沈阳",
         "大连", "长春", "哈尔滨", "西安", "昆明", "贵阳", "南宁", "海口", "太原",
         "番禺", "花都", "白云", "天河", "黄埔", "文成", "苍南", "福清", "陆丰",
         "清远", "惠东", "水", "渭南", "吴中", "灵溪", "凤岗", "龙田", "碣石",
         "儋州", "南沙", "盐田", "珠光", "富豪山庄", "禺秀", "华南")

COUNTRY = ("中国", "中华", "全国", "国家", "我国", "中央", "人民共和国")

#: 姓氏表（与 desensitize_core.SURNAMES 保持同源，含生僻姓）。
SURNAMES = set(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩"
    "冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁沈姚卢姜"
    "崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯"
    "龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔汤"
    "刁佘逯卞都郜郗逄缑亢戎秋冷沃边燕冀烟官帅闻党翟"
    "荣瓮母佴俎但勾敬伊宫宁仇栾暴甘钭历祖符景詹束")

#: 明显不是人名的词（角色、指代、普通名词）。
NAME_STOP = frozenset({
    "我老公", "我老婆", "我", "你", "他", "她", "对方", "本人", "上述",
    "被告人", "证人", "被害人", "犯罪嫌疑人", "委托人", "代理人", "辩护人",
    "公诉人", "审判员", "书记员", "当事人", "原告", "被告", "上诉人",
    "老板", "员工", "司机", "货主", "船员", "业务员", "会计", "出纳",
    "抓", "到案", "供述", "陈述", "辩称", "证实", "认为", "表示",
})

#: 地址特征字。没有这些字的一律不当地址。
ADDR_HINT = ("省", "市", "区", "县", "镇", "乡", "村", "街", "路", "道", "巷",
             "弄", "号", "栋", "幢", "座", "梯", "层", "楼", "室", "房", "苑",
             "园", "里", "组", "队", "屯", "庄", "城", "广场", "大厦", "小区")


def _strip_place(s):
    changed = True
    while changed:
        changed = False
        for p in sorted(PLACE, key=len, reverse=True):
            if s.startswith(p) and len(s) > len(p) + 1:
                s = s[len(p):]
                changed = True
    for c in COUNTRY:
        if s.startswith(c) and len(s) > len(c) + 1:
            s = s[len(c):]
    return s


def _org_core(name):
    """机构名剥掉地名和前缀后剩下的「字号」。"""
    core = name
    for suf in sorted(ORG_END, key=len, reverse=True):
        if core.endswith(suf) and len(core) > len(suf):
            core = core[:-len(suf)]
            break
    return _strip_place(core)


def classify_org(name: str):
    """机构串 → ("skip"|"generic"|"gov"|"review", 原因)。

    skip    不是机构（人名误标、普通词），直接丢
    generic 泛称，永远不脱
    gov     机关/司法/银行，默认不脱（走已有开关）
    review  ★ 具体商业主体，进人工确认清单
    """
    n = (name or "").strip()
    if not n or len(n) < 2:
        return "skip", "过短"
    if n in GENERIC_ORG:
        return "generic", "整词泛称"
    # 含标点/数字/换行 —— 模型偶尔吐出整段串，绝对不能当机构
    if re.search(r"[\s，,。；;：:！!？?、（）()\[\]【】\d]", n):
        return "skip", "含标点数字"
    # 【服务词必须排在「银行」之前】「网上银行」「手机银行」含「银行」二字，
    # 若先走银行分支会被判成 gov 档 —— 而 gov 档是受 mask_gov 开关控制的，
    # 用户一旦勾了「脱敏其他国家机关」，这两个渠道词就会被涂成【机关N】。
    # 它们不是主体，是渠道，必须归 generic（任何开关都不脱）。
    if any(k in n for k in SERVICE_WORD):
        return "generic", "服务类型"
    if any(k in n for k in ("银行",)) or n.endswith(("支行", "分行", "总行")):
        # 含「银行」或带支行/分行后缀的一律按银行处理 —— 资金流向要能读。
        # 「广州番禺禺秀支行」不含「银行」二字，只靠前一条会漏进 review。
        return "gov", "银行"
    if n.endswith(GOV_END) or any(k in n for k in (
            "人民法院", "人民检察院", "公安", "海关", "缉私", "看守所",
            "监狱", "司法鉴定", "律师事务所", "人民政府", "委员会")):
        return "gov", "机关/司法"
    # 【硬判据】必须 endswith 机构后缀 —— 没有这条，「陈志城」「肥妹」
    # 「初中」全会被当成公司。实测 172 个"主体"里只有 63 个是真的。
    if not any(n.endswith(s) for s in ORG_END):
        return "skip", "无机构后缀"
    core = _org_core(n)
    if len(core) < 2:
        return "generic", "字号为空"
    # 「香港公司」剥掉后缀剩「香港」，_strip_place 因为"剥完不能只剩一个词"
    # 的保护而不动它，于是「香港」被当成字号。地名本身不是字号。
    if core in PLACE or core in COUNTRY or core in ("香港", "澳门", "台湾"):
        return "generic", "字号即地名"
    if not re.search(r"[\u4e00-\u9fa5]", core):
        return "skip", "字号非汉字"
    # 「谢丽凝色贡公司」这种人名粘公司后缀的，字号里带完整人名 → 可疑，
    # 但仍可能是「王惠娴冻肉商行」这种个体户（真当事人）。交给人工看。
    return "review", "字号=%r" % core


def clean_person(name: str):
    n = (name or "").strip()
    if not (2 <= len(n) <= 4):
        return None
    if re.search(r"[\s|，,。；;：:！!？?、（）()\[\]【】\d]", n):
        return None
    if n in NAME_STOP:
        return None
    # 【姓开头】这一条挡掉「长切猪脚」（菜名）、「纸杀让」、「初中」。
    # 实测 984 处人名里靠它就滤掉了大部分非人名。
    if n[0] not in SURNAMES:
        return None
    return n


def clean_addr(name: str):
    n = (name or "").strip()
    if len(n) < 6 or len(n) > 90:
        return None
    if not re.search(r"[\u4e00-\u9fa5]", n):
        return None
    if not any(h in n for h in ADDR_HINT):
        return None
    if re.fullmatch(r"[\d\s\-./：:年月日]+", n):
        return None
    # 尾部粘着笔录问答标记（「…701房问:我们是民警」）
    n = re.sub(r"[问答][::]?$", "", n).strip()
    return n or None


def clean_email(name: str):
    n = (name or "").strip().rstrip(".")
    return n if re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", n) else None


# ------------------------------------------------------------------ 主流程

def build_candidates(spans, *, min_person_count=1):
    """把模型的 span 列表变成两档候选。

    spans: [{"label": "PERSON"/"COMPANY"/"ADDRESS"/"EMAIL", "text": "..."}]
    返回 {"auto": [...], "review": [...], "dropped": {...}}
    """
    auto = {}
    review = {}
    dropped = {}

    def _drop(kind, reason):
        key = "%s:%s" % (kind, reason)
        dropped[key] = dropped.get(key, 0) + 1

    for sp in spans:
        lb = (sp.get("label") or "").upper()
        raw = (sp.get("text") or "").strip()
        if not raw:
            continue
        if lb == "PERSON":
            v = clean_person(raw)
            if v:
                auto.setdefault(v, {"raw": v, "kind": "person", "count": 0})
                auto[v]["count"] += 1
            else:
                _drop("person", "非人名形状")
        elif lb == "ADDRESS":
            v = clean_addr(raw)
            if v:
                auto.setdefault(v, {"raw": v, "kind": "addr", "count": 0})
                auto[v]["count"] += 1
            else:
                _drop("addr", "无地址特征")
        elif lb == "EMAIL":
            v = clean_email(raw)
            if v:
                # 不收。规则里的 email 正则（`_RULES` id=email，prio 72）比模型
                # 精确得多 —— 实测模型把「吉安」「李双喜」都标成了邮箱。
                # 交给模型是多此一举，还会把普通词涂成【邮箱】。
                _drop("email", "规则已精确覆盖")
            else:
                _drop("email", "非邮箱形状")
        elif lb == "COMPANY":
            verdict, why = classify_org(raw)
            if verdict == "review":
                review.setdefault(raw, {"raw": raw, "kind": "org",
                                        "count": 0, "core": why[3:] if why.startswith("字号=") else ""})
                review[raw]["count"] += 1
            elif verdict == "skip":
                _drop("org", why)
            else:
                _drop("org", verdict)
        else:
            # 数字类（BANK_CARD/GOV_ID/PHONE/DOB/CARD_DETAIL/IP/API_KEY/
            # ORG_ID/IDENTIFIER/BANK_ACCOUNT）全部丢弃：
            # 它们在模型这里 563 处全是噪音，而规则的正则判断是精确的。
            _drop("numeric", lb)

    auto = [v for v in auto.values() if v["count"] >= min_person_count]
    review = sorted(review.values(), key=lambda x: -x["count"])
    return {"auto": auto, "review": review, "dropped": dropped}


def run_model(md_path, *, model_dir=None, threads=8, chunk_chars=4000, log=print):
    """对一份 md 跑模型，返回 span 列表（全文偏移）。

    【为什么要分块】运行时内部按 384 词窗口切分，但直接喂 110 万字
    会在 Python 侧堆出巨大的中间列表。按页注释切成 ~4000 字一段，
    和规则引擎的粒度一致，也方便显示进度。
    """
    from detars_pii import Detector
    model_dir = model_dir or MODEL_DIR
    real_model_dir = ascii_safe_path(model_dir, is_dir=True)
    text = io.open(md_path, encoding="utf-8", errors="replace").read()
    t0 = time.time()
    det = Detector.from_pretrained(real_model_dir, threads=threads)
    log("模型加载 %.1fs" % (time.time() - t0))

    parts = re.split(r"(<!-- page \d+ of \d+ -->)", text)
    chunks, buf = [], ""
    for p in parts:
        buf += p
        if len(buf) >= chunk_chars:
            chunks.append(buf)
            buf = ""
    if buf:
        chunks.append(buf)

    spans, base, t0 = [], 0, time.time()
    for i, c in enumerate(chunks, 1):
        for d in det.detect(c):
            s, e = base + d["start"], base + d["end"]
            spans.append({"label": d.get("category") or d.get("label") or "?",
                          "text": text[s:e], "start": s, "end": e,
                          "score": d.get("score")})
        base += len(c)
        if i % 40 == 0 or i == len(chunks):
            el = time.time() - t0
            log("  %d/%d 段  %.0fs  %d 处  %.0f 字/秒"
                % (i, len(chunks), el, len(spans), base / max(el, 1e-9)))
    return spans


def save(spans, out_json, *, md_path=None):
    cand = build_candidates(spans)
    cand["meta"] = {"md": md_path, "spans": len(spans),
                    "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "model": "DeTars-PII-v1"}
    with io.open(out_json, "w", encoding="utf-8") as f:
        json.dump(cand, f, ensure_ascii=False, indent=1)
    return cand


def load(path):
    if not os.path.exists(path):
        return None
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def candidate_path(md_path):
    """候选文件放在 md 旁边，名字带 .detars 后缀。

    为什么不放全局缓存目录：一份卷宗一个候选集，跟源文件绑在一起才不会
    张冠李戴（同一目录下常有七八份不同案子的 md）。
    """
    base, _ = os.path.splitext(md_path)
    return base + ".detars.json"


def load_for(md_path):
    """按 md 路径找候选文件。找不到返回 None（调用方据此决定用不用）。"""
    return load(candidate_path(md_path))


def auto_only(cand):
    """从候选里取出可以直接自动脱的部分（人名 + 地址）。"""
    if not cand:
        return []
    return [c for c in cand.get("auto") or []
            if c.get("kind") in ("person", "addr") and c.get("raw")]


# ------------------------------------------------------------------ 环境

#: 模型运行时专用的独立虚拟环境。GUI 跑在 `env/`（MinerU 的主环境），
#: 那里面**没有** detars_pii，也不该往里装 —— MinerU 4.x 自己要用
#: onnxruntime（WindowsML/DirectML），两边对 provider 的要求不一样，混装迟早打架。
#: 所以模型永远通过 subprocess 调用这个环境的解释器。
#:
#: 【2026-12 便携化】不写死 O:/mineru，从本文件位置推导（同 mineru_core）。
_ROOT = os.environ.get("MINERU_ROOT") or os.path.dirname(os.path.abspath(__file__))
PII_ENV = os.environ.get("DETARS_PII_ENV") or os.path.join(_ROOT, "pii-env")
MODEL_DIR = os.path.join(_ROOT, "models", "detars-pii")


def _is_ascii(p):
    return all(ord(ch) < 128 for ch in p)


def ascii_safe_path(p, *, is_dir=False):
    """把含非 ASCII 字符的路径换成纯 ASCII 路径（Windows）。

    【为什么需要】本项目装在中文目录（如 `D:\\工具\\卷鉴`）时，
    模型里的 SentencePiece C++ 层打不开 `spm.identity.model`：
        RuntimeError: NOT_FOUND: "...\\spm.identity.model": No such file or directory
    同一文件复制到 ASCII 路径即可加载。这是 sentencepiece 的 C++ 文件打开
    不做宽字符转换所致，不是模型损坏。

    三种策略顺序：
      1. 本来全 ASCII → 原样返回
      2. 试 8.3 短路径（GetShortPathNameW）——很多卷已禁用 8dot3，可能没效果
      3. 复制到 %LOCALAPPDATA%\\mineru-detars-model（纯 ASCII 路径）后用副本

    非 Windows、或全部失败 → 原样返回（调用方会看到原始错误）。
    """
    if not p or (os.name != "nt") or _is_ascii(p):
        return p
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024)
        if n and buf.value and _is_ascii(buf.value):
            return buf.value
    except Exception:
        pass
    # 8.3 短路径拿不到（卷禁用了 8dot3）→ 复制一份模型到纯 ASCII 目录
    try:
        import shutil
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or ""
        if not base:
            return p
        dst = os.path.join(base, "mineru-detars-model")
        src = p
        if is_dir or os.path.isdir(src):
            if os.path.isdir(dst):
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
            return dst
        # 单文件：只复制那一个
        os.makedirs(dst, exist_ok=True)
        d = os.path.join(dst, os.path.basename(src))
        if not os.path.isfile(d) or os.path.getsize(d) != os.path.getsize(src):
            shutil.copy2(src, d)
        return d
    except Exception:
        return p


def path_has_non_ascii(p):
    return bool(p) and any(ord(ch) >= 128 for ch in p)

#: 可以按顺序尝试的解释器路径。
#: venv 布局用 Scripts/python.exe；便携版（离线包）解释器就在 pii-env/ 根下。
_PY_CANDIDATES = (
    os.path.join(PII_ENV, "Scripts", "python.exe"),
    os.path.join(PII_ENV, "python.exe"),
    os.path.join(PII_ENV, "bin", "python"),
)


def find_python():
    """找 pii-env 的解释器。找不到返回 None。

    【为什么要探测而不是写死】老张可能把整个目录挪到别的盘（他之前就把
    MinerU 从 C 盘搬到 O 盘）。写死路径的话，一搬就只剩一句
    ModuleNotFoundError，看不出是"环境没了"还是"代码坏了"。
    """
    for p in _PY_CANDIDATES:
        if os.path.isfile(p):
            return p
    # 兜底：环境变量可以指到别处
    env_py = os.environ.get("DETARS_PYTHON")
    if env_py and os.path.isfile(env_py):
        return env_py
    return None


def env_status():
    """给界面用的一句话状态：能不能跑模型、缺什么。"""
    py = find_python()
    if not py:
        return False, ("没找到模型运行环境（%s）。模型辅助需要单独的 "
                       "pii-env，规则脱敏不受影响" % PII_ENV)
    cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "detars_cli.py")
    if not os.path.isfile(cli):
        return False, "缺少 detars_cli.py，模型辅助不可用"
    model = MODEL_DIR
    # 全量检查（10 个文件），不再只看 encoder.onnx.data —— 下载半途失败时
    # 大文件已在，单看 marker 会误判“就绪”，模型加载照样炸（v0.1 M1）。
    try:
        from detars_pii import _FILES
        miss = [f for f in _FILES if not os.path.isfile(os.path.join(model, f))]
        if miss:
            return False, "模型权重不完整（缺 %d/%d：%s），请重新下载" % (
                len(miss), len(_FILES), ", ".join(miss[:3]))
    except Exception:
        if not os.path.isfile(os.path.join(model, "encoder.onnx.data")):
            return False, "模型权重不完整（%s），请重新下载" % model
    return True, "就绪"


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python detars_bridge.py <md路径> [输出json]")
        raise SystemExit(1)
    md = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(md)[0] + ".detars.json"
    sp = run_model(md)
    c = save(sp, out, md_path=md)
    print("\nauto %d | review %d | dropped %s"
          % (len(c["auto"]), len(c["review"]), c["dropped"]))
    print("-> %s" % out)
