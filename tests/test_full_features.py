"""전체 기능 전수 점검 (pytest + Playwright).

컨트롤러(`/`) · 송출창(`/output`) · 리모컨(`/remote`)을 동시에 열고
자막·찬양·예배순서·PPT·악보→PPT·사진·음악·동영상·유튜브·설정·단축키·
블랙/대기화면/지우기/미리보기/QR 을 실제 클릭·입력으로 점검한다.

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_full_features.py -q`
"""
import io
import json
import os
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="presenter-full-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
import requests  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import store, youtube  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")

SAMPLES = ROOT / "samples"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
LYRIC_BODY = ("1절\n주 은혜임을 나는 노래하네\n내 평생에 주를 찬양하리\n\n"
              "2절\n나 주의 사랑 안에 거하리\n은혜의 주 나를 붙드시네\n\n"
              "후렴\n은혜 은혜 놀라운 은혜\n나 같은 죄인 살리신 은혜")


def _seed_library(tmp_path):
    lib = {
        "texts": [
            {"id": "t1", "title": "환영 인사", "body": "주일예배에 오신 여러분을\n환영합니다"},
            {"id": "t2", "title": "요한복음 3:16", "body": "하나님이 세상을 이처럼 사랑하사\n독생자를 주셨으니\n이는 저를 믿는 자마다\n멸망치 않고 영생을 얻게 하려 하심이니라"},
        ],
        "lyrics": [
            {"id": "l1", "title": "주 은혜임을", "body": LYRIC_BODY},
            {"id": "l2", "title": "빛 가운데", "body": "빛 가운데 걸어가네\n주의 말씀 붙들고"},
        ],
        "order": [
            {"id": "o1", "time": "11:00", "title": "예배로의 초대", "who": "인도자", "note": ""},
            {"id": "o2", "time": "11:05", "title": "찬송", "who": "다같이", "note": "찬송가 1장"},
            {"id": "o3", "time": "11:10", "title": "대표기도", "who": "기도자", "note": ""},
        ],
        "audio": [], "video": [], "images": [], "yt_recent": [],
        "standby": {"title": "덕신교회", "sub": "주일예배에 오신 것을 환영합니다",
                    "note": "잠시 후 예배가 시작됩니다", "logo": "", "bg": "#0B1020"},
        "style": dict(store.DEFAULT_STYLE), "created": 0,
    }
    (tmp_path / "library.json").write_text(json.dumps(lib, ensure_ascii=False), encoding="utf-8")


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
    _seed_library(tmp_path)
    presenter_app.STREAM_TOKENS.clear()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    ctx = browser.new_context(viewport={"width": 1512, "height": 900})
    errors = []

    def watch(pg, tag):
        pg.on("console", lambda m: errors.append(f"{tag}:{m.text}")
              if m.type == "error" and "favicon" not in m.text and "compute-pressure" not in m.text else None)
        pg.on("pageerror", lambda e: errors.append(f"{tag}:pageerror:{e}"))

    page = ctx.new_page(); watch(page, "controller")
    page.goto(server + "/", wait_until="networkidle"); page.wait_for_timeout(800)
    out = ctx.new_page(); watch(out, "output")
    out.set_viewport_size({"width": 1600, "height": 900})
    out.goto(server + "/output?window=1", wait_until="networkidle"); out.wait_for_timeout(400)
    yield {"base": server, "page": page, "out": out, "ctx": ctx, "errors": errors}
    ctx.close()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))


def _state(base):
    return requests.get(base + "/api/state", timeout=5).json()


