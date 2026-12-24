"""데이터 저장소: 라이브러리(자막·가사·순서·미디어)와 PPT 덱 보관."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

APP_NAME = "DeoksinPresenter"
VERSION = "1.4.1"

_LOCK = threading.RLock()
_LIB = None


def data_dir() -> Path:
    env = os.environ.get("PRESENTER_DATA")
    if env:
        p = Path(env)
    elif getattr(sys, "frozen", False) and os.name == "nt":
        p = Path(os.environ.get("APPDATA") or str(Path.home())) / APP_NAME
    else:
        p = Path(__file__).resolve().parent.parent / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def media_dir(kind: str) -> Path:
    p = data_dir() / "media" / kind
    p.mkdir(parents=True, exist_ok=True)
    return p


def decks_dir() -> Path:
    p = data_dir() / "decks"
    p.mkdir(parents=True, exist_ok=True)
    return p


def library_path() -> Path:
    return data_dir() / "library.json"


DEFAULT_STYLE = {
    "font": "Malgun Gothic",
    "size": 64,
    "color": "#FFFFFF",
    "bold": True,
    "italic": False,
    "align": "center",
    "valign": "bottom",
    "outline": True,
    "outline_color": "#000000",
    "outline_width": 3,
    "bg": "#0B1020",
    "bg_image": "",
    "bg_dim": 0.45,
    "max_lines": 2,
    "title_show": True,
    "title_size": 30,
    "title_color": "#FFD166",
    "footer": "",
    "footer_size": 26,
    "letter_spacing": 0,
    "line_height": 1.3,
    "shadow": True,
}


def default_library() -> dict:
    from . import bible as _bible
    now = time.time()
    return {
        "bible": _bible.default_config(),
        "texts": [
            {"id": "t_welcome", "title": "환영 인사", "body": "주일예배에 오신 여러분을\n환영합니다"},
            {"id": "t_verse", "title": "요한복음 3:16", "body": "하나님이 세상을 이처럼 사랑하사\n독생자를 주셨으니\n이는 저를 믿는 자마다\n멸망치 않고 영생을 얻게 하려 하심이니라"},
            {"id": "t_notice", "title": "광고", "body": "오늘 오후 2시\n구역장 모임이 있습니다"},
        ],
        "lyrics": [
            {"id": "l_sample1", "title": "샘플 찬양 1 (가사 예시)", "body": "주의 은혜로 오늘도\n이 자리에 모였습니다\n\n한마음으로 주를 찬양\n영원토록 함께하리"},
            {"id": "l_sample2", "title": "샘플 찬양 2 (가사 예시)", "body": "빛 가운데 걸어가네\n주의 말씀 붙들고\n\n사랑으로 채워지네\n주의 평안 누리며"},
        ],
        "order": [
            {"id": "o1", "time": "11:00", "title": "예배로의 초대", "who": "인도자", "note": ""},
            {"id": "o2", "time": "11:05", "title": "찬송", "who": "다같이", "note": "찬송가 1장"},
            {"id": "o3", "time": "11:10", "title": "대표기도", "who": "기도자", "note": ""},
            {"id": "o4", "time": "11:15", "title": "성경봉독", "who": "독자", "note": "요한복음 3:16"},
            {"id": "o5", "time": "11:20", "title": "설교", "who": "담임목사", "note": ""},
            {"id": "o6", "time": "11:50", "title": "봉헌", "who": "다같이", "note": ""},
            {"id": "o7", "time": "11:55", "title": "축도", "who": "담임목사", "note": ""},
        ],
        "audio": [],
        "video": [],
        "images": [],
        "standby": {
            "title": "덕신교회",
            "sub": "주일예배에 오신 것을 환영합니다",
            "note": "잠시 후 예배가 시작됩니다",
            "logo": "",
            "bg": "#0B1020",
        },
        "style": dict(DEFAULT_STYLE),
        "yt_recent": [],
        "created": now,
    }


def load_library() -> dict:
    global _LIB
    with _LOCK:
        if _LIB is not None:
            return _LIB
        p = library_path()
        lib = None
        if p.exists():
            try:
                lib = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                lib = None
        if not isinstance(lib, dict):
            lib = default_library()
        base = default_library()
        for k, v in base.items():
            if k not in lib:
                lib[k] = v
        st = dict(base["style"])
        st.update(lib.get("style") or {})
        lib["style"] = st
        # 성경 설정(템플릿·즐겨찾기·최근 구절)도 기본값과 합친다
        from . import bible as _bible
        lib["bible"] = _bible.merge_config(lib.get("bible"))
        _LIB = lib
        return _LIB


def save_library(lib: dict | None = None) -> None:
    global _LIB
    with _LOCK:
        if lib is not None:
            _LIB = lib
        if _LIB is None:
            return
        p = library_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(_LIB, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)


def safe_name(name: str) -> str:
    name = os.path.basename(name or "file")
    name = re.sub(r"[\\/:*?\"<>|]+", "_", name)
    return name.strip() or "file"


def unique_path(folder: Path, name: str) -> Path:
    name = safe_name(name)
    stem, ext = os.path.splitext(name)
    p = folder / name
    i = 1
    while p.exists():
        p = folder / f"{stem}_{i}{ext}"
        i += 1
    return p


def save_upload(kind: str, file_name: str, stream) -> dict:
    folder = media_dir(kind)
    target = unique_path(folder, file_name)
    with open(target, "wb") as f:
        shutil.copyfileobj(stream, f)
    item = {
        "id": uuid.uuid4().hex[:10],
        "name": os.path.splitext(os.path.basename(target.name))[0],
        "file": target.name,
        "size": target.stat().st_size,
        "added": time.time(),
    }
    return item


def media_url(kind: str, file: str) -> str:
    return f"/media/{kind}/{file}"


def find_media(kind: str, file: str) -> Path | None:
    folder = media_dir(kind).resolve()
    p = (folder / file).resolve()
    if folder in p.parents and p.exists():
        return p
    return None


# ---------------------------------------------------------------- PPT 덱

def deck_path(deck_id: str) -> Path:
    return decks_dir() / deck_id


def deck_json(deck_id: str) -> Path:
    return deck_path(deck_id) / "deck.json"


def list_decks() -> list[dict]:
    from . import pptx_model as _pm
    out = []
    for d in sorted(decks_dir().iterdir()):
        j = d / "deck.json"
        if d.is_dir() and j.exists():
            try:
                deck = json.loads(j.read_text(encoding="utf-8"))
            except Exception:
                continue
            info = _pm.aspect_info(deck.get("width"), deck.get("height"))
            conv = deck.get("aspect_converted") or {}
            out.append({
                "id": deck.get("id", d.name),
                "name": deck.get("name", d.name),
                "slides": len(deck.get("slides", [])),
                "updated": deck.get("updated", 0),
                "width": info["width"], "height": info["height"],
                "aspect_label": info["label"], "aspect_badge": info["badge"],
                "is_4x3": info["is_4x3"], "is_16x9": info["is_16x9"],
                "needs_convert": info["needs_convert"],
                "converted_16x9": bool(conv),
                "convert_mode": conv.get("mode", ""),
                "convert_mode_label": conv.get("mode_label", ""),
                "can_revert": bool(conv),
            })
    out.sort(key=lambda x: x.get("updated", 0), reverse=True)
    return out


def load_deck(deck_id: str) -> dict | None:
    p = deck_json(deck_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_deck(deck: dict) -> None:
    deck["updated"] = time.time()
    d = deck_path(deck["id"])
    d.mkdir(parents=True, exist_ok=True)
    p = d / "deck.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(deck, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def delete_deck(deck_id: str) -> bool:
    d = deck_path(deck_id)
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
        return True
    return False
