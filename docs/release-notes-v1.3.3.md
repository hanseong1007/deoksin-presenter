덕신교회 예배 방송실용 **예배 송출(자막) 프로그램** v1.3.3

## 고친 것 ① — 🎞️ 동영상은 재생되는데 송출 화면이 까맣게 나오던 문제

### 🎯 원인 — H.265(HEVC) 코덱은 PC 브라우저가 영상 화면을 못 그립니다
- 문제의 동영상(`20261220`, 1:34)은 스마트폰·카톡에서 온 **H.265(HEVC)** MP4였습니다.
  Chromium(Edge/Chrome)은 H.265 영상 트랙을 디코딩하지 못해 **소리만 나오고 재생 시간만 흐르며**,
  화면(`videoWidth`)은 0이라 송출창·16:9 미리보기가 새까맣게 나왔습니다.
  ("재생은 되는 것 같은데 화면이 나오지 않음" — 사용자 증상과 정확히 일치)
- 컨트롤러가 보낸 `GET /media/video/20261220_1.mp4 206` 은 정상 Range 응답이었고(버그 아님),
  비디오가 코덱으로 막힌 상태라도 시간·길이(1:16 / 1:34)는 계속 갱신됐습니다.
- 함께: Windows 레지스트리에 따라 `.mp4/.webm`의 MIME이 `application/octet-stream`으로 나갈 수 있던 부분을
  확장자 기준으로 확실하게 보내도록 고정했습니다.

### ✅ 이렇게 고쳤습니다
- **코덱 자동 판별** (`presenter/video.py`): MP4/MOV(`moov→trak→stsd`)·WebM 안의 영상 코덱을 외부 도구 없이 직접 읽습니다.
  H.264(`avc1/avc3`)·WebM(VP8/VP9/AV1)는 그대로 재생, **H.265(HEVC)·AV1(mp4)·기타는 H.264로 자동 변환**합니다.
- **H.264 자동 변환 (FFmpeg 번들)**: `imageio-ffmpeg`(Windows용 FFmpeg 7.1)를 exe 안에 함께 담아
  교회 PC에 따로 설치할 것이 없습니다.
  - **올릴 때**: H.265 파일을 올리면 `…_h264.mp4`(H.264 + AAC + faststart)로 바꿔 등록하고
    "H.265 영상 1개를 H.264로 변환해 등록했습니다" 안내를 띄웁니다. (원본 파일은 그대로 보관)
  - **이미 올려 둔 파일을 누를 때**: `20261220` 처럼 예전에 등록해 둔 H.265 파일은 [▶ 재생]을 누르는 순간
    백그라운드로 H.264 변환을 시작합니다. 송출창에는
    `지원하지 않는 코덱(H.265 등) 영상을 H.264(MP4)로 변환하고 있습니다… 37%` 안내가 나오고,
    변환이 끝나면 자동으로 재생됩니다. 라이브러리 주소도 변환본으로 바뀌어 다음부터는 바로 재생됩니다.
  - **혹시 판별을 피해간 영상**: 송출창이 "재생은 되는데 `videoWidth`가 0"을 감지하면
    서버에 `video.codec_check`를 보내 같은 변환을 시작합니다. 검은 화면 대신 안내 글이 뜹니다.
  - FFmpeg가 없거나 변환이 실패하면 검은 화면 대신 원인이 담긴 안내를 보여 줍니다.
- **자동재생 보강**: Edge 앱 창의 `--autoplay-policy=no-user-gesture-required` 유지 + 소리 재생이 막히면
  음소거로라도 화면을 먼저 띄우고 "🔇 소리를 켜려면 화면을 한 번 누르세요" 안내를 띄웁니다.
