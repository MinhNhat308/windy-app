"""Fast verified teleport: direct cross-map hop + memory ground truth.

Measured on `windy` (Flash20), this session:

* The BMx chain (MY_POINTER=11180660) is a *cache* of the client position in
  units of 1/10. Writing it alone moves nothing; the value only reaches the
  server when a world-map node click triggers a map (re)load, and the client
  keeps its own copy of Y and restores it from the new map's spawn unless the
  write is held across the load.
* Holding X/Y for ~0.10 s across the load is enough. X and Y sit 72 bytes apart
  in one structure, so the hold must be a single read-modify-write of the whole
  span; two separate writes race with the client and lose Y.
* A load only happens when the destination map differs from the current one.
  Clicking a node of the map you are already on does *not* reload it and the
  written coordinates are discarded (verified 3/3: target ignored, real
  position unchanged). Same-map moves therefore hop to another map first.
* Direct cross-map hops work; the transit hop the previous version always did
  was unnecessary and doubled the cost (1.9 s -> 0.9 s per NPC).
* `open_world_map`'s template check answers in ~85 ms. The old 580 ms came from
  a fixed `sleep(0.28)` plus an ESC spam loop before pressing M.
* The HUD ("8 - <Map> X,Y") is clipped by the fixed 1050 px stage on long map
  names (Băng Tuyết Nguyên, Đông Huyền Thành), so OCR cannot read Y there.
  Verified alternative: the BMx buffer re-syncs to server truth on the first
  movement step, and that value matches the HUD exactly (56, 98.3 vs 56,98).
  A single small ground click after the teleport therefore yields ground truth
  on every map, at ~10-50 ms, without depending on the HUD at all.
* The first sample of that re-sync is the pre-step position, i.e. the teleport
  result; it lands within ~1 unit of the requested coordinate.
"""

import ctypes
import threading
import time

import tele_npc_fast as tele
from read_memory import read_bytes
from tele_bmx_exact import resolve_base_pointer, resolve_target_addr
from tele_chat_link import pm_click
from tele_vpt import _press, bmx_xy

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Ground points around the character that reliably start a walk step, closest
# first: a shorter step keeps the re-sync reading tight against the teleport
# target.
NUDGE_SPOTS = (
    (556, 366), (566, 384), (546, 368), (586, 402),
    (526, 352), (606, 420), (626, 438), (646, 456),
)

PAGE_SWITCH = tele.PAGE_SWITCH_XY
TRANSIT_FALLBACK = ("vandai", 3)

# HUD strip "8 - <Map> X,Y" in the top-right corner, for cross-checking only.
# A digits-only whitelist welds the channel prefix onto the coordinate
# ("855,100"), so the strip is read as Vietnamese text and the last a,b pair is
# taken. Long map names overflow the 1050 px stage and clip Y, which is why this
# is a diagnostic and not the verification source.
_HUD_Y0, _HUD_Y1 = 12, 36
_HUD_CUTS = (130, 150, 170)
_HUD_THRESHOLDS = (120, 150, 180)


def read_hud_xy(hwnd):
    """Parse the HUD coordinate readout; returns (x, y) or None."""
    import re

    import cv2
    import pytesseract

    import imgProcess as im

    frame = im.captureWindow(hwnd)
    if frame is None:
        return None
    h, w = frame.shape[:2]
    row = frame[round(h * _HUD_Y0 / 686):round(h * _HUD_Y1 / 686)]
    votes = {}
    for cut in _HUD_CUTS:
        roi = row[:, w - round(w * cut / 1050):w]
        if roi.size == 0:
            continue
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        up = cv2.resize(gray, None, fx=5, fy=5, interpolation=cv2.INTER_CUBIC)
        for thr in _HUD_THRESHOLDS:
            _, mask = cv2.threshold(up, thr, 255, cv2.THRESH_BINARY_INV)
            mask = cv2.copyMakeBorder(mask, 12, 12, 12, 12, cv2.BORDER_CONSTANT,
                                      value=255)
            try:
                text = pytesseract.image_to_string(
                    mask, lang="vie", config="--psm 7", timeout=2
                )
            except Exception:
                continue
            for a, b in re.findall(r"(\d{1,3})\s*[,.]\s*(\d{1,3})", text)[-1:]:
                x, y = int(a), int(b)
                if x <= 500 and y <= 500:
                    votes[(x, y)] = votes.get((x, y), 0) + 1
    if not votes:
        return None
    return max(votes.items(), key=lambda kv: kv[1])[0]


def _write_block(handle, addr, data):
    written = ctypes.c_size_t(0)
    return bool(
        _k32.WriteProcessMemory(
            ctypes.c_void_p(handle),
            ctypes.c_void_p(addr),
            ctypes.c_char_p(data),
            ctypes.c_size_t(len(data)),
            ctypes.byref(written),
        )
    )


def resolve_xy_addrs(handle):
    base = resolve_base_pointer(handle, tele.MY_POINTER, "module")
    xa = resolve_target_addr(handle, base, tele.OFFSET_TOADO_X)
    ya = resolve_target_addr(handle, base, tele.OFFSET_TOADO_Y)
    return xa, ya


