"""In-app updater for the packaged app.

One click: read update_config.json -> fetch the manifest -> compare versions ->
download the release zip -> extract -> run a background .bat that copies the new
files over the running folder and relaunches the exe after the app exits.

Mirrors the proven PyQt updater in mainFile.py, exposed as plain functions so the
FastAPI layer can call them and the web UI can drive a single "Cập nhật" button.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile


def _root() -> str:
    """Folder holding bundled data (app_version.json, update_config.json).

    PyInstaller onedir puts these under _MEIPASS (_internal); the exe lives one
    level up, so read from _MEIPASS to find them."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass and os.path.isdir(meipass):
            return meipass
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _exe_dir() -> str:
    """Folder the exe runs from — the update .bat must replace files here."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _read_json(path: str, default: dict) -> dict:
    try:
        # utf-8-sig tolerates a BOM written by editors/PowerShell.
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
    """Fetch the manifest and report whether a newer build exists."""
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


def apply(package_url: str, version: str, entry_folder: str, entry_exe: str) -> dict:
    """Download + extract the release, then hand off to a .bat that replaces the
    files and relaunches after this process exits. The caller then quits the app.
    """
    root = _root()          # data folder (_internal when frozen) — read-only
    target = _exe_dir()     # folder the exe runs from — files get replaced here
    temp = tempfile.mkdtemp(prefix="windy_update_")
    zip_path = os.path.join(temp, "update.zip")
    extract_dir = os.path.join(temp, "extracted")
    try:
        req = urllib.request.Request(package_url, headers={"User-Agent": "Windy-VPT-App-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(zip_path, "wb") as out:
            shutil.copyfileobj(resp, out)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "error": f"Tải/giải nén lỗi: {e}"}

    source = os.path.join(extract_dir, entry_folder)
    if not os.path.isdir(source):
        source = extract_dir

    # Source run: just stage the extracted files, don't clobber the live tree.
    if not getattr(sys, "frozen", False):
        preview = os.path.join(root, "_update_preview")
        shutil.rmtree(preview, ignore_errors=True)
        try:
            shutil.copytree(source, preview)
        except Exception as e:                          # noqa: BLE001
            return {"ok": False, "error": f"Không tạo được bản xem trước: {e}"}
        return {"ok": True, "staged": preview, "restart": False,
                "detail": "Chạy dạng source — đã giải nén vào _update_preview"}

    entry_exe_path = os.path.join(target, entry_exe)
    relaunch = entry_exe_path if os.path.exists(entry_exe_path) else sys.executable

    bat = os.path.join(temp, "apply_update.bat")
    with open(bat, "w", encoding="utf-8") as fh:
        fh.write("@echo off\n")
        fh.write("setlocal\n")
        # wait for this app to close so the files aren't locked
        for _ in range(20):
            fh.write("timeout /t 1 /nobreak >nul\n")
        fh.write(f'xcopy /e /i /y /q "{source}" "{target}\\"\n')
        fh.write(f'start "" "{relaunch}"\n')
        fh.write("del \"%~f0\"\n")

    try:
        subprocess.Popen(["cmd", "/c", bat], cwd=target,
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "error": f"Không chạy được trình cập nhật: {e}"}

    return {"ok": True, "restart": True,
            "detail": f"Đã tải bản {version}. App sẽ đóng và tự mở lại."}
