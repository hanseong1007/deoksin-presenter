"""PPTX 가져오기 시험용 '어려운' 발표 파일 생성 (tests/fixtures/torture.pptx).

실제 교회 PPT에서 흔히 깨지던 요소를 모두 담는다:
- 4:3 슬라이드 크기, 마스터/레이아웃 자리표시자(위치·글꼴·글머리표 상속)
- 테마 색(schemeClr · lumMod/lumOff), 그라데이션 배경
- 채우기 있는 꾸밈 도형, 둥근 사각형(회전), 원(그림 채우기), 연결선
- 그룹 도형(자식 좌표 확대 변환 포함)
- 표(셀 병합·셀 채우기·글자 크기)
- 그림 크롭·회전
- 문단 여러 조각(run)·줄 간격(포인트/배수)·앞뒤 여백·글머리표·자동 번호·빈 문단
- 자동 맞춤(normAutofit fontScale), 여백(lIns 등), 세로쓰기
"""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "fixtures"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def a(t):
    return "{%s}%s" % (A, t)


def p(t):
    return "{%s}%s" % (P, t)


def _add_lnspc(par, kind, val):
    pPr = par._p.get_or_add_pPr()
    for tag in ("lnSpc", "spcBef", "spcAft"):
        old = pPr.find(a(tag))
        if old is not None and tag == {"pct": "lnSpc", "pts": "lnSpc"}.get(kind, ""):
            pPr.remove(old)
    el = etree.SubElement(pPr, a(kind[0]))
    child = etree.SubElement(el, a(kind[1]))
    child.set("val", str(val))
    # schema 순서: lnSpc, spcBef, spcAft 가 먼저
    pPr.remove(el)
    pPr.insert(0, el)
    return el


def _bullet(par, xml):
    pPr = par._p.get_or_add_pPr()
    for tag in ("buNone", "buChar", "buAutoNum"):
        old = pPr.find(a(tag))
        if old is not None:
            pPr.remove(old)
    pPr.append(etree.fromstring(xml))


def _set_theme_color_alpha(fill_el, lum_mod=None, lum_off=None):
    pass


