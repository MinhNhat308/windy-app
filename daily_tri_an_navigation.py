"""Background, HUD-verified movement for time-limited Trị An orders."""

import json
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re
import time
import unicodedata

import cv2
import imgProcess


@lru_cache(maxsize=1)
def _map_names():
    path = Path(__file__).resolve().parent / "resources/map_clicks.json"
    return tuple(name for name in json.loads(path.read_text(encoding="utf-8")) if not name.startswith("_"))


def read_order(frame, *, previous=None):
    """Read a newly posted Trị An message from the yellow chat text.

    If a pre-click frame is available, ignore destinations recognized in it.
    Two preprocessing passes must agree; an uncertain reading returns None.
    """
    if frame is None:
        return None
    if previous is not None:
        if previous.shape == frame.shape and cv2.norm(_chat(frame), _chat(previous), cv2.NORM_INF) == 0:
            return None
        old = _read_order_candidates(previous)
    else:
        old = set()
    return _read_order_candidates(frame, exclude=old, consensus=True)


def _chat(frame):
    h, w = frame.shape[:2]
    return frame[round(h * 532 / 686):round(h * 613 / 686), :round(w * 423 / 1050)]


def _read_order_candidates(frame, *, exclude=(), consensus=False):
    chat = _chat(frame)
    maps = _map_names()
    hsv = cv2.cvtColor(chat, cv2.COLOR_BGR2HSV)
    blue, green, red = cv2.split(chat)
    yellow = cv2.subtract(cv2.min(green, red), blue)
    hsv_mask = cv2.inRange(hsv, (14, 45, 125), (48, 255, 255))
    # Detect text rows cheaply from the system-prefix area. OCR only the
    # text strips, newest first; chat artwork and the rest of the UI are out.
    width = max(1, round(chat.shape[1] * 135 / 423))
    signal = (hsv_mask[:, :width] != 0).sum(axis=1)
    half = max(1, round(chat.shape[0] * 8 / 81))
    centers = []
    for y in sorted(range(len(signal)), key=lambda row: signal[row], reverse=True):
        if signal[y] < max(5, width // 12):
            break
        if all(abs(y - c) >= round(half * 1.55) for c in centers):
            centers.append(y)
    if not centers:
        return None if consensus else set()

    # Pack the tight lines into one OCR input per preprocessing pass.
    results = set()
    possible_rows = set()
    for layer, scale, threshold in ((hsv_mask, 3, None), (hsv_mask, 4, None), (yellow, 5, 65)):
        strips = []
        for y in sorted(centers, reverse=True):
            # The strongest pixel row is usually near the lower part of the glyphs.
            center = y - round(half / 2)
            strip = layer[max(0, center - half - 1):min(len(signal), center + half + 2)]
            up = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            mask = 255 - up if threshold is None else cv2.threshold(up, threshold, 255, cv2.THRESH_BINARY_INV)[1]
            strips.append(cv2.copyMakeBorder(mask, 12, 12, 10, 10, cv2.BORDER_CONSTANT, value=255))
        try:
            data = imgProcess.pytesseract.image_to_data(
                cv2.vconcat(strips), lang="vie", config="--psm 6", timeout=2,
                output_type=imgProcess.pytesseract.Output.DICT,
            )
        except RuntimeError:
            continue
        lines = {}
        for i, word in enumerate(data["text"]):
            if word.strip():
                key = tuple(data[field][i] for field in ("block_num", "par_num", "line_num"))
                lines.setdefault(key, []).append((word, data["top"][i]))
        batch = set()
        for words in lines.values():
            line = " ".join(word for word, _ in words)
            result = _parse_order(line, maps)
            if result is not None:
                batch.add(result)
            if _order_kind(_letters(line)) or result is not None:
                top = max(top for _, top in words)
                offset = 0
                for y, strip in zip(sorted(centers, reverse=True), strips):
                    offset += strip.shape[0]
                    if top < offset:
                        possible_rows.add(y)
                        break
        batch.difference_update(exclude)
        agreed = results & batch
        if consensus and len(agreed) == 1:
            return next(iter(agreed))
        results.update(batch)
    if consensus:
        for y in sorted(possible_rows, reverse=True)[:2]:
            center = y - round(half / 2)
            strip = hsv_mask[max(0, center - half - 1):min(len(signal), center + half + 2)]
            readings = set()
            for layer, scale, threshold in ((strip, 3, None), (strip, 4, None),
                                            (yellow[max(0, y-half-5):min(len(signal), y+4)], 5, 65)):
                up = cv2.resize(layer, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                mask = 255 - up if threshold is None else cv2.threshold(up, threshold, 255, cv2.THRESH_BINARY_INV)[1]
                mask = cv2.copyMakeBorder(mask, 12, 12, 10, 10, cv2.BORDER_CONSTANT, value=255)
                try:
                    text = imgProcess.pytesseract.image_to_string(mask, lang="vie", config="--psm 7", timeout=1)
                except RuntimeError:
                    continue
                result = _parse_order(text, maps)
                if result is not None and result not in exclude:
                    if result in readings or result in results:
                        return result
                    readings.add(result)
        return None
    return results


def _letters(text):
    folded = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return re.sub(r"[^a-z]", "", folded)


def _order_kind(text):
    return re.search(r"(?:ph[aiu]{0,2}|pi)ta[ck].{0,6}n[ae][pmo]", text) or (
        "daituong" in text and "toado" in text
    )


def _parse_order(text, maps):
    matches = set()
    for line in text.splitlines():
        for coord in re.finditer(r"(?<!\d)(\d{1,3})(?:\s*[,.;:\-]\s*|\s+)(\d{1,3})(?!\d)", line):
            prefix = _letters(line[:coord.start()])
            if not _order_kind(prefix):
                continue
            xy = tuple(map(int, coord.groups()))
            map_prefix = re.sub(r"toado$", "", prefix)
            scored = []
            for name in maps:
                if name.startswith("_"):
                    continue
                key = _letters(name)
                similarity = max(SequenceMatcher(None, key, map_prefix[-n:]).ratio()
                                 for n in range(max(1, len(key) - 1), len(key) + 2))
                scored.append((similarity, name))
            scored.sort(reverse=True)
            if (len(scored) >= 2 and scored[0][0] >= 0.83 and scored[0][0] - scored[1][0] >= 0.07
                    and all(0 < n <= 500 for n in xy)):
                matches.add((scored[0][1], xy))
    return next(iter(matches)) if len(matches) == 1 else None


def _hud_xy(frame):
    h, w = frame.shape[:2]
    row = frame[round(h * 17 / 686):round(h * 31 / 686)]
    # The coordinates follow the map name, so their start isn't fixed. The
    # narrow numeric crop can clip them or include the last letter of the name.
    for left, right, scale, thresholds, config in (
        (892, 1043, 5, (145, 170, 195), "--psm 7"),
        (970, 1044, 4, (170, 135, 195), "--psm 7 -c tessedit_char_whitelist=0123456789,"),
    ):
        roi = row[:, round(w * left / 1050):round(w * right / 1050)]
        gray = cv2.resize(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), None, fx=scale, fy=scale,
                          interpolation=cv2.INTER_CUBIC)
        matches = Counter()
        for threshold in thresholds:
            _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)
            mask = cv2.copyMakeBorder(mask, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
            try:
                text = imgProcess.pytesseract.image_to_string(mask, lang="vie" if left == 892 else "eng",
                                                             config=config, timeout=1).strip()
            except RuntimeError:
                continue
            pattern = r"(\d{1,3})\s*,\s*(\d{1,3})"
            if left == 892:
                match = re.search(r"(?<![\d,])" + pattern + r"[^\w]*$", text)
                if match and not any(c.isalpha() for c in text[:match.start()]):
                    match = None
            else:
                match = re.fullmatch(pattern, text)
            if match:
                xy = tuple(map(int, match.groups()))
                if all(n <= 500 for n in xy):
                    matches[xy] += 1
                    if matches[xy] == 2:
                        return xy
    return None


def read_position(hwnd):
    """Read the current map ID and character coordinates without taking a screenshot."""
    import win32process
    from read_memory import close_handle, open_process_for_read
    from tele_npc_fast import read_map_id
    from tele_vpt import bmx_xy

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_for_read(pid)
    try:
        return read_map_id(handle), bmx_xy(handle)[:2]
    finally:
        close_handle(handle)


def verify_landed_position(hwnd, map_name, target):
    """Check the position after the existing tele flow has finished."""
    from tele_npc_fast import _fly_ui_points, _map_id_by_name

    target = tuple(target)
    map_id = _map_id_by_name(map_name)
    if map_id < 0:
        raise RuntimeError(f"Không nhận ra bản đồ {map_name}.")

    def at_target(position):
        current_map, xy = position
        return current_map == map_id and all(abs(a - b) < 1 for a, b in zip(xy, target))

    bay, xuong = _fly_ui_points(hwnd)
    if bay == (0, 0) or xuong != (0, 0):
        raise RuntimeError("Chưa xác nhận đã hạ cánh.")

    position = read_position(hwnd)
    if not at_target(position):
        raise RuntimeError(f"Tele chưa tới {map_name} {target}; memory: {position}.")
    frame = imgProcess.captureWindow(hwnd)
    hud = _hud_xy(frame) if frame is not None else None
    if hud is not None and hud != target:
        raise RuntimeError(f"Tele lệch điểm ở {map_name}: HUD {hud}, đích {target}.")
    if hud is None or not at_target(read_position(hwnd)):
        raise RuntimeError(f"Chưa xác nhận tọa độ {target} sau hạ cánh; HUD: {hud}.")
    return target


def approach_target(hwnd, target, *, click, confirm_map, flying, set_flying, timeout=35):
    """Reach a nearby tile with HUD feedback, then land and verify again.

    Caller verifies the map and provides the game's flight toggle. This helper
    does not open or consume a quest order.
    """
    deadline = time.monotonic() + timeout

    def sample():
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Hết thời gian chỉnh tọa độ {target}.")
        frame = imgProcess.captureWindow(hwnd)
        if frame is None or not confirm_map(frame):
            raise RuntimeError("Không xác nhận được bản đồ đích.")
        return _hud_xy(frame), frame.shape[:2]

    xy, _ = sample()
    if xy is None:
        raise RuntimeError("Không đọc được tọa độ HUD trước khi di chuyển.")
    was_flying = flying()
    if xy == target and not was_flying:
        return
    if not was_flying:
        set_flying(True)
    if not flying():
        raise RuntimeError("Không xác nhận được trạng thái Bay.")

    try:
        _walk_to_tile(hwnd, target, click, sample)
        set_flying(False)
        landed_xy, _ = sample()
        if flying() or landed_xy != target:
            raise RuntimeError(f"Chưa xác nhận hạ cánh tại {target}; HUD: {landed_xy}.")
    except RuntimeError:
        if not was_flying and flying():
            set_flying(False)
        raise


def _walk_to_tile(hwnd, target, click, sample):
    tried = set()
    xy = None
    for attempt in range(19):
        current, (h, w) = sample()
        if current == target:
            return
        if attempt == 18:
            break
        if current is not None:
            xy = current
        if current is None:
            time.sleep(0.2)
            continue

        dx, dy = target[0] - xy[0], target[1] - xy[1]
        if max(abs(dx), abs(dy)) > 35:
            raise RuntimeError(f"Cần đi tới gần {target} trước khi chỉnh; HUD: {xy}.")
        # World view is centered on the character at this game resolution.
        # Try small changes around the projected point when a click is ignored.
        for pitch_x, pitch_y, base_y in ((9, 8, 310), (12, 8, 310),
                                          (9, 6, 306), (9, 11, 313),
                                          (7, 10, 305), (12, 10, 315)):
            point = (round((525 + dx * pitch_x) * w / 1050),
                     round((base_y + dy * pitch_y) * h / 686))
            if (xy, point) not in tried:
                tried.add((xy, point))
                click(hwnd, point)
                time.sleep(min(1.7, 0.65 + max(abs(dx), abs(dy)) * 0.05))
                break
        else:
            break
    raise RuntimeError(f"Chưa đến đúng {target}; HUD gần nhất: {xy}.")
