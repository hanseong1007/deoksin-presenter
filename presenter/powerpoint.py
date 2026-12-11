"""Microsoft PowerPoint 원본 슬라이드쇼 제어 (Windows COM).

PowerPoint에 들어 있는 애니메이션·효과음·내장 오디오를 그대로 살려서
보조 모니터(프로젝터)에 띄우고, 컨트롤러/리모컨에서 다음·이전·블랙·종료를 보낸다.
PowerPoint가 없는 PC(Linux 포함)에서는 안내 메시지만 돌려준다.
"""
from __future__ import annotations

import os
import queue
import threading

_CMDS: "queue.Queue" = queue.Queue()
_CTX: dict = {}
_WORKER = None
_LOCK = threading.Lock()


def _monitors() -> list[dict]:
    """연결된 모니터 목록 (1번부터)."""
    if os.name != "nt":
        return [{"index": 1, "x": 0, "y": 0, "width": 1920, "height": 1080, "primary": True}]
    try:
        import ctypes
        from ctypes import wintypes

        monitors = []

        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                        ("rcWork", RECT), ("dwFlags", wintypes.DWORD),
                        ("szDevice", wintypes.WCHAR * 32)]

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
            ctypes.POINTER(RECT), wintypes.LPARAM)

        def _cb(hmon, hdc, lprc, data):
            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcMonitor
                monitors.append({
                    "x": r.left, "y": r.top,
                    "width": r.right - r.left, "height": r.bottom - r.top,
                    "primary": bool(mi.dwFlags & 1),
                    "name": mi.szDevice,
                })
            return 1

        ctypes.windll.user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)
        for i, m in enumerate(monitors):
            m["index"] = i + 1
        return monitors or [{"index": 1, "x": 0, "y": 0, "width": 1920,
                             "height": 1080, "primary": True}]
    except Exception:
        return [{"index": 1, "x": 0, "y": 0, "width": 1920, "height": 1080, "primary": True}]


def _import_ok() -> bool:
    if os.name != "nt":
        return False
    try:
        import win32com.client  # noqa: F401
        return True
    except Exception:
        return False


def _registry_ok() -> bool:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PowerPoint.Application")
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def status() -> dict:
    if os.name != "nt":
        return {"available": False, "running": False, "monitors": _monitors(),
                "message": "PowerPoint 원본 모드는 Windows에서만 쓸 수 있습니다."}
    if not _import_ok():
        return {"available": False, "running": False, "monitors": _monitors(),
                "message": "PowerPoint 연동 모듈(pywin32)이 없습니다. 프로그램을 다시 설치해 주세요."}
    if not _registry_ok():
        return {"available": False, "running": False, "monitors": _monitors(),
                "message": "이 PC에는 Microsoft PowerPoint가 설치되어 있지 않습니다. "
                           "(자체 송출기로 애니메이션 없이 송출할 수 있습니다)"}
    return {"available": True, "running": bool(_CTX.get("win")), "monitors": _monitors(),
            "version": _CTX.get("version", ""),
            "message": "PowerPoint 원본 모드를 사용할 수 있습니다."}


# ----------------------------------------------------------------- 워커

def _run_worker():
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    while True:
        fn, args, fut = _CMDS.get()
        try:
            fut["result"] = fn(*args)
        except Exception as exc:  # COM 오류를 사용자 메시지로
            fut["error"] = _friendly_error(exc)
        finally:
            fut["event"].set()


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    if "Invalid class string" in msg or "class not registered" in msg.lower():
        return "Microsoft PowerPoint가 설치되어 있지 않습니다."
    if "Call was rejected by callee" in msg:
        return "PowerPoint가 바쁩니다. 잠시 뒤 다시 눌러 주세요."
    return msg


def _ensure_worker():
    global _WORKER
    with _LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_run_worker, daemon=True, name="ppt-com")
            _WORKER.start()


