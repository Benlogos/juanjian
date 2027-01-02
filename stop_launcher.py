# -*- coding: utf-8 -*-
"""
MinerU 本地解析引擎停止器（命令行入口）
=====================================
由桌面的「卷见」快捷方式调用，也可在项目根目录直接运行：
    env\\Scripts\\python.exe stop_launcher.py

停启逻辑全部集中在 mineru_core.py，本文件只负责命令行输出排版，
避免和 GUI 面板出现两套行为不一致的实现。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mineru_core as core

if not sys.stdout.isatty():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass

LINE = "=" * 50


def say(msg, indent="      "):
    print(indent + str(msg), flush=True)


def main():
    print(LINE)
    print("        MinerU 4.5.3   停止解析引擎")
    print(LINE)
    print()

    if not core.mineru_ready():
        print("[错误] 找不到 MinerU 运行时")
        print("       预期位置:", core.MINERU_EXE or core.MINERU_PY or core.MINERU_ENV)
        print()
        return 1

    ok = core.stop(log=say)

    print()
    print(LINE)
    if ok:
        say("引擎已完全停止，内存已释放", "   ")
    else:
        say("[警告] 停止可能未完成，请检查下列信息", "   ")
        st = core.state(detail=False)
        say("端口仍被占用" if st["port"] else "端口已释放", "   ")
        for pid, mem, kind in st["processes"]:
            say(f"残留 {kind}  PID {pid}  {mem} MB", "   ")
    print(LINE)
    print()
    print("   引擎已关闭，下次使用请双击「卷见」。")
    print()
    return 0 if ok else 2


if __name__ == "__main__":
    try:
        code = main()
    except KeyboardInterrupt:
        code = 130
    except Exception as exc:  # 兜底，保证窗口不会一闪而过
        print()
        print("[异常] " + repr(exc))
        code = 1
    print("按回车键关闭本窗口 ...")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    sys.exit(code)
