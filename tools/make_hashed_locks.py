# -*- coding: utf-8 -*-
"""生成/校验带 hash 的依赖锁（B3-8）。

锁文件是 `pip install --require-hashes -r` 可用的格式：每条 ``name==version``
下挂该版本在 PyPI 上**全部**发布文件的 sha256（与 pip-compile --generate-hashes 等价）。
hash 来自 PyPI JSON API（只读元数据，不下载包体），所以本工具在慢网/离线开发机上也快。

用法（仓库根）::

    # 1) 默认（refresh）：读现有 requirements-*.lock.txt 里的固定版本，重新补/刷新 hash
    python tools/make_hashed_locks.py

    # 2) 从 `pip freeze` 输出生成新锁（升级流程：改 requirements-*.txt → 装进对应 env → freeze）
    python tools/make_hashed_locks.py --from-freeze F:/tmp/freeze-env.txt --out requirements-env.lock.txt

    # 3) 离线格式校验（不联网；CI/自检可跑）
    python tools/make_hashed_locks.py --check

退出码 0 通过；1 失败。
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LOCKS = (
    ("env", "requirements-env.lock.txt"),
    ("pii-env", "requirements-pii.lock.txt"),
)
#: 不写进锁的引导包（随 venv 自带，版本随安装器走）
BOOTSTRAP = {"pip", "setuptools", "wheel"}
#: 单行固定：name==version（允许尾部反斜杠/注释）
_PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*)==([^\s\\#]+)")
_INDEX_URL = os.environ.get("JUANJIAN_PYPI_JSON", "https://pypi.org/pypi/{name}/{version}/json")


class LockError(RuntimeError):
    pass


def read_pins(text: str):
    """从 requirements 文本（plain 或 hashed lock 都行）里读出 [(name, version)]。"""
    pins, seen = [], set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        m = _PIN_RE.match(line)
        if not m:
            continue
        name, version = m.group(1), m.group(2)
        key = name.lower().replace("_", "-")
        if key in BOOTSTRAP or key in seen:
            continue
        seen.add(key)
        pins.append((name, version))
    return pins


def fetch_hashes(name: str, version: str, timeout: float = 20.0, retries: int = 3):
    """返回 (hashes, filenames)：该版本在 PyPI 上全部非撤回文件的 sha256 与文件名。"""
    url = _INDEX_URL.format(name=urllib.parse.quote(name), version=urllib.parse.quote(version))
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            files = data.get("urls") or []
            hashes, names = set(), []
            for f in files:
                if f.get("yanked"):
                    continue
                sha = ((f.get("digests") or {}).get("sha256") or "").strip().lower()
                if sha:
                    hashes.add(sha)
                    names.append(str(f.get("filename") or ""))
            if not hashes:
                raise LockError("%s==%s 在 PyPI 上没有可用 hash" % (name, version))
            return sorted(hashes), names
        except (OSError, ValueError) as exc:  # 网络抖动重试
            last = exc
            time.sleep(0.6 * (attempt + 1))
    raise LockError("查询 %s==%s 失败：%r" % (name, version, last))


def render_lock(pins, hashes_by_pkg, header_lines) -> str:
    """pip-compile 风格文本：name==version \\ + 每行一个 --hash，末尾 # via -r。"""
    parts = list(header_lines)
    if parts and not parts[-1].startswith("#"):
        parts.insert(0, "#")
    parts.append("#")
    parts.append("# 格式：pip install --require-hashes -r 本文件（生成工具 tools/make_hashed_locks.py）")
    parts.append("")
    for name, version in sorted(pins, key=lambda p: p[0].lower()):
        hashes = hashes_by_pkg[name.lower().replace("_", "-")]
        parts.append("%s==%s \\" % (name, version))
        for i, h in enumerate(hashes):
            tail = " \\" if i < len(hashes) - 1 else ""
            parts.append("    --hash=sha256:%s%s" % (h, tail))
    return "\n".join(parts) + "\n"


def build_lock(pins, header_lines, fetcher=fetch_hashes) -> str:
    from concurrent.futures import ThreadPoolExecutor
    hashes_by_pkg = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {pool.submit(fetcher, name, version): (name, version) for name, version in pins}
        for fut in futs:
            name, _version = futs[fut]
            h, _names = fut.result()
            hashes_by_pkg[name.lower().replace("_", "-")] = h
    return render_lock(pins, hashes_by_pkg, header_lines)


def check_lock_text(text: str):
    """离线校验锁文件格式；返回问题列表（空 = 合规）。"""
    issues = []
    pins = read_pins(text)
    if not pins:
        return ["锁文件里没有任何 name==version"]
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("--hash=sha256:"):
            continue
        if not _PIN_RE.match(line):
            issues.append("无法识别的行：%s" % line[:80])
            continue
        if not line.endswith("\\"):
            issues.append("固定行缺少续行符（未挂 hash）：%s" % line[:80])
    # 每条 name==version 必须至少带一个 --hash
    entries = []
    cur = None
    for raw in text.splitlines():
        s = raw.strip()
        if cur and s.startswith("--hash=sha256:"):
            if not re.fullmatch(r"--hash=sha256:[0-9a-f]{64}\s*\\?", s):
                issues.append("hash 格式非法：%s" % s[:80])
            cur["hashes"] += 1
            continue
        m = _PIN_RE.match(s)
        if m:
            cur = {"line": s, "hashes": 0}
            entries.append(cur)
    for e in entries:
        if e["hashes"] < 1:
            issues.append("缺 hash：%s" % e["line"][:60])
    if len(entries) != len(pins):
        issues.append("解析出 %d 条固定、%d 条带 hash 块" % (len(pins), len(entries)))
    # 重名检查
    names = [p[0].lower().replace("_", "-") for p in pins]
    if len(set(names)) != len(names):
        issues.append("锁文件里有重复包名")
    return issues


