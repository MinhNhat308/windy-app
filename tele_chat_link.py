"""
Tele via yellow [NPC]/map] chat hyperlink (PostMessage only — no OS mouse).

Flow (same as manual / VPT-style UI apply):
1) Find yellow bracket link in chat (e.g. [A Vũ], [Lão Ngư Dân])
2) PostMessage click the link
3) If Có dialog appears → PostMessage click Có
4) Optional sticky BMx write while dialog applies
"""
from __future__ import annotations

import os
import re
import time
from typing import List, Optional, Tuple

import autoUtils
import cv2
import imgProcess
import pytesseract
import win32api
import win32con
import win32gui
import win32process
from tele_bmx_exact import close_handle, open_process_rw, write_f64
from tele_vpt import _press, bmx_xy

HERE = os.path.dirname(os.path.abspath(__file__))
TELE_DIR = os.path.join(HERE, "img", "teleport")
CO_TEMPLATES = [
    os.path.join(TELE_DIR, n)
    for n in ("CoBtn.png", "Auto_Co.png", "co1.png", "co2.png", "co3.png")
]


def pm_click(hwnd, pt: Tuple[int, int]) -> None:
    lParam = win32api.MAKELONG(int(pt[0]), int(pt[1]))
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lParam)
    time.sleep(0.03)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lParam)


def ocr_hud(hwnd) -> Optional[Tuple[int, int]]:
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None
    h, w = screen.shape[:2]
    roi = screen[0:50, int(w * 0.55) :]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=3, fy=3)
    _, inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    text = pytesseract.image_to_string(inv, config="--oem 3 --psm 6") or ""
    good = []
    for a, b in re.findall(r"(\d{1,3})\s*[,.]\s*(\d{1,3})", text):
        x, y = int(a), int(b)
        if 0 <= x <= 500 and 0 <= y <= 500:
            good.append((x, y))
    return good[-1] if good else None


def _find_template(hwnd, path: str, tolerance: float = 0.8) -> Optional[Tuple[int, int]]:
    if not path or not os.path.isfile(path):
        return None
    screen = imgProcess.captureWindow(hwnd)
    needle = imgProcess.getImg(path)
    if screen is None or needle is None:
        return None
    pt = imgProcess.findImgPoint(needle, screen, tolerance=tolerance)
    if not pt or (pt[0] == 0 and pt[1] == 0):
        return None
    return int(pt[0]), int(pt[1])


def find_yellow_chat_links(hwnd) -> List[dict]:
    """Return list of {text, cx, cy, score} for yellow-ish chat link blobs."""
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return []
    h, w = screen.shape[:2]
    y0 = int(h * 0.58)
    band = screen[y0:h, 0 : int(w * 0.65)]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (18, 70, 120), (40, 255, 255))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < 28 or bh < 8 or bh > 36 or bw * bh < 300:
            continue
        crop = band[max(0, y - 2) : y + bh + 2, max(0, x - 2) : x + bw + 2]
        if crop.size == 0:
            continue
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, None, fx=3, fy=3)
        _, inv = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        text = (pytesseract.image_to_string(inv, config="--oem 3 --psm 7") or "").strip()
        cx, cy = x + bw // 2, y0 + y + bh // 2
        out.append({"text": text, "cx": cx, "cy": cy, "w": bw, "h": bh})
    return out


