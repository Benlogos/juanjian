# -*- coding: utf-8 -*-
"""CI 单测入口：跑全量 unittest + 输出噪音门禁（第二轮审查「无零 stderr 门禁」）。

用法（仓库根）::

    python tools/test_runner.py                 # 全量：python -m unittest discover -s tests
    python tools/test_runner.py --coverage      # 同上，另套 coverage 记录（先装 requirements-dev）
    python tools/test_runner.py --coverage --jobs 4
                                                # 并行：每个测试文件一个隔离进程（4 路并发）
    python tools/test_runner.py tests.test_paths  # 可选：只跑指定模块/测试（透传给 unittest）

规则：
- 单进程模式：子进程跑测试，输出原样转出（CI 日志里能看到每一条失败详情）；
- 测试失败/出错 → 退出码 1；
- 输出里出现 ``ResourceWarning``（未关闭的文件/连接句柄）→ 退出码 1。
  「测试全绿但刷屏 16 条 ResourceWarning」会淹没真实失败，这里当硬门禁。
- ``--coverage``：在 unittest 前套一层 ``python -m coverage run --source=.``（口径读
  pyproject ``[tool.coverage.*]``；报告用 ``python -m coverage report``）。只记录不判阈值。
- ``--jobs N``（CI 用）：把 ``tests/test_*.py`` 按「一文件一进程」丢进 N 路线程池并行跑，
  每个子进程独立解释器（互相不共享 Qt/全局状态），全部结束后 ``coverage combine`` 合成
  一份 ``.coverage``。为什么要进程隔离：单进程全量 discover 时 Qt 测试存在严重的累积
  性能退化（同一批用例单进程 ~580s，逐文件隔离合计 ~120s，差 ~5 倍；如 test_qt_ui
  单跑 1.4s、在全量序列里 131s）——每个文件拿到干净的 QApplication 后回归真实成本。
  任一子进程失败/超时 → 退出码 1（并回显该模块完整输出）。
- ``--timeout S``：单模块软超时（默认 900s），防止个别用例挂死拖垮整个 CI job。
- ``--leak-threshold N``：并行模式下每个模块子进程跑完顺便量一次存活 QWidget 数
  （复用 ``tools/qt_leak_probe.py --inner``，探针与单测同一趟，CI 不再单独跑探针步）；
  任一模块超 N → 退出码 1（0=不门禁，默认 0）。离线排查仍可用 ``tools/qt_leak_probe.py``。
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TIMEOUT = 900
TIMEOUT_RC = 124
LEAK_MARK = "PROBE_JSON:"


def parse_args(argv):
    """拆出 --coverage / --jobs / --timeout / --leak-threshold 与透传给 unittest 的参数（``--`` 也丢掉）。

    返回 ``(extra, coverage, jobs, timeout, leak_threshold)``。
    """
    args = list(argv if argv is not None else sys.argv[1:])
    coverage = False
    jobs = 1
    timeout = DEFAULT_TIMEOUT
    leak_threshold = 0
    extra = []
    it = iter(args)
    for a in it:
        if a == "--":
            extra.extend(list(it))
            break
        if a == "--coverage":
            coverage = True
        elif a in ("-j", "--jobs"):
            jobs = max(1, int(next(it)))
        elif a.startswith("--jobs="):
            jobs = max(1, int(a.split("=", 1)[1]))
        elif a == "--timeout":
            timeout = max(1, int(next(it)))
        elif a.startswith("--timeout="):
            timeout = max(1, int(a.split("=", 1)[1]))
        elif a == "--leak-threshold":
            leak_threshold = max(0, int(next(it)))
        elif a.startswith("--leak-threshold="):
            leak_threshold = max(0, int(a.split("=", 1)[1]))
        else:
            extra.append(a)
    return extra, coverage, jobs, timeout, leak_threshold


def build_cmd(extra, coverage=False):
    """组装子进程命令；coverage=True 时在 unittest 前套 ``python -m coverage run --source=.``。"""
    prefix = [sys.executable]
    if coverage:
        prefix += ["-m", "coverage", "run", "--source=."]
    if extra:
        return prefix + ["-m", "unittest"] + list(extra)
    return prefix + ["-m", "unittest", "discover", "-s", "tests"]


def build_module_cmd(module, coverage=False, verbose=False, probe=False):
    """并行模式：单个测试模块（一文件一进程）的命令。verbose=True 时传 ``-v``（逐个打印测试名）。

    probe=True 时走 ``tools/qt_leak_probe.py --inner <module>``：同一趟跑完单测并打印
    ``PROBE_JSON``（存活 widget 数），CI 探针与单测合并成一次执行。
    """
    prefix = [sys.executable]
    if coverage:
        prefix += ["-m", "coverage", "run", "--parallel-mode", "--source=."]
    if probe:
        argv = [os.path.join(ROOT, "tools", "qt_leak_probe.py"), "--inner", module]
        if verbose:
            argv.append("--verbose")
        return prefix + argv
    argv = ["-m", "unittest"]
    if verbose:
        argv.append("-v")
    return prefix + argv + [module]


def parse_leak(output):
    """从子进程输出里取最后一行 ``PROBE_JSON:`` → dict；没有/解析失败返回 None。"""
    for line in reversed((output or "").splitlines()):
        if line.startswith(LEAK_MARK):
            try:
                return json.loads(line[len(LEAK_MARK):])
            except ValueError:
                return None
    return None


def discover_modules(root=None):
    """列出 ``tests/test_*.py`` → 模块名列表（与 unittest discover 的扁平布局一致）。"""
    root = root or ROOT
    tests_dir = os.path.join(root, "tests")
    mods = []
    for name in sorted(os.listdir(tests_dir)):
        if name.startswith("test_") and name.endswith(".py"):
            mods.append("tests." + name[:-3])
    return mods


def _clean_coverage_shards(root=None):
    """删掉旧的 .coverage 与 .coverage.<host>.<pid>.<rand> 分片（并行 combine 前）。"""
    root = root or ROOT
    for name in os.listdir(root):
        if name == ".coverage" or name.startswith(".coverage."):
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                pass


def _run_capture(cmd, timeout, env, root=None):
    """跑子进程并把 stdout+stderr 写到临时文件 → (rc, output)。

    用临时文件而不是 PIPE：超时被 kill 时 PIPE 里的既有输出会随 TimeoutExpired 丢掉
    （exc.output 常为 None），而文件里已经 flush 的内容还能读出来（unittest 每测一个
    字符就 flush，所以能看到卡住前跑到哪个测试）。
    """
    root = root or ROOT
    fd, log_path = tempfile.mkstemp(prefix="jj_test_", suffix=".log")
    os.close(fd)
    try:
        with open(log_path, "wb") as fh:
            try:
                proc = subprocess.run(cmd, cwd=root, env=env, stdout=fh,
                                      stderr=subprocess.STDOUT, timeout=timeout)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                rc = TIMEOUT_RC
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            out = fh.read()
    finally:
        try:
            os.remove(log_path)
        except OSError:
            pass
    return rc, out


def _locate_hang(module, use_cov, env, root=None, probe_timeout=60):
    """超时定位：带 ``-v`` 短超时重跑该模块，返回最后开始执行的测试名（拿不到返回空串）。"""
    root = root or ROOT
    cmd = build_module_cmd(module, coverage=use_cov, verbose=True)
    _rc, out = _run_capture(cmd, probe_timeout, env, root)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _run_module(module, use_cov, timeout, env, root=None):
    """跑一个测试模块子进程 → (module, rc, output, seconds)。超时不抛异常，归为 TIMEOUT_RC。

    子进程走 ``qt_leak_probe --inner``：测试跑完顺便量存活 widget 数（同一趟，不重复执行）。
    """
    root = root or ROOT
    cmd = build_module_cmd(module, coverage=use_cov, probe=True)
    t0 = time.time()
    rc, out = _run_capture(cmd, timeout, env, root)
    if rc == TIMEOUT_RC:
        out += "\n[test_runner] 超时：模块 %s 超过 %ds 未结束（已终止）\n" % (module, timeout)
        try:
            hang_line = _locate_hang(module, use_cov, env, root)
            if hang_line:
                out += "[test_runner] 超时定位：%s 最后一个输出 → %s\n" % (module, hang_line)
        except Exception:  # 兜底：非关键失败忽略
            pass
    return module, rc, out, time.time() - t0


def run_parallel(jobs, use_cov, timeout, env, root=None, leak_threshold=0):
    """并行跑全部测试模块（一文件一进程）→ 退出码。

    leak_threshold>0 时对每个模块跑完后的存活 widget 数做门禁（超阈值 → 退出码 1）。
    """
    root = root or ROOT
    modules = discover_modules(root)
    if not modules:
        sys.stderr.write("[test_runner] tests/ 下没有 test_*.py\n")
        return 10
    if use_cov:
        _clean_coverage_shards(root)
    t0 = time.time()
    results = []
    done = 0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futs = [pool.submit(_run_module, m, use_cov, timeout, env, root) for m in modules]
        for fut in as_completed(futs):
            module, rc, out, dt = fut.result()
            results.append((module, rc, out, dt))
            done += 1
            print("[test_runner] %2d/%2d %-4s %6.1fs %s"
                  % (done, len(modules), "ok" if rc == 0 else "FAIL", dt, module), flush=True)
    wall = time.time() - t0
    results.sort()
    for module, rc, out, _dt in results:
        if rc != 0:
            print("\n" + "=" * 70)
            print("FAILED: %s (rc=%s)" % (module, rc))
            print(out)
    bad = [m for m, rc, _o, _d in results if rc != 0]
    timed_out = [m for m, rc, _o, _d in results if rc == TIMEOUT_RC]
    warn_shards = [(m, o.count("ResourceWarning")) for m, _rc, o, _d in results if "ResourceWarning" in o]
    warn_n = sum(n for _m, n in warn_shards)
    summary = ("[test_runner] 并行完成：%d 模块 / %d 失败 / %d 超时 / %d 路并发 / 墙钟 %.1fs"
               % (len(modules), len(bad), len(timed_out), jobs, wall))
    print(summary)

    # widget 泄漏：顺带从各子进程的 PROBE_JSON 汇总（不另跑一遍探针）
    leak = []
    for module, _rc, out, _dt in results:
        info = parse_leak(out)
        if info is not None:
            leak.append((module, int(info.get("widgets") or 0), int(info.get("top_level") or 0)))
    leak_over = []
    if leak:
        leak.sort(key=lambda x: (-x[1], x[0]))
        top_m, top_w, _top_t = leak[0]
        total_w = sum(w for _m, w, _t in leak)
        print("[test_runner] widget 泄漏：最大 %d（%s）/ 合计 %d / 已测 %d 模块"
              % (top_w, top_m, total_w, len(leak)))
        if leak_threshold > 0:
            leak_over = [(m, w) for m, w, _t in leak if w > leak_threshold]
            if leak_over:
                print("[test_runner] widget 泄漏超阈值（>%d）的模块 %d 个：%s"
                      % (leak_threshold, len(leak_over),
                         ", ".join("%s=%d" % (m, w) for m, w in leak_over)))

    if use_cov:
        cproc = subprocess.run([sys.executable, "-m", "coverage", "combine"], cwd=root,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace")
        if cproc.stdout:
            sys.stdout.write(cproc.stdout)
        if cproc.returncode != 0:
            bad.append("coverage combine")
            sys.stderr.write("[test_runner] coverage combine 失败（rc=%d）\n" % cproc.returncode)
        else:
            print("[test_runner] 覆盖率数据已合并到 .coverage（报告：python -m coverage report）")

    problems = []
    if bad:
        problems.append("%d 个模块未通过：%s" % (len(bad), ", ".join(bad)))
    if warn_n:
        problems.append("输出里有 %d 处 ResourceWarning：%s"
                        % (warn_n, ", ".join("%s×%d" % (m, n) for m, n in warn_shards)))
    if leak_over:
        problems.append("widget 泄漏超阈值（>%d）：%s"
                        % (leak_threshold, ", ".join("%s=%d" % (m, w) for m, w in leak_over)))
    if problems:
        sys.stderr.write("\n[test_runner] 未通过：" + "；".join(problems) + "\n")
        return 1
    print("[test_runner] 通过（ResourceWarning 0）")
    return 0


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    extra, use_cov, jobs, timeout, leak_threshold = parse_args(argv)
    if use_cov and importlib.util.find_spec("coverage") is None:
        sys.stderr.write("[test_runner] 未安装 coverage：pip install -r requirements-dev.txt\n")
        return 2
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if jobs > 1 and not extra:
        return run_parallel(jobs, use_cov, timeout, env, leak_threshold=leak_threshold)
    cmd = build_cmd(extra, coverage=use_cov)
    proc = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace")
    out = proc.stdout or ""
    sys.stdout.write(out)
    sys.stdout.flush()
    warn_n = out.count("ResourceWarning")
    problems = []
    if proc.returncode != 0:
        problems.append("unittest 退出码 %d" % proc.returncode)
    if warn_n:
        problems.append("输出里有 %d 处 ResourceWarning（未关闭的文件/连接句柄）" % warn_n)
    if problems:
        sys.stderr.write("\n[test_runner] 未通过：" + "；".join(problems) + "\n")
        return 1
    print("\n[test_runner] 通过（ResourceWarning 0）")
    if use_cov:
        print("[test_runner] 覆盖率数据已写入 .coverage（报告：python -m coverage report）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
