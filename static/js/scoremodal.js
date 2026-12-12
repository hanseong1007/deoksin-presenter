/* 🎼 악보→PPT — 악보 사진·PDF를 단(줄)과 마디로 나눠 예배 배경 위 16:9 슬라이드로 만들고
   발표 덱으로 등록한다. 슬라이드 그리기는 static/js/scorecore.js 가 맡는다. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var C = window.ScoreCore;

  var S = {
    pages: [], idx: 0, slides: [], cur: 0, theme: 'sunset', units: '2', pad: 4, wash: 78,
    bars: '2', verse: 'all', lyricScale: 100, lyricBold: false,
    zoomW: 100, zoomH: 100, offX: 0, offY: 0,
    busy: false, timer: null, ready: false
  };

  function toast(msg, kind) {
    var host = $('toasts');
    if (!host) return;
    var t = document.createElement('div');
    t.className = 'toast ' + (kind || '');
    t.textContent = msg;
    host.appendChild(t);
    setTimeout(function () { t.style.opacity = '0'; t.style.transition = 'opacity .3s'; }, 2400);
    setTimeout(function () { t.remove(); }, 2800);
  }

  function opts() {
    return {
      title: ($('smTitle').value || '').trim(),
      titleOn: true,
      theme: S.theme,
      units: S.units,
      pad: S.pad,
      wash: S.wash,
      num: false,
      verse: S.verse,
      lyricScale: S.lyricScale,
      lyricBold: S.lyricBold,
      zoomW: S.zoomW, zoomH: S.zoomH, offX: S.offX, offY: S.offY,
      total: S.slides.length
    };
  }

  function renderThemes() {
    var host = $('smThemes');
    host.innerHTML = '';
    Object.keys(C.THEMES).forEach(function (k) {
      var th = C.THEMES[k];
      var b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('data-th', k);
      if (k === S.theme) b.className = 'on';
      var style = th.bg ? 'background-image:url(/static/img/' + th.bg + ')' : 'background:' + (th.bgColor || '#eee');
      b.innerHTML = '<i style="' + style + '"></i><span>' + th.label + '</span>';
      b.addEventListener('click', function () {
        S.theme = k; renderThemes(); buildSlides(false);
      });
      host.appendChild(b);
    });
  }

  /* ── 원본 + 분할선 ─────────────────────────────────────── */
  function renderStage() {
    var host = $('smStage');
    if (!S.pages.length) {
      host.innerHTML = '<div class="smempty">악보 사진(JPG·PNG)이나 PDF를 올려 주세요</div>';
      $('smPages').innerHTML = '';
      $('smInfo').textContent = '0단';
      $('smLyrBox').innerHTML = '';
      return;
    }
    var p = S.pages[S.idx];
    host.innerHTML = '';
    var wrap = document.createElement('div');
    wrap.className = 'smimgwrap';
    var img = document.createElement('img');
    img.src = p.src;
    wrap.appendChild(img);
    host.appendChild(wrap);
    drawLines(wrap, p);
    wrap.addEventListener('click', function (e) {
      if (e.target.closest('.smline')) return;
      var r = wrap.getBoundingClientRect();
      var y = (e.clientY - r.top) / r.height;
      if (C.addLineAt(p, y) != null) afterSplit();
    });
    var tabs = $('smPages');
    tabs.innerHTML = '';
    S.pages.forEach(function (pg, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = i === S.idx ? 'on' : '';
      b.textContent = (i + 1) + '쪽';
      b.addEventListener('click', function () { S.idx = i; renderStage(); });
      tabs.appendChild(b);
    });
    segTag(p);
    renderLyricList(p);
    $('smVerseOfs').value = (p.verseOfs || 0) + 1;
  }

  function segTag(p) {
    var cuts = (p.linesV || []).length;
    $('smInfo').textContent = (S.idx + 1) + '쪽 · ' + (p.segs || []).length + '단' + (cuts ? ' · ' + (cuts + 1) + '조각' : '');
  }

  function drawLines(wrap, p) {
    var top = document.createElement('div');
    top.className = 'smline topcut';
    top.style.top = (C.topCutOf(p) * 100) + '%';
    top.innerHTML = '<span class="grip"></span><span class="n">위 자르기</span>';
    bindY(top.querySelector('.grip'), wrap, p, null);
    wrap.appendChild(top);

    (p.lines || []).forEach(function (y, i) {
      var line = document.createElement('div');
      line.className = 'smline';
      line.style.top = (y * 100) + '%';
      line.innerHTML = '<span class="grip"></span><button class="kill" type="button">✕</button>';
      line.querySelector('.kill').addEventListener('click', function (e) {
        e.stopPropagation();
        C.removeLine(p, i);
        afterSplit();
      });
      bindY(line.querySelector('.grip'), wrap, p, i);
      wrap.appendChild(line);
    });

    (p.linesV || []).forEach(function (x, i) {
      var line = document.createElement('div');
      line.className = 'smline v';
      line.style.left = (x * 100) + '%';
      line.innerHTML = '<span class="vgrip"></span><button class="kill" type="button">✕</button>';
      line.querySelector('.kill').addEventListener('click', function (e) {
        e.stopPropagation();
        C.removeLineV(p, i);
        afterSplit();
      });
      bindX(line.querySelector('.vgrip'), wrap, p, i);
      wrap.appendChild(line);
    });
  }

  function bindY(grip, wrap, p, i) {
    var dragging = false;
    grip.addEventListener('pointerdown', function (e) { dragging = true; grip.setPointerCapture(e.pointerId); e.preventDefault(); });
    grip.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      var r = wrap.getBoundingClientRect();
      var ny = (e.clientY - r.top) / r.height;
      if (i == null) {
        C.setTopCut(p, ny);
        grip.parentNode.style.top = (C.topCutOf(p) * 100) + '%';
        schedule();
        return;
      }
      var moved = C.moveLine(p, i, ny);
      if (moved == null) return;
      grip.parentNode.style.top = (moved * 100) + '%';
      schedule();
    });
    grip.addEventListener('pointerup', function (e) {
      if (!dragging) return;
      dragging = false;
      try { grip.releasePointerCapture(e.pointerId); } catch (x) {}
      afterSplit();
    });
    grip.addEventListener('pointercancel', function () { dragging = false; });
  }

  function bindX(grip, wrap, p, i) {
    var dragging = false;
    grip.addEventListener('pointerdown', function (e) { dragging = true; grip.setPointerCapture(e.pointerId); e.preventDefault(); });
    grip.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      var r = wrap.getBoundingClientRect();
      var moved = C.moveLineV(p, i, (e.clientX - r.left) / r.width);
      if (moved == null) return;
      grip.parentNode.style.left = (moved * 100) + '%';
      schedule();
    });
    grip.addEventListener('pointerup', function (e) {
      if (!dragging) return;
      dragging = false;
      try { grip.releasePointerCapture(e.pointerId); } catch (x) {}
      afterSplit();
    });
    grip.addEventListener('pointercancel', function () { dragging = false; });
  }

  function afterSplit() {
    var p = S.pages[S.idx];
    if (p) { segTag(p); renderLyricList(p); }
    var wrap = document.querySelector('#smStage .smimgwrap');
    if (wrap && p) {
      Array.prototype.slice.call(wrap.querySelectorAll('.smline')).forEach(function (n) { n.remove(); });
      drawLines(wrap, p);
    }
    buildSlides(true);
  }

  function renderLyricList(p) {
    var host = $('smLyrBox');
    if (!host) return;
    host.innerHTML = '';
    var any = false;
    (p.segs || []).forEach(function (s, si) {
      if (!s.lyrics || !s.lyrics.length) return;
      s.lyrics.forEach(function (b, li) {
        any = true;
        var row = document.createElement('div');
        row.className = 'smlyrrow';
        row.innerHTML = '<b>' + (si + 1) + '단 ' + (li + 1) + '줄</b>' +
          '<button type="button" data-a="up">↑</button><button type="button" data-a="down">↓</button>' +
          '<button type="button" data-a="tall">↕</button><button type="button" data-a="split">✂</button>' +
          '<button type="button" data-a="drop">⌫</button>';
        row.addEventListener('click', function (e) {
          var b2 = e.target.closest('button[data-a]');
          if (!b2) return;
          var a = b2.getAttribute('data-a');
          if (a === 'up') C.nudgeLyric(p, si, li, -p._an.ah * 0.008);
          else if (a === 'down') C.nudgeLyric(p, si, li, p._an.ah * 0.008);
          else if (a === 'tall') C.growLyric(p, si, li, p._an.ah * 0.004);
          else if (a === 'split') C.splitLyric(p, si, li);
          else if (a === 'drop') C.dropLyric(p, si, li);
          renderLyricList(p);
          buildSlides(false);
        });
        host.appendChild(row);
      });
    });
    if (!any) host.innerHTML = '<span class="small muted">가사 줄을 찾지 못했습니다.</span>';
  }

  function applyBars(mode) {
    S.bars = mode;
    S.pages.forEach(function (p) {
      if (mode === 'none') C.clearBars(p);
      else C.bars(p, Number(mode) || 2);
    });
    if (S.pages.length) segTag(S.pages[S.idx]);
    var wrap = document.querySelector('#smStage .smimgwrap');
    if (wrap && S.pages.length) {
      Array.prototype.slice.call(wrap.querySelectorAll('.smline')).forEach(function (n) { n.remove(); });
      drawLines(wrap, S.pages[S.idx]);
    }
    buildSlides(false);
  }

  /* ── 슬라이드 ───────────────────────────────────────────── */
  function buildSlides(silent) {
    if (!S.pages.length) {
      S.slides = []; S.cur = 0;
      $('smPos').textContent = '0 / 0';
      $('smMake').textContent = '🎼 덱으로 등록 (0장)';
      var cv = $('smPreview'), x = cv.getContext('2d');
      x.fillStyle = '#0c1220'; x.fillRect(0, 0, cv.width, cv.height);
      x.fillStyle = '#5b6478'; x.font = '600 22px "Malgun Gothic",sans-serif'; x.textAlign = 'center';
      x.fillText('악보를 불러오면 여기에 16:9 슬라이드가 보입니다', cv.width / 2, cv.height / 2);
      return;
    }
    var o = opts();
    S.slides = C.buildSlides(S.pages, o);
    o.total = S.slides.length;
    if (S.cur >= S.slides.length) S.cur = Math.max(0, S.slides.length - 1);
    $('smMake').textContent = '🎼 덱으로 등록 (' + S.slides.length + '장)';
    paint();
    if (silent) toast(S.slides.length + '장 슬라이드를 만들었습니다', 'ok');
  }

  function schedule() {
    clearTimeout(S.timer);
    S.timer = setTimeout(function () { buildSlides(false); }, 160);
  }

  function paint() {
    var cv = $('smPreview'), o = opts();
    var x = cv.getContext('2d');
    x.clearRect(0, 0, cv.width, cv.height);
    var slide = S.slides[S.cur];
    $('smPos').textContent = S.slides.length ? (S.cur + 1) + ' / ' + S.slides.length : '0 / 0';
    if (!slide) return;
    x.drawImage(C.renderSlide(slide, S.pages, o, cv.width), 0, 0);
  }

  /* ── 파일 ───────────────────────────────────────────────── */
  async function addFiles(files) {
    if (!files || !files.length || S.busy) return;
    S.busy = true;
    try {
      toast('악보를 읽는 중…');
      var pages = await C.loadFiles(Array.prototype.slice.call(files), function (i, n) {
        toast('PDF ' + i + '/' + n + '쪽 그리는 중…');
      });
      if (!pages.length) { toast('쓸 수 있는 파일이 없습니다', 'err'); return; }
      S.pages = S.pages.concat(pages);
      S.idx = S.pages.length - pages.length;
      C.releaseAll(S.pages);
      for (var i = 0; i < S.pages.length; i++) {
        await C.ready(S.pages[i]);
        C.analyze(S.pages[i]);
      }
      if (S.bars !== 'none') S.pages.forEach(function (p) { C.bars(p, Number(S.bars) || 2); });
      S.cur = 0;
      renderStage();
      buildSlides(false);
      toast(S.pages.length + '쪽 · ' + S.slides.length + '장', 'ok');
    } catch (e) {
      toast('불러오기 실패: ' + e.message, 'err');
    } finally { S.busy = false; }
  }

  /* ── 덱 등록 ────────────────────────────────────────────── */
  async function makeDeck() {
    if (!S.slides.length) { toast('먼저 악보를 불러와 주세요', 'err'); return; }
    var btn = $('smMake');
    btn.disabled = true;
    try {
      var o = opts();
      var fd = new FormData();
      var dark = S.theme === 'night' || S.theme === 'dark';
      fd.append('name', (o.title || '악보') + ' (악보)');
      fd.append('bg', dark ? '#0B0F14' : '#FFFFFF');
      for (var i = 0; i < S.slides.length; i++) {
        toast('슬라이드 ' + (i + 1) + '/' + S.slides.length + ' 그리는 중…');
        var cv = C.renderSlide(S.slides[i], S.pages, o, 1920);
        var blob = await new Promise(function (res) { cv.toBlob(res, 'image/jpeg', 0.92); });
        fd.append('files', blob, 'score' + (i + 1) + '.jpg');
      }
      toast('덱으로 묶는 중…');
      var r = await fetch('/api/score/deck', { method: 'POST', body: fd }).then(function (x) { return x.json(); });
      if (!r.ok) throw new Error(r.error || '등록 실패');
      toast('등록했습니다: ' + r.deck.name + ' (' + r.deck.slides + '장)', 'ok');
      close();
      if (window.presenterDecksChanged) window.presenterDecksChanged(r.deck.id);
    } catch (e) {
      toast('등록 실패: ' + e.message, 'err');
    } finally {
      btn.disabled = false;
    }
  }

  /* ── 열기/닫기 ─────────────────────────────────────────── */
  function open() {
    init();
    $('scoreModal').classList.add('open');
    $('scoreModal').hidden = false;
    if (!S.pages.length) buildSlides(false);
    else { renderStage(); buildSlides(false); }
  }
  function close() { $('scoreModal').classList.remove('open'); }

  function init() {
    if (S.ready) return;
    S.ready = true;
    C.init({ assetBase: '/static/img/', pdfWorker: '/static/vendor/pdf.worker.min.js' });
    renderThemes();

    $('btnScorePpt').addEventListener('click', open);
    $('smClose').addEventListener('click', close);
    $('scoreModal').addEventListener('click', function (e) { if (e.target === this) close(); });
    $('smFiles').addEventListener('change', function (e) { addFiles(e.target.files); e.target.value = ''; });
    $('smClear').addEventListener('click', function () {
      C.releaseAll(S.pages);
      S.pages = []; S.slides = []; S.idx = 0; S.cur = 0;
      renderStage(); buildSlides(false);
    });
    $('smAuto').addEventListener('click', function () {
      if (!S.pages.length) { toast('먼저 악보를 불러와 주세요', 'err'); return; }
      S.pages.forEach(function (p) { C.resetLines(p); C.redetectLyrics(p); C.setTopCut(p, null); });
      if (S.bars !== 'none') S.pages.forEach(function (p) { C.bars(p, Number(S.bars) || 2); });
      S.idx = 0;
      renderStage(); buildSlides(true);
    });
    $('smAddLine').addEventListener('click', function () {
      var p = S.pages[S.idx];
      if (!p) { toast('먼저 악보를 불러와 주세요', 'err'); return; }
      if (C.addLineAtLargestGap(p) == null) { toast('더 나눌 빈 곳을 찾지 못했습니다', 'err'); return; }
      afterSplit();
    });
    $('smAddVLine').addEventListener('click', function () {
      var p = S.pages[S.idx];
      if (!p) { toast('먼저 악보를 불러와 주세요', 'err'); return; }
      var xs = (p.linesV || []).slice();
      var cand = [(p.X0 + p.X1) / 2];
      xs.forEach(function (x, i) { cand.push(i ? (xs[i - 1] + x) / 2 : (p.X0 + x) / 2); });
      cand.push(((xs[xs.length - 1] || p.X0) + p.X1) / 2);
      var added = null;
      for (var i = 0; i < cand.length && added == null; i++) added = C.addLineV(p, cand[i]);
      if (added == null) { toast('더 넣을 자리가 없습니다', 'err'); return; }
      afterSplit();
    });
    $('smResetLine').addEventListener('click', function () {
      var p = S.pages[S.idx];
      if (!p) return;
      C.resetLines(p);
      C.setTopCut(p, null);
      afterSplit();
    });
    $('smBars').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-b]');
      if (!b) return;
      Array.prototype.slice.call(this.querySelectorAll('button')).forEach(function (x) { x.classList.toggle('on', x === b); });
      if (!S.pages.length) { S.bars = b.getAttribute('data-b'); return; }
      applyBars(b.getAttribute('data-b'));
      afterSplit();
    });
    $('smVerse').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-v]');
      if (!b) return;
      S.verse = b.getAttribute('data-v');
      Array.prototype.slice.call(this.querySelectorAll('button')).forEach(function (x) { x.classList.toggle('on', x === b); });
      buildSlides(false);
    });
    $('smVerseOfs').addEventListener('change', function () {
      var p = S.pages[S.idx];
      var v = Math.max(1, Math.min(9, Number(this.value) || 1));
      this.value = v;
      if (p) { p.verseOfs = v - 1; buildSlides(false); }
    });
    $('smLyrScale').addEventListener('input', function () {
      S.lyricScale = Number(this.value);
      $('smLyrVal').textContent = S.lyricScale + '%';
      schedule();
    });
    $('smLyrBold').addEventListener('change', function () { S.lyricBold = this.checked; buildSlides(false); });
    $('smUnits').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-u]');
      if (!b) return;
      S.units = b.getAttribute('data-u');
      Array.prototype.slice.call(this.querySelectorAll('button')).forEach(function (x) {
        x.classList.toggle('on', x.getAttribute('data-u') === S.units);
      });
      buildSlides(false);
    });
    [['smZoomW', 'zoomW', 'smZoomWVal', '%'], ['smZoomH', 'zoomH', 'smZoomHVal', '%'],
     ['smOffX', 'offX', 'smOffXVal', ''], ['smOffY', 'offY', 'smOffYVal', '']].forEach(function (row) {
      var el = $(row[0]);
      if (!el) return;
      el.addEventListener('input', function () {
        var v = Number(this.value);
        S[row[1]] = v;
        $(row[2]).textContent = v + row[3];
        schedule();
      });
    });
    $('smTitle').addEventListener('input', schedule);
    $('smWash').addEventListener('input', function () {
      S.wash = Number(this.value);
      $('smWashVal').textContent = S.wash + '%';
      schedule();
    });
    $('smPad').addEventListener('input', function () {
      S.pad = Number(this.value);
      schedule();
    });
    $('smPrev').addEventListener('click', function () {
      if (!S.slides.length) return;
      S.cur = (S.cur - 1 + S.slides.length) % S.slides.length;
      paint();
    });
    $('smNext').addEventListener('click', function () {
      if (!S.slides.length) return;
      S.cur = (S.cur + 1) % S.slides.length;
      paint();
    });
    $('smMake').addEventListener('click', makeDeck);
  }

  window.ScoreModal = { open: open, close: close, state: function () { return S; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else if (document.getElementById('btnScorePpt')) init();
})();