def find_link_by_name(hwnd, name: str) -> Optional[Tuple[int, int]]:
    """Match user crop / name keywords; prefer right-side of matched chat row."""
    name_l = (name or "").strip().lower()
    # ignore 1-char tokens ("a" in "A Vũ" false-matches everything)
    keys = [k for k in re.split(r"\s+", name_l) if len(k) >= 2]
    if name_l and not keys:
        keys = [name_l]

    # 1) template: user-provided Lão Ngư Dân crop (generic yellow-link row)
    hint = os.path.join(
        os.path.expanduser("~"),
        ".cursor",
        "projects",
        "d-Windy-VPT-vpt-python-master",
        "assets",
        "image-dd3527ff-9317-4094-a34d-b96175023c04.png",
    )
    screen = imgProcess.captureWindow(hwnd)
    if screen is not None and os.path.isfile(hint) and ("ngư" in name_l or "ngu" in name_l or "dân" in name_l or "dan" in name_l):
        needle = cv2.imread(hint)
        if needle is not None:
            res = cv2.matchTemplate(screen, needle, cv2.TM_CCOEFF_NORMED)
            _, maxv, _, maxl = cv2.minMaxLoc(res)
            if maxv >= 0.7:
                nh, nw = needle.shape[:2]
                # yellow NPC link sits on the right of the chat row crop
                return maxl[0] + int(nw * 0.72), maxl[1] + nh // 2

    # 2) yellow blob OCR
    for link in find_yellow_chat_links(hwnd):
        tl = (link["text"] or "").lower()
        if keys and any(k in tl for k in keys):
            return link["cx"], link["cy"]

    # 3) full-band OCR image_to_data
    if screen is None:
        return None
    h, w = screen.shape[:2]
    y0 = int(h * 0.58)
    band = screen[y0:h, 0 : int(w * 0.65)]
    up = cv2.resize(band, None, fx=2, fy=2)
    data = pytesseract.image_to_data(up, output_type=pytesseract.Output.DICT, config="--oem 3 --psm 6")
    for i, txt in enumerate(data["text"]):
        t = (txt or "").strip()
        if not t:
            continue
        tl = t.lower()
        if keys and any(k in tl for k in keys):
            x, y, bw, bh = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            return x // 2 + bw // 4, y0 + y // 2 + bh // 4
    return None


def click_co(hwnd, timeout: float = 2.5) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        for path in CO_TEMPLATES:
            pt = _find_template(hwnd, path, tolerance=0.8)
            if pt:
                # ignore false matches too far from dialog center
                left, top, right, bottom = win32gui.GetClientRect(hwnd)
                if pt[0] < 80 or pt[1] < 80:
                    continue
                pm_click(hwnd, pt)
                time.sleep(0.05)
                pm_click(hwnd, pt)
                return True
        time.sleep(0.15)
    return False


def sticky_bmx(hwnd, x: float, y: float, bursts: int = 80) -> None:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    ph = open_process_rw(pid)
    try:
        _, _, bxa, bya = bmx_xy(ph)
        for _ in range(bursts):
            write_f64(ph, bxa, float(x) * 10.0)
            write_f64(ph, bya, float(y) * 10.0)
            time.sleep(0.005)
    finally:
        close_handle(ph)


def tele_by_chat_link(
    hwnd,
    link_name: str,
    dest_xy: Optional[Tuple[float, float]] = None,
) -> bool:
    """Click yellow chat link; optional sticky BMx during Có apply."""
    for _ in range(2):
        _press(hwnd, "ESC")
        time.sleep(0.1)

    pt = find_link_by_name(hwnd, link_name)
    if not pt:
        print(f"Khong thay link chat [{link_name}]")
        return False

    print(f"click chat link [{link_name}] @ {pt}")
    if dest_xy:
        sticky_bmx(hwnd, dest_xy[0], dest_xy[1], bursts=40)

    pm_click(hwnd, pt)
    time.sleep(0.05)
    pm_click(hwnd, pt)
    time.sleep(0.6)

    clicked_co = click_co(hwnd, timeout=2.0)
    if dest_xy:
        sticky_bmx(hwnd, dest_xy[0], dest_xy[1], bursts=100)

    time.sleep(1.0)
    _press(hwnd, "ESC")
    cur = ocr_hud(hwnd)
    print("HUD after link tele", cur, "co", clicked_co)
    return True


if __name__ == "__main__":
    import sys

    hwnd = autoUtils.getHandle("windy")
    if not hwnd:
        raise SystemExit("no windy")
    name = sys.argv[1] if len(sys.argv) > 1 else "A Vũ"
    dx = float(sys.argv[2]) if len(sys.argv) > 2 else 29.0
    dy = float(sys.argv[3]) if len(sys.argv) > 3 else 99.0
    # list links
    links = find_yellow_chat_links(hwnd)
    print("links", links)
    ok = tele_by_chat_link(hwnd, name, (dx, dy))
    raise SystemExit(0 if ok else 2)
