import argparse
import re
import time

import cv2
import win32gui

import autoUtils
import imgProcess


def parse_args():
    parser = argparse.ArgumentParser(
        description="Read top-right Flash coordinate text (xxx,yyy) from a game window."
    )
    parser.add_argument(
        "--title",
        default="",
        help="Exact game window title. Leave empty to list window titles.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.12,
        help="Polling interval in seconds (default: 0.12).",
    )
    return parser.parse_args()


def print_window_titles_and_exit():
    print("Nhap --title de chon cua so. Danh sach cua so hien tai:")
    for title in autoUtils.getAllWindowTitles():
        print("-", title)


def parse_coord_6digits(raw_text):
    # Strict parse: require 3 digits for X and 3 digits for Y.
    match = re.search(r"(\d{3})\D+(\d{3})", raw_text)
    if match:
        return int(match.group(1)), int(match.group(2))

    compact = re.sub(r"\D", "", raw_text)
    if len(compact) >= 6:
        chunk = compact[-6:]
        return int(chunk[:3]), int(chunk[3:])

    return None


def try_read_coord_from_roi(roi):
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    _, binary_inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    configs = [
        "--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789, ",
        "--oem 3 --psm 6 -c tessedit_char_whitelist=0123456789, ",
    ]

    for img in (binary, binary_inv):
        for config in configs:
            text = imgProcess.pytesseract.image_to_string(img, config=config)
            if text is None:
                continue

            raw_text = text.strip()
            coord = parse_coord_6digits(raw_text)
            if coord is not None:
                return coord[0], coord[1], raw_text

    return None


def read_coord_from_window(hwnd):
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None

    h, w = screen.shape[:2]

    # Small preset set around top-right HUD to keep OCR fast.
    roi_presets = [
        (0.82, 0.998, 0.00, 0.10),
        (0.76, 0.998, 0.00, 0.12),
        (0.70, 0.998, 0.00, 0.12),
    ]

    for rx0, rx1, ry0, ry1 in roi_presets:
        x0 = int(w * rx0)
        x1 = int(w * rx1)
        y0 = int(h * ry0)
        y1 = int(h * ry1)
        roi = screen[y0:y1, x0:x1]
        if roi.size == 0:
            continue

        result = try_read_coord_from_roi(roi)
        if result is not None:
            return result

    return None


def main():
    args = parse_args()

    if not args.title.strip():
        print_window_titles_and_exit()
        return

    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        print("Khong tim thay cua so:", args.title)
        return

    print("Da tim thay cua so:", args.title)
    print("Dang doc toa do xxx,yyy... Nhan Ctrl+C de dung.")

    last_line = ""
    while True:
        if not win32gui.IsWindow(hwnd):
            print("\nCua so da dong. Ket thuc.")
            return

        data = read_coord_from_window(hwnd)
        if data is None:
            line = "ocr=(---,---)  raw=''"
        else:
            x, y, raw = data
            line = f"ocr=({x:03d},{y:03d})  raw='{raw}'"

        print(line + " " * max(0, len(last_line) - len(line)), end="\r", flush=True)
        last_line = line
        time.sleep(max(0.03, args.interval))


if __name__ == "__main__":
    main()
