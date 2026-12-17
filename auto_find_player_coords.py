import argparse
import time

import win32gui
import win32process

import autoUtils
import read_memory


SCALES = [1, 10, 100]


def parse_args():
    parser = argparse.ArgumentParser(description="Auto find player x/y addresses without Cheat Engine")
    parser.add_argument("--title", required=True, help="Game window title")
    parser.add_argument("--scan-module", default="", help="Module to scan (default: main exe)")
    parser.add_argument("--max-scan-mb", type=int, default=32, help="Scan size in MB")
    parser.add_argument("--samples", type=int, default=10, help="Number of HUD samples")
    parser.add_argument("--interval", type=float, default=0.5, help="Sampling interval seconds")
    return parser.parse_args()


def get_samples(hwnd, n, interval):
    samples = []
    attempts = 0
    while len(samples) < n and attempts < (n * 5):
        attempts += 1
        coord = read_memory.read_coord_from_window(hwnd)
        if coord is None:
            time.sleep(interval)
            continue
        # Accept wider movement during calibration; strict outlier filtering
        # can drop too many valid samples when player moves quickly.
        samples.append(coord)
        print(f"sample[{len(samples)}] = {coord}")
        time.sleep(interval)
    return samples


def addr_match_score(process, addr, samples, axis):
    best = None
    best_score = -1
    vi = read_memory.read_value_at(process, addr, "i32")
    vf = read_memory.read_value_at(process, addr, "f32")
    for value_type, v in (("i32", vi), ("f32", vf)):
        if v is None:
            continue
        for sc in SCALES:
            score = 0
            for x, y in samples:
                c = x if axis == "x" else y
                val = float(v) / float(sc)
                if abs(val - float(c)) <= 1.0:
                    score += 1
            if score > best_score:
                best_score = score
                best = (value_type, sc, v)
    return best_score, best


def main():
    args = parse_args()
    hwnd = autoUtils.getHandle(args.title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        print(f"Khong tim thay cua so: {args.title}")
        return
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    process = read_memory.open_process_for_read(pid)
    try:
        modules = read_memory.list_process_modules(process)
        chosen = read_memory.choose_scan_module(modules, args.scan_module)
        print(f"scan_module: {chosen['name']} base=0x{chosen['base']:X}")
        print("Dang lay sample HUD... (ban cu di chuyen nhe)")
        samples = get_samples(hwnd, max(4, args.samples), max(0.2, args.interval))
        if len(samples) < 4:
            print("Khong du sample HUD. Thu lai khi HUD ro hon.")
            return

        x0, y0 = samples[0]
        x_candidates = set()
        y_candidates = set()
        for vt in ("i32", "f32"):
            for sc in SCALES:
                x_candidates.update(
                    read_memory.scan_coord_candidates_in_module(
                        process_handle=process,
                        module_base=chosen["base"],
                        module_size=chosen["size"],
                        target=(x0 * sc),
                        value_type=vt,
                        max_scan_mb=max(8, args.max_scan_mb),
                    )
                )
                y_candidates.update(
                    read_memory.scan_coord_candidates_in_module(
                        process_handle=process,
                        module_base=chosen["base"],
                        module_size=chosen["size"],
                        target=(y0 * sc),
                        value_type=vt,
                        max_scan_mb=max(8, args.max_scan_mb),
                    )
                )
        print(f"raw candidates -> X:{len(x_candidates)} Y:{len(y_candidates)}")
        if not x_candidates or not y_candidates:
            print("Khong tim duoc candidate ban dau.")
            return

        top_x = []
        for addr in x_candidates:
            score, meta = addr_match_score(process, addr, samples, "x")
            if score >= 1 and meta is not None:
                top_x.append((score, addr, meta))
        top_x.sort(reverse=True)
        top_x = top_x[:50]

        top_y = []
        for addr in y_candidates:
            score, meta = addr_match_score(process, addr, samples, "y")
            if score >= 1 and meta is not None:
                top_y.append((score, addr, meta))
        top_y.sort(reverse=True)
        top_y = top_y[:50]

        if not top_x or not top_y:
            print("Khong loc duoc candidate tot. Thu di chuyen ro hon va chay lai.")
            return

        pairs = []
        for sx, ax, mx in top_x:
            tx, scx, _ = mx
            for sy, ay, my in top_y:
                ty, scy, _ = my
                if tx != ty or scx != scy:
                    continue
                dist = abs(ax - ay)
                if dist <= 0x500000 and ax != ay:
                    pairs.append((sx + sy, dist, ax, ay, tx, scx))
        pairs.sort(reverse=True)

        print("\nTop ket qua:")
        shown = 0
        for score, dist, ax, ay, t, sc in pairs[:10]:
            xv = read_memory.read_value_at(process, ax, t)
            yv = read_memory.read_value_at(process, ay, t)
            print(
                f"- score={score} X@0x{ax:X}={xv} Y@0x{ay:X}={yv} "
                f"type={t} scale={sc} delta=0x{dist:X}"
            )
            shown += 1
        if shown == 0:
            print("Chua ghep duoc cap X/Y cung type+scale.")
            print("Top X:")
            for sx, ax, mx in top_x[:5]:
                print(f"  X@0x{ax:X} score={sx} type={mx[0]} scale={mx[1]}")
            print("Top Y:")
            for sy, ay, my in top_y[:5]:
                print(f"  Y@0x{ay:X} score={sy} type={my[0]} scale={my[1]}")

    finally:
        read_memory.close_handle(process)


if __name__ == "__main__":
    main()
