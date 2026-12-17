"""
Fast NPC tele: 1.txt lookup + calibrated map click + BMx sticky + CheckLoadMap.

No OCR. No fixed 4–6s sleeps. Leave-map only when already on target map.
Mirrors BMx PhuToiMap2 timing (memory load %, tight coord writes).
"""
from __future__ import annotations

import argparse
import json
import os
import time
from typing import Optional, Tuple

import autoUtils
import imgProcess
import win32api
import win32con
import win32gui
import win32process
from npc_data import find_npc, load_npc_data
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
from tele_chat_link import pm_click
from tele_vpt import _press, bmx_xy

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_CLICKS_PATH = os.path.join(HERE, "resources", "map_clicks.json")
MAP_DATA_PATH = os.path.join(HERE, "resources", "map_data.txt")
TELE_DIR = os.path.join(HERE, "img", "teleport")
MAP2 = os.path.join(TELE_DIR, "map2.png")

# BMx TienIch.PhuToiMap2 — toggle world-map page 1↔2
PAGE_SWITCH_XY = (917, 562)
# dataMaps indices 40..47 (exclusive 48) open world-map on page 2
PAGE2_INDEX_LO = 40
PAGE2_INDEX_HI = 48
PAGE2_RAW_NAMES = (
    "Thành Phố Chìm",
    "Tứ Tức Đảo",
    "Vĩnh Dạ Cảng",
    "Mã Thạch Tuyết",
    "Thiên Đường Thần Thánh",
    "Thiên Không Thành",
    "Mị Hoặc Lâm",
    "Điêu Linh Thôn",
)

# BMx TienIch.cs — map id / load progress
MY_POINTER_MAP_ID = 11180660
OFFSET_MAP_ID = [272, 156, 2268, 156, 464]
MY_POINTER_MAP_LOAD = 11170512
OFFSET_MAP_LOAD = [216, 12, 84, 1036, 704]
OFFSET_MAP_DATA = [216, 12, 84, 1036, 728]


def _norm(s: str) -> str:
    import re
    from teleport_to_objects import _normalize_text

    return _normalize_text(s or "")


PAGE2_NAMES = {_norm(n) for n in PAGE2_RAW_NAMES}


def map_page_for_name(map_name: str) -> int:
    return 2 if _norm(map_name) in PAGE2_NAMES else 1


def _map_index_by_id(map_id: int) -> int:
    """0-based index in map_data.txt / AppMain.dataMaps; -1 if unknown."""
    if map_id < 0 or not os.path.isfile(MAP_DATA_PATH):
        return -1
    with open(MAP_DATA_PATH, "r", encoding="utf-8") as f:
        i = 0
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            try:
                if int(parts[3]) == int(map_id):
                    return i
            except ValueError:
                pass
            i += 1
    return -1


