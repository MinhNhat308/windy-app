"""
VPT-style tele (helperkit / VPT.exe MainInfo), NOT BMx *10 destination buffer.

Flow:
1) Find live X/Y as f64 tile (unscaled) via walk-diff (+ prefer layout Y+0x48=X)
2) WriteProcessMemory setcord(x, y)
3) Apply via character-panel click (reloadtele) — same idea as helperkit.reloadtele

Usage:
  python tele_vpt.py discover
  python tele_vpt.py tele 29 99
  python tele_vpt.py auto 29 99
"""
from __future__ import annotations

import json
import os
import struct
import time
from typing import List, Optional, Tuple

import autoUtils
import cv2
import imgProcess
import read_memory
import win32con
import win32gui
import win32process
from tele_bmx_exact import (
    MY_POINTER,
    OFFSET_TOADO_X,
    OFFSET_TOADO_Y,
    close_handle,
    open_process_rw,
    read_f64,
    resolve_base_pointer,
    resolve_target_addr,
    write_f64,
)

HERE = os.path.dirname(os.path.abspath(__file__))
HIT_PATH = os.path.join(HERE, "backup", "vpt_live_hits.json")
TARGET_DEFAULT = (29.0, 99.0)

# helperkit MainInfo field gap: OFFSET_X=0x150, OFFSET_Y=0x108 → delta 0x48
HK_XY_GAP = 0x48


def _press(hwnd, key: str) -> None:
    import postinput as _pi

    _pi.press(hwnd, key)


def _module_base(pid: int) -> int:
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPMODULE = 0x08
    TH32CS_SNAPMODULE32 = 0x10

    class MODULEENTRY32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("th32ModuleID", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("GlblcntUsage", wintypes.DWORD),
            ("ProccntUsage", wintypes.DWORD),
            ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
            ("modBaseSize", wintypes.DWORD),
            ("hModule", wintypes.HMODULE),
            ("szModule", ctypes.c_char * 256),
            ("szExePath", ctypes.c_char * 260),
        ]

    snap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(
        TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid
    )
    me = MODULEENTRY32()
    me.dwSize = ctypes.sizeof(MODULEENTRY32)
    ok = ctypes.windll.kernel32.Module32First(snap, ctypes.byref(me))
    base = 0
    while ok:
        name = me.szModule.decode(errors="ignore").lower()
        if "flash" in name:
            base = ctypes.cast(me.modBaseAddr, ctypes.c_void_p).value or 0
            break
        ok = ctypes.windll.kernel32.Module32Next(snap, ctypes.byref(me))
    ctypes.windll.kernel32.CloseHandle(snap)
    if not base:
        raise RuntimeError("Khong tim thay Flash module")
    return base


def bmx_xy(ph) -> Tuple[float, float, int, int]:
    base = resolve_base_pointer(ph, MY_POINTER, "module")
    xa = resolve_target_addr(ph, base, OFFSET_TOADO_X)
    ya = resolve_target_addr(ph, base, OFFSET_TOADO_Y)
    return read_f64(ph, xa) / 10.0, read_f64(ph, ya) / 10.0, xa, ya


def wait_idle(ph, timeout=8.0) -> Tuple[float, float]:
    """BMx syncs to live pos when character stops."""
    t0 = time.time()
    last = None
    stable = 0
    while time.time() - t0 < timeout:
        x, y, _, _ = bmx_xy(ph)
        cur = (round(x, 1), round(y, 1))
        if last == cur:
            stable += 1
            if stable >= 4:
                return x, y
        else:
            stable = 0
            last = cur
        time.sleep(0.35)
    x, y, _, _ = bmx_xy(ph)
    return x, y


def walk_click(hwnd, dx: int, dy: int) -> None:
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    cx, cy = (right - left) // 2, (bottom - top) // 2 + 40
    pt = (
        max(50, min(right - 50, cx + dx)),
        max(100, min(bottom - 70, cy + dy)),
    )
    import postinput as _pi

    for _ in range(2):
        _pi.click(hwnd, pt)
        time.sleep(0.05)


def scan_f64_value(ph, value: float) -> List[int]:
    patt = struct.pack("<d", float(value))
    hits: List[int] = []
    for region in read_memory.iter_memory_regions(ph, 0x10000, 0x7FFFFFFF):
        if not read_memory.is_region_writable(region):
            continue
        rb = int(region.BaseAddress)
        rs = int(region.RegionSize)
        if rs < 8 or rs > 16 * 1024 * 1024:
            continue
        try:
            chunk = read_memory.read_bytes(ph, rb, rs)
        except Exception:
            continue
        pos = 0
        while True:
            i = chunk.find(patt, pos)
            if i < 0:
                break
            hits.append(rb + i)
            pos = i + 8
    return hits


