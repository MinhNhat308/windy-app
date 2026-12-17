"""Auto rút thưởng thời trang (Tủ Đồ).

Luồng đã verify live trên client này (frame native 1050x686):

    phím C  →  panel "Nhân vật"
    click "Tủ đồ" (195, 337)  →  panel "Tủ Đồ"
    click "Rút thưởng" (176, 266)  →  popup "Chúc mừng bạn nhận được …"
    click "Xác nhận" (524, 371)  →  đóng popup

Lượt rút miễn phí 1 lần/ngày (ô "Số lần: 1" giảm về 0 sau khi rút). Khi hết
lượt miễn phí, bot DỪNG và không tiêu vàng — chỉ rút khi ô "Số lần" còn ≥ 1.

Chỉ PostMessage: không di chuyển chuột thật, không cướp focus.
"""
from __future__ import annotations

import time

import cv2
import numpy as np

import imgProcess
import postinput

# --- geometry (native 1050x686) -------------------------------------------
CHAR_TITLE_BOX = (150, 95, 265, 125)     # tiêu đề "Nhân vật"
CHAR_TABS_BOX = (95, 133, 330, 155)      # hàng tab Trang bị / Thú / …
TD_TITLE_BOX = (320, 45, 440, 75)        # tiêu đề "Tủ Đồ"
TD_TABS_BOX = (125, 82, 340, 102)        # hàng tab Tổng hợp / Rút Bộ

BTN_TU_DO = (195, 337)                   # nút "Tủ đồ" trong panel Nhân vật
BTN_PULL = (176, 266)                    # nút "Rút thưởng" (ô MIỄN PHÍ)
BTN_OK = (117, 462)                      # "OK" đóng panel Nhân vật
POPUP_CONFIRM = (524, 371)               # "Xác nhận" trong popup kết quả
CANVAS_FOCUS = (600, 420)                # click vùng trống để canvas nhận phím

POPUP_TITLE_BOX = (425, 305, 600, 330)   # dòng "Chúc mừng bạn nhận được"
POPUP_CONFIRM_BOX = (495, 358, 556, 388)  # nút "Xác nhận" của popup kết quả
FREE_COUNT_BOX = (191, 231, 218, 250)    # chỉ ô CHỮ SỐ của "Số lần: N"
PULL_BTN_BOX = (140, 252, 215, 285)      # nút "Rút thưởng"

# Dialog "Xác nhận tiêu hao <vàng/điểm>" — chỉ xuất hiện khi KHÔNG còn lượt free.
SPEND_DLG_TITLE_BOX = (388, 327, 684, 350)
SPEND_DLG_YES = (487, 373)
SPEND_DLG_NO = (561, 373)

# Banner đỏ "Số lần rút miễn phí hôm nay đã hết" trong panel Tủ Đồ.
OUT_OF_FREE_BOX = (410, 105, 640, 135)
OUT_OF_FREE_RED_MIN = 300

MAX_PULLS = 1                            # chỉ rút lượt miễn phí trong 1 lần chạy


def _grab(hwnd):
    return imgProcess.captureWindow(hwnd)


def _count(mask) -> int:
    return int(mask.sum())


def _channels(roi):
    return roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)


def _gold(screen, box) -> int:
    x0, y0, x1, y1 = box
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return 0
    B, G, R = _channels(roi)
    return _count((R > 180) & (G > 130) & (B < 120))


def _white(screen, box) -> int:
    x0, y0, x1, y1 = box
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return 0
    return _count(roi.min(axis=2) > 200)


def _teal(screen, box) -> int:
    x0, y0, x1, y1 = box
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return 0
    B, G, R = _channels(roi)
    return _count((G > 120) & (B > 100) & (R < 140))


def char_panel_open(screen) -> bool:
    """Panel Nhân vật mở ⇒ hàng tab (Trang bị / Thú / …) hiện chữ vàng."""
    return _gold(screen, CHAR_TABS_BOX) >= 300


def tudo_open(screen) -> bool:
    """Panel Tủ Đồ mở ⇒ hàng tab Tổng hợp/Rút Bộ hiện chữ vàng rõ."""
    return _gold(screen, TD_TABS_BOX) >= 400 and _teal(screen, PULL_BTN_BOX) >= 600


def popup_open(screen) -> bool:
    """Popup kết quả ⇒ có chữ 'Chúc mừng…' VÀ nút Xác nhận teal bên dưới.

    Chỉ riêng chữ trắng thì cảnh tuyết/nước cũng khớp, nên bắt buộc phải có
    nút Xác nhận teal ngay dưới dòng chữ.
    """
    return (_white(screen, POPUP_TITLE_BOX) >= 300
            and _teal(screen, POPUP_CONFIRM_BOX) >= 400)


def spend_dialog_open(screen) -> bool:
    """Dialog 'Xác nhận tiêu hao <vàng/điểm>' ⇒ sắp tiêu tài nguyên."""
    return _white(screen, SPEND_DLG_TITLE_BOX) >= 250


def out_of_free(screen) -> bool:
    """Banner đỏ 'Số lần rút miễn phí hôm nay đã hết'."""
    x0, y0, x1, y1 = OUT_OF_FREE_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return False
    B, G, R = _channels(roi)
    red = (R > 150) & (R > G + 60) & (R > B + 60)
    return _count(red) >= OUT_OF_FREE_RED_MIN


