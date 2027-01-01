# -*- coding: utf-8 -*-
"""覆盖率棘轮门禁（工程债 P1）：整体 + 安全关键模块的覆盖率下限，只紧不松。

- 数据：当前目录 ``.coverage``（``python tools/test_runner.py --coverage`` 产出；
  source/omit 口径读 pyproject ``[tool.coverage.*]``，本脚本不重复定义）。
- 阈值：``tools/coverage_thresholds.json`` 的 ``overall_min`` 与 ``modules``（整数百分）。
- CI 的 test job 在 ``coverage report`` 之后跑本脚本；任一阈值不达标 → 退出 1。

用法（仓库根）::

    python tools/coverage_gate.py            # 校验（不达标退出 1）
    python tools/coverage_gate.py --show     # 打印 实际 vs 阈值 对照表
    python tools/coverage_gate.py --tighten  # 棘轮：阈值只升不降（上调到当前实际向下取整）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THRESHOLDS_FILE = os.path.join(ROOT, "tools", "coverage_thresholds.json")


def load_thresholds(path=None):
    """读阈值文件 → (overall_min: float, modules: Dict[str, float])。"""
    path = path or THRESHOLDS_FILE
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    overall = float(data.get("overall_min", 0.0))
    modules = {str(k): float(v) for k, v in (data.get("modules") or {}).items()}
    return overall, modules


def save_thresholds(overall, modules, path=None):
    """写回阈值文件（保留 schema/note 等字段，只更新 overall_min 与 modules）。"""
    path = path or THRESHOLDS_FILE
    data = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            try:
                data = json.load(fh)
            except ValueError:
                data = {}
    data["overall_min"] = overall
    data["modules"] = {k: modules[k] for k in sorted(modules)}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def coverage_payload(py=None, cwd=None):
    """跑 ``python -m coverage json`` 读覆盖率数据；失败返回 (None, 错误信息)。"""
    py = py or sys.executable
    cwd = cwd or ROOT
    fd, tmp = tempfile.mkstemp(prefix="covjson-", suffix=".json")
    os.close(fd)
    try:
        proc = subprocess.run(
            [py, "-m", "coverage", "json", "-o", tmp], cwd=cwd,
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            return None, (proc.stderr or proc.stdout or "").strip()
        with open(tmp, "r", encoding="utf-8") as fh:
            return json.load(fh), ""
    except (OSError, ValueError) as exc:
        return None, repr(exc)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _norm(name):
    return str(name).replace("\\", "/")


def evaluate(payload, overall_min, modules):
    """评估 → [(kind, name, actual|None, minimum, ok)]；kind ∈ {"overall","module"}。"""
    totals = payload.get("totals") or {}
    actual = float(totals.get("percent_covered", 0.0) or 0.0)
    rows = [("overall", "TOTAL", actual, float(overall_min), actual + 1e-9 >= float(overall_min))]
    files = {_norm(k): v for k, v in (payload.get("files") or {}).items()}
    for mod, minimum in sorted(modules.items()):
        info = files.get(_norm(mod))
        if info is None:
            rows.append(("module", mod, None, float(minimum), False))
            continue
        act = float((info.get("summary") or {}).get("percent_covered", 0.0) or 0.0)
        rows.append(("module", mod, act, float(minimum), act + 1e-9 >= float(minimum)))
    return rows


def tighten(payload, overall_min, modules):
    """棘轮：阈值只升不降 → (new_overall, new_modules, changed[(name, old, new)])。

    规则：新阈值 = max(旧阈值, floor(实际值))——按整数百分取整，给环境差异留 <1pt 余量。
    """
    total = float((payload.get("totals") or {}).get("percent_covered", 0.0) or 0.0)
    new_overall = max(float(overall_min), float(int(total)))
    changed = []
    if new_overall > float(overall_min):
        changed.append(("TOTAL", overall_min, new_overall))
    files = {_norm(k): v for k, v in (payload.get("files") or {}).items()}
    new_modules = dict(modules)
    for mod, old in modules.items():
        info = files.get(_norm(mod))
        if info is None:
            continue
        act = float((info.get("summary") or {}).get("percent_covered", 0.0) or 0.0)
        new = max(float(old), float(int(act)))
        if new > float(old):
            changed.append((mod, old, new))
            new_modules[mod] = new
    return new_overall, new_modules, changed


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="覆盖率棘轮门禁（整体 + 安全关键模块下限）")
    parser.add_argument("--show", action="store_true", help="打印 实际 vs 阈值 对照表")
    parser.add_argument("--tighten", action="store_true",
                        help="棘轮：阈值上调到当前实际向下取整（只升不降）")
    parser.add_argument("--thresholds", default=THRESHOLDS_FILE, help="阈值文件路径")
    args = parser.parse_args(argv)

    payload, err = coverage_payload()
    if payload is None:
        sys.stderr.write("[coverage_gate] 读取覆盖率失败（先跑 tools/test_runner.py --coverage，"
                         "并确认已装 coverage）：%s\n" % err)
        return 2
    overall_min, modules = load_thresholds(args.thresholds)

    if args.tighten:
        new_overall, new_modules, changed = tighten(payload, overall_min, modules)
        if changed:
            save_thresholds(new_overall, new_modules, args.thresholds)
            for name, old, new in changed:
                print("[coverage_gate] 棘轮上调 %s：%g → %g" % (name, old, new))
        else:
            print("[coverage_gate] 阈值已到顶（不低于当前实际），未改动")
        overall_min, modules = new_overall, new_modules

    rows = evaluate(payload, overall_min, modules)
    bad = [r for r in rows if not r[4]]
    if args.show or args.tighten or bad:
        for _kind, name, actual, minimum, ok in rows:
            act_s = "缺失" if actual is None else "%.2f%%" % actual
            print("[%s] %-26s 实际 %9s  阈值 %.0f%%" % ("OK" if ok else "FAIL", name, act_s, minimum))
    if bad:
        sys.stderr.write("[coverage_gate] 未通过：%d 项低于阈值（覆盖率只允许上升）\n" % len(bad))
        return 1
    print("[coverage_gate] 通过：整体 %.2f%% ≥ %.0f%%；模块 %d 项全部达标"
          % (rows[0][2], overall_min, len(modules)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