def _map_id_by_name(map_name: str) -> int:
    """Resolve map display name → map_id from map_data.txt; -1 if unknown."""
    if not map_name or not os.path.isfile(MAP_DATA_PATH):
        return -1
    want = _norm(map_name)
    with open(MAP_DATA_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            if _norm(parts[2]) == want:
                try:
                    return int(parts[3])
                except ValueError:
                    return -1
    return -1


def _npc_point_ok(p: Tuple[int, int], *, danh: bool = False) -> bool:
    """Reject false matches. World boss sits mid (~560,240); combat boss is left."""
    if not p or p == (0, 0):
        return False
    x, y = int(p[0]), int(p[1])
    # World NPC mid/lower-center. Combat boss sits left (x~250–350).
    if danh:
        return 480 <= x <= 720 and 150 <= y <= 400
    return 420 <= x <= 750 and 150 <= y <= 400


def find_npc_click_point(hwnd, template_path: str = "", tol: float = 0.52):
    """Find world NPC sprite (not combat boss) for post-tele lock."""
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return (0, 0)
    paths = []
    if template_path:
        paths.append(template_path)
    # Prefer nhận template — danh template also hits combat boss on left.
    paths.extend(
        [
            os.path.join(HERE, "img", "thai_co", "npc_nhanq.png"),
            os.path.join(HERE, "img", "thai_co", "npc_danh.png"),
        ]
    )
    for path in paths:
        if not os.path.isfile(path):
            continue
        needle = imgProcess.getImg(path)
        if needle is None:
            continue
        is_danh = "npc_danh" in os.path.basename(path).lower()
        p = imgProcess.findImgPoint(needle, screen, tol)
        if _npc_point_ok(p, danh=is_danh):
            return p
        p = imgProcess.findImgPointMultiScale(
            needle,
            screen,
            scales=[0.8, 0.88, 0.95, 1.0, 1.08, 1.15, 1.22],
            tolerance=max(0.45, tol - 0.05),
        )
        if _npc_point_ok(p, danh=is_danh):
            return p
    return (0, 0)


def _fly_ui_points(hwnd, *, screen=None):
    bay_paths = [
        os.path.join(HERE, "img", "daily", "bay.png"),
        os.path.join(HERE, "img", "thai_co", "bay.png"),
        os.path.join(HERE, "resources", "vpt_images", "BayBtn.png"),
    ]
    xuong_path = os.path.join(HERE, "img", "daily", "xuong.png")
    if screen is None:
        screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return (0, 0), (0, 0)
    h, w = screen.shape[:2]
    x0, y0 = round(w * .92), round(h * .54)
    roi = screen[y0:round(h * .60), x0:]

    def match(path):
        needle = imgProcess.getImg(path)
        if needle is None or any(a < b for a, b in zip(roi.shape[:2], needle.shape[:2])):
            return (0, 0)
        x, y = imgProcess.findImgPoint(needle, roi, 0.7)
        return (x + x0, y + y0) if (x, y) != (0, 0) else (0, 0)

    p_xuong = (0, 0)
    if os.path.isfile(xuong_path):
        p_xuong = match(xuong_path)
    p_bay = (0, 0)
    for path in bay_paths:
        if not os.path.isfile(path):
            continue
        p_bay = match(path)
        if p_bay != (0, 0):
            break
    return p_bay, p_xuong


def ensure_flying(hwnd, retries: int = 6) -> dict:
    """
    Tele while 'xuống' (ground) lands on map spawn.
    Must be flying first. BMx: Bay.png → press F; Xuong.png → already flying.
    The fly toggle button needs the PostMessage hover+click that autoUtils.click
    sends (a bare pm_click without WM_MOUSEMOVE often does nothing), so use
    autoUtils.click (still PostMessage-only, no real mouse).
    """
    info = {"was_ground": False, "flying": False, "pressed_f": 0}

    for _ in range(retries):
        p_bay, p_xuong = _fly_ui_points(hwnd)
        if p_xuong != (0, 0):
            info["flying"] = True
            return info
        if p_bay != (0, 0):
            info["was_ground"] = True
            autoUtils.click(hwnd, p_bay)
            time.sleep(0.5)
            continue
        _press(hwnd, "F")
        info["pressed_f"] += 1
        time.sleep(0.4)

    _, p_xuong = _fly_ui_points(hwnd)
    info["flying"] = p_xuong != (0, 0)
    return info


def ensure_grounded(hwnd, retries: int = 6) -> dict:
    """
    Cannot interact with NPC while flying ("Không thể nhấn khi đang trên không").
    Xuong.png visible → click it to land; Bay.png → already on ground.
    Use autoUtils.click (PostMessage hover+click) — a bare pm_click on the fly
    toggle frequently does nothing.
    """
    info = {"was_flying": False, "grounded": False, "pressed_f": 0}

    for _ in range(retries):
        p_bay, p_xuong = _fly_ui_points(hwnd)
        if p_bay != (0, 0) and p_xuong == (0, 0):
            info["grounded"] = True
            return info
        if p_xuong != (0, 0):
            info["was_flying"] = True
            autoUtils.click(hwnd, p_xuong)
            time.sleep(0.5)
            continue
        _press(hwnd, "F")
        info["pressed_f"] += 1
        time.sleep(0.4)

    p_bay, p_xuong = _fly_ui_points(hwnd)
    info["grounded"] = p_bay != (0, 0) and p_xuong == (0, 0)
    return info


def _pm_click_npc(hwnd, pt: Tuple[int, int]) -> None:
    """PostMessage click NPC / Nhận NV — never moves the real mouse."""
    x, y = int(pt[0]), int(pt[1])
    for cy in (y - 70, y - 95, y - 40, y):
        p = (x, max(8, cy))
        # hover then click (Flash sometimes needs move)
        lp = win32api.MAKELONG(p[0], p[1])
        win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lp)
        time.sleep(0.03)
        pm_click(hwnd, p)
        time.sleep(0.08)


