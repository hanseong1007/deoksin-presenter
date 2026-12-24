"""PowerPoint(.pptx) 가져오기 / 내보내기.

화면에서 편집할 수 있도록 슬라이드를 JSON 모델로 바꾸고, 다시 .pptx로 저장한다.

가져오기는 python-pptx의 편의 객체 대신 OOXML을 직접 읽어
- 마스터/레이아웃/테마 상속(자리표시자 위치, 글꼴, 크기, 색, 배경)
- 테마 색상(schemeClr)과 lumMod·lumOff·tint·shade·alpha 변환
- 그룹 도형(p:grpSp) 중첩 변환(이동·크기·회전·뒤집기)
- 도형 채우기(단색·그라데이션·그림)·테두리·모양(사각형·둥근사각형·원·선)
- 표(a:tbl: 열 너비·행 높이·셀 병합·셀 채우기·문단)
- 그림(blipFill·크롭·회전) 과 글자(문단·여러 조각(run)·줄 간격·앞뒤 여백·글머리표·자동 맞춤·여백)
를 최대한 그대로 옮긴다. 한 요소에서 예외가 나도 나머지를 살리도록 개별 방어한다.
"""
from __future__ import annotations

import colorsys
import copy
import json
import math
import time
import uuid
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

ALIGN_FROM_PPT = {1: "left", 2: "center", 3: "right", 4: "justify"}
ALIGN_TO_PPT = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
ANCHOR_FROM_PPT = {1: "top", 3: "middle", 4: "bottom", 2: "top"}
ANCHOR_TO_PPT = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                 "bottom": MSO_ANCHOR.BOTTOM}

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _a(tag: str) -> str:
    return "{%s}%s" % (A_NS, tag)


def _p(tag: str) -> str:
    return "{%s}%s" % (P_NS, tag)


def _r(tag: str) -> str:
    return "{%s}%s" % (R_NS, tag)


def _local(el_or_tag) -> str:
    try:
        tag = el_or_tag.tag if hasattr(el_or_tag, "tag") else str(el_or_tag)
        return tag.rsplit("}", 1)[-1]
    except Exception:
        return ""


PRESET_COLORS = {
    "black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000",
    "blue": "0000FF", "yellow": "FFFF00", "gray": "808080", "grey": "808080",
    "orange": "FFA500", "purple": "800080", "darkBlue": "00008B", "darkRed": "8B0000",
    "darkGreen": "006400", "lightGray": "D3D3D3", "pink": "FFC0CB", "cyan": "00FFFF",
    "magenta": "FF00FF", "silver": "C0C0C0", "navy": "000080", "teal": "008080",
    "olive": "808000", "maroon": "800000", "lime": "00FF00", "aqua": "00FFFF",
    "fuchsia": "FF00FF", "brown": "A52A2A", "gold": "FFD700", "darkGray": "A9A9A9",
}

LINE_PRESETS = {"line", "straightConnector1", "bentConnector2", "bentConnector3",
                "bentConnector4", "bentConnector5", "curvedConnector2", "curvedConnector3",
                "curvedConnector4", "curvedConnector5"}

_ALIGN_MAP = {"l": "left", "ctr": "center", "r": "right", "just": "justify",
              "dist": "justify", "thaiDist": "justify", "justLow": "justify"}


# ------------------------------------------------------------------ 색 변환
def _clamp8(v) -> int:
    return max(0, min(255, int(round(v))))


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "").lstrip("#").strip()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return 0, 0, 0


def _rgb_to_hex(rgb) -> str:
    r, g, b = (_clamp8(c) for c in rgb)
    return "#%02X%02X%02X" % (r, g, b)


def _apply_color_mods(rgb: tuple[int, int, int], el) -> tuple[tuple[int, int, int], float]:
    """색 요소의 자식 변환(lumMod·lumOff·tint·shade·satMod·alpha…)을 차례로 적용."""
    r, g, b = (c / 255.0 for c in rgb)
    alpha = 1.0
    for ch in el:
        name = _local(ch.tag)
        raw = ch.get("val")
        try:
            iv = int(raw) if raw is not None else 0
        except Exception:
            continue
        val = iv / 100000.0
        if name == "alpha":
            alpha *= max(0.0, min(1.0, val))
        elif name == "alphaMod":
            alpha *= max(0.0, min(1.0, val))
        elif name in ("lumMod", "lumOff", "satMod", "satOff", "hueMod", "hueOff"):
            h, l, s = colorsys.rgb_to_hls(r, g, b)
            if name == "lumMod":
                l *= val
            elif name == "lumOff":
                l += val
            elif name == "satMod":
                s *= val
            elif name == "satOff":
                s += val
            elif name == "hueMod":
                h = (h * val) % 1.0
            elif name == "hueOff":  # 60000분의 1도
                h = (h + (iv / 60000.0) / 360.0) % 1.0
            r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)),
                                          max(0.0, min(1.0, s)))
        elif name == "tint":
            r, g, b = (c * val + (1.0 - val) for c in (r, g, b))
        elif name == "shade":
            r, g, b = (c * val for c in (r, g, b))
        elif name == "comp":
            h, l, s = colorsys.rgb_to_hls(r, g, b)
            r, g, b = colorsys.hls_to_rgb((h + 0.5) % 1.0, l, s)
        elif name == "inv":
            r, g, b = 1.0 - r, 1.0 - g, 1.0 - b
        elif name == "gray":
            y = 0.2126 * r + 0.7152 * g + 0.0722 * b
            r = g = b = y
        else:
            continue
    return (_clamp8(r * 255), _clamp8(g * 255), _clamp8(b * 255)), alpha


def _resolve_color_node(col, ctx, ph=None):
    """a:srgbClr / a:schemeClr / a:sysClr … → ('#RRGGBB', alpha) 또는 (None, 1)."""
    if col is None:
        return None, 1.0
    name = _local(col.tag)
    hexv = None
    if name == "srgbClr":
        hexv = col.get("val")
    elif name == "schemeClr":
        val = col.get("val") or ""
        if val == "phClr":
            if ph:
                hexv = ph[0]
        else:
            key = ctx.clr_map.get(val, val)
            hexv = ctx.theme.colors.get(key) or ctx.theme.colors.get(val)
    elif name == "sysClr":
        hexv = col.get("lastClr")
        if not hexv:
            hexv = "000000" if col.get("val") == "windowText" else "FFFFFF"
    elif name == "prstClr":
        hexv = PRESET_COLORS.get(col.get("val") or "", None)
    elif name == "scrgbClr":
        try:
            r = int(col.get("r")) / 100000.0 * 255
            g = int(col.get("g")) / 100000.0 * 255
            b = int(col.get("b")) / 100000.0 * 255
            return _apply_color_mods((_clamp8(r), _clamp8(g), _clamp8(b)), col)
        except Exception:
            return None, 1.0
    elif name == "hslClr":
        try:
            h = int(col.get("hue")) / 60000.0 / 360.0
            s = int(col.get("sat")) / 100000.0
            l = int(col.get("lum")) / 100000.0
            rgb = colorsys.hls_to_rgb(h % 1.0, max(0, min(1, l)), max(0, min(1, s)))
            return _apply_color_mods(tuple(_clamp8(c * 255) for c in rgb), col)
        except Exception:
            return None, 1.0
    if hexv is None:
        return None, 1.0
    rgb = _hex_to_rgb(hexv)
    rgb2, alpha = _apply_color_mods(rgb, col)
    base_alpha = ph[1] if (ph and name == "schemeClr" and col.get("val") == "phClr" and len(ph) > 1) else 1.0
    return _rgb_to_hex(rgb2), alpha * base_alpha


def _first_color_child(el):
    if el is None:
        return None
    for ch in el:
        if _local(ch).endswith("Clr") or _local(ch) in ("scrgbClr", "hslClr"):
            return ch
    return None


def _ref_color(ref, ctx):
    """<a:fillRef>·<a:lnRef>·<a:fontRef> 안의 색 → ('#RRGGBB', alpha)."""
    if ref is None:
        return None
    col = _first_color_child(ref)
    if col is None:
        return None
    hexv, alpha = _resolve_color_node(col, ctx)
    return (hexv, alpha) if hexv else None


# ------------------------------------------------------------------ 테마
class _Theme:
    __slots__ = ("colors", "major_latin", "major_ea", "minor_latin", "minor_ea",
                 "fill_styles", "bg_fill_styles", "line_styles")

    def __init__(self):
        self.colors = {}
        self.major_latin = "Calibri"
        self.major_ea = "맑은 고딕"
        self.minor_latin = "Calibri"
        self.minor_ea = "맑은 고딕"
        self.fill_styles = []
        self.bg_fill_styles = []
        self.line_styles = []


def _load_theme(master_part) -> _Theme:
    theme = _Theme()
    blob = None
    try:
        for rel in master_part.rels.values():
            if rel.reltype.endswith("/theme"):
                blob = rel.target_part.blob
                break
    except Exception:
        blob = None
    if not blob:
        theme.colors = {"dk1": "000000", "lt1": "FFFFFF", "dk2": "1F497D", "lt2": "EEECE1",
                        "accent1": "4F81BD", "accent2": "C0504D", "accent3": "9BBB59",
                        "accent4": "8064A2", "accent5": "4BACC6", "accent6": "F79646",
                        "hlink": "0000FF", "folHlink": "800080"}
        return theme
    try:
        root = etree.fromstring(blob)
    except Exception:
        return theme
    cs = root.find(".//" + _a("clrScheme"))
    if cs is not None:
        for child in cs:
            name = _local(child)
            col = child[0] if len(child) else None
            if col is None:
                continue
            tag = _local(col)
            if tag == "srgbClr":
                theme.colors[name] = col.get("val")
            elif tag == "sysClr":
                theme.colors[name] = col.get("lastClr") or (
                    "000000" if col.get("val") == "windowText" else "FFFFFF")
            elif tag == "scrgbClr":
                theme.colors[name] = _rgb_to_hex([
                    int(col.get(k, "0")) / 100000.0 * 255 for k in ("r", "g", "b")]).lstrip("#")

    def font_of(which):
        el = root.find(".//" + _a(which))
        if el is None:
            return None, None
        le = el.find(_a("latin"))
        latin = (le.get("typeface") if le is not None else "") or ""
        ee = el.find(_a("ea"))
        ea = (ee.get("typeface") if ee is not None else "") or ""
        if not ea:
            for f in el.findall(_a("font")):
                if f.get("script") == "Hang":
                    ea = f.get("typeface") or ""
                    break
        return latin or None, ea or None

    ml, me = font_of("majorFont")
    nl, ne = font_of("minorFont")
    theme.major_latin = ml or theme.major_latin
    theme.major_ea = me or ml or theme.major_ea
    theme.minor_latin = nl or theme.minor_latin
    theme.minor_ea = ne or nl or theme.minor_ea
    fmt = root.find(".//" + _a("fmtScheme"))
    if fmt is not None:
        fs = fmt.find(_a("fillStyleLst"))
        if fs is not None:
            theme.fill_styles = list(fs)
        bf = fmt.find(_a("bgFillStyleLst"))
        if bf is not None:
            theme.bg_fill_styles = list(bf)
        ls = fmt.find(_a("lnStyleLst"))
        if ls is not None:
            theme.line_styles = list(ls)
    return theme


