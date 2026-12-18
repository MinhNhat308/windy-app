"""Frozen desktop entry: serve the Windy web UI + local API on :8787, open it in a native window.

Replaces the `windy_app.py` dev launcher (which spawned `api_server.py` via
`sys.executable` and `npm run dev`) for the packaged build. One process serves
both the React UI (ui/out) and the JSON API through FastAPI/uvicorn, and a
pywebview window renders it. No Node, no separate server, no subprocess.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
API_HOST = "127.0.0.1"
API_PORT = int(os.environ.get("WINDY_PORT", "8787"))
UI_URL = f"http://{API_HOST}:{API_PORT}"


def _resource_root() -> str:
    """Directory that holds bundled data (ui/out, img, Tesseract-OCR, ...).

    In a PyInstaller onedir build the entry script and its datas live under
    ``_internal``; ``__file__`` already points there, so HERE is correct in
    both the source tree and the frozen bundle.
    """
    return getattr(sys, "_MEIPASS", HERE)


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((API_HOST, port)) == 0


def _wait_http(url: str, timeout: float = 45.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1)
            return True
        except Exception:
            time.sleep(0.3)
    return False


def _serve_api() -> None:
    import uvicorn

    # Import the app object directly; uvicorn's "module:attr" string form
    # re-resolves by name at runtime, which fails inside a frozen bundle.
    import api_server

    uvicorn.run(api_server.app, host=API_HOST, port=API_PORT, log_level="warning")


def main() -> int:
    root = _resource_root()
    os.chdir(root)
    os.environ.setdefault("WINDY_STATIC", "1")

    # In a windowed (console=False) PyInstaller build, sys.stdout/stderr are
    # None. uvicorn's logging config writes to them and would crash the server
    # thread silently, so give them a sink before anything logs.
    if sys.stdout is None or sys.stderr is None:
        sink = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = sink
        if sys.stderr is None:
            sys.stderr = sink

    # Make the bundled tesseract discoverable regardless of cwd.
    tess = os.path.join(root, "Tesseract-OCR", "tesseract.exe")
    if os.path.isfile(tess):
        try:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = tess
        except Exception:
            pass

    if not _port_open(API_PORT):
        threading.Thread(target=_serve_api, name="uvicorn", daemon=True).start()

    if not _wait_http(f"{UI_URL}/api/health", 45):
        raise SystemExit("API khong len duoc :8787")

    try:
        import webview
    except ImportError:
        # Fall back to the system browser if the embedded backend is absent.
        import webbrowser

        webbrowser.open(UI_URL)
        while _port_open(API_PORT):
            time.sleep(1)
        return 0

    webview.create_window(
        "Windy - VPT",
        UI_URL,
        width=1280,
        height=820,
        min_size=(960, 640),
        background_color="#0b110e",
    )

    def _darken_titlebar() -> None:
        """Paint the native title bar dark so it matches the app theme.

        WebView2 keeps the OS light caption; setting DWMWA_USE_IMMERSIVE_DARK_MODE
        (20 on Win10 2004+, 19 on older builds) is the only way to match it."""
        import time
        import win32gui
        import ctypes

        def _find(hwnd, _):
            if win32gui.GetWindowText(hwnd) == "Windy - VPT":
                _find.hwnd = hwnd
            return True

        for _ in range(40):
            _find.hwnd = 0
            win32gui.EnumWindows(_find, None)
            if _find.hwnd:
                break
            time.sleep(0.1)
        hwnd = _find.hwnd
        if not hwnd:
            return
        value = ctypes.c_int(1)
        for attr in (20, 19):
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
            except Exception:
                pass

    threading.Thread(target=_darken_titlebar, daemon=True).start()
    webview.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
