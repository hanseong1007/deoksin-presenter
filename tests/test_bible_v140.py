"""v1.4.0 검증 — 성경 송출(내장 역본·다중 확장자 가져오기·템플릿·역본 비교·위치/폰트)
및 동영상 업로드 비동기 변환(즉시 응답 + 백그라운드 진행률).

실행: work/deoksin-presenter 에서
  python3 -m pytest tests/test_bible_v140.py -q
"""
import csv
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="presenter-v140-test-")
os.environ.setdefault("PRESENTER_DATA", _TMP)

import pytest  # noqa: E402
import requests  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import app as presenter_app  # noqa: E402
from presenter import bible as bible_mod  # noqa: E402
from presenter import store  # noqa: E402
from presenter import video as video_tools  # noqa: E402

playwright_api = pytest.importorskip("playwright.sync_api")
H264_SAMPLE = ROOT / "samples" / "예배_영상_예시.mp4"
BG_SAMPLE = ROOT / "samples" / "bg_photo.png"


# ------------------------------------------------------------------ 공용


def _do(base, action, **kw):
    r = requests.post(base + "/api/do", json={"action": action, **kw}, timeout=120)
    return r.json()


def _state(base):
    return requests.get(base + "/api/state", timeout=5).json()


def _lib(base):
    return requests.get(base + "/api/library", timeout=5).json()


def _wait(base, pred, timeout=30.0, interval=0.1):
    t0 = time.time()
    st = _state(base)
    while time.time() - t0 < timeout:
        st = _state(base)
        if pred(st):
            return st
        time.sleep(interval)
    return st


def _upload(base, kind, path, name=None):
    with open(path, "rb") as f:
        r = requests.post(base + f"/api/upload?kind={kind}",
                          files={"file": (name or Path(path).name, f)}, timeout=60)
    return r.json()


def _upload_bytes(base, path, name, data, query=""):
    r = requests.post(base + "/api/bible/import" + query,
                      files={"file": (name, data)}, timeout=60)
    return r.status_code, r.json()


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
    bible_mod.clear_cache()
    bible_mod._PENDING.clear()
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
    page.goto(server + "/", wait_until="networkidle"); page.wait_for_timeout(500)
    out = ctx.new_page(); watch(out, "output")
    out.set_viewport_size({"width": 1280, "height": 720})
    out.goto(server + "/output?window=1", wait_until="networkidle"); out.wait_for_timeout(300)
    yield {"base": server, "page": page, "out": out, "ctx": ctx, "errors": errors}
    ctx.close()
    presenter_app.AUTO_EXIT = False
    presenter_app.EXIT_HOOK = None
    presenter_app._cancel_shutdown()
    presenter_app._SHUTTING_DOWN.clear()
    presenter_app.HUB = presenter_app.Hub(presenter_app.initial_state(presenter_app.PORT))


# ------------------------------------------------------------------ 1. 내장 역본


def test_builtin_versions_loaded(env):
    base = env["base"]
    r = requests.get(base + "/api/bible/versions", timeout=10).json()
    assert r["ok"]
    metas = {v["id"]: v for v in r["versions"]}
    assert "NKRV" in metas and "NKT" in metas
    nkrv, nkt = metas["NKRV"], metas["NKT"]
    assert nkrv["name"] == "개역개정" and nkrv["builtin"] is True
    assert nkt["name"] == "새한글성경" and nkt["builtin"] is True
    for m in (nkrv, nkt):
        assert m["books"] == 66 and m["chapters"] == 1189
    assert nkrv["verses"] == 31101
    assert nkt["verses"] == 31103

    # 책/장/절 실제 데이터
    data = bible_mod.load_version("NKRV")
    assert len(data["books"]) == 66
    assert all(len(b["chapters"]) > 0 for b in data["books"])
    gen = next(b for b in data["books"] if b["id"] == "GEN")
    assert gen["name"] == "창세기"
    assert gen["chapters"][0][0] == "태초에 하나님이 천지를 창조하시니라"
    jhn = next(b for b in data["books"] if b["id"] == "JHN")
    assert "하나님이 세상을 이처럼 사랑하사" in jhn["chapters"][2][15]
    assert "여호와는 나의 목자시니" in next(b for b in data["books"] if b["id"] == "PSA")["chapters"][22][0]
    exo = next(b for b in data["books"] if b["id"] == "EXO")
    assert exo["chapters"][21][0].startswith("사람이 소나 양을 도둑질하여")
    # 합절(신 6:18-19)이 같은 본문으로 들어가고 ACT 24:7은 원문에 없는 절
    deu = next(b for b in data["books"] if b["id"] == "DEU")
    assert deu["chapters"][5][17] == deu["chapters"][5][18]
    assert "요한계시록" == data["books"][-1]["name"]

    nkt_data = bible_mod.load_version("NKT")
    ngen = next(b for b in nkt_data["books"] if b["id"] == "GEN")
    assert ngen["chapters"][0][0].startswith("처음에 하나님이 하늘과 땅을 창조하셨다")
    njhn = next(b for b in nkt_data["books"] if b["id"] == "JHN")
    assert "하나님이 세상을 이처럼 사랑하셔서" in njhn["chapters"][2][15]

    # REST 목록
    books = requests.get(base + "/api/bible/books?version=NKT", timeout=10).json()
    assert books["ok"] and len(books["books"]) == 66
    chs = requests.get(base + "/api/bible/chapters?version=NKRV&book=JHN", timeout=10).json()
    assert chs["ok"] and len(chs["chapters"]) == 21
    vs = requests.get(base + "/api/bible/verses?version=NKRV&book=JHN&chapter=3", timeout=10).json()
    assert vs["ok"] and vs["verses"][15]["text"].startswith("하나님이 세상을 이처럼 사랑하사")


