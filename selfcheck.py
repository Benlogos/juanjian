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
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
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
    except (OSError, subprocess.SubprocessError) as exc:  # 兜底：失败时走默认分支（返回/继续）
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
    except (OSError, ValueError, TypeError) as exc:  # 兜底：失败时走默认分支（返回/继续）
        return False, "清单读不动：%r" % (exc,)


def _detars_model_ok(piiPy):
    """用 detars_pii._FILES 全量校验（v0.1 的 M1：单文件 marker 会误判）。"""
    if not os.path.isfile(piiPy):
        return False, "pii-env 不存在"
    try:
        from detars_pii import _FILES
    except ImportError:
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
print("1/4  文件与目录")
print("=" * 56)

for f in ("desensitize_core.py", "mineru_core.py", "paths.py",
          "fsutil.py", "version.py", "main.py",
          "detars_bridge.py", "detars_cli.py", "redact_pdf.py",
          "make_shortcut.py", "make_pii_model.py", "selfcheck.py",
          "卷见.bat"):
    check("文件 " + f, os.path.isfile(os.path.join(HERE, f)))
check("复核台模块", all(os.path.isfile(os.path.join(HERE, f)) for f in (
    "entity_resolution.py", "case_adapter.py", "review_controller.py",
    "review_recall.py", "review_export.py", "review_recorder.py",
    "ocr_review.py", "ocr_reader.py",
    "ocr_layout.py", "redact_scan.py",
    "activity_log.py", "secure_store.py", "page_cache.py",
    "quickfind.py")))
# 第二轮审查：默认界面已迁到 Qt，自检清单不能还是 Tk 时代那份
check("Qt 界面（ui_qt/）", all(os.path.isfile(os.path.join(HERE, f)) for f in (
    "ui_qt/__init__.py", "ui_qt/app.py", "ui_qt/main_window.py", "ui_qt/theme.py",
    "ui_qt/preview.py", "ui_qt/dialogs.py", "ui_qt/ocr_review.py",
    "ui_qt/entity_review.py", "ui_qt/quickfind.py", "ui_qt/pdf_redact_dialog.py")))
check("服务层（juanjian_app/）", all(os.path.isfile(os.path.join(HERE, f)) for f in (
    "juanjian_app/__init__.py", "juanjian_app/config.py", "juanjian_app/lifecycle.py",
    "juanjian_app/desens_service.py", "juanjian_app/parse_service.py",
    "juanjian_app/selfcheck_service.py", "juanjian_app/tool_windows.py",
    "juanjian_app/single_instance.py", "juanjian_app/manual_rules.py",
    "juanjian_app/detars_service.py", "juanjian_app/engine_service.py")))
check("Qt 工具入口（*_qt.py）", all(os.path.isfile(os.path.join(HERE, f)) for f in (
    "ocr_review_qt.py", "entity_review_qt.py", "quickfind_qt.py")))
check("资源与许可（assets/icons、licenses）", all(os.path.isdir(os.path.join(HERE, f)) for f in (
    "assets/icons", "licenses")))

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
print("2/4  两个环境能不能住人")
print("=" * 56)

if envPy and os.path.isfile(envPy):
    ok, out = probe_py(envPy, "import mineru, tkinter; print('ok')")
    check("env: import mineru + tkinter", ok, out if ok else out[:120])
    # 默认界面是 Qt：PySide6 可 import + 平台插件在位 + 真能建窗口
    ok, out = probe_py(
        envPy,
        "import PySide6, PySide6.QtCore, PySide6.QtWidgets, PySide6.QtSvg; "
        "print(PySide6.__version__)")
    check("env: import PySide6（Qt 默认界面）", ok, out if ok else out[:120])
    _env_dir = os.path.dirname(envPy or "")
    if os.path.basename(_env_dir).lower() == "scripts":
        _env_dir = os.path.dirname(_env_dir)
    _qt_plugins = os.path.join(_env_dir, "Lib", "site-packages", "PySide6", "plugins")
    _plat = os.path.join(_qt_plugins, "platforms", "qwindows.dll")
    check("env: Qt 平台插件 qwindows.dll", os.path.isfile(_plat), "" if os.path.isfile(_plat) else _plat)
    ok, out = probe_py(
        envPy,
        "import os; os.environ.setdefault('QT_QPA_PLATFORM', "
        "'windows' if os.name == 'nt' else 'offscreen'); "
        "from PySide6 import QtWidgets; app = QtWidgets.QApplication(['selfcheck']); "
        "w = QtWidgets.QWidget(); w.show(); app.processEvents(); print('ok')")
    check("env: Qt 能建窗口（平台插件可用）", ok and out == "ok", out[:120] if out else "")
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

