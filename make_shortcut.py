# -*- coding: utf-8 -*-
"""
在桌面创建「卷鉴」快捷方式
=================================
直接指向 pythonw.exe，无控制台黑框，可自定义图标。
用 Windows Script Host 的 COM 接口（WScript.Shell）创建，无需第三方库。
"""

import ctypes
import os
import subprocess
import sys

# 【2026-12 便携化】全部路径运行时推导，不再写死 O:\。
# 本文件就在工具箱根目录下（与 mineru_gui.py / juanjian.ico / env/ 同级）。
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
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


DESKTOP = _desktop_dir()


def _find_pythonw():
    """找 GUI 用的 pythonw.exe。

    两种布局：venv 是 env/Scripts/pythonw.exe；便携版（离线包）是 env/pythonw.exe。
    """
    for cand in (os.path.join(_ROOT, "env", "Scripts", "pythonw.exe"),
                 os.path.join(_ROOT, "env", "pythonw.exe")):
        if os.path.isfile(cand):
            return cand
    return os.path.join(_ROOT, "env", "Scripts", "pythonw.exe")


TARGET = _find_pythonw()
ARGS = '"%s"' % os.path.join(_ROOT, "mineru_gui.py")
WORKDIR = _ROOT
ICON = os.path.join(_ROOT, "juanjian.ico")
LNK = os.path.join(DESKTOP, "卷鉴.lnk")


def make_ico(path):
    """生成一个简单图标：圆角方块 + 白色 M，避免依赖外部素材"""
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
            except Exception:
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


def main():
    if not os.path.exists(TARGET):
        print("找不到:", TARGET)
        return 1
    gui = os.path.join(_ROOT, "mineru_gui.py")
    if not os.path.exists(gui):
        print("找不到:", gui)
        return 1

    icon_ok = False
    if not os.path.exists(ICON):
        icon_ok = make_ico(ICON)
    else:
        icon_ok = True
    print("图标:", ICON if icon_ok else "未生成（用默认图标）")

    icon_ref = ICON if icon_ok else TARGET

    # 用 PowerShell 的 COM 创建快捷方式（不涉及动态编译，安全）
    ps = (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$s = $w.CreateShortcut('{LNK}'); "
        f"$s.TargetPath = '{TARGET}'; "
        f"$s.Arguments = '{ARGS}'; "
        f"$s.WorkingDirectory = '{WORKDIR}'; "
        f"$s.IconLocation = '{icon_ref},0'; "
        "$s.Description = '卷鉴 — 本地卷宗解析与脱敏'; "
        "$s.WindowStyle = 1; "
        "$s.Save(); "
        "Write-Output 'OK'"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    print("stdout:", (r.stdout or "").strip())
    if r.stderr:
        print("stderr:", (r.stderr or "").strip()[:400])
    print("快捷方式存在:", os.path.exists(LNK))
    return 0 if os.path.exists(LNK) else 1


if __name__ == "__main__":
    sys.exit(main())
