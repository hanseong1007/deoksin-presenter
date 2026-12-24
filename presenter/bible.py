"""성경 데이터·역본 가져오기·구절 파싱·템플릿·PPTX 내보내기.

- 기본 역본 2종(개역개정 NKRV, 새한글성경 NKT)을 `assets/bibles/*.json.gz` 로 내장한다.
- 다른 역본은 .txt/.csv/.tsv/.xlsx/.json/.xml(OSIS·Zefania)/.sqlite(.db/.bbl/.mybible)
  파일을 올려 추가할 수 있고, 인코딩(UTF-8/UTF-16/CP949)을 자동으로 판별한다.
- 성경 템플릿(배경·글꼴·크기·색·위치·배경 박스)과 즐겨찾기·최근 구절은
  라이브러리(data/library.json)의 `bible` 항목에 저장한다.
"""
from __future__ import annotations

import io
import csv
import gzip
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

# ------------------------------------------------------------------ 정경(66권)

# (id, 한글 전체명, 약칭, 영문, 추가 약칭, 구약여부)
_CANON_RAW = [
    ("GEN", "창세기", "창", "Genesis", ["창", "창세"], True),
    ("EXO", "출애굽기", "출", "Exodus", ["출", "출애굽", "탈출"], True),
    ("LEV", "레위기", "레", "Leviticus", ["레", "레위"], True),
    ("NUM", "민수기", "민", "Numbers", ["민", "민수"], True),
    ("DEU", "신명기", "신", "Deuteronomy", ["신", "신명"], True),
    ("JOS", "여호수아", "수", "Joshua", ["수", "여호"], True),
    ("JDG", "사사기", "삿", "Judges", ["삿", "사사"], True),
    ("RUT", "룻기", "룻", "Ruth", [], True),
    ("1SA", "사무엘상", "삼상", "1 Samuel", ["삼상", "1사무엘"], True),
    ("2SA", "사무엘하", "삼하", "2 Samuel", ["삼하", "2사무엘"], True),
    ("1KI", "열왕기상", "왕상", "1 Kings", ["왕상"], True),
    ("2KI", "열왕기하", "왕하", "2 Kings", ["왕하"], True),
    ("1CH", "역대상", "대상", "1 Chronicles", ["대상"], True),
    ("2CH", "역대하", "대하", "2 Chronicles", ["대하"], True),
    ("EZR", "에스라", "스", "Ezra", [], True),
    ("NEH", "느헤미야", "느", "Nehemiah", ["느헤"], True),
    ("EST", "에스더", "에", "Esther", ["에스텔"], True),
    ("JOB", "욥기", "욥", "Job", [], True),
    ("PSA", "시편", "시", "Psalms", ["시편"], True),
    ("PRO", "잠언", "잠", "Proverbs", [], True),
    ("ECC", "전도서", "전", "Ecclesiastes", ["전도"], True),
    ("SNG", "아가", "아", "Song of Solomon", ["아가서"], True),
    ("ISA", "이사야", "사", "Isaiah", ["이사"], True),
    ("JER", "예레미야", "렘", "Jeremiah", ["예레"], True),
    ("LAM", "예레미야애가", "애", "Lamentations", ["애가"], True),
    ("EZK", "에스겔", "겔", "Ezekiel", [], True),
    ("DAN", "다니엘", "단", "Daniel", [], True),
    ("HOS", "호세아", "호", "Hosea", [], True),
    ("JOL", "요엘", "욜", "Joel", [], True),
    ("AMO", "아모스", "암", "Amos", [], True),
    ("OBA", "오바댜", "옵", "Obadiah", [], True),
    ("JON", "요나", "욘", "Jonah", [], True),
    ("MIC", "미가", "미", "Micah", [], True),
    ("NAM", "나훔", "나", "Nahum", [], True),
    ("HAB", "하박국", "합", "Habakkuk", [], True),
    ("ZEP", "스바냐", "습", "Zephaniah", [], True),
    ("HAG", "학개", "학", "Haggai", [], True),
    ("ZEC", "스가랴", "슥", "Zechariah", [], True),
    ("MAL", "말라기", "말", "Malachi", [], True),
    ("MAT", "마태복음", "마", "Matthew", ["마태"], False),
    ("MRK", "마가복음", "막", "Mark", ["마가"], False),
    ("LUK", "누가복음", "눅", "Luke", ["누가"], False),
    ("JHN", "요한복음", "요", "John", ["요한", "요복"], False),
    ("ACT", "사도행전", "행", "Acts", ["사도"], False),
    ("ROM", "로마서", "롬", "Romans", ["로마"], False),
    ("1CO", "고린도전서", "고전", "1 Corinthians", ["고린1"], False),
    ("2CO", "고린도후서", "고후", "2 Corinthians", ["고린2"], False),
    ("GAL", "갈라디아서", "갈", "Galatians", [], False),
    ("EPH", "에베소서", "엡", "Ephesians", [], False),
    ("PHP", "빌립보서", "빌", "Philippians", ["빌립"], False),
    ("COL", "골로새서", "골", "Colossians", [], False),
    ("1TH", "데살로니가전서", "살전", "1 Thessalonians", [], False),
    ("2TH", "데살로니가후서", "살후", "2 Thessalonians", [], False),
    ("1TI", "디모데전서", "딤전", "1 Timothy", [], False),
    ("2TI", "디모데후서", "딤후", "2 Timothy", [], False),
    ("TIT", "디도서", "딛", "Titus", [], False),
    ("PHM", "빌레몬서", "몬", "Philemon", ["빌레몬"], False),
    ("HEB", "히브리서", "히", "Hebrews", ["히브리"], False),
    ("JAS", "야고보서", "약", "James", ["야고"], False),
    ("1PE", "베드로전서", "벧전", "1 Peter", [], False),
    ("2PE", "베드로후서", "벧후", "2 Peter", [], False),
    ("1JN", "요한1서", "요일", "1 John", ["요한1", "1요한", "요1"], False),
    ("2JN", "요한2서", "요이", "2 John", ["요한2", "2요한", "요2"], False),
    ("3JN", "요한3서", "요삼", "3 John", ["요한3", "3요한", "요3"], False),
    ("JUD", "유다서", "유", "Jude", ["유다"], False),
    ("REV", "요한계시록", "계", "Revelation", ["계시", "계시록", "묵시"], False),
]

CANON = []
for _order, (_id, _name, _abbr, _en, _extra, _ot) in enumerate(_CANON_RAW, 1):
    CANON.append({"order": _order, "id": _id, "name": _name, "abbr": _abbr,
                  "en": _en, "aliases": _extra, "ot": _ot})
BOOK_BY_ID = {b["id"]: b for b in CANON}
BOOK_BY_ORDER = {b["order"]: b for b in CANON}


def _norm_alias(s: str) -> str:
    return re.sub(r"[\s.\-_]+", "", str(s or "")).lower()


_ALIAS = {}


def _add_alias(alias: str, bid: str, priority: int = 0):
    key = _norm_alias(alias)
    if not key:
        return
    # 먼저 등록된(우선순위 높은) 별칭을 유지한다. 예: "사"=이사야
    if key not in _ALIAS:
        _ALIAS[key] = bid


for _b in CANON:
    for _a in [_b["id"], _b["name"], _b["abbr"], _b["en"]] + list(_b["aliases"]):
        _add_alias(_a, _b["id"])
# 정경 순서대로 길이 긴 별칭부터 검사해야 '삼상' 이 '사' 보다 먼저 잡힌다.
_ALIAS_SORTED = sorted(_ALIAS.keys(), key=len, reverse=True)

# OSIS/영문 id → 정경 id
_OSIS_MAP = {
    "gen": "GEN", "exod": "EXO", "exo": "EXO", "lev": "LEV", "num": "NUM", "deut": "DEU",
    "josh": "JOS", "jos": "JOS", "judg": "JDG", "jdg": "JDG", "ruth": "RUT", "rut": "RUT",
    "1sam": "1SA", "2sam": "2SA", "1kgs": "1KI", "1ki": "1KI", "2kgs": "2KI", "2ki": "2KI",
    "1chr": "1CH", "1ch": "1CH", "2chr": "2CH", "2ch": "2CH", "ezra": "EZR", "ezr": "EZR",
    "neh": "NEH", "esth": "EST", "est": "EST", "job": "JOB", "ps": "PSA", "psa": "PSA",
    "ps1": "PSA", "prov": "PRO", "pro": "PRO", "eccl": "ECC", "ecc": "ECC", "song": "SNG",
    "sng": "SNG", "isa": "ISA", "jer": "JER", "lam": "LAM", "ezek": "EZK", "ezk": "EZK",
    "dan": "DAN", "hos": "HOS", "joel": "JOL", "jol": "JOL", "amos": "AMO", "amo": "AMO",
    "obad": "OBA", "oba": "OBA", "jonah": "JON", "jon": "JON", "mic": "MIC", "nah": "NAM",
    "nam": "NAM", "hab": "HAB", "zeph": "ZEP", "zep": "ZEP", "hag": "HAG", "zech": "ZEC",
    "zec": "ZEC", "mal": "MAL", "matt": "MAT", "mat": "MAT", "mark": "MRK", "mrk": "MRK",
    "luke": "LUK", "luk": "LUK", "john": "JHN", "jhn": "JHN", "acts": "ACT", "act": "ACT",
    "rom": "ROM", "1cor": "1CO", "1co": "1CO", "2cor": "2CO", "2co": "2CO", "gal": "GAL",
    "eph": "EPH", "phil": "PHP", "php": "PHP", "col": "COL", "1thess": "1TH", "1th": "1TH",
    "2thess": "2TH", "2th": "2TH", "1tim": "1TI", "1ti": "1TI", "2tim": "2TI", "2ti": "2TI",
    "titus": "TIT", "tit": "TIT", "phlm": "PHM", "phm": "PHM", "heb": "HEB", "jas": "JAS",
    "1pet": "1PE", "1pe": "1PE", "2pet": "2PE", "2pe": "2PE", "1john": "1JN", "1jn": "1JN",
    "2john": "2JN", "2jn": "2JN", "3john": "3JN", "3jn": "3JN", "jude": "JUD", "jud": "JUD",
    "rev": "REV",
}


