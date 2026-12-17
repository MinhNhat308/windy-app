import argparse
import ctypes
import struct

import autoUtils
import read_memory
import win32gui
import win32process


PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008

# BMx decompiled constants (TienIch.cs)
MY_POINTER = 11180660
OFFSET_TOADO_X = [272, 156, 956, 156, 336]
OFFSET_TOADO_Y = [272, 156, 956, 156, 264]


def open_process_rw(pid):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION
    handle = kernel32.OpenProcess(access, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        raise RuntimeError(f"OpenProcess failed pid={pid}, error={err}")
    return handle


def close_handle(handle):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle(handle)


def read_ptr_u32(handle, address):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buf = ctypes.create_string_buffer(4)
    read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(
        handle,
        ctypes.c_void_p(address),
        buf,
        4,
        ctypes.byref(read),
    )
    if not ok or read.value < 4:
        err = ctypes.get_last_error()
        raise RuntimeError(f"Read pointer failed at 0x{address:X}, error={err}")
    return struct.unpack("<I", buf.raw[:4])[0]


def read_f64(handle, address):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buf = ctypes.create_string_buffer(8)
    read = ctypes.c_size_t(0)
    ok = kernel32.ReadProcessMemory(
        handle,
        ctypes.c_void_p(address),
        buf,
        8,
        ctypes.byref(read),
    )
    if not ok or read.value < 8:
        err = ctypes.get_last_error()
        raise RuntimeError(f"Read f64 failed at 0x{address:X}, error={err}")
    return struct.unpack("<d", buf.raw[:8])[0]


def write_f64(handle, address, value):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    payload = struct.pack("<d", float(value))
    written = ctypes.c_size_t(0)
    ok = kernel32.WriteProcessMemory(
        handle,
        ctypes.c_void_p(address),
        payload,
        len(payload),
        ctypes.byref(written),
    )
    if not ok or written.value != len(payload):
        err = ctypes.get_last_error()
        raise RuntimeError(f"Write f64 failed at 0x{address:X}, error={err}")


def resolve_target_addr(handle, base_pointer, offsets):
    current = base_pointer
    for off in offsets:
        ptr = read_ptr_u32(handle, current)
        if ptr == 0:
            raise RuntimeError(f"Null pointer in chain at 0x{current:X}")
        current = ptr + off
    return current


def get_main_module_base(handle):
    modules = read_memory.list_process_modules(handle)
    for mod in modules:
        if mod["name"].lower().endswith(".exe"):
            return mod["base"], mod["name"]
    if not modules:
        raise RuntimeError("Khong lay duoc module nao trong process")
    return modules[0]["base"], modules[0]["name"]


def parse_offsets(text):
    parts = [p.strip() for p in str(text).split(",") if p.strip()]
    if not parts:
        raise ValueError("offset list is empty")
    return [int(p, 0) for p in parts]


def resolve_base_pointer(handle, pointer_value, pointer_mode):
    if pointer_mode == "absolute":
        return int(pointer_value)
    module_base, _ = get_main_module_base(handle)
    return int(module_base + int(pointer_value))


def get_window_handle(title):
    hwnd = autoUtils.getHandle(title)
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        raise RuntimeError(f"Khong tim thay cua so: {title}")
    return hwnd


def read_current_xy(handle, pointer_value, pointer_mode, offsets_x, offsets_y):
    base_ptr = resolve_base_pointer(handle, pointer_value, pointer_mode)
    x_addr = resolve_target_addr(handle, base_ptr, offsets_x)
    y_addr = resolve_target_addr(handle, base_ptr, offsets_y)
    x_raw = read_f64(handle, x_addr)
    y_raw = read_f64(handle, y_addr)
    return base_ptr, x_addr, y_addr, x_raw / 10.0, y_raw / 10.0


def teleport_xy(handle, x, y, pointer_value, pointer_mode, offsets_x, offsets_y):
    base_ptr = resolve_base_pointer(handle, pointer_value, pointer_mode)
    x_addr = resolve_target_addr(handle, base_ptr, offsets_x)
    y_addr = resolve_target_addr(handle, base_ptr, offsets_y)
    write_f64(handle, x_addr, float(x) * 10.0)
    write_f64(handle, y_addr, float(y) * 10.0)
    return base_ptr, x_addr, y_addr


def parse_args():
    parser = argparse.ArgumentParser(description="BMx-style get current coord + teleport by X/Y")
    parser.add_argument("--title", required=True, help="Exact game window title")
    parser.add_argument("--x", type=float, default=None, help="Target X to teleport")
    parser.add_argument("--y", type=float, default=None, help="Target Y to teleport")
    parser.add_argument("--get-current", action="store_true", help="Only print current X/Y then exit")
    parser.add_argument("--interactive", action="store_true", help="Interactive BMx-like flow")
    parser.add_argument(
        "--pointer",
        default=str(MY_POINTER),
        help="Base pointer value from BMx (decimal or 0x...). Default: 11180660",
    )
    parser.add_argument(
        "--pointer-mode",
        choices=["module", "absolute"],
        default="module",
        help="module: main_module_base + pointer (BMx style), absolute: use pointer directly",
    )
    parser.add_argument(
        "--offset-x",
        default="272,156,956,156,336",
        help="Comma-separated X offsets, ex: 272,156,956,156,336",
    )
    parser.add_argument(
        "--offset-y",
        default="272,156,956,156,264",
        help="Comma-separated Y offsets, ex: 272,156,956,156,264",
    )
    return parser.parse_args()


def run_interactive(handle, pointer_value, pointer_mode, offsets_x, offsets_y):
    while True:
        print("\n=== BMx Tele Menu ===")
        print("1) Lay vi tri hien tai")
        print("2) Nhap X,Y roi Tele")
        print("3) Thoat")
        choice = input("Chon [1-3]: ").strip()
        if choice == "1":
            _, _, _, cx, cy = read_current_xy(handle, pointer_value, pointer_mode, offsets_x, offsets_y)
            print(f"Vi tri hien tai: X={cx:.2f}, Y={cy:.2f}")
        elif choice == "2":
            raw_x = input("Nhap X: ").strip()
            raw_y = input("Nhap Y: ").strip()
            try:
                x = float(raw_x)
                y = float(raw_y)
            except ValueError:
                print("X/Y khong hop le.")
                continue
            teleport_xy(handle, x, y, pointer_value, pointer_mode, offsets_x, offsets_y)
            print(f"Da tele -> X={x:.2f}, Y={y:.2f}")
        elif choice == "3":
            break
        else:
            print("Lua chon khong hop le.")


def main():
    args = parse_args()
    pointer_value = int(args.pointer, 0)
    offsets_x = parse_offsets(args.offset_x)
    offsets_y = parse_offsets(args.offset_y)
    hwnd = get_window_handle(args.title)
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    handle = open_process_rw(pid)
    try:
        if args.get_current:
            base_ptr, x_addr, y_addr, cx, cy = read_current_xy(
                handle, pointer_value, args.pointer_mode, offsets_x, offsets_y
            )
            print(f"BASE_PTR=0x{base_ptr:X} mode={args.pointer_mode}")
            print(f"ADDR X=0x{x_addr:X} Y=0x{y_addr:X}")
            print(f"CURRENT X={cx:.2f}, Y={cy:.2f}")
            return

        if args.x is not None and args.y is not None:
            base_ptr, x_addr, y_addr = teleport_xy(
                handle, args.x, args.y, pointer_value, args.pointer_mode, offsets_x, offsets_y
            )
            print(f"BASE_PTR=0x{base_ptr:X} mode={args.pointer_mode}")
            print(f"ADDR X=0x{x_addr:X} Y=0x{y_addr:X}")
            print(f"TELEPORT -> X={args.x:.2f}, Y={args.y:.2f}")
            return

        run_interactive(handle, pointer_value, args.pointer_mode, offsets_x, offsets_y)
    finally:
        close_handle(handle)


if __name__ == "__main__":
    main()
