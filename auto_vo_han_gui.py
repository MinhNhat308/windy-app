"""Auto Vo Han - standalone panel (thin GUI over auto_vo_han.VoHanTrainer).

Normal flow: turn Auto on in-game (the counter reads 150), press "Gắn & Tìm",
then "Giữ lượt". To hold a different number, type it in the box first (149 stays
149, 148 stays 148). "Tự dò" infers the value without typing.

Usage:
    python auto_vo_han_gui.py
"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from auto_vo_han import VoHanTrainer, find_hwnd_for_pid, find_flash_window


def run() -> int:
    root = tk.Tk()
    root.title("Auto Vô Hạn — giữ lượt tự đánh")
    root.geometry("560x560")

    trainer = VoHanTrainer()
    state = {"attach": False, "freeze": False}

    pid_var = tk.StringVar(value="")
    hwnd_var = tk.StringVar(value="")
    point_var = tk.StringVar(value="1028,606")
    turns_var = tk.StringVar(value="150")
    addr_var = tk.StringVar(value="—")
    value_var = tk.StringVar(value="—")
    status_var = tk.StringVar(value="Chưa gắn vào game.")

    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="PID:").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=pid_var, width=10).grid(row=0, column=1, padx=(2, 8))
    ttk.Label(top, text="HWND:").grid(row=0, column=2, sticky="w")
    ttk.Entry(top, textvariable=hwnd_var, width=12).grid(row=0, column=3, padx=(2, 8))
    ttk.Label(top, text="Nút Auto (x,y):").grid(row=0, column=4, sticky="w")
    ttk.Entry(top, textvariable=point_var, width=12).grid(row=0, column=5, padx=2)
    ttk.Label(top, text="Số lượt đang hiện:").grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
    ttk.Entry(top, textvariable=turns_var, width=10).grid(row=1, column=1, sticky="e", pady=(6, 0))
    ttk.Label(top, text="(bật Auto trước → mặc định 150)", foreground="#777").grid(
        row=1, column=2, columnspan=4, sticky="w", pady=(6, 0))

    info = ttk.Frame(root, padding=8)
    info.pack(fill="x")
    ttk.Label(info, text="Địa chỉ:").grid(row=0, column=0, sticky="w")
    ttk.Label(info, textvariable=addr_var, font=("Consolas", 11, "bold")).grid(row=0, column=1, sticky="w", padx=6)
    ttk.Label(info, text="Giá trị:").grid(row=0, column=2, sticky="w", padx=(16, 0))
    ttk.Label(info, textvariable=value_var, font=("Consolas", 11, "bold")).grid(row=0, column=3, sticky="w", padx=6)

    actions = ttk.Frame(root, padding=8)
    actions.pack(fill="x")

    logbox = tk.Text(root, height=14, font=("Consolas", 9))
    logbox.pack(fill="both", expand=True, padx=8, pady=4)

    def log(msg: str) -> None:
        logbox.insert("end", msg + "\n")
        logbox.see("end")
        root.update_idletasks()

    trainer._log = log

    def parse_point() -> tuple[int, int]:
        x, y = point_var.get().replace(" ", "").split(",")
        return int(x), int(y)

    def parse_hwnd(pid: int) -> int:
        raw = hwnd_var.get().strip()
        if raw and raw != "0x0":
            return int(raw, 16) if raw.lower().startswith("0x") else int(raw)
        h = find_hwnd_for_pid(pid)
        if not h:
            raise RuntimeError("không thấy cửa sổ Flash cho pid này")
        hwnd_var.set(f"0x{h:x}")
        return h

    def resolve_pid() -> int:
        raw = pid_var.get().strip()
        if raw.isdigit():
            return int(raw)
        hwnd, pid = find_flash_window()
        if not hwnd:
            raise RuntimeError("không thấy cửa sổ Flash nào đang mở")
        pid_var.set(str(pid))
        hwnd_var.set(f"0x{hwnd:x}")
        return pid

    def prepare() -> None:
        pid = resolve_pid()
        hwnd = parse_hwnd(pid)
        trainer.attach(pid, hwnd, parse_point())

    def present(addr: int) -> None:
        state["attach"] = True
        addr_var.set(f"0x{addr:08X}")
        status_var.set(f"Đã gắn. Bộ đếm 0x{addr:08X} = {trainer.freeze_value} lượt.")

    def do_attach():
        if state["freeze"]:
            messagebox.showinfo("Đang giữ", "Dừng trước đã.")
            return
        try:
            prepare()
            hint = turns_var.get().strip()
            value = int(hint) if hint.isdigit() else 150
            addr = trainer.find(value=value)
            if addr is None:
                status_var.set("Không tìm được địa chỉ. Kiểm tra toạ độ nút Auto.")
                return
            present(addr)
        except Exception as exc:
            messagebox.showerror("Gắn thất bại", str(exc))

    def do_autodetect():
        if state["freeze"]:
            messagebox.showinfo("Đang giữ", "Dừng trước đã.")
            return
        try:
            prepare()
            addr = trainer.autodetect()
            if addr is None:
                status_var.set("Tự dò không ra. Nhập số lượt đang hiện rồi bấm Gắn.")
                return
            present(addr)
        except Exception as exc:
            messagebox.showerror("Tự dò thất bại", str(exc))

    def do_freeze():
        if not state["attach"]:
            messagebox.showwarning("Chưa gắn", "Bấm 'Gắn & Tìm' trước.")
            return
        try:
            trainer.start_freeze()
            state["freeze"] = True
            status_var.set(f"ĐANG GIỮ {trainer.freeze_value} lượt — auto vô hạn.")
        except Exception as exc:
            messagebox.showerror("Lỗi giữ lượt", str(exc))

    def do_stop():
        trainer.stop_freeze()
        state["freeze"] = False
        status_var.set("Đã dừng.")

    ttk.Button(actions, text="Gắn & Tìm", command=do_attach).pack(side="left")
    ttk.Button(actions, text="Tự dò", command=do_autodetect).pack(side="left", padx=6)
    ttk.Button(actions, text="Giữ lượt (auto vô hạn)", command=do_freeze).pack(side="left")
    ttk.Button(actions, text="Dừng", command=do_stop).pack(side="left", padx=6)

    ttk.Label(root, textvariable=status_var, foreground="#0a7", padding=(8, 2)).pack(fill="x")

    def tick():
        v = trainer.current_value()
        if v is not None:
            value_var.set(str(v))
        root.after(400, tick)

    tick()

    def on_close():
        try:
            trainer.detach()
        finally:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
