"""
Tele theo danh sach entity trong memory (pet/quai di dong), khong phai NPC co dinh.

NPC dung cho tren map -> npc_tele.py + resources/npc_data/1.txt (BMx Data1).
Pet theo index map -> --map-name + MapInfo.json (IconPet).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from typing import List, Optional, Tuple

import autoUtils
import read_memory
import win32process
from tele_bmx_exact import (
    MY_POINTER,
    OFFSET_TOADO_X,
    OFFSET_TOADO_Y,
    close_handle,
    open_process_rw,
    write_f64,
)
from teleport_to_objects import (
    _normalize_text,
    _resolve_pet_index_from_mapinfo,
    discover_player_pairs_from_hud,
    open_process_for_rw,
    write_numeric,
)

def resolve_map_pet_alias(map_name: str, pet_name: str) -> tuple[str, str]:
    return map_name.strip(), pet_name.strip()


PROFILE_PATH = os.path.join("backup", "entity_tele_profile.json")


def _load_profile():
    if not os.path.isfile(PROFILE_PATH):
        return None
    with open(PROFILE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_profile(data: dict) -> None:
    os.makedirs(os.path.dirname(PROFILE_PATH), exist_ok=True)
    with open(PROFILE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _hud(hwnd) -> Optional[Tuple[float, float]]:
    c = read_memory.read_coord_from_window(hwnd)
    if c is None:
        return None
    return float(c[0]), float(c[1])


def rank_candidates_near_hud(process, hwnd, candidates, coord_min, coord_max, show_objects):
    hud = _hud(hwnd)
    if hud is None:
        return []
    px, py = hud
    scored = []

    for c in candidates[:80]:
        if c.get("spread_x", 0) > 2500 or c.get("spread_y", 0) > 2500:
            continue

        objs = read_memory.read_entities_at(
            process_handle=process,
            addr=c["addr"],
            stride=c["stride"],
            x_off=c["x_off"],
            y_off=c["y_off"],
            max_objects=show_objects,
            coord_min=coord_min,
            coord_max=coord_max,
        )
        if len(objs) < 3:
            continue

        dists = [((ox - px) ** 2 + (oy - py) ** 2) ** 0.5 for ox, oy in objs]
        near = min(dists)
        in_map = sum(1 for ox, oy in objs if coord_min <= ox <= coord_max and coord_min <= oy <= coord_max)
        # Can co ban trong list: phai co it nhat 1 object sat HUD
        if near > 120.0 or in_map < 3:
            continue

        others = sum(1 for d in dists if d > 8.0)
        if others < 2:
            continue

        score = others * 20.0 - near
        scored.append((score, c, objs))

    scored.sort(key=lambda t: t[0], reverse=True)
    return scored


def discover_best_entity_list(process, hwnd, scan_module, max_scan_mb, min_objects, coord_min, coord_max, show_objects):
    prof = _load_profile()
    if prof and prof.get("addr"):
        objs = read_memory.read_entities_at(
            process_handle=process,
            addr=int(prof["addr"]),
            stride=int(prof["stride"]),
            x_off=int(prof["x_off"]),
            y_off=int(prof["y_off"]),
            max_objects=show_objects,
            coord_min=coord_min,
            coord_max=coord_max,
        )
        if len(objs) >= 2:
            ranked = rank_candidates_near_hud(process, hwnd, [prof], coord_min, coord_max, show_objects)
            if ranked:
                return prof, ranked[0][2]

    modules = read_memory.list_process_modules(process)
    chosen = read_memory.choose_scan_module(modules, scan_module)

    def _scan(base, size, label):
        print(f"Scan entities: {label} base=0x{base:X} size=0x{size:X}")
        return read_memory.discover_entity_candidates(
            process_handle=process,
            module_base=base,
            module_size=size,
            max_scan_mb=max_scan_mb,
            strides=[16, 20, 24, 32, 40],
            min_objects=min_objects,
            coord_min=coord_min,
            coord_max=coord_max,
        )

    raw = _scan(chosen["base"], chosen["size"], chosen["name"])
    ranked = rank_candidates_near_hud(process, hwnd, raw, coord_min, coord_max, show_objects)
    if not ranked:
        # Entity arrays thường nằm heap, không chỉ trong Flash20.exe
        raw = _scan(0x10000, min(256 * 1024 * 1024, max(32, max_scan_mb) * 1024 * 1024), "process heap")
    ranked = rank_candidates_near_hud(process, hwnd, raw, coord_min, coord_max, show_objects)
    if not ranked:
        raise RuntimeError(
            "Khong tim thay list NPC gan vi tri ban (HUD). Dang o trong map co quai/pet?"
        )
    _, best, objs = ranked[0]
    _save_profile(best)
    return best, objs


def write_player_to_xy(
    process,
    hwnd,
    tx: float,
    ty: float,
    *,
    scan_module: str,
    max_scan_mb: int,
    burst_bmx: int = 35,
    use_hud_pairs: bool = True,
) -> None:
    if use_hud_pairs:
        modules = read_memory.list_process_modules(process)
        chosen = read_memory.choose_scan_module(modules, scan_module)
        pairs = discover_player_pairs_from_hud(
            process, hwnd, chosen["base"], chosen["size"], max_scan_mb, 16
        )
        for xa, ya in pairs:
            try:
                write_numeric(process, xa, int(round(tx)), "i32")
                write_numeric(process, ya, int(round(ty)), "i32")
            except Exception:
                pass

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        from tele_bmx_exact import resolve_base_pointer, resolve_target_addr

        base = resolve_base_pointer(handle, MY_POINTER, "module")
        xa = resolve_target_addr(handle, base, OFFSET_TOADO_X)
        ya = resolve_target_addr(handle, base, OFFSET_TOADO_Y)
        for _ in range(max(1, burst_bmx)):
            write_f64(handle, xa, tx * 10.0)
            write_f64(handle, ya, ty * 10.0)
            time.sleep(0.02)
    finally:
        close_handle(handle)


def parse_args():
    p = argparse.ArgumentParser(
        description="Tele toi pet/entity theo index trong list memory (khong dung NPC co dinh)"
    )
    p.add_argument("--title", required=True)
    p.add_argument("--target-index", type=int, default=-1, help="0=thuong la ban, 1+ = NPC")
    p.add_argument("--map-name", default="", help="Map trong resources/IconPet/MapInfo.json")
    p.add_argument("--pet-name", default="", help="Ten pet trong MapInfo -> index trong list")
    p.add_argument(
        "--map-info",
        default="./resources/IconPet/MapInfo.json",
        help="Duong dan MapInfo.json",
    )
    p.add_argument("--print-objects", action="store_true")
    p.add_argument("--scan-module", default="")
    p.add_argument("--max-scan-mb", type=int, default=24)
    p.add_argument("--min-objects", type=int, default=4)
    p.add_argument("--coord-min", type=float, default=10.0)
    p.add_argument("--coord-max", type=float, default=5000.0)
    p.add_argument("--show-objects", type=int, default=30)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def main():
    args = parse_args()
    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0:
        raise SystemExit(f"Khong tim thay cua so: {args.title}")

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    process = open_process_for_rw(pid)
    try:
        hud = _hud(hwnd)
        print("HUD:", hud)

        prof, objects = discover_best_entity_list(
            process,
            hwnd,
            args.scan_module,
            args.max_scan_mb,
            args.min_objects,
            args.coord_min,
            args.coord_max,
            args.show_objects,
        )
        print(
            f"Entity list @0x{prof['addr']:X} stride={prof['stride']} "
            f"x_off={prof['x_off']} y_off={prof['y_off']} count~{prof.get('count')}"
        )

        for i, (ox, oy) in enumerate(objects):
            tag = ""
            if hud:
                d = ((ox - hud[0]) ** 2 + (oy - hud[1]) ** 2) ** 0.5
                if d < 5:
                    tag = " [gan ban]"
            print(f"  [{i}] ({ox:.1f}, {oy:.1f}){tag}")

        idx = args.target_index
        if args.map_name.strip() and args.pet_name.strip():
            map_use, pet_use = resolve_map_pet_alias(args.map_name, args.pet_name)
            if map_use != args.map_name.strip() or pet_use != args.pet_name.strip():
                print(f"Alias '{args.pet_name}' -> map '{map_use}', pet '{pet_use}'")
            pet_idx = _resolve_pet_index_from_mapinfo(args.map_info, map_use, pet_use)
            if pet_idx is not None:
                idx = pet_idx
                print(f"MapInfo {map_use} / {pet_use} -> index {idx}")
            if map_use != args.map_name.strip():
                print(
                    "Luu y: dang o map khac MapInfo — can o dung map hoac tele map (BMx) truoc."
                )
        if idx < 0:
            idx = 1 if len(objects) > 1 else 0

        if idx < 0 or idx >= len(objects):
            raise SystemExit(f"target-index {idx} ngoai pham vi (co {len(objects)} object)")

        tx, ty = objects[idx]
        print(f"Tele -> object[{idx}] = ({tx:.1f}, {ty:.1f})")

        if args.dry_run:
            return

        write_player_to_xy(
            process,
            hwnd,
            tx,
            ty,
            scan_module=args.scan_module,
            max_scan_mb=args.max_scan_mb,
        )
        time.sleep(0.5)
        print("HUD after:", _hud(hwnd))
        print("Done.")
    finally:
        read_memory.close_handle(process)


if __name__ == "__main__":
    main()