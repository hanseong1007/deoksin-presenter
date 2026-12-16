"""PPTX 가져오기·내보내기·PowerPoint PNG 보조 경로 회귀 시험 (pytest).

실행: work/deoksin-presenter 에서 `python3 -m pytest tests/test_pptx_import.py -q`
"""
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="presenter-pptx-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import powerpoint, pptx_model, store  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TORTURE = FIXTURES / "torture.pptx"
SAMPLE = ROOT / "samples" / "주일예배_예시.pptx"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PRESENTER_DATA", str(tmp_path))
    monkeypatch.setattr(store, "_LIB", None)
    monkeypatch.setattr(store, "data_dir", lambda: (tmp_path.mkdir(parents=True, exist_ok=True) or tmp_path))
    monkeypatch.setattr(store, "_LIB", None)
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))
    yield tmp_path
    monkeypatch.setattr(store, "_LIB", None)


@pytest.fixture()
def client(isolated):
    presenter_app.APP.config["TESTING"] = True
    with presenter_app.APP.test_client() as c:
        yield c


def _folder(tmp_path):
    folder = tmp_path / "deck_imp"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture(scope="module")
def torture_deck():
    d = Path(tempfile.mkdtemp(prefix="presenter-imp-"))
    deck = pptx_model.import_pptx(TORTURE, "deck_torture", d)
    return deck


# ------------------------------------------------------------------ 가져오기 품질
def test_slide_size_4_3(torture_deck):
    assert torture_deck["width"] == 9144000
    assert torture_deck["height"] == 6858000
    assert len(torture_deck["slides"]) == 7
    assert torture_deck["warnings"] == []


def test_placeholder_inherits_layout_geometry_and_master_text_style(torture_deck):
    s1 = torture_deck["slides"][0]
    assert len(s1["shapes"]) == 2
    title, body = s1["shapes"]
    # 슬라이드 XML에 xfrm 이 없어도 레이아웃 자리표시자 위치(0.05, 0.04, 0.9, 0.167)를 물려받는다
    assert abs(title["x"] - 0.05) < 0.002 and abs(title["y"] - 0.04) < 0.01
    assert abs(title["w"] - 0.9) < 0.01
    # 마스터 제목 스타일 44pt, 본문 32pt(1단계) / 28pt(2단계), 글머리표 · marL 상속
    assert title["paragraphs"][0]["size"] == 44.0
    assert title["paragraphs"][0]["align"] == "center"
    assert body["paragraphs"][0]["size"] == 32.0
    assert body["paragraphs"][0]["bullet"] == {"char": "•"}
    assert body["paragraphs"][1]["size"] == 32.0
    assert body["paragraphs"][2]["size"] == 28.0
    assert body["paragraphs"][2]["bullet"] == {"char": "–"}
    assert body["paragraphs"][0]["marL"] > 10
    # 자리표시자 자동 줄맞춤 단계(2번째 줄부터 한 컷씩)
    assert s1["steps_auto"] is True and len(s1["steps"]) == 2


def test_theme_colors_and_lum_modifiers(torture_deck):
    s2 = torture_deck["slides"][1]
    texts = [sh for sh in s2["shapes"] if sh["type"] == "text"]
    assert texts[0]["paragraphs"][0]["color"] == "#4F81BD"          # accent1
    # accent2 C0504D → lumMod 60% + lumOff 40% → 밝은 살구색 계열 (흰색·검정 폴백이 아니다)
    c = texts[1]["paragraphs"][0]["color"]
    assert c not in (None, "#FFFFFF", "#000000", "#C0504D")
    assert c.startswith("#") and len(c) == 7
    box = [sh for sh in s2["shapes"] if sh.get("fill") == "#9BBB59"]
    assert box, "테마 채우기(accent3)가 상자에 반영되어야 한다"
    b = box[0]
    assert b["line"] == "#202020" and abs(b["line_width"] - 2.25) < 0.01
    # 상자 안 글자는 fontRef 색(배경1 = 흰색)
    assert b["paragraphs"][0]["color"] == "#FFFFFF"
    assert b["paragraphs"][0]["bold"] is True


