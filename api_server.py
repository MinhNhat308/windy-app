"""
Windy local API — bridge shadcn UI ↔ accounts / auto / tele.

  python api_server.py
  → http://127.0.0.1:8787
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from typing import Any

import autoUtils
import openpyxl
import uvicorn
import win32gui
import win32process
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from openpyxl import Workbook
from pydantic import BaseModel, Field

import startvpt
from daily_tri_an import run_tri_an
from daily_nang_no import claim_activity_rewards
from daily_tinh_linh import feed_spirit
from daily_thoi_trang import run as run_thoi_trang
from daily_tu_hanh import run as run_tu_hanh
from daily_tiem_thuoc import run as run_tiem_thuoc
from htpb_run import run as run_htpb
from npc_data import load_npc_data
from tele_npc_fast import (
    _norm,
    close_handle,
    load_map_clicks,
    open_process_rw,
    read_map_id,
    tele_npc,
    tele_npc_and_click,
)
from tele_vpt import bmx_xy

HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNT_FILE = os.path.join(HERE, "account", "link_account.xlsx")

app = FastAPI(title="Windy VPT API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8787",
        "http://127.0.0.1:8787",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_lock = threading.Lock()
_last: dict[str, Any] = {}


class _CuaRunner:
    """One background Auto Treo Cua worker + a rolling log, for the UI."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bot = None
        self._thread: threading.Thread | None = None
        self._lines: list[str] = []
        self._status = "idle"       # idle | running | stopping | done | error
        self._cycles = 0
        self._last_total = 0.0
        self._last_error = ""

    def log(self, msg: str) -> None:
        text = str(msg).rstrip()
        with self._lock:
            self._lines.append(text)
            if len(self._lines) > 400:
                del self._lines[:-400]
            low = text.lower()
            if "cycle " in low and "total=" in low:
                self._cycles += 1
                try:
                    self._last_total = float(text.split("total=")[1].split("s")[0])
                except Exception:
                    pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": self._status,
                "running": self._status in ("running", "stopping"),
                "cycles": self._cycles,
                "last_total": self._last_total,
                "error": self._last_error,
                "log": list(self._lines[-120:]),
            }

    def start(self, hwnd: int, handle: int, clicks: dict) -> None:
        with self._lock:
            if self._status in ("running", "stopping"):
                raise RuntimeError("Auto Treo Cua đang chạy")
            self._lines = []
            self._status = "running"
            self._cycles = 0
            self._last_total = 0.0
            self._last_error = ""

        import auto_cua_tpc as cua

        bot = cua.AutoCuaTPC(hwnd, handle, clicks, save=False, on_log=self.log)
        self._bot = bot

        def worker():
            try:
                bot.run()
            except Exception as e:                  # noqa: BLE001
                with self._lock:
                    self._last_error = str(e)
                    self._status = "error"
                self.log(f"ERROR: {e}")
            finally:
                try:
                    close_handle(handle)
                except Exception:
                    pass
                self._bot = None
            with self._lock:
                if self._status in ("running", "stopping"):
                    self._status = "done"

        self._thread = threading.Thread(target=worker, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if self._status not in ("running", "stopping"):
                return
            first = self._status == "running"
            self._status = "stopping"
        if self._bot is not None:
            self._bot.stop()
        if first:
            self.log("... yêu cầu dừng, chờ bước hiện tại xong")


_cua = _CuaRunner()


class _ThaiRunner:
    """Background Auto Thai Co worker (single game window) + rolling log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bot = None
        self._thread: threading.Thread | None = None
        self._lines: list[str] = []
        self._status = "idle"       # idle | running | stopping | done | error
        self._cycles = 0
        self._loops = 0
        self._errors = 0
        self._last_total = 0.0
        self._last_error = ""
        self._state = ""

    def log(self, msg: str) -> None:
        text = str(msg).rstrip()
        with self._lock:
            if not text:
                return
            self._lines.append(text)
            if len(self._lines) > 400:
                del self._lines[:-400]
            low = text.lower()
            if "cycle " in low and "total=" in low:
                self._cycles += 1
                try:
                    self._last_total = float(text.split("total=")[1].split("s")[0])
                except Exception:
                    pass
            if "heartbeat state=" in low:
                self._state = text.split("heartbeat state=")[1].split()[0]
            if "loop_error#" in low:
                self._errors += 1

    def snapshot(self) -> dict[str, Any]:
        bot = self._bot
        with self._lock:
            return {
                "status": self._status,
                "running": self._status in ("running", "stopping"),
                "cycles": self._cycles,
                "loops": (bot.loop_count if bot is not None else self._loops),
                "errors": (bot.loop_error_count if bot is not None else self._errors),
                "state": (bot.state.name if bot is not None else self._state),
                "last_total": self._last_total,
                "error": self._last_error,
                "log": list(self._lines[-120:]),
            }

    def start(self, hwnd: int, handle: int) -> None:
        with self._lock:
            if self._status in ("running", "stopping"):
                raise RuntimeError("Auto Thai Co đang chạy")
            self._lines = []
            self._status = "running"
            self._cycles = 0
            self._loops = 0
            self._errors = 0
            self._last_total = 0.0
            self._last_error = ""
            self._state = ""

        import auto_thai_co as thai

        bot = thai.autoThaiCo(hwnd=hwnd, handle=handle, on_log=self.log)
        bot.delay = 0.5
        self._bot = bot

        def worker():
            try:
                bot.run()
            except Exception as e:                  # noqa: BLE001
                with self._lock:
                    self._last_error = str(e)
                    self._status = "error"
                self.log(f"ERROR: {e}")
            finally:
                with self._lock:
                    if self._bot is bot:
                        self._loops = bot.loop_count
                        self._errors = bot.loop_error_count
                        self._bot = None
                try:
                    close_handle(handle)
                except Exception:
                    pass
            with self._lock:
                if self._status in ("running", "stopping"):
                    self._status = "done"

        self._thread = threading.Thread(target=worker, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if self._status not in ("running", "stopping"):
                return
            first = self._status == "running"
            self._status = "stopping"
        bot = self._bot
        if bot is not None:
            bot.stop()
        if first:
            self.log("... yêu cầu dừng, chờ bước hiện tại xong")


_thai = _ThaiRunner()


class _VoHanRunner:
    """Auto Vo Han worker: pin the client's auto-turn counter so it never runs
    out. One trainer per running client, with a rolling log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._trainer = None
        self._lines: list[str] = []
        self._status = "idle"       # idle | running | error
        self._addr = None
        self._value = None
        self._rewrites = 0
        self._error = ""

    def log(self, msg: str) -> None:
        text = str(msg).rstrip()
        if not text:
            return
        with self._lock:
            self._lines.append(text)
            if len(self._lines) > 400:
                del self._lines[:-400]

    def snapshot(self) -> dict[str, Any]:
        tr = self._trainer
        with self._lock:
            return {
                "status": self._status,
                "running": self._status == "running",
                "addr": (f"0x{self._addr:08X}" if self._addr else None),
                "value": self._value,
                "rewrites": (tr.rewrites if tr is not None else self._rewrites),
                "error": self._error,
                "log": list(self._lines[-120:]),
            }

    def start(self, pid: int, hwnd: int, value: int = 150,
              point: tuple[int, int] = (1028, 606)) -> None:
        with self._lock:
            if self._status == "running":
                raise RuntimeError("Auto Vô Hạn đang chạy")
            self._lines = []
            self._status = "running"
            self._addr = None
            self._value = None
            self._rewrites = 0
            self._error = ""

        import auto_vo_han as vh

        trainer = vh.VoHanTrainer(on_log=self.log)
        try:
            trainer.attach(pid, hwnd, point)
            addr = trainer.find(value=value)
            if addr is None:
                raise RuntimeError("Không tìm được bộ đếm — bật Auto trong game trước, "
                                   "hoặc nhập đúng số lượt đang hiện")
            trainer.start_freeze()
        except Exception as e:                       # noqa: BLE001
            try:
                trainer.detach()
            except Exception:
                pass
            with self._lock:
                self._error = str(e)
                self._status = "error"
            self.log(f"ERROR: {e}")
            raise

        with self._lock:
            self._trainer = trainer
            self._addr = addr
            self._value = trainer.freeze_value
        self.log(f"giữ {trainer.freeze_value} lượt tại 0x{addr:08X}")

    def stop(self) -> None:
        with self._lock:
            tr = self._trainer
            if self._status != "running" or tr is None:
                return
            self._rewrites = tr.rewrites
            self._trainer = None
            self._status = "idle"
        try:
            tr.detach()
        except Exception:
            pass
        self.log("đã dừng")


_vo_han = _VoHanRunner()


class _FarmRunner:
    """Auto-farm worker: rotate maps, roam to trigger encounters, hold turns."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._farm = None
        self._lines: list[str] = []

    def log(self, msg: str) -> None:
        text = str(msg).rstrip()
        if not text:
            return
        with self._lock:
            self._lines.append(text)
            if len(self._lines) > 300:
                del self._lines[:-300]

    def snapshot(self) -> dict[str, Any]:
        farm = self._farm
        base = farm.snapshot() if farm is not None else {"running": False}
        with self._lock:
            base["log"] = list(self._lines[-80:])
        return base

    def start(self, title: str, maps=None, duration_min: float = 0.0,
              forever: bool = False) -> None:
        with self._lock:
            if self._farm is not None and self._farm.snapshot().get("running"):
                raise RuntimeError("Auto Farm đang chạy")
            self._lines = []
        import auto_farm
        farm = auto_farm.AutoFarm(title, maps=maps, duration_min=duration_min,
                                  forever=forever, on_log=self.log)
        self._farm = farm
        farm.start()

    def stop(self) -> None:
        farm = self._farm
        if farm is not None:
            farm.stop()
        self._farm = None


_farm = _FarmRunner()


class _BossRunner:
    """Auto boss tộc worker: quét sáu tộc, đánh quái sự kiện khi thấy."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bot = None
        self._lines: list[str] = []

    def log(self, msg: str) -> None:
        text = str(msg).rstrip()
        if not text:
            return
        with self._lock:
            self._lines.append(text)
            if len(self._lines) > 300:
                del self._lines[:-300]

    def snapshot(self) -> dict[str, Any]:
        bot = self._bot
        base = bot.snapshot() if bot is not None else {"running": False}
        with self._lock:
            base["log"] = list(self._lines[-80:])
        return base

    def start(self, title: str, maps=None, channel: int = 0,
              forever: bool = True, hold_turns: bool = True) -> None:
        with self._lock:
            if self._bot is not None and self._bot.snapshot().get("running"):
                raise RuntimeError("Auto Boss Tộc đang chạy")
            self._lines = []
        import auto_boss_toc
        bot = auto_boss_toc.AutoBossToc(
            title, maps=maps, channel=channel, forever=forever,
            hold_turns=hold_turns, on_log=self.log,
        )
        self._bot = bot
        bot.start()

    def stop(self) -> None:
        bot = self._bot
        if bot is not None:
            bot.stop()
        self._bot = None


_boss = _BossRunner()

COL_TITLE, COL_LINK, COL_GROUP = 0, 1, 2


class Account(BaseModel):
    title: str = ""
    link: str = ""
    group: str = ""


class AccountsPut(BaseModel):
    accounts: list[Account]


class StartReq(BaseModel):
    accounts: list[Account]


class TeleNpcReq(BaseModel):
    npc: str = Field(..., min_length=1)
    map: str = ""
    title: str = "windy"
    force_leave: bool = False


class ToolLaunchReq(BaseModel):
    tool: str


class VoHanStartReq(BaseModel):
    title: str = "windy"
    value: int = 150


class VoHanTeleportReq(BaseModel):
    title: str = "windy"
    x: float
    y: float


class VoHanFlyReq(BaseModel):
    title: str = "windy"
    fly: bool = True


class FarmStartReq(BaseModel):
    title: str = "windy"
    maps: list[str] | None = None
    duration_min: float = 0.0
    forever: bool = False


class BossStartReq(BaseModel):
    title: str = "windy"
    maps: list[str] | None = None
    # 0 = giữ nguyên kênh hiện tại; 1..8 = đổi sang kênh đó trước khi quét.
    channel: int = Field(default=0, ge=0, le=8)
    forever: bool = True
    hold_turns: bool = True


class UpdateApplyReq(BaseModel):
    package_url: str
    version: str = ""
    entry_folder: str = "Windy - VPT App"
    entry_exe: str = "Windy - VPT App.exe"


class CuaStartReq(BaseModel):
    title: str = "windy"


class DailyRunReq(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    selected: list[str] = Field(min_length=1, max_length=20)
    # tu_hanh: chỉ mở bảng xem trạng thái, KHÔNG tiêu 200.000 bạc.
    dry_run: bool = False


def _list_windows() -> list[dict]:
    out = []
    seen = set()

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        cls = win32gui.GetClassName(hwnd)
        # Always include Flash game windows, even before the title is set or
        # while it is the generic "Adobe Flash Player 20".
        is_flash = cls == "ShockwaveFlash"
        if not is_flash:
            if not title:
                return
            low = title.lower()
            keep = any(k in low for k in ("windy", "flash", "vua", "pháp", "minh", "s12", "gom")) or title == "Cloudy s48"
            if not keep:
                return
        if int(hwnd) in seen:
            return
        seen.add(int(hwnd))
        out.append({"hwnd": int(hwnd), "title": title or "(Flash)", "cls": cls})

    win32gui.EnumWindows(_cb, None)
    out.sort(key=lambda r: (0 if "windy" in r["title"].lower() else 1, r["title"].lower()))
    return out[:40]


def _load_accounts() -> list[Account]:
    if not os.path.isfile(ACCOUNT_FILE):
        return []
    wb = openpyxl.load_workbook(ACCOUNT_FILE)
    sheet = wb.active
    rows: list[Account] = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        t = (row[COL_TITLE] or "").strip() if row and len(row) > 0 else ""
        l = (row[COL_LINK] or "").strip() if row and len(row) > 1 else ""
        g = (row[COL_GROUP] or "").strip() if row and len(row) > 2 else ""
        if t or l or g:
            rows.append(Account(title=t, link=l, group=g))
    return rows


def _save_accounts(accounts: list[Account]) -> int:
    os.makedirs(os.path.dirname(ACCOUNT_FILE), exist_ok=True)
    wb = Workbook()
    sheet = wb.active
    sheet["A1"] = "title"
    sheet["B1"] = "link"
    sheet["C1"] = "group"
    sheet.column_dimensions["A"].width = 20
    sheet.column_dimensions["B"].width = 170
    sheet.column_dimensions["C"].width = 20
    n = 0
    for i, acc in enumerate(accounts, start=2):
        if not (acc.title or acc.link or acc.group):
            continue
        sheet.cell(row=i, column=1).value = acc.title.strip()
        sheet.cell(row=i, column=2).value = acc.link.strip()
        sheet.cell(row=i, column=3).value = acc.group.strip()
        n += 1
    sheet.auto_filter.ref = sheet.dimensions
    wb.save(ACCOUNT_FILE)
    return n


def _find_tool(exe_name: str, py_name: str, bat_name: str, folder: str = "") -> str | None:
    roots = [HERE]
    if folder:
        roots.insert(0, os.path.join(HERE, folder))
    for root in roots:
        for name in (exe_name, bat_name, py_name):
            p = os.path.join(root, name)
            if os.path.isfile(p):
                return p
            p2 = os.path.join(HERE, name)
            if os.path.isfile(p2):
                return p2
    return None


@app.get("/api/health")
def health():
    import updater
    return {"ok": True, "service": "windy-vpt", "version": updater.local_version()}


@app.get("/api/update/check")
def update_check():
    import updater
    return updater.check()


@app.post("/api/update/apply")
def update_apply(body: UpdateApplyReq):
    import updater
    try:
        res = updater.apply(body.package_url, body.version,
                            body.entry_folder, body.entry_exe)
    except Exception as e:                              # noqa: BLE001
        raise HTTPException(500, str(e)) from e
    return res


@app.get("/api/update/progress")
def update_progress():
    import updater
    p = updater.progress()
    # Once the .bat is about to take over (done), let the UI tell the app to quit.
    return p


@app.post("/api/update/quit")
def update_quit():
    """Quit the app so the background .bat can replace files and relaunch.

    Destroy the pywebview window from the main thread, then hard-exit as a
    backstop so the process always dies and the .bat can swap the files."""
    import threading
    import os
    import ctypes

    def _quit():
        import time
        time.sleep(0.3)
        try:
            import webview
            for w in list(getattr(webview, "windows", [])):
                try:
                    w.destroy()
                except Exception:
                    pass
        except Exception:
            pass
        # Terminate this process hard so file locks release for the .bat.
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 0)
        except Exception:
            pass
        os._exit(0)

    threading.Thread(target=_quit, daemon=True).start()
    return {"ok": True}


@app.get("/api/windows")
def windows():
    return {"windows": _list_windows()}


@app.get("/api/accounts")
def accounts_get():
    rows = _load_accounts()
    groups = []
    for a in rows:
        if a.group and a.group not in groups:
            groups.append(a.group)
    return {"accounts": [a.model_dump() for a in rows], "groups": groups}


@app.put("/api/accounts")
def accounts_put(body: AccountsPut):
    n = _save_accounts(body.accounts)
    return {"ok": True, "count": n}


@app.post("/api/accounts/start")
def accounts_start(body: StartReq):
    results = []
    for acc in body.accounts:
        try:
            hwnd = startvpt.startGame(acc.title.strip(), acc.link.strip())
            results.append(
                {"title": acc.title, "ok": True, "detail": f"hwnd={hwnd}"}
            )
        except Exception as e:
            results.append({"title": acc.title, "ok": False, "detail": str(e)})
    return {"ok": True, "results": results}


@app.post("/api/tools/launch")
def tools_launch(body: ToolLaunchReq):
    mapping = {
        "autoKs": ("autoKs.exe", "autoKs.py", "autoKs.bat", "autoKs"),
        "autoThaiCo": (
            "auto_thai_co.exe",
            "auto_thai_co.py",
            "auto_thai_co.bat",
            "auto_thai_co",
        ),
        "autoTrain": ("autotrain.exe", "autoTrain.py", "autotrain.bat", "autotrain"),
        "resetAuto": ("resetAuto.exe", "resetAuto.py", "resetAuto.bat", "resetAuto"),
        "update": ("", "", "", ""),
    }
    tool = body.tool
    if tool == "update":
        raise HTTPException(501, "Update hãy chạy từ bản PyQt cũ hoặc cấu hình sau")
    if tool not in mapping:
        raise HTTPException(400, f"Unknown tool: {tool}")
    exe, py, bat, folder = mapping[tool]
    path = _find_tool(exe, py, bat, folder)
    if not path:
        raise HTTPException(404, f"Không tìm thấy {exe}/{py}/{bat}")
    if path.endswith(".py"):
        subprocess.Popen([sys.executable, path], cwd=os.path.dirname(path) or HERE)
    else:
        subprocess.Popen([path], cwd=os.path.dirname(path) or HERE, shell=True)
    return {"ok": True, "detail": f"Đã mở {os.path.basename(path)}"}


@app.get("/api/npcs")
def npcs(q: str = "", map: str = "", limit: int = 80):
    rows, src = load_npc_data()
    clicks = load_map_clicks()
    qn = _norm(q)
    mn = _norm(map)
    hits = []
    for r in rows:
        if mn and mn not in _norm(r.map_name):
            continue
        if qn and qn not in _norm(r.npc_name) and qn not in _norm(r.map_name):
            continue
        hits.append(
            {
                "map": r.map_name,
                "x": r.x,
                "y": r.y,
                "npc": r.npc_name,
                "has_click": _norm(r.map_name) in clicks,
            }
        )
        if len(hits) >= max(1, min(limit, 200)):
            break
    maps = sorted({r.map_name for r in rows}, key=lambda s: _norm(s))
    return {"npcs": hits, "maps": maps, "total": len(rows), "source": src}


@app.get("/api/status")
def status(title: str = "windy"):
    hwnd = autoUtils.getHandle(title)
    if not hwnd:
        for w in _list_windows():
            if title.lower() in w["title"].lower():
                hwnd = w["hwnd"]
                break
    if not hwnd:
        return {"connected": False, "title": title}
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = open_process_rw(pid)
        try:
            mid = read_map_id(handle)
            bx, by = bmx_xy(handle)[:2]
        finally:
            close_handle(handle)
        return {
            "connected": True,
            "title": win32gui.GetWindowText(hwnd),
            "hwnd": int(hwnd),
            "pid": int(pid),
            "map_id": mid,
            "x": round(float(bx), 1),
            "y": round(float(by), 1),
        }
    except Exception as e:
        return {"connected": True, "title": win32gui.GetWindowText(hwnd), "error": str(e)}


@app.post("/api/tele/npc")
def tele_npc_api(body: TeleNpcReq):
    if _cua.snapshot()["running"]:
        raise HTTPException(409, "Auto Treo Cua đang chạy — dừng nó trước khi tele")
    if _thai.snapshot()["running"]:
        raise HTTPException(409, "Auto Thai Co đang chạy — dừng nó trước khi tele")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "Tele đang chạy — đợi xong")
    try:
        hwnd = autoUtils.getHandle(body.title)
        if not hwnd:
            for w in _list_windows():
                if body.title.lower() in w["title"].lower():
                    hwnd = w["hwnd"]
                    break
        if not hwnd:
            raise HTTPException(404, f"Không thấy cửa sổ: {body.title}")
        info = tele_npc_and_click(
            hwnd,
            body.npc,
            map_name=body.map,
            force_leave=body.force_leave,
        )
        _last.clear()
        _last.update(info)
        if not info.get("ok"):
            walk = info.get("walk") or {}
            raise HTTPException(
                409,
                "Chưa tới được NPC: "
                f"còn {walk.get('remaining')} đơn vị tới {info.get('target')}",
            )
        return {"ok": True, "result": info}
    except HTTPException:
        raise
    except SystemExit as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(500, str(e)) from e
    finally:
        _lock.release()


