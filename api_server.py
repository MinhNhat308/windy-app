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
from htpb_run import run as run_htpb
from npc_data import load_npc_data
from tele_npc_fast import (
    _norm,
    close_handle,
    load_map_clicks,
    open_process_rw,
    read_map_id,
    tele_npc,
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


class CuaStartReq(BaseModel):
    title: str = "windy"


class DailyRunReq(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    selected: list[str] = Field(min_length=1, max_length=20)
    # tu_hanh: chỉ mở bảng xem trạng thái, KHÔNG tiêu 200.000 bạc.
    dry_run: bool = False


def _list_windows() -> list[dict]:
    out = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title:
            return
        low = title.lower()
        if any(k in low for k in ("windy", "flash", "vua", "pháp", "minh", "s12", "gom")) or len(
            title
        ) >= 3:
            out.append({"hwnd": int(hwnd), "title": title})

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
    return {"ok": True, "service": "windy-vpt"}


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
        info = tele_npc(
            hwnd,
            body.npc,
            map_name=body.map,
            force_leave=body.force_leave,
        )
        _last.clear()
        _last.update(info)
        return {"ok": True, "result": info}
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


@app.post("/api/daily/run")
def daily_run(body: DailyRunReq):
    handlers = {
        "tri_an": run_tri_an,
        "daily_rewards": claim_activity_rewards,
        "nuoi_tinh_linh": feed_spirit,
        "htpb": lambda hwnd: run_htpb(hwnd)["summary"],
        "thoi_trang": lambda hwnd: run_thoi_trang(hwnd)["summary"],
        "tu_hanh": lambda hwnd: run_tu_hanh(hwnd, dry_run=body.dry_run)["summary"],
    }
    selected = list(dict.fromkeys(body.selected))
    if not any(quest in handlers for quest in selected):
        raise HTTPException(400, "Chưa có nhiệm vụ đã chọn nào chạy được. Hãy chọn Trị An, Nhận quà, Nuôi tinh linh, Tự động hoàn thành phụ bản, Rút thưởng thời trang hoặc Tự động tu hành.")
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