# ------------------------------------------------------------------ 좌표 변환
def _ident():
    return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _translate(tx, ty):
    return (1.0, 0.0, 0.0, 1.0, float(tx), float(ty))


def _scale(sx, sy):
    return (float(sx), 0.0, 0.0, float(sy), 0.0, 0.0)


def _mm(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _rot_about(deg, cx, cy):
    if not deg:
        return _ident()
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    r = (c, s, -s, c, 0.0, 0.0)
    return _mm(_translate(cx, cy), _mm(r, _translate(-cx, -cy)))


def _flip_about(fh, fv, cx, cy):
    if not fh and not fv:
        return _ident()
    f = (-1.0 if fh else 1.0, 0.0, 0.0, -1.0 if fv else 1.0, 0.0, 0.0)
    return _mm(_translate(cx, cy), _mm(f, _translate(-cx, -cy)))


def _xfrm_dict(xfrm) -> dict | None:
    if xfrm is None:
        return None
    off = xfrm.find(_a("off"))
    ext = xfrm.find(_a("ext"))
    try:
        x = int(off.get("x")) if off is not None else 0
        y = int(off.get("y")) if off is not None else 0
        cx = int(ext.get("cx")) if ext is not None else 0
        cy = int(ext.get("cy")) if ext is not None else 0
    except Exception:
        return None
    if off is None and ext is None:
        return None
    out = {"x": x, "y": y, "cx": cx, "cy": cy, "rot": 0.0, "flipH": False, "flipV": False}
    try:
        out["rot"] = float(xfrm.get("rot") or 0) / 60000.0
    except Exception:
        pass
    out["flipH"] = xfrm.get("flipH") in ("1", "true")
    out["flipV"] = xfrm.get("flipV") in ("1", "true")
    choff = xfrm.find(_a("chOff"))
    chext = xfrm.find(_a("chExt"))
    if choff is not None or chext is not None:
        try:
            out["chx"] = int(choff.get("x")) if choff is not None else 0
            out["chy"] = int(choff.get("y")) if choff is not None else 0
            out["chcx"] = int(chext.get("cx")) if chext is not None else 0
            out["chcy"] = int(chext.get("cy")) if chext is not None else 0
        except Exception:
            pass
    return out


def _group_matrix(g: dict):
    """그룹의 자식 좌표 → 부모 좌표 행렬."""
    cx, cy = g["cx"], g["cy"]
    chcx = g.get("chcx") or 0
    chcy = g.get("chcy") or 0
    sx = (cx / chcx) if chcx else 1.0
    sy = (cy / chcy) if chcy else 1.0
    chx = g.get("chx") or 0
    chy = g.get("chy") or 0
    m = _mm(_translate(g["x"], g["y"]),
            _mm(_scale(sx, sy), _translate(-chx, -chy)))
    center = (g["x"] + cx / 2.0, g["y"] + cy / 2.0)
    m = _mm(_flip_about(g["flipH"], g["flipV"], center[0], center[1]), m)
    m = _mm(_rot_about(g["rot"], center[0], center[1]), m)
    return m


def _place(xfrm: dict, parent_m, W: int, H: int) -> dict:
    """부모 좌표계의 xfrm을 슬라이드 좌표 비율로 바꾼다(회전·뒤집기 포함)."""
    pa, pb, pc, pd, _, _ = parent_m
    psx = math.hypot(pa, pb) or 1.0
    psy = math.hypot(pc, pd) or 1.0
    prot = math.degrees(math.atan2(pb, pa))
    parity = (pa * pd - pb * pc) < 0
    cx = xfrm["x"] + xfrm["cx"] / 2.0
    cy = xfrm["y"] + xfrm["cy"] / 2.0
    scx, scy = _apply(parent_m, cx, cy)
    w = xfrm["cx"] * psx
    h = xfrm["cy"] * psy
    rot = (prot - xfrm["rot"]) if parity else (prot + xfrm["rot"])
    rot = ((rot + 180.0) % 360.0) - 180.0
    fh = bool(xfrm["flipH"]) ^ bool(parity)
    fv = bool(xfrm["flipV"])
    x = (scx - w / 2.0) / W
    y = (scy - h / 2.0) / H
    wf = w / W
    hf = h / H

    def _clamp(v, lo, hi):
        return round(max(lo, min(hi, v)), 5)

    return {"x": _clamp(x, -2.0, 3.0), "y": _clamp(y, -2.0, 3.0),
            "w": _clamp(wf, 0.0, 4.0), "h": _clamp(hf, 0.0, 4.0),
            "rot": round(rot, 2), "flipH": fh, "flipV": fv}


# ------------------------------------------------------------------ 가져오기 문맥
class _Ctx:
    def __init__(self, prs, W, H, deck_id, images_dir, deck_folder=None):
        self.prs = prs
        self.W = W
        self.H = H
        self.deck_id = deck_id
        self.images_dir = images_dir
        self.deck_folder = deck_folder or images_dir.parent
        self.counter = [0]
        self.themes: dict = {}
        self.warnings: list[str] = []
        self.default_text_style = None
        try:
            self.default_text_style = prs.part._element.find(_p("defaultTextStyle"))
        except Exception:
            self.default_text_style = None
        self.theme = _Theme()
        self.clr_map: dict = {}
        self.part = None  # 현재 슬라이드 part (blipFill 관계 해석용)

    def theme_for(self, master) -> _Theme:
        key = id(master.part)
        if key not in self.themes:
            try:
                self.themes[key] = _load_theme(master.part)
            except Exception:
                self.themes[key] = _Theme()
        return self.themes[key]

    def warn(self, msg: str):
        if len(self.warnings) < 40 and msg not in self.warnings:
            self.warnings.append(msg)

    def save_blob(self, blob: bytes, ext: str) -> tuple[str, str] | None:
        ext = (ext or "png").lower().lstrip(".")
        if ext not in ("png", "jpg", "jpeg", "gif", "bmp", "webp", "svg"):
            ext = "png"
        try:
            fname = f"img{self.counter[0]}.{ext}"
            self.counter[0] += 1
            (self.images_dir / fname).write_bytes(blob)
            return f"/pptx/image/{self.deck_id}/{fname}", fname
        except Exception:
            return None

    def save_blip(self, blip) -> tuple[str, str] | None:
        if blip is None or self.part is None:
            return None
        rid = blip.get(_r("embed"))
        if not rid:
            return None
        try:
            img_part = self.part.related_part(rid)
            blob = img_part.blob
            partname = str(img_part.partname)
            ext = partname.rsplit(".", 1)[-1].lower() if "." in partname else "png"
            if ext in ("emf", "wmf", "tif", "tiff"):
                self.warn("EMF/WMF/TIFF 그림은 브라우저에서 표시되지 않아 건너뜁니다.")
                return None
            return self.save_blob(blob, ext)
        except Exception:
            return None


# ------------------------------------------------------------------ 채우기·선
def _alpha_of_fill(fill, ctx):
    return fill


def _fill_from_el(el, ctx: _Ctx, ph=None):
    """a:solidFill / a:gradFill / a:blipFill / a:pattFill / a:noFill → dict."""
    if el is None:
        return None
    tag = _local(el)
    if tag == "noFill":
        return {"type": "none"}
    if tag == "solidFill":
        col = _first_color_child(el)
        hexv, alpha = _resolve_color_node(col, ctx, ph) if col is not None else (None, 1.0)
        if not hexv:
            return None
        return {"type": "solid", "color": hexv, "alpha": alpha}
    if tag == "gradFill":
        stops = []
        gsl = el.find(_a("gsLst"))
        if gsl is not None:
            for gs in gsl.findall(_a("gs")):
                col = _first_color_child(gs)
                hexv, alpha = _resolve_color_node(col, ctx, ph) if col is not None else (None, 1.0)
                if not hexv:
                    continue
                try:
                    pos = int(gs.get("pos") or 0) / 100000.0
                except Exception:
                    pos = 0.0
                stops.append({"pos": round(pos, 4), "color": hexv, "alpha": alpha})
        if not stops:
            return None
        angle = 90.0  # CSS 기본(왼쪽→오른쪽)
        lin = el.find(_a("lin"))
        if lin is not None:
            try:
                angle = (int(lin.get("ang") or 0) / 60000.0 + 90.0) % 360.0
            except Exception:
                pass
        elif el.find(_a("path")) is not None:
            angle = 135.0
        return {"type": "gradient", "stops": stops, "angle": angle}
    if tag == "blipFill":
        blip = el.find(_a("blip"))
        saved = ctx.save_blip(blip)
        if not saved:
            return None
        return {"type": "image", "url": saved[0], "file": saved[1]}
    if tag == "pattFill":
        fg = el.find(_a("fgClr"))
        col = _first_color_child(fg) if fg is not None else None
        hexv, alpha = _resolve_color_node(col, ctx, ph) if col is not None else (None, 1.0)
        if hexv:
            return {"type": "solid", "color": hexv, "alpha": alpha}
        return None
    return None


def _theme_fill_tmpl(ctx: _Ctx, idx: int):
    if idx <= 0:
        return None
    try:
        if idx <= 1000:
            lst = ctx.theme.fill_styles
            return lst[idx - 1] if idx - 1 < len(lst) else None
        lst = ctx.theme.bg_fill_styles
        return lst[idx - 1001] if idx - 1001 < len(lst) else None
    except Exception:
        return None


def _shape_fill(el, spPr, ctx: _Ctx):
    fill = None
    if spPr is not None:
        for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill"):
            f = spPr.find(_a(tag))
            if f is not None:
                fill = _fill_from_el(f, ctx)
                break
    if fill is None:
        style = el.find(_p("style"))
        fref = style.find(_a("fillRef")) if style is not None else None
        if fref is not None:
            try:
                idx = int(fref.get("idx") or 0)
            except Exception:
                idx = 0
            ph = _ref_color(fref, ctx)
            if idx > 0:
                tmpl = _theme_fill_tmpl(ctx, idx)
                if tmpl is not None:
                    fill = _fill_from_el(tmpl, ctx, ph)
                if fill is None and ph:
                    fill = {"type": "solid", "color": ph[0], "alpha": ph[1]}
    return fill or {"type": "none"}


def _shape_line(el, spPr, ctx: _Ctx):
    """spPr/a:ln 또는 p:style/lnRef 에서 선 색·두께(pt)를 읽는다."""
    ln = spPr.find(_a("ln")) if spPr is not None else None
    if ln is not None:
        if ln.find(_a("noFill")) is not None:
            return {"color": None, "width": 0}
        w = int(ln.get("w") or 0) if ln.get("w") else 0
        fill = None
        for tag in ("solidFill", "gradFill", "pattFill"):
            f = ln.find(_a(tag))
            if f is not None:
                fill = _fill_from_el(f, ctx)
                break
        if fill and fill.get("type") == "gradient" and fill.get("stops"):
            fill = {"type": "solid", "color": fill["stops"][0]["color"],
                    "alpha": fill["stops"][0].get("alpha", 1)}
        if fill and fill.get("color"):
            dash = None
            pd = ln.find(_a("prstDash"))
            if pd is not None:
                dash = pd.get("val")
            return {"color": fill["color"], "alpha": fill.get("alpha", 1),
                    "width": round(w / 12700.0, 2) if w else 0.75, "dash": dash}
        if fill is None and w == 0:
            pass  # 스타일 참조로 내려간다
        else:
            return {"color": None, "width": 0}
    style = el.find(_p("style"))
    lref = style.find(_a("lnRef")) if style is not None else None
    if lref is not None:
        try:
            idx = int(lref.get("idx") or 0)
        except Exception:
            idx = 0
        if idx > 0:
            ph = _ref_color(lref, ctx)
            tmpl = None
            try:
                tmpl = ctx.theme.line_styles[idx - 1] if idx - 1 < len(ctx.theme.line_styles) else None
            except Exception:
                tmpl = None
            if tmpl is not None:
                w = int(tmpl.get("w") or 0) if tmpl.get("w") else 0
                fill = None
                for tag in ("solidFill", "gradFill"):
                    f = tmpl.find(_a(tag))
                    if f is not None:
                        fill = _fill_from_el(f, ctx, ph)
                        break
                if fill and fill.get("type") == "gradient" and fill.get("stops"):
                    fill = {"type": "solid", "color": fill["stops"][0]["color"]}
                if fill and fill.get("color"):
                    return {"color": fill["color"], "alpha": fill.get("alpha", 1),
                            "width": round(w / 12700.0, 2) if w else 0.75}
            if ph:
                return {"color": ph[0], "alpha": ph[1], "width": 0.75}
    return {"color": None, "width": 0}


def _apply_fill_to_model(model: dict, fill: dict | None):
    if not fill or fill.get("type") == "none":
        model["fill"] = None
        model["fill_alpha"] = 1.0
        model["fill_image"] = ""
        model["fill_grad"] = None
        return
    if fill["type"] == "solid":
        model["fill"] = fill["color"]
        model["fill_alpha"] = round(float(fill.get("alpha", 1.0)), 3)
        model["fill_image"] = ""
        model["fill_grad"] = None
    elif fill["type"] == "gradient":
        model["fill_grad"] = {"stops": fill["stops"], "angle": fill.get("angle", 90)}
        model["fill"] = fill["stops"][0]["color"]
        model["fill_alpha"] = 1.0
        model["fill_image"] = ""
    elif fill["type"] == "image":
        model["fill"] = None
        model["fill_alpha"] = 1.0
        model["fill_image"] = fill["url"]
        model["fill_file"] = fill.get("file", "")
        model["fill_grad"] = None


def _apply_line_to_model(model: dict, line: dict | None):
    if line and line.get("color"):
        model["line"] = line["color"]
        model["line_width"] = line.get("width") or 0.75
        model["line_alpha"] = round(float(line.get("alpha", 1.0)), 3)
        model["line_dash"] = line.get("dash")
    else:
        model["line"] = None
        model["line_width"] = 0
        model["line_alpha"] = 1.0
        model["line_dash"] = None


# ------------------------------------------------------------------ 글자 스타일
def _is_hangul(s: str) -> bool:
    for ch in s or "":
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            return True
    return False


def _typeface(el, ctx: _Ctx):
    if el is None:
        return None
    t = (el.get("typeface") or "").strip()
    if not t:
        return None
    low = t.lower()
    if low in ("+mj-lt",):
        return ctx.theme.major_latin
    if low in ("+mn-lt",):
        return ctx.theme.minor_latin
    if low in ("+mj-ea",):
        return ctx.theme.major_ea or ctx.theme.major_latin
    if low in ("+mn-ea",):
        return ctx.theme.minor_ea or ctx.theme.minor_latin
    if low in ("+mj-cs", "+mn-cs"):
        return ctx.theme.minor_latin
    return t


def _rpr_props(rpr, ctx: _Ctx) -> dict:
    """a:rPr / a:defRPr / a:endParaRPr 에서 글자 모양 속성."""
    out: dict = {}
    if rpr is None:
        return out
    sz = rpr.get("sz")
    if sz:
        try:
            out["size"] = round(int(sz) / 100.0, 2)
        except Exception:
            pass
    b = rpr.get("b")
    if b is not None:
        out["bold"] = b in ("1", "true")
    i = rpr.get("i")
    if i is not None:
        out["italic"] = i in ("1", "true")
    u = rpr.get("u")
    if u is not None:
        out["underline"] = u not in ("none", "")
    st = rpr.get("strike")
    if st is not None:
        out["strike"] = st not in ("noStrike", "")
    base = rpr.get("baseline")
    if base:
        try:
            out["baseline"] = round(int(base) / 1000.0, 1)
        except Exception:
            pass
    # 색
    for tag in ("solidFill", "gradFill"):
        f = rpr.find(_a(tag))
        if f is not None:
            fill = _fill_from_el(f, ctx)
            if fill and fill.get("type") == "solid":
                out["color"] = fill["color"]
                out["alpha"] = fill.get("alpha", 1.0)
            elif fill and fill.get("type") == "gradient" and fill.get("stops"):
                out["color"] = fill["stops"][0]["color"]
            break
    fa = _typeface(rpr.find(_a("ea")), ctx)
    fl = _typeface(rpr.find(_a("latin")), ctx)
    if fa:
        out["font_ea"] = fa
    if fl:
        out["font_latin"] = fl
    return out


def _ppr_props(ppr, ctx: _Ctx) -> dict:
    out: dict = {}
    if ppr is None:
        return out
    algn = ppr.get("algn")
    if algn:
        out["align"] = _ALIGN_MAP.get(algn, "left")
    for tag, key in (("lnSpc", "line_spacing"), ("spcBef", "space_before"),
                     ("spcAft", "space_after")):
        el = ppr.find(_a(tag))
        if el is None:
            continue
        pct = el.find(_a("spcPct"))
        pts = el.find(_a("spcPts"))
        try:
            if pct is not None:
                out[key] = ("pct", int(pct.get("val")) / 100000.0)
            elif pts is not None:
                out[key] = ("pts", int(pts.get("val")) / 100.0)
        except Exception:
            pass
    if ppr.find(_a("buNone")) is not None:
        out["bullet"] = None
    else:
        bc = ppr.find(_a("buChar"))
        ba = ppr.find(_a("buAutoNum"))
        if bc is not None:
            out["bullet"] = {"char": bc.get("char") or "•"}
        elif ba is not None:
            try:
                start = int(ba.get("startAt") or 1)
            except Exception:
                start = 1
            out["bullet"] = {"auto": ba.get("type") or "arabicPeriod", "start": start}
    for attr, key in (("marL", "marL"), ("indent", "indent")):
        v = ppr.get(attr)
        if v is not None:
            try:
                out[key] = round(int(v) / 12700.0, 2)
            except Exception:
                pass
    dr = ppr.find(_a("defRPr"))
    if dr is not None:
        out["run"] = _rpr_props(dr, ctx)
    return out


def _merge_run(base: dict, over: dict | None):
    if not over:
        return
    for k, v in over.items():
        if v is not None:
            base[k] = v


def _merge_par(base: dict, over: dict):
    for k in ("align", "line_spacing", "space_before", "space_after", "bullet",
              "marL", "indent"):
        if k in over and over[k] is not None:
            base[k] = over[k]
        elif k == "bullet" and k in over and over[k] is None:
            base[k] = None
    if over.get("run"):
        _merge_run(base.setdefault("run", {}), over["run"])


def _lvl_ppr(src, lvl: int):
    """lstStyle/txStyle 에서 lvl(0부터) 문단 속성. 없으면 낮은 단계→defPPr 로 내려간다."""
    if src is None:
        return None
    for L in range(lvl, -1, -1):
        el = src.find(_a(f"lvl{L + 1}pPr"))
        if el is not None:
            return el
    return src.find(_a("defPPr"))


def _txbody_lst(txBody):
    return txBody.find(_a("lstStyle")) if txBody is not None else None


def _master_txstyle(master_el, ph_type: str):
    if master_el is None:
        return None
    tx = master_el.find(_p("txStyles"))
    if tx is None:
        return None
    t = (ph_type or "").lower()
    if t in ("title", "ctrtitle"):
        return tx.find(_p("titleStyle"))
    if t in ("body", "subtitle", "obj", "objdoc", "objtext", ""):
        el = tx.find(_p("bodyStyle"))
        return el if el is not None else tx.find(_p("otherStyle"))
    el = tx.find(_p("otherStyle"))
    return el if el is not None else tx.find(_p("bodyStyle"))


def _default_run_color(ctx: _Ctx) -> str:
    key = ctx.clr_map.get("tx1", "dk1")
    hexv = ctx.theme.colors.get(key) or ctx.theme.colors.get("dk1") or "000000"
    return "#" + hexv.lstrip("#")


def _parse_paragraphs(txBody, sources: list, el, ctx: _Ctx):
    """p:txBody → 문단 목록. sources 는 우선순위 낮은 것부터."""
    paragraphs = []
    font_scale = 1.0
    ln_reduce = 0.0
    bodyPr = txBody.find(_a("bodyPr"))
    if bodyPr is not None:
        na = bodyPr.find(_a("normAutofit"))
        if na is not None:
            try:
                if na.get("fontScale"):
                    font_scale = max(0.1, min(1.0, int(na.get("fontScale")) / 100000.0))
                if na.get("lnSpcReduction"):
                    ln_reduce = max(0.0, min(0.5, int(na.get("lnSpcReduction")) / 100000.0))
            except Exception:
                pass
    # 도형 스타일의 글자 기준(fontRef)
    fontref_run: dict = {}
    style = el.find(_p("style"))
    fref = style.find(_a("fontRef")) if style is not None else None
    if fref is not None:
        idx = (fref.get("idx") or "mn").lower()
        if idx == "major":
            fontref_run["font_latin"] = ctx.theme.major_latin
            fontref_run["font_ea"] = ctx.theme.major_ea
        elif idx == "minor":
            fontref_run["font_latin"] = ctx.theme.minor_latin
            fontref_run["font_ea"] = ctx.theme.minor_ea
        ph = _ref_color(fref, ctx)
        if ph:
            fontref_run["color"] = ph[0]
            fontref_run["alpha"] = ph[1]

    base_color = _default_run_color(ctx)
    for p_el in txBody.findall(_a("p")):
        try:
            ppr = p_el.find(_a("pPr"))
            lvl = 0
            if ppr is not None and ppr.get("lvl"):
                try:
                    lvl = max(0, int(ppr.get("lvl")))
                except Exception:
                    lvl = 0
            merged_par: dict = {"align": None, "line_spacing": None, "space_before": None,
                                "space_after": None, "marL": None, "indent": None}
            merged_run: dict = {}
            _merge_run(merged_run, fontref_run)
            for src in sources:
                if src is None:
                    continue
                props = _ppr_props(_lvl_ppr(src, lvl), ctx)
                _merge_par(merged_par, props)
                _merge_run(merged_run, props.get("run"))
            own = _ppr_props(ppr, ctx)
            _merge_par(merged_par, own)
            _merge_run(merged_run, own.get("run"))
            # 빈 문단은 endParaRPr 크기라도 읽는다
            end_rpr = p_el.find(_a("endParaRPr"))
            end_props = _rpr_props(end_rpr, ctx)

            raw_runs = []
            for child in p_el:
                tag = _local(child)
                if tag in ("r", "fld"):
                    t_el = child.find(_a("t"))
                    text = (t_el.text if t_el is not None and t_el.text is not None else "")
                    rp = _rpr_props(child.find(_a("rPr")), ctx)
                    raw_runs.append((text, rp))
                elif tag == "br":
                    raw_runs.append(("\n", _rpr_props(child.find(_a("rPr")), ctx)))
            runs = []
            for text, rp in raw_runs:
                rprops = dict(merged_run)
                _merge_run(rprops, rp)
                size = rprops.get("size") or end_props.get("size") or 18.0
                size = round(size * font_scale, 2)
                color = rprops.get("color") or base_color
                if _is_hangul(text):
                    font = (rprops.get("font_ea") or rprops.get("font_latin")
                            or ctx.theme.minor_ea or "Malgun Gothic")
                else:
                    font = (rprops.get("font_latin") or rprops.get("font_ea")
                            or ctx.theme.minor_latin or "Malgun Gothic")
                run = {"text": text, "size": size,
                       "bold": bool(rprops.get("bold")) if rprops.get("bold") is not None else None,
                       "italic": bool(rprops.get("italic")) if rprops.get("italic") is not None else None,
                       "color": color, "font": font}
                if rprops.get("underline"):
                    run["underline"] = True
                if rprops.get("strike"):
                    run["strike"] = True
                if rprops.get("baseline"):
                    run["baseline"] = rprops["baseline"]
                runs.append({k: v for k, v in run.items() if v is not None})
            text = "".join(r["text"] for r in runs)
            if not runs:
                run0 = {"text": "", "size": round((end_props.get("size") or merged_run.get("size") or 18.0) * font_scale, 2),
                        "color": merged_run.get("color") or base_color,
                        "font": merged_run.get("font_ea") or ctx.theme.minor_ea or "Malgun Gothic"}
                runs = [run0]
            first = runs[0]
            # 기본 글자 속성(편집 도구가 읽는 값)
            size0 = first.get("size") or 18.0
            bold0 = first.get("bold") if first.get("bold") is not None else bool(merged_run.get("bold"))
            italic0 = first.get("italic") if first.get("italic") is not None else bool(merged_run.get("italic"))
            # 줄 간격 → CSS 배수
            ls = merged_par.get("line_spacing")
            if ls and ls[0] == "pts":
                line_height = ls[1] / size0 if size0 else 1.2
            elif ls and ls[0] == "pct":
                line_height = ls[1] * 1.2
            else:
                line_height = 1.2
            line_height = max(0.6, min(4.0, line_height * (1.0 - ln_reduce)))

            def _pt(v):
                if not v:
                    return 0.0
                if v[0] == "pts":
                    return round(v[1], 2)
                return round(v[1] * size0, 2)

            par = {
                "text": text,
                "runs": runs,
                "size": round(size0, 1),
                "bold": bool(bold0),
                "italic": bool(italic0),
                "color": first.get("color") or base_color,
                "align": merged_par.get("align") or "left",
                "line_height": round(line_height, 3),
                "space_before": _pt(merged_par.get("space_before")),
                "space_after": _pt(merged_par.get("space_after")),
                "bullet": merged_par.get("bullet"),
            }
            if merged_par.get("marL") is not None:
                par["marL"] = merged_par["marL"]
            if merged_par.get("indent") is not None:
                par["indent"] = merged_par["indent"]
            paragraphs.append(par)
        except Exception as exc:  # 문단 하나가 깨져도 나머지 문단은 살린다
            ctx.warn(f"문단 하나를 읽지 못했습니다: {exc}")
    return paragraphs, font_scale, ln_reduce


def _parse_body_pr(txBody, ctx: _Ctx) -> dict:
    out = {"insets": [7.2, 3.6, 7.2, 3.6], "valign": "middle", "wrap": "square",
           "vert": "horz", "autofit": "none"}
    bodyPr = txBody.find(_a("bodyPr")) if txBody is not None else None
    if bodyPr is None:
        return out

    def _ins(attr, default_emu):
        v = bodyPr.get(attr)
        try:
            return round(int(v if v is not None else default_emu) / 12700.0, 2)
        except Exception:
            return round(default_emu / 12700.0, 2)

    out["insets"] = [_ins("lIns", 91440), _ins("tIns", 45720),
                     _ins("rIns", 91440), _ins("bIns", 45720)]
    anchor = bodyPr.get("anchor") or "t"
    out["valign"] = {"t": "top", "ctr": "middle", "b": "bottom",
                     "just": "middle", "dist": "middle"}.get(anchor, "top")
    out["wrap"] = "none" if bodyPr.get("wrap") == "none" else "square"
    out["vert"] = bodyPr.get("vert") or "horz"
    if bodyPr.find(_a("normAutofit")) is not None:
        out["autofit"] = "norm"
    elif bodyPr.find(_a("spAutoFit")) is not None:
        out["autofit"] = "spAuto"
    return out


# ------------------------------------------------------------------ 자리표시자
def _ph_of(el):
    for nv_tag in ("nvSpPr", "nvPicPr", "nvGraphicFramePr", "nvCxnSpPr"):
        nv = el.find(_p(nv_tag))
        if nv is not None:
            nvPr = nv.find(_p("nvPr"))
            ph = nvPr.find(_p("ph")) if nvPr is not None else None
            if ph is not None:
                return (ph.get("type") or "obj", ph.get("idx"))
            return None
    return None


def _find_placeholder(tree, typ, idx):
    """레이아웃/마스터 트리에서 같은 자리표시자를 찾는다(먼저 idx, 다음 type)."""
    if tree is None:
        return None
    type_match = None
    idx_match = None
    for el in tree.iter(_p("sp")):
        ph = _ph_of(el)
        if ph is None:
            continue
        t, i = ph
        if idx is not None and i is not None and str(i) == str(idx):
            idx_match = el
            if t == typ or typ in ("obj", ""):
                return el
        if t == typ:
            if type_match is None:
                type_match = el
    if idx_match is not None:
        return idx_match
    if type_match is not None:
        return type_match
    # ctrTitle ↔ title 상호 호환
    alt = {"title": "ctrTitle", "ctrTitle": "title"}.get(typ)
    if alt:
        for el in tree.iter(_p("sp")):
            ph = _ph_of(el)
            if ph is not None and ph[0] == alt:
                return el
    return None


def _sp_tree(slide_el):
    cSld = slide_el.find(_p("cSld"))
    return cSld.find(_p("spTree")) if cSld is not None else None


def _lst_of_sp(el):
    txBody = el.find(_p("txBody"))
    if txBody is None:
        return None
    return txBody.find(_a("lstStyle"))


# ------------------------------------------------------------------ 도형 변환
def _round_pt(prst: str, av_list, w_emu: int, h_emu: int) -> float:
    """둥근 사각형 등의 모서리 반지름(pt)."""
    try:
        adj = 16667
        if av_list is not None:
            for gd in av_list.findall(_a("gd")):
                if gd.get("name") in ("adj", "adj1") and gd.get("fmla", "").startswith("val "):
                    adj = int(float(gd.get("fmla").split()[1]))
                    break
        frac = max(0.0, min(0.5, adj / 100000.0))
        return round(frac * min(w_emu, h_emu) / 12700.0, 2)
    except Exception:
        return 0.0


def _shape_geom(spPr):
    prst = "rect"
    av = None
    if spPr is not None:
        pg = spPr.find(_a("prstGeom"))
        if pg is not None:
            prst = pg.get("prst") or "rect"
            av = pg.find(_a("avLst"))
        elif spPr.find(_a("custGeom")) is not None:
            prst = "custGeom"
    return prst, av


def _base_model(geom_box: dict, shape_id: str, name: str, grp_ids: list) -> dict:
    m = {
        "id": uuid.uuid4().hex[:8],
        "pptx_id": str(shape_id or ""),
        "name": name or "",
        **geom_box,
    }
    if grp_ids:
        m["grp_ids"] = list(grp_ids)
    return m


def _convert_sp(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    nv = el.find(_p("nvSpPr"))
    cNvPr = nv.find(_p("cNvPr")) if nv is not None else None
    shape_id = cNvPr.get("id") if cNvPr is not None else ""
    name = cNvPr.get("name") if cNvPr is not None else ""
    spPr = el.find(_p("spPr"))
    ph = _ph_of(el)
    xfrm = _xfrm_dict(spPr.find(_a("xfrm"))) if spPr is not None else None
    lst_layout = lst_master = None
    txstyle = None
    if ph is not None:
        typ, idx = ph
        lph = _find_placeholder(sc["layout_tree"], typ, idx)
        mph = _find_placeholder(sc["master_tree"], typ, idx)
        if xfrm is None and lph is not None:
            lsp = lph.find(_p("spPr"))
            xfrm = _xfrm_dict(lsp.find(_a("xfrm"))) if lsp is not None else None
        if xfrm is None and mph is not None:
            msp = mph.find(_p("spPr"))
            xfrm = _xfrm_dict(msp.find(_a("xfrm"))) if msp is not None else None
        lst_layout = _lst_of_sp(lph) if lph is not None else None
        lst_master = _lst_of_sp(mph) if mph is not None else None
        txstyle = _master_txstyle(sc["master_el"], typ)
    if xfrm is None:
        return []
    if xfrm["cx"] <= 0 or xfrm["cy"] <= 0:
        # 선(가로/세로선)은 한쪽이 0일 수 있으므로 최소 크기를 준다
        xfrm = dict(xfrm)
        xfrm["cx"] = max(xfrm["cx"], 1270)
        xfrm["cy"] = max(xfrm["cy"], 1270)
    box = _place(xfrm, parent_m, ctx.W, ctx.H)
    prst, av = _shape_geom(spPr)
    fill = _shape_fill(el, spPr, ctx)
    line = _shape_line(el, spPr, ctx)
    txBody = el.find(_p("txBody"))
    text = ""
    if txBody is not None:
        text = "".join(t.text or "" for t in txBody.iter(_a("t")))
    visible = (fill.get("type") != "none") or bool(line.get("color"))
    is_line_shape = prst in LINE_PRESETS
    if not text.strip() and not visible and not is_line_shape:
        return []
    grp = grp_ids
    if is_line_shape and not text.strip():
        m = _base_model(box, shape_id, name, grp)
        m["type"] = "line"
        _apply_line_to_model(m, line if line.get("color") else {"color": "#808080", "width": 1.0})
        m["shape"] = prst
        return [m]
    # 글자 모델
    if text.strip():
        sources = []
        if ph is not None and txstyle is not None:
            sources.append(txstyle)
        if lst_master is not None:
            sources.append(lst_master)
        if lst_layout is not None:
            sources.append(lst_layout)
        if ctx.default_text_style is not None:
            sources.insert(0, ctx.default_text_style)
        else:
            sources.insert(0, None)
        lst_self = _txbody_lst(txBody) if txBody is not None else None
        if lst_self is not None:
            sources.append(lst_self)
        if ph is None and txstyle is None:
            txstyle = _master_txstyle(sc["master_el"], "other")
            sources = [ctx.default_text_style, txstyle] + [s for s in sources[2:] if s is not None]
        body = _parse_body_pr(txBody, ctx)
        paragraphs, font_scale, _ = _parse_paragraphs(txBody, sources, el, ctx)
        if not text.strip() and not visible:
            return []
        m = _base_model(box, shape_id, name, grp)
        m.update({
            "type": "text",
            "align": paragraphs[0]["align"] if paragraphs else "left",
            "valign": body["valign"],
            "paragraphs": paragraphs or [{
                "text": "", "runs": [{"text": "", "size": 18, "color": _default_run_color(ctx),
                                      "font": ctx.theme.minor_ea}],
                "size": 18, "bold": False, "italic": False,
                "color": _default_run_color(ctx), "align": "left", "line_height": 1.2}],
            "font": (paragraphs[0]["runs"][0].get("font") if paragraphs else None)
                    or ctx.theme.minor_ea or "Malgun Gothic",
            "shape": prst if prst != "custGeom" else "rect",
            "insets": body["insets"],
            "wrap": body["wrap"],
            "vert": body["vert"],
            "autofit": body["autofit"],
            "font_scale": round(font_scale, 3),
        })
        _apply_fill_to_model(m, fill)
        _apply_line_to_model(m, line)
        if prst == "roundRect":
            m["radius_pt"] = _round_pt(prst, av, xfrm["cx"], xfrm["cy"])
        elif prst == "ellipse":
            m["radius_pt"] = round(min(xfrm["cx"], xfrm["cy"]) / 2.0 / 12700.0, 2)
        return [m]
    # 글자 없는 꾸밈 도형(색 사각형·선·원 등)
    m = _base_model(box, shape_id, name, grp)
    m["type"] = "shape"
    m["shape"] = prst if prst != "custGeom" else "rect"
    _apply_fill_to_model(m, fill)
    _apply_line_to_model(m, line)
    if prst == "roundRect":
        m["radius_pt"] = _round_pt(prst, av, xfrm["cx"], xfrm["cy"])
    elif prst == "ellipse":
        m["radius_pt"] = round(min(xfrm["cx"], xfrm["cy"]) / 2.0 / 12700.0, 2)
    return [m]


def _convert_cxn(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    nv = el.find(_p("nvCxnSpPr"))
    cNvPr = nv.find(_p("cNvPr")) if nv is not None else None
    shape_id = cNvPr.get("id") if cNvPr is not None else ""
    name = cNvPr.get("name") if cNvPr is not None else ""
    spPr = el.find(_p("spPr"))
    xfrm = _xfrm_dict(spPr.find(_a("xfrm"))) if spPr is not None else None
    if xfrm is None:
        return []
    if xfrm["cx"] <= 0 or xfrm["cy"] <= 0:
        xfrm = dict(xfrm)
        xfrm["cx"] = max(xfrm["cx"], 1270)
        xfrm["cy"] = max(xfrm["cy"], 1270)
    box = _place(xfrm, parent_m, ctx.W, ctx.H)
    line = _shape_line(el, spPr, ctx)
    if not line.get("color"):
        line = {"color": "#404040", "width": 1.0}
    m = _base_model(box, shape_id, name, grp_ids)
    m["type"] = "line"
    _apply_line_to_model(m, line)
    m["shape"] = "line"
    return [m]


def _convert_pic(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    nv = el.find(_p("nvPicPr"))
    cNvPr = nv.find(_p("cNvPr")) if nv is not None else None
    shape_id = cNvPr.get("id") if cNvPr is not None else ""
    name = cNvPr.get("name") if cNvPr is not None else ""
    spPr = el.find(_p("spPr"))
    xfrm = _xfrm_dict(spPr.find(_a("xfrm"))) if spPr is not None else None
    if xfrm is None:
        return []
    box = _place(xfrm, parent_m, ctx.W, ctx.H)
    blipFill = el.find(_p("blipFill"))
    blip = blipFill.find(_a("blip")) if blipFill is not None else None
    saved = ctx.save_blip(blip)
    if not saved:
        return []
    crop = [0.0, 0.0, 0.0, 0.0]  # 좌, 상, 우, 하
    src_rect = blipFill.find(_a("srcRect")) if blipFill is not None else None
    if src_rect is not None:
        try:
            crop = [max(0.0, int(src_rect.get("l") or 0) / 100000.0),
                    max(0.0, int(src_rect.get("t") or 0) / 100000.0),
                    max(0.0, int(src_rect.get("r") or 0) / 100000.0),
                    max(0.0, int(src_rect.get("b") or 0) / 100000.0)]
        except Exception:
            pass
    m = _base_model(box, shape_id, name, grp_ids)
    m.update({"type": "image", "src": saved[0], "file": saved[1], "crop": crop})
    alpha = 1.0
    amf = blipFill.find(_a("alphaModFix")) if blipFill is not None else None
    if amf is not None:
        try:
            alpha = max(0.0, min(1.0, int(amf.get("amt") or 100000) / 100000.0))
        except Exception:
            pass
    m["alpha"] = round(alpha, 3)
    line = _shape_line(el, spPr, ctx)
    _apply_line_to_model(m, line)
    return [m]


def _table_cell_text(tc, ctx: _Ctx, sources: list):
    txBody = tc.find(_a("txBody"))
    if txBody is None:
        return [], 14.0, _default_run_color(ctx)
    paragraphs, _, _ = _parse_paragraphs(txBody, sources, tc, ctx)
    size = paragraphs[0]["size"] if paragraphs else 14.0
    color = paragraphs[0]["color"] if paragraphs else _default_run_color(ctx)
    return paragraphs, size, color


def _convert_table(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    nv = el.find(_p("nvGraphicFramePr"))
    cNvPr = nv.find(_p("cNvPr")) if nv is not None else None
    shape_id = cNvPr.get("id") if cNvPr is not None else ""
    name = cNvPr.get("name") if cNvPr is not None else ""
    xfrm = _xfrm_dict(el.find(_p("xfrm")))
    if xfrm is None:
        return []
    box = _place(xfrm, parent_m, ctx.W, ctx.H)
    tbl = el.find(".//" + _a("tbl"))
    if tbl is None:
        return []
    tblPr = tbl.find(_a("tblPr"))
    cols = []
    grid = tbl.find(_a("tblGrid"))
    if grid is not None:
        for gc in grid.findall(_a("gridCol")):
            try:
                cols.append(max(1, int(gc.get("w") or 1)))
            except Exception:
                cols.append(1)
    total_w = sum(cols) or 1
    col_fracs = [round(c / total_w, 5) for c in cols]
    rows = tbl.findall(_a("tr"))
    row_heights = []
    for tr in rows:
        try:
            row_heights.append(max(1, int(tr.get("h") or 1)))
        except Exception:
            row_heights.append(1)
    total_h = sum(row_heights) or 1
    row_fracs = [round(h / total_h, 5) for h in row_heights]

    table_style = None
    tsid = tblPr.find(_a("tableStyleId")) if tblPr is not None else None
    if tsid is not None and tsid.text:
        table_style = tsid.text
    sources = [ctx.default_text_style, _master_txstyle(sc["master_el"], "other")]

    grid_cells = []
    plane_text = []
    for ri, tr in enumerate(rows):
        row_cells = []
        row_text = []
        for tc in tr.findall(_a("tc")):
            is_merge_cont = tc.get("hMerge") in ("1", "true") or tc.get("vMerge") in ("1", "true")
            cell = {"skip": is_merge_cont}
            try:
                cell["colspan"] = max(1, int(tc.get("gridSpan") or 1))
                cell["rowspan"] = max(1, int(tc.get("rowSpan") or 1))
            except Exception:
                cell["colspan"], cell["rowspan"] = 1, 1
            paragraphs, size, color = _table_cell_text(tc, ctx, sources)
            cell["paragraphs"] = paragraphs
            cell["text"] = "\n".join(p["text"] for p in paragraphs)
            cell["size"] = size
            cell["color"] = color
            tcPr = tc.find(_a("tcPr"))
            fill = None
            if tcPr is not None:
                for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill"):
                    f = tcPr.find(_a(tag))
                    if f is not None:
                        fill = _fill_from_el(f, ctx)
                        break
                anchor = tcPr.get("anchor")
                cell["valign"] = {"t": "top", "ctr": "middle", "b": "bottom"}.get(anchor or "t", "top")
                ins = []
                for attr, dflt in (("marL", 91440), ("marT", 45720), ("marR", 91440), ("marB", 45720)):
                    try:
                        ins.append(round(int(tcPr.get(attr) if tcPr.get(attr) is not None else dflt) / 12700.0, 2))
                    except Exception:
                        ins.append(round(dflt / 12700.0, 2))
                cell["insets"] = ins
                if tcPr.get("vert"):
                    cell["vert"] = tcPr.get("vert")
            else:
                cell["valign"] = "top"
                cell["insets"] = [7.2, 3.6, 7.2, 3.6]
            cell["fill"] = None
            cell["fill_alpha"] = 1.0
            if not is_merge_cont:
                _apply_fill_cell(cell, fill)
            cell.pop("fill_file", None)
            cell.pop("fill_grad", None)
            row_cells.append(cell)
            row_text.append(cell["text"].replace("\n", " "))
        grid_cells.append(row_cells)
        plane_text.append(row_text)
    m = _base_model(box, shape_id, name, grp_ids)
    m.update({"type": "table", "cols": col_fracs, "rows": row_fracs, "cells": grid_cells,
              "rows_text": plane_text, "rows": plane_text,
              "size": grid_cells[0][0]["size"] if grid_cells and grid_cells[0] else 14.0,
              "color": grid_cells[0][0]["color"] if grid_cells and grid_cells[0] else "#000000",
              "table_style": table_style})
    line = _shape_line(el, el.find(_p("spPr")), ctx)
    _apply_line_to_model(m, line)
    return [m]


def _apply_fill_cell(cell: dict, fill):
    if not fill or fill.get("type") == "none":
        cell["fill"] = None
        cell["fill_alpha"] = 1.0
        return
    if fill["type"] == "solid":
        cell["fill"] = fill["color"]
        cell["fill_alpha"] = round(float(fill.get("alpha", 1.0)), 3)
    elif fill["type"] == "gradient":
        cell["fill"] = fill["stops"][0]["color"]
        cell["fill_grad"] = fill
    elif fill["type"] == "image":
        cell["fill"] = None
        cell["fill_image"] = fill["url"]


def _convert_group(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    grpPr = el.find(_p("grpSpPr"))
    g = _xfrm_dict(grpPr.find(_a("xfrm"))) if grpPr is not None else None
    nv = el.find(_p("nvGrpSpPr"))
    cNvPr = nv.find(_p("cNvPr")) if nv is not None else None
    gid = cNvPr.get("id") if cNvPr is not None else ""
    if g is not None:
        gm = _mm(parent_m, _group_matrix(g))
    else:
        gm = parent_m
    child_grps = grp_ids + ([str(gid)] if gid else [])
    out = []
    for child in _iter_children(el):
        try:
            out.extend(_convert_element(child, gm, child_grps, ctx, sc))
        except Exception as exc:
            ctx.warn(f"그룹 안 도형을 읽지 못했습니다: {exc}")
    return out


def _iter_children(container):
    """p:spTree / p:grpSp 의 자식 중 도형 요소만, mc:AlternateContent 도 풀어서."""
    for child in container:
        tag = _local(child)
        if tag == "AlternateContent":
            fb = child.find("{%s}Fallback" % MC_NS)
            ch = child.find("{%s}Choice" % MC_NS)
            picked = None
            for cand in (fb, ch):
                if cand is not None and any(_local(x) in (
                        "sp", "pic", "grpSp", "cxnSp", "graphicFrame") for x in cand):
                    picked = cand
                    break
            if picked is not None:
                for sub in picked:
                    yield sub
        elif tag in ("sp", "pic", "grpSp", "cxnSp", "graphicFrame"):
            yield child


def _convert_element(el, parent_m, grp_ids, ctx: _Ctx, sc: dict):
    tag = _local(el)
    if tag == "sp":
        return _convert_sp(el, parent_m, grp_ids, ctx, sc)
    if tag == "pic":
        return _convert_pic(el, parent_m, grp_ids, ctx, sc)
    if tag == "cxnSp":
        return _convert_cxn(el, parent_m, grp_ids, ctx, sc)
    if tag == "grpSp":
        return _convert_group(el, parent_m, grp_ids, ctx, sc)
    if tag == "graphicFrame":
        uri = ""
        gd = el.find(".//" + _a("graphicData"))
        if gd is not None:
            uri = gd.get("uri") or ""
        if uri.endswith("/table"):
            return _convert_table(el, parent_m, grp_ids, ctx, sc)
        if uri.endswith("/chart") or uri.endswith("/diagram"):
            ctx.warn("차트·SmartArt 는 그림으로 바꿀 수 없어 건너뜁니다.")
        return []
    return []


# ------------------------------------------------------------------ 슬라이드 배경·테두리
def _bg_model(bg_el, ctx: _Ctx):
    if bg_el is None:
        return None
    bgPr = bg_el.find(_p("bgPr"))
    if bgPr is not None:
        for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill"):
            f = bgPr.find(_a(tag))
            if f is not None:
                return _fill_from_el(f, ctx)
        return None
    bgRef = bg_el.find(_p("bgRef"))
    if bgRef is not None:
        try:
            idx = int(bgRef.get("idx") or 1001)
        except Exception:
            idx = 1001
        ph = _ref_color(bgRef, ctx)
        tmpl = _theme_fill_tmpl(ctx, idx)
        if tmpl is not None:
            return _fill_from_el(tmpl, ctx, ph)
        if ph:
            return {"type": "solid", "color": ph[0], "alpha": ph[1]}
    return None


def _slide_background(slide_el, layout_el, master_el, ctx: _Ctx) -> dict:
    for el in (slide_el, layout_el, master_el):
        try:
            cSld = el.find(_p("cSld"))
            bg = cSld.find(_p("bg")) if cSld is not None else None
            if bg is None:
                continue
            fill = _bg_model(bg, ctx)
            if fill:
                return fill
        except Exception:
            continue
    key = ctx.clr_map.get("bg1", "lt1")
    hexv = ctx.theme.colors.get(key) or ctx.theme.colors.get("lt1") or "FFFFFF"
    return {"type": "solid", "color": "#" + hexv.lstrip("#"), "alpha": 1.0}


def _clr_map(master_el, layout_el, slide_el) -> dict:
    out = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
           "accent1": "accent1", "accent2": "accent2", "accent3": "accent3",
           "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
           "hlink": "hlink", "folHlink": "folHlink"}
    try:
        cm = master_el.find(_p("clrMap"))
        if cm is not None:
            out.update({k: v for k, v in cm.attrib.items()})
    except Exception:
        pass
    for el in (layout_el, slide_el):
        try:
            ovr = el.find(_p("clrMapOvr"))
            if ovr is not None and ovr.find(_a("overrideClrMapping")) is not None:
                out.update(dict(ovr.find(_a("overrideClrMapping")).attrib))
        except Exception:
            pass
    return out


# ------------------------------------------------------------------ 애니메이션·소리·메모
def _timing_steps(slide_el, known_ids):
    """PowerPoint 애니메이션(클릭할 때 한 컷씩) 순서."""
    timing = slide_el.find(_p("timing"))
    if timing is None:
        return []
    main = None
    for ctn in timing.iter(_p("cTn")):
        if ctn.get("nodeType") == "mainSeq":
            main = ctn
            break
    if main is None:
        return []
    holder = main.find(_p("childTnLst"))
    if holder is None:
        return []
    groups = []
    for par in holder.findall(_p("par")):
        items, seen = [], set()
        for tgt in par.iter(_p("spTgt")):
            sid = tgt.get("spid")
            if not sid or sid not in known_ids:
                continue
            item = {"sid": sid}
            tx = tgt.find(_p("txEl"))
            if tx is not None:
                rng = tx.find(_p("pRg"))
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
            if not rel.reltype.endswith("/audio") and not rel.reltype.endswith("/video"):
                continue
            if rel.is_external:
                continue
            part = rel.target_part
            name = str(part.partname).rsplit("/", 1)[-1]
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if rel.reltype.endswith("/video"):
                # 화면에 걸린 동영상은 그림 포스터로만 두고 소리로 쓰지 않는다
                continue
            if ext not in ("mp3", "wav", "m4a", "wma", "ogg", "mp4", "aac"):
                continue
            media_dir.mkdir(parents=True, exist_ok=True)
            target = media_dir / f"s{index}_{name}"
            target.write_bytes(part.blob)
            out.append({"file": target.name,
                        "url": f"/pptx/media/{deck_id}/{target.name}"})
        except Exception:
            continue
    return out


def _notes(slide):
    try:
        return slide.notes_slide.notes_text_frame.text or ""
    except Exception:
        return ""


# ------------------------------------------------------------------ 가져오기
def import_pptx(src: Path, deck_id: str, deck_folder: Path) -> dict:
    try:
        prs = Presentation(str(src))
    except Exception as exc:
        raise ValueError(
            "파워포인트 파일을 열지 못했습니다. 손상되었거나 지원하지 않는 파일(.ppt 등)일 수 있습니다. "
            "PowerPoint에서 .pptx로 다시 저장해 주세요.") from exc
    W = int(prs.slide_width or 12192000)
    H = int(prs.slide_height or 6858000)
    images_dir = deck_folder / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    ctx = _Ctx(prs, W, H, deck_id, images_dir, deck_folder)
    slides = []
    warnings = []
    try:
        slide_list = list(prs.slides)
    except Exception as exc:
        raise ValueError(f"슬라이드 목록을 읽지 못했습니다: {exc}") from exc
    for si, slide in enumerate(slide_list):
        try:
            slide_model = _import_slide(slide, si, ctx)
        except Exception as exc:  # 한 슬라이드가 통째로 깨져도 나머지는 살린다
            warnings.append(f"{si + 1}번 슬라이드를 읽지 못했습니다: {exc}")
            slide_model = {
                "id": uuid.uuid4().hex[:8], "bg": "#000000", "bg_image": "",
                "shapes": [], "notes": "", "steps": [], "steps_auto": False,
                "audio": None, "audios": [], "error": str(exc)[:200],
            }
        slides.append(slide_model)
    if ctx.warnings:
        warnings.extend(ctx.warnings)
    return {
        "id": deck_id,
        "name": src.name,
        "width": W,
        "height": H,
        "slides": slides,
        "warnings": warnings[:60],
        "created": time.time(),
    }


def _import_slide(slide, si: int, ctx: _Ctx) -> dict:
    slide_el = slide._element
    layout = slide.slide_layout
    layout_el = layout._element
    master = layout.slide_master
    master_el = master._element
    ctx.theme = ctx.theme_for(master)
    ctx.clr_map = _clr_map(master_el, layout_el, slide_el)
    ctx.part = slide.part
    sc = {
        "layout_tree": _sp_tree(layout_el),
        "master_tree": _sp_tree(master_el),
        "layout_el": layout_el,
        "master_el": master_el,
    }
    bg = _slide_background(slide_el, layout_el, master_el, ctx)
    model_bg = "#000000"
    bg_image = ""
    bg_grad = None
    if bg:
        if bg.get("type") == "solid":
            model_bg = bg["color"]
        elif bg.get("type") == "gradient":
            model_bg = bg["stops"][0]["color"]
            bg_grad = {"stops": bg["stops"], "angle": bg.get("angle", 90)}
        elif bg.get("type") == "image":
            model_bg = "#000000"
            bg_image = bg["url"]
    shapes = []
    tree = _sp_tree(slide_el)
    if tree is not None:
        for el in _iter_children(tree):
            try:
                shapes.extend(_convert_element(el, _ident(), [], ctx, sc))
            except Exception as exc:
                tag = _local(el)
                name = ""
                try:
                    cn = el.find(".//" + _p("cNvPr"))
                    name = cn.get("name") if cn is not None else ""
                except Exception:
                    pass
                ctx.warn(f"{si + 1}번 슬라이드 '{name or tag}' 요소를 읽지 못했습니다: {exc}")
    slide_model = {
        "id": uuid.uuid4().hex[:8],
        "bg": model_bg,
        "bg_image": bg_image,
        "bg_grad": bg_grad,
        "shapes": shapes,
        "notes": _notes(slide),
    }
    known = {}
    group_targets: dict = {}
    for sh in shapes:
        for gid in [sh.get("pptx_id")] + list(sh.get("grp_ids") or []):
            if gid:
                known.setdefault(str(gid), sh["id"])
        for gid in (sh.get("grp_ids") or []):
            group_targets.setdefault(str(gid), []).append(sh["id"])
    groups = []
    for group in _timing_steps(slide_el, known):
        converted = []
        seen_ids = set()
        for item in group:
            sid = known.get(item["sid"])
            if not sid:
                continue
            targets = group_targets.get(item["sid"], [sid])
            for t in targets:
                if t in seen_ids:
                    continue
                seen_ids.add(t)
                entry = {"sid": t}
                if "from" in item and len(targets) == 1 and item["sid"] == str(
                        next((sh.get("pptx_id") for sh in shapes if sh["id"] == t), "")):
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
    try:
        audios = _slide_audio(slide, ctx.deck_folder, si + 1, ctx.deck_id)
    except Exception:
        audios = []
    slide_model["audio"] = audios[0] if audios else None
    slide_model["audios"] = audios
    return slide_model


# ------------------------------------------------------------------ PowerPoint PNG 가져오기
def import_pptx_png(deck_id: str, name: str, source_rel: str, png_files: list[Path],
                    base_deck: dict | None = None, width: int = 12192000,
                    height: int = 6858000) -> dict:
    """PowerPoint COM으로 내보낸 슬라이드 PNG 한 장 = 슬라이드 한 장인 덱."""
    old_slides = (base_deck or {}).get("slides") or []
    slides = []
    for i, png in enumerate(png_files):
        old = old_slides[i] if i < len(old_slides) else {}
        slides.append({
            "id": uuid.uuid4().hex[:8],
            "bg": "#000000",
            "bg_image": "",
            "shapes": [{
                "type": "image",
                "id": uuid.uuid4().hex[:8],
                "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0,
                "rot": 0.0, "flipH": False, "flipV": False,
                "src": f"/pptx/image/{deck_id}/{png.name}",
                "file": png.name,
                "crop": [0.0, 0.0, 0.0, 0.0],
                "name": f"슬라이드 {i + 1} (PowerPoint PNG)",
            }],
            "notes": old.get("notes", ""),
            "steps": [],
            "steps_auto": False,
            "audio": old.get("audio"),
            "audios": old.get("audios", []),
        })
    return {
        "id": deck_id,
        "name": name,
        "width": int(width or 12192000),
        "height": int(height or 6858000),
        "slides": slides,
        "warnings": [],
        "created": (base_deck or {}).get("created") or time.time(),
        "source": source_rel,
        "render": "powerpoint-png",
        "step_mode": False,
        "slide_audio": bool((base_deck or {}).get("slide_audio", True)),
    }


# ----------------------------------------------------------------------------- 내보내기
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
                el = etree.SubElement(rPr, qn(tag))
            el.set("typeface", font_name)
    except Exception:
        pass


def _add_text(slide, sh, W, H, deck):
    box = slide.shapes.add_textbox(
        Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
        Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))
    tf = box.text_frame
    tf.word_wrap = sh.get("wrap", "square") != "none"
    try:
        ins = sh.get("insets") or [7.2, 3.6, 7.2, 3.6]
        tf.margin_left = Emu(int(ins[0] * 12700))
        tf.margin_top = Emu(int(ins[1] * 12700))
        tf.margin_right = Emu(int(ins[2] * 12700))
        tf.margin_bottom = Emu(int(ins[3] * 12700))
    except Exception:
        pass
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
    if sh.get("line"):
        try:
            box.line.color.rgb = _rgb(sh["line"])
            box.line.width = Pt(max(0.25, float(sh.get("line_width") or 0.75)))
        except Exception:
            pass
    else:
        try:
            box.line.fill.background()
        except Exception:
            pass
    font_name = sh.get("font") or "Malgun Gothic"
    paras = sh.get("paragraphs") or [{"text": "", "size": 18}]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ALIGN_TO_PPT.get(para.get("align", sh.get("align", "left")), PP_ALIGN.LEFT)
        try:
            lh = float(para.get("line_height") or 1.2) / 1.2
            p.line_spacing = max(0.6, min(3.0, lh))
        except Exception:
            pass
        psize = float(para.get("size") or 18)
        runs = para.get("runs") or None
        if runs:
            for rdef in runs:
                if not (rdef.get("text") or ""):
                    continue
                parts = rdef["text"].split("\n")
                for pi, part in enumerate(parts):
                    if pi > 0:
                        p.add_line_break()
                    if not part:
                        continue
                    r = p.add_run()
                    r.text = part
                    r.font.size = Pt(float(rdef.get("size") or psize))
                    r.font.bold = bool(rdef.get("bold", para.get("bold")))
                    r.font.italic = bool(rdef.get("italic", para.get("italic")))
                    r.font.color.rgb = _rgb(rdef.get("color") or para.get("color") or "#FFFFFF")
                    _set_typeface(r, rdef.get("font") or font_name)
        else:
            r = p.add_run()
            r.text = para.get("text", "").replace("\n", " ")
            r.font.size = Pt(psize)
            r.font.bold = bool(para.get("bold"))
            r.font.italic = bool(para.get("italic"))
            r.font.color.rgb = _rgb(para.get("color") or "#FFFFFF")
            _set_typeface(r, font_name)


def _add_image(slide, sh, W, H, deck):
    img = _deck_image_path(deck["id"], sh)
    if not img:
        return
    pic = slide.shapes.add_picture(str(img), Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
                                   Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))
    crop = sh.get("crop") or [0, 0, 0, 0]
    try:
        pic.crop_left = max(0.0, min(0.95, float(crop[0] or 0)))
        pic.crop_top = max(0.0, min(0.95, float(crop[1] or 0)))
        pic.crop_right = max(0.0, min(0.95, float(crop[2] or 0)))
        pic.crop_bottom = max(0.0, min(0.95, float(crop[3] or 0)))
    except Exception:
        pass


def _deck_image_path(deck_id, sh):
    from presenter import store
    name = sh.get("file")
    if not name:
        src = sh.get("src") or ""
        name = src.rsplit("/", 1)[-1]
    p = store.deck_path(deck_id) / "images" / name
    return p if p.exists() else None


def _add_table(slide, sh, W, H, deck):
    rows = sh.get("rows_text") or sh.get("rows") or []
    grid = sh.get("cells") or []
    if not rows and not grid:
        return
    nrows = len(grid) if grid else len(rows)
    ncols = max(len(r) for r in (grid or rows)) if (grid or rows) else 0
    if nrows <= 0 or ncols <= 0:
        return
    shape = slide.shapes.add_table(
        nrows, ncols, Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H)),
        Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H))))
    table = shape.table
    col_fracs = sh.get("cols") or []
    if col_fracs and len(col_fracs) == ncols:
        for ci, frac in enumerate(col_fracs):
            try:
                table.columns[ci].width = Emu(int(frac * sh["w"] * W))
            except Exception:
                pass
    for ri in range(nrows):
        for ci in range(ncols):
            cell = table.cell(ri, ci)
            if grid and ri < len(grid) and ci < len(grid[ri]):
                cd = grid[ri][ci]
                if cd.get("skip"):
                    continue
                cell.text = cd.get("text", "")
                if cd.get("fill"):
                    try:
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = _rgb(cd["fill"])
                    except Exception:
                        pass
                for p in cell.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(float(cd.get("size") or sh.get("size") or 14))
                        r.font.color.rgb = _rgb(cd.get("color") or sh.get("color") or "#000000")
                        _set_typeface(r, "Malgun Gothic")
            else:
                text = rows[ri][ci] if ri < len(rows) and ci < len(rows[ri]) else ""
                cell.text = text
                for p in cell.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(float(sh.get("size") or 18))
                        r.font.color.rgb = _rgb(sh.get("color") or "#000000")
                        _set_typeface(r, "Malgun Gothic")


