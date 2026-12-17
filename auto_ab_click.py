import argparse
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from _no_mouse import pyautogui  # read-only stand-in: real cursor is never moved
import postinput
import win32gui
from imgProcess import captureWindow, findImgPoint, findImgPointMultiScale


IMAGE_DIR = Path(__file__).resolve().parent / "img" / "ab"


def _pm_click(hwnd, point_client):
    """Click in client coordinates through PostMessage (no real cursor)."""
    postinput.click(hwnd, (int(point_client[0]), int(point_client[1])))
    return True

CLICK_POINTS_FILE = Path(__file__).resolve().parent / "backup" / "ab_click_points.json"


def _find_window_by_title_contains(title_substring: str):
    """Tim hwnd window visible co title chua chuoi truyen vao."""
    match_hwnds = []

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd) or ""
        if title_substring.lower() in title.lower():
            match_hwnds.append(hwnd)
        return True

    win32gui.EnumWindows(callback, None)
    return match_hwnds[0] if match_hwnds else None


def _client_to_screen(hwnd, point):
    """Doi toa do anh trong client captureWindow -> toa do screen."""
    left, top, _, _ = win32gui.GetWindowRect(hwnd)
    border_pixels = 8
    titlebar_pixels = 30
    return (left + border_pixels + point[0], top + titlebar_pixels + point[1])


def _screen_to_client(hwnd, point):
    """Doi toa do screen -> toa do client captureWindow."""
    left, top, _, _ = win32gui.GetWindowRect(hwnd)
    border_pixels = 8
    titlebar_pixels = 30
    return (point[0] - left - border_pixels, point[1] - top - titlebar_pixels)


def _pick_manual_odat_anchor(hwnd, pick_delay: float):
    print(
        f"[MANUAL] Dua chuot vao O DAT mau trong game, giu yen {pick_delay:.1f}s de lay toa do..."
    )
    time.sleep(pick_delay)
    mouse_screen = pyautogui.position()
    anchor_client = _screen_to_client(hwnd, (mouse_screen.x, mouse_screen.y))
    print(f"[MANUAL] Anchor client: {anchor_client} (screen: ({mouse_screen.x}, {mouse_screen.y}))")
    return anchor_client


def _build_odat_grid(anchor_client, grid_step: int):
    # Tao luoi 3x3 xung quanh anchor (anchor la o trung tam).
    ax, ay = anchor_client
    points = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            points.append((ax + dx * grid_step, ay + dy * grid_step))
    return points


def _click_manual_odat_grid(hwnd, grid_points_client, randomize: bool = True):
    points = list(grid_points_client)
    if randomize:
        random.shuffle(points)
    for point_client in points:
        point_screen = _client_to_screen(hwnd, point_client)
        _pm_click(hwnd, point_client)
        print(f"[OK] Click odat-grid tai {point_screen}")
        time.sleep(0.12)
    return True


def _ensure_backup_dir():
    CLICK_POINTS_FILE.parent.mkdir(parents=True, exist_ok=True)


def _record_click_points(hwnd, pick_delay: float):
    """
    Ghi nho toa do click theo thao tac user (screen -> client).
    Quy trinh: tuido -> lua -> nutdat -> odat.
    """
    keys = ["tuido", "lua", "nutdat", "odat"]
    data = {}
    print("[RECORD] Bat dau hoc toa do click.")
    print("[RECORD] Moi buoc: dua chuot vao dung vi tri, giu yen, script se tu lay toa do.")
    for key in keys:
        print(f"[RECORD] Chuan bi lay '{key}' trong {pick_delay:.1f}s...")
        time.sleep(pick_delay)
        mouse_screen = pyautogui.position()
        p_client = _screen_to_client(hwnd, (mouse_screen.x, mouse_screen.y))
        data[key] = [int(p_client[0]), int(p_client[1])]
        print(f"[RECORD] {key}: client={tuple(data[key])} screen=({mouse_screen.x}, {mouse_screen.y})")

    _ensure_backup_dir()
    with CLICK_POINTS_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=True, indent=2)
    print(f"[RECORD] Da luu toa do vao: {CLICK_POINTS_FILE}")
    return data


def _load_click_points():
    if not CLICK_POINTS_FILE.exists():
        return None
    with CLICK_POINTS_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)
    required = ["tuido", "lua", "nutdat", "odat"]
    if not all(k in data for k in required):
        return None
    return {k: (int(data[k][0]), int(data[k][1])) for k in required}


def _click_by_client_point(hwnd, label: str, point_client):
    p_screen = _client_to_screen(hwnd, point_client)
    _pm_click(hwnd, point_client)
    print(f"[OK] Da nhan (recorded): {label} tai {p_screen}")
    return True