def test_decoration_shapes_gradient_rotation_line_and_group_scale(torture_deck):
    s3 = torture_deck["slides"][2]
    kinds = [sh["type"] for sh in s3["shapes"]]
    # 색 막대(글자 없는 꾸밈 도형), 둥근 상자, 그라데이션 원, 연결선, 그룹 자식 2개
    assert kinds.count("shape") == 1 and kinds.count("line") == 1
    bar = next(sh for sh in s3["shapes"] if sh["type"] == "shape")
    assert bar["fill"] == "#FFC247" and bar["line"] is None
    rnd = next(sh for sh in s3["shapes"] if sh.get("shape") == "roundRect")
    assert abs(rnd["rot"] - 8.0) < 0.01
    assert rnd.get("radius_pt", 0) > 0
    ell = next(sh for sh in s3["shapes"] if sh.get("shape") == "ellipse")
    assert ell.get("fill_grad") and len(ell["fill_grad"]["stops"]) >= 2
    line = next(sh for sh in s3["shapes"] if sh["type"] == "line")
    assert line["line"] == "#FFC247" and abs(line["line_width"] - 3.0) < 0.01
    grouped = [sh for sh in s3["shapes"] if sh.get("grp_ids")]
    assert len(grouped) == 2
    # 그룹 ext 를 1.5배로 늘렸으므로 자식 상자 폭도 원래 1.6in × 1.5 = 2.4in (10in 중 0.24)
    gbox = next(sh for sh in grouped if sh["type"] == "text")
    assert abs(gbox["w"] - 0.24) < 0.01
    assert all(sh.get("grp_ids") for sh in grouped)


def test_table_merges_cell_fills_and_font_sizes(torture_deck):
    s4 = torture_deck["slides"][3]
    tbl = next(sh for sh in s4["shapes"] if sh["type"] == "table")
    assert len(tbl["cells"]) == 3 and len(tbl["cols"]) == 3
    hdr = tbl["cells"][0]
    assert hdr[0]["text"] == "주일 예배 순서" and hdr[0]["colspan"] == 2
    assert hdr[1]["skip"] is True
    assert hdr[0]["fill"] == "#1F3B74" and hdr[0]["size"] == 20.0
    assert hdr[0]["color"] == "#FFFFFF"
    body = tbl["cells"][1]
    assert [c["text"] for c in body] == ["찬송", "다같이", "11:05"]
    assert body[0]["size"] == 16.0 and body[0]["fill"] is None
    assert tbl["rows"][0][0] == "주일 예배 순서"


def test_picture_crop_rotation_and_blipfill(torture_deck):
    s5 = torture_deck["slides"][4]
    imgs = [sh for sh in s5["shapes"] if sh["type"] == "image"]
    assert len(imgs) == 2
    assert abs(imgs[0]["crop"][0] - 0.25) < 0.001 and abs(imgs[0]["crop"][2] - 0.10) < 0.001
    assert abs(imgs[0]["crop"][1] - 0.05) < 0.001
    assert imgs[1]["rot"] == 12.0
    assert all(sh["src"].startswith("/pptx/image/deck_torture/") for sh in imgs)
    oval = next(sh for sh in s5["shapes"] if sh["type"] == "shape" and sh.get("shape") == "ellipse")
    assert oval.get("fill_image", "").startswith("/pptx/image/deck_torture/")
    assert oval["line"] == "#FFC247"


def test_text_runs_line_spacing_margins_autofit_bullets(torture_deck):
    s6 = torture_deck["slides"][5]
    tb = [sh for sh in s6["shapes"] if sh["type"] == "text"][0]
    p0 = tb["paragraphs"][0]
    # 한 문단 안의 여러 조각(run): 크기·색·굵기 각각 유지
    assert [r["text"] for r in p0["runs"]] == ["붉은 글자 ", "검은 글자"]
    assert p0["runs"][0]["color"] == "#C02020" and p0["runs"][0]["bold"] is True
    assert p0["runs"][1]["color"] == "#101010" and abs(p0["runs"][1]["size"] - 28 * 0.65) < 0.1
    # normAutofit fontScale 65% · lnSpcReduction 20% 가 적용된다
    assert abs(tb["font_scale"] - 0.65) < 0.001
    assert tb["autofit"] == "norm"
    assert tb["valign"] == "bottom"
    assert tb["insets"][0] == 28.8 and tb["insets"][1] == 14.4
    # 줄 간격: 150% × 1.2 × (1-0.2) = 1.44
    assert abs(p0["line_height"] - 1.44) < 0.03
    assert p0["align"] == "center"
    p1, p2 = tb["paragraphs"][1], tb["paragraphs"][2]
    assert p1["bullet"] == {"char": "★"} and p1["marL"] > 20
    assert p2["bullet"]["auto"] == "arabicPeriod" and p2["bullet"]["start"] == 3
    assert p2["align"] == "right"
    tb2 = [sh for sh in s6["shapes"] if sh["type"] == "text"][1]
    assert tb2["autofit"] == "spAuto"
    assert tb2["paragraphs"][0]["align"] == "justify"