def _add_shape(slide, sh, W, H, deck):
    from pptx.enum.shapes import MSO_SHAPE as _MS
    x, y = Emu(int(sh["x"] * W)), Emu(int(sh["y"] * H))
    w, h = Emu(max(1, int(sh["w"] * W))), Emu(max(1, int(sh["h"] * H)))
    shape_name = sh.get("shape") or "rect"
    auto = {"ellipse": _MS.OVAL, "roundRect": _MS.ROUNDED_RECTANGLE,
            "diamond": _MS.DIAMOND, "triangle": _MS.ISOSCELES_TRIANGLE,
            "rtTriangle": _MS.RIGHT_TRIANGLE}.get(shape_name, _MS.RECTANGLE)
    obj = slide.shapes.add_shape(auto, x, y, w, h)
    try:
        if sh.get("fill"):
            obj.fill.solid()
            obj.fill.fore_color.rgb = _rgb(sh["fill"])
        else:
            obj.fill.background()
    except Exception:
        pass
    try:
        if sh.get("line"):
            obj.line.color.rgb = _rgb(sh["line"])
            obj.line.width = Pt(max(0.25, float(sh.get("line_width") or 0.75)))
        else:
            obj.line.fill.background()
    except Exception:
        pass
    if shape_name == "roundRect" and sh.get("radius_pt"):
        try:
            obj.adjustments[0] = max(0.0, min(0.5, float(sh["radius_pt"]) /
                                                max(1.0, min(sh["w"] * W, sh["h"] * H) / 12700.0)))
        except Exception:
            pass