def main():
    prs = Presentation()  # 기본 4:3 (10in × 7.5in)
    blank = prs.slide_layouts[6]
    navy = RGBColor(0x10, 0x1A, 0x30)
    gold = RGBColor(0xFF, 0xC2, 0x47)

    # ---------------------------------------------------------- 1 자리표시자 상속
    s = prs.slides.add_slide(prs.slide_layouts[1])  # Title and Content
    s.shapes.title.text = "자리표시자 제목"
    body = s.placeholders[1].text_frame
    body.text = "첫째 항목 — 레이아웃 위치·글꼴·글머리표를 그대로 물려받습니다"
    p2 = body.add_paragraph()
    p2.text = "둘째 항목"
    p3 = body.add_paragraph()
    p3.text = "하위 항목"
    p3.level = 1

    # ---------------------------------------------------------- 2 테마 색
    s = prs.slides.add_slide(blank)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor(0xFC, 0xFB, 0xF7)
    tb = s.shapes.add_textbox(Inches(0.6), Inches(0.5), Inches(8.8), Inches(1.0))
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "테마 색 accent1 글자"
    r.font.size = Pt(36)
    r.font.bold = True
    r.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
    tb2 = s.shapes.add_textbox(Inches(0.6), Inches(1.5), Inches(8.8), Inches(1.0))
    r2 = tb2.text_frame.paragraphs[0].add_run()
    r2.text = "테마 색 accent2 + 밝게(lumMod/lumOff)"
    r2.font.size = Pt(30)
    r2.font.color.theme_color = MSO_THEME_COLOR.ACCENT_2
    # lumMod 60% + lumOff 40% 를 직접 붙인다
    clr = r2._r.find(".//" + a("schemeClr"))
    lm = etree.SubElement(clr, a("lumMod"))
    lm.set("val", "60000")
    lo = etree.SubElement(clr, a("lumOff"))
    lo.set("val", "40000")
    box = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(2.8), Inches(4.0), Inches(1.6))
    box.fill.solid()
    box.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_3
    box.line.color.rgb = RGBColor(0x20, 0x20, 0x20)
    box.line.width = Pt(2.25)
    box.text_frame.text = "테마 채우기 상자"
    for rr in box.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(28)
        rr.font.bold = True
        rr.font.color.theme_color = MSO_THEME_COLOR.BACKGROUND_1

    # ---------------------------------------------------------- 3 도형·그룹·선
    s = prs.slides.add_slide(blank)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = navy
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(0.5), Inches(8.8), Inches(0.14))
    bar.fill.solid()
    bar.fill.fore_color.rgb = gold
    bar.line.fill.background()
    rnd = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.6), Inches(1.0), Inches(3.6), Inches(1.2))
    rnd.fill.solid()
    rnd.fill.fore_color.rgb = RGBColor(0x22, 0x44, 0x88)
    rnd.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    rnd.line.width = Pt(1.5)
    rnd.rotation = 8
    rnd.text_frame.text = "둥근 상자 (8° 회전)"
    for rr in rnd.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(24)
        rr.font.bold = True
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    ell = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(4.8), Inches(1.0), Inches(2.4), Inches(1.6))
    try:
        ell.fill.gradient()
        ell.fill.gradient_angle = 45
        ell.fill.gradient_stops[0].color.rgb = RGBColor(0xFF, 0x80, 0x30)
        ell.fill.gradient_stops[1].color.rgb = RGBColor(0x80, 0x20, 0xC0)
    except Exception:
        ell.fill.solid()
        ell.fill.fore_color.rgb = RGBColor(0xFF, 0x80, 0x30)
    ell.line.fill.background()
    ell.text_frame.text = "그라데이션 원"
    for rr in ell.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(22)
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    conn = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(0.6), Inches(2.7), Inches(9.4), Inches(2.7))
    conn.line.color.rgb = gold
    conn.line.width = Pt(3)
    # 그룹: 자식 두 개 → 그룹 ext 를 2배로 늘려 확대 변환을 확인
    grp = s.shapes.add_group_shape()
    g1 = grp.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(3.1), Inches(1.6), Inches(0.8))
    g1.fill.solid()
    g1.fill.fore_color.rgb = RGBColor(0x2E, 0x86, 0xAB)
    g1.line.fill.background()
    g1.text_frame.text = "그룹 상자"
    for rr in g1.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(20)
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    g2 = grp.shapes.add_textbox(Inches(2.7), Inches(3.2), Inches(2.6), Inches(0.7))
    g2.text_frame.text = "그룹 안 글자"
    for rr in g2.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(22)
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    # python-pptx 가 계산한 그룹 범위를 유지하면서 ext 를 1.5배로 (자식도 1.5배 확대)
    gx = grp._element.find(p("grpSpPr")).find(a("xfrm"))
    try:
        ext = gx.find(a("ext"))
        cx = int(ext.get("cx"))
        cy = int(ext.get("cy"))
        ext.set("cx", str(int(cx * 1.5)))
        ext.set("cy", str(int(cy * 1.5)))
    except Exception:
        pass

    # ---------------------------------------------------------- 4 표
    s = prs.slides.add_slide(blank)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    tbl_shape = s.shapes.add_table(3, 3, Inches(0.8), Inches(0.8), Inches(8.4), Inches(4.2))
    tbl = tbl_shape.table
    tbl.cell(0, 0).merge(tbl.cell(0, 1))
    headers = [("주일 예배 순서", None), None, ("시간", None)]
    tbl.cell(0, 0).text = "주일 예배 순서"
    tbl.cell(0, 2).text = "시간"
    tbl.cell(1, 0).text = "찬송"
    tbl.cell(1, 1).text = "다같이"
    tbl.cell(1, 2).text = "11:05"
    tbl.cell(2, 0).text = "설교"
    tbl.cell(2, 1).text = "담임목사"
    tbl.cell(2, 2).text = "11:20"
    for ri in range(3):
        for ci in range(3):
            cell = tbl.cell(ri, ci)
            if ri == 0:
                try:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(0x1F, 0x3B, 0x74)
                except Exception:
                    pass
            for par in cell.text_frame.paragraphs:
                for rr in par.runs:
                    rr.font.size = Pt(20 if ri == 0 else 16)
                    rr.font.bold = (ri == 0)
                    rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if ri == 0 else RGBColor(0x22, 0x22, 0x22)

    # ---------------------------------------------------------- 5 그림(크롭·회전·그림 채우기)
    s = prs.slides.add_slide(blank)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor(0x06, 0x0A, 0x14)
    pic = s.shapes.add_picture(str(ROOT / "samples" / "bg_photo.png"), Inches(0.5), Inches(0.5),
                               Inches(3.2), Inches(2.2))
    try:
        pic.crop_left = 0.25
        pic.crop_right = 0.10
        pic.crop_top = 0.05
    except Exception:
        pass
    pic2 = s.shapes.add_picture(str(ROOT / "samples" / "bg_cover.png"), Inches(4.4), Inches(0.6),
                                Inches(3.2), Inches(2.2))
    try:
        pic2.rotation = 12
    except Exception:
        pass
    cap = s.shapes.add_textbox(Inches(0.5), Inches(3.0), Inches(6.0), Inches(0.6))
    cap.text_frame.text = "크롭(왼쪽 25%·오른쪽 10%) · 가운데 그림 12° 회전"
    for rr in cap.text_frame.paragraphs[0].runs:
        rr.font.size = Pt(18)
        rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    # 그림 채우기(blipFill) 타원
    pic3 = s.shapes.add_picture(str(ROOT / "samples" / "bg_cover.png"), Inches(0.5), Inches(4.2),
                                Inches(1.0), Inches(1.0))
    blip = pic3._element.blipFill.find(a("blip"))
    pic3._element.getparent().remove(pic3._element)
    oval = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(7.6), Inches(3.6), Inches(1.8), Inches(1.8))
    oval.line.color.rgb = gold
    oval.line.width = Pt(2)
    spPr = oval._element.spPr
    for tag in ("solidFill", "noFill", "gradFill", "blipFill", "pattFill", "grpFill"):
        old = spPr.find(a(tag))
        if old is not None:
            spPr.remove(old)
    bf = etree.SubElement(spPr, a("blipFill"))
    bf.append(blip)
    st = etree.SubElement(bf, a("stretch"))
    etree.SubElement(st, a("fillRect"))
    ln = spPr.find(a("ln"))
    if ln is not None:
        spPr.remove(bf)
        ln.addprevious(bf)

    # ---------------------------------------------------------- 6 글자 모양
    s = prs.slides.add_slide(blank)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor(0xFB, 0xF7, 0xEC)
    tb = s.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9.0), Inches(2.4))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.BOTTOM
    bodyPr = tf._txBody.find(a("bodyPr"))
    bodyPr.set("lIns", str(int(Inches(0.4))))
    bodyPr.set("tIns", str(int(Inches(0.2))))
    bodyPr.set("rIns", str(int(Inches(0.3))))
    bodyPr.set("bIns", str(int(Inches(0.1))))
    for child in list(bodyPr):
        if child.tag in (a("normAutofit"), a("spAutoFit"), a("noAutofit")):
            bodyPr.remove(child)
    na = etree.SubElement(bodyPr, a("normAutofit"))
    na.set("fontScale", "65000")
    na.set("lnSpcReduction", "20000")
    par = tf.paragraphs[0]
    par.alignment = PP_ALIGN.CENTER
    _add_lnspc(par, ("lnSpc", "spcPct"), 150000)
    r1 = par.add_run()
    r1.text = "붉은 글자 "
    r1.font.size = Pt(36)
    r1.font.bold = True
    r1.font.color.rgb = RGBColor(0xC0, 0x20, 0x20)
    r2 = par.add_run()
    r2.text = "검은 글자"
    r2.font.size = Pt(28)
    r2.font.color.rgb = RGBColor(0x10, 0x10, 0x10)
    par2 = tf.add_paragraph()
    par2.alignment = PP_ALIGN.LEFT
    _add_lnspc(par2, ("lnSpc", "spcPts"), 3000)
    _bullet(par2, '<a:buChar xmlns:a="%s" char="★"/>' % A)
    ppr2 = par2._p.get_or_add_pPr()
    ppr2.set("marL", str(int(Inches(0.45))))
    ppr2.set("indent", str(int(-Inches(0.3))))
    rr = par2.add_run()
    rr.text = "별표 글머리 항목"
    rr.font.size = Pt(26)
    rr.font.color.rgb = RGBColor(0x20, 0x50, 0x90)
    par3 = tf.add_paragraph()
    par3.alignment = PP_ALIGN.RIGHT
    _bullet(par3, '<a:buAutoNum xmlns:a="%s" type="arabicPeriod" startAt="3"/>' % A)
    rr3 = par3.add_run()
    rr3.text = "자동 번호 항목"
    rr3.font.size = Pt(24)
    rr3.font.color.rgb = RGBColor(0x30, 0x30, 0x30)
    par4 = tf.add_paragraph()
    end = par4._p.find(a("endParaRPr"))
    if end is None:
        end = etree.SubElement(par4._p, a("endParaRPr"))
    end.set("sz", "2400")
    # 다른 상자: 자동 맞춤 없음(sspAutoFit)·가운데 정렬 문단
    tb2 = s.shapes.add_textbox(Inches(0.5), Inches(3.1), Inches(9.0), Inches(1.4))
    tf2 = tb2.text_frame
    tf2.word_wrap = True
    tf2.vertical_anchor = MSO_ANCHOR.TOP
    bp2 = tf2._txBody.find(a("bodyPr"))
    for child in list(bp2):
        if child.tag in (a("normAutofit"), a("spAutoFit"), a("noAutofit")):
            bp2.remove(child)
    etree.SubElement(bp2, a("spAutoFit"))
    q = tf2.paragraphs[0]
    q.alignment = PP_ALIGN.JUSTIFY
    rq = q.add_run()
    rq.text = "양쪽 정렬 문단입니다. 한글 문장이 상자 너비에 맞춰 줄바꿈되고 줄 간격이 적용됩니다."
    rq.font.size = Pt(22)
    rq.font.color.rgb = RGBColor(0x33, 0x33, 0x33)

    # ---------------------------------------------------------- 7 그라데이션 배경·세로쓰기
    s = prs.slides.add_slide(blank)
    try:
        s.background.fill.gradient()
        s.background.fill.gradient_angle = 90
        s.background.fill.gradient_stops[0].color.rgb = RGBColor(0x0B, 0x10, 0x20)
        s.background.fill.gradient_stops[1].color.rgb = RGBColor(0x30, 0x1A, 0x50)
    except Exception:
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = RGBColor(0x0B, 0x10, 0x20)
    vt = s.shapes.add_textbox(Inches(7.6), Inches(0.6), Inches(1.4), Inches(6.0))
    bodyPr = vt.text_frame._txBody.find(a("bodyPr"))
    bodyPr.set("vert", "eaVert")
    rr = vt.text_frame.paragraphs[0].add_run()
    rr.text = "세로쓰기 제목"
    rr.font.size = Pt(36)
    rr.font.bold = True
    rr.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "torture.pptx"
    prs.save(str(out))
    print("saved", out, out.stat().st_size)


if __name__ == "__main__":
    main()
