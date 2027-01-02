# -*- coding: utf-8 -*-
"""生成/核对发布矩阵 release_matrix.json（B3-8）。

矩阵记录「这一版卷见验证过的运行组合」：卷见版本、Python、平台、两个 venv 的
直接依赖与锁文件 SHA-256、MinerU / DeTars-PII 版本与模型清单 SHA-256、onnxruntime
provider。`selfcheck.py` 拿本机已装对矩阵，`tools/release_check.py` 拿仓库/发布包
文件对矩阵。

用法（仓库根）::

    env\\Scripts\\python.exe tools\\make_release_matrix.py            # 按本机已装重写矩阵
    env\\Scripts\\python.exe tools\\make_release_matrix.py --check    # 已装 == 矩阵（不一致退出 1）
    env\\Scripts\\python.exe tools\\make_release_matrix.py --check-files  # 只查静态文件一致性
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MATRIX_FILE = "release_matrix.json"
SCHEMA = 1
BOOTSTRAP = {"pip", "setuptools", "wheel"}

ENVS = {
    "env": {
        "role": "主环境（界面/规则引擎 + MinerU CLI 子进程）",
        "direct_requirements": "requirements-env.txt",
        "lock": "requirements-env.lock.txt",
        "onnx_dist": "onnxruntime-windowsml",
    },
    "pii-env": {
        "role": "DeTars-PII 独立环境（detars_cli 子进程）",
        "direct_requirements": "requirements-pii.txt",
        "lock": "requirements-pii.lock.txt",
        "onnx_dist": "onnxruntime",
    },
}
COMPONENTS = {
    "mineru": {"role": "MinerU 解析引擎（独立子进程）", "models_dir": "home/models",
               "model_manifest": "tools/mineru_sha256.json"},
    "detars-pii": {"role": "DeTars-PII 脱敏模型（独立子进程）", "models_dir": "models/detars-pii",
                   "model_manifest": "tools/detars_sha256.json"},
}
_PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-]*)==([^\s\\#]+)")


def python_series(version: str) -> str:
    """Python 版本系列（major.minor，如 3.11）。矩阵记录构建机补丁号，运行时按系列比对：
    同一 3.11 系列不同补丁（开发机 3.11.9 / 便携包内置 3.11.15）ABI 同为 cp311，允许。"""
    m = re.match(r"(\d+)\.(\d+)", str(version or "").strip())
    return "%s.%s" % (m.group(1), m.group(2)) if m else ""


def canonical(name: str) -> str:
    """PEP 503 规范化包名：小写，[-_.]+ → -。"""
    return re.sub(r"[-_.]+", "-", (name or "").strip().lower())


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_pins(path: str):
    """读 requirements 文件里的 name==version（忽略注释/选项/续行 hash）。"""
    pins = {}
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            m = _PIN_RE.match(line)
            if m and canonical(m.group(1)) not in BOOTSTRAP:
                pins[m.group(1)] = m.group(2)
    return pins


def _read_version(root: str) -> str:
    path = os.path.join(root, "version.py")
    try:
        with io.open(path, encoding="utf-8") as fh:
            m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', fh.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def find_python(root: str, env: str):
    """venv 布局 Scripts/python.exe；便携发布版在 env/python.exe。"""
    for rel in (("Scripts", "python.exe"), ("python.exe",)):
        cand = os.path.join(root, env, *rel)
        if os.path.isfile(cand):
            return cand
    return None


_PROBE = r"""
import json, sys, platform, importlib.metadata as md
out = {"python": "%d.%d.%d" % sys.version_info[:3],
       "implementation": platform.python_implementation(),
       "platform": platform.platform(),
       "installed": {}}
for d in md.distributions():
    name = (d.metadata["Name"] or "").strip()
    if name:
        out["installed"][name] = d.version
try:
    import onnxruntime as ort
    out["ort_module"] = getattr(ort, "__version__", "")
    out["providers"] = list(ort.get_available_providers())
except Exception as exc:
    out["ort_module"] = ""
    out["providers"] = []
    out["ort_error"] = repr(exc)
