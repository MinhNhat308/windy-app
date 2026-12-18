"""Auto farm: teleport to a target map, open the in-game minimap, and click the
monster dots on it so the character walks to them and triggers random
encounters; the auto attacker (with the turn counter held) clears the fights.

Walking, not flying, is the default: while flying the game skips encounters.
Only three maps are flown for farming (they are sky maps reached by flight):
Điêu Linh Thôn, Thiên Đường Thần Thánh, Thiên Không Thành.

The minimap ("Bản đồ", the globe button, NOT the M world map) draws monster
spawns as cyan butterfly markers. We detect those, click them one by one, and
the character walks there.

PostMessage input only.
"""
from __future__ import annotations

import threading
import time

import cv2
import numpy as np

import auto_vo_han as _vh
import tele_bmx_exact as _bx
import tele_npc_fast as _tn
import auto_unlimited as _au

# Fly-farm maps: these three are sky maps reached by flight and ARE farmed while
# flying. They are the only maps where flying is allowed.
FLY_FARM_MAPS = {"Điêu Linh Thôn", "Thiên Đường Thần Thánh", "Thiên Không Thành"}

# Safe maps: any node whose name is a settlement — "Thôn" (village), "Thành"
# (city) or "Tộc" (clan) — has no monsters, so farming there is pointless. The
# three fly-farm maps above are the exception: they carry those words in their
# names but are still monster fields.
SAFE_SUFFIXES = ("Thôn", "Thành", "Tộc")


def is_safe_map(map_name: str) -> bool:
    """Whether a map has no monsters, per the authoritative game data first.

    map_table.json carries basicBattleRate and safeFlag; a map with battle_rate
    <= 0 or safe_flag == 1 has no monsters. When the map is not in the table we
    fall back to the name rule: settlements (Thôn/Thành/Tộc) are safe, except
    the fly-farm sky maps which do have monsters."""
    row = _MAP_TABLE.get(map_name.strip()) or _MAP_TABLE_FOLD.get(_fold(map_name))
    if row is not None:
        return row.get("battle_rate", 0) <= 0 or row.get("safe_flag", 0) == 1
    if map_name in FLY_FARM_MAPS:
        return False
    return any(map_name.strip().endswith(s) for s in SAFE_SUFFIXES)


def farmable_maps() -> list[str]:
    """Maps that actually spawn monsters (battle_rate>0 and safe_flag==0)."""
    names = [m["name"] for m in _MAP_TABLE.values()
             if m.get("battle_rate", 0) > 0 and m.get("safe_flag", 0) == 0]
    # keep a stable, deduped order
    seen = set()
    ordered = []
    for n in names:
        if n not in seen:
            seen.add(n)
            ordered.append(n)
    return ordered


def _load_map_ids() -> dict[str, int]:
    """Map name -> id from resources/map_data.txt (clickX clickY Name ID)."""
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "resources", "map_data.txt")
    ids = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                parts = line.split("\t")
                if len(parts) >= 4:
                    try:
                        ids[parts[2].strip()] = int(parts[3])
                    except ValueError:
                        pass
    except OSError:
        pass
    return ids


def _load_map_table() -> dict[str, dict]:
    """Map name -> game-data row from resources/map_table.json (battle_rate,
    flyable, safe_flag, min/max). This is the authoritative monster/安全 source."""
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "resources", "map_table.json")
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for m in data.get("all", []):
            out[m["name"]] = m
    except (OSError, ValueError):
        pass
    return out


def _fold(s: str) -> str:
    """Fold Vietnamese accents so 'Chỉ' and 'Chi' compare equal."""
    import unicodedata
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").strip().lower()


def _load_map_spawns() -> dict[int, dict]:
    """Map id -> spawn summary (count, boss, min/max/avg monster level)."""
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "resources", "map_spawns.json")
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        for k, v in raw.items():
            try:
                out[int(k)] = v
            except ValueError:
                pass
    except (OSError, ValueError):
        pass
    return out


