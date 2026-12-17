import argparse
import json
import math
import os
import time
import unicodedata

import win32gui

import autoUtils
import imgProcess


class MapObjectScanner:
    def __init__(
        self,
        title,
        templates_dir,
        tolerance,
        scales,
        interval,
        stable_ms,
        move_threshold,
        lost_ms,
        log_mode,
        auto_resize,
        map_options,
    ):
        self.title = title
        self.templates_dir = templates_dir
        self.tolerance = tolerance
        self.scales = scales
        self.interval = interval
        self.stable_ms = stable_ms
        self.move_threshold = move_threshold
        self.lost_ms = lost_ms
        self.log_mode = log_mode
        self.auto_resize = auto_resize
        opts = map_options or {}
        self.map_name = opts.get("map_name", "")
        self.pet_filter = opts.get("pet_filter", "")
        self.map_info_path = opts.get("map_info_path", "")
        self.icon_pet_root = opts.get("icon_pet_root", "")

        self.hwnd = 0
        self.templates = []
        self.last_seen = {}
        self.active = {}
        self.map_pets = []

    def _ensure_handle(self):
        if self.hwnd != 0 and win32gui.IsWindow(self.hwnd):
            return True

        self.hwnd = autoUtils.getHandle(self.title)
        if self.hwnd == 0 or not win32gui.IsWindow(self.hwnd):
            print(f"Khong tim thay cua so: {self.title}")
            return False
        return True

    def _capture(self):
        if not self._ensure_handle():
            return None

        if self.auto_resize:
            try:
                autoUtils.ResizeWindow(self.hwnd)
            except Exception:
                pass

        return imgProcess.captureWindow(self.hwnd)

    def _load_templates(self):
        if self.map_name:
            self._load_map_pets()
            self.templates_dir = self._resolve_templates_dir_by_map()

        if not os.path.isdir(self.templates_dir):
            raise FileNotFoundError(f"Thu muc template khong ton tai: {self.templates_dir}")

        names = []
        for file_name in sorted(os.listdir(self.templates_dir)):
            lower = file_name.lower()
            if not lower.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
                continue

            path = os.path.join(self.templates_dir, file_name)
            tpl = imgProcess.getImg(path)
            if tpl is None:
                continue

            stem = os.path.splitext(file_name)[0]
            event_name, display_name = self._build_template_names(stem)
            if not self._pet_filter_match(display_name):
                continue

            names.append((event_name, display_name, tpl))

        self.templates = names
        if not self.templates:
            raise RuntimeError(
                "Khong nap duoc template nao. Hay bo anh mau vao thu muc template."
            )

    def _normalize(self, text):
        if text is None:
            return ""
        text = unicodedata.normalize("NFKD", str(text))
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        text = "".join(ch for ch in text.lower() if ch.isalnum())
        return text

    def _parse_index_from_stem(self, stem):
        num = ""
        for ch in stem:
            if ch.isdigit():
                num += ch
            else:
                break
        if not num:
            return None
        return int(num)

    def _build_template_names(self, stem):
        idx = self._parse_index_from_stem(stem)
        if idx is not None and 1 <= idx <= len(self.map_pets):
            pet_name = self.map_pets[idx - 1]
            # Keep event_name stable per pet so c/f variants are grouped.
            return pet_name, f"{pet_name} [{stem}]"
        return stem, stem

    def _pet_filter_match(self, display_name):
        if not self.pet_filter:
            return True
        return self._normalize(self.pet_filter) in self._normalize(display_name)

    def _load_map_pets(self):
        if not os.path.isfile(self.map_info_path):
            raise FileNotFoundError(f"Khong tim thay map info: {self.map_info_path}")

        with open(self.map_info_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        selected_norm = self._normalize(self.map_name)
        for key, pets in data.items():
            if self._normalize(key) == selected_norm:
                self.map_pets = list(pets)
                return

        raise KeyError(f"Khong thay map trong MapInfo: {self.map_name}")

    def _resolve_templates_dir_by_map(self):
        if not os.path.isdir(self.icon_pet_root):
            raise FileNotFoundError(f"Khong tim thay IconPet root: {self.icon_pet_root}")

        target_norm = self._normalize(self.map_name)
        for name in os.listdir(self.icon_pet_root):
            folder = os.path.join(self.icon_pet_root, name)
            if not os.path.isdir(folder):
                continue
            if self._normalize(name) == target_norm:
                return folder

        raise FileNotFoundError(
            f"Khong tim thay thu muc icon cho map {self.map_name} trong {self.icon_pet_root}"
        )

    def _is_position_changed(self, old_point, new_point):
        dx = new_point[0] - old_point[0]
        dy = new_point[1] - old_point[1]
        return math.hypot(dx, dy) >= self.move_threshold

    def _should_log(self, name, point, now_ms):
        prev = self.last_seen.get(name)
        if prev is None:
            self.last_seen[name] = (point, now_ms)
            return True

        prev_point, prev_ms = prev
        if (now_ms - prev_ms) >= self.stable_ms or self._is_position_changed(prev_point, point):
            self.last_seen[name] = (point, now_ms)
            return True

        return False

    def _mark_found(self, name, point, now_ms):
        prev = self.active.get(name)
        if prev is None:
            self.active[name] = (point, now_ms)
            return "enter"

        self.active[name] = (point, now_ms)
        return "update"

    def _collect_lost(self, now_ms, matched_names):
        lost_names = []
        for name in self.active:
            if name in matched_names:
                continue

            _, last_seen_ms = self.active[name]
            if (now_ms - last_seen_ms) >= self.lost_ms:
                lost_names.append(name)

        for name in lost_names:
            del self.active[name]

        return lost_names

    def _process_templates_once(self, screen, now_ms):
        matched_names = set()
        for event_name, display_name, tpl in self.templates:
            point = imgProcess.findImgPointMultiScale(
                tpl,
                screen,
                scales=self.scales,
                tolerance=self.tolerance,
            )
            if point == (0, 0):
                continue

            matched_names.add(event_name)
            event = self._mark_found(event_name, point, now_ms)
            if self.log_mode == "update" and self._should_log(event_name, point, now_ms):
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] FOUND {display_name} at {point}")
            elif self.log_mode == "state" and event == "enter":
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] ENTER {display_name} at {point}")

        return matched_names

    def _log_lost_once(self, now_ms, matched_names):
        if self.log_mode != "state":
            return
        for lost_name in self._collect_lost(now_ms, matched_names):
            ts = time.strftime("%H:%M:%S")
            print(f"[{ts}] LEAVE {lost_name}")

    def run(self):
        self._load_templates()
        print(f"Dang quet object trong cua so: {self.title}")
        print(f"Template dir: {self.templates_dir}")
        print(f"So template: {len(self.templates)}")
        print("Nhan Ctrl+C de dung.")

        while True:
            screen = self._capture()
            if screen is None:
                time.sleep(0.5)
                continue

            now_ms = int(time.time() * 1000)
            matched_names = self._process_templates_once(screen, now_ms)
            self._log_lost_once(now_ms, matched_names)

            time.sleep(self.interval)