def _sticky_hold_xy(hwnd, x: float, y: float, seconds: float = 1.5) -> None:
    """Keep writing dest XY so game does not snap back to spawn."""
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        t0 = time.time()
        while time.time() - t0 < seconds:
            _write_xy(handle, xa, ya, x, y)
    finally:
        close_handle(handle)


def tele_npc_and_click(
    hwnd,
    npc_name: str,
    *,
    map_name: str = "",
    template_path: str = "",
    click_fallback: Tuple[int, int] = (640, 240),
    force_leave: bool = False,
    click_npc: bool = True,
) -> dict:
    """
    Fly → tele to NPC (leave-then-enter if same map) → sticky-hold → optional click.
    PostMessage only — does not occupy the system mouse.
    Never left-clicks the world if NPC sprite is not found (avoids run-around).
    """
    ensure_flying(hwnd)

    p0 = find_npc_click_point(hwnd, template_path)
    tele_info: dict = {"skipped_tele": False, "npc_found": False, "ok": False}
    target = (194.0, 52.0)

    if p0 != (0, 0) and not force_leave:
        tele_info["skipped_tele"] = True
        tele_info["before_click"] = p0
    else:
        tele_info.update(
            tele_npc(
                hwnd, npc_name, map_name=map_name, force_leave=force_leave
            )
        )
        tgt = tele_info.get("target") or target
        try:
            target = (float(tgt[0]), float(tgt[1]))
        except Exception:
            pass
        _press(hwnd, "ESC")
        # Hold NPC tile hard — weak hold lands on spawn (e.g. 66,147).
        p0 = (0, 0)
        t_find = time.time()
        while time.time() - t_find < 4.0:
            _sticky_hold_xy(hwnd, target[0], target[1], seconds=0.35)
            p0 = find_npc_click_point(hwnd, template_path)
            if p0 != (0, 0):
                break

    # Land while holding NPC tile — xuống without sticky snaps to spawn.
    _sticky_hold_xy(hwnd, target[0], target[1], seconds=0.6)
    tele_info["land"] = ensure_grounded(hwnd)
    t_land = time.time()
    while time.time() - t_land < 2.0:
        _sticky_hold_xy(hwnd, target[0], target[1], seconds=0.25)
        p0 = find_npc_click_point(hwnd, template_path)
        if p0 != (0, 0):
            break

    tele_info["npc_found"] = p0 != (0, 0)
    tele_info["target"] = target
    if p0 == (0, 0):
        # Do NOT fallback-click map center — that makes the character walk.
        tele_info["clicked"] = (0, 0)
        tele_info["used_fallback_click"] = False
        tele_info["ok"] = False
        tele_info["mouse_occupied"] = False
        return tele_info

    if click_npc:
        _sticky_hold_xy(hwnd, target[0], target[1], seconds=0.3)
        _pm_click_npc(hwnd, p0)
        _sticky_hold_xy(hwnd, target[0], target[1], seconds=0.4)
    tele_info["clicked"] = p0
    tele_info["ok"] = True
    tele_info["mouse_occupied"] = False
    return tele_info


def current_worldmap_page(handle) -> int:
    """BMx: if current map index in [40,48) world map opens on page 2."""
    mid = read_map_id(handle)
    idx = _map_index_by_id(mid)
    if PAGE2_INDEX_LO <= idx < PAGE2_INDEX_HI:
        return 2
    return 1


