import argparse
import ctypes
import json
import os
import struct
import time
import unicodedata

import win32gui
import win32process

import autoUtils
import read_memory


PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PAGE_EXECUTE_READWRITE = 0x40


def open_process_for_rw(pid):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION
    handle = kernel32.OpenProcess(access, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        raise RuntimeError(f"OpenProcess RW failed for pid={pid}, error={err}")
    return handle


def write_bytes(process_handle, address, data):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    written = ctypes.c_size_t(0)
    ok = kernel32.WriteProcessMemory(
        process_handle,
        ctypes.c_void_p(address),
        data,
        len(data),
        ctypes.byref(written),
    )
    if ok and written.value == len(data):
        return

    # Fallback: make page writable temporarily.
    old_protect = ctypes.c_uint32(0)
    ok_protect = kernel32.VirtualProtectEx(
        ctypes.c_void_p(process_handle),
        ctypes.c_void_p(address),
        len(data),
        PAGE_EXECUTE_READWRITE,
        ctypes.byref(old_protect),
    )
    if not ok_protect:
        err = ctypes.get_last_error()
        raise RuntimeError(f"WriteProcessMemory failed at 0x{address:X}, error={err}")

    try:
        written2 = ctypes.c_size_t(0)
        ok2 = kernel32.WriteProcessMemory(
            process_handle,
            ctypes.c_void_p(address),
            data,
            len(data),
            ctypes.byref(written2),
        )
        if not ok2 or written2.value != len(data):
            err = ctypes.get_last_error()
            raise RuntimeError(f"WriteProcessMemory failed at 0x{address:X}, error={err}")
    finally:
        restore = ctypes.c_uint32(0)
        kernel32.VirtualProtectEx(
            ctypes.c_void_p(process_handle),
            ctypes.c_void_p(address),
            len(data),
            old_protect.value,
            ctypes.byref(restore),
        )


def read_numeric(process_handle, address, value_type):
    raw = read_memory.read_bytes(process_handle, address, 4)
    if len(raw) < 4:
        return None
    if value_type == "i32":
        return struct.unpack("<i", raw)[0]
    if value_type == "f32":
        return struct.unpack("<f", raw)[0]
    raise ValueError("value_type must be i32 or f32")


def write_numeric(process_handle, address, value, value_type):
    if value_type == "i32":
        payload = struct.pack("<i", int(value))
    elif value_type == "f32":
        payload = struct.pack("<f", float(value))
    else:
        raise ValueError("value_type must be i32 or f32")
    write_bytes(process_handle, address, payload)


def parse_args():
    parser = argparse.ArgumentParser(description="Teleport player to memory object coordinates")
    parser.add_argument("--title", required=True, help="Exact game window title")
    parser.add_argument("--scan-module", default="", help="Module to scan for object candidates")
    parser.add_argument("--max-scan-mb", type=int, default=24, help="Scan size in MB for auto object discovery")
    parser.add_argument("--coord-min", type=float, default=1.0, help="Min object coord")
    parser.add_argument("--coord-max", type=float, default=5000.0, help="Max object coord")
    parser.add_argument("--min-objects", type=int, default=5, help="Min object count in candidate")
    parser.add_argument("--show-objects", type=int, default=40, help="Max objects to read from candidate")
    parser.add_argument("--candidate-index", type=int, default=1, help="1-based candidate ranking index")
    parser.add_argument("--entity-addr", default="", help="Fixed entity list addr, ex: 0x11A80C0")
    parser.add_argument("--entity-stride", type=int, default=16, help="Entity stride")
    parser.add_argument("--entity-x-off", type=int, default=0, help="Entity X field offset")
    parser.add_argument("--entity-y-off", type=int, default=4, help="Entity Y field offset")
    parser.add_argument("--player-x-address", default="", help="Player X address")
    parser.add_argument("--player-y-address", default="", help="Player Y address")
    parser.add_argument("--player-type", choices=["i32", "f32"], default="i32", help="Player coord memory type")
    parser.add_argument("--scale", type=int, default=1, help="Scale factor when writing player coords (1/10/100)")
    parser.add_argument("--target-index", type=int, default=0, help="Object index to teleport to (0-based)")
    parser.add_argument("--map-info", default="./resources/IconPet/MapInfo.json", help="Path MapInfo.json")
    parser.add_argument("--map-name", default="", help="Ten map trong MapInfo")
    parser.add_argument("--pet-name", default="", help="Ten pet trong map de suy ra target-index")
    parser.add_argument("--target-x", type=float, default=None, help="Pick object nearest to this map X")
    parser.add_argument("--target-y", type=float, default=None, help="Pick object nearest to this map Y")
    parser.add_argument("--direct-x", type=float, default=None, help="Direct teleport X (skip object selection)")
    parser.add_argument("--direct-y", type=float, default=None, help="Direct teleport Y (skip object selection)")
    parser.add_argument("--nearest", action="store_true", help="Teleport to nearest object (needs player x/y addr)")
    parser.add_argument("--print-objects", action="store_true", help="Print discovered objects with indices")
    parser.add_argument(
        "--broadcast-from-hud",
        action="store_true",
        help="Auto-discover and write multiple player coord candidate pairs from current HUD value",
    )
    parser.add_argument("--broadcast-limit", type=int, default=12, help="Max candidate pairs to broadcast-write")
    parser.add_argument("--dry-run", action="store_true", help="Do not write memory, only print target")
    return parser.parse_args()


def _normalize_text(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = "".join(ch for ch in text.lower() if ch.isalnum())
    return text


def _resolve_pet_index_from_mapinfo(map_info_path, map_name, pet_name):
    if not map_name or not pet_name:
        return None
    if not os.path.isfile(map_info_path):
        raise FileNotFoundError(f"Khong tim thay map info: {map_info_path}")

    with open(map_info_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    map_norm = _normalize_text(map_name)
    pet_norm = _normalize_text(pet_name)

    selected = None
    for k, v in data.items():
        if _normalize_text(k) == map_norm:
            selected = list(v)
            break
    if selected is None:
        raise KeyError(f"Khong tim thay map trong MapInfo: {map_name}")

    for idx, name in enumerate(selected):
        if pet_norm == _normalize_text(name):
            return idx

    for idx, name in enumerate(selected):
        if pet_norm in _normalize_text(name):
            return idx

    raise KeyError(f"Khong tim thay pet '{pet_name}' trong map '{map_name}'")


def discover_player_pairs_from_hud(process, hwnd, module_base, module_size, max_scan_mb, limit):
    hud = read_memory.read_coord_from_window(hwnd)
    if hud is None:
        return []
    x0, y0 = hud
    x_candidates = set()
    y_candidates = set()
    for vt in ("i32", "f32"):
        for sc in (1, 10, 100):
            x_candidates.update(
                read_memory.scan_coord_candidates_in_module(
                    process_handle=process,
                    module_base=module_base,
                    module_size=module_size,
                    target=(x0 * sc),
                    value_type=vt,
                    max_scan_mb=max(8, max_scan_mb),
                )
            )
            y_candidates.update(
                read_memory.scan_coord_candidates_in_module(
                    process_handle=process,
                    module_base=module_base,
                    module_size=module_size,
                    target=(y0 * sc),
                    value_type=vt,
                    max_scan_mb=max(8, max_scan_mb),
                )
            )

    pairs = []
    for xa in x_candidates:
        for ya in y_candidates:
            if xa == ya:
                continue
            dist = abs(xa - ya)
            if dist <= 0x80:
                pairs.append((dist, xa, ya))
    pairs.sort(key=lambda t: t[0])
    out = []
    for _, xa, ya in pairs:
        out.append((xa, ya))
        if len(out) >= max(1, limit):
            break
    return out


def main():
    args = parse_args()
    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        print(f"Khong tim thay cua so: {args.title}")
        return

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    process = open_process_for_rw(pid)
    try:
        entity_addr = 0
        if args.entity_addr.strip():
            entity_addr = int(args.entity_addr, 16) if args.entity_addr.lower().startswith("0x") else int(args.entity_addr)
            print(f"Dung entity addr co dinh: 0x{entity_addr:X}")
        else:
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
                print("Khong tim thay object candidate.")
                return
            idx = max(1, args.candidate_index) - 1
            idx = min(idx, len(candidates) - 1)
            chosen_cand = candidates[idx]
            entity_addr = chosen_cand["addr"]
            if args.entity_stride == 16 and args.entity_x_off == 0 and args.entity_y_off == 4:
                # Keep defaults from best candidate when user didn't override.
                args.entity_stride = chosen_cand["stride"]
                args.entity_x_off = chosen_cand["x_off"]
                args.entity_y_off = chosen_cand["y_off"]
            print(
                f"Auto candidate[{idx+1}] addr=0x{entity_addr:X} "
                f"stride={args.entity_stride} x_off={args.entity_x_off} y_off={args.entity_y_off}"
            )

        objects = read_memory.read_entities_at(
            process_handle=process,
            addr=entity_addr,
            stride=args.entity_stride,
            x_off=args.entity_x_off,
            y_off=args.entity_y_off,
            max_objects=max(1, args.show_objects),
            coord_min=args.coord_min,
            coord_max=args.coord_max,
        )
        if not objects:
            print("Khong doc duoc object nao tu entity candidate.")
            return

        if args.direct_x is not None and args.direct_y is not None:
            tx = float(args.direct_x)
            ty = float(args.direct_y)
            print(f"Direct target = ({tx:.2f}, {ty:.2f})")
        else:
            target_i = args.target_index
            pet_idx = _resolve_pet_index_from_mapinfo(args.map_info, args.map_name.strip(), args.pet_name.strip())
            if pet_idx is not None:
                target_i = pet_idx
                print(f"Map/Pet -> object[{target_i}] tu {args.map_name} / {args.pet_name}")

            if args.print_objects:
                for i, (ox, oy) in enumerate(objects):
                    print(f"[{i}] ({ox:.2f}, {oy:.2f})")

            if args.target_x is not None and args.target_y is not None:
                tx0 = float(args.target_x)
                ty0 = float(args.target_y)
                best_dist = None
                best_idx = 0
                for i, (ox, oy) in enumerate(objects):
                    d2 = (ox - tx0) ** 2 + (oy - ty0) ** 2
                    if best_dist is None or d2 < best_dist:
                        best_dist = d2
                        best_idx = i
                target_i = best_idx
                print(f"Chon theo target coord ({tx0:.2f},{ty0:.2f}) -> object[{target_i}]")

            if args.nearest:
                if not args.player_x_address or not args.player_y_address:
                    raise RuntimeError("--nearest can --player-x-address va --player-y-address")
                px_addr = int(args.player_x_address, 16) if args.player_x_address.lower().startswith("0x") else int(args.player_x_address)
                py_addr = int(args.player_y_address, 16) if args.player_y_address.lower().startswith("0x") else int(args.player_y_address)
                px = read_numeric(process, px_addr, args.player_type)
                py = read_numeric(process, py_addr, args.player_type)
                if px is None or py is None:
                    raise RuntimeError("Khong doc duoc player x/y")
                if args.scale != 0:
                    px_norm = float(px) / float(args.scale)
                    py_norm = float(py) / float(args.scale)
                else:
                    px_norm = float(px)
                    py_norm = float(py)
                best_dist = None
                best_idx = 0
                for i, (ox, oy) in enumerate(objects):
                    d2 = (ox - px_norm) ** 2 + (oy - py_norm) ** 2
                    if best_dist is None or d2 < best_dist:
                        best_dist = d2
                        best_idx = i
                target_i = best_idx

            if target_i < 0 or target_i >= len(objects):
                print(f"target-index ngoai pham vi: {target_i}, objects={len(objects)}")
                return

            tx, ty = objects[target_i]
            print(f"Object count: {len(objects)}")
            print(f"Target object[{target_i}] = ({tx:.2f}, {ty:.2f})")

        if not args.player_x_address or not args.player_y_address:
            print("Chua co player x/y address, chi in target object (khong teleport).")
            return

        px_addr = int(args.player_x_address, 16) if args.player_x_address.lower().startswith("0x") else int(args.player_x_address)
        py_addr = int(args.player_y_address, 16) if args.player_y_address.lower().startswith("0x") else int(args.player_y_address)
        wx = tx * float(args.scale)
        wy = ty * float(args.scale)
        print(f"Write target -> X={wx:.2f}, Y={wy:.2f} ({args.player_type}, scale={args.scale})")

        if args.dry_run:
            print("dry-run: khong ghi memory.")
            return

        write_numeric(process, px_addr, wx, args.player_type)
        write_numeric(process, py_addr, wy, args.player_type)

        if args.broadcast_from_hud:
            modules = read_memory.list_process_modules(process)
            chosen = read_memory.choose_scan_module(modules, args.scan_module)
            pairs = discover_player_pairs_from_hud(
                process=process,
                hwnd=hwnd,
                module_base=chosen["base"],
                module_size=chosen["size"],
                max_scan_mb=args.max_scan_mb,
                limit=args.broadcast_limit,
            )
            print(f"broadcast pairs: {len(pairs)}")
            for xa, ya in pairs:
                try:
                    write_numeric(process, xa, wx, "i32")
                    write_numeric(process, ya, wy, "i32")
                except Exception:
                    pass
            # Write once more to user-provided addresses after broadcast.
            time.sleep(0.03)
            write_numeric(process, px_addr, wx, args.player_type)
            write_numeric(process, py_addr, wy, args.player_type)
        print("Teleport write xong.")

    finally:
        read_memory.close_handle(process)


if __name__ == "__main__":
    main()
