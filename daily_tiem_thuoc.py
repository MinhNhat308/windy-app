"""Auto hoàn thành Nhiệm vụ Tiệm Thuốc (2 vòng/ngày).

Luồng ĐÃ VERIFY LIVE trên client này (frame native 1050x686):

    tracker phải "• Hóa Kinh Cúc (x/5)"  -> click link vàng (886,198)
      → auto-walk tới "Tiệm Thuốc Bác Sĩ Vương" @ Đông Huyền Thành (200,32)
      → dialog NPC (nút X xanh ~455,108) → dòng "Nhiệm vụ" (310,336)
      → cửa sổ "NPC nhiệm vụ": OCR dòng đích (448,168,665,187) để chọn map,
        OCR dòng yêu cầu (450,212,580,230) → "Hóa Kinh Cúc (n/5)"
    → tele Kỵ Bình Nguyên (360,535) hoặc Lê Dương Đảo (420,300)
    → tìm bụi bằng tpl_herb, click giữa bụi → đợi 4.2s cast "Đang hái dược..."
      → đọc lại tracker (800,190,940,208) tới khi (5/5)
    → về ĐHT, mở lại dialog → Nhiệm vụ → cửa sổ → "Xong" (232,422)
      (TUYỆT ĐỐI không click "Bỏ" 315,423)

Chỉ PostMessage: không di chuyển chuột thật, không cướp focus.
"""
from __future__ import annotations

import os
import re
import sys
import time
import unicodedata

import cv2
import numpy as np

import imgProcess  # đặt pytesseract.tesseract_cmd ở import (line 18)
import postinput

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(HERE, "img", "tiemthuoc")

SPRITE_TMPL = os.path.join(IMG_DIR, "npc_bsv_sprite.png")
PLATE_TMPL = os.path.join(IMG_DIR, "npc_bsv_plate.png")
DLG_X_TMPL = os.path.join(IMG_DIR, "tpl_dlg_x.png")
QUEST_HDR_TMPL = os.path.join(IMG_DIR, "tpl_quest_hdr.png")
QUEST_TAB_TMPL = os.path.join(IMG_DIR, "tpl_quest_tabrow.png")
XONG_TMPL = os.path.join(IMG_DIR, "tpl_quest_xong.png")
HERB_TMPL = os.path.join(IMG_DIR, "tpl_herb.png")

SPRITE_TOL = 0.90      # sprite bác sĩ 0.96–1.00 có mặt / 0.36–0.65 vắng
DLG_X_TOL = 0.90       # tpl_dlg_x 1.00 dialog mở / 0.31–0.67 đóng
HDR_TOL = 0.93         # tpl_quest_hdr 1.00 cửa sổ rộng mở / 0.36–0.80 đóng
HERB_TOL = 0.75        # tpl_herb 0.90–0.99 bụi / ≤0.63 sau hái / 0.50 nền
XONG_TOL = 0.93

# --- toạ độ (native 1050x686) ---------------------------------------------
TRACKER_LINK = (886, 198)       # link vàng tự đi tới bác sĩ
TRACKER_BAND = (800, 190, 940, 208)   # chữ trắng "Hóa Kinh Cúc (n/5)"
TRACKER_ROI = (795, 190, 945, 208)
TRACKER_WHITE_MIN = 170

DOCTOR_TELE = ("Đông Huyền Thành", (514, 287))
MAPS = {
    "Kỵ Bình Nguyên": (360, 535),
    "Lê Dương Đảo": (420, 300),
}

DLG_X_BOX = (432, 88, 478, 132)
DLG_X_RED_MIN = 40

ROW_NHIEM_VU = ((310, 336), (242, 336))   # dòng "Nhiệm vụ" / dấu ?
WIDE_X = (660, 107)
XONG_CLICK = (232, 422)                   # "Xong" — KHÔNG BAO GIỜ click Bỏ (315,423)

DEST_BOX = (448, 168, 665, 187)
REQ_BOX = (450, 212, 580, 230)

HERB_MAX_X = 970                # tránh side-menu phải (x ≥ 990)
CAST_WAIT = 4.2
MAX_HARVEST = 9
CYCLES_PER_DAY = 2