def _page2_visible(hwnd) -> bool:
    """True if page-2 landmark (Điêu Linh label crop) is on screen."""
    wm2 = os.path.join(TELE_DIR, "WorldMap2.png")
    return _find_template(hwnd, wm2, 0.65) is not None


def ensure_worldmap_page(hwnd, handle, target_page: int) -> None:
    """Toggle page via BMx click (917,562) if needed. World map must be open."""
    want = int(target_page)
    # Prefer visual page-2 check — index heuristic can disagree with UI
    if want == 2:
        if _page2_visible(hwnd):
            return
        for _ in range(2):
            pm_click(hwnd, PAGE_SWITCH_XY)
            time.sleep(0.55)
            if _page2_visible(hwnd):
                return
        return
    # want page 1
    if not _page2_visible(hwnd):
        return
    pm_click(hwnd, PAGE_SWITCH_XY)
    time.sleep(0.55)


def load_map_clicks(path: str = MAP_CLICKS_PATH) -> dict:
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    out = {}
    for k, v in raw.items():
        if k.startswith("_"):
            continue
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            out[_norm(k)] = (int(v[0]), int(v[1]), int(v[2]) if len(v) > 2 else 1)
    return out


def save_map_click(map_name: str, x: int, y: int, page: int = 1, path: str = MAP_CLICKS_PATH) -> None:
    data = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    data[map_name] = [int(x), int(y), int(page)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _resolve_click(map_name: str, clicks: dict) -> Optional[Tuple[int, int, int]]:
    return clicks.get(_norm(map_name))


def _read_chain_f64(handle, base_off: int, offsets: list) -> float:
    base = resolve_base_pointer(handle, base_off, "module")
    addr = resolve_target_addr(handle, base, offsets)
    return read_f64(handle, addr)


def read_map_id(handle) -> int:
    try:
        return int(_read_chain_f64(handle, MY_POINTER_MAP_ID, OFFSET_MAP_ID))
    except Exception:
        return -1


def snapshot_map_data(handle) -> float:
    try:
        return _read_chain_f64(handle, MY_POINTER_MAP_LOAD, OFFSET_MAP_DATA)
    except Exception:
        return -1.0


def check_load_pct(handle, data_old: float) -> float:
    """BMx CheckLoadMap: 0 = not loading / same; else load/data*100."""
    try:
        data = _read_chain_f64(handle, MY_POINTER_MAP_LOAD, OFFSET_MAP_DATA)
        load = _read_chain_f64(handle, MY_POINTER_MAP_LOAD, OFFSET_MAP_LOAD)
    except Exception:
        return 0.0
    if data == 100.0 or data == data_old:
        return 0.0
    if data <= 0:
        return 0.0
    return load / data * 100.0


def _find_template(hwnd, path: str, tol: float = 0.8) -> Optional[Tuple[int, int]]:
    if not path or not os.path.isfile(path):
        return None
    screen = imgProcess.captureWindow(hwnd)
    needle = imgProcess.getImg(path)
    if screen is None or needle is None:
        return None
    pt = imgProcess.findImgPoint(needle, screen, tolerance=tol)
    if not pt or (pt[0] == 0 and pt[1] == 0):
        return None
    return int(pt[0]), int(pt[1])


def open_world_map(hwnd, timeout_s: float = 3.5) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        if _find_template(hwnd, MAP2, 0.78):
            return True
        for _ in range(3):
            _press(hwnd, "ESC")
            time.sleep(0.06)
        _press(hwnd, "M")
        time.sleep(0.28)
    return _find_template(hwnd, MAP2, 0.78) is not None


def _write_xy(handle, xa, ya, x: float, y: float) -> None:
    write_f64(handle, xa, float(x) * 10.0)
    write_f64(handle, ya, float(y) * 10.0)


def sticky_until_loaded_hwnd(
    hwnd,
    handle,
    xa,
    ya,
    x: float,
    y: float,
    data_old: float,
    *,
    max_s: float = 6.0,
    settle_s: float = 0.45,
    cap_every_s: float = 0.06,
) -> bool:
    """
    Background spam-writes (proven) while main thread watches fade.
    Capture must NOT block writes — that caused spawn defaults (100,100 / 200,100).
    """
    import threading

    stop = threading.Event()

    def _spam():
        while not stop.is_set():
            try:
                _write_xy(handle, xa, ya, x, y)
            except Exception:
                pass

    th = threading.Thread(target=_spam, daemon=True)
    th.start()
    t0 = time.time()
    saw_pct = False
    saw_dark = False
    ok = False
    # Abort only when NO load at all (same-map soft click). Once load starts,
    # hold sticky through settle — stopping early drops you on map spawn.
    no_load_abort_s = min(1.35, max_s)
    try:
        while time.time() - t0 < max_s:
            per = check_load_pct(handle, data_old)
            if per > 5:
                saw_pct = True
            if per >= 99.0:
                # Keep spam thread alive during settle (spawn vs NPC hinge)
                time.sleep(max(settle_s, 1.2))
                ok = True
                break
            screen = imgProcess.captureWindow(hwnd)
            if screen is not None:
                dark = float(screen[120:500, 100:900].mean())
                if dark < 42:
                    saw_dark = True
                elif saw_dark and dark > 58:
                    time.sleep(max(settle_s, 1.2))
                    ok = True
                    break
            elapsed = time.time() - t0
            if elapsed >= no_load_abort_s and not saw_pct and not saw_dark:
                time.sleep(min(0.25, settle_s))
                ok = False
                break
            time.sleep(cap_every_s)
        else:
            ok = saw_pct or saw_dark
            if ok:
                time.sleep(max(settle_s, 1.0))
    finally:
        stop.set()
        th.join()
        t1 = time.time()
        # After a real load, keep writing or game snaps to spawn (60,120 / 100,100)
        burst_s = 1.15 if (saw_pct or saw_dark or ok) else 0.1
        while time.time() - t1 < burst_s:
            try:
                _write_xy(handle, xa, ya, x, y)
            except Exception:
                break
    return ok


def map_name_by_id(map_id: int) -> str:
    """Reverse lookup map_data.txt map id → display name; '' if unknown."""
    want = int(map_id)
    if want < 0 or not os.path.isfile(MAP_DATA_PATH):
        return ""
    with open(MAP_DATA_PATH, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 4 or parts[0].startswith("#"):
                continue
            try:
                if int(parts[3]) == want:
                    return parts[2].strip()
            except ValueError:
                continue
    return ""


def pick_leave_click(
    clicks: dict,
    target_map: str,
    *,
    avoid: Tuple[str, ...] = (),
    avoid_id: int = -1,
) -> Optional[Tuple[int, int]]:
    """Any calibrated map that is not the target and not where we already stand."""
    prefer = ["Đông Huyền Thành", "Đông Xuất Vân", "Tinh Linh Thành", "Huyền Lâm Tộc"]
    blocked = {_norm(target_map)}
    blocked.update(_norm(name) for name in avoid if name)
    cur_name = map_name_by_id(avoid_id)
    if cur_name:
        blocked.add(_norm(cur_name))
    for name in prefer:
        if _norm(name) in blocked:
            continue
        c = clicks.get(_norm(name))
        if c:
            return c[0], c[1]
    for name, c in clicks.items():
        if name in blocked:
            continue
        return c[0], c[1]
    return None


def tele_npc(
    hwnd,
    npc_name: str,
    *,
    map_name: str = "",
    clicks_path: str = MAP_CLICKS_PATH,
    data_path: str = "",
    force_leave: bool = False,
    current_map: str = "",
    check_world_sprite: bool = True,
) -> dict:
    rows, src = load_npc_data(data_path)
    hit = find_npc(rows, map_name, npc_name, same_map_only=bool(map_name.strip()))
    if not hit:
        raise SystemExit(f"NPC not found: {npc_name!r} map={map_name!r}")
    return _tele_destination(hwnd, hit.map_name, (hit.x, hit.y), npc_name=hit.npc_name,
                             src=src, clicks_path=clicks_path, force_leave=force_leave,
                             current_map=current_map, check_world_sprite=check_world_sprite)


def tele_map_point(hwnd, map_name, target):
    return _tele_destination(hwnd, map_name, target, check_world_sprite=False, single_node_click=True)


def _tele_destination(hwnd, map_name, target, *, npc_name=None, src=None,
                      clicks_path=MAP_CLICKS_PATH, force_leave=False, current_map="",
                      check_world_sprite=False, single_node_click=False):
    from types import SimpleNamespace

    hit = SimpleNamespace(map_name=map_name, x=target[0], y=target[1], npc_name=npc_name)

    clicks = load_map_clicks(clicks_path)
    click = _resolve_click(hit.map_name, clicks)
    if not click:
        raise SystemExit(
            f"No calibrated world-map click for {hit.map_name!r}. "
            f"Add to {clicks_path}"
        )

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    t_all = time.time()
    steps: dict = {"lookup_ms": 0}  # filled by caller timing below
    try:
        t = time.time()
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        xy0 = bmx_xy(handle)[:2]
        steps["resolve_ptr_ms"] = int((time.time() - t) * 1000)

        # Ground tele → spawn. Must fly first (PostMessage, no mouse grab).
        fly = ensure_flying(hwnd)
        steps["fly"] = fly
        if not fly["flying"]:
            raise RuntimeError("Không xác nhận được trạng thái Bay trước khi tele.")

        # Same-map tele without leave only sticky-writes client XY →
        # HUD shows target coords but server rejects ("tốc độ di chuyển quá nhanh")
        # and you are NOT actually next to the NPC. Always leave-then-enter.
        left = False
        cur_mid = read_map_id(handle)
        hit_mid = _map_id_by_name(hit.map_name)
        same_map = (
            force_leave
            or (bool(current_map.strip()) and _norm(current_map) == _norm(hit.map_name))
            or (hit_mid >= 0 and cur_mid == hit_mid)
        )
        need_leave = same_map

        # Do NOT prewrite dest XY while still on another map — that desyncs
        # client/server and triggers "tốc độ di chuyển quá nhanh".
        steps["prewrite_ms"] = 0
        steps["same_map_leave"] = bool(need_leave)
        steps["cur_map_id"] = int(cur_mid)
        steps["hit_map_id"] = int(hit_mid)

        if need_leave:
            leave = pick_leave_click(clicks, hit.map_name)
            if leave is None:
                raise SystemExit("Need leave-map but no other calibrated click")
            data_old = snapshot_map_data(handle)
            t = time.time()
            if not open_world_map(hwnd):
                raise SystemExit("Cannot open world map (leave)")
            # leave target is always a page-1 map in our prefer list
            ensure_worldmap_page(hwnd, handle, 1)
            steps["leave_open_map_ms"] = int((time.time() - t) * 1000)
            t = time.time()
            for _ in range(3):
                pm_click(hwnd, leave)
            transit_loaded = sticky_until_loaded_hwnd(
                hwnd, handle, xa, ya, 100, 100, data_old, max_s=5.0, settle_s=0.2
            )
            _press(hwnd, "ESC")
            steps["leave_load_ms"] = int((time.time() - t) * 1000)
            transit_mid = read_map_id(handle)
            if not transit_loaded or transit_mid < 0 or transit_mid == cur_mid:
                raise RuntimeError("Không xác nhận đã rời map trước khi dịch chuyển đến đích.")
            if not ensure_flying(hwnd)["flying"]:
                raise RuntimeError("Không xác nhận trạng thái Bay sau khi rời map.")
            base = resolve_base_pointer(handle, MY_POINTER, "module")
            xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
            ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
            left = True
            # After leave-load, brief hold at transit coords is enough;
            # dest XY is written only when clicking the target map node.

        data_old = snapshot_map_data(handle)
        t = time.time()
        if not open_world_map(hwnd):
            raise SystemExit("Cannot open world map")
        map_cx, map_cy, page = click
        ensure_worldmap_page(hwnd, handle, page)
        steps["open_map_ms"] = int((time.time() - t) * 1000)

        t = time.time()
        # Set the destination just before selecting its node, not before
        # opening the map or during the transit leg.
        if single_node_click:
            lp = win32api.MAKELONG(map_cx, map_cy)
            win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(.07)
        _write_xy(handle, xa, ya, hit.x, hit.y)
        time.sleep(.12)
        for _ in range(1 if single_node_click else 4):
            pm_click(hwnd, (map_cx, map_cy))
            _write_xy(handle, xa, ya, hit.x, hit.y)
        steps["click_node_ms"] = int((time.time() - t) * 1000)

        t = time.time()
        ok = sticky_until_loaded_hwnd(
            hwnd, handle, xa, ya, hit.x, hit.y, data_old, max_s=8.0, settle_s=1.5
        )
        steps["load_sticky_ms"] = int((time.time() - t) * 1000)

        t = time.time()
        # Short hold after ESC — long sticky = speed warn + fake XY vs HUD
        post_hold = 0.55 if ok else 0.1
        t1 = time.time()
        while time.time() - t1 < post_hold:
            _write_xy(handle, xa, ya, hit.x, hit.y)
        _press(hwnd, "ESC")
        t2 = time.time()
        while time.time() - t2 < (0.3 if ok else 0.05):
            _write_xy(handle, xa, ya, hit.x, hit.y)
        steps["post_ms"] = int((time.time() - t) * 1000)

        # Stop writing — memory echo of sticky is NOT real position.
        # Truth = NPC sprite mid-screen (and optional HUD OCR).
        time.sleep(0.25)
        xy1 = bmx_xy(handle)[:2]
        try:
            dist = ((float(xy1[0]) - float(hit.x)) ** 2 + (float(xy1[1]) - float(hit.y)) ** 2) ** 0.5
        except Exception:
            dist = 999.0
        steps["dist_to_npc"] = round(dist, 2)
        steps["settle_xy"] = (round(float(xy1[0]), 1), round(float(xy1[1]), 1))

        sprite = find_npc_click_point(hwnd) if check_world_sprite else None
        steps["sprite"] = sprite
        if sprite == (0, 0):
            # Real land missed NPC — short fly sticky rescue, then re-check sprite.
            ensure_flying(hwnd)
            t3 = time.time()
            while time.time() - t3 < 1.6:
                _write_xy(handle, xa, ya, hit.x, hit.y)
            time.sleep(0.25)
            sprite = find_npc_click_point(hwnd)
            steps["sprite"] = sprite
            xy1 = bmx_xy(handle)[:2]
            try:
                dist = (
                    (float(xy1[0]) - float(hit.x)) ** 2
                    + (float(xy1[1]) - float(hit.y)) ** 2
                ) ** 0.5
            except Exception:
                dist = 999.0
            steps["dist_after_rescue"] = round(dist, 2)
            steps["settle_xy"] = (round(float(xy1[0]), 1), round(float(xy1[1]), 1))

        return {
            "npc": hit.npc_name,
            "map": hit.map_name,
            "target": (hit.x, hit.y),
            "before": xy0,
            "after": xy1,
            "left": left,
            "loaded": ok,
            "skipped": False,
            "ms": int((time.time() - t_all) * 1000),
            "steps_ms": steps,
            "data": src,
            "click": (map_cx, map_cy),
        }
    finally:
        close_handle(handle)


def main():
    p = argparse.ArgumentParser(description="Fast NPC tele from 1.txt + map_clicks.json")
    p.add_argument("--title", default="windy")
    p.add_argument("--npc", required=True)
    p.add_argument("--map", default="", help="Optional map filter")
    p.add_argument("--data", default="")
    p.add_argument("--clicks", default=MAP_CLICKS_PATH)
    p.add_argument(
        "--force-leave",
        action="store_true",
        help="Leave current map first (required when already on target map)",
    )
    p.add_argument(
        "--current-map",
        default="",
        help="If set and equals NPC map, auto leave-then-enter",
    )
    args = p.parse_args()

    hwnd = autoUtils.getHandle(args.title)
    if not hwnd:
        raise SystemExit(f"Window not found: {args.title}")
    info = tele_npc(
        hwnd,
        args.npc,
        map_name=args.map,
        clicks_path=args.clicks,
        data_path=args.data,
        force_leave=args.force_leave,
        current_map=args.current_map,
    )
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
