"""Auto Daily - Độ Năng Nổ reward claim (Nhận quà daily).

Flow verified live on this client (native 1050x686 frame):
  * Press 'Z' opens the "Cách chơi đề nghị" window on the "Độ năng nổ"
    (activity-power) tab.
  * The right column "Phần thưởng năng nổ" lists five reward chests with a
    grey "Nhận" button each, at fixed native points (x≈700):
        (700, 262)  need 30 points
        (700, 303)  need 60 points
        (700, 344)  need 120 points
        (700, 385)  need 210 points
        (700, 426)  need 360 points
  * Clicking a "Nhận" button when the current activity points meet that tier
    claims it; clicking one that is not yet reached is a harmless no-op in the
    client. So the bot simply clicks all five top-to-bottom, then closes the
    window with ESC.

This module is intentionally conservative: it never moves the character, only
opens/closes the scoreboard and clicks the five claim buttons in place.
"""
from __future__ import annotations

import time

import imgProcess
import numpy as np

try:
    from tele_vpt import _press
except Exception:  # pragma: no cover
    _press = None


# Native-frame claim-button points, ordered by ascending point requirement.
NHAN_POINTS = [
    (700, 262),  # 30 points
    (700, 303),  # 60 points
    (700, 344),  # 120 points
    (700, 385),  # 210 points
    (700, 426),  # 360 points
]

# Panel-open detector: the "Phần thưởng năng nổ" header is large white text in
# the upper-right of the puzzle window. Measured native: white≈600 in this band
# when open, ≈0 when closed.
HEADER_BOX = (560, 173, 785, 196)   # x0,y0,x1,y1 (native)
HEADER_WHITE_MIN = 350


def _click(hwnd, pt):
    import autoUtils

    autoUtils.click(hwnd, (int(pt[0]), int(pt[1])))


def _press_key(hwnd, key):
    if _press is not None:
        _press(hwnd, key)
        return
    import postinput

    postinput.press(hwnd, key)


def _panel_open(screen) -> bool:
    if screen is None:
        return False
    x0, y0, x1, y1 = HEADER_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return False
    white = (roi.min(axis=2) > 205)
    return int(white.sum()) >= HEADER_WHITE_MIN


def claim_activity_rewards(hwnd, log=print) -> str:
    """Open the Độ Năng Nổ tab, claim all reachable rewards, close it.

    Returns a short human summary. Raises RuntimeError if the window cannot be
    opened (so the API reports a real error rather than a silent no-op).
    """
    _press_key(hwnd, "ESC")
    time.sleep(0.35)

    opened = False
    for attempt in range(3):
        _press_key(hwnd, "Z")
        time.sleep(1.0)
        screen = imgProcess.captureWindow(hwnd)
        if _panel_open(screen):
            opened = True
            break
        log(f"nang no: panel not open (attempt {attempt + 1})")
        time.sleep(0.4)
    if not opened:
        raise RuntimeError("Không mở được bảng Độ Năng Nổ (phím Z).")

    claimed = 0
    for i, pt in enumerate(NHAN_POINTS):
        _click(hwnd, pt)
        time.sleep(0.55)
        # After a successful claim the button greys out / a toast appears; we
        # just count a click as an attempt and let the client decide.
        claimed += 1
        log(f"nang no: click Nhận mốc #{i + 1} tại {pt}")

    time.sleep(0.4)
    _press_key(hwnd, "ESC")
    time.sleep(0.3)
    return f"Đã bấm nhận {claimed} mốc thưởng Độ Năng Nổ (mốc đủ điểm sẽ được nhận)."