def _call(fn, *args, timeout: float = 90):
    if os.name != "nt" or not _import_ok():
        return {"ok": False, "error": status().get("message", "PowerPoint를 쓸 수 없습니다.")}
    _ensure_worker()
    fut = {"event": threading.Event(), "result": None, "error": None}
    _CMDS.put((fn, args, fut))
    if not fut["event"].wait(timeout):
        return {"ok": False, "error": "PowerPoint 응답이 없습니다. PowerPoint 창을 확인해 주세요."}
    if fut["error"]:
        return {"ok": False, "error": fut["error"]}
    return fut["result"]


# ----------------------------------------------------------------- 동작

def _end_current():
    win = _CTX.pop("win", None)
    pres = _CTX.pop("pres", None)
    if win is not None:
        try:
            win.View.Exit()
        except Exception:
            pass
    if pres is not None:
        try:
            pres.Close()
        except Exception:
            pass


def _open(deck: dict, monitor: int = 1) -> dict:
    import win32com.client as win32

    from presenter import store

    src = deck.get("source")
    if not src:
        return {"ok": False, "error": "이 PPT는 원본 파일이 없습니다. 다시 등록해 주세요."}
    path = store.deck_path(deck["id"]) / src
    if not path.exists():
        return {"ok": False, "error": "원본 pptx 파일을 찾지 못했습니다. 다시 등록해 주세요."}

    _end_current()

    app = _CTX.get("app")
    if app is None:
        app = win32.Dispatch("PowerPoint.Application")
        _CTX["app"] = app
    try:
        app.Visible = True
    except Exception:
        pass
    try:
        _CTX["version"] = str(app.Version)
    except Exception:
        pass

    pres = app.Presentations.Open(str(path), ReadOnly=True, Untitled=False, WithWindow=False)
    settings = pres.SlideShowSettings
    for attr, value in (("ShowWithAnimation", True), ("ShowWithNarration", True),
                        ("ShowPresenterView", False), ("ShowScrollbar", False)):
        try:
            setattr(settings, attr, value)
        except Exception:
            pass
    win = settings.Run()

    # 원하는 모니터로 이동 (PowerPoint가 위치를 거부하면 그대로 둔다)
    mons = _monitors()
    target = next((m for m in mons if m["index"] == monitor), mons[0] if mons else None)
    if target:
        try:
            win.Left = int(target["x"])
            win.Top = int(target["y"])
            win.Width = int(target["width"])
            win.Height = int(target["height"])
        except Exception:
            pass

    _CTX["win"] = win
    _CTX["pres"] = pres
    return {"ok": True, "monitor": monitor, "version": _CTX.get("version", ""),
            "monitors": mons}


def _command(cmd: str) -> dict:
    if cmd == "status":
        return {"ok": True, "running": bool(_CTX.get("win")),
                "stage": _stage(), "black": _is_black()}
    win = _CTX.get("win")
    if win is None:
        return {"ok": False, "error": "PowerPoint 슬라이드쇼가 실행 중이 아닙니다."}
    view = win.View
    if cmd == "next":
        view.Next()
        return {"ok": True, "stage": _stage()}
    if cmd == "prev":
        view.Previous()
        return {"ok": True, "stage": _stage()}
    if cmd == "black":
        view.State = 1 if _is_black() else 3  # 1=실행, 3=검은 화면
        return {"ok": True, "black": _is_black()}
    if cmd == "resume":
        view.State = 1
        return {"ok": True, "black": False}
    if cmd == "end":
        _end_current()
        return {"ok": True}
    if cmd == "stage":
        return {"ok": True, "stage": _stage()}
    return {"ok": False, "error": f"알 수 없는 명령: {cmd}"}


def _stage() -> int:
    try:
        return int(_CTX["win"].View.CurrentShowPosition)
    except Exception:
        return 0


def _is_black() -> bool:
    try:
        return int(_CTX["win"].View.State) == 3
    except Exception:
        return False


def open_show(deck: dict, monitor: int = 1) -> dict:
    return _call(_open, deck, monitor)


def command(cmd: str) -> dict:
    res = _call(_command, cmd)
    return res
