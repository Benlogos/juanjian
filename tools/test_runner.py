# -*- coding: utf-8 -*-
"""CI 单测入口：跑全量 unittest + 输出噪音门禁（第二轮审查「无零 stderr 门禁」）。

用法（仓库根）::

    python tools/test_runner.py                 # 全量：python -m unittest discover -s tests
    python tools/test_runner.py --coverage      # 同上，另套 coverage 记录（先装 requirements-dev）
    python tools/test_runner.py tests.test_paths  # 可选：只跑指定模块/测试（透传给 unittest）

规则：
- 子进程跑测试，输出原样转出（CI 日志里能看到每一条失败详情）；
- 测试失败/出错 → 退出码 1；
- 输出里出现 ``ResourceWarning``（未关闭的文件/连接句柄）→ 退出码 1。
  「测试全绿但刷屏 16 条 ResourceWarning」会淹没真实失败，这里当硬门禁。
- ``--coverage``：在 unittest 前套一层 ``python -m coverage run --source=.``（口径读
  pyproject ``[tool.coverage.*]``；报告用 ``python -m coverage report``）。只记录不判阈值。
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_args(argv):
    """拆出 --coverage 与透传给 unittest 的参数（``--`` 也丢掉）。"""
    args = list(argv if argv is not None else sys.argv[1:])
    coverage = "--coverage" in args
    extra = [a for a in args if a not in ("--", "--coverage")]
    return extra, coverage


def build_cmd(extra, coverage=False):
    """组装子进程命令；coverage=True 时在 unittest 前套 ``python -m coverage run --source=.``。"""
    prefix = [sys.executable]
    if coverage:
        prefix += ["-m", "coverage", "run", "--source=."]
    if extra:
        return prefix + ["-m", "unittest"] + list(extra)
    return prefix + ["-m", "unittest", "discover", "-s", "tests"]


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    extra, use_cov = parse_args(argv)
    if use_cov and importlib.util.find_spec("coverage") is None:
        sys.stderr.write("[test_runner] 未安装 coverage：pip install -r requirements-dev.txt\n")
        return 2
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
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
