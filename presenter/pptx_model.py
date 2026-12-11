"""PowerPoint(.pptx) 가져오기 / 내보내기.

화면에서 편집할 수 있도록 슬라이드를 JSON 모델로 바꾸고, 다시 .pptx로 저장한다.
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

ALIGN_FROM_PPT = {1: "left", 2: "center", 3: "right", 4: "justify"}
ALIGN_TO_PPT = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
ANCHOR_FROM_PPT = {1: "top", 3: "middle", 4: "bottom", 2: "top"}
ANCHOR_TO_PPT = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                 "bottom": MSO_ANCHOR.BOTTOM}


def _hex(color, default=None):
    try:
        if color is not None and color.type is not None and color.rgb is not None:
            return "#" + str(color.rgb)
    except Exception:
        pass
    return default


def _rgb(value: str) -> RGBColor:
    v = (value or "#000000").lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return RGBColor(int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
    except Exception:
        return RGBColor(0, 0, 0)


def _set_typeface(run, font_name: str):
    """한글 글꼴(ea)까지 지정한다. font.name은 라틴 문자만 바꾼다."""
    try:
        run.font.name = font_name
    except Exception:
        pass
    try:
        rPr = run._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):
            el = rPr.find(qn(tag))
            if el is None:
                from lxml import etree
                el = etree.SubElement(rPr, qn(tag))
            el.set("typeface", font_name)
    except Exception:
        pass


def _fill_hex(shape):
    try:
        fill = shape.fill
        if fill.type == 1:  # solid
            return _hex(fill.fore_color)
    except Exception:
        pass
    return None


def _group_transform(group):
    """그룹 안 자식 좌표(EMU)를 슬라이드 좌표로 바꾸는 비율/오프셋."""
    try:
        grpPr = group._element.find(qn("p:grpSpPr"))
        xfrm = grpPr.find(qn("a:xfrm"))
        off = xfrm.find(qn("a:off"))
        ext = xfrm.find(qn("a:ext"))
        chOff = xfrm.find(qn("a:chOff"))
        chExt = xfrm.find(qn("a:chExt"))
        ox, oy = int(off.get("x")), int(off.get("y"))
        cx, cy = int(ext.get("cx")), int(ext.get("cy"))
        chx, chy = int(chOff.get("x")), int(chOff.get("y"))
        chcx, chcy = int(chExt.get("cx")), int(chExt.get("cy"))
        if chcx and chcy:
            return (ox, oy, cx / chcx, cy / chcy, chx, chy)
    except Exception:
        pass
    return None


def _box(shape, W, H, tf=None):
    left = shape.left if shape.left is not None else 0
    top = shape.top if shape.top is not None else 0
    width = shape.width if shape.width is not None else 0
    height = shape.height if shape.height is not None else 0
    if tf:
        ox, oy, sx, sy, chx, chy = tf
        x = ox + (left - chx) * sx
        y = oy + (top - chy) * sy
        w = width * sx
        h = height * sy
    else:
        x, y, w, h = left, top, width, height
    return {
        "x": round(max(0.0, x / W), 5),
        "y": round(max(0.0, y / H), 5),
        "w": round(min(1.0, w / W), 5),
        "h": round(min(1.0, h / H), 5),
    }


def _text_shape(shape, W, H, tf=None):
    tframe = shape.text_frame
    paragraphs = []
    default_size = 18.0
    font_name = "Malgun Gothic"
    for p in tframe.paragraphs:
        runs = list(p.runs)
        text = "".join(r.text for r in runs) if runs else (p.text or "")
        size = None
        bold = None
        italic = None
        color = None
        for r in runs:
            try:
                if r.font.size is not None:
                    size = round(r.font.size.pt, 1)
                    break
            except Exception:
                continue
        for r in runs:
            try:
                if r.font.bold is not None:
                    bold = bool(r.font.bold)
                    break
            except Exception:
                continue
        for r in runs:
            c = _hex(r.font.color)
            if c:
                color = c
                break
        for r in runs:
            try:
                if r.font.name:
                    font_name = r.font.name
                    break
            except Exception:
                pass
        try:
            if p.font.size is not None:
                size = round(p.font.size.pt, 1)
        except Exception:
            pass
        align = ALIGN_FROM_PPT.get(getattr(p.alignment, "value", None) if p.alignment is not None else None,
                                   "center")
        paragraphs.append({
            "text": text,
            "size": size if size else default_size,
            "bold": bool(bold) if bold is not None else False,
            "italic": bool(italic) if italic is not None else False,
            "color": color or "#FFFFFF",
            "align": align,
        })
    if not paragraphs:
        return None
    try:
        valign = ANCHOR_FROM_PPT.get(getattr(tframe.vertical_anchor, "value", None), "middle")
    except Exception:
        valign = "middle"
    align = paragraphs[0]["align"]
    box = _box(shape, W, H, tf)
    return {
        "type": "text",
        "id": uuid.uuid4().hex[:8],
        "pptx_id": str(getattr(shape, "shape_id", "")),
        **box,
        "align": align,
        "valign": valign,
        "paragraphs": paragraphs,
        "font": font_name,
        "fill": _fill_hex(shape),
        "name": shape.name,
    }


def _picture_shape(shape, W, H, deck_id, images_dir: Path, counter, tf=None):
    try:
        image = shape.image
    except Exception:
        return None
    fname = f"img{counter[0]}.{image.ext}"
    counter[0] += 1
    try:
        (images_dir / fname).write_bytes(image.blob)
    except Exception:
        return None
    crop = [0.0, 0.0, 0.0, 0.0]
    try:
        crop = [float(shape.crop_left or 0), float(shape.crop_top or 0),
                float(shape.crop_right or 0), float(shape.crop_bottom or 0)]
    except Exception:
        pass
    return {
        "type": "image",
        "id": uuid.uuid4().hex[:8],
        "pptx_id": str(getattr(shape, "shape_id", "")),
        **_box(shape, W, H, tf),
        "src": f"/pptx/image/{deck_id}/{fname}",
        "file": fname,
        "crop": crop,
        "name": shape.name,
    }


def _table_shape(shape, W, H, tf=None):
    table = shape.table
    rows = []
    for row in table.rows:
        rows.append([cell.text for cell in row.cells])
    size = 18.0
    color = "#FFFFFF"
    try:
        for cell in table.rows[0].cells:
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    if r.font.size:
                        size = round(r.font.size.pt, 1)
                    c = _hex(r.font.color)
                    if c:
                        color = c
                    break
    except Exception:
        pass
    return {
        "type": "table",
        "id": uuid.uuid4().hex[:8],
        "pptx_id": str(getattr(shape, "shape_id", "")),
        **_box(shape, W, H, tf),
        "rows": rows,
        "size": size,
        "color": color,
        "fill": _fill_hex(shape),
        "name": shape.name,
    }


def _shape_to_models(shape, W, H, deck_id, images_dir, counter, tf=None):
    out = []
    try:
        stype = shape.shape_type
    except Exception:
        stype = None
    if stype == MSO_SHAPE_TYPE.GROUP:
        inner = _group_transform(shape)
        for child in shape.shapes:
            out.extend(_shape_to_models(child, W, H, deck_id, images_dir, counter, inner or tf))
        return out
    if stype == MSO_SHAPE_TYPE.PICTURE:
        m = _picture_shape(shape, W, H, deck_id, images_dir, counter, tf)
        if m:
            out.append(m)
        return out
    if getattr(shape, "has_table", False) and shape.has_table:
        try:
            out.append(_table_shape(shape, W, H, tf))
            return out
        except Exception:
            pass
    if getattr(shape, "has_chart", False) and shape.has_chart:
        return out
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        if (shape.text_frame.text or "").strip() == "":
            return out
        m = _text_shape(shape, W, H, tf)
        if m:
            out.append(m)
    return out


def _timing_steps(slide, known_ids):
    """PowerPoint 애니메이션(클릭할 때 한 컷씩) 순서를 읽는다."""
    timing = slide.element.find(qn("p:timing"))
    if timing is None:
        return []
    main = None
    for ctn in timing.iter(qn("p:cTn")):
        if ctn.get("nodeType") == "mainSeq":
            main = ctn
            break
    if main is None:
        return []
    holder = main.find(qn("p:childTnLst"))
    if holder is None:
        return []
    groups = []
    for par in holder.findall(qn("p:par")):
        items, seen = [], set()
        for tgt in par.iter(qn("p:spTgt")):
            sid = tgt.get("spid")
            if not sid or sid not in known_ids:
                continue
            item = {"sid": sid}
            tx = tgt.find(qn("p:txEl"))
            if tx is not None:
                rng = tx.find(qn("p:pRg"))
                if rng is not None:
                    try:
                        item["from"] = int(rng.get("st", "0"))
                        item["to"] = int(rng.get("end", item["from"]))
                    except Exception:
                        pass
            key = (item["sid"], item.get("from"), item.get("to"))
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
        if items:
            groups.append(items)
    return groups


def _auto_steps(slide):
    """애니메이션 정보가 없을 때: 글자 상자의 두 번째 줄부터 한 줄씩 등장."""
    texts = [sh for sh in slide.get("shapes", []) if sh.get("type") == "text"]
    texts.sort(key=lambda sh: (round(sh.get("y", 0), 3), round(sh.get("x", 0), 3)))
    groups = []
    for sh in texts:
        paras = sh.get("paragraphs") or []
        for i in range(1, len(paras)):
            if not (paras[i].get("text") or "").strip():
                continue
            groups.append([{"sid": sh["id"], "from": i, "to": i}])
    return groups


def _slide_audio(slide, deck_folder, index, deck_id):
    """슬라이드에 들어 있는 소리(mp3·wav·m4a)를 꺼내 온다."""
    out = []
    try:
        rels = list(slide.part.rels.values())
    except Exception:
        return out
    media_dir = deck_folder / "media"
    for rel in rels:
        try:
            if not rel.reltype.endswith("/audio"):
                continue
            part = rel.target_part
            name = str(part.partname).rsplit("/", 1)[-1]
            media_dir.mkdir(parents=True, exist_ok=True)
            target = media_dir / f"s{index}_{name}"
            target.write_bytes(part.blob)
            out.append({"file": target.name,
                        "url": f"/pptx/media/{deck_id}/{target.name}"})
        except Exception:
            continue
    return out


def _slide_bg(slide):
    try:
        fill = slide.background.fill
        if fill.type == 1:
            return _hex(fill.fore_color)
    except Exception:
        pass
    return None


def _notes(slide):
    try:
        return slide.notes_slide.notes_text_frame.text or ""
    except Exception:
        return ""


def import_pptx(src: Path, deck_id: str, deck_folder: Path) -> dict:
    prs = Presentation(str(src))
    W = prs.slide_width
    H = prs.slide_height
    images_dir = deck_folder / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    counter = [0]
    slides = []
    warnings = []
    for si, slide in enumerate(prs.slides):
        shapes = []
        try:
            for shape in slide.shapes:
                shapes.extend(_shape_to_models(shape, W, H, deck_id, images_dir, counter))
        except Exception as exc:  # 한 슬라이드가 깨져도 나머지는 살린다
            warnings.append(f"{si + 1}번 슬라이드 일부를 읽지 못했습니다: {exc}")
        slide_model = {
            "id": uuid.uuid4().hex[:8],
            "bg": _slide_bg(slide),
            "bg_image": "",
            "shapes": shapes,
            "notes": _notes(slide),
        }
        known = {sh.get("pptx_id"): sh.get("id") for sh in shapes if sh.get("pptx_id")}
        groups = []
        for group in _timing_steps(slide, known):
            converted = []
            for item in group:
                sid = known.get(item["sid"])
                if not sid:
                    continue
                entry = {"sid": sid}
                if "from" in item:
                    entry["from"] = item["from"]
                    entry["to"] = item.get("to", item["from"])
                converted.append(entry)
            if converted:
                groups.append(converted)
        slide_model["steps"] = groups
        slide_model["steps_auto"] = False
        if not groups:
            auto = _auto_steps(slide_model)
            if auto:
                slide_model["steps"] = auto
                slide_model["steps_auto"] = True
        audios = _slide_audio(slide, deck_folder, si + 1, deck_id)
        slide_model["audio"] = audios[0] if audios else None
        slide_model["audios"] = audios
        slides.append(slide_model)
    return {
        "id": deck_id,
        "name": src.name,
        "width": int(W),
        "height": int(H),
        "slides": slides,
        "warnings": warnings,
        "created": time.time(),
    }


# ------------------------------------------------------------- 내보내기

def _add_text(slide, sh, W, H, deck):
    box = slide.shapes.add_textbox(
        Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
        Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Emu(0)
    tf.margin_top = tf.margin_bottom = Emu(0)
    tf.vertical_anchor = ANCHOR_TO_PPT.get(sh.get("valign", "middle"), MSO_ANCHOR.MIDDLE)
    if sh.get("fill"):
        try:
            box.fill.solid()
            box.fill.fore_color.rgb = _rgb(sh["fill"])
        except Exception:
            pass
    else:
        try:
            box.fill.background()
        except Exception:
            pass
    font_name = sh.get("font") or "Malgun Gothic"
    paras = sh.get("paragraphs") or [{"text": "", "size": 18}]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ALIGN_TO_PPT.get(para.get("align", sh.get("align", "center")), PP_ALIGN.CENTER)
        p.line_spacing = 1.0
        r = p.add_run()
        r.text = para.get("text", "")
        r.font.size = Pt(para.get("size", 18))
        r.font.bold = bool(para.get("bold"))
        r.font.italic = bool(para.get("italic"))
        color = para.get("color") or "#FFFFFF"
        r.font.color.rgb = _rgb(color)
        _set_typeface(r, font_name)


def _add_image(slide, sh, W, H, deck):
    img = _deck_image_path(deck["id"], sh)
    if not img:
        return
    slide.shapes.add_picture(str(img), Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
                             Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))


def _deck_image_path(deck_id, sh):
    from presenter import store
    name = sh.get("file")
    if not name:
        src = sh.get("src") or ""
        name = src.rsplit("/", 1)[-1]
    p = store.deck_path(deck_id) / "images" / name
    return p if p.exists() else None


def _add_table(slide, sh, W, H, deck):
    rows = sh.get("rows") or []
    if not rows:
        return
    nrows, ncols = len(rows), max(len(r) for r in rows)
    shape = slide.shapes.add_table(
        nrows, ncols, Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
        Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))
    table = shape.table
    for ri, row in enumerate(rows):
        for ci in range(ncols):
            cell = table.cell(ri, ci)
            cell.text = row[ci] if ci < len(row) else ""
            for p in cell.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(sh.get("size", 18))
                    r.font.color.rgb = _rgb(sh.get("color") or "#000000")
                    _set_typeface(r, "Malgun Gothic")


def export_pptx(deck: dict, out_path: Path) -> Path:
    prs = Presentation()
    prs.slide_width = Emu(int(deck.get("width") or 12192000))
    prs.slide_height = Emu(int(deck.get("height") or 6858000))
    W, H = prs.slide_width, prs.slide_height
    blank = prs.slide_layouts[6]
    for s in deck.get("slides", []):
        slide = prs.slides.add_slide(blank)
        try:
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = _rgb(s.get("bg") or "#000000")
        except Exception:
            pass
        bgimg = s.get("bg_image")
        if bgimg:
            p = _deck_image_path(deck["id"], {"src": bgimg})
            if p:
                try:
                    slide.shapes.add_picture(str(p), 0, 0, W, H)
                except Exception:
                    pass
        for sh in s.get("shapes", []):
            t = sh.get("type")
            try:
                if t == "text":
                    _add_text(slide, sh, W, H, deck)
                elif t == "image":
                    _add_image(slide, sh, W, H, deck)
                elif t == "table":
                    _add_table(slide, sh, W, H, deck)
            except Exception:
                continue
        if s.get("notes"):
            try:
                slide.notes_slide.notes_text_frame.text = s["notes"]
            except Exception:
                pass
    prs.save(str(out_path))
    return out_path


def new_deck(name: str, slide_count: int = 1, width: int = 12192000, height: int = 6858000) -> dict:
    slides = []
    for i in range(slide_count):
        slides.append({
            "id": uuid.uuid4().hex[:8],
            "bg": "#000000" if i == 0 else None,
            "bg_image": "",
            "shapes": [{
                "type": "text", "id": uuid.uuid4().hex[:8],
                "x": 0.1, "y": 0.32, "w": 0.8, "h": 0.36,
                "align": "center", "valign": "middle",
                "paragraphs": [{"text": f"새 슬라이드 {i + 1}", "size": 44, "bold": True,
                                "italic": False, "color": "#FFFFFF", "align": "center"}],
                "font": "Malgun Gothic", "fill": None, "name": "텍스트",
            }],
            "notes": "",
        })
    return {"id": uuid.uuid4().hex[:12], "name": name, "width": width, "height": height,
            "slides": slides, "created": time.time(), "warnings": []}