_QUEST_RE = re.compile(r"H[oỗũaáăâ][a ]?Kinh\s*C[úu]a?c", re.IGNORECASE)
_PROG_RE = re.compile(r"\(\s*(\d)\s*[/⁄:;]\s*5\s*\)")
_PROG_LOOSE = re.compile(r"\(\s*(\d)\s*5\s*\)")

_TMPL_CACHE: dict[str, np.ndarray] = {}

_SUMMARY_NONE = "Không có nhiệm vụ Tiệm Thuốc đang hoạt động."


# --- helpers ---------------------------------------------------------------
def _grab(hwnd):
    return imgProcess.captureWindow(hwnd)


def _move(hwnd, pt, wait=0.22):
    if pt is None:
        return
    postinput.move(hwnd, (int(pt[0]), int(pt[1])), settle=wait)


def _click(hwnd, pt, after=0.6):
    if pt is None:
        return
    import autoUtils

    autoUtils.click(hwnd, (int(pt[0]), int(pt[1])))
    if after:
        time.sleep(after)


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
    g = cv2.cvtColor(np.asarray(screen), cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
    t = _template(path)
    if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]:
        return 0.0, (0, 0)
    r = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _ml, ml = cv2.minMaxLoc(r)
    h, w = t.shape
    return float(mx), (ml[0] + w // 2, ml[1] + h // 2)


def _is_bgr(arr):
    return arr.ndim == 3 and arr.shape[2] >= 3


# --- OCR -------------------------------------------------------------------
def _white_mask_ocr(img, box, *, scale=4, psm=7, lang="vie", whitelist="", thr=170):
    """Mặt nạ chữ trắng: cả 3 kênh > thr, crop, phóng INTER_NEAREST, đảo đen-trên-trắng."""
    import pytesseract
    from PIL import Image

    if img is None:
        return ""
    x0, y0, x1, y1 = box
    c = img[y0:y1, x0:x1]
    if c.size == 0:
        return ""
    m = ((c[..., 0] > thr) & (c[..., 1] > thr) & (c[..., 2] > thr)).astype(np.uint8) * 255
    m = cv2.resize(m, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    cfg = f"--psm {psm}"
    if whitelist:
        cfg += f" -c tessedit_char_whitelist={whitelist}"
    try:
        txt = pytesseract.image_to_string(
            Image.fromarray(255 - m), lang=lang, config=cfg, timeout=10
        )
    except Exception:
        return ""
    return txt.strip()


def _deaccent(text: str) -> str:
    t = text.replace("đ", "d").replace("Đ", "D")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t.lower()


def tracker_state(img):
    """(active, progress) từ tracker bên phải.

    active = đủ dòng pixel trắng trong dải đích y 194–203, x 795–945
    (no_quest chỉ có vài pixel lẻ ≤5/dòng). progress = số trong "(n/5)" hoặc None.
    """
    if img is None or img.ndim != 3:
        return False, None
    x0, y0, x1, y1 = TRACKER_ROI
    band = img[y0:y1, x0:x1]
    if band.size == 0:
        return False, None
    white = band.min(axis=2) > TRACKER_WHITE_MIN
    hit_rows = sum(1 for r in white[4:15] if int(r.sum()) >= 8)
    active = hit_rows >= 3
    if not active:
        return False, None
    n = None
    txt = _white_mask_ocr(img, TRACKER_BAND, scale=4, psm=7, lang="eng",
                          whitelist="0123456789()/", thr=TRACKER_WHITE_MIN)
    m = _PROG_RE.search(txt) or _PROG_LOOSE.search(txt)
    if m:
        n = int(m.group(1))
    if n is None:
        txt2 = _white_mask_ocr(img, TRACKER_BAND, scale=4, psm=7, lang="vie",
                               thr=TRACKER_WHITE_MIN)
        m = _PROG_RE.search(txt2) or _PROG_LOOSE.search(txt2)
        if m:
            n = int(m.group(1))
    if n is not None:
        n = max(0, min(5, n))
    return True, n


def npc_dialog_open(screen) -> bool:
    if screen is None:
        return False
    s, _ = _score(screen, DLG_X_TMPL)
    if s >= DLG_X_TOL:
        return True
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


def quest_window_open(screen) -> bool:
    return _score(screen, QUEST_HDR_TMPL)[0] >= HDR_TOL


def find_doctor(screen):
    """Tâm sprite bác sĩ (530,217 khi camera settle) nếu có mặt."""
    if screen is None:
        return None
    s, pt = _score(screen, SPRITE_TMPL)
    return pt if s >= SPRITE_TOL else None


def parse_destination(text: str):
    """Dòng 'Đến Kỵ Bình Nguyên hoặc Lê Dương Đảo' (OCR có thể sai dấu) → tên map."""
    t = _deaccent(text or "")
    if not t.strip():
        return None
    left, sep, right = t.partition("hoac")
    if not sep:
        # OCR dính chữ "hoặc" → tách thô quanh "binh"/"duong"
        parts = re.split(r"\s+", t)
        mid = len(parts) // 2
        left = " ".join(parts[:mid])
        right = " ".join(parts[mid:])
    r = right.replace(".", " ").replace("|", " ")
    if ("dao" in r.split() or "d.ng" in r or "duong dao" in r
            or ("duong" in r and "nguyen" not in r)):
        return "Lê Dương Đảo"
    if any(k in left for k in ("binh", "nguy")) or "binh nguyen" in t:
        return "Kỵ Bình Nguyên"
    if "dao" in t.split():
        return "Lê Dương Đảo"
    return None


def parse_progress(text: str):
    m = _PROG_RE.search(text or "") or _PROG_LOOSE.search(text or "")
    if not m:
        return None
    return max(0, min(5, int(m.group(1))))


def read_wide_quest(img):
    """(map_name, progress, dest_text, req_text) từ cửa sổ 'NPC nhiệm vụ' đang mở."""
    dest_txt = _white_mask_ocr(img, DEST_BOX, scale=4, psm=7, lang="vie", thr=165)
    req_txt = _white_mask_ocr(img, REQ_BOX, scale=4, psm=7, lang="vie", thr=155)
    if parse_progress(req_txt) is None:
        # fallback: box rộng hơn, psm 6 (đã verify s433)
        req2 = _white_mask_ocr(img, (450, 210, 600, 232), scale=3, psm=6,
                               lang="vie", thr=165)
        if parse_progress(req2) is not None or _QUEST_RE.search(req2 or ""):
            req_txt = req2
    if parse_destination(dest_txt) is None:
        dest2 = _white_mask_ocr(img, (450, 170, 670, 186), scale=6, psm=7,
                                lang="vie", thr=180)
        if parse_destination(dest2) is not None:
            dest_txt = dest2
    return parse_destination(dest_txt), parse_progress(req_txt), dest_txt, req_txt


# --- điều hướng tới NPC / mở cửa sổ ----------------------------------------
def ensure_near_doctor(hwnd, log=print) -> bool:
    """Đứng cạnh bác sĩ ở ĐHT. Đã thấy sprite thì khỏi tele."""
    if find_doctor(_grab(hwnd)):
        return True
    try:
        from tele_npc_fast import tele_map_point, ensure_grounded
    except Exception as exc:
        log(f"tiem thuoc: không import được tele ({exc})")
        return False
    for force in (False, True):
        try:
            if force:
                from tele_npc_fast import _tele_destination

                _tele_destination(
                    hwnd, DOCTOR_TELE[0], DOCTOR_TELE[1],
                    check_world_sprite=False, single_node_click=True,
                    force_leave=True,
                )
            else:
                tele_map_point(hwnd, DOCTOR_TELE[0], DOCTOR_TELE[1])
        except SystemExit as exc:
            log(f"tiem thuoc: tele lỗi ({exc})")
            continue
        except Exception as exc:
            log(f"tiem thuoc: tele lỗi ({exc})")
            continue
        time.sleep(0.6)
        try:
            ensure_grounded(hwnd)
        except Exception:
            pass
        for _ in range(5):
            if find_doctor(_grab(hwnd)):
                log("tiem thuoc: đã đứng cạnh Tiệm Thuốc Bác Sĩ Vương")
                return True
            time.sleep(0.8)
    return False


def _defocus(hwnd):
    try:
        postinput.move(hwnd, (12, 10), settle=0.05)
    except Exception:
        pass


def _open_dialog(hwnd, log=print, tracker_active=True, attempts=3) -> bool:
    """Mở dialog bác sĩ: link tracker (nếu có) → click sprite → thử lại."""
    for attempt in range(attempts):
        screen = _grab(hwnd)
        if npc_dialog_open(screen):
            return True
        if attempt == 0 and tracker_active:
            _defocus(hwnd)
            _click(hwnd, TRACKER_LINK, after=1.4)
            if npc_dialog_open(_grab(hwnd)):
                log("tiem thuoc: mở dialog NPC qua link tracker")
                return True
        pt = find_doctor(_grab(hwnd))
        if pt:
            for cand in (pt, (pt[0], pt[1] + 30), (pt[0], pt[1] - 25)):
                _move(hwnd, cand)
                _click(hwnd, cand, after=1.0)
                if npc_dialog_open(_grab(hwnd)):
                    log(f"tiem thuoc: mở dialog NPC tại {cand}")
                    return True
        elif tracker_active and not ensure_near_doctor(hwnd, log):
            log("tiem thuoc: chưa tới được bác sĩ")
        log(f"tiem thuoc: chưa mở được dialog NPC (lần {attempt + 1})")
    return False


def _close_dialog_or_window(hwnd, log=print):
    screen = _grab(hwnd)
    if quest_window_open(screen):
        _move(hwnd, WIDE_X)
        _click(hwnd, WIDE_X, after=0.6)
        if quest_window_open(_grab(hwnd)):
            _defocus(hwnd)
            postinput.press(hwnd, "ESC")
            time.sleep(0.5)
    screen = _grab(hwnd)
    if npc_dialog_open(screen):
        _click(hwnd, (455, 108), after=0.6)


def open_wide_quest(hwnd, log=print):
    """Mở cửa sổ 'NPC nhiệm vụ' (dialog → dòng Nhiệm vụ). Trả về frame nếu mở được."""
    screen = _grab(hwnd)
    if quest_window_open(screen):
        return screen
    active, _ = tracker_state(screen)
    if not _open_dialog(hwnd, log, tracker_active=active,
                        attempts=3 if active else 1):
        return None
    for pt in ROW_NHIEM_VU:
        _move(hwnd, pt)
        _click(hwnd, pt, after=1.2)
        screen = _grab(hwnd)
        if quest_window_open(screen):
            log(f"tiem thuoc: mở cửa sổ NPC nhiệm vụ tại {pt}")
            return screen
    log("tiem thuoc: không mở được cửa sổ NPC nhiệm vụ")
    return None


# --- tìm bụi hái -------------------------------------------------------------
def find_herb(img):
    """(score, tâm) của bụi Hóa Kinh Cúc khớp mạnh nhất trong x < HERB_MAX_X."""
    if img is None or img.ndim != 3:
        return 0.0, None
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    t = _template(HERB_TMPL)
    if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]:
        return 0.0, None
    xmax = min(HERB_MAX_X, g.shape[1])
    if xmax <= t.shape[1]:
        return 0.0, None
    r = cv2.matchTemplate(g[:, :xmax], t, cv2.TM_CCOEFF_NORMED)
    _mn, mx, _ml, ml = cv2.minMaxLoc(r)
    h, w = t.shape
    pt = (ml[0] + w // 2, ml[1] + h // 2)
    if pt[0] >= HERB_MAX_X:
        return 0.0, None
    return float(mx), pt


def _harvest_loop(hwnd, map_name, progress, log=print):
    """Tele tới map rồi click bụi tới khi tracker báo (5/5) hoặc hết lượt."""
    from tele_npc_fast import tele_map_point

    target = MAPS[map_name]
    try:
        tele_map_point(hwnd, map_name, target)
    except SystemExit as exc:
        log(f"tiem thuoc: tele {map_name} lỗi ({exc})")
        raise RuntimeError(f"Không tele được tới {map_name}: {exc}")
    except Exception as exc:
        log(f"tiem thuoc: tele {map_name} lỗi ({exc})")
        raise RuntimeError(f"Không tele được tới {map_name}: {exc}")
    time.sleep(0.8)
    try:
        from tele_npc_fast import ensure_grounded

        ensure_grounded(hwnd)
    except Exception:
        pass

    done = progress if progress is not None else 0
    clicks = 0
    idle_scans = 0
    for _step in range(MAX_HARVEST * 3):
        if done >= 5:
            break
        if clicks >= MAX_HARVEST:
            break
        screen = _grab(hwnd)
        active, n_trk = tracker_state(screen)
        if active and n_trk is not None:
            if n_trk > done:
                done = n_trk
            if done >= 5:
                break
        score, pt = find_herb(screen)
        if pt is None or score < HERB_TOL:
            idle_scans += 1
            if idle_scans >= 6:
                log(f"tiem thuoc: không thấy bụi nào (score={score:.3f}) để hái tiếp")
                break
            # đổi góc nhìn nhẹ để camera trả về vị trí ổn định rồi quét lại
            time.sleep(1.0)
            continue
        idle_scans = 0
        _move(hwnd, pt)
        log(f"tiem thuoc: hái bụi tại {pt} (score={score:.3f}, tiến độ {done}/5)")
        _click(hwnd, pt, after=0.0)
        clicks += 1
        time.sleep(CAST_WAIT)
        screen = _grab(hwnd)
        active, n_trk = tracker_state(screen)
        if active and n_trk is not None:
            if n_trk > done:
                done = n_trk
        else:
            done += 1
        log(f"tiem thuoc: sau hái → tiến độ {done}/5 (tracker={'on' if active else 'off'})")
    return done, clicks


# --- turn-in ---------------------------------------------------------------
def _turn_in(hwnd, log=print) -> bool:
    screen = _grab(hwnd)
    if not quest_window_open(screen):
        # nếu dialog còn mở từ trước thì click thẳng dòng Nhiệm vụ
        if not npc_dialog_open(screen):
            active, _ = tracker_state(screen)
            if not _open_dialog(hwnd, log, tracker_active=active):
                ensure_near_doctor(hwnd, log)
                if not _open_dialog(hwnd, log, tracker_active=False):
                    return False
        screen = _grab(hwnd)
        if not quest_window_open(screen):
            for pt in ROW_NHIEM_VU:
                _move(hwnd, pt)
                _click(hwnd, pt, after=1.2)
                screen = _grab(hwnd)
                if quest_window_open(screen):
                    break
        if not quest_window_open(screen):
            log("tiem thuoc: không mở được lại cửa sổ NPC nhiệm vụ để trả")
            return False

    # chỉ bấm "Xong" (232,422) — KHÔNG bao giờ bấm "Bỏ" (315,423)
    for attempt in range(2):
        _move(hwnd, XONG_CLICK)
        _click(hwnd, XONG_CLICK, after=1.4)
        screen = _grab(hwnd)
        active, n = tracker_state(screen)
        if not active:
            log("tiem thuoc: đã trả nhiệm vụ (tracker đã xóa)")
            return True
        if not quest_window_open(screen) and not npc_dialog_open(screen):
            # cửa sổ đóng sau Xong → coi như xong nếu tracker không còn đích
            if not active:
                return True
        if attempt == 0:
            log(f"tiem thuoc: Xong lần 1 chưa cập nhật (tracker={'on' if active else 'off'}, {n}/5)")
    # xác nhận lại: mở cửa sổ xem còn nhiệm vụ không
    screen = _grab(hwnd)
    if quest_window_open(screen):
        map_name, prog, _d, _r = read_wide_quest(screen)
        log(f"tiem thuoc: sau Xong cửa sổ vẫn mở (map={map_name}, tiến độ={prog})")
        if prog is not None and prog < 5:
            return False
        _move(hwnd, XONG_CLICK)
        _click(hwnd, XONG_CLICK, after=1.4)
        active, _ = tracker_state(_grab(hwnd))
        return not active
    active, _ = tracker_state(_grab(hwnd))
    if active:
        return False
    return True


# --- state -----------------------------------------------------------------
def _state_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return HERE


STATE_PATH = os.path.join(_state_dir(), "state_tiem_thuoc.json")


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


def cycles_today() -> int:
    st = _load_state()
    if st.get("date") != _today():
        return 0
    try:
        return int(st.get("cycles", 0))
    except Exception:
        return 0


# --- run -------------------------------------------------------------------
def run(hwnd, *, dry_run=False, log=print) -> dict:
    """Chạy 1 vòng Tiệm Thuốc: xác định đích bằng OCR → hái đủ 5 → trả ở ĐHT.

    dry_run=True: chỉ mở cửa sổ, OCR đích + tiến độ rồi đóng, không tele/hái/trả.
    """
    res = {
        "state": "unknown",
        "started": False,
        "window_open": False,
        "map_name": "",
        "progress": None,
        "harvests": 0,
        "turned_in": False,
        "cycles_today": cycles_today(),
        "summary": "",
    }

    screen = _grab(hwnd)
    opened_here = quest_window_open(screen)
    if not opened_here:
        screen = open_wide_quest(hwnd, log)
        if screen is None:
            # kiểm tra tracker trước khi kết luận no_quest
            active, n = tracker_state(_grab(hwnd))
            if active:
                res["state"] = "tracker_only"
                res["progress"] = n
                res["summary"] = (
                    "Có mục tiêu Hóa Kinh Cúc trên tracker nhưng không mở được cửa sổ nhiệm vụ để đọc đích."
                )
            else:
                res["state"] = "no_quest"
                res["summary"] = _SUMMARY_NONE
            return res
        res["window_open"] = True

    map_name, progress, dest_txt, req_txt = read_wide_quest(screen)
    log(f"tiem thuoc: dòng đích='{dest_txt}' → map={map_name}; yêu cầu='{req_txt}' → {progress}/5")
    res["map_name"] = map_name or ""
    res["progress"] = progress

    if progress is None and not _QUEST_RE.search(req_txt or ""):
        if not opened_here:
            _close_dialog_or_window(hwnd, log)
        res["state"] = "no_quest"
        res["summary"] = _SUMMARY_NONE
        return res

    if map_name is None:
        map_name = "Kỵ Bình Nguyên"   # OCR mơ hồ → fallback map đầu tiên (đã chốt s442)

    if progress is not None and progress >= 5:
        res["state"] = "ready_turn_in"
        res["map_name"] = map_name
        if dry_run:
            _close_dialog_or_window(hwnd, log)
            res["summary"] = (
                f"Nhiệm vụ Tiệm Thuốc: đã có đủ 5/5 Hóa Kinh Cúc (đích {map_name}) — sẵn sàng trả ở Đông Huyền Thành."
            )
            return res
        # đóng cửa sổ trước khi tele về ĐHT
        _close_dialog_or_window(hwnd, log)
        ensure_near_doctor(hwnd, log)
        ok = _turn_in(hwnd, log)
        res["turned_in"] = ok
        if ok:
            c = cycles_today() + 1
            _save_state(date=_today(), cycles=c, last_run_at=int(time.time()))
            res["cycles_today"] = c
            res["state"] = "done"
            res["summary"] = (
                f"Đã trả nhiệm vụ Tiệm Thuốc (Hóa Kinh Cúc 5/5, đích {map_name}) tại Bác Sĩ Vương. "
                f"Vòng {c}/{CYCLES_PER_DAY} hôm nay."
            )
        else:
            res["state"] = "turn_in_failed"
            res["summary"] = "Đã hái đủ 5/5 nhưng chưa bấm trả được (Xong) ở Tiệm Thuốc Bác Sĩ Vương."
        return res

    if dry_run:
        _close_dialog_or_window(hwnd, log)
        res["state"] = "ready_harvest"
        res["summary"] = (
            f"Nhiệm vụ Tiệm Thuốc: đích {map_name}, tiến độ {progress if progress is not None else '?'}/5 — sẵn sàng tele và hái."
        )
        return res

    # đóng cửa sổ trước khi tele đi hái
    _close_dialog_or_window(hwnd, log)
    progress = progress if progress is not None else 0
    done, clicks = _harvest_loop(hwnd, map_name, progress, log)
    res["progress"] = done
    res["harvests"] = clicks

    if done < 5:
        res["state"] = "harvest_incomplete"
        res["summary"] = (
            f"Chưa hái đủ Hóa Kinh Cúc ({done}/5) tại {map_name} — bỏ dở để không bấm mù."
        )
        return res

    ensure_near_doctor(hwnd, log)
    ok = _turn_in(hwnd, log)
    res["turned_in"] = ok
    if not ok:
        res["state"] = "turn_in_failed"
        res["summary"] = "Hái đủ 5/5 nhưng chưa bấm trả được (Xong) ở Tiệm Thuốc Bác Sĩ Vương."
        return res

    c = cycles_today() + 1
    _save_state(date=_today(), cycles=c, last_run_at=int(time.time()))
    res["cycles_today"] = c
    res["state"] = "done"
    res["summary"] = (
        f"Đã hái 5 Hóa Kinh Cúc tại {map_name} và trả nhiệm vụ Tiệm Thuốc tại Bác Sĩ Vương "
        f"(vòng {c}/{CYCLES_PER_DAY} hôm nay)."
    )
    return res
