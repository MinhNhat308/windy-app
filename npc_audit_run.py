"""Teleport-audit every NPC row in resources/npc_data/1.txt.

Each row is a real teleport followed by a verification against the client's own
position state (see tele_verify_core for why the HUD cannot be used here).

Verdicts:
  ok      landed within --radius units of the file coordinate
  near    within 25 units
  moved   landed somewhere else on the right map
  fail    the map never loaded, or no re-sync was observed

Progress is appended to npc_audit.jsonl (resumable) and summarised in
npc_audit_progress.txt.

Usage:
    python npc_audit_run.py                  # every row, resumable
    python npc_audit_run.py --map "Vân Đài"
    python npc_audit_run.py --limit 20
    python npc_audit_run.py --retry-failed
"""

import argparse
import json
import os
import sys
import time
import unicodedata

import win32gui
import win32process

import tele_npc_fast as tele
from npc_data import load_npc_data
from tele_bmx_exact import close_handle, open_process_rw
from tele_verify_core import teleport_verified

BASE = os.path.dirname(os.path.abspath(__file__))
JSONL = os.path.join(BASE, "npc_audit.jsonl")
PROGRESS = os.path.join(BASE, "npc_audit_progress.txt")
RUNLOG = os.path.join(BASE, "npc_audit_run.log")

TRANSIT_NAME = "Vân Đài"
TRANSIT_MAP_ID = 3
# Used instead of the default transit when the destination *is* the transit map:
# a hop to the map you are already on never reloads it, so nothing commits.
ALT_TRANSIT_NAME = "Đông Huyền Thành"
ALT_TRANSIT_MAP_ID = 9


