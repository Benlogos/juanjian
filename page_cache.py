# -*- coding: utf-8 -*-
"""页面缓存（原页渲染 PNG）的定位与过期清理。

两类缓存目录：
- OCR 校阅：每份文书自己的 `<md 同目录>/校阅/<文书名>/页面缓存/`（直接放 page_XXXX.png）；
- 卷宗速查：案卷目录下 `速查/页面缓存/<doc_id>/page_0012@2.0.png`（按 doc_id 分子目录、按缩放档位分文件）。
不做逐文件加密（看图要能直接渲染）；用「过期清理 + 需要时一键清空」控制
留存。删除后下次看图会重新渲染，不影响校阅记录 / 速查索引。
"""
from __future__ import annotations

import hashlib
import os
import time

DEFAULT_DAYS = 7
CACHE_DIR_NAME = "页面缓存"
_REVIEW_DIR_NAME = "校阅"
_QUICKFIND_DIR_NAME = "速查"
_CACHE_SUFFIXES = (".png", ".tmp")


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def fallback_cache_root(cache_root=None) -> str:
    """只读卷宗目录的本机缓存根：``QUICKFIND_CACHE`` 环境变量 > ``<home>/cache/quickfind``。

    与 ``quickfind.default_cache_root`` 同一口径（这里放唯一实现，两边都调它）。
    """
    if cache_root:
        return os.path.abspath(cache_root)
    env = os.environ.get("QUICKFIND_CACHE")
    if env:
        return os.path.abspath(env)
    try:
        import paths
        home = paths.home_dir()
    except ImportError:  # 兜底：异常降级，继续后续流程
        home = os.path.join(os.path.dirname(os.path.abspath(__file__)), "home")
    return os.path.join(home, "cache", "quickfind")


def fallback_cache_dir(root_dir: str, *, cache_root=None) -> str:
    """只读卷宗根对应的回退缓存目录：``<cache_root>/<sha256(根)[:12]>``。

    口径必须与 ``quickfind.library_paths`` 的 fallback 分支完全一致，否则清理
    找不到真正的缓存（第二轮审查 P2-2：只读卷宗速查索引/文本稿/页面缓存长期
    留在 home 下，过期清理与一键清理都够不着）。
    """
    root = os.path.abspath(root_dir)
    key = hashlib.sha256(os.path.normcase(root).encode("utf-8")).hexdigest()[:12]
    return os.path.join(fallback_cache_root(cache_root), key)


def _subdirs(path: str):
    try:
        with os.scandir(path) as it:
            return [e.name for e in it if e.is_dir()]
    except OSError:
        return []


def find_cache_dirs(roots) -> list:
    """从若干候选根目录找出所有页面缓存目录（去重、保序）。

    认这几种落点：根目录本身就是「页面缓存」；根目录是「校阅」或「速查」；
    根目录/校阅/<文书>/页面缓存；根目录/速查/页面缓存/<doc_id>；
    根目录/<案件>/校阅/<文书>/页面缓存 与 根目录/<案件>/速查/页面缓存/<doc_id>。
    """
    out, seen = [], set()

    def add(path: str):
        if os.path.isdir(path):
            key = _norm(path)
            if key not in seen:
                seen.add(key)
                out.append(os.path.abspath(path))

    def add_sucha(cache_root: str):
        """速查的 PNG 在 <页面缓存>/<doc_id>/ 里（每个 doc_id 子目录算一个缓存目录）。"""
        if os.path.isdir(cache_root):
            for sub in _subdirs(cache_root):
                add(os.path.join(cache_root, sub))

    for root in roots or []:
        if not root or not os.path.isdir(root):
            continue
        norm_root = os.path.normpath(root)
        base = os.path.basename(norm_root)
        # 只读卷宗（光盘/U 盘/归档盘）：速查库/文本稿/页面缓存都落在本机回退目录
        fb = fallback_cache_dir(norm_root)
        if os.path.isdir(fb):
            # 回退布局与案卷目录内一致语义：<fb>/页面缓存/<doc_id>/...
            add_sucha(os.path.join(fb, CACHE_DIR_NAME))
        if base == CACHE_DIR_NAME:
            if os.path.basename(os.path.dirname(norm_root)) == _QUICKFIND_DIR_NAME:
                add_sucha(root)
            else:
                add(root)
            continue
        if base == _REVIEW_DIR_NAME:
            for name in _subdirs(root):
                add(os.path.join(root, name, CACHE_DIR_NAME))
            continue
        if base == _QUICKFIND_DIR_NAME:
            add_sucha(os.path.join(root, CACHE_DIR_NAME))
            continue
        review = os.path.join(root, _REVIEW_DIR_NAME)
        for name in _subdirs(review):
            add(os.path.join(review, name, CACHE_DIR_NAME))
        for sub in _subdirs(root):
            if sub in (_REVIEW_DIR_NAME, _QUICKFIND_DIR_NAME):
                continue
            for name in _subdirs(os.path.join(root, sub, _REVIEW_DIR_NAME)):
                add(os.path.join(root, sub, _REVIEW_DIR_NAME, name, CACHE_DIR_NAME))
        add_sucha(os.path.join(root, _QUICKFIND_DIR_NAME, CACHE_DIR_NAME))
        for sub in _subdirs(root):
            if sub in (_REVIEW_DIR_NAME, _QUICKFIND_DIR_NAME):
                continue
            add_sucha(os.path.join(root, sub, _QUICKFIND_DIR_NAME, CACHE_DIR_NAME))
    return out


def _iter_cache_files(folder: str):
    try:
        with os.scandir(folder) as it:
            for entry in it:
                try:
                    if (entry.is_file()
                            and entry.name.lower().endswith(_CACHE_SUFFIXES)):
                        st = entry.stat()
                        yield entry.path, st.st_size, st.st_mtime
                except OSError:
                    continue
    except OSError:
        return


def cache_stats(dirs) -> dict:
    files, total = 0, 0
    for folder in dirs or []:
        for _path, size, _mtime in _iter_cache_files(folder):
            files += 1
            total += size
    return {"dirs": len(dirs or []), "files": files, "bytes": total}


def clean(dirs, days: int = DEFAULT_DAYS, delete_all: bool = False,
          now: float = None) -> dict:
    """删除缓存目录里的过期文件。

    days：只删 mtime 早于 days 天前的；delete_all=True 时忽略天数全删。
    返回 {removed, freed, kept, dirs}（removed/freed 只算真正删掉的）。
    """
    now = time.time() if now is None else float(now)
    cutoff = now - max(0.0, float(days)) * 86400.0
    removed = freed = kept = 0
    hit_dirs = set()
    for folder in dirs or []:
        for path, size, mtime in list(_iter_cache_files(folder)):
            if not delete_all and mtime >= cutoff:
                kept += 1
                continue
            try:
                os.remove(path)
                removed += 1
                freed += size
                hit_dirs.add(_norm(folder))
            except OSError:
                kept += 1
    return {"removed": removed, "freed": freed, "kept": kept,
            "dirs": len(hit_dirs)}


def human_size(num: int) -> str:
    val = float(max(0, int(num or 0)))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return ("%d %s" % (val, unit)) if unit == "B" else ("%.1f %s" % (val, unit))
        val /= 1024.0
    return "%.1f GB" % val