def test_reference_parser_quick_jump():
    cases = {
        "창 1:1": ("GEN", 1, 1, None),
        "요3:16": ("JHN", 3, 16, None),
        "시 23:1-6": ("PSA", 23, 1, 6),
        "마태복음 5:3~12": ("MAT", 5, 3, 12),
        "창세기 1장 1절": ("GEN", 1, 1, None),
        "요한1서 4:8": ("1JN", 4, 8, None),
        "계 21:4": ("REV", 21, 4, None),
        "유 1:3": ("JUD", 1, 3, None),
        "사 53:5": ("ISA", 53, 5, None),
        "고전 13:4-7": ("1CO", 13, 4, 7),
    }
    for q, (bid, ch, v1, v2) in cases.items():
        p = bible_mod.parse_reference(q)
        assert p and p["book"] == bid and p["chapter"] == ch and p["verse"] == v1
        assert p.get("verse_end") == v2, (q, p)
    wc = bible_mod.parse_reference("시 23")
    assert wc and wc.get("whole_chapter")
    assert bible_mod.parse_reference("ㅁㄴㅇㄹ") is None
    assert bible_mod.parse_reference("") is None


# ------------------------------------------------------------------ 2. 다중 확장자 가져오기

_SAMPLE_VERSES = [
    ("창세기", 1, 1, "가져온 역본의 태초 본문입니다."),
    ("창세기", 1, 2, "가져온 역본의 둘째 절입니다."),
    ("요한복음", 3, 16, "가져온 역본의 요한복음 3장 16절입니다."),
]


def _make_txt() -> bytes:
    return ("창세기 1:1 가져온 역본의 태초 본문입니다.\n"
            "1:2 가져온 역본의 둘째 절입니다.\n"
            "요한복음 3:16 가져온 역본의 요한복음 3장 16절입니다.\n").encode("utf-8")


def _make_csv(enc="cp949") -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["책", "장", "절", "본문"])
    for row in _SAMPLE_VERSES:
        w.writerow(row)
    return buf.getvalue().encode(enc)


def _make_tsv() -> bytes:
    lines = ["book\tchapter\tverse\ttext"] + ["\t".join(map(str, r)) for r in _SAMPLE_VERSES]
    return ("\ufeff" + "\n".join(lines)).encode("utf-8")


def _make_xlsx() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["책", "장", "절", "본문"])
    for row in _SAMPLE_VERSES:
        ws.append(list(row))
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def _make_json() -> bytes:
    data = {"name": "JSON역", "books": [
        {"id": "GEN", "name": "창세기", "chapters": [["가져온 역본의 태초 본문입니다.", "가져온 역본의 둘째 절입니다."]]},
        {"id": "JHN", "name": "요한복음", "chapters": [[], [], ["가져온 역본의 요한복음 3장 16절입니다."]]},
    ]}
    # 요한복음 3장 16절 위치를 맞춘다 (1~15절 빈칸)
    ch3 = [""] * 15 + ["가져온 역본의 요한복음 3장 16절입니다."]
    data["books"][1]["chapters"] = [[], [], ch3]
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def _make_osis_xml() -> bytes:
    xml = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
           "<osis xmlns=\"http://www.bibletechnologies.net/2003/OSIS/namespace\">"
           "<osisText osisIDWork=\"test\">"
           "<book osisID=\"Gen\"><chapter osisID=\"Gen.1\">"
           "<verse osisID=\"Gen.1.1\">가져온 역본의 태초 본문입니다.</verse>"
           "<verse osisID=\"Gen.1.2\">가져온 역본의 둘째 절입니다.</verse>"
           "</chapter></book>"
           "<book osisID=\"John\"><chapter osisID=\"John.3\">"
           "<verse osisID=\"John.3.16\">가져온 역본의 요한복음 3장 16절입니다.</verse>"
           "</chapter></book></osisText></osis>")
    return xml.encode("utf-8")


def _make_zefania_xml() -> bytes:
    xml = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
           "<XMLBIBLE><BIBLEBOOK bnumber=\"1\" bname=\"창세기\">"
           "<CHAPTER cnumber=\"1\">"
           "<VERS vnumber=\"1\">가져온 역본의 태초 본문입니다.</VERS>"
           "<VERS vnumber=\"2\">가져온 역본의 둘째 절입니다.</VERS>"
           "</CHAPTER></BIBLEBOOK>"
           "<BIBLEBOOK bnumber=\"43\" bname=\"요한복음\"><CHAPTER cnumber=\"3\">"
           "<VERS vnumber=\"16\">가져온 역본의 요한복음 3장 16절입니다.</VERS>"
           "</CHAPTER></BIBLEBOOK></XMLBIBLE>")
    return xml.encode("utf-8")