_MAP_IDS = _load_map_ids()
_MAP_TABLE = _load_map_table()
_MAP_SPAWNS = _load_map_spawns()
# accent-insensitive lookups so callers can pass either spelling
_MAP_IDS_FOLD = {_fold(k): v for k, v in _MAP_IDS.items()}
_MAP_TABLE_FOLD = {_fold(k): v for k, v in _MAP_TABLE.items()}


def cli_map_id(map_name: str) -> int:
    v = _MAP_IDS.get(map_name.strip())
    if v is not None:
        return v
    return _MAP_IDS_FOLD.get(_fold(map_name), -1)


def suggest_maps(char_level: int, limit: int = 6) -> list[dict]:
    """Farmable maps whose monster level suits `char_level` (within ~8 levels),
    best match first, from the real spawn table."""
    picks = []
    for mid, sp in _MAP_SPAWNS.items():
        row = _MAP_TABLE.get(sp.get("name", "")) or _MAP_TABLE_FOLD.get(_fold(sp.get("name", "")))
        if not row or row.get("battle_rate", 0) <= 0 or row.get("safe_flag", 0) == 1:
            continue
        avg = sp.get("avg_lv", 0)
        if avg <= 0:
            continue
        diff = abs(avg - char_level)
        if diff > 8:
            continue
        picks.append({
            "name": sp["name"],
            "id": mid,
            "avg_lv": avg,
            "min_lv": sp.get("min_lv"),
            "max_lv": sp.get("max_lv"),
            "spawns": sp.get("spawns"),
            "fly": sp["name"] in FLY_FARM_MAPS,
            "diff": round(diff, 1),
        })
    picks.sort(key=lambda p: p["diff"])
    return picks[:limit]


def _load_map_loot() -> dict[int, dict]:
    """Map id -> {name, item_kinds, total_weight, items:[{name,weight,...}]}."""
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "resources", "map_loot.json")
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        for k, v in raw.items():
            try:
                out[int(k)] = v
            except ValueError:
                pass
    except (OSError, ValueError):
        pass
    return out


_MAP_LOOT = _load_map_loot()
# drop rate is on a 0..50000 scale (server: rand(1..50000) <= rate)
LOOT_SCALE = 50000


def suggest_by_loot(keyword: str = "", limit: int = 10,
                    char_level: int = 0) -> list[dict]:
    """Rank maps by how much of a given resource they drop.

    `keyword` matches item names (accent-insensitive); empty keyword ranks by
    total distinct items and total drop weight. When `char_level` is given, maps
    whose monsters are far above the character are pushed down."""
    kw = _fold(keyword) if keyword else ""
    picks = []
    for mid, e in _MAP_LOOT.items():
        items = e.get("items", [])
        if kw:
            matched = [it for it in items if kw in _fold(it.get("name", ""))]
            if not matched:
                continue
            weight = sum(it.get("weight", 0) for it in matched)
            top = matched[0]
        else:
            weight = e.get("total_weight", 0)
            top = items[0] if items else {}
        sp = _MAP_SPAWNS.get(mid, {})
        avg = sp.get("avg_lv", 0)
        row = _MAP_TABLE.get(e.get("name", "")) or _MAP_TABLE_FOLD.get(_fold(e.get("name", "")))
        if row and (row.get("battle_rate", 0) <= 0 or row.get("safe_flag", 0) == 1):
            continue
        picks.append({
            "name": e.get("name", ""),
            "id": mid,
            "weight": weight,
            "top_item": top.get("name", ""),
            "top_pct": round(top.get("weight", 0) / LOOT_SCALE * 100, 2),
            "item_kinds": e.get("item_kinds", 0),
            "avg_lv": avg,
            "fly": e.get("name", "") in FLY_FARM_MAPS,
            "too_high": bool(char_level and avg and avg > char_level + 10),
        })
    picks.sort(key=lambda p: (p["too_high"], -p["weight"]))
    return picks[:limit]


# Farm rotation: only real monster fields, walking unless in FLY_FARM_MAPS.
DEFAULT_MAPS = [
    "Thiên Không Thành",
    "Điêu Linh Thôn",
    "Thiên Đường Thần Thánh",
    "Chi Phong Cốc",
    "Quân Cổ Đạo",
    "Phục Ma Cốc",
    "Ngọc Phong Lâm",
    "Kỳ Thạch Địa",
    "Linh Lan",
    "Tuyết Lâm",
]

