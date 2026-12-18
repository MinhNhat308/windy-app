"""VPT client info + quick actions: what the "Tiện ích mở rộng" panel shows and
does — read class/level/map/position/flying, teleport by XY, toggle fly, and
hold the auto-turn counter.

Reuses the project's memory readers (tele_bmx_exact, tele_npc_fast) and the same
PrintWindow capture the auto-hold uses, so it works even when the game window is
behind the app. PostMessage input only.
"""
from __future__ import annotations

import time

import numpy as np

import tele_bmx_exact as _bx
import tele_npc_fast as _tn
import auto_vo_han as _vh


def _capture(hwnd):
    t = _vh.VoHanTrainer()
    t.hwnd = hwnd
    return t._capture()


def _ocr(img, box, whitelist="0123456789", psm=7, scale=8):
    from PIL import Image
    import pytesseract
    import imgProcess
    pytesseract.pytesseract.tesseract_cmd = imgProcess._tesseract_exe()
    x0, y0, x1, y1 = box
    c = img[y0:y1, x0:x1]
    if c.size == 0:
        return ""
    pil = Image.fromarray(c).convert("L").resize(((x1 - x0) * scale, (y1 - y0) * scale), Image.LANCZOS)
    txt = pytesseract.image_to_string(pil, config=f"--psm {psm} -c tessedit_char_whitelist={whitelist}")
    return txt.strip()


def client_info(title: str) -> dict:
    """Everything the panel's Info block shows for one client."""
    hwnd, pid = _vh.find_flash_window(title)
    if not hwnd:
        return {"connected": False, "error": "không thấy cửa sổ game"}
    out = {"connected": True, "hwnd": f"0x{hwnd:X}", "pid": pid,
           "title": None, "cls": "ShockwaveFlash",
           "level": None, "map": None, "x": None, "y": None,
           "fps": None, "flying": None}
    import win32gui
    out["title"] = win32gui.GetWindowText(hwnd)

    handle = _bx.open_process_rw(pid)
    try:
        base = _bx.resolve_base_pointer(handle, _bx.MY_POINTER, "module")
        xa = _bx.resolve_target_addr(handle, base, _bx.OFFSET_TOADO_X)
        ya = _bx.resolve_target_addr(handle, base, _bx.OFFSET_TOADO_Y)
        # Coordinates are stored x10 in memory (writes multiply by 10), so divide
        # back for display; otherwise the panel reads 970,580 for 97,58.
        out["x"] = round(_bx.read_f64(handle, xa) / 10.0, 1)
        out["y"] = round(_bx.read_f64(handle, ya) / 10.0, 1)
        # The player level is an int32 272 bytes before the X coordinate in the
        # same object; verified stable across reads.
        try:
            import auto_unlimited as _au
            out["level"] = _au.unpack_value(_au.read_bytes(handle, xa - 272, 4), "i32")
        except Exception:
            out["level"] = None
        mid = _tn.read_map_id(handle)
        out["map_id"] = mid
        try:
            out["map"] = _tn.map_name_by_id(mid)
        except Exception:
            out["map"] = str(mid)
    except Exception as e:                              # noqa: BLE001
        out["error"] = f"đọc bộ nhớ lỗi: {e}"
    finally:
        _bx.close_handle(handle)

    # Flying state from the Bay/Xuống buttons.
    try:
        p_bay, p_xuong = _tn._fly_ui_points(hwnd)
        if p_xuong != (0, 0):
            out["flying"] = "Bay"
        elif p_bay != (0, 0):
            out["flying"] = "Mặt đất"
    except Exception:
        pass

    return out


def teleport(title: str, x: float, y: float) -> dict:
    """Walk-teleport to (x, y) in the current map.

    A single write to the player XY pointer only changes the client's local
    prediction; the server keeps the old position. The proven approach scans for
    every memory cell that matches the on-screen HUD coordinate (across int32,
    float32, and scale 1/10/100) and bursts the target into all of them together
    with the pointer pair, which the server then accepts.
    """
    hwnd, pid = _vh.find_flash_window(title)
    if not hwnd:
        return {"ok": False, "error": "không thấy cửa sổ game"}
    try:
        import win32process
        import entity_tele
        import teleport_to_objects
        process = teleport_to_objects.open_process_for_rw(pid)
        try:
            entity_tele.write_player_to_xy(
                process, hwnd, float(x), float(y),
                scan_module="", max_scan_mb=24, burst_bmx=40, use_hud_pairs=True,
            )
        finally:
            import read_memory
            read_memory.close_handle(process)
        time.sleep(0.3)
        info = client_info(title)
        return {"ok": True, "x": info.get("x"), "y": info.get("y")}
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "error": str(e)}


def set_flying(title: str, fly: bool) -> dict:
    hwnd, pid = _vh.find_flash_window(title)
    if not hwnd:
        return {"ok": False, "error": "không thấy cửa sổ game"}
    try:
        info = _tn.ensure_flying(hwnd) if fly else _tn.ensure_grounded(hwnd)
        return {"ok": True, "state": info}
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Bug bay: force the "flying" flag while the character stands on the ground.
# The game skips obstacle collision while the flag is set, so pathing walks
# straight through walls/terrain. Offset is 276 bytes before the X coordinate
# in the player object (verified: 0 on ground -> 1 in the air).
_FLY_FLAG_OFF = -276


def _flag_addr(handle) -> int:
    base = _bx.resolve_base_pointer(handle, _bx.MY_POINTER, "module")
    xa = _bx.resolve_target_addr(handle, base, _bx.OFFSET_TOADO_X)
    return xa + _FLY_FLAG_OFF


def set_bug_fly(title: str, enable: bool) -> dict:
    """Hold (or release) the flying flag so movement ignores obstacles.

    While enabled, the flag is rewritten on every game tick via a background
    thread; turning it off lets the game drop it back to its natural value."""
    hwnd, pid = _vh.find_flash_window(title)
    if not hwnd:
        return {"ok": False, "error": "không thấy cửa sổ game"}
    import threading
    import _bug_fly_state

    with _bug_fly_state.lock:
        # stop any previous holder for this pid
        prev = _bug_fly_state.holders.pop(pid, None)
        if prev is not None:
            prev["stop"].set()
    if not enable:
        return {"ok": True, "enabled": False}

    import auto_unlimited as _au
    handle = _bx.open_process_rw(pid)
    try:
        flag = _flag_addr(handle)
    except Exception as e:                              # noqa: BLE001
        _bx.close_handle(handle)
        return {"ok": False, "error": str(e)}

    stop = threading.Event()
    holder = {"stop": stop}

    def _run():
        plane = _bx.open_process_rw(pid)
        try:
            fa = _flag_addr(plane)
            while not stop.is_set():
                try:
                    _au.write_bytes(plane, fa, _au.pack_value(1, "i32"))
                except Exception:
                    break
                stop.wait(0.03)
        finally:
            _bx.close_handle(plane)

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    with _bug_fly_state.lock:
        _bug_fly_state.holders[pid] = holder
    return {"ok": True, "enabled": True, "flag": f"0x{flag:X}"}