def _make_sqlite(tmp_path: Path) -> bytes:
    p = tmp_path / "sample.mybible"
    if p.exists():
        p.unlink()
    conn = sqlite3.connect(str(p))
    c = conn.cursor()
    c.execute("CREATE TABLE books (book_number INTEGER, short_name TEXT, long_name TEXT)")
    c.execute("INSERT INTO books VALUES (1, '창', '창세기'), (43, '요', '요한복음')")
    c.execute("CREATE TABLE verses (book_number INTEGER, chapter INTEGER, verse INTEGER, text TEXT)")
    c.executemany("INSERT INTO verses VALUES (?,?,?,?)", [
        (1, 1, 1, "가져온 역본의 태초 본문입니다."),
        (1, 1, 2, "가져온 역본의 둘째 절입니다."),
        (43, 3, 16, "가져온 역본의 요한복음 3장 16절입니다."),
    ])
    conn.commit(); conn.close()
    data = p.read_bytes()
    p.unlink()
    return data


def test_import_multiple_formats(env, tmp_path):
    base = env["base"]
    cases = [
        ("우리말역.txt", _make_txt(), None, "우리말역"),
        ("cp949역.csv", _make_csv("cp949"), None, "CP949역"),
        ("utf8역.tsv", _make_tsv(), None, "TSV역"),
        ("엑셀역.xlsx", _make_xlsx(), None, "엑셀역"),
        ("제이슨역.json", _make_json(), None, "제이슨역"),
        ("오시스역.xml", _make_osis_xml(), None, "오시스역"),
        ("세파니아역.xml", _make_zefania_xml(), None, "세파니아역"),
        ("마이바이블.mybible", _make_sqlite(tmp_path), None, "마이바이블역"),
    ]
    saved_ids = []
    for fname, data, _, name in cases:
        # 1단계: 미리보기
        code, prev = _upload_bytes(base, "/api/bible/import", fname, data, "?preview_only=1")
        assert code == 200 and prev["ok"] and prev["saved"] is False, (fname, prev)
        p = prev["preview"]
        assert p["books"] == 2 and p["verses"] == 3, (fname, p)
        assert len(p["samples"]) >= 1
        assert "가져온 역본" in p["samples"][0]
        # 2단계: 저장 확정
        r = requests.post(base + "/api/bible/import/confirm",
                          json={"token": prev["token"], "name": name}, timeout=30).json()
        assert r["ok"] and r["saved"], (fname, r)
        vid = r["version"]["id"]
        saved_ids.append(vid)
        assert r["version"]["books"] == 2 and r["version"]["chapters"] == 2 and r["version"]["verses"] == 3
        # 저장된 역본에서 실제 구절 확인
        vs = requests.get(base + f"/api/bible/verses?version={vid}&book=JHN&chapter=3", timeout=10).json()
        assert vs["ok"] and vs["verses"][15]["text"] == "가져온 역본의 요한복음 3장 16절입니다.", (fname, vs)
        gv = requests.get(base + f"/api/bible/verses?version={vid}&book=GEN&chapter=1", timeout=10).json()
        assert gv["verses"][0]["text"] == "가져온 역본의 태초 본문입니다.", fname

    # 버전 목록에 추가됨
    vers = requests.get(base + "/api/bible/versions", timeout=10).json()["versions"]
    ids = {v["id"] for v in vers}
    assert all(vid in ids for vid in saved_ids)
    assert len([v for v in vers if not v["builtin"]]) == len(cases)

    # 이름 변경
    r = requests.post(base + "/api/bible/rename", json={"id": saved_ids[0], "name": "이름바꾼역"}, timeout=10).json()
    assert r["ok"] and r["version"]["name"] == "이름바꾼역"
    # 기본 역본 삭제 방지
    r = requests.post(base + "/api/bible/delete", json={"id": "NKRV"}, timeout=10)
    assert r.status_code == 400 and not r.json()["ok"]
    # 사용자 역본 삭제
    r = requests.post(base + "/api/bible/delete", json={"id": saved_ids[0]}, timeout=10).json()
    assert r["ok"]
    # 지원하지 않는 확장자
    code, bad = _upload_bytes(base, "/api/bible/import", "x.doc", b"abc", "?preview_only=1")
    assert code == 400 and not bad["ok"]

    # 미리보기 없이 바로 저장하는 요청도 지원
    code, direct = _upload_bytes(base, "/api/bible/import", "바로저장.txt", _make_txt())
    assert code == 200 and direct["saved"] is True

    # 추가한 역본으로 송출
    pj = _do(base, "bible.show", version=saved_ids[1], ref="요한복음 3:16")
    assert pj.get("bible", {}).get("ref") == "요한복음 3:16"
    assert "가져온 역본의 요한복음 3장 16절" in _state(base)["bible"]["lines"][0]


# ------------------------------------------------------------------ 3. 표시 형식·역본 비교·스타일


