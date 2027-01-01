# -*- coding: utf-8 -*-
"""脱敏输出层：代号括号/类别短名、阻断与范围口径、脱敏说明/标注说明/映射表生成。

从 ``desensitize_core.py`` 拆出（P2 ② 大文件拆模块）。**单向依赖**：本模块只吃
``Result`` 的属性，不 import ``desensitize_core``；``desensitize_core`` 在顶部
import 并显式重导出，``core.build_report / core.build_map / core.scope_gaps /
core.report_blockers / core.has_report_blockers / core.blocker_text`` 等公开
（与半公开）名字保持可用，既有调用方无需改动。

搬出的常量 / 函数 / 类逐字未改（含注释与文案）；
``tests/test_build_report_characterization.py`` 锁说明全文，
``tests/test_desens_report_module.py`` 锁模块边界与重导出契约。
"""
import datetime

# 类别 → 对照表里的名字（更短，表格里好看）
_KIND_CN_ROW = {"person": "人员", "org": "单位", "addr": "地址",
                "custom": "词条", "judicial": "裁判机构", "gov": "机关"}

# 代号字体：中文方括号，醒目、不破坏 Markdown 表格、AI 也读得懂
# （不用 ███ 色块：中文等宽不定，会撑破表格对齐）
OPEN, CLOSE = "【", "】"

# ------------------------------------------------------------------ 输出

def _code_table(entities):
    """代号对照的数据源。

    用户点名指定过替换词的实体不进这张表：它们没有代号（alias 为空），
    硬列出来会印成「| 词条 | 【】 | — |」这种残缺行。它们出现在
    「逐页明细」和正文里，那里写的是用户自己填的那个词。
    """
    rows = []
    for e in entities:
        if getattr(e, "fixed", "") or not e.alias:
            continue
        kind = _KIND_CN_ROW.get(e.kind, "其他")
        rows.append((kind, e.alias, e.role or "—"))
    return rows


_BLOCKER_LABELS = (
    ("scope", "范围未覆盖", "项"),
    ("kept", "点名保留", "项"),
    ("suspects", "疑似未脱敏", "项"),
    ("leaks", "原值仍可检出", "项"),
    ("residual_hard", "启用规则残留", "处"),
    ("unchecked", "未执行自检", "项"),
)


def scope_gaps(res):
    """当前模式/档位/开关没有覆盖到的敏感范围 → 一句句人话（空列表 = 全范围）。

    自检的「通过」只证明**本次跑到的规则**没有漏换；它不证明稿子全脱干净了。
    「仅标注 / 仅主体 / 轻度 / 自定义清单 / 关掉若干规则」这几种跑法，本来
    就有一部分敏感类型压根没处理——这类稿件仍含原文，不能拿去对外。
    返回非空时，说明与导出闸门都必须按「仅限当前范围」口径处理。
    """
    gaps = []
    mode = getattr(res, "mode", "redact") or "redact"
    level = getattr(res, "level", "soft") or "soft"
    if mode == "mark":
        gaps.append("仅标注模式（原文一个字未改，只做加粗标注）")
    elif mode == "entity":
        gaps.append("仅主体模式（号码/证件/银行卡/车牌等规则未处理）")
    elif mode == "manual":
        gaps.append("自定义清单模式（只替换手工点名的条目）")
    else:
        if level == "hard":
            gaps.append("轻度档（车牌、案号等软规则未处理）")
        disabled = list(getattr(res, "disabled", None) or [])
        if disabled:
            gaps.append("手动关闭了 %d 条规则" % len(disabled))
    return gaps


def scope_text(res) -> str:
    """范围缺口拼成一句话（界面/说明共用）。"""
    return "；".join(scope_gaps(res))


