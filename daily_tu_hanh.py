"""Auto hoàn thành Nhiệm vụ Tu hành (mua "Tự động tu hành" 200.000 bạc).

Luồng ĐÃ VERIFY LIVE trên client này (frame native 1050x686):

    NPC "Trưởng Lão Vô Ưu Tộc" @ Thiện Tĩnh Địa (219,50)
      nhãn tên NPC (template tu_hanh_npc_name.png) → click thân NPC → dialog NPC
      row "Tự động tu hành" (280,362)  →  cửa sổ "Tự động hoàn thành phụ bản"
      "Bắt đầu" (640,388)              →  dialog "Xác nhận tiêu phí 200000 bạc"
      "Có" (487,373)                   →  chat "[Thông báo] Mất: 200000 Bạc",
                                          đồng hồ 30:00 chạy, panel trái "Trận 1…"

Nhận diện NPC bằng NHÃN TÊN, không dùng badge "Nhận N.Vụ": badge đó còn khớp
cả marker nhiệm vụ trên đầu nhân vật mình và NPC khác cùng map (Vi Nhân Sư
Biểu) → click nhầm là nhân vật đi bộ.

Trạng thái panel (không cần OCR):
  * pane trái nhiều chữ trắng (>400 px)  = đang hiện "Hướng dẫn"  → CHƯA chạy
  * pane trái ít chữ trắng               = đang hiện danh sách "Trận N kết thúc"
  * nút "Hủy bỏ" khớp mạnh (>0.93)       = đang chạy
  * "Bắt đầu" + pane trái ít chữ         = hôm nay đã xong → chỉ đóng bảng

QUAN TRỌNG — cửa sổ KHÔNG lưu trạng thái: đóng rồi mở lại luôn hiện
30:00 / 0/20 / "Bắt đầu" dù hôm nay đã chạy. Vì vậy khi bấm "Bắt đầu" + "Có"
mà server đã có lượt, server KHÔNG trừ bạc mà trả chat
"[Hệ thống] Nhiệm vụ tu hành hôm nay đã hoàn thành!" và panel reset về như cũ.
Module coi đó là state "done_today", ghi state_tu_hanh.json để các lần gọi sau
trong ngày không mở bảng/bấm lại (tránh spam). Không có rủi ro mất bạc.

Quy tắc bắt buộc rút từ chính bảng hướng dẫn trong game:
  * Đang chạy mà ĐÓNG BẢNG = xem như dừng → sau khi bấm "Có" TUYỆT ĐỐI không
    gửi ESC, không bấm "Hủy bỏ"/"Hoàn thành nhanh"; để nguyên cửa sổ 30 phút.
  * Hết 20 vòng (00:00, "Tiến độ 20/20") là tự xong; lúc đó mới được đóng bảng.
  * Mỗi trận 90 giây; offline vẫn tiếp tục.

Chỉ PostMessage: không di chuyển chuột thật, không cướp focus.
"""
from __future__ import annotations

import os
import sys
import time

import cv2
import numpy as np

import imgProcess
import postinput

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DAILY = os.path.join(HERE, "img", "daily")

NPC_MAP = "Thiện Tĩnh Địa"
NPC_XY = (219, 50)

NAME_TMPL = os.path.join(IMG_DAILY, "tu_hanh_npc_name.png")
TITLE_TMPL = os.path.join(IMG_DAILY, "tu_hanh_title.png")
START_TMPL = os.path.join(IMG_DAILY, "tu_hanh_btn_start.png")
HUY_TMPL = os.path.join(IMG_DAILY, "tu_hanh_btn_huy.png")

NAME_TOL = 0.90
TITLE_TOL = 0.93
START_TOL = 0.95
HUY_TOL = 0.93

# Tâm nhãn tên NPC → thân NPC (sprite nằm phía trên nhãn).
NAME_TO_BODY = (-20, -66)

