"""레이아웃 검증 스크린샷."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT.parent / "deoksin-presenter-shots"
SHOTS.mkdir(exist_ok=True)
errors = []


def hook(page, name):
    page.on("console", lambda m: errors.append(f"[{name}] console {m.type}: {m.text}")
            if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(f"[{name}] pageerror: {e}"))


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1512, "height": 900})
        page = ctx.new_page()
        hook(page, "controller")
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(SHOTS / "01_controller.png"))

        # 자막 송출
        page.request.post(BASE + "/api/do", data={"action": "text.show",
                                                 "kind": "lyrics",
                                                 "item_id": "l_sample1", "chunk": 0})
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "02_controller_lyrics.png"))

        # PPT 등록
        page.click('[data-tab="ppt"]')
        page.set_input_files("#deckFile", str(ROOT / "samples" / "주일예배_예시.pptx"))
        page.wait_for_timeout(2500)
        page.screenshot(path=str(SHOTS / "04_ppt_editor.png"))

        # 송출창
        out = ctx.new_page()
        hook(out, "output")
        out.set_viewport_size({"width": 1920, "height": 1080})
        out.goto(BASE + "/output?window=1", wait_until="networkidle")
        out.wait_for_timeout(1200)
        out.screenshot(path=str(SHOTS / "06_output_lyrics.png"))

        page.request.post(BASE + "/api/do", data={"action": "slide.show", "deck_id": "X", "index": 2})
        decks = page.request.get(BASE + "/api/pptx").json()["decks"]
        if decks:
            did = decks[0]["id"]
            page.request.post(BASE + "/api/do", data={"action": "slide.show", "deck_id": did, "index": 1})
            page.wait_for_timeout(700)
            out.screenshot(path=str(SHOTS / "07_output_slide.png"))

        # 리모컨
        mctx = browser.new_context(viewport={"width": 390, "height": 844},
                                   device_scale_factor=2, is_mobile=True, has_touch=True)
        mp = mctx.new_page()
        hook(mp, "remote")
        mp.goto(BASE + "/remote", wait_until="networkidle")
        mp.wait_for_timeout(1200)
        mp.screenshot(path=str(SHOTS / "05_remote.png"), full_page=True)

        browser.close()

    print(json.dumps({"errors": errors}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
