# -*- coding: utf-8 -*-
"""离线版安装/初始化脚本（双击「安装.bat」触发）。

这个包已经把运行时（env/、pii-env/）和模型（home/models、models/detars-pii）
都带全了，所以「安装」只做三件不需要联网的事：

  1. 确定安装位置：当前目录是纯英文路径就原地用；含中文/非 ASCII 就自动
     复制到 %LOCALAPPDATA%\\Programs\\MinerU-Toolbox（SentencePiece 那层
     打不开中文路径下的模型文件，复制到英文目录最省心）
  2. 写 home/config.yaml（base_dir 指向安装后的位置）
  3. 建桌面快捷方式「MinerU 工具箱」，然后启动界面

不需要管理员权限，不需要 Python（用的是包内自带的 env\\python.exe）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def say(msg):
    print(msg, flush=True)


def is_ascii(s):
    return all(ord(c) < 128 for c in s)


def _local_programs():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", "MinerU-Toolbox")


def _find_py(root, name):
    for p in (os.path.join(root, "env", "Scripts", name),
              os.path.join(root, "env", name)):
        if os.path.isfile(p):
            return p
    return os.path.join(root, "env", "Scripts", name)


def _copy_tree(src, dst):
    """整棵复制。优先 robocopy（多线程、可续），失败退回 shutil。"""
    os.makedirs(dst, exist_ok=True)
    try:
        rc = subprocess.call(
            ["robocopy", src, dst, "/E", "/MT:8", "/NFL", "/NDL",
             "/NJH", "/NJS", "/NP", "/R:1", "/W:1"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if rc is not None and rc < 8:
            return True
    except Exception:
        pass
    try:
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return True
    except Exception as exc:
        say("[错误] 复制失败：%r" % (exc,))
        return False


def _write_config(dest):
    import re
    home = os.path.join(dest, "home")
    os.makedirs(home, exist_ok=True)
    cfg = os.path.join(home, "config.yaml")
    want = os.path.join(home, "models").replace("\\", "/")
    t = ""
    if os.path.isfile(cfg):
        try:
            with open(cfg, encoding="utf-8", errors="replace") as f:
                t = f.read()
        except Exception:
            t = ""
    if re.search(r"(?m)^\s*base_dir\s*:", t):
        t = re.sub(r"(?m)^\s*base_dir\s*:.*$", "  base_dir: " + want, t)
    elif re.search(r"(?m)^model\s*:\s*$", t):
        t = re.sub(r"(?m)^(model\s*:\s*)$",
                   lambda m: m.group(1) + "\n  base_dir: " + want, t, count=1)
    else:
        t = t.rstrip("\n")
        t = (t + "\n" if t else "") + "model:\n  base_dir: %s\n" % want
    with open(cfg, "w", encoding="utf-8") as f:
        f.write(t)


def _tighten_home_acl(dest):
    """收紧 home 目录权限，只留本人 / SYSTEM / Administrators 可写。

    MinerU 启动时会校验「凭据配置目录不能被其他用户写入」——放在 C 盘
    AppData 下会继承一些奇怪的 capability SID，或者从 U 盘/下载目录拷过来
    带着宽权限，不收紧的话第一次启动引擎就会报 PermissionError。
    """
    home = os.path.join(dest, "home")
    if not os.path.isdir(home):
        return
    user = "%s\\%s" % (os.environ.get("USERDOMAIN", ""),
                       os.environ.get("USERNAME", ""))
    dn = subprocess.DEVNULL
    try:
        subprocess.call(["icacls", home, "/inheritance:r"],
                        stdout=dn, stderr=dn)
        subprocess.call(["icacls", home, "/grant:r",
                         user + ":(OI)(CI)F",
                         "NT AUTHORITY\\SYSTEM:(OI)(CI)F",
                         "BUILTIN\\Administrators:(OI)(CI)F"],
                        stdout=dn, stderr=dn)
    except Exception:
        pass


def main():
    say("=" * 56)
    say("  MinerU 工具箱 v0.2 · 离线安装")
    say("=" * 56)
    say("")
    say("包所在目录: %s" % HERE)
    if not is_ascii(HERE):
        say("[提示] 这个路径含中文/非 ASCII 字符。")
    say("")

    dest = HERE
    if not is_ascii(HERE):
        dest = _local_programs()
        say("为了避开中文路径问题，将安装到：")
        say("    %s" % dest)
        say("正在复制运行文件（约 4GB，首次需要几分钟）...")
        t0 = time.time()
        if not _copy_tree(HERE, dest):
            say("[错误] 复制失败，请把整个文件夹改到纯英文路径（如 D:\\MinerU-Toolbox）")
            say("       之后直接双击里面的「安装.bat」重试。")
            return 1
        say("复制完成（%.0f 秒）" % (time.time() - t0))
    else:
        say("当前目录是纯英文路径，直接在此安装（不复制文件）。")

    if not is_ascii(dest):
        say("[警告] 安装目录仍含中文，脱敏「模型辅助」会自动把模型复制到")
        say("       %%LOCALAPPDATA%%\\mineru-detars-model 才能用。建议换到英文目录。")

    say("")
    say("[1/3] 写入配置 home/config.yaml ...")
    _tighten_home_acl(dest)
    _write_config(dest)

    say("[2/3] 创建桌面快捷方式 ...")
    py = _find_py(dest, "python.exe")
    if os.path.isfile(py):
        try:
            subprocess.call([py, os.path.join(dest, "make_shortcut.py")],
                            cwd=dest)
        except Exception as exc:
            say("[提示] 建快捷方式失败（不影响使用）：%r" % (exc,))
    else:
        say("[警告] 找不到 %s" % py)

    say("[3/3] 自检 ...")
    pyw = _find_py(dest, "pythonw.exe")
    try:
        rc = subprocess.call([py, os.path.join(dest, "selfcheck.py")], cwd=dest)
    except Exception:
        rc = 0
    if rc != 0:
        say("[提示] 自检有未通过项（见上），可先把提示的那项处理掉。")

    say("")
    say("=" * 56)
    say("  安装完成：%s" % dest)
    say("  以后双击桌面「MinerU 工具箱」即可打开。")
    say("=" * 56)

    if "--no-launch" not in sys.argv:
        if os.path.isfile(pyw) and os.path.isfile(os.path.join(dest, "mineru_gui.py")):
            try:
                subprocess.Popen([pyw, os.path.join(dest, "mineru_gui.py")],
                                 cwd=dest)
                say("已启动界面。")
            except Exception as exc:
                say("启动界面失败：%r" % (exc,))
        else:
            say("没找到界面程序，请双击桌面快捷方式重试。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
