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

【落盘加密】候选 `.detars.json`、断点 `.progress` 走 DPAPI 透明信封（旧明文可读）；
`.part.jsonl` 每行单独加密（`JJENC1:` 前缀，可继续追加，续跑兼容旧明文行）。

【续跑怎么保证不错】
Chunk 切分只依赖 (文本内容, chunk_chars)，同一份 md 每次切出来完全一样。
所以按"已处理段数"断点续跑是安全的 —— 不需要重算字符偏移，
只要把落盘的 spans 加上新算的 spans 拼起来。`.part.jsonl` 每段落盘并 flush，
进程被 kill 最多丢当前这一段。

【续跑必须先核对断点属于这份稿】（第二轮审查 P2-5）
断点 `.progress` 记的是快照：`{md_sha256, chunk_chars, total, done, part_lines}`，
原子写；`.part.jsonl` 每段落盘并 flush。续跑时逐项核对：稿件哈希 / 分段字数 /
总段数 / part 有效行数与记录的行数 —— 任何一项对不上（「取消 → 改稿 → 再生成」
是常见路径，part 也可能被清理/杀软删掉），就**作废断点、从头重跑并告警**，
绝不拿旧 spans 硬拼（否则改过/丢掉的前半段会被静默漏扫）。旧版纯数字断点
无法核对，同样作废重跑。
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import detars_bridge as _B  # noqa: E402  (纯标准库，尽早引入供 GPU 选路用)
import secure_store  # noqa: E402  (DPAPI 透明加密，纯标准库)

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
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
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
    实测数万字的卷宗就是这样，白白等了两分钟没有任何反馈。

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


def _md_sha256(text):
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_progress(prog, info):
    """原子写断点 JSON（DPAPI 加密可由保护开关控制，旧明文兼容）：被 kill 不会留半截。"""
    _B.write_text_secure(prog, json.dumps(info, ensure_ascii=False))


def _read_progress(prog):
    """读断点；旧版纯数字/半截文件/缺失/解不开都返回 None（按「无有效断点」处理）。"""
    try:
        raw = secure_store.read_text(prog, None)
        if raw is None:
            return None
        data = json.loads(raw)
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return None
    return data if isinstance(data, dict) else None


