"""
PhuToiMap2-style tele (BMx):

1) Ghi toa do vao pointer BMx (X/Y * 10) — day la phan \"tele that\"
2) Mo world map + chon map + xac nhan bang PostMessage vao cua so game
   (KHONG dung pyautogui / Computer Use — khong chiem con chuot he thong)

Cung map cung phai reload qua world map: chi ghi RAM khong du de Flash ap dung.
"""

from __future__ import annotations

import os
import time
from typing import Optional, Tuple

import autoUtils
import imgProcess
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
TELE_DIR = os.path.join(HERE, "img", "teleport")
DEFAULT_CHIEN_DAU = os.path.join(TELE_DIR, "ChienDau.png")
DEFAULT_MAP2 = os.path.join(TELE_DIR, "map2.png")
DEFAULT_CO = os.path.join(TELE_DIR, "Auto_Co.png")
DEFAULT_DIEM = os.path.join(TELE_DIR, "DiemChonMap.png")

# Template / click goi y tren world map (bo sung dan khi calibrate).
# click: toa do client trong cua so Flash (PostMessage), khong phai chuot OS.
MAP_CLICKS = {
    # Calibrate bang: mo map -> click node -> confirm Co -> doc ten map HUD.
    "van loc son": (578, 117),
    "vân lộc sơn": (578, 117),
}
MAP_TEMPLATES = {
    "dong xuat van": os.path.join(TELE_DIR, "dxv_node.png"),
    "đông xuất vân": os.path.join(TELE_DIR, "dxv_node.png"),
    "dong huyen thanh": os.path.join(TELE_DIR, "dht.png"),
    "đông huyền thành": os.path.join(TELE_DIR, "dht.png"),
}


def _press_key(hwnd, key_name: str) -> None:
    key = {
        "P": ord("P"),
        "M": ord("M"),
        "ESC": autoUtils.virtualKey.key_ESC.value,
        "ENTER": 0x0D,
    }.get(key_name.upper())
    if key is None:
        raise ValueError(f"Unsupported key: {key_name}")
    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, key, 0)
    time.sleep(0.02)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, key, 0)


def _find_template(hwnd, template_path: str, tolerance: float = 0.85) -> Optional[Tuple[int, int]]:
    if not template_path or not os.path.isfile(template_path):
        return None
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None
    needle = imgProcess.getImg(template_path)
    if needle is None:
        return None
    pt = imgProcess.findImgPoint(needle, screen, tolerance=tolerance)
    if not pt or (pt[0] == 0 and pt[1] == 0):
        return None
    return int(pt[0]), int(pt[1])


def read_bmx_xy(hwnd) -> Tuple[float, float]:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        return read_f64(handle, xa) / 10.0, read_f64(handle, ya) / 10.0
    finally:
        close_handle(handle)


def write_bmx_xy_burst(hwnd, x: float, y: float, times: int = 80, sleep_s: float = 0.01) -> None:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        wx, wy = float(x) * 10.0, float(y) * 10.0
        for _ in range(max(1, times)):
            write_f64(handle, xa, wx)
            write_f64(handle, ya, wy)
            time.sleep(sleep_s)
    finally:
        close_handle(handle)


def _open_world_map(hwnd, timeout_s: float = 4.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        if _find_template(hwnd, DEFAULT_MAP2, tolerance=0.8):
            return True
        _press_key(hwnd, "M")
        time.sleep(0.35)
    return _find_template(hwnd, DEFAULT_MAP2, tolerance=0.8) is not None


def _resolve_map_click(hwnd, map_name: str) -> Optional[Tuple[int, int]]:
    key = (map_name or "").strip().lower()
    if key in MAP_CLICKS:
        return MAP_CLICKS[key]
    path = MAP_TEMPLATES.get(key)
    if path:
        pt = _find_template(hwnd, path, tolerance=0.85)
        if pt:
            return pt
    # Khong fallback DiemChonMap (template xanh de match nham).
    return None


def _confirm_co(hwnd, timeout_s: float = 3.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        co = _find_template(hwnd, DEFAULT_CO, tolerance=0.75)
        if co:
            autoUtils.click(hwnd, co)
            time.sleep(0.08)
            autoUtils.click(hwnd, co)
            return True
        time.sleep(0.2)
    return False


def phu_toi_map(
    hwnd,
    map_name: str,
    x: float,
    y: float,
    *,
    burst: int = 200,
) -> bool:
    """
    Tele that: write BMx X/Y then force map load via world map (PostMessage).
    """
    _press_key(hwnd, "ESC")
    time.sleep(0.2)

    write_bmx_xy_burst(hwnd, x, y, times=max(20, burst // 5))

    if not _open_world_map(hwnd):
        return False

    click = _resolve_map_click(hwnd, map_name)
    if click is None:
        _press_key(hwnd, "ESC")
        return False

    write_bmx_xy_burst(hwnd, x, y, times=25, sleep_s=0.005)
    autoUtils.click(hwnd, click)
    time.sleep(0.12)
    autoUtils.click(hwnd, click)
    time.sleep(0.35)

    _confirm_co(hwnd)

    # BMx spam-writes while map loads — day la luc Flash doc buffer toa do.
    write_bmx_xy_burst(hwnd, x, y, times=burst, sleep_s=0.01)
    time.sleep(1.0)
    _press_key(hwnd, "ESC")
    return True


def phu_toi_same_map(hwnd, x: float, y: float, **kwargs) -> bool:
    """Backward-compatible alias: same-map van phai qua world map reload. """
    burst = int(kwargs.get("burst", 200))
    return phu_toi_map(hwnd, "", x, y, burst=burst)


def tele_npc_coords(hwnd, map_name: str, x: float, y: float, burst: int = 200) -> bool:
    return phu_toi_map(hwnd, map_name, x, y, burst=burst)
