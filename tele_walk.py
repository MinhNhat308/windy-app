"""Di chuyển tới một toạ độ thế giới bằng click PostMessage.

Ghi thẳng toạ độ vào RAM đổi được con số nhưng server không nhận: client chỉ
gửi `udcr`/`udcp` khi có thao tác chuột thật (xem `Player.routeTo` và
`StageMain.mouseUpHandler`), nên mọi vị trí ghi thẳng vào bộ nhớ đều bị server
bỏ qua và nhân vật ở lại điểm spawn của map. Đi bộ thì server chấp nhận.

Điểm click luôn được quy về toạ độ client nằm trong vùng sân chơi; nếu cú click
rơi vào chỗ không đi được (đá, cây, mép nước) thì client bỏ lệnh và nhân vật
đứng im — vòng lặp dưới đây nhận ra điều đó qua việc toạ độ không đổi, rồi
giảm quãng bước và lách hướng thay vì bấm lại y nguyên.

Mỗi cú click được theo dõi theo hai pha: chờ nhân vật bắt đầu nhúc nhích, rồi
chờ nó dừng hẳn. Đo trên client 1050x686: nhúc nhích sau 0.17 s, đi 25 đơn vị
mất 1.1 s. Chờ cố định thì hoặc thiếu hoặc thừa, nên vòng lặp tự dò.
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

# Nhân vật nhúc nhích sau khoảng 0.17 s; quá 0.6 s mà vẫn đứng im thì cú click
# đã bị bỏ, không phải đang chờ.
_START_TIMEOUT_S = 0.6
_MOVED_EPS = 0.25

# Quãng trượt dọc vật cản, tính theo đơn vị bản đồ chứ không theo pixel: một
# bước trượt ngắn hơn bề rộng bức tường thì không bao giờ vượt qua được nó.
_DETOUR_UNITS = 12.0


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
    timeout_s: float = 6.0,
    settle_s: float = 0.1,
    epsilon: float = 0.08,
    stable_reads: int = 3,
) -> tuple[float, float]:
    """Đợi nhân vật đứng yên thật rồi trả toạ độ đã ổn định.

    Một route nhiều waypoint có thể tạm lặng giữa hai chặng, nên chỉ một lần
    đọc không đổi là chưa đủ; phải thấy `stable_reads` lần liên tiếp. Nhịp đọc
    đặt sát ngưỡng phản hồi của client để lần gọi này không tự nó thành phần
    chậm nhất của cả lần tele.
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


def _settle(proc, addr_x, addr_y, read_f64, *, interval: float = 0.06,
            epsilon: float = 0.08, stable_reads: int = 3,
            timeout_s: float = 5.0) -> tuple[float, float]:
    """Chờ tới khi toạ độ thôi đổi, trả vị trí cuối."""
    last = _read_xy(proc, addr_x, addr_y, read_f64)
    still = 0
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(interval)
        now = _read_xy(proc, addr_x, addr_y, read_f64)
        if abs(now[0] - last[0]) < epsilon and abs(now[1] - last[1]) < epsilon:
            still += 1
            if still >= stable_reads:
                return now
        else:
            still = 0
        last = now
    return last


def _click_and_follow(
    hwnd, proc, addr_x, addr_y, read_f64, px: int, py: int, before: tuple[float, float]
) -> tuple[float, float, bool]:
    """Bấm một cú rồi theo dõi nhân vật tới lúc dừng.

    Trả (vị trí cuối, có nhúc nhích không). Chờ cố định thì hoặc cắt ngang
    route còn đang chạy, hoặc ngồi không thêm vài giây mỗi bước.
    """
    postinput.click(hwnd, (px, py), hold=0.05, after=0.0)
    deadline = time.time() + _START_TIMEOUT_S
    while time.time() < deadline:
        time.sleep(0.05)
        now = _read_xy(proc, addr_x, addr_y, read_f64)
        if math.hypot(now[0] - before[0], now[1] - before[1]) > _MOVED_EPS:
            return (*_settle(proc, addr_x, addr_y, read_f64), True)
    return (*_read_xy(proc, addr_x, addr_y, read_f64), False)


