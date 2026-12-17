"""Auto "Tự động hoàn thành phụ bản" (HTPB) — mở panel, xử lý từng card.

Nguyên tắc:
  * Chỉ PostMessage (không hijack chuột), mọi toạ độ đều là frame native 1050x686.
  * Không hardcode trạng thái card: mỗi card được nhận diện bằng số nút teal
    (1 nút = idle/claim, 2 nút = đang chạy) nên panel re-render vẫn đúng.
  * Card bị khoá theo hạng VIP: "PB Thám Hiểm" (trang 2, card 2) chỉ mở cho
    VIP Lam trở lên. Nếu acc không phải VIP Lam thì BỎ QUA và báo rõ lý do
    thay vì bấm dialog "Có" vô ích (server nuốt click im lặng).
"""
from __future__ import annotations

import time

import cv2
import numpy as np
import win32con
import win32gui

import imgProcess

# --- geometry (native frame 1050x686) -------------------------------------
PANEL_TL = (110, 60)
PANEL_BR = (825, 335)
PANEL_BODY = (150, 140, 780, 300)   # phần thân panel luôn phủ nền xanh đậm
PANEL_CLOSE = (797, 79)
PAGE_PREV = (410, 325)
PAGE_NEXT = (503, 325)
TITLE_BOX = (300, 62, 660, 92)      # dòng "Tự động hoàn thành phụ bản"
HUD_ICON_BOX = (630, 60, 800, 125)  # khu icon HTPB động trên HUD
VIP_BADGE_BOX = (200, 46, 246, 68)  # badge "VIP" cạnh tên nhân vật

COLS = [(110, 345), (340, 595), (595, 830)]
ROWS = [(95, 215), (205, 325)]

# Slot cố định của từng card. Card đã claim xong BIẾN MẤT và để lại lỗ trống
# (client không dồn lại), nên quét theo slot là an toàn nhất.
SLOTS = {
    1: [((1, 0, 0), (230, 187)), ((1, 0, 1), (457, 187)), ((1, 0, 2), (683, 187)),
        ((1, 1, 0), (231, 290)), ((1, 1, 1), (457, 290)), ((1, 1, 2), (683, 290))],
    2: [((2, 0, 0), (230, 187)), ((2, 0, 1), (456, 187))],
}
SLOT_TOL = (46, 20)

DIALOG_BOX = (425, 340, 645, 400)   # vùng 2 nút Có / Không của dialog bạc
DIALOG_CANCEL = (561, 366)          # fallback nếu detect hụt
DIALOG_YES = (488, 366)

# Tên card theo (trang, hàng, cột) — chỉ dùng cho log/kiểm tra điều kiện.
CARD_NAMES = {
    (1, 0, 0): "Mê Huyễn Động",
    (1, 0, 1): "Kho Báu Đại Mạc",
    (1, 0, 2): "Lục Tiên Cảnh",
    (1, 1, 0): "Liệt Điểm Thâm Uyên",
    (1, 1, 1): "Trở Về Lang Huyết",
    (1, 1, 2): "Quỷ Hút Máu",
    (2, 0, 0): "Thế Giới Số Đỏ",
    (2, 0, 1): "PB Thám Hiểm",
}
VIP_LAM_REQUIRED = {(2, 0, 1)}  # card yêu cầu VIP Lam

# Lý do bị server từ chối đã xác minh bằng log chat "Hệ thống".
KNOWN_NEEDS = {
    (1, 0, 0): "thiếu vật phẩm Hoa Mê Ảo",
    (2, 0, 0): "thiếu vật phẩm Hoa Mê Ảo",
}
VIP_LAM_NAME = "PB Thám Hiểm"


def _post(hwnd, msg, wparam, lparam):
    win32gui.PostMessage(hwnd, msg, wparam, lparam)


