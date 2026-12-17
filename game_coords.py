"""Doc toa do hien thi goc phai man hinh (HUD game)."""

from __future__ import annotations

import re

import cv2
import imgProcess


def _ocr_coords(roi) -> tuple[int, int] | None:
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
    _, white = cv2.threshold(gray, 175, 255, cv2.THRESH_BINARY)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    best = None
    configs = [
        "--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789, ",
        "--oem 3 --psm 11 -c tessedit_char_whitelist=0123456789, \n",
    ]
    for img in (white, otsu, gray):
        for cfg in configs:
            text = (imgProcess.pytesseract.image_to_string(img, config=cfg) or "").replace("\n", " ")
            for m in re.finditer(r"(\d{1,3})\s*,\s*(\d{1,3})", text):
                x, y = int(m.group(1)), int(m.group(2))
                if 0 <= x <= 500 and 0 <= y <= 500:
                    best = (x, y)
            if best:
                return best
            nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", text)]
            if len(nums) >= 2:
                x, y = nums[-2], nums[-1]
                if 0 <= x <= 500 and 0 <= y <= 500:
                    return (x, y)
    return best


def read_coord_top_right(hwnd):
    """Tra ve (x, y) int tu dong HUD goc phai (chi doc anh, khong tuong tac)."""
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None
    h, w = screen.shape[:2]
    roi = screen[int(h * 0.024) : int(h * 0.058), int(w * 0.74) : int(w * 0.94)]
    if roi.size == 0:
        return None
    return _ocr_coords(roi)


def read_coord_visible(hwnd):
    c = read_coord_top_right(hwnd)
    if c is not None:
        return c
    import read_memory

    return read_memory.read_coord_from_window(hwnd)