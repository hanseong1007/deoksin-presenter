"""v1.3.3 검증 — 동영상 화면 미표시(H.265/HEVC) · Range 206 · SSE 폴백 · 종료 시 송출창 닫힘.

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_v133.py -q`
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="presenter-v133-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
import requests  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import store  # noqa: E402
from presenter import video as video_tools  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")

H264_SAMPLE = ROOT / "samples" / "예배_영상_예시.mp4"


# ------------------------------------------------------------------ 공용

def _probe_video_attrs(page):
    return page.evaluate(
        """() => {
            const v = document.getElementById('videoEl');
            return {
              vw: v.videoWidth, vh: v.videoHeight, paused: v.paused,
              ct: v.currentTime, dur: v.duration, err: v.error ? v.error.code : 0,
              badge: document.getElementById('connBadge').classList.contains('on'),
              layer: document.getElementById('videoLayer').className,
              notice: document.getElementById('videoNotice').classList.contains('on'),
              noticeText: document.getElementById('videoNotice').innerText,
              src: v.currentSrc,
            };
        }"""
    )


def _upload(base, kind, path, name=None):
    with open(path, "rb") as f:
        r = requests.post(base + f"/api/upload?kind={kind}",
                          files={"file": (name or Path(path).name, f)}, timeout=180)
    return r.json()


def _do(base, action, **kw):
    r = requests.post(base + "/api/do", json={"action": action, **kw}, timeout=120)
    return r.json()


def _state(base):
    return requests.get(base + "/api/state", timeout=5).json()


def _wait(base, pred, timeout=30.0, interval=0.1):
    t0 = time.time()
    st = _state(base)
    while time.time() - t0 < timeout:
        st = _state(base)
        if pred(st):
            return st
        time.sleep(interval)
    return st


@pytest.fixture(scope="module")
def hevc_file(tmp_path_factory):
    """작은 H.265(HEVC) MP4 시험 파일 — 스마트폰/카톡 영상에서 흔한 형식."""
    ff = shutil.which("ffmpeg") or video_tools.find_ffmpeg()
    if not ff:
        pytest.skip("ffmpeg 없음 — HEVC 시험 파일을 만들 수 없습니다")
    out = tmp_path_factory.mktemp("hevc") / "20261220.mp4"
    subprocess.run(
        [ff, "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
         "-t", "4", "-c:v", "libx265", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(out)],
        check=True, timeout=180)
    return out


@pytest.fixture(scope="module")
def server():
    presenter_app.APP.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, presenter_app.APP, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


@pytest.fixture()
def env(server, browser, tmp_path, monkeypatch):
    monkeypatch.setenv("PRESENTER_DATA", str(tmp_path))
    monkeypatch.setattr(store, "_LIB", None)
    video_tools._reset_caches_for_tests()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    presenter_app._cancel_shutdown()
    presenter_app._SHUTTING_DOWN.clear()
    presenter_app.AUTO_EXIT = False
    presenter_app.EXIT_HOOK = None
    ctx = browser.new_context(viewport={"width": 1440, "height": 860})
    errors = []

    def watch(pg, tag):
        pg.on("console", lambda m: errors.append(f"{tag}:{m.text}")
              if m.type == "error" and "favicon" not in m.text else None)
        pg.on("pageerror", lambda e: errors.append(f"{tag}:pageerror:{e}"))

    page = ctx.new_page(); watch(page, "controller")
    page.goto(server + "/", wait_until="networkidle"); page.wait_for_timeout(600)
    out = ctx.new_page(); watch(out, "output")
    out.set_viewport_size({"width": 1280, "height": 720})
    out.goto(server + "/output?window=1", wait_until="networkidle"); out.wait_for_timeout(400)
    yield {"base": server, "page": page, "out": out, "ctx": ctx, "errors": errors}
    ctx.close()
    presenter_app.AUTO_EXIT = False
    presenter_app.EXIT_HOOK = None
    presenter_app._cancel_shutdown()
    presenter_app._SHUTTING_DOWN.clear()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))


# ------------------------------------------------------------------ 단위 검사

def test_version_and_windowed_spec():
    assert store.VERSION == "1.4.0"
    spec = (ROOT / "deoksin-presenter.spec").read_text(encoding="utf-8")
    assert "console=False" in spec           # 콘솔(cmd) 창 없이 실행
    assert "console=True" not in spec
    assert "imageio_ffmpeg" in spec          # 번들 FFmpeg 포함
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "imageio-ffmpeg" in req
    # 보조 프로그램 실행 시 콘솔 창이 깜빡이지 않게 CREATE_NO_WINDOW 사용
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "CREATE_NO_WINDOW" in app_src


def test_windowed_stdio_guard(tmp_path):
    """--windowed 처럼 stdout/stderr가 None이어도 import·print·로깅이 죽지 않는다."""
    env = dict(os.environ, PRESENTER_DATA=str(tmp_path))
    code = ("import sys; sys.stdout = None; sys.stderr = None; sys.path.insert(0, %r);"
            "import app; print('windowed ok');"
            "sys.stderr.write('err ok\\n')"
            % str(ROOT))
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-500:]
    log = tmp_path / "presenter.log"
    assert log.exists() and "windowed ok" in log.read_text(encoding="utf-8", errors="replace")


def test_probe_codecs(hevc_file):
    h264 = video_tools.probe(H264_SAMPLE)
    assert h264["container"] == "mp4" and h264["video"] == "avc1"
    assert h264["needs_convert"] is False
    hevc = video_tools.probe(hevc_file)
    assert hevc["video"] == "hvc1" and hevc["needs_convert"] is True
    assert "H.265" in hevc["label"]


def test_media_range_206_headers(env):
    base = env["base"]
    res = _upload(base, "video", H264_SAMPLE, "range_test.mp4")
    item = res["items"][0]
    url = base + item["url"]
    full = requests.get(url, timeout=10)
    assert full.status_code == 200
    assert full.headers["Content-Type"] == "video/mp4"
    assert full.headers["Accept-Ranges"] == "bytes"
    size = int(full.headers["Content-Length"])
    full.close()
    part = requests.get(url, headers={"Range": "bytes=0-99"}, timeout=10)
    assert part.status_code == 206
    assert part.headers["Content-Range"] == f"bytes 0-99/{size}"
    assert part.headers["Content-Length"] == "100"
    assert part.headers["Content-Type"] == "video/mp4"
    assert part.headers["Accept-Ranges"] == "bytes"
    part.close()


# ------------------------------------------------------------------ 화면 재생 (E2E)

def test_h264_video_renders_on_output(env):
    base, out = env["base"], env["out"]
    res = _upload(base, "video", H264_SAMPLE, "20261220.mp4")
    assert res["ok"] and res["converted"] == 0
    item = res["items"][0]
    assert item["codec"] == "avc1"
    _do(base, "video.load", url=item["url"], name=item["name"], autoplay=True)
    out.wait_for_function(
        "() => { const v=document.getElementById('videoEl'); return v && !v.paused && v.videoWidth > 0 && v.currentTime > 0.2; }",
        timeout=10000)
    info = _probe_video_attrs(out)
    assert info["vw"] > 0 and info["vh"] > 0
    assert info["paused"] is False
    assert info["badge"] is False          # '송출 서버 연결 대기 중' 배지 없음
    assert info["layer"] == "layer on"
    assert info["notice"] is False
    # 컨트롤러 미리보기(16:9 iframe)도 같은 화면을 그린다
    frame = env["page"].frame(url=lambda u: "preview=1" in u)
    assert frame is not None
    finfo = frame.evaluate(
        "() => { const v=document.getElementById('videoEl'); return {vw:v.videoWidth, paused:v.paused, badge:document.getElementById('connBadge').classList.contains('on')}; }")
    assert finfo["vw"] > 0 and finfo["paused"] is False and finfo["badge"] is False
    assert env["errors"] == []


def test_hevc_upload_converts_to_h264_and_plays(env, hevc_file):
    """v1.4.0: H.265 업로드는 즉시 응답하고 백그라운드에서 H.264로 바꾼 뒤 재생한다."""
    base, out = env["base"], env["out"]
    t0 = time.time()
    res = _upload(base, "video", hevc_file, "카톡영상.mp4")
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"업로드 응답이 {elapsed:.2f}초로 느립니다(백그라운드 변환이어야 함)"
    assert res["ok"] and res["converting"] == 1 and res["converted"] == 0
    item = res["items"][0]
    assert item["converting"] is True and item["needs_convert"] is True
    assert item["url"].endswith(".mp4") and not item["url"].endswith("_h264.mp4")
    # 상태 허브에 변환 작업이 보인다(진행률 배지)
    st0 = _state(base)
    assert any(j.get("status") == "converting" for j in (st0.get("video_jobs") or {}).values())
    # 백그라운드 변환이 끝나면 라이브러리 항목이 _h264.mp4 로 바뀐다
    done = {}
    t1 = time.time()
    while time.time() - t1 < 90:
        lib = requests.get(base + "/api/library", timeout=5).json()
        it = next((x for x in lib["video"] if x["id"] == item["id"]), None)
        if it and it.get("converted") and str(it.get("url", "")).endswith("_h264.mp4"):
            done = it
            break
        time.sleep(0.2)
    assert done, "백그라운드 H.264 변환이 끝나지 않았습니다"
    assert done["file"].endswith("_h264.mp4") and done["codec"] == "avc1"
    assert _state(base).get("video_jobs") in ({}, None) or all(
        j.get("status") != "converting" for j in _state(base).get("video_jobs", {}).values())
    _do(base, "video.load", url=done["url"], name=done["name"], autoplay=True)
    out.wait_for_function(
        "() => { const v=document.getElementById('videoEl'); return v && !v.paused && v.videoWidth > 0 && v.currentTime > 0.1; }",
        timeout=15000)
    info = _probe_video_attrs(out)
    assert info["vw"] > 0 and info["vh"] > 0
    assert info["badge"] is False and info["notice"] is False
    assert env["errors"] == []


def test_existing_hevc_converts_when_played(env, hevc_file):
    """이미 등록해 둔 H.265 파일(v1.3.2에서 올린 20261220_1.mp4)을 누르면 그때 H.264로 바꿔 재생."""
    base, out = env["base"], env["out"]
    target = store.media_dir("video") / "20261220_1.mp4"
    shutil.copyfile(hevc_file, target)
    lib = store.load_library()
    lib["video"].append({"id": "vid_old", "name": "20261220", "file": target.name,
                         "size": target.stat().st_size, "url": "/media/video/20261220_1.mp4"})
    store.save_library(lib)
    res = _do(base, "video.load", url="/media/video/20261220_1.mp4", name="20261220", autoplay=True)
    v0 = res["state"]["video"]
    assert v0["converting"] is True          # 먼저 변환 중 상태로 화면에 안내
    assert v0["playing"] is False
    # 변환 중에는 송출창에 안내가 뜨고 원본(검은 화면)은 틀지 않는다
    out.wait_for_function("() => document.getElementById('videoNotice').classList.contains('on')", timeout=4000)
    st = _wait(base, lambda s: s["video"]["url"].endswith("_h264.mp4") and s["video"]["playing"], timeout=60)
    assert st["video"]["url"] == "/media/video/20261220_1_h264.mp4"
    assert st["video"]["converting"] is False and st["video"]["error"] == ""
    out.wait_for_function(
        "() => { const v=document.getElementById('videoEl'); return v && !v.paused && v.videoWidth > 0 && v.currentTime > 0.1; }",
        timeout=15000)
    info = _probe_video_attrs(out)
    assert info["vw"] > 0 and info["vh"] > 0
    assert info["notice"] is False
    assert info["badge"] is False
    # 라이브러리 항목 주소도 변환본으로 바뀌어 다음 재생은 바로 된다
    lib2 = requests.get(base + "/api/library", timeout=5).json()
    it = next(x for x in lib2["video"] if x["id"] == "vid_old")
    assert it["url"] == "/media/video/20261220_1_h264.mp4" and it.get("converted") is True
    assert env["errors"] == []


def test_codec_check_triggers_conversion(env, hevc_file):
    """송출창이 '재생은 되는데 videoWidth 0'을 알려오면 서버가 변환을 시작한다."""
    base, out = env["base"], env["out"]
    target = store.media_dir("video") / "20261220_2.mp4"
    shutil.copyfile(hevc_file, target)
    presenter_app.HUB.mutate(lambda st: (
        st["video"].update({"url": "/media/video/20261220_2.mp4", "name": "20261220",
                            "playing": True, "converting": False, "error": "", "seek_id": 1}),
        st.__setitem__("screen", "video")))
    res = _do(base, "video.codec_check", url="/media/video/20261220_2.mp4", video_width=0)
    assert res["state"]["video"]["converting"] is True
    st = _wait(base, lambda s: s["video"]["url"].endswith("_h264.mp4") and s["video"]["playing"], timeout=60)
    assert st["video"]["url"] == "/media/video/20261220_2_h264.mp4"
    out.wait_for_function(
        "() => { const v=document.getElementById('videoEl'); return v && !v.paused && v.videoWidth > 0 && v.currentTime > 0.1; }",
        timeout=15000)
    assert env["errors"] == []


def test_output_polling_fallback_when_sse_blocked(env, browser):
    """SSE(/api/events)가 막혀도 폴링으로 상태를 받아 화면이 정상 동작하고 배지가 사라진다."""
    base = env["base"]
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    console = []
    page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
    page.route("**/api/events*", lambda route: route.abort())
    page.goto(base + "/output?window=1", wait_until="domcontentloaded")
    page.wait_for_function("() => document.getElementById('standbyLayer').classList.contains('on')", timeout=8000)
    page.wait_for_timeout(4600)   # 배지 판정 주기(4초)를 지나도 배지가 없어야 한다
    info = page.evaluate(
        "() => ({badge: document.getElementById('connBadge').classList.contains('on'), standby: document.getElementById('standbyLayer').classList.contains('on')})")
    assert info["standby"] is True and info["badge"] is False
    it = requests.get(base + "/api/library", timeout=5).json()["texts"][0]
    _do(base, "text.show", kind="text", item_id=it["id"], chunk=0)
    page.wait_for_function("() => document.getElementById('textLayer').classList.contains('on')", timeout=6000)
    assert page.evaluate("() => document.getElementById('textTitle').innerText").strip() != ""
    ctx.close()
    errs = [c for c in console if "ERR_FAILED" not in c and "favicon" not in c]
    assert errs == [], errs


def test_closing_controller_closes_output_and_shuts_down(env):
    """컨트롤러 창을 닫으면 송출창이 스스로 닫히고 프로그램이 종료된다."""
    base, ctx = env["base"], env["ctx"]
    calls = []
    old_grace = presenter_app.SHUTDOWN_GRACE
    presenter_app.AUTO_EXIT = True
    presenter_app.EXIT_HOOK = lambda reason: calls.append(reason)
    presenter_app.SHUTDOWN_GRACE = 0.5
    try:
        ctrl = ctx.new_page()
        ctrl.goto(base + "/", wait_until="networkidle")
        ctrl.wait_for_timeout(500)
        with ctx.expect_page() as pi:
            ctrl.click("#btnOpenOutput")
        out = pi.value
        out.wait_for_load_state("domcontentloaded")
        out.wait_for_timeout(900)
        st = _state(base)
        assert st["clients"]["output"] >= 1 and st["shutdown"] is False
        # 컨트롤러 창 닫기(=pagehide) — 실제 창 닫기와 같은 이벤트가 발생
        ctrl.goto("about:blank")
        ctrl.close()
        closed = True
        try:
            out.wait_for_event("close", timeout=8000)
        except Exception:
            closed = False
        assert closed, "컨트롤러를 닫은 뒤에도 송출창이 닫히지 않았습니다"
        t0 = time.time()
        while time.time() - t0 < 5 and not calls:
            time.sleep(0.05)
        assert calls, "프로그램 종료(EXIT_HOOK)가 호출되지 않았습니다"
        assert _state(base)["shutdown"] is True
    finally:
        presenter_app.SHUTDOWN_GRACE = old_grace
        presenter_app.AUTO_EXIT = False
        presenter_app.EXIT_HOOK = None
        presenter_app._cancel_shutdown()
        presenter_app._SHUTTING_DOWN.clear()


def test_controller_reload_cancels_shutdown(env):
    """새로고침(pagehide → 곧바로 재접속)은 종료 예약을 취소한다."""
    base = env["base"]
    calls = []
    old_grace = presenter_app.SHUTDOWN_GRACE
    presenter_app.AUTO_EXIT = True
    presenter_app.EXIT_HOOK = lambda reason: calls.append(reason)
    presenter_app.SHUTDOWN_GRACE = 1.2
    try:
        # pagehide 알림만 보내고(새로고침 직후처럼) 컨트롤러 SSE가 다시 붙는다
        presenter_app._schedule_shutdown("test")
        r = requests.get(base + "/api/events?role=controller", stream=True, timeout=5)
        # 첫 이벤트가 오면 연결 완료 → 종료 예약 취소
        line = next(r.iter_lines(decode_unicode=True))
        assert line is not None
        time.sleep(1.6)
        assert calls == [], "컨트롤러가 다시 연결됐는데도 종료됐습니다"
        r.close()
    finally:
        presenter_app.SHUTDOWN_GRACE = old_grace
        presenter_app.AUTO_EXIT = False
        presenter_app.EXIT_HOOK = None
        presenter_app._cancel_shutdown()
        presenter_app._SHUTTING_DOWN.clear()