@app.get("/api/tele/last")
def tele_last():
    return {"last": _last or None}


def _resolve_hwnd(title: str) -> int | None:
    hwnd = autoUtils.getHandle(title)
    if hwnd:
        return int(hwnd)
    for w in _list_windows():
        if title.lower() in w["title"].lower():
            return int(w["hwnd"])
    return None


@app.get("/api/cua/scan")
def cua_scan(title: str = "windy"):
    """Scan: is the game window reachable, and what does the bot see now?"""
    hwnd = _resolve_hwnd(title)
    snap = _cua.snapshot()
    if not hwnd:
        return {"connected": False, "title": title, "bot": snap}
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = open_process_rw(pid)
        try:
            mid = read_map_id(handle)
            bx, by = bmx_xy(handle)[:2]
        finally:
            close_handle(handle)
        return {
            "connected": True,
            "title": win32gui.GetWindowText(hwnd),
            "hwnd": hwnd,
            "pid": int(pid),
            "map_id": mid,
            "x": round(float(bx), 1),
            "y": round(float(by), 1),
            "bot": snap,
        }
    except Exception as e:                          # noqa: BLE001
        return {"connected": True, "title": win32gui.GetWindowText(hwnd),
                "hwnd": hwnd, "error": str(e), "bot": snap}


