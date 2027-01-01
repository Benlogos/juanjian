# -*- coding: utf-8 -*-
"""脱敏「验证 / 自检层」（工程债 P2 ② 第三刀，自 desensitize_core 拆出）。

对外入口：`verify_residual(res, opts)` —— 两层独立验证（原值比对 + 全量重扫分堆），
是整条流水线唯一的「脱没脱干净」验收凭据。`find_suspects` 仍在 core（它依赖抽取层的
共享词表，留待后续）。

连同搬出的共享件（core 顶部显式重导出，同一对象）：
    `_HIDE_FILL` / `_MANUAL_ACTIONS` / `_norm_manual` / `_manual_keep` /
    `_kept_by_user` / `_tolerant_re` / `_NUMISH` / `_still_present`

单向依赖：只 import stdlib（`re` / `functools.lru_cache`）+ `desens_rules.RULES`；
不 import `desensitize_core`。
"""

import re
from functools import lru_cache

from desens_rules import RULES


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
