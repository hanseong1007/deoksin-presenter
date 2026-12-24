"""덕신예배송출기 — 예배 자막·PPT·영상 송출 프로그램 (로컬 서버).

실행하면 PC에서 컨트롤러 창이 열리고, 같은 와이파이의 휴대폰에서
QR코드로 접속해 리모컨처럼 조작할 수 있다.
"""
from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse


# --------------------------------------------------------------- 콘솔 없이 실행
# PyInstaller --windowed(콘솔 창 없음)로 빌드하면 sys.stdout/sys.stderr가 None이 된다.
# 그대로 두면 print()·Werkzeug 로깅·yt-dlp 출력에서 예외가 날 수 있어
# 파일 로그(data_dir/presenter.log)로 연결해 둔다.
def _log_dir() -> Path:
    env = os.environ.get("PRESENTER_DATA")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False) and os.name == "nt":
        return Path(os.environ.get("APPDATA") or str(Path.home())) / "DeoksinPresenter"
    return Path(__file__).resolve().parent / "data"


def _ensure_stdio(log_file_holder: list | None = None):
    """stdout/stderr가 없으면(null) 로그 파일로 대체한다. 없으면 아무 일도 하지 않는다."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    stream = None
    try:
        d = _log_dir()
        d.mkdir(parents=True, exist_ok=True)
        log_path = d / "presenter.log"
        try:  # 로그가 너무 커지면 한 번 비운다
            if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
                log_path.replace(d / "presenter.old.log")
        except Exception:
            pass
        stream = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
        if stream is not None:
            stream.write(f"\n===== 덕신예배송출기 시작 {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    except Exception:
        try:
            stream = open(os.devnull, "w", encoding="utf-8")
        except Exception:
            import io
            stream = io.StringIO()
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    if log_file_holder is not None:
        log_file_holder.append(stream)
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    return stream


_STDIO_LOG: list = []
_ensure_stdio(_STDIO_LOG)

import qrcode  # noqa: E402
import requests  # noqa: E402
from flask import (Flask, Response, abort, jsonify, render_template, request,  # noqa: E402
                   send_file, stream_with_context)

if getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from presenter import bible as bible_mod  # noqa: E402
from presenter import powerpoint, pptx_model, score_pptx, store, youtube  # noqa: E402
from presenter import video as video_tools  # noqa: E402

APP = Flask(__name__, static_folder=str(BASE_DIR / "static"),
            template_folder=str(BASE_DIR / "templates"))
APP.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024 * 1024  # 4GB
APP.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# --------------------------------------------------------------- 상태 허브

def _text_state():
    return {"kind": "", "item_id": "", "chunk": 0, "chunk_count": 0,
            "title": "", "lines": [], "footer": "", "index": 0, "total": 0,
            "stanza": ""}


def _video_state():
    return {"url": "", "name": "", "playing": False, "volume": 0.9, "muted": False,
            "repeat": False, "seek": 0.0, "seek_id": 0, "duration": 0, "time": 0.0,
            "converting": False, "convert_pct": 0, "error": "", "codec": ""}


def _audio_state():
    return {"index": -1, "url": "", "name": "", "playing": False, "volume": 0.8,
            "muted": False, "repeat": "all", "seek": 0.0, "seek_id": 0,
            "duration": 0, "fade_ms": 600, "time": 0.0}


def _yt_state():
    return {"url": "", "title": "", "kind": "", "play_url": "", "direct": "",
            "playing": False, "volume": 0.9, "seek": 0.0, "seek_id": 0,
            "is_live": False, "duration": 0, "thumb": "", "error": ""}


def initial_state(port: int) -> dict:
    lib = store.load_library()
    return {
        "rev": 0,
        "screen": "standby",          # standby | text | slide | image | video | youtube | blank
        "black": False,
        "style": dict(lib["style"]),
        "text": _text_state(),
        "slide": {"deck_id": "", "name": "", "index": 0, "total": 0, "slide": {}},
        "image": {"url": "", "name": ""},
        "video": _video_state(),
        "video_jobs": {},            # 업로드 후 백그라운드 변환 진행률 {원본url: {pct,status,item_id}}
        "audio": _audio_state(),
        "yt": _yt_state(),
        "bible": bible_mod.empty_state(),
        "standby": dict(lib["standby"]),
        "ppt": {"active": False, "file": "", "monitor": 1, "error": "", "version": ""},
        "clients": {},
        "server": {"port": port, "version": store.VERSION},
        "message": "",
        "shutdown": False,
    }


class Hub:
    def __init__(self, state: dict):
        self.lock = threading.Condition()
        self.state = state
        self.clients = {"controller": 0, "output": 0, "remote": 0, "preview": 0}

    def snapshot(self) -> dict:
        with self.lock:
            data = json.loads(json.dumps(self.state))
            data["clients"] = dict(self.clients)
            return data

    def bump(self, role: str, delta: int):
        with self.lock:
            self.clients[role] = max(0, self.clients.get(role, 0) + delta)
            self.state["rev"] += 1
            self.state["clients"] = dict(self.clients)
            self.lock.notify_all()

    def mutate(self, fn):
        with self.lock:
            result = fn(self.state)
            self.state["rev"] += 1
            self.state["clients"] = dict(self.clients)
            self.lock.notify_all()
            return result


PORT = 8765
STREAM_TOKENS: dict[str, dict] = {}
TOKENS_LOCK = threading.Lock()
HUB = Hub(initial_state(PORT))

# --------------------------------------------------------------- 종료 관리
SERVER = None            # main()이 띄우는 HTTP 서버
AUTO_EXIT = False        # main()에서만 True (테스트의 make_server는 서버를 유지한다)
EXIT_HOOK = None         # 테스트용 종료 가로채기
SHUTDOWN_GRACE = 3.0     # 컨트롤러 창이 닫힌 뒤 정말 종료하기까지 기다리는 시간(초)
_SHUTDOWN_TIMER = None
_SHUTDOWN_LOCK = threading.Lock()
_SHUTTING_DOWN = threading.Event()


def _cancel_shutdown():
    global _SHUTDOWN_TIMER
    with _SHUTDOWN_LOCK:
        t = _SHUTDOWN_TIMER
        _SHUTDOWN_TIMER = None
    if t is not None:
        try:
            t.cancel()
        except Exception:
            pass


def _schedule_shutdown(reason: str = ""):
    """컨트롤러 창이 닫혔을 때 잠시 뒤 프로그램·송출창을 종료한다 (새로고침이면 취소됨)."""
    if not AUTO_EXIT or _SHUTTING_DOWN.is_set():
        return
    global _SHUTDOWN_TIMER
    with _SHUTDOWN_LOCK:
        if _SHUTDOWN_TIMER is not None:
            return
        t = threading.Timer(SHUTDOWN_GRACE, _do_shutdown, args=(reason,))
        t.daemon = True
        _SHUTDOWN_TIMER = t
        t.start()


def _do_shutdown(reason: str = ""):
    """송출창에 종료를 알려 창을 닫게 하고, 서버·프로세스를 끝낸다."""
    global _SHUTDOWN_TIMER
    with _SHUTDOWN_LOCK:
        _SHUTDOWN_TIMER = None
    if _SHUTTING_DOWN.is_set():
        return
    if not AUTO_EXIT and EXIT_HOOK is None:
        return
    _SHUTTING_DOWN.set()
    try:  # SSE state.shutdown=True → 송출창·리모컨이 스스로 창을 닫는다
        HUB.mutate(lambda st: st.__setitem__("shutdown", True))
    except Exception:
        pass
    time.sleep(0.7)
    if EXIT_HOOK is not None:
        try:
            EXIT_HOOK(reason)
        except Exception:
            pass
        return
    try:
        if SERVER is not None:
            threading.Thread(target=SERVER.shutdown, daemon=True).start()
    except Exception:
        pass
    time.sleep(0.3)
    os._exit(0)


# --------------------------------------------------------------- 동영상 변환
_VIDEO_CONVERTING: set[str] = set()
_VIDEO_CONVERT_LOCK = threading.Lock()
# 업로드 직후(또는 재생 직후) 백그라운드 변환 진행률. key = 원본 영상의 /media/video URL
VIDEO_JOBS: dict[str, dict] = {}
_VIDEO_JOBS_LOCK = threading.Lock()


def _video_src_from_url(url: str) -> Path | None:
    u = unquote(url or "")
    m = re.match(r"^/media/video/(.+)$", u)
    if not m:
        return None
    return store.find_media("video", m.group(1))


def _video_url_for(path: Path) -> str:
    return f"/media/video/{path.name}"


def _update_library_video_url(old_url: str, updates: dict, item_id: str = "") -> None:
    try:
        lib = store.load_library()
        changed = False
        for it in lib.get("video", []):
            if it.get("url") == old_url or (item_id and it.get("id") == item_id):
                it.update(updates)
                changed = True
        if changed:
            store.save_library(lib)
    except Exception:
        pass


def _set_job_state(orig_url: str, job: dict | None) -> None:
    """상태 허브의 video_jobs 를 갱신한다(컨트롤러 배지·라이브러리 목록용)."""
    def fn(st):
        jobs = st.setdefault("video_jobs", {})
        if job is None:
            jobs.pop(orig_url, None)
        else:
            jobs[orig_url] = dict(job)
    try:
        HUB.mutate(fn)
    except Exception:
        pass


def _start_video_convert(src: Path, name: str, orig_url: str, item_id: str = "") -> bool:
    """백그라운드로 H.264 변환을 시작한다. 이미 진행 중이면 False.

    업로드 직후(api_upload)와 재생 시(video.load / video.codec_check / video.convert)
    모두 이 함수를 쓴다. 진행률은 상태의 video_jobs[orig_url] 와 라이브러리 항목에 기록된다.
    """
    key = str(src)
    with _VIDEO_CONVERT_LOCK:
        if key in _VIDEO_CONVERTING:
            return False
        _VIDEO_CONVERTING.add(key)
    info = video_tools.probe(src)
    with _VIDEO_JOBS_LOCK:
        VIDEO_JOBS[orig_url] = {"pct": 0, "status": "converting", "error": "",
                                "item_id": item_id, "name": name, "file": src.name}
    _set_job_state(orig_url, {"pct": 0, "status": "converting", "error": "", "item_id": item_id})

    def progress(pct: float):
        ipct = int(round(max(0.0, min(1.0, pct)) * 100))
        with _VIDEO_JOBS_LOCK:
            if orig_url in VIDEO_JOBS:
                VIDEO_JOBS[orig_url]["pct"] = ipct

        def fn(st):
            jobs = st.setdefault("video_jobs", {})
            j = jobs.get(orig_url)
            if j is not None:
                j["pct"] = ipct
            v = st["video"]
            if v.get("url") == orig_url and v.get("converting"):
                v["convert_pct"] = ipct
        try:
            HUB.mutate(fn)
        except Exception:
            pass
        # 라이브러리 항목에도 진행률을 남긴다(목록을 다시 불러와도 배지가 이어지도록)
        try:
            lib = store.load_library()
            for it in lib.get("video", []):
                if (item_id and it.get("id") == item_id) or it.get("url") == orig_url:
                    it["convert_pct"] = ipct
                    it["converting"] = True
            store.save_library(lib)
        except Exception:
            pass

    def worker():
        dst = video_tools.converted_path(src)
        ok, err = video_tools.convert_to_h264(src, dst, duration=info.get("duration") or 0,
                                              on_progress=progress)
        try:
            if ok:
                new_url = _video_url_for(dst)
                _update_library_video_url(orig_url, {
                    "url": new_url, "file": dst.name, "orig_file": src.name,
                    "converted": True, "codec": "avc1", "needs_convert": False,
                    "converting": False, "convert_pct": 100, "warning": "",
                }, item_id=item_id)
                with _VIDEO_JOBS_LOCK:
                    VIDEO_JOBS.pop(orig_url, None)
                _set_job_state(orig_url, None)

                def fn(st):
                    v = st["video"]
                    if v.get("url") == orig_url and v.get("converting"):
                        v.update({"url": new_url, "name": v.get("name") or name,
                                  "playing": True, "converting": False, "convert_pct": 100,
                                  "error": "", "codec": "avc1", "seek": 0.0,
                                  "seek_id": int(v.get("seek_id") or 0) + 1,
                                  "duration": 0, "time": 0.0})
                        st["screen"] = "video"
                        st["black"] = False
                HUB.mutate(fn)
            else:
                _update_library_video_url(orig_url, {
                    "converting": False, "convert_pct": 0, "needs_convert": True,
                    "warning": f"영상을 H.264로 바꾸지 못했습니다: {err}",
                }, item_id=item_id)
                with _VIDEO_JOBS_LOCK:
                    VIDEO_JOBS.pop(orig_url, None)
                _set_job_state(orig_url, None)

                def fn(st):
                    v = st["video"]
                    if v.get("url") == orig_url:
                        v.update({"converting": False, "playing": False, "convert_pct": 0,
                                  "error": f"영상을 H.264로 바꾸지 못했습니다: {err}"})
                HUB.mutate(fn)
        finally:
            with _VIDEO_JOBS_LOCK:
                VIDEO_JOBS.pop(orig_url, None)
            _set_job_state(orig_url, None)
            with _VIDEO_CONVERT_LOCK:
                _VIDEO_CONVERTING.discard(key)

    threading.Thread(target=worker, daemon=True, name="video-convert").start()
    return True


# --------------------------------------------------------------- 도우미

# 절 표시만 있는 줄 (예: "1절", "2절", "후렴", "Refrain", "1.")
_STANZA_LABEL = re.compile(
    r"^\s*(?:제?\s*\d{1,2}\s*절|[1-9]\s*[.)]|후렴(?:구|절)?|찬양\s*후렴|refrain|chorus)\s*[:：.]?\s*$",
    re.IGNORECASE)


def _stanza_label(line: str) -> str:
    """줄 전체가 절 표시(1절·후렴 등)면 그 이름을, 아니면 빈 문자열을 돌려준다."""
    s = (line or "").strip()
    if not s or len(s) > 14 or not _STANZA_LABEL.match(s):
        return ""
    return s.rstrip(":：. ").strip()


def _chunks(body: str, max_lines: int) -> list[dict]:
    """본문을 한 화면에 나갈 페이지 목록 [{lines, stanza}]으로 나눈다.

    빈 줄로 절을 나누고, '1절'·'2절'·'후렴' 처럼 절 이름만 있는 줄은
    가사 줄로 내보내지 않고 그 절의 표시(stanza)로 붙인다.
    한 절이 max_lines 줄보다 길면 절 안에서 페이지를 이어 나눈다.
    """
    raw = (body or "").replace("\r", "").split("\n")
    max_lines = max(1, int(max_lines or 2))
    stanzas: list[tuple[str, list[str]]] = []
    label, cur = "", []

    def flush():
        nonlocal label, cur
        if cur:
            stanzas.append((label, cur))
        cur = []
        label = ""

    for ln in raw:
        if not ln.strip():
            flush()
            continue
        lab = _stanza_label(ln)
        if lab:
            flush()
            label = lab
            continue
        cur.append(ln.rstrip())
    flush()
    if not stanzas:
        return [{"lines": [""], "stanza": ""}]
    pages: list[dict] = []
    for lab, lines in stanzas:
        for i in range(0, len(lines), max_lines):
            pages.append({"lines": lines[i:i + max_lines], "stanza": lab})
    return pages or [{"lines": [""], "stanza": ""}]


def _item_list(kind: str):
    lib = store.load_library()
    if kind == "lyrics":
        return lib.get("lyrics", [])
    if kind == "order":
        return lib.get("order", [])
    return lib.get("texts", [])


def _bible_cfg(lib: dict) -> dict:
    """라이브러리의 성경 설정을 기본값과 합쳐 돌려준다(없으면 만들어 넣는다)."""
    cfg = bible_mod.merge_config(lib.get("bible"))
    lib["bible"] = cfg
    return cfg


def _text_payload(kind: str, item: dict, chunk: int) -> dict:
    lib = store.load_library()
    st = lib["style"]
    items = _item_list(kind)
    index = next((i for i, x in enumerate(items) if x.get("id") == item.get("id")), 0)
    if kind == "order":
        lines = [item.get("title", "")]
        if item.get("who"):
            lines.append(item["who"])
        return {
            "kind": kind, "item_id": item.get("id", ""), "chunk": 0, "chunk_count": 1,
            "title": item.get("time", ""), "lines": lines,
            "footer": item.get("note", ""), "index": index, "total": len(items),
        }
    pages = _chunks(item.get("body", ""), st.get("max_lines", 2))
    chunk = max(0, min(int(chunk or 0), len(pages) - 1))
    page = pages[chunk]
    return {
        "kind": kind, "item_id": item.get("id", ""), "chunk": chunk,
        "chunk_count": len(pages), "title": item.get("title", ""),
        "lines": page["lines"], "stanza": page.get("stanza", ""),
        "footer": st.get("footer", ""),
        "index": index, "total": len(items),
    }


def _slide_payload(deck: dict, idx: int, step=None) -> dict:
    idx = max(0, min(int(idx or 0), len(deck["slides"]) - 1))
    slide = deck["slides"][idx]
    total_steps = len(slide.get("steps") or [])
    step_mode = bool(deck.get("step_mode", True))
    if step is None:
        step = 0 if step_mode else total_steps
    step = max(0, min(int(step), total_steps))
    return {
        "deck_id": deck["id"], "name": deck.get("name", ""), "index": idx,
        "total": len(deck["slides"]), "slide": slide,
        "w": deck.get("width", 12192000), "h": deck.get("height", 6858000),
        "step": step, "steps_total": total_steps, "step_mode": step_mode,
        "slide_audio": bool(deck.get("slide_audio", True)),
    }


def _lan_ip() -> str:
    ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        ip = ""
    if not ip or ip.startswith("127."):
        try:
            host = socket.gethostname()
            for info in socket.getaddrinfo(host, None, socket.AF_INET):
                cand = info[4][0]
                if not cand.startswith("127."):
                    ip = cand
                    break
        except Exception:
            pass
    if not ip:
        ip = "127.0.0.1"
    return ip


def _remote_url() -> str:
    return f"http://{_lan_ip()}:{PORT}/remote"


def _b64(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii")


def _unb64(s: str) -> str:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad).decode("utf-8")


def _yt_video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/live/|/embed/|/shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def _register_stream(url: str, headers: dict | None = None) -> str:
    tok = uuid.uuid4().hex[:16]
    with TOKENS_LOCK:
        STREAM_TOKENS[tok] = {"url": url,
                              "headers": {str(k): str(v) for k, v in (headers or {}).items() if v},
                              "created": time.time()}
        # 오래된 토큰 정리
        now = time.time()
        for k in [k for k, v in STREAM_TOKENS.items() if now - v["created"] > 6 * 3600]:
            STREAM_TOKENS.pop(k, None)
    return tok


def _proxy_headers(extra: dict | None = None) -> dict:
    h = {"User-Agent": UA, "Accept": "*/*"}
    if extra:
        h.update({k: v for k, v in extra.items() if v})
    return h


# 프록시 요청에서 그대로 넘기면 안 되는 헤더 (호스트·길이·압축은 requests가 직접 정한다)
_STRIP_UPSTREAM = {"host", "content-length", "accept-encoding", "connection",
                   "transfer-encoding", "keep-alive", "range", "te", "upgrade"}


def _stream_request_headers(info: dict, extra: dict | None = None) -> dict:
    """yt-dlp가 준 http_headers(User-Agent·쿠키 등)를 우선 사용하고 필요한 헤더를 덧붙인다."""
    stored = {}
    for k, v in (info.get("headers") or {}).items():
        if not k or v is None or str(k).lower() in _STRIP_UPSTREAM:
            continue
        stored[str(k)] = str(v)
    h = _proxy_headers(stored)
    if extra:
        h.update({k: v for k, v in extra.items() if v})
    return h


def _yt_embed_url(vid: str) -> str:
    return ("https://www.youtube-nocookie.com/embed/" + vid +
            "?autoplay=1&rel=0&modestbranding=1&playsinline=1&enablejsapi=1")


def _yt_video_id_from_state(y: dict) -> str:
    for key in ("url", "direct", "play_url"):
        vid = _yt_video_id(y.get(key) or "")
        if vid:
            return vid
    m = re.search(r"/embed/([A-Za-z0-9_-]{11})", y.get("play_url") or "")
    return m.group(1) if m else ""


def _yt_apply_embed(y: dict, vid: str, *, title: str = "", thumb: str | None = None,
                    is_live: bool | None = None, duration=None, error: str = "",
                    url: str | None = None, playing: bool | None = None) -> None:
    """yt 상태를 유튜브 기본(임베드) 재생으로 바꾼다."""
    if url is not None:
        y["url"] = url
    if title:
        y["title"] = title
    elif not y.get("title") or y.get("title") == "유튜브 재생 준비 중":
        y["title"] = "유튜브 (기본 재생)"
    if thumb is not None:
        y["thumb"] = thumb
    if is_live is not None:
        y["is_live"] = bool(is_live)
    if duration is not None:
        y["duration"] = duration or 0
    y.update({"kind": "embed", "play_url": _yt_embed_url(vid), "direct": "",
              "seek": 0.0, "seek_id": int(y.get("seek_id") or 0) + 1,
              "error": error})
    if playing is not None:
        y["playing"] = bool(playing)
    HUB.state["screen"] = "youtube"
    HUB.state["black"] = False


# --------------------------------------------------------------- 액션

def apply_action(action: str, d: dict) -> dict:
    """상태를 바꾼다. 반환값은 컨트롤러에 돌려줄 부가 정보."""
    lib = store.load_library()
    extra: dict = {}

    def set_screen(s):
        HUB.state["screen"] = s

    if action == "text.show":
        kind = d.get("kind") or "text"
        items = _item_list(kind)
        item = next((x for x in items if x.get("id") == d.get("item_id")), None)
        if not item and items:
            item = items[0]
        if item:
            payload = _text_payload(kind, item, int(d.get("chunk") or 0))
            HUB.state["text"] = payload
            set_screen("text")
            HUB.state["black"] = False

    elif action in ("text.next", "text.prev"):
        st = HUB.state["text"]
        kind = st.get("kind") or "text"
        items = _item_list(kind)
        if not items:
            return extra
        idx = next((i for i, x in enumerate(items) if x.get("id") == st.get("item_id")), 0)
        chunk = int(st.get("chunk") or 0)
        if action == "text.next":
            if chunk + 1 < int(st.get("chunk_count") or 1):
                new_item, new_chunk = items[idx], chunk + 1
            else:
                new_item = items[(idx + 1) % len(items)]
                new_chunk = 0
        else:
            if chunk > 0:
                new_item, new_chunk = items[idx], chunk - 1
            else:
                new_item = items[(idx - 1) % len(items)]
                new_chunk = 10 ** 6
        payload = _text_payload(kind, new_item, new_chunk)
        HUB.state["text"] = payload
        set_screen("text")

    elif action == "text.clear":
        if HUB.state["screen"] in ("text",):
            set_screen("blank")
        else:
            set_screen("blank")

    elif action == "black.set":
        HUB.state["black"] = bool(d.get("value"))
    elif action == "black.toggle":
        HUB.state["black"] = not HUB.state["black"]
    elif action == "standby.show":
        HUB.state["black"] = False
        set_screen("standby")
    elif action == "blank.show":
        HUB.state["black"] = False
        set_screen("blank")

    elif action == "slide.show":
        deck = store.load_deck(d.get("deck_id") or "")
        if deck and deck.get("slides"):
            step = d.get("step")
            HUB.state["slide"] = _slide_payload(deck, d.get("index") or 0,
                                               step if step is not None else None)
            set_screen("slide")
            HUB.state["black"] = False
    elif action in ("slide.next", "slide.prev"):
        st = HUB.state["slide"]
        deck = store.load_deck(st.get("deck_id") or "")
        if deck and deck.get("slides"):
            idx = int(st.get("index") or 0)
            step = int(st.get("step") or 0)
            slide = deck["slides"][idx]
            total_steps = len(slide.get("steps") or [])
            step_mode = bool(deck.get("step_mode", True))
            if action == "slide.next":
                if step_mode and step < total_steps:
                    HUB.state["slide"] = _slide_payload(deck, idx, step + 1)
                else:
                    HUB.state["slide"] = _slide_payload(deck, idx + 1, 0)
            else:
                if step_mode and step > 0:
                    HUB.state["slide"] = _slide_payload(deck, idx, step - 1)
                else:
                    ni = max(0, idx - 1)
                    nsteps = len(deck["slides"][ni].get("steps") or [])
                    HUB.state["slide"] = _slide_payload(deck, ni, nsteps)
            set_screen("slide")
    elif action == "powerpoint.open":
        deck = store.load_deck(d.get("deck_id") or "")
        if not deck:
            extra["ppt"] = {"ok": False, "error": "PPT를 먼저 등록하세요."}
        else:
            res = powerpoint.open_show(deck, int(d.get("monitor") or 1))
            extra["ppt"] = res
            if res.get("ok"):
                HUB.state["ppt"].update({"active": True, "file": deck.get("name", ""),
                                         "monitor": res.get("monitor", 1),
                                         "error": "", "version": res.get("version", "")})
                set_screen("powerpoint")
                HUB.state["black"] = False
            else:
                HUB.state["ppt"]["error"] = res.get("error", "")
    elif action in ("powerpoint.next", "powerpoint.prev", "powerpoint.black",
                    "powerpoint.end", "powerpoint.resume"):
        cmd = action.split(".", 1)[1]
        res = powerpoint.command(cmd)
        extra["ppt"] = res
        if cmd == "end":
            HUB.state["ppt"]["active"] = False
            if HUB.state["screen"] == "powerpoint":
                set_screen("standby")
        elif cmd == "black":
            HUB.state["black"] = bool(res.get("black"))
        elif cmd in ("next", "prev"):
            HUB.state["ppt"]["stage"] = res.get("stage", "")

    elif action == "image.show":
        HUB.state["image"] = {"url": d.get("url", ""), "name": d.get("name", "")}
        set_screen("image")
        HUB.state["black"] = False
    elif action in ("image.next", "image.prev"):
        images = lib.get("images", [])
        if images:
            cur_url = HUB.state["image"].get("url", "")
            idx = next((i for i, x in enumerate(images) if x.get("url") == cur_url), -1)
            step = 1 if action == "image.next" else -1
            ni = (idx + step) % len(images) if idx >= 0 else 0
            it = images[ni]
            HUB.state["image"] = {"url": it.get("url", ""), "name": it.get("name", "")}
            set_screen("image")
            HUB.state["black"] = False

    elif action == "video.load":
        v = HUB.state["video"]
        url = d.get("url", "")
        name = d.get("name", "")
        src = _video_src_from_url(url)
        info = video_tools.probe(src) if src else {}
        converting = False
        error = ""
        codec = (info.get("video") or "") if info else ""
        vid_item = next((it for it in lib.get("video", []) if it.get("url") == url), {})
        item_id = vid_item.get("id", "")
        if info and info.get("needs_convert"):
            conv = video_tools.cached_converted(src)
            if conv is not None:            # 이미 만들어 둔 H.264 변환본
                url = _video_url_for(conv)
                codec = "avc1"
                _update_library_video_url(d["url"], {
                    "url": url, "file": conv.name, "orig_file": src.name, "converted": True,
                    "codec": "avc1", "needs_convert": False, "converting": False,
                    "convert_pct": 100, "warning": ""}, item_id=item_id)
            elif video_tools.find_ffmpeg():  # 변환하며 재생 (같은 파일이 이미 변환 중이어도 그대로 기다린다)
                _start_video_convert(src, name, url, item_id=item_id)
                converting = True
            else:
                error = (f"이 영상은 {video_tools.codec_label(codec)} 코덱이라 이 PC 브라우저에서 "
                         "화면이 나오지 않습니다. FFmpeg(변환 도구)가 없어 H.264로 바꿀 수 없습니다.")
        elif src and not (info and info.get("needs_convert")) and not info.get("known"):
            pass
        v.update({"url": url, "name": name,
                  "playing": False if (converting or error) else bool(d.get("autoplay", True)),
                  "seek": 0.0, "seek_id": v["seek_id"] + 1,
                  "converting": converting, "convert_pct": 0, "error": error, "codec": codec})
        extra["video"] = {"converting": converting, "error": error, "codec": codec}
        set_screen("video")
        HUB.state["black"] = False
    elif action == "video.codec_check":
        # 송출창이 "재생은 되는데 videoWidth가 0"(화면이 까맣다)을 알려오면 여기서 변환·안내한다
        v = HUB.state["video"]
        url = (d.get("url") or "").strip() or v.get("url", "")
        if not url or url != v.get("url") or v.get("converting"):
            return extra
        src = _video_src_from_url(url)
        if not src:
            return extra
        info = video_tools.probe(src)
        conv = video_tools.cached_converted(src)
        vid_item = next((it for it in lib.get("video", []) if it.get("url") == url), {})
        item_id = vid_item.get("id", "")
        if info.get("needs_convert") and conv is not None:
            new_url = _video_url_for(conv)
            _update_library_video_url(url, {"url": new_url, "file": conv.name, "converted": True,
                                            "codec": "avc1", "needs_convert": False, "warning": ""},
                                      item_id=item_id)
            v.update({"url": new_url, "playing": True, "seek": 0.0,
                      "seek_id": int(v.get("seek_id") or 0) + 1, "error": "", "codec": "avc1"})
            extra["video"] = {"converted": True}
        elif info.get("needs_convert") or not info.get("known"):
            if video_tools.find_ffmpeg():
                if _start_video_convert(src, v.get("name", ""), url, item_id=item_id):
                    v.update({"converting": True, "convert_pct": 0, "playing": False,
                              "error": "", "codec": info.get("video", "")})
                    extra["video"] = {"converting": True}
            else:
                label = info.get("label") or "브라우저가 지원하지 않는 코덱"
                v.update({"playing": False,
                          "error": f"이 영상은 {label}이라 이 PC에서 화면이 나오지 않습니다. "
                                   "H.264 MP4로 변환해 다시 올려 주세요."})
        else:
            v.update({"playing": False,
                      "error": "영상 화면을 표시하지 못했습니다. 다른 플레이어에서 H.264 MP4로 "
                               "저장한 뒤 다시 올려 주세요."})
    elif action == "video.convert":
        v = HUB.state["video"]
        url = v.get("url", "")
        src = _video_src_from_url(url)
        vid_item = next((it for it in lib.get("video", []) if it.get("url") == url), {})
        if src and not v.get("converting"):
            if video_tools.find_ffmpeg():
                if _start_video_convert(src, v.get("name", ""), url, item_id=vid_item.get("id", "")):
                    v.update({"converting": True, "convert_pct": 0, "playing": False, "error": ""})
                    extra["video"] = {"converting": True}
            else:
                v.update({"error": "FFmpeg(변환 도구)가 없어 변환할 수 없습니다."})
    elif action == "video.toggle":
        HUB.state["video"]["playing"] = not HUB.state["video"]["playing"]
        set_screen("video")
    elif action == "video.play":
        HUB.state["video"]["playing"] = True
        set_screen("video")
    elif action == "video.pause":
        HUB.state["video"]["playing"] = False
    elif action == "video.seek":
        v = HUB.state["video"]
        v["seek"] = float(d.get("time") or 0)
        v["seek_id"] += 1
    elif action == "video.volume":
        HUB.state["video"]["volume"] = max(0.0, min(1.0, float(d.get("volume") or 0)))
    elif action == "video.repeat":
        HUB.state["video"]["repeat"] = bool(d.get("repeat"))
    elif action == "video.duration":
        HUB.state["video"]["duration"] = float(d.get("duration") or 0)

    elif action == "audio.load":
        playlist = lib.get("audio", [])
        idx = int(d.get("index", -1))
        if playlist and 0 <= idx < len(playlist):
            item = playlist[idx]
            a = HUB.state["audio"]
            a.update({"index": idx, "url": store.media_url("audio", item["file"]),
                      "name": item.get("name", ""), "seek": 0.0,
                      "seek_id": a["seek_id"] + 1,
                      "playing": bool(d.get("autoplay", True)),
                      "duration": 0})
        elif not playlist:
            extra["message"] = "등록된 음악이 없습니다."
    elif action in ("audio.toggle", "audio.play", "audio.pause"):
        a = HUB.state["audio"]
        if action == "audio.toggle":
            a["playing"] = not a["playing"]
        else:
            a["playing"] = action == "audio.play"
    elif action in ("audio.next", "audio.prev"):
        playlist = lib.get("audio", [])
        if playlist:
            a = HUB.state["audio"]
            step = 1 if action == "audio.next" else -1
            idx = (int(a.get("index") or 0) + step) % len(playlist)
            item = playlist[idx]
            a.update({"index": idx, "url": store.media_url("audio", item["file"]),
                      "name": item.get("name", ""), "seek": 0.0,
                      "seek_id": a["seek_id"] + 1, "playing": True, "duration": 0})
    elif action == "audio.seek":
        a = HUB.state["audio"]
        a["seek"] = float(d.get("time") or 0)
        a["seek_id"] += 1
    elif action == "audio.volume":
        HUB.state["audio"]["volume"] = max(0.0, min(1.0, float(d.get("volume") or 0)))
    elif action == "audio.mute":
        HUB.state["audio"]["muted"] = bool(d.get("muted"))
    elif action == "audio.repeat":
        HUB.state["audio"]["repeat"] = d.get("repeat", "all")
    elif action == "audio.fade":
        HUB.state["audio"]["fade_ms"] = max(0, min(5000, int(d.get("fade_ms") or 0)))
    elif action == "audio.stop":
        a = HUB.state["audio"]
        a.update({"playing": False, "seek": 0.0, "seek_id": a["seek_id"] + 1})
    elif action == "audio.duration":
        HUB.state["audio"]["duration"] = float(d.get("duration") or 0)

    elif action == "yt.load":
        url = (d.get("url") or "").strip()
        res = youtube.resolve(url)
        y = HUB.state["yt"]
        if not res.get("ok"):
            y["error"] = res.get("error", "재생 주소를 가져오지 못했습니다.")
            vid = _yt_video_id(url)
            if vid:  # 광고 없는 직접 재생이 막히면 기본(임베드) 재생으로 넘어간다
                _yt_apply_embed(y, vid, title="유튜브 (기본 재생)", thumb="",
                                is_live=False, duration=0, url=url, playing=True,
                                error=y["error"])
                extra["yt"] = {"ok": False, "embed": True, "kind": "embed",
                               "title": y["title"], "error": y["error"],
                               "message": "광고 없는 재생이 차단되어 기본 재생으로 열었습니다. 광고가 나올 수 있습니다."}
            else:
                extra["yt"] = {"ok": False, "error": y["error"]}
        else:
            # 직접 재생 주소가 실제로 응답하는지 짧게 확인 (5초)
            stream_ok, why = youtube.check_stream(res["direct"], res.get("headers") or {},
                                                  kind=res.get("kind") or "file", timeout=5.0)
            if not stream_ok:
                vid = res.get("id") or _yt_video_id(url)
            else:
                vid = ""
            if vid:  # 403·연결 실패·정체 → 기본(임베드) 재생으로 자동 폴백
                _yt_apply_embed(y, vid, title=res.get("title") or "유튜브 (기본 재생)",
                                thumb=res.get("thumbnail") or "",
                                is_live=res.get("is_live", False),
                                duration=res.get("duration") or 0, url=url, playing=True,
                                error=f"직접 재생 확인 실패({why})")
                extra["yt"] = {"ok": False, "embed": True, "kind": "embed",
                               "title": y["title"], "error": y["error"],
                               "message": "광고 없는 직접 재생이 막혀 기본 재생(임베드)으로 열었습니다. 광고가 나올 수 있습니다."}
            elif not stream_ok:
                y["error"] = f"직접 재생 확인 실패({why})"
                extra["yt"] = {"ok": False, "error": y["error"]}
            else:
                tok = _register_stream(res["direct"], res.get("headers") or {})
                if res["kind"] == "hls":
                    play_url = f"/yt/hls/{tok}/playlist.m3u8"
                else:
                    play_url = f"/yt/stream/{tok}"
                y.update({"url": url, "title": res.get("title", ""),
                          "kind": res["kind"], "play_url": play_url,
                          "direct": res["direct"], "playing": True, "seek": 0.0,
                          "seek_id": y["seek_id"] + 1, "is_live": res.get("is_live", False),
                          "duration": res.get("duration") or 0,
                          "thumb": res.get("thumbnail") or "", "error": ""})
                set_screen("youtube")
                HUB.state["black"] = False
                rec = lib.setdefault("yt_recent", [])
                rec = [r for r in rec if r.get("url") != url]
                rec.insert(0, {"url": url, "title": res.get("title", ""), "at": time.time()})
                lib["yt_recent"] = rec[:12]
                store.save_library(lib)
                extra["yt"] = {"ok": True, "title": res.get("title", ""),
                               "is_live": res.get("is_live", False), "kind": res["kind"]}
    elif action == "yt.fallback_embed":
        y = HUB.state["yt"]
        if y.get("kind") == "embed" and y.get("play_url"):
            extra["yt"] = {"ok": True, "embed": True, "kind": "embed",
                           "title": y.get("title", ""),
                           "message": "이미 기본 재생(임베드) 모드입니다."}
        else:
            vid = _yt_video_id_from_state(y) or _yt_video_id(d.get("url") or "")
            if not vid:
                extra["yt"] = {"ok": False,
                               "error": "전환할 유튜브 영상이 없습니다. 먼저 유튜브 주소로 재생을 눌러 주세요."}
            else:
                _yt_apply_embed(y, vid, error="")
                extra["yt"] = {"ok": True, "embed": True, "kind": "embed",
                               "title": y.get("title", ""),
                               "message": "기본 재생(임베드)으로 전환했습니다. 광고가 나올 수 있습니다."}
    elif action in ("yt.toggle", "yt.play", "yt.pause"):
        y = HUB.state["yt"]
        if action == "yt.toggle":
            y["playing"] = not y["playing"]
        else:
            y["playing"] = action == "yt.play"
        if y.get("play_url"):
            set_screen("youtube")
    elif action == "yt.volume":
        HUB.state["yt"]["volume"] = max(0.0, min(1.0, float(d.get("volume") or 0)))
    elif action == "yt.stop":
        y = HUB.state["yt"]
        y.update({"playing": False, "play_url": "", "url": "", "title": ""})
        if HUB.state["screen"] == "youtube":
            set_screen("blank")

    elif action == "bible.show":
        bc = _bible_cfg(lib)
        payload = bible_mod.build_payload(
            bc,
            version=d.get("version"),
            ref=d.get("ref") or d.get("reference"),
            book=d.get("book"), chapter=d.get("chapter"),
            verse=d.get("verse") or d.get("v1") or d.get("verse_start"),
            verse_end=d.get("verse_end") or d.get("v2") or d.get("verse_end_num"),
            chapter_end=d.get("chapter_end"),
            compare_version=d.get("compare_version"),
            compare_mode=d.get("compare_mode") if d.get("compare_mode") is not None else d.get("compare"),
            per_slide=d.get("per_slide"),
            show_version=d.get("show_version") if d.get("show_version") is not None else None,
            ref_style=d.get("ref_style"),
            style=d.get("style"),
            index=d.get("index"),
        )
        HUB.state["bible"] = payload
        bible_mod.add_recent(bc, payload)
        set_screen("bible")
        HUB.state["black"] = False
        extra["bible"] = {"ok": True, "title": payload["title"], "ref": payload["ref_full"],
                          "slide_count": payload["slide_count"], "index": payload["index"],
                          "version": payload["version"], "version_name": payload["version_name"],
                          "compare_mode": payload["compare_mode"]}
    elif action in ("bible.next", "bible.prev"):
        bp = HUB.state.get("bible") or {}
        if bp.get("slides"):
            bible_mod.move_slide(bp, 1 if action == "bible.next" else -1)
            HUB.state["bible"] = bp
            set_screen("bible")
            HUB.state["black"] = False
            extra["bible"] = {"ok": True, "title": bp["title"], "index": bp["index"],
                              "slide_count": bp["slide_count"], "ref": bp["ref_full"]}
    elif action == "bible.clear":
        if HUB.state["screen"] == "bible":
            set_screen("blank")
        HUB.state["black"] = False
    elif action == "bible.resume":
        bp = HUB.state.get("bible") or {}
        if bp.get("slides"):
            set_screen("bible")
            HUB.state["black"] = False
            extra["bible"] = {"ok": True, "title": bp.get("title", "")}
    elif action == "bible.update":
        bc = _bible_cfg(lib)
        touched = False
        if isinstance(d.get("settings"), dict):
            for k, v in d["settings"].items():
                if k in bible_mod.DEFAULT_SETTINGS:
                    bc["settings"][k] = v
                    touched = True
        if isinstance(d.get("style"), dict):
            for k, v in d["style"].items():
                if k in bible_mod.DEFAULT_STYLE:
                    bc["style"][k] = v
                    touched = True
        if d.get("template_id"):
            try:
                bible_mod.apply_template(bc, d["template_id"])
                touched = False  # apply_template 가 이미 저장
            except ValueError:
                pass
        if touched:
            store.save_library(lib)
        old = HUB.state.get("bible") or {}
        if old.get("slides"):
            newp = bible_mod.rebuild_payload(bc, old, style=d.get("style") if isinstance(d.get("style"), dict) else None)
            HUB.state["bible"] = newp
            extra["bible"] = {"ok": True, "title": newp["title"], "slide_count": newp["slide_count"],
                              "index": newp["index"], "compare_mode": newp["compare_mode"]}
        else:
            extra["bible"] = {"ok": True, "settings": dict(bc["settings"]), "style": dict(bc["style"])}
    elif action == "bible.template.save":
        bc = _bible_cfg(lib)
        tpl = bible_mod.save_template(bc, d.get("name") or "",
                                      d.get("style") if isinstance(d.get("style"), dict) else None,
                                      d.get("id"))
        extra["template"] = tpl
    elif action == "bible.template.apply":
        bc = _bible_cfg(lib)
        tpl = bible_mod.apply_template(bc, d.get("id") or "")
        old = HUB.state.get("bible") or {}
        if old.get("slides"):
            newp = bible_mod.rebuild_payload(bc, old, index=old.get("index"))
            HUB.state["bible"] = newp
            extra["bible"] = {"ok": True, "title": newp["title"], "slide_count": newp["slide_count"],
                              "index": newp["index"], "compare_mode": newp["compare_mode"]}
        extra["template"] = {"id": tpl["id"], "name": tpl["name"]}
    elif action == "bible.template.delete":
        bc = _bible_cfg(lib)
        ok = bible_mod.delete_template(bc, d.get("id") or "")
        extra["deleted"] = bool(ok)
    elif action == "bible.favorite.add":
        bc = _bible_cfg(lib)
        bp = HUB.state.get("bible") or {}
        if (d.get("ref") or d.get("book")) and not d.get("from_state"):
            bp = bible_mod.build_payload(bc, ref=d.get("ref"), book=d.get("book"),
                                         chapter=d.get("chapter"), verse=d.get("verse"),
                                         verse_end=d.get("verse_end"), chapter_end=d.get("chapter_end"),
                                         version=d.get("version"), index=0, save_settings=False)
        if not bp.get("ref_full"):
            raise ValueError("즐겨찾기에 넣을 구절이 없습니다.")
        extra["favorite"] = bible_mod.add_favorite(bc, bp)
    elif action == "bible.favorite.remove":
        bc = _bible_cfg(lib)
        extra["deleted"] = bible_mod.remove_favorite(bc, d.get("id") or "")
    elif action == "bible.recent.clear":
        bc = _bible_cfg(lib)
        bc["recent"] = []
        store.save_library(lib)

    elif action == "style.update":
        style = HUB.state["style"]
        for k, v in (d.get("style") or {}).items():
            style[k] = v
        lib["style"] = dict(style)
        store.save_library(lib)
        # 표시 중인 자막도 새 스타일로 다시 계산
        st = HUB.state["text"]
        if st.get("kind") in ("text", "lyrics") and st.get("item_id"):
            items = _item_list(st["kind"])
            item = next((x for x in items if x.get("id") == st["item_id"]), None)
            if item:
                HUB.state["text"] = _text_payload(st["kind"], item, st.get("chunk", 0))

    elif action == "standby.update":
        sb = HUB.state["standby"]
        for k, v in (d.get("standby") or {}).items():
            sb[k] = v
        lib["standby"] = dict(sb)
        store.save_library(lib)

    elif action == "media.progress":
        a = HUB.state["audio"]
        v = HUB.state["video"]
        if d.get("audio_time") is not None:
            a["time"] = float(d.get("audio_time") or 0)
        if d.get("audio_duration"):
            a["duration"] = float(d.get("audio_duration") or 0)
        if d.get("video_time") is not None:
            v["time"] = float(d.get("video_time") or 0)
        if d.get("video_duration"):
            v["duration"] = float(d.get("video_duration") or 0)

    elif action == "message":
        HUB.state["message"] = d.get("text", "")
    elif action == "app.controller_closed":
        # 컨트롤러 창을 닫았다는 알림(pagehide) — 잠시 뒤에도 없으면 프로그램 종료
        _schedule_shutdown("controller_closed")
    elif action == "app.shutdown":
        threading.Timer(0.05, _do_shutdown, args=("manual",)).start()
    else:
        raise ValueError(f"알 수 없는 동작: {action}")

    return extra


# --------------------------------------------------------------- 라우트

@APP.get("/")
def index():
    return render_template("controller.html", version=store.VERSION)


@APP.get("/output")
def output():
    return render_template("output.html", version=store.VERSION)


@APP.get("/remote")
def remote():
    return render_template("remote.html", version=store.VERSION)


@APP.get("/api/state")
def api_state():
    return jsonify(HUB.snapshot())


@APP.get("/api/events")
def api_events():
    role = request.args.get("role", "controller")
    if role not in ("controller", "output", "remote", "preview"):
        role = "controller"

    def gen():
        hub = HUB  # 연결이 끊길 때 다른 허브(테스트 등)에 영향을 주지 않도록 이 연결의 허브를 붙잡는다
        if role == "controller":   # 컨트롤러가 다시 붙었다(새로고침 등) → 예약된 종료 취소
            _cancel_shutdown()
        hub.bump(role, 1)
        last = -1
        try:
            first = hub.snapshot()
            yield "retry: 1500\n\n"
            yield "data: " + json.dumps({"type": "state", "state": first}, ensure_ascii=False) + "\n\n"
            last = first["rev"]
            if first.get("shutdown"):
                return
            while True:
                with hub.lock:
                    ok = hub.lock.wait_for(lambda: hub.state["rev"] != last, timeout=15)
                    rev = hub.state["rev"]
                    data = None
                    if ok and rev != last:
                        data = json.loads(json.dumps(hub.state))
                        data["clients"] = dict(hub.clients)
                    last = rev
                if data is not None:
                    yield "data: " + json.dumps({"type": "state", "state": data}, ensure_ascii=False) + "\n\n"
                    if data.get("shutdown"):
                        break
                else:
                    if hub.state.get("shutdown"):
                        break
                    yield ": ping\n\n"
        except GeneratorExit:
            pass
        finally:
            hub.bump(role, -1)
            # 지금 살아 있는 허브의 컨트롤러가 모두 끊겼을 때만 종료를 예약한다.
            # (테스트/재시작으로 이전 허브의 연결이 늦게 정리될 때 새 실행을 끄지 않도록)
            if role == "controller" and hub is HUB and hub.clients.get("controller", 0) == 0:
                _schedule_shutdown("controller_disconnected")

    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                             "X-Accel-Buffering": "no"})


@APP.post("/api/do")
def api_do():
    payload = request.get_json(silent=True) or {}
    action = payload.get("action") or ""
    try:
        extra = HUB.mutate(lambda st: apply_action(action, payload))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), 500
    return jsonify({"ok": True, **(extra or {}), "state": HUB.snapshot()})


@APP.get("/api/info")
def api_info():
    ip = _lan_ip()
    url = f"http://{ip}:{PORT}/remote"
    return jsonify({"app": "deoksin-presenter", "ip": ip, "port": PORT, "remote_url": url,
                    "local_url": f"http://127.0.0.1:{PORT}/",
                    "lan_url": f"http://{ip}:{PORT}/",
                    "version": store.VERSION, "data_dir": str(store.data_dir()),
                    "hostname": socket.gethostname()})


@APP.get("/qr.png")
def qr_png():
    text = request.args.get("text") or _remote_url()
    size = int(request.args.get("size") or 240)
    qr = qrcode.QRCode(box_size=8, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b1020", back_color="white").convert("RGB")
    img = img.resize((size, size))
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", max_age=0)


# --------------------------------------------------------------- 라이브러리

@APP.get("/api/library")
def api_library():
    return jsonify(store.load_library())


@APP.post("/api/library")
def api_library_save():
    data = request.get_json(silent=True) or {}
    lib = store.load_library()
    for key in ("texts", "lyrics", "order", "audio", "video", "images"):
        if key in data and isinstance(data[key], list):
            lib[key] = data[key]
    for key in ("standby", "style"):
        if key in data and isinstance(data[key], dict):
            lib[key] = data[key]
    if "yt_recent" in data and isinstance(data["yt_recent"], list):
        lib["yt_recent"] = data["yt_recent"]
    if "bible" in data and isinstance(data["bible"], dict):
        cur = _bible_cfg(lib)
        if isinstance(data["bible"].get("settings"), dict):
            cur["settings"].update({k: v for k, v in data["bible"]["settings"].items()
                                     if k in bible_mod.DEFAULT_SETTINGS})
        if isinstance(data["bible"].get("style"), dict):
            cur["style"].update({k: v for k, v in data["bible"]["style"].items()
                                  if k in bible_mod.DEFAULT_STYLE})
        if isinstance(data["bible"].get("templates"), list):
            cur["templates"] = data["bible"]["templates"]
        if isinstance(data["bible"].get("favorites"), list):
            cur["favorites"] = data["bible"]["favorites"]
        if isinstance(data["bible"].get("recent"), list):
            cur["recent"] = data["bible"]["recent"]
    store.save_library(lib)
    if "style" in data:
        HUB.mutate(lambda st: st["style"].update(data["style"]))
    if "standby" in data:
        HUB.mutate(lambda st: st["standby"].update(data["standby"]))
    return jsonify({"ok": True, "library": lib})


# --------------------------------------------------------------- 성경

_SYSTEM_FONTS = [
    "Malgun Gothic", "맑은 고딕", "바탕", "돋움", "굴림", "궁서",
    "함초롬바탕", "함초롬돋움", "HY헤드라인M", "HY궁서",
    "NanumGothic", "NanumMyeongjo", "Noto Sans KR", "Noto Serif KR",
    "Black Han Sans", "Gowun Batang", "Arial", "Georgia", "Times New Roman",
]


def _bible_json_error(exc, code: int = 400):
    return jsonify({"ok": False, "error": str(exc)}), code


@APP.get("/api/bible/versions")
def api_bible_versions():
    try:
        vs = bible_mod.list_versions()
    except Exception as exc:
        return _bible_json_error(exc, 500)
    return jsonify({"ok": True, "versions": vs, "default_version": "NKRV"})


@APP.get("/api/bible/templates")
def api_bible_templates():
    bc = _bible_cfg(store.load_library())
    return jsonify({"ok": True, "templates": bible_mod.all_templates(bc),
                    "settings": dict(bc["settings"]), "style": dict(bc["style"]),
                    "favorites": list(bc.get("favorites") or []),
                    "recent": list(bc.get("recent") or [])})


@APP.get("/api/bible/fonts")
def api_bible_fonts():
    uploaded = []
    try:
        for p in sorted(store.media_dir("fonts").iterdir()):
            if p.is_file() and p.suffix.lower() in (".ttf", ".otf", ".woff", ".woff2"):
                uploaded.append({"name": p.stem, "file": p.name,
                                 "url": store.media_url("fonts", p.name)})
    except Exception:
        pass
    return jsonify({"ok": True, "system": _SYSTEM_FONTS, "uploaded": uploaded})


@APP.get("/api/bible/books")
def api_bible_books():
    version = request.args.get("version") or "NKRV"
    try:
        return jsonify({"ok": True, **bible_mod.list_books(version)})
    except Exception as exc:
        return _bible_json_error(exc, 404)


@APP.get("/api/bible/chapters")
def api_bible_chapters():
    version = request.args.get("version") or "NKRV"
    book = request.args.get("book") or ""
    try:
        return jsonify({"ok": True, **bible_mod.list_chapters(version, book)})
    except Exception as exc:
        return _bible_json_error(exc, 404)


@APP.get("/api/bible/verses")
def api_bible_verses():
    version = request.args.get("version") or "NKRV"
    book = request.args.get("book") or ""
    try:
        chapter = int(request.args.get("chapter") or 1)
        return jsonify({"ok": True, **bible_mod.list_verses(version, book, chapter)})
    except Exception as exc:
        return _bible_json_error(exc, 404)


@APP.get("/api/bible/search")
def api_bible_search():
    q = request.args.get("q") or ""
    version = request.args.get("version") or "all"
    try:
        limit = max(1, min(200, int(request.args.get("limit") or 60)))
    except Exception:
        limit = 60
    try:
        results = bible_mod.search(q, version, limit)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True, "query": q, "version": version, "results": results,
                    "count": len(results)})


@APP.get("/api/bible/parse")
def api_bible_parse():
    q = request.args.get("q") or ""
    p = bible_mod.parse_reference(q)
    if not p:
        return jsonify({"ok": False, "error": f"구절 형식을 읽을 수 없습니다: {q}"}), 400
    b = bible_mod.BOOK_BY_ID.get(p["book"], {})
    out = dict(p)
    out["book_name"] = b.get("name", "")
    out["book_abbr"] = b.get("abbr", "")
    out["ref_full"] = bible_mod._fmt_one_ref(b.get("name", ""), p["chapter"], p.get("verse") or 1,
                                             p.get("verse_end"), p.get("chapter_end"))
    out["ref_short"] = bible_mod._fmt_one_ref(b.get("abbr", ""), p["chapter"], p.get("verse") or 1,
                                              p.get("verse_end"), p.get("chapter_end"))
    return jsonify({"ok": True, "parsed": out})


@APP.post("/api/bible/import")
def api_bible_import():
    f = request.files.get("file") or (request.files.getlist("files") or [None])[0]
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "파일이 없습니다."}), 400
    raw = f.read()
    if not raw:
        return jsonify({"ok": False, "error": "빈 파일입니다."}), 400
    try:
        data = bible_mod.parse_bible_file(f.filename, raw)
        prev = bible_mod.preview_of(data, f.filename)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    preview_only = str(request.args.get("preview_only") or request.form.get("preview_only") or "").lower()
    preview_only = preview_only in ("1", "true", "yes", "on")
    if preview_only:
        token = uuid.uuid4().hex[:12]
        with bible_mod._META_LOCK:
            if len(bible_mod._PENDING) > 10:
                bible_mod._PENDING.clear()
            bible_mod._PENDING[token] = {"data": data, "filename": f.filename, "preview": prev}
        return jsonify({"ok": True, "saved": False, "token": token, "preview": prev})
    name = (request.form.get("name") or request.args.get("name") or "").strip()
    if not name:
        name = Path(f.filename).stem
    try:
        meta = bible_mod.save_imported(data, name)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True, "saved": True, "version": meta, "preview": prev})


@APP.post("/api/bible/import/confirm")
def api_bible_import_confirm():
    body = request.get_json(silent=True) or {}
    token = body.get("token") or ""
    with bible_mod._META_LOCK:
        item = bible_mod._PENDING.pop(token, None)
    if not item:
        return jsonify({"ok": False, "error": "가져오기 미리보기가 만료되었습니다. 파일을 다시 올려 주세요."}), 400
    name = (body.get("name") or "").strip() or Path(item.get("filename") or "").stem or "내 성경 역본"
    try:
        meta = bible_mod.save_imported(item["data"], name)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True, "saved": True, "version": meta, "preview": item.get("preview")})


@APP.post("/api/bible/rename")
def api_bible_rename():
    body = request.get_json(silent=True) or {}
    try:
        meta = bible_mod.rename_version(body.get("id") or "", body.get("name") or "")
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True, "version": meta})


@APP.post("/api/bible/delete")
def api_bible_delete():
    body = request.get_json(silent=True) or {}
    try:
        bible_mod.delete_version(body.get("id") or "")
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True})


@APP.delete("/api/bible/<vid>")
def api_bible_delete_vid(vid):
    try:
        bible_mod.delete_version(vid)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    return jsonify({"ok": True})


@APP.get("/api/bible/pptx")
def api_bible_pptx():
    """현재 성경 설정(또는 쿼리로 지정한 구절)을 16:9 PPTX로 내보낸다."""
    import copy
    lib = store.load_library()
    bc = copy.deepcopy(_bible_cfg(lib))
    a = request.args
    for key in ("version", "compare_version", "compare_mode", "per_slide", "ref_style"):
        if a.get(key):
            bc["settings"][key] = a.get(key)
    if a.get("show_version") is not None and a.get("show_version") != "":
        bc["settings"]["show_version"] = str(a.get("show_version")).lower() in ("1", "true", "yes")
    try:
        payload = bible_mod.build_payload(
            bc, ref=a.get("ref") or a.get("reference"),
            book=a.get("book"), chapter=a.get("chapter"), verse=a.get("verse"),
            verse_end=a.get("verse_end"), chapter_end=a.get("chapter_end"),
            index=int(a.get("index") or 0), save_settings=False)
        img_path = None
        bg_image = (payload.get("style") or {}).get("bg_image") or ""
        m = re.match(r"^/media/images/(.+)$", unquote(bg_image))
        if m:
            img_path = store.find_media("images", m.group(1))
        bio = bible_mod.export_pptx(payload, image_path=img_path)
    except Exception as exc:
        return _bible_json_error(exc, 400)
    base = re.sub(r"[\\/:*?\"<>|]+", "_",
                  f"성경_{payload.get('book_name', '')}_{payload.get('chapter', 1)}_{payload.get('verse', 1)}")
    return send_file(bio, as_attachment=True, download_name=base + ".pptx",
                     mimetype="application/vnd.openxmlformats-officedocument.presentationml.presentation")


def _kind_folder(kind: str) -> str:
    return {"audio": "audio", "video": "video", "image": "images"}.get(kind, kind)


@APP.post("/api/upload")
def api_upload():
    kind = request.args.get("kind") or request.form.get("kind") or "image"
    folder = _kind_folder(kind)
    if folder not in ("audio", "video", "images", "fonts"):
        abort(400)
    lib = store.load_library()
    section = {"audio": "audio", "video": "video", "images": "images"}.get(folder, folder)
    added = []
    converted_count = 0
    pending_convert = []
    warnings = []
    files = request.files.getlist("file") or request.files.getlist("files")
    for f in files:
        if not f or not f.filename:
            continue
        item = store.save_upload(folder, f.filename, f.stream)
        if folder == "video":
            # 업로드는 저장하고 바로 응답한다. HEVC(H.265) 등 브라우저가 화면을 못 그리는
            # 코덱이면 H.264 변환을 **백그라운드 스레드**에서 시작하고 진행률을 표시한다.
            src = store.media_dir("video") / item["file"]
            info = video_tools.probe(src)
            item["codec"] = info.get("video") or ""
            if info.get("needs_convert"):
                conv = video_tools.cached_converted(src)
                if conv is None and video_tools.find_ffmpeg():
                    item.update({
                        "orig_file": item["file"], "needs_convert": True, "converted": False,
                        "converting": True, "convert_pct": 0,
                    })
                    pending_convert.append((item, src, info))
                elif conv is not None and conv.exists():
                    item["orig_file"] = item["file"]
                    item["file"] = conv.name
                    item["codec"] = "avc1"
                    item["converted"] = True
                    item["needs_convert"] = False
                    item["converting"] = False
                    item["convert_pct"] = 100
                    converted_count += 1
                else:
                    item["needs_convert"] = True
                    item["converting"] = False
                    item.setdefault("warning", f"{info.get('label') or '지원하지 않는'} 영상이라 이 PC에서 화면이 나오지 않습니다. FFmpeg(변환 도구)가 없어 자동 변환하지 못했습니다.")
                if item.get("warning"):
                    warnings.append(item["warning"])
            else:
                item["converting"] = False
        item["url"] = store.media_url(folder, item["file"])
        added.append(item)
    if added:
        lib.setdefault(section, []).extend(added)
        store.save_library(lib)
    # 라이브러리에 등록된 뒤에 변환 스레드를 띄운다(진행률이 항목과 상태에 기록되도록)
    for item, src, info in pending_convert:
        _start_video_convert(src, item.get("name", ""), item["url"], item_id=item.get("id", ""))
    return jsonify({"ok": bool(added), "items": added, "converted": converted_count,
                    "converting": len(pending_convert), "warnings": warnings})


_MEDIA_MIME = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
    ".webm": "video/webm", ".mkv": "video/x-matroska", ".ogv": "video/ogg",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".flac": "audio/flac",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff", ".woff2": "font/woff2",
}


def _media_mimetype(path: Path) -> str | None:
    return _MEDIA_MIME.get(path.suffix.lower())


import mimetypes as _mimetypes  # noqa: E402
for _ext, _mt in _MEDIA_MIME.items():
    try:
        _mimetypes.add_type(_mt, _ext)
    except Exception:
        pass


@APP.get("/media/<kind>/<path:file>")
def media(kind, file):
    folder = _kind_folder(kind)
    p = store.find_media(folder, file)
    if not p:
        abort(404)
    # Windows 레지스트리에 .mp4/.webm 연결이 없어도 항상 올바른 MIME으로 보낸다
    return send_file(p, conditional=True, max_age=0, mimetype=_media_mimetype(p))


@APP.get("/pptx/media/<deck_id>/<path:file>")
def pptx_media(deck_id, file):
    base = (store.deck_path(deck_id) / "media").resolve()
    p = (base / file).resolve()
    if base not in p.parents or not p.exists():
        abort(404)
    return send_file(p, conditional=True, max_age=0, mimetype=_media_mimetype(p))


@APP.get("/pptx/image/<deck_id>/<path:file>")
def pptx_image(deck_id, file):
    base = (store.deck_path(deck_id) / "images").resolve()
    p = (base / file).resolve()
    if base not in p.parents or not p.exists():
        abort(404)
    return send_file(p, conditional=True, max_age=0)


# --------------------------------------------------------------- PPT

PPT_EXTENSIONS = (".pptx", ".pptm", ".ppt")


def _deck_summary(deck: dict) -> dict:
    """목록·응답에 쓰는 덱 요약 + 비율(4:3/16:9) 정보."""
    a = pptx_model.aspect_info(deck.get("width"), deck.get("height"))
    conv = deck.get("aspect_converted") or {}
    return {
        "id": deck.get("id"), "name": deck.get("name"),
        "slides": len(deck.get("slides") or []),
        "width": a["width"], "height": a["height"],
        "aspect_label": a["label"], "aspect_badge": a["badge"], "aspect_ratio": a["ratio"],
        "is_4x3": a["is_4x3"], "is_16x9": a["is_16x9"], "needs_convert": a["needs_convert"],
        "converted_16x9": bool(conv),
        "convert_mode": conv.get("mode", ""),
        "convert_mode_label": conv.get("mode_label", ""),
        "can_revert": bool(conv),
        "from_width": conv.get("from_width"), "from_height": conv.get("from_height"),
        "warnings": (deck.get("warnings") or [])[:5],
        "warning_count": len(deck.get("warnings") or []),
    }


def _refresh_slide_state(deck: dict) -> None:
    """지금 송출 중인 슬라이드가 이 덱이면 16:9 변환 결과를 /output 에도 바로 반영한다."""
    try:
        st = HUB.state.get("slide") or {}
        if st.get("deck_id") == deck.get("id") and deck.get("slides") and st.get("slide"):
            idx = min(int(st.get("index") or 0), len(deck["slides"]) - 1)
            payload = _slide_payload(deck, idx, st.get("step", 0))
            HUB.mutate(lambda s: s.__setitem__("slide", payload))
    except Exception:
        pass


@APP.get("/api/pptx")
def api_pptx_list():
    return jsonify({"ok": True, "decks": store.list_decks()})


@APP.post("/api/pptx/upload")
def api_pptx_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "파일이 없습니다."}), 400
    if not f.filename.lower().endswith(PPT_EXTENSIONS):
        return jsonify({"ok": False, "error": ".pptx · .pptm · .ppt 파일만 등록할 수 있습니다."}), 400
    want_png = (request.args.get("render") or request.form.get("render") or "").lower() == "png"
    conv_raw = (request.args.get("convert_16x9") or request.form.get("convert_16x9") or "").strip().lower()
    if conv_raw in ("1", "true", "yes", "on", "auto", "pad"):
        conv_mode = "pad"
    elif conv_raw in ("stretch", "fill"):
        conv_mode = conv_raw
    else:
        conv_mode = ""
    deck_id = "deck_" + uuid.uuid4().hex[:10]
    folder = store.deck_path(deck_id)
    folder.mkdir(parents=True, exist_ok=True)
    src = folder / "source" / store.safe_name(f.filename)
    src.parent.mkdir(parents=True, exist_ok=True)
    f.save(src)
    source_rel = "source/" + src.name
    is_legacy_ppt = src.suffix.lower() == ".ppt"
    import_src = src
    conv_rel = ""
    conv_method = ""
    if is_legacy_ppt:
        # 구형 .ppt(97–2003) → PowerPoint COM(1순위) 또는 LibreOffice(2순위)로 .pptx 변환
        out_pptx = src.parent / (src.stem + ".converted.pptx")
        res = powerpoint.convert_ppt_to_pptx(src, out_pptx)
        if not res.get("ok") or not res.get("path") or not Path(res["path"]).exists():
            shutil.rmtree(folder, ignore_errors=True)
            return jsonify({"ok": False, "error": res.get("error") or powerpoint.PPT_CONVERT_HELP}), 400
        import_src = Path(res["path"])
        conv_rel = "source/" + import_src.name
        conv_method = res.get("method") or ""
    if want_png:
        base = None
        try:
            base = pptx_model.import_pptx(import_src, deck_id, folder)
            base["source"] = source_rel
        except Exception:
            base = None
        deck, err = _import_deck_as_png(deck_id, src.name, src, folder, base_deck=base,
                                        source_rel=source_rel)
        if deck is None:
            return jsonify({"ok": False, "error": f"PowerPoint PNG 가져오기 실패: {err}"}), 400
        if conv_rel:
            deck["converted_pptx"] = conv_rel
            deck["orig_format"] = "ppt"
        deck["mode"] = "png"
        converted = False
        if conv_mode:
            try:
                if pptx_model.aspect_info(deck.get("width"), deck.get("height"))["needs_convert"]:
                    deck = pptx_model.convert_deck_16x9(deck, conv_mode, folder, from_original=False)
                    converted = True
            except ValueError:
                converted = False
        store.save_deck(deck)
        return jsonify({"ok": True, "mode": "png", "converted": converted,
                        "from_ppt": is_legacy_ppt, "convert_method": conv_method,
                        "deck": _deck_summary(deck)})
    try:
        deck = pptx_model.import_pptx(import_src, deck_id, folder)
    except Exception as exc:
        shutil.rmtree(folder, ignore_errors=True)
        return jsonify({"ok": False, "error": f"PPT를 읽지 못했습니다: {exc}"}), 400
    deck["name"] = src.name
    deck["source"] = source_rel
    deck["step_mode"] = True
    deck["slide_audio"] = True
    if conv_rel:
        deck["converted_pptx"] = conv_rel
        deck["orig_format"] = "ppt"
    converted = False
    if conv_mode and pptx_model.aspect_info(deck.get("width"), deck.get("height"))["needs_convert"]:
        try:
            deck = pptx_model.convert_deck_16x9(deck, conv_mode, folder)
            converted = True
        except ValueError:
            converted = False
    store.save_deck(deck)
    return jsonify({"ok": True, "converted": converted, "from_ppt": is_legacy_ppt,
                    "convert_method": conv_method, "deck": _deck_summary(deck)})


def _import_deck_as_png(deck_id: str, name: str, src: Path, folder: Path,
                        base_deck: dict | None = None, source_rel: str | None = None):
    """PowerPoint COM으로 슬라이드를 PNG로 내보내 덱을 만든다(png 슬라이드 + 원래 소리·메모 유지)."""
    png_dir = folder / "images"
    png_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = folder / "png_export"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    res = powerpoint.export_png(src, tmp_dir, width=1920)
    if not res.get("ok"):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return None, res.get("error") or "PowerPoint로 그림을 만들지 못했습니다."
    files = sorted(Path(p) for p in res.get("files") or [])
    pngs = []
    for i, p in enumerate(files, 1):
        target = png_dir / f"png{i:03d}.png"
        try:
            shutil.copyfile(p, target)
            pngs.append(target)
        except Exception:
            continue
    shutil.rmtree(tmp_dir, ignore_errors=True)
    if not pngs:
        return None, "PowerPoint가 슬라이드 그림을 만들지 못했습니다."
    w = int((base_deck or {}).get("width") or 12192000)
    h = int((base_deck or {}).get("height") or 6858000)
    if source_rel is None:
        source_rel = (base_deck or {}).get("source") or ""
    deck = pptx_model.import_pptx_png(deck_id, name, source_rel, pngs, base_deck=base_deck,
                                      width=w, height=h)
    if base_deck:
        deck["warnings"] = []
    return deck, ""


@APP.post("/api/pptx/<deck_id>/render-png")
def api_pptx_render_png(deck_id):
    """이미 등록한 PPT를 PowerPoint로 PNG 슬라이드로 다시 가져온다(깨짐 0%)."""
    deck = store.load_deck(deck_id)
    if not deck:
        return jsonify({"ok": False, "error": "PPT를 찾지 못했습니다."}), 404
    src_rel = deck.get("source") or ""
    if not src_rel:
        return jsonify({"ok": False, "error": "원본 pptx 파일이 없어 다시 가져올 수 없습니다. 파일을 새로 등록해 주세요."}), 400
    folder = store.deck_path(deck_id)
    src = folder / src_rel
    if not src.exists():
        return jsonify({"ok": False, "error": "원본 pptx 파일을 찾지 못했습니다. 파일을 새로 등록해 주세요."}), 400
    # 16:9로 변환된 덱을 PNG로 다시 가져오면, PNG는 원본 비율(4:3)로 나오므로
    # 원본 비율의 덱으로 만든 뒤 같은 방식으로 다시 변환해 준다.
    conv = deck.get("aspect_converted") or {}
    base_for_png = deck
    orig = pptx_model.load_original_deck(folder) if conv else None
    if conv and orig:
        base_for_png = dict(deck)
        base_for_png["width"] = orig.get("width") or deck.get("width")
        base_for_png["height"] = orig.get("height") or deck.get("height")
        base_for_png.pop("aspect_converted", None)
    new_deck, err = _import_deck_as_png(deck_id, deck.get("name") or src.name, src, folder,
                                        base_deck=base_for_png, source_rel=src_rel)
    if new_deck is None:
        return jsonify({"ok": False, "error": err}), 400
    new_deck["name"] = deck.get("name") or src.name
    for k in ("step_mode", "slide_audio", "converted_pptx", "orig_format"):
        if deck.get(k) is not None:
            new_deck[k] = deck.get(k)
    if conv:
        try:
            new_deck = pptx_model.convert_deck_16x9(new_deck, conv.get("mode") or "pad",
                                                    folder, from_original=False)
        except ValueError:
            pass
    store.save_deck(new_deck)
    st = HUB.state["slide"]
    if st.get("deck_id") == deck_id and st.get("slide"):
        idx = min(int(st.get("index") or 0), len(new_deck["slides"]) - 1)
        payload = _slide_payload(new_deck, idx, 0)
        HUB.mutate(lambda s: s.__setitem__("slide", payload))
    return jsonify({"ok": True, "deck": _deck_summary(new_deck)})


@APP.post("/api/pptx/<deck_id>/convert16x9")
def api_pptx_convert16x9(deck_id):
    """4:3(또는 16:10 등) PPT를 16:9(12192000×6858000)로 변환한다.

    body: {"mode": "pad"|"stretch"|"fill"}  (기본 pad = 비율 유지 · 배경 채움)
    변환 전 원본은 `original_deck.json`에 보관되며, 다시 변환하거나 되돌릴 수 있다.
    """
    deck = store.load_deck(deck_id)
    if not deck:
        return jsonify({"ok": False, "error": "PPT를 찾지 못했습니다."}), 404
    data = request.get_json(silent=True) or {}
    mode = str(data.get("mode") or request.args.get("mode") or "pad").strip().lower()
    folder = store.deck_path(deck_id)
    try:
        new_deck = pptx_model.convert_deck_16x9(deck, mode, folder)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    store.save_deck(new_deck)
    _refresh_slide_state(new_deck)
    return jsonify({"ok": True, "deck": _deck_summary(new_deck)})


@APP.post("/api/pptx/<deck_id>/revert16x9")
def api_pptx_revert16x9(deck_id):
    """16:9 변환 전 4:3 원본으로 되돌린다."""
    deck = store.load_deck(deck_id)
    if not deck:
        return jsonify({"ok": False, "error": "PPT를 찾지 못했습니다."}), 404
    folder = store.deck_path(deck_id)
    try:
        orig = pptx_model.revert_deck_16x9(deck, folder)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    store.save_deck(orig)
    pptx_model.clear_original_deck(folder)
    _refresh_slide_state(orig)
    return jsonify({"ok": True, "deck": _deck_summary(orig)})


@APP.get("/api/pptx/<deck_id>")
def api_pptx_get(deck_id):
    deck = store.load_deck(deck_id)
    if not deck:
        abort(404)
    return jsonify({"ok": True, "deck": deck, "aspect": _deck_summary(deck)})


@APP.post("/api/pptx/<deck_id>")
def api_pptx_save(deck_id):
    deck = request.get_json(silent=True)
    if not isinstance(deck, dict) or not deck.get("slides"):
        return jsonify({"ok": False, "error": "덱 데이터가 올바르지 않습니다."}), 400
    deck["id"] = deck_id
    store.save_deck(deck)
    st = HUB.state["slide"]
    if st.get("deck_id") == deck_id and st.get("slide"):
        idx = min(int(st.get("index") or 0), len(deck["slides"]) - 1)
        payload = _slide_payload(deck, idx, st.get("step", 0))
        HUB.mutate(lambda s: s.__setitem__("slide", payload))
    return jsonify({"ok": True})


@APP.delete("/api/pptx/<deck_id>")
def api_pptx_delete(deck_id):
    ok = store.delete_deck(deck_id)
    return jsonify({"ok": ok})


@APP.get("/api/pptx/<deck_id>/export")
def api_pptx_export(deck_id):
    deck = store.load_deck(deck_id)
    if not deck:
        abort(404)
    out = store.data_dir() / f"{deck_id}_export.pptx"
    try:
        pptx_model.export_pptx(deck, out)
    except Exception as exc:
        return jsonify({"ok": False, "error": f"내보내기 실패: {exc}"}), 500
    name = re.sub(r"\.(pptx|pptm|ppt)$", "", deck.get("name") or "발표", flags=re.I)
    if deck.get("aspect_converted"):
        name += "_16x9"
    name += "_편집본.pptx"
    return send_file(out, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.presentationml.presentation")


@APP.get("/api/pptx/<deck_id>/source")
def api_pptx_source(deck_id):
    deck = store.load_deck(deck_id)
    if not deck or not deck.get("source"):
        abort(404)
    p = store.deck_path(deck_id) / deck["source"]
    if not p.exists():
        abort(404)
    return send_file(p, as_attachment=True, download_name=deck.get("name") or "presentation.pptx")


@APP.post("/api/score/deck")
def api_score_deck():
    """🎼 악보→PPT — 브라우저가 그린 16:9 슬라이드 그림들을 발표 덱으로 묶는다."""
    name = (request.form.get("name") or "악보").strip() or "악보"
    bg = (request.form.get("bg") or "#0B0F14").strip()
    files = request.files.getlist("files") or request.files.getlist("file")
    files = [f for f in files if f and f.filename]
    if not files:
        return jsonify({"ok": False, "error": "슬라이드 그림이 없습니다."}), 400
    if len(files) > 120:
        return jsonify({"ok": False, "error": "한 번에 120장까지만 만들 수 있습니다."}), 400
    deck_id = "deck_" + uuid.uuid4().hex[:10]
    folder = score_pptx.deck_folder_images(deck_id)
    paths = []
    for i, f in enumerate(files, 1):
        ext = ".jpg"
        low = (f.filename or "").lower()
        if low.endswith(".png"):
            ext = ".png"
        p = folder / f"score{i:03d}{ext}"
        f.save(p)
        paths.append(p)
    deck = score_pptx.deck_from_images(name, deck_id, paths, bg=bg)
    store.save_deck(deck)
    return jsonify({"ok": True, "deck": {"id": deck["id"], "name": deck["name"],
                                        "slides": len(deck["slides"])}})


@APP.get("/api/powerpoint/status")
def api_ppt_status():
    return jsonify(powerpoint.status())


@APP.post("/api/pptx/new")
def api_pptx_new():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "새 발표").strip() or "새 발표"
    count = max(1, min(30, int(data.get("slides") or 1)))
    deck = pptx_model.new_deck(name, count)
    store.save_deck(deck)
    return jsonify({"ok": True, "deck": deck})


# --------------------------------------------------------------- 유튜브 프록시

@APP.get("/yt/stream/<tok>")
def yt_stream(tok):
    info = STREAM_TOKENS.get(tok)
    if not info:
        abort(404)
    headers = _stream_request_headers(info, {"Range": request.headers.get("Range")})
    try:
        r = requests.get(info["url"], headers=headers, stream=True, timeout=40)
    except Exception as exc:
        abort(502, description=str(exc))
    resp = Response(stream_with_context(r.iter_content(chunk_size=128 * 1024)),
                    status=r.status_code)
    for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
        if h in r.headers:
            resp.headers[h] = r.headers[h]
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _rewrite_playlist(text: str, base: str, tok: str) -> str:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            out.append("")
            continue
        if s.startswith("#"):
            def repl(m):
                target = urljoin(base, m.group(2))
                return f'{m.group(1)}/yt/hls/{tok}/seg?u={_b64(target)}"'
            out.append(re.sub(r'(URI=")([^"]+)"', repl, line))
        else:
            target = urljoin(base, s)
            out.append(f"/yt/hls/{tok}/seg?u={_b64(target)}")
    return "\n".join(out)


@APP.get("/yt/hls/<tok>/<path:rest>")
def yt_hls(tok, rest):
    info = STREAM_TOKENS.get(tok)
    if not info:
        abort(404)
    if rest in ("playlist.m3u8", "index.m3u8", "playlist"):
        base = info["url"]
        try:
            r = requests.get(base, headers=_stream_request_headers(info), timeout=25)
        except Exception as exc:
            abort(502, description=str(exc))
        if r.status_code >= 400:
            abort(r.status_code)
        body = _rewrite_playlist(r.text, r.url or base, tok)
        return Response(body, mimetype="application/vnd.apple.mpegurl",
                        headers={"Cache-Control": "no-store"})
    if rest == "seg":
        target = _unb64(request.args.get("u", ""))
        if not target:
            abort(400)
        headers = _stream_request_headers(info, {"Range": request.headers.get("Range")})
        try:
            r = requests.get(target, headers=headers, stream=True, timeout=40)
        except Exception as exc:
            abort(502, description=str(exc))
        resp = Response(stream_with_context(r.iter_content(chunk_size=128 * 1024)),
                        status=r.status_code)
        for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
            if h in r.headers:
                resp.headers[h] = r.headers[h]
        resp.headers["Cache-Control"] = "no-store"
        return resp
    abort(404)


@APP.get("/health")
def health():
    return jsonify({"ok": True, "rev": HUB.state["rev"]})


# --------------------------------------------------------------- 실행

def _free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    return preferred


def _edge_candidates():
    if os.name != "nt":
        return []
    bases = [os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("PROGRAMFILES", ""),
             os.environ.get("LOCALAPPDATA", "")]
    out = []
    for b in bases:
        if not b:
            continue
        out.append(os.path.join(b, "Microsoft", "Edge", "Application", "msedge.exe"))
        out.append(os.path.join(b, "Google", "Chrome", "Application", "chrome.exe"))
    return out


def open_app_window(url: str):
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    for cand in _edge_candidates():
        if cand and os.path.exists(cand):
            try:
                subprocess.Popen([cand, f"--app={url}", "--start-maximized",
                                  "--window-size=1500,950",
                                  "--autoplay-policy=no-user-gesture-required"],
                                 creationflags=no_window)
                return True
            except Exception:
                continue
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def print_banner(url: str, remote_url: str, port: int):
    line = "=" * 62
    print(line)
    print("  🎬  덕신예배송출기 v" + store.VERSION + "  (예배 자막·PPT·영상 송출)")
    print(line)
    print(f"  · 컨트롤러 : {url}")
    print(f"  · 송출창   : 컨트롤러 상단 [📺 송출창 열기] 버튼")
    print(f"  · 핸드폰 리모컨 : {remote_url}")
    print(f"  · 데이터 폴더 : {store.data_dir()}")
    print(line)
    print("  컨트롤러 창을 닫으면 송출창과 프로그램이 함께 종료됩니다.")
    print("  휴대폰이 접속되지 않으면 Windows 방화벽 허용(개인 네트워크)을 확인하세요.")
    print(line, flush=True)


def _existing_instance(base_port: int):
    for port in range(base_port, base_port + 5):
        try:
            r = requests.get(f"http://127.0.0.1:{port}/api/info", timeout=0.4)
            if r.ok and r.json().get("app") == "deoksin-presenter":
                return r.json()
        except Exception:
            continue
    return None


def main():
    global PORT, HUB, SERVER, AUTO_EXIT
    _ensure_stdio(_STDIO_LOG)
    try:  # Windows 콘솔에서 한글·이모지가 깨지지 않게
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="덕신예배송출기")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PRESENTER_PORT", 8765)))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()

    existing = _existing_instance(args.port)
    if existing and not args.no_browser:
        url = existing.get("local_url") or f"http://127.0.0.1:{existing['port']}/"
        print(f"이미 실행 중입니다. 기존 창을 엽니다: {url}")
        open_app_window(url)
        return
    PORT = _free_port(args.port)
    HUB = Hub(initial_state(PORT))
    url = f"http://127.0.0.1:{PORT}/"
    remote_url = _remote_url()
    print_banner(url, remote_url, PORT)
    from werkzeug.serving import make_server
    SERVER = make_server(args.host, PORT, APP, threaded=True)
    AUTO_EXIT = True  # 컨트롤러 창을 닫으면 송출창도 닫고 프로세스 종료
    if not args.no_browser:
        threading.Timer(1.2, lambda: open_app_window(url)).start()
    try:
        SERVER.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            SERVER.server_close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
