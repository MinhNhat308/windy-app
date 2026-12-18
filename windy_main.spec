# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the self-contained Windy web app.

Bundles the FastAPI server + React static UI (ui/out) + both automation
targets (auto_cua_tpc, auto_thai_co) + OCR + Flash20 into one onedir build
launched by windy_main.py. End users get a single folder to extract and a
launcher exe; no Python, Node, or separate server needed.

The real account/link_account.xlsx (plaintext game logins) is NOT shipped;
a headers-only workbook is generated here so end users start empty.
"""
import os

import openpyxl

HERE = os.path.abspath(SPECPATH)


def _blank_account_workbook(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "title"
    ws["B1"] = "link"
    ws["C1"] = "group"
    wb.save(path)


acct_dir = os.path.join(HERE, "build", "bundle_account")
os.makedirs(acct_dir, exist_ok=True)
acct_template = os.path.join(acct_dir, "link_account.xlsx")
_blank_account_workbook(acct_template)

datas = [
    (os.path.join(HERE, "ui", "out"), "ui/out"),
    (os.path.join(HERE, "img"), "img"),
    (os.path.join(HERE, "resources", "map_clicks.json"), "resources"),
    (os.path.join(HERE, "resources", "map_data.txt"), "resources"),
    (os.path.join(HERE, "update_config.json"), "."),
    (os.path.join(HERE, "app_version.json"), "."),
    (os.path.join(HERE, "resources", "map_table.json"), "resources"),
    (os.path.join(HERE, "resources", "map_spawns.json"), "resources"),
    (os.path.join(HERE, "resources", "map_loot.json"), "resources"),
    (os.path.join(HERE, "resources", "matam_by_creature.json"), "resources"),
    (os.path.join(HERE, "resources", "thai_co_clicks.json"), "resources"),
    (os.path.join(HERE, "resources", "npc_data"), "resources/npc_data"),
    (os.path.join(HERE, "resources", "vpt_images"), "resources/vpt_images"),
    (os.path.join(HERE, "resources", "IconPet"), "resources/IconPet"),
    (os.path.join(HERE, "Resources", "Flash20.exe"), "Resources"),
    (os.path.join(HERE, "Tesseract-OCR"), "Tesseract-OCR"),
    (acct_template, "account"),
]

hiddenimports = [
    "api_server",
    "auto_cua_tpc",
    "auto_thai_co",
    "gui.autoTemplate",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "clr_loader",
    "pythonnet",
]

a = Analysis(
    [os.path.join(HERE, "windy_main.py")],
    pathex=[HERE],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Windy - VPT App",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Windy - VPT App",
)

