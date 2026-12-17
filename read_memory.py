import argparse
import ctypes
import json
import os
import re
import struct
import time

import cv2
import autoUtils
import imgProcess
import win32gui
import win32process


PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
LIST_MODULES_ALL = 0x03
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
PAGE_WRITABLE = (
    PAGE_READWRITE | PAGE_WRITECOPY | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY
)


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", ctypes.c_uint32),
        ("RegionSize", ctypes.c_size_t),
        ("State", ctypes.c_uint32),
        ("Protect", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
    ]


def parse_int(value):
    value = value.strip().lower()
    if value.startswith("0x"):
        return int(value, 16)
    return int(value)


def get_hwnd_from_title(title):
    hwnd = win32gui.FindWindow(None, title)
    if hwnd == 0:
        return 0
    return hwnd


def open_process_for_read(pid):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    handle = kernel32.OpenProcess(access, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        raise RuntimeError(f"OpenProcess failed for pid={pid}, error={err}")
    return handle


def close_handle(handle):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle(handle)


def list_process_modules(process_handle):
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    hmods = (ctypes.c_void_p * 1024)()
    needed = ctypes.c_ulong(0)

    ok = psapi.EnumProcessModulesEx(
        ctypes.c_void_p(process_handle),
        ctypes.byref(hmods),
        ctypes.sizeof(hmods),
        ctypes.byref(needed),
        LIST_MODULES_ALL,
    )
    if not ok:
        err = ctypes.get_last_error()
        raise RuntimeError(f"EnumProcessModulesEx failed, error={err}")

    count = int(needed.value / ctypes.sizeof(ctypes.c_void_p))
    modules = []
    for i in range(count):
        hmod = hmods[i]
        if not hmod:
            continue

        base_name_buf = ctypes.create_unicode_buffer(260)
        full_name_buf = ctypes.create_unicode_buffer(1024)
        mod_info = MODULEINFO()

        psapi.GetModuleBaseNameW(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(hmod),
            base_name_buf,
            len(base_name_buf),
        )
        psapi.GetModuleFileNameExW(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(hmod),
            full_name_buf,
            len(full_name_buf),
        )

        ok_info = psapi.GetModuleInformation(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(hmod),
            ctypes.byref(mod_info),
            ctypes.sizeof(mod_info),
        )
        if not ok_info:
            continue

        modules.append(
            {
                "name": base_name_buf.value,
                "path": full_name_buf.value,
                "base": int(mod_info.lpBaseOfDll),
                "size": int(mod_info.SizeOfImage),
            }
        )

    return modules


def find_module_base(process_handle, module_name):
    target = module_name.strip().lower()
    if not target:
        raise ValueError("module_name is empty")

    for module in list_process_modules(process_handle):
        if module["name"].lower() == target:
            return module["base"], module

    raise RuntimeError(f"Khong tim thay module: {module_name}")


def read_bytes(process_handle, address, size):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buffer = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)

    ok = kernel32.ReadProcessMemory(
        process_handle,
        ctypes.c_void_p(address),
        buffer,
        size,
        ctypes.byref(read),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise RuntimeError(f"ReadProcessMemory failed at 0x{address:X}, error={err}")

    return buffer.raw[: read.value]


def read_pointer(process_handle, address, ptr_size):
    raw = read_bytes(process_handle, address, ptr_size)
    if len(raw) != ptr_size:
        raise RuntimeError(f"Cannot read pointer at 0x{address:X}")

    if ptr_size == 8:
        return struct.unpack("<Q", raw)[0]
    if ptr_size == 4:
        return struct.unpack("<I", raw)[0]
    raise ValueError("ptr_size must be 4 or 8")


def resolve_pointer_chain(process_handle, base_addr, offsets, ptr_size):
    current = base_addr
    if not offsets:
        return current

    for off in offsets[:-1]:
        ptr = read_pointer(process_handle, current + off, ptr_size)
        if ptr == 0:
            raise RuntimeError(f"Null pointer at 0x{current + off:X}")
        current = ptr

    return current + offsets[-1]


def decode_value(raw, value_type):
    if value_type == "u32":
        return struct.unpack("<I", raw)[0]
    if value_type == "i32":
        return struct.unpack("<i", raw)[0]
    if value_type == "u64":
        return struct.unpack("<Q", raw)[0]
    if value_type == "i64":
        return struct.unpack("<q", raw)[0]
    if value_type == "f32":
        return struct.unpack("<f", raw)[0]
    if value_type == "f64":
        return struct.unpack("<d", raw)[0]
    if value_type == "bytes":
        return raw.hex(" ")
    raise ValueError(f"Unsupported type: {value_type}")


def type_size(value_type, explicit_size):
    if explicit_size is not None:
        return explicit_size

    mapping = {
        "u32": 4,
        "i32": 4,
        "u64": 8,
        "i64": 8,
        "f32": 4,
        "f64": 8,
        "bytes": 16,
    }
    return mapping[value_type]


def parse_offsets(value):
    if not value.strip():
        return []
    return [parse_int(v) for v in value.split(",") if v.strip()]


def parse_int_list(value):
    if not value.strip():
        return []
    return [int(v.strip()) for v in value.split(",") if v.strip()]


def is_region_readable(region):
    if region.State != MEM_COMMIT:
        return False
    if region.Protect & PAGE_GUARD:
        return False
    if region.Protect & PAGE_NOACCESS:
        return False
    return True


def is_region_writable(region):
    if not is_region_readable(region):
        return False
    return bool(int(region.Protect) & PAGE_WRITABLE)


def iter_memory_regions(process_handle, start_addr, end_addr):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mbi = MEMORY_BASIC_INFORMATION()
    addr = start_addr
    while addr < end_addr:
        size = kernel32.VirtualQueryEx(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(addr),
            ctypes.byref(mbi),
            ctypes.sizeof(mbi),
        )
        if size == 0:
            break
        base = int(mbi.BaseAddress or 0)
        region_size = int(mbi.RegionSize or 0)
        if region_size <= 0:
            break
        yield mbi
        addr = base + region_size


def discover_entity_candidates(
    process_handle,
    module_base,
    module_size,
    max_scan_mb,
    strides,
    min_objects,
    coord_min,
    coord_max,
):
    max_scan_bytes = max_scan_mb * 1024 * 1024
    scan_end = module_base + min(module_size, max_scan_bytes)
    candidates = []

    for region in iter_memory_regions(process_handle, module_base, scan_end):
        if not is_region_readable(region):
            continue

        region_base = int(region.BaseAddress)
        region_size = int(region.RegionSize)
        if region_size < 4096:
            continue

        try:
            chunk = read_bytes(process_handle, region_base, region_size)
        except Exception:
            continue

        chunk_len = len(chunk)
        if chunk_len < 128:
            continue

        for stride in strides:
            max_records = chunk_len // stride
            if max_records < min_objects:
                continue

            # Try several common x/y offset layouts inside entity-like structs.
            for x_off, y_off in ((0, 4), (4, 8), (8, 12), (12, 16)):
                if y_off + 4 > stride:
                    continue

                run_start = None
                run_count = 0
                for rec_i in range(max_records):
                    pos = rec_i * stride
                    x = struct.unpack_from("<f", chunk, pos + x_off)[0]
                    y = struct.unpack_from("<f", chunk, pos + y_off)[0]

                    ok = (
                        coord_min <= x <= coord_max
                        and coord_min <= y <= coord_max
                        and not (x == 0.0 and y == 0.0)
                    )
                    if ok:
                        if run_start is None:
                            run_start = rec_i
                        run_count += 1
                    else:
                        if run_count >= min_objects:
                            addr = region_base + (run_start * stride)
                            sample_n = min(run_count, 24)
                            xs = []
                            ys = []
                            for j in range(sample_n):
                                p = (run_start + j) * stride
                                xj = struct.unpack_from("<f", chunk, p + x_off)[0]
                                yj = struct.unpack_from("<f", chunk, p + y_off)[0]
                                xs.append(xj)
                                ys.append(yj)
                            spread_x = max(xs) - min(xs) if xs else 0.0
                            spread_y = max(ys) - min(ys) if ys else 0.0
                            # Filter out huge flat zero-ish memory blocks.
                            if spread_x >= 2.0 or spread_y >= 2.0:
                                candidates.append(
                                    {
                                        "addr": addr,
                                        "stride": stride,
                                        "x_off": x_off,
                                        "y_off": y_off,
                                        "count": run_count,
                                        "spread_x": spread_x,
                                        "spread_y": spread_y,
                                    }
                                )
                        run_start = None
                        run_count = 0

                if run_count >= min_objects and run_start is not None:
                    addr = region_base + (run_start * stride)
                    sample_n = min(run_count, 24)
                    xs = []
                    ys = []
                    for j in range(sample_n):
                        p = (run_start + j) * stride
                        xj = struct.unpack_from("<f", chunk, p + x_off)[0]
                        yj = struct.unpack_from("<f", chunk, p + y_off)[0]
                        xs.append(xj)
                        ys.append(yj)
                    spread_x = max(xs) - min(xs) if xs else 0.0
                    spread_y = max(ys) - min(ys) if ys else 0.0
                    if spread_x >= 2.0 or spread_y >= 2.0:
                        candidates.append(
                            {
                                "addr": addr,
                                "stride": stride,
                                "x_off": x_off,
                                "y_off": y_off,
                                "count": run_count,
                                "spread_x": spread_x,
                                "spread_y": spread_y,
                            }
                        )

    # Keep best unique starting addresses sorted by confidence.
    dedup = {}
    for c in candidates:
        key = (c["addr"], c["stride"], c["x_off"], c["y_off"])
        old = dedup.get(key)
        if old is None or c["count"] > old["count"]:
            dedup[key] = c

    return sorted(
        dedup.values(),
        key=lambda x: (x["count"], x.get("spread_x", 0.0) + x.get("spread_y", 0.0)),
        reverse=True,
    )


def read_entities_at(process_handle, addr, stride, x_off, y_off, max_objects, coord_min, coord_max):
    out = []
    for i in range(max_objects):
        base = addr + i * stride
        try:
            raw = read_bytes(process_handle, base + min(x_off, y_off), abs(y_off - x_off) + 4)
        except Exception:
            break

        if len(raw) < abs(y_off - x_off) + 4:
            break

        if x_off < y_off:
            x = struct.unpack_from("<f", raw, 0)[0]
            y = struct.unpack_from("<f", raw, y_off - x_off)[0]
        else:
            y = struct.unpack_from("<f", raw, 0)[0]
            x = struct.unpack_from("<f", raw, x_off - y_off)[0]

        if not (coord_min <= x <= coord_max and coord_min <= y <= coord_max):
            break
        out.append((x, y))
    return out


def parse_coord_6digits(raw_text):
    """Parse map HUD coords. Prefer trailing 'X,Y' (1-4 digits each), e.g. '2 - Dong Xuat Van 29,98'."""
    text = (raw_text or "").strip()
    if not text:
        return None

    # Prefer last X,Y pair on the line (map strip: "... 29,98")
    matches = re.findall(r"(\d{1,4})\s*[,.]\s*(\d{1,4})", text)
    if matches:
        for a, b in reversed(matches):
            x, y = int(a), int(b)
            # VPT map tiles are usually small (e.g. 29,98). Reject screen-pixel OCR junk.
            if 0 <= x <= 500 and 0 <= y <= 500:
                return x, y

    match = re.search(r"(\d{3})\D+(\d{3})", text)
    if match:
        x, y = int(match.group(1)), int(match.group(2))
        if 0 <= x <= 500 and 0 <= y <= 500:
            return x, y

    compact = re.sub(r"\D", "", text)
    if len(compact) >= 6:
        chunk = compact[-6:]
        x, y = int(chunk[:3]), int(chunk[3:])
        if 0 <= x <= 500 and 0 <= y <= 500:
            return x, y
    return None


def read_coord_from_window(hwnd):
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None
    h, w = screen.shape[:2]
    # Coords live on top-right map strip: "2 - <map> 29,98" (not bottom HUD).
    roi_presets = [
        (0.45, 0.995, 0.00, 0.08),
        (0.55, 0.995, 0.00, 0.10),
        (0.65, 0.995, 0.00, 0.12),
        (0.82, 0.998, 0.00, 0.10),
    ]
    configs = [
        "--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789,.- ",
        "--oem 3 --psm 6 -c tessedit_char_whitelist=0123456789,.- ",
        "--oem 3 --psm 11 -c tessedit_char_whitelist=0123456789,.- ",
    ]

    for rx0, rx1, ry0, ry1 in roi_presets:
        x0 = int(w * rx0)
        x1 = int(w * rx1)
        y0 = int(h * ry0)
        y1 = int(h * ry1)
        roi = screen[y0:y1, x0:x1]
        if roi.size == 0:
            continue
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        _, binary_inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        for img in (binary, binary_inv):
            for config in configs:
                text = imgProcess.pytesseract.image_to_string(img, config=config)
                if not text:
                    continue
                coord = parse_coord_6digits(text.strip())
                if coord is not None:
                    return coord
    return None


def scan_coord_candidates_in_module(
    process_handle,
    module_base,
    module_size,
    target,
    value_type,
    max_scan_mb,
    writable_only=False,
):
    max_scan_bytes = max_scan_mb * 1024 * 1024
    scan_end = module_base + min(module_size, max_scan_bytes)
    out = []

    for region in iter_memory_regions(process_handle, module_base, scan_end):
        if writable_only:
            if not is_region_writable(region):
                continue
        elif not is_region_readable(region):
            continue
        region_base = int(region.BaseAddress)
        region_size = int(region.RegionSize)
        if region_size < 64:
            continue
        try:
            chunk = read_bytes(process_handle, region_base, region_size)
        except Exception:
            continue

        if value_type == "f32":
            patt = struct.pack("<f", float(target))
            pos = 0
            while True:
                i = chunk.find(patt, pos)
                if i < 0:
                    break
                out.append(region_base + i)
                pos = i + 4
        elif value_type == "f64":
            patt = struct.pack("<d", float(target))
            pos = 0
            while True:
                i = chunk.find(patt, pos)
                if i < 0:
                    break
                out.append(region_base + i)
                pos = i + 8
        else:
            patt = struct.pack("<i", int(target))
            pos = 0
            while True:
                i = chunk.find(patt, pos)
                if i < 0:
                    break
                out.append(region_base + i)
                pos = i + 4
    return out


def read_value_at(process_handle, addr, value_type):
    raw = read_bytes(process_handle, addr, 4)
    if len(raw) < 4:
        return None
    if value_type == "f32":
        return struct.unpack("<f", raw)[0]
    return struct.unpack("<i", raw)[0]


def is_coord_outlier(prev, curr, max_jump=120):
    if prev is None or curr is None:
        return False
    dx = abs(curr[0] - prev[0])
    dy = abs(curr[1] - prev[1])
    return dx > max_jump or dy > max_jump


def coord_value_variants(coord):
    c = int(coord)
    variants = []
    for s in (1, 10, 100):
        variants.append(("i32", c * s, s))
        variants.append(("f32", float(c * s), s))
    return variants


def value_matches_coord(value, value_type, coord):
    if value is None:
        return False
    c = int(coord)
    if value_type == "i32":
        iv = int(value)
        for s in (1, 10, 100):
            if abs(iv - (c * s)) <= max(1, s // 2):
                return True
        return False
    fv = float(value)
    for s in (1, 10, 100):
        if abs(fv - float(c * s)) <= 0.5:
            return True
    return False


def choose_scan_module(modules, scan_module_name):
    chosen = None
    target_name = scan_module_name.strip().lower()
    if target_name:
        for m in modules:
            if m["name"].lower() == target_name:
                chosen = m
                break
        if chosen is None:
            raise RuntimeError(f"Khong tim thay module --scan-module={scan_module_name}")
        return chosen

    for m in modules:
        if m["name"].lower().endswith(".exe"):
            return m
    if modules:
        return modules[0]
    raise RuntimeError("Khong co module nao de scan")


def avg_delta(objects_a, objects_b):
    n = min(len(objects_a), len(objects_b))
    if n == 0:
        return 0.0
    total = 0.0
    for i in range(n):
        dx = objects_b[i][0] - objects_a[i][0]
        dy = objects_b[i][1] - objects_a[i][1]
        total += (dx * dx + dy * dy) ** 0.5
    return total / n


def calibrate_candidates(process_handle, args, pid, chosen, candidates):
    best = candidates[: max(3, args.calib_top)]
    print(f"tim_thay    : {len(candidates)} candidates, calib top {len(best)}")
    print("Chuan hoa tu dong:")
    print(f"  1) Dung yen {args.calib_idle_seconds:.1f}s...")
    time.sleep(max(0.3, args.calib_idle_seconds))
    base_snapshots = []
    for c in best:
        objs = read_entities_at(
            process_handle=process_handle,
            addr=c["addr"],
            stride=c["stride"],
            x_off=c["x_off"],
            y_off=c["y_off"],
            max_objects=max(6, args.show_objects),
            coord_min=args.coord_min,
            coord_max=args.coord_max,
        )
        base_snapshots.append(objs)

    print(f"  2) Di chuyen ro trong {args.calib_move_seconds:.1f}s...")
    time.sleep(max(0.3, args.calib_move_seconds))
    moved_snapshots = []
    for c in best:
        objs = read_entities_at(
            process_handle=process_handle,
            addr=c["addr"],
            stride=c["stride"],
            x_off=c["x_off"],
            y_off=c["y_off"],
            max_objects=max(6, args.show_objects),
            coord_min=args.coord_min,
            coord_max=args.coord_max,
        )
        moved_snapshots.append(objs)

    scored = []
    for i, c in enumerate(best):
        d = avg_delta(base_snapshots[i], moved_snapshots[i])
        n = min(len(base_snapshots[i]), len(moved_snapshots[i]))
        score = d * (1.0 + min(10, n) * 0.1)
        scored.append((score, d, n, c))
    scored.sort(key=lambda x: x[0], reverse=True)

    print("\nKet qua cham diem calibration:")
    for rank, (score, d, n, c) in enumerate(scored[:5], start=1):
        print(
            f"[{rank}] score={score:.2f} delta={d:.2f} n={n} "
            f"addr=0x{c['addr']:X} stride={c['stride']} x_off={c['x_off']} y_off={c['y_off']}"
        )

    top_score, top_delta, top_n, winner = scored[0]
    if top_n < 3 or top_delta < 0.15:
        print("Canh bao: bien thien thap, co the ban chua di chuyen du xa. Thu lai --calibrate.")
        return None

    profile = {
        "title": args.title,
        "pid_at_calib": pid,
        "scan_module": chosen["name"],
        "module_base_at_calib": chosen["base"],
        "module_size": chosen["size"],
        "entity": {
            "addr": winner["addr"],
            "stride": winner["stride"],
            "x_off": winner["x_off"],
            "y_off": winner["y_off"],
        },
        "coord_min": args.coord_min,
        "coord_max": args.coord_max,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    os.makedirs(os.path.dirname(args.profile_path), exist_ok=True)
    with open(args.profile_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2, ensure_ascii=True)

    print(f"\nDa luu profile: {args.profile_path}")
    print(
        "Chay nhanh lan sau:\n"
        f"python.exe read_memory.py --title \"{args.title}\" --use-profile --watch-entities"
    )
    return profile


def parse_args():
    parser = argparse.ArgumentParser(description="Read process memory from a window title (read-only).")
    parser.add_argument("--title", required=True, help="Exact window title")
    parser.add_argument(
        "--address",
        default="0x0",
        help="Base address (hex like 0x1234 or decimal). Not needed with --probe-only.",
    )
    parser.add_argument(
        "--offsets",
        default="",
        help="Pointer chain offsets separated by commas, e.g. 0x10,0x20,0x8",
    )
    parser.add_argument(
        "--ptr-size",
        type=int,
        default=8,
        choices=[4, 8],
        help="Pointer size for chain dereference (default 8)",
    )
    parser.add_argument(
        "--type",
        default="u32",
        choices=["u32", "i32", "u64", "i64", "f32", "f64", "bytes"],
        help="Value type to decode",
    )
    parser.add_argument(
        "--size",
        type=int,
        default=None,
        help="Number of bytes to read (default follows --type)",
    )
    parser.add_argument(
        "--probe-only",
        action="store_true",
        help="Only verify window->pid->OpenProcess; do not read memory yet.",
    )
    parser.add_argument(
        "--list-modules",
        action="store_true",
        help="List loaded modules (name, base, size) and exit.",
    )
    parser.add_argument(
        "--module",
        default="",
        help="Resolve base address from module name (ex: windy.exe).",
    )
    parser.add_argument(
        "--module-offset",
        default="0x0",
        help="Offset added to --module base before pointer chain (hex/decimal).",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Read repeatedly in a loop until Ctrl+C.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.20,
        help="Polling interval (seconds) for --watch.",
    )
    parser.add_argument(
        "--auto-entities",
        action="store_true",
        help="Auto-discover entity-like arrays and print object coordinates.",
    )
    parser.add_argument(
        "--scan-module",
        default="",
        help="Module to scan for auto entities (default: first *.exe module).",
    )
    parser.add_argument(
        "--max-scan-mb",
        type=int,
        default=64,
        help="Max size scanned inside selected module for --auto-entities.",
    )
    parser.add_argument(
        "--entity-strides",
        default="16,20,24,32,40",
        help="Candidate struct strides for auto scan.",
    )
    parser.add_argument(
        "--min-objects",
        type=int,
        default=6,
        help="Minimum consecutive objects to accept an entity candidate.",
    )
    parser.add_argument(
        "--coord-min",
        type=float,
        default=-20000.0,
        help="Minimum plausible coordinate value.",
    )
    parser.add_argument(
        "--coord-max",
        type=float,
        default=20000.0,
        help="Maximum plausible coordinate value.",
    )
    parser.add_argument(
        "--show-objects",
        type=int,
        default=12,
        help="How many objects to display per candidate.",
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Interactive calibration: move character once to pick best entity candidate.",
    )
    parser.add_argument(
        "--calib-top",
        type=int,
        default=8,
        help="How many top candidates to score during calibration.",
    )
    parser.add_argument(
        "--profile-path",
        default="./backup/entity_profile.json",
        help="Path to save/load calibrated entity profile.",
    )
    parser.add_argument(
        "--calib-idle-seconds",
        type=float,
        default=2.5,
        help="Seconds to wait while standing still before movement sample.",
    )
    parser.add_argument(
        "--calib-move-seconds",
        type=float,
        default=3.0,
        help="Seconds to wait while you move before second sample.",
    )
    parser.add_argument(
        "--use-profile",
        action="store_true",
        help="Load calibrated profile and skip auto scan.",
    )
    parser.add_argument(
        "--watch-entities",
        action="store_true",
        help="Print objects continuously when using --use-profile.",
    )
    parser.add_argument(
        "--find-player-coord",
        action="store_true",
        help="Find memory addresses that track player HUD coordinates.",
    )
    parser.add_argument(
        "--coord-type",
        choices=["f32", "i32"],
        default="f32",
        help="Data type to search for HUD coordinates in memory.",
    )
    parser.add_argument(
        "--coord-samples",
        type=int,
        default=4,
        help="How many HUD coordinate samples to collect for narrowing.",
    )
    return parser.parse_args()


class MODULEINFO(ctypes.Structure):
    _fields_ = [
        ("lpBaseOfDll", ctypes.c_void_p),
        ("SizeOfImage", ctypes.c_uint32),
        ("EntryPoint", ctypes.c_void_p),
    ]


def main():
    args = parse_args()

    hwnd = get_hwnd_from_title(args.title)
    if hwnd == 0:
        print(f"Khong tim thay cua so: {args.title}")
        return

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    if pid == 0:
        print("Khong lay duoc pid tu cua so")
        return

    base_addr = parse_int(args.address)
    offsets = parse_offsets(args.offsets)

    process = None
    try:
        process = open_process_for_read(pid)
        if args.probe_only:
            print(f"title      : {args.title}")
            print(f"hwnd       : 0x{hwnd:X}")
            print(f"pid        : {pid}")
            print("open        : OK (PROCESS_QUERY_INFORMATION | PROCESS_VM_READ)")
            return

        if args.list_modules:
            modules = list_process_modules(process)
            print(f"title      : {args.title}")
            print(f"pid        : {pid}")
            print(f"modules    : {len(modules)}")
            for module in modules:
                print(
                    f"- {module['name']:<28} base=0x{module['base']:X} "
                    f"size=0x{module['size']:X}"
                )
            return

        if args.find_player_coord:
            modules = list_process_modules(process)
            chosen = choose_scan_module(modules, args.scan_module)
            print(f"title      : {args.title}")
            print(f"pid        : {pid}")
            print(f"scan_module: {chosen['name']}")
            print("coord_type : auto(i32/f32, scale x1/x10/x100)")
            print("Dang lay mau HUD coordinate... (ban nen di chuyen nhe trong qua trinh nay)")

            samples = []
            attempts = 0
            max_attempts = max(6, args.coord_samples * 4)
            while len(samples) < max(2, args.coord_samples) and attempts < max_attempts:
                attempts += 1
                coord = read_coord_from_window(hwnd)
                if coord is None:
                    print(f"sample[{attempts}] = OCR fail")
                    time.sleep(max(0.15, args.interval))
                    continue
                prev = samples[-1] if samples else None
                if is_coord_outlier(prev, coord):
                    print(f"sample[{attempts}] = {coord} (bo qua outlier)")
                    time.sleep(max(0.15, args.interval))
                    continue
                samples.append(coord)
                print(f"sample[{attempts}] = {coord}")
                time.sleep(max(0.15, args.interval))

            if len(samples) < 2:
                raise RuntimeError("Khong doc duoc du sample HUD coordinate, hay dam bao HUD hien ro toa do.")

            # Keep last samples to reduce stale values.
            samples = samples[-max(2, min(6, args.coord_samples)) :]
            x0, y0 = samples[0]
            print(f"Quet lan dau voi X={x0}, Y={y0} ...")
            x_candidates = set()
            y_candidates = set()
            for vt, vv, _ in coord_value_variants(x0):
                x_candidates.update(
                    scan_coord_candidates_in_module(
                        process_handle=process,
                        module_base=chosen["base"],
                        module_size=chosen["size"],
                        target=vv,
                        value_type=vt,
                        max_scan_mb=max(8, args.max_scan_mb),
                    )
                )
            for vt, vv, _ in coord_value_variants(y0):
                y_candidates.update(
                    scan_coord_candidates_in_module(
                        process_handle=process,
                        module_base=chosen["base"],
                        module_size=chosen["size"],
                        target=vv,
                        value_type=vt,
                        max_scan_mb=max(8, args.max_scan_mb),
                    )
                )

            if not x_candidates or not y_candidates:
                print("Khong co candidate tu sample dau. Thu tang --max-scan-mb hoac mo map khac.")
                return

            print(f"X candidates: {len(x_candidates)} | Y candidates: {len(y_candidates)}")
            for sx, sy in samples[1:]:
                keep_x = set()
                keep_y = set()
                for addr in x_candidates:
                    vi = read_value_at(process, addr, "i32")
                    vf = read_value_at(process, addr, "f32")
                    if value_matches_coord(vi, "i32", sx) or value_matches_coord(vf, "f32", sx):
                        keep_x.add(addr)
                for addr in y_candidates:
                    vi = read_value_at(process, addr, "i32")
                    vf = read_value_at(process, addr, "f32")
                    if value_matches_coord(vi, "i32", sy) or value_matches_coord(vf, "f32", sy):
                        keep_y.add(addr)
                x_candidates = keep_x
                y_candidates = keep_y
                print(f"Sau sample ({sx},{sy}) -> X:{len(x_candidates)} Y:{len(y_candidates)}")
                if not x_candidates or not y_candidates:
                    break

            if not x_candidates or not y_candidates:
                print("Da ve 0 candidate. Thu tang --coord-samples, chuyen --coord-type i32, hoac di chuyen ro hon.")
                return

            # Pair by nearby addresses (common layout x,y adjacent or within a small struct).
            pairs = []
            for xa in x_candidates:
                for ya in y_candidates:
                    dist = abs(ya - xa)
                    if dist <= 0x40 and xa != ya:
                        pairs.append((dist, xa, ya))
            pairs.sort(key=lambda t: t[0])

            print("\nTop dia chi toa do player candidate:")
            shown = 0
            for dist, xa, ya in pairs[:20]:
                xvi = read_value_at(process, xa, "i32")
                xvf = read_value_at(process, xa, "f32")
                yvi = read_value_at(process, ya, "i32")
                yvf = read_value_at(process, ya, "f32")
                print(
                    f"- X@0x{xa:X} i32={xvi} f32={xvf} | "
                    f"Y@0x{ya:X} i32={yvi} f32={yvf} | delta=0x{dist:X}"
                )
                shown += 1
                if shown >= 10:
                    break

            if shown == 0:
                print("Co candidate rieng le nhung chua ghep duoc cap X/Y gan nhau.")
                print(f"X first: {[hex(v) for v in list(sorted(x_candidates))[:5]]}")
                print(f"Y first: {[hex(v) for v in list(sorted(y_candidates))[:5]]}")
            return

        if args.use_profile:
            if not os.path.isfile(args.profile_path):
                raise RuntimeError(
                    f"Khong tim thay profile: {args.profile_path}. Hay chay --auto-entities --calibrate truoc."
                )
            with open(args.profile_path, "r", encoding="utf-8") as f:
                profile = json.load(f)

            entity = profile.get("entity") or {}
            addr = int(entity.get("addr", 0))
            stride = int(entity.get("stride", 0))
            x_off = int(entity.get("x_off", 0))
            y_off = int(entity.get("y_off", 0))
            if addr == 0 or stride <= 0:
                raise RuntimeError("Profile khong hop le: thieu addr/stride")

            coord_min = float(profile.get("coord_min", args.coord_min))
            coord_max = float(profile.get("coord_max", args.coord_max))
            print(f"title      : {args.title}")
            print(f"pid        : {pid}")
            print(f"profile    : {args.profile_path}")
            print(f"entity_ptr : 0x{addr:X}")
            print(f"stride     : {stride}  x_off={x_off} y_off={y_off}")

            def print_entity_snapshot():
                objs = read_entities_at(
                    process_handle=process,
                    addr=addr,
                    stride=stride,
                    x_off=x_off,
                    y_off=y_off,
                    max_objects=max(1, args.show_objects),
                    coord_min=coord_min,
                    coord_max=coord_max,
                )
                if not objs:
                    print("empty")
                    return
                preview = ", ".join([f"({x:.1f},{y:.1f})" for x, y in objs[: args.show_objects]])
                print(f"n={len(objs)} {preview}")

            if args.watch_entities:
                print("watch_entities: ON (Ctrl+C de dung)")
                while True:
                    ts = time.strftime("%H:%M:%S")
                    print(f"[{ts}] ", end="")
                    print_entity_snapshot()
                    time.sleep(max(0.05, args.interval))
            else:
                print_entity_snapshot()
            return

        if args.auto_entities:
            modules = list_process_modules(process)
            chosen = choose_scan_module(modules, args.scan_module)

            strides = parse_int_list(args.entity_strides)
            if not strides:
                strides = [16, 20, 24, 32, 40]

            print(f"title      : {args.title}")
            print(f"pid        : {pid}")
            print(f"scan_module: {chosen['name']}")
            print(f"module_base: 0x{chosen['base']:X}")
            print(f"module_size: 0x{chosen['size']:X}")
            print("Dang auto-discover entity candidates...")

            candidates = discover_entity_candidates(
                process_handle=process,
                module_base=chosen["base"],
                module_size=chosen["size"],
                max_scan_mb=max(8, args.max_scan_mb),
                strides=strides,
                min_objects=max(3, args.min_objects),
                coord_min=args.coord_min,
                coord_max=args.coord_max,
            )

            if not candidates:
                print("Khong tim thay candidate nao. Thu tang --max-scan-mb hoac mo map co nhieu object.")
                return

            if args.calibrate:
                calibrate_candidates(
                    process_handle=process,
                    args=args,
                    pid=pid,
                    chosen=chosen,
                    candidates=candidates,
                )
                return

            best = candidates[:5]
            print(f"tim_thay    : {len(candidates)} candidates, hien thi top {len(best)}")
            for idx, c in enumerate(best, start=1):
                print(
                    f"[{idx}] addr=0x{c['addr']:X} stride={c['stride']} "
                    f"x_off={c['x_off']} y_off={c['y_off']} count~{c['count']} "
                    f"spread=({c.get('spread_x', 0.0):.1f},{c.get('spread_y', 0.0):.1f})"
                )

            print("Dang theo doi realtime cac candidate top...")
            while True:
                ts = time.strftime("%H:%M:%S")
                print(f"\n[{ts}] snapshot")
                for idx, c in enumerate(best, start=1):
                    objs = read_entities_at(
                        process_handle=process,
                        addr=c["addr"],
                        stride=c["stride"],
                        x_off=c["x_off"],
                        y_off=c["y_off"],
                        max_objects=max(1, args.show_objects),
                        coord_min=args.coord_min,
                        coord_max=args.coord_max,
                    )
                    if not objs:
                        print(f"  [{idx}] empty")
                        continue
                    preview = ", ".join([f"({x:.1f},{y:.1f})" for x, y in objs[: args.show_objects]])
                    print(f"  [{idx}] n={len(objs)} {preview}")
                time.sleep(max(0.05, args.interval))

        if args.module.strip():
            module_base, module_info = find_module_base(process, args.module)
            module_offset = parse_int(args.module_offset)
            base_addr = module_base + module_offset
            print(f"module     : {module_info['name']}")
            print(f"module_base: 0x{module_base:X}")
            print(f"mod_offset : 0x{module_offset:X}")

        def read_once():
            final_addr = resolve_pointer_chain(process, base_addr, offsets, args.ptr_size)

            n = type_size(args.type, args.size)
            raw = read_bytes(process, final_addr, n)
            if len(raw) < n:
                print(f"Doc duoc {len(raw)}/{n} byte tai 0x{final_addr:X}")
                return None

            value = decode_value(raw, args.type)
            return final_addr, value

        print(f"title      : {args.title}")
        print(f"pid        : {pid}")
        print(f"base       : 0x{base_addr:X}")
        print(f"offsets    : {offsets}")
        print(f"type       : {args.type}")

        if args.watch:
            print("watch      : ON (Ctrl+C de dung)")
            while True:
                result = read_once()
                if result is not None:
                    final_addr, value = result
                    print(f"final=0x{final_addr:X} value={value}")
                time_sleep = max(0.03, args.interval)
                ctypes.windll.kernel32.Sleep(int(time_sleep * 1000))
        else:
            result = read_once()
            if result is None:
                return
            final_addr, value = result
            print(f"final_addr : 0x{final_addr:X}")
            print(f"value      : {value}")

    except Exception as ex:
        print(f"Loi: {ex}")
    finally:
        if process:
            close_handle(process)


if __name__ == "__main__":
    main()