# The minimap globe button (client coords in the 1050x686 client area).
MAP_BUTTON = (905, 122)
# Client -> PrintWindow frame offset (frame is the whole window incl. border).
FRAME_OFF = (8, 31)
# Minimap interior in *frame* coords where monster dots are drawn.
MINIMAP_BOX = (285, 105, 680, 420)

# Cyan butterfly marker: low red, high green+blue.
def _cyan_mask(rgb: np.ndarray) -> np.ndarray:
    R = rgb[:, :, 0].astype(int)
    G = rgb[:, :, 1].astype(int)
    B = rgb[:, :, 2].astype(int)
    return ((R < 120) & (G > 150) & (B > 150)).astype(np.uint8)


class AutoFarm:
    """One client, background thread: rotate/pick maps, walk to monsters."""

    def __init__(self, title: str, maps=None, duration_min: float = 0.0,
                 forever: bool = False, on_log=None, on_status=None):
        self.title = title
        self.maps = list(maps) if maps else list(DEFAULT_MAPS)
        self.duration_s = max(0.0, float(duration_min) * 60.0) if not forever else 0.0
        self.forever = forever
        self._log_fn = on_log or (lambda _m: None)
        self._status_fn = on_status or (lambda _s: None)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._trainer: _vh.VoHanTrainer | None = None
        self._status = {
            "running": False, "current_map": "", "map_index": 0,
            "maps": self.maps, "fights": 0, "turns_held": None,
            "walked": 0, "forever": forever, "duration_min": duration_min,
            "elapsed_min": 0.0, "total_exp": 0,
        }
        self._lock = threading.Lock()
        import postinput
        postinput.guard_input_apis()
        self._input = postinput
        from exp_reader import ExpReader
        self._exp = ExpReader(title)

    # -- logging / status ------------------------------------------------
    def log(self, msg: str) -> None:
        self._log_fn(msg)

    def _set_status(self, **kw) -> None:
        with self._lock:
            self._status.update(kw)
        self._status_fn(self.snapshot())

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._status)

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    # -- turn hold -------------------------------------------------------
    def _ensure_turn_hold(self, hwnd: int, pid: int) -> None:
        if self._trainer is not None:
            return
        try:
            tr = _vh.VoHanTrainer(on_log=self.log)
            tr.attach(pid, hwnd, (1028, 606))
            addr = tr.find(value=150)
            if addr is not None:
                tr.start_freeze()
                self._trainer = tr
                self._set_status(turns_held=tr.freeze_value)
                self.log(f"giữ {tr.freeze_value} lượt tại 0x{addr:08X}")
            else:
                tr.detach()
        except Exception as e:                              # noqa: BLE001
            self.log(f"giữ lượt lỗi: {e}")

    # -- minimap ---------------------------------------------------------
    def _capture_frame(self) -> np.ndarray | None:
        t = _vh.VoHanTrainer()
        hwnd, _ = _vh.find_flash_window(self.title)
        if not hwnd:
            return None
        t.hwnd = hwnd
        return t._capture()

    def _monster_dots(self) -> list[tuple[int, int]]:
        """Return monster-dot centres in *client* coords (click-ready)."""
        frame = self._capture_frame()
        if frame is None:
            return []
        X0, Y0, X1, Y1 = MINIMAP_BOX
        roi = frame[Y0:Y1, X0:X1]
        if roi.size == 0:
            return []
        mask = _cyan_mask(roi)
        n, _, stats, cent = cv2.connectedComponentsWithStats(mask, connectivity=8)
        offx, offy = FRAME_OFF
        dots = []
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= 25:      # ignore stray pixels
                cx, cy = cent[i]
                dots.append((int(X0 + cx) - offx, int(Y0 + cy) - offy))
        return dots

    def _open_minimap(self, hwnd: int) -> None:
        for _ in range(3):
            self._input.press(hwnd, "esc")
            time.sleep(0.15)
        self._input.click(hwnd, MAP_BUTTON)
        time.sleep(1.1)

    def _close_minimap(self, hwnd: int) -> None:
        for _ in range(2):
            self._input.press(hwnd, "esc")
            time.sleep(0.15)

    # -- map hop ---------------------------------------------------------
    def _green_nodes(self, frame: np.ndarray) -> list[tuple[int, int]]:
        """Detect the green map-node markers on an open world map, in client
        coords. Nodes are small solid-green circles on the parchment."""
        R = frame[:, :, 0].astype(int)
        G = frame[:, :, 1].astype(int)
        B = frame[:, :, 2].astype(int)
        mask = ((G > 150) & (R < 130) & (B < 130)).astype(np.uint8)
        # only the map body, not the HUD strip at the very bottom
        mask[:120, :] = 0
        mask[650:, :] = 0
        mask[:, :100] = 0
        mask[:, 1000:] = 0
        n, _, stats, cent = cv2.connectedComponentsWithStats(mask, connectivity=8)
        offx, offy = FRAME_OFF
        nodes = []
        for i in range(1, n):
            if 12 <= stats[i, cv2.CC_STAT_AREA] <= 400:   # node-sized blobs
                cx, cy = cent[i]
                nodes.append((int(cx) - offx, int(cy) - offy))
        return nodes

    def _hop_map(self, hwnd: int, map_name: str) -> bool:
        """Open the world map and click the target map's node.

        The stored click in map_clicks.json is a starting guess; the live nodes
        are detected from the map image and the closest green node to that guess
        is clicked, which survives any small offset drift."""
        from tele_npc_fast import load_map_clicks, _resolve_click
        clicks = load_map_clicks()
        guess = _resolve_click(map_name, clicks)
        if not guess:
            self.log(f"không có toạ độ map {map_name}")
            return False
        gx, gy, page = guess

        for _ in range(4):
            self._input.press(hwnd, "esc")
            time.sleep(0.15)
        self._input.press(hwnd, "m")
        time.sleep(1.2)

        # switch page if the target lives on page 2
        try:
            import win32process
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = _bx.open_process_rw(pid)
            try:
                if page == 2 and not _tn._page2_visible(hwnd):
                    _tn.ensure_worldmap_page(hwnd, handle, 2)
                    time.sleep(0.6)
                elif page == 1 and _tn._page2_visible(hwnd):
                    _tn.ensure_worldmap_page(hwnd, handle, 1)
                    time.sleep(0.6)
            finally:
                _bx.close_handle(handle)
        except Exception:
            pass

        frame = self._capture_frame()
        if frame is None:
            self.log("không chụp được world map")
            return False
        nodes = self._green_nodes(frame)
        if nodes:
            # click the green node nearest the stored guess (in frame coords)
            tx, ty = gx + FRAME_OFF[0], gy + FRAME_OFF[1]
            nx = min(nodes, key=lambda p: (p[0] + FRAME_OFF[0] - tx) ** 2
                     + (p[1] + FRAME_OFF[1] - ty) ** 2)
            click_pt = nx
        else:
            click_pt = (gx, gy)
        self._input.click(hwnd, click_pt)
        time.sleep(2.2)

        # confirm the map actually changed before roaming
        want = cli_map_id(map_name)
        for _ in range(10):
            time.sleep(0.8)
            if self._stop.is_set():
                return False
            if self._current_map_id(hwnd) == want:
                return True
        self.log(f"tele {map_name}: map chưa đổi")
        return False

    def _current_map_id(self, hwnd: int) -> int:
        import win32process
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = _bx.open_process_rw(pid)
            try:
                return _tn.read_map_id(handle)
            finally:
                _bx.close_handle(handle)
        except Exception:
            return -1

    def _pos_valid(self, hwnd: int) -> bool:
        import win32process
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = _bx.open_process_rw(pid)
            try:
                base = _bx.resolve_base_pointer(handle, _bx.MY_POINTER, "module")
                xa = _bx.resolve_target_addr(handle, base, _bx.OFFSET_TOADO_X)
                x = _au.unpack_value(_au.read_bytes(handle, xa, 8), "f64")
                return x > 1.0
            finally:
                _bx.close_handle(handle)
        except Exception:
            return False

    # -- fly rule --------------------------------------------------------
    def _apply_fly_rule(self, hwnd: int, map_name: str) -> None:
        """Walk by default (flying skips encounters); only fly on sky maps."""
        if map_name in FLY_FARM_MAPS:
            _tn.ensure_flying(hwnd)
        else:
            _tn.ensure_grounded(hwnd)

    # -- one map's farm --------------------------------------------------
    def _farm_map(self, hwnd: int, map_name: str, seconds: float, start: float) -> dict:
        """Open the minimap and click monster dots for `seconds`. Counts fights
        from the turn-hold rewrite counter and reads real EXP from the chat log."""
        self._apply_fly_rule(hwnd, map_name)
        self._open_minimap(hwnd)
        walked = 0
        rw0 = self._trainer.rewrites if self._trainer else 0
        t_end = time.time() + seconds
        while time.time() < t_end and not self._stop.is_set():
            if not self.forever and self.duration_s and (time.time() - start) >= self.duration_s:
                break
            if self._trainer is None:
                import win32process
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                self._ensure_turn_hold(hwnd, pid)
                rw0 = self._trainer.rewrites if self._trainer else rw0
            dots = self._monster_dots()
            if not dots:
                self._close_minimap(hwnd)
                time.sleep(0.5)
                self._open_minimap(hwnd)
                time.sleep(0.5)
                continue
            for dx, dy in dots[:6]:
                if self._stop.is_set() or time.time() >= t_end:
                    break
                try:
                    self._input.click(hwnd, (dx, dy))
                    walked += 1
                except Exception:
                    pass
                time.sleep(1.6)
                # chat may be covered by the minimap; close it briefly to read
                self._close_minimap(hwnd)
                self._exp.poll()
                self._open_minimap(hwnd)
            self._set_status(walked=walked, total_exp=self._exp.total)
        self._close_minimap(hwnd)
        rw1 = self._trainer.rewrites if self._trainer else rw0
        fights = max(0, rw1 - rw0)   # each rewrite = one turn spent = one fight
        return {"walked": walked, "fights": fights, "exp": self._exp.total}

    # -- main loop -------------------------------------------------------
    def _run(self) -> None:
        self._set_status(running=True)
        hwnd, pid = _vh.find_flash_window(self.title)
        if not hwnd:
            self.log("không thấy cửa sổ game")
            self._set_status(running=False)
            return
        self._ensure_turn_hold(hwnd, pid)

        start = time.time()
        fights = 0
        total_exp = 0
        idx = 0
        try:
            while not self._stop.is_set():
                elapsed = time.time() - start
                if not self.forever and self.duration_s and elapsed >= self.duration_s:
                    self.log("hết thời gian — dừng")
                    break
                map_name = self.maps[idx % len(self.maps)]
                if is_safe_map(map_name):
                    self.log(f"bỏ {map_name} (map an toàn, không có quái)")
                    idx += 1
                    continue
                self._set_status(current_map=map_name, map_index=idx % len(self.maps),
                                 elapsed_min=round(elapsed / 60.0, 1))
                flying_map = map_name in FLY_FARM_MAPS
                self.log(f"đi {map_name}" + (" (bay)" if flying_map else " (đi bộ)"))
                if not self._hop_map(hwnd, map_name):
                    idx += 1
                    continue

                slot = 20.0
                if not self.forever and self.duration_s:
                    slot = min(slot, max(3.0, self.duration_s - (time.time() - start)))
                res = self._farm_map(hwnd, map_name, slot, start)

                fights += res["fights"]
                total_exp = self._exp.total
                self._set_status(fights=fights, total_exp=total_exp,
                                 turns_held=(self._trainer.freeze_value if self._trainer else None))
                self.log(f"{map_name}: đi {res['walked']} điểm · trận {res['fights']} "
                         f"· exp đã nhận {total_exp}")
                idx += 1
        finally:
            if self._trainer is not None:
                try:
                    self._trainer.detach()
                except Exception:
                    pass
                self._trainer = None
            self._set_status(running=False)
            self.log("đã dừng farm")