def resolve_book_id(raw) -> str | None:
    """책 이름(전체명·약칭·영문·id)을 정경 id로 바꾼다. 모르면 None."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        n = int(raw)
        if 1 <= n <= 66:
            return BOOK_BY_ORDER[n]["id"]
        if n == 0:
            return BOOK_BY_ORDER[1]["id"]
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.isdigit():
        n = int(s)
        if 1 <= n <= 66:
            return BOOK_BY_ORDER[n]["id"]
        return None
    low = s.lower()
    if low in _OSIS_MAP:
        return _OSIS_MAP[low]
    key = _norm_alias(s)
    if key in _ALIAS:
        return _ALIAS[key]
    # 번역본마다 다른 책 이름(예: '사무엘 상', '창 세 기')을 위해 긴 별칭부터 접두 검사
    for a in _ALIAS_SORTED:
        if len(a) >= 2 and key == a:
            return _ALIAS[a]
    return None


def canon_order(bid: str) -> int:
    b = BOOK_BY_ID.get(bid)
    return b["order"] if b else 999


# ------------------------------------------------------------------ 위치/저장


def _base_dir() -> Path:
    env = os.environ.get("PRESENTER_BIBLES")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


def bundled_dir() -> Path:
    return _base_dir() / "assets" / "bibles"


def user_dir() -> Path:
    from . import store
    d = store.data_dir() / "bibles"
    d.mkdir(parents=True, exist_ok=True)
    return d


_VCACHE: dict[str, dict] = {}
_META_LOCK = threading.RLock()
_PENDING: dict[str, dict] = {}


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json_atomic(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _stats(data: dict) -> dict:
    books = data.get("books") or []
    chapters = 0
    verses = 0
    for b in books:
        for ch in b.get("chapters") or []:
            if ch:
                chapters += 1
            verses += sum(1 for v in ch if str(v).strip())
    return {"books": len(books), "chapters": chapters, "verses": verses}


def _builtin_index() -> list[dict]:
    idx = _read_json(bundled_dir() / "index.json", None)
    out = []
    if isinstance(idx, dict) and isinstance(idx.get("versions"), list):
        for v in idx["versions"]:
            out.append({"id": str(v.get("id", "")).upper(), "name": v.get("name") or v.get("id"),
                        "builtin": True, "books": v.get("books", 0), "chapters": v.get("chapters", 0),
                        "verses": v.get("verses", 0)})
    if not out:
        for p in sorted(bundled_dir().glob("*.json.gz")):
            out.append({"id": p.name.split(".")[0].upper(), "name": p.name.split(".")[0].upper(),
                        "builtin": True, "books": 66, "chapters": 1189, "verses": 0})
    return out


def _user_index() -> dict:
    idx = _read_json(user_dir() / "index.json", {})
    if not isinstance(idx, dict):
        idx = {}
    idx.setdefault("versions", [])
    idx.setdefault("names", {})
    return idx


def _save_user_index(idx: dict) -> None:
    _write_json_atomic(user_dir() / "index.json", idx)


def list_versions() -> list[dict]:
    """내장 + 사용자 추가 역본의 요약 목록."""
    metas = []
    seen = set()
    uidx = _user_index()
    names = uidx.get("names") or {}
    for v in _builtin_index():
        vid = v["id"].upper()
        if vid in names:
            v["name"] = names[vid]
        v["builtin"] = True
        metas.append(v)
        seen.add(vid)
    for v in uidx.get("versions", []):
        vid = str(v.get("id", "")).upper()
        if not vid or vid in seen:
            continue
        if vid in names:
            v["name"] = names[vid]
        v["builtin"] = False
        metas.append({"id": vid, "name": v.get("name") or vid, "builtin": False,
                      "books": v.get("books", 0), "chapters": v.get("chapters", 0),
                      "verses": v.get("verses", 0), "imported": v.get("imported") or "",
                      "created": v.get("created", 0)})
        seen.add(vid)
    return metas


def _find_meta(vid_or_name: str | None) -> dict | None:
    if not vid_or_name:
        return None
    key = str(vid_or_name).strip()
    metas = list_versions()
    for m in metas:
        if m["id"] == key.upper():
            return m
    for m in metas:
        if m["name"] == key:
            return m
    low = key.lower()
    for m in metas:
        if m["name"].lower() == low or m["id"].lower() == low:
            return m
    return None


def load_version(vid_or_name: str) -> dict:
    """역본 데이터를 읽어 돌려준다. {id,name,builtin,books:[{id,name,abbr,chapters}]}"""
    meta = _find_meta(vid_or_name)
    if not meta:
        raise KeyError(f"성경 역본을 찾을 수 없습니다: {vid_or_name}")
    vid = meta["id"].upper()
    with _META_LOCK:
        hit = _VCACHE.get(vid)
    if hit is not None:
        hit["name"] = meta["name"]
        hit["builtin"] = meta["builtin"]
        return hit
    if meta["builtin"]:
        path = bundled_dir() / f"{vid.lower()}.json.gz"
    else:
        path = user_dir() / f"{vid}.json.gz"
    if not path.exists():
        # 내장 역본이 사라졌으면 내장 파일을 다시 찾는다(복구)
        alt = bundled_dir() / f"{vid.lower()}.json.gz"
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(f"역본 파일이 없습니다: {path.name}")
    raw = gzip.decompress(path.read_bytes())
    data = json.loads(raw.decode("utf-8"))
    data["id"] = vid
    data["name"] = meta["name"]
    data["builtin"] = bool(meta["builtin"])
    for b in data.get("books", []):
        cb = BOOK_BY_ID.get(b.get("id"))
        if cb and not b.get("abbr"):
            b["abbr"] = cb["abbr"]
        if cb and not b.get("name"):
            b["name"] = cb["name"]
    with _META_LOCK:
        _VCACHE[vid] = data
    return data


def clear_cache() -> None:
    with _META_LOCK:
        _VCACHE.clear()


# ------------------------------------------------------------------ 구절 형식


def _fmt_one_ref(name: str, ch: int, v1: int, v2: int | None = None,
                 ch2: int | None = None) -> str:
    s = f"{name} {ch}:{v1}"
    if ch2 and ch2 != ch:
        s += f"-{ch2}:{v2 if v2 else 1}"
    elif v2 and v2 != v1:
        s += f"-{v2}"
    return s


def format_ref(book_entry: dict, ch: int, v1: int, v2: int | None = None,
               ch2: int | None = None, style: str = "full") -> str:
    name = book_entry.get("name") or book_entry.get("id", "")
    if style == "short":
        name = book_entry.get("abbr") or name
    return _fmt_one_ref(name, ch, v1, v2, ch2)


_REF_REST_1 = re.compile(r"^(\d+)(?::|장)(\d+)?(?:절)?(?:[-~–—](?:(\d+)[:장])?(\d+))?(?:절)?$")


def parse_reference(text: str) -> dict | None:
    """'창 1:1', '요3:16', '시 23:1-6', '마태복음 5:3~12', '창세기 1장 1절' 을 해석한다.

    반환: {book, chapter, verse, verse_end, chapter_end} — 못 읽으면 None.
    """
    s = re.sub(r"[\s\u00a0]+", "", str(text or "").strip())
    if not s:
        return None
    s = s.replace("．", ".").replace("：", ":")
    bid = None
    rest = ""
    for a in _ALIAS_SORTED:
        if s.lower().startswith(a):
            nxt = s[len(a):len(a) + 1]
            # 책 이름 뒤에는 숫자(장/절)가 와야 한다
            if nxt and (nxt.isdigit()):
                bid = _ALIAS[a]
                rest = s[len(a):]
                break
            # 장 없이 책 이름만
            if len(s) == len(a):
                bid = _ALIAS[a]
                rest = ""
                break
    if not bid:
        return None
    rest = rest.lstrip(".")
    if not rest:
        return {"book": bid, "chapter": 1, "verse": 1, "verse_end": None, "chapter_end": None,
                "whole_chapter": True}
    parts = re.match(r"^(\d+)장(?:(\d+)절?)?(?:[-~–—](?:(\d+)장)?(\d+)절?)?$", rest)
    if parts:
        ch = int(parts.group(1))
        v1 = int(parts.group(2)) if parts.group(2) else 1
        if parts.group(4):
            ch2 = int(parts.group(3)) if parts.group(3) else ch
            v2 = int(parts.group(4))
        else:
            ch2, v2 = ch, v1
        return {"book": bid, "chapter": ch, "verse": v1, "verse_end": v2 if v2 != v1 else None,
                "chapter_end": ch2 if ch2 != ch else None}
    m = re.match(r"^(\d+)(?::(\d+))?(?:[-~–—](?:(\d+):)?(\d+))?$", rest)
    if not m:
        return None
    ch = int(m.group(1))
    if m.group(2) is None:
        # '요 3' → 3장 전체
        return {"book": bid, "chapter": ch, "verse": 1, "verse_end": None, "chapter_end": None,
                "whole_chapter": True}
    v1 = int(m.group(2))
    ch2, v2 = ch, v1
    if m.group(4):
        v2 = int(m.group(4))
        if m.group(3):
            ch2 = int(m.group(3))
    return {"book": bid, "chapter": ch, "verse": v1,
            "verse_end": v2 if v2 != v1 else None,
            "chapter_end": ch2 if ch2 != ch else None}


# ------------------------------------------------------------------ 기본 설정·템플릿

DEFAULT_SETTINGS = {
    "version": "NKRV",
    "compare_version": "NKT",
    "compare_mode": "none",      # none | vertical(상/하) | horizontal(좌/우)
    "per_slide": "1",            # 1 | 2 | 3 | auto
    "show_version": False,
    "ref_style": "full",         # full | short
    "template_id": "dark-church",
}

DEFAULT_STYLE = {
    "font": "Malgun Gothic",
    "font_file": "",
    "body_size": 54,
    "title_size": 34,
    "color": "#FFFFFF",
    "title_color": "#FFD166",
    "bold": False,
    "title_bold": True,
    "line_height": 1.35,
    "letter_spacing": 0,
    "outline": True,
    "outline_color": "#000000",
    "outline_width": 2.5,
    "shadow": True,
    "align": "center",
    "valign": "middle",
    "x": 6.0,
    "y": 50.0,
    "width": 88.0,
    "pad_top": 8,
    "pad_right": 8,
    "pad_bottom": 8,
    "pad_left": 8,
    "bg": "#0B1020",
    "bg_type": "gradient",       # solid | gradient | image
    "bg_gradient": "radial-gradient(1100px 650px at 50% 0%, #182a4f 0%, #0b1224 58%, #05080f 100%)",
    "bg_image": "",
    "bg_dim": 0.5,
    "bg_box": False,
    "bg_box_color": "#000000",
    "bg_box_opacity": 0.45,
    "bg_box_blur": 14,
    "bg_box_radius": 28,
    "compare_scale": 0.86,
    "compare_color": "#CFE0FF",
    "compare_label": True,
}

_BUILTIN_TEMPLATES = [
    {"id": "dark-church", "name": "어두운 교회 + 흰 글씨", "desc": "기본 · 어두운 남색 배경에 흰 본문, 금색 제목",
     "style": {"bg_type": "gradient", "bg": "#0B1020",
               "bg_gradient": "radial-gradient(1100px 650px at 50% 0%, #182a4f 0%, #0b1224 58%, #05080f 100%)",
               "color": "#FFFFFF", "title_color": "#FFD166", "outline": True, "outline_width": 2.5,
               "shadow": True, "body_size": 54, "title_size": 34, "x": 6, "y": 50, "width": 88,
               "align": "center", "valign": "middle", "bg_box": False}},
    {"id": "navy-gold", "name": "네이비 + 골드", "desc": "짙은 네이비 배경에 골드 제목·아이보리 본문",
     "style": {"bg_type": "gradient", "bg": "#081226",
               "bg_gradient": "linear-gradient(160deg, #0d1d3f 0%, #081226 55%, #030712 100%)",
               "color": "#FFF7E0", "title_color": "#F5D06F", "outline": False, "shadow": True,
               "body_size": 52, "title_size": 32, "x": 7, "y": 50, "width": 86,
               "align": "center", "valign": "middle", "bg_box": False}},
    {"id": "minimal-black", "name": "미니멀 블랙", "desc": "순수 검정 배경, 굵은 흰 글씨, 테두리 없음",
     "style": {"bg_type": "solid", "bg": "#000000", "color": "#FFFFFF", "title_color": "#FFFFFF",
               "outline": False, "shadow": False, "bold": True, "body_size": 56, "title_size": 30,
               "x": 6, "y": 50, "width": 88, "align": "center", "valign": "middle", "bg_box": False}},
    {"id": "cream-day", "name": "크림 낮 예배", "desc": "밝은 크림 배경에 짙은 갈색 글씨 (낮 예배용)",
     "style": {"bg_type": "solid", "bg": "#F4EFE3", "color": "#2A2418", "title_color": "#8A5A00",
               "outline": False, "shadow": False, "bold": False, "body_size": 52, "title_size": 32,
               "x": 6, "y": 48, "width": 88, "align": "center", "valign": "middle", "bg_box": False}},
    {"id": "glass-card", "name": "반투명 카드", "desc": "배경 위에 반투명·블러 카드 박스에 글씨",
     "style": {"bg_type": "gradient", "bg": "#0B1020",
               "bg_gradient": "radial-gradient(1000px 700px at 20% 10%, #1d3a66 0%, #0c1730 55%, #05080f 100%)",
               "color": "#FFFFFF", "title_color": "#FFD166", "outline": False, "shadow": False,
               "body_size": 50, "title_size": 30, "x": 10, "y": 27, "width": 80,
               "pad_top": 30, "pad_right": 38, "pad_bottom": 30, "pad_left": 38,
               "bg_box": True, "bg_box_color": "#000000", "bg_box_opacity": 0.42,
               "bg_box_blur": 16, "bg_box_radius": 30, "align": "center", "valign": "middle"}},
    {"id": "photo-soft", "name": "배경 사진 소프트", "desc": "사진 배경을 어둡게 덮고 아래쪽에 글씨 (사진은 직접 선택)",
     "style": {"bg_type": "image", "bg": "#080d18", "bg_image": "", "bg_dim": 0.55,
               "color": "#FFFFFF", "title_color": "#FFE08A", "outline": True, "outline_width": 2,
               "shadow": True, "body_size": 50, "title_size": 30, "x": 6, "y": 58, "width": 88,
               "align": "center", "valign": "bottom", "bg_box": False}},
]


def builtin_templates() -> list[dict]:
    out = []
    for t in _BUILTIN_TEMPLATES:
        out.append({"id": t["id"], "name": t["name"], "desc": t["desc"], "builtin": True,
                    "style": dict(t["style"])})
    return out


def style_from_template(tid: str) -> dict:
    base = dict(DEFAULT_STYLE)
    for t in _BUILTIN_TEMPLATES:
        if t["id"] == tid:
            base.update(t["style"])
            return base
    return base


def default_config() -> dict:
    return {
        "settings": dict(DEFAULT_SETTINGS),
        "style": style_from_template("dark-church"),
        "templates": [],
        "favorites": [],
        "recent": [],
    }


def merge_config(cfg) -> dict:
    """불러온 라이브러리의 bible 설정을 기본값과 안전하게 합친다."""
    base = default_config()
    if not isinstance(cfg, dict):
        return base
    settings = dict(base["settings"])
    settings.update({k: v for k, v in (cfg.get("settings") or {}).items() if k in base["settings"]})
    style = dict(base["style"])
    style.update({k: v for k, v in (cfg.get("style") or {}).items() if k in base["style"]})
    out = {
        "settings": settings,
        "style": style,
        "templates": [t for t in (cfg.get("templates") or []) if isinstance(t, dict) and t.get("id")],
        "favorites": [f for f in (cfg.get("favorites") or []) if isinstance(f, dict)],
        "recent": [r for r in (cfg.get("recent") or []) if isinstance(r, dict)],
    }
    return out


def all_templates(cfg: dict) -> list[dict]:
    out = builtin_templates()
    ids = {t["id"] for t in out}
    for t in cfg.get("templates", []):
        if t.get("id") in ids and not t.get("builtin"):
            # 같은 id 를 사용자 템플릿이 덮어쓰지 못하게 새 id 로 저장했지만 방어
            continue
        out.append({"id": t["id"], "name": t.get("name") or "내 템플릿",
                    "desc": t.get("desc", ""), "builtin": False,
                    "style": dict(DEFAULT_STYLE, **(t.get("style") or {}))})
        ids.add(t["id"])
    return out


def resolve_style(cfg: dict, style_override: dict | None = None) -> dict:
    st = dict(DEFAULT_STYLE)
    st.update(cfg.get("style") or {})
    if isinstance(style_override, dict):
        st.update({k: v for k, v in style_override.items() if k in DEFAULT_STYLE})
    st["font_file"] = st.get("font_file") or ""
    st["bg_image"] = st.get("bg_image") or ""
    return st


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """긴 한 절을 문장·어절 경계에서 max_chars 안팎으로 나눈다."""
    text = (text or "").strip()
    if len(text) <= max_chars:
        return [text] if text else [""]
    # 문장 끝(마침표·물음표·느낌표 뒤 공백) 기준
    sents = re.split(r"(?<=[.!?。！？])\s+", text)
    parts: list[str] = []
    cur = ""
    for s in sents:
        s = s.strip()
        if not s:
            continue
        if len(s) > max_chars:
            if cur:
                parts.append(cur)
                cur = ""
            # 어절 단위로 자른다
            words = s.split(" ")
            buf = ""
            for w in words:
                cand = (buf + " " + w).strip()
                if buf and len(cand) > max_chars:
                    parts.append(buf)
                    buf = w
                else:
                    buf = cand
            if buf:
                parts.append(buf)
            continue
        cand = (cur + " " + s).strip()
        if cur and len(cand) > max_chars:
            parts.append(cur)
            cur = s
        else:
            cur = cand
    if cur:
        parts.append(cur)
    return parts or [text]


# ------------------------------------------------------------------ 구역/슬라이드


def _find_book(data: dict, ref: dict | str) -> dict | None:
    books = data.get("books") or []
    ident = ref if isinstance(ref, str) else (ref.get("book") if isinstance(ref, dict) else None)
    if not ident:
        return None
    up = str(ident).upper()
    for b in books:
        if str(b.get("id", "")).upper() == up:
            return b
    cb = BOOK_BY_ID.get(up) or BOOK_BY_ID.get(resolve_book_id(ident) or "")
    cand_names = {ident, str(ident)}
    if cb:
        cand_names.update({cb["name"], cb["abbr"], cb["id"]})
    for b in books:
        if b.get("name") in cand_names or b.get("abbr") in cand_names:
            return b
    # 한글 이름 정규화 비교
    norm = _norm_alias(ident)
    for b in books:
        if _norm_alias(b.get("name", "")) == norm or _norm_alias(b.get("id", "")) == norm:
            return b
    return None


def _get_verse_text(data: dict, book_entry: dict | None, ch: int, v: int) -> str:
    if not book_entry:
        return ""
    chs = book_entry.get("chapters") or []
    if ch < 1 or ch > len(chs):
        return ""
    arr = chs[ch - 1]
    if v < 1 or v > len(arr):
        return ""
    return str(arr[v - 1] or "").strip()


def _collect_items(data: dict, book_entry: dict, ch: int, v1: int, v2: int,
                   ch_end: int) -> list[dict]:
    items = []
    for c in range(ch, ch_end + 1):
        chs = book_entry.get("chapters") or []
        if c < 1 or c > len(chs):
            continue
        arr = chs[c - 1]
        lo = v1 if c == ch else 1
        hi = v2 if c == ch_end else len(arr)
        hi = min(hi, len(arr))
        for v in range(max(1, lo), hi + 1):
            text = str(arr[v - 1] or "").strip()
            if not text:
                continue
            if items and items[-1]["ch"] == c and items[-1]["v_end"] == v - 1 and items[-1]["text"] == text:
                # 합절(예: '18-19' 한 덩어리) — 같은 본문을 두 절 번호에 나눠 둔 것을 하나로 합친다
                items[-1]["v_end"] = v
                continue
            items.append({"ch": c, "v": v, "v_end": v, "text": text})
    return items


def _chunk_items(items: list[dict], per_slide) -> list[list[dict]]:
    if not items:
        return []
    ps = str(per_slide if per_slide is not None else "1").strip().lower()
    if ps in ("auto", "자동", "0"):
        max_chars = 110
        pieces = []
        for it in items:
            parts = _split_long_text(it["text"], max_chars)
            for i, p in enumerate(parts):
                pieces.append({"ch": it["ch"], "v": it["v"], "v_end": it["v_end"],
                               "part": i, "parts": len(parts), "text": p})
        chunks: list[list[dict]] = []
        cur: list[dict] = []
        cur_len = 0
        for p in pieces:
            extra = len(p["text"]) + (1 if cur else 0)
            if cur and (cur_len + extra > max_chars or len(cur) >= 3):
                chunks.append(cur)
                cur = []
                cur_len = 0
            cur.append(p)
            cur_len += extra
        if cur:
            chunks.append(cur)
        return chunks or [[dict(items[0], part=0, parts=1)]]
    try:
        k = max(1, min(6, int(ps)))
    except Exception:
        k = 1
    return [items[i:i + k] for i in range(0, len(items), k)]


def _compare_lines(cdata: dict | None, cbook: dict | None, chunk: list[dict]) -> list[str]:
    if not cdata or not cbook:
        return []
    out = []
    seen = set()
    for it in chunk:
        for v in range(it["v"], it.get("v_end", it["v"]) + 1):
            key = (it["ch"], v)
            if key in seen:
                continue
            seen.add(key)
            t = _get_verse_text(cdata, cbook, it["ch"], v)
            if t and out and out[-1] == t:
                continue
            out.append(t or "—")
            if len(out) > 12:
                break
    return out or ["—"]


def build_payload(cfg: dict, *, version=None, ref=None, book=None, chapter=None,
                  verse=None, verse_end=None, chapter_end=None, compare_version=None,
                  compare_mode=None, per_slide=None, show_version=None, ref_style=None,
                  style=None, index: int | None = None, save_settings: bool = True) -> dict:
    """현재 설정(또는 인자로 준 값)으로 송출 페이로드를 만든다.

    cfg 는 library['bible'] (settings/style/templates/favorites/recent).
    """
    settings = cfg["settings"]
    changed = False

    def pick(key, val):
        nonlocal changed
        if val is not None and str(val) != "":
            if settings.get(key) != val:
                settings[key] = val
                changed = True
            return val
        return settings.get(key)

    vid = pick("version", version)
    cmode = pick("compare_mode", _norm_compare_mode(compare_mode) if compare_mode is not None else None)
    if compare_mode is None:
        cmode = _norm_compare_mode(settings.get("compare_mode")) or "none"
    else:
        cmode = _norm_compare_mode(compare_mode)
        if settings.get("compare_mode") != cmode:
            settings["compare_mode"] = cmode
            changed = True
    cver = compare_version if compare_version is not None else settings.get("compare_version")
    if compare_version is not None and compare_version != settings.get("compare_version"):
        settings["compare_version"] = compare_version
        changed = True
    ps = str(per_slide) if per_slide is not None else str(settings.get("per_slide", "1"))
    if str(settings.get("per_slide", "1")) != str(ps):
        settings["per_slide"] = str(ps)
        changed = True
    sv = bool(show_version) if show_version is not None else bool(settings.get("show_version"))
    if show_version is not None and bool(settings.get("show_version")) != bool(show_version):
        settings["show_version"] = bool(show_version)
        changed = True
    rs = ref_style if ref_style in ("full", "short") else settings.get("ref_style", "full")
    if ref_style in ("full", "short") and settings.get("ref_style") != ref_style:
        settings["ref_style"] = ref_style
        changed = True
    if isinstance(style, dict):
        before = dict(cfg.get("style") or {})
        merged = dict(before)
        merged.update({k: v for k, v in style.items() if k in DEFAULT_STYLE})
        if merged != before:
            cfg["style"] = merged
            changed = True
    if changed and save_settings:
        _save_config(cfg)

    vmeta = _find_meta(vid) or _find_meta("NKRV")
    if not vmeta:
        raise ValueError("기본 성경 역본(개역개정)을 찾을 수 없습니다.")
    vid = vmeta["id"].upper()
    vdata = load_version(vid)

    # 구절/장/절 결정
    if ref:
        parsed = parse_reference(ref) if isinstance(ref, str) else ref
        if not parsed:
            raise ValueError(f"구절을 읽을 수 없습니다: {ref}")
        book_key = parsed["book"]
        ch = int(parsed["chapter"])
        v1 = int(parsed.get("verse") or 1)
        v2 = parsed.get("verse_end")
        ch2 = parsed.get("chapter_end")
    else:
        book_key = book
        ch = int(chapter or 1)
        v1 = int(verse or 1)
        v2 = verse_end
        ch2 = chapter_end
    vbook = _find_book(vdata, book_key)
    if not vbook:
        raise ValueError(f"[{vmeta['name']}]에 '{book_key}' 책이 없습니다.")
    chs = vbook.get("chapters") or []
    if ch < 1 or ch > len(chs):
        raise ValueError(f"{vbook.get('name', '')} {ch}장이 없습니다. (1~{len(chs)}장)")
    ch_end = int(ch2) if ch2 else ch
    ch_end = max(ch, min(ch_end, len(chs)))
    whole_chapter = bool(ref) and isinstance(ref, str) and bool((parse_reference(ref) or {}).get("whole_chapter"))
    if ch_end == ch:
        maxv = len(chs[ch - 1])
        if whole_chapter:
            v2 = maxv or v1
        else:
            v2 = int(v2) if v2 else v1
        v2 = max(v1, min(v2, maxv if maxv else v1))
    else:
        v2 = int(v2) if v2 else len(chs[ch_end - 1])
        v2 = max(1, min(v2, len(chs[ch_end - 1])))

    items = _collect_items(vdata, vbook, ch, v1, v2, ch_end)
    if not items:
        raise ValueError("선택한 구절에 본문이 없습니다.")

    # 비교 역본
    cdata = cbook = None
    cname = ""
    cmode = _norm_compare_mode(cmode) or "none"
    if cmode != "none":
        cmeta = _find_meta(cver) if cver else None
        if cmeta is not None:
            try:
                cdata = load_version(cmeta["id"])
                cbook = _find_book(cdata, vbook.get("id")) or _find_book(cdata, vbook.get("name"))
                cname = cmeta["name"]
                cver = cmeta["id"]
            except Exception:
                cdata = cbook = None
                cmode = "none"
        else:
            cmode = "none"

    chunks = _chunk_items(items, ps)
    slides = []
    for i, chunk in enumerate(chunks):
        first = chunk[0]
        last = chunk[-1]
        start_ch, start_v = first["ch"], first["v"]
        end_ch = last["ch"]
        end_v = last.get("v_end", last["v"])
        if first.get("parts", 1) > 1:
            end_v = first.get("v_end", first["v"])
        ref_full = format_ref(vbook, start_ch, start_v, end_v, end_ch, "full")
        ref_short = format_ref(vbook, start_ch, start_v, end_v, end_ch, "short")
        title = ref_full if rs != "short" else ref_short
        p_lines = [c["text"] for c in chunk]
        c_lines = _compare_lines(cdata, cbook, chunk) if cmode != "none" else []
        if cmode != "none":
            if resolve_style(cfg).get("compare_label", True):
                p_label = f"[{vmeta['name']}]"
                c_label = f"[{cname}]"
            else:
                p_label = c_label = ""
        else:
            p_label = f"[{vmeta['name']}]" if sv else ""
            c_label = ""
        slides.append({
            "index": i, "ref_full": ref_full, "ref_short": ref_short, "title": title,
            "primary_lines": p_lines, "compare_lines": c_lines,
            "primary_label": p_label, "compare_label": c_label,
            "verses": [{"ch": c["ch"], "v": c["v"], "v_end": c.get("v_end", c["v"])}
                       for c in chunk],
            "parts": [{"part": c.get("part", 0), "parts": c.get("parts", 1)} for c in chunk],
        })

    idx = 0 if index is None else max(0, min(int(index), len(slides) - 1))
    style_resolved = resolve_style(cfg)
    if style_resolved.get("font_file"):
        style_resolved["font_url"] = f"/media/fonts/{style_resolved['font_file']}"
    else:
        style_resolved["font_url"] = ""
    payload = {
        "version": vid, "version_name": vmeta["name"], "version_builtin": bool(vmeta.get("builtin")),
        "compare_version": cver or "", "compare_name": cname or "", "compare_mode": cmode,
        "book": vbook.get("id", ""), "book_name": vbook.get("name", ""),
        "book_abbr": vbook.get("abbr", ""),
        "chapter": ch, "verse": v1, "verse_end": v2, "chapter_end": ch_end,
        "per_slide": str(ps), "show_version": sv, "ref_style": rs,
        "index": idx, "slide_count": len(slides), "slides": slides,
        "style": style_resolved,
        "recent": cfg.get("recent", []), "favorites": cfg.get("favorites", []),
        "updated": time.time(),
    }
    return _with_current(payload)


def _norm_compare_mode(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("", "none", "off", "false", "0", "단일"):
        return "none"
    if s in ("vertical", "v", "top-bottom", "topbottom", "상하", "위아래", "上下"):
        return "vertical"
    if s in ("horizontal", "h", "left-right", "leftright", "좌우", "나란히", "左右"):
        return "horizontal"
    return "none"


def _with_current(payload: dict) -> dict:
    slides = payload.get("slides") or []
    if not slides:
        return payload
    idx = max(0, min(int(payload.get("index") or 0), len(slides) - 1))
    payload["index"] = idx
    cur = slides[idx]
    payload.update({
        "title": cur["title"], "ref_full": cur["ref_full"], "ref_short": cur["ref_short"],
        "lines": cur["primary_lines"], "primary_lines": cur["primary_lines"],
        "compare_lines": cur["compare_lines"],
        "primary_label": cur["primary_label"], "compare_label": cur["compare_label"],
        "verses": cur["verses"], "slide": cur,
    })
    return payload


def move_slide(payload: dict, delta: int) -> dict:
    n = len(payload.get("slides") or [])
    if not n:
        return payload
    payload["index"] = max(0, min(n - 1, int(payload.get("index") or 0) + delta))
    return _with_current(payload)


def rebuild_payload(cfg: dict, old: dict, *, style=None, index: int | None = None) -> dict:
    """현재 보이는 구절 범위를 유지한 채 스타일·설정만 다시 적용한다.

    역본·비교 모드·분할 방식·표시 옵션은 cfg['settings'] 의 최신 값을 따른다.
    """
    if not old or not old.get("book"):
        return build_payload(cfg, ref="창세기 1:1", style=style, index=index)
    return build_payload(
        cfg,
        book=old.get("book"), chapter=old.get("chapter"), verse=old.get("verse"),
        verse_end=old.get("verse_end"), chapter_end=old.get("chapter_end"),
        style=style,
        index=(old.get("index") if index is None else index),
    )


def empty_state() -> dict:
    return {
        "version": "", "version_name": "", "compare_version": "", "compare_name": "",
        "compare_mode": "none", "book": "", "book_name": "", "chapter": 0, "verse": 0,
        "title": "", "ref_full": "", "ref_short": "", "lines": [], "compare_lines": [],
        "primary_label": "", "compare_label": "", "index": 0, "slide_count": 0,
        "slides": [], "style": resolve_style(default_config()), "show_version": False,
        "ref_style": "full", "updated": 0,
    }


def _save_config(cfg: dict) -> None:
    """library.json 안의 bible 설정을 저장한다."""
    try:
        from . import store
        lib = store.load_library()
        lib["bible"] = cfg
        store.save_library(lib)
    except Exception:
        pass


# ------------------------------------------------------------------ 검색·목록


def search(query: str, version: str | None = None, limit: int = 60) -> list[dict]:
    q = str(query or "").strip()
    if not q:
        return []
    ql = q.lower()
    metas = []
    if version and str(version).lower() not in ("all", "전체", "*"):
        m = _find_meta(version)
        if m:
            metas.append(m)
    else:
        metas = list_versions()
    out: list[dict] = []
    for m in metas:
        try:
            data = load_version(m["id"])
        except Exception:
            continue
        for b in data.get("books", []):
            for ci, ch in enumerate(b.get("chapters") or [], 1):
                for vi, text in enumerate(ch, 1):
                    if not text:
                        continue
                    t = str(text)
                    if ql in t.lower():
                        out.append({
                            "version": m["id"], "version_name": m["name"],
                            "book": b.get("id", ""), "book_name": b.get("name", ""),
                            "book_abbr": b.get("abbr", ""), "chapter": ci, "verse": vi,
                            "text": t,
                            "ref": f"{b.get('name', '')} {ci}:{vi}",
                        })
                        if len(out) >= limit:
                            return out
    return out


def list_books(version: str) -> dict:
    data = load_version(version)
    key = version
    books = []
    for b in data.get("books", []):
        chs = b.get("chapters") or []
        books.append({
            "id": b.get("id", ""), "name": b.get("name", ""), "abbr": b.get("abbr", ""),
            "chapters": len(chs), "verses": sum(len(c) for c in chs),
            "chapter_verses": [len(c) for c in chs],
        })
    return {"version": data.get("id"), "name": data.get("name"), "books": books}


def list_chapters(version: str, book: str) -> dict:
    data = load_version(version)
    b = _find_book(data, book)
    if not b:
        raise ValueError("책을 찾을 수 없습니다.")
    chs = b.get("chapters") or []
    return {"version": data.get("id"), "book": b.get("id"), "name": b.get("name"),
            "chapters": [{"chapter": i + 1, "verses": len(c)} for i, c in enumerate(chs)]}


def list_verses(version: str, book: str, chapter: int) -> dict:
    data = load_version(version)
    b = _find_book(data, book)
    if not b:
        raise ValueError("책을 찾을 수 없습니다.")
    chs = b.get("chapters") or []
    chapter = int(chapter)
    if chapter < 1 or chapter > len(chs):
        raise ValueError("장을 찾을 수 없습니다.")
    return {"version": data.get("id"), "book": b.get("id"), "name": b.get("name"),
            "chapter": chapter,
            "verses": [{"verse": i + 1, "text": t} for i, t in enumerate(chs[chapter - 1])]}


# ------------------------------------------------------------------ 템플릿/즐겨찾기 조작


def save_template(cfg: dict, name: str, style: dict | None = None, tid: str | None = None) -> dict:
    name = (name or "").strip() or "내 성경 템플릿"
    st = dict(DEFAULT_STYLE)
    st.update(cfg.get("style") or {})
    if isinstance(style, dict):
        st.update({k: v for k, v in style.items() if k in DEFAULT_STYLE})
    tpl = {"id": tid if tid and str(tid).startswith("tpl_") else "tpl_" + uuid.uuid4().hex[:8],
           "name": name, "desc": "내가 저장한 템플릿", "style": st, "created": time.time()}
    items = [t for t in cfg.get("templates", []) if t.get("id") != tpl["id"]]
    items.insert(0, tpl)
    cfg["templates"] = items[:40]
    _save_config(cfg)
    return tpl


def apply_template(cfg: dict, tid: str) -> dict:
    for t in all_templates(cfg):
        if t["id"] == tid:
            st = dict(DEFAULT_STYLE)
            st.update(t.get("style") or {})
            cfg["style"] = st
            cfg["settings"]["template_id"] = tid
            _save_config(cfg)
            return t
    raise ValueError("템플릿을 찾을 수 없습니다.")


def delete_template(cfg: dict, tid: str) -> bool:
    if tid in {t["id"] for t in builtin_templates()}:
        raise ValueError("기본 템플릿은 삭제할 수 없습니다.")
    before = len(cfg.get("templates", []))
    cfg["templates"] = [t for t in cfg.get("templates", []) if t.get("id") != tid]
    if cfg.get("settings", {}).get("template_id") == tid:
        cfg["settings"]["template_id"] = "dark-church"
    _save_config(cfg)
    return len(cfg["templates"]) != before


def add_favorite(cfg: dict, payload: dict) -> dict:
    ref = payload.get("ref_full") or payload.get("title") or ""
    fav = {
        "id": "fav_" + uuid.uuid4().hex[:8],
        "version": payload.get("version", ""), "version_name": payload.get("version_name", ""),
        "book": payload.get("book", ""), "book_name": payload.get("book_name", ""),
        "chapter": payload.get("chapter", 1), "verse": payload.get("verse", 1),
        "verse_end": payload.get("verse_end"),
        "chapter_end": payload.get("chapter_end"),
        "ref": ref, "created": time.time(),
    }
    favs = [f for f in cfg.get("favorites", []) if not (
        f.get("version") == fav["version"] and f.get("ref") == fav["ref"])]
    favs.insert(0, fav)
    cfg["favorites"] = favs[:60]
    _save_config(cfg)
    return fav


def remove_favorite(cfg: dict, fid: str) -> bool:
    before = len(cfg.get("favorites", []))
    cfg["favorites"] = [f for f in cfg.get("favorites", []) if f.get("id") != fid]
    _save_config(cfg)
    return len(cfg["favorites"]) != before


def add_recent(cfg: dict, payload: dict) -> None:
    ref = payload.get("ref_full") or payload.get("title") or ""
    rec = {
        "version": payload.get("version", ""), "version_name": payload.get("version_name", ""),
        "book": payload.get("book", ""), "book_name": payload.get("book_name", ""),
        "chapter": payload.get("chapter", 1), "verse": payload.get("verse", 1),
        "verse_end": payload.get("verse_end"), "chapter_end": payload.get("chapter_end"),
        "ref": ref, "at": time.time(),
    }
    recs = [r for r in cfg.get("recent", []) if not (
        r.get("version") == rec["version"] and r.get("ref") == rec["ref"])]
    recs.insert(0, rec)
    cfg["recent"] = recs[:20]
    _save_config(cfg)


# ------------------------------------------------------------------ 가져오기 파서


def decode_bytes(raw: bytes) -> str:
    """UTF-8(BOM), UTF-16, CP949/EUC-KR 을 차례로 시도해 글자로 바꾼다."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except Exception:
            pass
    # UTF-16 BOM 없이 NUL 이 많은 경우
    sample = raw[:4000]
    if sample.count(b"\x00") > len(sample) // 4:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                t = raw.decode(enc)
                if t.count("\ufffd") < 10:
                    return t
            except Exception:
                pass
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _verses_to_data(rows: list[tuple], name_hint: str = "") -> dict:
    """(책, 장, 절, 본문) 목록을 정규화된 역본 데이터로 묶는다."""
    grouped: dict[str, dict[int, dict[int, str]]] = {}
    labels: dict[str, str] = {}
    order: list[str] = []
    synth = 0
    for book_raw, ch, v, text in rows:
        try:
            ch = int(ch)
            v = int(v)
        except Exception:
            continue
        if ch < 1 or v < 1:
            continue
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            continue
        bid = resolve_book_id(book_raw)
        if bid is None:
            # 번역본 고유 이름 — 같은 이름이면 같은 책
            keyn = re.sub(r"\s+", "", str(book_raw or "")).strip()
            if not keyn:
                continue
            found = None
            for k, lab in labels.items():
                if k.startswith("X_") and lab == keyn:
                    found = k
                    break
            if found:
                bid = found
            else:
                synth += 1
                bid = f"X_{synth:03d}"
                labels[bid] = keyn
        if bid not in grouped:
            grouped[bid] = {}
            order.append(bid)
            cb = BOOK_BY_ID.get(bid)
            labels[bid] = cb["name"] if cb else labels.get(bid, str(book_raw))
        chapters = grouped[bid]
        verses = chapters.setdefault(ch, {})
        if v in verses and text not in verses[v]:
            verses[v] = (verses[v] + " " + text).strip()
        else:
            verses[v] = text
    if not grouped:
        raise ValueError("성경 본문을 하나도 찾지 못했습니다. 파일 형식을 확인해 주세요.")
    # 정경 순서 → (모르는 책은 뒤에 나온 순서대로)
    known = sorted([b for b in order if b in BOOK_BY_ID], key=canon_order)
    unknown = [b for b in order if b not in BOOK_BY_ID]
    books = []
    for bid in known + unknown:
        cb = BOOK_BY_ID.get(bid)
        chapters_map = grouped[bid]
        maxc = max(chapters_map)
        chapters = []
        for c in range(1, maxc + 1):
            vmap = chapters_map.get(c) or {}
            maxv = max(vmap) if vmap else 0
            chapters.append([vmap.get(i, "") for i in range(1, maxv + 1)])
        books.append({"id": bid if cb else bid, "name": labels.get(bid) or (cb["name"] if cb else bid),
                      "abbr": cb["abbr"] if cb else "", "chapters": chapters})
    return {"id": "", "name": name_hint, "builtin": False, "books": books}