def _lp(x, y):
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def click(hwnd, pt, hold=0.08, after=0.45, settle=0.12):
    lpv = _lp(pt[0], pt[1])
    _post(hwnd, win32con.WM_MOUSEMOVE, 0, lpv)
    time.sleep(settle)
    _post(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lpv)
    time.sleep(hold)
    _post(hwnd, win32con.WM_LBUTTONUP, 0, lpv)
    if after:
        time.sleep(after)


def move(hwnd, pt, wait=0.25):
    _post(hwnd, win32con.WM_MOUSEMOVE, 0, _lp(pt[0], pt[1]))
    if wait:
        time.sleep(wait)


def grab(hwnd):
    return imgProcess.captureWindow(hwnd)


# --- detection helpers ----------------------------------------------------
def _teal(screen, x0, y0, x1, y1, min_area=300):
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return []
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    mask = ((G > 150) & (B > 120) & (R < 120)).astype(np.uint8)
    n, _lab, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for j in range(1, n):
        if stats[j][4] >= min_area:
            out.append((int(cents[j][0]) + x0, int(cents[j][1]) + y0,
                        int(stats[j][2]), int(stats[j][3]), int(stats[j][4])))
    return out


def panel_open(screen) -> bool:
    """Panel mở ⇒ thân panel là nền xanh đậm phủ kín, không phải cảnh game sáng."""
    x0, y0, x1, y1 = PANEL_BODY
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return False
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    dark = ((B > 70) & (B > R + 25) & (G >= R) & (R < 95))
    mean = float(roi.mean())
    return int(dark.sum()) >= 40000 and mean < 140


def hud_icon_candidates(screen):
    """Trả danh sách điểm nghi là icon HTPB trên HUD, ưu tiên điểm dò được.

    Icon HTPB di động theo số icon đang bật nên luôn dò lại: tìm blob NHÃN chữ
    vàng 2 dòng "HOÀN THÀNH / PHỤ BẢN" (rộng ~70px, nằm dải y≈86..108) rồi lấy
    tâm icon phía trên nhãn. Kèm các điểm đã từng đúng làm dự phòng.
    """
    pts = []
    x0, y0, x1, y1 = HUD_ICON_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size:
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        gold = ((R > 150) & (G > 100) & (B < 115)).astype(np.uint8)
        gold = cv2.dilate(gold, np.ones((3, 9), np.uint8), 1)
        n, _l, st, ct = cv2.connectedComponentsWithStats(gold, 8)
        cand = []
        for j in range(1, n):
            w, h, area = int(st[j][2]), int(st[j][3]), int(st[j][4])
            if area >= 350 and 55 <= w <= 100:  # nhãn 2 dòng rộng như HTPB
                cand.append((area, int(ct[j][0]) + x0, int(ct[j][1]) + y0))
        cand.sort(reverse=True)
        for _a, cx, cy in cand[:3]:
            pts.append((cx, cy - 20))
    pts.extend([(714, 72), (722, 82), (672, 78), (670, 82)])
    seen, uniq = set(), []
    for p in pts:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq


def dialog_buttons(screen):
    x0, y0, x1, y1 = DIALOG_BOX
    bs = [b for b in _teal(screen, x0, y0, x1, y1, 250) if 40 < b[2] < 130 and 10 < b[3] < 32]
    bs.sort(key=lambda b: b[0])
    return bs


def card_buttons(screen, row):
    """Trả [(col, cx, cy, n_buttons)] — cx/cy là TÂM nút chính (nút hàng dưới).

    Loại dropdown độ khó (nằm ở y0+34) bằng ngưỡng y > y0+70; nút thật nằm ở
    y0+92 (hàng 1) / y0+92 (hàng 2) và cao 19px.
    """
    y0, y1 = ROWS[row]
    out = []
    for ci, (x0, x1) in enumerate(COLS):
        bs = [b for b in _teal(screen, x0, y0, x1, y1, 400)
              if 45 < b[2] < 90 and 15 < b[3] < 30 and b[1] > y0 + 70]
        if not bs:
            continue
        main = max(bs, key=lambda b: b[1])
        n_btn = len([b for b in bs if abs(b[1] - main[1]) < 20])
        out.append((ci, main[0], main[1], n_btn))
    return out