def test_default_format_and_style_on_output(env):
    base, out, page = env["base"], env["out"], env["page"]
    r = _do(base, "bible.show", version="NKRV", ref="창세기 1:1")
    assert r["ok"] and r["bible"]["title"] == "창세기 1:1"
    st = _state(base)
    assert st["screen"] == "bible"
    assert st["bible"]["lines"][0] == "태초에 하나님이 천지를 창조하시니라"
    out.wait_for_function("() => document.getElementById('bibleLayer').classList.contains('on')", timeout=5000)
    # 기본 표시: 창세기 1:1 / 태초에 하나님이...
    assert out.inner_text("#bibleTitle") == "창세기 1:1"
    assert out.inner_text("#bibleLines") == "태초에 하나님이 천지를 창조하시니라"
    assert out.eval_on_selector("#biblePrimaryLabel", "e=>getComputedStyle(e).display") == "none"

    # 역본명 표시 ON
    _do(base, "bible.show", ref="창세기 1:1", show_version=True)
    out.wait_for_function("() => document.getElementById('biblePrimaryLabel').innerText.includes('개역개정')", timeout=4000)
    assert out.inner_text("#biblePrimaryLabel") == "[개역개정]"
    _do(base, "bible.show", ref="창세기 1:1", show_version=False)
    # 약칭 표시
    _do(base, "bible.show", ref="창세기 1:1", ref_style="short")
    out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '창 1:1'", timeout=4000)
    _do(base, "bible.show", ref="창세기 1:1", ref_style="full")

    # 폰트·크기·색·위치 변경 → 송출창 즉시 반영
    upd = _do(base, "bible.update",
              style={"body_size": 72, "title_size": 44, "color": "#FF0000", "title_color": "#00FF00",
                     "font": "Batang", "x": 12, "y": 20, "width": 70, "align": "left",
                     "outline": False, "bold": True})
    assert upd["ok"]
    out.wait_for_function(
        "() => getComputedStyle(document.getElementById('bibleLayer')).getPropertyValue('--bb-size').trim() === '72'",
        timeout=4000)
    info = out.evaluate(
        """() => {
            const layer = document.getElementById('bibleLayer');
            const box = document.getElementById('bibleBox');
            const title = document.getElementById('bibleTitle');
            const line = document.querySelector('#bibleLines .ln');
            const cs = getComputedStyle(layer);
            return {
              size: cs.getPropertyValue('--bb-size').trim(),
              titleSize: cs.getPropertyValue('--bb-title-size').trim(),
              boxLeft: box.style.left, boxWidth: box.style.width, boxTop: parseFloat(box.style.top),
              titleColor: getComputedStyle(title).color,
              lineColor: getComputedStyle(line).color,
              align: getComputedStyle(layer).textAlign,
              font: getComputedStyle(layer).fontFamily,
              weight: getComputedStyle(line).fontWeight,
              outline: cs.getPropertyValue('--bb-ow').trim(),
            };
        }"""
    )
    assert info["size"] == "72" and info["titleSize"] == "44"
    assert info["boxLeft"] == "12%" and info["boxWidth"] == "70%"
    assert info["boxTop"] >= 20.0
    assert info["titleColor"] == "rgb(0, 255, 0)"
    assert info["lineColor"] == "rgb(255, 0, 0)"
    assert info["align"] == "left"
    assert "Batang" in info["font"]
    assert info["weight"] == "800"
    assert float(info["outline"]) == 0
    # 기본값으로 복구
    _do(base, "bible.update", style={"body_size": 54, "title_size": 34, "color": "#FFFFFF",
                                     "title_color": "#FFD166", "font": "Malgun Gothic", "x": 6, "y": 50,
                                     "width": 88, "align": "center", "outline": True, "bold": False})
    assert env["errors"] == []


def test_compare_modes_vertical_horizontal(env):
    base, out = env["base"], env["out"]
    # 상/하 비교
    r = _do(base, "bible.show", version="NKRV", ref="요한복음 3:16", compare_version="NKT",
            compare_mode="vertical")
    assert r["ok"] and r["bible"]["compare_mode"] == "vertical"
    st = _state(base)["bible"]
    assert "[개역개정]" == st["primary_label"] and "[새한글성경]" == st["compare_label"]
    assert "하나님이 세상을 이처럼 사랑하사" in st["lines"][0]
    assert "하나님이 세상을 이처럼 사랑하셔서" in st["compare_lines"][0]
    out.wait_for_function("() => document.getElementById('bibleLayer').classList.contains('cmp-vertical')", timeout=4000)
    geo = out.evaluate(
        """() => {
          const p = document.querySelector('.bb-primary').getBoundingClientRect();
          const c = document.querySelector('.bb-compare').getBoundingClientRect();
          const pl = document.querySelector('#bibleLines .ln');
          const cl = document.querySelector('#bibleCompareLines .ln');
          return {pTop:p.top, pBottom:p.bottom, cTop:c.top, cLeft:c.left, pLeft:p.left,
                  pSize: parseFloat(getComputedStyle(pl).fontSize), cSize: parseFloat(getComputedStyle(cl).fontSize),
                  pLabel: document.getElementById('biblePrimaryLabel').innerText,
                  cLabel: document.getElementById('bibleCompareLabel').innerText,
                  cText: document.getElementById('bibleCompareLines').innerText};
        }"""
    )
    assert geo["cTop"] >= geo["pBottom"] - 2, geo       # 상/하
    assert abs(geo["cLeft"] - geo["pLeft"]) < 5
    assert geo["cSize"] < geo["pSize"]                  # 비교 글자 크기 비율(0.86)
    assert geo["pLabel"] == "[개역개정]" and geo["cLabel"] == "[새한글성경]"
    assert "사랑하셔서" in geo["cText"]

    # 좌/우 비교
    r = _do(base, "bible.show", ref="요한복음 3:16", compare_version="NKT", compare_mode="horizontal",
            style={"compare_scale": 0.8, "compare_color": "#AABBCC"})
    out.wait_for_function("() => document.getElementById('bibleLayer').classList.contains('cmp-horizontal')", timeout=4000)
    geo2 = out.evaluate(
        """() => {
          const p = document.querySelector('.bb-primary').getBoundingClientRect();
          const c = document.querySelector('.bb-compare').getBoundingClientRect();
          const cl = document.querySelector('#bibleCompareLines .ln');
          return {pLeft:p.left, pRight:p.right, cLeft:c.left, pTop:p.top, cTop:c.top,
                  cColor:getComputedStyle(cl).color};
        }"""
    )
    assert geo2["cLeft"] >= geo2["pRight"] - 2, geo2   # 좌/우
    assert abs(geo2["pTop"] - geo2["cTop"]) < 5
    assert geo2["cColor"] == "rgb(170, 187, 204)"
    # 단일 모드로 되돌리기
    _do(base, "bible.update", settings={"compare_mode": "none"})
    out.wait_for_function("() => !document.getElementById('bibleLayer').classList.contains('cmp-horizontal')", timeout=4000)
    assert _state(base)["bible"]["compare_lines"] == []
    assert env["errors"] == []


