"""최종 레이아웃 스크린샷 (깨끗한 데이터로)."""
import os
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:8805")
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT.parent / "deoksin-presenter-shots"
SHOTS.mkdir(exist_ok=True)


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = b.new_context(viewport={"width": 1512, "height": 900})
        page = ctx.new_page()
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(1400)

        # 대기화면 송출창
        out = ctx.new_page()
        out.set_viewport_size({"width": 1920, "height": 1080})
        out.goto(BASE + "/output?window=1", wait_until="networkidle")
        out.wait_for_timeout(1000)
        out.screenshot(path=str(SHOTS / "06_output_standby.png"))

        # 자막 송출 후 컨트롤러
        requests.post(BASE + "/api/do", json={"action": "text.show", "kind": "text",
                                              "item_id": "t_welcome", "chunk": 0})
        page.wait_for_timeout(800)
        page.screenshot(path=str(SHOTS / "01_controller.png"))

        # 스타일 창
        page.click("#btnStyle")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "03_style_modal.png"))
        page.click("#styleModal .close")
        page.wait_for_timeout(200)

        # 찬양 가사 탭 + 송출
        page.click('[data-tab="lyrics"]')
        page.wait_for_timeout(300)
        page.click("#lyricList .li >> nth=0")
        page.click("#btnLyricShow")
        page.wait_for_timeout(900)
        page.screenshot(path=str(SHOTS / "02_controller_lyrics.png"))
        out.screenshot(path=str(SHOTS / "07_output_lyrics.png"))

        # PPT 등록 + 편집 화면
        page.click('[data-tab="ppt"]')
        page.set_input_files("#deckFile", str(ROOT / "samples" / "주일예배_예시.pptx"))
        page.wait_for_timeout(2600)
        page.click("#slideRail .thumb >> nth=1")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "04_ppt_editor.png"))
        page.click("#btnStepNext")
        page.click("#btnStepNext")
        page.click("#btnStepNext")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "13_step_editor.png"))

        decks = requests.get(BASE + "/api/pptx").json()["decks"]
        did = decks[0]["id"]
        for idx, name in ((0, "08_output_slide_cover.png"), (3, "09_output_slide_verse.png")):
            requests.post(BASE + "/api/do", json={"action": "slide.show", "deck_id": did, "index": idx})
            out.wait_for_timeout(800)
            out.screenshot(path=str(SHOTS / name))

        # 음악 탭 (재생 중)
        requests.post(BASE + "/api/do", json={"action": "text.show", "kind": "text",
                                              "item_id": "t_welcome", "chunk": 0})
        page.click('[data-tab="audio"]')
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "10_audio_tab.png"))

        # 리모컨
        mctx = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                             has_touch=True, device_scale_factor=2)
        mp = mctx.new_page()
        mp.goto(BASE + "/remote", wait_until="networkidle")
        mp.wait_for_timeout(1000)
        mp.screenshot(path=str(SHOTS / "05_remote.png"), full_page=True)

        b.close()
    print("done")


if __name__ == "__main__":
    main()