def vip_tier(screen) -> str:
    """'lam' = badge xanh lam (VIP Lam), 'thuong' = badge cam, 'unknown'."""
    x0, y0, x1, y1 = VIP_BADGE_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return "unknown"
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    plate = ((B > 110) | (R > 150)) & ((np.maximum(np.maximum(R, G), B)
                                        - np.minimum(np.minimum(R, G), B)) > 55)
    if plate.sum() < 80:
        return "unknown"
    blue = int(((B > 120) & (B > R + 50))[plate].sum())
    warm = int(((R > 150) & (R > B + 40))[plate].sum())
    if blue > warm * 1.5:
        return "lam"
    if warm > blue:
        return "thuong"
    return "unknown"


def detect_page(screen) -> int:
    """Trang 1 có 6 card, trang 2 chỉ có 2 card → phân biệt bằng số card."""
    n = len(card_buttons(screen, 0)) + len(card_buttons(screen, 1))
    return 2 if n <= 2 else 1


# --- flow ------------------------------------------------------------------
def close_panel(hwnd, log=print):
    click(hwnd, PANEL_CLOSE, after=0.5)
    if panel_open(grab(hwnd)):
        click(hwnd, PANEL_CLOSE, after=0.5)
    return not panel_open(grab(hwnd))


def open_panel(hwnd, log=print) -> bool:
    s = grab(hwnd)
    if panel_open(s):
        return True
    bs = dialog_buttons(s)
    if bs:
        no = bs[-1]
        click(hwnd, (no[0], no[1]), after=0.4)
    for pt in hud_icon_candidates(grab(hwnd)):
        click(hwnd, pt, after=0.9)
        if panel_open(grab(hwnd)):
            log(f"htpb: panel mở (icon {pt})")
            return True
        # icon khác vừa mở → đóng bằng X của dialog đó nếu có, rồi thử điểm kế
        s2 = grab(hwnd)
        if not panel_open(s2):
            click(hwnd, (1028, 28), after=0.35)
            click(hwnd, (797, 79), after=0.35)
    log("htpb: KHÔNG mở được panel")
    return False


def goto_page(hwnd, page: int, log=print) -> bool:
    for _ in range(3):
        if detect_page(grab(hwnd)) == page:
            return True
        click(hwnd, PAGE_NEXT if page == 2 else PAGE_PREV, after=0.6)
    return detect_page(grab(hwnd)) == page


def _confirm_dialog(hwnd, log=print) -> bool:
    """Click 'Có' trên dialog xác nhận bạc. True nếu có dialog và đã bấm."""
    bs = dialog_buttons(grab(hwnd))
    if not bs:
        return False
    yes = bs[0]
    click(hwnd, (yes[0], yes[1]), after=0.7)
    if dialog_buttons(grab(hwnd)):  # vẫn còn dialog → thử fallback
        click(hwnd, DIALOG_YES, after=0.7)
        if dialog_buttons(grab(hwnd)):
            click(hwnd, DIALOG_CANCEL, after=0.5)
    return True


def start_card(hwnd, pt, log=print) -> str:
    """Bấm nút teal của 1 card. Trả 'started' | 'claimed' | 'blocked'."""
    click(hwnd, pt, after=0.6)
    if _confirm_dialog(hwnd, log):
        time.sleep(1.4)
        return "started" if _card_running(grab(hwnd), pt) else "blocked"
    time.sleep(0.6)
    return "claimed" if not _card_running(grab(hwnd), pt) else "started"


def _card_running(screen, pt) -> bool:
    """Card đang chạy hiển thị 2 nút teal (Dừng + Hoàn th…)."""
    hit = button_at(screen, pt)
    return hit is not None and hit[2] >= 2