print("=" * 56)
print("3/4  依赖锁与发布矩阵（B3-8）")
print("=" * 56)

CHECK_HASHES = "--check-hashes" in sys.argv
sys.path.insert(0, os.path.join(HERE, "tools"))
try:
    import make_release_matrix as _M  # noqa: E402
except ImportError as _exc:  # tools/ 缺失时优雅降级
    _M = None
    print("  [提示] 载入 tools/make_release_matrix.py 失败：%r" % (_exc,))

_matrix_path = os.path.join(HERE, "release_matrix.json")
_matrix = None
if os.path.isfile(_matrix_path):
    try:
        _matrix = json.load(io.open(_matrix_path, encoding="utf-8"))
    except (OSError, ValueError):  # 兜底：异常降级，继续后续流程
        _matrix = None
check("发布矩阵 release_matrix.json", isinstance(_matrix, dict) and _matrix.get("schema") == 1)

if _M is None or _matrix is None:
    for _name in ("矩阵版本 == version.py", "锁文件 SHA-256 == 矩阵", "模型清单 SHA-256 == 矩阵",
                  "直接依赖清单 == 矩阵", "MinerU 模型清单覆盖自检清单",
                  "env: 直接依赖 == 矩阵", "env: Python 版本 == 矩阵（同 major.minor 系列）",
                  "env: 已装 == 锁文件",
                  "env: onnxruntime provider == 矩阵", "env: pip check",
                  "pii-env: 直接依赖 == 矩阵", "pii-env: Python 版本 == 矩阵（同 major.minor 系列）",
                  "pii-env: 已装 == 锁文件",
                  "pii-env: onnxruntime provider == 矩阵", "pii-env: pip check"):
        check(_name, False, "缺发布矩阵或 tools 工具")