def norm(text):
    """Match tele_npc_fast's key form, which keeps 'đ' (it does not decompose)."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return "".join(c for c in text if c.isalnum())


def log(message):
    print(message, flush=True)
    with open(RUNLOG, "a", encoding="utf-8") as fh:
        fh.write(message + "\n")


def click_table():
    """map name (normalised) -> (x, y, page)."""
    return tele.load_map_clicks()


def click_for(clicks, map_name):
    return clicks.get(norm(map_name))


def map_id_for(map_name):
    return tele._map_id_by_name(map_name)


def read_records():
    if not os.path.isfile(JSONL):
        return []
    rows = []
    with open(JSONL, encoding="utf-8") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def done_keys(records):
    return {
        (norm(r.get("map", "")), norm(r.get("npc", "")))
        for r in records
        if r.get("verdict") in ("ok", "near", "moved")
    }


def failed_keys(records):
    return [
        (r.get("map", ""), r.get("npc", ""))
        for r in records
        if r.get("verdict") == "fail"
    ]


def imperfect_keys(records):
    """Rows that were not an exact hit, so a re-run can confirm or clear them."""
    return [
        (r.get("map", ""), r.get("npc", ""))
        for r in records
        if r.get("verdict") in ("near", "moved", "fail")
    ]


def parse_args():
    p = argparse.ArgumentParser(description="Teleport-audit every NPC in 1.txt")
    p.add_argument("--title", default="windy")
    p.add_argument("--map", default="", help="only this map")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--retry-failed", action="store_true")
    p.add_argument("--redo", action="store_true",
                   help="re-run rows whose verdict was not 'ok'")
    p.add_argument("--fresh", action="store_true", help="ignore existing jsonl")
    p.add_argument("--attempts", type=int, default=3)
    p.add_argument("--radius", type=float, default=3.0,
                   help="distance counted as a clean hit")
    return p.parse_args()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args()

    hwnd = win32gui.FindWindow("ShockwaveFlash", args.title)
    if not hwnd:
        raise SystemExit(f"window not found: {args.title}")
    _, pid = win32process.GetWindowThreadProcessId(hwnd)

    if args.fresh and os.path.isfile(JSONL):
        os.remove(JSONL)

    rows, source = load_npc_data()
    clicks = click_table()
    records = read_records()
    skip = done_keys(records)

    queue = [
        r for r in rows
        if (not args.map or norm(r.map_name) == norm(args.map))
        and click_for(clicks, r.map_name)
    ]
    if args.retry_failed:
        wanted = {(norm(m), norm(n)) for m, n in failed_keys(records)}
        queue = [r for r in queue
                 if (norm(r.map_name), norm(r.npc_name)) in wanted]
    elif args.redo:
        wanted = {(norm(m), norm(n)) for m, n in imperfect_keys(records)}
        queue = [r for r in queue
                 if (norm(r.map_name), norm(r.npc_name)) in wanted]
    else:
        queue = [r for r in queue
                 if (norm(r.map_name), norm(r.npc_name)) not in skip]
    if args.limit:
        queue = queue[: args.limit]

    transit = click_for(clicks, TRANSIT_NAME) or (120, 100, 1)
    alt_transit = click_for(clicks, ALT_TRANSIT_NAME) or (307, 65, 1)
    log(f"### QUEUE {len(queue)}/{len(rows)} rows from {source}; "
        f"already recorded={len(records)}")

    handle = open_process_rw(pid)
    counts = {"ok": 0, "near": 0, "moved": 0, "fail": 0}
    started = time.time()
    try:
        for index, row in enumerate(queue, 1):
            began = time.time()
            node = click_for(clicks, row.map_name)
            map_id = map_id_for(row.map_name)
            record = {
                "map": row.map_name,
                "npc": row.npc_name,
                "file": [row.x, row.y],
                "node": [node[0], node[1]],
                "page": node[2],
                "map_id": map_id,
            }
            try:
                if map_id == TRANSIT_MAP_ID:
                    t_node, t_id = (alt_transit[0], alt_transit[1]), ALT_TRANSIT_MAP_ID
                else:
                    t_node, t_id = (transit[0], transit[1]), TRANSIT_MAP_ID
                verdict, landed, dist = teleport_verified(
                    hwnd, handle, row.x, row.y,
                    node=(node[0], node[1]), map_id=map_id, page=node[2],
                    transit_node=t_node, transit_map_id=t_id,
                    attempts=args.attempts, tolerance=args.radius,
                )
                if landed is not None and dist is not None:
                    if verdict == "ok":
                        pass
                    elif dist <= 25:
                        verdict = "near" if args.radius < dist else verdict
                    else:
                        verdict = "moved"
                record["hud"] = ([round(landed[0], 1), round(landed[1], 1)]
                                 if landed else None)
                record["dist"] = None if dist is None else round(dist, 2)
                record["verdict"] = verdict
            except Exception as exc:
                record["verdict"] = "fail"
                record["error"] = f"{type(exc).__name__}: {exc}"

            record["map_ok"] = tele.read_map_id(handle) == map_id
            record["ms"] = int((time.time() - began) * 1000)
            counts[record["verdict"]] = counts.get(record["verdict"], 0) + 1
            with open(JSONL, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

            elapsed = time.time() - started
            eta = elapsed / index * (len(queue) - index)
            with open(PROGRESS, "w", encoding="utf-8") as fh:
                fh.write(
                    f"{index}/{len(queue)} ok={counts['ok']} near={counts['near']} "
                    f"moved={counts['moved']} fail={counts['fail']} "
                    f"elapsed={int(elapsed)}s eta={int(eta)}s\n"
                )
            log(
                f"[{index}/{len(queue)}] {record['verdict']:5s} {row.map_name} | "
                f"{row.npc_name} file=({row.x},{row.y}) "
                f"got={record.get('hud')} d={record.get('dist')} "
                f"{record['ms']}ms {record.get('error', '')}"
            )
            if index % 25 == 0:
                log(f"### progress {index}/{len(queue)} "
                    f"ok={counts['ok']} avg={int(elapsed / index * 1000)}ms/npc")
    finally:
        close_handle(handle)
    log(f"### DONE ok={counts['ok']} near={counts['near']} "
        f"moved={counts['moved']} fail={counts['fail']} "
        f"elapsed={int(time.time() - started)}s")


if __name__ == "__main__":
    main()
