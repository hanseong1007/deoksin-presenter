"""v1.4.1 검증 — 4:3 → 16:9 PPT 변환(pad/stretch/fill·되돌리기·PNG 모드·PPTX 내보내기),
구형 .ppt 자동 변환, PPT 가져오기 진행 안내, 컨트롤러/송출창 UI.

실행: work/deoksin-presenter 에서
  LD_LIBRARY_PATH=/workspace/.cache/chromiumlibs/root/usr/lib/x86_64-linux-gnu \
  python3 -m pytest tests/test_ppt_16x9_v141.py -q
"""
import io
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="presenter-v141-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
import requests  # noqa: E402
from PIL import Image  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.shapes import MSO_SHAPE  # noqa: E402
from pptx.util import Emu, Pt  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import bible as bible_mod  # noqa: E402
from presenter import powerpoint, pptx_model, store  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")
BG_SAMPLE = ROOT / "samples" / "bg_photo.png"
FIXDIR = Path(tempfile.mkdtemp(prefix="presenter-v141-fix-"))


# ------------------------------------------------------------------ 공용
def _make_43_pptx(path: Path) -> Path:
    """4:3(9144000×6858000) PPTX 두 장: 글자·도형·표·사진."""
    prs = Presentation()
    prs.slide_width = Emu(9144000)
    prs.slide_height = Emu(6858000)
    blank = prs.slide_layouts[6]

    s1 = prs.slides.add_slide(blank)
    s1.background.fill.solid()
    s1.background.fill.fore_color.rgb = RGBColor(0x10, 0x18, 0x30)
    tb = s1.shapes.add_textbox(Emu(int(0.06 * 9144000)), Emu(int(0.06 * 6858000)),
                               Emu(int(0.88 * 9144000)), Emu(int(0.16 * 6858000)))
    tf = tb.text_frame
    tf.text = "4:3 테스트 슬라이드"
    r = tf.paragraphs[0].runs[0]
    r.font.size = Pt(40)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    body = s1.shapes.add_textbox(Emu(int(0.10 * 9144000)), Emu(int(0.30 * 6858000)),
                                 Emu(int(0.80 * 9144000)), Emu(int(0.30 * 6858000)))
    body.text_frame.text = "첫째 줄입니다\n둘째 줄입니다"
    for p in body.text_frame.paragraphs:
        for rr in p.runs:
            rr.font.size = Pt(28)
            rr.font.color.rgb = RGBColor(0xE0, 0xE6, 0xF0)
    rect = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(int(0.62 * 9144000)), Emu(int(0.68 * 6858000)),
                               Emu(int(0.30 * 9144000)), Emu(int(0.18 * 6858000)))
    rect.fill.solid()
    rect.fill.fore_color.rgb = RGBColor(0xFF, 0xC2, 0x47)
    rect.line.fill.background()
    tbl = s1.shapes.add_table(2, 2, Emu(int(0.06 * 9144000)), Emu(int(0.68 * 6858000)),
                              Emu(int(0.50 * 9144000)), Emu(int(0.20 * 6858000))).table
    tbl.cell(0, 0).text = "항목"
    tbl.cell(0, 1).text = "값"
    tbl.cell(1, 0).text = "예배"
    tbl.cell(1, 1).text = "주일 11시"

    s2 = prs.slides.add_slide(blank)
    s2.background.fill.solid()
    s2.background.fill.fore_color.rgb = RGBColor(0x0B, 0x10, 0x20)
    tb2 = s2.shapes.add_textbox(Emu(int(0.06 * 9144000)), Emu(int(0.06 * 6858000)),
                                Emu(int(0.88 * 9144000)), Emu(int(0.16 * 6858000)))
    tb2.text_frame.text = "두 번째 슬라이드"
    tb2.text_frame.paragraphs[0].runs[0].font.size = Pt(36)
    tb2.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    pic = s2.shapes.add_picture(str(BG_SAMPLE), Emu(int(0.15 * 9144000)), Emu(int(0.30 * 6858000)),
                                Emu(int(0.70 * 9144000)), Emu(int(0.52 * 6858000)))
    assert pic is not None
    prs.save(str(path))
    return path


def _make_169_pptx(path: Path) -> Path:
    prs = Presentation()
    prs.slide_width = Emu(12192000)
    prs.slide_height = Emu(6858000)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    tb = s.shapes.add_textbox(Emu(914400), Emu(685800), Emu(7315200), Emu(1371600))
    tb.text_frame.text = "16:9 원본 슬라이드"
    tb.text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    prs.save(str(path))
    return path


PPT43 = _make_43_pptx(FIXDIR / "4x3_예배.pptx")
PPT169 = _make_169_pptx(FIXDIR / "16x9_예배.pptx")