def _book_alt_pattern() -> str:
    return "(?:" + "|".join(re.escape(a) for a in sorted(_ALIAS.keys(), key=len, reverse=True)) + ")"


_BOOK_ALT = _book_alt_pattern()
_RE_TXT_BV = re.compile(
    r"^\s*[\[\(]?(?P<book>" + _BOOK_ALT + r")[\]\)]?\s*\.?\s*(?P<ch>\d+)\s*(?::|장)\s*(?P<v>\d+)\s*절?\s*[.:|)\-]?\s*(?P<text>.*)$",
    re.IGNORECASE)
_RE_TXT_BC = re.compile(
    r"^\s*[\[\(]?(?P<book>" + _BOOK_ALT + r")[\]\)]?\s*\.?\s*(?P<ch>\d+)\s*장\s*$", re.IGNORECASE)
_RE_TXT_CH = re.compile(r"^\s*(?:제\s*)?(?P<ch>\d+)\s*장\s*$")
_RE_TXT_CHV = re.compile(r"^\s*(?P<ch>\d+)\s*:\s*(?P<v>\d+)\s*[.:|)\-]?\s*(?P<text>.*)$")
_RE_TXT_V = re.compile(r"^\s*(?P<v>\d+)\s*(?:절\s*[:.]?|[:.)])\s*(?P<text>.*)$")
_RE_TXT_V2 = re.compile(r"^\s*(?P<v>\d+)\s+(?P<text>\S.*)$")


