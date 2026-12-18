"""
Mo game bang Flash20 nam trong app (Resources/Flash20.exe), khong phu thuoc D:\\VPT luc chay.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import List, Optional

import autoUtils
import win32gui

DETACHED_PROCESS = 0x00000008
CONFIG_NAME = "launch_config.json"

FLASH_TITLE_KEYWORDS = (
    "adobe flash",
    "flash player",
    "shockwave flash",
)


def app_root() -> str:
    """Folder holding bundled data. PyInstaller onedir puts data under _MEIPASS
    (the _internal folder); the exe lives one level up. Prefer _MEIPASS so
    Resources/Flash20.exe resolves, fall back to the exe dir."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass and os.path.isdir(meipass):
            return meipass
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def exe_dir() -> str:
    """Folder the exe actually runs from (for reading/writing app_version etc.)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def config_path() -> str:
    return os.path.join(app_root(), "backup", CONFIG_NAME)


def _default_config() -> dict:
    return {
        "flash_exe": "",
        "last_link": "",
    }


def load_launch_config() -> dict:
    path = config_path()
    if not os.path.isfile(path):
        return _default_config()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default_config()
        out = _default_config()
        out.update(data)
        return out
    except Exception:
        return _default_config()


def save_launch_config(**updates) -> None:
    cfg = load_launch_config()
    cfg.update(updates)
    if "last_link" in cfg and cfg["last_link"]:
        cfg["last_link"] = normalize_game_link(str(cfg["last_link"]))
    folder = os.path.dirname(config_path())
    os.makedirs(folder, exist_ok=True)
    with open(config_path(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def bundled_flash_candidates() -> List[str]:
    root = app_root()
    return [
        os.path.join(root, "Resources", "Flash20.exe"),
        os.path.join(root, "Flash20.exe"),
        os.path.join(root, "flashplayer.exe"),
    ]


def resolve_flash_exe(override: Optional[str] = None) -> str:
    if override and os.path.isfile(override):
        return os.path.abspath(override)

    cfg = load_launch_config()
    custom = str(cfg.get("flash_exe", "")).strip()
    if custom and os.path.isfile(custom):
        return os.path.abspath(custom)

    for path in bundled_flash_candidates():
        if os.path.isfile(path):
            return os.path.abspath(path)

    raise FileNotFoundError(
        "Chua co Flash20 trong app. Chay: powershell -File setup_bundled_flash.ps1 "
        f"(can file tai {os.path.join(app_root(), 'Resources', 'Flash20.exe')})"
    )


def find_flash_hwnd(pid: int = 0) -> int:
    """Find a Flash window. When pid is given, only windows owned by that
    process match — Flash titles are all 'Adobe Flash Player 20', so the title
    alone cannot tell a freshly launched client from another open one."""
    import win32process

    found: List[int] = []

    def enum_cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        if win32gui.GetClassName(hwnd) != "ShockwaveFlash":
            return
        if pid:
            _, win_pid = win32process.GetWindowThreadProcessId(hwnd)
            if int(win_pid) != int(pid):
                return
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        if not title and not pid:
            return
        found.append(hwnd)

    win32gui.EnumWindows(enum_cb, None)
    return found[0] if found else 0


DEFAULT_LINK_VERSION = "0.9.9a33.271"
DEFAULT_LINK_EXPAND = "true"


def normalize_game_link(link: str) -> str:
    link = (link or "").strip()
    if not link:
        return link

    # Fix broken sync shape: .../s/s48/?user= -> .../s/s48/GameLoader.swf?user=
    link = re.sub(
        r"(/s/s\d+)/\?(?=user=)",
        r"\1/GameLoader.swf?",
        link,
        flags=re.IGNORECASE,
    )

    if re.search(r"(?:\?|&)version=(?:&|$)", link) or "version=" not in link:
        link = re.sub(
            r"([?&])version=(?:&|$)",
            rf"\1version={DEFAULT_LINK_VERSION}&",
            link,
            count=1,
        )
        if f"version={DEFAULT_LINK_VERSION}" not in link:
            link = f"{link}&version={DEFAULT_LINK_VERSION}" if "?" in link else f"{link}?version={DEFAULT_LINK_VERSION}"
    link = re.sub(r"&&+", "&", link).rstrip("&")
    if "isExpand=" not in link:
        link = f"{link}&isExpand={DEFAULT_LINK_EXPAND}"

    return link


def wait_for_flash_window(timeout: float = 60.0, poll: float = 0.5, pid: int = 0) -> int:
    deadline = time.time() + max(5.0, timeout)
    while time.time() < deadline:
        hwnd = find_flash_hwnd(pid)
        if hwnd != 0:
            return hwnd
        time.sleep(poll)
    return 0


def launch_game(
    title: str,
    link: str,
    *,
    close_existing: bool = True,
    flash_exe: Optional[str] = None,
    wait_timeout: float = 60.0,
) -> int:
    link = normalize_game_link(link)
    if not link:
        raise ValueError("Link game trong (cot link account).")
    if "GameLoader" not in link and "GameLoaders" not in link:
        raise ValueError(
            "Link thieu GameLoader.swf (thu chay: python sync_accounts_from_vpt.py)."
        )

    title = (title or "").strip()
    if not title:
        raise ValueError("Title cua so trong (cot title account).")

    existing = autoUtils.getHandle(title)
    if existing != 0:
        if close_existing:
            autoUtils.closeWindow(existing)
            time.sleep(0.8)
        else:
            return existing

    exe = resolve_flash_exe(flash_exe)
    workdir = os.path.dirname(exe)
    proc = subprocess.Popen(
        [exe, link],
        cwd=workdir,
        creationflags=DETACHED_PROCESS,
    )

    hwnd = wait_for_flash_window(timeout=wait_timeout, pid=proc.pid)
    if hwnd == 0:
        raise RuntimeError(
            "Da mo Flash20 nhung khong thay cua so (Adobe Flash Player ...). "
            "Thu mo tay hoac tang thoi gian cho."
        )

    autoUtils.changeWinTitle(hwnd, title)
    save_launch_config(last_link=link)
    return hwnd


def ensure_bundled_flash_from_vpt(source: str = r"D:\VPT\Resources\Flash20.exe") -> str:
    """Copy Flash20 vao Resources/ (goi tu setup_bundled_flash.ps1 hoac lan dau cai dat)."""
    dest = os.path.join(app_root(), "Resources", "Flash20.exe")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.isfile(dest):
        return dest
    if not os.path.isfile(source):
        raise FileNotFoundError(f"Khong tim thay nguon: {source}")
    import shutil

    shutil.copy2(source, dest)
    return dest