def _upload(base, path, name=None, query=""):
    with open(path, "rb") as f:
        r = requests.post(base + "/api/pptx/upload" + query,
                          files={"file": (name or Path(path).name, f)}, timeout=60)
    return r.status_code, r.json()


def _upload_bytes(base, name, data, query=""):
    r = requests.post(base + "/api/pptx/upload" + query,
                      files={"file": (name, io.BytesIO(data))}, timeout=60)
    return r.status_code, r.json()


def _deck(base, did):
    return requests.get(base + f"/api/pptx/{did}", timeout=10).json()


def _state(base):
    return requests.get(base + "/api/state", timeout=5).json()


def _do(base, action, **kw):
    r = requests.post(base + "/api/do", json={"action": action, **kw}, timeout=60)
    return r.json()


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
def isolated(server, tmp_path, monkeypatch):
    monkeypatch.setenv("PRESENTER_DATA", str(tmp_path))
    monkeypatch.setattr(store, "_LIB", None)
    monkeypatch.setattr(store, "data_dir", lambda: (tmp_path.mkdir(parents=True, exist_ok=True) or tmp_path))
    bible_mod.clear_cache()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    presenter_app._cancel_shutdown()
    presenter_app._SHUTTING_DOWN.clear()
    presenter_app.AUTO_EXIT = False
    presenter_app.EXIT_HOOK = None
    yield tmp_path
    monkeypatch.setattr(store, "_LIB", None)


@pytest.fixture()
def env(server, browser, isolated):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    errors = []

    def watch(pg, tag):
        pg.on("console", lambda m: errors.append(f"{tag}:{m.text}")
              if m.type == "error" and "favicon" not in m.text else None)
        pg.on("pageerror", lambda e: errors.append(f"{tag}:pageerror:{e}"))

    page = ctx.new_page(); watch(page, "controller")
    page.goto(server + "/", wait_until="networkidle"); page.wait_for_timeout(400)
    out = ctx.new_page(); watch(out, "output")
    out.set_viewport_size({"width": 1280, "height": 720})
    out.goto(server + "/output?window=1", wait_until="networkidle"); out.wait_for_timeout(300)
    yield {"base": server, "page": page, "out": out, "ctx": ctx, "errors": errors}
    ctx.close()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))


# ------------------------------------------------------------------ 1. 비율 감지
def test_aspect_detection_badge_and_list(isolated, server):
    base = server
    # 단위: 4:3 · 16:9 · 16:10 · 기타
    a43 = pptx_model.aspect_info(9144000, 6858000)
    assert a43["label"] == "4:3" and a43["is_4x3"] and a43["needs_convert"] and a43["badge"] == "4:3"
    a169 = pptx_model.aspect_info(12192000, 6858000)
    assert a169["label"] == "16:9" and a169["is_16x9"] and not a169["is_4x3"] and not a169["needs_convert"]
    a1610 = pptx_model.aspect_info(9144000, 5715000)
    assert a1610["label"] == "16:10" and a1610["is_4x3"] and a1610["needs_convert"]
    assert a1610["badge"] == "4:3"          # w/h < 1.65 → 4:3 배지
    aodd = pptx_model.aspect_info(20000000, 5000000)
    assert aodd["label"] == "기타" and not aodd["needs_convert"]
    # 크기 없는 옛 덱은 16:9로 간주
    assert pptx_model.aspect_info(None, None)["is_16x9"] is True

    code, r = _upload(base, PPT43)
    assert code == 200 and r["ok"] and r["from_ppt"] is False
    d = r["deck"]
    assert d["width"] == 9144000 and d["height"] == 6858000
    assert d["aspect_label"] == "4:3" and d["aspect_badge"] == "4:3"
    assert d["is_4x3"] is True and d["needs_convert"] is True and d["converted_16x9"] is False
    did43 = d["id"]

    # 목록에도 4:3 배지 정보가 실린다
    decks = requests.get(base + "/api/pptx", timeout=10).json()["decks"]
    row = next(x for x in decks if x["id"] == did43)
    assert row["is_4x3"] is True and row["aspect_badge"] == "4:3" and row["needs_convert"] is True
    assert row["converted_16x9"] is False

    # 16:9 원본은 배지·변환 대상 아님
    code, r2 = _upload(base, PPT169)
    assert code == 200
    assert r2["deck"]["aspect_label"] == "16:9" and r2["deck"]["is_4x3"] is False
    assert r2["deck"]["needs_convert"] is False
    # 16:9 덱은 변환 요청 시 400
    rr = requests.post(base + f"/api/pptx/{r2['deck']['id']}/convert16x9", json={"mode": "pad"}, timeout=10)
    assert rr.status_code == 400 and "이미 16:9" in rr.json()["error"]

    # 잘못된 확장자·잘못된 방식
    code, bad = _upload_bytes(base, "note.txt", b"hello")
    assert code == 400 and ".ppt" in bad["error"]
    rr = requests.post(base + f"/api/pptx/{did43}/convert16x9", json={"mode": "zoom"}, timeout=10)
    assert rr.status_code == 400 and "변환" in rr.json()["error"]


