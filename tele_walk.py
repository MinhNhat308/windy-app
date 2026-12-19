"""Di chuyển tới một toạ độ thế giới bằng click PostMessage.

Ghi thẳng toạ độ vào RAM đổi được con số nhưng server không nhận: client chỉ
gửi `udcr`/`udcp` khi có thao tác chuột thật (xem `Player.routeTo` và
`StageMain.mouseUpHandler`), nên mọi vị trí ghi thẳng vào bộ nhớ đều bị server
bỏ qua và nhân vật ở lại điểm spawn của map. Đi bộ thì server chấp nhận.

Điểm click luôn được quy về toạ độ client nằm trong vùng sân chơi; nếu cú click
rơi vào chỗ không đi được (đá, cây, mép nước) thì client bỏ lệnh và nhân vật
đứng im — vòng lặp dưới đây nhận ra điều đó qua việc toạ độ không đổi, rồi
giảm quãng bước và lách hướng thay vì bấm lại y nguyên.
"""

from __future__ import annotations

import math
import time

import win32gui

import postinput

# Tỉ lệ đo trên client 1050x685 lúc đứng đất; nhân theo bề rộng cho cỡ khác.
_PX_PER_UNIT_AT_REFERENCE = 10.34
_REFERENCE_WIDTH = 1050.0

# Vùng sân chơi an toàn theo tỉ lệ cửa sổ. Panel nhiệm vụ bên phải bắt đầu
# quanh x=930/1050 và thanh kỹ năng dưới quanh y=580/686 — click vào đó mở UI
# chứ không đi, tệ hơn là bấm trúng nút chuyển map.
_SAFE_X = (0.16, 0.855)
_SAFE_Y = (0.16, 0.80)


def _geometry(hwnd: int) -> tuple[int, int, int, int]:
    _, _, right, bottom = win32gui.GetClientRect(hwnd)
    return right, bottom, right // 2, bottom // 2


def _initial_scale(hwnd: int) -> float:
    width, _, _, _ = _geometry(hwnd)
    return _PX_PER_UNIT_AT_REFERENCE * (width / _REFERENCE_WIDTH)


def _read_xy(proc, addr_x, addr_y, read_f64) -> tuple[float, float]:
    return read_f64(proc, addr_x) / 10.0, read_f64(proc, addr_y) / 10.0


def wait_idle(
    proc,
    addr_x,
    addr_y,
    read_f64,
    *,
    timeout_s: float = 9.0,
    settle_s: float = 0.55,
    epsilon: float = 0.08,
    stable_reads: int = 3,
) -> tuple[float, float]:
    """Đợi nhân vật đứng yên thật rồi trả toạ độ đã ổn định.

    Một route nhiều waypoint có thể tạm lặng giữa hai chặng, nên chỉ một lần
    đọc không đổi là chưa đủ; phải thấy `stable_reads` lần liên tiếp.
    """
    last = _read_xy(proc, addr_x, addr_y, read_f64)
    still = 1
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(settle_s)
        now = _read_xy(proc, addr_x, addr_y, read_f64)
        if abs(now[0] - last[0]) < epsilon and abs(now[1] - last[1]) < epsilon:
            still += 1
            if still >= stable_reads:
                return now
        else:
            still = 1
        last = now
    return last


def _fit_vector(
    width: int, height: int, cx: int, cy: int, vx: float, vy: float
) -> tuple[int, int, float]:
    """Co ngắn vector click cho vừa vùng sân chơi, không bẻ hướng.

    Kẹp riêng từng trục thì điểm click bị đẩy sang chỗ khác hướng đích, và
    phép hiệu chỉnh tỉ lệ đọc cú đi đó thành "tỉ lệ sai" — đã đo ra tỉ lệ nhảy
    từ 10.34 lên 39.8 sau đúng một cú click bị kẹp. Trả kèm hệ số co để vòng
    lặp bỏ qua hiệu chỉnh cho những cú đã bị rút ngắn.
    """
    lo_x, hi_x = width * _SAFE_X[0], width * _SAFE_X[1]
    lo_y, hi_y = height * _SAFE_Y[0], height * _SAFE_Y[1]
    k = 1.0
    if vx > 0:
        k = min(k, (hi_x - cx) / vx)
    elif vx < 0:
        k = min(k, (lo_x - cx) / vx)
    if vy > 0:
        k = min(k, (hi_y - cy) / vy)
    elif vy < 0:
        k = min(k, (lo_y - cy) / vy)
    k = max(0.0, k)
    return int(cx + vx * k), int(cy + vy * k), k


