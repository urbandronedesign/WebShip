"""The real Win32 backend of the Twinmotion driver: ctypes only (no pywin32), engine Python 3.11.

Everything Twinmotion's own UI needs is REAL input (Slate reads the real cursor: PostMessage clicks are ignored, spike S1),
so this module moves the real mouse; the driver calls it only after its safety checks (Twinmotion in front, no user
input in the last 2 s). The Windows Save dialog is driven by messages only (WM_SETTEXT + WM_COMMAND), no focus needed.

The method set is the driver's backend interface (driver.py, "Backend"); tests replace this class with a fake.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes

from pngio import bgra_to_rgb

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, WM_COMMAND, WM_CLOSE = 0x000C, 0x000D, 0x000E, 0x0111, 0x0010
SMTO_ABORTIFHUNG = 0x0002
SW_RESTORE, SW_MAXIMIZE = 9, 3
GA_ROOT = 2
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
KEYEVENTF_KEYUP = 0x0002
SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
DIB_RGB_COLORS = 0
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PROCESS_TERMINATE, PROCESS_QUERY_LIMITED_INFORMATION, SYNCHRONIZE = 0x0001, 0x1000, 0x00100000
STILL_ACTIVE = 259
MB_OK, MB_ICONINFORMATION, MB_SETFOREGROUND, MB_TOPMOST = 0x0, 0x40, 0x10000, 0x40000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, list(args)


_sig(user32.EnumWindows, wintypes.BOOL, WNDENUMPROC, wintypes.LPARAM)
_sig(user32.EnumChildWindows, wintypes.BOOL, wintypes.HWND, WNDENUMPROC, wintypes.LPARAM)
_sig(user32.GetWindowThreadProcessId, wintypes.DWORD, wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_sig(user32.IsWindowVisible, wintypes.BOOL, wintypes.HWND)
_sig(user32.IsWindow, wintypes.BOOL, wintypes.HWND)
_sig(user32.IsIconic, wintypes.BOOL, wintypes.HWND)
_sig(user32.GetClassNameW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_sig(user32.GetWindowTextW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_sig(user32.GetWindowRect, wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_sig(user32.GetForegroundWindow, wintypes.HWND)
_sig(user32.SetForegroundWindow, wintypes.BOOL, wintypes.HWND)
_sig(user32.BringWindowToTop, wintypes.BOOL, wintypes.HWND)
_sig(user32.ShowWindow, wintypes.BOOL, wintypes.HWND, ctypes.c_int)
_sig(user32.AttachThreadInput, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
_sig(user32.GetParent, wintypes.HWND, wintypes.HWND)
_sig(user32.GetAncestor, wintypes.HWND, wintypes.HWND, wintypes.UINT)
_sig(user32.WindowFromPoint, wintypes.HWND, wintypes.POINT)
_sig(user32.GetDlgCtrlID, ctypes.c_int, wintypes.HWND)
_sig(user32.SendMessageTimeoutW, LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
     wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t))
_sig(user32.PostMessageW, wintypes.BOOL, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_sig(user32.GetCursorPos, wintypes.BOOL, ctypes.POINTER(wintypes.POINT))
_sig(user32.SetCursorPos, wintypes.BOOL, ctypes.c_int, ctypes.c_int)
_sig(user32.SendInput, wintypes.UINT, wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_sig(user32.GetLastInputInfo, wintypes.BOOL, ctypes.POINTER(LASTINPUTINFO))
_sig(user32.GetDC, wintypes.HDC, wintypes.HWND)
_sig(user32.ReleaseDC, ctypes.c_int, wintypes.HWND, wintypes.HDC)
_sig(user32.MessageBoxW, ctypes.c_int, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
_sig(user32.OpenClipboard, wintypes.BOOL, wintypes.HWND)
_sig(user32.EmptyClipboard, wintypes.BOOL)
_sig(user32.CloseClipboard, wintypes.BOOL)
_sig(user32.SetClipboardData, wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
_sig(gdi32.CreateCompatibleDC, wintypes.HDC, wintypes.HDC)
_sig(gdi32.CreateCompatibleBitmap, wintypes.HBITMAP, wintypes.HDC, ctypes.c_int, ctypes.c_int)
_sig(gdi32.SelectObject, wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
_sig(gdi32.BitBlt, wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
_sig(gdi32.GetDIBits, ctypes.c_int, wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
     ctypes.POINTER(BITMAPINFO), wintypes.UINT)
_sig(gdi32.DeleteObject, wintypes.BOOL, wintypes.HGDIOBJ)
_sig(gdi32.DeleteDC, wintypes.BOOL, wintypes.HDC)
_sig(kernel32.GetTickCount, wintypes.DWORD)
_sig(kernel32.GetCurrentThreadId, wintypes.DWORD)
_sig(kernel32.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_sig(kernel32.GetExitCodeProcess, wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_sig(kernel32.TerminateProcess, wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
_sig(kernel32.CloseHandle, wintypes.BOOL, wintypes.HANDLE)
_sig(kernel32.GlobalAlloc, wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
_sig(kernel32.GlobalLock, wintypes.LPVOID, wintypes.HGLOBAL)
_sig(kernel32.GlobalUnlock, wintypes.BOOL, wintypes.HGLOBAL)

_dpi_done = False


def make_dpi_aware() -> None:
    """Physical pixels everywhere (GetWindowRect, SetCursorPos, BitBlt agree) whatever the display scaling."""
    global _dpi_done
    if _dpi_done:
        return
    _dpi_done = True
    try:
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):      # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        user32.SetProcessDPIAware()
    except AttributeError:
        pass


def _text(fn, hwnd, n=512) -> str:
    buf = ctypes.create_unicode_buffer(n)
    fn(hwnd, buf, n)
    return buf.value


def class_name(hwnd) -> str:
    return _text(user32.GetClassNameW, hwnd, 256)


def window_title(hwnd) -> str:
    return _text(user32.GetWindowTextW, hwnd, 512)


def window_rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def window_pid(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


class WinBackend:
    """Real desktop. Construct once per driver run."""

    def __init__(self):
        make_dpi_aware()

    # -- clock
    def now(self) -> float:
        return time.time()

    def sleep(self, s: float) -> None:
        time.sleep(s)

    def tick_ms(self) -> int:
        return int(kernel32.GetTickCount())

    def last_input_ms(self) -> int:
        """GetTickCount value of the last keyboard / mouse input on this session (ours included)."""
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        user32.GetLastInputInfo(ctypes.byref(info))
        return int(info.dwTime)

    # -- processes
    def running_pids(self, exe_names) -> list[int]:
        pids = []
        for name in exe_names:
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {name}"],
                                 capture_output=True, text=True, errors="replace").stdout
            for line in out.splitlines():
                cells = [c.strip('"') for c in line.split('","')]
                if len(cells) > 1 and cells[0].lower() == name.lower() and cells[1].isdigit():
                    pids.append(int(cells[1]))
        return pids

    def launch(self, cmdline: str) -> int:
        # one raw string so -OpenProject="<path>" reaches Twinmotion with its quotes (as tmfile.open_in_twinmotion)
        return subprocess.Popen(cmdline).pid

    def alive(self, pid: int) -> bool:
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(h)

    def kill(self, pid: int) -> bool:
        h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
        if not h:
            return False
        try:
            return bool(kernel32.TerminateProcess(h, 1))
        finally:
            kernel32.CloseHandle(h)

    # -- windows
    def windows(self, pids) -> list[dict]:
        """Visible top-level windows of these processes: {hwnd, pid, cls, title, rect}."""
        pids = set(pids)
        found = []

        def cb(hwnd, _l):
            if user32.IsWindowVisible(hwnd):
                pid = window_pid(hwnd)
                if pid in pids:
                    found.append({"hwnd": int(hwnd), "pid": pid, "cls": class_name(hwnd), "title": window_title(hwnd),
                                  "rect": window_rect(hwnd)})
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return found

    def exists(self, hwnd: int) -> bool:
        return bool(user32.IsWindow(hwnd)) and bool(user32.IsWindowVisible(hwnd))

    def rect(self, hwnd: int) -> tuple[int, int, int, int]:
        return window_rect(hwnd)

    def foreground(self) -> int:
        return int(user32.GetForegroundWindow() or 0)

    def window_pid(self, hwnd: int) -> int:
        return window_pid(hwnd)

    def root_at(self, x: int, y: int) -> int:
        h = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        return int(user32.GetAncestor(h, GA_ROOT) or 0) if h else 0

    def set_foreground(self, hwnd: int) -> bool:
        """SetForegroundWindow, with the AttachThreadInput trick when Windows' foreground lock refuses it."""
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        if user32.SetForegroundWindow(hwnd) and self.foreground() == hwnd:
            return True
        fg = user32.GetForegroundWindow()
        me = kernel32.GetCurrentThreadId()
        other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        if other and other != me:
            user32.AttachThreadInput(me, other, True)
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                user32.AttachThreadInput(me, other, False)
        return self.foreground() == hwnd

    def maximize(self, hwnd: int) -> None:
        user32.ShowWindow(hwnd, SW_MAXIMIZE)

    def dpi_scale(self, hwnd: int) -> float:
        try:
            user32.GetDpiForWindow.restype = wintypes.UINT
            user32.GetDpiForWindow.argtypes = [wintypes.HWND]
            dpi = user32.GetDpiForWindow(hwnd)
            return dpi / 96.0 if dpi else 1.0
        except AttributeError:
            return 1.0

    # -- real input (only after the driver's safety checks)
    def cursor(self) -> tuple[int, int]:
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def move(self, x: int, y: int) -> None:
        user32.SetCursorPos(int(round(x)), int(round(y)))

    def click(self) -> None:
        """Left button down + up at the current cursor position."""
        arr = (INPUT * 2)()
        for i, flag in enumerate((MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)):
            arr[i].type = INPUT_MOUSE
            arr[i].u.mi = MOUSEINPUT(0, 0, 0, flag, 0, 0)
        user32.SendInput(2, arr, ctypes.sizeof(INPUT))

    def key(self, vk: int) -> None:
        arr = (INPUT * 2)()
        for i, flag in enumerate((0, KEYEVENTF_KEYUP)):
            arr[i].type = INPUT_KEYBOARD
            arr[i].u.ki = KEYBDINPUT(vk, 0, flag, 0, 0)
        user32.SendInput(2, arr, ctypes.sizeof(INPUT))

    # -- screen
    def grab(self, rect) -> tuple[int, int, bytes] | None:
        """The screen pixels inside rect (left, top, right, bottom), RGB. What is visible: Twinmotion is in front."""
        l, t, r, b = (int(v) for v in rect)
        w, h = r - l, b - t
        if w <= 0 or h <= 0:
            return None
        sdc = user32.GetDC(None)
        mdc = gdi32.CreateCompatibleDC(sdc)
        bmp = gdi32.CreateCompatibleBitmap(sdc, w, h)
        old = gdi32.SelectObject(mdc, bmp)
        try:
            if not gdi32.BitBlt(mdc, 0, 0, w, h, sdc, l, t, SRCCOPY | CAPTUREBLT):
                return None
            bi = BITMAPINFO()
            bi.bmiHeader = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            if gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), DIB_RGB_COLORS) != h:
                return None
            return w, h, bgra_to_rgb(buf.raw)
        finally:
            gdi32.SelectObject(mdc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mdc)
            user32.ReleaseDC(None, sdc)

    # -- messages (the Save dialog: no focus, no mouse)
    def children(self, hwnd: int) -> list[dict]:
        out = []

        def cb(child, _l):
            parent = user32.GetParent(child)
            out.append({"hwnd": int(child), "cls": class_name(child), "id": int(user32.GetDlgCtrlID(child)),
                        "parent_cls": class_name(parent) if parent else ""})
            return True

        user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
        return out

    def find_child(self, hwnd: int, cls: str, parent_cls: str | None, ctrl_id: int | None) -> int:
        for c in self.children(hwnd):
            if c["cls"] == cls and (parent_cls is None or c["parent_cls"] == parent_cls) \
                    and (ctrl_id is None or c["id"] == ctrl_id):
                return c["hwnd"]
        return 0

    def set_text(self, hwnd: int, text: str) -> bool:
        res = ctypes.c_size_t()
        buf = ctypes.create_unicode_buffer(text)
        ok = user32.SendMessageTimeoutW(hwnd, WM_SETTEXT, 0, ctypes.cast(buf, ctypes.c_void_p).value or 0,
                                        SMTO_ABORTIFHUNG, 5000, ctypes.byref(res))
        return bool(ok) and bool(res.value)

    def get_text(self, hwnd: int) -> str:
        res = ctypes.c_size_t()
        user32.SendMessageTimeoutW(hwnd, WM_GETTEXTLENGTH, 0, 0, SMTO_ABORTIFHUNG, 5000, ctypes.byref(res))
        n = int(res.value) + 1
        buf = ctypes.create_unicode_buffer(n)
        user32.SendMessageTimeoutW(hwnd, WM_GETTEXT, n, ctypes.cast(buf, ctypes.c_void_p).value or 0,
                                   SMTO_ABORTIFHUNG, 5000, ctypes.byref(res))
        return buf.value

    def command(self, hwnd: int, cmd_id: int) -> bool:
        return bool(user32.PostMessageW(hwnd, WM_COMMAND, cmd_id, 0))

    def close(self, hwnd: int) -> bool:
        return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))

    # -- files, clipboard, operator message
    def read_log(self, path, since: float) -> str:
        """The log's text when it was written at or after `since` (Twinmotion starts a new log per run), else ''."""
        try:
            if os.stat(path).st_mtime < since - 2:
                return ""
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def set_clipboard(self, text: str) -> bool:
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        for _ in range(10):                      # another app may hold the clipboard for a moment
            if user32.OpenClipboard(None):
                break
            time.sleep(0.05)
        else:
            return False
        try:
            user32.EmptyClipboard()
            h = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            p = kernel32.GlobalLock(h)
            ctypes.memmove(p, data, size)
            kernel32.GlobalUnlock(h)
            return bool(user32.SetClipboardData(CF_UNICODETEXT, h))
        finally:
            user32.CloseClipboard()

    def notify(self, title: str, text: str) -> None:
        """A topmost message box in a thread: never blocks the driver."""
        threading.Thread(target=user32.MessageBoxW,
                         args=(None, text, title, MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST),
                         daemon=True).start()

    def file_version(self, path) -> str | None:
        """ProductVersion-ish "a.b.c.d" of an exe (VS_FIXEDFILEINFO), None when it has none."""
        ver = ctypes.WinDLL("version")
        ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        ver.GetFileVersionInfoW.restype = wintypes.BOOL
        ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        ver.VerQueryValueW.restype = wintypes.BOOL
        ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                       ctypes.POINTER(wintypes.UINT)]
        n = ver.GetFileVersionInfoSizeW(str(path), None)
        if not n:
            return None
        buf = ctypes.create_string_buffer(n)
        if not ver.GetFileVersionInfoW(str(path), 0, n, buf):
            return None
        p, ln = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(ln)) or not p.value:
            return None
        words = (wintypes.DWORD * 13).from_address(p.value)      # VS_FIXEDFILEINFO: [4]=ProductVersionMS, [5]=LS
        ms, ls = words[4], words[5]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