else:
    _ver = ""
    try:
        _vpath = os.path.join(HERE, "version.py")
        import re as _re
        _ver = _re.search(r'__version__\s*=\s*["\']([^"\']+)["\']',
                          io.open(_vpath, encoding="utf-8").read()).group(1)
    except (OSError, ValueError, TypeError):  # 兜底：异常降级，继续后续流程
        _ver = ""
    check("矩阵版本 == version.py", _matrix.get("juanjian_version") == _ver,
          "矩阵=%s version.py=%s" % (_matrix.get("juanjian_version"), _ver))

    _issues = _M.static_issues(HERE, _matrix)
    _lock_bad = [i for i in _issues if i["path"].endswith(".lock.txt")]
    check("锁文件 SHA-256 == 矩阵", not _lock_bad,
          "; ".join(i["reason"] for i in _lock_bad[:2]))
    _manifest_bad = [i for i in _issues if i["path"].endswith("_sha256.json")]
    check("模型清单 SHA-256 == 矩阵", not _manifest_bad,
          "; ".join(i["reason"] for i in _manifest_bad[:2]))
    _req_bad = [i for i in _issues if i["path"] in ("requirements-env.txt", "requirements-pii.txt")]
    check("直接依赖清单 == 矩阵", not _req_bad,
          "; ".join(i["reason"] for i in _req_bad[:2]))

    # 自检内置的 MinerU 必备清单必须被模型 SHA-256 清单覆盖（防止清单漏项/过期）
    _m45_expected = {"MinerU-4.5_models_onnx/" + r for r in _M45_BASIC} | \
                    {"MinerU2.5-Pro-2605-1.2B-GGUF/" + r for r in _M45_GGUF}
    _m45_got = set()
    try:
        _m45_got = set(json.load(io.open(
            os.path.join(HERE, "tools", "mineru_sha256.json"), encoding="utf-8")).get("files") or {})
    except (OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    _m45_missing = sorted(_m45_expected - _m45_got)
    check("MinerU 模型清单覆盖自检清单", not _m45_missing,
          ("漏 %d 项：%s" % (len(_m45_missing), _m45_missing[0])) if _m45_missing else "")

    for _env, _py in (("env", envPy), ("pii-env", piiPy)):
        _info = (_matrix.get("environments") or {}).get(_env) or {}
        if not _py or not os.path.isfile(_py):
            for _n in ("直接依赖 == 矩阵", "Python 版本 == 矩阵（同 major.minor 系列）", "已装 == 锁文件",
                       "onnxruntime provider == 矩阵", "pip check"):
                check("%s: %s" % (_env, _n), False, "%s 不存在" % _env)
            continue
        try:
            _probe = _M.probe_env(_py)
        except Exception as _exc:  # 兜底：异常降级，继续后续流程
            for _n in ("直接依赖 == 矩阵", "Python 版本 == 矩阵（同 major.minor 系列）", "已装 == 锁文件",
                       "onnxruntime provider == 矩阵", "pip check"):
                check("%s: %s" % (_env, _n), False, "探测失败：%r" % (_exc,))
            continue
        _inst = {_M.canonical(k): v for k, v in (_probe.get("installed") or {}).items()}
        _direct = _info.get("direct") or {}
        _dd = ["%s 期望 %s 实际 %s" % (n, v, _inst.get(_M.canonical(n), "缺失"))
               for n, v in _direct.items() if _inst.get(_M.canonical(n)) != v]
        check("%s: 直接依赖 == 矩阵" % _env, not _dd, "; ".join(_dd[:3]))
        _want_py = _info.get("python")
        _got_py = _probe.get("python")
        check("%s: Python 版本 == 矩阵（同 major.minor 系列）" % _env,
              bool(_M.python_series(_want_py)) and _M.python_series(_want_py) == _M.python_series(_got_py),
              "期望 %s.x 实际 %s" % (_M.python_series(_want_py), _got_py))
        _lock_path = os.path.join(HERE, _info.get("lock") or "")
        _lock = _M.read_pins(_lock_path) if _info.get("lock") and os.path.isfile(_lock_path) else {}
        _lock_norm = {_M.canonical(k): v for k, v in _lock.items()}
        _inst_norm = {k: v for k, v in _inst.items() if k not in ("pip", "setuptools", "wheel")}
        _lbad = ["%s 期望 %s 实际 %s" % (k, _lock_norm.get(k), _inst_norm.get(k))
                 for k in sorted(set(_lock_norm) | set(_inst_norm))
                 if _lock_norm.get(k) != _inst_norm.get(k)]
        check("%s: 已装 == 锁文件" % _env, not _lbad,
              ("%d 个包不一致：%s" % (len(_lbad), _lbad[0])) if _lbad else "（%d 包）" % len(_lock_norm))
        _ort = _info.get("onnxruntime") or {}
        _ort_ok = (_probe.get("providers") == _ort.get("providers")
                   and _probe.get("ort_module") == _ort.get("module_version")
                   and _inst.get(_M.canonical(_ort.get("distribution", ""))) == _ort.get("version"))
        check("%s: onnxruntime provider == 矩阵" % _env, _ort_ok,
              "" if _ort_ok else "期望 %s/%s 实际 %s/%s" % (
                  _ort.get("module_version"), _ort.get("providers"),
                  _probe.get("ort_module"), _probe.get("providers")))
        check("%s: pip check" % _env, _probe.get("pip_check") == "ok",
              "" if _probe.get("pip_check") == "ok" else "存在依赖冲突（pip check 非 0）")

if CHECK_HASHES:
    try:
        import verify_models as _VM
        _hbad = _VM.verify("mineru", HERE) + _VM.verify("detars", HERE)
        check("模型文件 SHA-256 全量校验（--check-hashes）", not _hbad,
              ("%d 项不一致：%s" % (len(_hbad), _hbad[0]["path"])) if _hbad else "17+10 文件")
    except (ImportError, OSError) as _exc:  # 兜底：异常降级，继续后续流程
        check("模型文件 SHA-256 全量校验（--check-hashes）", False, repr(_exc))

print()
print("=" * 56)
print("4/4  配置与快捷方式")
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
except (ImportError, OSError, AttributeError):  # 兜底：非关键失败忽略
    pass
desk_candidates.append(os.path.join(os.path.expanduser("~"), "Desktop"))
found = any(os.path.isfile(os.path.join(d, "卷见.lnk"))
            for d in desk_candidates)
check("桌面快捷方式「卷见.lnk」", found)

print()
print("=" * 56)
print("结果：%d 项通过，%d 项失败" % (len(OK), len(BAD)))
if BAD:
    print("失败项：", "、".join(BAD))
    sys.exit(1)
print("全部通过")
