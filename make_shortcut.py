# -*- coding: utf-8 -*-
"""
在桌面创建「卷见」快捷方式
=================================
直接指向 pythonw.exe，无控制台黑框，可自定义图标。
用 Windows Script Host 的 COM 接口（WScript.Shell）创建，无需第三方库。

B3-2：路径全部参数化（``build_spec`` + 命令行参数），PowerShell 脚本改用
``-EncodedCommand``（UTF-16LE + Base64）传递，避免中文/单引号/特殊字符路径
在命令行上被拆坏。
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import subprocess
import sys

# 本文件默认就在工具箱根目录下（与 main.py / juanjian.ico / env/ 同级）；
# 可用 --root 指定别的安装根目录。
_ROOT = os.path.dirname(os.path.abspath(__file__))


def _desktop_dir():
    """当前用户的"桌面"目录 —— 必须考虑 OneDrive 重定向 / 改到别的盘。

    用 SHGetFolderPathW(CSIDL_DESKTOPDIRECTORY) 而不是 os.path.expanduser("~")
    + "Desktop"：用户如果把桌面移到了 D: 盘或 OneDrive，后者会指错地方，
    快捷方式就建到看不见的旧目录里去了。
    """
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x10
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x10, 0, 0, buf) == 0:
            return buf.value
    except Exception:  # 兜底：非关键失败忽略
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def _find_pythonw(root=None):
    """找 GUI 用的 pythonw.exe。

    两种布局：venv 是 env/Scripts/pythonw.exe；便携版（离线包）是 env/pythonw.exe。
    """
    root = os.path.abspath(root or _ROOT)
    for cand in (os.path.join(root, "env", "Scripts", "pythonw.exe"),
                 os.path.join(root, "env", "pythonw.exe")):
        if os.path.isfile(cand):
            return cand
    return os.path.join(root, "env", "Scripts", "pythonw.exe")


def build_spec(root=None, desktop=None, pythonw=None, lnk_name="卷见.lnk",
               icon=None):
    """汇总快捷方式所需路径（全部可参数化，便于测试与非默认安装目录）。"""
    root = os.path.abspath(root or _ROOT)
    gui = os.path.join(root, "main.py")
    target = pythonw or _find_pythonw(root)
    icon_path = icon or os.path.join(root, "juanjian.ico")
    desk = desktop or _desktop_dir()
    return {
        "root": root,
        "gui": gui,
        "target": target,
        "args": '"%s"' % gui,
        "workdir": root,
        "icon": icon_path,
        "desktop": desk,
        "lnk": os.path.join(desk, lnk_name),
    }


def _psq(value):
    """PowerShell 单引号字符串字面量：单引号需双写，避免路径里的引号截断命令。"""
    return "'" + str(value).replace("'", "''") + "'"


def build_ps_script(spec):
    """生成创建快捷方式的 PowerShell 脚本文本（从 spec 取值，不拼命令行）。"""
    icon_ok = os.path.isfile(spec["icon"])
    icon_ref = spec["icon"] if icon_ok else spec["target"]
    return (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$s = $w.CreateShortcut({_psq(spec['lnk'])}); "
        f"$s.TargetPath = {_psq(spec['target'])}; "
        f"$s.Arguments = {_psq(spec['args'])}; "
        f"$s.WorkingDirectory = {_psq(spec['workdir'])}; "
        f"$s.IconLocation = {_psq(icon_ref + ',0')}; "
        f"$s.Description = {_psq('卷见 — 本地卷宗解析与脱敏')}; "
        "$s.WindowStyle = 1; "
        "$s.Save(); "
        "Write-Output 'OK'"
    )


def encode_ps(script):
    """PowerShell -EncodedCommand 需要 UTF-16LE 再 Base64。"""
    return base64.b64encode(str(script).encode("utf-16le")).decode("ascii")


def run_ps_script(script, runner=subprocess.run, timeout=120):
    """用 -EncodedCommand 执行 PowerShell 脚本，返回 CompletedProcess。"""
    enc = encode_ps(script)
    return runner(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout)


def make_ico(path):
    """生成一个简单图标：圆角方块 + 白色「卷」，避免依赖外部素材"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Pillow 不可用，跳过图标生成")
        return False

    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = 256
    img = Image.new("RGBA", (base, base), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # 背景：靛蓝圆角方块（v0.2「云白 Indigo」主色）
    d.rounded_rectangle([8, 8, base - 8, base - 8], radius=56, fill=(79, 70, 229, 255))
    # 右上角一颗浅色小圆点（和界面里的品牌块一致）
    d.ellipse([168, 34, 216, 82], fill=(150, 148, 246, 255))

    # 白色「卷」字（品牌字）
    letter = "卷"
    font = None
    for cand in (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc",
                 r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\arialbd.ttf"):
        if os.path.exists(cand):
            try:
                font = ImageFont.truetype(cand, 132)
                break
            except Exception:  # 兜底：失败时走默认分支（返回/继续）
                continue
    if font:
        bb = d.textbbox((0, 0), letter, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        d.text(((base - tw) / 2 - bb[0], (base - th) / 2 - bb[1]),
               letter, font=font, fill=(255, 255, 255, 255))
    else:
        d.polygon([(70, 190), (105, 80), (128, 150), (151, 80), (186, 190)],
                  fill=(255, 255, 255, 255))

    img.save(path, format="ICO", sizes=[(s, s) for s in sizes])
    return True


def create_shortcut(spec, runner=subprocess.run):
    """按 spec 调 PowerShell 创建快捷方式；返回 (成功?, 详情文本)。"""
    script = build_ps_script(spec)
    r = run_ps_script(script, runner=runner)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if out:
        print("stdout:", out)
    if err:
        print("stderr:", err[:400])
    ok = os.path.exists(spec["lnk"])
    print("快捷方式存在:", ok)
    return ok, (out + ("\n" + err if err else "")).strip()


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="在桌面创建「卷见」快捷方式")
    ap.add_argument("--root", default=None, help="安装根目录（默认本文件所在目录）")
    ap.add_argument("--desktop-dir", default=None, help="桌面目录（默认当前用户桌面）")
    ap.add_argument("--lnk-name", default="卷见.lnk", help="快捷方式文件名")
    ap.add_argument("--pythonw", default=None, help="pythonw.exe 路径（默认按 root 推导）")
    ap.add_argument("--icon", default=None, help="图标路径（默认 <root>/juanjian.ico）")
    ap.add_argument("--dry-run", action="store_true", help="只打印 spec 与脚本摘要，不执行")
    args = ap.parse_args(argv)
    spec = build_spec(root=args.root, desktop=args.desktop_dir, pythonw=args.pythonw,
                      lnk_name=args.lnk_name, icon=args.icon)
    if not os.path.exists(spec["target"]):
        print("找不到:", spec["target"])
        return 1
    if not os.path.exists(spec["gui"]):
        print("找不到:", spec["gui"])
        return 1

    icon_ok = os.path.exists(spec["icon"])
    if not icon_ok and not args.dry_run:
        icon_ok = make_ico(spec["icon"])
    print("图标:", spec["icon"] if icon_ok else "未生成（用默认图标）")

    script = build_ps_script(spec)
    if args.dry_run:
        print(json.dumps({"spec": spec, "ps_len": len(script),
                          "encoded_len": len(encode_ps(script))},
                         ensure_ascii=False, indent=2))
        return 0
    ok, _detail = create_shortcut(spec)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
