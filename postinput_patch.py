"""Runtime patch: route every click/key of the teleport stack through PostMessage.

Uses `postinput` (background, non-intrusive) so the bot never steals the user's
mouse or keyboard focus. Import after the teleport modules and call install().
"""
from __future__ import annotations

import win32gui

_INSTALLED = False


def install(hwnd, verbose=False):
    global _INSTALLED
    import postinput as pi
    import tele_vpt
    import tele_verify_core as core
    import tele_npc_fast as tele
    try:
        import tele_chat_link as chat
    except Exception:
        chat = None

    def press(h, key, *a, **kw):
        return pi.press(hwnd, key)

    def click(h, pt, *a, **kw):
        return pi.click(hwnd, pt)

    def walk_click(h, dx, dy):
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        cx, cy = (right - left) // 2, (bottom - top) // 2 + 40
        pt = (max(50, min(right - 50, cx + dx)), max(100, min(bottom - 70, cy + dy)))
        pi.click(hwnd, pt)

    tele_vpt._press = press
    core._press = press
    core.pm_click = click
    tele._press = press
    tele.pm_click = click
    if chat is not None:
        chat.pm_click = click
    tele_vpt.walk_click = walk_click

    # Also expose the module-level helpers some scripts import directly.
    try:
        import tele_verify_core
        tele_verify_core.pm_click = click
    except Exception:
        pass

    _INSTALLED = True
    if verbose:
        print("[postpatch] background input installed for hwnd", hwnd)
    return True


def smoke_test(hwnd):
    """Open and close the world map with PostMessage — proves keys reach the client."""
    import time
    import tele_verify_core as core

    t = time.time()
    opened = core.open_map(hwnd)
    dt1 = time.time() - t
    t = time.time()
    closed = core.close_map(hwnd)
    dt2 = time.time() - t
    return {"open": opened, "open_ms": int(dt1 * 1000),
            "close": closed, "close_ms": int(dt2 * 1000)}
