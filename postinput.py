"""Non-intrusive mouse/keyboard input for the Flash client via PostMessage.

The user's machine must stay usable while the bot runs, so nothing here touches
the physical cursor or keyboard focus. Every event is posted straight to the
target window's message queue.

Verified working on `windy` (ShockwaveFlash) even with the window in the
background:
  * WM_KEYDOWN/UP with lParam = 1 | (scan<<16) opens/closes the world map (M).
  * WM_MOUSEMOVE + WM_LBUTTONDOWN/UP with lParam = (y<<16)|x switches map pages
    and clicks map nodes.

The WM_MOUSEMOVE before a button event is required — without it Flash ignores
the click.

`guard_input_apis()` replaces every Win32 entry point that can physically move
the cursor, inject system input or steal focus with a function that raises.
While the guard is installed, a stray import of an old SendInput-based helper
fails loudly instead of yanking the user's mouse.
"""
from __future__ import annotations

import ctypes
import time

import win32api
import win32con
import win32gui

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

_BLOCKED = (
    "SetCursorPos", "mouse_event", "SendInput", "keybd_event",
    "ClipCursor", "BlockInput", "SetForegroundWindow", "BringWindowToTop",
    "AttachThreadInput", "SetActiveWindow", "SetFocus", "ShowCursor",
    "SwapMouseButton",
)
_guard_installed = False


def guard_input_apis():
    """Make every physical-input / focus-stealing Win32 call raise.

    The bot only needs PostMessage, so any attempt to reach these APIs is a
    regression and should surface immediately rather than moving the user's
    mouse. Idempotent and safe to call from several modules.
    """
    global _guard_installed
    if _guard_installed:
        return True
    u32 = ctypes.windll.user32

    def make(name):
        def _blocked(*_a, **_k):
            raise RuntimeError(
                f"{name}() is blocked: this tool is PostMessage-only and must "
                f"never move the physical cursor or steal focus"
            )
        return _blocked

    for name in _BLOCKED:
        try:
            setattr(u32, name, make(name))
        except Exception:
            pass
    try:
        import win32gui

        for name in _BLOCKED:
            if hasattr(win32gui, name):
                setattr(win32gui, name, make(name))
    except Exception:
        pass
    _guard_installed = True
    return True

_KEYS = {
    "ESC": 0x1B,
    "M": ord("M"),
    "F": ord("F"),
    "A": ord("A"),
    "S": ord("S"),
    "Z": ord("Z"),
    "X": ord("X"),
    "C": ord("C"),
    "SPACE": 0x20,
    "ENTER": 0x0D,
}
for _d in range(1, 10):
    _KEYS[str(_d)] = 0x30 + _d
_KEYS["0"] = 0x30

_SCAN_CACHE = {}


def _scan(vk):
    sc = _SCAN_CACHE.get(vk)
    if sc is None:
        sc = win32api.MapVirtualKey(vk, 0)
        _SCAN_CACHE[vk] = sc
    return sc


def _lp(x, y):
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def focus(hwnd, force=False):
    """No-op: PostMessage does not need foreground. Kept for API parity."""
    return True


def move(hwnd, pt, settle=0.02):
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, _lp(pt[0], pt[1]))
    if settle:
        time.sleep(settle)
    return int(pt[0]), int(pt[1])


def click(hwnd, pt, hold=0.02, after=0.03, settle=0.02):
    lpv = _lp(pt[0], pt[1])
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lpv)
    if settle:
        time.sleep(settle)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lpv)
    if hold:
        time.sleep(hold)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lpv)
    if after:
        time.sleep(after)
    return int(pt[0]), int(pt[1])


def double_click(hwnd, pt, gap=0.03, hold=0.02, after=0.05):
    lpv = _lp(pt[0], pt[1])
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lpv)
    time.sleep(0.02)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lpv)
    time.sleep(hold)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lpv)
    time.sleep(gap)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDBLCLK, win32con.MK_LBUTTON, lpv)
    time.sleep(hold)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lpv)
    if after:
        time.sleep(after)
    return int(pt[0]), int(pt[1])


def right_click(hwnd, pt, hold=0.02, after=0.03):
    lpv = _lp(pt[0], pt[1])
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lpv)
    time.sleep(0.02)
    win32gui.PostMessage(hwnd, win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, lpv)
    time.sleep(hold)
    win32gui.PostMessage(hwnd, win32con.WM_RBUTTONUP, 0, lpv)
    if after:
        time.sleep(after)


def _post_key(hwnd, vk):
    sc = _scan(vk)
    down = 1 | (sc << 16)
    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, down)
    time.sleep(0.03)
    up = down | (1 << 30) | (1 << 31)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, up)


def press(hwnd, key, hold=0.03, after=0.03):
    vk = _KEYS[str(key).upper()] if isinstance(key, str) else int(key)
    _post_key(hwnd, vk)
    if after:
        time.sleep(after)
