# -*- coding: utf-8 -*-
"""数据目录解析 —— ``MINERU_HOME`` 语义的唯一来源。

之前各处各自实现一套回退（有的只认 ``MINERU_ROOT``，有的认 ``MINERU_HOME``），
导致测试/冒烟设了隔离 home，核心仍读写真实 ``<仓库>/home``。统一后口径：

  1. ``MINERU_HOME`` 环境变量优先（隔离测试/便携运行用）；
  2. 否则 ``<MINERU_ROOT>/home``，``MINERU_ROOT`` 缺省为本文件所在目录。

模块级常量（如 ``mineru_core.MINERU_HOME``）在 import 时求值；需要随环境变量
动态变化的调用方请直接调这里的函数。
"""
from __future__ import annotations

import os

_HERE = os.path.dirname(os.path.abspath(__file__))


def root_dir() -> str:
    """程序根目录：``MINERU_ROOT`` 优先，缺省为本文件所在目录。"""
    return os.environ.get("MINERU_ROOT") or _HERE


def home_dir() -> str:
    """数据目录：``MINERU_HOME`` 优先，否则 ``<MINERU_ROOT>/home``。"""
    home = (os.environ.get("MINERU_HOME") or "").strip()
    if home:
        return home
    return os.path.join(root_dir(), "home")


def log_dir() -> str:
    return os.path.join(home_dir(), "logs")
