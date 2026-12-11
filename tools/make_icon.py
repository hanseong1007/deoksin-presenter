"""프로그램 아이콘(assets/icon.ico) 생성."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets"
OUT.mkdir(exist_ok=True)


def rounded(size, radius, color):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=color)
    return img


def main():
    S = 512
    base = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    # 세로 그라데이션 배경
    for y in range(S):
        t = y / S
        c = (int(14 + 10 * (1 - t)), int(22 + 18 * (1 - t)), int(40 + 28 * (1 - t)), 255)
        d.line([(0, y), (S, y)], fill=c)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=110, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(base, (0, 0), mask)

    d = ImageDraw.Draw(img)
    # 금색 재생 삼각형
    d.polygon([(200, 150), (200, 340), (350, 245)], fill=(255, 194, 71, 255))
    # 자막 두 줄
    d.rounded_rectangle([120, 372, 392, 404], radius=16, fill=(255, 255, 255, 235))
    d.rounded_rectangle([160, 420, 352, 446], radius=13, fill=(255, 255, 255, 170))

    img.save(OUT / "icon.png")
    img.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                                      (128, 128), (256, 256)])
    print("saved", OUT / "icon.ico")


if __name__ == "__main__":
    main()
