# -*- coding: utf-8 -*-
"""
MinerU 本地解析引擎启动器（命令行入口）
=====================================
由桌面的「卷见」快捷方式调用，也可在项目根目录直接运行：
    env\\Scripts\\python.exe launcher.py

启停逻辑全部集中在 mineru_core.py，本文件只负责命令行输出排版，
避免和 GUI 面板出现两套行为不一致的实现。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mineru_core as core

# 重定向到文件时用 UTF-8，避免管道下中文变 GBK 乱码；控制台由 Windows 自行处理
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
    print("        MinerU 4.5.3   本地解析引擎")
    print(LINE)
    print()

    if not core.mineru_ready():
        print("[错误] 找不到 MinerU 运行时")
        print("       预期位置:", core.MINERU_EXE or core.MINERU_PY or core.MINERU_ENV)
        print()
        print("环境可能被移动或删除了，需要重新安装。")
        return 1

    print("[1/2] 检查服务状态 ...")
    st = core.state(detail=True)
    if st["running"]:
        say("服务已在运行，将跳过启动。")
    else:
        say("服务未运行，准备启动。")
    print()

    # 启动过程的分步提示由 core.start 自己的日志给出，这里不再重复打印，
    # 否则会出现两层"等待模型加载"的提示，看着像卡住了在重复。
    print("[2/2] 启动并等待引擎就绪 ...")
    ok = core.start(log=say)

    print()
    print(LINE)
    if ok:
        st = core.state(detail=False)
        if st["mem_mb"]:
            say(f"引擎占用内存 {st['mem_mb']} MB", "   ")
    else:
        say("[警告] 引擎未在预期时间内就绪", "   ")
        say("日志：" + core.LOG_DIR, "   ")
    print(LINE)

    print()
    print("   使用方法（另开一个命令行窗口）")
    print()
    print('   mineru parse "案卷.pdf" --tier basic --pages all -o 结果.md')
    print()
    print("   --tier basic      清晰印刷体推荐，速度最快")
    print("   --tier standard   版面复杂时使用，慢约 1.6 倍")
    print("   --pages all       必须加，否则只解析前 10 页")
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
    print()
    print("按回车键关闭本窗口（服务继续在后台运行）...")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass
    sys.exit(code)