def test_gradient_background_and_vertical_text(torture_deck):
    s7 = torture_deck["slides"][6]
    assert s7.get("bg_grad") and len(s7["bg_grad"]["stops"]) == 2
    vt = s7["shapes"][0]
    assert vt["vert"] == "eaVert"


def test_custom_slide_size_and_broken_elements_do_not_abort(tmp_path, monkeypatch):
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation()
    prs.slide_width = Emu(14000000)
    prs.slide_height = Emu(7000000)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_textbox(Emu(500000), Emu(500000), Emu(4000000), Emu(1000000)).text_frame.text = "가"
    s.shapes.add_textbox(Emu(500000), Emu(2000000), Emu(4000000), Emu(1000000)).text_frame.text = "나"
    f = tmp_path / "custom.pptx"
    prs.save(str(f))
    folder = _folder(tmp_path)
    deck = pptx_model.import_pptx(f, "deck_custom", folder)
    assert (deck["width"], deck["height"]) == (14000000, 7000000)
    assert abs(deck["slides"][0]["shapes"][0]["h"] - 1000000 / 7000000) < 0.001

    # 한 도형 변환에서 예외가 나도 나머지 도형·슬라이드는 살아남는다
    orig = pptx_model._convert_sp
    calls = {"n": 0}

    def flaky(el, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return orig(el, *a, **kw)

    d2 = tmp_path / "deck_flaky"
    d2.mkdir(exist_ok=True)
    monkeypatch.setattr(pptx_model, "_convert_sp", flaky)
    deck2 = pptx_model.import_pptx(f, "deck_flaky", d2)
    assert len(deck2["slides"]) == 1
    assert [sh["paragraphs"][0]["text"] for sh in deck2["slides"][0]["shapes"]] == ["나"]
    assert any("boom" in w for w in deck2["warnings"])


def test_broken_pptx_gives_friendly_error(tmp_path):
    bad = tmp_path / "broken.pptx"
    bad.write_bytes(b"not a zip at all")
    with pytest.raises(ValueError) as ei:
        pptx_model.import_pptx(bad, "deck_bad", _folder(tmp_path))
    assert ".pptx" in str(ei.value)
    # 슬라이드가 하나도 없는 zip 은 실패해도 이상하지 않게 ValueError
    z = tmp_path / "empty.pptx"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(Exception):
        pptx_model.import_pptx(z, "deck_empty", _folder(tmp_path))


def test_torture_deck_export_roundtrip(tmp_path, torture_deck):
    folder = store.deck_path("deck_torture")
    folder.mkdir(parents=True, exist_ok=True)
    deck = pptx_model.import_pptx(TORTURE, "deck_torture", folder)
    out = tmp_path / "out.pptx"
    pptx_model.export_pptx(deck, out)
    from pptx import Presentation
    prs = Presentation(str(out))
    assert len(prs.slides) == 7
    assert (prs.slide_width, prs.slide_height) == (9144000, 6858000)
    texts = "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes
                      if getattr(sh, "has_text_frame", False) and sh.has_text_frame)
    assert "자리표시자 제목" in texts and "붉은 글자" in texts
    kinds = {sh.shape_type for s in prs.slides for sh in s.shapes}
    # 표·그림·자동 도형·연결선까지 다시 내보내진다
    assert any("TABLE" in str(k) for k in kinds)
    assert any("PICTURE" in str(k) for k in kinds)
    assert any("AUTO_SHAPE" in str(k) for k in kinds)
    assert any("LINE" in str(k) for k in kinds)


