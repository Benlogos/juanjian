# -*- coding: utf-8 -*-
"""Qt 自动冒烟（离屏）：Qt 主窗 + 三工具窗在**真实事件循环**里跑一遍主要动线。

为什么要有它（第二轮审查「CI 护栏 / 后续方向」）：旧 Tk 时代的 `tools/ui_smoke.py`
已随旧 Tk 退役删除；Qt 界面（v0.11.0 起的默认入口）此前只有离屏单测（手动 `processEvents`），
没有「真 show + 真 app.exec() + QTimer 轮询真跑起来」的冒烟。这里补上：

- 每个场景在**独立子进程**里跑（各自全新 QApplication + 真 `app.exec()`），
  避免单例/事件循环互相污染；
- 默认用 Qt `offscreen` 平台（无桌面会话/CI 可跑）；本机想看真窗口可传 `--platform windows`；
- 临时数据（MINERU_HOME / 状态文件 / 合成 PDF）全部隔离在临时目录，不碰真实 home；
- 四场景：`main`（主窗四视图/日志/主题/轮询）、`entity`（主体复核台 demo 载入/选候选/
  右键菜单/忙碌态守卫）、`ocr`（OCR 校阅台编辑保存/撤销/翻页）、`quickfind`
  （速查入库→搜索→三栏布局→编辑校正稿入口）。

用法（仓库根）::

    python tools/qt_smoke.py                  # 四个场景全跑（子进程）
    python tools/qt_smoke.py --case ocr       # 单跑
    python tools/qt_smoke.py --platform windows

退出码 0 全过；1 有失败。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
CASES = ("main", "entity", "ocr", "quickfind")


def _default_base() -> str:
    base = os.environ.get("WB_TMP") or os.path.join(tempfile.gettempdir(), "workbuddy")
    return os.path.join(base, "qt_smoke")


class _Rec:
    def __init__(self, case: str) -> None:
        self.case = case
        self.results = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        ok = bool(ok)
        self.results.append((name, ok))
        text = "[%s] %s" % ("OK" if ok else "FAIL", name)
        if detail and not ok:
            text += " — " + str(detail)[:600]
        print(text, flush=True)
        return ok

    def summary(self) -> int:
        ok = sum(1 for _n, good in self.results if good)
        total = len(self.results)
        print("CASE %s: %d/%d passed" % (self.case, ok, total), flush=True)
        return 0 if ok == total and total > 0 else 1


def _exec_with_steps(app, QtCore, steps) -> None:
    """真事件循环：先让事件循环跑 300ms（首帧/轮询定时器），再执行步骤并退出。"""
    def run():
        try:
            steps()
        except Exception:
            print("[FAIL] 步骤未捕获异常：\n" + traceback.format_exc(), flush=True)
            try:
                steps.rec.check("步骤无异常", False, traceback.format_exc()[-400:])
            except Exception:  # 兜底：非关键失败忽略
                pass
        finally:
            app.quit()

    QtCore.QTimer.singleShot(300, run)
    app.exec()


# ------------------------------------------------------------------ 场景：主窗
def _case_main(run_dir: str, QtCore, app, rec: _Rec) -> None:
    from ui_qt.main_window import MainWindow
    win = MainWindow(auto_engine_probe=False, persist_state=False,
                     manual_rules_path=os.path.join(run_dir, "user_keep.txt"))
    win.show()

    def steps() -> None:
        rec.check("主窗启动落在今日书案", win._view_key == "home", win._view_key)
        for key, title in (("parse", "文档解析"), ("desens", "信息脱敏"),
                           ("history", "操作记录"), ("home", "今日书案")):
            win.show_view(key)
            app.processEvents()
            rec.check("切到「%s」" % title,
                      win._view_key == key and title in win.topbar.crumb.text())
        rec.check("日志面板默认收起", not win.log_panel.isVisible())
        win.log_btn.click()
        app.processEvents()
        rec.check("点「日志」打开日志面板", win.log_panel.isVisible())
        win.log_btn.click()
        app.processEvents()
        rec.check("再点「日志」收起", not win.log_panel.isVisible())
        mgr = getattr(app, "_theme_manager", None)
        before = getattr(mgr, "theme", "")
        win._toggle_theme()
        app.processEvents()
        after = getattr(mgr, "theme", "")
        rec.check("主题切换即时生效", bool(before) and after != before, "%s→%s" % (before, after))
        win._toggle_theme()
        app.processEvents()
        rec.check("主题切回原样", getattr(mgr, "theme", "") == before)
        win._poll()          # 轮询一轮：队列空时也不能抛
        rec.check("轮询一轮不抛错", True)
        win.shutdown_now()

    steps.rec = rec
    _exec_with_steps(app, QtCore, steps)


# ------------------------------------------------------------------ 场景：主体复核台
def _case_entity(run_dir: str, QtCore, app, rec: _Rec) -> None:
    from review_controller import ReviewController
    from ui_qt.entity_review import EntityReviewWindow, demo_documents
    ctrl = ReviewController()
    ctrl.set_documents(demo_documents())
    win = EntityReviewWindow(ctrl)
    win.refresh()
    win.show()

    def steps() -> None:
        win._poll_events()
        app.processEvents()
        rec.check("载入演示卷宗后有候选", len(win.candidates) >= 2, len(win.candidates))
        rec.check("候选表行数与候选一致", win.table.row_count() == len(win.candidates))
        win.table.select_row(0)
        win._on_table_selection()
        app.processEvents()
        rec.check("点选候选后详情有选中项", win.selected is not None)
        menu = win.build_candidate_menu()
        rec.check("右键菜单可生成且有动作", menu is not None and len(menu.actions()) > 0)
        # 忙碌态：菜单只剩停用提示、等待窗 X/Esc 关不掉、退出忙碌后恢复正常
        win._set_busy(True, "冒烟：模拟后台")
        app.processEvents()
        busy_menu = win.build_candidate_menu()
        rec.check("忙碌态右键菜单全部停用",
                  bool(busy_menu.actions()) and all(not a.isEnabled() for a in busy_menu.actions()))
        dlg = win.wait_dialog
        if dlg is not None:
            dlg.reject()
            dlg.close()
            app.processEvents()
        rec.check("忙碌等待窗点 X/Esc 关不掉",
                  dlg is not None and win.wait_dialog is dlg and not dlg.closed)
        win._set_busy(False)
        app.processEvents()
        rec.check("结束忙碌后等待窗关闭", win.wait_dialog is None)
        win._poll_events()
        rec.check("事件轮询不抛错", True)
        win.shutdown(force=True)

    steps.rec = rec
    _exec_with_steps(app, QtCore, steps)


# ------------------------------------------------------------------ 场景：OCR 校阅台
def _case_ocr(run_dir: str, QtCore, app, rec: _Rec) -> None:
    from PIL import Image
    from ocr_reader import ReadableDocument, ReadableReviewController
    from ui_qt.ocr_review import OcrReviewWindow

    sample = (
        "<!-- page 1 of 2 -->\n"
        "正文第一段内容，需要校阅。\n"
        "<table><tr><td>姓名</td><td>金额</td></tr>"
        "<tr><td>张三</td><td>100元</td></tr></table>\n"
        "<!-- page 2 of 2 -->\n第二页正文。\n"
    )
    ctrl = ReadableReviewController(ReadableDocument(sample),
                                    os.path.join(run_dir, "ocr_store.json"))
    img_path = os.path.join(run_dir, "page.png")
    Image.new("RGB", (200, 280), "white").save(img_path)

    class _FakeRenderer:
        def render(self, page):
            return img_path

    win = OcrReviewWindow(ctrl, _FakeRenderer(), os.path.join(run_dir, "ocr_out"))
    win.resize(1200, 800)
    win.show()

    def steps() -> None:
        win._poll_events()
        app.processEvents()
        rec.check("校阅台载入两页", len(ctrl.document.pages) == 2, len(ctrl.document.pages))
        rec.check("阅读区建好正文编辑框与表格",
                  len(win.editors) >= 1 and len(win.tables) >= 1,
                  (len(win.editors), len(win.tables)))
        eid = next(iter(win.editors))
        win.goto_element(eid)
        app.processEvents()
        win.editors[eid].setPlainText("改后的正文")
        win.save_page()
        app.processEvents()
        rec.check("编辑后保存写入校阅记录",
                  (ctrl.decisions.get(eid) or {}).get("corrected") == "改后的正文",
                  ctrl.decisions.get(eid))
        win.clear_current()
        app.processEvents()
        rec.check("撤销当前项：决定清掉且不被自动提交复活", eid not in ctrl.decisions)
        win.goto_page(2)
        app.processEvents()
        rec.check("翻页到第 2 页且当前项清空",
                  win.current_page == 2 and win.current_element == "",
                  (win.current_page, win.current_element))
        win._poll_events()
        rec.check("事件轮询不抛错", True)
        win._allow_close = True
        win.close()
        win._cleanup()

    steps.rec = rec
    _exec_with_steps(app, QtCore, steps)


# ------------------------------------------------------------------ 场景：卷宗速查
_QF_DOC = (
    "<!-- page 1 of 2 -->\n"
    "# 讯问笔录\n\n"
    "问：你那天几点到的茶楼？\n"
    "答：下午两点左右，在二楼包厢。\n\n"
    "<!-- page 2 of 2 -->\n"
    "三楼走廊有人经过。\n\n"
    "## 记录\n张三 680元。\n"
)


def _case_quickfind(run_dir: str, QtCore, app, rec: _Rec) -> None:
    from ui_qt.quickfind import QuickFindWindow
    root = os.path.join(run_dir, "案卷")
    os.makedirs(root, exist_ok=True)
    pdf = os.path.join(root, "卷一.pdf")
    with open(pdf, "wb") as handle:
        handle.write(b"%PDF-1.4 smoke\n")

    def fake_parse(pdf_path, out_md, tier="basic", log=None, progress=None, cancel=None):
        os.makedirs(os.path.dirname(out_md), exist_ok=True)
        with open(out_md, "w", encoding="utf-8") as handle:
            handle.write(_QF_DOC)
        return True, "解析完成"

    win = QuickFindWindow(state_path=os.path.join(run_dir, "qf_state.json"),
                          parse_fn=fake_parse, root_dir=root)
    win.resize(1440, 880)
    win.show()
    state = {"tries": 0}

    def phase_ingest() -> None:
        try:
            active = [j for j in win.jobs if j["state"] in ("排队", "解析中", "入库中")]
            state["tries"] += 1
            if active and state["tries"] < 150:
                QtCore.QTimer.singleShot(100, phase_ingest)
                return
            rec.check("速查入库完成（1 卷）",
                      len(win.docs) == 1 and all(j["state"] == "完成" for j in win.jobs),
                      ([j["state"] for j in win.jobs], len(win.docs)))
            hits = win.run_search("三楼走廊")
            app.processEvents()
            rec.check("搜索命中", len(hits) >= 1, len(hits))
            rec.check("结果列表有控件", len(win._result_widgets) >= 1, len(win._result_widgets))
            sizes = win.main_splitter.sizes()
            total = sum(sizes) or 1
            rec.check("三栏在挂且不是写死 304：检索/摘录/原页都有宽度",
                      len(sizes) == 3 and all(s > 100 for s in sizes), sizes)
            rec.check("摘录与原页默认接近 1:1",
                      abs(sizes[1] - sizes[2]) <= max(48, int(total * 0.04)), sizes)
            win.begin_edit_reading()
            app.processEvents()
            rec.check("可进入编辑校正稿", bool(win._edit_mode))
            win._leave_edit_ui()
            rec.check("退出编辑态", not win._edit_mode)
            rec.check("轮询不抛错", True)
            win._allow_close = True
            win.close()
        except Exception:  # 兜底：异常降级，继续后续流程
            rec.check("速查步骤无异常", False, traceback.format_exc()[-400:])
        finally:
            app.quit()

    QtCore.QTimer.singleShot(300, phase_ingest)
    app.exec()


_CASE_FUNCS = {"main": _case_main, "entity": _case_entity,
               "ocr": _case_ocr, "quickfind": _case_quickfind}


def _run_case(name: str, platform: str, out_dir: str) -> int:
    """单场景子进程入口。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    rec = _Rec(name)
    base = os.path.abspath(out_dir or _default_base())
    run_dir = os.path.join(base, name)
    if os.path.isdir(run_dir):
        shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    # 先隔离 home / Qt 平台，再 import 任何读环境变量的业务模块
    os.environ["MINERU_HOME"] = os.path.join(run_dir, "home")
    os.makedirs(os.environ["MINERU_HOME"], exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = platform or "offscreen"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        from PySide6 import QtCore
        from ui_qt import app as qt_app
        app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)
    except ImportError as exc:  # 兜底：异常降级，继续后续流程
        rec.check("Qt 环境可用（PySide6 + QApplication）", False, repr(exc))
        return rec.summary()
    rec.check("Qt 平台插件：%s" % os.environ.get("QT_QPA_PLATFORM"), True)
    _CASE_FUNCS[name](run_dir, QtCore, app, rec)
    return rec.summary()


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    ap = argparse.ArgumentParser(description="卷见 Qt 自动冒烟（离屏）")
    ap.add_argument("--case", default="all", choices=("all",) + CASES)
    ap.add_argument("--platform", default="", help="Qt 平台插件；默认 offscreen（可用 windows）")
    ap.add_argument("--out", default="", help="临时数据目录（默认 WB_TMP/qt_smoke）")
    args = ap.parse_args(argv)
    if args.case != "all":
        return _run_case(args.case, args.platform, args.out)

    passed = failed = 0
    failed_cases = []
    for name in CASES:
        cmd = [sys.executable, os.path.abspath(__file__), "--case", name,
               "--platform", args.platform, "--out", args.out]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        out = (proc.stdout or "").strip()
        if out:
            print(out, flush=True)
        if (proc.stderr or "").strip():
            print(proc.stderr.strip(), file=sys.stderr, flush=True)
        lines = [ln for ln in out.splitlines() if ln.startswith("CASE ")]
        if lines and " passed" in lines[-1]:
            frac = lines[-1].split(":")[-1].strip().split(" ")[0]
            ok_n, tot_n = frac.split("/")
            passed += int(ok_n)
            failed += int(tot_n) - int(ok_n)
        else:
            failed += 1
        if proc.returncode != 0:
            failed_cases.append(name)
    print("\nSUMMARY: %d passed, %d failed%s" % (
        passed, failed, ("；FAILED CASES: " + ", ".join(failed_cases)) if failed_cases else ""))
    return 0 if not failed_cases and failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