def _add_line(slide, sh, W, H, deck):
    from pptx.enum.shapes import MSO_CONNECTOR
    x1 = sh["x"] * W + (sh["w"] * W if sh.get("flipH") else 0)
    y1 = sh["y"] * H + (sh["h"] * H if sh.get("flipV") else 0)
    x2 = sh["x"] * W + (0 if sh.get("flipH") else sh["w"] * W)
    y2 = sh["y"] * H + (0 if sh.get("flipV") else sh["h"] * H)
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Emu(int(x1)), Emu(int(y1)),
                                    Emu(int(x2)), Emu(int(y2)))
    try:
        ln.line.color.rgb = _rgb(sh.get("line") or "#808080")
        ln.line.width = Pt(max(0.25, float(sh.get("line_width") or 1.0)))
    except Exception:
        pass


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
                elif t == "shape":
                    _add_shape(slide, sh, W, H, deck)
                elif t == "line":
                    _add_line(slide, sh, W, H, deck)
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


# ------------------------------------------------------------------ 4:3 → 16:9 변환 (v1.4.1)
SLIDE_W16 = 12192000
SLIDE_H16 = 6858000

CONVERT_MODES = {
    "pad": "비율 유지 · 배경 채움",
    "stretch": "가로 늘리기",
    "fill": "폭 맞춤 확대",
}
CONVERT_HINTS = {
    "pad": "4:3 슬라이드를 비율 그대로 16:9 화면 가운데에 놓고 좌우 여백은 배경색(또는 배경 사진)으로 채웁니다. 글자·도형이 찌그러지지 않습니다.",
    "stretch": "슬라이드 전체를 가로로 16:9 폭까지 늘려 화면을 꽉 채웁니다. 도형·사진이 가로로 늘어나 보입니다(글자 크기는 유지).",
    "fill": "4:3 슬라이드를 16:9 폭에 맞춰 등비 확대합니다. 글자가 커지지만 위·아래가 잘릴 수 있습니다.",
}