def _parse_txt(text: str) -> dict:
    rows = []
    cur_book = None
    cur_ch = None
    last_key = None
    verses: dict[tuple, str] = {}
    order: list[tuple] = []
    for raw_line in text.replace("\r", "").split("\n"):
        line = raw_line.strip("\ufeff").rstrip()
        s = line.strip()
        if not s:
            continue
        m = _RE_TXT_BV.match(s)
        if m:
            bid = resolve_book_id(m.group("book"))
            key = (bid, int(m.group("ch")), int(m.group("v")))
            txt = m.group("text").strip()
            if key not in verses:
                verses[key] = ""
                order.append(key)
            if txt:
                verses[key] = (verses[key] + " " + txt).strip() if verses[key] else txt
            cur_book, cur_ch, last_key = bid, key[1], key
            continue
        m = _RE_TXT_BC.match(s)
        if m:
            cur_book = resolve_book_id(m.group("book"))
            cur_ch = int(m.group("ch"))
            last_key = None
            continue
        m = _RE_TXT_CH.match(s)
        if m and cur_book:
            cur_ch = int(m.group("ch"))
            last_key = None
            continue
        core = s.strip("[]()#=*•- \t")
        if core and len(core) <= 20 and not any(ch.isdigit() for ch in core):
            bid = resolve_book_id(core)
            if bid:
                cur_book = bid
                cur_ch = None
                last_key = None
                continue
        # 책 이름 없이 '장:절 본문' (예: 1:2 땅이...) — '절 번호:' 보다 먼저 검사한다
        m = _RE_TXT_CHV.match(s)
        if m and cur_book:
            cur_ch = int(m.group("ch"))
            key = (cur_book, cur_ch, int(m.group("v")))
            txt = m.group("text").strip()
            if key not in verses:
                verses[key] = ""
                order.append(key)
            if txt:
                verses[key] = (verses[key] + " " + txt).strip() if verses[key] else txt
            last_key = key
            continue
        m = _RE_TXT_V.match(s)
        if m and cur_book and cur_ch:
            key = (cur_book, cur_ch, int(m.group("v")))
            txt = m.group("text").strip()
            if key not in verses:
                verses[key] = ""
                order.append(key)
            if txt:
                verses[key] = (verses[key] + " " + txt).strip() if verses[key] else txt
            last_key = key
            continue
        # "1 태초에..." 처럼 번호 뒤 공백 (다음 절 번호가 순서대로일 때만)
        m = _RE_TXT_V2.match(s)
        if m and last_key:
            cand = int(m.group("v"))
            if cand == last_key[2] + 1:
                key = (cur_book, cur_ch, cand)
                verses[key] = m.group("text").strip()
                order.append(key)
                last_key = key
                continue
        # 이어지는 본문 줄
        if last_key:
            verses[last_key] = (verses[last_key] + " " + s).strip()
    for k in order:
        if verses[k]:
            rows.append(k + (verses[k],))
    if not rows:
        raise ValueError("TXT에서 구절을 찾지 못했습니다. '창세기 1:1 태초에...' 형식이 필요합니다.")
    return _verses_to_data(rows)