def _read_f64(ph, addr: int) -> float:
    return struct.unpack("<d", read_memory.read_bytes(ph, addr, 8))[0]


def discover_live_pair(hwnd) -> dict:
    """Walk-diff unscaled f64 X/Y; prefer helperkit gap 0x48."""
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    ph = open_process_rw(pid)
    try:
        for _ in range(2):
            _press(hwnd, "ESC")
            time.sleep(0.15)

        x1, y1 = wait_idle(ph)
        print(f"SNAP1 idle ({x1:.2f},{y1:.2f})")
        # snap exact + rounded
        sx = set(scan_f64_value(ph, float(x1)) + scan_f64_value(ph, float(round(x1))))
        sy = set(scan_f64_value(ph, float(y1)) + scan_f64_value(ph, float(round(y1))))
        _, _, bxa, bya = bmx_xy(ph)
        sx.discard(bxa)
        sy.discard(bya)
        # also discard *10 forms if present
        for a in list(sx):
            try:
                if abs(_read_f64(ph, a) - x1 * 10) < 0.2:
                    sx.discard(a)
            except Exception:
                pass
        print(f"candidates X={len(sx)} Y={len(sy)}")

        # force both axes to change
        moved = False
        for dx, dy in ((200, 150), (-220, 140), (180, -150), (-200, -120), (240, 80)):
            walk_click(hwnd, dx, dy)
            t0 = time.time()
            while time.time() - t0 < 12:
                x2, y2 = wait_idle(ph, timeout=3.0)
                if abs(x2 - x1) >= 3 and abs(y2 - y1) >= 3:
                    print(f"MOVED ({x1:.2f},{y1:.2f}) -> ({x2:.2f},{y2:.2f})")
                    moved = True
                    break
                walk_click(hwnd, dx, dy)
                time.sleep(1.0)
            if moved:
                break
        if not moved:
            raise RuntimeError("Khong di duoc de filter")

        x2, y2 = wait_idle(ph)
        print(f"SNAP2 idle ({x2:.2f},{y2:.2f})")

        def keep(addrs, expect: float) -> List[int]:
            ok = []
            for a in addrs:
                try:
                    v = _read_f64(ph, a)
                    if abs(v - expect) < 0.35 or abs(v - round(expect)) < 0.35:
                        ok.append(a)
                except Exception:
                    pass
            return ok

        sx2 = keep(sx, x2)
        sy2 = keep(sy, y2)
        print(f"survivors X={len(sx2)} Y={len(sy2)}")

        pairs = []
        for xa in sx2:
            for ya in sy2:
                d = abs(xa - ya)
                if 0 < d <= 0x300:
                    score = 0
                    if d == HK_XY_GAP:
                        score += 100
                    if xa == ya + HK_XY_GAP:  # X at +0x150, Y at +0x108
                        score += 50
                    pairs.append({"xa": xa, "ya": ya, "dist": d, "score": score})
        pairs.sort(key=lambda p: (-p["score"], p["dist"]))
        # dedup
        seen = set()
        uniq = []
        for p in pairs:
            key = (p["xa"], p["ya"])
            if key in seen:
                continue
            seen.add(key)
            uniq.append(p)

        # Probe: write probe pos, check BMx/idle after apply click
        found = None
        px, py = x2 + 7, y2 + 5
        for p in uniq[:40]:
            xa, ya = p["xa"], p["ya"]
            for _ in range(40):
                write_f64(ph, xa, float(px))
                write_f64(ph, ya, float(py))
                time.sleep(0.008)
            # apply click (character panel / center)
            _apply_clicks(hwnd)
            time.sleep(0.8)
            x3, y3 = wait_idle(ph, timeout=4.0)
            # restore
            for _ in range(20):
                write_f64(ph, xa, float(x2))
                write_f64(ph, ya, float(y2))
            print(f"  probe d={p['dist']} sc={p['score']} {hex(xa)},{hex(ya)} -> ({x3:.1f},{y3:.1f})")
            if abs(x3 - px) <= 2.5 and abs(y3 - py) <= 2.5:
                found = p
                print("FOUND LIVE", found)
                break
            if not win32gui.IsWindow(hwnd):
                raise RuntimeError("Flash crash")

        out = {
            "x2": x2,
            "y2": y2,
            "pairs": uniq[:80],
            "found": found,
            "module_base": _module_base(pid),
        }
        os.makedirs(os.path.dirname(HIT_PATH), exist_ok=True)
        with open(HIT_PATH, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)
        print(f"saved {HIT_PATH} pairs={len(uniq)} found={found is not None}")
        return out
    finally:
        close_handle(ph)