- **연결 대기 배지·SSE 보강**: `송출 서버 연결 대기 중 — 잠시만 기다려 주세요` 배지가 계속 떠 있던 문제를 막기 위해
  - SSE(`/api/events`)가 끊기면 1.2초 **폴링(`/api/state`)** 으로 자동 전환해 화면이 계속 갱신되고,
  - 4초 넘게 상태를 못 받을 때만 배지를 띄우며, 8초마다 SSE를 다시 붙입니다.
  - 서버도 SSE 연결이 길게 끊긴 채 남지 않도록 정리했습니다.

## 고친 것 ② — 🖥️ 검은 Cmd(콘솔) 창이 항상 떠 있던 문제

- PyInstaller 빌드를 `console=True` → **`console=False`(`--windowed`)** 로 바꿔 검은 콘솔 창이 아예 뜨지 않습니다.
- 콘솔이 없으면 `sys.stdout`/`sys.stderr`가 `None`이라 Flask/Werkzeug 로깅·`print`가 예외를 낼 수 있어,
  시작할 때 **`%APPDATA%\DeoksinPresenter\presenter.log`** 파일로 자동 연결합니다(2MB 넘으면 한 번 비움).
- Edge 앱 창 실행과 FFmpeg 실행은 `subprocess(... creationflags=CREATE_NO_WINDOW)` 로 띄워
  보조 프로그램이 실행될 때도 Cmd 창이 깜빡이지 않습니다.

## 고친 것 ③ — 🚪 컨트롤러 창을 닫으면 송출창도 함께 닫히고 프로그램이 완전히 종료

- 예전에는 컨트롤러 창을 닫아도 송출창과 Python 서버(콘솔)가 그대로 남아 따로 닫아야 했습니다.
- 이제 컨트롤러 창을 닫으면(`pagehide` → `app.controller_closed` 알림, 또는 SSE 연결 끊김)
  3초 뒤 프로그램이 **송출창에 종료를 알려 창을 스스로 닫게 하고**(`state.shutdown=true` → `window.close()`,
  닫히지 않으면 "프로그램이 종료되었습니다" 화면), 서버를 멈추고 프로세스를 끝냅니다.
- **새로고침(F5)** 은 곧바로 컨트롤러가 다시 붙어 종료 예약이 취소되므로 프로그램이 꺼지지 않습니다.
- 휴대폰 리모컨(`/remote`)은 컨트롤러가 열려 있는 동안 그대로 동작합니다.

## 🧪 검증 (Linux Chromium/Playwright, 실제 .mp4)
- `tests/test_v133.py` **11/11 통과**
  - H.264 영상: 송출창·미리보기 모두 `videoWidth>0`, `paused=false`, 연결 배지 없음, 콘솔 오류 0
  - Range `bytes=0-99` → **206** + `Content-Range: bytes 0-99/N` + `Accept-Ranges: bytes` + `Content-Type: video/mp4`
  - H.265(HEVC) 올리기 → `_h264.mp4` 자동 변환 → 재생 화면 표시
  - 기존에 올려 둔 H.265 `20261220_1.mp4` 재생 → 변환 중 안내 → 자동 변환 후 재생, 라이브러리 주소 갱신
  - `video.codec_check`(videoWidth 0) → 변환 시작 → 재생
  - `/api/events` 차단(SSE 불능) 상태에서도 폴링으로 대기화면·자막 정상 반영, 배지 사라짐
  - 컨트롤러 창 닫기 → 송출창 자동 닫힘 + 종료 훅 호출 + `shutdown=true`
  - 새로고침(재접속) → 종료 예약 취소
  - `--windowed`(stdout/stderr=None)에서 import·print·로그 파일 정상, spec `console=False`·`imageio_ffmpeg` 포함
- 기존 회귀: `tests/test_full_features.py`·`test_lyrics_nav.py`·`test_pptx_import.py`·`test_youtube_fix.py`·`test_youtube_browser.py` 통과,
  `tests/test_features.py` **70/70 · 콘솔 오류 0건**
- Windows 실기에서만 확인 가능: 콘솔 창 미표시 실행, Edge 앱 창 종료 흐름, 실제 교회 PC에서의 H.265 변환 속도
