# -*- mode: python ; coding: utf-8 -*-

import json
import pathlib

import playwright
from PyInstaller.utils.hooks import collect_data_files

driver_dir = pathlib.Path(playwright.__file__).resolve().parent / "driver"
browsers_json = driver_dir / "package" / "browsers.json"
browsers_dir = driver_dir / "package" / ".local-browsers"

chromium_revision = next(
    browser["revision"]
    for browser in json.loads(browsers_json.read_text(encoding="utf-8"))["browsers"]
    if browser["name"] == "chromium"
)
chromium_exe = browsers_dir / f"chromium-{chromium_revision}" / "chrome-win64" / "chrome.exe"
if not chromium_exe.is_file():
    raise SystemExit(
        "Bundled Chromium is missing. Run this before building:\n"
        "  $env:PLAYWRIGHT_BROWSERS_PATH=0\n"
        "  .\\.venv\\Scripts\\python -m playwright install chromium"
    )

datas = collect_data_files("playwright")

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='app',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='app',
)