def _load_resumed(prog, part, *, md_sha, chunk, total, text):
    """核对断点并返回 (done_from, spans, invalid_reason)。

    invalid_reason 非空 = 断点不可信（稿件改过 / 分段变了 / part 丢失或与记录
    不符 / 旧格式），调用方应从头重跑并告警。
    """
    info = _read_progress(prog)
    if info is None:
        return 0, [], "没有可用的断点记录"
    if info.get("md_sha256") != md_sha:
        return 0, [], "稿件内容已改动（与断点时的哈希不一致）"
    try:
        if int(info.get("chunk_chars") or 0) != int(chunk):
            return 0, [], "分段字数不同（%s → %s）" % (info.get("chunk_chars"), chunk)
        if int(info.get("total") or -1) != int(total):
            return 0, [], "段数不同（%s → %s）" % (info.get("total"), total)
        done = int(info.get("done") or 0)
        expect_lines = int(info.get("part_lines") or 0)
    except (TypeError, ValueError):
        return 0, [], "断点记录损坏"
    if done <= 0:
        return 0, [], ""
    if done > total:
        return 0, [], "断点段数超过总段数（%d > %d）" % (done, total)
    if not os.path.isfile(part):
        return 0, [], "中间结果 %s 不在了（断点记着前 %d 段已完成）" % (
            os.path.basename(part), done)
    spans = []
    bad_tail = False
    with io.open(part, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                sp = _B.decode_part_line(line)   # 明文旧行/DPAPI 密文行都认
                if sp is not None:
                    spans.append(sp)
            except Exception:
                bad_tail = True     # 半截行/损坏行/换账户解不开：与断点记录不符
    if bad_tail or len(spans) != expect_lines:
        return 0, [], "断点与中间结果不一致（记录 %d 条，实际可读 %d 条%s）" % (
            expect_lines, len(spans), "，且末尾有半截行" if bad_tail else "")
    for sp in spans:
        try:
            if not (0 <= int(sp.get("start", -1)) <= int(sp.get("end", -1)) <= len(text)):
                return 0, [], "中间结果里有越界 span（稿件长度已变）"
        except (TypeError, ValueError):
            return 0, [], "中间结果里有损坏的 span"
    return done, spans, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md")
    ap.add_argument("--out", default=None, help="候选 json 输出路径")
    ap.add_argument("--model", default=_MODEL_DIR)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--chunk", type=int, default=None,
                    help="每段字数（默认 4000，可用 JUANJIAN_DETARS_CHUNK 覆盖 800–12000）")
    ap.add_argument("--resume", action="store_true",
                    help="从上次中断的段落接着跑")
    ap.add_argument("--device", choices=("auto", "gpu", "cpu"), default="auto",
                    help="推理设备：auto 有 DirectML 就用 GPU，否则 CPU；cpu 强制 CPU")
    args = ap.parse_args()
    if not args.chunk:
        args.chunk = _B.default_chunk_chars()

    md = args.md
    out = args.out or os.path.splitext(md)[0] + ".detars.json"
    part = out + ".part.jsonl"
    prog = out + ".progress"

    if not os.path.isfile(md):
        emit({"t": "err", "msg": "找不到文件：%s" % md})
        return 2

    with io.open(md, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    chunks = split_chunks(text, args.chunk)
    total = len(chunks)
    total_chars = len(text)

    # ---- 续跑：先核对断点属于这份稿（md 哈希 / 分段字数 / 总段数 / part 行数）
    md_sha = _md_sha256(text)
    done_from = 0
    spans = []
    if args.resume:
        done_from, spans, invalid = _load_resumed(
            prog, part, md_sha=md_sha, chunk=args.chunk, total=total, text=text)
        if invalid:
            # 不硬拼旧 spans：改过/丢掉的前半段会被静默漏扫；从头重跑最安全
            emit({"t": "log", "msg": "续跑作废，从头重跑：%s" % invalid})
            done_from, spans = 0, []
    if not args.resume or not done_from:
        # 从头跑：旧的中间结果/断点都是上一轮（可能是改稿前）的，清掉免混淆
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
        emit({"t": "log", "msg": "续跑：前 %d 段已完成（断点核对通过），接着往下跑" % done_from})

    # 用主环境 env 的 Python 跑 GPU 路径时，detars_pii / sentencepiece 在
    # pii-env 的 site-packages 里；追加到 sys.path 末尾（主环境自带的
    # onnxruntime 排在前面，优先用带 DirectML 的那份）。
    try:
        if importlib.util.find_spec("detars_pii") is None:
            _site = _B.pii_site_packages()
            if _site and os.path.isdir(_site) and _site not in sys.path:
                sys.path.append(_site)
    except Exception:  # 兜底：非关键失败忽略
        pass
    _dev_mode = _B.configure_device(
        args.device, log=lambda m: emit({"t": "log", "msg": m}))
    try:
        emit({"t": "log", "msg": _B.describe_provider_plan(_B.provider_plan(args.device))})
    except Exception:  # 兜底：非关键失败忽略
        pass
    try:
        from detars_pii import Detector
    except ImportError as exc:  # 兜底：异常降级，继续后续流程
        emit({"t": "err",
              "msg": "加载 detars_pii 失败（是不是用了错误的解释器？需要 pii-env）：%r"
                     % (exc,)})
        return 3

    t0 = time.time()
    # 中文路径下 sentencepiece 的 C++ 层打不开 spm.identity.model：
    # 先试 8.3 短路径，再不行把模型复制到纯 ASCII 目录（%LOCALAPPDATA%）
    try:
        _model_path = _B.ascii_safe_path(args.model, is_dir=True)
        if _model_path != args.model:
            emit({"t": "log", "msg": "模型目录含非 ASCII 字符，改用 ASCII 副本：%s" % _model_path})
    except Exception:  # 兜底：异常降级，继续后续流程
        _model_path = args.model
    det = Detector.from_pretrained(_model_path, threads=args.threads)
    load_s = time.time() - t0
    emit({"t": "log", "msg": "模型加载 %.1fs" % load_s})
    used_dev = "CPU"
    try:
        _provs = det._engine.session.get_providers()
        if _provs and _provs[0] == "DmlExecutionProvider":
            used_dev = "GPU（DirectML）"
    except Exception:  # 兜底：异常降级，继续后续流程
        if _dev_mode == "gpu":
            used_dev = "GPU（DirectML）"
    emit({"t": "log", "msg": "推理设备：%s" % used_dev})

    # 续跑时把已完成段的字符数补回来，好算 ETA
    base_chars = sum(len(c) for c in chunks[:done_from])

    pf = io.open(part, "a", encoding="utf-8") if (args.resume and done_from) \
        else io.open(part, "w", encoding="utf-8")

    t0 = time.time()
    base = base_chars
    part_lines = len(spans)
    prog_state = {"version": 2, "md_sha256": md_sha, "chunk_chars": int(args.chunk),
                  "total": total, "done": done_from, "part_lines": part_lines}
    _write_progress(prog, prog_state)
    try:
        for i in range(done_from, total):
            c = chunks[i]
            for d in det.detect(c):
                s, e = base + d["start"], base + d["end"]
                sp = {"label": d.get("category") or d.get("label") or "?",
                      "text": text[s:e], "start": s, "end": e,
                      "score": d.get("score"), "seg": i}
                spans.append(sp)
                pf.write(_B.encode_part_line(sp))
                part_lines += 1
            pf.flush()
            base += len(c)
            # 每段都记进度（连同 part 行数）：被 kill 时最多丢当前一段；
            # 下次续跑用 md 哈希 + 行数核对，对不上就整段重来
            prog_state.update({"done": i + 1, "part_lines": part_lines})
            _write_progress(prog, prog_state)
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
    _B.write_text_secure(out, json.dumps(cand, ensure_ascii=False, indent=1))

    # 成功了就清掉中间件，别在 output 目录里留一地碎文件
    for p in (part, prog):
        try:
            os.remove(p)
        except OSError:
            pass

    emit({"t": "ok", "out": out,
          "auto": len(cand.get("auto") or []),
          "review": len(cand.get("review") or []),
          "spans": len(spans), "device": used_dev})
    return 0


if __name__ == "__main__":
    sys.exit(main())
