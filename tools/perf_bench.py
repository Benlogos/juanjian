# -*- coding: utf-8 -*-
"""性能基准（P4）：启动 / 解析·OCR / 速查建索引与检索 / 脱敏吞吐 / 内存峰值。

用法（仓库根）::

    python tools/perf_bench.py                       # 全量基准（默认 full 规模）
    python tools/perf_bench.py --quick               # 小规模冒烟（秒级）
    python tools/perf_bench.py --json                # 机器可读 JSON
    python tools/perf_bench.py --save perf.json      # 另存基线 JSON
    python tools/perf_bench.py --compare baseline.json   # 与旧基线逐项对比
    python tools/perf_bench.py --only startup,desens     # 只跑指定项
    python tools/perf_bench.py --samples DIR         # 解析项改用真实多页 PDF 样本目录
    python tools/perf_bench.py --start-engine        # 解析项：引擎未运行时可自动启动

口径：
- 全部用**运行时生成的合成卷宗**（固定随机种子，不落真实数据、不含真实 PII），
  同一机器同一命令可复跑对比；
- ``startup`` 用独立子进程测冷启动：``ui_qt.main_window`` 导入 / QApplication 创建 /
  主窗构建 / 首帧（离屏平台 ``offscreen``，临时 ``MINERU_HOME``，不碰真实 home）；
- ``parse`` 优先用 ``--samples`` 目录的多页 PDF；否则生成合成 PDF（Helvetica 文本页）。
  MinerU 引擎未运行且未加 ``--start-engine`` 时该项输出 ``skipped``（不自动拉起引擎）；
- ``quickfind`` 测合成 Markdown 卷宗建库（FTS5）耗时与命中检索延迟；
- ``desens`` 测 ``desensitize`` 吞吐（字符/秒，含实体/命中计数）与 ``run_file`` 落盘耗时；
- ``memory`` 在独立子进程里量基线 RSS / 峰值 RSS（有 psutil 时含 Windows peak_wset）/
  tracemalloc 峰值；无 psutil 时只报 tracemalloc。
- 结果只用于对比趋势（同一环境同口径），不是硬性性能门槛。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)  # 直接 `python tools/perf_bench.py` 时也能 import 根模块
CHILD_MARK = "PERF_JSON:"

#: 规模参数（quick 用于冒烟/单测；full 用于基线记录）
SCALES = {
    "quick": {
        "startup_runs": 1,
        "docs": 3, "pages": 4, "paras_per_page": 3,
        "queries_repeat": 1,
        "desens_pages": 4, "desens_paras": 3, "desens_repeat": 1,
        "parse_pages": 2,
        "memory_docs": 2, "memory_pages": 3, "memory_paras": 3,
    },
    "full": {
        "startup_runs": 3,
        "docs": 24, "pages": 10, "paras_per_page": 5,
        "queries_repeat": 3,
        "desens_pages": 40, "desens_paras": 10, "desens_repeat": 3,
        "parse_pages": 3,
        "memory_docs": 32, "memory_pages": 12, "memory_paras": 5,
    },
}

# ---- 合成数据素材（全部虚构；PII 在运行时拼装，源码里不出现可命中的完整号码） ----

_SURNAMES = "张李王赵陈刘杨黄周吴徐孙马朱胡郭何高林罗"
_ORG_CITIES = ("北京", "上海", "广州", "深圳", "杭州", "南京", "成都", "武汉")
_ORG_NUMS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
_ADMIN = ("北京市海淀区", "上海市浦东新区", "广州市天河区", "深圳市南山区")
_CLAUSES = (
    "双方于{date}签订书面协议，约定由{a}向{b}提供相关服务，{b}按约支付费用。",
    "经审理查明，{a}与{b}就上述事项多次沟通，并形成书面记录在卷佐证。",
    "庭审中，{a}提交了转账凭证、往来函件及情况说明等证据材料。",
    "{org}出具说明称，涉案款项已按财务流程入账，具体金额以对账单为准。",
    "证人{c}到庭陈述，称其对{a}与{b}之间的交易细节知之甚少。",
    "本院对上述证据的真实性、合法性、关联性予以确认，并在卷予以佐证。",
    "上述事实有当事人陈述、书证及电子数据等证据证实，足以认定。",
)


def _pii_id(n: int) -> str:
    """生成校验位正确的 18 位合成身份证号（运行时拼装，固定可复现）。"""
    body = "110101" + "19900101" + "%03d" % (n % 1000)
    weight = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check = "10X98765432"
    total = sum(int(body[i]) * weight[i] for i in range(17))
    return body + check[total % 11]


def _pii_phone(n: int) -> str:
    return "139" + "%08d" % (n % 100000000)


def _pii_email(n: int) -> str:
    return "party%d" % n + "@" + "example.com"


def _pii_case(n: int) -> str:
    return "（%d）示例刑初%d%s" % (2024, n, chr(0x53F7))


def _pii_card(n: int) -> str:
    return "6222" + "%012d" % (n % 1000000000000)


def _pii_uscc(n: int) -> str:
    """生成校验位正确的 18 位合成统一社会信用代码（GB 32100）。"""
    charset = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    weight = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
    body = "91" + "110101" + "MA" + "%07d" % (n % 10000000)
    total = sum(charset.index(body[i]) * weight[i] for i in range(17))
    return body + charset[(31 - total % 31) % 31]


def _synth_name(idx: int) -> str:
    return _SURNAMES[idx % len(_SURNAMES)] + "某某"


def _synth_org(idx: int) -> str:
    return _ORG_CITIES[idx % len(_ORG_CITIES)] + "示例" + _ORG_NUMS[idx % len(_ORG_NUMS)] + "科技有限公司"


def _synth_addr(idx: int) -> str:
    return _ADMIN[idx % len(_ADMIN)] + "示例路%d号" % (idx + 1)


def make_case_markdown(rng: random.Random, *, pages: int, paras_per_page: int = 4,
                       doc_index: int = 0) -> str:
    """生成一份带页标记的合成卷宗 Markdown（供解析/速查/脱敏基准复用）。"""
    base = doc_index * 17 + 1
    names = [_synth_name(base + i) for i in range(4)]
    orgs = [_synth_org(base + i) for i in range(3)]
    a, b, c, d = names
    org1, org2 = orgs[0], orgs[1]
    addr = _synth_addr(base)
    pieces = []
    for page in range(1, pages + 1):
        pieces.append("<!-- page %d of %d -->" % (page, pages))
        if page == 1:
            pieces.append("# 示例卷宗%d（民事判决书）" % (doc_index + 1))
            pieces.append("")
            pieces.append("原告：%s，男，1980年1月1日出生，公民身份号码 %s，住%s，联系电话 %s。"
                          % (a, _pii_id(base), addr, _pii_phone(base)))
            pieces.append("被告：%s，住所地%s，统一社会信用代码 %s，法定代表人：%s。"
                          % (org1, _synth_addr(base + 1), _pii_uscc(base), b))
            pieces.append("委托诉讼代理人：%s，%s律师。案号：%s，联系邮箱 %s。"
                          % (c, org2, _pii_case(base), _pii_email(base)))
            pieces.append("被告向原告账户（开户行：示例银行，账号：%s）转账人民币%d元。"
                          % (_pii_card(base), 1000 + base * 37))
            pieces.append("")
            pieces.append("| 序号 | 姓名 | 身份证号 | 联系电话 |")
            pieces.append("| --- | --- | --- | --- |")
            pieces.append("| 1 | %s | %s | %s |" % (a, _pii_id(base + 1), _pii_phone(base + 1)))
            pieces.append("| 2 | %s | %s | %s |" % (b, _pii_id(base + 2), _pii_phone(base + 2)))
            pieces.append("")
        else:
            pieces.append("## 第%d页 事实与理由" % page)
            pieces.append("")
        for k in range(paras_per_page):
            clause = _CLAUSES[(base + page * 3 + k) % len(_CLAUSES)]
            text = clause.format(
                a=names[(page + k) % 4], b=names[(page + k + 1) % 4],
                c=c, org=orgs[(page + k) % 3],
                date="%d年%d月%d日" % (2021 + k % 3, 1 + (page + k) % 12, 1 + (k * 3) % 28))
            pieces.append(text)
            if k == 0:
                pieces.append("以上事实与%s、%s及%s的陈述相互印证，本院予以确认。"
                              % (a, d, org1))
            pieces.append("")
    return "\n".join(pieces).rstrip() + "\n"


def build_minimal_pdf(pages_text) -> bytes:
    """零依赖生成最小可读 PDF（Helvetica 文本页，供合成解析样本兜底）。"""
    n_pages = len(pages_text)
    font_id = 3
    page_ids = [4 + 2 * i for i in range(n_pages)]
    content_ids = [5 + 2 * i for i in range(n_pages)]
    objs = {}
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join("%d 0 R" % pid for pid in page_ids)
    objs[2] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, n_pages)).encode()
    objs[font_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    for i, text in enumerate(pages_text):
        parts = ["BT", "/F1 12 Tf", "72 760 Td", "16 TL"]
        for line in (text.splitlines() or [""]):
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            parts.append("(%s) Tj T*" % esc)
        parts.append("ET")
        stream = "\n".join(parts).encode("latin-1", "replace")
        objs[content_ids[i]] = (b"<< /Length %d >>\nstream\n" % len(stream)
                                + stream + b"\nendstream")
        objs[page_ids[i]] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
            % (font_id, content_ids[i])).encode()
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in sorted(objs):
        offsets[num] = len(out)
        out += ("%d 0 obj\n" % num).encode() + objs[num] + b"\nendobj\n"
    xref_pos = len(out)
    max_num = max(objs) + 1
    out += ("xref\n0 %d\n" % max_num).encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, max_num):
        out += ("%010d 00000 n \n" % offsets.get(num, 0)).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (max_num, xref_pos)).encode()
    return bytes(out)


# ------------------------------------------------------------------ 统计助手

def summarize_ms(samples) -> dict:
    """毫秒样本 → count/min/median/p95/mean。空样本返回 count=0。"""
    vals = [float(s) for s in samples]
    if not vals:
        return {"count": 0, "min_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "mean_ms": 0.0}
    ordered = sorted(vals)
    idx = max(0, min(len(ordered) - 1, int(math.ceil(0.95 * len(ordered))) - 1))
    return {
        "count": len(vals),
        "min_ms": round(ordered[0], 3),
        "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[idx], 3),
        "mean_ms": round(sum(vals) / len(vals), 3),
    }


def _round(value, digits=1):
    return round(float(value), digits)


def _rss_mb():
    """当前进程 RSS（MB）；没有 psutil 时返回 None（工具不强制依赖第三方）。"""
    try:
        import psutil
    except ImportError:
        return None
    try:
        return _round(psutil.Process().memory_info().rss / (1024 * 1024), 1)
    except (OSError, psutil.Error):
        return None


def _peak_rss_mb():
    """进程峰值 RSS（MB，Windows 取 peak_wset；没有 psutil 返回 None）。"""
    try:
        import psutil
    except ImportError:
        return None
    try:
        info = psutil.Process().memory_info()
    except (OSError, psutil.Error):
        return None
    for attr in ("peak_wset", "rss"):
        value = getattr(info, attr, None)
        if value:
            return _round(value / (1024 * 1024), 1)
    return None


# ------------------------------------------------------------------ 启动

def _startup_child():
    """子进程入口：冷导入 + 离屏建主窗，输出一行 ``PERF_JSON:{...}``。"""
    import json as _json
    import os as _os
    import shutil as _shutil
    import sys as _sys
    import tempfile as _tf
    import time as _t

    root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    if root not in _sys.path:
        _sys.path.insert(0, root)
    out = {"ok": False}
    tmp = _tf.mkdtemp(prefix="jj_perf_startup_")
    try:
        _os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _os.environ["MINERU_HOME"] = _os.path.join(tmp, "home")
        _os.makedirs(_os.environ["MINERU_HOME"], exist_ok=True)
        t0 = _t.perf_counter()
        import ui_qt.main_window as mw  # noqa: F401
        t1 = _t.perf_counter()
        out["import_ms"] = round((t1 - t0) * 1000, 1)
        from ui_qt import app as qt_app
        from PySide6 import QtCore
        t2 = _t.perf_counter()
        app = qt_app.create_application([_sys.argv[0]], enable_exception_hook=False)
        t3 = _t.perf_counter()
        out["app_create_ms"] = round((t3 - t2) * 1000, 1)
        t4 = _t.perf_counter()
        win = mw.MainWindow(auto_engine_probe=False, persist_state=False,
                            manual_rules_path=_os.path.join(tmp, "user_keep.txt"))
        t5 = _t.perf_counter()
        out["window_build_ms"] = round((t5 - t4) * 1000, 1)
        t6 = _t.perf_counter()
        win.show()
        app.processEvents()
        t7 = _t.perf_counter()
        out["first_show_ms"] = round((t7 - t6) * 1000, 1)
        out["total_ms"] = round((t7 - t0) * 1000, 1)
        out["ok"] = True
        win.shutdown_now()
        win.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(win, QtCore.QEvent.DeferredDelete)
        app.processEvents()
    except (ImportError, OSError, RuntimeError, ValueError, AttributeError) as exc:
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
    finally:
        _shutil.rmtree(tmp, ignore_errors=True)
    _sys.stdout.write(CHILD_MARK + _json.dumps(out, ensure_ascii=False) + "\n")
    _sys.stdout.flush()


def _run_child(func_name: str, timeout: float = 300.0) -> dict:
    """在独立子进程里跑 perf_bench 里的某个入口函数并解析 PERF_JSON 行。"""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONIOENCODING"] = "utf-8"
    code = "from tools import perf_bench as pb; pb.%s()" % func_name
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
    for line in reversed((proc.stdout or "").splitlines()):
        if line.startswith(CHILD_MARK):
            try:
                return json.loads(line[len(CHILD_MARK):])
            except ValueError as exc:
                return {"ok": False, "error": "子进程 JSON 解析失败: %s" % exc}
    tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [""]
    return {"ok": False, "error": "子进程无结果（rc=%s）%s" % (proc.returncode, tail[0])}


def bench_startup(scale: dict) -> dict:
    runs = max(1, int(scale.get("startup_runs", 1)))
    bare = []
    for _ in range(runs):
        t0 = time.perf_counter()
        try:
            subprocess.run([sys.executable, "-c", "pass"], cwd=ROOT,
                           capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass
        bare.append((time.perf_counter() - t0) * 1000)
    samples = []
    last_err = ""
    for _ in range(runs):
        child = _run_child("_startup_child", timeout=180)
        if not child.get("ok"):
            last_err = str(child.get("error") or "未知错误")
            continue
        samples.append(child)
    if not samples:
        return {"skipped": True, "reason": "启动子进程失败：" + last_err}
    result = {
        "skipped": False, "runs": len(samples),
        "bare_process_ms": _round(statistics.median(bare)),
    }
    for key in ("import_ms", "app_create_ms", "window_build_ms", "first_show_ms", "total_ms"):
        vals = [s.get(key, 0.0) for s in samples]
        result[key] = _round(statistics.median(vals))
    return result


# ------------------------------------------------------------------ 解析 / OCR

def bench_parse(scale: dict, *, samples_dir: str = "", start_engine: bool = False,
                timeout: float = 300.0) -> dict:
    import mineru_core  # 延迟导入：普通基准不启动引擎依赖
    if not mineru_core.mineru_ready():
        return {"skipped": True, "reason": "MinerU 运行时不可用"}
    state = mineru_core.state(detail=False)
    if not state.get("running"):
        if not start_engine:
            return {"skipped": True, "reason": "MinerU 引擎未运行（加 --start-engine 可自动启动）"}
        mineru_core.start(log=lambda *a, **k: None)
        if not mineru_core.state(detail=False).get("running"):
            return {"skipped": True, "reason": "MinerU 引擎启动失败"}

    tmp = tempfile.mkdtemp(prefix="jj_perf_parse_")
    try:
        files = []
        expected_pages = None
        if samples_dir:
            if not os.path.isdir(samples_dir):
                return {"skipped": True, "reason": "样本目录不存在：" + samples_dir}
            files = [os.path.join(samples_dir, name)
                     for name in sorted(os.listdir(samples_dir))
                     if name.lower().endswith(".pdf")][:3]
            if not files:
                return {"skipped": True, "reason": "样本目录没有 PDF：" + samples_dir}
        else:
            n_pages = int(scale.get("parse_pages", 3))
            pages = []
            for p in range(1, n_pages + 1):
                lines = ["Synthetic case review sample - page %d of %d" % (p, n_pages)]
                lines += ["Paragraph %d: the parties submitted written evidence and accounts." % k
                          for k in range(1, 9)]
                pages.append("\n".join(lines))
            pdf_path = os.path.join(tmp, "synthetic_sample.pdf")
            with open(pdf_path, "wb") as fh:
                fh.write(build_minimal_pdf(pages))
            files = [pdf_path]
            expected_pages = n_pages

        cold_ms = []
        ok_docs = 0
        out_chars = 0
        note = ""
        for idx, src in enumerate(files):
            out_md = os.path.join(tmp, "out_%d.md" % idx)
            t0 = time.perf_counter()
            ok, msg = mineru_core.parse_file(
                src, out_md=out_md, tier="basic", log=lambda *a, **k: None,
                wait=timeout, force=True)
            cold_ms.append((time.perf_counter() - t0) * 1000)
            if ok:
                ok_docs += 1
                if os.path.isfile(out_md):
                    with open(out_md, encoding="utf-8", errors="replace") as fh:
                        out_chars += len(fh.read())
            elif not note:
                note = str(msg)
        result = {
            "skipped": False, "source": "samples" if samples_dir else "synthetic",
            "docs": len(files), "ok_docs": ok_docs,
            "total_ms": _round(sum(cold_ms)),
            "ms_per_doc": _round(sum(cold_ms) / len(cold_ms)),
            "output_chars": out_chars,
        }
        if expected_pages:
            result["pages"] = expected_pages
            result["ms_per_page"] = _round(sum(cold_ms) / expected_pages)
            # 缓存命中重解析：不给 force，验证二次解析走缓存的开销
            t0 = time.perf_counter()
            ok2, _ = mineru_core.parse_file(
                files[0], out_md=os.path.join(tmp, "out_0.md"), tier="basic",
                log=lambda *a, **k: None, wait=timeout, force=False)
            result["warm_ms"] = _round((time.perf_counter() - t0) * 1000)
            result["warm_ok"] = bool(ok2)
        if note:
            result["note"] = note
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 速查：建索引 + 检索

def bench_quickfind(scale: dict) -> dict:
    import quickfind as qf
    tmp = tempfile.mkdtemp(prefix="jj_perf_qf_")
    try:
        db_path = os.path.join(tmp, "index.db")
        n_docs = int(scale.get("docs", 4))
        pages = int(scale.get("pages", 4))
        paras = int(scale.get("paras_per_page", 3))
        rng = random.Random(20270102)
        docs = []
        for i in range(n_docs):
            md = make_case_markdown(rng, pages=pages, paras_per_page=paras, doc_index=i)
            docs.append(md)
        total_chars = sum(len(t) for t in docs)

        t_index = time.perf_counter()
        index_ms = []
        chunks = 0
        for i, md in enumerate(docs):
            t0 = time.perf_counter()
            out = qf.index_document(
                db_path, md_text=md, doc_id="perf%03d" % i,
                rel_path="perf_%03d.pdf" % i,
                title="示例卷宗%d" % (i + 1))
            index_ms.append((time.perf_counter() - t0) * 1000)
            chunks += int(out.get("chunks", 0))
        total_index_ms = (time.perf_counter() - t_index) * 1000
        info = qf.index_info(db_path)
        index_result = {
            "docs": n_docs, "chars": total_chars, "chunks": chunks,
            "db_bytes": info.get("db_bytes", 0),
            "total_ms": _round(total_index_ms),
            "ms_per_doc": _round(total_index_ms / max(1, n_docs)),
            "chars_per_s": _round(total_chars / max(total_index_ms / 1000.0, 1e-6)),
            "db_bytes_per_char": round(info.get("db_bytes", 0) / max(1, total_chars), 3),
        }

        queries = [
            "支付款项", "书面协议", "证据材料", "科技有限公司",
            "示例卷宗1", "张某某 转账凭证", "原告 被告", "合同",
            "情况说明", "涉案款项", "本院认为", "联系邮箱",
        ]
        repeat = max(1, int(scale.get("queries_repeat", 1)))
        con = qf.open_index(db_path)
        try:
            qf.search(con, queries[0])  # 预热（建连接函数/缓存）
            samples = []
            total_hits = 0
            calls = 0
            for _ in range(repeat):
                for q in queries:
                    t0 = time.perf_counter()
                    res = qf.search(con, q)
                    samples.append((time.perf_counter() - t0) * 1000)
                    total_hits += len(res.hits)
                    calls += 1
        finally:
            con.close()
        stats = summarize_ms(samples)
        total_search_ms = sum(samples)
        search_result = {
            "queries": len(queries), "calls": calls, "repeat": repeat,
            "avg_hits": round(total_hits / max(1, calls), 2),
            "qps": _round(calls / max(total_search_ms / 1000.0, 1e-6)),
        }
        search_result.update(stats)
        return {"index": index_result, "search": search_result}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 脱敏吞吐

def bench_desens(scale: dict) -> dict:
    import desensitize_core as core
    tmp = tempfile.mkdtemp(prefix="jj_perf_desens_")
    try:
        pages = int(scale.get("desens_pages", 6))
        paras = int(scale.get("desens_paras", 4))
        repeat = max(1, int(scale.get("desens_repeat", 1)))
        rng = random.Random(20270103)
        docs = [make_case_markdown(rng, pages=pages, paras_per_page=paras, doc_index=i)
                for i in range(2)]
        core.desensitize(docs[0][:2000], {})  # 预热正则缓存
        samples = []
        chars = 0
        entities = 0
        hits = 0
        leaks = 0
        for _ in range(repeat):
            for md in docs:
                t0 = time.perf_counter()
                res = core.desensitize(md, {})
                samples.append((time.perf_counter() - t0) * 1000)
                chars += len(md)
                entities = len(res.entities)
                hits = len(res.hits)
                leaks = len(getattr(res, "leaks", []) or [])
        stats = summarize_ms(samples)
        total_ms = sum(samples)
        out = {
            "docs": len(docs), "calls": len(samples), "chars": chars,
            "chars_per_doc": int(chars / max(1, len(samples))),
            "entities_per_doc": entities, "hits_per_doc": hits, "leaks_per_doc": leaks,
            "total_ms": _round(total_ms),
            "chars_per_s": _round(chars / max(total_ms / 1000.0, 1e-6)),
        }
        out.update(stats)

        src = os.path.join(tmp, "sample.md")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(docs[0])
        outdir = os.path.join(tmp, "out")
        os.makedirs(outdir, exist_ok=True)
        t0 = time.perf_counter()
        run_out = core.run_file(src, {}, outdir=outdir)
        out["run_file_ms"] = _round((time.perf_counter() - t0) * 1000)
        out["run_file_outputs"] = sum(1 for k in ("main", "note", "map") if run_out.get(k))
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 内存峰值

def _memory_child():
    """子进程入口：跑一轮综合负载并统计内存峰值，输出 PERF_JSON 行。"""
    import json as _json
    import os as _os
    import shutil as _shutil
    import sys as _sys
    import tempfile as _tf
    import time as _t

    root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    if root not in _sys.path:
        _sys.path.insert(0, root)
    out = {"ok": False}
    tmp = _tf.mkdtemp(prefix="jj_perf_mem_")
    try:
        _os.environ["MINERU_HOME"] = _os.path.join(tmp, "home")
        _os.makedirs(_os.environ["MINERU_HOME"], exist_ok=True)
        import psutil
        proc = psutil.Process()
    except ImportError:
        psutil = None
        proc = None
    try:
        import quickfind as qf
        import desensitize_core as core
        from tools import perf_bench as pb

        def _rss():
            if proc is None:
                return None
            try:
                return round(proc.memory_info().rss / (1024 * 1024), 1)
            except (OSError, psutil.Error):
                return None

        def _peak():
            if proc is None:
                return None
            try:
                info = proc.memory_info()
            except (OSError, psutil.Error):
                return None
            for attr in ("peak_wset", "rss"):
                value = getattr(info, attr, None)
                if value:
                    return round(value / (1024 * 1024), 1)
            return None

        tracemalloc.start()
        out["rss_baseline_mb"] = _rss()
        rng = random.Random(20270104)
        env_docs = int(_os.environ.get("JJ_PERF_MEM_DOCS", "6") or 6)
        env_pages = int(_os.environ.get("JJ_PERF_MEM_PAGES", "6") or 6)
        env_paras = int(_os.environ.get("JJ_PERF_MEM_PARAS", "4") or 4)
        n_docs, pages, paras = env_docs, env_pages, env_paras

        phases = {}
        tracemalloc.reset_peak()
        t0 = _t.perf_counter()
        docs = [pb.make_case_markdown(rng, pages=pages, paras_per_page=paras, doc_index=i)
                for i in range(n_docs)]
        phases["generate_peak_mb"] = round(tracemalloc.get_traced_memory()[1] / (1024 * 1024), 2)
        phases["generate_ms"] = round((_t.perf_counter() - t0) * 1000, 1)

        tracemalloc.reset_peak()
        db_path = _os.path.join(tmp, "index.db")
        t0 = _t.perf_counter()
        for i, md in enumerate(docs):
            qf.index_document(db_path, md_text=md, doc_id="mem%03d" % i,
                              rel_path="mem_%03d.pdf" % i)
        con = qf.open_index(db_path)
        try:
            for q in ("支付款项", "书面协议", "科技有限公司", "原告 被告"):
                qf.search(con, q)
        finally:
            con.close()
        phases["index_peak_mb"] = round(tracemalloc.get_traced_memory()[1] / (1024 * 1024), 2)
        phases["index_ms"] = round((_t.perf_counter() - t0) * 1000, 1)

        tracemalloc.reset_peak()
        t0 = _t.perf_counter()
        for md in docs:
            core.desensitize(md, {})
        phases["desens_peak_mb"] = round(tracemalloc.get_traced_memory()[1] / (1024 * 1024), 2)
        phases["desens_ms"] = round((_t.perf_counter() - t0) * 1000, 1)

        _, peak = tracemalloc.get_traced_memory()
        out["tracemalloc_peak_mb"] = round(peak / (1024 * 1024), 2)
        out["tracemalloc_current_mb"] = round(tracemalloc.get_traced_memory()[0] / (1024 * 1024), 2)
        out["rss_peak_mb"] = _peak()
        out["rss_end_mb"] = _rss()
        out["phases"] = phases
        out["docs"] = n_docs
        out["chars"] = sum(len(t) for t in docs)
        out["ok"] = True
        tracemalloc.stop()
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
        out["error"] = "%s: %s" % (type(exc).__name__, exc)
    finally:
        _shutil.rmtree(tmp, ignore_errors=True)
    _sys.stdout.write(CHILD_MARK + _json.dumps(out, ensure_ascii=False) + "\n")
    _sys.stdout.flush()


def bench_memory(scale: dict) -> dict:
    env_old = {}
    overrides = {
        "JJ_PERF_MEM_DOCS": str(int(scale.get("memory_docs", 4))),
        "JJ_PERF_MEM_PAGES": str(int(scale.get("memory_pages", 4))),
        "JJ_PERF_MEM_PARAS": str(int(scale.get("memory_paras", 4))),
    }
    for key, value in overrides.items():
        env_old[key] = os.environ.get(key)
        os.environ[key] = value
    try:
        child = _run_child("_memory_child", timeout=300)
    finally:
        for key, old in env_old.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
    if not child.get("ok"):
        return {"skipped": True, "reason": "内存子进程失败：" + str(child.get("error") or "未知错误")}
    return child


# ------------------------------------------------------------------ 元数据 / 报告

def _git_commit() -> str:
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def collect_meta(scale_name: str) -> dict:
    try:
        import version as _version
        app_version = str(getattr(_version, "__version__", ""))
    except ImportError:
        app_version = ""
    return {
        "tool": "perf_bench",
        "app_version": app_version,
        "git_commit": _git_commit(),
        "scale": scale_name,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count() or 0,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


RUNNERS = {
    "startup": lambda scale, opts: bench_startup(scale),
    "parse": lambda scale, opts: bench_parse(
        scale, samples_dir=opts.get("samples", ""),
        start_engine=bool(opts.get("start_engine")),
        timeout=float(opts.get("parse_timeout", 300.0))),
    "quickfind": lambda scale, opts: bench_quickfind(scale),
    "desens": lambda scale, opts: bench_desens(scale),
    "memory": lambda scale, opts: bench_memory(scale),
}
RUN_ORDER = ("startup", "parse", "quickfind", "desens", "memory")


def run_all(scale_name: str = "full", *, only=None, samples: str = "",
            start_engine: bool = False, parse_timeout: float = 300.0) -> dict:
    """按顺序跑基准并返回报告字典。"""
    if scale_name not in SCALES:
        raise ValueError("未知规模：%s（可选 %s）" % (scale_name, "/".join(SCALES)))
    scale = SCALES[scale_name]
    selected = list(RUN_ORDER)
    if only:
        wanted = [x.strip() for x in only if x.strip()]
        unknown = [x for x in wanted if x not in RUNNERS]
        if unknown:
            raise ValueError("未知基准项：%s（可选 %s）" % (",".join(unknown), "/".join(RUN_ORDER)))
        selected = [x for x in RUN_ORDER if x in wanted]
    opts = {"samples": samples, "start_engine": start_engine, "parse_timeout": parse_timeout}
    t0 = time.perf_counter()
    results = {}
    for name in selected:
        results[name] = RUNNERS[name](scale, opts)
    return {
        "meta": collect_meta(scale_name),
        "results": results,
        "total_ms": _round((time.perf_counter() - t0) * 1000),
    }


def _fmt_ms(value) -> str:
    if value is None:
        return "-"
    return "%.0f ms" % float(value) if float(value) >= 10 else "%.2f ms" % float(value)


def format_text(report: dict) -> str:
    meta = report.get("meta", {})
    res = report.get("results", {})
    lines = ["== 卷见性能基准（perf_bench）=="]
    lines.append("版本 %s | 提交 %s | 规模 %s | Python %s | CPU %d 核" % (
        meta.get("app_version", "?"), meta.get("git_commit", "?") or "?",
        meta.get("scale", "?"), meta.get("python", "?"), int(meta.get("cpu_count", 0))))
    lines.append("平台 %s | 用时 %s" % (meta.get("platform", "?"), _fmt_ms(report.get("total_ms"))))
    if "startup" in res:
        s = res["startup"]
        if s.get("skipped"):
            lines.append("[启动] 跳过：%s" % s.get("reason", ""))
        else:
            lines.append(
                "[启动] 裸进程 %s | import %s | QApplication %s | 主窗构建 %s | 首帧 %s | 合计 %s（%d 次中位）"
                % (_fmt_ms(s.get("bare_process_ms")), _fmt_ms(s.get("import_ms")),
                   _fmt_ms(s.get("app_create_ms")), _fmt_ms(s.get("window_build_ms")),
                   _fmt_ms(s.get("first_show_ms")), _fmt_ms(s.get("total_ms")), s.get("runs", 0)))
    if "parse" in res:
        p = res["parse"]
        if p.get("skipped"):
            lines.append("[解析/OCR] 跳过：%s" % p.get("reason", ""))
        else:
            head = "[解析/OCR] 来源 %s | %d 份（成功 %d）| 合计 %s | 均 %s" % (
                p.get("source", "?"), p.get("docs", 0), p.get("ok_docs", 0),
                _fmt_ms(p.get("total_ms")), _fmt_ms(p.get("ms_per_doc")))
            if p.get("pages"):
                head += " | %d 页 | %s/页" % (p["pages"], _fmt_ms(p.get("ms_per_page")))
            if p.get("warm_ms") is not None:
                head += " | 缓存重解析 %s" % _fmt_ms(p.get("warm_ms"))
            head += " | 输出 %d 字符" % int(p.get("output_chars", 0))
            lines.append(head)
            if p.get("note"):
                lines.append("        说明：%s" % p["note"])
    if "quickfind" in res:
        q = res["quickfind"]
        idx = q.get("index", {})
        sea = q.get("search", {})
        lines.append(
            "[速查·建库] %d 卷 / %d 字符 → %d 块 | 库 %.1f KB | 总 %s | 均 %s | %s 字符/s"
            % (idx.get("docs", 0), idx.get("chars", 0), idx.get("chunks", 0),
               idx.get("db_bytes", 0) / 1024.0, _fmt_ms(idx.get("total_ms")),
               _fmt_ms(idx.get("ms_per_doc")), idx.get("chars_per_s", 0)))
        lines.append(
            "[速查·检索] %d 次调用（%d 查询 × %d）| 中位 %s | p95 %s | 平均 %s | %.0f 次/s | 均命中 %.1f"
            % (sea.get("calls", 0), sea.get("queries", 0), sea.get("repeat", 1),
               _fmt_ms(sea.get("median_ms")), _fmt_ms(sea.get("p95_ms")),
               _fmt_ms(sea.get("mean_ms")), sea.get("qps", 0), sea.get("avg_hits", 0)))
    if "desens" in res:
        d = res["desens"]
        lines.append(
            "[脱敏] %d 篇 × %d 轮 = %d 次 | 篇均 %d 字符 | 中位 %s | 平均 %s | %s 字符/s"
            % (d.get("docs", 0), max(1, d.get("calls", 0) // max(1, d.get("docs", 1))),
               d.get("calls", 0), d.get("chars_per_doc", 0),
               _fmt_ms(d.get("median_ms")), _fmt_ms(d.get("mean_ms")), d.get("chars_per_s", 0)))
        lines.append(
            "        实体 %d / 命中 %d / 残留 %d（每篇）| run_file 落盘 %s（%d 个产物）"
            % (d.get("entities_per_doc", 0), d.get("hits_per_doc", 0),
               d.get("leaks_per_doc", 0), _fmt_ms(d.get("run_file_ms")),
               d.get("run_file_outputs", 0)))
    if "memory" in res:
        m = res["memory"]
        if m.get("skipped"):
            lines.append("[内存] 跳过：%s" % m.get("reason", ""))
        else:
            lines.append(
                "[内存] 基线 RSS %s MB | 峰值 RSS %s MB | 末态 RSS %s MB | tracemalloc 峰值 %s MB（%d 卷 / %d 字符）"
                % (m.get("rss_baseline_mb"), m.get("rss_peak_mb"), m.get("rss_end_mb"),
                   m.get("tracemalloc_peak_mb"), m.get("docs", 0), m.get("chars", 0)))
            ph = m.get("phases", {})
            if ph:
                lines.append(
                    "        分阶段 tracemalloc 峰值：生成 %.2f MB / 建库+检索 %.2f MB / 脱敏 %.2f MB"
                    % (ph.get("generate_peak_mb", 0), ph.get("index_peak_mb", 0),
                       ph.get("desens_peak_mb", 0)))
    return "\n".join(lines)


# ------------------------------------------------------------------ 基线对比

def _numeric_paths(obj, prefix: str = "") -> dict:
    out = {}
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out[prefix] = float(obj)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            if key in ("skipped", "ok", "runs", "docs", "calls", "queries", "repeat", "chars"):
                continue  # 规模/计数不是性能指标
            path = (prefix + "." + key) if prefix else key
            out.update(_numeric_paths(value, path))
    return out


def _lower_is_better(metric: str) -> bool:
    leaf = metric.rsplit(".", 1)[-1]
    return leaf.endswith(("_ms", "_mb", "_bytes", "_bytes_per_char"))


def compare_reports(base: dict, cur: dict) -> list:
    """按数值指标逐项对比（base vs cur），返回按变化幅度降序的明细。"""
    b = _numeric_paths(base.get("results", {}))
    c = _numeric_paths(cur.get("results", {}))
    rows = []
    for key in sorted(set(b) & set(c)):
        old, new = b[key], c[key]
        if old == 0:
            continue
        delta = (new - old) / abs(old) * 100.0
        improved = (new < old) if _lower_is_better(key) else (new > old)
        rows.append({
            "metric": key, "base": old, "cur": new,
            "delta_pct": round(delta, 1), "improved": improved,
        })
    rows.sort(key=lambda r: (-abs(r["delta_pct"]), r["metric"]))
    return rows


def format_compare(rows) -> str:
    if not rows:
        return "（没有可对比的指标）"
    lines = ["指标 | 基线 | 当前 | 变化 | 判定"]
    for r in rows:
        mark = "改善" if r["improved"] else ("变差" if r["delta_pct"] > 0 else "持平")
        lines.append("%s | %.3f | %.3f | %+.1f%% | %s"
                     % (r["metric"], r["base"], r["cur"], r["delta_pct"], mark))
    return "\n".join(lines)


# ------------------------------------------------------------------ CLI

def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="卷见性能基准（启动 / 解析 / 速查 / 脱敏 / 内存）")
    ap.add_argument("--scale", choices=sorted(SCALES), default="full", help="规模（默认 full）")
    ap.add_argument("--quick", action="store_true", help="等于 --scale quick")
    ap.add_argument("--only", default="", help="只跑指定项（逗号分隔：startup,parse,quickfind,desens,memory）")
    ap.add_argument("--samples", default="", help="解析项：真实多页 PDF 样本目录")
    ap.add_argument("--start-engine", action="store_true", help="解析项：引擎未运行时自动启动")
    ap.add_argument("--parse-timeout", type=float, default=300.0, help="单份解析等待秒数")
    ap.add_argument("--json", action="store_true", help="输出 JSON（机器可读）")
    ap.add_argument("--save", default="", help="把报告 JSON 写到指定文件")
    ap.add_argument("--compare", default="", help="与旧基线 JSON 对比并输出变化")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    scale_name = "quick" if args.quick else args.scale
    only = [x for x in args.only.split(",") if x.strip()]
    try:
        report = run_all(scale_name, only=only, samples=args.samples,
                         start_engine=args.start_engine, parse_timeout=args.parse_timeout)
    except ValueError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    if args.save:
        with open(args.save, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(format_text(report) + "\n")
    if args.compare:
        with open(args.compare, encoding="utf-8") as fh:
            base = json.load(fh)
        sys.stdout.write("\n== 与基线对比（%s）==\n" % args.compare)
        sys.stdout.write(format_compare(compare_reports(base, report)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
