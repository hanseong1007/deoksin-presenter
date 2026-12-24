/* 송출창 — 서버 상태(SSE)를 받아 화면에 그린다 */
(function () {
  const P = new URLSearchParams(location.search);
  const PREVIEW = P.get('preview') === '1';
  const $ = (id) => document.getElementById(id);
  const stage = $('stage');
  const layers = {
    standby: $('standbyLayer'), text: $('textLayer'), bible: $('bibleLayer'), slide: $('slideLayer'),
    image: $('imageLayer'), video: $('videoLayer'), youtube: $('ytLayer'),
    powerpoint: $('pptLayer'),
  };
  const videoEl = $('videoEl');
  const ytEl = $('ytEl');
  const audioEl = $('audioEl');
  let S = null;
  let hls = null;
  let textKey = '', slideKey = '', imageKey = '', ytKey = '', bibleKey = '';
  const loadedFonts = {};
  let ytLoadTimer = null;
  let ytWatchUrl = '';
  let ytFallbackKey = '';
  let ytFallbackBusy = false;
  let audioFade = null;
  let lastAudioVol = null;
  const videoNotice = $('videoNotice');
  let codecCheckedUrl = '';
  let videoLoadAt = 0;
  let forcedMuted = false;
  let shutdownSeen = false;

  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function setScale() {
    document.documentElement.style.setProperty('--s', (window.innerHeight / 1080).toFixed(4));
  }
  setScale();
  window.addEventListener('resize', () => {
    setScale();
    fitSlide();
    if (S && (S.screen === 'text' || S.screen === 'blank')) paintText(S);
    if (S && S.screen === 'bible') paintBible(S, false);
  });

  if (PREVIEW) document.body.classList.add('preview');
  else {
    setTimeout(() => { $('hintBadge').classList.add('on'); }, 600);
    setTimeout(() => { $('hintBadge').classList.remove('on'); }, 5000);
  }

  function only(name) {
    Object.keys(layers).forEach((k) => {
      if (layers[k]) layers[k].classList.toggle('on', k === name);
    });
  }

  // ------------------------------------------------------------ 시계
  function tickClock() {
    const d = new Date();
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    $('sbClock').textContent = hh + ':' + mm;
  }
  setInterval(tickClock, 5000); tickClock();

  // ------------------------------------------------------------ 자막
  function paintText(s) {
    const st = s.style || {};
    const layer = $('textLayer');
    const box = $('textBox');
    layer.style.background = st.bg || '#000';
    layer.style.fontFamily = '"' + (st.font || 'Malgun Gothic') + '","맑은 고딕","Noto Sans KR",sans-serif';
    layer.classList.remove('pos-top', 'pos-middle', 'pos-bottom');
    layer.classList.add('pos-' + (st.valign || 'bottom'));
    box.style.textAlign = st.align || 'center';
    const bgImg = $('textBgImg');
    if (st.bg_image) { bgImg.src = st.bg_image; bgImg.classList.add('on'); }
    else { bgImg.classList.remove('on'); bgImg.removeAttribute('src'); }
    const dim = $('textBgDim');
    dim.style.background = st.bg || '#000';
    dim.style.opacity = st.bg_image ? String(st.bg_dim == null ? 0.45 : st.bg_dim) : '0';

    box.style.setProperty('--fs', st.size || 64);
    box.style.setProperty('--col', st.color || '#fff');
    box.style.setProperty('--fw', st.bold ? '800' : '500');
    box.style.setProperty('--fst', st.italic ? 'italic' : 'normal');
    box.style.setProperty('--ow', st.outline ? (st.outline_width == null ? 3 : st.outline_width) : 0);
    box.style.setProperty('--ocol', st.outline_color || '#000');
    box.style.setProperty('--lh', st.line_height || 1.3);
    box.style.setProperty('--ls', st.letter_spacing || 0);
    box.style.setProperty('--title-size', st.title_size || 30);
    box.style.setProperty('--title-color', st.title_color || '#ffc247');
    box.style.setProperty('--footer-size', st.footer_size || 26);

    const title = $('textTitle');
    const titleShow = st.title_show !== false && (s.text && s.text.title);
    title.style.display = titleShow ? '' : 'none';
    title.textContent = (s.text && s.text.title) || '';

    const stanza = $('textStanza');
    const stanzaText = (s.text && s.text.stanza) || '';
    stanza.textContent = stanzaText;
    stanza.classList.toggle('on', !!stanzaText);

    const lines = $('textLines');
    lines.innerHTML = '';
    lines.classList.toggle('no-outline', !st.outline);
    lines.classList.toggle('no-shadow', !st.shadow);
    ((s.text && s.text.lines) || ['']).forEach((ln) => {
      const d = document.createElement('div');
      d.className = 'ln';
      d.textContent = ln;
      lines.appendChild(d);
    });
    const foot = $('textFooter');
    const ftext = (s.text && s.text.footer) || '';
    foot.style.display = ftext ? '' : 'none';
    foot.textContent = ftext;

    autoFitText(st);
  }

  function autoFitText(st) {
    const box = $('textBox');
    const lines = $('textLines');
    const title = $('textTitle');
    const foot = $('textFooter');
    const cs = getComputedStyle(box);
    const padTop = parseFloat(cs.paddingTop) || 0;
    const padBottom = parseFloat(cs.paddingBottom) || 0;
    if (box.clientHeight <= padTop + padBottom) return;
    const base = Number(st.size || 64);
    let fs = base;
    const fits = () => {
      const br = box.getBoundingClientRect();
      const top = br.top + padTop - 2;
      const bottom = br.bottom - padBottom + 2;
      let minTop = Infinity, maxBottom = -Infinity;
      const collect = (el) => {
        if (!el || el.style.display === 'none' || !el.offsetHeight) return;
        const r = el.getBoundingClientRect();
        minTop = Math.min(minTop, r.top);
        maxBottom = Math.max(maxBottom, r.bottom);
      };
      collect(title);
      collect($('textStanza'));
      collect(lines);
      collect(foot);
      if (!isFinite(minTop)) return true;
      return minTop >= top && maxBottom <= bottom;
    };
    box.style.setProperty('--fs', fs);
    let guard = 0;
    while (guard++ < 80 && fs > base * 0.3 && !fits()) {
      fs *= 0.94;
      box.style.setProperty('--fs', fs);
    }
  }

  // ------------------------------------------------------------ 성경
  function hexToRgba(hex, alpha) {
    let s = String(hex || '#000000').trim().replace('#', '');
    if (s.length === 3) s = s.split('').map((c) => c + c).join('');
    if (s.length !== 6 || /[^0-9a-f]/i.test(s)) s = '000000';
    const r = parseInt(s.slice(0, 2), 16), g = parseInt(s.slice(2, 4), 16), b = parseInt(s.slice(4, 6), 16);
    const a = Math.max(0, Math.min(1, alpha == null ? 0.45 : alpha));
    return 'rgba(' + r + ',' + g + ',' + b + ',' + a + ')';
  }
  function ensureBibleFont(st) {
    if (!st || !st.font_url || !st.font || loadedFonts[st.font]) return;
    loadedFonts[st.font] = true;
    try {
      const ff = new FontFace(st.font, 'url("' + st.font_url + '")');
      ff.load().then((f) => document.fonts.add(f)).catch(() => {});
    } catch (e) {}
  }
  function paintBible(s, animate) {
    const b = (s && s.bible) || {};
    if (!b.style) return;
    const st = b.style;
    const layer = $('bibleLayer');
    const box = $('bibleBox');
    const card = $('bibleCard');
    layer.style.fontFamily = '"' + (st.font || 'Malgun Gothic') + '","맑은 고딕","Noto Sans KR",sans-serif';
    ensureBibleFont(st);
    // 배경
    const bg = $('bibleBg'), dim = $('bibleBgDim');
    if (st.bg_type === 'image' && st.bg_image) {
      bg.style.background = (st.bg || '#000') + ' url("' + st.bg_image + '") center/cover no-repeat';
      dim.style.opacity = String(st.bg_dim == null ? 0.5 : st.bg_dim);
    } else if (st.bg_type === 'gradient' && st.bg_gradient) {
      bg.style.background = st.bg_gradient;
      dim.style.opacity = '0';
    } else {
      bg.style.background = st.bg || '#0b1020';
      dim.style.opacity = '0';
    }
    // 라벨·제목·본문
    const pl = $('biblePrimaryLabel'), cl = $('bibleCompareLabel');
    pl.textContent = b.primary_label || '';
    pl.style.display = b.primary_label ? '' : 'none';
    cl.textContent = b.compare_label || '';
    cl.style.display = b.compare_label ? '' : 'none';
    const title = $('bibleTitle');
    title.textContent = b.title || '';
    title.style.display = b.title ? '' : 'none';
    const lines = $('bibleLines');
    lines.innerHTML = '';
    (b.lines || ['']).forEach((t) => {
      const d = document.createElement('div');
      d.className = 'ln';
      d.textContent = t;
      lines.appendChild(d);
    });
    const cmode = b.compare_mode || 'none';
    layer.classList.toggle('cmp-horizontal', cmode === 'horizontal');
    layer.classList.toggle('cmp-vertical', cmode === 'vertical');
    const cmp = $('bibleCompareBlock'), cmpLines = $('bibleCompareLines');
    cmp.style.display = cmode === 'none' ? 'none' : '';
    cmpLines.innerHTML = '';
    if (cmode !== 'none') {
      (b.compare_lines || ['—']).forEach((t) => {
        const d = document.createElement('div');
        d.className = 'ln';
        d.textContent = t;
        cmpLines.appendChild(d);
      });
    }
    // 스타일 변수
    const align = st.align || 'center';
    const x = Number(st.x == null ? 6 : st.x);
    const y = Number(st.y == null ? 50 : st.y);
    const w = Math.max(10, Math.min(Number(st.width == null ? 88 : st.width), 100 - x - 0.5));
    box.style.left = x + '%';
    box.style.width = w + '%';
    box.style.top = y + '%';
    layer.style.textAlign = align;
    card.style.alignItems = align === 'left' ? 'flex-start' : align === 'right' ? 'flex-end' : 'center';
    layer.style.setProperty('--bb-color', st.color || '#ffffff');
    layer.style.setProperty('--bb-title-color', st.title_color || '#ffd166');
    layer.style.setProperty('--bb-lh', String(st.line_height == null ? 1.35 : st.line_height));
    layer.style.setProperty('--bb-ls', String(st.letter_spacing == null ? 0 : st.letter_spacing));
    layer.style.setProperty('--bb-ow', String(st.outline ? (st.outline_width == null ? 2.5 : st.outline_width) : 0));
    layer.style.setProperty('--bb-ocol', st.outline_color || '#000000');
    layer.style.setProperty('--bb-weight', st.bold ? '800' : '500');
    layer.style.setProperty('--bb-title-weight', st.title_bold === false ? '600' : '800');
    layer.style.setProperty('--bb-cmp-color', st.compare_color || '#cfe0ff');
    layer.style.setProperty('--bb-cmp-scale', String(st.compare_scale == null ? 0.86 : st.compare_scale));
    layer.classList.toggle('has-shadow', st.shadow !== false);
    layer.classList.toggle('no-shadow', st.shadow === false);
    const px = (v) => 'calc(' + Number(v || 0) + ' * 1px * var(--s))';
    card.style.padding = px(st.pad_top) + ' ' + px(st.pad_right) + ' ' + px(st.pad_bottom) + ' ' + px(st.pad_left);
    card.style.borderRadius = px(st.bg_box_radius);
    card.classList.toggle('card-on', !!st.bg_box);
    if (st.bg_box) {
      card.style.background = hexToRgba(st.bg_box_color || '#000000', st.bg_box_opacity == null ? 0.45 : st.bg_box_opacity);
      const blur = 'blur(calc(' + Number(st.bg_box_blur == null ? 14 : st.bg_box_blur) + ' * 1px * var(--s)))';
      card.style.backdropFilter = blur;
      card.style.webkitBackdropFilter = blur;
    } else {
      card.style.background = 'transparent';
      card.style.backdropFilter = 'none';
      card.style.webkitBackdropFilter = 'none';
    }
    // 자동 크기 맞춤 — 영역(y% ~ 97%) 안에 들어오도록 글자 크기를 줄인다
    const baseSize = Number(st.body_size || 54);
    const baseTitle = Number(st.title_size || 34);
    const bottomMargin = 3;
    const maxH = Math.max(40, window.innerHeight * (1 - y / 100 - bottomMargin / 100));
    let k = 1;
    const applyK = () => {
      layer.style.setProperty('--bb-size', String(baseSize * k));
      layer.style.setProperty('--bb-title-size', String(baseTitle * Math.max(0.82, k)));
    };
    applyK();
    let guard = 0;
    while (guard++ < 45 && k > 0.34) {
      const r = box.getBoundingClientRect();
      if (r.height <= maxH && r.width <= window.innerWidth * 0.99) break;
      k *= 0.94;
      applyK();
    }
    const hPct = (box.getBoundingClientRect().height / Math.max(1, window.innerHeight)) * 100;
    const regionBottom = 100 - bottomMargin;
    let topPct = y;
    if (st.valign === 'middle') topPct = y + Math.max(0, (regionBottom - y - hPct) / 2);
    else if (st.valign === 'bottom') topPct = Math.max(y, regionBottom - hPct);
    box.style.top = topPct + '%';
    if (animate !== false) {
      layer.classList.remove('animate');
      void layer.offsetWidth;
      layer.classList.add('animate');
    }
  }

  // ------------------------------------------------------------ 슬라이드
  function fitSlide() {
    if (!S || !S.slide || !S.slide.slide) return;
    const info = S.slide;
    const w = info.w || 12192000, h = info.h || 6858000;
    const ar = w / h;
    const vw = window.innerWidth, vh = window.innerHeight;
    let sw = vw, sh = sw / ar;
    if (sh > vh) { sh = vh; sw = sh * ar; }
    const box = $('slideBox');
    box.style.width = Math.floor(sw) + 'px';
    box.style.height = Math.floor(sh) + 'px';
    window.renderSlide(box, info.slide, { width: w, height: h }, { step: info.step });
  }

  // ------------------------------------------------------------ 영상/소리
  function showVideoNotice(html) {
    if (!videoNotice) return;
    if (videoNotice.dataset.html !== html) {
      videoNotice.dataset.html = html;
      videoNotice.innerHTML = html;
    }
    videoNotice.classList.add('on');
  }
  function hideVideoNotice() {
    if (!videoNotice) return;
    videoNotice.classList.remove('on');
    videoNotice.dataset.html = '';
  }
  // 변환 중·재생 오류·화면 없는 코덱(소리만 나옴)을 검은 화면 대신 글로 알려 준다
  function paintVideoNotice() {
    if (!S) { hideVideoNotice(); return; }
    const v = S.video || {};
    if (S.screen !== 'video' || !v.url) { hideVideoNotice(); return; }
    if (v.converting) {
      const pct = v.convert_pct || 0;
      showVideoNotice('<div class="vicon">🎞️</div><div>지원하지 않는 코덱(H.265 등) 영상을<br><b>H.264(MP4)</b>로 변환하고 있습니다…</div>' +
        '<div class="vsub">잠시만 기다려 주세요' + (pct > 0 ? ' · ' + pct + '%' : '') + '</div>');
      return;
    }
    if (v.error) {
      showVideoNotice('<div class="vicon">⚠️</div><div>' + escapeHtml(v.error) + '</div>');
      return;
    }
    if (videoEl.videoWidth > 0) { hideVideoNotice(); return; }
    if (codecCheckedUrl === v.url) {
      showVideoNotice('<div class="vicon">🎞️</div><div>영상 화면을 표시할 수 없는 코덱입니다.<br>H.264(MP4)로 변환을 준비하고 있습니다…</div>');
    } else {
      hideVideoNotice();
    }
  }

  function showMuteNote() {
    const n = $('muteNote');
    if (n && !PREVIEW) n.classList.add('on');
  }

  function failVideo() {
    const v = (S && S.video) || {};
    if (!S || S.screen !== 'video' || !v.url) return;
    const code = (videoEl.error && videoEl.error.code) || 0;
    if (codecCheckedUrl !== v.url) {
      codecCheckedUrl = v.url;
      if (!PREVIEW) send('video.codec_check', { url: v.url, video_width: 0, error_code: code });
      showVideoNotice('<div class="vicon">⚠️</div><div>이 동영상을 재생하지 못했습니다.<br>코덱을 확인하고 있습니다…</div>');
    }
  }

  // 재생은 되는데 화면이 검정이면 videoWidth가 0이다(H.265/HEVC 등) → 서버에 변환 요청
  function checkVideoFrame() {
    if (!S || S.screen !== 'video') return;
    const v = S.video || {};
    if (!v.url || v.converting || v.error) return;
    if (videoEl.dataset.url !== v.url) return;
    if (videoEl.videoWidth > 0) {
      if (codecCheckedUrl === v.url) codecCheckedUrl = '';
      hideVideoNotice();
      return;
    }
    paintVideoNotice();
    if (videoEl.readyState >= 2 && !videoEl.error && codecCheckedUrl !== v.url &&
        Date.now() - videoLoadAt > 1500) {
      codecCheckedUrl = v.url;
      if (!PREVIEW) send('video.codec_check', { url: v.url, video_width: 0 });
      showVideoNotice('<div class="vicon">🎞️</div><div>영상 화면을 표시할 수 없는 코덱입니다.<br>H.264(MP4)로 변환을 준비하고 있습니다…</div>');
    }
  }
  setInterval(checkVideoFrame, 700);

  function syncVideo(v) {
    if (!v || !v.url) {
      if (videoEl.dataset.url) {
        videoEl.pause(); videoEl.removeAttribute('src'); videoEl.load(); videoEl.dataset.url = '';
      }
      hideVideoNotice();
      return;
    }
    if (v.converting) {  // 변환 중에는 재생 안 되는 원본을 불러오지 않고 안내를 보여 준다
      if (!videoEl.paused) videoEl.pause();
      paintVideoNotice();
      return;
    }
    if (videoEl.dataset.url !== v.url) {
      videoEl.dataset.url = v.url;
      videoEl.src = v.url;
      videoEl.load();
      videoLoadAt = Date.now();
      codecCheckedUrl = '';
      forcedMuted = false;
      const mn = $('muteNote'); if (mn) mn.classList.remove('on');
    }
    videoEl.volume = v.volume == null ? 0.9 : v.volume;
    videoEl.muted = PREVIEW ? true : (!!v.muted || forcedMuted);
    videoEl.loop = !!v.repeat;
    if (videoEl.dataset.seekId !== String(v.seek_id)) {
      videoEl.dataset.seekId = String(v.seek_id);
      if (v.seek_id > 0 && v.seek > 0 && Math.abs(videoEl.currentTime - v.seek) > 0.4) {
        try { videoEl.currentTime = v.seek; } catch (e) {}
      }
    }
    if (S.screen !== 'video') {
      if (!videoEl.paused) videoEl.pause();
      paintVideoNotice();
      return;
    }
    if (v.playing && videoEl.paused) {
      if (videoEl.error) {
        failVideo();
      } else {
        const pr = videoEl.play();
        if (pr && pr.catch) pr.catch((err) => {
          // 자동재생 정책으로 소리 있는 재생이 막히면 음소거로라도 화면을 먼저 띄운다
          if (!PREVIEW && err && err.name === 'NotAllowedError' && !videoEl.muted) {
            forcedMuted = true;
            videoEl.muted = true;
            videoEl.play().catch(() => needTap());
            showMuteNote();
          } else if (!err || err.name !== 'AbortError') {
            needTap();
          }
        });
      }
    } else if (!v.playing && !videoEl.paused) {
      videoEl.pause();
    }
    paintVideoNotice();
  }

  function fadeAudio(to, ms, done) {
    if (audioFade) cancelAnimationFrame(audioFade);
    const from = audioEl.volume;
    const start = performance.now();
    ms = PREVIEW ? 0 : (ms || 0);
    if (!ms) { audioEl.volume = to; if (done) done(); return; }
    function step(t) {
      const k = Math.min(1, Math.max(0, (t - start) / ms));
      audioEl.volume = Math.min(1, Math.max(0, from + (to - from) * k));
      if (k < 1) audioFade = requestAnimationFrame(step);
      else if (done) done();
    }
    audioFade = requestAnimationFrame(step);
  }

  function syncAudio(a) {
    if (!a) return;
    if (PREVIEW) { audioEl.muted = true; }
    if (a.url && audioEl.dataset.url !== a.url) {
      audioEl.dataset.url = a.url;
      audioEl.src = a.url;
      audioEl.load();
      audioEl.volume = 0;
      lastAudioVol = null;
      if (a.playing && !PREVIEW) audioEl.play().catch(() => {});
      if (!PREVIEW) fadeAudio(a.volume == null ? 0.8 : a.volume, a.fade_ms);
    }
    if (audioEl.dataset.seekId !== String(a.seek_id)) {
      audioEl.dataset.seekId = String(a.seek_id);
      if (a.seek_id > 0 && a.seek > 0 && Math.abs(audioEl.currentTime - a.seek) > 0.4) {
        try { audioEl.currentTime = a.seek; } catch (e) {}
      }
    }
    audioEl.loop = a.repeat === 'one';
    if (PREVIEW) { if (!audioEl.paused) audioEl.pause(); return; }
    if (a.playing && audioEl.paused) {
      audioEl.volume = a.fade_ms ? 0 : (a.volume == null ? 0.8 : a.volume);
      audioEl.play().then(() => fadeAudio(a.volume == null ? 0.8 : a.volume, a.fade_ms))
        .catch(() => needTap());
    } else if (!a.playing && !audioEl.paused) {
      fadeAudio(0, a.fade_ms, () => audioEl.pause());
    } else if (a.playing && !audioEl.paused) {
      const target = a.volume == null ? 0.8 : a.volume;
      if (lastAudioVol === null || Math.abs(target - lastAudioVol) > 0.01) {
        lastAudioVol = target;
        fadeAudio(target, Math.min(200, a.fade_ms || 0));
      }
    }
  }

  function clearYtWatch() {
    if (ytLoadTimer) { clearTimeout(ytLoadTimer); ytLoadTimer = null; }
    ytWatchUrl = '';
  }

  function hideYtPoster() {
    clearYtWatch();
    $('ytPoster').classList.remove('on');
  }

  // 직접 스트림이 실패하거나 10초 안에 재생되지 않으면 유튜브 기본(임베드) 재생으로 자동 전환
  function requestYtFallback(reason) {
    if (!S || !S.yt || S.yt.kind === 'embed' || !S.yt.play_url) return;
    if (ytFallbackBusy || ytFallbackKey === S.yt.play_url) return;
    ytFallbackKey = S.yt.play_url;
    ytFallbackBusy = true;
    $('ytPosterTitle').textContent = '기본 재생으로 전환 중...';
    $('ytPoster').classList.add('on');
    fetch('/api/do', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'yt.fallback_embed' }),
    }).then((r) => r.json()).then((j) => {
      ytFallbackBusy = false;
      if (j && j.state) apply(j.state);
    }).catch(() => {
      ytFallbackBusy = false;
      if (S && S.yt) $('ytPosterTitle').textContent = '재생 오류 — 컨트롤러의 [기본 재생으로 전환]을 눌러 주세요';
    });
  }

  function armYtWatch(url) {
    if (!url || (ytLoadTimer && ytWatchUrl === url)) return;
    clearYtWatch();
    ytWatchUrl = url;
    ytLoadTimer = setTimeout(() => {
      ytLoadTimer = null;
      if (!S || S.screen !== 'youtube' || !S.yt || S.yt.kind === 'embed') return;
      if (S.yt.play_url !== url || !S.yt.playing) return;
      // 10초 동안 readyState < 2 이거나 멈춰 있으면(네트워크 정체 포함) 폴백
      if (ytEl.readyState < 2 || ytEl.paused || ytEl.error) requestYtFallback('timeout');
    }, 10000);
  }

  function detachYt() {
    clearYtWatch();
    if (hls) { try { hls.destroy(); } catch (e) {} hls = null; }
    try { ytEl.pause(); } catch (e) {}
    ytEl.removeAttribute('src');
    ytEl.load();
    ytEl.dataset.url = '';
  }

  let embedPlaying = null;
  function embedCmd(func) {
    const f = $('ytEmbed');
    if (!f || !f.contentWindow) return;
    f.contentWindow.postMessage(JSON.stringify({ event: 'command', func: func, args: [] }), '*');
  }

  function syncYt(y) {
    const poster = $('ytPoster');
    const embed = $('ytEmbed');
    if (!y || !y.play_url) {
      detachYt();
      ytFallbackKey = '';
      poster.classList.remove('on');
      $('ytPosterTitle').textContent = '유튜브 재생 준비 중';
      embed.classList.remove('on');
      embed.removeAttribute('src');
      embedPlaying = null;
      return;
    }
    if (y.kind === 'embed') {
      detachYt();
      ytFallbackKey = '';
      if (embed.getAttribute('src') !== y.play_url) {
        embed.src = y.play_url;
        embedPlaying = null;
      }
      embed.classList.add('on');
      poster.classList.remove('on');
      if (S.screen !== 'youtube') {
        if (embedPlaying !== false) { embedCmd('pauseVideo'); embedPlaying = false; }
      } else if (y.playing !== embedPlaying) {
        embedCmd(y.playing ? 'playVideo' : 'pauseVideo');
        embedPlaying = y.playing;
      }
      return;
    }
    embed.classList.remove('on');
    if (embed.getAttribute('src')) embed.removeAttribute('src');
    embedPlaying = null;

    // 미리보기·송출창 모두 포스터에 제목과 썸네일을 표시한다
    $('ytPosterTitle').textContent = y.title || '유튜브 재생 준비 중';
    const thumb = $('ytThumb');
    if (y.thumb) { thumb.src = y.thumb; thumb.style.display = ''; }
    else { thumb.removeAttribute('src'); thumb.style.display = 'none'; }

    if (PREVIEW) {
      // 미리보기에서는 스트림을 두 번 받지 않도록 썸네일만 보여준다
      if (ytKey !== y.play_url) { ytKey = y.play_url; detachYt(); }
      poster.classList.add('on');
      return;
    }
    if (ytEl.dataset.url !== y.play_url) {
      detachYt();
      ytFallbackKey = '';
      ytEl.dataset.url = y.play_url;
      ytKey = y.play_url;
      if (y.kind === 'hls' && window.Hls && window.Hls.isSupported()) {
        hls = new window.Hls({ lowLatencyMode: true, backBufferLength: 30 });
        hls.loadSource(y.play_url);
        hls.attachMedia(ytEl);
        hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
          if (S && S.yt && S.yt.playing) ytEl.play().catch(() => needTap());
        });
        hls.on(window.Hls.Events.ERROR, (evt, data) => {
          if (data && data.fatal) requestYtFallback('hls-error');
        });
      } else {
        ytEl.src = y.play_url;
        ytEl.load();
      }
      poster.classList.add('on');
    }
    ytEl.volume = y.volume == null ? 0.9 : y.volume;
    if (S.screen !== 'youtube') { if (!ytEl.paused) ytEl.pause(); return; }
    if (y.playing) {
      if (ytEl.paused) ytEl.play().then(() => hideYtPoster()).catch(() => needTap());
      if (ytEl.readyState >= 2 && !ytEl.paused) hideYtPoster();
      else armYtWatch(y.play_url);
    } else {
      if (ytEl.paused) clearYtWatch();
      else ytEl.pause();
    }
  }

  // ------------------------------------------------------------ 전체 상태
  function doShutdownClose() {
    if (shutdownSeen) return;
    shutdownSeen = true;
    try { if (sse) sse.close(); } catch (e) {}
    stopPolling();
    try { window.close(); } catch (e) {}
    setTimeout(() => {
      const ov = $('shutdownOverlay');
      if (ov) ov.classList.add('on');
    }, 900);
  }

  function apply(state) {
    S = state;
    if (state && state.shutdown) {
      doShutdownClose();
      return;
    }
    const screen = state.screen;

    // 대기화면 문구
    const sb = state.standby || {};
    $('sbName').textContent = sb.title || '덕신교회';
    $('sbSub').textContent = sb.sub || '';
    $('sbNote').textContent = sb.note || '';
    $('standbyLayer').style.background = sb.bg || '';
    const logo = $('standbyLogo');
    if (sb.logo) { logo.src = sb.logo; logo.classList.add('on'); } else logo.classList.remove('on');

    if (screen === 'standby') only('standby');
    else if (screen === 'text' || screen === 'blank') {
      only('text');
      $('textLayer').classList.toggle('blank', screen === 'blank');
      const key = JSON.stringify([state.text, state.style]);
      if (key !== textKey) { textKey = key; paintText(state); }
    } else if (screen === 'slide') {
      only('slide');
      const key = JSON.stringify([state.slide.deck_id, state.slide.index, state.slide.step, state.slide.slide]);
      if (key !== slideKey) {
        slideKey = key;
        if (state.slide && state.slide.slide) fitSlide();
      }
    } else if (screen === 'bible') {
      only('bible');
      const key = JSON.stringify(state.bible || {});
      if (key !== bibleKey) { bibleKey = key; paintBible(state); }
    } else if (screen === 'image') {
      only('image');
      const url = (state.image && state.image.url) || '';
      if (url && imageKey !== url) { imageKey = url; $('imageEl').src = url; }
    } else if (screen === 'video') only('video');
    else if (screen === 'youtube') only('youtube');
    else if (screen === 'powerpoint') only('powerpoint');
    else only(null);

    if (screen !== 'video') { if (!videoEl.paused) videoEl.pause(); }
    if (screen !== 'youtube') { if (!ytEl.paused) ytEl.pause(); }

    syncVideo(state.video);
    syncAudio(state.audio);
    syncYt(state.yt);

    const pptActive = !!(state.ppt && state.ppt.active);
    $('blackLayer').classList.toggle('on', !!state.black && !pptActive);

    // 슬라이드에 들어 있는 소리(배경음악·효과음)
    const sa = $('slideAudio');
    const sl = state.slide || {};
    const wantAudio = screen === 'slide' && sl.slide_audio !== false &&
      sl.slide && sl.slide.audio && sl.slide.audio.url;
    if (wantAudio && sa.dataset.url !== sl.slide.audio.url) {
      sa.dataset.url = sl.slide.audio.url;
      sa.src = sl.slide.audio.url;
      sa.currentTime = 0;
      if (PREVIEW) sa.muted = true;
      sa.play().catch(() => needTap());
    } else if (!wantAudio && sa.dataset.url) {
      sa.pause();
      sa.removeAttribute('src');
      sa.dataset.url = '';
    }
  }

  // ------------------------------------------------------------ 서버 연결
  // SSE가 끊겨도 1.2초 폴링으로 상태를 계속 받아 화면이 멈추지 않게 한다.
  // 4초 넘게 상태를 못 받을 때만 "연결 대기" 배지를 띄운다.
  let sse = null;
  let sseHealthy = false;
  let lastAlive = Date.now();
  let lastReconnect = Date.now();
  let pollTimer = null;

  function setConnBadge(on) {
    const b = $('connBadge');
    if (b) b.classList.toggle('on', !!on);
  }
  function markAlive() {
    lastAlive = Date.now();
    setConnBadge(false);
  }
  async function pollState() {
    try {
      const r = await fetch('/api/state', { cache: 'no-store' });
      if (!r.ok) return;
      const st = await r.json();
      markAlive();
      if (st && st.shutdown) { doShutdownClose(); return; }
      if (st && (!S || (st.rev || 0) >= (S.rev || 0))) apply(st);
    } catch (e) {}
  }
  function startPolling() {
    if (pollTimer) return;
    pollState();
    pollTimer = setInterval(pollState, 1200);
  }
  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }
  function connect() {
    try { if (sse) sse.close(); } catch (e) {}
    sse = new EventSource('/api/events?role=' + (PREVIEW ? 'preview' : 'output'));
    sse.onopen = () => { sseHealthy = true; markAlive(); };
    sse.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'state') {
          sseHealthy = true;
          markAlive();
          stopPolling();
          apply(msg.state);
        }
      } catch (e) {}
    };
    sse.onerror = () => {
      sseHealthy = false;
      startPolling();  // 연결이 끊겨도 폴링으로 계속 받아온다
    };
  }
  connect();
  setInterval(() => {
    const age = Date.now() - lastAlive;
    if (age > 4000) {
      setConnBadge(true);
      startPolling();
    }
    if (!sseHealthy && !shutdownSeen && Date.now() - lastReconnect > 8000) {
      lastReconnect = Date.now();
      connect();
    }
  }, 1000);

  // ------------------------------------------------------------ 진행 상황 알림
  let lastPost = 0;
  setInterval(() => {
    if (!S) return;
    const now = Date.now();
    if (now - lastPost < 2000) return;
    if (S.screen === 'audio' ) return;
    const a = S.audio || {}, v = S.video || {};
    const need = (a.playing && audioEl.duration) || (v.playing && videoEl.duration);
    if (!need) return;
    lastPost = now;
    fetch('/api/do', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        action: 'media.progress',
        audio_time: audioEl.currentTime || 0, audio_duration: audioEl.duration || 0,
        video_time: videoEl.currentTime || 0, video_duration: videoEl.duration || 0,
      }),
    }).catch(() => {});
  }, 2000);

  audioEl.addEventListener('ended', () => {
    if (!S) return;
    if (S.audio && S.audio.repeat === 'all') send('audio.next');
    else send('audio.pause');
  });
  videoEl.addEventListener('ended', () => {
    if (videoEl.loop) return;
    send('video.pause');
  });
  videoEl.addEventListener('loadedmetadata', () => checkVideoFrame());
  videoEl.addEventListener('loadeddata', () => checkVideoFrame());
  videoEl.addEventListener('resize', () => checkVideoFrame());
  videoEl.addEventListener('error', () => { failVideo(); });
  document.addEventListener('pointerdown', () => {
    if (!forcedMuted) return;
    forcedMuted = false;
    const mn = $('muteNote'); if (mn) mn.classList.remove('on');
    videoEl.muted = !!(S && S.video && S.video.muted);
    if (S && S.screen === 'video' && S.video && S.video.playing) videoEl.play().catch(() => {});
  });
  ytEl.addEventListener('playing', () => { hideYtPoster(); });
  ytEl.addEventListener('canplay', () => {
    if (S && S.screen === 'youtube' && S.yt && S.yt.playing) hideYtPoster();
  });
  ytEl.addEventListener('waiting', () => {
    if (S && S.yt && S.yt.is_live) hideYtPoster();
  });
  ytEl.addEventListener('error', () => {
    if (!S || S.screen !== 'youtube' || !S.yt || S.yt.kind === 'embed' || !S.yt.play_url) return;
    if (ytEl.dataset.url !== S.yt.play_url) return;
    if (!ytEl.currentSrc && !ytEl.getAttribute('src')) return;  // 빈 src 정리 중 생기는 오류는 무시
    requestYtFallback('error');
  });

  function needTap() {
    if (PREVIEW) return;
    $('tapHint').classList.add('on');
  }
  $('tapHint').addEventListener('click', () => {
    $('tapHint').classList.remove('on');
    if (S) {
      if (S.audio && S.audio.playing) audioEl.play().catch(() => {});
      if (S.screen === 'video' && S.video && S.video.playing) videoEl.play().catch(() => {});
      if (S.screen === 'youtube' && S.yt && S.yt.playing) ytEl.play().catch(() => {});
    }
  });

  function send(action, extra) {
    fetch('/api/do', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ action: action }, extra || {})),
    }).catch(() => {});
  }

  // ------------------------------------------------------------ 전체화면
  function toggleFs() {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
    else document.exitFullscreen().catch(() => {});
  }
  document.addEventListener('fullscreenchange', () => {
    document.body.classList.toggle('fs', !!document.fullscreenElement);
  });
  document.addEventListener('keydown', (e) => {
    if (PREVIEW && (e.key === 'PageDown' || e.key === 'PageUp')) {
      e.preventDefault();
      window.parent.postMessage({ type: 'presenter-key', key: e.key }, location.origin);
      return;
    }
    if (e.key === 'f' || e.key === 'F') toggleFs();
  });
  stage.addEventListener('dblclick', toggleFs);

  // 마우스가 움직이면 잠깐 커서 보이기
  let cursorTimer = null;
  window.addEventListener('mousemove', () => {
    document.body.style.cursor = 'default';
    clearTimeout(cursorTimer);
    cursorTimer = setTimeout(() => {
      if (document.fullscreenElement) document.body.style.cursor = 'none';
    }, 2000);
  });
})();
