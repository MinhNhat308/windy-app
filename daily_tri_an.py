"""Run and verify Trị An rounds from the Đông Huyền guard."""
from collections import defaultdict
from functools import lru_cache
import logging
from pathlib import Path
import re
import time
import unicodedata

import cv2
import imgProcess
import pytesseract
import win32api
import win32con
import win32gui

from daily_tri_an_navigation import _hud_xy, read_order, read_position
from tele_npc_fast import _fly_ui_points, _map_id_by_name, ensure_grounded, tele_map_point

NPC = "Trưởng Cận Vệ Đông Huyền"
MAP = "Đông Huyền Thành"
RECEIVE = "Nhận nhiệm vụ"
RECEIVE_SHORT = "Nhận N.Vụ"
VIEW = "Xem nhiệm vụ và phần thưởng đổi"
ROUND = "Nhiệm Vụ Trị An [Vòng]"
ACTIVE_ROUNDS = ("Truy Bắt Phi Tặc", "Phản Quân Hải Tặc")
QUEST_ENEMIES = ("Phi Tặc", "Phản Quân Bại Tướng", "Phản Quân Đại Tướng")
TESSDATA = Path(__file__).resolve().parent / "Tesseract-OCR" / "tessdata"
DAILY_IMAGES = Path(__file__).resolve().parent / "img" / "daily"
LOG = logging.getLogger(__name__)


@lru_cache(maxsize=12)
def _daily_template(name):
    image = cv2.imread(str(DAILY_IMAGES / name))
    if image is None:
        raise RuntimeError(f"Thiếu ảnh nhận diện Trị An: {name}.")
    return image


