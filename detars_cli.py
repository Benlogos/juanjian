# -*- coding: utf-8 -*-
"""DeTars-PII 的独立命令行入口 —— 必须用 `pii-env` 的解释器跑。

【为什么是独立进程，而不是 GUI 里直接 import】
`detars_pii` 和它依赖的 onnxruntime / sentencepiece 只装在 pii-env 里，
而 GUI 跑在 `env/`。往主环境装一遍会拖进几百 MB，
且和 MinerU 的 onnxruntime（WindowsML/DirectML）版本打架（MinerU 4.x 也吃 ORT，
两边对 provider 的要求不一样）。

独立进程还有三个白送的好处：
  1. 进度能显示 —— stdout 一行一个 JSON，GUI 读一行画一格
  2. 能终止 —— terminate() 就停，模型内存立刻还给系统
  3. 能续跑 —— 段落切分是确定的，跑了一半停掉可以接着跑

【输出协议】stdout 每行一个 JSON，GUI 逐行解析：
  {"t":"p",    "done":40,"total":320,"pct":12.5,"chars":160000,...}
  {"t":"log",  "msg":"..."}
  {"t":"ok",   "out":"...","auto":180,"review":43,"spans":2366}
  {"t":"err",  "msg":"..."}

【续跑怎么保证不错】
Chunk 切分只依赖 (文本内容, chunk_chars)，同一份 md 每次切出来完全一样。
所以按"已处理段数"断点续跑是安全的 —— 不需要重算字符偏移，
只要把落盘的 spans 加上新算的 spans 拼起来。`.part.jsonl` 每段落盘并 flush，
进程被 kill 最多丢当前这一段。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

#: 模型目录：便携化，不写死 O:/mineru（可由 --model 覆盖）
_MODEL_DIR = os.path.join(
    os.environ.get("MINERU_ROOT") or HERE, "models", "detars-pii")

# 【强制 UTF-8，否则中文全成乱码】
# Windows 上 stdout 被重定向到管道时，Python 用 locale 编码（简中系统是
# cp936/GBK）写，而 GUI 那边按 UTF-8 读 —— 于是「第 12 段」变成一串问号
# 和方块。这里显式把三个流都改成 UTF-8，两边约定一致。
# errors="replace" 是给库的杂音兜底：万一某处吐了非 UTF-8 字节，
# 宁可显示一个 � 也别让整个进度流断掉。
for _stream in (sys.stdout, sys.stderr, sys.stdin):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def emit(obj):
    """一行一个 JSON，flush 后立刻可见。GUI 端用 readline 阻塞读。"""
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def split_chunks(text, chunk_chars):
    """切块。拼回去必须等于原文，且切法只依赖 (text, chunk_chars)。

    【两种切法，原因】MinerU 输出的 md 带 `<!-- page N of M -->` 页注释，
    按页切最自然，段边界和页边界对齐，人看着也顺。但不是所有 md 都有 ——
    手工整理的、别的解析器出来的、或者剪藏来的都没有。这类文件如果还按
    「页注释」切，就整篇变成 1 段：进度条只剩 0% 和 100% 两个状态（等于
    没有进度），终止也只在整个文件跑完之后才落一次断点（等于不能终止）。
    实测 2.3 万字的串标案卷宗就是这样，白白等了两分钟没有任何反馈。

    所以没有页注释时退化成按字符数硬切，在换行处断开（别把一行劈两半，
    模型读起来也顺一点）。
    """
    parts = re.split(r"(<!-- page \d+ of \d+ -->)", text)
    if len(parts) <= 1:
        # 没有页注释：定长切，尽量落在行尾
        chunks, i, n = [], 0, len(text)
        while i < n:
            j = min(i + chunk_chars, n)
            if j < n:
                # 在 [i+chunk/2, j] 里找最后一个换行，找不到就硬切
                k = text.rfind("\n", i + chunk_chars // 2, j)
                if k > i:
                    j = k + 1
            chunks.append(text[i:j])
            i = j
        return chunks or [text]

    chunks, buf = [], ""
    for p in parts:
        buf += p
        if len(buf) >= chunk_chars:
            chunks.append(buf)
            buf = ""
    if buf:
        chunks.append(buf)
    return chunks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md")
    ap.add_argument("--out", default=None, help="候选 json 输出路径")
    ap.add_argument("--model", default=_MODEL_DIR)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--chunk", type=int, default=4000)
    ap.add_argument("--resume", action="store_true",
                    help="从上次中断的段落接着跑")
    args = ap.parse_args()

    md = args.md
    out = args.out or os.path.splitext(md)[0] + ".detars.json"
    part = out + ".part.jsonl"
    prog = out + ".progress"

    if not os.path.isfile(md):
        emit({"t": "err", "msg": "找不到文件：%s" % md})
        return 2

    text = io.open(md, encoding="utf-8", errors="replace").read()
    chunks = split_chunks(text, args.chunk)
    total = len(chunks)
    total_chars = len(text)

    # ---- 续跑：读已完成的段与 spans
    done_from = 0
    spans = []
    if args.resume and os.path.isfile(prog):
        try:
            done_from = int(io.open(prog, encoding="utf-8").read().strip() or "0")
        except Exception:
            done_from = 0
        if done_from > total:
            done_from = 0
    if args.resume and done_from and os.path.isfile(part):
        for line in io.open(part, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                spans.append(json.loads(line))
            except Exception:
                pass         # 被 kill 时最后一行可能是半截，跳过
    if not args.resume:
        for p in (part, prog):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        done_from = 0
        spans = []

    emit({"t": "log", "msg": "文件 %s，共 %s 字，切 %d 段"
          % (os.path.basename(md), "{:,}".format(total_chars), total)})
    if done_from:
        emit({"t": "log", "msg": "续跑：前 %d 段已完成，接着往下跑" % done_from})

    try:
        from detars_pii import Detector
    except Exception as exc:
        emit({"t": "err",
              "msg": "加载 detars_pii 失败（是不是用了错误的解释器？需要 pii-env）：%r"
                     % (exc,)})
        return 3

    t0 = time.time()
    # 中文路径下 sentencepiece 的 C++ 层打不开 spm.identity.model：
    # 先试 8.3 短路径，再不行把模型复制到纯 ASCII 目录（%LOCALAPPDATA%）
    try:
        import detars_bridge as _B
        _model_path = _B.ascii_safe_path(args.model, is_dir=True)
        if _model_path != args.model:
            emit({"t": "log", "msg": "模型目录含非 ASCII 字符，改用 ASCII 副本：%s" % _model_path})
    except Exception:
        _model_path = args.model
    det = Detector.from_pretrained(_model_path, threads=args.threads)
    load_s = time.time() - t0
    emit({"t": "log", "msg": "模型加载 %.1fs" % load_s})

    # 续跑时把已完成段的字符数补回来，好算 ETA
    base_chars = sum(len(c) for c in chunks[:done_from])

    pf = io.open(part, "a", encoding="utf-8") if (args.resume and done_from) \
        else io.open(part, "w", encoding="utf-8")

    t0 = time.time()
    base = base_chars
    try:
        for i in range(done_from, total):
            c = chunks[i]
            for d in det.detect(c):
                s, e = base + d["start"], base + d["end"]
                sp = {"label": d.get("category") or d.get("label") or "?",
                      "text": text[s:e], "start": s, "end": e,
                      "score": d.get("score"), "seg": i}
                spans.append(sp)
                pf.write(json.dumps(sp, ensure_ascii=False) + "\n")
            pf.flush()
            base += len(c)
            # 每段都记进度：被 kill 时最多丢当前一段
            io.open(prog, "w", encoding="utf-8").write(str(i + 1))
            el = time.time() - t0
            speed = (base - base_chars) / max(el, 1e-9)
            left = (total_chars - base) / max(speed, 1e-9)
            emit({"t": "p", "done": i + 1, "total": total,
                  "pct": round(100.0 * (i + 1) / total, 1),
                  "chars": base, "chars_total": total_chars,
                  "elapsed": round(el, 1), "eta": round(left, 1),
                  "speed": round(speed), "spans": len(spans)})
    except KeyboardInterrupt:
        emit({"t": "err", "msg": "已中断"})
        return 130
    finally:
        pf.close()

    # ---- 落盘候选
    import detars_bridge as B
    cand = B.build_candidates(spans)
    cand["meta"] = {"md": md, "spans": len(spans),
                    "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "model": "DeTars-PII-v1",
                    "elapsed_s": round(time.time() - t0, 1)}
    with io.open(out, "w", encoding="utf-8") as f:
        json.dump(cand, f, ensure_ascii=False, indent=1)

    # 成功了就清掉中间件，别在 output 目录里留一地碎文件
    for p in (part, prog):
        try:
            os.remove(p)
        except OSError:
            pass

    emit({"t": "ok", "out": out,
          "auto": len(cand.get("auto") or []),
          "review": len(cand.get("review") or []),
          "spans": len(spans)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
