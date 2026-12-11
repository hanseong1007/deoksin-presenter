"""유튜브 URL을 광고 없는 직접 재생 주소로 바꾼다 (yt-dlp)."""
from __future__ import annotations

import time
import urllib.parse

import yt_dlp

_CLIENT_TRIES = [
    None,  # yt-dlp 기본값
    {"youtube": {"player_client": ["android_vr", "tv"]}},
    {"youtube": {"player_client": ["tv_embedded", "web_embedded"]}},
    {"youtube": {"player_client": ["ios", "mweb"]}},
]


def is_youtube(url: str) -> bool:
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return False
    return any(h in host for h in ("youtube.com", "youtu.be", "youtube-nocookie.com"))


def _base_opts(client_arg) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "nocheckcertificate": True,
        "socket_timeout": 20,
        "retries": 2,
        "extractor_retries": 2,
        "cachedir": False,
    }
    if client_arg:
        opts["extractor_args"] = client_arg
    return opts


def _is_hls(fmt) -> bool:
    proto = (fmt.get("protocol") or "")
    return "m3u8" in proto or "m3u8" in (fmt.get("url") or "")[:200]


def _pick_stream(info: dict) -> dict:
    formats = info.get("formats") or []
    live = info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming")
    if live:
        for fmt in reversed(formats):
            if _is_hls(fmt) and fmt.get("url"):
                return {"kind": "hls", "url": fmt["url"]}
        murl = info.get("manifest_url")
        if murl:
            return {"kind": "hls", "url": murl}
    # 일반 동영상: 소리까지 들어 있는 mp4 단일 파일 우선
    best = None
    for fmt in formats:
        if not fmt.get("url"):
            continue
        if fmt.get("vcodec") == "none" or fmt.get("acodec") == "none":
            continue
        if (fmt.get("ext") or "") == "mp4" and "http" in (fmt.get("protocol") or "http"):
            if best is None or (fmt.get("height") or 0) > (best.get("height") or 0):
                best = fmt
    if best is None:
        for fmt in formats:
            if fmt.get("url") and fmt.get("vcodec") != "none" and fmt.get("acodec") != "none":
                if best is None or (fmt.get("height") or 0) > (best.get("height") or 0):
                    best = fmt
    if best is None and info.get("url"):
        return {"kind": "hls" if _is_hls(info) else "file", "url": info["url"]}
    if best is None:
        raise RuntimeError("재생할 수 있는 스트림을 찾지 못했습니다.")
    return {"kind": "hls" if _is_hls(best) else "file", "url": best["url"]}


def resolve(url: str) -> dict:
    """성공: {ok, kind, url, title, duration, is_live, thumbnail, direct}"""
    url = (url or "").strip()
    if not url:
        return {"ok": False, "error": "주소가 비어 있습니다."}
    if not is_youtube(url):
        return {"ok": False, "error": "유튜브 주소가 아닙니다."}
    last_error = None
    for client_arg in _CLIENT_TRIES:
        opts = _base_opts(client_arg)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            last_error = str(exc)
            continue
        if not info:
            last_error = "영상 정보를 가져오지 못했습니다."
            continue
        try:
            stream = _pick_stream(info)
        except Exception as exc:
            last_error = str(exc)
            continue
        return {
            "ok": True,
            "kind": stream["kind"],
            "direct": stream["url"],
            "title": info.get("title") or "",
            "channel": info.get("uploader") or "",
            "duration": info.get("duration") or 0,
            "is_live": bool(info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming")),
            "thumbnail": info.get("thumbnail") or "",
            "id": info.get("id") or "",
            "resolved_at": time.time(),
        }
    msg = (last_error or "알 수 없는 오류").strip()
    msg = msg.split("\n")[0][:300]
    return {"ok": False, "error": msg}