def aspect_info(width=None, height=None) -> dict:
    """슬라이드 크기(EMU)에서 비율을 판별한다.

    기존 덱도 폭/높이가 4:3(abs(w/h - 4/3) < 0.08 또는 w/h < 1.65)이면
    `is_4x3`=True → UI에 `4:3` 배지를 띄운다.
    """
    try:
        w = int(width) if width else SLIDE_W16
        h = int(height) if height else SLIDE_H16
    except Exception:
        w, h = SLIDE_W16, SLIDE_H16
    if w <= 0 or h <= 0:
        w, h = SLIDE_W16, SLIDE_H16
    r = w / float(h)
    is_16x9 = abs(r - 16.0 / 9.0) < 0.05
    is_4x3 = bool((abs(r - 4.0 / 3.0) < 0.08) or (r < 1.65))
    if is_16x9:
        label = "16:9"
    elif abs(r - 16.0 / 10.0) < 0.03:
        label = "16:10"
    elif abs(r - 4.0 / 3.0) < 0.08:
        label = "4:3"
    else:
        label = "기타"
    needs = bool(is_4x3 and not is_16x9)
    return {
        "width": w, "height": h, "ratio": round(r, 4), "label": label,
        "badge": "4:3" if is_4x3 else label,
        "is_16x9": bool(is_16x9), "is_4x3": is_4x3, "needs_convert": needs,
    }