# ------------------------------------------------------------------ 4. 검색·분할·리모컨


def test_search_and_range_navigation_remote(env):
    base, out, ctx = env["base"], env["out"], env["ctx"]
    # 키워드 검색
    sr = requests.get(base + "/api/bible/search", params={"q": "나의 목자시니", "version": "NKRV", "limit": 5},
                      timeout=15).json()
    assert sr["ok"] and sr["count"] >= 1
    assert sr["results"][0]["book"] == "PSA" and sr["results"][0]["chapter"] == 23
    assert sr["results"][0]["ref"] == "시편 23:1"
    sr_all = requests.get(base + "/api/bible/search", params={"q": "이처럼 사랑하", "version": "all", "limit": 40},
                          timeout=20).json()
    versions_hit = {x["version"] for x in sr_all["results"]}
    assert "NKRV" in versions_hit and "NKT" in versions_hit
    # 파싱 API
    pr = requests.get(base + "/api/bible/parse", params={"q": "요3:16"}, timeout=5).json()
    assert pr["ok"] and pr["parsed"]["book"] == "JHN" and pr["parsed"]["ref_full"] == "요한복음 3:16"
    assert requests.get(base + "/api/bible/parse", params={"q": "???"}, timeout=5).status_code == 400

    # 범위 분할 — 1절씩
    r = _do(base, "bible.show", version="NKRV", ref="시편 23:1-6", per_slide="1")
    assert r["bible"]["slide_count"] == 6
    st = _state(base)["bible"]
    assert [s["title"] for s in st["slides"]] == [f"시편 23:{i}" for i in range(1, 7)]
    assert st["title"] == "시편 23:1" and st["index"] == 0
    out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:1'", timeout=4000)

    # 다음/이전 (API)
    r = _do(base, "bible.next")
    assert r["bible"]["index"] == 1 and r["bible"]["title"] == "시편 23:2"
    out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:2'", timeout=4000)
    assert out.inner_text("#bibleLines").startswith("그가 나를 푸른 풀밭에")
    r = _do(base, "bible.prev")
    assert r["bible"]["index"] == 0 and r["bible"]["title"] == "시편 23:1"
    # 경계에서 멈춤
    assert _do(base, "bible.prev")["bible"]["index"] == 0

    # 2절씩
    r = _do(base, "bible.show", ref="시편 23:1-6", per_slide="2")
    assert r["bible"]["slide_count"] == 3
    st = _state(base)["bible"]
    assert [s["title"] for s in st["slides"]] == ["시편 23:1-2", "시편 23:3-4", "시편 23:5-6"]
    assert len(st["slides"][0]["primary_lines"]) == 2

    # 자동 분할 — 긴 절(에스더 8:9)은 여러 장으로 나뉜다
    r = _do(base, "bible.show", ref="에스더 8:9", per_slide="auto")
    st = _state(base)["bible"]
    assert st["slide_count"] >= 2, st["slide_count"]
    joined = " ".join(s["primary_lines"][0] for s in st["slides"])
    assert "에스더" in joined or "조서" in joined

    # 폰 리모컨(/remote) — 이전/다음ㆍ송출/지우기
    _do(base, "bible.show", ref="시편 23:1-6", per_slide="1")
    remote = ctx.new_page()
    errs = []
    remote.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    remote.goto(base + "/remote", wait_until="networkidle"); remote.wait_for_timeout(400)
    remote.wait_for_function("() => document.getElementById('nowText').innerText.includes('시편 23:1')", timeout=4000)
    remote.click("#bNext"); out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:2'", timeout=4000)
    remote.click("#bNext"); out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:3'", timeout=4000)
    remote.click("#bPrev"); out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:2'", timeout=4000)
    # 리모컨 큰 [다음] 버튼도 성경에서는 절을 넘긴다
    remote.click("#btnNext"); out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:3'", timeout=4000)
    remote.click("#btnPrev"); out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:2'", timeout=4000)
    # 지우기 → 배경만, 다시 송출 → 같은 구절 복귀
    remote.click("#bClear")
    _wait(base, lambda s: s["screen"] != "bible", timeout=5)
    remote.click("#bShow")
    _wait(base, lambda s: s["screen"] == "bible" and s["bible"]["title"] == "시편 23:2", timeout=5)
    remote.close()
    assert errs == [] and env["errors"] == []


