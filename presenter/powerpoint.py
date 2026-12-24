"""Microsoft PowerPoint 원본 슬라이드쇼 제어 (Windows COM).

PowerPoint에 들어 있는 애니메이션·효과음·내장 오디오를 그대로 살려서
보조 모니터(프로젝터)에 띄우고, 컨트롤러/리모컨에서 다음·이전·블랙·종료를 보낸다.
PowerPoint가 없는 PC(Linux 포함)에서는 안내 메시지만 돌려준다.
"""
from __future__ import annotations

import os
import queue
import threading
from pathlib import Path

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


# ------------------------------------------------- PowerPoint → PNG 슬라이드

def _export_png(src_path: str, out_dir: str, width: int, height: int) -> dict:
    """PowerPoint COM으로 각 슬라이드를 고화질 PNG로 내보낸다(깨짐 0% 보조 경로)."""
    import win32com.client as win32

    os.makedirs(out_dir, exist_ok=True)
    app = None
    created = False
    try:
        app = win32.GetActiveObject("PowerPoint.Application")
    except Exception:
        try:
            app = win32.DispatchEx("PowerPoint.Application")
            created = True
        except Exception:
            app = win32.Dispatch("PowerPoint.Application")
            created = True
    try:
        try:
            app.Visible = True
        except Exception:
            pass
        pres = None
        try:
            pres = app.Presentations.Open(src_path, ReadOnly=True, Untitled=False, WithWindow=False)
        except Exception:
            pres = app.Presentations.Open(src_path, ReadOnly=True, Untitled=False, WithWindow=True)
        files = []
        try:
            count = int(pres.Slides.Count)
            for i in range(1, count + 1):
                slide = pres.Slides.Item(i)
                out = os.path.join(out_dir, "slide%03d.png" % i)
                slide.Export(out, "PNG", int(width), int(height))
                if os.path.exists(out):
                    files.append(out)
            return {"ok": True, "files": files, "width": int(width), "height": int(height)}
        finally:
            try:
                pres.Close()
            except Exception:
                pass
    finally:
        try:
            if created and app is not None and int(app.Presentations.Count) == 0:
                app.Quit()
        except Exception:
            pass


def _png_export_ratio(src: Path) -> float:
    """PNG로 내보낼 때 쓸 슬라이드 세로/가로 비율.

    .pptx는 python-pptx로 읽고, 구형 .ppt(바이너리)는 읽지 못하므로
    덱 폴더의 original_deck.json(변환 전 원본) 또는 deck.json의 width/height를 쓴다.
    """
    src = Path(src)
    try:
        from pptx import Presentation
        prs = Presentation(str(src))
        return float(prs.slide_height or 6858000) / float(prs.slide_width or 12192000)
    except Exception:
        pass
    try:
        import json as _json
        for cand in (src.parent.parent / "original_deck.json", src.parent.parent / "deck.json"):
            if cand.exists():
                d = _json.loads(cand.read_text(encoding="utf-8"))
                w, h = float(d.get("width") or 0), float(d.get("height") or 0)
                if w > 0 and h > 0:
                    return h / w
    except Exception:
        pass
    return 9.0 / 16.0


def export_png(src, out_dir, width: int = 1920) -> dict:
    """Windows PowerPoint COM으로 슬라이드를 PNG 그림으로 내보낸다.

    반환: {"ok": True, "files": [png 경로…]} 또는 {"ok": False, "error": "…"}
    PowerPoint가 없거나 Windows가 아니면 친절한 오류를 돌려준다.
    """
    from pathlib import Path

    src = Path(src)
    out_dir = Path(out_dir)
    if os.name != "nt":
        return {"ok": False,
                "error": "PowerPoint PNG 가져오기는 Windows와 Microsoft PowerPoint에서만 쓸 수 있습니다."}
    st = status()
    if not st.get("available"):
        return {"ok": False, "error": st.get("message") or "PowerPoint를 사용할 수 없습니다."}
    if not src.exists():
        return {"ok": False, "error": "원본 pptx 파일을 찾지 못했습니다."}
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return {"ok": False, "error": f"그림 저장 폴더를 만들지 못했습니다: {exc}"}
    # 슬라이드 비율에 맞춘 높이 (1920 × 비율)
    ratio = _png_export_ratio(src)
    height = max(240, int(round(width * ratio / 2.0)) * 2)
    res = _call(_export_png, str(src), str(out_dir), int(width), int(height), timeout=240)
    if not res or not res.get("ok"):
        return res or {"ok": False, "error": "PowerPoint 응답이 없습니다."}
    files = [p for p in res.get("files", []) if p and os.path.exists(p)]
    res["files"] = files
    if not files:
        return {"ok": False, "error": "PowerPoint가 슬라이드 그림을 만들지 못했습니다."}
    return res