def walk_to(
    hwnd: int,
    proc,
    addr_x,
    addr_y,
    read_f64,
    tx: float,
    ty: float,
    *,
    tol: float = 1.5,
    max_steps: int = 20,
    max_dead: int = 5,
    deadline_s: float = 30.0,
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
    detour_side = 0.0
    detour_start = 0.0
    tried_unblock = False
    deadline = time.time() + deadline_s
    guard = abort() if abort else None
    steps = 0

    while steps < max_steps and time.time() < deadline:
        x, y = _read_xy(proc, addr_x, addr_y, read_f64)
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
                shrink = max(0.2, shrink * 0.55)
                if dead >= 2 and unblock and not tried_unblock:
                    # Dialog của NPC/shop nuốt mọi cú click trên sân; đóng nó
                    # rồi mới đi tiếp được. Chỉ một lần: ESC giữa route bình
                    # thường chỉ làm chậm, còn mở panel thì đóng luôn.
                    tried_unblock = True
                    unblock()
            else:
                dead = 0
                # Cú click bị rút ngắn thì quãng đi không còn tỉ lệ với vector
                # đã bấm, hiệu chỉnh theo nó sẽ kéo tỉ lệ lệch hẳn.
                if asked > 30 and moved > 1.0 and last_fit > 0.98:
                    scale = 0.6 * scale + 0.4 * (asked / moved)
                shrink = min(1.0, shrink * 1.5)

        remaining = math.hypot(tx - x, ty - y)
        trace.append({"x": round(x, 2), "y": round(y, 2),
                      "remaining": round(remaining, 2),
                      "scale": round(scale, 3), "dead": dead})
        if remaining <= tol:
            return {"ok": True, "x": x, "y": y, "remaining": remaining,
                    "steps": steps, "scale": scale, "trace": trace}
        if dead >= max_dead:
            break

        vx, vy = (tx - x) * scale * shrink, (ty - y) * scale * shrink

        # Bị chặn thì trượt dọc vật cản: đi vuông góc với hướng đích và giữ
        # nguyên một phía cho tới khi có tiến bộ. Đổi phía mỗi bước thì nhân vật
        # chỉ dao động trước bức tường — đo được 20 bước không nhích khỏi y=28.8
        # khi NPC nằm sau vách đá.
        if dead >= 2:
            gx, gy = tx - x, ty - y
            norm = math.hypot(gx, gy) or 1.0
            if detour_side == 0.0:
                detour_side = 1.0 if detours % 2 == 0 else -1.0
                detour_start = remaining
            elif remaining > detour_start - 1.0:
                # Trượt dọc mà không tới gần hơn: hoặc bức tường dài hơn bước
                # trượt, hoặc đã tới đúng góc chết. Đổi phía và trượt xa hơn;
                # giữ nguyên phía thì đứng mãi trước cùng một bức tường.
                detours += 1
                detour_side = -detour_side
                detour_start = remaining
            lateral = _DETOUR_UNITS * scale * shrink * (1.0 + 0.5 * detours)
            vx = -gy / norm * lateral * detour_side
            vy = gx / norm * lateral * detour_side

        px, py, fit = _fit_vector(width, height, cx, cy, vx, vy)
        dx, dy = px - cx, py - cy
        if math.hypot(dx, dy) < 4:
            break

        steps += 1
        now_x, now_y, moved_any = _click_and_follow(
            hwnd, proc, addr_x, addr_y, read_f64, px, py, (x, y)
        )
        prev, last_px = (x, y), (dx, dy)
        last_fit = fit
        if not moved_any:
            # Client bỏ cú click; vòng lặp tự đếm là click chết ở bước sau.
            prev = (x, y)
        x, y = now_x, now_y

    x, y = wait_idle(proc, addr_x, addr_y, read_f64)
    remaining = math.hypot(tx - x, ty - y)
    return {"ok": remaining <= tol, "x": x, "y": y, "remaining": remaining,
            "steps": steps, "scale": scale, "trace": trace}