def aspect_label(width=None, height=None) -> str:
    return aspect_info(width, height)["label"]


def is_widescreen(width=None, height=None) -> bool:
    return bool(aspect_info(width, height)["is_16x9"])


def _convert_params(w0: float, h0: float, mode: str) -> dict:
    """정규화 좌표(0~1) 변환 계수와 글자 배율."""
    W1, H1 = float(SLIDE_W16), float(SLIDE_H16)
    w0, h0 = float(w0), float(h0)
    if mode == "pad":
        # 비율 유지 · 가운데 정렬 → 좌우(또는 위아래) 여백은 배경으로 채워진다
        s = min(W1 / w0, H1 / h0)
        cw, ch = w0 * s, h0 * s
        ox, oy = (W1 - cw) / 2.0, (H1 - ch) / 2.0
        return {"ax": cw / W1, "bx": ox / W1, "ay": ch / H1, "by": oy / H1,
                "font": s, "scale": s, "content_w": cw, "content_h": ch,
                "offset_x": ox, "offset_y": oy}
    if mode == "stretch":
        # 가로만 늘려 꽉 채움. 글자 크기는 높이 기준으로 유지(가로만 늘어남)
        return {"ax": 1.0, "bx": 0.0, "ay": 1.0, "by": 0.0,
                "font": H1 / h0, "scale": W1 / w0,
                "content_w": W1, "content_h": H1, "offset_x": 0.0, "offset_y": 0.0}
    # fill: 폭 맞춤 등비 확대(세로 중앙 기준 → 위/아래가 잘릴 수 있음)
    s = W1 / w0
    ch = h0 * s
    oy = (H1 - ch) / 2.0
    return {"ax": 1.0, "bx": 0.0, "ay": ch / H1, "by": oy / H1,
            "font": s, "scale": s, "content_w": W1, "content_h": ch,
            "offset_x": 0.0, "offset_y": oy}