# ------------------------------------------------- .ppt → .pptx 자동 변환 (v1.4.1)
PPT_CONVERT_HELP = ("구형 .ppt 파일을 변환할 PowerPoint 또는 LibreOffice를 찾지 못했습니다. "
                    "PowerPoint에서 '다른 이름으로 저장 → .pptx'로 저장해 올려 주세요.")


def find_soffice():
    """LibreOffice 실행 파일(soffice / libreoffice)을 PATH와 기본 설치 경로에서 찾는다."""
    import shutil

    env = os.environ.get("PRESENTER_SOFFICE")
    if env and os.path.exists(env):
        return env
    for name in ("soffice", "libreoffice", "soffice.exe", "libreoffice.exe"):
        try:
            found = shutil.which(name)
        except Exception:
            found = None
        if found:
            return found
    cands = []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("ProgramW6432")):
            if base:
                cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    else:
        cands += ["/usr/bin/soffice", "/usr/bin/libreoffice", "/usr/local/bin/soffice",
                  "/opt/libreoffice/program/soffice", "/snap/bin/libreoffice",
                  "/Applications/LibreOffice.app/Contents/MacOS/soffice"]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def _com_save_as_pptx(src_path: str, out_path: str) -> dict:
    """PowerPoint COM으로 .ppt를 열어 .pptx(ppSaveAsOpenXMLPresentation=24)로 저장.

    COM 워커 스레드(pythoncom.CoInitialize 완료)에서 실행된다.
    임시로 연 프레젠테이션은 반드시 Close, 새로 띄운 PowerPoint만 Quit 한다.
    """
    import win32com.client as win32

    app = None
    created = False
    try:
        app = win32.GetActiveObject("PowerPoint.Application")
    except Exception:
        try:
            app = win32.DispatchEx("PowerPoint.Application")
            created = True
        except Exception:
            app = win32.Dispatch("PowerPoint.Application")
            created = True
    pres = None
    try:
        try:
            app.Visible = True
        except Exception:
            pass
        try:
            pres = app.Presentations.Open(src_path, ReadOnly=True, Untitled=False, WithWindow=False)
        except Exception:
            pres = app.Presentations.Open(src_path, ReadOnly=True, Untitled=False, WithWindow=True)
        try:
            os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        except Exception:
            pass
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except Exception:
                pass
        try:
            pres.SaveAs(out_path, 24)          # ppSaveAsOpenXMLPresentation
        except Exception:
            pres.SaveAs(FileName=out_path, FileFormat=24)
        ok = os.path.exists(out_path)
        return {"ok": ok, "path": out_path,
                "error": "" if ok else "PowerPoint가 .pptx 파일을 만들지 못했습니다."}
    finally:
        if pres is not None:
            try:
                pres.Close()
            except Exception:
                pass
        if created and app is not None:
            try:
                if int(app.Presentations.Count) == 0:
                    app.Quit()
            except Exception:
                pass


def _try_com_convert(src: Path, out_path: Path) -> dict:
    """1순위: Windows 교회 PC의 Microsoft PowerPoint COM 변환."""
    if os.name != "nt" or not _import_ok():
        return {"ok": False, "error": "powerpoint-unavailable"}
    st = status()
    if not st.get("available"):
        return {"ok": False, "error": st.get("message") or "PowerPoint를 사용할 수 없습니다."}
    res = _call(_com_save_as_pptx, str(src), str(out_path), timeout=240)
    if res and res.get("ok") and out_path.exists():
        return {"ok": True, "path": str(out_path), "method": "powerpoint"}
    return {"ok": False, "error": (res or {}).get("error") or "PowerPoint 변환에 실패했습니다."}