def _norm_col(s: str) -> str:
    return re.sub(r"[\s_\-.]+", "", str(s or "").strip().lower())


_HEAD_KEYS = {
    "book": {"book", "책", "권", "성경", "서", "서명", "책이름", "책명", "bookname", "bookid",
             "약칭", "약어", "bname", "name"},
    "chapter": {"chapter", "chap", "ch", "장", "chapternumber", "cnumber", "장번호"},
    "verse": {"verse", "vers", "v", "절", "versenumber", "vnumber", "절번호", "num"},
    "text": {"text", "scripture", "versetext", "content", "body", "word", "본문", "내용",
             "말씀", "구절", "t"},
    "ref": {"ref", "reference", "구절", "장절", "참조", "citation"},
}


def _header_map(row: list[str]) -> dict | None:
    found = {}
    for i, cell in enumerate(row):
        n = _norm_col(cell)
        if not n:
            continue
        for k, keys in _HEAD_KEYS.items():
            if n in keys and k not in found:
                found[k] = i
                break
    if "text" not in found:
        return None
    if "ref" in found or ("book" in found and ("chapter" in found or "verse" in found)):
        return found
    return None


def _rows_to_rows(table: list[list[str]]) -> list[tuple]:
    table = [[("" if c is None else str(c).strip()) for c in row] for row in table if row]
    table = [r for r in table if any(c for c in r)]
    if not table:
        raise ValueError("빈 표입니다.")
    hmap = None
    header_idx = -1
    for i, row in enumerate(table[:10]):
        hm = _header_map(row)
        if hm:
            hmap, header_idx = hm, i
            break
    rows: list[tuple] = []
    if hmap:
        cur_book, cur_ch = None, None
        for row in table[header_idx + 1:]:
            def cell(k):
                idx = hmap.get(k)
                return row[idx] if idx is not None and idx < len(row) else ""
            text = cell("text")
            if not text:
                continue
            ref = cell("ref")
            if ref:
                p = parse_reference(ref)
                if p:
                    rows.append((p["book"], p["chapter"], p.get("verse") or 1, text))
                continue
            book = cell("book") or cur_book
            ch_s = cell("chapter")
            ch = int(re.sub(r"\D", "", ch_s) or 0) if ch_s else (cur_ch or 0)
            v_s = cell("verse")
            vs = re.findall(r"\d+", v_s)
            if not book or not ch or not vs:
                continue
            cur_book, cur_ch = book, ch
            # 합절 '18-19' 은 두 절에 같은 본문을 넣는다
            v1 = int(vs[0])
            v2 = int(vs[1]) if len(vs) > 1 else v1
            for v in range(v1, v2 + 1):
                rows.append((book, ch, v, text))
        return rows
    # 헤더 없음 — 열 수로 추정
    width = max(len(r) for r in table)
    for row in table:
        row = row + [""] * (width - len(row))
        if width >= 4:
            book, ch, v, text = row[0], row[1], row[2], " ".join(x for x in row[3:] if x)
            if str(ch).strip().isdigit() and str(v).strip().isdigit():
                rows.append((book, int(ch), int(v), text))
            continue
        if width == 3:
            book, m, text = row[0], row[1], row[2]
            mm = re.search(r"(\d+)\s*[:.]\s*(\d+)", m)
            if mm:
                rows.append((book, int(mm.group(1)), int(mm.group(2)), text))
            elif str(m).strip().isdigit() and str(row[2]).strip().isdigit():
                rows.append((book, int(m), int(row[2]), row[3] if len(row) > 3 else ""))
            continue
        if width == 2:
            p = parse_reference(row[0])
            if p:
                rows.append((p["book"], p["chapter"], p.get("verse") or 1, row[1]))
    return rows


