# -*- coding: utf-8 -*-
"""模型文件 SHA-256 校验（B3-8）。

清单：
  - MinerU: tools/mineru_sha256.json（root=home/models，17 个文件 ≈1.6GB）
  - DeTars-PII: tools/detars_sha256.json（root=models/detars-pii，10 个文件 ≈954MB）

默认**不在每次启动时算全量 hash**（见 docs/dependency-policy.md）；按需运行::

    env\\Scripts\\python.exe tools\\verify_models.py --check mineru --basic   # 只 basic 15 文件（≈414MB）
    env\\Scripts\\python.exe tools\\verify_models.py --check mineru           # basic + GGUF
    env\\Scripts\\python.exe tools\\verify_models.py --check detars
    env\\Scripts\\python.exe tools\\verify_models.py --check all
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: kind -> (清单相对路径, 默认模型根相对路径, 清单格式)
MANIFESTS = {
    "mineru": ("tools/mineru_sha256.json", "home/models", "nested"),
    "detars": ("tools/detars_sha256.json", "models/detars-pii", "flat"),
}
#: MinerU basic 子目录（--basic 只校验它）
MINERU_BASIC_LIST = "MinerU-4.5_models_onnx/"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(kind: str, root: str = ROOT):
    """返回 (base_dir, {相对路径: sha256})。"""
    rel_manifest, rel_base, _fmt = MANIFESTS[kind]
    mpath = os.path.join(root, rel_manifest)
    with io.open(mpath, encoding="utf-8") as fh:
        data = json.load(fh)
    files = data.get("files") or {}
    base = os.path.join(root, (data.get("root") or rel_base).replace("/", os.sep))
    return base, dict(files)


def verify(kind: str, root: str = ROOT, *, basic: bool = False, hasher=sha256_file):
    """校验一种模型；返回问题列表 [{path, reason}]（空 = 全部一致）。"""
    if kind not in MANIFESTS:
        return [{"path": str(kind), "reason": "未知模型清单（可选 mineru / detars）"}]
    try:
        base, files = load_manifest(kind, root)
    except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
        return [{"path": MANIFESTS[kind][0], "reason": "读不动清单：%r" % (exc,)}]
    problems = []
    for rel, want in files.items():
        if basic and kind == "mineru" and not rel.startswith(MINERU_BASIC_LIST):
            continue
        path = os.path.join(base, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            problems.append({"path": rel, "reason": "缺失"})
            continue
        got = hasher(path)
        if got != want:
            problems.append({"path": rel, "reason": "sha256 不一致（期望 %s… 实际 %s…）"
                             % (want[:12], got[:12])})
    return problems


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="模型文件 SHA-256 校验")
    ap.add_argument("--check", choices=("mineru", "detars", "all"), default="all")
    ap.add_argument("--basic", action="store_true", help="mineru 只校验 basic 目录（跳过 GGUF）")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    kinds = ("mineru", "detars") if args.check == "all" else (args.check,)
    report = {}
    bad = 0
    for kind in kinds:
        problems = verify(kind, root, basic=args.basic)
        base, files = load_manifest(kind, root)
        n = len([r for r in files if not (args.basic and kind == "mineru" and not r.startswith(MINERU_BASIC_LIST))])
        report[kind] = {"checked": n, "ok": not problems, "problems": problems}
        if problems:
            bad += 1
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for kind, info in report.items():
            if info["ok"]:
                print("[OK] %s：%d 个文件 SHA-256 一致" % (kind, info["checked"]))
            else:
                print("[FAIL] %s：%d/%d 个文件有问题" % (kind, len(info["problems"]), info["checked"]))
                for p in info["problems"][:10]:
                    print("  - %s — %s" % (p["path"], p["reason"]))
        print("verify_models: %s" % ("通过" if not bad else "未通过"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