def button_at(screen, pt):
    """Tìm nút teal của card tại đúng slot `pt`. Trả (cx, cy, n_buttons) hoặc None."""
    x, y = pt
    bs = _teal(screen, x - SLOT_TOL[0], y - 40, x + SLOT_TOL[0], y + SLOT_TOL[1], 400)
    bs = [b for b in bs if 45 < b[2] < 90 and 15 < b[3] < 30]
    if not bs:
        return None
    main = min(bs, key=lambda b: abs(b[1] - y) + abs(b[0] - x) / 2)
    n_btn = len([b for b in bs if abs(b[1] - main[1]) < 20])
    return (main[0], main[1], n_btn)


def scan_slots(hwnd, page):
    """Trả [(key, name, (cx, cy), n_buttons_or_0)] cho các card đang có mặt."""
    s = grab(hwnd)
    out = []
    for key, pt in SLOTS[page]:
        hit = button_at(s, pt)
        name = CARD_NAMES.get(key, f"card {key[0]}-{key[1] + 1}-{key[2] + 1}")
        if hit is None:
            out.append((key, name, pt, 0))
        else:
            out.append((key, name, (hit[0], hit[1]), hit[2]))
    return out


def run(hwnd, *, dry_run=False, log=print) -> dict:
    """Chạy toàn bộ HTPB: nhận thưởng card đã xong + bắt đầu card còn lượt.

    dry_run=True: chỉ quét và báo sẽ làm gì, KHÔNG click vào card nào.
    Trả dict: {'vip': tier, 'ran': [...], 'skipped': [...], 'summary': str}
    """
    res = {"vip": "unknown", "ran": [], "skipped": [], "summary": "", "dry_run": dry_run}
    s = grab(hwnd)
    res["vip"] = vip_tier(s)
    opened_here = False
    if not panel_open(s):
        if dry_run:
            res["summary"] = "Cửa sổ Tự động hoàn thành phụ bản đang đóng (chưa mở)."
            return res
        opened_here = True
    if not open_panel(hwnd, log):
        res["summary"] = "Không mở được cửa sổ Tự động hoàn thành phụ bản."
        return res

    for page in (1, 2):
        if not goto_page(hwnd, page, log):
            res["skipped"].append({"page": page, "card": "?", "reason": "không chuyển được trang"})
            continue
        for key, name, pt, nbtn in scan_slots(hwnd, page):
            if nbtn == 0:
                continue  # card không còn (đã claim xong) hoặc đang chuyển động
            if nbtn >= 2:
                res["skipped"].append({"page": page, "card": name, "reason": "đang chạy"})
                continue
            if key in VIP_LAM_REQUIRED and res["vip"] == "thuong":
                # Badge chắc chắn là VIP thường (cam) → card khoá VIP Lam.
                # Báo rõ và bỏ qua, không bấm dialog vô ích.
                res["skipped"].append({
                    "page": page, "card": name,
                    "reason": "tài khoản không có VIP Lam — bỏ qua"})
                log(f"htpb: SKIP {name} — tài khoản không có VIP Lam")
                continue
            if dry_run:
                res["skipped"].append({"page": page, "card": name, "reason": "chỉ quét (dry-run)"})
                continue
            status = start_card(hwnd, pt, log)
            if status == "blocked":
                reason = KNOWN_NEEDS.get(key, "server từ chối (thiếu vật phẩm hoặc hạng VIP)")
                res["skipped"].append({"page": page, "card": name, "reason": reason})
                log(f"htpb: SKIP {name} — {reason}")
                bs = dialog_buttons(grab(hwnd))
                if bs:
                    click(hwnd, (bs[-1][0], bs[-1][1]), after=0.4)
            else:
                res["ran"].append({"page": page, "card": name, "status": status})
                log(f"htpb: {name} → {status}")

    res["vip"] = vip_tier(grab(hwnd))
    parts = []
    if res["ran"]:
        parts.append("Đã xử lý: " + ", ".join(f"{r['card']} ({r['status']})" for r in res["ran"]))
    if res["skipped"]:
        parts.append("Bỏ qua: " + "; ".join(f"{r['card']} — {r['reason']}" for r in res["skipped"]))
    res["summary"] = ". ".join(parts) if parts else "Không có card nào cần xử lý."
    return res