def _try_soffice_convert(src: Path, out_path: Path) -> dict:
    """2순위: LibreOffice(headless) 변환. 설치되어 있지 않으면 soffice-not-found."""
    soffice = find_soffice()
    if not soffice:
        return {"ok": False, "error": "soffice-not-found"}
    import subprocess
    import tempfile

    out_dir = out_path.parent
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return {"ok": False, "error": f"변환 폴더를 만들지 못했습니다: {exc}"}
    msg = ""
    try:
        with tempfile.TemporaryDirectory(prefix="soffice-conv-") as profile:
            cmd = [soffice, "--headless", "--norestore", "--nologo", "--nodefault",
                   "-env:UserInstallation=file://" + profile.replace("\\", "/"),
                   "--convert-to", "pptx", "--outdir", str(out_dir), str(src)]
            kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "timeout": 240}
            if os.name == "nt":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = subprocess.run(cmd, **kw)
                msg = ((proc.stderr or b"") + b" " + (proc.stdout or b"")).decode(
                    "utf-8", "ignore").strip()[:300]
            except Exception as exc:
                return {"ok": False, "error": f"LibreOffice 변환 실패: {exc}"}
    except Exception as exc:
        return {"ok": False, "error": f"LibreOffice 변환 실패: {exc}"}
    produced = out_dir / (src.stem + ".pptx")
    if not produced.exists():
        cands = [c for c in sorted(out_dir.glob("*.pptx")) if c.resolve() != out_path.resolve()]
        produced = cands[0] if cands else produced
    if produced.exists():
        try:
            if produced.resolve() != out_path.resolve():
                if out_path.exists():
                    out_path.unlink()
                produced.replace(out_path)
        except Exception:
            pass
        target = out_path if out_path.exists() else produced
        return {"ok": True, "path": str(target), "method": "libreoffice"}
    return {"ok": False,
            "error": ("LibreOffice가 .pptx로 변환하지 못했습니다." + (" " + msg if msg else "")).strip()}


def convert_ppt_to_pptx(src, out_path) -> dict:
    """구형 .ppt(97–2003) → .pptx.

    1순위 PowerPoint COM(Windows 교회 PC), 2순위 LibreOffice(soffice) 변환기.
    둘 다 없으면 크래시 대신 친절한 한국어 안내를 돌려준다.
    반환: {"ok": True, "path": "...pptx", "method": "powerpoint"|"libreoffice"}
          또는 {"ok": False, "error": "안내문"}
    """
    src = Path(src)
    out_path = Path(out_path)
    if not src.exists():
        return {"ok": False, "error": "원본 .ppt 파일을 찾지 못했습니다."}
    res = _try_com_convert(src, out_path)
    if res.get("ok") and Path(res.get("path") or out_path).exists():
        return {"ok": True, "path": res.get("path") or str(out_path), "method": "powerpoint",
                "converter": "powerpoint"}
    com_err = res.get("error") or ""
    res2 = _try_soffice_convert(src, out_path)
    if res2.get("ok") and Path(res2.get("path") or out_path).exists():
        return {"ok": True, "path": res2.get("path") or str(out_path), "method": "libreoffice",
                "converter": "libreoffice"}
    sof_err = res2.get("error") or ""
    if not find_soffice():
        if com_err in ("powerpoint-unavailable", ""):
            return {"ok": False, "error": PPT_CONVERT_HELP}
        return {"ok": False,
                "error": "구형 .ppt 파일을 PowerPoint로 변환하지 못했습니다. " + PPT_CONVERT_HELP}
    detail = sof_err if sof_err not in ("soffice-not-found", "") else com_err
    return {"ok": False,
            "error": "구형 .ppt 파일을 .pptx로 변환하지 못했습니다. " + PPT_CONVERT_HELP +
                     (f" ({detail})" if detail and detail not in ("powerpoint-unavailable",) else "")}
