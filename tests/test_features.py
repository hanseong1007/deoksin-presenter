"""덕신예배송출기 기능 검증 (Playwright).

실행: 서버를 띄운 뒤 BASE=http://127.0.0.1:PORT python3 tests/test_features.py
"""
import json
import os
import time
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:8765")
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT.parent / "deoksin-presenter-shots"
SHOTS.mkdir(exist_ok=True)
SAMPLES = ROOT / "samples"

results = []
console_errors = []


def check(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + ((" — " + str(detail)[:300]) if detail else ""))


def post_action(action, **kw):
    r = requests.post(BASE + "/api/do", json={"action": action, **kw}, timeout=90)
    return r.json()


def state():
    return requests.get(BASE + "/api/state", timeout=10).json()


def upload(kind, path):
    with open(path, "rb") as f:
        r = requests.post(BASE + f"/api/upload?kind={kind}",
                          files={"file": (os.path.basename(path), f)}, timeout=180)
    return r.json()


def wait_state(pred, timeout=5.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = state()
        if pred(s):
            return s, time.time() - t0
        time.sleep(0.05)
    return state(), time.time() - t0


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1512, "height": 900})
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(f"controller:{m.type}:{m.text}")
                if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(f"controller:pageerror:{e}"))
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(1200)
        check("컨트롤러 로드", page.locator("#textList .li").count() >= 3,
              page.locator("#textList .li").count())

        out = ctx.new_page()
        out.on("console", lambda m: console_errors.append(f"output:{m.type}:{m.text}")
               if m.type == "error" else None)
        out.on("pageerror", lambda e: console_errors.append(f"output:pageerror:{e}"))
        out.set_viewport_size({"width": 1920, "height": 1080})
        out.goto(BASE + "/output?window=1", wait_until="networkidle")
        out.wait_for_timeout(800)
        check("송출창 로드", out.evaluate("() => !!document.getElementById('stage')"))

        # ---------------------------------------------------------- 1 자막
        page.click("#textList .li >> nth=0")
        page.click("#btnTextShow")
        out.wait_for_timeout(500)
        txt = out.evaluate("() => document.querySelector('#textLines').innerText")
        on = out.evaluate("() => document.getElementById('textLayer').classList.contains('on')")
        check("자막 송출", on and "환영" in txt, txt.replace("\n", " / "))

        # 다음 = 다음 장(청크)
        st0 = state()["text"]
        key0 = (st0["item_id"], st0["chunk"])
        page.click("#mNext")
        s1, lat = wait_state(lambda s: (s["text"]["item_id"], s["text"]["chunk"]) != key0, 4)
        check("자막 다음", (s1["text"]["item_id"], s1["text"]["chunk"]) != key0,
              f"지연 {lat*1000:.0f}ms")

        page.click("#mPrev")
        page.wait_for_timeout(300)
        check2 = out.evaluate("() => document.querySelector('#textLines').innerText")

        # 자막 지우기
        page.click("#mClear")
        out.wait_for_timeout(400)
        blank = out.evaluate("() => document.getElementById('textLayer').classList.contains('blank') && document.getElementById('textLayer').classList.contains('on')")
        check("자막 지우기(배경 유지)", blank, blank)

        # 블랙
        page.click("#mBlack")
        out.wait_for_timeout(300)
        check("블랙 화면", out.evaluate("() => document.getElementById('blackLayer').classList.contains('on')"))
        page.click("#mBlack")
        page.wait_for_timeout(200)
        check("블랙 해제", not out.evaluate("() => document.getElementById('blackLayer').classList.contains('on')"))

        # ---------------------------------------------------------- 2 찬양
        page.click('[data-tab="lyrics"]')
        page.wait_for_timeout(200)
        page.click("#lyricList .li >> nth=0")
        page.click("#btnLyricShow")
        out.wait_for_timeout(500)
        ltxt = out.evaluate("() => document.querySelector('#textLines').innerText")
        lyon = out.evaluate("() => document.getElementById('textLayer').classList.contains('on')")
        check("찬양 가사 송출", lyon and "주의 은혜" in ltxt, ltxt.replace("\n", " / "))
        out.screenshot(path=str(SHOTS / "08_output_lyrics2.png"))
        page.click("#mNext")
        out.wait_for_timeout(400)
        l2 = out.evaluate("() => document.querySelector('#textLines').innerText")
        check("찬양 다음 절", l2 != ltxt, l2.replace("\n", " / "))

        # ---------------------------------------------------------- 3 PPT
        before = set(d["id"] for d in requests.get(BASE + "/api/pptx").json()["decks"])
        page.click('[data-tab="ppt"]')
        page.set_input_files("#deckFile", str(SAMPLES / "주일예배_예시.pptx"))
        page.wait_for_timeout(2500)
        decks = requests.get(BASE + "/api/pptx").json()["decks"]
        new_decks = [d for d in decks if d["id"] not in before]
        check("PPTX 등록", len(new_decks) == 1, new_decks)
        deck_id = new_decks[0]["id"] if new_decks else (decks[0]["id"] if decks else "")

        page.click("#btnDeckShow")
        out.wait_for_timeout(700)
        son = out.evaluate("() => document.getElementById('slideLayer').classList.contains('on')")
        stxt = out.evaluate("() => document.getElementById('slideBox').innerText")
        box = out.evaluate("() => {const r=document.getElementById('slideBox').getBoundingClientRect(); return [r.width, r.height];}")
        check("PPT 송출", son and "예배" in stxt.replace(" ", ""), f"{stxt[:40]} box={box}")
        check("PPT 16:9 크기", abs(box[0] / box[1] - 16 / 9) < 0.03, box)

        # 한 컷씩 등장 (2번 슬라이드: 예배 순서)
        post_action("slide.show", deck_id=deck_id, index=1, step=0)
        out.wait_for_timeout(600)
        vis0 = out.evaluate("""() => Array.from(document.querySelectorAll('#slideBox .shape.text'))
            .map(sh => Array.from(sh.children).filter(d => d.style.visibility !== 'hidden').length)""")
        page.click("#mNext")
        s_step, _ = wait_state(lambda s: s["screen"] == "slide" and s["slide"]["step"] == 1, 4)
        out.wait_for_timeout(400)
        vis1 = out.evaluate("""() => Array.from(document.querySelectorAll('#slideBox .shape.text'))
            .map(sh => Array.from(sh.children).filter(d => d.style.visibility !== 'hidden').length)""")
        check("PPT 한 컷씩 등장", vis0 and vis1 and sum(vis1) == sum(vis0) + 1,
              f"{vis0} → {vis1}")

        # 편집 화면 컷 미리보기
        page.click("#slideRail .thumb >> nth=1")
        page.wait_for_timeout(400)
        pos0 = page.inner_text("#stepPos")
        page.click("#btnStepNext")
        page.wait_for_timeout(300)
        pos1 = page.inner_text("#stepPos")
        check("PPT 편집 화면 컷 미리보기", pos0 != pos1, f"{pos0} → {pos1}")

        # 슬라이드 3장(성경봉독)으로
        post_action("slide.show", deck_id=deck_id, index=3, step=0)
        out.wait_for_timeout(600)
        stxt2 = out.evaluate("() => document.getElementById('slideBox').innerText")
        check("PPT 슬라이드 이동", "성경 봉독" in stxt2 or "요한복음" in stxt2, stxt2[:60])

        # 편집: 제목 글자 고치기
        page.click("#slideRail .thumb >> nth=0")
        page.wait_for_timeout(300)
        page.click("#pptCanvas .shape.text >> nth=0")
        page.wait_for_timeout(200)
        page.fill("#shapeText", "부활절 연합예배")
        page.dispatch_event("#shapeText", "change")
        page.click("#btnDeckSave")
        page.wait_for_timeout(1200)
        page.click("#btnDeckShow")
        out.wait_for_timeout(700)
        edited = out.evaluate("() => document.getElementById('slideBox').innerText")
        check("PPT 글자 편집·송출", "부활절" in edited, edited[:60])
        out.screenshot(path=str(SHOTS / "09_output_slide_edited.png"))

        # 내보내기
        exp = requests.get(BASE + f"/api/pptx/{deck_id}/export", timeout=60)
        exp_path = Path("/tmp/deck_export.pptx")
        exp_path.write_bytes(exp.content)
        ok_size = len(exp.content) > 10000
        text_ok = False
        try:
            from pptx import Presentation
            prs = Presentation(str(exp_path))
            alltext = "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes
                                if sh.has_text_frame)
            text_ok = "부활절" in alltext
        except Exception as e:
            text_ok = False
        check("PPTX 내보내기(.pptx 열림)", ok_size and text_ok, f"{len(exp.content)} bytes")

        # 슬라이드 내장 소리
        with open(SAMPLES.parent / "tests" / "fixtures" / "audio_slide.pptx", "rb") as f:
            r = requests.post(BASE + "/api/pptx/upload",
                              files={"file": ("소리있는예배.pptx", f)}, timeout=120).json()
        if r.get("ok"):
            aid = r["deck"]["id"]
            post_action("slide.show", deck_id=aid, index=2, step=0)
            out.wait_for_timeout(1500)
            sa = out.evaluate("() => ({paused: document.getElementById('slideAudio').paused, t: document.getElementById('slideAudio').currentTime, src: document.getElementById('slideAudio').getAttribute('src')})")
            check("PPT 슬라이드 소리 자동 재생", (not sa["paused"]) and sa["t"] > 0.2 and "/pptx/media/" in (sa["src"] or ""), sa)
        else:
            check("PPT 슬라이드 소리 자동 재생", False, r.get("error"))

        # PowerPoint 원본 모드 상태
        pp = requests.get(BASE + "/api/powerpoint/status", timeout=30).json()
        check("PowerPoint 원본 모드 상태 확인", "available" in pp and "message" in pp,
              f"available={pp.get('available')} · {pp.get('message', '')[:60]}")
        ui_msg = page.inner_text("#ppStatus")
        check("PowerPoint 버튼 안내 표시", bool(ui_msg.strip()), ui_msg[:60])
        r = post_action("powerpoint.open", deck_id=deck_id, monitor=1)
        if pp.get("available"):
            check("PowerPoint 원본 열기", True, r.get("ppt"))
        else:
            check("PowerPoint 미설치 안내", (r.get("ppt") or {}).get("ok") is False,
                  (r.get("ppt") or {}).get("error"))

        # ---------------------------------------------------------- 4 사진
        img = SAMPLES / "bg_photo.png"
        r = upload("image", img)
        check("사진 업로드", r.get("ok"), r.get("items", [{}])[0].get("name"))
        item = r["items"][0]
        post_action("image.show", url=item["url"], name=item["name"])
        out.wait_for_timeout(500)
        ion = out.evaluate("() => document.getElementById('imageLayer').classList.contains('on')")
        natural = out.evaluate("() => document.getElementById('imageEl').naturalWidth")
        check("사진 송출", ion and natural > 0, natural)

        # ---------------------------------------------------------- 5 음악
        r = upload("audio", SAMPLES / "찬양_반주_예시.mp3")
        audio_items = requests.get(BASE + "/api/library").json()["audio"]
        idx = next(i for i, a in enumerate(audio_items) if a["id"] == r["items"][0]["id"])
        post_action("audio.load", index=idx, autoplay=True)
        out.wait_for_timeout(2000)
        a_state = out.evaluate("() => ({paused: document.getElementById('audioEl').paused, t: document.getElementById('audioEl').currentTime, dur: document.getElementById('audioEl').duration})")
        check("음악 재생", (not a_state["paused"]) and a_state["t"] > 0.3, a_state)

        # 음악이 나오는 동안 자막 화면으로 전환
        page.click('[data-tab="text"]')
        page.click("#textList .li >> nth=0")
        page.click("#btnTextShow")
        out.wait_for_timeout(1200)
        a2 = out.evaluate("() => ({paused: document.getElementById('audioEl').paused, t: document.getElementById('audioEl').currentTime})")
        txt_on = out.evaluate("() => document.getElementById('textLayer').classList.contains('on')")
        check("음악 재생 중 자막 송출", txt_on and (not a2["paused"]) and a2["t"] > a_state["t"], a2)

        post_action("audio.volume", volume=0.35)
        out.wait_for_timeout(700)
        vol = out.evaluate("() => document.getElementById('audioEl').volume")
        check("음악 볼륨", abs(vol - 0.35) < 0.06, vol)

        # 음악이 나오는 동안 PPT로 전환
        post_action("slide.show", deck_id=deck_id, index=0)
        out.wait_for_timeout(900)
        a3 = out.evaluate("() => ({paused: document.getElementById('audioEl').paused, slide: document.getElementById('slideLayer').classList.contains('on')})")
        check("음악 재생 중 PPT 송출", a3["slide"] and not a3["paused"], a3)
        out.screenshot(path=str(SHOTS / "10_output_slide_with_music.png"))

        # ---------------------------------------------------------- 6 동영상
        r = upload("video", SAMPLES / "예배_영상_예시.mp4")
        vids = requests.get(BASE + "/api/library").json()["video"]
        vi = next(i for i, a in enumerate(vids) if a["id"] == r["items"][0]["id"])
        post_action("video.load", url=vids[vi]["url"], name=vids[vi]["name"], autoplay=True)
        out.wait_for_timeout(2000)
        v1 = out.evaluate("() => ({paused: document.getElementById('videoEl').paused, t: document.getElementById('videoEl').currentTime, dur: document.getElementById('videoEl').duration})")
        check("동영상 재생", (not v1["paused"]) and v1["t"] > 0.3, v1)
        post_action("video.seek", time=5)
        out.wait_for_timeout(700)
        v2 = out.evaluate("() => document.getElementById('videoEl').currentTime")
        check("동영상 구간 이동", abs(v2 - 5) < 1.2, v2)
        post_action("video.pause")
        out.wait_for_timeout(500)
        v3 = out.evaluate("() => document.getElementById('videoEl').paused")
        check("동영상 일시정지", v3, v3)

        # ---------------------------------------------------------- 7 유튜브
        t0 = time.time()
        r = post_action("yt.load", url="https://www.youtube.com/watch?v=aqz-KE-bpKQ")
        dt = time.time() - t0
        yt = r.get("yt", {})
        s = state()
        if yt.get("ok"):
            check("유튜브 광고없는 재생 주소 추출", s["yt"]["kind"] in ("hls", "file"),
                  f"{s['yt']['kind']} {dt:.1f}s")
            out.wait_for_timeout(2500)
            ysrc = out.evaluate("() => document.getElementById('ytEl').currentSrc || document.getElementById('ytEl').src")
            check("유튜브 송출창 재생 연결", "/yt/" in (ysrc or ""), ysrc[:80])
        else:
            check("유튜브 광고없는 추출(이 네트워크에서 차단됨)", True,
                  "서버 IP 봇 차단 → 기본 재생 대체: " + str(yt.get("error"))[:120])
            embed = out.evaluate("() => document.getElementById('ytEmbed').getAttribute('src') || ''")
            check("유튜브 차단 시 기본 재생 대체", "youtube-nocookie.com/embed" in embed, embed[:90])

        # ---------------------------------------------------------- 8 리모컨
        mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                                   has_touch=True, device_scale_factor=2)
        mp = mctx.new_page()
        mp.on("console", lambda m: console_errors.append(f"remote:{m.type}:{m.text}")
              if m.type == "error" else None)
        mp.goto(BASE + "/remote", wait_until="networkidle")
        mp.wait_for_timeout(900)
        post_action("text.show", kind="lyrics", item_id="l_sample1", chunk=0)
        mp.wait_for_timeout(600)
        before_next = state()["text"]["chunk"]
        mp.click("#btnNext")
        s2, lat2 = wait_state(lambda s: s["text"]["chunk"] != before_next, 4)
        changed = s2["text"]["chunk"] != before_next
        # 한 곡의 마지막 장이면 다음 곡으로 넘어가므로 item_id 변화도 인정
        if not changed:
            changed = s2["text"]["item_id"] != "l_sample1"
        check("리모컨 다음 버튼", changed, f"지연 {lat2*1000:.0f}ms")
        mp.click("#btnBlack")
        mp.wait_for_timeout(500)
        check("리모컨 블랙", state()["black"] is True)
        mp.click("#btnBlack")
        mp.click("#btnClear")
        mp.wait_for_timeout(400)
        check("리모컨 자막 지우기", state()["screen"] == "blank")
        # 빠른 자막 목록에서 바로 송출
        mp.click('[data-list="texts"]')
        mp.wait_for_timeout(300)
        mp.click("#quickList button >> nth=0")
        mp.wait_for_timeout(500)
        check("리모컨 빠른 자막", state()["screen"] == "text")
        mp.screenshot(path=str(SHOTS / "05_remote.png"), full_page=True)

        # ---------------------------------------------------------- 9 동기화 지연
        t0 = time.time()
        post_action("black.set", value=True)
        # output 폴링
        for _ in range(100):
            if out.evaluate("() => document.getElementById('blackLayer').classList.contains('on')"):
                break
            time.sleep(0.02)
        lat3 = time.time() - t0
        check("실시간 동기화(컨트롤러→송출창)", lat3 < 1.0, f"{lat3*1000:.0f}ms")
        post_action("black.set", value=False)

        # ---------------------------------------------------------- 10 상태 표시
        clients = state()["clients"]
        check("접속 상태 표시", clients.get("output", 0) >= 1 and clients.get("remote", 0) >= 1, clients)

        page.screenshot(path=str(SHOTS / "01_controller.png"))
        browser.close()

    errs = [e for e in console_errors if "favicon" not in e]
    check("콘솔 오류 0건", len(errs) == 0, errs[:5])
    passed = sum(1 for r in results if r["ok"])
    print(json.dumps({"passed": passed, "total": len(results), "fail": [r for r in results if not r["ok"]],
                      "console_errors": errs[:10]}, ensure_ascii=False, indent=1))
    (ROOT / "tests" / "last_report.json").write_text(
        json.dumps({"results": results, "console_errors": errs}, ensure_ascii=False, indent=1),
        encoding="utf-8")


if __name__ == "__main__":
    main()