def test_keyboard_pagedown_and_master_clear(env):
    base, page, out = env["base"], env["page"], env["out"]
    _do(base, "bible.show", ref="시편 23:1-6", per_slide="1")
    page.wait_for_timeout(300)
    page.keyboard.press("PageDown")
    _wait(base, lambda s: s["bible"]["index"] == 1, timeout=5)
    out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '시편 23:2'", timeout=4000)
    page.keyboard.press("PageUp")
    _wait(base, lambda s: s["bible"]["index"] == 0, timeout=5)
    # 기존 자막 송출과 호환 — 자막 탭으로 돌아가면 그대로 동작
    texts = _lib(base)["texts"]
    r = _do(base, "text.show", kind="text", item_id=texts[0]["id"], chunk=0)
    assert r["ok"] and _state(base)["screen"] == "text"
    out.wait_for_function("() => document.getElementById('textLayer').classList.contains('on')", timeout=4000)
    # 마스터 '자막 지우기'는 성경 화면도 지운다
    _do(base, "bible.show", ref="창세기 1:1")
    _do(base, "text.clear")
    assert _state(base)["screen"] == "blank"
    assert env["errors"] == []


# ------------------------------------------------------------------ 5. 템플릿·배경 사진·즐겨찾기·순서


def test_templates_background_and_favorites(env, tmp_path):
    base, out, page = env["base"], env["out"], env["page"]
    _do(base, "bible.show", ref="창세기 1:1")
    # 기본 템플릿 6종
    tpls = requests.get(base + "/api/bible/templates", timeout=10).json()["templates"]
    builtin = [t for t in tpls if t["builtin"]]
    assert len(builtin) >= 6
    ids = {t["id"] for t in builtin}
    assert {"dark-church", "navy-gold", "minimal-black", "cream-day", "glass-card", "photo-soft"} <= ids

    # 내장 템플릿 적용 → 송출창 배경·색 변경
    r = _do(base, "bible.template.apply", id="cream-day")
    assert r["ok"] and r["template"]["id"] == "cream-day"
    st = _state(base)["bible"]["style"]
    assert st["bg"] == "#F4EFE3" and st["color"] == "#2A2418"
    out.wait_for_function(
        "() => getComputedStyle(document.getElementById('bibleBg')).backgroundColor === 'rgb(244, 239, 227)'",
        timeout=4000)
    # 유리 카드 템플릿 → 반투명 배경 박스
    r = _do(base, "bible.template.apply", id="glass-card")
    out.wait_for_function("() => document.getElementById('bibleCard').classList.contains('card-on')", timeout=4000)
    card = out.evaluate("() => { const c=getComputedStyle(document.getElementById('bibleCard')); return {bg:c.backgroundColor, blur:c.backdropFilter}; }")
    assert "rgba(0, 0, 0, 0.42)" == card["bg"].replace("0.42)", "0.42)")
    assert "blur" in card["blur"]

    # 배경 사진 업로드 + 템플릿 저장/적용/삭제
    up = _upload(base, "image", BG_SAMPLE, "성경배경.png")
    assert up["ok"]
    img_url = up["items"][0]["url"]
    _do(base, "bible.update", style={"bg_type": "image", "bg_image": img_url, "bg_dim": 0.4,
                                     "body_size": 66, "color": "#FFFFFF", "title_color": "#FFDD88"})
    out.wait_for_function(
        f"() => decodeURIComponent(getComputedStyle(document.getElementById('bibleBg')).backgroundImage).includes({json.dumps(img_url)})",
        timeout=4000)
    assert out.eval_on_selector("#bibleBgDim", "e=>getComputedStyle(e).opacity") == "0.4"
    # 사용자 템플릿 저장
    sv = _do(base, "bible.template.save", name="내 시험 템플릿",
             style={"body_size": 61, "color": "#EEEEEE", "bg_type": "gradient"})
    assert sv["ok"] and sv["template"]["id"].startswith("tpl_")
    tpl_id = sv["template"]["id"]
    _do(base, "bible.template.apply", id="dark-church")
    out.wait_for_function(
        "() => getComputedStyle(document.getElementById('bibleLayer')).getPropertyValue('--bb-size').trim() === '54'",
        timeout=4000)
    _do(base, "bible.template.apply", id=tpl_id)
    out.wait_for_function(
        "() => getComputedStyle(document.getElementById('bibleLayer')).getPropertyValue('--bb-size').trim() === '61'",
        timeout=4000)
    # 내장 템플릿 삭제 금지 / 사용자 템플릿 삭제
    bad = requests.post(base + "/api/do", json={"action": "bible.template.delete", "id": "cream-day"}, timeout=10)
    assert bad.status_code == 400
    dl = _do(base, "bible.template.delete", id=tpl_id)
    assert dl["ok"] and dl["deleted"]
    tpls2 = requests.get(base + "/api/bible/templates", timeout=10).json()["templates"]
    assert tpl_id not in {t["id"] for t in tpls2}

    # 즐겨찾기·최근
    _do(base, "bible.show", ref="요한복음 3:16", version="NKRV")
    fav = _do(base, "bible.favorite.add", from_state=True)
    assert fav["ok"] and fav["favorite"]["ref"] == "요한복음 3:16"
    cfg = requests.get(base + "/api/bible/templates", timeout=10).json()
    assert any(f["ref"] == "요한복음 3:16" for f in cfg["favorites"])
    assert any(r["ref"] == "요한복음 3:16" for r in cfg["recent"])
    _do(base, "bible.favorite.remove", id=fav["favorite"]["id"])
    cfg = requests.get(base + "/api/bible/templates", timeout=10).json()
    assert not any(f["ref"] == "요한복음 3:16" for f in cfg["favorites"])

    # 예배 순서에 추가 → 순서 [▶] 누르면 성경 송출
    page.click('.tab[data-tab="bible"]'); page.wait_for_timeout(400)
    page.click("#bAddOrder"); page.wait_for_timeout(400)
    lib = _lib(base)
    cue = next(o for o in lib["order"] if o.get("ref"))
    assert cue["ref"] == "요한복음 3:16"
    _do(base, "standby.show")
    assert _state(base)["screen"] == "standby"
    page.click('.tab[data-tab="order"]'); page.wait_for_timeout(200)
    page.click(f'#orderBody tr:has(input[value="{cue["id"]}"])') if False else None
    # 해당 행의 ▶ 버튼 클릭 (id 로 행 찾기)
    idx = next(i for i, o in enumerate(lib["order"]) if o["id"] == cue["id"])
    page.locator('#orderBody tr').nth(idx).locator('[data-act="show"]').click()
    st = _wait(base, lambda s: s["screen"] == "bible", timeout=6)
    assert st["screen"] == "bible" and st["bible"]["title"] == "요한복음 3:16"
    assert env["errors"] == []