def check_hashed_lock(path: str):
    with io.open(path, encoding="utf-8") as fh:
        return check_lock_text(fh.read())


def _canon(name: str) -> str:
    return name.lower().replace("_", "-")


def check_direct_coverage(lock_path: str, req_path: str):
    """锁文件必须覆盖 requirements-*.txt 的每一条直接依赖，且版本一致。

    第二轮审查：只验锁的「形状」会让「新增了直接依赖却没重锁」或「锁里版本
    漂了」静默通过 —— 这里补上覆盖校验（离线可跑；对应 requirements 不存在则跳过）。
    """
    issues = []
    if not os.path.isfile(req_path):
        return issues
    if not os.path.isfile(lock_path):
        return ["缺少锁文件 %s" % lock_path]
    with io.open(lock_path, encoding="utf-8") as fh:
        lock = {_canon(n): v for n, v in read_pins(fh.read())}
    with io.open(req_path, encoding="utf-8") as fh:
        req_pins = read_pins(fh.read())
    if not req_pins:
        return ["%s 里没有固定版本的直接依赖（要求 name==version）" % os.path.basename(req_path)]
    for name, ver in req_pins:
        key = _canon(name)
        if key not in lock:
            issues.append("直接依赖 %s==%s 不在锁文件里（需重锁）" % (name, ver))
        elif lock[key] != ver:
            issues.append("直接依赖 %s 版本不一致：要求 %s，锁里 %s" % (name, ver, lock[key]))
    return issues


def _requirements_for(lock_name: str) -> str:
    """requirements-env.lock.txt → requirements-env.txt（同目录）。"""
    if lock_name.endswith(".lock.txt"):
        return lock_name[:-len(".lock.txt")] + ".txt"
    return ""


def _header_for(which: str) -> list:
    if "pii" not in which:
        return ["# env 的依赖锁（B3-8：hashed lock；由 tools/make_hashed_locks.py 生成）",
                "# 与 requirements-env.txt 同版本基线；复现安装："
                "env\\Scripts\\python.exe -m pip install --require-hashes -r requirements-env.lock.txt",
                "# 直接依赖改 requirements-env.txt，改完按 docs/dependency-policy.md §2 重锁"]
    return ["# pii-env 的依赖锁（B3-8：hashed lock；由 tools/make_hashed_locks.py 生成）",
            "# 与 requirements-pii.txt 同版本基线；复现安装："
            "pii-env\\Scripts\\python.exe -m pip install --require-hashes -r requirements-pii.lock.txt",
            "# 直接依赖改 requirements-pii.txt，改完按 docs/dependency-policy.md §2 重锁"]


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="生成/校验带 hash 的依赖锁")
    ap.add_argument("--from-freeze", help="从 pip freeze 输出（含 == 固定行）生成指定 --out 锁")
    ap.add_argument("--out", help="--from-freeze 的输出路径")
    ap.add_argument("--check", action="store_true", help="只做离线格式校验")
    ap.add_argument("paths", nargs="*", help="默认检查/刷新全仓库锁定文件（env + pii-env）")
    args = ap.parse_args(argv)

    if args.check:
        targets = args.paths or [os.path.join(ROOT, rel) for _, rel in DEFAULT_LOCKS]
        bad = 0
        for path in targets:
            if not os.path.isfile(path):
                print("[FAIL] 缺少锁文件 %s" % path)
                bad += 1
                continue
            issues = check_hashed_lock(path)
            with io.open(path, encoding="utf-8") as fh:
                n = len(read_pins(fh.read()))
            req_name = _requirements_for(os.path.basename(path))
            if req_name:
                req_path = os.path.join(os.path.dirname(path), req_name)
                issues = issues + check_direct_coverage(path, req_path)
            if issues:
                bad += 1
                for it in issues:
                    print("[FAIL] %s — %s" % (os.path.basename(path), it))
            else:
                print("[OK] %s（%d 个包，均有 hash，直接依赖全覆盖）" % (os.path.basename(path), n))
        return 1 if bad else 0

    if args.from_freeze:
        if not args.out:
            print("[错误] --from-freeze 需要同时给 --out")
            return 2
        with io.open(args.from_freeze, encoding="utf-8", errors="replace") as fh:
            pins = read_pins(fh.read())
        which = os.path.basename(args.out)
        text = build_lock(pins, _header_for(which))
        with io.open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("[OK] 写入 %s（%d 个包）" % (args.out, len(pins)))
        return 0

    # refresh：读现有锁里的固定版本，重新补 hash
    targets = args.paths or [os.path.join(ROOT, rel) for _, rel in DEFAULT_LOCKS]
    rc = 0
    for path in targets:
        if not os.path.isfile(path):
            print("[FAIL] 缺少锁文件 %s" % path)
            rc = 1
            continue
        with io.open(path, encoding="utf-8") as fh:
            pins = read_pins(fh.read())
        text = build_lock(pins, _header_for(os.path.basename(path)))
        with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("[OK] 刷新 %s（%d 个包）" % (os.path.basename(path), len(pins)))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
