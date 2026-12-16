"""유튜브 송출 멈춤 수정 — 실제 브라우저(Playwright) 검증.

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_youtube_browser.py -q`
(브라우저 라이브러리가 없는 환경이면 자동으로 건너뛴다.)
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENTER_DATA", tempfile.mkdtemp(prefix="presenter-browser-test-"))

import pytest  # noqa: E402
import requests  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import youtube  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")

VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VIDEO_ID = "dQw4w9WgXcQ"


@pytest.fixture(scope="module")
def server():
    presenter_app.APP.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, presenter_app.APP, threaded=True)
    port = srv.server_port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def uploaded(server):
    with open(ROOT / "samples" / "예배_영상_예시.mp4", "rb") as f:
        rv = requests.post(server + "/api/upload?kind=video",
                           files={"file": ("yt_test.mp4", f)}, timeout=60).json()
    with open(ROOT / "samples" / "bg_photo.png", "rb") as f:
        ri = requests.post(server + "/api/upload?kind=image",
                           files={"file": ("yt_thumb.png", f)}, timeout=60).json()
    return {"video_url": rv["items"][0]["url"], "image_url": ri["items"][0]["url"]}


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    presenter_app.STREAM_TOKENS.clear()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    monkeypatch.setattr(presenter_app.store, "save_library", lambda lib: None)
    yield
    presenter_app.STREAM_TOKENS.clear()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


def _resolved(base, uploaded, **kw):
    res = {
        "ok": True, "kind": "file", "direct": base + uploaded["video_url"],
        "headers": {"User-Agent": "BrowserUA/1.0"},
        "title": "나로부터 시작되리", "channel": "J-US", "duration": 10,
        "is_live": False, "thumbnail": base + uploaded["image_url"], "id": VIDEO_ID,
    }
    res.update(kw)
    return res


def _load(base, url=VIDEO_URL):
    r = requests.post(base + "/api/do", json={"action": "yt.load", "url": url}, timeout=20)
    r.raise_for_status()
    return r.json()


def test_output_stream_plays_and_poster_updates(server, browser, uploaded, monkeypatch):
    base = server
    monkeypatch.setattr(youtube, "resolve", lambda url: _resolved(base, uploaded))
    seen = {}
    monkeypatch.setattr(
        youtube, "check_stream",
        lambda url, headers=None, kind="file", timeout=5.0:
        (seen.update(url=url, headers=headers, kind=kind, timeout=timeout) or (True, "HTTP 206")))

    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    out = ctx.new_page()
    pageerrs = []
    out.on("pageerror", lambda e: pageerrs.append(str(e)))
    out.goto(base + "/output", wait_until="networkidle")
    out.wait_for_timeout(200)

    r = _load(base)
    assert r["yt"]["ok"] is True and r["state"]["yt"]["kind"] == "file"
    assert seen.get("timeout") == 5.0

    # 송출창(비미리보기)에서도 제목·썸네일이 포스터에 반영된다
    out.wait_for_function(
        "() => document.getElementById('ytPosterTitle').textContent === '나로부터 시작되리'",
        timeout=4000)
    thumb_src = out.get_attribute("#ytThumb", "src") or ""
    assert "yt_thumb.png" in thumb_src, thumb_src

    # 재생이 시작되면(playing/canplay) 포스터가 사라진다
    out.wait_for_function(
        "() => { const v = document.getElementById('ytEl');"
        " return !v.paused && v.currentTime > 0.1"
        " && !document.getElementById('ytPoster').classList.contains('on'); }",
        timeout=8000)
    assert pageerrs == [], pageerrs
    ctx.close()


def test_output_video_error_falls_back_to_embed(server, browser, monkeypatch):
    base = server
    res = _resolved(base, {"video_url": "/yt/nonexistent-stream", "image_url": ""},
                    title="오류 테스트 영상", thumbnail="", id="aqz-KE-bpKQ")
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(res))
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (True, "HTTP 206"))

    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    out = ctx.new_page()
    pageerrs = []
    out.on("pageerror", lambda e: pageerrs.append(str(e)))
    out.goto(base + "/output", wait_until="networkidle")
    out.wait_for_timeout(200)

    _load(base, "https://www.youtube.com/watch?v=aqz-KE-bpKQ")
    deadline = time.time() + 8
    st = None
    while time.time() < deadline:
        st = requests.get(base + "/api/state", timeout=5).json()
        if st["yt"]["kind"] == "embed":
            break
        time.sleep(0.1)
    assert st["yt"]["kind"] == "embed", st["yt"]
    assert "youtube-nocookie.com/embed/aqz-KE-bpKQ" in st["yt"]["play_url"]
    assert st["yt"]["title"] == "오류 테스트 영상"

    out.wait_for_function(
        "() => document.getElementById('ytEmbed').classList.contains('on')"
        " && (document.getElementById('ytEmbed').getAttribute('src') || '')"
        "      .includes('youtube-nocookie.com/embed/aqz-KE-bpKQ')",
        timeout=5000)
    assert not out.evaluate("() => document.getElementById('ytPoster').classList.contains('on')")
    assert pageerrs == [], pageerrs
    ctx.close()


def test_output_stall_timeout_falls_back_to_embed(server, browser, monkeypatch):
    base = server
    release = threading.Event()

    class HangingResp:
        status_code = 200
        headers = {"Content-Type": "video/mp4", "Content-Length": "100000"}

        def iter_content(self, chunk_size=1):
            release.wait(30)
            if False:  # noqa: F841  (빈 스트림)
                yield b""

        def close(self):
            pass

    real_get = presenter_app.requests.get

    def fake_get(url, headers=None, stream=False, timeout=None):
        if url.endswith("/hang"):
            return HangingResp()
        return real_get(url, headers=headers, stream=stream, timeout=timeout)

    monkeypatch.setattr(presenter_app.requests, "get", fake_get)
    res = _resolved(base, {"video_url": "/hang", "image_url": ""},
                    title="정체 테스트 영상", thumbnail="", id="aqz-KE-bpKQ")
    monkeypatch.setattr(youtube, "resolve", lambda url: dict(res))
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (True, "HTTP 206"))

    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    out = ctx.new_page()
    out.goto(base + "/output", wait_until="networkidle")
    out.wait_for_timeout(200)
    t0 = time.time()
    _load(base, "https://www.youtube.com/watch?v=aqz-KE-bpKQ")

    deadline = t0 + 18
    st = None
    while time.time() < deadline:
        st = requests.get(base + "/api/state", timeout=5).json()
        if st["yt"]["kind"] == "embed":
            break
        time.sleep(0.2)
    elapsed = time.time() - t0
    release.set()
    assert st["yt"]["kind"] == "embed", (elapsed, st["yt"])
    assert elapsed >= 9.0, f"10초 타임아웃 전에 전환됨: {elapsed:.1f}s"
    assert elapsed <= 16.0, f"타임아웃 폴백이 너무 늦음: {elapsed:.1f}s"
    assert "youtube-nocookie.com/embed/aqz-KE-bpKQ" in st["yt"]["play_url"]
    ctx.close()


def test_controller_embed_button_and_status(server, browser, uploaded, monkeypatch):
    base = server
    monkeypatch.setattr(youtube, "resolve", lambda url: _resolved(base, uploaded))
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (True, "HTTP 206"))

    ctx = browser.new_context(viewport={"width": 1512, "height": 900})
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append("pageerror:" + str(e)))
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.goto(base + "/", wait_until="networkidle")
    page.click('[data-tab="youtube"]')
    page.wait_for_timeout(200)
    assert page.locator("#btnYtEmbed").count() == 1
    assert "기본 재생(임베드)으로 전환" in page.inner_text("#btnYtEmbed")

    _load(base)
    page.wait_for_function(
        "() => document.getElementById('ytStatus').textContent.includes('광고 없이 재생 중')",
        timeout=4000)
    page.click("#btnYtEmbed")
    page.wait_for_function(
        "() => document.getElementById('ytStatus').textContent.includes('임베드')",
        timeout=4000)
    st = requests.get(base + "/api/state", timeout=5).json()
    assert st["yt"]["kind"] == "embed"
    assert "youtube-nocookie.com/embed/" + VIDEO_ID in st["yt"]["play_url"]
    assert st["yt"]["title"] == "나로부터 시작되리"
    filtered = [e for e in errs if "favicon" not in e]
    assert filtered == [], filtered
    ctx.close()
