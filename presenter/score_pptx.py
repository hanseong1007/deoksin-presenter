"""악보 → PPT 덱.

브라우저(🎼 악보→PPT 패널)가 악보 사진·PDF를 단별로 나눠 16:9 그림으로 그려 보내면,
그 그림들을 한 장씩 꽉 채우는 발표 덱으로 묶는다. 송출·.pptx 내보내기는 기존 PPT 기능을 그대로 쓴다.
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

WIDE_W = 12192000   # 13.333in (16:9)
WIDE_H = 6858000    # 7.5in


def deck_from_images(name: str, deck_id: str, images: list[Path], bg: str = "#0B0F14") -> dict:
    """이미지 한 장 = 슬라이드 한 장(화면을 꽉 채우는 그림)."""
    slides = []
    for i, p in enumerate(images, 1):
        slides.append({
            "id": uuid.uuid4().hex[:8],
            "bg": bg,
            "bg_image": "",
            "shapes": [{
                "type": "image",
                "id": uuid.uuid4().hex[:8],
                "x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0,
                "src": f"/pptx/image/{deck_id}/{p.name}",
                "file": p.name,
                "name": f"악보 {i}",
            }],
            "notes": "",
        })
    return {
        "id": deck_id,
        "name": name,
        "width": WIDE_W,
        "height": WIDE_H,
        "slides": slides,
        "created": time.time(),
        "warnings": [],
        "step_mode": False,
        "slide_audio": False,
        "score": True,
    }


def deck_folder_images(deck_id: str) -> Path:
    from presenter import store
    p = store.deck_path(deck_id) / "images"
    p.mkdir(parents=True, exist_ok=True)
    return p