@app.get("/api/cua/status")
def cua_status():
    return _cua.snapshot()


@app.post("/api/cua/start")
def cua_start(body: CuaStartReq):
    hwnd = _resolve_hwnd(body.title)
    if not hwnd:
        raise HTTPException(404, f"Không thấy cửa sổ: {body.title}")
    if _thai.snapshot()["running"]:
        raise HTTPException(409, "Auto Thai Co đang chạy — dừng nó trước")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "Đang có thao tác khác (tele/Q ngày) — đợi xong")
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = open_process_rw(pid)
        clicks = load_map_clicks()
        _cua.start(hwnd, handle, clicks)
        return {"ok": True, "detail": "Auto Treo Cua đã chạy"}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:                          # noqa: BLE001
        raise HTTPException(500, str(e)) from e
    finally:
        _lock.release()


@app.post("/api/cua/stop")
def cua_stop():
    _cua.stop()
    return {"ok": True, "detail": "Đã gửi lệnh dừng"}


@app.get("/api/thai/scan")
def thai_scan(title: str = "windy"):
    """Is the Thai Co window reachable, and where is the character now?"""
    hwnd = _resolve_hwnd(title)
    snap = _thai.snapshot()
    if not hwnd:
        return {"connected": False, "title": title, "bot": snap}
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = open_process_rw(pid)
        try:
            mid = read_map_id(handle)
            bx, by = bmx_xy(handle)[:2]
        finally:
            close_handle(handle)
        return {
            "connected": True,
            "title": win32gui.GetWindowText(hwnd),
            "hwnd": hwnd,
            "pid": int(pid),
            "map_id": mid,
            "x": round(float(bx), 1),
            "y": round(float(by), 1),
            "bot": snap,
        }
    except Exception as e:                          # noqa: BLE001
        return {"connected": True, "title": win32gui.GetWindowText(hwnd),
                "hwnd": hwnd, "error": str(e), "bot": snap}


