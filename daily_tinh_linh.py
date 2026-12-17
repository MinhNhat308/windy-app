"""Auto Daily - Tiểu Tinh Linh feeding (Nuôi dưỡng tinh linh).

Flow verified live on this client (native 1050x686 frame):
  * Click the spirit icon on the HUD (bright cyan crystal with gold wings,
    native (212, 104)) to open the "Tiểu Tinh Linh" window.
  * Click "Nuôi dưỡng" (native (62, 390)) to open the feeding sub-window.
  * The feeding window has three identical teal "Nuôi dưỡng..." buttons at
    native y≈337, centres x = 370 / 487 / 604. The user's instruction: clicking
    the FIRST (leftmost) button raises the spirit; two clicks per day-batch is
    enough to consume the required feed. We click the first button twice.
  * Close both windows with ESC.

Measured live: two clicks on the first button moved growth points 4878 -> 5584
(+706) and dropped remaining feeds 19 -> 17, confirming the click lands.
"""
from __future__ import annotations

import time

import imgProcess

try:
    from tele_vpt import _press
except Exception:  # pragma: no cover
    _press = None


SPIRIT_ICON = (212, 104)      # HUD spirit crystal
NUOI_DUONG_BTN = (62, 390)    # "Nuôi dưỡng" tab in the Tiểu Tinh Linh window
FEED_BTN = (370, 345)         # first (leftmost) "Nuôi dưỡng..." button


def _click(hwnd, pt):
    import autoUtils

    autoUtils.click(hwnd, (int(pt[0]), int(pt[1])))


def _press_key(hwnd, key):
    if _press is not None:
        _press(hwnd, key)
        return
    import postinput

    postinput.press(hwnd, key)


def _window_open(screen) -> bool:
    """Detect the Tiểu Tinh Linh window via its title.

    The title 'Tiểu Tinh Linh' is orange-gold text (R high, G mid, B low) on the
    teal title bar at native x≈70-200, y≈24-40.
    """
    if screen is None:
        return False
    roi = screen[22:37, 80:215]
    if roi.size == 0:
        return False
    B = roi[..., 0].astype(int)
    G = roi[..., 1].astype(int)
    R = roi[..., 2].astype(int)
    gold = (R > 170) & (G > 110) & (B < 130) & (R > B + 50)
    return int(gold.sum()) >= 250


def feed_spirit(hwnd, clicks: int = 2, log=print) -> str:
    """Open the spirit window, feed it ``clicks`` times, close.

    Returns a human summary. Raises RuntimeError if the window cannot open.
    """
    _press_key(hwnd, "ESC")
    time.sleep(0.3)

    # Open the Tiểu Tinh Linh window via the HUD crystal.
    opened = False
    for attempt in range(3):
        _click(hwnd, SPIRIT_ICON)
        time.sleep(0.9)
        if _window_open(imgProcess.captureWindow(hwnd)):
            opened = True
            break
        log(f"tinh linh: window not open (attempt {attempt + 1})")
        time.sleep(0.3)
    if not opened:
        raise RuntimeError("Không mở được bảng Tiểu Tinh Linh (icon HUD 212,104).")

    # Enter the Nuôi dưỡng sub-window.
    _click(hwnd, NUOI_DUONG_BTN)
    time.sleep(0.9)

    # Feed: click the first button N times.
    for i in range(max(1, int(clicks))):
        _click(hwnd, FEED_BTN)
        time.sleep(0.85)
        log(f"tinh linh: nuôi dưỡng lần {i + 1}/{clicks} tại {FEED_BTN}")

    time.sleep(0.5)
    # Close feeding window then spirit window.
    _press_key(hwnd, "ESC")
    time.sleep(0.25)
    _press_key(hwnd, "ESC")
    time.sleep(0.25)
    return f"Đã nuôi dưỡng tinh linh {clicks} lần (nút Nuôi dưỡng đầu tiên)."
