"""
Fast NPC tele: 1.txt lookup + calibrated map click + CheckLoadMap, then a
PostMessage walk to the NPC.

Coordinates are never written to memory: the client only sends `udcr`/`udcp` for
real mouse input, so a memory-poked position is dropped by the server and the
character snaps back to the map spawn. The walk in tele_walk.py is the movement
path the server accepts; the fly flag is read here to know whether obstacles are
ignored.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from typing import Optional, Tuple

import autoUtils
import auto_unlimited
import imgProcess
import win32api
import win32con
import win32gui
import win32process
from npc_data import find_npc, load_npc_data
import tele_walk
from tele_bmx_exact import (
    MY_POINTER,
    OFFSET_TOADO_X,
    OFFSET_TOADO_Y,
    close_handle,
    open_process_rw,
    read_f64,
    resolve_base_pointer,
    resolve_target_addr,
)
from tele_chat_link import pm_click
from tele_vpt import _press, bmx_xy

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_CLICKS_PATH = os.path.join(HERE, "resources", "map_clicks.json")
MAP_DATA_PATH = os.path.join(HERE, "resources", "map_data.txt")
TELE_DIR = os.path.join(HERE, "img", "teleport")
MAP2 = os.path.join(TELE_DIR, "map2.png")

# Cờ Bay nằm trong object người chơi, cách toạ độ X 276 byte: 0 = đất, 1 = bay.
_FLY_FLAG_OFF = -276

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

# BMx TienIch.cs — map id
MY_POINTER_MAP_ID = 11180660
OFFSET_MAP_ID = [272, 156, 2268, 156, 464]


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


def _toggle_fly(hwnd, want_flying: bool, retries: int = 6) -> dict:
    """Bật/tắt Bay và xác nhận bằng cờ trong RAM.

    Nút Bay/Xuống chỉ dùng để tìm chỗ bấm; trạng thái đọc từ cờ người chơi,
    vì dò ảnh trượt khi panel bị che hoặc ảnh nút đổi theo skin — chính cái đó
    từng làm tele báo "không xác nhận được trạng thái Bay".
    """
    info = {"want": want_flying, "state": _is_flying(hwnd), "clicks": 0}
    if info["state"] == want_flying:
        return info

    for _ in range(retries):
        p_bay, p_xuong = _fly_ui_points(hwnd)
        # Nút đang hiện là hành động sẽ thực hiện: "Bay" khi đứng đất, "Xuống"
        # khi đang bay.
        button = p_bay if want_flying else p_xuong
        if button != (0, 0):
            autoUtils.click(hwnd, button)
            info["clicks"] += 1
        else:
            _press(hwnd, "F")
            info["clicks"] += 1
        time.sleep(0.5)
        info["state"] = _is_flying(hwnd)
        if info["state"] == want_flying:
            break
    return info


def ensure_flying(hwnd, retries: int = 6) -> dict:
    """Bay trước khi tele: cất cánh thì tele mới không rơi về điểm spawn."""
    was = _is_flying(hwnd)
    info = _toggle_fly(hwnd, True, retries)
    return {"was_ground": not was, "flying": info["state"],
            "pressed_f": info["clicks"]}


def ensure_grounded(hwnd, retries: int = 6) -> dict:
    """Hạ cánh: đang bay thì không mở được hội thoại NPC."""
    was = _is_flying(hwnd)
    info = _toggle_fly(hwnd, False, retries)
    return {"was_flying": was, "grounded": not info["state"],
            "pressed_f": info["clicks"]}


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


def _close_popup(hwnd) -> bool:
    """Đóng dialog đang chặn sân (shop, hội thoại, bảng nhiệm vụ).

    Một dialog mở thì nuốt mọi cú click trên sân, nên nhân vật đứng im dù toạ
    độ đích đúng. ESC là đường đóng dialog của client; map id được kiểm lại để
    chắc ESC không đẩy client ra ngoài.
    """
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        before = read_map_id(handle)
        _press(hwnd, "ESC")
        time.sleep(0.35)
        return read_map_id(handle) == before
    finally:
        close_handle(handle)


def _current_map_name(hwnd) -> str:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        return map_name_by_id(read_map_id(handle))
    finally:
        close_handle(handle)


def _wait_stable(hwnd, *, stable_s: float = 1.2, timeout_s: float = 8.0) -> tuple:
    """Đợi toạ độ đứng yên hẳn.

    Ngay sau khi map nạp xong, server còn đang đặt nhân vật về điểm spawn; click
    phát ra trong khoảng đó bị bỏ qua và vị trí bị kéo ngược, nên phải chờ tới
    khi đứng yên thật rồi mới đi.
    """
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        last = (read_f64(handle, xa) / 10.0, read_f64(handle, ya) / 10.0)
        held = 0.0
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            time.sleep(0.25)
            now = (read_f64(handle, xa) / 10.0, read_f64(handle, ya) / 10.0)
            if abs(now[0] - last[0]) < 0.15 and abs(now[1] - last[1]) < 0.15:
                held += 0.25
                if held >= stable_s:
                    return now
            else:
                held = 0.0
            last = now
        return last
    finally:
        close_handle(handle)


def _walk_to_npc(hwnd, target, *, tol: float = 2.5) -> dict:
    """Đi bộ tới chân NPC.

    Đường duy nhất server chấp nhận, và cũng là đường dễ hỏng nhất: một cú
    click rơi vào nút UI sẽ mở bảng hoặc đổi map thay vì đi. Vì vậy map được
    kiểm lại sau mỗi lần đi, và vòng lặp dừng ngay khi map đổi.
    """
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        start_map = read_map_id(handle)
        walk = tele_walk.walk_to(
            hwnd, handle, xa, ya, read_f64,
            float(target[0]), float(target[1]), tol=tol,
            abort=lambda: read_map_id(handle),
            unblock=lambda: _close_popup(hwnd),
        )
        walk["map_changed"] = read_map_id(handle) != start_map
        return walk
    finally:
        close_handle(handle)


def _current_xy(hwnd, proc=None) -> tuple[float, float]:
    """Đọc toạ độ hiện tại; mở process nếu chưa có handle."""
    own = proc is None
    if own:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc = open_process_rw(pid)
    try:
        base = resolve_base_pointer(proc, MY_POINTER, "module")
        xa = resolve_target_addr(proc, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(proc, base, OFFSET_TOADO_Y)
        return read_f64(proc, xa) / 10.0, read_f64(proc, ya) / 10.0
    finally:
        if own:
            close_handle(proc)


def _is_flying(hwnd) -> bool:
    """Trạng thái Bay đọc thẳng từ cờ trong RAM.

    Cờ là int32 cách toạ độ X 276 byte về phía trước trong object người chơi:
    0 khi đứng đất, 1 khi đang bay. Dò ảnh nút Bay/Xuống dễ trượt khi panel bị
    che, nên cờ là nguồn chính.
    """
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        raw = auto_unlimited.read_bytes(handle, xa + _FLY_FLAG_OFF, 4)
        return bool(auto_unlimited.unpack_value(raw, "i32"))
    finally:
        close_handle(handle)


def _fly(hwnd, want_flying: bool) -> bool:
    """Bật/tắt Bay, trả về trạng thái thật sau thao tác."""
    return bool(_toggle_fly(hwnd, want_flying)["state"])


def _walk_verified(hwnd, target, *, tol: float = 2.5, attempts: int = 3) -> dict:
    """Đi bộ tới đích rồi xác nhận lại vị trí sau khi đứng yên.

    Server đặt nhân vật về điểm spawn vài giây sau khi vào map, nên kết quả
    của vòng lặp click chưa đủ để nói đã tới nơi; phải đọc lại sau khi toạ độ
    ổn định.
    """
    walk: dict = {"ok": False}
    for attempt in range(attempts):
        if attempt:
            _wait_stable(hwnd)
        walk = _walk_to_npc(hwnd, target, tol=tol)
        # Map đã đổi giữa đường thì toạ độ đích không còn nghĩa trên map mới;
        # bấm tiếp chỉ đẩy nhân vật đi xa hơn.
        if walk.get("map_changed"):
            walk["ok"] = False
            break
        if not walk["ok"]:
            continue
        _wait_stable(hwnd)
        x, y = _current_xy(hwnd)
        if math.hypot(x - target[0], y - target[1]) <= tol:
            return walk
        walk["ok"] = False
        walk["drifted_to"] = (round(x, 2), round(y, 2))
    return walk


def _approach_npc(
    hwnd, target, *, tol: float = 3.0, rounds: int = 3, via=None
) -> dict:
    """Tới sát NPC: bay trước, hạ cánh ở bước cuối, chỉ đi đất khi còn lệch.

    Bay bỏ qua va chạm nên tới đích trong hai cú click; đi đất thì đá, cây và
    mép nước chặn giữa đường và client bỏ cú click — đo được 26 s rồi chết so
    với 11 s khi bay trên cùng quãng. Hạ cánh đúng trên vật cản thì client đẩy
    nhân vật ra chỗ đi được, nên sau khi xuống đất phải đo lại và đi nốt quãng
    ngắn còn lại.

    `via` là điểm trung gian: bay cũng bỏ qua ranh giới map, nên đường thẳng
    có thể cắt qua cổng và cất nhân vật sang map bên cạnh.
    """
    route = [tuple(p) for p in (via or [])] + [tuple(target)]
    walk: dict = {"ok": False}
    for _ in range(rounds):
        _fly(hwnd, True)
        steps = 0
        for pt in route:
            leg = _walk_verified(hwnd, pt, tol=tol, attempts=1)
            steps += leg.get("steps", 0)
            if leg.get("map_changed"):
                walk = {"ok": False, "map_changed": True, "steps": steps,
                        "remaining": leg.get("remaining")}
                break
            if not leg["ok"]:
                walk = {"ok": False, "steps": steps,
                        "remaining": leg.get("remaining")}
                break
        else:
            walk = {"ok": True, "steps": steps}
        _fly(hwnd, False)
        _wait_stable(hwnd)
        x, y = _current_xy(hwnd)
        remaining = math.hypot(x - target[0], y - target[1])
        if remaining <= tol:
            return {"ok": True, "x": x, "y": y, "remaining": remaining,
                    "steps": walk.get("steps", 0)}
        if walk.get("map_changed"):
            return walk
        walk = _walk_verified(hwnd, target, tol=tol, attempts=1)
        if walk["ok"]:
            return walk
        if walk.get("map_changed"):
            return walk
    return walk


def _detour_point(start, target, side: float, offset: float = 35.0):
    """Điểm vòng sang một bên đường thẳng, để tránh cắt qua cổng map.

    Bay bỏ qua va chạm nên đường thẳng tới đích có thể chạy xuyên qua cổng và
    cất nhân vật sang map bên cạnh. Đi qua một điểm lệch phía trước rồi mới rẽ
    vào đích thì đường đi không còn cắt cổng nữa.
    """
    sx, sy = float(start[0]), float(start[1])
    dx, dy = float(target[0]) - sx, float(target[1]) - sy
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return (sx, sy)
    # Pháp tuyến của hướng đi, nhân `side` để chọn bên.
    px, py = -dy / norm * side, dx / norm * side
    mx, my = sx + dx * 0.5 + px * offset, sy + dy * 0.5 + py * offset
    # Bỏ dấu âm: toạ độ thế giới không âm, còn cận trên mỗi map mỗi khác nên
    # không đoán — điểm vòng ra ngoài map thì chặng đi tự hỏng và vòng thử sau
    # đổi sang bên kia.
    return (max(0.0, mx), max(0.0, my))


def tele_npc_and_click(
    hwnd,
    npc_name: str,
    *,
    map_name: str = "",
    template_path: str = "",
    force_leave: bool = False,
    click_npc: bool = False,
    attempts: int = 3,
) -> dict:
    """Nhảy map tới NPC (nếu cần) -> đi tới sát đích -> hạ cánh -> dừng.

    Chỉ di chuyển, không bấm vào NPC: cú bấm lên sprite khi nhân vật đứng ngay
    trên nó bị client hiểu thành click mặt đất, mở dialog shop hoặc kéo nhân
    vật đi xa, và dialog đó nuốt mọi cú click sau. Chỗ nào thật sự cần mở hội
    thoại thì truyền `click_npc=True`.

    Đường bay thẳng có thể cắt qua cổng map; khi đó map đổi giữa chừng, nên
    nhân vật được đưa lại vào map đích rồi đi vòng qua một điểm lệch bên.

    Chỉ PostMessage, không chiếm chuột.
    """
    target = (0, 0)
    info: dict = {}
    here = _current_map_name(hwnd)
    same_map = bool(map_name) and _norm(here) == _norm(map_name) and not force_leave
    if same_map:
        # Da dung map dich thi nhay map chi lam mat vi tri: leave-return dat lai
        # nhan vat ve diem spawn, roi phai di bo lai tu dau.
        from npc_data import find_npc, load_npc_data
        rows, _ = load_npc_data("")
        hit = find_npc(rows, map_name, npc_name, same_map_only=True)
        # find_npc rơi về map khác khi tên NPC không có trên map đang đứng; đi
        # theo kết quả đó là đi bộ tới toạ độ trống và báo hỏng sau vài phút.
        if not hit or _norm(hit.map_name) != _norm(map_name):
            raise SystemExit(f"NPC {npc_name!r} không có trên map {map_name!r}")
        target = (hit.x, hit.y)
        info = {"npc": hit.npc_name, "map": hit.map_name,
                "target": target, "skipped": True}

    # Bấm F lúc đã ở đúng map chỉ làm nhân vật kẹt animation cất cánh, và mọi
    # cú click sau đó bị bỏ qua — nên chỉ cần Bay khi thực sự phải nhảy map.
    if not same_map:
        ensure_flying(hwnd)
        info = tele_npc(hwnd, npc_name, map_name=map_name, force_leave=force_leave)
        target = info.get("target") or (0, 0)

    _press(hwnd, "ESC")
    _wait_stable(hwnd)

    want_mid = _map_id_by_name(map_name) if map_name else -1
    walk: dict = {"ok": False}
    for attempt in range(attempts):
        start = _current_xy(hwnd)
        via = None
        if attempt:
            # Lần trước map đổi giữa đường: về lại map đích rồi đi vòng.
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = open_process_rw(pid)
            try:
                off_map = want_mid >= 0 and read_map_id(handle) != want_mid
            finally:
                close_handle(handle)
            if off_map:
                _fly(hwnd, True)
                tele_npc(hwnd, npc_name, map_name=map_name, force_leave=False)
                _press(hwnd, "ESC")
                _wait_stable(hwnd)
                start = _current_xy(hwnd)
            via = [_detour_point(start, target, 1.0 if attempt % 2 else -1.0)]
        walk = _approach_npc(hwnd, target, via=via)
        info["attempts"] = attempt + 1
        if walk["ok"]:
            break

    info["walk"] = {k: walk.get(k) for k in ("ok", "x", "y", "remaining", "steps")}
    info["landed"] = not _is_flying(hwnd)

    # Việc dò template sprite chỉ để quyết định có click mở hội thoại NPC hay
    # không; nó không nói lên việc đã tới đúng toạ độ hay chưa.
    p_click = find_npc_click_point(hwnd, template_path) if click_npc else (0, 0)
    info["npc_found"] = p_click != (0, 0)
    if p_click != (0, 0):
        _pm_click_npc(hwnd, p_click)
        info["clicked"] = p_click
    else:
        info["clicked"] = (0, 0)
    info["ok"] = bool(walk["ok"])
    info["mouse_occupied"] = False
    return info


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


def wait_map_id(handle, want_mid: int, *, max_s: float = 9.0) -> bool:
    """Chờ map_id thật sự bằng map đích.

    Chỉ tiến trình nạp không đủ để nói đã sang map: client đứng yên ở 99% thì
    mọi phép so sánh tiến trình đều báo "xong" ngay cả khi cú click trượt. Map
    id là thứ duy nhất nói đúng đang ở map nào.
    """
    t0 = time.time()
    while time.time() - t0 < max_s:
        if read_map_id(handle) == want_mid:
            return True
        time.sleep(0.2)
    return read_map_id(handle) == want_mid


def wait_map_id_away(handle, from_mid: int, *, max_s: float = 6.0) -> bool:
    """Chờ map_id rời khỏi map hiện tại (chặng rời map khi tele trùng map)."""
    t0 = time.time()
    while time.time() - t0 < max_s:
        if read_map_id(handle) != from_mid:
            return True
        time.sleep(0.2)
    return read_map_id(handle) != from_mid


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
    # find_npc rơi về map khác khi tên NPC không có trên map được lọc; dùng kết
    # quả đó sẽ nhảy tới map không ai yêu cầu.
    if not hit or (map_name.strip() and _norm(hit.map_name) != _norm(map_name)):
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
            t = time.time()
            if not open_world_map(hwnd):
                raise SystemExit("Cannot open world map (leave)")
            # leave target is always a page-1 map in our prefer list
            ensure_worldmap_page(hwnd, handle, 1)
            steps["leave_open_map_ms"] = int((time.time() - t) * 1000)
            t = time.time()
            for _ in range(3):
                pm_click(hwnd, leave)
            # Click trượt vẫn quay lại đúng map cũ, nên chặng rời map phải xác
            # nhận bằng map id chứ không bằng cờ nạp.
            transit_loaded = wait_map_id_away(handle, cur_mid, max_s=6.0)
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

        map_cx, map_cy, page = click
        steps["open_map_ms"] = 0
        steps["click_node_ms"] = 0
        steps["load_ms"] = 0
        ok = False
        # Cú click lên node có thể trượt khi world map chưa hiện xong hoặc
        # trang đang chuyển: bấm lại cả cụm chứ không báo hỏng ngay.
        for attempt in range(1, 4):
            t = time.time()
            if not open_world_map(hwnd):
                raise SystemExit("Cannot open world map")
            ensure_worldmap_page(hwnd, handle, page)
            steps["open_map_ms"] += int((time.time() - t) * 1000)

            t = time.time()
            if single_node_click:
                lp = win32api.MAKELONG(map_cx, map_cy)
                win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lp)
                time.sleep(.07)
            for _ in range(1 if single_node_click else 2):
                pm_click(hwnd, (map_cx, map_cy))
                time.sleep(.08)
            steps["click_node_ms"] += int((time.time() - t) * 1000)

            t = time.time()
            ok = wait_map_id(handle, hit_mid, max_s=9.0)
            steps["load_ms"] += int((time.time() - t) * 1000)
            steps["dest_attempts"] = attempt
            if ok:
                break

        _press(hwnd, "ESC")
        time.sleep(0.3)

        if not ok:
            got = read_map_id(handle)
            raise RuntimeError(
                f"Không vào được map {hit.map_name!r} "
                f"(đang ở {map_name_by_id(got)!r}, id {got})."
            )

        # Vi tri that sau khi nap la diem spawn cua ban do, khong phai toa do da
        # ghi vao bo nho, nen phai doc lai thay vi dung gia tri cu.
        xy1 = bmx_xy(handle)[:2]
        try:
            dist = ((float(xy1[0]) - float(hit.x)) ** 2 + (float(xy1[1]) - float(hit.y)) ** 2) ** 0.5
        except Exception:
            dist = 999.0
        steps["dist_to_npc"] = round(dist, 2)
        steps["settle_xy"] = (round(float(xy1[0]), 1), round(float(xy1[1]), 1))

        sprite = find_npc_click_point(hwnd) if check_world_sprite else None
        steps["sprite"] = sprite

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