@app.get("/api/thai/status")
def thai_status():
    return _thai.snapshot()


@app.post("/api/thai/start")
def thai_start(body: CuaStartReq):
    hwnd = _resolve_hwnd(body.title)
    if not hwnd:
        raise HTTPException(404, f"Không thấy cửa sổ: {body.title}")
    if _cua.snapshot()["running"]:
        raise HTTPException(409, "Auto Treo Cua đang chạy — dừng nó trước")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "Đang có thao tác khác (tele/Q ngày) — đợi xong")
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = open_process_rw(pid)
        _thai.start(hwnd, handle)
        return {"ok": True, "detail": "Auto Thai Co đã chạy"}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:                          # noqa: BLE001
        raise HTTPException(500, str(e)) from e
    finally:
        _lock.release()


@app.post("/api/thai/stop")
def thai_stop():
    _thai.stop()
    return {"ok": True, "detail": "Đã gửi lệnh dừng"}


@app.get("/api/vohan/status")
def vohan_status():
    return _vo_han.snapshot()


@app.post("/api/vohan/start")
def vohan_start(body: VoHanStartReq):
    # Resolve to the game Flash window, not the app's own "Windy - VPT" webview
    # window whose title also contains "windy".
    import auto_vo_han as vh
    hwnd, pid = vh.find_flash_window(body.title)
    if not hwnd:
        hwnd, pid = vh.find_flash_window(None)
    if not hwnd:
        raise HTTPException(404, "Không thấy cửa sổ game Flash nào đang mở")
    try:
        _vo_han.start(int(pid), int(hwnd), value=int(body.value))
        return {"ok": True, "detail": f"Auto Vô Hạn đang giữ {body.value} lượt"}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:                          # noqa: BLE001
        raise HTTPException(500, str(e)) from e