def _parse_csv(text: str, ext: str) -> dict:
    text = text.lstrip("\ufeff")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if ext == ".tsv" or "\t" in first:
        delim = "\t"
    elif "," in first:
        delim = ","
    elif "|" in first:
        delim = "|"
    elif ";" in first:
        delim = ";"
    else:
        delim = "\t" if "\t" in text else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    table = [row for row in reader]
    rows = _rows_to_rows(table)
    if not rows:
        raise ValueError("CSV/TSV에서 구절을 찾지 못했습니다. (책, 장, 절, 본문 열)")
    return _verses_to_data(rows)


def _parse_xlsx_with_openpyxl(raw: bytes) -> list[list[str]]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    best = []
    for ws in wb.worksheets:
        table = []
        for row in ws.iter_rows(values_only=True):
            table.append(["" if c is None else str(c) for c in row])
        # 헤더가 있는 시트를 우선
        if any(_header_map(r) for r in table[:10]):
            wb.close()
            return table
        if len(table) > len(best):
            best = table
    wb.close()
    return best


def _parse_xlsx_with_zip(raw: bytes) -> list[list[str]]:
    """openpyxl 이 없을 때를 위한 최소 XLSX 읽기(첫 시트)."""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{ns}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise ValueError("XLSX 안에 시트가 없습니다.")
        root = ET.fromstring(z.read(sheets[0]))
        table = []
        for row in root.iter(f"{ns}row"):
            vals = []
            for c in row.findall(f"{ns}c"):
                col = re.sub(r"\D", "", c.get("r") or "")
                idx = 0
                for ch in col:
                    idx = idx * 26 + (ord(ch) - 64)
                idx = max(0, idx - 1)
                t = c.get("t")
                v = c.find(f"{ns}v")
                isel = c.find(f"{ns}is")
                if t == "s" and v is not None:
                    n = int(v.text)
                    val = shared[n] if 0 <= n < len(shared) else ""
                elif t == "inlineStr" and isel is not None:
                    val = "".join(x.text or "" for x in isel.iter(f"{ns}t"))
                else:
                    val = v.text if v is not None and v.text is not None else ""
                while len(vals) <= idx:
                    vals.append("")
                vals[idx] = val
            table.append(vals)
        return table


def _parse_xlsx(raw: bytes) -> dict:
    try:
        table = _parse_xlsx_with_openpyxl(raw)
    except ImportError:
        table = _parse_xlsx_with_zip(raw)
    except Exception:
        table = _parse_xlsx_with_zip(raw)
    rows = _rows_to_rows(table)
    if not rows:
        raise ValueError("XLSX에서 구절을 찾지 못했습니다. (책, 장, 절, 본문 열이 필요)")
    return _verses_to_data(rows)


def _coerce_verse_text(item) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        for k in ("text", "본문", "내용", "말씀", "t", "verse_text", "scripture", "value"):
            if k in item and item[k] is not None:
                return str(item[k]).strip()
        # {'verse': 1, 'text': ...} 형태
        for k in ("v", "verse", "verse_num", "절"):
            pass
    if isinstance(item, (list, dict)):
        return " ".join(str(x) for x in (item if isinstance(item, list) else item.values())).strip()
    if item is None:
        return ""
    return str(item).strip()


def _chapters_from_any(ch_obj) -> list[list[str]]:
    """chapters 값(리스트/딕트/중첩)을 [[절 본문,...],...] 로 바꾼다."""
    out: list[list[str]] = []

    def norm_chapter(v) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            # 원소가 {'verse':..,'text':..} 또는 {'1':'...','2':'...'} 일 수 있다
            verses = {}
            seq = []
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    vk = None
                    for k in ("verse", "v", "num", "절", "number"):
                        if k in item:
                            try:
                                vk = int(re.sub(r"\D", "", str(item[k])) or 0)
                            except Exception:
                                vk = None
                            break
                    txt = _coerce_verse_text(item)
                    if vk:
                        verses[vk] = txt
                    else:
                        seq.append(txt)
                else:
                    seq.append(_coerce_verse_text(item))
            if verses:
                mx = max(verses)
                return [verses.get(i, "") for i in range(1, mx + 1)]
            return seq
        if isinstance(v, dict):
            # {'1': '...', '2': '...'} 또는 {'chapter':1,'verses':[...]}
            if "verses" in v:
                return norm_chapter(v["verses"])
            if "text" in v:
                return [str(v["text"]).strip()]
            kv = {}
            for k, val in v.items():
                if str(k).isdigit():
                    kv[int(k)] = val
            if kv:
                mx = max(kv)
                arr = []
                for i in range(1, mx + 1):
                    val = kv.get(i, "")
                    arr.append(_coerce_verse_text(val))
                return arr
            # 절 번호가 키가 아닌 딕셔너리(순서대로 본문)
            return [_coerce_verse_text(x) for x in v.values()]
        return [str(v).strip()]

    if isinstance(ch_obj, dict):
        # {'chapter':1,'verses':...} 또는 {1: [...]} 또는 {'1': [...]}
        if "chapters" in ch_obj:
            return _chapters_from_any(ch_obj["chapters"])
        if "verses" in ch_obj and "chapter" in ch_obj:
            return [norm_chapter(ch_obj)]
        kv = {}
        for k, v in ch_obj.items():
            if str(k).strip().lstrip("제").replace("장", "").isdigit():
                kv[int(re.sub(r"\D", "", str(k)))] = v
        if kv:
            mx = max(kv)
            return [norm_chapter(kv.get(i)) for i in range(1, mx + 1)]
        # 장 번호 없는 단일 장
        return [norm_chapter(ch_obj)]
    if isinstance(ch_obj, list):
        # 원소가 {'chapter':n,'verses':[...]} 인 경우
        if ch_obj and all(isinstance(x, dict) and ("chapter" in x or "verses" in x) for x in ch_obj):
            kv = {}
            seq = []
            for idx, x in enumerate(ch_obj, 1):
                cn = x.get("chapter")
                cn = int(re.sub(r"\D", "", str(cn))) if cn is not None and re.sub(r"\D", "", str(cn)) else idx
                kv[cn] = x.get("verses") if "verses" in x else x.get("text", x)
            mx = max(kv) if kv else 0
            return [norm_chapter(kv.get(i)) for i in range(1, mx + 1)]
        return [norm_chapter(x) for x in ch_obj]
    return [norm_chapter(ch_obj)]


