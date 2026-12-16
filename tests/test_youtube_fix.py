"""유튜브 송출 멈춤 수정(v1.3.1) 단위·통합 검증 (pytest).

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_youtube_fix.py -q`
실제 유튜브에는 접속하지 않고 yt-dlp/네트워크 응답을 가짜로 바꿔 검증한다.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENTER_DATA", tempfile.mkdtemp(prefix="presenter-test-"))

import pytest  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import youtube  # noqa: E402

VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VIDEO_ID = "dQw4w9WgXcQ"

RESOLVED = {
    "ok": True,
    "kind": "file",
    "direct": "https://googlevideo.example/videoplayback?itag=18",
    "headers": {
        "User-Agent": "ClientUA/1.0",
        "Referer": "https://www.youtube.com/",
        "Accept-Encoding": "gzip",
    },
    "title": "나로부터 시작되리",
    "channel": "J-US",
    "duration": 240,
    "is_live": False,
    "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hq.jpg",
    "id": VIDEO_ID,
}


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    presenter_app.STREAM_TOKENS.clear()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    # 테스트가 저장소의 data/library.json 을 바꾸지 않게 한다
    monkeypatch.setattr(presenter_app.store, "save_library", lambda lib: None)
    yield presenter_app.HUB
    presenter_app.STREAM_TOKENS.clear()


@pytest.fixture
def client():
    presenter_app.APP.config["TESTING"] = True
    return presenter_app.APP.test_client()


class _FakeResp:
    def __init__(self, status, text="", url="", headers=None):
        self.status_code = status
        self.text = text
        self.url = url
        self.headers = headers or {}
        self.closed = False

    def close(self):
        self.closed = True

    def iter_content(self, chunk_size=1):
        yield b"ab"


# --------------------------------------------------------------- youtube.py

def test_pick_stream_merges_format_http_headers():
    info = {
        "http_headers": {"User-Agent": "InfoUA", "Accept-Language": "ko-KR"},
        "formats": [
            {"url": "https://x/low.mp4", "ext": "mp4", "protocol": "https",
             "vcodec": "avc1", "acodec": "mp4a", "height": 360,
             "http_headers": {"User-Agent": "FmtUA/1"}},
            {"url": "https://x/high.mp4", "ext": "mp4", "protocol": "https",
             "vcodec": "avc1", "acodec": "mp4a", "height": 1080,
             "http_headers": {"User-Agent": "FmtUA/2",
                              "Referer": "https://www.youtube.com/"}},
        ],
    }
    s = youtube._pick_stream(info)
    assert s["kind"] == "file" and s["url"] == "https://x/high.mp4"
    assert s["headers"]["User-Agent"] == "FmtUA/2"          # 포맷 헤더 우선
    assert s["headers"]["Referer"] == "https://www.youtube.com/"
    assert s["headers"]["Accept-Language"] == "ko-KR"       # info 헤더도 유지


def test_pick_stream_live_hls_headers():
    info = {
        "is_live": True,
        "http_headers": {"User-Agent": "LiveUA"},
        "formats": [
            {"url": "https://x/live.m3u8", "protocol": "m3u8_native",
             "http_headers": {"User-Agent": "HlsUA"}},
        ],
    }
    s = youtube._pick_stream(info)
    assert s["kind"] == "hls" and s["headers"]["User-Agent"] == "HlsUA"


def test_resolve_returns_headers(monkeypatch):
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen["opts"] = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {
                "id": VIDEO_ID,
                "title": "테스트 영상",
                "uploader": "테스트",
                "duration": 10,
                "is_live": False,
                "thumbnail": "https://i.ytimg.com/vi/x/hq.jpg",
                "http_headers": {"Accept-Language": "ko-KR"},
                "formats": [
                    {"url": "https://googlevideo.example/a", "ext": "mp4",
                     "protocol": "https", "vcodec": "avc1", "acodec": "mp4a",
                     "height": 720,
                     "http_headers": {"User-Agent": "FmtUA/9",
                                      "Cookie": "LOGIN_INFO=abc"}},
                ],
            }

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", FakeYDL)
    r = youtube.resolve(VIDEO_URL)
    assert r["ok"] and r["kind"] == "file"
    assert r["direct"] == "https://googlevideo.example/a"
    assert r["id"] == VIDEO_ID
    assert r["headers"]["User-Agent"] == "FmtUA/9"
    assert r["headers"]["Cookie"] == "LOGIN_INFO=abc"
    assert r["headers"]["Accept-Language"] == "ko-KR"


def test_check_stream_uses_range_and_5s_timeout():
    calls = {}

    def fake_get(url, headers=None, **kw):
        calls.update(url=url, headers=headers, kw=kw)
        return _FakeResp(206)

    ok, why = youtube.check_stream(
        "https://googlevideo.example/v", {"User-Agent": "UA/9", "Range": "bytes=0-99"},
        kind="file", timeout=5.0, http_get=fake_get)
    assert ok and "206" in why
    assert calls["url"] == "https://googlevideo.example/v"
    assert calls["headers"]["User-Agent"] == "UA/9"
    assert calls["headers"]["Range"] == "bytes=0-1"       # 짧은 범위 점검
    assert calls["kw"]["timeout"] == 5.0
    assert calls["kw"]["stream"] is True


def test_check_stream_403_and_connection_error():
    ok, why = youtube.check_stream("https://x", {}, kind="file",
                                   http_get=lambda *a, **k: _FakeResp(403))
    assert not ok and "403" in why
    ok, why = youtube.check_stream("https://x", {}, kind="file",
                                   http_get=lambda *a, **k: _FakeResp(410))
    assert not ok and "410" in why

    def boom(*a, **k):
        raise ConnectionError("timed out")

    ok, why = youtube.check_stream("https://x", {}, kind="file", http_get=boom)
    assert not ok and "연결 실패" in why


def test_check_stream_hls_checks_playlist_without_range():
    calls = {}

    def fake_get(url, headers=None, **kw):
        calls.update(headers=headers, kw=kw)
        return _FakeResp(200)

    ok, _ = youtube.check_stream("https://x/live.m3u8", {"User-Agent": "UA"},
                                 kind="hls", timeout=5.0, http_get=fake_get)
    assert ok and "Range" not in calls["headers"]


def test_yt_video_id_variants():
    for u in (VIDEO_URL, "https://youtu.be/dQw4w9WgXcQ?si=abc",
              "https://www.youtube.com/shorts/dQw4w9WgXcQ",
              "https://www.youtube.com/live/dQw4w9WgXcQ?feature=share"):
        assert presenter_app._yt_video_id(u) == VIDEO_ID
    assert presenter_app._yt_video_id("https://example.com/none") == ""


# --------------------------------------------------------------- yt.load

def test_yt_load_auto_falls_back_to_embed_on_403(client, monkeypatch):
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(RESOLVED))
    calls = []
    monkeypatch.setattr(youtube, "check_stream",
                        lambda url, headers=None, kind="file", timeout=5.0:
                        (calls.append((url, headers, kind, timeout)) or (False, "HTTP 403")))
    r = client.post("/api/do", json={"action": "yt.load", "url": VIDEO_URL})
    j = r.get_json()
    assert r.status_code == 200 and j["ok"]
    yt = j["state"]["yt"]
    assert j["yt"]["embed"] is True
    assert yt["kind"] == "embed"
    assert "youtube-nocookie.com/embed/" + VIDEO_ID in yt["play_url"]
    assert yt["title"] == "나로부터 시작되리" and yt["thumb"].endswith("hq.jpg")
    assert yt["url"] == VIDEO_URL and yt["playing"] is True
    assert j["state"]["screen"] == "youtube"
    assert calls and calls[0][0] == RESOLVED["direct"] and calls[0][3] == 5.0
    assert presenter_app.STREAM_TOKENS == {}              # 실패한 스트림은 등록하지 않는다


def test_yt_load_auto_falls_back_on_connection_error(client, monkeypatch):
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(RESOLVED))
    monkeypatch.setattr(youtube, "check_stream",
                        lambda *a, **k: (False, "연결 실패: timed out"))
    j = client.post("/api/do", json={"action": "yt.load", "url": VIDEO_URL}).get_json()
    assert j["state"]["yt"]["kind"] == "embed"
    assert "youtube-nocookie.com/embed/" + VIDEO_ID in j["state"]["yt"]["play_url"]


def test_yt_load_direct_stream_stores_headers_and_proxy_uses_them(client, monkeypatch):
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(RESOLVED))
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (True, "HTTP 206"))
    j = client.post("/api/do", json={"action": "yt.load", "url": VIDEO_URL}).get_json()
    yt = j["state"]["yt"]
    assert j["yt"]["ok"] is True and yt["kind"] == "file"
    assert yt["play_url"].startswith("/yt/stream/")
    tok = yt["play_url"].rsplit("/", 1)[1]
    info = presenter_app.STREAM_TOKENS[tok]
    assert info["headers"]["User-Agent"] == "ClientUA/1.0"

    captured = {}

    class FakeUpstream(_FakeResp):
        headers = {"Content-Type": "video/mp4",
                   "Content-Range": "bytes 0-1/100", "Content-Length": "2"}

        def __init__(self):
            super().__init__(206)

    def fake_get(url, headers=None, stream=False, timeout=None):
        captured.update(url=url, headers=headers, stream=stream, timeout=timeout)
        return FakeUpstream()

    monkeypatch.setattr(presenter_app.requests, "get", fake_get)
    resp = client.get(f"/yt/stream/{tok}", headers={"Range": "bytes=0-100"})
    assert resp.status_code == 206 and resp.get_data() == b"ab"
    h = captured["headers"]
    assert captured["url"] == RESOLVED["direct"]
    assert h["User-Agent"] == "ClientUA/1.0"              # yt-dlp가 준 UA 우선
    assert h["Referer"] == "https://www.youtube.com/"
    assert h["Range"] == "bytes=0-100"                      # 클라이언트 Range 전달
    assert "Accept-Encoding" not in h                       # 압축 헤더는 넘기지 않음


def test_yt_load_hls_stores_headers_and_playlist_uses_them(client, monkeypatch):
    res = dict(RESOLVED, kind="hls", direct="https://manifest.example/live/playlist.m3u8",
               is_live=True)
    monkeypatch.setattr(youtube, "resolve", lambda url: res)
    seen = {}

    def fake_check(url, headers=None, kind="file", timeout=5.0):
        seen.update(url=url, headers=headers, kind=kind, timeout=timeout)
        return True, "HTTP 200"

    monkeypatch.setattr(youtube, "check_stream", fake_check)
    url = "https://www.youtube.com/live/" + VIDEO_ID
    j = client.post("/api/do", json={"action": "yt.load", "url": url}).get_json()
    yt = j["state"]["yt"]
    assert yt["kind"] == "hls" and yt["is_live"] is True
    assert yt["play_url"].startswith("/yt/hls/") and yt["play_url"].endswith("/playlist.m3u8")
    assert seen["kind"] == "hls" and seen["headers"]["User-Agent"] == "ClientUA/1.0"
    tok = yt["play_url"].split("/")[3]

    captured = {}

    def fake_get(u, headers=None, stream=False, timeout=None):
        captured.update(url=u, headers=headers)
        return _FakeResp(200, text="#EXTM3U\n#EXT-X-TARGETDURATION:6\nseg1.ts\nseg2.ts\n",
                         url="https://manifest.example/live/playlist.m3u8")

    monkeypatch.setattr(presenter_app.requests, "get", fake_get)
    resp = client.get(f"/yt/hls/{tok}/playlist.m3u8")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert f"/yt/hls/{tok}/seg?u=" in body
    assert captured["headers"]["User-Agent"] == "ClientUA/1.0"
    assert captured["headers"]["Referer"] == "https://www.youtube.com/"


# --------------------------------------------------------------- yt.fallback_embed

def test_yt_fallback_embed_action(client, monkeypatch):
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(RESOLVED))
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (True, "HTTP 206"))
    client.post("/api/do", json={"action": "yt.load", "url": VIDEO_URL})

    r = client.post("/api/do", json={"action": "yt.fallback_embed"}).get_json()
    yt = r["state"]["yt"]
    assert r["yt"]["ok"] and r["yt"]["embed"]
    assert yt["kind"] == "embed"
    assert "youtube-nocookie.com/embed/" + VIDEO_ID in yt["play_url"]
    assert yt["url"] == VIDEO_URL and yt["title"] == "나로부터 시작되리"
    assert yt["thumb"].endswith("hq.jpg")
    assert yt["direct"] == "" and yt["playing"] is True
    assert r["state"]["screen"] == "youtube"

    # 중복 호출해도 임베드 상태를 그대로 유지
    r2 = client.post("/api/do", json={"action": "yt.fallback_embed"}).get_json()
    assert r2["yt"]["ok"] and "이미" in r2["yt"]["message"]
    assert r2["state"]["yt"]["play_url"] == yt["play_url"]


def test_yt_fallback_embed_without_video(client):
    r = client.post("/api/do", json={"action": "yt.fallback_embed"}).get_json()
    assert r["ok"] and r["yt"]["ok"] is False
    assert "없습니다" in r["yt"]["error"]


# --------------------------------------------------------------- 정적 확인 (프런트)

def test_output_js_has_poster_events_and_fallback_guard():
    js = (ROOT / "static/js/output.js").read_text(encoding="utf-8")
    assert "addEventListener('playing'" in js
    assert "addEventListener('canplay'" in js
    assert "addEventListener('error'" in js
    assert "'yt.fallback_embed'" in js
    assert ", 10000)" in js or "10000);" in js
    assert "ytFallbackKey" in js and "ytFallbackBusy" in js   # 중복 호출 가드
    assert "y.title || '유튜브 재생 준비 중'" in js
    assert "thumb.src = y.thumb" in js
    # syncYt 안에서 미리보기 분기보다 앞에서 제목·썸네일을 갱신한다
    sync = js[js.index("function syncYt(y)"):js.index("// ------------------------------------------------------------ 전체 상태")]
    assert sync.index("$('ytPosterTitle').textContent = y.title") < sync.index("if (PREVIEW) {")


def test_controller_has_embed_button_and_status():
    html = (ROOT / "templates/controller.html").read_text(encoding="utf-8")
    js = (ROOT / "static/js/controller.js").read_text(encoding="utf-8")
    assert 'id="btnYtEmbed"' in html and "기본 재생(임베드)으로 전환" in html
    assert "btnYtEmbed" in js and "yt.fallback_embed" in js
    assert "기본 재생(임베드) 모드" in js
