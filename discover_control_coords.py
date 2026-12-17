import argparse
import time

import win32gui
import win32process

import autoUtils
import read_memory


def parse_args():
    parser = argparse.ArgumentParser(description="Discover writable control-like player X/Y addresses")
    parser.add_argument("--title", required=True, help="Game window title")
    parser.add_argument("--scan-module", default="", help="Module to scan")
    parser.add_argument("--max-scan-mb", type=int, default=32, help="Scan size in MB")
    parser.add_argument("--interval", type=float, default=0.4, help="Sampling interval")
    parser.add_argument("--samples", type=int, default=20, help="Total HUD samples")
    parser.add_argument("--top", type=int, default=12, help="Top addresses per axis")
    return parser.parse_args()


def collect_hud_samples(hwnd, n, interval):
    out = []
    attempts = 0
    while len(out) < n and attempts < n * 6:
        attempts += 1
        c = read_memory.read_coord_from_window(hwnd)
        if c is None:
            time.sleep(interval)
            continue
        if out and read_memory.is_coord_outlier(out[-1], c):
            time.sleep(interval)
            continue
        out.append(c)
        print(f"sample[{len(out)}] = {c}")
        time.sleep(interval)
    return out


def enumerate_axis_candidates(process, module_base, module_size, first_value, max_scan_mb):
    addrs = set()
    for vt in ("i32", "f32"):
        for sc in (1, 10, 100):
            addrs.update(
                read_memory.scan_coord_candidates_in_module(
                    process_handle=process,
                    module_base=module_base,
                    module_size=module_size,
                    target=(first_value * sc),
                    value_type=vt,
                    max_scan_mb=max_scan_mb,
                )
            )
    return list(addrs)


def score_addr(process, addr, samples, axis):
    # Higher score when value tracks HUD over time (allowing scale x1/x10/x100).
    vi0 = read_memory.read_value_at(process, addr, "i32")
    vf0 = read_memory.read_value_at(process, addr, "f32")
    if vi0 is None and vf0 is None:
        return -1.0, None, None

    best_meta = None
    best_score = -1.0
    for vt in ("i32", "f32"):
        for sc in (1, 10, 100):
            s = 0.0
            prev_h = None
            prev_m = None
            for x, y in samples:
                h = float(x if axis == "x" else y)
                mv = read_memory.read_value_at(process, addr, vt)
                if mv is None:
                    continue
                m = float(mv) / float(sc)
                # absolute closeness
                if abs(m - h) <= 2.0:
                    s += 1.0
                # delta-direction consistency
                if prev_h is not None and prev_m is not None:
                    dh = h - prev_h
                    dm = m - prev_m
                    if abs(dh) >= 0.5:
                        if (dh > 0 and dm > 0) or (dh < 0 and dm < 0):
                            s += 0.7
                prev_h = h
                prev_m = m
            if s > best_score:
                best_score = s
                best_meta = (vt, sc)
    return best_score, best_meta[0], best_meta[1]


def main():
    args = parse_args()
    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        print(f"Khong tim thay cua so: {args.title}")
        return

    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    process = read_memory.open_process_for_read(pid)
    try:
        mods = read_memory.list_process_modules(process)
        mod = read_memory.choose_scan_module(mods, args.scan_module)
        print(f"scan_module: {mod['name']} base=0x{mod['base']:X}")
        print("Di chuyen nhan vat lien tuc khi dang lay sample...")
        samples = collect_hud_samples(hwnd, max(8, args.samples), max(0.2, args.interval))
        if len(samples) < 8:
            print("Khong du sample HUD.")
            return

        x0, y0 = samples[0]
        x_candidates = enumerate_axis_candidates(process, mod["base"], mod["size"], x0, max(8, args.max_scan_mb))
        y_candidates = enumerate_axis_candidates(process, mod["base"], mod["size"], y0, max(8, args.max_scan_mb))
        print(f"raw candidates: X={len(x_candidates)} Y={len(y_candidates)}")
        if not x_candidates or not y_candidates:
            print("Khong co raw candidates.")
            return

        scored_x = []
        for a in x_candidates[:5000]:
            s, t, sc = score_addr(process, a, samples, "x")
            if s > 0:
                scored_x.append((s, a, t, sc))
        scored_x.sort(reverse=True)
        scored_x = scored_x[: max(3, args.top)]

        scored_y = []
        for a in y_candidates[:5000]:
            s, t, sc = score_addr(process, a, samples, "y")
            if s > 0:
                scored_y.append((s, a, t, sc))
        scored_y.sort(reverse=True)
        scored_y = scored_y[: max(3, args.top)]

        print("\nTop X candidates:")
        for s, a, t, sc in scored_x[:10]:
            v = read_memory.read_value_at(process, a, t)
            print(f"- X@0x{a:X} score={s:.2f} type={t} scale={sc} value={v}")

        print("\nTop Y candidates:")
        for s, a, t, sc in scored_y[:10]:
            v = read_memory.read_value_at(process, a, t)
            print(f"- Y@0x{a:X} score={s:.2f} type={t} scale={sc} value={v}")

        pairs = []
        for sx, ax, tx, scx in scored_x:
            for sy, ay, ty, scy in scored_y:
                if tx == ty and scx == scy and ax != ay:
                    dist = abs(ax - ay)
                    if dist <= 0x100:
                        pairs.append((sx + sy, dist, ax, ay, tx, scx))
        pairs.sort(reverse=True)

        print("\nTop X/Y pair candidates:")
        shown = 0
        for score, dist, ax, ay, t, sc in pairs[:15]:
            xv = read_memory.read_value_at(process, ax, t)
            yv = read_memory.read_value_at(process, ay, t)
            print(
                f"- score={score:.2f} X@0x{ax:X}={xv} Y@0x{ay:X}={yv} "
                f"type={t} scale={sc} delta=0x{dist:X}"
            )
            shown += 1
            if shown >= 10:
                break
        if shown == 0:
            print("Chua ghep duoc pair tot. Thu chay lai va di chuyen ro hon (ca ngang va doc).")
    finally:
        read_memory.close_handle(process)


if __name__ == "__main__":
    main()
