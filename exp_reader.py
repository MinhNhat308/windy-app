"""Read EXP actually gained from the in-game chat log.

The game prints "[Thông báo] Nhận <N> điểm kinh nghiệm" for every kill. We OCR
the chat region, pull the numbers, and track new lines across polls so a running
total reflects real EXP, not a table estimate.

The chat scrolls, so we keep a short history of the last N scanned numbers and
only add numbers that appear beyond the previous tail.
"""
from __future__ import annotations

import re

import numpy as np

import auto_vo_han as _vh
import imgProcess

# Chat body region inside the 1066x724 PrintWindow frame (left column).
CHAT_BOX = (8, 485, 440, 665)


def _ocr_chat_numbers(frame: np.ndarray) -> list[int]:
    """Numbers from 'Nhận <N> điểm kinh nghiệm' lines, in on-screen order."""
    import pytesseract
    from PIL import Image
    pytesseract.pytesseract.tesseract_cmd = imgProcess._tesseract_exe()
    x0, y0, x1, y1 = CHAT_BOX
    region = frame[y0:y1, x0:x1]
    if region.size == 0:
        return []
    big = Image.fromarray(region).resize(
        (region.shape[1] * 3, region.shape[0] * 3), Image.LANCZOS)
    txt = pytesseract.image_to_string(big, config="--psm 6")
    nums = []
    for line in txt.splitlines():
        low = line.lower()
        # the exp lines carry both 'nh' (nhận) and 'nghi' (nghiệm); OCR mangles
        # the accents but the digits and these stems survive
        if not (("nh" in low or "nh" in low) and ("nghi" in low or "ngh" in low)):
            continue
        found = re.findall(r"\d[\d.,]*", line)
        if not found:
            continue
        # the EXP amount is the first number on the line
        v = found[0].replace(".", "").replace(",", "").strip(".")
        # EXP per kill is at least a few dozen; ignore stray OCR digits (like a
        # lone '6' from the HP bar bleeding into the line)
        if v.isdigit() and 40 <= int(v) <= 99_999_999:
            nums.append(int(v))
    return nums


class ExpReader:
    """Running EXP total from chat lines, robust to the log scrolling."""

    def __init__(self, title: str):
        self.title = title
        self.total = 0
        self._tail: list[int] = []      # numbers currently seen, newest last

    def _frame(self):
        hwnd, _ = _vh.find_flash_window(self.title)
        if not hwnd:
            return None
        t = _vh.VoHanTrainer()
        t.hwnd = hwnd
        return t._capture()

    def poll(self) -> int:
        """Scan the chat once; add only numbers newer than the last tail.

        Returns the total gained this call."""
        frame = self._frame()
        if frame is None:
            return 0
        cur = _ocr_chat_numbers(frame)
        if not cur:
            return 0
        # find the longest suffix of the previous tail that is a prefix of cur,
        # so we only count lines that scrolled in after that overlap
        added = 0
        overlap = 0
        for k in range(min(len(self._tail), len(cur)), 0, -1):
            if self._tail[-k:] == cur[:k]:
                overlap = k
                break
        new = cur[overlap:]
        if not self._tail:
            # first poll: count everything visible (best guess for the session)
            new = cur
        for n in new:
            self.total += n
            added += n
        self._tail = cur[-12:]
        return added
