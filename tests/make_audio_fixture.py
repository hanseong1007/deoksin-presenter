"""테스트용: 슬라이드에 소리(mp3)가 들어 있는 pptx 만들기."""
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "samples" / "주일예배_예시.pptx"
MP3 = ROOT / "samples" / "찬양_반주_예시.mp3"
OUT = ROOT / "tests" / "fixtures" / "audio_slide.pptx"


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp.pptx")
    with zipfile.ZipFile(SRC) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                text = data.decode("utf-8")
                if 'Extension="mp3"' not in text:
                    text = text.replace("</Types>",
                                        '<Default Extension="mp3" ContentType="audio/mpeg"/></Types>')
                data = text.encode("utf-8")
            if item.filename == "ppt/slides/_rels/slide3.xml.rels":
                text = data.decode("utf-8")
                if "rIdAudio1" not in text:
                    text = text.replace(
                        "</Relationships>",
                        '<Relationship Id="rIdAudio1" Type="http://schemas.openxmlformats.org/'
                        'officeDocument/2006/relationships/audio" Target="../media/audio1.mp3"/>'
                        "</Relationships>")
                data = text.encode("utf-8")
            zout.writestr(item, data)
        zout.writestr("ppt/media/audio1.mp3", MP3.read_bytes())
    tmp.replace(OUT)
    print("saved", OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