def free_left(screen) -> int | None:
    """Đọc ô 'Số lần: N' nếu đọc được, ngược lại None.

    Chữ số trong client quá nhỏ để đếm glyph tin cậy, nên kết quả này chỉ dùng
    cho log; quyết định rút hay không dựa vào phản hồi server (popup / banner).
    """
    x0, y0, x1, y1 = FREE_COUNT_BOX
    roi = screen[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    binary = (roi.min(axis=2) > 190).astype(np.uint8)
    if binary.sum() < 8:
        return 0
    return None


# --- flow ------------------------------------------------------------------
def open_char_panel(hwnd, log=print) -> bool:
    s = _grab(hwnd)
    if char_panel_open(s):
        return True
    for _ in range(3):
        postinput.press(hwnd, "ESC")
        time.sleep(0.45)
        # Canvas phải có focus thì phím C mới tới client (không cướp focus OS).
        postinput.click(hwnd, CANVAS_FOCUS, hold=0.04, after=0.25)
        postinput.press(hwnd, "C")
        time.sleep(1.2)
        if char_panel_open(_grab(hwnd)):
            log("tuido: mở panel Nhân vật (C)")
            return True
    return False


def open_tudo(hwnd, log=print) -> bool:
    s = _grab(hwnd)
    if tudo_open(s):
        return True
    postinput.click(hwnd, BTN_TU_DO, hold=0.06, after=1.2)
    s = _grab(hwnd)
    if tudo_open(s):
        log("tuido: mở panel Tủ Đồ")
        return True
    # nút có thể bị panel khác che → đóng bớt rồi thử lại
    postinput.press(hwnd, "ESC")
    time.sleep(0.4)
    postinput.click(hwnd, BTN_TU_DO, hold=0.06, after=1.2)
    return tudo_open(_grab(hwnd))


def confirm_popup(hwnd, log=print) -> bool:
    """Bấm 'Xác nhận' trong popup kết quả. True nếu có popup và đã đóng."""
    s = _grab(hwnd)
    if not popup_open(s):
        return False
    for _ in range(3):
        postinput.click(hwnd, POPUP_CONFIRM, hold=0.06, after=0.9)
        if not popup_open(_grab(hwnd)):
            return True
    return False


def run(hwnd, *, dry_run=False, log=print) -> dict:
    """Mở Nhân vật → Tủ đồ → Rút thưởng (chỉ lượt miễn phí) → Xác nhận.

    Không bao giờ tiêu vàng/điểm: nếu client bật dialog "Xác nhận tiêu hao"
    thì bot bấm "Không" và dừng.
    """
    res = {"pulled": 0, "free_left": None, "spent": False, "skipped": [], "summary": ""}

    if not open_char_panel(hwnd, log):
        res["summary"] = "Không mở được panel Nhân vật (phím C)."
        return res
    if not open_tudo(hwnd, log):
        res["summary"] = "Không mở được Tủ Đồ (nút Tủ đồ)."
        return res

    if dry_run:
        res["skipped"].append({"card": "Rút thưởng", "reason": "chỉ quét (dry-run)"})
        res["summary"] = "Dry-run: đã mở tới Tủ Đồ, không bấm rút."
        return res

    # dọn popup cũ còn treo trước khi bấm
    confirm_popup(hwnd, log)

    for i in range(MAX_PULLS):
        postinput.click(hwnd, BTN_PULL, hold=0.08, after=1.1)
        s = _grab(hwnd)

        if spend_dialog_open(s):
            # Client hỏi có tiêu vàng/điểm không → luôn từ chối.
            postinput.click(hwnd, SPEND_DLG_NO, hold=0.06, after=0.7)
            res["skipped"].append({
                "card": "Rút thưởng",
                "reason": "hết lượt miễn phí — đã bấm Không để không tiêu vàng"})
            log("tuido: dialog tiêu hao → bấm Không, dừng")
            break

        if out_of_free(s):
            res["skipped"].append({
                "card": "Rút thưởng",
                "reason": "hết lượt rút miễn phí hôm nay"})
            log("tuido: banner 'Số lần rút miễn phí hôm nay đã hết' → dừng")
            break

        if not popup_open(s):
            res["skipped"].append({"card": "Rút thưởng", "reason": "không thấy popup kết quả"})
            log("tuido: không thấy popup kết quả — dừng")
            break

        res["pulled"] += 1
        log(f"tuido: rút lần {res['pulled']} thành công (miễn phí)")
        confirm_popup(hwnd, log)
        time.sleep(0.5)
        if popup_open(_grab(hwnd)):
            break

    postinput.click(hwnd, BTN_OK, hold=0.05, after=0.35)
    postinput.press(hwnd, "ESC")
    time.sleep(0.4)

    if res["pulled"]:
        res["summary"] = f"Đã rút thưởng thời trang {res['pulled']} lần (miễn phí, không tốn vàng)."
    else:
        res["summary"] = "Không rút được lượt nào."
        for sk in res["skipped"]:
            res["summary"] += f" {sk['card']}: {sk['reason']}."
    return res