# ------------------------------------------------------------------ API: 업로드·오류·PNG 경로
def test_upload_api_ok_and_error(client):
    with open(TORTURE, "rb") as f:
        r = client.post("/api/pptx/upload", data={"file": (io.BytesIO(f.read()), "torture.pptx")},
                        content_type="multipart/form-data")
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] is True
    assert j["deck"]["slides"] == 7 and j["deck"]["warning_count"] == 0

    r2 = client.post("/api/pptx/upload", data={"file": (io.BytesIO(b"broken"), "broken.pptx")},
                     content_type="multipart/form-data")
    assert r2.status_code == 400
    assert "PPT를 읽지 못했습니다" in r2.get_json()["error"]

    r3 = client.post("/api/pptx/upload", data={"file": (io.BytesIO(b"x"), "old.ppt")},
                     content_type="multipart/form-data")
    assert r3.status_code == 400 and ".pptx" in r3.get_json()["error"]


def _fake_pngs(out_dir, n):
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for i in range(1, n + 1):
        p = out_dir / f"slide{i:03d}.png"
        Image.new("RGB", (320, 180), (20 * i, 40, 80)).save(p)
        files.append(str(p))
    return {"ok": True, "files": files, "width": 1920, "height": 1080}


def test_upload_render_png_uses_com_and_keeps_notes_audio_basics(client, monkeypatch):
    calls = {}

    def fake_export(src, out_dir, width=1920):
        calls["src"] = str(src)
        calls["width"] = width
        return _fake_pngs(Path(out_dir), 7)

    monkeypatch.setattr(powerpoint, "export_png", fake_export)
    with open(TORTURE, "rb") as f:
        r = client.post("/api/pptx/upload?render=png",
                        data={"file": (io.BytesIO(f.read()), "torture.pptx")},
                        content_type="multipart/form-data")
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] is True and j["mode"] == "png"
    deck = store.load_deck(j["deck"]["id"])
    assert deck["render"] == "powerpoint-png"
    assert deck["step_mode"] is False
    assert len(deck["slides"]) == 7
    for i, s in enumerate(deck["slides"]):
        assert len(s["shapes"]) == 1 and s["shapes"][0]["type"] == "image"
        assert s["shapes"][0]["w"] == 1.0 and s["shapes"][0]["h"] == 1.0
        assert s["shapes"][0]["src"].endswith(f"png{i + 1:03d}.png")
        assert (store.deck_path(deck["id"]) / "images" / f"png{i + 1:03d}.png").exists()
        # 원래 슬라이드 메모는 유지된다
        assert "notes" in s
    assert calls["src"].endswith("torture.pptx")

    # 다시 PNG로 가져오기 (이미 등록한 덱)
    monkeypatch.setattr(powerpoint, "export_png",
                        lambda src, out, width=1920: _fake_pngs(Path(out), 7))
    r2 = client.post(f"/api/pptx/{deck['id']}/render-png", json={})
    j2 = r2.get_json()
    assert r2.status_code == 200 and j2["ok"] is True
    assert store.load_deck(deck["id"])["render"] == "powerpoint-png"


def test_upload_render_png_failure_message(client, monkeypatch):
    monkeypatch.setattr(powerpoint, "export_png",
                        lambda src, out, width=1920: {"ok": False, "error": "PowerPoint가 설치되어 있지 않습니다."})
    with open(TORTURE, "rb") as f:
        r = client.post("/api/pptx/upload?render=png",
                        data={"file": (io.BytesIO(f.read()), "torture.pptx")},
                        content_type="multipart/form-data")
    assert r.status_code == 400
    assert "PowerPoint PNG 가져오기 실패" in r.get_json()["error"]
    assert "설치되어 있지 않습니다" in r.get_json()["error"]


def test_export_png_non_windows_message(monkeypatch, tmp_path):
    assert os.name != "nt"
    res = powerpoint.export_png(ROOT / "samples" / "주일예배_예시.pptx", tmp_path / "png")
    assert res["ok"] is False and "Windows" in res["error"]


def test_sliderender_has_new_features():
    js = (ROOT / "static" / "js" / "sliderender.js").read_text(encoding="utf-8")
    for token in ("autoFit", "roundRect", "linear-gradient", "line-deco", "rowSpan",
                  "colSpan", "fontStack", "writingMode", "Malgun Gothic"):
        assert token in js, token