# --- geometry (native 1050x686) -------------------------------------------
# Nút X đỏ của dialog NPC (chỉ có khi dialog thật sự mở). Vùng này trên bản đồ
# thường không có gì đỏ đậm nên là mỏ neo tin cậy hơn cả chữ vàng (lá cây vàng
# trên map cũng khớp ngưỡng vàng, nhưng không tạo blob X đỏ 12x12).
DLG_X_BOX = (432, 88, 478, 132)
DLG_X_RED_MIN = 40
ROW_TRIES = (362, 360, 358, 364, 356)
ROW_CLICK_X = 280               # bấm lệch trái, tránh mép chữ
BTN_START = (640, 388)
CONFIRM_YES = (487, 373)
CONFIRM_NO = (561, 373)
CONFIRM_BOX = (445, 352, 600, 395)  # chỉ vùng 2 nút Có/Không (tránh nút Bắt đầu x≈640)

LEFT_PANE = (250, 150, 450, 300)   # vùng chữ pane trái
INSTRUCTIONS_WHITE_MIN = 400       # "Hướng dẫn" ⇒ nhiều chữ trắng

BAG_NOTE = "Số lượng túi cần: Chưa có — luôn giữ đủ chỗ trống"


def _grab(hwnd):
    return imgProcess.captureWindow(hwnd)


def _move(hwnd, pt, wait=0.22):
    if pt is None:
        return
    postinput.move(hwnd, (int(pt[0]), int(pt[1])), settle=wait)


def _click(hwnd, pt, after=0.55):
    if pt is None:
        return
    import autoUtils

    autoUtils.click(hwnd, (int(pt[0]), int(pt[1])))
    if after:
        time.sleep(after)


def _press_key(hwnd, key):
    postinput.press(hwnd, key)


_TMPL_CACHE: dict[str, np.ndarray] = {}


def _template(path):
    t = _TMPL_CACHE.get(path)
    if t is None:
        img = cv2.imread(path)
        if img is None:
            raise RuntimeError(f"Thiếu template: {path}")
        t = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        _TMPL_CACHE[path] = t
    return t