def report_blockers(res):
    """说明/导出前的阻断项统计。

    只要任一项非零，脱敏说明就可能含原文、或稿件「没脱干净」，不能再用
    「本次自检通过、可与脱敏稿一起对外提供」的口径（导出闸门、说明、
    界面摘要共用这一份口径）。

    `scope` 单列「范围未覆盖」：自检本身可能通过（跑到的规则没漏换），
    但当前档位/模式压根没处理某些敏感类型。典型是仅标注 / 仅主体 /
    轻度 / 自定义清单——这类稿件仍含原文，必须阻断正式导出。
    """
    blockers = {
        "kept": len(getattr(res, "kept", None) or []),
        "suspects": len(getattr(res, "suspects", None) or []),
        "leaks": len(getattr(res, "leaks", None) or []),
        "residual_hard": len(getattr(res, "residual_hard", None) or []),
        "unchecked": 0 if getattr(res, "checked", False) else 1,
    }
    # 标注模式不做残留自检（checked 由 verify_residual 置 True、不做泄漏比对），
    # 它的「未脱干净」由 scope 表达；suspects 在这里是「疑似未标注」，同样阻断。
    if getattr(res, "mode", "redact") == "mark":
        blockers["leaks"] = 0
        blockers["residual_hard"] = 0
        blockers["kept"] = 0
        blockers["unchecked"] = 0
    gaps = scope_gaps(res)
    if gaps:
        blockers["scope"] = len(gaps)
    return blockers


def has_report_blockers(res) -> bool:
    return any(v > 0 for v in report_blockers(res).values())


def blocker_text(blockers) -> str:
    """把阻断项拼成一句人话（界面、说明、清单共用）。"""
    parts = []
    for key, label, unit in _BLOCKER_LABELS:
        n = int((blockers or {}).get(key, 0) or 0)
        if n > 0:
            parts.append(f"{label} {n} {unit}")
    return "、".join(parts)