def _scale_pt(v, f: float):
    try:
        return round(float(v) * f, 2)
    except Exception:
        return v


def _scale_paragraphs(paras, f: float) -> None:
    if not isinstance(paras, list):
        return
    for p in paras:
        if not isinstance(p, dict):
            continue
        if p.get("size") is not None:
            p["size"] = _scale_pt(p["size"], f)
        for k in ("space_before", "space_after", "marL", "indent"):
            if p.get(k) is not None:
                p[k] = _scale_pt(p[k], f)
        for r in p.get("runs") or []:
            if isinstance(r, dict) and r.get("size") is not None:
                r["size"] = _scale_pt(r["size"], f)


def _transform_shape_16x9(sh: dict, prm: dict) -> None:
    if not isinstance(sh, dict):
        return
    ax, bx, ay, by = prm["ax"], prm["bx"], prm["ay"], prm["by"]
    f = prm["font"]
    try:
        x = float(sh.get("x") or 0.0)
        y = float(sh.get("y") or 0.0)
        w = float(sh.get("w") or 0.0)
        h = float(sh.get("h") or 0.0)
    except Exception:
        return
    sh["x"] = round(x * ax + bx, 5)
    sh["w"] = round(w * ax, 5)
    sh["y"] = round(y * ay + by, 5)
    sh["h"] = round(h * ay, 5)
    if abs(f - 1.0) <= 1e-6:
        return
    if sh.get("size") is not None:
        sh["size"] = _scale_pt(sh["size"], f)
    if sh.get("radius_pt") is not None:
        sh["radius_pt"] = _scale_pt(sh["radius_pt"], f)
    if sh.get("line_width"):
        sh["line_width"] = _scale_pt(sh["line_width"], f)
    if isinstance(sh.get("insets"), list):
        sh["insets"] = [_scale_pt(v, f) for v in sh["insets"]]
    _scale_paragraphs(sh.get("paragraphs"), f)
    cells = sh.get("cells")
    if isinstance(cells, list):
        for row in cells:
            for cell in (row or []):
                if not isinstance(cell, dict):
                    continue
                if cell.get("size") is not None:
                    cell["size"] = _scale_pt(cell["size"], f)
                if isinstance(cell.get("insets"), list):
                    cell["insets"] = [_scale_pt(v, f) for v in cell["insets"]]
                _scale_paragraphs(cell.get("paragraphs"), f)


