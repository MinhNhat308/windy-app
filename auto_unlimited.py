"""Auto Vo Han - standalone value scanner + freezer for the VPT Flash client.

A small Cheat-Engine-style helper: scan the game process for a value, narrow it
down after the value changes in-game, then freeze any hit at a fixed number so
it never drops (e.g. a turn/action counter that would otherwise decrement).

Self-contained: only ctypes + tkinter, no dependency on the rest of the project.
Runs the game client (32-bit Flash) from a 64-bit Python via ReadProcessMemory.

Usage:
    python auto_unlimited.py            # GUI
    python auto_unlimited.py --pid 21396 --scan 100 --type i32   # CLI one-shot scan

Typical freeze workflow (matches doing it by hand in Cheat Engine):
    1. Type a value you see in-game (turn count, resource, etc.), pick its type.
    2. First Scan.
    3. Do something in-game so the value changes.
    4. Pick a Next Scan mode (changed / exact / decreased ...), enter the new
       value if you use exact, Next Scan. Repeat until a few addresses remain.
    5. Set Freeze To to the number you want it pinned at, select the address(es),
       tick Freeze.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import struct
import sys
import threading
import time

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_ACCESS = (
    PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION
)

MEM_COMMIT = 0x1000
MEM_IMAGE = 0x1000000
MEM_MAPPED = 0x40000
MEM_PRIVATE = 0x20000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
WRITABLE_PROTECT = 0x04 | 0x08 | 0x40 | 0x80  # RW, WRITECOPY, EXEC_RW, EXEC_WRITECOPY

TYPES = {
    "i32": ("<i", 4),
    "u32": ("<I", 4),
    "f32": ("<f", 4),
    "i64": ("<q", 8),
    "u64": ("<Q", 8),
    "f64": ("<d", 8),
}

# A 32-bit target lives entirely below 4 GB.
SCAN_START = 0x00010000
SCAN_END = 0x7FFF0000
MAX_REGION_BYTES = 256 * 1024 * 1024  # skip absurdly large mapped/IMAGE regions


class MEMORY_BASIC_INFORMATION64(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong),
        ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", wt.DWORD),
        ("__alignment1", wt.DWORD),
        ("RegionSize", ctypes.c_ulonglong),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
        ("__alignment2", wt.DWORD),
    ]


class MemoryError_(RuntimeError):
    pass


def open_target(pid: int) -> int:
    handle = kernel32.OpenProcess(PROCESS_ACCESS, False, pid)
    if not handle:
        raise MemoryError_(f"OpenProcess failed pid={pid} err={ctypes.get_last_error()}. "
                           f"Chay app voi quyen nhu client (thu Run as admin).")
    return handle


def close_target(handle: int) -> None:
    if handle:
        kernel32.CloseHandle(handle)


def read_bytes(handle: int, address: int, size: int) -> bytes:
    buf = ctypes.create_string_buffer(size)
    read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(
        ctypes.c_void_p(handle), ctypes.c_void_p(address), buf, size, ctypes.byref(read)
    )
    if not ok or read.value == 0:
        raise MemoryError_(f"ReadProcessMemory failed at 0x{address:X} err={ctypes.get_last_error()}")
    return buf.raw[: read.value]


def write_bytes(handle: int, address: int, payload: bytes) -> None:
    written = ctypes.c_size_t(0)
    ok = kernel32.WriteProcessMemory(
        ctypes.c_void_p(handle), ctypes.c_void_p(address), payload, len(payload),
        ctypes.byref(written),
    )
    if not ok or written.value != len(payload):
        raise MemoryError_(f"WriteProcessMemory failed at 0x{address:X} err={ctypes.get_last_error()}")


def iter_regions(handle: int, start: int = SCAN_START, end: int = SCAN_END):
    mbi = MEMORY_BASIC_INFORMATION64()
    addr = start
    while addr < end:
        size = kernel32.VirtualQueryEx(
            ctypes.c_void_p(handle), ctypes.c_void_p(addr),
            ctypes.byref(mbi), ctypes.sizeof(mbi),
        )
        if size == 0:
            break
        base = int(mbi.BaseAddress or 0)
        region = int(mbi.RegionSize or 0)
        if region <= 0:
            break
        yield mbi
        addr = base + region


def _readable(mbi) -> bool:
    if mbi.State != MEM_COMMIT:
        return False
    if mbi.Protect & PAGE_GUARD or mbi.Protect & PAGE_NOACCESS:
        return False
    return True


def _writable(mbi) -> bool:
    return _readable(mbi) and bool(int(mbi.Protect) & WRITABLE_PROTECT)


def _active(mbi) -> bool:
    # Cheat Engine "Active memory only": skip module image + mapped-file regions,
    # keep only private committed memory where game state actually lives.
    return _readable(mbi) and int(mbi.Type) == MEM_PRIVATE


def pack_value(value, vtype: str) -> bytes:
    fmt, _ = TYPES[vtype]
    return struct.pack(fmt, value)


def unpack_value(raw: bytes, vtype: str):
    fmt, size = TYPES[vtype]
    return struct.unpack(fmt, raw[:size])[0]


def cast_value(value, vtype: str):
    """Coerce and clamp to the type so freeze input never throws on write."""
    fmt, size = TYPES[vtype]
    if vtype in ("f32", "f64"):
        return float(value)
    v = int(value)
    if vtype == "i32":
        return max(-(2 ** 31), min(2 ** 31 - 1, v))
    if vtype == "u32":
        return max(0, min(2 ** 32 - 1, v))
    if vtype == "i64":
        return max(-(2 ** 63), min(2 ** 63 - 1, v))
    if vtype == "u64":
        return max(0, min(2 ** 64 - 1, v))
    return v


def first_scan(handle: int, value, vtype: str, on_progress=None,
               align: int = 0, active_only: bool = False,
               writable_only: bool = False) -> dict[int, object]:
    """Find every address whose bytes equal `value` of the given type.

    Uses bytes.find (C speed) over each readable region, so this is fast enough
    to run over the whole 32-bit address space. `align` (e.g. 4) keeps only
    addresses that are a multiple of that boundary, matching Cheat Engine's
    "Alignment" option and shrinking the hit set ~4x. `active_only` keeps only
    MEM_PRIVATE regions (CE "Active memory only"); `writable_only` additionally
    requires a writable protection.
    """
    pattern = pack_value(cast_value(value, vtype), vtype)
    size = TYPES[vtype][1]
    hits: dict[int, object] = {}
    scanned = 0
    for mbi in iter_regions(handle):
        if not _readable(mbi):
            continue
        if active_only and not _active(mbi):
            continue
        if writable_only and not _writable(mbi):
            continue
        region = int(mbi.RegionSize)
        if region <= 0 or region > MAX_REGION_BYTES:
            continue
        base = int(mbi.BaseAddress)
        try:
            chunk = read_bytes(handle, base, region)
        except MemoryError_:
            continue
        scanned += len(chunk)
        idx = chunk.find(pattern)
        while idx != -1:
            addr = base + idx
            if not align or addr % align == 0:
                hits[addr] = unpack_value(chunk[idx:idx + size], vtype)
            idx = chunk.find(pattern, idx + 1)
        if on_progress is not None:
            on_progress(base + region, scanned, len(hits))
    return hits


def read_hits(handle: int, hits: dict[int, object], vtype: str) -> dict[int, object]:
    size = TYPES[vtype][1]
    out: dict[int, object] = {}
    for addr in hits:
        try:
            out[addr] = unpack_value(read_bytes(handle, addr, size), vtype)
        except MemoryError_:
            continue
    return out


def batch_read(handle: int, addresses, vtype: str, bucket_bits: int = 20):
    """Read many addresses in bulk: one ReadProcessMemory per 1 MB bucket.

    Sequential ReadProcessMemory per address is ~100x slower for large hit sets
    (one syscall each). Grouping by high bits and reading each bucket once turns
    384k reads into ~a couple hundred calls.
    """
    fmt, size = TYPES[vtype]
    addrs = list(addresses)
    buckets: dict[int, list[int]] = {}
    for a in addrs:
        buckets.setdefault(a >> bucket_bits, []).append(a)
    out: dict[int, object] = {}
    for key in sorted(buckets):
        group = buckets[key]
        lo = min(group)
        hi = max(group) + size
        span = hi - lo
        try:
            raw = read_bytes(handle, lo, span)
        except MemoryError_:
            # Fall back to per-address reads for a bucket that straddles a page
            # it cannot read.
            for a in group:
                try:
                    out[a] = unpack_value(read_bytes(handle, a, size), vtype)
                except MemoryError_:
                    continue
            continue
        for a in group:
            off = a - lo
            if off + size <= len(raw):
                out[a] = struct.unpack_from(fmt, raw, off)[0]
    return out


def next_scan(handle: int, prev: dict[int, object], mode: str, value, vtype: str) -> dict[int, object]:
    """Filter previous hits by how their value changed since the last scan."""
    current = batch_read(handle, prev.keys(), vtype)
    if mode == "exact":
        target = cast_value(value, vtype)
        return {a: v for a, v in current.items() if v == target}
    if mode == "changed":
        return {a: v for a, v in current.items() if prev.get(a) != v}
    if mode == "unchanged":
        return {a: v for a, v in current.items() if prev.get(a) == v}
    if mode == "increased":
        return {a: v for a, v in current.items() if prev.get(a) is not None and v > prev[a]}
    if mode == "decreased":
        return {a: v for a, v in current.items() if prev.get(a) is not None and v < prev[a]}
    raise ValueError(f"unknown scan mode: {mode}")


class Freezer:
    """Background thread that keeps a set of addresses pinned to chosen values."""

    def __init__(self, handle: int, vtype: str, interval: float = 0.05):
        self.handle = handle
        self.vtype = vtype
        self.interval = interval
        self._targets: dict[int, bytes] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_error = ""

    def set(self, address: int, value) -> None:
        payload = pack_value(cast_value(value, self.vtype), self.vtype)
        with self._lock:
            self._targets[address] = payload

    def remove(self, address: int) -> None:
        with self._lock:
            self._targets.pop(address, None)

    def clear(self) -> None:
        with self._lock:
            self._targets.clear()

    def targets(self) -> dict[int, bytes]:
        with self._lock:
            return dict(self._targets)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="freezer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                targets = dict(self._targets)
            for addr, payload in targets.items():
                try:
                    write_bytes(self.handle, addr, payload)
                except MemoryError_ as exc:
                    self._last_error = str(exc)
            self._stop.wait(self.interval)

    @property
    def last_error(self) -> str:
        return self._last_error


def find_game_pid() -> int:
    """Locate the Flash game window ("windy") and return its pid."""
    import win32gui
    import win32process

    found = []

    def _cb(hwnd, _):
        title = win32gui.GetWindowText(hwnd)
        cls = win32gui.GetClassName(hwnd)
        if "flash" in cls.lower() and title.strip():
            found.append((hwnd, title))

    win32gui.EnumWindows(_cb, None)
    if not found:
        raise SystemExit("Không thấy cửa sổ game Flash nào đang mở.")
    # Prefer the one literally titled windy.
    found.sort(key=lambda r: 0 if r[1].lower().strip() == "windy" else 1)
    hwnd = found[0][0]
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    return int(pid)


def cli_scan(pid: int, value, vtype: str, limit: int = 40) -> None:
    handle = open_target(pid)
    try:
        t0 = time.time()
        hits = first_scan(handle, value, vtype, align=4, active_only=True, writable_only=True)
        dt = time.time() - t0
        print(f"pid {pid}: {len(hits)} hit(s) for {value} ({vtype}) in {dt:.1f}s")
        for addr in sorted(hits)[:limit]:
            print(f"  0x{addr:08X} = {hits[addr]}")
        if len(hits) > limit:
            print(f"  ... (+{len(hits) - limit} more)")
    finally:
        close_target(handle)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Auto Vo Han - value scanner + freezer")
    parser.add_argument("--pid", type=int, default=None, help="game process id (auto if omitted)")
    parser.add_argument("--scan", default=None, help="value to scan for (CLI one-shot)")
    parser.add_argument("--type", default="i32", choices=sorted(TYPES), help="value type")
    parser.add_argument("--gui", action="store_true", help="force GUI")
    args = parser.parse_args(argv)

    if args.scan is not None and not args.gui:
        pid = args.pid or find_game_pid()
        cli_scan(pid, args.scan, args.type)
        return 0

    return run_gui(args.pid)


def run_gui(pid_hint=None) -> int:
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Auto Vô Hạn — VPT")
    root.geometry("560x620")

    state = {"handle": None, "pid": 0, "vtype": "i32", "hits": {}, "freezer": None}

    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    status = tk.StringVar(value="Chưa gắn vào game.")
    pid_var = tk.StringVar(value="")
    type_var = tk.StringVar(value="i32")
    value_var = tk.StringVar()
    mode_var = tk.StringVar(value="exact")
    freeze_var = tk.StringVar()

    def set_status(text):
        status.set(text)

    def attach(target_pid=None):
        try:
            if state["handle"]:
                if state["freezer"]:
                    state["freezer"].stop()
                    state["freezer"] = None
                close_target(state["handle"])
                state["handle"] = None
            pid = target_pid or (int(pid_var.get()) if pid_var.get().strip() else find_game_pid())
            state["handle"] = open_target(pid)
            state["pid"] = pid
            pid_var.set(str(pid))
            state["vtype"] = type_var.get()
            set_status(f"Đã gắn pid {pid}. Type {state['vtype']}.")
        except Exception as exc:  # noqa: BLE001
            state["handle"] = None
            messagebox.showerror("Gắn thất bại", str(exc))

    ttk.Label(top, text="PID:").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=pid_var, width=12).grid(row=0, column=1, sticky="w")
    ttk.Button(top, text="Auto-dò game", command=lambda: attach()).grid(row=0, column=2, padx=4)
    ttk.Button(top, text="Gắn PID", command=lambda: attach(pid_var.get() and int(pid_var.get()))).grid(row=0, column=3)
    ttk.Label(top, textvariable=status, foreground="#0a7").grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))

    scanf = ttk.LabelFrame(root, text="Quét giá trị", padding=8)
    scanf.pack(fill="x", padx=8, pady=6)
    ttk.Label(scanf, text="Giá trị:").grid(row=0, column=0, sticky="w")
    ttk.Entry(scanf, textvariable=value_var, width=16).grid(row=0, column=1, padx=4)
    ttk.Label(scanf, text="Kiểu:").grid(row=0, column=2, sticky="w")
    ttk.Combobox(scanf, textvariable=type_var, values=sorted(TYPES), width=6, state="readonly").grid(row=0, column=3, padx=4)

    results = tk.Listbox(root, height=14, font=("Consolas", 10))
    results.pack(fill="both", expand=True, padx=8, pady=4)

    def show_hits():
        results.delete(0, "end")
        for addr in sorted(state["hits"]):
            results.insert("end", f"0x{addr:08X}   = {state['hits'][addr]}")

    def do_first_scan():
        if not state["handle"]:
            messagebox.showwarning("Chưa gắn", "Gắn vào game trước.")
            return
        try:
            state["vtype"] = type_var.get()
            set_status("Đang quét toàn bộ bộ nhớ...")
            root.update_idletasks()
            hits = first_scan(state["handle"], value_var.get(), state["vtype"],
                              align=4, active_only=True, writable_only=True)
            state["hits"] = hits
            show_hits()
            set_status(f"First scan: {len(hits)} địa chỉ. Đổi giá trị trong game rồi Next Scan.")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi quét", str(exc))

    def do_next_scan():
        if not state["handle"] or not state["hits"]:
            messagebox.showwarning("Chưa có", "Chạy First Scan trước.")
            return
        try:
            mode = mode_var.get()
            val = value_var.get() if mode == "exact" else None
            state["hits"] = next_scan(state["handle"], state["hits"], mode, val, state["vtype"])
            show_hits()
            set_status(f"Next scan ({mode}): còn {len(state['hits'])} địa chỉ.")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi Next Scan", str(exc))

    row = ttk.Frame(scanf)
    row.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
    ttk.Button(row, text="First Scan", command=do_first_scan).pack(side="left")
    ttk.Combobox(row, textvariable=mode_var, width=10, state="readonly",
                 values=["exact", "changed", "unchanged", "increased", "decreased"]).pack(side="left", padx=6)
    ttk.Button(row, text="Next Scan", command=do_next_scan).pack(side="left")

    freezef = ttk.LabelFrame(root, text="Freeze (giữ cố định)", padding=8)
    freezef.pack(fill="x", padx=8, pady=6)
    ttk.Label(freezef, text="Freeze thành:").grid(row=0, column=0, sticky="w")
    ttk.Entry(freezef, textvariable=freeze_var, width=16).grid(row=0, column=1, padx=4)
    freeze_state = tk.StringVar(value="Chưa freeze.")

    def do_freeze():
        if not state["handle"]:
            messagebox.showwarning("Chưa gắn", "Gắn vào game trước.")
            return
        sel = results.curselection()
        if not sel:
            messagebox.showwarning("Chưa chọn", "Chọn một địa chỉ trong danh sách.")
            return
        if state["freezer"] is None:
            state["freezer"] = Freezer(state["handle"], state["vtype"])
        try:
            val = freeze_var.get()
            for i in sel:
                line = results.get(i)
                addr = int(line.split()[0], 16)
                state["freezer"].set(addr, val)
            state["freezer"].start()
            freeze_state.set(f"Đang freeze {len(state['freezer'].targets())} địa chỉ @ {val}.")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi freeze", str(exc))

    def do_unfreeze():
        if state["freezer"]:
            state["freezer"].clear()
            state["freezer"].stop()
        freeze_state.set("Đã bỏ freeze.")

    ttk.Button(freezef, text="Freeze địa chỉ chọn", command=do_freeze).grid(row=0, column=2, padx=4)
    ttk.Button(freezef, text="Bỏ freeze", command=do_unfreeze).grid(row=0, column=3)
    ttk.Label(freezef, textvariable=freeze_state, foreground="#06c").grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))

    def on_close():
        try:
            if state["freezer"]:
                state["freezer"].stop()
            if state["handle"]:
                close_target(state["handle"])
        finally:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    if pid_hint:
        pid_var.set(str(pid_hint))
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