def _score(screen, path):
    """(score, tâm native) của template trên frame native."""
    if screen is None:
        return 0.0, (0, 0)
    g = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    t = _template(path)
    if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]:
        return 0.0, (0, 0)
    r = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _ml, ml = cv2.minMaxLoc(r)
    h, w = t.shape
    return float(mx), (ml[0] + w // 2, ml[1] + h // 2)


def window_open(screen) -> bool:
    return _score(screen, TITLE_TMPL)[0] >= TITLE_TOL


def running(screen) -> bool:
    return _score(screen, HUY_TMPL)[0] >= HUY_TOL


def can_start(screen) -> bool:
    return _score(screen, START_TMPL)[0] >= START_TOL


def instructions_shown(screen) -> bool:
    x0, y0, x1, y1 = LEFT_PANE
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return False
    return int((roi.min(axis=2) > 190).sum()) >= INSTRUCTIONS_WHITE_MIN


def npc_dialog_open(screen) -> bool:
    """Dialog NPC có nút X đỏ ~18x18 ở (455,108).

    Không dùng chữ vàng: lá cây trên map cũng vàng chói → false-positive. Nút X
    đỏ của dialog không xuất hiện ở bất kỳ HUD/panel nào khác trong vùng này.
    """
    if screen is None:
        return False
    x0, y0, x1, y1 = DLG_X_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return False
    B = roi[:, :, 0].astype(int)
    G = roi[:, :, 1].astype(int)
    R = roi[:, :, 2].astype(int)
    mask = ((R > 110) & (R > G + 60) & (R > B + 60)).astype(np.uint8)
    n, _lab, st, _ct = cv2.connectedComponentsWithStats(mask, 8)
    for j in range(1, n):
        w, h, a = int(st[j][2]), int(st[j][3]), int(st[j][4])
        if a >= DLG_X_RED_MIN and 8 <= w <= 26 and 8 <= h <= 26:
            return True
    return False


def _teal_buttons(screen):
    """2 nút Có / Không của dialog xác nhận.

    Lọc chặt: bề cao >= 14 và diện tích >= 300 để loại viền khung teal mỏng
    (dải 155x11 ở đáy vùng) và phần nút "Bắt đầu" chỉ lọt mép.
    """
    x0, y0, x1, y1 = CONFIRM_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return []
    B = roi[:, :, 0].astype(int)
    G = roi[:, :, 1].astype(int)
    R = roi[:, :, 2].astype(int)
    mask = ((G > 140) & (B > 110) & (R < 150)).astype(np.uint8)
    n, _lab, st, ct = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for j in range(1, n):
        w, h, a = int(st[j][2]), int(st[j][3]), int(st[j][4])
        if a >= 300 and 30 <= w <= 90 and 14 <= h <= 30:
            out.append((int(ct[j][0]) + x0, int(ct[j][1]) + y0))
    out.sort()
    return out


def confirm_dialog_open(screen) -> bool:
    """Dialog 'Xác nhận tiêu phí 200000 bạc' ⇒ đúng 2 nút teal Có / Không."""
    return len(_teal_buttons(screen)) >= 2


# --- mở panel --------------------------------------------------------------
def _find_npc_name(screen):
    """Tâm nhãn "Trưởng Lão Vô Ưu Tộc" — neo duy nhất cho đúng NPC này.

    Badge "Nhận N.Vụ" không dùng được: NPC khác (Vi Nhân Sư Biểu) và marker
    nhiệm vụ trên đầu nhân vật mình cũng khớp template.
    """
    score, pt = _score(screen, NAME_TMPL)
    if score >= NAME_TOL:
        return pt
    return None


def at_npc(screen) -> bool:
    return _find_npc_name(screen) is not None


def ensure_near_npc(hwnd, log=print) -> bool:
    """Đứng cạnh NPC. Nếu đã thấy nhãn tên NPC thì khỏi tele."""
    if at_npc(_grab(hwnd)):
        return True
    try:
        from tele_npc_fast import tele_map_point, ensure_grounded
    except Exception as exc:  # pragma: no cover
        log(f"tu hanh: không import được tele ({exc})")
        return False
    for force in (False, True):
        try:
            if force:
                from tele_npc_fast import _tele_destination

                _tele_destination(
                    hwnd, NPC_MAP, NPC_XY,
                    check_world_sprite=False, single_node_click=True,
                    force_leave=True,
                )
            else:
                tele_map_point(hwnd, NPC_MAP, NPC_XY)
        except SystemExit as exc:
            log(f"tu hanh: tele lỗi ({exc})")
            continue
        except Exception as exc:
            log(f"tu hanh: tele lỗi ({exc})")
            continue
        time.sleep(0.6)
        try:
            ensure_grounded(hwnd)
        except Exception:
            pass
        for _ in range(4):
            if at_npc(_grab(hwnd)):
                log("tu hanh: đã đứng cạnh Trưởng Lão Vô Ưu Tộc")
                return True
            time.sleep(0.8)
    return False


def open_npc_dialog(hwnd, log=print) -> bool:
    for attempt in range(3):
        screen = _grab(hwnd)
        if npc_dialog_open(screen):
            return True
        pts = []
        name_pt = _find_npc_name(screen)
        if name_pt:
            bx = name_pt[0] + NAME_TO_BODY[0]
            by = name_pt[1] + NAME_TO_BODY[1]
            # sprite cao ~140px: bấm từ ngực xuống chân NPC
            pts.extend([(bx, by), (bx, by + 30), (bx, by - 20), (bx + 10, by + 55)])
        else:
            # Chưa thấy nhãn tên ⇒ KHÔNG bấm mù vào đất (nhân vật sẽ đi bộ).
            # Chỉ dùng toạ độ NPC đã biết khi đang đứng đúng chỗ theo bản đồ.
            pts.extend([(533, 317), (533, 280), (533, 350)])
        for pt in pts:
            _move(hwnd, pt)
            _click(hwnd, pt, after=1.0)
            if npc_dialog_open(_grab(hwnd)):
                log(f"tu hanh: mở dialog NPC tại {pt}")
                return True
        log(f"tu hanh: chưa mở được dialog NPC (lần {attempt + 1})")
    return False


def open_auto_window(hwnd, log=print) -> bool:
    screen = _grab(hwnd)
    if window_open(screen):
        return True
    if not npc_dialog_open(screen) and not open_npc_dialog(hwnd, log):
        return False
    for y in ROW_TRIES:
        _move(hwnd, (ROW_CLICK_X, y))
        _click(hwnd, (ROW_CLICK_X, y), after=1.5)
        if window_open(_grab(hwnd)):
            log(f"tu hanh: mở cửa sổ Tự động hoàn thành phụ bản (row y={y})")
            return True
    return False


# --- start / verify -------------------------------------------------------
def _click_yes(hwnd) -> bool:
    screen = _grab(hwnd)
    btns = _teal_buttons(screen)
    pt = btns[0] if btns else CONFIRM_YES
    for cand in (pt, CONFIRM_YES):
        _move(hwnd, cand)
        _click(hwnd, cand, after=1.2)
        if not confirm_dialog_open(_grab(hwnd)):
            return True
    return False


def _decline(hwnd):
    screen = _grab(hwnd)
    btns = _teal_buttons(screen)
    pt = btns[-1] if len(btns) >= 2 else CONFIRM_NO
    _move(hwnd, pt)
    _click(hwnd, pt, after=0.8)


def _started(hwnd) -> bool:
    screen = _grab(hwnd)
    return running(screen) or (window_open(screen) and not instructions_shown(screen))


# --- chống tiêu 200.000 bạc 2 lần/ngày ------------------------------------
# Cửa sổ này KHÔNG lưu trạng thái "hôm nay đã xong": đóng rồi mở lại luôn hiện
# 30:00 / 0/20 / "Bắt đầu". Vì vậy phải tự ghi lại ngày đã bắt đầu / đã bị từ chối.


def _state_dir() -> str:
    """Thư mục ghi được khi đóng gói .exe (cạnh file exe, không phải _MEIPASS)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return HERE


STATE_PATH = os.path.join(_state_dir(), "state_tu_hanh.json")


def _load_state() -> dict:
    try:
        import json

        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_state(**updates) -> None:
    try:
        import json

        st = _load_state()
        st.update(updates)
        with open(STATE_PATH, "w", encoding="utf-8") as fh:
            json.dump(st, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def started_today() -> bool:
    st = _load_state()
    return st.get("last_run_date") == _today()


def blocked_today() -> bool:
    """Server đã từ chối hôm nay (đã hoàn thành / hết lượt) — đừng bấm lại."""
    st = _load_state()
    return st.get("blocked_date") == _today()


def _close_panel(hwnd):
    """Đóng bảng khi CHẮC CHẮN không có lượt chạy nào đang chạy."""
    _press_key(hwnd, "ESC")
    time.sleep(0.4)


def run(hwnd, *, dry_run=False, log=print) -> dict:
    """Bấm Bắt đầu → Có (tiêu 200.000 bạc) và ĐỂ NGUYÊN cửa sổ 30 phút.

    dry_run=True: chỉ mở tới panel và báo trạng thái, không tiêu bạc.
    """
    res = {
        "state": "unknown",
        "started": False,
        "window_open": False,
        "spent_silver": 0,
        "summary": "",
    }

    # Đã xác nhận server từ chối hôm nay → không mở bảng, không bấm gì.
    if blocked_today():
        res["state"] = "done_today"
        res["summary"] = (
            "Hôm nay nhiệm vụ tu hành đã hoàn thành (server đã từ chối) — "
            "không chi thêm 200.000 bạc."
        )
        return res

    # Đã bắt đầu hôm nay: chỉ cần nhìn frame hiện tại, KHÔNG tele về NPC.
    if started_today() and not dry_run:
        screen = _grab(hwnd)
        if window_open(screen) and running(screen):
            res["state"] = "running"
            res["window_open"] = True
            res["summary"] = (
                "Tự động tu hành đang chạy — không đóng bảng, chờ đủ 20/20 là xong. "
                f"({BAG_NOTE})"
            )
            return res
        res["state"] = "already_today"
        res["summary"] = (
            "Hôm nay đã bắt đầu tự động tu hành rồi — không chi thêm 200.000 bạc. "
            "Không cần mở lại bảng."
        )
        return res

    screen = _grab(hwnd)
    opened_by_us = False
    if not window_open(screen):
        opened_by_us = True
        if not open_auto_window(hwnd, log):
            if ensure_near_npc(hwnd, log):
                open_auto_window(hwnd, log)
            screen = _grab(hwnd)
            if not window_open(screen):
                res["summary"] = "Không mở được cửa sổ Tự động hoàn thành phụ bản."
                return res
    res["window_open"] = True

    screen = _grab(hwnd)

    if running(screen):
        res["state"] = "running"
        if not started_today():
            _save_state(last_run_date=_today(), last_run_at=int(time.time()),
                        last_started=True)
        res["summary"] = (
            "Tự động tu hành đang chạy — không đóng bảng, chờ đủ 20/20 là xong. "
            f"({BAG_NOTE})"
        )
        return res

    # Đã bắt đầu hôm nay rồi (panel mở lại vẫn hiện 30:00) → không tiêu thêm.
    if started_today() and not dry_run:
        res["state"] = "already_today"
        res["summary"] = (
            "Hôm nay đã bắt đầu tự động tu hành rồi — không chi thêm 200.000 bạc. "
            "Chỉ đóng bảng."
        )
        if opened_by_us:
            _close_panel(hwnd)
        return res

    if instructions_shown(screen):
        res["state"] = "ready"
    else:
        res["state"] = "done"

    if res["state"] == "done":
        res["summary"] = "Hôm nay đã hoàn thành 20/20 — chỉ đóng bảng."
        if not dry_run and opened_by_us:
            _close_panel(hwnd)
        return res

    if dry_run:
        res["summary"] = (
            "Sẵn sàng: bấm Bắt đầu sẽ tiêu 200.000 bạc và chạy 30 phút "
            f"(20 vòng). {BAG_NOTE}"
        )
        if opened_by_us:
            _close_panel(hwnd)
        return res

    # --- bấm Bắt đầu ------------------------------------------------------
    for attempt in range(2):
        _move(hwnd, BTN_START)
        _click(hwnd, BTN_START, after=1.0)
        screen = _grab(hwnd)
        if confirm_dialog_open(screen):
            log("tu hanh: dialog xác nhận 200.000 bạc → bấm Có")
            _click_yes(hwnd)
            time.sleep(1.8)
            if _started(hwnd):
                res["started"] = True
                res["spent_silver"] = 200000
                _save_state(last_run_date=_today(), last_run_at=int(time.time()),
                            last_started=True, blocked_date="")
                break
            # Server từ chối: panel quay lại "Hướng dẫn"/30:00 và chat báo
            # "[Hệ thống] Nhiệm vụ tu hành hôm nay đã hoàn thành!". Không mất bạc.
            if confirm_dialog_open(_grab(hwnd)):
                _decline(hwnd)
            _save_state(blocked_date=_today(), blocked_at=int(time.time()),
                        last_started=False)
            _close_panel(hwnd)
            res["state"] = "done_today"
            res["summary"] = (
                "Server báo hôm nay nhiệm vụ tu hành đã hoàn thành — không mất bạc. "
                "Đã đóng bảng, mai chạy lại."
            )
            return res
        if _started(hwnd):
            res["started"] = True
            res["spent_silver"] = 200000
            _save_state(last_run_date=_today(), last_run_at=int(time.time()),
                        last_started=True, blocked_date="")
            break
        log(f"tu hanh: chưa thấy dialog xác nhận (lần {attempt + 1})")

    if not res["started"]:
        res["summary"] = "Không bấm được nút Bắt đầu (panel đổi trạng thái?)."
        return res

    # Để nguyên cửa sổ 30 phút — đóng bảng = dừng.
    res["state"] = "running"
    res["summary"] = (
        "Đã bắt đầu tự động tu hành 20 vòng / 30 phút (tiêu 200.000 bạc). "
        "Đang để nguyên bảng — KHÔNG đóng, hết 20/20 là xong. "
        f"{BAG_NOTE}"
    )
    return res
