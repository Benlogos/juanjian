# -*- coding: utf-8 -*-
"""SVG 线性图标加载（assets/icons/*.svg，currentColor 按主题色替换）。"""
from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

from PySide6 import QtCore, QtGui, QtSvg

ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "assets", "icons")
_CACHE: Dict[Tuple[str, str, int], QtGui.QPixmap] = {}


def icon_names() -> list:
    try:
        return sorted(os.path.splitext(n)[0] for n in os.listdir(ICON_DIR)
                      if n.lower().endswith(".svg"))
    except OSError:
        return []


def _svg_bytes(name: str, color: str) -> Optional[bytes]:
    path = os.path.join(ICON_DIR, name if name.lower().endswith(".svg") else name + ".svg")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return None
    raw = raw.replace("currentColor", color or "#111827")
    return raw.encode("utf-8")


def pixmap(name: str, color: str = "#111827", size: int = 16,
           dpr: float = 2.0) -> QtGui.QPixmap:
    """按设备像素比渲染图标，返回带 DPR 的 QPixmap（找不到文件返回空图）。"""
    key = (name, color.lower(), int(size))
    if key in _CACHE:
        return _CACHE[key]
    data = _svg_bytes(name, color)
    pm = QtGui.QPixmap()
    if data:
        renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(data))
        if renderer.isValid():
            scale = max(1.0, float(dpr))
            px = max(1, int(round(size * scale)))
            img = QtGui.QImage(px, px, QtGui.QImage.Format_ARGB32_Premultiplied)
            img.fill(QtCore.Qt.transparent)
            painter = QtGui.QPainter(img)
            try:
                renderer.render(painter, QtCore.QRectF(0, 0, px, px))
            finally:
                painter.end()
            pm = QtGui.QPixmap.fromImage(img)
            pm.setDevicePixelRatio(scale)
    _CACHE[key] = pm
    return pm


def icon(name: str, color: str = "#111827", size: int = 16) -> QtGui.QIcon:
    pm = pixmap(name, color, size)
    return QtGui.QIcon(pm) if not pm.isNull() else QtGui.QIcon()