def _parse_json(raw: bytes) -> dict:
    data = json.loads(decode_bytes(raw).lstrip("\ufeff"))
    rows: list[tuple] = []

    def add_book(bid_name, ch_obj, default_name=None):
        chapters = _chapters_from_any(ch_obj)
        for ci, ch in enumerate(chapters, 1):
            for vi, text in enumerate(ch, 1):
                if text:
                    rows.append((default_name or bid_name, ci, vi, text))

    if isinstance(data, dict) and isinstance(data.get("books"), list):
        for b in data["books"]:
            if not isinstance(b, dict):
                continue
            ident = b.get("id") or b.get("name") or b.get("kr") or b.get("book")
            nm = b.get("name") or b.get("kr") or b.get("book") or ident
            chs = b.get("chapters") if "chapters" in b else b.get("verses")
            chapters = _chapters_from_any(chs)
            for ci, ch in enumerate(chapters, 1):
                for vi, text in enumerate(ch, 1):
                    if text:
                        rows.append((nm, ci, vi, text))
        if rows:
            return _verses_to_data(rows)
    if isinstance(data, dict) and isinstance(data.get("verses"), list):
        for it in data["verses"]:
            if not isinstance(it, dict):
                continue
            book = it.get("book") or it.get("book_name") or it.get("책")
            ch = it.get("chapter") or it.get("ch") or it.get("장")
            v = it.get("verse") or it.get("v") or it.get("절")
            rows.append((book, ch, v, _coerce_verse_text(it)))
        if rows:
            return _verses_to_data(rows)
    if isinstance(data, list):
        for it in data:
            if isinstance(it, dict):
                p = None
                if it.get("ref"):
                    p = parse_reference(it["ref"])
                if p:
                    rows.append((p["book"], p["chapter"], p.get("verse") or 1, _coerce_verse_text(it)))
                else:
                    rows.append((it.get("book") or it.get("book_name") or it.get("책"),
                                 it.get("chapter") or it.get("ch"), it.get("verse") or it.get("v"),
                                 _coerce_verse_text(it)))
        if rows:
            return _verses_to_data(rows)
    if isinstance(data, dict):
        # {'창세기': [[...], ...]} 또는 {'창세기': {'1': {...}}}
        for book, ch_obj in data.items():
            if str(book).lower() in ("v", "name", "id", "src", "version", "meta", "info"):
                continue
            if isinstance(ch_obj, (list, dict)):
                try:
                    add_book(book, ch_obj)
                except Exception:
                    continue
        if rows:
            return _verses_to_data(rows)
    raise ValueError("JSON에서 성경 본문을 찾지 못했습니다.")


def _parse_xml(raw: bytes) -> dict:
    import xml.etree.ElementTree as ET
    txt = decode_bytes(raw).lstrip("\ufeff")
    txt = re.sub(r"^\s*<\?xml[^>]*\?>", "", txt, count=1)
    try:
        root = ET.fromstring(txt)
    except Exception:
        # 인코딩 선언이 남아 있으면 bytes 로 다시 시도
        root = ET.fromstring(raw)
    rows: list[tuple] = []
    state = {"book": None, "ch": None}

    def local(tag: str) -> str:
        return tag.split("}")[-1].lower()

    def attrs(el) -> dict:
        return {k.split("}")[-1].lower(): v for k, v in el.attrib.items()}

    def book_ident(a: dict, el):
        for k in ("osisid", "bname", "name", "book", "short", "kr", "id", "bnumber", "book_number", "number"):
            if k in a and a[k]:
                return a[k]
        return None

    def resolve_any(raw_ident):
        if raw_ident is None:
            return None
        s = str(raw_ident).strip()
        # OSIS 'Gen.1.1' → 'Gen'
        if "." in s and re.search(r"\.\d+", s):
            s = s.split(".")[0]
        if s.isdigit():
            n = int(s)
            if 1 <= n <= 66:
                return BOOK_BY_ORDER[n]["id"]
            if n == 0:
                return BOOK_BY_ORDER[1]["id"]
            return None
        bid = resolve_book_id(s)
        if bid:
            return bid
        return s or None

    def walk(el):
        name = local(el.tag)
        a = attrs(el)
        if name in ("biblebook", "book") and el is not root:
            bi = book_ident(a, el)
            # <book> 안에 절이 바로 들어있는 형태도 있으므로 책 이름만 있으면 설정
            if bi is not None:
                state["book"] = resolve_any(bi)
                state["ch"] = None
        elif name in ("chapter",):
            c = None
            for k in ("osisid", "cnumber", "number", "num", "n", "chapter"):
                if k in a and re.search(r"\d+", str(a[k])):
                    c = int(re.findall(r"\d+", str(a[k]))[-1])
                    break
            if c:
                state["ch"] = c
            if a.get("osisid") and "." in a["osisid"]:
                parts = a["osisid"].split(".")
                if len(parts) >= 2:
                    state["book"] = resolve_any(parts[0])
                    state["ch"] = int(re.findall(r"\d+", parts[1])[0]) if re.findall(r"\d+", parts[1]) else state["ch"]
        elif name in ("verse", "vers", "v"):
            ch = state["ch"]
            v = None
            book = state["book"]
            osis = a.get("osisid") or a.get("ref")
            if osis:
                mm = re.match(r"^(.+?)\.(\d+)\.(\d+)$", str(osis))
                if mm:
                    book = resolve_any(mm.group(1))
                    ch = int(mm.group(2))
                    v = int(mm.group(3))
            if v is None:
                for k in ("vnumber", "number", "num", "n", "verse", "v"):
                    if k in a and re.search(r"\d+", str(a[k])):
                        v = int(re.findall(r"\d+", str(a[k]))[0])
                        break
            if ch is None:
                for k in ("chapter", "ch", "cnumber"):
                    if k in a and re.search(r"\d+", str(a[k])):
                        ch = int(re.findall(r"\d+", str(a[k]))[0])
                        break
            if book is None:
                for k in ("book", "bname", "bookname"):
                    if k in a:
                        book = resolve_any(a[k])
                        break
            text = "".join(el.itertext()).strip()
            if text:
                text = re.sub(r"\s+", " ", text)
                if book and ch and v:
                    rows.append((book, ch, v, text))
            return  # 자식 노드가 또 다른 절이면 아래에서 처리되지 않게

        for c in list(el):
            walk(c)

    walk(root)
    if not rows:
        raise ValueError("XML(OSIS/Zefania)에서 구절을 찾지 못했습니다.")
    return _verses_to_data(rows)


_SQL_COLS = {
    "book": {"book", "book_number", "book_num", "booknumber", "book_id", "bookid", "bnumber",
             "book_no", "책", "권", "b", "bookname"},
    "chapter": {"chapter", "chapter_number", "ch", "cnumber", "chap", "chapter_num", "장", "c"},
    "verse": {"verse", "verse_number", "v", "vnumber", "verse_num", "num", "절", "v_no"},
    "text": {"text", "scripture", "content", "verse_text", "body", "word", "본문", "내용",
             "말씀", "t", "verse_text"},
}


def _parse_sqlite_file(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.cursor()
        tables = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()]
        # 책 번호→이름 표를 먼저 찾는다
        num_names: dict[int, str] = {}
        for t in tables:
            try:
                cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
            except Exception:
                continue
            lowcols = {c.lower(): c for c in cols}
            ncol = next((lowcols[k] for k in ("book_number", "book_num", "booknumber", "number", "bnumber", "book")
                         if k in lowcols), None)
            namecol = next((lowcols[k] for k in ("name", "long_name", "longname", "title", "kr", "bname",
                                                 "short_name", "book_name") if k in lowcols), None)
            if ncol and namecol and len(cols) <= 8 and t.lower() not in ("verse", "verses", "bible"):
                try:
                    for r in cur.execute(f'SELECT "{ncol}", "{namecol}" FROM "{t}"'):
                        try:
                            num_names[int(r[0])] = str(r[1])
                        except Exception:
                            pass
                except Exception:
                    pass

        best = None
        for t in tables:
            cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
            low = [c.lower() for c in cols]
            found = {}
            for key, names in _SQL_COLS.items():
                for i, c in enumerate(low):
                    if c in names:
                        found[key] = i
                        break
            if len(found) == 4:
                best = (t, cols, found)
                if t.lower() in ("verse", "verses", "bible"):
                    break
        if not best:
            raise ValueError("SQLite에서 성경 표(책/장/절/본문 열)를 찾지 못했습니다.")
        t, cols, f = best
        q = f'SELECT "{cols[f["book"]]}", "{cols[f["chapter"]]}", "{cols[f["verse"]]}", "{cols[f["text"]]}" FROM "{t}"'
        raw_rows = cur.execute(q).fetchall()
        # 책 번호가 0부터인지 확인
        nums = []
        for r in raw_rows:
            try:
                nums.append(int(r[0]))
            except Exception:
                pass
        offset = 1 if (nums and min(nums) == 0) else 0
        rows = []
        for b, c, v, text in raw_rows:
            bv = b
            if isinstance(b, (int, float)) or (isinstance(b, str) and b.strip().isdigit()):
                n = int(float(b)) + offset
                if n in num_names:
                    bv = num_names[n]
                else:
                    bv = BOOK_BY_ORDER.get(n, {}).get("id") if 1 <= n <= 66 else str(b)
            elif isinstance(b, str) and b in num_names:
                bv = num_names[b]
            rows.append((bv, c, v, text))
        if not rows:
            raise ValueError("SQLite 표가 비어 있습니다.")
        return _verses_to_data(rows)
    finally:
        conn.close()


def _parse_sqlite_bytes(raw: bytes) -> dict:
    tmp = user_dir() / f"_import_{uuid.uuid4().hex[:8]}.db"
    tmp.write_bytes(raw)
    try:
        return _parse_sqlite_file(tmp)
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass


SUPPORTED_EXTS = [".txt", ".csv", ".tsv", ".xlsx", ".json", ".xml", ".sqlite", ".db", ".bbl", ".mybible"]


def parse_bible_file(filename: str, raw: bytes) -> dict:
    """업로드한 성경 파일을 읽어 정규화한다. (저장은 하지 않음)"""
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError("지원 확장자: " + ", ".join(SUPPORTED_EXTS))
    if ext == ".txt":
        data = _parse_txt(decode_bytes(raw))
    elif ext in (".csv", ".tsv"):
        data = _parse_csv(decode_bytes(raw), ext)
    elif ext == ".xlsx":
        data = _parse_xlsx(raw)
    elif ext == ".json":
        data = _parse_json(raw)
    elif ext == ".xml":
        data = _parse_xml(raw)
    elif ext in (".sqlite", ".db", ".bbl", ".mybible"):
        if not raw.startswith(b"SQLite format 3"):
            # .bbl/.mybible 이 평문이면 텍스트로도 시도
            try:
                data = _parse_txt(decode_bytes(raw))
            except Exception:
                raise ValueError("SQLite 형식이 아닙니다. (.sqlite/.db/.bbl/.mybible)")
        else:
            data = _parse_sqlite_bytes(raw)
    else:
        raise ValueError("지원하지 않는 확장자입니다: " + ext)
    data["_ext"] = ext
    return data


def preview_of(data: dict, filename: str = "") -> dict:
    stats = _stats(data)
    samples = []
    for b in data.get("books", []):
        for ci, ch in enumerate(b.get("chapters") or [], 1):
            for vi, t in enumerate(ch, 1):
                if t:
                    samples.append(f"{b.get('name', '')} {ci}:{vi} — {t[:70]}")
                    break
            if len(samples) >= 3:
                break
        if len(samples) >= 3:
            break
    first_book = next((b.get("name") for b in data.get("books", []) if b.get("chapters")), "")
    last_book = next((b.get("name") for b in reversed(data.get("books", [])) if b.get("chapters")), "")
    return {
        "filename": filename, "ext": data.get("_ext", ""),
        "books": stats["books"], "chapters": stats["chapters"], "verses": stats["verses"],
        "first_book": first_book, "last_book": last_book, "samples": samples,
    }


