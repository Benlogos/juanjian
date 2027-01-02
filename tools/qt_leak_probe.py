# -*- coding: utf-8 -*-
"""Qt 测试 widget 泄漏探针（P4 测试时长治理的度量框架）。

背景（详见 ``docs/2027-01-02-ci-test-runtime-optimization.md``）：
- 单进程 ``unittest discover`` 跑全量时，Qt 测试创建的顶层 widget 从不释放，进程内累积到 3 万+；
- ``QApplication.setStyleSheet`` 的成本与存活 widget 数**超线性**相关，实测：
  18 个 widget 0.002s / 1904 个 1.09s / 4433 个 3.66s / 9391 个 6.99s / 31010 个 48.7s（3 次调用合计）；
- 症状：同一文件 ``test_qt_ui.py`` 单跑 1.44s、放进全量序列后 131s（累积效应）。
- 主方案（已落地）是 ``tools/test_runner.py --jobs`` 一文件一进程隔离；本探针是**根因治理**的度量：
  量每个测试模块跑完后净留下的 widget 数，用作收敛基线与可选门禁。

用法（仓库根）::

    python tools/qt_leak_probe.py                  # 全部 tests/test_*.py，按净增 widget 排序
    python tools/qt_leak_probe.py --top 15
    python tools/qt_leak_probe.py --module tests.test_qt_quickfind
    python tools/qt_leak_probe.py --jobs 4 --json out.json
    python tools/qt_leak_probe.py --threshold 2000   # 任一模块净增超阈值 → 退出 1（可选门禁）

退出码：0 正常；1 超阈值；2 参数/环境错误。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = "PROBE_JSON:"


# ------------------------------------------------------------------ 子进程侧
def _inner(module: str, verbose: bool = False) -> int:
    """在独立子进程里跑一个测试模块，报告跑完后的 QApplication widget 计数。

    同时被 ``tools/test_runner.py --jobs`` 复用（``--inner``）：探针与单测同一趟，
    CI 不再单独起探针步。测试结果输出到 stderr，最后一行 stdout 打印 ``PROBE_JSON:``；
    返回 unittest 结果码（全过 0，失败/出错 1）。
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import unittest

    t0 = time.time()
    res = unittest.TextTestRunner(verbosity=2 if verbose else 0, stream=sys.stderr).run(
        unittest.TestLoader().loadTestsFromName(module))
    elapsed = time.time() - t0
    if not res.wasSuccessful():
        sys.stderr.write("\nRan %d tests in %.3fs — failures=%d errors=%d\n"
                         % (res.testsRun, elapsed, len(res.failures), len(res.errors)))
    widgets = 0
    windows = 0
    # 只有该测试模块真的加载过 QtWidgets 才去取计数：非 Qt 模块省掉一次 PySide6 导入
    if "PySide6.QtWidgets" in sys.modules:
        try:
            from PySide6 import QtWidgets
            app = QtWidgets.QApplication.instance()
            if app is not None:
                widgets = len(app.allWidgets())
                windows = sum(1 for w in app.allWidgets() if w.isWindow())
        except (ImportError, AttributeError):  # 兜底：非关键失败忽略
            pass
    sys.stderr.flush()
    print(MARK + json.dumps({
        "module": module,
        "tests": res.testsRun,
        "failed": len(res.failures) + len(res.errors),
        "sec": round(elapsed, 3),
        "widgets": widgets,
        "top_level": windows,
    }))
    return 0 if res.wasSuccessful() else 1


# ------------------------------------------------------------------ 父进程侧
def discover_modules(root: str | None = None) -> list[str]:
    root = root or ROOT
    tdir = os.path.join(root, "tests")
    return ["tests." + n[:-3] for n in sorted(os.listdir(tdir))
            if n.startswith("test_") and n.endswith(".py")]


def probe_one(module: str, timeout: int, env: dict | None = None) -> dict:
    """起子进程跑 ``_inner``，解析 PROBE_JSON 行 → dict（失败时带 error 字段）。"""
    e = dict(env or os.environ)
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, os.path.abspath(__file__), "--inner", module]
    try:
        p = subprocess.run(cmd, cwd=ROOT, env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"module": module, "error": "timeout %ds" % timeout, "widgets": -1, "sec": timeout}
    for line in reversed((p.stdout or "").splitlines()):
        if line.startswith(MARK):
            try:
                return json.loads(line[len(MARK):])
            except ValueError:
                break
    return {"module": module, "error": "no probe output (rc=%s)" % p.returncode, "widgets": -1, "sec": 0}


def main(argv=None) -> int:
    try:
        # CI 的 Windows runner 是 cp1252 stdout：打印中文前必须切 UTF-8
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="Qt 测试 widget 泄漏探针（P4 测试时长治理）")
    ap.add_argument("--module", action="append", default=[], help="只测指定模块（可重复）")
    ap.add_argument("--jobs", "-j", type=int, default=min(4, os.cpu_count() or 1), help="并发进程数")
    ap.add_argument("--timeout", type=int, default=300, help="单模块超时秒")
    ap.add_argument("--top", type=int, default=20, help="展示前 N 条")
    ap.add_argument("--json", default="", help="把完整结果写到该 JSON 文件")
    ap.add_argument("--threshold", type=int, default=0, help="门禁：任一模块净增 widget 超此值 → 退出 1（0=不门禁）")
    ap.add_argument("--inner", default="", help=argparse.SUPPRESS)
    ap.add_argument("--verbose", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.inner:
        return _inner(args.inner, verbose=args.verbose)

    modules = args.module or discover_modules()
    if not modules:
        sys.stderr.write("[qt_leak_probe] tests/ 下没有 test_*.py\n")
        return 2
    t0 = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futs = [pool.submit(probe_one, m, args.timeout) for m in modules]
        for fut in as_completed(futs):
            results.append(fut.result())
    results.sort(key=lambda r: (-(r.get("widgets") or 0), r["module"]))
    wall = time.time() - t0

    print("[qt_leak_probe] %d 模块 / %d 路并发 / 墙钟 %.1fs（widget 数为该模块跑完后进程内仍存活的 QWidget 数）"
          % (len(results), args.jobs, wall))
    print("%8s %8s %8s %8s  %s" % ("widgets", "top_win", "sec", "tests", "module"))
    for r in results[:max(1, args.top)]:
        if r.get("error"):
            print("%8s %8s %8s %8s  %s  [%s]" % ("-", "-", "-", "-", r["module"], r["error"]))
        else:
            print("%8d %8d %8.2f %8d  %s" % (r.get("widgets", 0), r.get("top_level", 0),
                                             r.get("sec", 0), r.get("tests", 0), r["module"]))
    total_w = sum(r.get("widgets", 0) for r in results if not r.get("error"))
    print("[qt_leak_probe] 全部模块净留 widget 合计 %d（单进程全量 discover 时这些会持续累积）" % total_w)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh, ensure_ascii=False, indent=1)
        print("[qt_leak_probe] 明细写入 %s" % args.json)

    if args.threshold > 0:
        over = [r for r in results if (r.get("widgets") or 0) > args.threshold]
        if over:
            print("[qt_leak_probe] 超阈值（>%d）的模块 %d 个：%s"
                  % (args.threshold, len(over), ", ".join("%s=%d" % (r["module"], r["widgets"]) for r in over)))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
