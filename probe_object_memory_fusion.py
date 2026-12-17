import argparse
import os
import time

import win32gui
import win32process

import autoUtils
import imgProcess
import read_memory


def parse_scales(scales_text):
    values = []
    for part in scales_text.split(","):
        token = part.strip()
        if token:
            values.append(float(token))
    if not values:
        return [0.85, 0.92, 1.0, 1.08, 1.15]
    return values


def load_templates(templates_dir, names_csv):
    wanted = set()
    if names_csv.strip():
        wanted = {n.strip().lower() for n in names_csv.split(",") if n.strip()}

    templates = []
    for file_name in sorted(os.listdir(templates_dir)):
        lower = file_name.lower()
        if not lower.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
            continue
        name = os.path.splitext(file_name)[0]
        if wanted and name.lower() not in wanted:
            continue
        path = os.path.join(templates_dir, file_name)
        tpl = imgProcess.getImg(path)
        if tpl is not None:
            templates.append((name, tpl))
    return templates


def parse_args():
    parser = argparse.ArgumentParser(description="Probe template events against memory object candidates")
    parser.add_argument("--title", required=True, help="Window title")
    parser.add_argument("--templates-dir", default="./img/map_objects", help="Template folder")
    parser.add_argument(
        "--template-names",
        default="",
        help="Comma-separated template names (without extension), ex: vathe2,vathe3",
    )
    parser.add_argument("--tolerance", type=float, default=0.80, help="Template match threshold")
    parser.add_argument("--scales", default="0.85,0.92,1.0,1.08,1.15", help="Template scales CSV")
    parser.add_argument("--interval", type=float, default=0.15, help="Loop interval seconds")
    parser.add_argument("--duration", type=float, default=30.0, help="Total probe duration seconds")
    parser.add_argument("--scan-module", default="", help="Module to scan for object candidates")
    parser.add_argument("--max-scan-mb", type=int, default=24, help="Scan size in MB")
    parser.add_argument("--coord-min", type=float, default=1.0, help="Min object coord")
    parser.add_argument("--coord-max", type=float, default=5000.0, help="Max object coord")
    parser.add_argument("--min-objects", type=int, default=5, help="Min consecutive objects")
    parser.add_argument("--top-candidates", type=int, default=8, help="Candidates to probe")
    parser.add_argument("--show-objects", type=int, default=20, help="Objects read per candidate")
    return parser.parse_args()


def main():
    args = parse_args()
    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        print(f"Khong tim thay cua so: {args.title}")
        return

    templates = load_templates(args.templates_dir, args.template_names)
    if not templates:
        print("Khong nap duoc template nao de probe.")
        return

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    process = read_memory.open_process_for_read(pid)
    try:
        modules = read_memory.list_process_modules(process)
        chosen = read_memory.choose_scan_module(modules, args.scan_module)

        candidates = read_memory.discover_entity_candidates(
            process_handle=process,
            module_base=chosen["base"],
            module_size=chosen["size"],
            max_scan_mb=max(8, args.max_scan_mb),
            strides=[16, 20, 24, 32, 40],
            min_objects=max(3, args.min_objects),
            coord_min=args.coord_min,
            coord_max=args.coord_max,
        )
        if not candidates:
            print("Khong tim thay candidate object nao.")
            return
        selected = candidates[: max(1, args.top_candidates)]

        stats = []
        for c in selected:
            stats.append(
                {
                    "candidate": c,
                    "ticks_total": 0,
                    "ticks_with_template": 0,
                    "ticks_with_objects": 0,
                }
            )

        scales = parse_scales(args.scales)
        end_ts = time.time() + max(5.0, args.duration)
        print(f"Dang probe {len(templates)} template trong {args.duration:.1f}s...")
        print(f"Su dung {len(selected)} memory candidates top.")

        while time.time() < end_ts:
            screen = imgProcess.captureWindow(hwnd)
            if screen is None:
                time.sleep(args.interval)
                continue

            found_template = False
            for name, tpl in templates:
                point = imgProcess.findImgPointMultiScale(tpl, screen, scales=scales, tolerance=args.tolerance)
                if point != (0, 0):
                    found_template = True
                    break

            for row in stats:
                c = row["candidate"]
                objs = read_memory.read_entities_at(
                    process_handle=process,
                    addr=c["addr"],
                    stride=c["stride"],
                    x_off=c["x_off"],
                    y_off=c["y_off"],
                    max_objects=max(1, args.show_objects),
                    coord_min=args.coord_min,
                    coord_max=args.coord_max,
                )
                row["ticks_total"] += 1
                if found_template:
                    row["ticks_with_template"] += 1
                if len(objs) >= max(2, args.min_objects):
                    row["ticks_with_objects"] += 1

            time.sleep(max(0.05, args.interval))

        print("\nTop candidate sau fusion probe:")
        ranked = sorted(
            stats,
            key=lambda r: (
                r["ticks_with_template"],
                r["ticks_with_objects"],
                r["ticks_total"],
            ),
            reverse=True,
        )
        for idx, row in enumerate(ranked[:5], start=1):
            c = row["candidate"]
            print(
                f"[{idx}] addr=0x{c['addr']:X} stride={c['stride']} x_off={c['x_off']} y_off={c['y_off']} "
                f"template_ticks={row['ticks_with_template']} object_ticks={row['ticks_with_objects']} total={row['ticks_total']}"
            )

    finally:
        read_memory.close_handle(process)


if __name__ == "__main__":
    main()