class _ReportBuilder:
    """脱敏说明构建器：持行列表 L 与章节序号，按节追加（每个方法对应说明的一节）。"""

    def __init__(self, res, mark_mode: bool, manual_mode: bool, core_blocked: bool,
                 gaps, core_blockers) -> None:
        self.res = res
        self.mark_mode = mark_mode
        self.manual_mode = manual_mode
        self.core_blocked = core_blocked
        self.gaps = gaps
        self.core_blockers = core_blockers
        self.L = []
        self._n = 0

    def sec(self, title: str) -> None:
        # 章节号自动累加：标注模式和脱敏模式的章节不是同一套（标注没有
        # 残留自检、没有代号对照），写死「一、二、三」迟早对不上 ——
        # 事实上旧版正文里"看第五节「疑似未标注」"已经指错了，实际是第四节。
        self._n += 1
        idx = self._n
        cn = "一二三四五六七八九十"
        head = cn[idx - 1] if idx <= len(cn) else str(idx)
        self.L.append("## " + head + "、" + title)

    def add_header(self) -> None:
        L = self.L
        res = self.res
        L.append("# 标注说明" if self.mark_mode else "# 脱敏说明")
        L.append("")
        # 文件名本身就是最大的泄露点：案卷起名习惯是「张三与李四XX纠纷」，
        # 直接把 .md 的名字写进说明，等于把当事人又抄了一遍。
        # 这里用脱敏后的文件名（实体已被替换成代号）。
        L.append(f"- 源文件：`{getattr(res, 'safe_source', '') or '-'}`")
        L.append(f"- 生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M}")
        L.append("")
        self._add_banner()
        if not self.mark_mode:
            # 定调说明。抄 TW-PII-Scrubber 的写法，因为它把话说到了点子上：
            # 遮罩 ≠ 匿名化。不写这段，用户会以为"跑过脱敏就能随便发"。
            L.append("### 性质说明")
            L.append("")
            L.append("本工具做的是**遮罩 / 假名化**，不是不可逆的匿名化。"
                     "替换后仍保留角色关系、时间、金额等结构信息，"
                     "在与外部资料勾稽时理论上仍可能被重新识别。"
                     "**是否可对外提供，请自行判断**；涉及公开或提交给第三方时，"
                     "建议再加一道人工复核。")
            L.append("")

    def _add_banner(self) -> None:
        L = self.L
        if self.mark_mode:
            L.append("> ⚠️ **本文件是「仅标注」模式的说明。标注稿本身与原文完全一致，"
                     "只是把涉敏处加粗，切勿外发。**")
            L.append("> 这份说明只记「标了几处、都是什么类型」，不含原文，可以自己留存。")
            L.append("")
            return
        if self.core_blocked:
            L.append("> ⚠️ **本次说明不可随脱敏稿对外提供**（未通过自检）："
                     + blocker_text(self.core_blockers) + "。")
            L.append("> 下面标了「含原文」的小节里列有未脱敏内容；"
                     "请先在面板/复核台逐项处理，或按“未通过自检导出”流程单独确认。")
            L.append("> 需要回溯原文请查看单独的映射表（切勿外发）。")
        elif self.gaps:
            # 自检本身通过（跑到的规则没漏换），但本轮压根没覆盖全部敏感类型：
            # 仅主体/轻度/自定义/仅标注都属于这一类，稿件里仍留着原文。
            L.append("> ⚠️ **本次自检通过（仅限当前范围），但稿件仍含未处理内容，"
                     "不可直接对外提供。**")
            L.append("> 范围说明：" + "；".join(self.gaps) + "。"
                     "自检只核对「本次跑到的规则有没有漏换」，"
                     "不改变「这些类型没处理」的事实。")
            L.append("> 如需对外提供，请改用「标准」或「最严」档、并保持规则全部开启"
                     "后重新脱敏（以新生成、文件名不带“自定义/轻度/仅主体/标注”的那份为准）。")
            L.append("> 需要回溯原文请查看单独的映射表（切勿外发）。")
        else:
            L.append("> 本次自检通过（无点名保留、无疑似项、无泄漏、无启用规则残留），"
                     "本文件**不含被替换掉的原文**，可与脱敏稿一起对外提供。")
            L.append("> 需要回溯原文请查看单独的映射表（切勿外发）。")
        L.append("")

    def add_stats(self) -> None:
        L = self.L
        res = self.res
        self.sec("统计")
        L.append("")
        if self.manual_mode:
            # 「自定义」模式的统计必须配一句话解释，否则读者看到「合计 3 处」
            # 会以为工具漏了，实际是这一档**本来**就只动点名的那些。
            L.append("> ℹ️ 本稿是**自定义模式**：只按手工清单里点名的条目替换，"
                     "没有点名的人名、单位、号码**一律保持原样**。"
                     "上面的处数少，是这个模式的预期结果，不是漏脱。")
            L.append("")
        L.append("| 类型 | 处数 |")
        L.append("|------|------|")
        total = 0
        for k, v in sorted(res.stats.items(), key=lambda x: -x[1]):
            L.append(f"| {k} | {v} |")
            total += v
        L.append(f"| **合计** | **{total}** |")
        L.append("")

    def add_self_check(self) -> None:
        if self.mark_mode:
            self.sec("标注方式")
            self.L.append("")
            self.L.append("- 每一处涉敏片段用 `**加粗**` 标出，**原文一个字都没改**。")
            self.L.append("- 正文开头有一段提示块，说明这是标注稿、切勿外发。")
            self.L.append("- 核验重点：有没有**该标却没标**的地方（漏标比错标危险得多）。"
                          "那部分看文末「疑似未标注」一节。")
            self.L.append("")
        else:
            self._add_residual_check()
        self.L.append("")

    def _add_residual_check(self) -> None:
        # 残留自检。这一段是整份说明里唯一"验过"而不是"声称"的部分。
        # 只报类型和数量，**绝不列原值**——列出来这份文件就不能外发了，
        # 等于用泄漏证明没有泄漏。
        L = self.L
        res = self.res
        self.sec("残留自检")
        L.append("")
        if not getattr(res, "checked", False):
            L.append("> 未执行自检。")
        elif not res.leaks and not res.residual_hard:
            L.append(f"- ✅ **通过**：{len({(t, r) for t, r in res.originals})} "
                     f"项已替换的原值，在脱敏稿中均已检不出。")
            if res.residual_off:
                kinds = {}
                for typ, _v in res.residual_off:
                    kinds[typ] = kinds.get(typ, 0) + 1
                detail = "、".join(f"{k} {v} 处" for k, v in
                                  sorted(kinds.items(), key=lambda x: -x[1]))
                L.append(f"- 另有 {len(res.residual_off)} 处属于**当前档位/开关"
                         f"不处理**的类型（{detail}）：这些原值**仍留在稿中**。")
        else:
            if res.leaks:
                kinds = {}
                for typ, _raw in res.leaks:
                    kinds[typ] = kinds.get(typ, 0) + 1
                detail = "、".join(f"{k} {v} 项" for k, v in
                                  sorted(kinds.items(), key=lambda x: -x[1]))
                L.append(f"- ⚠️ **{len(res.leaks)} 项原值仍可检出**（{detail}），"
                         f"泄漏率 {res.leak_rate * 100:.2f}%")
            if res.residual_hard:
                kinds = {}
                for typ, _v in res.residual_hard:
                    kinds[typ] = kinds.get(typ, 0) + 1
                detail = "、".join(f"{k} {v} 处" for k, v in
                                  sorted(kinds.items(), key=lambda x: -x[1]))
                L.append(f"- ⚠️ **启用的规则仍有 {len(res.residual_hard)} 处没换掉**"
                         f"（{detail}）：规则是开着的、也匹配到了，却没替换成功，"
                         f"这是缺陷，请务必人工核对。")
            L.append("")
            L.append("> 具体是哪些值，请回面板用「预览改动」逐条核对——"
                     "本文件不列原文，列了就不能外发了。")

    def add_kept(self) -> None:
        # 点名保留：必须单列一节。不写的话，读者在脱敏稿里看到某家单位的全名
        # 还是明文，只会判断成"这里漏脱了"——而实际上那是用户当场做的决定。
        # 这一节会列原文（密级与正文相同），所以标题与前言都必须标「含原文、不可外发」。
        if not getattr(self.res, "kept", None):
            return
        L = self.L
        self.sec("点名保留（按你的要求未脱敏；含原文，仅限本机）")
        L.append("")
        L.append("> ⚠️ 下列条目是**你点名保留**的，脱敏稿正文里也仍是明文。"
                 "本清单**含原文，不可随脱敏稿外发**，仅限本机核对。")
        L.append("")
        for k in self.res.kept:
            L.append(f"- {k}")
        L.append("")

    def add_code_table(self) -> None:
        # 标注模式没有代号（什么都没替换），这一节直接省掉，
        # 否则会出现一张"代号"列全是原文、读起来毫无意义的表。
        if self.mark_mode:
            return
        L = self.L
        self.sec("代号对照")
        L.append("")
        L.append("| 类别 | 代号 | 原角色 |")
        L.append("|------|------|--------|")
        for kind, alias, role in _code_table(self.res.entities):
            L.append(f"| {kind} | {OPEN}{alias}{CLOSE} | {role} |")
        L.append("")
        # 用户自己填了替换词（或选了隐去）的条目没有代号，进不了上面这张表。
        # 不解释一句，用户数一下正文里的替换处会发现"对不上"，
        # 以为有遗漏。
        _fixed_n = sum(1 for e in self.res.entities if getattr(e, "fixed", ""))
        if _fixed_n:
            L.append(f"> 另有 **{_fixed_n}** 条是你指定了替换文本或选了隐去的"
                     "（没有代号）。它们按你写的字直接写进正文，"
                     "在下面「逐页明细」里能看到替换成了什么。")
            L.append("")

    def add_page_details(self) -> None:
        # 按页汇总（不含原文）
        L = self.L
        self.sec("逐页明细")
        L.append("")
        by_page = {}
        for h in self.res.hits:
            by_page.setdefault(h["page"], {}).setdefault(h["type"], []).append(h["code"])
        for page in sorted(by_page):
            L.append(f"### 第 {page} 页")
            L.append("")
            for typ, codes in sorted(by_page[page].items(), key=lambda x: -len(x[1])):
                uniq = sorted(set(codes))
                if self.mark_mode:
                    # 标注模式下 code 存的是原文本身。这里不能列出来——
                    # 这份说明是要和标注稿分开流转的，列了就等于把原文抄一遍。
                    L.append(f"- {typ} **{len(codes)}** 处")
                else:
                    shown = "、".join(uniq[:6]) + ("…" if len(uniq) > 6 else "")
                    L.append(f"- {typ} **{len(codes)}** 处（{shown}）")
            L.append("")

    def add_suspects(self) -> None:
        res = self.res
        if not res.suspects:
            return
        L = self.L
        if self.mark_mode:
            self.sec("疑似未标注（含原文，仅限本机；重点看这里）")
            L.append("")
            L.append("> 这几处规则没认出来，所以**没有加粗**。"
                     "漏标比错标危险，请逐条确认。")
        else:
            self.sec("疑似未脱敏（含原文，仅限本机；建议人工确认）")
            L.append("")
            L.append("> 这些是规则覆盖不到的，**没有自动替换**。请确认是否要脱。"
                     "本清单**含原文，不可随脱敏稿外发**。")
        L.append("")
        L.append("| 内容 | 次数 | 原因 |")
        L.append("|------|------|------|")
        for s in res.suspects:
            L.append(f"| `{s['text']}` | {s['count']} | {s['why']} |")
        L.append("")