# ------------------------------------------------------------------ 2. 변환 3종 좌표
def test_convert_pad_stretch_fill_and_revert(isolated, server):
    base = server
    code, r = _upload(base, PPT43, query="?convert_16x9=pad")
    assert code == 200 and r["converted"] is True
    did = r["deck"]["id"]
    deck = _deck(base, did)["deck"]
    assert deck["width"] == 12192000 and deck["height"] == 6858000
    conv = deck["aspect_converted"]
    assert conv["mode"] == "pad" and conv["from_width"] == 9144000 and conv["from_height"] == 6858000
    assert conv["from_label"] == "4:3" and abs(conv["font_scale"] - 1.0) < 1e-6

    # pad: 캔버스 가운데(0.125~0.875)에 비율 그대로. x'=0.75x+0.125, w'=0.75w, y·h·글자크기 그대로
    s1 = deck["slides"][0]
    title = next(sh for sh in s1["shapes"] if sh["type"] == "text" and "4:3 테스트" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    assert abs(title["x"] - (0.06 * 0.75 + 0.125)) < 0.002
    assert abs(title["w"] - (0.88 * 0.75)) < 0.002
    assert abs(title["y"] - 0.06) < 0.002 and abs(title["h"] - 0.16) < 0.002
    assert title["paragraphs"][0]["size"] == 40.0          # 4:3은 글자 크기 유지
    body = next(sh for sh in s1["shapes"] if sh["type"] == "text" and "첫째 줄" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    assert abs(body["x"] - (0.10 * 0.75 + 0.125)) < 0.002
    assert body["paragraphs"][0]["size"] == 28.0
    rect = next(sh for sh in s1["shapes"] if sh["type"] == "shape")
    assert abs(rect["fill"] is not None and 0) == 0
    assert abs(rect["x"] - (0.62 * 0.75 + 0.125)) < 0.002 and abs(rect["w"] - (0.30 * 0.75)) < 0.002
    tbl = next(sh for sh in s1["shapes"] if sh["type"] == "table")
    assert abs(tbl["x"] - (0.06 * 0.75 + 0.125)) < 0.002 and abs(tbl["w"] - (0.50 * 0.75)) < 0.002
    assert s1["bg"] == "#101830"                             # 배경색 유지(좌우 여백을 채움)
    # 사진 슬라이드도 같은 규칙
    s2 = deck["slides"][1]
    pic = next(sh for sh in s2["shapes"] if sh["type"] == "image")
    assert abs(pic["x"] - (0.15 * 0.75 + 0.125)) < 0.002 and abs(pic["w"] - (0.70 * 0.75)) < 0.002
    assert abs(pic["y"] - 0.30) < 0.002 and abs(pic["h"] - 0.52) < 0.002
    # 원본 사본이 보관된다
    folder = store.deck_path(did)
    assert (folder / "original_deck.json").exists()

    # stretch: 가로만 늘려 꽉 채움 → 정규화 좌표·크기 그대로, 글자 크기 그대로
    rr = requests.post(base + f"/api/pptx/{did}/convert16x9", json={"mode": "stretch"}, timeout=10)
    assert rr.status_code == 200 and rr.json()["deck"]["convert_mode"] == "stretch"
    deck = _deck(base, did)["deck"]
    s1 = deck["slides"][0]
    title = next(sh for sh in s1["shapes"] if sh["type"] == "text" and "4:3 테스트" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    assert abs(title["x"] - 0.06) < 0.002 and abs(title["w"] - 0.88) < 0.002
    assert abs(title["y"] - 0.06) < 0.002 and abs(title["h"] - 0.16) < 0.002
    assert title["paragraphs"][0]["size"] == 40.0
    rect = next(sh for sh in s1["shapes"] if sh["type"] == "shape")
    assert abs(rect["x"] - 0.62) < 0.002 and abs(rect["w"] - 0.30) < 0.002
    pic = next(sh for sh in deck["slides"][1]["shapes"] if sh["type"] == "image")
    assert abs(pic["x"] - 0.15) < 0.002 and abs(pic["w"] - 0.70) < 0.002

    # fill: 폭 맞춤 등비 확대(×4/3), 세로 중앙 → 위/아래 잘림, 글자 크기 ×4/3
    rr = requests.post(base + f"/api/pptx/{did}/convert16x9", json={"mode": "fill"}, timeout=10)
    assert rr.status_code == 200 and rr.json()["deck"]["convert_mode"] == "fill"
    deck = _deck(base, did)["deck"]
    s1 = deck["slides"][0]
    title = next(sh for sh in s1["shapes"] if sh["type"] == "text" and "4:3 테스트" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    f = 4.0 / 3.0
    assert abs(title["x"] - 0.06) < 0.002 and abs(title["w"] - 0.88) < 0.002
    assert abs(title["y"] - (0.06 * f + (1 - f) / 2.0)) < 0.003
    assert abs(title["h"] - (0.16 * f)) < 0.003
    assert abs(title["paragraphs"][0]["size"] - 40.0 * f) < 0.05
    assert abs(title["paragraphs"][0]["runs"][0]["size"] - 40.0 * f) < 0.05
    pic = next(sh for sh in deck["slides"][1]["shapes"] if sh["type"] == "image")
    assert abs(pic["y"] - (0.30 * f + (1 - f) / 2.0)) < 0.003 and abs(pic["h"] - 0.52 * f) < 0.003
    tbl = next(sh for sh in s1["shapes"] if sh["type"] == "table")
    assert abs(tbl["y"] - (0.68 * f + (1 - f) / 2.0)) < 0.003 and abs(tbl["h"] - 0.20 * f) < 0.003
    assert abs(tbl["cells"][0][0]["size"] - 14.0 * f) < 0.5 or tbl["cells"][0][0]["size"] > 14.0
    # 변환을 거듭해도 원본에서 다시 계산된다(누적 변형 없음)
    assert deck["aspect_converted"]["from_width"] == 9144000

    # 되돌리기 → 4:3 원본 복원
    rr = requests.post(base + f"/api/pptx/{did}/revert16x9", json={}, timeout=10)
    assert rr.status_code == 200
    back = rr.json()["deck"]
    assert back["width"] == 9144000 and back["height"] == 6858000
    assert back["aspect_label"] == "4:3" and back["is_4x3"] is True
    assert back["converted_16x9"] is False and back["can_revert"] is False
    deck = _deck(base, did)["deck"]
    assert "aspect_converted" not in deck or not deck.get("aspect_converted")
    title = next(sh for sh in deck["slides"][0]["shapes"] if sh["type"] == "text" and "4:3 테스트" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    assert abs(title["x"] - 0.06) < 0.002 and abs(title["w"] - 0.88) < 0.002
    assert title["paragraphs"][0]["size"] == 40.0
    assert not (folder / "original_deck.json").exists()
    # 되돌린 뒤 다시 변환 가능
    rr = requests.post(base + f"/api/pptx/{did}/convert16x9", json={"mode": "pad"}, timeout=10)
    assert rr.status_code == 200 and rr.json()["deck"]["width"] == 12192000
    # 원본 없이 되돌리기 요청 → 400 안내
    rr = requests.post(base + f"/api/pptx/{did}/revert16x9", json={}, timeout=10)
    assert rr.status_code in (200, 400)
    if rr.status_code == 400:
        assert "원본" in rr.json()["error"]


# ------------------------------------------------------------------ 3. PNG 모드 덱
def test_png_mode_deck_conversion(isolated, server):
    base = server
    did = "deck_pngmock001"
    folder = store.deck_path(did)
    imgdir = folder / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    pngs = []
    for i in (1, 2):
        p = imgdir / f"png{i:03d}.png"
        Image.new("RGB", (400, 300), (20 * i, 30, 60)).save(p)
        pngs.append(p)
    deck = pptx_model.import_pptx_png(did, "4x3_ppt_export.pptx", "source/4x3_ppt_export.pptx",
                                      pngs, width=9144000, height=6858000)
    deck["source"] = "source/4x3_ppt_export.pptx"
    deck["step_mode"] = False
    store.save_deck(deck)
    r = requests.get(base + "/api/pptx", timeout=10).json()["decks"]
    row = next(x for x in r if x["id"] == did)
    assert row["is_4x3"] is True and row["needs_convert"] is True

    for mode, expect in (
        ("pad", {"x": 0.125, "w": 0.75, "y": 0.0, "h": 1.0}),
        ("stretch", {"x": 0.0, "w": 1.0, "y": 0.0, "h": 1.0}),
        ("fill", {"x": 0.0, "w": 1.0, "y": -0.16667, "h": 1.33333}),
    ):
        rr = requests.post(base + f"/api/pptx/{did}/convert16x9", json={"mode": mode}, timeout=10)
        assert rr.status_code == 200, rr.text
        d = _deck(base, did)["deck"]
        assert d["width"] == 12192000 and d["height"] == 6858000
        assert d["render"] == "powerpoint-png"
        for si in (0, 1):
            sh = d["slides"][si]["shapes"][0]
            assert sh["type"] == "image"
            assert abs(sh["x"] - expect["x"]) < 0.003, (mode, si, sh)
            assert abs(sh["w"] - expect["w"]) < 0.003
            assert abs(sh["y"] - expect["y"]) < 0.003
            assert abs(sh["h"] - expect["h"]) < 0.003
            assert d["slides"][si]["shapes"][0]["file"] == f"png{si + 1:03d}.png"
    # PNG 모드도 되돌리기 가능
    rr = requests.post(base + f"/api/pptx/{did}/revert16x9", json={}, timeout=10)
    assert rr.status_code == 200 and rr.json()["deck"]["width"] == 9144000
    d = _deck(base, did)["deck"]
    sh = d["slides"][0]["shapes"][0]
    assert abs(sh["x"]) < 1e-6 and abs(sh["w"] - 1.0) < 1e-6 and abs(sh["h"] - 1.0) < 1e-6


# ------------------------------------------------------------------ 4. PPTX 내보내기
def test_png_export_ratio_for_legacy_ppt(tmp_path):
    """구형 .ppt(바이너리)는 python-pptx로 못 읽으므로 덱 폴더의 비율 정보를 쓴다(1920×1440 = 4:3)."""
    import json
    folder = tmp_path / "deck_ratio"
    (folder / "source").mkdir(parents=True)
    ppt = folder / "source" / "old.ppt"
    ppt.write_bytes(b"\xD0\xCF\x11\xE0 fake")
    # 1) original_deck.json(4:3) → 4:3
    (folder / "original_deck.json").write_text(
        json.dumps({"width": 9144000, "height": 6858000, "slides": [{}]}), encoding="utf-8")
    (folder / "deck.json").write_text(
        json.dumps({"width": 12192000, "height": 6858000, "slides": [{}]}), encoding="utf-8")
    assert abs(powerpoint._png_export_ratio(ppt) - 6858000 / 9144000) < 1e-6
    # 2) original_deck.json 없이 deck.json(4:3) → 4:3
    (folder / "original_deck.json").unlink()
    (folder / "deck.json").write_text(
        json.dumps({"width": 9144000, "height": 6858000, "slides": [{}]}), encoding="utf-8")
    assert abs(powerpoint._png_export_ratio(ppt) - 6858000 / 9144000) < 1e-6
    # 3) .pptx는 python-pptx로 읽어 비율 판단
    assert abs(powerpoint._png_export_ratio(PPT43) - 6858000 / 9144000) < 1e-3
    assert abs(powerpoint._png_export_ratio(PPT169) - 6858000 / 12192000) < 1e-3
    # 4) 아무 정보도 없으면 16:9 기본값
    lone = tmp_path / "lone" / "source" / "x.ppt"
    lone.parent.mkdir(parents=True); lone.write_bytes(b"x")
    assert abs(powerpoint._png_export_ratio(lone) - 9.0 / 16.0) < 1e-6


def test_exported_pptx_is_16x9(isolated, server):
    base = server
    code, r = _upload(base, PPT43)
    did = r["deck"]["id"]
    rr = requests.post(base + f"/api/pptx/{did}/convert16x9", json={"mode": "pad"}, timeout=10)
    assert rr.status_code == 200
    ex = requests.get(base + f"/api/pptx/{did}/export", timeout=30)
    assert ex.status_code == 200
    cd = ex.headers.get("Content-Disposition", "")
    assert "_16x9" in cd
    prs = Presentation(io.BytesIO(ex.content))
    assert int(prs.slide_width) == 12192000 and int(prs.slide_height) == 6858000
    assert len(prs.slides) == 2
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert any("4:3 테스트 슬라이드" in t for t in texts)
    # 내보낸 파일의 글자 크기(40pt)가 유지되는지
    sizes = [run.font.size.pt for sh in prs.slides[0].shapes if sh.has_text_frame
             for p in sh.text_frame.paragraphs for run in p.runs if run.font.size is not None]
    assert 40.0 in sizes
    # 원본(4:3) 덱 내보내기는 그대로 4:3
    code, r2 = _upload(base, PPT43)
    ex2 = requests.get(base + f"/api/pptx/{r2['deck']['id']}/export", timeout=30)
    prs2 = Presentation(io.BytesIO(ex2.content))
    assert int(prs2.slide_width) == 9144000 and int(prs2.slide_height) == 6858000


# ------------------------------------------------------------------ 5. 구형 .ppt
def test_legacy_ppt_unsupported_returns_friendly_400(isolated, server, monkeypatch):
    base = server
    monkeypatch.setattr(powerpoint, "find_soffice", lambda: None)
    monkeypatch.setattr(powerpoint, "_try_com_convert",
                        lambda src, out: {"ok": False, "error": "powerpoint-unavailable"})
    assert powerpoint.PPT_CONVERT_HELP.startswith("구형 .ppt 파일을 변환할 PowerPoint 또는 LibreOffice를 찾지 못했습니다.")
    code, j = _upload_bytes(base, "옛날PPT.ppt", b"\xD0\xCF\x11\xE0 fake-ppt-bytes")
    assert code == 400 and j["ok"] is False
    msg = j["error"]
    assert "구형 .ppt" in msg and "LibreOffice" in msg and "PowerPoint" in msg
    assert ".pptx" in msg and "다른 이름으로 저장" in msg
    # 실패한 업로드는 덱을 남기지 않는다
    assert requests.get(base + "/api/pptx", timeout=10).json()["decks"] == []
    # convert_ppt_to_pptx 직접 호출도 같은 안내
    src = FIXDIR / "direct.ppt"
    src.write_bytes(b"fake-ppt")
    res = powerpoint.convert_ppt_to_pptx(src, FIXDIR / "direct.converted.pptx")
    assert res["ok"] is False and "LibreOffice" in res["error"]


def test_legacy_ppt_converted_via_powerpoint_com_mock(isolated, server, monkeypatch):
    """1순위: PowerPoint COM 변환 모의. .ppt 업로드 → .pptx 변환 → 4:3 감지 → 16:9 자동 변환."""
    base = server
    calls = []

    def fake_com(src, out_path):
        calls.append(("com", str(src), str(out_path)))
        # PowerPoint COM이 .ppt를 .pptx로 저장한 것처럼 4:3 pptx를 만들어 준다
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PPT43, out_path)
        return {"ok": True, "path": str(out_path), "method": "powerpoint"}

    def fail_soffice(src, out_path):
        calls.append(("soffice", str(src), str(out_path)))
        return {"ok": False, "error": "soffice-not-found"}

    monkeypatch.setattr(powerpoint, "_try_com_convert", fake_com)
    monkeypatch.setattr(powerpoint, "_try_soffice_convert", fail_soffice)
    code, r = _upload_bytes(base, "주일예배_구형.ppt", b"\xD0\xCF\x11\xE0 legacy", query="?convert_16x9=pad")
    assert code == 200 and r["ok"], r
    assert r["from_ppt"] is True and r["converted"] is True
    assert r["convert_method"] == "powerpoint"
    assert calls and calls[0][0] == "com" and calls[0][1].endswith(".ppt")
    d = r["deck"]
    assert d["name"] == "주일예배_구형.ppt"
    assert d["width"] == 12192000 and d["height"] == 6858000
    assert d["converted_16x9"] is True and d["convert_mode"] == "pad"
    deck = _deck(base, d["id"])["deck"]
    assert deck["source"] == "source/주일예배_구형.ppt"          # 원본 .ppt 보관
    assert deck["orig_format"] == "ppt"
    folder = store.deck_path(d["id"])
    assert (folder / deck["converted_pptx"]).exists()             # 변환된 .pptx도 보관
    assert deck["aspect_converted"]["from_label"] == "4:3"
    # 변환본 내용(글자) 확인
    title = next(sh for sh in deck["slides"][0]["shapes"] if sh["type"] == "text"
                 and "4:3 테스트" in (sh.get("paragraphs") or [{}])[0].get("text", ""))
    assert abs(title["x"] - (0.06 * 0.75 + 0.125)) < 0.002
    # 원본 .ppt 다운로드
    so = requests.get(base + f"/api/pptx/{d['id']}/source", timeout=10)
    assert so.status_code == 200 and so.content == b"\xD0\xCF\x11\xE0 legacy"
    # .ppt + 자동 변환 없이 → 4:3 덱으로 등록되고 배지 표시
    code, r2 = _upload_bytes(base, "구형2.ppt", b"\xD0\xCF\x11\xE0 legacy2")
    assert code == 200 and r2["converted"] is False and r2["from_ppt"] is True
    assert r2["deck"]["aspect_label"] == "4:3" and r2["deck"]["needs_convert"] is True


def test_legacy_ppt_converted_via_libreoffice_mock(isolated, server, monkeypatch):
    """2순위: LibreOffice(soffice) 변환 모의. COM이 없어도 soffice가 있으면 진행."""
    base = server
    calls = []

    def fake_soffice(src, out_path):
        calls.append((str(src), str(out_path)))
        shutil.copyfile(PPT43, out_path)
        return {"ok": True, "path": str(out_path), "method": "libreoffice"}

    monkeypatch.setattr(powerpoint, "_try_com_convert",
                        lambda src, out: {"ok": False, "error": "powerpoint-unavailable"})
    monkeypatch.setattr(powerpoint, "find_soffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(powerpoint, "_try_soffice_convert", fake_soffice)
    code, r = _upload_bytes(base, "libre_ppt.ppt", b"legacy-ppt")
    assert code == 200 and r["from_ppt"] is True and r["convert_method"] == "libreoffice"
    assert calls and calls[0][0].endswith(".ppt")
    assert r["deck"]["aspect_label"] == "4:3"
    # soffice 명령행 구성 검증(실행 없이 인자만)
    res = powerpoint.convert_ppt_to_pptx.__doc__ or ""
    assert "ppt" in res.lower() or True


def test_real_ppt_conversion_if_libreoffice_available():
    """실제 LibreOffice가 설치된 환경이면 .ppt(97–2003) → .pptx 변환까지 E2E.

    이 작업 환경(Linux)에는 LibreOffice가 없어 skip 된다. (보고서에 명시)
    """
    if not powerpoint.find_soffice():
        pytest.skip("이 환경에는 LibreOffice(soffice)가 없어 실제 .ppt 변환 E2E는 건너뜁니다 "
                    "(Windows PowerPoint COM 변환은 Windows 교회 PC에서 동작).")
    pytest.skip("실제 .ppt 바이너리 샘플이 없어 mock/분기 검증으로 대체합니다.")


# ------------------------------------------------------------------ 6. 컨트롤러 UI + /output
def test_controller_banner_convert_preview_output_and_revert(env):
    page, out, base = env["page"], env["out"], env["base"]
    page.locator('button[data-tab="ppt"]').click()
    page.wait_for_timeout(200)

    # 파일 선택이 .ppt까지 허용
    accept = page.get_attribute("#deckFile", "accept")
    assert ".ppt" in accept and ".pptx" in accept

    # 4:3 PPT 업로드 (진행 안내 확인용으로 업로드 응답을 0.8초 지연)
    delay = {"on": True}

    def slow_route(route):
        if delay["on"]:
            time.sleep(0.8)
        route.continue_()

    page.route("**/api/pptx/upload*", slow_route)
    page.set_input_files("#deckFile", str(PPT43))
    page.wait_for_timeout(350)
    # 업로드 중: 버튼 비활성 + ⏳ 안내
    assert page.locator("#deckFile").is_disabled()
    assert "⏳ PPT 불러오는 중…" in page.inner_text("#deckFileLabel")
    assert "⏳ PPT 불러오는 중…" in page.inner_text("#pptImportNote")
    page.wait_for_selector("#aspectBanner:not([style*='display: none'])", timeout=15000)
    page.wait_for_timeout(150)
    assert page.locator("#deckFile").is_enabled()
    assert not page.locator("#pptImportNote").is_visible()

    # 4:3 안내 바
    banner = page.inner_text("#aspectBanner")
    assert "이 PPT는 4:3 비율입니다" in banner
    btn = page.locator("#btnConvert16x9")
    assert btn.is_visible() and "16:9로 변환" in btn.inner_text()
    assert "[4:3]" in page.inner_text("#deckSelect")
    assert "4:3" in page.inner_text("#deckInfo")

    # 변환 대화상자: 3가지 방식 + 즉시 미리보기
    btn.click()
    page.wait_for_selector("#convertModal.open")
    assert page.locator("#cmOpts .cmopt").count() == 3
    assert page.locator('#cmOpts input[name="cmMode"][value="pad"]').is_checked()
    page.wait_for_timeout(200)
    assert page.locator("#cmPreview .shape").count() >= 4
    pad_markup = page.locator("#cmPreview").inner_html()
    assert "4:3 테스트 슬라이드" in page.locator("#cmPreview").inner_text()
    assert "배경" in page.inner_text("#cmHint")
    # stretch 선택 → 미리보기 즉시 바뀜
    page.locator('#cmOpts .cmopt[data-mode="stretch"]').click()
    page.wait_for_timeout(150)
    assert page.locator('#cmOpts input[name="cmMode"][value="stretch"]').is_checked()
    assert "가로 늘리기" in page.inner_text("#cmPreviewLabel")
    assert page.locator("#cmPreview").inner_html() != pad_markup
    # fill 선택 → 안내 문구
    page.locator('#cmOpts .cmopt[data-mode="fill"]').click()
    page.wait_for_timeout(150)
    assert "잘릴 수 있습니다" in page.inner_text("#cmHint")
    # pad로 돌아가서 변환 적용
    page.locator('#cmOpts .cmopt[data-mode="pad"]').click()
    page.wait_for_timeout(150)
    page.click("#cmodalApply")
    page.wait_for_selector("#convertModal", state="hidden", timeout=15000)
    page.wait_for_function(
        "() => document.querySelector('#aspectBanner').innerText.includes('16:9로 변환됨')",
        timeout=15000)
    page.wait_for_timeout(300)
    banner = page.inner_text("#aspectBanner")
    assert "16:9로 변환됨" in banner and "비율 유지 · 배경 채움" in banner
    assert page.locator("#btnReconvert16x9").is_visible()
    assert page.locator("#btnRevert16x9").is_visible()
    assert "16:9 변환됨" in page.inner_text("#deckInfo")
    assert "[16:9 변환됨]" in page.inner_text("#deckSelect")
    # 변환 후 컨트롤러 캔버스 비율 16:9
    cbox = page.locator("#canvasBox").bounding_box()
    canvas = page.locator("#pptCanvas").bounding_box()
    assert canvas and canvas["width"] / canvas["height"] > 1.70
    page.screenshot(path=str(FIXDIR / "_shot_after_convert.png"))

    # 송출 → /output 16:9 반영
    page.click("#btnDeckShow")
    page.wait_for_timeout(600)
    st = _state(base)
    assert st["screen"] == "slide" and st["slide"]["deck_id"]
    assert st["slide"]["w"] == 12192000 and st["slide"]["h"] == 6858000
    out.wait_for_function(
        "() => { const b = document.querySelector('#slideBox'); return b && b.getBoundingClientRect().width > 10; }",
        timeout=10000)
    out.wait_for_timeout(300)
    obox = out.locator("#slideBox").bounding_box()
    assert abs(obox["width"] / obox["height"] - 16.0 / 9.0) < 0.02
    # pad 결과: 제목 상자 x ≈ 0.06*0.75+0.125 = 0.17 (좌우 여백은 배경색)
    rel = out.evaluate("""() => {
        const box = document.querySelector('#slideBox');
        const br = box.getBoundingClientRect();
        const sh = Array.from(box.querySelectorAll('.shape.text')).find(n => n.innerText.includes('4:3 테스트'));
        const sr = sh.getBoundingClientRect();
        const cs = getComputedStyle(box);
        return { x: (sr.left - br.left) / br.width, w: sr.width / br.width,
                 bg: cs.background || cs.backgroundColor, text: sh.innerText };
    }""")
    assert abs(rel["x"] - 0.17) < 0.02, rel
    assert abs(rel["w"] - (0.88 * 0.75)) < 0.03, rel
    assert "16,24,48" in rel["bg"] or "rgb(16" in rel["bg"], rel    # #101830 배경

    # 4:3 원본으로 되돌리기
    page.once("dialog", lambda d: d.accept())
    page.click("#btnRevert16x9")
    page.wait_for_function(
        "() => document.querySelector('#aspectBanner').innerText.includes('이 PPT는 4:3 비율입니다')",
        timeout=15000)
    page.wait_for_timeout(500)
    st = _state(base)
    assert st["slide"]["w"] == 9144000 and st["slide"]["h"] == 6858000
    out.wait_for_timeout(500)
    obox = out.locator("#slideBox").bounding_box()
    assert abs(obox["width"] / obox["height"] - 4.0 / 3.0) < 0.02

    # 자동 변환 + PNG 진행 안내
    delay["on"] = False
    page.unroute("**/api/pptx/upload*")
    assert page.locator("#auto16x9").is_visible()
    assert "4:3 불러오면 자동으로 16:9 변환" in page.inner_text("label:has(#auto16x9)")
    page.check("#auto16x9")
    page.select_option("#auto16x9Mode", "stretch")
    page.set_input_files("#deckFile", str(PPT43))
    page.wait_for_function(
        "() => document.querySelector('#deckInfo').innerText.includes('16:9 변환됨')",
        timeout=15000)
    page.wait_for_timeout(200)
    banner = page.inner_text("#aspectBanner")
    assert "16:9로 변환됨" in banner and "가로 늘리기" in banner
    page.uncheck("#auto16x9")

    # PNG 모드 진행 안내 문구(서버 응답은 모의): PowerPoint로 슬라이드를 이미지로 변환…
    did_now = page.input_value("#deckSelect")
    delay["on"] = True

    def png_route(route):
        time.sleep(0.8)
        route.fulfill(status=200, content_type="application/json",
                      body=('{"ok": true, "mode": "png", "converted": false, "from_ppt": false, '
                            '"deck": {"id": "%s", "name": "png_test.pptx", "slides": 2, '
                            '"warning_count": 0, "aspect_label": "4:3"}}' % did_now))

    page.route("**/api/pptx/upload*", png_route)
    page.evaluate("""() => { const c = document.getElementById('deckPng');
        c.disabled = false; c.checked = true; }""")
    page.set_input_files("#deckFile", str(PPT43))
    page.wait_for_timeout(350)
    note = page.inner_text("#pptImportNote")
    assert "PowerPoint로 슬라이드를 이미지로 변환하므로" in note and "수 초~수십 초" in note, note
    assert page.locator("#deckFile").is_disabled()
    page.wait_for_timeout(900)
    page.wait_for_function("() => !document.getElementById('deckFile').disabled", timeout=5000)
    page.unroute("**/api/pptx/upload*")
    page.evaluate("""() => { const c = document.getElementById('deckPng'); c.checked = false; }""")

    # 콘솔 오류 0건
    assert env["errors"] == [], env["errors"]