def _find_point_by_similar_color(needle_bgr, haystack_bgr, hue_tol=12, sat_tol=55, val_tol=55):
    """
    Fuzzy match theo mau: tim vung trong screenshot co tong mau gan voi template.
    Phu hop khi odat co nhieu o nho, khong giong 100% template.
    """
    if needle_bgr is None or haystack_bgr is None:
        return (0, 0)

    needle_hsv = cv2.cvtColor(needle_bgr, cv2.COLOR_BGR2HSV)
    haystack_hsv = cv2.cvtColor(haystack_bgr, cv2.COLOR_BGR2HSV)

    # Lay mau trung binh trong phan trung tam template de bot anh huong vien/noise.
    h, w = needle_hsv.shape[:2]
    y1, y2 = int(h * 0.2), int(h * 0.8)
    x1, x2 = int(w * 0.2), int(w * 0.8)
    center = needle_hsv[y1:y2, x1:x2]
    if center.size == 0:
        center = needle_hsv

    mean_h, mean_s, mean_v = np.mean(center.reshape(-1, 3), axis=0)
    mean_h, mean_s, mean_v = int(mean_h), int(mean_s), int(mean_v)

    lower = np.array([max(0, mean_h - hue_tol), max(0, mean_s - sat_tol), max(0, mean_v - val_tol)], dtype=np.uint8)
    upper = np.array([min(179, mean_h + hue_tol), min(255, mean_s + sat_tol), min(255, mean_v + val_tol)], dtype=np.uint8)
    mask = cv2.inRange(haystack_hsv, lower, upper)

    # Lam muot mask de ghep thanh vung lon, giam nhiu pixel le.
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return (0, 0)

    template_area = needle_bgr.shape[0] * needle_bgr.shape[1]
    min_area = max(120, int(template_area * 0.18))

    best = None
    best_area = 0
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < min_area:
            continue
        x, y, cw, ch = cv2.boundingRect(contour)
        aspect = cw / float(ch) if ch else 0
        if aspect < 0.35 or aspect > 2.8:
            continue
        if area > best_area:
            best_area = area
            best = (x + cw // 2, y + ch // 2)

    return best if best is not None else (0, 0)


def wait_and_click(
    image_path: Path,
    label: str,
    confidence: float,
    timeout: float,
    hwnd,
    click: bool = True,
    allow_color_fuzzy: bool = False,
):
    """Tim anh tren man hinh, click neu can, va tra ve True/False."""
    needle = cv2.imread(str(image_path))
    if needle is None:
        print(f"[FAIL] Khong doc duoc anh: {image_path}")
        return False

    start = time.time()
    while time.time() - start <= timeout:
        screenshot = captureWindow(hwnd)
        if screenshot is None:
            time.sleep(0.25)
            continue

        point = findImgPoint(needle, screenshot, tolerance=confidence)
        if point == (0, 0) and allow_color_fuzzy:
            # Thu them multi-scale truoc khi fallback mau.
            point = findImgPointMultiScale(
                needle,
                screenshot,
                scales=[0.65, 0.75, 0.85, 1.0, 1.15, 1.3],
                tolerance=max(0.55, confidence - 0.2),
            )
        if point == (0, 0) and allow_color_fuzzy:
            point = _find_point_by_similar_color(needle, screenshot)

        if point != (0, 0):
            location = _client_to_screen(hwnd, point)
            if click:
                _pm_click(hwnd, location)
                print(f"[OK] Da nhan: {label} tai {location}")
            else:
                if allow_color_fuzzy:
                    print(f"[OK] Tim thay (template/fuzzy): {label} tai {location}")
                else:
                    print(f"[OK] Tim thay: {label} tai {location}")
            return True
        time.sleep(0.3)
    print(f"[FAIL] Khong tim thay: {label} trong {timeout:.1f}s")
    return False


def run_one_cycle(
    confidence: float,
    timeout_per_step: float,
    hwnd,
    use_manual_odat: bool = False,
    manual_grid_points=None,
    use_recorded_clicks: bool = False,
    recorded_points=None,
):
    odat = IMAGE_DIR / "odat.png"
    tuido = IMAGE_DIR / "tuido.png"
    lua = IMAGE_DIR / "lua.png"
    lua2 = IMAGE_DIR / "lua2.png"
    nutdat = IMAGE_DIR / "nutdat.png"
    datrongthanhcong = IMAGE_DIR / "datrongthanhcong.png"

    required_images = [odat, tuido, lua, nutdat, datrongthanhcong]
    for img in required_images:
        if not img.exists():
            raise FileNotFoundError(f"Khong tim thay anh: {img}")

    print("[B1] Scan va check odat.png")
    if use_manual_odat:
        print("[OK] Bo qua scan odat vi dang dung manual odat-grid")
    else:
        if not wait_and_click(
            odat,
            "odat",
            confidence,
            timeout_per_step,
            hwnd=hwnd,
            click=False,
            allow_color_fuzzy=True,
        ):
            return False

    print("[B2] Nhan vao tuido (dua tren icon tuido)")
    if use_recorded_clicks and recorded_points:
        _click_by_client_point(hwnd, "tuido", recorded_points["tuido"])
    else:
        if not wait_and_click(tuido, "tuido", confidence, timeout_per_step, hwnd=hwnd, click=True):
            return False
    time.sleep(0.5)

    print("[B3] Scan va nhan vao lua")
    if use_recorded_clicks and recorded_points:
        _click_by_client_point(hwnd, "lua", recorded_points["lua"])
    else:
        lua_ok = wait_and_click(lua, "lua", confidence, timeout_per_step, hwnd=hwnd, click=True)
        if not lua_ok and lua2.exists():
            print("[B3] Khong thay lua, thu lua2")
            lua_ok = wait_and_click(lua2, "lua2", confidence, timeout_per_step, hwnd=hwnd, click=True)
        if not lua_ok:
            return False
    time.sleep(0.5)

    print("[B4] Scan va nhan vao nutdat")
    if use_recorded_clicks and recorded_points:
        _click_by_client_point(hwnd, "nutdat", recorded_points["nutdat"])
    else:
        if not wait_and_click(nutdat, "nutdat", confidence, timeout_per_step, hwnd=hwnd, click=True):
            return False
    time.sleep(0.5)

    print("[B5] Click vao odat")
    if use_manual_odat:
        _click_manual_odat_grid(hwnd, manual_grid_points, randomize=True)
    else:
        if use_recorded_clicks and recorded_points:
            _click_by_client_point(hwnd, "odat", recorded_points["odat"])
        else:
            if not wait_and_click(
                odat,
                "odat",
                confidence,
                timeout_per_step,
                hwnd=hwnd,
                click=True,
                allow_color_fuzzy=True,
            ):
                return False
    time.sleep(0.8)

    print("[B6] Kiem tra datrongthanhcong")
    if not wait_and_click(datrongthanhcong, "datrongthanhcong", confidence, timeout_per_step, hwnd=hwnd, click=False):
        return False

    print("[DONE] Hoan tat chu trinh trong dat.")
    return True


def parse_args():
    parser = argparse.ArgumentParser(description="Auto click theo bo anh img/ab")
    parser.add_argument("--confidence", type=float, default=0.85, help="Nguong nhan dien anh (0.0-1.0)")
    parser.add_argument("--timeout", type=float, default=10.0, help="Timeout moi buoc (giay)")
    parser.add_argument("--loop", action="store_true", help="Chay lap lien tuc")
    parser.add_argument("--interval", type=float, default=2.0, help="Do tre giua 2 vong lap (giay)")
    parser.add_argument(
        "--window-title",
        type=str,
        default="Albion Online Client",
        help="Quet anh trong cua so co title chua chuoi nay",
    )
    parser.add_argument(
        "--manual-odat",
        action="store_true",
        help="Chon tay 1 o dat mau roi click theo luoi 3x3, khong can scan odat.png",
    )
    parser.add_argument(
        "--grid-step",
        type=int,
        default=30,
        help="Khoang cach pixel giua cac o nho trong luoi 3x3",
    )
    parser.add_argument(
        "--pick-delay",
        type=float,
        default=4.0,
        help="So giay de dua chuot vao o dat mau khi --manual-odat",
    )
    parser.add_argument(
        "--record-clicks",
        action="store_true",
        help="Hoc toa do click thu cong (tuido, lua, nutdat, odat) va luu file",
    )
    parser.add_argument(
        "--use-recorded-clicks",
        action="store_true",
        help="Su dung toa do da hoc thay cho scan anh o cac buoc click",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    pyautogui.FAILSAFE = True
    print("Bat dau sau 3 giay... (dua chuot vao goc trai tren de dung FAILSAFE)")
    time.sleep(3)

    cycle = 0
    manual_grid_points = None
    recorded_points = None
    while True:
        hwnd = _find_window_by_title_contains(args.window_title)
        if hwnd is None:
            print(f"[FAIL] Khong tim thay cua so: {args.window_title}")
            sys.exit(1)
        print(f"[INFO] Hwnd window: {hwnd}")

        if args.manual_odat and manual_grid_points is None:
            anchor_client = _pick_manual_odat_anchor(hwnd, args.pick_delay)
            manual_grid_points = _build_odat_grid(anchor_client, args.grid_step)
            print(f"[MANUAL] Da tao luoi 3x3 quanh anchor, step={args.grid_step}")

        if args.record_clicks:
            recorded_points = _record_click_points(hwnd, args.pick_delay)
            print("[RECORD] Hoan tat hoc toa do. Thoat script.")
            sys.exit(0)

        if args.use_recorded_clicks and recorded_points is None:
            recorded_points = _load_click_points()
            if recorded_points is None:
                print(f"[FAIL] Chua co file toa do hop le: {CLICK_POINTS_FILE}")
                print("[TIP] Chay voi --record-clicks truoc.")
                sys.exit(1)

        cycle += 1
        print(f"\n=== CHU TRINH #{cycle} ===")
        ok = run_one_cycle(
            args.confidence,
            args.timeout,
            hwnd,
            use_manual_odat=args.manual_odat,
            manual_grid_points=manual_grid_points,
            use_recorded_clicks=args.use_recorded_clicks,
            recorded_points=recorded_points,
        )
        if not args.loop:
            sys.exit(0 if ok else 1)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
