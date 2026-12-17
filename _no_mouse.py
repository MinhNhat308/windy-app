"""Shared stand-in for `pyautogui` that can never move the real cursor.

Several tools in this repo were written against `pyautogui`, which physically
moves the system pointer and can steal focus. The operator runs these tools on
a machine they are actively using, so real input injection is not acceptable.

Import `pyautogui` from here instead:

    from _no_mouse import pyautogui

Read-only helpers (`position`, `size`, `screenshot`) keep working so existing
diagnostics still run. Every pointer/keyboard command raises immediately, which
turns a regression into a loud error instead of a mouse hijack.

For actual clicking use `postinput`, which posts messages straight to the game
window and leaves the physical mouse alone.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PIL import ImageGrab

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class _Point:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y

    def __iter__(self):
        yield self.x
        yield self.y

    def __repr__(self):
        return f"Point(x={self.x}, y={self.y})"


class _Size:
    __slots__ = ("width", "height")

    def __init__(self, width, height):
        self.width = width
        self.height = height

    def __repr__(self):
        return f"Size(width={self.width}, height={self.height})"


def _cursor_position():
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    p = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return _Point(p.x, p.y)


def _screen_size():
    u = ctypes.windll.user32
    return _Size(u.GetSystemMetrics(0), u.GetSystemMetrics(1))


class _NoRealInput:
    """`pyautogui` replacement that refuses to inject real input."""

    FAILSAFE = False
    PAUSE = 0.0

    position = staticmethod(_cursor_position)
    size = staticmethod(_screen_size)

    @staticmethod
    def screenshot(region=None, **_kwargs):
        if region is not None:
            left, top, width, height = region
            region = (left, top, left + width, top + height)
        return ImageGrab.grab(bbox=region)

    @staticmethod
    def _blocked(*_a, **_k):
        raise RuntimeError(
            "real mouse/keyboard input is disabled: this project is "
            "PostMessage-only so the user keeps their cursor and focus. "
            "Use postinput.click()/postinput.press() instead."
        )

    moveTo = _blocked
    moveRel = _blocked
    move = _blocked
    click = _blocked
    doubleClick = _blocked
    tripleClick = _blocked
    rightClick = _blocked
    middleClick = _blocked
    mouseDown = _blocked
    mouseUp = _blocked
    scroll = _blocked
    hscroll = _blocked
    vscroll = _blocked
    dragTo = _blocked
    dragRel = _blocked
    drag = _blocked
    press = _blocked
    keyDown = _blocked
    keyUp = _blocked
    hold = _blocked
    typewrite = _blocked
    write = _blocked
    hotkey = _blocked
    alert = _blocked
    confirm = _blocked
    prompt = _blocked
    password = _blocked


pyautogui = _NoRealInput()
