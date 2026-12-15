# -*- coding: utf-8 -*-
"""自检：装完之后一句命令告诉你「差什么」。
用法（在项目根目录）：
    env\\Scripts\\python.exe selfcheck.py

分三块：
  1. 文件齐不齐（代码、两个 venv、模型）
  2. 两个环境能不能 import 关键包
  3. 桌面快捷方式、config.yaml 是否正确
"""
from __future__ import annotations

import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OK, BAD = [], []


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


def probe_py(py, code, timeout=60):
    """在指定解释器里跑一句，返回 (ok, stdout)。不能用 capture_output 时退回。"""
    try:
        r = subprocess.run([py, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode == 0, (r.stdout or "").strip()
    except Exception as exc:
        return False, repr(exc)


print("=" * 56)
print("1/3  文件与目录")
print("=" * 56)

for f in ("desensitize_core.py", "mineru_gui.py", "mineru_core.py",
          "detars_bridge.py", "detars_cli.py", "redact_pdf.py",
          "make_shortcut.py", "selfcheck.py",
          "MinerU工具箱.bat"):
    check("文件 " + f, os.path.isfile(os.path.join(HERE, f)))

check("目录 env/", has_env("env", "Scripts", "pythonw.exe"))
check("目录 pii-env/", has_env("pii-env", "Scripts", "python.exe"))
check("env 有 mineru.exe", os.path.isfile(os.path.join(
    HERE, "env", "Scripts", "mineru.exe")))
check("MinerU 模型", os.path.isfile(os.path.join(
    HERE, "home", "models", "MinerU-4_models_onnx", ".mineru_files.json")))
check("DeTars 模型", os.path.isfile(os.path.join(
    HERE, "models", "detars-pii", "encoder.onnx.data")))

print()
print("=" * 56)
print("2/3  两个环境能不能住人")
print("=" * 56)

envPy = os.path.join(HERE, "env", "Scripts", "python.exe")
piiPy = os.path.join(HERE, "pii-env", "Scripts", "python.exe")

if os.path.isfile(envPy):
    ok, out = probe_py(envPy, "import mineru, tkinter; print('ok')")
    check("env: import mineru + tkinter", ok, out if ok else out[:120])
else:
    check("env: import mineru + tkinter", False, "env 不存在")

if os.path.isfile(piiPy):
    ok, out = probe_py(piiPy, "import onnxruntime; print(onnxruntime.get_available_providers())")
    check("pii-env: import onnxruntime", ok, out if ok else out[:120])
    ok, out = probe_py(piiPy, "import detars_pii; print('ok')")
    check("pii-env: import detars_pii", ok, out if ok else out[:120])
else:
    check("pii-env: import onnxruntime", False, "pii-env 不存在")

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
found = any(os.path.isfile(os.path.join(d, "MinerU 工具箱.lnk"))
            for d in desk_candidates)
check("桌面快捷方式「MinerU 工具箱.lnk」", found)

print()
print("=" * 56)
print("结果：%d 项通过，%d 项失败" % (len(OK), len(BAD)))
if BAD:
    print("失败项：", "、".join(BAD))
    sys.exit(1)
print("全部通过 ✅")