@app.post("/api/vohan/stop")
def vohan_stop():
    _vo_han.stop()
    return {"ok": True, "detail": "Đã dừng Auto Vô Hạn"}


@app.get("/api/farm/status")
def farm_status():
    return _farm.snapshot()


@app.post("/api/farm/start")
def farm_start(body: FarmStartReq):
    try:
        _farm.start(body.title, maps=body.maps, duration_min=body.duration_min,
                    forever=body.forever)
        return {"ok": True, "detail": "Auto Farm đã chạy"}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:                          # noqa: BLE001
        raise HTTPException(500, str(e)) from e


@app.get("/api/farm/maps")
def farm_maps():
    """Farmable maps from game data (battle_rate>0, not safe). Provides flyable
    and the real monster rate so the UI can group sky maps vs walk maps."""
    import auto_farm as af
    maps = []
    for name in af.farmable_maps():
        row = af._MAP_TABLE.get(name) or af._MAP_TABLE_FOLD.get(af._fold(name)) or {}
        mid = af.cli_map_id(name)
        sp = af._MAP_SPAWNS.get(mid, {})
        maps.append({
            "name": name,
            "id": mid,
            "fly": row.get("flyable", 0) == 1 and name in af.FLY_FARM_MAPS,
            "flyable": row.get("flyable", 0) == 1,
            "rate": row.get("battle_rate", 0),
            "min": row.get("min", 0),
            "max": row.get("max", 0),
            "mon_avg_lv": sp.get("avg_lv"),
            "mon_min_lv": sp.get("min_lv"),
            "mon_max_lv": sp.get("max_lv"),
            "spawns": sp.get("spawns"),
        })
    return {"maps": maps, "fly_maps": sorted(af.FLY_FARM_MAPS)}


