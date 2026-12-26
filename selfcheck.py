# -*- coding: utf-8 -*-
"""自检：装完之后一句命令告诉你「差什么」。
用法（在项目根目录）：
    env\\Scripts\\python.exe selfcheck.py

分三块：
  1. 文件齐不齐（代码、两个 venv、模型 —— 模型按清单逐文件校验，不只看 marker）
  2. 两个环境能不能 import 关键包；DeTars 真加载一次 tokenizer（中文路径问题）
  3. 桌面快捷方式、config.yaml 是否正确
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OK, BAD = [], []

# 输出被管道/重定向拿走时，Windows 上 Python 默认按 GBK 写，
# 读的一方（GUI 弹窗 / 日志）按 UTF-8 解 → 满屏乱码。统一成 UTF-8。
if not sys.stdout.isatty():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def check(name, good, detail=""):
    if good:
        OK.append(name)
        print("  [OK] %s%s" % (name, ("  " + detail) if detail else ""))
    else:
        BAD.append(name)
        print("  [!!] %s%s" % (name, ("  " + detail) if detail else ""))


def has_env(venv, *rel):
    p = os.path.join(HERE, venv, *rel)
    return os.path.isfile(p)


def probe_py(py, code, timeout=90):
    """在指定解释器里跑一句，返回 (ok, stdout)。"""
    try:
        r = subprocess.run([py, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode == 0, (r.stdout or "").strip()
    except Exception as exc:
        return False, repr(exc)


#: MinerU 4.5 basic 小模型必备文件（相对 home/models/MinerU-4.5_models_onnx）
_M45_BASIC = (
    "Layout/PP-DocLayoutV4/inference.onnx",
    "Layout/PP-DocLayoutV4/inference.yml",
    "MFR/pp_formulanet_plus_m_lite/graphs.zip",
    "MFR/pp_formulanet_plus_m_lite/weights.data",
    "OCR/paddleocr/ch_PP-OCRv6_small_det_infer.onnx",
    "OCR/paddleocr/ch_PP-OCRv6_small_det_inference.yml",
    "OCR/paddleocr/ch_PP-OCRv6_small_rec_infer.onnx",
    "OCR/paddleocr/ch_PP-OCRv6_small_rec_inference.yml",
    "OCR/paddleocr/ch_PP-OCRv6_tiny_det_infer.onnx",
    "OCR/paddleocr/ch_PP-OCRv6_tiny_det_inference.yml",
    "OCR/paddleocr/seal_PP-OCRv4_det_infer.onnx",
    "OCR/paddleocr/seal_PP-OCRv4_det_inference.yml",
    "Table/LynxTSR/eyes_splitter.onnx",
    "Table/LynxTSR/head.onnx",
    "Table/unet.onnx",
)
#: 标准（精细）档 VLM：GGUF 主模型 + 多模态投影（可选，缺了 basic 仍可用）
_M45_GGUF = (
    "MinerU2.5-Pro-2605-1.2B-Q8_0.gguf",
    "mmproj-MinerU2.5-Pro-2605-1.2B-Q8_0.gguf",
)


def _mineru_model_ok():
    """MinerU 模型校验。

    4.5 起模型布局变了：
      · basic 小模型在 home/models/MinerU-4.5_models_onnx（15 个必备文件，
        下载方式是 required_paths，没有 4.4 那种 .mineru_files.json 清单）
      · standard 另用 GGUF（home/models/MinerU2.5-Pro-2605-1.2B-GGUF 两个大文件，可选）
    也兼容旧 4.4 布局（MinerU-4_models_onnx/.mineru_files.json 逐文件对大小）。
    """
    mdir = os.path.join(HERE, "home", "models")
    b45 = os.path.join(mdir, "MinerU-4.5_models_onnx")
    if os.path.isdir(b45):
        bad = []
        for rel in _M45_BASIC:
            p = os.path.join(b45, *rel.split("/"))
            if not os.path.isfile(p):
                bad.append(rel + "(缺失)")
            elif rel.endswith((".onnx", ".zip", ".data")) and os.path.getsize(p) < 1024:
                bad.append(rel + "(大小异常)")
        if bad:
            return False, "4.5 basic 不完整：" + ", ".join(bad[:3])
        gd = os.path.join(mdir, "MinerU2.5-Pro-2605-1.2B-GGUF")
        gmiss = [f for f in _M45_GGUF
                 if not os.path.isfile(os.path.join(gd, f))
                 or os.path.getsize(os.path.join(gd, f)) < 100 * 1024 * 1024]
        if gmiss:
            return True, "4.5 basic %d 文件（标准档 GGUF 未全：%s）" % (
                len(_M45_BASIC), gmiss[0])
        return True, "4.5 basic %d 文件 + GGUF %d 文件" % (
            len(_M45_BASIC), len(_M45_GGUF))
    # ---- 兼容旧 4.4 布局 ----
    base = os.path.join(mdir, "MinerU-4_models_onnx")
    manifest = os.path.join(base, ".mineru_files.json")
    if not os.path.isfile(manifest):
        return False, "缺 MinerU-4.5_models_onnx（也没找到旧的 4.4 模型）"
    try:
        d = json.load(io.open(manifest, encoding="utf-8"))
        files = d.get("files", {})
        bad = []
        for rel, size in files.items():
            p = os.path.join(base, *rel.split("/"))
            if not os.path.isfile(p):
                bad.append(rel + "(缺失)")
            elif int(size) and os.path.getsize(p) != int(size):
                bad.append(rel + "(大小不符)")
        if bad:
            return False, "不完整：" + ", ".join(bad[:3])
        return True, "4.4 旧布局 %d 个文件" % len(files)
    except Exception as exc:
        return False, "清单读不动：%r" % (exc,)


def _detars_model_ok(piiPy):
    """用 detars_pii._FILES 全量校验（v0.1 的 M1：单文件 marker 会误判）。"""
    if not os.path.isfile(piiPy):
        return False, "pii-env 不存在"
    try:
        from detars_pii import _FILES
    except Exception:
        # pii-env 还没装 detars_pii 时只能退回目录内存在性
        base = os.path.join(HERE, "models", "detars-pii")
        if not os.path.isdir(base):
            return False, "模型目录不存在"
        # 至少检查常见的 10 个文件名
        names = ("config.json", "manifest.json", "encoder.onnx",
                 "encoder.onnx.data", "heads.npz", "spm.identity.model",
                 "prompt.json", "prompt.multilingual.json", "LICENSE.md",
                 "build-receipt.json")
        miss = [n for n in names if not os.path.isfile(os.path.join(base, n))]
        if miss:
            return False, "缺 " + ", ".join(miss[:3])
        return True, "10 个文件"
    base = os.path.join(HERE, "models", "detars-pii")
    miss = [f for f in _FILES if not os.path.isfile(os.path.join(base, f))]
    if miss:
        return False, "缺 %d/%d：%s" % (len(miss), len(_FILES), ", ".join(miss[:3]))
    return True, "%d 个文件" % len(_FILES)


print("=" * 56)
print("1/3  文件与目录")
print("=" * 56)

for f in ("desensitize_core.py", "mineru_gui.py", "mineru_core.py",
          "detars_bridge.py", "detars_cli.py", "redact_pdf.py",
          "make_shortcut.py", "make_pii_model.py", "selfcheck.py",
          "卷鉴.bat"):
    check("文件 " + f, os.path.isfile(os.path.join(HERE, f)))

def _find_py(venv, name):
    """运行时解释器位置：venv 布局在 Scripts/ 下；便携版在根下。"""
    for c in (os.path.join(HERE, venv, "Scripts", name),
              os.path.join(HERE, venv, name)):
        if os.path.isfile(c):
            return c
    return None


envPyW = _find_py("env", "pythonw.exe")
envPy = _find_py("env", "python.exe")
piiPy = _find_py("pii-env", "python.exe")

check("目录 env/（python 运行时）", bool(envPyW and envPy))
check("目录 pii-env/（python 运行时）", bool(piiPy))
# 便携版没有 Scripts\mineru.exe（pip console 脚本会嵌死路径），
# 有 python.exe 就能用 python -m mineru.cli.main
check("MinerU CLI 可用（exe 或 python -m）",
      bool(os.path.isfile(os.path.join(HERE, "env", "Scripts", "mineru.exe"))
           or envPy))

m_ok, m_detail = _mineru_model_ok()
check("MinerU 模型", m_ok, m_detail)

print()
print("=" * 56)
print("2/3  两个环境能不能住人")
print("=" * 56)

if envPy and os.path.isfile(envPy):
    ok, out = probe_py(envPy, "import mineru, tkinter; print('ok')")
    check("env: import mineru + tkinter", ok, out if ok else out[:120])
else:
    check("env: import mineru + tkinter", False, "env 不存在")

if piiPy and os.path.isfile(piiPy):
    ok, out = probe_py(piiPy, "import onnxruntime; print(onnxruntime.get_available_providers())")
    check("pii-env: import onnxruntime", ok, out if ok else out[:120])
    ok, out = probe_py(piiPy, "import detars_pii; print('ok')")
    check("pii-env: import detars_pii", ok, out if ok else out[:120])
    # H1：真加载一次 tokenizer —— import detars_pii 只是 import，测不出
    # SentencePiece 的 C++ 层在中文路径下打不开 spm.identity.model 的问题
    d_ok, d_detail = _detars_model_ok(piiPy)
    check("DeTars 模型（全量校验）", d_ok, d_detail)
    if d_ok:
        # 用 detars_bridge 的 ascii_safe_path 拿实际加载路径，再真加载 tokenizer
        load_code = (
            "import sys; sys.path.insert(0, %r);"
            "import detars_bridge as B;"
            "mp = B.MODEL_DIR;"
            "sp = B.ascii_safe_path(mp, is_dir=True);"
            "from sentencepiece import SentencePieceProcessor;"
            "p = sp + r'\\spm.identity.model';"
            "s = SentencePieceProcessor(model_file=p);"
            "print('vocab', s.get_piece_size())"
        ) % (HERE,)
        ok, out = probe_py(piiPy, load_code)
        check("DeTars tokenizer 能加载", ok, out if ok else out[:160])
    else:
        check("DeTars tokenizer 能加载", False, "模型不完整，先补齐")
else:
    check("pii-env: import onnxruntime", False, "pii-env 不存在")
    check("DeTars 模型（全量校验）", False, "pii-env 不存在")
    check("DeTars tokenizer 能加载", False, "pii-env 不存在")

print()
print("=" * 56)
print("3/3  配置与快捷方式")
print("=" * 56)

cfg = os.path.join(HERE, "home", "config.yaml")
if os.path.isfile(cfg):
    t = io.open(cfg, encoding="utf-8", errors="replace").read()
    want = os.path.join(HERE, "home", "models")
    check("config.yaml 的 base_dir 指向本机",
          os.path.normcase(want) in os.path.normcase(t),
          "期望 %s" % want if want not in t else "")
else:
    check("home/config.yaml 存在", False)

# 桌面快捷方式：只检查「存在」，不判断路径对不对
desk_candidates = []
try:
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(0, 0x10, 0, 0, buf) == 0:
        desk_candidates.append(buf.value)
except Exception:
    pass
desk_candidates.append(os.path.join(os.path.expanduser("~"), "Desktop"))
found = any(os.path.isfile(os.path.join(d, "卷鉴.lnk"))
            for d in desk_candidates)
check("桌面快捷方式「卷鉴.lnk」", found)

print()
print("=" * 56)
print("结果：%d 项通过，%d 项失败" % (len(OK), len(BAD)))
if BAD:
    print("失败项：", "、".join(BAD))
    sys.exit(1)
print("全部通过")
