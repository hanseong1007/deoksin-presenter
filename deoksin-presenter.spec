# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 빌드 설정 — Windows 단일 실행 파일(덕신예배송출기.exe)."""
from PyInstaller.utils.hooks import collect_all

datas = [("templates", "templates"), ("static", "static"), ("samples", "samples"),
         ("assets/bibles", "assets/bibles")]
binaries = []
hiddenimports = []

for pkg in ("pptx", "yt_dlp", "qrcode", "PIL", "flask", "jinja2", "werkzeug",
            "requests", "urllib3", "certifi", "charset_normalizer", "idna",
            "imageio_ffmpeg", "openpyxl"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

hiddenimports += ["presenter", "presenter.store", "presenter.pptx_model",
                  "presenter.youtube", "presenter.powerpoint", "presenter.video",
                  "presenter.bible"]

for pkg in ("win32com", "win32com.client", "pythoncom", "pywintypes", "win32api"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DeoksinPresenter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/icon.ico",
)