print(json.dumps(out, ensure_ascii=False))
"""


def probe_env(py: str, timeout: int = 60) -> dict:
    """在指定解释器里取版本/已装包/provider/pip check。"""
    proc = subprocess.run([py, "-c", _PROBE], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError("probe 失败（%s）：%s" % (py, (proc.stderr or "").strip()[:200]))
    data = json.loads((proc.stdout or "{}").strip().splitlines()[-1])
    chk = subprocess.run([py, "-m", "pip", "check"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout)
    data["pip_check"] = "ok" if chk.returncode == 0 else "failed"
    return data


def _model_manifest_info(root: str, component: str, files: dict, env_probe: dict, env_dir: str):
    spec = COMPONENTS[component]
    mpath = os.path.join(root, spec["model_manifest"])
    info = {
        "role": spec["role"],
        "models_dir": spec["models_dir"],
        "model_manifest": spec["model_manifest"],
        "model_manifest_sha256": sha256_file(mpath) if os.path.isfile(mpath) else "",
        "model_files": len(files or {}),
    }
    if component == "mineru":
        # MinerU 的版本以主环境已装的 mineru 包为准
        inst = {canonical(k): v for k, v in env_probe.items()}
        info["version"] = inst.get("mineru", "")
    else:
        inst = {canonical(k): v for k, v in env_probe.items()}
        info["version"] = inst.get("detars-pii", "")
        try:
            with io.open(mpath, encoding="utf-8") as fh:
                info["revision"] = json.load(fh).get("revision", "")
        except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
            info["revision"] = ""
    return info


def build_matrix(root: str = ROOT) -> dict:
    """按本机已装环境 + 锁 + 模型清单生成矩阵。"""
    root = os.path.abspath(root)
    matrix = {
        "schema": SCHEMA,
        "juanjian_version": _read_version(root),
        "python": {
            "requires": ">=3.11,<3.15",
            "tested": "",
            "implementation": "",
            "platform_tag": "x86_64-pc-windows-msvc",
        },
        "platform": {
            "os_required": "Windows 10/11 x64",
            "os_tested": "",
            "gpu_optional": "NVIDIA（DirectML）或 CPU 回退",
        },
        "components": {},
        "environments": {},
    }
    probe_by_env = {}
    for env, spec in ENVS.items():
        py = find_python(root, env)
        if not py:
            raise RuntimeError("找不到 %s 解释器（%s 下无 python.exe）" % (env, env))
        probe = probe_env(py)
        probe_by_env[env] = probe
        direct = read_pins(os.path.join(root, spec["direct_requirements"]))
        lock_path = os.path.join(root, spec["lock"])
        lock_pins = read_pins(lock_path) if os.path.isfile(lock_path) else {}
        installed = {canonical(k): v for k, v in probe["installed"].items()}
        onnx_dist = spec["onnx_dist"]
        matrix["environments"][env] = {
            "role": spec["role"],
            "python": probe["python"],
            "direct_requirements": spec["direct_requirements"],
            "lock": spec["lock"],
            "lock_sha256": sha256_file(lock_path) if os.path.isfile(lock_path) else "",
            "lock_packages": len(lock_pins),
            "direct": direct,
            "onnxruntime": {
                "distribution": onnx_dist,
                "version": installed.get(canonical(onnx_dist), ""),
                "module_version": probe.get("ort_module", ""),
                "providers": probe.get("providers", []),
            },
            "pip_check": probe.get("pip_check", ""),
        }
        if env == "env":
            matrix["python"]["tested"] = probe["python"]
            matrix["python"]["implementation"] = probe.get("implementation", "CPython")
            matrix["platform"]["os_tested"] = probe.get("platform", "")
    # 组件
    mineru_files = {}
    try:
        with io.open(os.path.join(root, COMPONENTS["mineru"]["model_manifest"]), encoding="utf-8") as fh:
            mineru_files = json.load(fh).get("files", {})
    except (OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    try:
        with io.open(os.path.join(root, COMPONENTS["detars-pii"]["model_manifest"]), encoding="utf-8") as fh:
            detars_files = json.load(fh).get("files", {})
    except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
        detars_files = {}
    matrix["components"]["mineru"] = _model_manifest_info(
        root, "mineru", mineru_files, probe_by_env["env"]["installed"], "env")
    matrix["components"]["detars-pii"] = _model_manifest_info(
        root, "detars-pii", detars_files, probe_by_env["pii-env"]["installed"], "pii-env")
    return matrix


def static_issues(root: str, matrix: dict) -> list:
    """矩阵 ↔ 仓库静态文件一致性（不需要 venv；CI/release_check 用）。返回 [{path, reason}]。"""
    root = os.path.abspath(root)
    issues = []

    def add(path, reason):
        issues.append({"path": path, "reason": reason})

    if not isinstance(matrix, dict) or matrix.get("schema") != SCHEMA:
        return [{"path": MATRIX_FILE, "reason": "schema 不受支持（期望 %s）" % SCHEMA}]
    ver = _read_version(root)
    if matrix.get("juanjian_version") != ver:
        add(MATRIX_FILE, "juanjian_version（%s）!= version.py（%s）"
            % (matrix.get("juanjian_version"), ver))
    for env, spec in ENVS.items():
        info = (matrix.get("environments") or {}).get(env) or {}
        req_path = os.path.join(root, spec["direct_requirements"])
        lock_rel = spec["lock"]
        lock_path = os.path.join(root, lock_rel)
        if not os.path.isfile(lock_path):
            add(lock_rel, "矩阵引用的锁文件不存在")
        else:
            want = info.get("lock_sha256", "")
            got = sha256_file(lock_path)
            if not want or want != got:
                add(lock_rel, "锁文件 SHA-256 与矩阵不一致")
            if info.get("lock_packages") != len(read_pins(lock_path)):
                add(lock_rel, "锁文件包数（%d）与矩阵（%s）不一致"
                    % (len(read_pins(lock_path)), info.get("lock_packages")))
        if not os.path.isfile(req_path):
            add(spec["direct_requirements"], "直接依赖清单不存在")
        else:
            pins = read_pins(req_path)
            if info.get("direct") != pins:
                add(spec["direct_requirements"], "直接依赖与矩阵 direct 不一致")
            missing = [n for n in pins if n not in (info.get("direct") or {})]
            if missing:
                add(spec["direct_requirements"], "直接依赖未进矩阵：%s" % ", ".join(missing[:3]))
        for k in ("python", "lock", "direct", "onnxruntime", "pip_check"):
            if not info.get(k):
                add(MATRIX_FILE, "environments.%s 缺字段 %s" % (env, k))
    for comp, spec in COMPONENTS.items():
        info = (matrix.get("components") or {}).get(comp) or {}
        mrel = spec["model_manifest"]
        mpath = os.path.join(root, mrel)
        if not os.path.isfile(mpath):
            add(mrel, "矩阵引用的模型清单不存在")
            continue
        want = info.get("model_manifest_sha256", "")
        if not want or want != sha256_file(mpath):
            add(mrel, "模型清单 SHA-256 与矩阵不一致")
        try:
            with io.open(mpath, encoding="utf-8") as fh:
                mdata = json.load(fh)
        except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
            add(mrel, "模型清单无法解析")
            continue
        files = mdata.get("files") or {}
        if info.get("model_files") != len(files):
            add(mrel, "模型文件数（%d）与矩阵（%s）不一致" % (len(files), info.get("model_files")))
        if comp == "detars-pii" and info.get("revision") != mdata.get("revision"):
            add(mrel, "DeTars revision 与矩阵不一致")
        if not info.get("version"):
            add(MATRIX_FILE, "components.%s 缺 version" % comp)
    return issues


def compare_live(matrix: dict, live: dict) -> list:
    """已装/实测矩阵 vs 提交矩阵，返回差异描述列表（空 = 一致）。"""
    diffs = []

    def cmp(path, want, got, by_series=False):
        if by_series:
            if python_series(want) != python_series(got):
                diffs.append("%s：矩阵=%r 实测=%r" % (path, want, got))
            return
        if want != got:
            diffs.append("%s：矩阵=%r 实测=%r" % (path, want, got))

    cmp("juanjian_version", matrix.get("juanjian_version"), live.get("juanjian_version"))
    cmp("python.tested", (matrix.get("python") or {}).get("tested"),
        (live.get("python") or {}).get("tested"), by_series=True)
    for env in ENVS:
        m = (matrix.get("environments") or {}).get(env) or {}
        lv = (live.get("environments") or {}).get(env) or {}
        for key in ("python", "direct", "lock_sha256", "lock_packages",
                    "onnxruntime", "pip_check"):
            cmp("environments.%s.%s" % (env, key), m.get(key), lv.get(key),
                by_series=(key == "python"))
    for comp in COMPONENTS:
        m = (matrix.get("components") or {}).get(comp) or {}
        lv = (live.get("components") or {}).get(comp) or {}
        for key in ("version", "revision", "model_manifest_sha256", "model_files"):
            cmp("components.%s.%s" % (comp, key), m.get(key), lv.get(key))
    return diffs


def load_matrix(root: str = ROOT):
    path = os.path.join(root, MATRIX_FILE)
    if not os.path.isfile(path):
        return None
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_matrix(matrix: dict, root: str = ROOT) -> str:
    path = os.path.join(root, MATRIX_FILE)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(matrix, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="生成/核对发布矩阵 release_matrix.json")
    ap.add_argument("--check", action="store_true", help="实测已装 == 提交矩阵")
    ap.add_argument("--check-files", action="store_true", help="只校验静态文件（不需要 venv）")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)

    committed = load_matrix(root)
    if args.check_files:
        if committed is None:
            print("[FAIL] 缺少 %s" % MATRIX_FILE)
            return 1
        issues = static_issues(root, committed)
        for it in issues:
            print("[FAIL] %s — %s" % (it["path"], it["reason"]))
        print("release_matrix 静态校验：%s（%d 项问题）" % ("通过" if not issues else "未通过", len(issues)))
        return 1 if issues else 0

    live = build_matrix(root)
    if args.check:
        if committed is None:
            print("[FAIL] 缺少 %s" % MATRIX_FILE)
            return 1
        diffs = compare_live(committed, live)
        issues = static_issues(root, committed)
        for it in issues:
            print("[FAIL] %s — %s" % (it["path"], it["reason"]))
        for d in diffs:
            print("[FAIL] %s" % d)
        ok = not diffs and not issues
        print("release_matrix 校验：%s（%d 项差异，%d 项静态问题）" % (
            "一致" if ok else "不一致", len(diffs), len(issues)))
        return 0 if ok else 1

    path = write_matrix(live, root)
    if args.as_json:
        print(json.dumps(live, ensure_ascii=False, indent=2))
    else:
        print("[OK] 写入 %s（卷见 %s；Python %s；env %d 包；pii-env %d 包）" % (
            path, live["juanjian_version"], live["python"]["tested"],
            live["environments"]["env"]["lock_packages"],
            live["environments"]["pii-env"]["lock_packages"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
