"""테스트·시연용 예시 PPTX 생성 (실제 교회 예배 순서와 비슷한 8장)."""
from pathlib import Path

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parent.parent / "samples"
OUT.mkdir(exist_ok=True)


def gradient(path, c1, c2, w=1920, h=1080):
    img = Image.new("RGB", (w, h), c1)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=(
            int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t)))
    img.save(path)


def textbox(slide, text, x, y, w, h, size, color, bold=True, align=PP_ALIGN.CENTER,
            font="맑은 고딕", spacing=1.0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    lines = text.split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = line
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = font
        # 한글 글꼴
        from pptx.oxml.ns import qn
        from lxml import etree
        rPr = r._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = etree.SubElement(rPr, qn(tag))
            el.set("typeface", font)
    return tb


def bg(slide, color):
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = color


def main():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    navy = RGBColor(0x0B, 0x10, 0x20)
    gold = RGBColor(0xFF, 0xC2, 0x47)
    white = RGBColor(0xFF, 0xFF, 0xFF)
    soft = RGBColor(0xCB, 0xD8, 0xEF)

    gradient(OUT / "bg_cover.png", (10, 20, 48), (34, 26, 64))
    Image.new("RGB", (1200, 800), (18, 40, 38)).save(OUT / "bg_photo.png")

    # 1 표지
    s = prs.slides.add_slide(blank); bg(s, navy)
    s.shapes.add_picture(str(OUT / "bg_cover.png"), 0, 0, prs.slide_width, prs.slide_height)
    textbox(s, "주 일 예 배", 1, 2.0, 11.33, 1.6, 74, white)
    textbox(s, "2026. 12. 13. 오전 11시 · 덕신교회", 1, 3.7, 11.33, 0.7, 28, gold, bold=False)

    # 2 예배 순서
    s = prs.slides.add_slide(blank); bg(s, navy)
    textbox(s, "예배 순서", 1, 0.5, 11.33, 0.9, 40, gold)
    order = ["예배로의 초대 · 인도자", "찬 송 · 다같이", "대표 기도 · 기도자",
             "성경 봉독 · 독자", "설 교 · 담임목사", "봉 헌 · 다같이", "축 도 · 담임목사"]
    textbox(s, "\n".join(order), 1, 1.6, 11.33, 4.6, 25, white, bold=False, spacing=1.5)

    # 3 찬양
    s = prs.slides.add_slide(blank); bg(s, RGBColor(0x10, 0x1A, 0x30))
    textbox(s, "찬  양", 1, 0.6, 11.33, 0.9, 34, gold)
    textbox(s, "나 같은 죄인 살리신\n주 은혜 놀라와\n잃었던 생명 찾았고\n광명을 얻었네",
            1, 1.9, 11.33, 3.6, 44, white, bold=True, spacing=1.25)
    textbox(s, "찬송가 305장", 1, 6.1, 11.33, 0.6, 20, soft, bold=False)

    # 4 성경봉독
    s = prs.slides.add_slide(blank); bg(s, navy)
    textbox(s, "성경 봉독", 1, 0.5, 11.33, 0.8, 32, gold)
    textbox(s, "요한복음 3장 16절", 1, 1.25, 11.33, 0.7, 26, soft, bold=False)
    textbox(s, "하나님이 세상을 이처럼 사랑하사\n독생자를 주셨으니\n이는 저를 믿는 자마다\n멸망치 않고 영생을 얻게 하려 하심이니라",
            1, 2.2, 11.33, 3.4, 38, white, bold=True, spacing=1.3)

    # 5 설교
    s = prs.slides.add_slide(blank); bg(s, RGBColor(0x08, 0x14, 0x2A))
    s.shapes.add_picture(str(OUT / "bg_photo.png"), 0, 0, prs.slide_width, prs.slide_height)
    textbox(s, "오늘의 말씀", 1, 1.7, 11.33, 0.8, 28, gold)
    textbox(s, "사랑은 여기 있으니", 1, 2.6, 11.33, 1.2, 60, white)
    textbox(s, "요한복음 3:16 · 담임목사", 1, 4.0, 11.33, 0.7, 22, soft, bold=False)

    # 6 봉헌
    s = prs.slides.add_slide(blank); bg(s, navy)
    textbox(s, "봉  헌", 1, 1.5, 11.33, 1.1, 52, gold)
    textbox(s, "감사함으로 드리는 예물\n모든 것이 주님의 은혜입니다", 1, 2.9, 11.33, 1.8, 34, white, spacing=1.4)

    # 7 광고
    s = prs.slides.add_slide(blank); bg(s, RGBColor(0x0E, 0x18, 0x2C))
    textbox(s, "교회 소식", 1, 0.7, 11.33, 0.9, 38, gold)
    textbox(s, "· 오늘 오후 2시 구역장 모임 (본당)\n· 수요예배 오후 7시 30분\n· 성탄절 연합예배 준비 모임 안내",
            1, 1.9, 11.33, 3.0, 26, white, bold=False, align=PP_ALIGN.LEFT, spacing=1.6)
    textbox(s, "덕신교회", 8.6, 6.2, 3.4, 0.7, 18, soft, bold=False, align=PP_ALIGN.RIGHT)

    # 8 축도
    s = prs.slides.add_slide(blank); bg(s, navy)
    textbox(s, "주님의 평강이\n함께 하시기를", 1, 2.3, 11.33, 2.4, 54, white, spacing=1.3)
    textbox(s, "덕신교회", 1, 5.4, 11.33, 0.8, 24, gold)

    out = OUT / "주일예배_예시.pptx"
    prs.save(out)
    print("saved", out, out.stat().st_size)


if __name__ == "__main__":
    main()