def parse_scales(scales_text):
    values = []
    for part in scales_text.split(","):
        token = part.strip()
        if not token:
            continue
        values.append(float(token))

    if not values:
        return [0.85, 0.92, 1.0, 1.08, 1.15]
    return values


def parse_args():
    parser = argparse.ArgumentParser(description="Scan vat the tren map bang template matching")
    parser.add_argument("--title", required=True, help="Ten chinh xac cua so game")
    parser.add_argument(
        "--templates-dir",
        default="./img/map_objects",
        help="Thu muc chua anh template vat the",
    )
    parser.add_argument(
        "--map-name",
        default="",
        help="Ten map theo MapInfo.json (vi du: Lê Dương Bắc)",
    )
    parser.add_argument(
        "--pet",
        default="",
        help="Loc theo ten pet (match chua)",
    )
    parser.add_argument(
        "--map-info",
        default="./resources/IconPet/MapInfo.json",
        help="Path MapInfo.json",
    )
    parser.add_argument(
        "--icon-pet-root",
        default="./resources/IconPet",
        help="Thu muc goc IconPet",
    )
    parser.add_argument("--tolerance", type=float, default=0.82, help="Nguong match")
    parser.add_argument(
        "--scales",
        default="0.85,0.92,1.0,1.08,1.15",
        help="Danh sach scale, phan cach boi dau phay",
    )
    parser.add_argument("--interval", type=float, default=0.15, help="Chu ky quet (giay)")
    parser.add_argument(
        "--stable-ms",
        type=int,
        default=1200,
        help="Thoi gian toi thieu giua 2 log cung object",
    )
    parser.add_argument(
        "--move-threshold",
        type=float,
        default=8.0,
        help="Do lech pixel de tinh la object da doi vi tri",
    )
    parser.add_argument(
        "--lost-ms",
        type=int,
        default=800,
        help="Thoi gian mat dau vết de log LEAVE (chi dung cho log-mode=state)",
    )
    parser.add_argument(
        "--log-mode",
        choices=["state", "update"],
        default="state",
        help="state: chi log ENTER/LEAVE, update: log cap nhat vi tri",
    )
    parser.add_argument(
        "--no-resize",
        action="store_true",
        help="Khong goi ResizeWindow truoc moi lan capture",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    scanner = MapObjectScanner(
        title=args.title,
        templates_dir=args.templates_dir,
        tolerance=args.tolerance,
        scales=parse_scales(args.scales),
        interval=args.interval,
        stable_ms=args.stable_ms,
        move_threshold=args.move_threshold,
        lost_ms=args.lost_ms,
        log_mode=args.log_mode,
        auto_resize=not args.no_resize,
        map_options={
            "map_name": args.map_name.strip(),
            "pet_filter": args.pet.strip(),
            "map_info_path": args.map_info,
            "icon_pet_root": args.icon_pet_root,
        },
    )
    scanner.run()


if __name__ == "__main__":
    main()