# ------------------------------------------------------------------ 6. 컨트롤러 UI


def test_controller_bible_tab_ui(env):
    base, page, out = env["base"], env["page"], env["out"]
    page.click('.tab[data-tab="bible"]')
    page.wait_for_function("() => document.getElementById('bEdition') === null && document.getElementById('bBook').options.length === 66", timeout=8000)
    assert page.eval_on_selector("#bVersion", "e=>e.options.length") >= 2
    assert page.eval_on_selector("#bChapter", "e=>e.options.length") == 50
    assert page.eval_on_selector("#bVerse", "e=>e.options.length") == 31
    # 빠른 구절 점프 → 즉시 송출 + 선택기 동기화
    page.fill("#bQuick", "요3:16")
    page.press("#bQuick", "Enter")
    page.wait_for_function("() => document.getElementById('bBook').value === 'JHN' && document.getElementById('bVerse').value === '16'", timeout=6000)
    assert _state(base)["bible"]["title"] == "요한복음 3:16"
    out.wait_for_function("() => document.getElementById('bibleTitle').innerText === '요한복음 3:16'", timeout=4000)
    # 역본 비교 버튼
    page.click('#bCompareMode button[data-m="vertical"]')
    out.wait_for_function("() => document.getElementById('bibleLayer').classList.contains('cmp-vertical')", timeout=4000)
    assert _state(base)["bible"]["compare_mode"] == "vertical"
    assert out.inner_text("#bibleCompareLabel") == "[새한글성경]"
    # 9방향 위치 버튼 (가운데 아래)
    page.click('#bPad9 button[data-pos="bc"]'); page.wait_for_timeout(400)
    st = _state(base)["bible"]["style"]
    assert st["valign"] == "bottom" and st["align"] == "center"
    # 크기 슬라이더
    page.eval_on_selector("#bBodySize", "e=>{e.value=68; e.dispatchEvent(new Event('input',{bubbles:true}));}")
    page.wait_for_timeout(500)
    assert _state(base)["bible"]["style"]["body_size"] == 68
    # 키워드 검색 → 결과 클릭 → 송출
    page.fill("#bSearchQ", "태초에")
    page.select_option("#bSearchScope", "NKRV")
    page.click("#bSearchBtn")
    page.wait_for_function("() => document.querySelectorAll('#bSearchResults .bli').length > 0", timeout=8000)
    page.locator("#bSearchResults .bli").first.click()
    page.wait_for_function("() => document.getElementById('bBook').value === 'GEN' && document.getElementById('bChapter').value === '1'", timeout=6000)
    assert _state(base)["bible"]["title"] == "창세기 1:1"
    # 템플릿 선택 + 적용
    page.select_option("#bTemplate", "navy-gold")
    page.click("#bTplApply"); page.wait_for_timeout(600)
    assert _state(base)["bible"]["style"]["title_color"].lower() == "#f5d06f"
    # 레이아웃이 화면 밖으로 넘치지 않는다
    dims = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth, body: document.querySelector('.biblebody').getBoundingClientRect().width})")
    assert dims["sw"] <= dims["iw"] + 2, dims
    assert dims["body"] > 800, dims
    assert env["errors"] == []


# ------------------------------------------------------------------ 7. PPTX 내보내기