@app.get("/api/farm/suggest")
def farm_suggest(title: str = "", level: int = 0):
    """Maps whose monster level fits the character. Level is read from the live
    client when title is given, else passed directly."""
    import vpt_toolkit
    import auto_farm as af
    lv = level
    if title:
        try:
            info = vpt_toolkit.client_info(title)
            lv = int(info.get("level") or 0)
        except Exception:
            pass
    if lv <= 0:
        return {"level": lv, "maps": []}
    return {"level": lv, "maps": af.suggest_maps(lv, limit=8)}


@app.get("/api/farm/loot")
def farm_loot(item: str = "", title: str = "", limit: int = 12):
    """Rank maps by resource yield. `item` filters by item name (accent-insensitive);
    empty ranks by total item variety. Character level (from title) deprioritises
    maps whose monsters are far too strong."""
    import vpt_toolkit
    import auto_farm as af
    lv = 0
    if title:
        try:
            lv = int(vpt_toolkit.client_info(title).get("level") or 0)
        except Exception:
            pass
    return {"item": item, "level": lv, "maps": af.suggest_by_loot(item, limit=limit, char_level=lv)}


_FARM_MATAM = None


@app.get("/api/farm/matam")
def farm_matam(q: str = "", limit: int = 60):
    """Which creature drops which Ma Tâm, and on which maps. Filters by creature
    or map name (accent-insensitive)."""
    global _FARM_MATAM
    import json
    import os
    if _FARM_MATAM is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "resources", "matam_by_creature.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _FARM_MATAM = json.load(fh)
        except (OSError, ValueError):
            _FARM_MATAM = []

    def fold(s: str) -> str:
        import unicodedata
        s = unicodedata.normalize("NFD", s or "")
        s = "".join(c for c in s if unicodedata.category(c) != "Mn")
        return s.replace("đ", "d").replace("Đ", "D").lower()

    qn = fold(q)
    rows = []
    for r in _FARM_MATAM:
        if qn:
            hay = [r["creature"]] + r.get("hearts", []) + r.get("maps", [])
            if not any(qn in fold(x) for x in hay):
                continue
        rows.append(r)
        if len(rows) >= limit:
            break
    return {"q": q, "total": len(_FARM_MATAM), "rows": rows}


