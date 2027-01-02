# -*- coding: utf-8 -*-
"""DeTars 依赖兼容矩阵 + 升级冒烟（B3-5）。

只做本地离线检查，不联网。分两步：
  1. 静态兼容：env / pii-env 的 Python 版本一致（ABI）、pii 包在 pii-env 可导入、
     主环境（带 DirectML 的 onnxruntime）追加 pii site-packages 后能加载
     detars_pii / sentencepiece、模型文件齐全、provider 计划明确；
  2. 推理冒烟（默认执行，可 --static-only 跳过）：用一小段合成文本分别走
     GPU（主环境 Python）和 CPU（pii-env Python）各跑一次 detars_cli，比较
     auto/review 候选是否逐条一致，并记录耗时。

用法::

    env\\Scripts\\python.exe tools\\detars_smoke.py            # 静态 + 推理冒烟
    env\\Scripts\\python.exe tools\\detars_smoke.py --static-only
    env\\Scripts\\python.exe tools\\detars_smoke.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SAMPLE_MD = (
    "# 合成冒烟文本\n\n"
    "联系人：林某甲，联系电话 13800001234。\n"
    "地址：北京市朝阳区示例路 1 号。\n"
    "以上为虚构占位内容，仅用于模型推理冒烟。\n"
)


def find_py(root: str, env: str):
    for rel in (("Scripts", "python.exe"), ("python.exe",)):
        cand = os.path.join(root, env, *rel)
        if os.path.isfile(cand):
            return cand
    return None


def pii_site_dir(root: str, env: str = "pii-env"):
    for rel in (("Lib", "site-packages"), ("lib", "site-packages")):
        cand = os.path.join(root, env, *rel)
        if os.path.isdir(cand):
            return cand
    return os.path.join(root, env, "Lib", "site-packages")


def main_env_has_dml(env_py: str) -> bool:
    """主环境 onnxruntime 是否带 DirectML 组件（看 capi 目录里的 DLL）。"""
    try:
        env_dir = os.path.dirname(os.path.dirname(os.path.abspath(env_py))) \
            if os.path.basename(os.path.dirname(os.path.abspath(env_py))).lower() == "scripts" \
            else os.path.dirname(os.path.abspath(env_py))
        capi = os.path.join(env_dir, "Lib", "site-packages", "onnxruntime", "capi")
        return any(os.path.isfile(os.path.join(capi, n)) for n in
                   ("DirectML.dll", "onnxruntime_providers_dml.dll"))
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def _probe(py: str, code: str, timeout: int = 120, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    try:
        r = subprocess.run([py, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        out = (r.stdout or "").strip().splitlines()
        return r.returncode == 0, (out[-1] if out else (r.stderr or "").strip()[-200:])
    except (OSError, subprocess.SubprocessError) as exc:  # 兜底：失败时走默认分支（返回/继续）
        return False, repr(exc)


def static_checks(root: str = ROOT):
    """返回 (checks, info)；checks = [{name, ok, detail}]。"""
    checks = []
    info = {}
    env_py = find_py(root, "env")
    pii_py = find_py(root, "pii-env")

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:200]})

    add("env 解释器存在", bool(env_py), env_py or "缺 env/python.exe")
    add("pii-env 解释器存在", bool(pii_py), pii_py or "缺 pii-env/python.exe")
    if not env_py or not pii_py:
        return checks, info

    vcode = "import sys;print('%d.%d.%d'%sys.version_info[:3])"
    ok_e, ver_e = _probe(env_py, vcode)
    ok_p, ver_p = _probe(pii_py, vcode)
    info["python"] = {"env": ver_e, "pii-env": ver_p}
    add("Python 版本可读", ok_e and ok_p, "env=%s pii-env=%s" % (ver_e, ver_p))
    add("两环境 Python 小版本一致（ABI 兼容）",
        ok_e and ok_p and ver_e.rsplit(".", 1)[0] == ver_p.rsplit(".", 1)[0],
        "env=%s pii-env=%s" % (ver_e, ver_p))

    # 主环境：onnxruntime + provider + DirectML 组件
    code_env = ("import onnxruntime as o;print(o.__version__+'|'+','.join(o.get_available_providers()))")
    ok_x, out_x = _probe(env_py, code_env)
    info["env_onnxruntime"] = out_x
    add("主环境 onnxruntime 可导入", ok_x, out_x)
    add("主环境带 DirectML 组件", main_env_has_dml(env_py), "capi/DirectML.dll")

    # pii-env：onnxruntime + detars_pii + sentencepiece
    ok_po, out_po = _probe(pii_py, code_env)
    info["pii_onnxruntime"] = out_po
    add("pii-env onnxruntime 可导入", ok_po, out_po)
    ok_d, out_d = _probe(
        pii_py,
        "import importlib.metadata as m;print(m.version('detars-pii'))")
    info["detars_pii"] = out_d
    add("pii-env 有 detars-pii 包", ok_d, out_d)

    # 跨环境兼容：主环境 Python 追加 pii site-packages 后能否加载 pii 的编译包/纯 py 包
    site = pii_site_dir(root)
    probe_code = (
        "import sys;sys.path.append(%r);"
        "import detars_pii, sentencepiece;print('ok')" % site)
    ok_mix, out_mix = _probe(env_py, probe_code)
    add("主环境 Python 可加载 detars_pii + sentencepiece（ABI）", ok_mix, out_mix)

    # provider 计划
    try:
        import detars_bridge as B
        plan = B.provider_plan("auto")
        info["provider_plan"] = plan
        add("provider 计划明确（auto）", plan.get("selected") in ("gpu", "cpu"),
            B.describe_provider_plan(plan))
    except Exception as exc:  # 兜底：异常降级，继续后续流程
        add("provider 计划明确（auto）", False, repr(exc))

    # 模型文件齐全（按 tools/detars_sha256.json 的 10 个文件名）
    try:
        manifest = json.load(open(os.path.join(root, "tools", "detars_sha256.json"),
                                  encoding="utf-8"))
        files = list((manifest.get("files") or {}).keys())
        model_dir = os.path.join(root, "models", "detars-pii")
        miss = [f for f in files if not os.path.isfile(os.path.join(model_dir, f))]
        info["model_files"] = len(files) - len(miss)
        add("DeTars 模型文件齐全", bool(files) and not miss,
            ("缺 %s" % ", ".join(miss[:2])) if miss else "%d 个文件" % len(files))
    except (OSError, ValueError) as exc:  # 兜底：异常降级，继续后续流程
        add("DeTars 模型文件齐全", False, repr(exc))
    return checks, info


def _cand_signature(cand: dict):
    def norm(items):
        return sorted(json.dumps(it, ensure_ascii=False, sort_keys=True) for it in (items or []))
    return norm(cand.get("auto")), norm(cand.get("review"))


def compare_runs(gpu: dict, cpu: dict):
    """比较 GPU / CPU 两次推理的候选是否逐条一致；返回差异描述列表。"""
    diffs = []
    if not gpu.get("ok"):
        diffs.append("GPU 运行失败：%s" % gpu.get("error", ""))
    if not cpu.get("ok"):
        diffs.append("CPU 运行失败：%s" % cpu.get("error", ""))
    if diffs:
        return diffs
    ga, gr = _cand_signature(gpu["cand"])
    ca, cr = _cand_signature(cpu["cand"])
    if ga != ca:
        diffs.append("auto 候选不一致：GPU %d 条 / CPU %d 条" % (len(ga), len(ca)))
    if gr != cr:
        diffs.append("review 候选不一致：GPU %d 条 / CPU %d 条" % (len(gr), len(cr)))
    return diffs


def run_inference(root: str, device: str, workdir: str, timeout: int = 300) -> dict:
    """跑一次 detars_cli；device=auto/gpu 走主环境 Python（需 DML），cpu 走 pii-env。"""
    env_py = find_py(root, "env")
    pii_py = find_py(root, "pii-env")
    site = pii_site_dir(root)
    if device == "cpu":
        py = pii_py
    else:
        py = env_py if (env_py and main_env_has_dml(env_py) and os.path.isdir(site)) else pii_py
    if not py:
        return {"ok": False, "error": "找不到解释器", "device": device}
    md = os.path.join(workdir, "smoke_%s.md" % device)
    out = os.path.join(workdir, "smoke_%s.cand.json" % device)
    with open(md, "w", encoding="utf-8") as fh:
        fh.write(SAMPLE_MD)
    cli = os.path.join(root, "detars_cli.py")
    model = os.path.join(root, "models", "detars-pii")
    env = dict(os.environ)
    env["JUANJIAN_DETARS_DEVICE"] = device
    t0 = time.time()
    try:
        r = subprocess.run(
            [py, cli, md, "--out", out, "--model", model, "--threads", "4",
             "--chunk", "800", "--device", device],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:  # 兜底：失败时走默认分支（返回/继续）
        return {"ok": False, "error": repr(exc), "device": device}
    elapsed = round(time.time() - t0, 2)
    if r.returncode != 0 or not os.path.isfile(out):
        return {"ok": False, "error": "rc=%s %s" % (r.returncode, (r.stderr or r.stdout or "")[-200:]),
                "device": device, "elapsed_s": elapsed}
    try:
        cand = json.load(open(out, encoding="utf-8"))
    except (OSError, ValueError) as exc:  # 兜底：失败时走默认分支（返回/继续）
        return {"ok": False, "error": "候选文件读不动：%r" % (exc,), "device": device}
    logs = [ln for ln in (r.stdout or "").splitlines() if "provider 计划" in ln or "推理设备" in ln]
    return {"ok": True, "device": device, "elapsed_s": elapsed, "cand": cand,
            "python": py, "log_lines": logs[-2:]}


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="DeTars 兼容矩阵 + 升级冒烟")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--static-only", action="store_true", help="只跑静态兼容检查，不加载模型")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    checks, info = static_checks(root)
    result = {"checks": checks, "info": info, "runs": {}, "diffs": []}

    if not args.static_only:
        with tempfile.TemporaryDirectory(prefix="detars_smoke_") as td:
            gpu = run_inference(root, "gpu", td)
            cpu = run_inference(root, "cpu", td)
            result["runs"] = {
                "gpu": {k: v for k, v in gpu.items() if k != "cand"},
                "cpu": {k: v for k, v in cpu.items() if k != "cand"},
            }
            diffs = compare_runs(gpu, cpu)
            result["diffs"] = diffs
            if gpu.get("ok") and cpu.get("ok"):
                n_auto = len(gpu["cand"].get("auto") or [])
                result["checks"].append({
                    "name": "GPU / CPU 候选逐条一致",
                    "ok": not diffs,
                    "detail": ("差异：%s" % "; ".join(diffs)) if diffs else
                              ("auto %d 条 · GPU %.1fs / CPU %.1fs" % (
                                  n_auto, gpu["elapsed_s"], cpu["elapsed_s"]))})

    bad = [c for c in result["checks"] if not c["ok"]]
    result["ok"] = not bad and not result["diffs"]
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for c in result["checks"]:
            print("[%s] %s  %s" % ("OK" if c["ok"] else "!!", c["name"], c["detail"]))
        print("detars_smoke：%s（%d 项检查，%d 失败）" % (
            "通过" if result["ok"] else "未通过", len(result["checks"]), len(bad)))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