def save_imported(data: dict, name: str = "", vid: str | None = None) -> dict:
    """파싱한 역본을 data/bibles/ 에 저장하고 메타를 돌려준다."""
    name = (name or "").strip() or "내 성경 역본"
    uidx = _user_index()
    existing = {v["id"] for v in uidx.get("versions", [])}
    vid = (vid or "").strip().upper()
    if not vid or vid in existing or vid in {m["id"] for m in _builtin_index()}:
        n = 1
        while True:
            cand = f"USR{n:03d}"
            if cand not in existing and cand not in {m["id"] for m in _builtin_index()}:
                vid = cand
                break
            n += 1
    data = dict(data)
    data.pop("_ext", None)
    data["id"] = vid
    data["name"] = name
    data["builtin"] = False
    data["imported"] = time.strftime("%Y-%m-%d %H:%M:%S")
    for b in data.get("books", []):
        cb = BOOK_BY_ID.get(b.get("id"))
        if cb:
            b.setdefault("name", cb["name"])
            if not b.get("abbr"):
                b["abbr"] = cb["abbr"]
    stats = _stats(data)
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz = gzip.compress(raw, 9)
    target = user_dir() / f"{vid}.json.gz"
    tmp = target.with_suffix(".gz.tmp")
    tmp.write_bytes(gz)
    tmp.replace(target)
    meta = {"id": vid, "name": name, "builtin": False, "books": stats["books"],
            "chapters": stats["chapters"], "verses": stats["verses"],
            "created": time.time(), "imported": data["imported"], "bytes": len(gz)}
    uidx["versions"] = [v for v in uidx.get("versions", []) if v.get("id") != vid] + [meta]
    uidx["names"] = {k: v for k, v in (uidx.get("names") or {}).items() if k != vid}
    _save_user_index(uidx)
    with _META_LOCK:
        _VCACHE[vid] = data
    return meta


def rename_version(vid: str, name: str) -> dict:
    meta = _find_meta(vid)
    if not meta:
        raise ValueError("역본을 찾을 수 없습니다.")
    name = (name or "").strip()
    if not name:
        raise ValueError("이름을 입력하세요.")
    vid = meta["id"].upper()
    uidx = _user_index()
    used = {m["id"] for m in list_versions() if m["id"] != vid}
    used_names = {m["name"] for m in list_versions() if m["id"] != vid}
    if name in used_names:
        raise ValueError("같은 이름의 역본이 이미 있습니다.")
    if meta.get("builtin"):
        uidx.setdefault("names", {})[vid] = name
    else:
        for v in uidx.get("versions", []):
            if v.get("id") == vid:
                v["name"] = name
    _save_user_index(uidx)
    with _META_LOCK:
        if vid in _VCACHE:
            _VCACHE[vid]["name"] = name
    return {"id": vid, "name": name}


def delete_version(vid: str) -> bool:
    meta = _find_meta(vid)
    if not meta:
        raise ValueError("역본을 찾을 수 없습니다.")
    if meta.get("builtin"):
        raise ValueError("기본 역본은 삭제할 수 없습니다. (이름 변경은 가능)")
    vid = meta["id"].upper()
    uidx = _user_index()
    uidx["versions"] = [v for v in uidx.get("versions", []) if v.get("id") != vid]
    _save_user_index(uidx)
    try:
        (user_dir() / f"{vid}.json.gz").unlink()
    except Exception:
        pass
    with _META_LOCK:
        _VCACHE.pop(vid, None)
    return True


def reset_builtin_names() -> None:
    uidx = _user_index()
    uidx["names"] = {}
    _save_user_index(uidx)
    clear_cache()


# ------------------------------------------------------------------ PPTX 내보내기


def export_pptx(payload: dict, image_path: Path | None = None):
    """현재 페이로드의 모든 슬라이드를 16:9 PPTX로 만든다. (BytesIO 반환)"""
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

    def rgb(hexstr: str, default=(255, 255, 255)):
        s = str(hexstr or "").strip().lstrip("#")
        if len(s) == 3:
            s = "".join(c * 2 for c in s)
        if len(s) != 6:
            return RGBColor(*default)
        try:
            return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except Exception:
            return RGBColor(*default)

    def set_alpha(fill_shape, opacity: float):
        """도형 채우기 투명도(0~1)를 XML에 넣는다."""
        try:
            from lxml import etree
            srgb = fill_shape.fill._xPr.find(
                "{http://schemas.openxmlformats.org/drawingml/2006/main}solidFill")
            if srgb is not None:
                clr = srgb[0]
                for old in clr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}alpha"):
                    clr.remove(old)
                alpha = etree.SubElement(clr, "{http://schemas.openxmlformats.org/drawingml/2006/main}alpha")
                alpha.set("val", str(int(max(0.0, min(1.0, 1.0 - opacity)) * 100000)))
        except Exception:
            pass

    st = payload.get("style") or resolve_style(default_config())
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    SW, SH = 13.333, 7.5
    blank = prs.slide_layouts[6]
    align_map = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}

    def add_text(slide, x, y, w, h, title=None, title_label=None, lines=None,
                 scale=1.0, color_key="color", title_col=None):
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Inches(0.05)
        tf.margin_top = tf.margin_bottom = Inches(0.05)
        tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                              "bottom": MSO_ANCHOR.BOTTOM}.get(st.get("valign", "middle"), MSO_ANCHOR.MIDDLE)
        first = True
        if title_label:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.alignment = align_map.get(st.get("align", "center"), PP_ALIGN.CENTER)
            r = p.add_run(); r.text = title_label
            r.font.size = Pt(max(10, float(st.get("title_size", 34)) * 0.62 * scale))
            r.font.color.rgb = rgb(st.get("title_color", "#FFD166"))
            r.font.bold = True
            r.font.name = st.get("font", "Malgun Gothic")
        if title:
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.alignment = align_map.get(st.get("align", "center"), PP_ALIGN.CENTER)
            r = p.add_run(); r.text = title
            r.font.size = Pt(max(12, float(st.get("title_size", 34)) * scale))
            r.font.color.rgb = rgb(title_col or st.get("title_color", "#FFD166"))
            r.font.bold = bool(st.get("title_bold", True))
            r.font.name = st.get("font", "Malgun Gothic")
        for ln in (lines or []):
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.alignment = align_map.get(st.get("align", "center"), PP_ALIGN.CENTER)
            if st.get("line_height"):
                try:
                    p.line_spacing = float(st.get("line_height"))
                except Exception:
                    pass
            r = p.add_run(); r.text = ln
            r.font.size = Pt(max(8, float(st.get("body_size", 54)) * scale))
            r.font.color.rgb = rgb(st.get(color_key, "#FFFFFF"))
            r.font.bold = bool(st.get("bold", False))
            r.font.name = st.get("font", "Malgun Gothic")
            if st.get("outline"):
                try:
                    from pptx.oxml.ns import qn
                    rPr = r._r.get_or_add_rPr()
                    ln_el = rPr.makeelement(qn("a:ln"), {"w": str(int(float(st.get("outline_width", 2.5)) * 12700))})
                    fill = ln_el.makeelement(qn("a:solidFill"), {})
                    clr = fill.makeelement(qn("a:srgbClr"), {"val": str(st.get("outline_color", "#000000")).lstrip("#")})
                    fill.append(clr); ln_el.append(fill); rPr.append(ln_el)
                except Exception:
                    pass

    pad_t = max(0.05, float(st.get("pad_top", 8)) / 1080.0 * SH)
    pad_b = max(0.05, float(st.get("pad_bottom", 8)) / 1080.0 * SH)
    pad_l = max(0.05, float(st.get("pad_left", 8)) / 1920.0 * SW)
    pad_r = max(0.05, float(st.get("pad_right", 8)) / 1920.0 * SW)
    box_x = SW * float(st.get("x", 6)) / 100.0
    box_y = SH * float(st.get("y", 50)) / 100.0
    box_w = SW * float(st.get("width", 88)) / 100.0
    box_h = max(0.8, SH - box_y - 0.2)
    cmode = payload.get("compare_mode") or "none"

    for sl in payload.get("slides") or []:
        slide = prs.slides.add_slide(blank)
        # 배경
        bg = slide.background
        try:
            bg.fill.solid()
            bg.fill.fore_color.rgb = rgb(st.get("bg", "#0B1020"), (11, 16, 32))
        except Exception:
            pass
        if st.get("bg_type") == "image" and image_path and Path(image_path).exists():
            try:
                slide.shapes.add_picture(str(image_path), 0, 0, width=prs.slide_width, height=prs.slide_height)
                if float(st.get("bg_dim", 0) or 0) > 0:
                    dim = slide.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
                    dim.fill.solid(); dim.fill.fore_color.rgb = RGBColor(0, 0, 0)
                    set_alpha(dim, float(st.get("bg_dim", 0)))
                    dim.line.fill.background()
            except Exception:
                pass
        if st.get("bg_box"):
            try:
                from pptx.enum.shapes import MSO_SHAPE
                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(box_x), Inches(box_y),
                                              Inches(box_w), Inches(box_h))
                card.fill.solid()
                card.fill.fore_color.rgb = rgb(st.get("bg_box_color", "#000000"), (0, 0, 0))
                set_alpha(card, float(st.get("bg_box_opacity", 0.45)))
                card.line.fill.background()
            except Exception:
                pass
        inner_x = box_x + pad_l
        inner_y = box_y + pad_t
        inner_w = max(0.5, box_w - pad_l - pad_r)
        inner_h = max(0.4, box_h - pad_t - pad_b)
        label_p = sl.get("primary_label") or ""
        label_c = sl.get("compare_label") or ""
        if cmode == "horizontal":
            half = (inner_w - 0.2) / 2.0
            add_text(slide, inner_x, inner_y, half, inner_h, title=sl.get("title"),
                     title_label=(label_p or None), lines=sl.get("primary_lines"))
            add_text(slide, inner_x + half + 0.2, inner_y, half, inner_h,
                     title=None, title_label=(label_c or None), lines=sl.get("compare_lines"),
                     scale=float(st.get("compare_scale", 0.86)), color_key="compare_color")
        elif cmode == "vertical":
            half = (inner_h - 0.15) / 2.0
            add_text(slide, inner_x, inner_y, inner_w, half, title=sl.get("title"),
                     title_label=(label_p or None), lines=sl.get("primary_lines"))
            add_text(slide, inner_x, inner_y + half + 0.15, inner_w, half,
                     title=None, title_label=(label_c or None), lines=sl.get("compare_lines"),
                     scale=float(st.get("compare_scale", 0.86)), color_key="compare_color")
        else:
            add_text(slide, inner_x, inner_y, inner_w, inner_h, title=sl.get("title"),
                     title_label=(label_p or None), lines=sl.get("primary_lines"))

    bio = io.BytesIO()
    prs.save(bio)
    bio.seek(0)
    return bio