def build_report(res, map_rows=None):
    """生成脱敏说明。

    默认口径是不含被替换掉的原文；但「点名保留」与「疑似未脱敏」两节按设计
    会逐条列原文，所以**只有 report_blockers(res) 全为 0 时，说明才可随脱敏稿
    一起外发**。命中任一项时，顶部与对应小节都会明确标注不可外发。

    标注模式下是「标注说明」：整份文件本来就和原文一致（只是加了粗），
    所以口径完全不同，单开一段处理，不能套用"不含原文"的承诺。
    """
    mark_mode = getattr(res, "mode", "redact") == "mark"
    manual_mode = getattr(res, "mode", "redact") == "manual"
    blockers = report_blockers(res)
    # 阻断分两类：
    #   core_blocked  脱敏稿本身没脱干净 / 说明含原文（泄漏、漏换、保留、疑似）
    #   gaps          本轮压根没覆盖某些敏感类型（仅主体/轻度/自定义/关规则）
    # 只有两类都不成立，说明才允许写「本次自检通过…可与脱敏稿一起对外提供」。
    core_blockers = {k: v for k, v in blockers.items() if k != "scope"}
    core_blocked = any(v > 0 for v in core_blockers.values())
    gaps = scope_gaps(res)
    builder = _ReportBuilder(res, mark_mode=mark_mode, manual_mode=manual_mode,
                             core_blocked=core_blocked, gaps=gaps, core_blockers=core_blockers)
    builder.add_header()
    builder.add_stats()
    builder.add_self_check()
    builder.add_kept()
    builder.add_code_table()
    builder.add_page_details()
    builder.add_suspects()
    return "\n".join(builder.L)


def build_map(res):
    """映射表：含原文，**绝不外发**"""
    L = []
    L.append("# 脱敏映射表（含原文，切勿外发）")
    L.append("")
    L.append("> ⚠️ **本文件包含未脱敏的原文标识，一旦泄露等同于未脱敏。**")
    L.append("> 仅用于自己回溯核对，用完建议删除或加密保存。")
    L.append("")
    L.append(f"- 源文件：`{res.source or '-'}`")
    L.append(f"- 生成时间：{datetime.datetime.now():%Y-%m-%d %H:%M}")
    L.append("")
    L.append("| 代号 | 原文 | 类别 | 首次出现页 |")
    L.append("|------|------|------|-----------|")
    for e in res.entities:
        kind = _KIND_CN_ROW.get(e.kind, "其他")
        L.append(f"| {OPEN}{e.alias}{CLOSE} | {e.raw} | {kind} | {e.page or '-'} |")
    L.append("")
    return "\n".join(L)