def walk_to(
    hwnd: int,
    proc,
    addr_x,
    addr_y,
    read_f64,
    tx: float,
    ty: float,
    *,
    tol: float = 4.0,
    max_steps: int = 26,
    max_dead: int = 7,
    deadline_s: float = 25.0,
    abort=None,
    unblock=None,
) -> dict:
    """Click từng bước tới (tx, ty), tự hiệu chỉnh tỉ lệ và lách vật cản.

    `abort` là hàm đọc trạng thái bên ngoài; vòng lặp dừng ngay khi nó trả về
    giá trị khác lúc bắt đầu — một cú click rơi vào nút UI có thể đổi map, và
    đi tiếp trên map khác chỉ cất nhân vật sang chỗ không liên quan. `unblock`
    gọi khi click liên tiếp không ăn, để đóng dialog đang chặn sân.
    """
    width, height, cx, cy = _geometry(hwnd)
    scale = _initial_scale(hwnd)
    trace: list[dict] = []
    prev: tuple[float, float] | None = None
    last_px: tuple[float, float] | None = None
    last_fit = 1.0
    dead = 0
    shrink = 1.0
    detours = 0
    deadline = time.time() + deadline_s
    guard = abort() if abort else None

    for step in range(max_steps):
        x, y = wait_idle(proc, addr_x, addr_y, read_f64)
        if abort and abort() != guard:
            trace.append({"aborted": "state changed"})
            break

        if prev is not None and last_px is not None:
            moved = math.hypot(x - prev[0], y - prev[1])
            asked = math.hypot(*last_px)
            if asked > 30 and moved < 0.5:
                # Cú click không ăn: điểm click rơi vào chỗ không đi được, một
                # dialog đang chặn, hoặc client còn đang bận route cũ.
                dead += 1
                shrink = max(0.2, shrink * 0.5)
                if dead == 2 and unblock:
                    # Dialog của NPC/shop nuốt mọi cú click trên sân; đóng nó
                    # rồi mới đi tiếp được.
                    unblock()
            else:
                dead = 0
                # Cú click bị rút ngắn thì quãng đi không còn tỉ lệ với vector
                # đã bấm, hiệu chỉnh theo nó sẽ kéo tỉ lệ lệch hẳn.
                if asked > 30 and moved > 1.0 and last_fit > 0.98:
                    scale = 0.5 * scale + 0.5 * (asked / moved)
                shrink = min(1.0, shrink * 1.6)

        remaining = math.hypot(tx - x, ty - y)
        trace.append({"x": round(x, 2), "y": round(y, 2),
                      "remaining": round(remaining, 2),
                      "scale": round(scale, 3), "dead": dead})
        if remaining <= tol:
            return {"ok": True, "x": x, "y": y, "remaining": remaining,
                    "steps": step, "scale": scale, "trace": trace}
        if dead >= max_dead or time.time() > deadline:
            break

        vx, vy = (tx - x) * scale * shrink, (ty - y) * scale * shrink

        # Bị chặn hai lần ở cùng một hướng thì lách vuông góc: đường thẳng tới
        # đích có vật cản, bấm lại y nguyên chỉ lặp lại đúng cú click chết.
        if dead >= 2:
            detours += 1
            side = 1.0 if detours % 2 else -1.0
            lateral = max(abs(vx), abs(vy)) * 0.9
            vx, vy = ((-side * lateral, vy * 0.35) if abs(vy) >= abs(vx)
                      else (vx * 0.35, side * lateral))

        px, py, fit = _fit_vector(width, height, cx, cy, vx, vy)
        dx, dy = px - cx, py - cy
        if math.hypot(dx, dy) < 4:
            break

        postinput.click(hwnd, (px, py), hold=0.05, after=0.2)
        prev, last_px = (x, y), (dx, dy)
        last_fit = fit
        # Đợi route của chính cú click này chạy xong hẳn rồi mới đo lại.
        time.sleep(0.45)
        wait_idle(proc, addr_x, addr_y, read_f64)

    x, y = wait_idle(proc, addr_x, addr_y, read_f64)
    remaining = math.hypot(tx - x, ty - y)
    return {"ok": remaining <= tol, "x": x, "y": y, "remaining": remaining,
            "steps": len(trace), "scale": scale, "trace": trace}
