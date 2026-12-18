"""Headless core for Auto Vo Han: hold a VPT client's auto-turn counter so the
character keeps auto-attacking without spending its turn budget.

The counter reads its remaining value while Auto is ON and 0 while OFF, so it is
isolated by scanning a value, toggling the Auto button, and keeping addresses
that go value -> 0 -> value. Whatever number the panel shows is the number we
hold: 150 stays 150, 149 stays 149. The user normally turns Auto on first (the
count is then 150); the auto-detect path infers the value for the lazy case.

PostMessage input only; never moves the physical cursor or steals focus.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as _wt
import os
import threading
import time

import numpy as np
from mem_edit import Process


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", _wt.DWORD), ("biWidth", _wt.LONG), ("biHeight", _wt.LONG),
        ("biPlanes", _wt.WORD), ("biBitCount", _wt.WORD), ("biCompression", _wt.DWORD),
        ("biSizeImage", _wt.DWORD), ("biXPelsPerMeter", _wt.LONG),
        ("biYPelsPerMeter", _wt.LONG), ("biClrUsed", _wt.DWORD),
        ("biClrImportant", _wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", _wt.DWORD * 3)]

SETTLE = 0.30          # seconds to wait for the game to apply an Auto toggle
FREEZE_MS = 8          # rewrite interval; 8 ms keeps the value pinned in practice
MAX_TURNS = 150        # the turn counter never exceeds this

HERE = os.path.dirname(os.path.abspath(__file__))


def find_hwnd_for_pid(pid: int) -> int | None:
    import win32gui
    import win32process

    hits = []

    def _cb(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            if win32gui.GetClassName(hwnd) != "ShockwaveFlash":
                return
            _, p = win32process.GetWindowThreadProcessId(hwnd)
            if p == pid:
                hits.append(hwnd)
        except Exception:
            pass

    win32gui.EnumWindows(_cb, None)
    return hits[0] if hits else None


def find_flash_window(title: str | None = None):
    """Return (hwnd, pid) of a ShockwaveFlash window, preferring `title`."""
    import win32gui
    import win32process

    found = []

    def _cb(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            if win32gui.GetClassName(hwnd) != "ShockwaveFlash":
                return
            _, p = win32process.GetWindowThreadProcessId(hwnd)
            found.append((hwnd, int(p), win32gui.GetWindowText(hwnd)))
        except Exception:
            pass

    win32gui.EnumWindows(_cb, None)
    if title:
        for hwnd, pid, t in found:
            if t.lower().strip() == title.lower().strip():
                return hwnd, pid
    if found:
        return found[0][0], found[0][1]
    return None, None


class VoHanTrainer:
    """Finds the auto-turn counter for a client and pins it at its current value."""

    def __init__(self, on_log=None):
        import postinput
        import imgProcess
        import auto_unlimited

        postinput.guard_input_apis()
        self.input = postinput
        self.img = imgProcess
        self._mem = auto_unlimited
        self._templates = {
            "on": imgProcess.getImg(os.path.join(HERE, "img", "thai_co", "Auto.png")),
            "off": imgProcess.getImg(os.path.join(HERE, "img", "thai_co", "Auto_Tat.png")),
        }
        self._log = on_log or (lambda _m: None)
        self.pid = None
        self.hwnd = None
        self.point = (0, 0)
        self._cm = None
        self.proc = None
        self.addr = None
        self.freeze_value = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.rewrites = 0

    # -- logging ---------------------------------------------------------
    def log(self, msg: str) -> None:
        self._log(msg)

    # -- attach / detach -------------------------------------------------
    def attach(self, pid: int, hwnd: int, point: tuple[int, int] = (1028, 606)):
        self.detach()
        self.pid, self.hwnd, self.point = pid, hwnd, tuple(point)
        self._cm = Process.open_process(pid)
        self.proc = self._cm.__enter__()
        ctypes.windll.user32.ShowWindow(hwnd, 9)
        time.sleep(0.2)

    def detach(self):
        self.stop_freeze()
        if self._cm is not None:
            try:
                self._cm.__exit__(None, None, None)
            except Exception:
                pass
        self._cm = None
        self.proc = None
        self.addr = None

    # -- Auto button state ----------------------------------------------
    def _capture(self):
        """Grab the game window even while it is covered by the app's webview.

        GetWindowDC only sees the on-screen pixels, so a window behind another
        comes back blank. PrintWindow with PW_RENDERFULLCONTENT renders the
        window's own content regardless of what is on top."""
        u = ctypes.windll.user32
        gdi = ctypes.windll.gdi32
        if u.IsIconic(self.hwnd):
            u.ShowWindow(self.hwnd, 9)
        rect = ctypes.wintypes.RECT()
        u.GetWindowRect(self.hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 0 or h <= 0:
            return None
        # The Auto button point is client-relative; the PrintWindow frame is the
        # whole window, so remember the client offset to translate the point.
        origin = ctypes.wintypes.POINT(0, 0)
        u.ClientToScreen(self.hwnd, ctypes.byref(origin))
        self._off = (origin.x - rect.left, origin.y - rect.top)
        hdc = u.GetWindowDC(self.hwnd)
        if not hdc:
            return None
        mdc = gdi.CreateCompatibleDC(hdc)
        bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
        gdi.SelectObject(mdc, bmp)
        try:
            u.PrintWindow(self.hwnd, mdc, 2)   # PW_RENDERFULLCONTENT
            bih = _BITMAPINFO()
            bih.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bih.bmiHeader.biWidth = w
            bih.bmiHeader.biHeight = -h
            bih.bmiHeader.biPlanes = 1
            bih.bmiHeader.biBitCount = 32
            buf = ctypes.create_string_buffer(w * h * 4)
            gdi.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), 0)
            arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].copy()
        finally:
            gdi.DeleteObject(bmp)
            gdi.DeleteDC(mdc)
            u.ReleaseDC(self.hwnd, hdc)
        return arr

    def auto_is_on(self) -> bool | None:
        """Read the Auto button state by the gold X overlay it shows when off.

        Template matching is unreliable here because the off-state draws a large
        gold X across the button face; a pixel count of gold vs. blue in the
        button rectangle is robust to that."""
        a = self._capture()
        if a is None:
            return None
        ox, oy = getattr(self, "_off", (0, 0))
        x, y = self.point[0] + ox, self.point[1] + oy
        h, w = a.shape[0], a.shape[1]
        x0, y0 = max(0, x - 30), max(0, y - 30)
        x1, y1 = min(w, x + 26), min(h, y + 12)
        if x1 <= x0 or y1 <= y0:
            return None
        r = a[y0:y1, x0:x1]
        R, G, B = r[:, :, 0].astype(int), r[:, :, 1].astype(int), r[:, :, 2].astype(int)
        gold = int(((R > 150) & (G > 120) & (B < 90)).sum())
        # A gold X spans far more pixels than the thin gold button border.
        return gold < 90

    def ensure_auto_on(self) -> None:
        for _ in range(4):
            state = self._read_state_stable()
            if state is True:
                return
            if state is None:
                raise RuntimeError("Không đọc được cửa sổ game — để cửa sổ hiện rồi thử lại")
            self.input.click(self.hwnd, self.point)
            time.sleep(SETTLE)
        self.log("cảnh báo: không xác nhận được Auto đang bật")

    # -- memory ----------------------------------------------------------
    def _read(self, addr=None) -> int:
        a = self.addr if addr is None else addr
        return self.proc.read_memory(a, ctypes.c_int()).value

    def _write(self, value: int, addr=None) -> None:
        a = self.addr if addr is None else addr
        self.proc.write_memory(a, ctypes.c_int(value))

    def _snapshot(self):
        mem = self._mem
        regions = {}
        for mbi in mem.iter_regions(self.proc.process_handle):
            if not mem._readable(mbi) or not mem._active(mbi) or not mem._writable(mbi):
                continue
            region = int(mbi.RegionSize)
            if region <= 0 or region > mem.MAX_REGION_BYTES:
                continue
            base = int(mbi.BaseAddress)
            try:
                chunk = mem.read_bytes(self.proc.process_handle, base, region)
            except mem.MemoryError_:
                continue
            skew = (-base) % 4
            buf = chunk[skew:]
            count = len(buf) // 4
            if count <= 0:
                continue
            regions[base + skew] = np.frombuffer(buf[:count * 4], dtype="<i4").copy()
        return regions

    def _read_state_stable(self) -> bool | None:
        """auto_is_on with a couple of retries — capture can come back empty for
        one frame right after a click or while the game redraws."""
        for _ in range(3):
            state = self.auto_is_on()
            if state is not None:
                return state
            time.sleep(0.12)
        return None

    def _toggle_and_expect(self, want_on: bool) -> bool:
        """Click the Auto button until the window shows the requested state.
        Returns True once confirmed, False if it never changes (busy/combat)."""
        for attempt in range(6):
            state = self._read_state_stable()
            if state is None:
                self.log(f"toggle {'on' if want_on else 'off'}: không đọc được cửa sổ")
                time.sleep(0.2)
                continue
            if state == want_on:
                return True
            self.input.click(self.hwnd, self.point)
            time.sleep(SETTLE + 0.15)
        final = self._read_state_stable()
        self.log(f"toggle {'on' if want_on else 'off'} thất bại (state={final})")
        return final == want_on

    def _narrow(self, value: int) -> int | None:
        addrs = list(self.proc.search_all_memory(ctypes.c_int(value)))
        self.log(f"quét {value}: {len(addrs)} địa chỉ")
        if not addrs:
            self.log(f"không có địa chỉ nào = {value}")
            return None
        for step in range(6):
            if len(addrs) <= 1:
                break
            # Auto ON -> OFF; if the click does not land the counter won't zero
            # out and the filter below returns nothing, so confirm the toggle.
            if not self._toggle_and_expect(False):
                self.log("không tắt được Auto — game đang bận (combat/loading)?")
                return None
            off = self.proc.search_addresses(addrs, ctypes.c_int(0))
            if not self._toggle_and_expect(True):
                self.log("không bật lại được Auto")
                return None
            back = self.proc.search_addresses(list(off), ctypes.c_int(value))
            self.log(f"vòng {step + 1}: {len(addrs)} -> off==0 {len(list(off))} -> on=={value} {len(list(back))}")
            addrs = list(back)
            if not addrs:
                self.log("hết địa chỉ - sai vị trí nút Auto?")
                return None
        return addrs[0] if len(addrs) == 1 else None

    # -- public find -----------------------------------------------------
    def find(self, value: int = MAX_TURNS) -> int | None:
        """Scan `value`, isolate the counter, and prepare to hold that value."""
        if self.proc is None:
            raise RuntimeError("chưa gắn vào game")
        self.ensure_auto_on()
        addr = self._narrow(int(value))
        if addr is None:
            return None
        self.addr, self.freeze_value = addr, int(value)
        self.log(f"bộ đếm = 0x{self.addr:08X} = {self.freeze_value}")
        return self.addr

    def autodetect(self) -> int | None:
        """Infer the current value with no input (less reliable than typing it)."""
        if self.proc is None:
            raise RuntimeError("chưa gắn vào game")
        self.ensure_auto_on()
        on1 = self._snapshot()
        self.input.click(self.hwnd, self.point)
        time.sleep(SETTLE)
        off = self._snapshot()
        self.input.click(self.hwnd, self.point)
        time.sleep(SETTLE)
        on2 = self._snapshot()

        def small_positive(regions):
            out = {}
            for base, arr in regions.items():
                mask = (arr >= 1) & (arr <= MAX_TURNS)
                for j in np.nonzero(mask)[0]:
                    out[base + int(j) * 4] = int(arr[j])
            return out

        s1, so, s2 = small_positive(on1), small_positive(off), small_positive(on2)
        candidates = []
        for addr, n in s1.items():
            if addr in so:
                continue
            if s2.get(addr) == n:
                candidates.append((addr, n))
        self.log(f"ứng viên N->0->N: {len(candidates)}")
        if not candidates:
            self.log("không thấy bộ đếm - nhập số lượt đang hiện để tìm chính xác hơn")
            return None
        candidates.sort(key=lambda h: h[1], reverse=True)
        self.addr, self.freeze_value = candidates[0]
        self.log(f"bộ đếm = 0x{self.addr:08X} = {self.freeze_value} (tự dò)")
        return self.addr

    # -- freeze ----------------------------------------------------------
    def start_freeze(self) -> None:
        if self.addr is None or self.freeze_value is None:
            raise RuntimeError("chưa tìm được địa chỉ")
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.rewrites = 0
        self._thread = threading.Thread(target=self._freeze, daemon=True)
        self._thread.start()

    def _freeze(self) -> None:
        while not self._stop.is_set():
            try:
                with self._lock:
                    if self._read() != self.freeze_value:
                        self._write(self.freeze_value)
                        self.rewrites += 1
            except Exception as exc:  # process gone / handle closed
                self.log(f"lỗi giữ lượt: {exc}")
                return
            self._stop.wait(FREEZE_MS / 1000)
        self.log(f"dừng giữ lượt ({self.rewrites} lần ghi đè)")

    def stop_freeze(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def current_value(self) -> int | None:
        if self.proc is None or self.addr is None:
            return None
        try:
            with self._lock:
                return self._read()
        except Exception:
            return None
