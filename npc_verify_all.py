"""
Quet NPC trong 1.txt: tele sticky -> map_id memory + BMx + screenshot.

Muc tieu: xem file lech he thong hay lech tung dong.
Khong auto-patch (tranh OCR fail). Screenshot de review NPC co gan player khong.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import autoUtils
import cv2
import imgProcess
import pytesseract
import win32process
from npc_data import NpcRow, load_npc_data
from tele_calibrate import tele_with_hard_sticky
from tele_npc_fast import _norm, close_handle, load_map_clicks, open_process_rw, read_map_id
from tele_vpt import bmx_xy
from teleport_to_objects import _normalize_text

HERE = Path(__file__).resolve().parent
NPC_PATH = HERE / "resources" / "npc_data" / "1.txt"
MAP_DATA = HERE / "resources" / "map_data.txt"
OUT_DIR = HERE / "backup" / "npc_verify"
LOG_PATH = HERE / "backup" / "_npc_verify_log.jsonl"
SUMMARY_PATH = HERE / "backup" / "_npc_verify_summary.json"
SHOT_DIR = OUT_DIR / "shots"

pytesseract.pytesseract.tesseract_cmd = str(HERE / "Tesseract-OCR" / "tesseract.exe")

SPAWN = {(100, 100), (200, 100), (100, 200), (200, 200), (50, 50), (80, 80)}


def load_map_ids() -> Dict[str, int]:
    out: Dict[str, int] = {}
    if not MAP_DATA.is_file():
        return out
    for line in MAP_DATA.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        try:
            out[_norm(parts[2])] = int(parts[3])
        except ValueError:
            continue
    return out


def read_hud_xy(hwnd) -> Optional[Tuple[int, int]]:
    """Digit-focused HUD OCR — top-right coords only."""
    screen = imgProcess.captureWindow(hwnd)
    if screen is None:
        return None
    h, w = screen.shape[:2]
    candidates = []
    for x0 in (w - 140, w - 120, w - 160):
        roi = screen[2:32, max(0, x0) : w - 2]
        if roi.size == 0:
            continue
        g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, None, fx=5, fy=5, interpolation=cv2.INTER_CUBIC)
        g = cv2.convertScaleAbs(g, alpha=1.5, beta=15)
        _, inv = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        raw = (
            pytesseract.image_to_string(
                inv, config="--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789,"
            )
            or ""
        )
        for a, b in re.findall(r"(\d{1,3}),(\d{1,3})", raw.replace(" ", "")):
            xi, yi = int(a), int(b)
            if 1 <= xi <= 400 and 1 <= yi <= 400:
                candidates.append((xi, yi))
    if not candidates:
        return None
    # prefer last (rightmost crop often cleanest)
    return candidates[-1]


def append_log(row: dict) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_done() -> set:
    done = set()
    if not LOG_PATH.is_file():
        return done
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("final"):
            done.add(f"{_norm(r.get('map',''))}::{_norm(r.get('npc',''))}")
    return done


def pick_rows(per_map: int, only_map: str, resume: bool) -> List[NpcRow]:
    rows, _ = load_npc_data(str(NPC_PATH))
    clicks = load_map_clicks()
    done = load_done() if resume else set()
    by_map: dict = defaultdict(list)
    for r in rows:
        if only_map and _norm(only_map) not in _norm(r.map_name):
            continue
        if _norm(r.map_name) not in clicks:
            continue
        key = f"{_norm(r.map_name)}::{_norm(r.npc_name)}"
        if key in done:
            continue
        by_map[r.map_name].append(r)
    out: List[NpcRow] = []
    for m in sorted(by_map, key=lambda s: _norm(s)):
        chunk = by_map[m] if per_map <= 0 else by_map[m][:per_map]
        out.extend(chunk)
    return out


def verify_one(hwnd, row: NpcRow, map_ids: dict, *, force_leave: bool, shot_path: Path) -> dict:
    info = tele_with_hard_sticky(
        hwnd, row.npc_name, force_leave=force_leave, map_name=row.map_name
    )
    time.sleep(0.35)
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        mid = read_map_id(handle)
        bx, by = bmx_xy(handle)[:2]
    finally:
        close_handle(handle)

    expect_id = map_ids.get(_norm(row.map_name), -1)
    map_ok = expect_id > 0 and mid == expect_id
    hud = read_hud_xy(hwnd)
    # prefer HUD when present; else BMx
    if hud:
        lx, ly = hud
        src = "hud"
    else:
        lx, ly = int(round(bx)), int(round(by))
        src = "bmx"

    screen = imgProcess.captureWindow(hwnd)
    if screen is not None:
        shot_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(shot_path), screen)

    dx, dy = lx - row.x, ly - row.y
    err = (dx * dx + dy * dy) ** 0.5
    spawn = (lx, ly) in SPAWN or any(
        abs(lx - sx) <= 2 and abs(ly - sy) <= 2 for sx, sy in SPAWN
    )
    sticky_ok = map_ok and err <= 12 and not spawn
    return {
        "npc": row.npc_name,
        "map": row.map_name,
        "target": [row.x, row.y],
        "live_xy": [lx, ly],
        "live_src": src,
        "hud_xy": list(hud) if hud else None,
        "bmx": [bx, by],
        "map_id": mid,
        "expect_map_id": expect_id,
        "map_ok": map_ok,
        "dx": dx,
        "dy": dy,
        "err": round(err, 1),
        "spawn": spawn,
        "sticky_ok": sticky_ok,
        "loaded": info.get("loaded"),
        "ms": info.get("ms"),
        "shot": str(shot_path.name),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="windy")
    ap.add_argument("--per-map", type=int, default=1)
    ap.add_argument("--map", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="Delete prior log")
    args = ap.parse_args()

    if args.fresh and LOG_PATH.is_file():
        LOG_PATH.unlink()

    hwnd = autoUtils.getHandle(args.title)
    if not hwnd:
        raise SystemExit(f"no window: {args.title}")

    map_ids = load_map_ids()
    queue = pick_rows(args.per_map, args.map, args.resume)
    if args.limit > 0:
        queue = queue[: args.limit]
    print(f"QUEUE {len(queue)}  per_map={args.per_map}", flush=True)

    results = []
    cur_map = ""
    t0 = time.time()
    for i, row in enumerate(queue, 1):
        need_leave = bool(cur_map) and _norm(cur_map) == _norm(row.map_name)
        safe = re.sub(r"[^\w]+", "_", f"{row.map_name}_{row.npc_name}")[:60]
        shot = SHOT_DIR / f"{i:03d}_{safe}.png"
        print(
            f"\n[{i}/{len(queue)}] {row.map_name} | {row.npc_name} file={row.x},{row.y} leave={need_leave}",
            flush=True,
        )
        try:
            r = verify_one(hwnd, row, map_ids, force_leave=need_leave, shot_path=shot)
        except Exception as e:
            r = {
                "npc": row.npc_name,
                "map": row.map_name,
                "target": [row.x, row.y],
                "error": str(e),
                "map_ok": False,
                "sticky_ok": False,
                "err": 999,
                "final": True,
            }
            append_log(r)
            results.append(r)
            print(f"  ERR {e}", flush=True)
            continue

        if (not r["map_ok"] or r["spawn"] or r["err"] > 40) and not need_leave:
            print("  retry force-leave", flush=True)
            try:
                r2 = verify_one(hwnd, row, map_ids, force_leave=True, shot_path=shot)
                if r2["map_ok"] and r2["err"] < r["err"]:
                    r2["retried_from"] = {"err": r["err"], "xy": r.get("live_xy")}
                    r = r2
            except Exception as e:
                r["retry_error"] = str(e)

        r["final"] = True
        append_log(r)
        results.append(r)
        if r.get("map_ok"):
            cur_map = row.map_name
        print(
            f"  live={r.get('live_xy')} src={r.get('live_src')} "
            f"map_id={r.get('map_id')}/{r.get('expect_map_id')} "
            f"d=({r.get('dx')},{r.get('dy')}) err={r.get('err')} "
            f"sticky_ok={r.get('sticky_ok')} shot={r.get('shot')}",
            flush=True,
        )

    sticky = [r for r in results if r.get("sticky_ok")]
    mapped = [r for r in results if r.get("map_ok") and not r.get("spawn")]
    dxs = [r["dx"] for r in sticky if r.get("dx") is not None]
    dys = [r["dy"] for r in sticky if r.get("dy") is not None]

    def med(xs):
        return statistics.median(xs) if xs else None

    # Among mapped-but-far: look for shared offset
    far = [r for r in mapped if r.get("err", 0) > 15]
    far_dx = [r["dx"] for r in far]
    far_dy = [r["dy"] for r in far]
    systemic = False
    if len(far) >= 5:
        md_x, md_y = med(far_dx), med(far_dy)
        if md_x is not None and md_y is not None:
            cluster = sum(
                1
                for r in far
                if abs(r["dx"] - md_x) <= 4 and abs(r["dy"] - md_y) <= 4
            )
            systemic = cluster / len(far) >= 0.55 and (abs(md_x) >= 5 or abs(md_y) >= 5)

    summary = {
        "n": len(results),
        "map_ok": sum(1 for r in results if r.get("map_ok")),
        "sticky_ok_err_le_12": len(sticky),
        "far_gt_15_on_right_map": len(far),
        "median_dx_sticky": med(dxs),
        "median_dy_sticky": med(dys),
        "median_dx_far": med(far_dx),
        "median_dy_far": med(far_dy),
        "systemic_offset_suspect": systemic,
        "elapsed_s": int(time.time() - t0),
        "vs_bmx_official": "only 3 intentional patches (Edward/Cammy/Mao)",
    }
    SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n===== SUMMARY =====", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if far:
        print("FAR (right map, err>15):", flush=True)
        for r in sorted(far, key=lambda x: -x["err"])[:20]:
            print(
                f"  {r['map']} | {r['npc']}: file={r['target']} live={r['live_xy']} "
                f"d=({r['dx']},{r['dy']})",
                flush=True,
            )


if __name__ == "__main__":
    main()