def _template_point(frame, name, box, threshold):
    if frame is None:
        return None
    template = _daily_template(name)
    th, tw = template.shape[:2]
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = box
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < tw or y1 - y0 < th:
        return None
    scores = cv2.matchTemplate(frame[y0:y1, x0:x1], template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score >= threshold:
        return x0 + x + tw // 2, y0 + y + th // 2
    return None


def _bag_title_point(frame):
    if frame is None:
        return None
    h, w = frame.shape[:2]
    return _template_point(frame, "tuido.png",
                           (round(w * .17), round(h * .08), round(w * .84), round(h * .24)), .95)


def _quest_tab_active(frame, title):
    if frame is None:
        return False
    x, y = title
    box = (x + 48, y + 17, x + 93, y + 48)
    return any(_template_point(frame, name, box, .94) for name in
               ("tri_an_quest_tab.png", "tri_an_quest_tab_gold.png"))


def _pirate_order_point(frame):
    """Locate the unique paper icon in the visible N.Vụ inventory grid."""
    title = _bag_title_point(frame)
    if title is None:
        return None
    if not _quest_tab_active(frame, title):
        return None
    x, y = title
    x0, y0 = max(0, x - 117), y + 42
    grid = frame[y0:y + 234, x0:x + 119]
    template = _daily_template("tri_an_pirate_order.png")
    th, tw = template.shape[:2]
    if grid.shape[0] < th or grid.shape[1] < tw:
        return None
    scores = cv2.matchTemplate(grid, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (px, py) = cv2.minMaxLoc(scores)
    if score < .94:
        return None
    scores[max(0, py-th//2):py+th//2+1, max(0, px-tw//2):px+tw//2+1] = -1
    if score - scores.max() < .02:
        return None
    return x0 + px + tw//2, y0 + py + th//2


def _key(text):
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(c for c in text if c.isascii() and c.isalnum())


def _label_points(data, labels):
    """Return unique locations for complete OCR lines, not partial labels."""
    lines = defaultdict(list)
    for i, text in enumerate(data["text"]):
        if text.strip():
            line = tuple(data[field][i] for field in ("block_num", "par_num", "line_num"))
            lines[line].append(i)
    found = defaultdict(list)
    wanted = {_key(label): label for label in labels}
    for words in lines.values():
        label = wanted.get(_key(" ".join(data["text"][i] for i in words)))
        if not label and len(words) > 1 and data["text"][words[0]].strip() in {"?", "!", "2", "-", "†"}:
            # The game prefixes quest options with a ! or ? icon; OCR may read ? as 2.
            words = words[1:]
            label = wanted.get(_key(" ".join(data["text"][i] for i in words)))
        if not label or sum(float(data["conf"][i]) for i in words) / len(words) < 45:
            continue
        left = min(data["left"][i] for i in words)
        top = min(data["top"][i] for i in words)
        right = max(data["left"][i] + data["width"][i] for i in words)
        bottom = max(data["top"][i] + data["height"][i] for i in words)
        found[label].append(((left + right) // 2, (top + bottom) // 2))
    return {label: points[0] for label, points in found.items() if len(points) == 1}


def _wait_label(hwnd, labels, *, timeout=4, world=False):
    deadline = time.monotonic() + timeout
    attempt = 0
    previous = None
    while time.monotonic() < deadline:
        if not win32gui.IsWindow(hwnd):
            raise RuntimeError("Cửa sổ game đã đóng.")
        screen = imgProcess.captureWindow(hwnd)
        if screen is not None:
            h, w = screen.shape[:2]
            if NPC not in labels and not world:
                # Only the option list inside the left-side NPC dialogue.
                x0, x1 = round(w * 220 / 1050), round(w * 456 / 1050)
                y0, y1 = round(h * 318 / 686), round(h * 444 / 686)
            else:
                # The guard is drawn in the world, not in the dialogue panel.
                x0, x1, y0, y1 = round(w * .20), round(w * .80), round(h * .12), round(h * .70)
            roi = screen[y0:y1, x0:x1]
            if attempt >= 2 and previous is not None and previous.shape == roi.shape and cv2.norm(previous, roi, cv2.NORM_INF) == 0:
                time.sleep(.08)
                continue
            previous = roi.copy()
            # The highlighted quest row has dark text, while other options
            # are light. Try an inverted intensity pass for the mixed list.
            gray = (255 - roi.max(axis=2) if attempt % 2 and NPC not in labels else
                    cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY))
            scale = 3 if attempt % 2 and NPC not in labels else 2
            enlarged = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            psm = 11 if attempt % 2 == 0 else 6
            try:
                data = pytesseract.image_to_data(
                    enlarged, lang="vie", config=f"--psm {psm}",
                    output_type=pytesseract.Output.DICT, timeout=max(.01, min(1.25, deadline - time.monotonic())),
                )
            except pytesseract.TesseractError as exc:
                raise RuntimeError(f"Không chạy được OCR tiếng Việt: {exc}") from exc
            except RuntimeError:
                # Pytesseract raises RuntimeError when an OCR attempt times out.
                attempt += 1
                continue
            points = _label_points(data, labels)
            for label in labels:
                if label in points:
                    x, y = points[label]
                    return label, (x0 + x // scale, y0 + y // scale)
            attempt += 1
        time.sleep(min(.08, max(0, deadline - time.monotonic())))
    raise RuntimeError(f"Không nhận diện được: {' / '.join(labels)}.")


def _left_click(hwnd, point):
    # Post directly to the game; do not move the system cursor or change focus.
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("Cửa sổ game đã đóng.")
    x, y = point
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    if not (left <= x < right and top <= y < bottom):
        raise RuntimeError("Điểm bấm nằm ngoài cửa sổ game.")
    position = win32api.MAKELONG(x, y)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, position)
    time.sleep(0.03)
    win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, position)


def _read_round_detail(hwnd, *, timeout=2):
    """Require the Trị An detail header and the round counter on the same frame."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frame = imgProcess.captureWindow(hwnd)
        if frame is None:
            time.sleep(.08)
            continue
        h, w = frame.shape[:2]
        roi = frame[round(140*h/686):round(285*h/686), round(445*w/1050):round(663*w/1050)]
        # Brighten the red round counter without discarding the white labels.
        gray = roi.max(axis=2)
        enlarged = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        try:
            text = pytesseract.image_to_string(255 - enlarged, lang="vie", config="--psm 6",
                                               timeout=max(.01, deadline - time.monotonic()))
        except RuntimeError:
            break
        counter = re.search(r"\b(10|[1-9])\s*/\s*10\b", text)
        lines = text.splitlines()
        keys = _key("\n".join(lines))
        if lines and ("sovong" in keys or "trian" in keys or "phanquan" in keys):
            if not counter:
                # Red digits are low contrast in the mixed-color paragraph.
                x0, x1 = round(595*w/1050), round(652*w/1050)
                y0, y1 = round(210*h/686), round(250*h/686)
                digits = frame[y0:y1, x0:x1].astype('int16')
                red = digits[:, :, 2] - digits[:, :, :2].max(axis=2)
                mask = cv2.resize((255 * (red < 22)).astype('uint8'), None, fx=7, fy=7,
                                  interpolation=cv2.INTER_CUBIC)
                try:
                    count = pytesseract.image_to_string(mask, config="--psm 11 -c tessedit_char_whitelist=0123456789/", timeout=max(.01, deadline-time.monotonic()))
                except RuntimeError:
                    continue
                counter = re.search(r"\b(10|[1-9])[ \t]*/[ \t]*10\b", count)
                if not counter:
                    row = frame[round(230*h/686):round(250*h/686),
                                round(625*w/1050):round(664*w/1050)].astype('int16')
                    red = row[:, :, 2] - row[:, :, :2].max(axis=2)
                    mask = cv2.resize((255 * (red < 16)).astype('uint8'), None, fx=5, fy=5)
                    mask = cv2.copyMakeBorder(mask, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
                    try:
                        count = pytesseract.image_to_string(
                            mask, config="--psm 7 -c tessedit_char_whitelist=0123456789/",
                            timeout=max(.01, deadline - time.monotonic()))
                    except RuntimeError:
                        continue
                    counter = re.fullmatch(r"(10|[1-9])[ \t]*/[ \t]*10", count.strip())
            if not counter:
                continue
            # A positive marker on its own line or after the objective is
            # required. A string such as "Chưa hoàn thành" is not completion.
            complete = any(_key(value) == "hoanthanh"
                           for value in re.findall(r"[({]([^(){}]+)[)}]", "\n".join(lines[1:])))
            return int(counter[1]), complete
    raise RuntimeError("Chưa xác nhận được chi tiết vòng Trị An.")


def _wait_round_detail(hwnd, *, timeout=2):
    return _read_round_detail(hwnd, timeout=timeout)[0]


def _turn_in_point(hwnd):
    frame = imgProcess.captureWindow(hwnd)
    if frame is None:
        raise RuntimeError("Không đọc được nút Xong.")
    point = _template_point(frame, "tri_an_done_button.png", (218, 399, 296, 449), .96)
    if point is not None:
        return point
    h, w = frame.shape[:2]
    x0, x1 = round(232*w/1050), round(282*w/1050)
    y0, y1 = round(411*h/686), round(435*h/686)
    up = cv2.resize(frame[y0:y1, x0:x1], None, fx=5, fy=5)
    mask = cv2.inRange(cv2.cvtColor(up, cv2.COLOR_BGR2HSV), (14, 0, 160), (45, 255, 255))
    mask = cv2.copyMakeBorder(mask, 15, 15, 15, 15, cv2.BORDER_CONSTANT, value=0)
    text = pytesseract.image_to_string(mask, lang="vie", config="--psm 7", timeout=1)
    if _key(text) != "xong":
        raise RuntimeError("Không nhận diện được nút Xong.")
    return (x0 + x1) // 2, (y0 + y1) // 2


def _hover_click(hwnd, point):
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, win32api.MAKELONG(*point))
    time.sleep(.07)
    _left_click(hwnd, point)


def _guard_point(frame):
    p = _template_point(frame, "tri_an_guard.png", (265, 165, 855, 400), .89)
    if p is None and frame is not None and frame.shape[0] >= 400 and frame.shape[1] >= 855:
        # The player's sprite can cover the start of the guard's name.
        suffix = _daily_template("tri_an_guard.png")[:, 50:]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(
            frame[165:400, 315:855], suffix, cv2.TM_CCOEFF_NORMED))
        if score >= .96:
            p = (265 + x + 71, 165 + y + 7)
    return (p[0], p[1] - 69) if p else None


def _open_round_detail(hwnd, *, fresh=False, on_receive=None):
    # Resume the detail panel if it is already open. Otherwise follow the
    # menu shown on the current frame, including the active quest aliases.
    if not fresh:
        try:
            return _read_round_detail(hwnd, timeout=.65)
        except RuntimeError:
            pass
    menu = (VIEW, ROUND, *ACTIVE_ROUNDS, RECEIVE, RECEIVE_SHORT)
    try:
        label, point = _wait_label(hwnd, menu, timeout=.45)
    except RuntimeError:
        wanted = _map_id_by_name(MAP)
        if read_position(hwnd)[0] != wanted:
            raise RuntimeError("Không ở Đông Huyền Thành để mở nhiệm vụ Trị An.")
        guard = _wait_point(hwnd, _guard_point, 1.3, "Chưa thấy tên Trưởng Cận Vệ.")
        if not _ground_world_visible(hwnd, imgProcess.captureWindow(hwnd)):
            # Arriving by teleport leaves the character in the air; the ground
            # UI only appears after landing, and the guard menu is unusable in
            # the air.
            ensure_grounded(hwnd)
            if not _ground_world_visible(hwnd, imgProcess.captureWindow(hwnd)):
                raise RuntimeError("Chưa xác nhận đang ở ngoài trận trên mặt đất để mở nhiệm vụ.")
        _hover_click(hwnd, guard)
        try:
            label, point = _wait_label(hwnd, menu, timeout=1.25)
        except RuntimeError:
            frame = imgProcess.captureWindow(hwnd)
            guard = _guard_point(frame)
            if (guard is None or read_position(hwnd)[0] != wanted
                    or not _ground_world_visible(hwnd, frame)):
                raise
            _hover_click(hwnd, (guard[0], guard[1] + 6))
            label, point = _wait_label(hwnd, menu, timeout=1.6)
    if label in (RECEIVE, RECEIVE_SHORT):
        _left_click(hwnd, point)
        if on_receive is not None:
            on_receive(time.monotonic())
        label, point = _wait_label(hwnd, (VIEW, ROUND, *ACTIVE_ROUNDS))
    if label == VIEW:
        _left_click(hwnd, point)
        _, point = _wait_label(hwnd, (ROUND, *ACTIVE_ROUNDS))
    _left_click(hwnd, point)
    return _read_round_detail(hwnd)


def _wait_point(hwnd, find, timeout, error):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        point = find(imgProcess.captureWindow(hwnd))
        if point is not None:
            return point
        time.sleep(.1)
    raise RuntimeError(error)


def _chat_system_tab(hwnd):
    """Switch the chat to the "Hệ thống" tab and scroll to the newest line.

    World/event broadcasts flood the default tab, so the order message (which
    is a system line) is only readable here. Verified coordinates on the
    1050x686 client: tab x=272, y=626; scroll-down x=428, y=604.
    """
    w, h = win32gui.GetClientRect(hwnd)[2:]
    tab = (round(272*w/1050), round(626*h/686))
    down = (round(428*w/1050), round(604*h/686))
    _hover_click(hwnd, tab)
    time.sleep(.25)
    for _ in range(3):
        _left_click(hwnd, down)
        time.sleep(.18)
    time.sleep(.2)
    return imgProcess.captureWindow(hwnd)

def _close_bag(hwnd, bag):
    """Close the bag window across both UI layouts (template, ESC, or X)."""
    frame = imgProcess.captureWindow(hwnd)
    close = _template_point(frame, "tri_an_close_bag.png", (470, 70, 680, 175), .93)
    if close:
        _hover_click(hwnd, close)
    else:
        if bag is not None:
            _hover_click(hwnd, (bag[0] + 115, bag[1] - 4))
        else:
            return False
    for _ in range(8):
        time.sleep(.12)
        if _bag_title_point(imgProcess.captureWindow(hwnd)) is None:
            return True
    # ESC is the last resort; it never moves the character.
    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, 0x1B, 1)
    time.sleep(.03)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, 0x1B, 1 | (1 << 30) | (1 << 31))
    for _ in range(8):
        time.sleep(.12)
        if _bag_title_point(imgProcess.captureWindow(hwnd)) is None:
            return True
    return False

def _use_order_item(hwnd, *, read_destination):
    frame = imgProcess.captureWindow(hwnd)
    close = _template_point(frame, "tri_an_close_detail.png", (615, 75, 709, 150), .96)
    if close:
        _hover_click(hwnd, close)
        time.sleep(.2)
        frame = imgProcess.captureWindow(hwnd)
    bag = _bag_title_point(frame)
    before = frame if read_destination else None
    if read_destination and bag is not None:
        if not _close_bag(hwnd, bag):
            raise RuntimeError("Không thể lấy mốc chat trước Mật Lệnh: chưa đóng được Túi đồ.")
        time.sleep(.25)
        before = imgProcess.captureWindow(hwnd)
        bag = None
    if read_destination and before is None:
        raise RuntimeError("Không lấy được mốc chat trước Mật Lệnh.")
    if bag is None:
        w, h = win32gui.GetClientRect(hwnd)[2:]
        _hover_click(hwnd, (round(739*w/1050), round(662*h/685)))
        bag = _wait_point(hwnd, _bag_title_point, 1.5, "Không mở được Túi đồ.")
    if not _quest_tab_active(imgProcess.captureWindow(hwnd), bag):
        _hover_click(hwnd, (bag[0] + 70, bag[1] + 32))
        win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, win32api.MAKELONG(*bag))
    item = _wait_point(hwnd, _pirate_order_point, 1.5, "Không xác nhận được Mật Lệnh trong tab N.Vụ.")
    _hover_click(hwnd, item)
    # Right-click consumes the order in this client build; a left click only
    # selects it. Verified on the 2026-12 client: the slot empties and the
    # system chat announces the destination coordinates.
    right = win32api.MAKELONG(*item)
    win32gui.PostMessage(hwnd, win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, right)
    time.sleep(.06)
    win32gui.PostMessage(hwnd, win32con.WM_RBUTTONUP, 0, right)
    time.sleep(.35)
    bag = _bag_title_point(imgProcess.captureWindow(hwnd)) or bag
    if not _close_bag(hwnd, bag):
        raise RuntimeError("Không nhận diện được nút đóng Túi đồ.")
    time.sleep(.3)
    if read_destination:
        order = read_order(_chat_system_tab(hwnd), previous=before)
        if order is None:
            raise RuntimeError("Không đọc được lệnh mới trong chat.")
        return order


def _land_at_order(hwnd, map_name, target):
    wanted = _map_id_by_name(map_name)
    last_hud = None
    started_in_target = read_position(hwnd)[0] == wanted
    for attempt in range(1, 3):
        tele = tele_map_point(hwnd, map_name, target)
        if not tele["loaded"]:
            LOG.info("Trị An — đáp %s %s lần %s: chưa xác nhận tải map (%sms)",
                     map_name, target, attempt, tele.get("ms"))
            continue
        air_map, air_xy = read_position(hwnd)
        frame = imgProcess.captureWindow(hwnd)
        air_hud = _hud_xy(frame) if frame is not None and air_map == wanted else None
        if air_map != wanted or (air_hud is not None and max(abs(a-b) for a, b in zip(air_hud, target)) > 3):
            last_hud = air_hud
            LOG.info("Trị An — %s %s lần %s: lệch trước hạ cánh (map=%s, XY=%s, HUD=%s, tele=%sms)",
                     map_name, target, attempt, air_map, air_xy, air_hud, tele.get("ms"))
            if started_in_target:
                break
            continue
        if not ensure_grounded(hwnd)["grounded"]:
            LOG.info("Trị An — đáp %s %s lần %s: chưa xác nhận hạ cánh", map_name, target, attempt)
            continue
        current, xy = read_position(hwnd)
        if current != wanted or max(abs(a-b) for a, b in zip(xy, target)) >= 1:
            LOG.info("Trị An — đáp %s %s lần %s: map=%s, XY=%s sau hạ cánh",
                     map_name, target, attempt, current, xy)
            continue
        frame = imgProcess.captureWindow(hwnd)
        hud = _hud_xy(frame) if frame is not None else None
        if hud is None:
            # An unreadable frame does not justify a movement click. Give the
            # HUD one fresh frame after landing before deciding whether to retry.
            time.sleep(.25)
            frame = imgProcess.captureWindow(hwnd)
            hud = _hud_xy(frame) if frame is not None else None
            current, xy = read_position(hwnd)
            if current != wanted:
                LOG.info("Trị An — đáp %s %s lần %s: map đã đổi sang %s", map_name, target, attempt, current)
                continue
        if hud and max(abs(a-b) for a, b in zip(hud, target)) <= 3:
            return
        if hud:
            last_hud = hud
            LOG.info("Trị An — đáp %s %s lần %s: HUD=%s, XY=%s, tele=%sms",
                     map_name, target, attempt, hud, xy, tele.get("ms"))
            # A failed leave-and-reenter from this map already exercised the
            # recovery path; repeating it burns time without new evidence.
            if started_in_target:
                break
            continue
        LOG.info("Trị An — đáp %s %s lần %s: không đọc được HUD trên hai khung hình tĩnh",
                 map_name, target, attempt)
        if started_in_target:
            break
    observed = f"HUD lần cuối: {last_hud}" if last_hud is not None else "không đọc được HUD"
    raise RuntimeError(f"Không xác nhận đáp đúng {map_name} {target} sau {attempt} lượt ({observed}); chưa gọi quái.")


def _return_to_guard(hwnd):
    wanted = _map_id_by_name(MAP)
    def confirm_guard():
        if read_position(hwnd)[0] != wanted:
            return False
        try:
            _wait_point(hwnd, _guard_point, 1.3, "Chưa thấy tên Trưởng Cận Vệ.")
            return True
        except RuntimeError:
            return False

    if confirm_guard() and ensure_grounded(hwnd)["grounded"] and confirm_guard():
        return
    for _ in range(2):
        if not tele_map_point(hwnd, MAP, (307, 65))["loaded"]:
            continue
        if read_position(hwnd)[0] != wanted or not ensure_grounded(hwnd)["grounded"]:
            continue
        # The NPC name gives us an interaction candidate on this map.
        # A movement click here can carry the character away from it.
        if confirm_guard():
            return
    raise RuntimeError("Không thấy Trưởng Cận Vệ sau hai lượt về thành.")


def _quest_enemy_point(frame):
    return (_template_point(frame, "tri_an_pirate.png", (245, 155, 935, 460), .88)
            or _template_point(frame, "tri_an_boss.png", (245, 155, 935, 460), .80)
            or _template_point(frame, "tri_an_edge_pirate.png", (28, 240, 115, 310), .80))


def _fight_menu_point(frame):
    return _template_point(frame, "tri_an_fight.png", (220, 310, 425, 365), .93)


def _ground_world_visible(hwnd, frame):
    if frame is None:
        return False
    bay, xuong = _fly_ui_points(hwnd, screen=frame)
    h, w = frame.shape[:2]
    return (bay[0] >= .92 * w and .54 * h <= bay[1] <= .60 * h
            and not (xuong[0] >= .92 * w and .54 * h <= xuong[1] <= .60 * h))


def _fight_round(hwnd, *, summon=True, target=None):
    frame = imgProcess.captureWindow(hwnd)
    point = _fight_menu_point(frame)
    if point is None:
        if not _ground_world_visible(hwnd, frame):
            raise RuntimeError("Chưa thấy giao diện ngoài trận trên mặt đất; chưa gọi quái.")
        if summon:
            # The first use only reads the destination; use the quest item
            # again after landing, before looking for the spawned enemy.
            LOG.info("Trị An — dùng Mật Lệnh trong Túi đồ → N.Vụ tại điểm đã đáp")
            _use_order_item(hwnd, read_destination=False)
            frame = imgProcess.captureWindow(hwnd)
            point = _fight_menu_point(frame)
        p = _quest_enemy_point(frame) if point is None else None
        if point is None and p is None:
            if summon:
                try:
                    p = _wait_point(hwnd, _quest_enemy_point, 2, "Không thấy quái Trị An.")
                except RuntimeError:
                    point = _fight_menu_point(imgProcess.captureWindow(hwnd))
        if point is None and p is None:
            _, name = _wait_label(hwnd, QUEST_ENEMIES, timeout=3 if summon else 1, world=True)
            p = (name[0], name[1] - 53)
        if point is None:
            _hover_click(hwnd, (p[0], p[1] if p[0] < 115 else p[1] + 8))
            point = _wait_point(hwnd, _fight_menu_point, 2,
                                "Không xác nhận được lựa chọn đánh quái Trị An.")
    _left_click(hwnd, point)
    _wait_fight_result(hwnd)


def _fight_or_enemy(frame):
    point = _fight_menu_point(frame)
    if point is not None:
        return point, None
    enemy = _quest_enemy_point(frame)
    return (None, enemy) if enemy is not None else None


def _return_objective_visible(frame):
    if frame is None:
        return False
    roi = frame[190:228, 804:935]
    if roi.size == 0:
        return False
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (13, 0, 155), (58, 255, 255))
    text_image = cv2.resize(255 - mask, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    text_image = cv2.copyMakeBorder(text_image, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    try:
        text = pytesseract.image_to_string(text_image, lang="vie", config="--psm 6", timeout=1)
    except RuntimeError:
        return False
    objective = _key(text)
    return "truongcanve" in objective and "donghuyen" in objective


def _wait_fight_result(hwnd):
    deadline = time.monotonic() + 75
    previous = None
    while time.monotonic() < deadline:
        frame = imgProcess.captureWindow(hwnd)
        if _ground_world_visible(hwnd, frame):
            objective = frame[190:228, 804:935]
            if (previous is None or previous.shape != objective.shape
                    or cv2.norm(previous, objective, cv2.NORM_INF) != 0):
                if _return_objective_visible(frame):
                    return
                previous = objective.copy()
        time.sleep(.45)
    raise RuntimeError("Chưa thấy yêu cầu tìm Trưởng Cận Vệ sau trận.")


def _final_reward_visible(frame):
    return _template_point(frame, "tri_an_final_reward.png", (0, 525, 425, 618), .94) is not None


def _final_turn_in_confirmed(frame):
    return (_final_reward_visible(frame)
            and _template_point(frame, "tri_an_final_complete.png", (0, 525, 425, 618), .94) is not None
            and _template_point(frame, "tri_an_close_detail.png", (615, 75, 709, 150), .96) is None)


def run_tri_an(hwnd):
    if not (TESSDATA / "vie.traineddata").is_file():
        raise RuntimeError("Thiếu dữ liệu OCR tiếng Việt (vie.traineddata).")
    step, number = "tìm Trưởng Cận Vệ", None
    timings = []
    received_at = None

    def record_receipt(timestamp):
        nonlocal received_at
        received_at = timestamp

    def timed(fn, *args, **kwargs):
        started = time.monotonic()
        try:
            result = fn(*args, **kwargs)
        except (RuntimeError, SystemExit):
            LOG.warning("Trị An %s/10 — lỗi ở %s sau %.1fs", number or "?", step, time.monotonic() - started)
            raise
        LOG.info("Trị An %s/10 — %s: %.1fs", number or "?", step, time.monotonic() - started)
        return result

    try:
        frame = imgProcess.captureWindow(hwnd)
        detail_open = _template_point(frame, "tri_an_close_detail.png", (615, 75, 709, 150), .96)
        if not detail_open:
            timed(_return_to_guard, hwnd)
        step = "đọc chi tiết"
        number, completed = (timed(_read_round_detail, hwnd) if detail_open else
                             timed(_open_round_detail, hwnd, on_receive=record_receipt))
        accepted_at = received_at if number == 1 and not completed else None
        for _ in range(10):
            if not completed:
                step = "đọc Mật Lệnh"
                map_name, target = timed(_use_order_item, hwnd, read_destination=True)
                step = f"dịch chuyển đến {map_name} {target}"
                timed(_land_at_order, hwnd, map_name, target)
                step = "gọi quái và chờ kết quả"
                timed(_fight_round, hwnd, target=target)
                step = "về lính gác"
                timed(_return_to_guard, hwnd)
                step = "xác nhận mục tiêu đã hoàn thành"
                if timed(_open_round_detail, hwnd, fresh=True) != (number, True):
                    raise RuntimeError("Không xác nhận đúng vòng đã hoàn thành; chưa bấm Xong.")
            step = "trả nhiệm vụ"
            if number == 10:
                if _final_reward_visible(imgProcess.captureWindow(hwnd)):
                    raise RuntimeError("Chat đã có thưởng vòng 10; không thể xác nhận phản hồi mới, chưa bấm Xong.")
                _left_click(hwnd, _turn_in_point(hwnd))
                step = "xác minh thưởng sau lần bấm Xong vòng 10 duy nhất"
                timed(_wait_point, hwnd, lambda f: True if _final_turn_in_confirmed(f) else None, 3,
                      "Chưa xác nhận được thông báo hoàn thành và thưởng vòng cuối; không bấm lại.")
                if accepted_at is not None:
                    timings.append(f"vòng 10: {time.monotonic() - accepted_at:.1f}s")
                return "Đã xác nhận trả vòng 10/10." + (f" ({'; '.join(timings)})" if timings else "")
            _left_click(hwnd, _turn_in_point(hwnd))
            clicked_at = time.monotonic()
            step = "xác minh vòng kế sau lần bấm Xong duy nhất"
            time.sleep(.35)
            next_number, completed = timed(_open_round_detail, hwnd, fresh=True)
            if next_number != number + 1:
                raise RuntimeError(f"Thấy vòng {next_number}/10, không bấm lại.")
            now = time.monotonic()
            if accepted_at is not None:
                timings.append(f"vòng {number}: {clicked_at - accepted_at:.1f}s")
            LOG.info("Trị An: đã trả vòng %s, nhận vòng %s (xác minh %.1fs)", number, next_number, now - clicked_at)
            # The verified next round starts automatically on Xong, not
            # when the runner finishes reopening its detail panel.
            number, accepted_at = next_number, clicked_at
    except (RuntimeError, SystemExit) as exc:
        progress = f" Vòng {number}/10." if number is not None else ""
        metrics = f" ({'; '.join(timings)})" if timings else ""
        raise RuntimeError(f"Trị An — {step}: {exc}{progress}{metrics}") from exc