def original_deck_path(folder) -> Path:
    return Path(folder) / "original_deck.json"


def load_original_deck(folder) -> dict | None:
    """변환 전(4:3) 원본 덱 사본. 있으면 되돌리기·다른 방식 재변환의 기준이 된다."""
    if not folder:
        return None
    try:
        p = original_deck_path(folder)
        if not p.exists():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("slides"):
            return d
    except Exception:
        return None
    return None


def clear_original_deck(folder) -> None:
    try:
        original_deck_path(folder).unlink()
    except Exception:
        pass


def convert_deck_16x9(deck: dict, mode: str = "pad", folder=None,
                      from_original: bool = True) -> dict:
    """4:3(또는 16:10 등 비-16:9) 덱을 16:9(12192000×6858000) 덱으로 변환한 새 덱을 돌려준다.

    - folder가 주어지면 처음 변환할 때 변환 전 원본을 `original_deck.json`에 보관한다.
      이후 다른 방식으로 다시 변환하거나 `revert_deck_16x9()`로 되돌릴 때 이 원본을 쓴다
      (변환을 거듭해도 좌표가 누적 변형되지 않는다).
    - PNG 모드 덱(mode: "png", 슬라이드당 그림 1장)도 같은 규칙으로 변환된다.
    """
    mode = (mode or "pad").strip().lower()
    if mode in ("1", "true", "yes", "on", "auto"):
        mode = "pad"
    if mode not in CONVERT_MODES:
        raise ValueError("지원하지 않는 변환 방식입니다. (pad / stretch / fill 중 하나)")
    base = load_original_deck(folder) if (folder and from_original) else None
    if base is None:
        base = copy.deepcopy(deck)
        base.pop("aspect_converted", None)
    info = aspect_info(base.get("width"), base.get("height"))
    if info["is_16x9"]:
        raise ValueError("이 PPT는 이미 16:9 비율이라 변환할 필요가 없습니다.")
    w0, h0 = info["width"], info["height"]
    prm = _convert_params(w0, h0, mode)
    slides = copy.deepcopy(base.get("slides") or [])
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        for sh in slide.get("shapes") or []:
            try:
                _transform_shape_16x9(sh, prm)
            except Exception:
                continue
    new_deck = dict(base)
    new_deck["slides"] = slides
    new_deck["width"] = SLIDE_W16
    new_deck["height"] = SLIDE_H16
    new_deck["aspect_converted"] = {
        "mode": mode,
        "mode_label": CONVERT_MODES[mode],
        "hint": CONVERT_HINTS[mode],
        "from_width": w0,
        "from_height": h0,
        "from_label": info["label"],
        "font_scale": round(float(prm["font"]), 4),
        "at": time.time(),
    }
    if folder is not None and not original_deck_path(folder).exists():
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            orig = copy.deepcopy(base)
            orig.pop("aspect_converted", None)
            original_deck_path(folder).write_text(
                json.dumps(orig, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return new_deck


def revert_deck_16x9(deck: dict, folder) -> dict:
    """보관해 둔 4:3 원본으로 되돌린 덱을 돌려준다."""
    orig = load_original_deck(folder)
    if orig is None:
        raise ValueError("4:3 원본이 보관되어 있지 않아 되돌릴 수 없습니다. 파일을 다시 등록해 주세요.")
    out = copy.deepcopy(orig)
    out.pop("aspect_converted", None)
    out["id"] = deck.get("id") or out.get("id")
    return out
