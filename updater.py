"""In-app updater for the packaged app.

One click: read update_config.json -> fetch the manifest -> compare versions ->
download the release zip -> extract -> run a background .bat that replaces the
files and relaunches the exe after the app exits.

Progress is reported through a module-level state dict so the web UI can poll it
and show a live progress bar.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

# Live update state, polled by GET /api/update/progress.
_state: dict = {
    "phase": "idle",       # idle|checking|downloading|extracting|applying|done|error
    "message": "",
    "percent": 0,
    "error": "",
}
_lock = threading.Lock()


def _set(phase: str, message: str, percent: int = 0, error: str = "") -> None:
    with _lock:
        _state.update(phase=phase, message=message, percent=max(0, min(100, percent)), error=error)


def progress() -> dict:
    with _lock:
        return dict(_state)


def _root() -> str:
    """Folder holding bundled data (app_version.json, update_config.json)."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass and os.path.isdir(meipass):
            return meipass
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _exe_dir() -> str:
    """Folder the exe runs from — the update replaces files here."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _read_json(path: str, default: dict) -> dict:
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _parse_version(text) -> tuple[int, int, int]:
    parts = str(text).strip().split(".")
    out = []
    for part in parts:
        digits = "".join(c for c in part if c.isdigit())
        out.append(int(digits) if digits else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def local_version() -> str:
    return str(_read_json(os.path.join(_root(), "app_version.json"), {"version": "0.0.0"}).get("version", "0.0.0"))


def manifest_url() -> str:
    return str(_read_json(os.path.join(_root(), "update_config.json"), {"manifest_url": ""}).get("manifest_url", "")).strip()


def check() -> dict:
    url = manifest_url()
    if not url:
        return {"ok": False, "error": "Chưa cấu hình manifest_url (update_config.json)"}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Windy-VPT-App-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "error": f"Không tải được manifest: {e}"}

    local = local_version()
    remote = str(manifest.get("version", "0.0.0"))
    return {
        "ok": True,
        "local": local,
        "remote": remote,
        "newer": _parse_version(remote) > _parse_version(local),
        "notes": str(manifest.get("notes", "")).strip(),
        "package_url": str(manifest.get("package_url", "")).strip(),
        "entry_folder": str(manifest.get("entry_folder", "Windy - VPT App")).strip(),
        "entry_exe": str(manifest.get("entry_exe", "Windy - VPT App.exe")).strip(),
    }


def _download(url: str, dest: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Windy-VPT-App-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total:
                    pct = 5 + int(done * 80 / total)   # 5..85 for download
                    _set("downloading", f"Đang tải… {done // (1024*1024)}/{total // (1024*1024)} MB", pct)


def _apply_worker(package_url: str, version: str, entry_folder: str, entry_exe: str) -> None:
    target = _exe_dir()
    temp = tempfile.mkdtemp(prefix="windy_update_")
    zip_path = os.path.join(temp, "update.zip")
    extract_dir = os.path.join(temp, "extracted")
    try:
        _set("downloading", "Bắt đầu tải bản mới…", 3)
        _download(package_url, zip_path)

        _set("extracting", "Đang giải nén…", 88)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

        # The zip has a top folder "Windy - VPT App". Its CONTENTS must be copied
        # into the exe folder — NOT the folder itself (that nests it one level
        # deep and the old exe keeps running).
        source = os.path.join(extract_dir, entry_folder)
        if not os.path.isdir(source):
            source = extract_dir

        if not getattr(sys, "frozen", False):
            preview = os.path.join(target, "_update_preview")
            shutil.rmtree(preview, ignore_errors=True)
            shutil.copytree(source, preview)
            _set("done", "Chạy dạng source — đã giải nén vào _update_preview", 100)
            return

        _set("applying", "Đang cài đặt, app sẽ tự khởi động lại…", 94)
        bat = os.path.join(temp, "apply_update.bat")
        relaunch = os.path.join(target, entry_exe)
        if not os.path.exists(relaunch):
            relaunch = sys.executable
        with open(bat, "w", encoding="utf-8") as fh:
            fh.write("@echo off\n")
            fh.write("setlocal\n")
            # wait until this process exits (loop up to 30s) so files unlock
            fh.write(f"set \"PID={os.getpid()}\"\n")
            fh.write(":wait\n")
            fh.write("tasklist /FI \"PID eq %PID%\" 2>nul | find \"%PID%\" >nul\n")
            fh.write("if not errorlevel 1 (timeout /t 1 /nobreak >nul & goto wait)\n")
            # copy CONTENTS of the new build into the exe folder
            fh.write(f'xcopy /e /i /y /q "{source}\\*" "{target}\\" >nul\n')
            fh.write(f'start "" "{relaunch}"\n')
            fh.write('del "%~f0"\n')

        subprocess.Popen(["cmd", "/c", bat], cwd=target,
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        _set("done", f"Đã cài bản {version}. App sẽ tự mở lại bản mới.", 100)
    except Exception as e:                              # noqa: BLE001
        _set("error", "Cập nhật lỗi", 0, str(e))


def apply(package_url: str, version: str, entry_folder: str, entry_exe: str) -> dict:
    """Start the update on a background thread; poll progress() for status.
    When phase reaches 'done' with restart, the caller should quit the app."""
    _set("downloading", "Bắt đầu…", 1)
    th = threading.Thread(
        target=_apply_worker,
        args=(package_url, version, entry_folder, entry_exe),
        daemon=True,
    )
    th.start()
    return {"ok": True, "started": True, "detail": f"Đang cập nhật lên {version}…"}
