"""동영상 코덱 확인 · 브라우저 호환(H.264) 자동 변환.

예배 송출창은 Edge/Chrome(Chromium)으로 동영상을 재생합니다.
스마트폰·카톡에서 받은 .mp4/.mov가 H.265(HEVC)이면 Chromium이 화면(영상 트랙)을
디코딩하지 못해 **소리만 나오고 화면은 까맣게** 나옵니다(재생 시간은 흐름).
이 모듈은 컨테이너 안의 코덱을 직접 읽어(외부 도구 없이) 판별하고,
브라우저가 못 읽는 코덱이면 FFmpeg로 H.264/AAC(+faststart) MP4로 바꿉니다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

# Chromium(Edge/Chrome)이 별도 확장 없이 재생하는 코덱
MP4_OK = {"avc1", "avc3"}                    # H.264 / AVC
WEBM_OK = {"vp8", "vp9", "av1"}              # WebM 컨테이너

_CODEC_CACHE: dict[tuple[str, float, int], dict] = {}
_CACHE_LOCK = threading.Lock()

_CODEC_LABEL = {
    "hvc1": "H.265 (HEVC)", "hev1": "H.265 (HEVC)", "hevc": "H.265 (HEVC)",
    "av01": "AV1", "vp09": "VP9", "vp08": "VP8", "mp4v": "MPEG-4 Part 2",
    "avc1": "H.264 (AVC)", "avc3": "H.264 (AVC)",
}


def codec_label(codec: str) -> str:
    c = (codec or "").strip().lower()
    return _CODEC_LABEL.get(c, codec or "알 수 없는 코덱")


# ------------------------------------------------------------------ 박스 읽기

def _iter_boxes(buf: bytes, start: int, end: int):
    """ISO BMFF(MP4/MOV) 박스 목록을 돌려준다: (type, payload_start, box_end)."""
    i = start
    while i + 8 <= end:
        size = int.from_bytes(buf[i:i + 4], "big")
        typ = buf[i + 4:i + 8]
        hdr = 8
        if size == 1:
            if i + 16 > end:
                break
            size = int.from_bytes(buf[i + 8:i + 16], "big")
            hdr = 16
        elif size == 0:
            size = end - i
        if size < hdr or i + size > end:
            break
        yield typ, i + hdr, i + size
        i += size


def _child(buf: bytes, start: int, end: int, name: bytes):
    for typ, p, e in _iter_boxes(buf, start, end):
        if typ == name:
            return p, e
    return None


def _parse_moov(moov: bytes):
    """moov 박스에서 (video_codec, audio_codec, duration_sec)을 뽑는다."""
    video, audio, duration = "", "", 0.0
    mvhd = _child(moov, 0, len(moov), b"mvhd")
    if mvhd:
        p, e = mvhd
        try:
            if moov[p] == 1 and p + 32 <= e:
                timescale = int.from_bytes(moov[p + 20:p + 24], "big")
                dur = int.from_bytes(moov[p + 24:p + 32], "big")
            elif p + 20 <= e:
                timescale = int.from_bytes(moov[p + 12:p + 16], "big")
                dur = int.from_bytes(moov[p + 16:p + 20], "big")
            else:
                timescale = dur = 0
            if timescale:
                duration = dur / timescale
        except Exception:
            duration = 0.0
    for typ, p, e in _iter_boxes(moov, 0, len(moov)):
        if typ != b"trak":
            continue
        mdia = _child(moov, p, e, b"mdia")
        if not mdia:
            continue
        mp, me = mdia
        handler = b""
        hdlr = _child(moov, mp, me, b"hdlr")
        if hdlr:
            hp, he = hdlr
            if hp + 12 <= he:
                handler = moov[hp + 8:hp + 12]
        stsd = None
        minf = _child(moov, mp, me, b"minf")
        if minf:
            stbl = _child(moov, minf[0], minf[1], b"stbl")
            if stbl:
                stsd = _child(moov, stbl[0], stbl[1], b"stsd")
        codec = ""
        if stsd:
            sp, se = stsd
            if sp + 16 <= se:
                codec = moov[sp + 12:sp + 16].decode("latin-1", "replace").strip("\x00 ").lower()
        if handler == b"vide" and codec and not video:
            video = codec
        elif handler == b"soun" and codec and not audio:
            audio = codec
    return video, audio, duration


def _mp4_probe(path: Path):
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        total = f.tell()
        f.seek(0)
        pos = 0
        moov = None
        while pos + 8 <= total:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                break
            size = int.from_bytes(head[0:4], "big")
            typ = head[4:8]
            hdr = 8
            if size == 1 and len(head) >= 16:
                size = int.from_bytes(head[8:16], "big")
                hdr = 16
            elif size == 0:
                size = total - pos
            if size < hdr:
                break
            if typ == b"moov":
                if size > 64 * 1024 * 1024:
                    break
                f.seek(pos + hdr)
                moov = f.read(size - hdr)
                break
            pos += size
    if moov is None:
        return "", "", 0.0
    return _parse_moov(moov)


def _webm_probe(path: Path):
    codecs = set()
    try:
        with open(path, "rb") as f:
            data = f.read(512 * 1024)
    except Exception:
        return "", "", 0.0
    for tag in (b"V_VP8", b"V_VP9", b"V_AV1", b"V_MPEG4/ISO/AVC", b"V_MPEGH/ISO/HEVC",
                b"V_MPEG4/ISO/ASP", b"V_MPEG2"):
        if tag in data:
            codecs.add(tag[2:].decode("latin-1").lower())
    video = ""
    for c in ("vp9", "vp8", "av1", "mpegh/iso/hevc", "mpeg4/iso/avc"):
        if c in codecs:
            video = c
            break
    return video, "", 0.0


def probe(path_or_url) -> dict:
    """파일의 컨테이너·영상 코덱·변환 필요 여부를 돌려준다.

    반환: {container, video, audio, duration, needs_convert, known, label}
    """
    p = Path(path_or_url) if not isinstance(path_or_url, Path) else path_or_url
    try:
        st = p.stat()
    except Exception:
        return {"container": "", "video": "", "audio": "", "duration": 0.0,
                "needs_convert": False, "known": False, "label": ""}
    key = (str(p), st.st_mtime, st.st_size)
    with _CACHE_LOCK:
        hit = _CODEC_CACHE.get(key)
    if hit is not None:
        return hit

    ext = p.suffix.lower()
    container, video, audio, duration = "", "", "", 0.0
    head = b""
    try:
        with open(p, "rb") as f:
            head = f.read(12)
    except Exception:
        pass
    if head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip") or ext in (".mp4", ".m4v", ".mov", ".3gp", ".3g2"):
        container = "mp4"
        video, audio, duration = _mp4_probe(p)
    elif head[:4] == b"\x1aE\xdf\xa3" or ext in (".webm", ".mkv"):
        container = "webm"
        video, audio, duration = _webm_probe(p)

    known = bool(video)
    needs = False
    if container == "webm":
        needs = bool(video) and video not in WEBM_OK
    elif container == "mp4":
        needs = bool(video) and video not in MP4_OK
    info = {
        "container": container, "video": video, "audio": audio,
        "duration": float(duration or 0.0), "known": known,
        "needs_convert": needs, "label": codec_label(video) if video else "",
    }
    with _CACHE_LOCK:
        _CODEC_CACHE[key] = info
    return info


# ------------------------------------------------------------------ FFmpeg

_FFMPEG_CACHE: dict = {"checked": False, "path": ""}
_FFMPEG_LOCK = threading.Lock()


def find_ffmpeg() -> str:
    """번들(imageio-ffmpeg) → 시스템 ffmpeg 순서로 실행 파일을 찾는다."""
    if _FFMPEG_CACHE["checked"]:
        return _FFMPEG_CACHE["path"]
    with _FFMPEG_LOCK:
        if _FFMPEG_CACHE["checked"]:
            return _FFMPEG_CACHE["path"]
        cand = os.environ.get("PRESENTER_FFMPEG", "")
        found = cand if cand and Path(cand).exists() else ""
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        if not found:
            try:
                import imageio_ffmpeg  # PyInstaller에 함께 묶은 FFmpeg
                exe = imageio_ffmpeg.get_ffmpeg_exe()
                if exe and Path(exe).exists():
                    found = exe
            except Exception:
                found = ""
        if not found:
            for name in ("ffmpeg", "ffmpeg.exe"):
                w = shutil.which(name)
                if w:
                    found = w
                    break
        if not found:
            # 실행 파일 옆에 ffmpeg.exe를 따로 두었을 때도 사용
            try:
                exe_dir = Path(sys.executable).resolve().parent
                if exe_dir != base:
                    for c in list(exe_dir.glob("ffmpeg*.exe")) + [exe_dir / "ffmpeg.exe"]:
                        if c.is_file():
                            found = str(c)
                            break
            except Exception:
                pass
        if not found:
            base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
            for pattern in ("ffmpeg*.exe", "imageio_ffmpeg/binaries/ffmpeg*",
                            "imageio_ffmpeg/binaries/ffmpeg*.exe"):
                for c in base.glob(pattern):
                    if c.is_file():
                        found = str(c)
                        break
                if found:
                    break
        _FFMPEG_CACHE["path"] = found
        _FFMPEG_CACHE["checked"] = True
        return found


def _no_window_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def converted_path(src: Path) -> Path:
    """원본 옆에 만드는 H.264 변환본 경로 (예: 20261220_1_h264.mp4)."""
    return src.with_name(src.stem + "_h264.mp4")


def cached_converted(src: Path) -> Path | None:
    dst = converted_path(src)
    try:
        if dst.exists() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src.stat().st_mtime - 1:
            return dst
    except Exception:
        return None
    return None


def convert_to_h264(src: Path, dst: Path | None = None, duration: float = 0.0,
                    on_progress=None, timeout: float = 3600.0) -> tuple[bool, str]:
    """src를 H.264/AAC(+faststart) MP4로 변환한다. 성공하면 (True, "") 반환."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "FFmpeg(영상 변환 도구)를 찾지 못했습니다."
    src = Path(src)
    dst = Path(dst) if dst else converted_path(src)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    try:
        if tmp.exists():
            tmp.unlink()
    except Exception:
        pass
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostats",
        "-progress", "pipe:1",
        "-i", str(src),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:a", "aac", "-b:a", "160k", "-ac", "2",
        "-movflags", "+faststart", "-f", "mp4",
        str(tmp),
    ]
    last_report = [0.0]
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", **_no_window_kwargs())
    except Exception as exc:
        return False, f"FFmpeg 실행 실패: {exc}"
    err_lines: list[str] = []

    def read_err():
        try:
            for ln in proc.stderr:
                ln = (ln or "").strip()
                if ln:
                    err_lines.append(ln)
                    if len(err_lines) > 40:
                        del err_lines[:20]
        except Exception:
            pass

    t_err = threading.Thread(target=read_err, daemon=True)
    t_err.start()
    timer = threading.Timer(timeout, lambda: _kill_proc(proc))
    timer.daemon = True
    timer.start()
    try:
        for ln in proc.stdout:
            s = (ln or "").strip()
            if s.startswith("out_time_us=") or s.startswith("out_time_ms="):
                try:
                    us = int(s.split("=", 1)[1])
                except Exception:
                    continue
                sec = us / 1_000_000.0
                now = __import__("time").time()
                if on_progress and duration and now - last_report[0] >= 0.8:
                    last_report[0] = now
                    pct = max(0.0, min(1.0, sec / duration))
                    try:
                        on_progress(pct)
                    except Exception:
                        pass
        rc = proc.wait()
    except Exception as exc:
        _kill_proc(proc)
        timer.cancel()
        return False, f"FFmpeg 실행 오류: {exc}"
    timer.cancel()
    if rc != 0:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        detail = (err_lines[-1] if err_lines else "").replace(str(src), "")
        return False, (detail or f"FFmpeg 종료 코드 {rc}")[:200]
    try:
        if not tmp.exists() or tmp.stat().st_size <= 0:
            return False, "변환 결과 파일이 비어 있습니다."
        tmp.replace(dst)
    except Exception as exc:
        return False, f"변환 파일 저장 실패: {exc}"
    info = probe(dst)
    if info.get("container") == "mp4" and info.get("video") not in MP4_OK:
        return False, "변환 후에도 H.264 영상이 아닙니다."
    _CODEC_CACHE.clear()
    return True, ""


def _kill_proc(proc):
    try:
        proc.kill()
    except Exception:
        pass


def _reset_caches_for_tests():
    with _CACHE_LOCK:
        _CODEC_CACHE.clear()
    with _FFMPEG_LOCK:
        _FFMPEG_CACHE["checked"] = False
        _FFMPEG_CACHE["path"] = ""
