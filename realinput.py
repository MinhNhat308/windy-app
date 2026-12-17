"""Legacy input module — now a thin shim over `postinput`.

This file used to inject hardware-level events through SendInput with the game
window forced to the foreground. That stole the operator's mouse and focus, so
every entry point now forwards to `postinput`, which posts messages straight to
the game window. Nothing here touches the physical cursor or keyboard.

Kept as a shim so any older script that still imports `realinput` keeps working
without hijacking the machine.
"""
from __future__ import annotations

import postinput as _pi

BORDER = 8
TITLEBAR = 30


def focus(hwnd, force=False):
    """No-op: PostMessage does not need foreground."""
    return True


def to_screen(hwnd, pt):
    import win32gui

    return win32gui.ClientToScreen(hwnd, (int(pt[0]), int(pt[1])))


def client_from_screen(hwnd, pt):
    import win32gui

    return win32gui.ScreenToClient(hwnd, (int(pt[0]), int(pt[1])))


def cursor_client(hwnd):
    """Read-only: current physical cursor position in client coordinates."""
    import win32api
    import win32gui

    sx, sy = win32api.GetCursorPos()
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    return sx - left, sy - top


def move(hwnd, pt, settle=0.0):
    return _pi.move(hwnd, pt, settle=settle)


def click(hwnd, pt, hold=0.02, after=0.03, settle=0.02):
    return _pi.click(hwnd, pt, hold=hold, after=after, settle=settle)


def double_click(hwnd, pt, gap=0.03, hold=0.02, after=0.05):
    return _pi.double_click(hwnd, pt, gap=gap, hold=hold, after=after)


def right_click(hwnd, pt, hold=0.02, after=0.03):
    return _pi.right_click(hwnd, pt, hold=hold, after=after)


def press(hwnd, key, hold=0.03, after=0.03):
    return _pi.press(hwnd, key, hold=hold, after=after)