def _hold_target(handle, xa, ya, x, y, stop):
    """Pin the whole X/Y block to (x, y) in one read-modify-write per pass."""
    import struct

    lo = min(xa, ya)
    span = max(xa, ya) + 8 - lo
    off_x = xa - lo
    off_y = ya - lo
    xb = struct.pack("<d", float(x) * 10.0)
    yb = struct.pack("<d", float(y) * 10.0)
    while not stop.is_set():
        try:
            current = read_bytes(handle, lo, span)
            if not current or len(current) < span:
                continue
            buf = bytearray(current)
            buf[off_x:off_x + 8] = xb
            buf[off_y:off_y + 8] = yb
            _write_block(handle, lo, bytes(buf))
        except Exception:
            pass


def map_open(hwnd):
    return tele._find_template(hwnd, tele.MAP2, 0.78) is not None


def _page2_visible(hwnd):
    import os

    return tele._find_template(
        hwnd, os.path.join(tele.TELE_DIR, "WorldMap2.png"), 0.65
    ) is not None


def close_map(hwnd, timeout=0.7):
    if not map_open(hwnd):
        return True
    _press(hwnd, "ESC")
    end = time.time() + timeout
    while time.time() < end:
        if not map_open(hwnd):
            return True
        time.sleep(0.012)
    return not map_open(hwnd)


def open_map(hwnd, timeout=1.1):
    """Open the world map, closing any stale copy first. ~85-105 ms."""
    if map_open(hwnd):
        close_map(hwnd)
    _press(hwnd, "M")
    end = time.time() + timeout
    while time.time() < end:
        if map_open(hwnd):
            return True
        time.sleep(0.012)
    return False


def ensure_page(hwnd, page, timeout=0.9):
    """Switch world-map page if needed.

    The map reopens on whichever page was last used, so this must run for every
    destination, not only for page-2 maps: a page-2 map left open makes a
    page-1 node click land on empty ocean and the teleport silently fails.
    """
    want2 = int(page) == 2
    if _page2_visible(hwnd) == want2:
        return True
    pm_click(hwnd, PAGE_SWITCH)
    end = time.time() + timeout
    while time.time() < end:
        if _page2_visible(hwnd) == want2:
            return True
        time.sleep(0.012)
    return _page2_visible(hwnd) == want2


def nudge_read(handle, hwnd, timeout=0.75):
    """Force a client re-sync and return the position it reports.

    The BMx buffer is a sticky cache: while the character is idle it keeps
    whatever was last written to it, but the first movement step makes the
    client overwrite it with the true position. The first sample that differs
    from the cache is therefore the pre-step position, i.e. where the teleport
    actually landed.
    """
    base = bmx_xy(handle)[:2]
    for spot in NUDGE_SPOTS:
        pm_click(hwnd, spot)
        end = time.time() + timeout
        while time.time() < end:
            cur = bmx_xy(handle)[:2]
            if abs(cur[0] - base[0]) > 0.4 or abs(cur[1] - base[1]) > 0.4:
                return cur
            time.sleep(0.008)
        base = bmx_xy(handle)[:2]
    return None


def hop(hwnd, handle, x, y, *, node, map_id, page=1, hold=0.10, pre=0.12,
        tries=3):
    """One cross-map teleport. Returns (ok, ms, attempts)."""
    started = time.time()
    for attempt in range(1, tries + 1):
        fly = tele.ensure_flying(hwnd)
        if not fly.get("flying"):
            _press(hwnd, "F")
            time.sleep(0.30)
            if not tele.ensure_flying(hwnd).get("flying"):
                close_map(hwnd)
                continue
        if not open_map(hwnd):
            close_map(hwnd)
            continue
        if not ensure_page(hwnd, page):
            close_map(hwnd)
            continue

        xa, ya = resolve_xy_addrs(handle)
        stop = threading.Event()
        worker = threading.Thread(
            target=_hold_target, args=(handle, xa, ya, x, y, stop), daemon=True
        )
        worker.start()
        try:
            time.sleep(pre)
            pm_click(hwnd, node)
            ok = False
            end = time.time() + 2.5
            while time.time() < end:
                if tele.read_map_id(handle) == map_id:
                    ok = True
                    break
                time.sleep(0.012)
            time.sleep(hold)
        finally:
            stop.set()
            worker.join(timeout=1.0)
        close_map(hwnd)
        if ok:
            return True, int((time.time() - started) * 1000), attempt
    return False, int((time.time() - started) * 1000), tries


def teleport_verified(hwnd, handle, x, y, *, node, map_id, page=1,
                      transit_node=None, transit_map_id=3, transit_page=1,
                      attempts=3, tolerance=5.0):
    """Teleport to (x, y) on `map_id` and confirm it against the client state.

    A same-map move cannot commit, so one hop to `transit_map_id` precedes it
    when the character is already on the destination map.

    Returns (verdict, landed, distance) where verdict is "ok" (within
    `tolerance`), "moved" (landed elsewhere) or "fail" (no re-sync observed).
    """
    last = None
    for _ in range(attempts):
        if tele.read_map_id(handle) == map_id:
            hop(hwnd, handle, 120, 100, node=transit_node,
                map_id=transit_map_id, page=transit_page, hold=0.0)
        ok, _, _ = hop(hwnd, handle, x, y, node=node, map_id=map_id, page=page)
        if not ok:
            last = None
            continue
        landed = nudge_read(handle, hwnd)
        if landed is None:
            last = None
            continue
        last = landed
        dist = ((landed[0] - x) ** 2 + (landed[1] - y) ** 2) ** 0.5
        if dist <= tolerance:
            return "ok", landed, dist
    if last is None:
        return "fail", None, None
    dist = ((last[0] - x) ** 2 + (last[1] - y) ** 2) ** 0.5
    return "moved", last, dist