def _apply_clicks(hwnd) -> None:
    """helperkit.reloadtele-style: open char UI if needed, click apply spot."""
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    # helperkit uses (181,239) on Flash10 UI; also try a few nearby + bottom expand
    spots = [
        (181, 239),
        (200, 250),
        (220, 260),
        (713, 652),  # expand char (helperkit)
        (right // 2, bottom // 2),
        (120, 200),
        (160, 220),
    ]
    for pt in spots:
        x = max(10, min(right - 10, pt[0]))
        y = max(10, min(bottom - 10, pt[1]))
        autoUtils.click(hwnd, (x, y))
        time.sleep(0.08)


def setcord(ph, xa: int, ya: int, x: float, y: float, bursts: int = 60) -> None:
    for _ in range(bursts):
        write_f64(ph, xa, float(x))
        write_f64(ph, ya, float(y))
        time.sleep(0.008)


def tele_to(hwnd, x: float, y: float, found: Optional[dict] = None) -> bool:
    if found is None:
        if not os.path.isfile(HIT_PATH):
            raise RuntimeError("Chua discover. Chay: python tele_vpt.py discover")
        with open(HIT_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        found = data.get("found")
        if not found:
            raise RuntimeError("Chua co found pair trong vpt_live_hits.json")

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    ph = open_process_rw(pid)
    try:
        for _ in range(2):
            _press(hwnd, "ESC")
            time.sleep(0.15)

        xa, ya = int(found["xa"]), int(found["ya"])
        bxa = bya = None
        try:
            _, _, bxa, bya = bmx_xy(ph)
        except Exception:
            pass

        print(f"TELE VPT -> ({x},{y}) live@{hex(xa)},{hex(ya)}")
        # sticky write live + BMx dest while applying UI
        for round_i in range(8):
            setcord(ph, xa, ya, x, y, bursts=40)
            if bxa and bya:
                for _ in range(20):
                    write_f64(ph, bxa, float(x) * 10.0)
                    write_f64(ph, bya, float(y) * 10.0)
                    time.sleep(0.005)
            _apply_clicks(hwnd)
            time.sleep(0.35)
            # also try P-menu apply (BMx same-map fallback coords)
            if round_i == 3:
                _press(hwnd, "P")
                time.sleep(0.4)
                autoUtils.click(hwnd, (455, 215))
                time.sleep(0.2)

        time.sleep(1.0)
        _press(hwnd, "ESC")
        cur = wait_idle(ph, timeout=5.0)
        print(f"after tele idle BMx≈({cur[0]:.1f},{cur[1]:.1f})")
        ok = abs(cur[0] - x) <= 3 and abs(cur[1] - y) <= 3
        screen = imgProcess.captureWindow(hwnd)
        if screen is not None:
            path = os.path.join(HERE, "backup", "_vpt_tele_result.png")
            cv2.imwrite(path, screen)
            h, w = screen.shape[:2]
            cv2.imwrite(
                os.path.join(HERE, "backup", "_vpt_tele_roi.png"),
                screen[0 : int(h * 0.12), int(w * 0.45) :],
            )
        return ok
    finally:
        close_handle(ph)


def cmd_auto(x: float, y: float) -> None:
    hwnd = autoUtils.getHandle("windy")
    if not hwnd:
        raise SystemExit("Khong thay windy")
    data = discover_live_pair(hwnd)
    if not data.get("found"):
        # fallback: try top pairs even if probe OCR failed — tele anyway with sticky
        if data.get("pairs"):
            print("Probe chua confirm — thu tele bang top pair + apply spam")
            data["found"] = data["pairs"][0]
            with open(HIT_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        else:
            raise SystemExit("Khong tim duoc live pair")
    ok = tele_to(hwnd, x, y, data["found"])
    print("SUCCESS" if ok else "FAIL — thu lai / doi pair")


if __name__ == "__main__":
    import sys

    args = sys.argv[1:]
    cmd = (args[0] if args else "auto").lower()
    if cmd == "discover":
        hwnd = autoUtils.getHandle("windy")
        if not hwnd:
            raise SystemExit("Khong thay windy")
        discover_live_pair(hwnd)
    elif cmd == "tele":
        x = float(args[1]) if len(args) > 1 else TARGET_DEFAULT[0]
        y = float(args[2]) if len(args) > 2 else TARGET_DEFAULT[1]
        hwnd = autoUtils.getHandle("windy")
        ok = tele_to(hwnd, x, y)
        raise SystemExit(0 if ok else 2)
    elif cmd == "auto":
        x = float(args[1]) if len(args) > 1 else TARGET_DEFAULT[0]
        y = float(args[2]) if len(args) > 2 else TARGET_DEFAULT[1]
        cmd_auto(x, y)
    else:
        raise SystemExit("discover | tele [x y] | auto [x y]")