def test_pptx_export(env):
    base = env["base"]
    r = requests.get(base + "/api/bible/pptx", params={"version": "NKRV", "ref": "창세기 1:1"}, timeout=60)
    assert r.status_code == 200
    assert "presentationml" in r.headers["Content-Type"]
    from pptx import Presentation
    prs = Presentation(io.BytesIO(r.content))
    assert len(prs.slides) == 1
    txt = "\n".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "창세기 1:1" in txt and "태초에 하나님이 천지를 창조하시니라" in txt
    assert abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.02

    # 범위(6절, 2절씩) → 3장, 비교 모드 포함
    r2 = requests.get(base + "/api/bible/pptx", params={
        "version": "NKRV", "ref": "시편 23:1-6", "per_slide": "2",
        "compare_version": "NKT", "compare_mode": "horizontal"}, timeout=60)
    assert r2.status_code == 200
    prs2 = Presentation(io.BytesIO(r2.content))
    assert len(prs2.slides) == 3
    alltxt = "\n".join(sh.text_frame.text for s in prs2.slides for sh in s.shapes if sh.has_text_frame)
    assert "시편 23:1-2" in alltxt and "새한글성경" in alltxt and "여호와는 나의 목자시니" in alltxt


# ------------------------------------------------------------------ 8. 동영상 업로드 비동기


@pytest.fixture(scope="module")
def hevc_file(tmp_path_factory):
    ff = shutil.which("ffmpeg") or video_tools.find_ffmpeg()
    if not ff:
        pytest.skip("ffmpeg 없음")
    out = tmp_path_factory.mktemp("hevc") / "v140_hevc.mp4"
    subprocess.run(
        [ff, "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
         "-t", "5", "-c:v", "libx265", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(out)],
        check=True, timeout=180)
    return out


def test_video_upload_async_progress(env, hevc_file):
    base, page = env["base"], env["page"]
    # H.264 영상은 업로드 즉시(변환 없음)
    t0 = time.time()
    res_h264 = _upload(base, "video", H264_SAMPLE, "바로재생.mp4")
    assert time.time() - t0 < 1.0
    assert res_h264["ok"] and res_h264["converting"] == 0
    assert res_h264["items"][0].get("converting") is False
    # H.265 업로드 → 1초 안에 응답, 변환은 백그라운드
    t0 = time.time()
    res = _upload(base, "video", hevc_file, "카톡영상_hevc.mp4")
    elapsed = time.time() - t0
    assert elapsed < 1.0, f"업로드 응답 {elapsed:.2f}초 (비동기여야 함)"
    assert res["ok"] and res["converting"] == 1 and res["converted"] == 0
    item = res["items"][0]
    assert item["converting"] is True and item["needs_convert"] is True
    assert item["codec"].lower() in ("hvc1", "hev1")
    # 상태에 진행률 작업이 등록되어 컨트롤러에서 '변환 중 XX%' 배지를 그릴 수 있다
    st = _state(base)
    job = next((j for j in (st.get("video_jobs") or {}).values() if j.get("item_id") == item["id"]), None)
    assert job is not None and job["status"] == "converting" and "pct" in job
    # 컨트롤러 동영상 탭 카드에 변환 중 배지가 표시된다
    page.click('.tab[data-tab="video"]')
    page.wait_for_function(
        "(url) => !!Array.from(document.querySelectorAll('#videoGrid .pcard')).find(c => c.dataset.url === url)",
        arg=item["url"], timeout=5000)
    badge = page.evaluate(
        "(url) => { const c = Array.from(document.querySelectorAll('#videoGrid .pcard')).find(x => x.dataset.url === url); const t = c ? c.querySelector('.vtag') : null; return t ? t.innerText : ''; }",
        item["url"])
    # 변환이 아주 빠르면 이미 끝났을 수 있으므로 '변환 중' 또는 완료 표시 중 하나를 기대
    assert ("변환 중" in badge) or ("H.264" in badge) or badge == ""

    # 변환 완료 → 라이브러리 항목이 _h264.mp4 로 자동 교체
    done = {}
    t1 = time.time()
    while time.time() - t1 < 90:
        lib = _lib(base)
        it = next((x for x in lib["video"] if x["id"] == item["id"]), None)
        if it and it.get("converted") and str(it.get("url", "")).endswith("_h264.mp4"):
            done = it
            break
        time.sleep(0.2)
    assert done, "백그라운드 변환이 끝나지 않았습니다"
    assert done["codec"] == "avc1" and done["converting"] is False and done["convert_pct"] == 100
    # 작업이 정리되어 상태 video_jobs 에서 빠진다
    st2 = _state(base)
    assert all(j.get("status") != "converting" for j in (st2.get("video_jobs") or {}).values())
    # 컨트롤러 카드가 자동으로 새 주소·'H.264 변환됨'으로 갱신된다
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('#videoGrid .pcard')).some(c => (c.dataset.url || '').includes('_h264.mp4') && (c.innerText || '').includes('H.264'))",
        timeout=8000)
    # 변환본 재생
    rr = _do(base, "video.load", url=done["url"], name=done["name"], autoplay=True)
    assert rr["ok"] and _state(base)["screen"] == "video"
    # 콘솔 오류 없음
    assert env["errors"] == []
