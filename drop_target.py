# -*- coding: utf-8 -*-
"""
给 Tkinter 窗口加"拖文件进来"的能力（Windows 原生，零第三方依赖）
=============================================================
Tkinter 本身不支持文件拖放。这里用 Windows 的两步实现：

1. `DragAcceptFiles(hwnd, True)` —— 给窗口打上 WS_EX_ACCEPTFILES 扩展样式，
   系统才会把拖进来的文件变成 WM_DROPFILES 消息。
2. **子类化窗口过程** —— Tk 有自己的 WndProc，我们把它换成自己的，
   拦截 WM_DROPFILES 取文件路径，其余消息用 CallWindowProc 原样转回去。

为什么不用 tkinterdnd2：它是第三方包，要往 venv 里塞 tcl 扩展库（几 MB）。
这里只用 ctypes 调系统 DLL，不增加任何依赖。

⚠️ 子类化是"接管"窗口的消息处理，必须注意两点：
   - 回调函数对象要一直持有引用，否则被 GC 后窗口收到消息会直接崩；
   - 必须调用 CallWindowProc 把不关心的消息还给原过程，否则 Tk 会瞎掉。

用法：
    from drop_target import enable_drop
    enable_drop(root, on_files)      # on_files(paths: list[str])

返回 True 表示装上了；False 表示当前环境不支持（调用方降级即可，不要报错）。
"""

import ctypes
from ctypes import wintypes

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
GWL_EXSTYLE = -20
WS_EX_ACCEPTFILES = 0x00000010
GA_ROOT = 2

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                            wintypes.WPARAM, wintypes.LPARAM)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# 64 位是 ...LongPtrW，32 位叫 ...LongW，按位宽选
_SetWndProc = getattr(_user32, "SetWindowLongPtrW", None) or _user32.SetWindowLongW
_GetWndProc = getattr(_user32, "GetWindowLongPtrW", None) or _user32.GetWindowLongW

_SetWndProc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
_SetWndProc.restype = ctypes.c_void_p

_GetWndProc.argtypes = [wintypes.HWND, ctypes.c_int]
_GetWndProc.restype = ctypes.c_void_p

_user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND,
                                    wintypes.UINT, wintypes.WPARAM,
                                    wintypes.LPARAM]
_user32.CallWindowProcW.restype = LRESULT

_shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
_shell32.DragAcceptFiles.restype = None

_shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                    wintypes.LPWSTR, wintypes.UINT]
_shell32.DragQueryFileW.restype = wintypes.UINT

_shell32.DragFinish.argtypes = [wintypes.HANDLE]
_shell32.DragFinish.restype = None


class _DropTarget:
    """持有子类化的回调对象，防止被 GC（关键！）"""

    def __init__(self, hwnd, on_files):
        self.hwnd = hwnd
        self.on_files = on_files
        self.old_proc = _GetWndProc(hwnd, GWLP_WNDPROC)
        # 必须保存为实例属性，否则 Python 回收后窗口收到消息直接崩
        self.proc = WNDPROC(self._handler)
        _SetWndProc(hwnd, GWLP_WNDPROC, ctypes.cast(self.proc, ctypes.c_void_p))

    def restored(self):
        """确认钩子真的装上了"""
        now = _GetWndProc(self.hwnd, GWLP_WNDPROC)
        return bool(now) and now == ctypes.cast(self.proc, ctypes.c_void_p).value

    def _handler(self, hwnd, msg, wparam, lparam):
        if msg == WM_DROPFILES:
            paths = []
            hdrop = wintypes.HANDLE(wparam)
            try:
                count = _shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                for i in range(count):
                    need = _shell32.DragQueryFileW(hdrop, i, None, 0)
                    if need <= 0:
                        continue
                    buf = ctypes.create_unicode_buffer(need + 1)
                    if _shell32.DragQueryFileW(hdrop, i, buf, need + 1):
                        paths.append(buf.value)
            except Exception:
                pass
            finally:
                try:
                    _shell32.DragFinish(hdrop)
                except Exception:
                    pass
            if paths:
                try:
                    self.on_files(paths)
                except Exception:
                    pass
            return 0
        return _user32.CallWindowProcW(self.old_proc, hwnd, msg, wparam, lparam)


# 模块级持有，防止被回收（一个进程通常只挂一个面板窗口）
_TARGETS = []


def _top_hwnd(widget):
    """拿到真正的顶层窗口句柄。

    Tkinter 的 winfo_id() 拿到的是 Tk 内部子窗口，拖放样式要打在顶层窗口上，
    所以用 GetAncestor(GA_ROOT) 往上找。
    """
    wid = widget.winfo_id()
    root = _user32.GetAncestor(wintypes.HWND(wid), GA_ROOT)
    return root or wid


def enable_drop(widget, on_files):
    """让 widget 所在窗口接受文件拖放。

    on_files(paths) 会在**窗口消息处理过程中**被调用，
    所以里面不要直接操作 Tk 控件，最好只往队列里塞，交给主循环处理。
    """
    if not hasattr(wintypes, "HWND"):
        return False
    try:
        widget.update_idletasks()
        hwnd = _top_hwnd(widget)
        if not hwnd:
            return False
        _shell32.DragAcceptFiles(wintypes.HWND(hwnd), True)
        target = _DropTarget(hwnd, on_files)
        if not target.restored():
            return False
        _TARGETS.append(target)
        return True
    except Exception:
        return False


def accept_files_enabled(widget):
    """检查窗口是否已带上接受拖放的扩展样式（用于自检）"""
    try:
        hwnd = _top_hwnd(widget)
        ex = _user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        return bool(ex & WS_EX_ACCEPTFILES)
    except Exception:
        return False
