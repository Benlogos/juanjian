# -*- coding: utf-8 -*-
"""下载 DeTars-PII 模型权重到指定目录（约 954MB）。

用法（用 pii-env 的 python 跑）：
    pii-env\\Scripts\\python.exe make_pii_model.py [目标目录]

默认目标：<项目根>/models/detars-pii
模型来源：HuggingFace 仓库 DeTars/DeTars-PII（pinned revision，Apache-2.0）
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        HERE, "models", "detars-pii")
    target = os.path.abspath(target)
    os.makedirs(target, exist_ok=True)

    try:
        from detars_pii import MODEL_REPO, MODEL_REVISION, _FILES
    except Exception as exc:
        print("[make_pii_model] 没找到 detars_pii 包：%r" % (exc,))
        print("请先用 pii-env 的解释器跑：pip install -r requirements-pii.txt")
        return 1

    missing = [f for f in _FILES if not os.path.isfile(os.path.join(target, f))]
    if not missing:
        print("[make_pii_model] 目标目录已齐全，跳过：%s" % target)
        return 0

    print("[make_pii_model] 下载 %s @ %s ..." % (MODEL_REPO, MODEL_REVISION[:12]))
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(MODEL_REPO, revision=MODEL_REVISION,
                          allow_patterns=list(_FILES), local_dir=target,
                          token=False)
    except Exception as exc:
        print("[make_pii_model] 下载失败：%r" % (exc,))
        print("可重试，或检查网络（可设 HF_ENDPOINT=https://hf-mirror.com）")
        return 1

    still = [f for f in _FILES if not os.path.isfile(os.path.join(target, f))]
    if still:
        print("[make_pii_model] 下载后仍缺文件：%s" % ", ".join(still))
        return 1
    print("[make_pii_model] 完成：%s" % target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
