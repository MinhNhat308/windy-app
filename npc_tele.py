"""
Tele toi NPC co dinh (BMx Data1/1.txt) — CHI ghi process memory.
Khong click chuot, khong PostMessage click UI/world map.
"""

from __future__ import annotations

import argparse
import time

import autoUtils
from npc_data import find_npc, load_npc_data
from tele_memory import read_bmx_xy, tele_memory_write


def parse_args():
    p = argparse.ArgumentParser(
        description="Tele NPC (1.txt) — chi ghi RAM, khong click UI"
    )
    p.add_argument("--title", required=True)
    p.add_argument("--map-name", required=True, help="Ten map (cot 1 trong 1.txt)")
    p.add_argument("--npc-name", required=True, help="Ten NPC (cot 4)")
    p.add_argument(
        "--data",
        default="",
        help="Duong dan 1.txt (mac dinh: VPT/Anh/System/Data1/1.txt hoac resources/npc_data/1.txt)",
    )
    p.add_argument("--list", action="store_true", help="Liệt kê NPC trên map")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--burst", type=int, default=120, help="So lan ghi BMx pointer")
    p.add_argument(
        "--no-flash-pairs",
        action="store_true",
        help="Chi ghi BMx pointer, khong quet cap addr Flash",
    )
    return p.parse_args()


def main():
    args = parse_args()
    rows, src = load_npc_data(args.data)
    if not rows:
        raise SystemExit(
            "Khong tim thay file NPC (1.txt). "
            "Copy tu VPT day du: Anh/System/Data1/1.txt -> "
            "resources/npc_data/1.txt hoac dat VPT_ROOT."
        )
    print("NPC data:", src)

    map_norm = args.map_name.strip()
    if args.list:
        from teleport_to_objects import _normalize_text

        for r in rows:
            if _normalize_text(r.map_name) == _normalize_text(map_norm):
                print(f"  {r.npc_name}\t{r.x}\t{r.y}")
        return

    hit = find_npc(rows, map_norm, args.npc_name)
    if not hit:
        raise SystemExit(
            f"Khong tim thay NPC '{args.npc_name}' (map '{args.map_name}'). "
            "Thu --list hoac kiem tra ten trong file."
        )
    print(f"NPC: {hit.map_name} / {hit.npc_name} -> ({hit.x}, {hit.y})")

    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0:
        raise SystemExit(f"Khong tim thay cua so: {args.title}")

    if args.dry_run:
        return

    xy0 = read_bmx_xy(hwnd)
    print(f"BMx truoc: ({xy0[0]:.1f}, {xy0[1]:.1f})")

    tele_memory_write(
        hwnd,
        float(hit.x),
        float(hit.y),
        burst_bmx=args.burst,
        use_hud_pairs=not args.no_flash_pairs,
    )

    time.sleep(0.4)
    xy1 = read_bmx_xy(hwnd)
    print(f"BMx sau: ({xy1[0]:.1f}, {xy1[1]:.1f})")
    print(
        "Da ghi memory thuan (khong click). "
        "Neu nhan vat khong nhay: can tim dung addr Flash dieu khien vi tri live "
        "(pointer BMx chi la buffer dich tele)."
    )


if __name__ == "__main__":
    main()