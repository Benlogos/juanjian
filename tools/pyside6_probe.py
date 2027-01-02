# -*- coding: utf-8 -*-
"""PySide6 / Qt 最小探针（UI 重构 Phase 0）。

不依赖卷见业务模块，只验证：
  · QtCore / QtGui / QtWidgets / QtSvg 可用，Qt 平台插件能加载；
  · 系统字体（Microsoft YaHei UI）可被中文渲染，QFontMetrics 能量宽；
  · QPainter 画中文 + QSvgRenderer 画 SVG + QWidget 离屏渲染出图；
  · QtWebEngine 不在 PySide6-Essentials 里（避免误带大块）。

用法（仓库根目录）::

    env\\Scripts\\python.exe tools\\pyside6_probe.py [--png F:/tmp/probe.png] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

SVG_SAMPLE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
    '<path d="M4 6h16M4 12h10M4 18h16" stroke="#4F46E5" stroke-width="2" '
    'stroke-linecap="round" fill="none"/></svg>'
)


def run_probe(png_path: str = "") -> dict:
    import PySide6
    from PySide6 import QtCore, QtGui, QtWidgets, QtSvg

    info = {
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "pyside6": PySide6.__version__,
        "qt": QtCore.qVersion(),
        "pyside6_path": os.path.dirname(os.path.abspath(PySide6.__file__)),
    }
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    info["platform"] = app.platformName()
    info["platform_plugin"] = os.environ.get("QT_QPA_PLATFORM", "")
    try:
        scr = app.primaryScreen()
        info["screen_dpr"] = round(float(scr.devicePixelRatio()), 3)
        info["screen_logical_dpi"] = round(float(scr.logicalDotsPerInch()), 1)
    except (AttributeError, TypeError, ValueError):  # 兜底：异常降级，继续后续流程
        info["screen_dpr"] = 0
        info["screen_logical_dpi"] = 0
    info["msyh_ttc_exists"] = os.path.isfile(r"C:\Windows\Fonts\msyh.ttc")
    info["scale_factor_env"] = os.environ.get("QT_SCALE_FACTOR", "")

    # 字体与中文度量（卷见主界面使用系统字体 Microsoft YaHei UI + Consolas）
    families = set(QtGui.QFontDatabase.families())
    info["font_yahei_ui"] = "Microsoft YaHei UI" in families
    info["font_yahei"] = "Microsoft YaHei" in families
    info["font_consolas"] = "Consolas" in families
    font = QtGui.QFont("Microsoft YaHei UI" if info["font_yahei_ui"] else "Microsoft YaHei", 12)
    fm = QtGui.QFontMetrics(font)
    info["font_family_used"] = font.family()
    info["text_width_px"] = int(fm.horizontalAdvance("今日书案 · 文档解析"))

    # 离屏渲染：中文标题 + 按钮样式 + SVG 图标
    w, h = 560, 220
    img = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
    img.fill(QtGui.QColor("#FFFFFF"))
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
    p.setPen(QtGui.QColor("#111827"))
    p.setFont(QtGui.QFont(font.family(), 16, QtGui.QFont.Bold))
    p.drawText(24, 48, "卷见 · UI 重构探针（中文渲染 / QtSvg）")
    p.setFont(QtGui.QFont(font.family(), 10))
    p.setPen(QtGui.QColor("#374151"))
    p.drawText(24, 84, "这是一行正文示例：询问笔录 · 第 34 页 · 证据材料卷")
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(SVG_SAMPLE.encode("utf-8")))
    if renderer.isValid():
        renderer.render(p, QtCore.QRectF(24, 108, 24, 24))
    p.fillRect(QtCore.QRect(64, 104, 128, 32), QtGui.QColor("#4F46E5"))
    p.setPen(QtGui.QColor("#FFFFFF"))
    p.drawText(QtCore.QRect(64, 104, 128, 32), QtCore.Qt.AlignCenter, "主操作按钮")
    p.end()
    info["svg_valid"] = bool(renderer.isValid())
    palette_pixels = 0
    for y in range(104, 136, 8):
        for x in range(24, 48, 8):
            c = img.pixelColor(x, y)
            if c.alpha() > 0 and (c.red() + c.green() + c.blue()) < 650:
                palette_pixels += 1
    info["svg_ink_samples"] = palette_pixels
    info["image_size"] = [w, h]

    # 常用控件构造（不显示窗口，只验证能实例化、样式表能设）
    widget = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(widget)
    btn = QtWidgets.QPushButton("主操作按钮")
    btn.setStyleSheet("QPushButton{background:#4F46E5;color:#fff;border-radius:6px;padding:6px 12px;}")
    label = QtWidgets.QLabel("今日书案")
    layout.addWidget(label)
    layout.addWidget(btn)
    widget.resize(320, 120)
    widget.ensurePolished()
    info["widget_ok"] = bool(widget.size().width() == 320 and btn.text() == "主操作按钮")
    info["tray_api"] = hasattr(QtWidgets, "QSystemTrayIcon")
    try:
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        info["webengine_absent"] = False
    except ImportError:  # 兜底：异常降级，继续后续流程
        info["webengine_absent"] = True

    if png_path:
        os.makedirs(os.path.dirname(os.path.abspath(png_path)), exist_ok=True)
        info["png_saved"] = bool(img.save(png_path))
        info["png_path"] = os.path.abspath(png_path)
    widget.close()
    return info


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="PySide6 / Qt 最小探针")
    ap.add_argument("--png", default="", help="把探针渲染图保存到该路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    try:
        info = run_probe(args.png)
    except Exception as exc:
        print("[probe] 失败：%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        for k, v in info.items():
            print("%-18s %s" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
