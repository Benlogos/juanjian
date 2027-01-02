# -*- coding: utf-8 -*-
"""脱敏「输出层」（工程债 P2 ② 第七刀，自 desensitize_core 拆出）。

`run_file(src_md, opts, outdir)`：读入 md → `desensitize` → 写「脱敏稿 + 说明（+ 映射表）」；
`_write_group_atomic` 成组原子提交；`_same_text_file` 幂等重跑判定。

单向依赖：stdlib `os` + `fsutil` + `desens_rules.output_tag` +
`desens_report`（`build_map` / `build_report` / `scope_gaps`）+ `desens_replace.desensitize`；
不 import `desensitize_core`。core 顶部显式重导出本模块 3 个名字（同一对象）。
"""

import os

import fsutil

from desens_rules import output_tag

from desens_report import build_map, build_report, scope_gaps

from desens_replace import desensitize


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
    except Exception:  # 兜底：保存/写入失败不阻断主流程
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