def _wait(base, pred, timeout=5.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = _state(base)
        if pred(s):
            return s
        time.sleep(0.05)
    return _state(base)


def _upload(base, kind, name, data_bytes):
    r = requests.post(base + f"/api/upload?kind={kind}",
                      files={"file": (name, io.BytesIO(data_bytes))}, timeout=60)
    return r.json()["items"][0]


def _upload_file(base, kind, path):
    with open(path, "rb") as f:
        r = requests.post(base + f"/api/upload?kind={kind}",
                          files={"file": (Path(path).name, f)}, timeout=120)
    return r.json()["items"][0]


def _score_png(tmp_path, n=1):
    from PIL import Image, ImageDraw
    random.seed(7)
    out = []
    for pi in range(n):
        im = Image.new("RGB", (1240, 1754), "white")
        d = ImageDraw.Draw(im)
        y = 150
        for _ in range(4):
            for li in range(5):
                d.line([(80, y + li * 12), (1160, y + li * 12)], fill=(35, 35, 35), width=2)
            x = 150
            bars = [320, 560, 800, 1030]
            while x < 1080:
                if all(abs(x - bx) > 28 for bx in bars):
                    cy = y + random.randint(0, 8) * 6
                    d.ellipse([x, cy - 6, x + 16, cy + 6], fill=(20, 20, 20))
                    d.line([(x + 15, cy), (x + 15, cy - 34)], fill=(20, 20, 20), width=2)
                x += random.choice([44, 48, 52])
            for bx in bars:  # 마디선
                d.line([(bx, y), (bx, y + 48)], fill=(20, 20, 20), width=2)
            y += 170
        p = tmp_path / f"score{pi}.png"
        im.save(p)
        out.append(str(p))
    return out


# ================================================================== 1 자막 · 스타일
def test_text_style_bgimage_and_shortcuts(env):
    page, out, base = env["page"], env["out"], env["base"]
    # 새 자막 등록·저장·송출
    page.click('[data-tab="text"]')
    page.click("#btnTextNew")
    page.fill("#textTitle", "시험 자막")
    page.fill("#textBody", "첫째 줄입니다\n둘째 줄입니다\n\n둘째 장입니다")
    page.click("#btnTextSave")
    page.wait_for_timeout(300)
    page.click("#btnTextShow")
    out.wait_for_timeout(500)
    assert out.inner_text("#textTitle") == "시험 자막"
    assert "첫째 줄입니다" in out.inner_text("#textLines")
    # 다음/이전 버튼(자막 패널)
    page.click("#btnTextNext")
    page.wait_for_timeout(350)
    assert "둘째 장입니다" in out.inner_text("#textLines")
    page.click("#btnTextPrev")
    page.wait_for_timeout(350)
    assert "첫째 줄입니다" in out.inner_text("#textLines")
    # 검색
    page.fill("#textSearch", "요한")
    page.wait_for_timeout(200)
    assert page.locator("#textList .li").count() == 1
    page.fill("#textSearch", "")
    page.wait_for_timeout(150)
    # 스타일 변경(글자색·배경색·크기) → 송출창 즉시 반영
    page.click("#btnStyle")
    page.wait_for_timeout(200)
    assert page.locator("#styleModal.open").count() == 1
    page.eval_on_selector("#stColor", "el => { el.value='#ffdd00'; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.eval_on_selector("#stBg", "el => { el.value='#123456'; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.eval_on_selector("#stSize", "el => { el.value=80; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.wait_for_timeout(700)
    st = _state(base)["style"]
    assert st["color"].lower() == "#ffdd00" and st["bg"].lower() == "#123456" and int(st["size"]) == 80
    assert out.evaluate("() => getComputedStyle(document.getElementById('textLayer')).backgroundColor") == "rgb(18, 52, 86)"
    assert out.evaluate("() => getComputedStyle(document.querySelector('#textLines .ln')).color") == "rgb(255, 221, 0)"
    # 배경 사진 넣기/빼기
    page.set_input_files("#stBgFile", str(SAMPLES / "bg_photo.png"))
    page.wait_for_timeout(900)
    assert _state(base)["style"].get("bg_image", "").startswith("/media/images/")
    out.wait_for_timeout(500)
    assert out.evaluate("() => document.getElementById('textBgImg').classList.contains('on')")
    page.click("#btnStBgClear")
    page.wait_for_timeout(700)
    assert not _state(base)["style"].get("bg_image")
    page.click('#styleModal .close')
    page.wait_for_timeout(200)
    # 자막 지우기(배경 유지) · 블랙 · 대기화면
    page.click("#mClear")
    out.wait_for_timeout(400)
    assert _state(base)["screen"] == "blank"
    assert out.evaluate("() => document.getElementById('textLayer').classList.contains('blank')")
    page.click("#mBlack")
    out.wait_for_timeout(300)
    assert _state(base)["black"] is True
    page.click("#mBlack")
    out.wait_for_timeout(250)
    assert _state(base)["black"] is False
    page.click("#mStandby")
    out.wait_for_timeout(400)
    assert _state(base)["screen"] == "standby"
    assert out.evaluate("() => document.getElementById('standbyLayer').classList.contains('on')")
    # 단축키: Enter(현재 자막 송출) · B(블랙) · C(지우기) · S(대기) · PageDown/PageUp
    page.click('[data-tab="text"]')
    page.click("#textList .li >> nth=0")
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    assert _state(base)["screen"] == "text"
    page.keyboard.press("b")
    page.wait_for_timeout(300)
    assert _state(base)["black"] is True
    page.keyboard.press("b")
    page.wait_for_timeout(250)
    page.keyboard.press("c")
    page.wait_for_timeout(300)
    assert _state(base)["screen"] == "blank"
    page.keyboard.press("s")
    page.wait_for_timeout(300)
    assert _state(base)["screen"] == "standby"
    page.keyboard.press("Enter")
    page.wait_for_timeout(400)
    s0 = _state(base)
    assert s0["screen"] == "text"
    before = (s0["text"]["item_id"], s0["text"]["chunk"])
    page.keyboard.press("PageDown")
    page.wait_for_timeout(350)
    s1 = _state(base)
    assert (s1["text"]["item_id"], s1["text"]["chunk"]) != before
    page.keyboard.press("PageUp")
    page.wait_for_timeout(350)
    s2 = _state(base)
    assert (s2["text"]["item_id"], s2["text"]["chunk"]) == before
    assert env["errors"] == []


# ================================================================== 2 찬양 검색 · 편집
def test_lyrics_search_edit_save(env):
    page, out, base = env["page"], env["out"], env["base"]
    page.click('[data-tab="lyrics"]')
    page.wait_for_timeout(200)
    page.fill("#lyricSearch", "빛")
    page.wait_for_timeout(200)
    assert page.locator("#lyricList .li").count() == 1
    page.fill("#lyricSearch", "")
    page.wait_for_timeout(150)
    # 편집 → 저장 → 송출
    page.click("#lyricList .li >> nth=0")
    page.fill("#lyricTitle", "주 은혜임을 (수정)")
    page.fill("#lyricBody", "1절\n가사 하나\n가사 둘\n\n후렴\n후렴 하나")
    page.click("#btnLyricSave")
    page.wait_for_timeout(400)
    page.click("#btnLyricShow")
    out.wait_for_timeout(450)
    assert out.inner_text("#textTitle") == "주 은혜임을 (수정)"
    assert out.inner_text("#textStanza") == "1절"
    assert "가사 하나" in out.inner_text("#textLines")
    page.click("#btnLyricNext")
    out.wait_for_timeout(350)
    assert out.inner_text("#textStanza") == "후렴"
    assert env["errors"] == []


# ================================================================== 3 예배 순서
def test_order_add_move_show_navigate(env):
    page, out, base = env["page"], env["out"], env["base"]
    page.click('[data-tab="order"]')
    page.wait_for_timeout(250)
    n0 = page.locator("#orderBody tr").count()
    page.click("#btnOrderAdd")
    page.wait_for_timeout(450)
    assert page.locator("#orderBody tr").count() == n0 + 1
    last = page.locator("#orderBody tr").last
    last.locator('input[data-f="title"]').fill("축도")
    last.locator('input[data-f="who"]').fill("담임목사")
    last.locator('input[data-f="time"]').fill("11:55")
    # 위로 이동 ×2 (다시 그려진 뒤라 행을 다시 찾아 누른다)
    last.locator('[data-act="up"]').click()
    page.wait_for_timeout(350)
    page.locator("#orderBody tr").nth(2).locator('[data-act="up"]').click()
    page.wait_for_timeout(350)
    titles = [page.locator("#orderBody tr").nth(i).locator('input[data-f="title"]').input_value()
              for i in range(page.locator("#orderBody tr").count())]
    assert titles[1] == "축도"
    # 저장 → 첫 순서부터 송출 → 다음/이전
    page.click("#btnOrderSave")
    page.wait_for_timeout(250)
    page.click("#btnOrderStart")
    out.wait_for_timeout(450)
    assert "예배로의 초대" in out.inner_text("#textLines")
    page.click("#mNext")
    out.wait_for_timeout(400)
    assert "축도" in out.inner_text("#textLines")
    assert "담임목사" in out.inner_text("#textLines")
    page.click("#mNext")
    out.wait_for_timeout(400)
    assert "찬송" in out.inner_text("#textLines")
    page.click("#mPrev")
    out.wait_for_timeout(400)
    assert "축도" in out.inner_text("#textLines")
    # 클릭 송출
    page.locator("#orderBody tr").nth(2).locator('[data-act="show"]').click()
    out.wait_for_timeout(400)
    assert "찬송" in out.inner_text("#textLines")
    assert env["errors"] == []


# ================================================================== 4 PPT (어려운 파일)
def test_ppt_import_editor_show_next_and_png_option(env):
    page, out, base = env["page"], env["out"], env["base"]
    page.click('[data-tab="ppt"]')
    page.wait_for_timeout(500)
    page.set_input_files("#deckFile", str(FIXTURES / "torture.pptx"))
    page.wait_for_timeout(2500)
    deck_id = page.input_value("#deckSelect")
    assert deck_id, "덱이 선택되어야 한다"
    assert page.locator("#slideRail .thumb").count() == 7
    info = page.inner_text("#deckInfo")
    assert "torture.pptx" in info
    # 편집 화면: 1번 슬라이드에 글자 상자 2개, 클릭해서 글자 수정
    page.click("#slideRail .thumb >> nth=0")
    page.wait_for_timeout(400)
    page.click("#pptCanvas .shape.text >> nth=0")
    page.wait_for_timeout(250)
    assert page.locator("#shapeTools").is_visible()
    page.fill("#shapeText", "수정한 제목")
    page.dispatch_event("#shapeText", "change")
    page.click("#btnDeckSave")
    page.wait_for_timeout(1200)
    # 송출 + 다음/이전(한 컷씩 등장 포함)
    page.click("#btnDeckShow")
    out.wait_for_timeout(700)
    assert out.evaluate("() => document.getElementById('slideLayer').classList.contains('on')")
    assert "수정한 제목" in out.inner_text("#slideBox")
    page.click("#mNext")
    out.wait_for_timeout(450)
    s = _state(base)
    assert s["screen"] == "slide" and (s["slide"]["index"], s["slide"]["step"]) != (0, 0)
    # 2번 슬라이드까지 다음을 누른다(1번 슬라이드는 자동 컷이 있어 컷이 먼저 넘어간다)
    for _ in range(5):
        if _state(base)["slide"]["index"] == 1:
            break
        page.click("#mNext")
        out.wait_for_timeout(350)
    s = _state(base)
    assert s["slide"]["index"] == 1
    # 2번 슬라이드도 자동 컷(글머리 문단)이 있다 → 다음을 누르면 컷이 넘어간다
    step0 = s["slide"]["step"]
    page.click("#mNext")
    out.wait_for_timeout(400)
    s2 = _state(base)
    assert (s2["slide"]["index"], s2["slide"]["step"]) != (1, step0)
    page.click("#mPrev")
    out.wait_for_timeout(400)
    s3 = _state(base)
    assert s3["screen"] == "slide"
    # 4:3 슬라이드가 컨테이너에 그려지고 도형(꾸밈·표·그림)이 렌더링된다
    requests.post(base + "/api/do", json={"action": "slide.show", "deck_id": deck_id, "index": 2}, timeout=10)
    out.wait_for_timeout(600)
    assert out.locator("#slideBox .shape").count() >= 5
    assert out.locator("#slideBox .shape.image").count() == 0
    requests.post(base + "/api/do", json={"action": "slide.show", "deck_id": deck_id, "index": 3}, timeout=10)
    out.wait_for_timeout(600)
    assert out.locator("#slideBox table td").count() >= 8
    assert "주일 예배 순서" in out.inner_text("#slideBox")
    requests.post(base + "/api/do", json={"action": "slide.show", "deck_id": deck_id, "index": 4}, timeout=10)
    out.wait_for_timeout(700)
    assert out.locator("#slideBox .shape.image img").count() == 2
    nat = out.evaluate("() => document.querySelector('#slideBox .shape.image img').naturalWidth")
    assert nat > 0
    # PowerPoint 원본 연동: 이 리눅스 환경에서는 사용 불가로 안내되고 버튼이 잠긴다
    pp = requests.get(base + "/api/powerpoint/status").json()
    assert pp["available"] is False
    assert page.is_disabled("#btnPpOpen") and page.is_disabled("#btnPpNext")
    assert "Windows" in page.inner_text("#ppStatus")
    # PNG 보조 경로 체크박스·버튼도 PowerPoint 가 없으면 잠긴다
    assert page.is_disabled("#deckPng") and page.is_disabled("#btnDeckPng")
    page.uncheck("#deckPng", force=True) if page.is_checked("#deckPng") else None
    # 없는 원본으로 PowerPoint 열기 API → 친절한 오류
    r = requests.post(base + "/api/do", json={"action": "powerpoint.open", "deck_id": deck_id,
                                              "monitor": 1}, timeout=20).json()
    assert r["ppt"]["ok"] is False and r["ppt"]["error"]
    assert env["errors"] == []


# ================================================================== 5 악보→PPT
def test_score_to_ppt_modal(env, tmp_path):
    page, base = env["page"], env["base"]
    pages = _score_png(tmp_path, 1)
    page.click('[data-tab="ppt"]')
    page.click("#btnScorePpt")
    page.wait_for_timeout(500)
    assert page.locator("#scoreModal.open").count() == 1
    page.set_input_files("#smFiles", pages)
    page.wait_for_function(
        "() => window.ScoreModal && window.ScoreModal.state().pages.length === 1"
        " && document.getElementById('smMake').textContent.indexOf('0장') < 0", timeout=60000)
    page.wait_for_timeout(500)
    info = page.evaluate("""() => { const S = window.ScoreModal.state();
        return {lines: document.querySelectorAll('#smStage .smline').length,
                segs: S.slides.length, bars: ScoreCore.barXs(S.pages[0]).length}; }""")
    assert info["lines"] >= 3 and info["segs"] >= 2 and info["bars"] >= 3
    # 절 선택 · 크기/위치 조절 · 마디 분할
    page.click("#smVerse button[data-v='1']")
    page.wait_for_timeout(500)
    page.eval_on_selector("#smZoomW", "el => { el.value=116; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.eval_on_selector("#smOffY", "el => { el.value=-5; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.wait_for_timeout(500)
    z = page.evaluate("() => { const S = window.ScoreModal.state(); return [S.zoomW, S.offY]; }")
    assert z == [116, -5]
    # 덱 등록
    before = {d["id"] for d in requests.get(base + "/api/pptx").json()["decks"]}
    page.click("#smMake")
    page.wait_for_timeout(7000)
    after = requests.get(base + "/api/pptx").json()["decks"]
    new = [d for d in after if d["id"] not in before]
    assert new and new[0]["slides"] >= 2
    if page.locator("#scoreModal.open").count() > 0:
        page.click("#smClose")
        page.wait_for_timeout(300)
    assert env["errors"] == []


# ================================================================== 6 사진 · 7 음악
def test_photo_and_music_with_other_screens(env):
    page, out, base = env["page"], env["out"], env["base"]
    # 사진 2장 등록
    page.click('[data-tab="image"]')
    page.wait_for_timeout(200)
    page.set_input_files("#imageFile", [str(SAMPLES / "bg_photo.png"), str(SAMPLES / "bg_cover.png")])
    page.wait_for_timeout(1000)
    assert page.locator("#imageGrid .pcard").count() == 2
    page.locator("#imageGrid .pcard >> nth=0").locator('[data-a="show"]').click()
    out.wait_for_timeout(500)
    assert out.evaluate("() => document.getElementById('imageLayer').classList.contains('on')")
    assert out.evaluate("() => document.getElementById('imageEl').naturalWidth") > 0
    # 사진 다음/이전
    page.click('#mNext')
    out.wait_for_timeout(400)
    s = _state(base)
    assert s["screen"] == "image" and s["image"]["name"].startswith("bg_cover")
    page.click('#mPrev')
    out.wait_for_timeout(400)
    assert _state(base)["image"]["name"].startswith("bg_photo")
    # 음악 등록·재생
    page.click('[data-tab="audio"]')
    page.set_input_files("#audioFile", str(SAMPLES / "찬양_반주_예시.mp3"))
    page.wait_for_timeout(900)
    assert page.locator("#audioGrid .pcard").count() == 1
    page.locator("#audioGrid .pcard [data-a='play']").click()
    out.wait_for_timeout(1800)
    a1 = out.evaluate("() => ({paused: document.getElementById('audioEl').paused, t: document.getElementById('audioEl').currentTime})")
    assert a1["paused"] is False and a1["t"] > 0.3
    # 일시정지 / 재생
    page.click("#audioToggle")
    out.wait_for_timeout(700)
    assert out.evaluate("() => document.getElementById('audioEl').paused") is True
    page.click("#audioToggle")
    out.wait_for_timeout(900)
    assert out.evaluate("() => document.getElementById('audioEl').paused") is False
    # 볼륨
    page.eval_on_selector("#audioVol", "el => { el.value=30; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    out.wait_for_timeout(600)
    assert abs(_state(base)["audio"]["volume"] - 0.30) < 0.02
    # 다음 곡 (1곡뿐이면 처음으로 다시) — 재생 유지
    page.click("#audioNext")
    out.wait_for_timeout(700)
    assert _state(base)["audio"]["playing"] is True
    # 음악이 나오는 동안 자막 · PPT · 사진 화면으로 바꿔도 음악이 계속 재생된다
    with open(SAMPLES / "주일예배_예시.pptx", "rb") as f:
        requests.post(base + "/api/pptx/upload", files={"file": ("예배.pptx", f)}, timeout=60)
    requests.post(base + "/api/do", json={"action": "text.show", "kind": "text", "item_id": "t1"}, timeout=10)
    out.wait_for_timeout(800)
    assert out.evaluate("() => document.getElementById('textLayer').classList.contains('on') && !document.getElementById('audioEl').paused")
    page.click('[data-tab="ppt"]'); page.wait_for_timeout(700)
    assert page.input_value("#deckSelect")
    page.click("#btnDeckShow")
    out.wait_for_timeout(800)
    assert out.evaluate("() => document.getElementById('slideLayer').classList.contains('on') && !document.getElementById('audioEl').paused")
    requests.post(base + "/api/do", json={"action": "image.show","url": _state(base)["image"]["url"],
                                          "name": _state(base)["image"]["name"]}, timeout=10)
    out.wait_for_timeout(700)
    assert out.evaluate("() => document.getElementById('imageLayer').classList.contains('on') && !document.getElementById('audioEl').paused")
    page.click('[data-tab="audio"]')
    page.click("#audioToggle")  # 일시정지
    out.wait_for_timeout(500)
    assert env["errors"] == []


# ================================================================== 8 동영상
def test_video_play_pause_seek_repeat(env):
    page, out, base = env["page"], env["out"], env["base"]
    page.click('[data-tab="video"]')
    page.set_input_files("#videoFile", str(SAMPLES / "예배_영상_예시.mp4"))
    page.wait_for_timeout(1000)
    page.locator("#videoGrid .pcard [data-a='play']").click()
    out.wait_for_timeout(1800)
    v1 = out.evaluate("() => ({on: document.getElementById('videoLayer').classList.contains('on'), paused: document.getElementById('videoEl').paused, t: document.getElementById('videoEl').currentTime})")
    assert v1["on"] and v1["paused"] is False and v1["t"] > 0.3
    page.click("#videoToggle")
    out.wait_for_timeout(500)
    assert out.evaluate("() => document.getElementById('videoEl').paused") is True
    page.click("#videoToggle")
    out.wait_for_timeout(600)
    assert out.evaluate("() => document.getElementById('videoEl').paused") is False
    # 탐색(앞으로 10초 버튼 대신 seek API 로 정확히)
    requests.post(base + "/api/do", json={"action": "video.seek", "time": 4.0}, timeout=10)
    out.wait_for_timeout(600)
    t = out.evaluate("() => document.getElementById('videoEl').currentTime")
    assert abs(t - 4.0) < 1.2
    page.check("#videoRepeat")
    page.wait_for_timeout(400)
    assert _state(base)["video"]["repeat"] is True
    assert out.evaluate("() => document.getElementById('videoEl').loop") is True
    page.uncheck("#videoRepeat")
    out.wait_for_timeout(300)
    page.click("#mClear")
    out.wait_for_timeout(400)
    assert env["errors"] == []


# ================================================================== 9 유튜브
def test_youtube_register_fallback_controls(env, monkeypatch):
    page, out, base = env["page"], env["out"], env["base"]

    def fake_resolve(url):
        return {"ok": True, "kind": "file", "direct": base + "/yt_fake_stream", "headers": {},
                "title": "테스트 찬양", "channel": "채널", "duration": 120,
                "is_live": False, "thumbnail": "", "id": "dQw4w9WgXcQ"}

    monkeypatch.setattr(youtube, "resolve", fake_resolve)
    monkeypatch.setattr(youtube, "check_stream", lambda *a, **k: (False, "403"))
    page.click('[data-tab="youtube"]')
    page.fill("#ytUrl", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    page.click("#btnYtPlay")
    page.wait_for_timeout(1200)
    s = _state(base)
    assert s["screen"] == "youtube" and s["yt"]["kind"] == "embed"
    assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in s["yt"]["play_url"]
    assert "임베드" in page.inner_text("#ytStatus")
    out.wait_for_timeout(500)
    assert out.evaluate("() => document.getElementById('ytEmbed').getAttribute('src') || ''").find("embed/dQw4w9WgXcQ") >= 0
    # 일시정지/재생, 정지
    page.click("#ytToggle")
    page.wait_for_timeout(300)
    assert _state(base)["yt"]["playing"] is False
    page.click("#ytToggle")
    page.wait_for_timeout(300)
    assert _state(base)["yt"]["playing"] is True
    # 이미 임베드일 때 전환 버튼 → 안내만
    page.click("#btnYtEmbed")
    page.wait_for_timeout(300)
    assert "이미 기본 재생" in page.inner_text("#ytStatus")
    # 최근 목록에 추가됨
    assert page.locator("#ytRecent .li").count() >= 1
    page.click("#ytStop")
    out.wait_for_timeout(400)
    assert _state(base)["yt"]["playing"] is False and _state(base)["screen"] == "blank"
    assert env["errors"] == []


# ================================================================== 10 설정 · 대기화면 · QR · 리모컨
def test_settings_standby_qr_and_remote_sync(env):
    page, out, base, ctx = env["page"], env["out"], env["base"], env["ctx"]
    page.click('[data-tab="settings"]')
    page.wait_for_timeout(300)
    page.fill("#sbTitle", "덕신감리교회")
    page.fill("#sbSub", "오늘도 함께해요")
    page.fill("#sbNote", "예배 5분 전입니다")
    page.eval_on_selector("#sbBg", "el => { el.value='#221133'; el.dispatchEvent(new Event('input',{bubbles:true})); }")
    page.click("#btnSbSave")
    page.wait_for_timeout(700)
    st = _state(base)
    assert st["standby"]["title"] == "덕신감리교회" and st["standby"]["note"] == "예배 5분 전입니다"
    # 로고 업로드
    page.set_input_files("#sbLogoFile", str(SAMPLES / "bg_photo.png"))
    page.wait_for_timeout(800)
    assert _state(base)["standby"]["logo"].startswith("/media/images/")
    assert "로고 있음" in page.inner_text("#sbLogoName")
    # 대기화면 보기
    page.click("#btnSbShow")
    out.wait_for_timeout(500)
    assert out.inner_text("#sbName") == "덕신감리교회"
    assert out.inner_text("#sbSub") == "오늘도 함께해요"
    assert out.evaluate("() => document.getElementById('standbyLogo').classList.contains('on')")
    # QR · 연결 정보
    assert "/qr.png" in page.get_attribute("#qrImg", "src")
    assert page.inner_text("#remoteUrl") and page.inner_text("#infoLan").startswith("http://")
    # QR 이미지가 실제로 생성된다
    qr = requests.get(base + "/qr.png?size=120&text=" + requests.utils.quote(page.inner_text("#infoRemote")), timeout=10)
    assert qr.status_code == 200 and qr.headers["Content-Type"].startswith("image/png")
    # 리모컨을 따로 열어 동기화 확인 (송출창 미리보기 iframe 도 접속 중)
    mp = ctx.new_page()
    mp.on("console", lambda m: env["errors"].append(f"remote:{m.text}") if m.type == "error" else None)
    mp.on("pageerror", lambda e: env["errors"].append(f"remote:pageerror:{e}"))
    mp.goto(base + "/remote", wait_until="networkidle")
    mp.wait_for_timeout(700)
    st = _state(base)
    assert st["clients"].get("remote", 0) >= 1 and st["clients"].get("preview", 0) >= 1
    assert page.locator("#chipRemote.on").count() == 1
    assert page.locator("#chipOut.on").count() == 1
    assert "리모컨 1" in page.inner_text("#chipRemote")
    # 리모컨에서 찬양 목록 → 빠른 송출 → 컨트롤러 '지금 송출 중' 반영
    mp.click('[data-list="lyrics"]')
    mp.wait_for_timeout(300)
    mp.click("#quickList button >> nth=0")
    mp.wait_for_timeout(600)
    assert _state(base)["screen"] == "text"
    assert "찬양" in page.inner_text("#chipNow") or "찬양" in page.inner_text("#nowSub")
    # 송출 미리보기 16:9 iframe
    box = page.evaluate("""() => { const f = document.getElementById('previewFrame').getBoundingClientRect();
        return [f.width, f.height]; }""")
    assert abs(box[0] / box[1] - 16 / 9) < 0.08
    mp.close()
    assert env["errors"] == []
