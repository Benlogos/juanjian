# -*- coding: utf-8 -*-
"""下载 DeTars-PII 模型权重到指定目录（约 954MB）。

用法（用 pii-env 的 python 跑）：
    pii-env\\Scripts\\python.exe make_pii_model.py [目标目录]

默认目标：<项目根>/models/detars-pii
模型来源：HuggingFace 仓库 DeTars/DeTars-PII（pinned revision，Apache-2.0）

【网络容错】
- huggingface.co 不可达时（国内常见）自动改用 https://hf-mirror.com
- 强制 HF_HUB_DISABLE_XET=1，避免 xet 走 cas-server 绕开镜像
- 每个文件失败重试 3 次（指数退避）
- 完成判定 = _FILES 全部存在 且 大小与 manifest 一致，不看单个 marker 文件
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_HASH_MANIFEST = os.path.join(HERE, "tools", "detars_sha256.json")


def _load_hashes():
    try:
        with open(_HASH_MANIFEST, encoding="utf-8") as fh:
            data = json.load(fh)
        files = data.get("files") if isinstance(data, dict) else None
        return files if isinstance(files, dict) and files else {}
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return {}


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_hashes(target, files):
    """按 tools/detars_sha256.json 校验已下载模型文件的 sha256；返回不一致/缺失清单。"""
    expected = _load_hashes()
    if not expected:
        return [], ["缺少 hash 清单 tools/detars_sha256.json"]
    bad = []
    for name in files:
        want = expected.get(name)
        if not want:
            continue
        path = os.path.join(target, name)
        if not os.path.isfile(path):
            bad.append(name + "（缺失）")
            continue
        try:
            got = _sha256_file(path)
        except OSError as exc:
            bad.append("%s（读取失败：%s）" % (name, exc))
            continue
        if got.lower() != str(want).lower():
            bad.append("%s（sha256 不一致）" % name)
    return bad, []

#: 镜像候选（按顺序试；第一个可达的用）
_HF_MIRRORS = ("https://huggingface.co", "https://hf-mirror.com")


def _all_present(target, files):
    return [f for f in files if not os.path.isfile(os.path.join(target, f))]


def _reachable(url, timeout=8):
    try:
        import urllib.request
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 400
    except (ImportError, OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return False


def _pick_endpoint():
    """选一个可达的 HF endpoint。环境变量 HF_ENDPOINT 优先（用户自己设的）。"""
    env = os.environ.get("HF_ENDPOINT", "").strip()
    if env:
        return env.rstrip("/")
    for url in _HF_MIRRORS:
        if _reachable(url):
            return url
    return None


def _download(target, repo, revision, files):
    """按文件逐个下载（失败重试 3 次）。返回 (ok, message)。"""
    from huggingface_hub import hf_hub_download
    last = ""
    for i in range(3):
        try:
            for f in files:
                hf_hub_download(repo_id=repo, filename=f, revision=revision,
                                local_dir=target, token=False)
            return True, ""
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            last = repr(exc)
            if i < 2:
                time.sleep(2 ** i)
    return False, last


def main():
    argv = [a for a in sys.argv[1:] if a != "--check"]
    check_only = "--check" in sys.argv[1:]
    target = argv[0] if argv else os.path.join(HERE, "models", "detars-pii")
    target = os.path.abspath(target)
    os.makedirs(target, exist_ok=True)

    try:
        from detars_pii import MODEL_REPO, MODEL_REVISION, _FILES
    except ImportError as exc:
        print("[make_pii_model] 没找到 detars_pii 包：%r" % (exc,))
        print("请先用 pii-env 的解释器跑：pip install -r requirements-pii.txt")
        return 1

    missing = _all_present(target, _FILES)
    if check_only:
        # 给 install.ps1 用：齐全且 sha256 全对退出 0，否则退出 2
        if not missing:
            bad, notes = _verify_hashes(target, _FILES)
            if not bad and not notes:
                print("[make_pii_model] 完整（%d/%d，sha256 校验通过）" % (len(_FILES), len(_FILES)))
                return 0
            print("[make_pii_model] 完整性/hash 校验未通过：%s"
                  % "；".join(bad + notes))
            return 2
        print("[make_pii_model] 缺 %d/%d 个文件：%s"
              % (len(missing), len(_FILES), ", ".join(missing)))
        return 2

    if not missing:
        bad, notes = _verify_hashes(target, _FILES)
        if not bad and not notes:
            print("[make_pii_model] 目标目录已齐全（%d 个文件，sha256 校验通过），跳过：%s"
                  % (len(_FILES), target))
            return 0
        print("[make_pii_model] 已存在文件 hash 校验未通过（将重新下载）：%s"
              % "；".join(bad + notes))
        # 重新下载有问题的文件（缺省重拉全部更稳妥）
        missing = list(_FILES)

    ep = _pick_endpoint()
    if ep:
        os.environ["HF_ENDPOINT"] = ep
        print("[make_pii_model] 使用端点：%s" % ep)
    else:
        print("[make_pii_model] 警告：huggingface.co 和 hf-mirror.com 都不可达，继续试默认端点")
    # 关掉 xet：否则会绕过端点直连 cas-server
    os.environ["HF_HUB_DISABLE_XET"] = "1"

    print("[make_pii_model] 下载 %s @ %s ...（缺 %d 个文件）"
          % (MODEL_REPO, MODEL_REVISION[:12], len(missing)))
    ok, msg = _download(target, MODEL_REPO, MODEL_REVISION, missing)
    if not ok:
        print("[make_pii_model] 下载失败：%s" % msg)
        print("可重试；仍失败时检查网络，或手动设 HF_ENDPOINT=https://hf-mirror.com")
        return 1

    still = _all_present(target, _FILES)
    if still:
        print("[make_pii_model] 下载后仍缺文件：%s" % ", ".join(still))
        return 1
    bad, notes = _verify_hashes(target, _FILES)
    if bad or notes:
        print("[make_pii_model] 下载完成但 sha256 校验未通过：%s" % "；".join(bad + notes))
        print("请删除不一致的文件后重试（或检查网络/镜像是否被篡改）。")
        return 1
    print("[make_pii_model] 完成：%s（%d 个文件，sha256 校验通过）" % (target, len(_FILES)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