@app.post("/api/farm/stop")
def farm_stop():
    _farm.stop()
    return {"ok": True, "detail": "Đã dừng Auto Farm"}


@app.get("/api/boss/maps")
def boss_maps():
    """Sáu map tộc và id của chúng, để UI hiện danh sách chọn."""
    import auto_boss_toc as bt
    import map_hop
    return {"maps": [{"name": n, "id": map_hop.map_id(n)} for n in bt.CLAN_MAPS]}


@app.get("/api/boss/status")
def boss_status():
    return _boss.snapshot()


@app.post("/api/boss/start")
def boss_start(body: BossStartReq):
    try:
        _boss.start(body.title, maps=body.maps, channel=body.channel,
                    forever=body.forever, hold_turns=body.hold_turns)
        return {"ok": True, "detail": "Auto Boss Tộc đã chạy"}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:                          # noqa: BLE001
        raise HTTPException(500, str(e)) from e


@app.post("/api/boss/stop")
def boss_stop():
    _boss.stop()
    return {"ok": True, "detail": "Đã dừng Auto Boss Tộc"}


@app.get("/api/client/info")
def client_info_route(title: str = ""):
    import vpt_toolkit
    return vpt_toolkit.client_info(title)


@app.post("/api/client/teleport")
def client_teleport_route(body: VoHanTeleportReq):
    import vpt_toolkit
    return vpt_toolkit.teleport(body.title, body.x, body.y)


