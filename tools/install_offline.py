# -*- coding: utf-8 -*-
"""离线版安装/初始化脚本（双击「安装.bat」触发）。

这个包已经把运行时（env/、pii-env/）和模型（home/models、models/detars-pii）
都带全了，所以「安装」只做三件不需要联网的事：

  1. 确定安装位置：当前目录是纯英文路径就原地用；含中文/非 ASCII 就自动
     复制到 %LOCALAPPDATA%\\Programs\\JuanJian（SentencePiece 那层
     打不开中文路径下的模型文件，复制到英文目录最省心）
  2. 写 home/config.yaml（base_dir 指向安装后的位置）
  3. 建桌面快捷方式「卷见」，然后启动界面

不需要管理员权限，不需要 Python（用的是包内自带的 env\\python.exe）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
try:
    import version
except ImportError:  # 兜底：异常降级，继续后续流程
    version = None

#: 顶层真白名单（第二轮审查 P1-11）：只复制这些目录，其余一概不带。
#: 开发/测试/运行产物（eval/_backup/_rt/output/tests/tools/blobs/任意未知目录）都不在里面。
_TOP_ALLOW_DIRS = {"assets", "juanjian_app", "licenses", "ui_qt",
                   "env", "pii-env", "models", "home"}
#: 顶层允许复制的散文件（逐文件名匹配；仍会过一遍敏感名过滤）
_TOP_ALLOW_FILE_PATTERNS = ("*.py", "*.bat", "*.cmd", "*.ps1", "*.ico", "*.toml",
                            "*.txt", "*.md", "release_matrix.json")
#: 任意层级不复制/不复核放行的敏感目录名
_SENSITIVE_DIRS = {"速查", "导出", "待复核导出", "复核", "校阅"}
#: 敏感文件名模式（含原文/个人信息的运行时产物）
_SENSITIVE_PATTERNS = ("*实体映射.json", "*敏感映射.md", "OCR校阅记录.json", "OCR校阅报告.json",
                       "导出清单.json", "操作记录.jsonl", "workbench_state.json",
                       "quickfind_state.json", "events.jsonl", "*.gold.json",
                       "*.脱敏-*.md", "*.脱敏说明-*.md", "*.标注.md", "*.标注说明.md",
                       "校阅收藏页签.json", "索引.sqlite", "user_keep.txt",
                       "*.detars.json", "*.detars.json.part.jsonl", "*.part.jsonl",
                       "*.detars.json.progress", "OCR校正稿.md")
#: home/ 只带模型与白名单配置（不允许任何运行现场/缓存一起走）
_HOME_ALLOW_FILES = ("config.yaml", "界面设置.json", "保护设置.json", "gui.json")
_HOME_ALLOW_DIRS = ("models",)
#: 覆盖安装前备份的配置/个人数据（相对 dest；不存在就跳过）
_BACKUP_FILES = ("home/config.yaml", "home/界面设置.json", "home/保护设置.json",
                 "home/gui.json", "home/output_dir.txt", "home/操作记录.jsonl",
                 "home/workbench_state.json", "user_keep.txt")


def _is_sensitive_name(name: str) -> bool:
    import fnmatch
    return any(fnmatch.fnmatch(name, pat) for pat in _SENSITIVE_PATTERNS)


def _backup_existing(dest: str):
    """覆盖安装前把旧的配置/个人数据备份到 <dest>/_安装备份_<ts>/；返回备份目录或 None。"""
    if not dest or not os.path.isdir(dest):
        return None
    if os.path.normcase(os.path.abspath(dest)) == os.path.normcase(os.path.abspath(HERE)):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(dest, "_安装备份_" + stamp)
    copied = 0
    for rel in _BACKUP_FILES:
        src = os.path.join(dest, rel)
        if os.path.isfile(src):
            dst = os.path.join(bdir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                shutil.copy2(src, dst)
                copied += 1
            except OSError:
                pass
    return bdir if copied else None


def say(msg):
    print(msg, flush=True)


def is_ascii(s):
    return all(ord(c) < 128 for c in s)


def _local_programs():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", "JuanJian")


def _find_py(root, name):
    for p in (os.path.join(root, "env", "Scripts", name),
              os.path.join(root, "env", name)):
        if os.path.isfile(p):
            return p
    return os.path.join(root, "env", "Scripts", name)


def _copy_one_dir(s, d):
    """复制一个允许目录（排除敏感目录/文件与 __pycache__）；返回是否成功。"""
    xd = sorted(_SENSITIVE_DIRS) + ["__pycache__"]
    xf = list(_SENSITIVE_PATTERNS)
    try:
        args = ["robocopy", s, d, "/E", "/MT:8", "/NFL", "/NDL",
                "/NJH", "/NJS", "/NP", "/R:1", "/W:1", "/XD"] + xd + ["/XF"] + xf
        rc = subprocess.call(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if rc is not None and rc < 8:
            return True
    except (OSError, subprocess.SubprocessError):  # 兜底：非关键失败忽略
        pass

    def _ignore(folder, names):
        return [n for n in names
                if n in _SENSITIVE_DIRS or _is_sensitive_name(n) or n == "__pycache__"]

    try:
        shutil.copytree(s, d, dirs_exist_ok=True, ignore=_ignore)
        return True
    except OSError as exc:  # 兜底：异常降级，继续后续流程
        say("[错误] 复制 %s 失败：%r" % (s, exc))
        return False


def _copy_home(src_home, dst_home):
    """home/ 只复制 models 子树与白名单配置文件（运行现场/缓存一律不带）。"""
    os.makedirs(dst_home, exist_ok=True)
    ok = True
    for name in os.listdir(src_home):
        s = os.path.join(src_home, name)
        d = os.path.join(dst_home, name)
        if os.path.isdir(s):
            if name in _HOME_ALLOW_DIRS:
                ok = _copy_one_dir(s, d) and ok
            continue
        if name in _HOME_ALLOW_FILES and not _is_sensitive_name(name):
            try:
                shutil.copy2(s, d)
            except OSError as exc:
                say("[错误] 复制 home/%s 失败：%r" % (name, exc))
                ok = False
    return ok


def _copy_tree(src, dst):
    """按**顶层白名单**复制运行所需内容（第二轮审查 P1-11 改为真白名单）。

    只复制 _TOP_ALLOW_DIRS 里的目录与 _TOP_ALLOW_FILE_PATTERNS 命中的根文件；
    home/ 再收一道（只带 models + 白名单配置）。复制后复核：目标里只要还出现
    敏感产物，就判失败返回 False（不再是只 warn 一下）。
    """
    import fnmatch
    os.makedirs(dst, exist_ok=True)
    entries = []
    for name in sorted(os.listdir(src)):
        s = os.path.join(src, name)
        if os.path.isdir(s):
            if name in _TOP_ALLOW_DIRS:
                entries.append(name)
            continue
        if any(fnmatch.fnmatch(name, pat) for pat in _TOP_ALLOW_FILE_PATTERNS) \
                and not _is_sensitive_name(name):
            entries.append(name)
    if not entries:
        say("[错误] 源目录里没有可复制的内容：%s" % src)
        return False
    ok_all = True
    for name in entries:
        s = os.path.join(src, name)
        d = os.path.join(dst, name)
        if os.path.isfile(s):
            try:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
            except OSError as exc:
                say("[错误] 复制 %s 失败：%r" % (name, exc))
                ok_all = False
            continue
        if name == "home":
            ok_all = _copy_home(s, d) and ok_all
            continue
        ok_all = _copy_one_dir(s, d) and ok_all

    # 复制后复核：dest 里出现任何敏感产物/越界目录 → 直接失败（返回非 0）
    bad = []
    for cur, dirs, files in os.walk(dst):
        parts = cur.split(os.sep)
        if any(part.startswith("_安装备份_") for part in parts):
            continue
        for dn in list(dirs):
            if dn in _SENSITIVE_DIRS:
                bad.append(os.path.join(cur, dn))
        for fn in files:
            if _is_sensitive_name(fn):
                bad.append(os.path.join(cur, fn))
    if bad:
        say("[错误] 安装目录里发现 %d 个敏感产物路径，已中止（请检查目标目录是否残留旧文件）：%s"
            % (len(bad), bad[0]))
        return False
    return ok_all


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
        except OSError:  # 兜底：保存/写入失败不阻断主流程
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
    except (OSError, subprocess.SubprocessError):  # 兜底：非关键失败忽略
        pass


def main():
    ver = getattr(version, "__version__", "") if version else ""
    say("=" * 56)
    say("  卷见 %s · 离线安装" % ver)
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
        say("正在复制运行文件（约 4.3GB，首次需要几分钟）...")
        t0 = time.time()
        if not _copy_tree(HERE, dest):
            say("[错误] 复制失败，请把整个文件夹改到纯英文路径（如 D:\\JuanJian）")
            say("       之后直接双击里面的「安装.bat」重试。")
            return 1
        say("复制完成（%.0f 秒）" % (time.time() - t0))
    else:
        say("当前目录是纯英文路径，直接在此安装（不复制文件）。")

    # 覆盖安装前总是备份旧配置/个人数据（含 ASCII 原地安装；原地安装无旧文件时跳过）
    bak = _backup_existing(dest)
    if bak:
        say("已把旧的配置/设置备份到：%s" % bak)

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
        except (OSError, subprocess.SubprocessError) as exc:  # 兜底：异常降级，继续后续流程
            say("[提示] 建快捷方式失败（不影响使用）：%r" % (exc,))
    else:
        say("[警告] 找不到 %s" % py)

    say("[3/3] 自检 ...")
    pyw = _find_py(dest, "pythonw.exe")
    try:
        rc = subprocess.call([py, os.path.join(dest, "selfcheck.py")], cwd=dest)
    except (OSError, subprocess.SubprocessError) as exc:  # 兜底：异常降级，继续后续流程
        say("[错误] 自检没能运行：%r" % (exc,))
        rc = 1
    if rc != 0:
        say("[错误] 自检有未通过项（退出码 %d，见上）。请先处理后再使用。" % rc)
        return rc

    say("")
    say("=" * 56)
    say("  安装完成：%s" % dest)
    say("  以后双击桌面「卷见」即可打开。")
    say("=" * 56)

    if "--no-launch" not in sys.argv:
        entry = os.path.join(dest, "main.py")
        if os.path.isfile(pyw) and os.path.isfile(entry):
            try:
                subprocess.Popen([pyw, entry], cwd=dest)
                say("已启动界面。")
            except (OSError, subprocess.SubprocessError) as exc:  # 兜底：异常降级，继续后续流程
                say("启动界面失败：%r" % (exc,))
        else:
            say("没找到界面程序（main.py），请双击桌面快捷方式重试。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
