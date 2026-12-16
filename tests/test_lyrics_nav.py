"""찬양 가사·자막 다음/이전 넘김 회귀 시험 (pytest + Playwright).

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_lyrics_nav.py -q`

검증하는 버그(사용자 보고 "찬양가사도 다음 슬라이드로 안 넘어감"):
1. PPT 탭이 열려(덱을 불러온 상태) 있을 때 다음 ▶ 이 슬라이드만 넘기고 가사는 그대로이던 문제
   → 지금 화면(screen)을 기준으로 넘기도록 고침
2. 슬라이드를 송출한 채 다른 탭(찬양 가사)에 있을 때 다음 ▶ 이 슬라이드 대신 자막으로 튀던 문제
3. 찬양 목록을 누르면 가사 입력칸에 포커스가 가서 PageDown/PageUp 이 먹지 않던 문제
4. 절 표시(1절·2절·후렴)를 가사 줄로 세어 페이지가 어긋나던 문제와 절 표시 표시
5. 사진 송출 중 다음/이전(리모컨·컨트롤러) 이동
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
_TMP = tempfile.mkdtemp(prefix="presenter-lyrics-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
import requests  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import store  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")

LYRIC_BODY = (
    "1절\n주 은혜임을 나는 노래하네\n내 평생에 주를 찬양하리\n\n"
    "2절\n나 주의 사랑 안에 거하리\n은혜의 주 나를 붙드시네\n\n"
    "후렴\n은혜 은혜 놀라운 은혜\n나 같은 죄인 살리신 은혜"
)


# ------------------------------------------------------------------ 단위 시험
def test_chunks_split_by_stanza_labels_and_blank_lines():
    pages = presenter_app._chunks(LYRIC_BODY, 2)
    assert [p["stanza"] for p in pages] == ["1절", "2절", "후렴"]
    assert pages[0]["lines"] == ["주 은혜임을 나는 노래하네", "내 평생에 주를 찬양하리"]
    assert pages[2]["lines"] == ["은혜 은혜 놀라운 은혜", "나 같은 죄인 살리신 은혜"]
    # '1절' 같은 표시는 가사 줄로 나가지 않는다
    assert all("1절" not in p["lines"] for p in pages)


def test_chunks_long_stanza_paginates_within_verse_and_keeps_label():
    body = "1절\n가\n나\n다\n\n2절\n라\n마"
    pages = presenter_app._chunks(body, 2)
    assert [(p["stanza"], p["lines"]) for p in pages] == [
        ("1절", ["가", "나"]), ("1절", ["다"]), ("2절", ["라", "마"])]


def test_chunks_without_blank_lines_and_empty_body():
    assert presenter_app._chunks("가\n나\n다\n라", 2) == [
        {"lines": ["가", "나"], "stanza": ""}, {"lines": ["다", "라"], "stanza": ""}]
    assert presenter_app._chunks("", 2) == [{"lines": [""], "stanza": ""}]
    assert presenter_app._chunks("  \n\n", 2) == [{"lines": [""], "stanza": ""}]


@pytest.fixture()
def hub(monkeypatch, tmp_path):
    lib = {
        "texts": [{"id": "t1", "title": "환영", "body": "주일예배에 오신 여러분을\n환영합니다\n반갑습니다"}],
        "lyrics": [{"id": "l1", "title": "주 은혜임을", "body": LYRIC_BODY},
                   {"id": "l2", "title": "둘째 찬양", "body": "빛 가운데 걸어가네\n주의 말씀 붙들고"}],
        "order": [], "audio": [], "video": [],
        "images": [{"id": "i1", "name": "사진1", "url": "/media/images/a.png"},
                   {"id": "i2", "name": "사진2", "url": "/media/images/b.png"}],
        "standby": {"title": "덕신교회", "sub": "", "note": "", "logo": "", "bg": "#0B1020"},
        "style": dict(store.DEFAULT_STYLE), "yt_recent": [], "created": 0,
    }
    monkeypatch.setattr(store, "load_library", lambda: lib)
    monkeypatch.setattr(store, "save_library", lambda lib=None: None)
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    return presenter_app.HUB


def test_text_next_prev_walks_stanzas_and_songs(hub):
    presenter_app.apply_action("text.show", {"kind": "lyrics", "item_id": "l1", "chunk": 0})
    seen = []
    for _ in range(4):
        st = presenter_app.HUB.state["text"]
        seen.append((st["item_id"], st["chunk"], st["stanza"], st["lines"][0]))
        presenter_app.apply_action("text.next", {})
    assert seen == [
        ("l1", 0, "1절", "주 은혜임을 나는 노래하네"),
        ("l1", 1, "2절", "나 주의 사랑 안에 거하리"),
        ("l1", 2, "후렴", "은혜 은혜 놀라운 은혜"),
        ("l2", 0, "", "빛 가운데 걸어가네"),
    ]
    # 마지막 곡 다음에는 처음 곡으로 돌아간다
    st = presenter_app.HUB.state["text"]
    assert (st["item_id"], st["chunk"], st["stanza"]) == ("l1", 0, "1절")
    # 첫 곡의 이전은 이전 곡으로, 이전 곡의 이전은 그 곡의 마지막 장(후렴)으로
    presenter_app.apply_action("text.prev", {})
    st = presenter_app.HUB.state["text"]
    assert (st["item_id"], st["chunk"], st["stanza"]) == ("l2", 0, "")
    presenter_app.apply_action("text.prev", {})
    st = presenter_app.HUB.state["text"]
    assert (st["item_id"], st["chunk"], st["stanza"]) == ("l1", 2, "후렴")
    presenter_app.apply_action("text.next", {})
    assert presenter_app.HUB.state["text"]["item_id"] == "l2"
    presenter_app.apply_action("text.next", {})
    presenter_app.apply_action("text.next", {})
    st = presenter_app.HUB.state["text"]
    assert (st["item_id"], st["chunk"], st["stanza"]) == ("l1", 1, "2절")
    presenter_app.apply_action("text.prev", {})
    assert presenter_app.HUB.state["text"]["stanza"] == "1절"
    assert presenter_app.HUB.state["screen"] == "text"


def test_image_next_prev(hub):
    presenter_app.apply_action("image.show", {"url": "/media/images/a.png", "name": "사진1"})
    presenter_app.apply_action("image.next", {})
    assert presenter_app.HUB.state["image"]["name"] == "사진2"
    presenter_app.apply_action("image.next", {})
    assert presenter_app.HUB.state["image"]["name"] == "사진1"
    presenter_app.apply_action("image.prev", {})
    assert presenter_app.HUB.state["image"]["name"] == "사진2"
    assert presenter_app.HUB.state["screen"] == "image"


# ------------------------------------------------------------------ 브라우저 시험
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
def browser():
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"])
        yield b
        b.close()


def _seed_library(tmp_path):
    import json
    lib = {
        "texts": [{"id": "t1", "title": "환영", "body": "주일예배에 오신 여러분을\n환영합니다\n반갑습니다"}],
        "lyrics": [{"id": "l1", "title": "주 은혜임을", "body": LYRIC_BODY},
                   {"id": "l2", "title": "둘째 찬양", "body": "빛 가운데 걸어가네\n주의 말씀 붙들고"}],
        "order": [{"id": "o1", "time": "11:00", "title": "예배로의 초대", "who": "인도자", "note": ""}],
        "audio": [], "video": [], "images": [], "yt_recent": [],
        "standby": {"title": "덕신교회", "sub": "", "note": "", "logo": "", "bg": "#0B1020"},
        "style": dict(store.DEFAULT_STYLE), "created": 0,
    }
    (tmp_path / "library.json").write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")


def _upload_image(base, name):
    with open(ROOT / "samples" / "bg_photo.png", "rb") as f:
        r = requests.post(base + "/api/upload?kind=image", files={"file": (name, f)}, timeout=30)
    return r.json()["items"][0]


@pytest.fixture()
def pages(server, browser, tmp_path, monkeypatch):
    monkeypatch.setenv("PRESENTER_DATA", str(tmp_path))
    monkeypatch.setattr(store, "_LIB", None)
    _seed_library(tmp_path)
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    presenter_app.STREAM_TOKENS.clear()
    ctx = browser.new_context(viewport={"width": 1512, "height": 900})
    errors = []
    page = ctx.new_page()
    page.on("console", lambda m: errors.append(f"controller:{m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"controller:pageerror:{e}"))
    page.goto(server + "/", wait_until="networkidle")
    page.wait_for_timeout(700)
    out = ctx.new_page()
    out.set_viewport_size({"width": 1600, "height": 900})
    out.on("console", lambda m: errors.append(f"output:{m.text}") if m.type == "error" else None)
    out.on("pageerror", lambda e: errors.append(f"output:pageerror:{e}"))
    out.goto(server + "/output?window=1", wait_until="networkidle")
    out.wait_for_timeout(400)
    yield {"base": server, "page": page, "out": out, "errors": errors, "ctx": ctx}
    ctx.close()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))


def _state(base):
    return requests.get(base + "/api/state", timeout=5).json()


def _wait_state(base, pred, timeout=4.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = _state(base)
        if pred(s):
            return s
        time.sleep(0.05)
    return _state(base)


def test_lyrics_ui_stanza_next_prev_and_output(pages):
    page, out, base = pages["page"], pages["out"], pages["base"]
    page.click('[data-tab="lyrics"]')
    page.wait_for_timeout(200)
    page.click("#btnLyricNew")
    page.fill("#lyricTitle", "주 은혜임을")
    page.fill("#lyricBody", LYRIC_BODY)
    page.wait_for_timeout(150)
    assert "장" in page.inner_text("#lyricChunkInfo")
    page.click("#btnLyricShow")
    page.wait_for_timeout(500)
    assert out.inner_text("#textLines").splitlines()[0] == "주 은혜임을 나는 노래하네"
    assert out.inner_text("#textStanza") == "1절"
    assert out.evaluate("() => document.getElementById('textStanza').classList.contains('on')")
    # 패널의 [다음 ▶] 버튼으로 1절 → 2절 → 후렴
    page.click("#btnLyricNext")
    page.wait_for_timeout(350)
    assert out.inner_text("#textStanza") == "2절"
    assert "나 주의 사랑" in out.inner_text("#textLines")
    page.click("#btnLyricNext")
    page.wait_for_timeout(350)
    assert out.inner_text("#textStanza") == "후렴"
    assert "은혜 은혜" in out.inner_text("#textLines")
    # 이전 버튼
    page.click("#btnLyricPrev")
    page.wait_for_timeout(350)
    assert out.inner_text("#textStanza") == "2절"
    # 목록을 눌러 입력칸에 포커스가 가 있어도 PageDown 이 다음 장으로 넘긴다
    page.click("#lyricList .li >> nth=0")
    page.click("#btnLyricShow")
    page.wait_for_timeout(400)
    page.click("#lyricBody")
    assert page.evaluate("() => document.activeElement.id") == "lyricBody"
    page.keyboard.press("PageDown")
    page.wait_for_timeout(350)
    assert _state(base)["text"]["stanza"] == "2절"
    # PageUp
    page.keyboard.press("PageUp")
    page.wait_for_timeout(350)
    assert _state(base)["text"]["stanza"] == "1절"
    assert pages["errors"] == []


def test_nav_follows_screen_not_tab(pages):
    page, base = pages["page"], pages["base"]
    # PPT 를 하나 등록하고 PPT 탭을 연다(덱이 로드된 상태)
    with open(ROOT / "samples" / "주일예배_예시.pptx", "rb") as f:
        r = requests.post(base + "/api/pptx/upload", files={"file": ("주일예배_예시.pptx", f)}, timeout=60).json()
    assert r["ok"]
    deck_id = r["deck"]["id"]
    page.click('[data-tab="ppt"]')
    page.wait_for_timeout(700)
    # PPT 탭을 열어 둔 채 찬양 가사를 송출 → 다음 ▶ 이 가사를 넘겨야 한다(슬라이드가 아니라)
    requests.post(base + "/api/do", json={"action": "text.show", "kind": "lyrics",
                                          "item_id": "l1", "chunk": 0}, timeout=10)
    page.wait_for_timeout(400)
    page.click("#mNext")
    page.wait_for_timeout(400)
    s = _state(base)
    assert s["screen"] == "text" and s["text"]["chunk"] == 1 and s["text"]["item_id"] == "l1"
    # 반대로 슬라이드를 송출한 채 찬양 탭에 있어도 다음 ▶ 이 슬라이드를 넘겨야 한다
    requests.post(base + "/api/do", json={"action": "slide.show", "deck_id": deck_id,
                                          "index": 0, "step": 0}, timeout=10)
    page.click('[data-tab="lyrics"]')
    page.wait_for_timeout(300)
    page.click("#mNext")
    page.wait_for_timeout(400)
    s = _state(base)
    assert s["screen"] == "slide" and s["slide"]["index"] == 1
    # PageDown 도 같다 (1번 슬라이드는 한 컷씩 등장이 있어 컷이 하나 넘어간다)
    before = (_state(base)["slide"]["index"], _state(base)["slide"]["step"])
    page.keyboard.press("PageDown")
    page.wait_for_timeout(400)
    s = _state(base)
    assert s["screen"] == "slide"
    assert (s["slide"]["index"], s["slide"]["step"]) != before
    assert s["slide"]["index"] >= 1
    assert pages["errors"] == []


def test_preview_iframe_sends_page_keys(pages):
    base = pages["base"]
    requests.post(base + "/api/do", json={"action": "text.show", "kind": "lyrics",
                                          "item_id": "l1", "chunk": 0}, timeout=10)
    pages["page"].wait_for_timeout(400)
    frame = pages["page"].frame_locator("#previewFrame")
    frame.locator("#stage").wait_for(timeout=5000)
    pages["page"].evaluate("""() => {
        const f = document.getElementById('previewFrame');
        f.contentDocument.dispatchEvent(new KeyboardEvent('keydown', {key: 'PageDown', bubbles: true}));
    }""")
    s = _wait_state(base, lambda x: x["text"]["chunk"] == 1, 3.0)
    assert s["text"]["chunk"] == 1


def test_remote_next_prev_for_lyrics_and_images(pages):
    base, ctx = pages["base"], pages["ctx"]
    mp = ctx.new_page()
    mp.goto(base + "/remote", wait_until="networkidle")
    mp.wait_for_timeout(500)
    requests.post(base + "/api/do", json={"action": "text.show", "kind": "lyrics",
                                          "item_id": "l1", "chunk": 0}, timeout=10)
    mp.wait_for_timeout(400)
    mp.click("#btnNext")
    s = _wait_state(base, lambda x: x["text"]["chunk"] == 1, 3.0)
    assert s["text"]["chunk"] == 1 and s["text"]["stanza"] == "2절"
    mp.click("#btnNext")
    s = _wait_state(base, lambda x: x["text"]["chunk"] == 2, 3.0)
    assert s["text"]["stanza"] == "후렴"
    mp.click("#btnPrev")
    s = _wait_state(base, lambda x: x["text"]["chunk"] == 1, 3.0)
    assert s["text"]["chunk"] == 1
    # 사진 다음/이전
    i1 = _upload_image(base, "사진1.png")
    i2 = _upload_image(base, "사진2.png")
    requests.post(base + "/api/do", json={"action": "image.show", "url": i1["url"],
                                          "name": i1["name"]}, timeout=10)
    mp.wait_for_function("() => document.getElementById('nowText').textContent.indexOf('사진') >= 0", timeout=8000)
    mp.click("#btnNext")
    s = _wait_state(base, lambda x: x["screen"] == "image" and x["image"]["url"] == i2["url"], 3.0)
    assert s["image"]["url"] == i2["url"]
    mp.click("#btnPrev")
    s = _wait_state(base, lambda x: x["image"]["url"] == i1["url"], 3.0)
    assert s["image"]["url"] == i1["url"]
    mp.close()