@app.post("/api/client/fly")
def client_fly_route(body: VoHanFlyReq):
    import vpt_toolkit
    return vpt_toolkit.set_flying(body.title, body.fly)


@app.post("/api/client/bugfly")
def client_bugfly_route(body: VoHanFlyReq):
    import vpt_toolkit
    return vpt_toolkit.set_bug_fly(body.title, body.fly)


@app.post("/api/daily/run")
def daily_run(body: DailyRunReq):
    handlers = {
        "tri_an": run_tri_an,
        "daily_rewards": claim_activity_rewards,
        "nuoi_tinh_linh": feed_spirit,
        "htpb": lambda hwnd: run_htpb(hwnd)["summary"],
        "thoi_trang": lambda hwnd: run_thoi_trang(hwnd)["summary"],
        "tu_hanh": lambda hwnd: run_tu_hanh(hwnd, dry_run=body.dry_run)["summary"],
        "tiem_thuoc": lambda hwnd: run_tiem_thuoc(hwnd, dry_run=body.dry_run)["summary"],
    }
    selected = list(dict.fromkeys(body.selected))
    if not any(quest in handlers for quest in selected):
        raise HTTPException(400, "Chưa có nhiệm vụ đã chọn nào chạy được. Hãy chọn Trị An, Nhận quà, Nuôi tinh linh, Tự động hoàn thành phụ bản, Rút thưởng thời trang, Tự động tu hành hoặc Tiệm Thuốc.")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "Windy đang thao tác trong game — đợi xong rồi thử lại.")
    try:
        matches = []

        def find_game(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd)
                    and "flash" in win32gui.GetClassName(hwnd).lower()
                    and win32gui.GetWindowText(hwnd).strip().casefold() == body.title.strip().casefold()):
                matches.append(hwnd)
            return True

        win32gui.EnumWindows(find_game, None)
        if len(matches) != 1:
            raise HTTPException(404 if not matches else 409, f"Không tìm được đúng một cửa sổ Flash tên {body.title!r}.")
        results = []
        for quest in selected:
            if quest not in handlers:
                results.append({"quest": quest, "status": "skipped", "detail": "Chưa triển khai"})
                continue
            try:
                detail = handlers[quest](matches[0])
            except RuntimeError as exc:
                results.append({"quest": quest, "status": "error", "detail": str(exc)})
                break
            results.append({"quest": quest, "status": "done", "detail": detail})
        return {"results": results}
    finally:
        _lock.release()


# ---------------------------------------------------------------------------
# Static UI hosting (production / single-exe mode).
#
# `WINDY_STATIC=1 npx next build` produces a fully static bundle in ui/out.
# We serve that bundle straight from FastAPI so the end user needs neither Node
# nor a separate web server: one process on :8787 serves both the API and the
# React UI. When ui/out is absent (plain dev with `next dev` on :3000) these
# routes are simply not registered and nothing changes.
# ---------------------------------------------------------------------------
def _mount_ui_static() -> None:
    import mimetypes

    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

    out_dir = os.path.join(HERE, "ui", "out")
    if not os.path.isdir(out_dir):
        return

    index_html = os.path.join(out_dir, "index.html")

    @app.get("/", include_in_schema=False)
    def _ui_index():
        if os.path.isfile(index_html):
            return FileResponse(index_html, media_type="text/html")
        return HTMLResponse("<h1>Windy</h1><p>UI bundle missing.</p>")

    @app.get("/{full_path:path}", include_in_schema=False)
    def _ui_spa(full_path: str):
        # Never shadow the JSON API.
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        # Guard against path traversal.
        target = os.path.normpath(os.path.join(out_dir, full_path))
        if not target.startswith(os.path.abspath(out_dir)):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        # Exact file (assets, favicon, .html from static export).
        if os.path.isfile(target):
            ctype, _ = mimetypes.guess_type(target)
            return FileResponse(target, media_type=ctype)
        # Next static export emits route.html for /route — try that.
        if os.path.isfile(target + ".html"):
            return FileResponse(target + ".html", media_type="text/html")
        # Directory with index.html.
        if os.path.isdir(target) and os.path.isfile(os.path.join(target, "index.html")):
            return FileResponse(os.path.join(target, "index.html"), media_type="text/html")
        # SPA fallback.
        if os.path.isfile(index_html):
            return FileResponse(index_html, media_type="text/html")
        return JSONResponse({"detail": "Not Found"}, status_code=404)


_mount_ui_static()


def main():
    uvicorn.run("api_server:app", host="127.0.0.1", port=8787, reload=False)


if __name__ == "__main__":
    main()
