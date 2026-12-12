/* 악보 → 16:9 예배 슬라이드 (공통 엔진)
   ─ 악보 사진·PDF를 올리면 오선 사이 흰 여백을 찾아 단(段)별로 나누고,
   ─ 단을 다시 마디(세로)로 나눠 조각내고, 가사는 절(節)별로 따로 떼어
   ─ 크게 키운 뒤, 은은한 예배 배경 위에 얹어 16:9 슬라이드를 만든다.
   좌표는 모두 0~1 비율로 다뤄 화면 크기와 상관없이 같은 결과가 나온다. */
(function (global) {
  'use strict';

  /* ── 배경 테마 ───────────────────────────────────────────── */
  var THEMES = {
    sunset: { label: '노을 들판', bg: 'score-bg-sunset.jpg', wash: '#FFF8EA', ink: '#14181f', gold: '#B0701F', dark: false },
    dawn:   { label: '새벽 빛',   bg: 'score-bg-dawn.jpg',   wash: '#F5F8FF', ink: '#14181f', gold: '#A6782B', dark: false },
    chapel: { label: '예배당 빛', bg: 'score-bg-chapel.jpg', wash: '#FFF6E4', ink: '#191a1f', gold: '#B0701F', dark: false },
    night:  { label: '깊은 밤',   bg: 'score-bg-night.jpg',  wash: '#08101F', ink: '#F2F5FF', gold: '#F0C36A', dark: true },
    white:  { label: '흰 배경',   bg: null, bgColor: '#FFFFFF', wash: '#FFFFFF', ink: '#12161f', gold: '#9C6B22', dark: false },
    dark:   { label: '다크',      bg: null, bgColor: '#0B0F14', wash: '#0B0F14', ink: '#F2F5FF', gold: '#EDC471', dark: true }
  };

  var S = {
    assetBase: '',
    bg: {},            /* 파일 이름 → Image */
    customBg: null,    /* 사용자가 올린 배경 Image */
    maxMask: 1800,
    pdfWorker: '',
    onStatus: null
  };

  function $(s, r) { return (r || document).querySelector(s); }
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function canvas(w, h) { var c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; }
  function ctx2d(c) { return c.getContext('2d', { willReadFrequently: true }); }
  function status(msg) { if (S.onStatus) S.onStatus(msg); }

  function init(opt) {
    opt = opt || {};
    S.assetBase = opt.assetBase != null ? opt.assetBase : '';
    S.maxMask = opt.maxMask || 1800;
    S.pdfWorker = opt.pdfWorker || '';
    S.onStatus = opt.onStatus || null;
    return preloadBg();
  }

  function bgUrl(name) { return S.assetBase + name; }

  function preloadBg() {
    var list = Object.keys(THEMES).map(function (k) { return THEMES[k].bg; }).filter(Boolean);
    return Promise.all(list.map(function (name) {
      if (S.bg[name]) return Promise.resolve(S.bg[name]);
      return new Promise(function (res) {
        var im = new Image();
        im.onload = function () { S.bg[name] = im; res(im); };
        im.onerror = function () { res(null); };
        im.src = bgUrl(name);
      });
    }));
  }

  function loadImage(src) {
    return new Promise(function (res, rej) {
      var im = new Image();
      im.onload = function () { res(im); };
      im.onerror = function () { rej(new Error('그림을 읽지 못했습니다')); };
      im.src = src;
    });
  }

  /* ── 파일 읽기 (사진 · PDF) ──────────────────────────────── */
  function downscale(img, maxW) {
    var iw = img.naturalWidth || img.width, ih = img.naturalHeight || img.height;
    if (iw <= maxW) return { src: img.src, w: iw, h: ih, img: img };
    var w = maxW, h = Math.round(ih * maxW / iw);
    var cv = canvas(w, h), cx = ctx2d(cv);
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, w, h);
    cx.drawImage(img, 0, 0, w, h);
    var src = cv.toDataURL('image/jpeg', 0.92);
    return { src: src, w: w, h: h, img: null };
  }

  async function loadFiles(files, onProgress) {
    var out = [];
    for (var i = 0; i < files.length; i++) {
      var f = files[i];
      if (/pdf$/i.test(f.type) || /\.pdf$/i.test(f.name)) {
        out = out.concat(await loadPdf(f, onProgress));
      } else if (/^image\//.test(f.type) || /\.(jpe?g|png|webp|bmp|gif)$/i.test(f.name)) {
        var url = await new Promise(function (res, rej) {
          var fr = new FileReader();
          fr.onload = function () { res(fr.result); };
          fr.onerror = function () { rej(new Error('파일을 읽지 못했습니다')); };
          fr.readAsDataURL(f);
        });
        var im = await loadImage(url);
        var small = downscale(im, 2400);
        out.push({ src: small.src, img: small.img || im, w: small.w, h: small.h, name: f.name });
      }
    }
    out.forEach(function (p) { prepare(p); });
    for (var k = 0; k < out.length; k++) { status('사진 기울기 확인 중…'); await deskew(out[k]); }
    return out;
  }

  /* ── 사진이 살짝 기울었으면 바로 세운다 (오선이 한 줄로 이어져야 잘 찾는다) ── */
  function estimateSkew(img) {
    var iw = img.naturalWidth || img.width, ih = img.naturalHeight || img.height;
    var w = Math.min(480, iw), h = Math.max(1, Math.round(ih * w / iw));
    if (h < 40) return 0;
    var cv = canvas(w, h), cx = ctx2d(cv);
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, w, h);
    cx.drawImage(img, 0, 0, w, h);
    var d = cx.getImageData(0, 0, w, h).data, n = w * h, i;
    var hist = new Uint32Array(256), L = new Uint8Array(n);
    for (i = 0; i < n; i++) {
      var l = (d[i * 4] * 299 + d[i * 4 + 1] * 587 + d[i * 4 + 2] * 114) / 1000 | 0;
      L[i] = l; hist[l]++;
    }
    var thr = clamp(otsu(hist, n), 80, 210);
    var mask = new Uint8Array(n);
    for (i = 0; i < n; i++) mask[i] = L[i] < thr ? 1 : 0;
    var maxShift = Math.ceil(w * Math.tan(4 * Math.PI / 180)) + 2;
    var best = 0, bestScore = -1;
    for (var a = -4; a <= 4.0001; a += 0.5) {
      var t = Math.tan(a * Math.PI / 180);
      var rows = new Int32Array(h + maxShift * 2);
      for (var y = 0; y < h; y++) {
        var base = y * w;
        for (var x = 0; x < w; x++) if (mask[base + x]) rows[y - Math.round(x * t) + maxShift]++;
      }
      var sc = 0;
      for (var r = 1; r < rows.length; r++) { var dif = rows[r] - rows[r - 1]; sc += dif * dif; }
      if (sc > bestScore) { bestScore = sc; best = a; }
    }
    return best;
  }

  async function deskew(p) {
    var img = p.img;
    if (!img || !img.naturalWidth) return p;
    var a = estimateSkew(img);
    p.skew = a;
    if (Math.abs(a) < 0.35) return p;
    var iw = img.naturalWidth, ih = img.naturalHeight;
    var rad = Math.abs(a) * Math.PI / 180;
    var w = Math.ceil(iw * Math.cos(rad) + ih * Math.sin(rad));
    var h = Math.ceil(iw * Math.sin(rad) + ih * Math.cos(rad));
    var cv = canvas(w, h), cx = ctx2d(cv);
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, w, h);
    cx.translate(w / 2, h / 2);
    cx.rotate(-a * Math.PI / 180);
    cx.drawImage(img, -iw / 2, -ih / 2);
    p.src = cv.toDataURL('image/jpeg', 0.93);
    p.img = await loadImage(p.src);
    p.w = w; p.h = h;
    prepare(p);
    return p;
  }

  async function loadPdf(file, onProgress) {
    if (!global.pdfjsLib) throw new Error('PDF 도구를 불러오지 못했습니다 (인터넷 연결 후 다시 시도)');
    global.pdfjsLib.GlobalWorkerOptions.workerSrc = S.pdfWorker || (S.assetBase.replace(/img\/$/, '') + 'lib/pdf.worker.min.js');
    var buf = await file.arrayBuffer();
    var pdf = await global.pdfjsLib.getDocument({ data: buf }).promise;
    var out = [];
    for (var i = 1; i <= pdf.numPages; i++) {
      if (onProgress) onProgress(i, pdf.numPages);
      var pg = await pdf.getPage(i);
      var vp0 = pg.getViewport({ scale: 1 });
      var scale = Math.min(3, Math.max(1.2, 2200 / vp0.width));
      var vp = pg.getViewport({ scale: scale });
      var cv = canvas(vp.width, vp.height), cx = ctx2d(cv);
      cx.fillStyle = '#fff'; cx.fillRect(0, 0, cv.width, cv.height);
      await pg.render({ canvasContext: cx, viewport: vp }).promise;
      out.push({ src: cv.toDataURL('image/jpeg', 0.92), w: cv.width, h: cv.height, img: cv, name: file.name + ' ' + i + '쪽' });
    }
    return out;
  }

  /* 이미지 객체를 page 구조에 맞춘다 (PDF는 캔버스라 Image로 다시 만든다) */
  function prepare(p) {
    p.lines = null;
    p.linesV = [];
    p.topCut = null;
    p.verseOfs = 0;
    p._mask = null;
    p._tint = null;
    p._bars = null;
    p.segs = [];
    p.headTrim = null;
    p.X0 = 0; p.X1 = 1;
    if (!p.img || !(p.img instanceof HTMLImageElement) || !p.img.naturalWidth) {
      p.img = new Image();
      p.img.src = p.src;
    }
  }

  function ready(p) {
    if (p.img && p.img.naturalWidth) return Promise.resolve(p);
    return new Promise(function (res) {
      if (p.img.complete && p.img.naturalWidth) return res(p);
      p.img.onload = function () { res(p); };
      p.img.onerror = function () { res(p); };
    });
  }

  /* ── 1) 흰 여백 찾기 (오츠 임계값 + 줄별 잉크 밀도) ────────── */
  var BLANK = 0.006;      /* 한 줄에서 잉크가 차지하는 비율이 이보다 적으면 '빈 줄' */
  var CELL = 8;           /* 열 범위를 볼 때 쓰는 격자 크기(분석 픽셀) */

  function otsu(hist, total) {
    var sum = 0, i;
    for (i = 0; i < 256; i++) sum += i * hist[i];
    var sumB = 0, wB = 0, best = 0, thr = 128;
    for (i = 0; i < 256; i++) {
      wB += hist[i]; if (!wB) continue;
      var wF = total - wB; if (!wF) break;
      sumB += i * hist[i];
      var mB = sumB / wB, mF = (sum - sumB) / wF;
      var between = wB * wF * (mB - mF) * (mB - mF);
      if (between > best) { best = between; thr = i; }
    }
    return thr;
  }

  function analyze(p) {
    if (p._an) return p._an;
    var img = p.img;
    var iw = img.naturalWidth || p.w, ih = img.naturalHeight || p.h;
    var aw = Math.min(1200, iw), ah = Math.max(1, Math.round(ih * aw / iw));
    var cv = canvas(aw, ah), cx = ctx2d(cv);
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, aw, ah);
    cx.drawImage(img, 0, 0, aw, ah);
    var d = cx.getImageData(0, 0, aw, ah).data;
    var n = aw * ah, i;
    var luma = new Uint8Array(n), hist = new Uint32Array(256);
    for (i = 0; i < n; i++) {
      var r = d[i * 4], g = d[i * 4 + 1], b = d[i * 4 + 2];
      var l = (r * 299 + g * 587 + b * 114) / 1000 | 0;
      luma[i] = l; hist[l]++;
    }
    var thr = clamp(otsu(hist, n), 80, 210);

    /* 줄별 잉크 밀도 · 가장 긴 가로 획(오선 판별용) */
    var rowInk = new Float32Array(ah), rowRun = new Float32Array(ah);
    for (var y = 0; y < ah; y++) {
      var c = 0, run = 0, bestRun = 0, base = y * aw;
      for (var x = 0; x < aw; x++) {
        if (luma[base + x] < thr) { c++; run++; if (run > bestRun) bestRun = run; }
        else run = 0;
      }
      rowInk[y] = c / aw;
      rowRun[y] = bestRun / aw;
    }
    /* 3줄 최대값으로 부드럽게 (오선 사이 미세한 구멍 메우기) */
    var sm = new Float32Array(ah);
    for (y = 0; y < ah; y++) sm[y] = Math.max(rowInk[Math.max(0, y - 1)], rowInk[y], rowInk[Math.min(ah - 1, y + 1)]);

    /* 격자 잉크 (단의 좌우 끝을 잽니다) */
    var gw = Math.ceil(aw / CELL), gh = Math.ceil(ah / CELL);
    var grid = new Int32Array(gw * gh);
    for (y = 0; y < ah; y++) {
      var gy = (y / CELL) | 0, rowOff = gy * gw;
      for (x = 0; x < aw; x++) if (luma[y * aw + x] < thr) grid[rowOff + ((x / CELL) | 0)]++;
    }

    var an = {
      aw: aw, ah: ah, thr: thr, rowInk: rowInk, rowRun: rowRun, sm: sm,
      grid: grid, gw: gw, gh: gh, luma: luma,
      blank: Math.max(2, Math.round(ah * BLANK))
    };
    p._an = an;
    p.aut = detectLines(p);
    if (!p.lines) p.lines = p.aut.slice();
    computeSegs(p);
    return an;
  }

  /* 잉크 덩어리(줄 묶음) */
  function findBands(an) {
    var ah = an.ah, sm = an.sm;
    var minBand = Math.max(2, Math.round(ah * 0.0035));
    var mergeGap = Math.max(2, Math.round(ah * 0.005));
    var bands = [], i, start = -1;
    for (i = 0; i < ah; i++) {
      var on = sm[i] > BLANK;
      if (on && start < 0) start = i;
      if (!on && start >= 0) { bands.push([start, i - 1]); start = -1; }
    }
    if (start >= 0) bands.push([start, ah - 1]);
    var merged = [];
    bands.forEach(function (b) {
      var last = merged[merged.length - 1];
      if (last && b[0] - last[1] <= mergeGap) last[1] = b[1];
      else merged.push([b[0], b[1]]);
    });
    var merged2 = merged.filter(function (b) { return (b[1] - b[0] + 1) >= minBand; });
    /* 두 단이 한 덩어리로 붙어 버린 경우(인쇄된 제목·가사 줄과 다음 오선이 이어짐) 안쪽 빈 줄에서 끊는다 */
    var tallCut = ah * 0.040, sideCut = ah * 0.010;
    var out = [];
    merged2.forEach(function (b) {
      if ((b[1] - b[0]) > tallCut) {
        var best = null, run = 0, start = 0, y;
        for (y = b[0]; y <= b[1]; y++) {
          if (sm[y] <= BLANK) { if (!run) start = y; run++; if (!best || run > best.len) best = { a: start, len: run }; }
          else run = 0;
        }
        if (best && best.len >= 3 && (best.a - b[0]) > sideCut && (b[1] - (best.a + best.len)) > sideCut) {
          out.push([b[0], best.a], [best.a + best.len, b[1]]);
          return;
        }
      }
      out.push(b);
    });
    return out.filter(function (b) { return (b[1] - b[0] + 1) >= minBand; });
  }

  /* 오선(5줄) 찾기 — 가로로 길게 이어진 검은 줄만 골라냅니다 */
  function findStaves(an) {
    var ah = an.ah;
    function scan(minRun) {
      var lines = [], y = 0;
      while (y < ah) {
        if (an.rowRun[y] >= minRun) {
          var s = y;
          while (y + 1 < ah && an.rowRun[y + 1] >= minRun) y++;
          lines.push((s + y) / 2);
        }
        y++;
      }
      var staves = [], i = 0;
      while (i + 4 < lines.length) {
        var sp = lines[i + 1] - lines[i];
        if (sp < 1.2 || sp > ah * 0.022) { i++; continue; }
        var ok = true, j;
        for (j = 2; j <= 4; j++) {
          var d = lines[i + j] - lines[i + j - 1];
          if (Math.abs(d - sp) > sp * 0.5) { ok = false; break; }
        }
        if (ok) { staves.push({ y0: lines[i], y1: lines[i + 4], sp: sp }); i += 5; }
        else i++;
      }
      return staves;
    }
    /* 사진은 살짝 기울거나 번져 선이 끊기므로, 안 되면 기준을 낮춰 한 번 더 */
    var out = scan(0.28);
    if (out.length < 2) { var alt = scan(0.12); if (alt.length > out.length) out = alt; }
    if (out.length < 2) { var alt2 = scan(0.06); if (alt2.length > out.length) out = alt2; }
    return out;
  }

  /* 오선 위로 이어진 잉크(음표 기둥·빔)의 꼭대기 */
  function inkTopNear(an, y) {
    var limit = Math.max(0, y - an.ah * 0.10);
    var y2 = Math.max(0, Math.floor(y)), gap = 0;
    while (y2 > limit) {
      if (an.sm[y2 - 1] > BLANK) { y2--; gap = 0; }
      else { gap++; y2--; if (gap >= 3) break; }
    }
    return Math.max(0, y2 + gap);
  }

  /* 오선 묶음 → 한 단(段)의 위·아래.
     위: 음표 기둥 끝과 코드 기호까지 담되, 인쇄된 곡 제목·작곡자 줄은 뺀다.
     아래: 그 단의 가사 줄까지. */
  function systemsFromStaves(an, staves, bands) {
    if (staves.length < 1) return null;
    var groups = [];
    staves.forEach(function (st, i) {
      var prev = staves[i - 1];
      if (prev && (st.y0 - prev.y1) < Math.max(prev.sp * 2.6, an.ah * 0.012)) groups[groups.length - 1].push(st);
      else groups.push([st]);
    });
    /* 첫 오선 기준 꼭대기: 기둥 끝(연속 잉크)과 '코드 기호 자리'(2.4칸 위) 중 더 위쪽 */
    var tops = groups.map(function (g) {
      var st = g[0];
      var near = inkTopNear(an, st.y0);
      var chord = Math.round(st.y0) - Math.max(2, Math.round(st.sp * 2.4));
      return Math.max(0, Math.min(near, chord));
    });
    var systems = [], i, prevEnd = 0;
    for (i = 0; i < groups.length; i++) {
      var g = groups[i];
      var end = g[g.length - 1].y1;
      var nextTop = i + 1 < tops.length ? tops[i + 1] : an.ah;
      var room = Math.max(1, nextTop - end);
      bands.forEach(function (b) {
        if (b[0] > end + 1 && b[1] < nextTop - 1 && (b[0] - end) < room * 0.72) end = Math.max(end, b[1]);
      });
      var top = i === 0 ? tops[0] : Math.max(prevEnd + 1, inkTopNear(an, g[0].y0));
      systems.push({ y0: top, y1: end });
      prevEnd = end;
    }
    return systems;
  }

  /* 빈 줄 덩어리 → 단 경계선 (오선을 못 찾았을 때 쓰는 방법) */
  function detectLines(p) {
    var an = p._an, ah = an.ah;
    var bands = findBands(an);
    p.bands = bands;
    p.systems = null;
    p.staves = [];
    if (!bands.length) return [];

    /* 1) 오선이 보이면: 오선 단위로 나누고, 오선 사이 빈 곳에 선을 놓는다 */
    var staves = findStaves(an);
    p.staves = staves;
    if (staves.length >= 1) {
      var systems = systemsFromStaves(an, staves, bands);
      p.systems = systems;
      if (systems && systems.length) p.headTrim = systems[0].y0;
      var lines = [];
      for (var k = 1; systems && k < systems.length; k++) {
        lines.push(Math.round((systems[k - 1].y1 + systems[k].y0) / 2) / ah);
      }
      if (lines.length || (systems && systems.length === 1)) { p.method = 'staff'; return lines; }
    }

    /* 2) 오선이 없으면: 덩어리 사이 간격이 유난히 큰 곳을 경계로 */
    p.method = 'gap';
    var gaps = [], i;
    for (i = 1; i < bands.length; i++) gaps.push(bands[i][0] - bands[i - 1][1]);
    var med = gaps.length ? gaps.slice().sort(function (a, b) { return a - b; })[gaps.length >> 1] : 0;
    var bigGap = Math.max(med * 1.7, ah * 0.012);
    var out = [];
    for (i = 1; i < bands.length; i++) {
      if (bands[i][0] - bands[i - 1][1] > bigGap) out.push(Math.round((bands[i - 1][1] + bands[i][0]) / 2) / ah);
    }
    return out;
  }

  /* ── 가사 줄 찾기 (오선 아래쪽) ──────────────────────────── */
  function lyricBands(an, y0px, y1px, sp) {
    var ah = an.ah, aw = an.aw, sm = an.sm, luma = an.luma, thr = an.thr;
    var out = [];
    var y0 = Math.max(1, Math.ceil(y0px)), y1 = Math.min(ah - 2, Math.floor(y1px));
    if (y1 - y0 < Math.max(2, sp * 0.5)) return out;
    var mergeGap = Math.max(2, Math.round(sp * 0.5));
    var minH = Math.max(2, Math.round(sp * 0.55));
    var bands = [], start = -1, last = -1, gap = 0, y;
    for (y = y0; y <= y1; y++) {
      if (sm[y] > BLANK) { if (start < 0) start = y; last = y; gap = 0; }
      else if (start >= 0) {
        gap++;
        if (gap > mergeGap) { bands.push([start, last]); start = -1; }
      }
    }
    if (start >= 0) bands.push([start, last]);
    bands.forEach(function (b) {
      if (b[1] - b[0] + 1 < minH) return;
      /* 가로로 넓게 퍼진 글줄만 (점·얼룩 제외) */
      var minx = aw, maxx = -1, ink = 0;
      for (var yy = b[0]; yy <= b[1]; yy++) {
        for (var xx = 0; xx < aw; xx++) {
          if (luma[yy * aw + xx] < thr) { if (xx < minx) minx = xx; if (xx > maxx) maxx = xx; ink++; }
        }
      }
      if (maxx < 0) return;
      var wide = (maxx - minx) / aw, dens = ink / ((b[1] - b[0] + 1) * aw);
      if (wide < 0.16 || dens < 0.012) return;
      var pad = Math.max(1, Math.round(sp * 0.10));
      out.push({ y0: Math.max(0, (b[0] - pad) / ah), y1: Math.min(1, (b[1] + pad) / ah) });
    });
    return out;
  }

  /* 단마다 [악보 띠]와 [가사 줄들]로 나눈다 */
  function enrichSeg(p, s) {
    var an = p._an, ah = an.ah;
    s.staff = false;
    s.sy1 = s.y1;
    s.lyrics = [];
    var staves = (p.staves || []).filter(function (st) {
      return st.y0 >= s.y0 * ah - 3 && st.y1 <= s.y1 * ah + 3;
    });
    if (!staves.length) return;
    s.staff = true;
    var last = staves[staves.length - 1];
    var sp = last.sp || (staves[0].sp) || ah * 0.012;
    var bot = last.y1 + sp * 0.32;
    s.sy1 = Math.min(s.y1, bot / ah);
    if (s.y1 * ah - bot > sp * 0.45) s.lyrics = lyricBands(an, bot, s.y1 * ah, sp);
    s.sp = sp / ah;
  }

  /* 분할선 → 단 목록 (좌우 여백은 페이지 공통으로 맞춘다) */
  function computeSegs(p) {
    var an = p._an; if (!an) return [];
    var ah = an.ah, aw = an.aw;
    var lines = (p.lines || []).slice().sort(function (a, b) { return a - b; });
    var bounds = [0].concat(lines).concat([1]);
    var minBand = Math.max(2, Math.round(ah * 0.0035));
    var padY = Math.max(1.5, ah * 0.0035);
    /* 위쪽 한계: 손으로 정한 위 자르기 → 자동으로 찾은 첫 단 꼭대기 */
    var limTop = p.topCut != null ? p.topCut * ah : (p.headTrim != null ? p.headTrim : 0);
    var limBot = ah;
    if (p.systems && p.systems.length) {
      limBot = Math.min(ah, p.systems[p.systems.length - 1].y1 + ah * 0.010);
    }
    var segs = [], i, y;
    for (i = 0; i < bounds.length - 1; i++) {
      var y0 = Math.round(bounds[i] * ah), y1 = Math.round(bounds[i + 1] * ah);
      var top = -1, bot = -1;
      for (y = Math.max(1, y0 + 1, Math.floor(limTop)); y < Math.min(ah - 1, y1, Math.ceil(limBot)); y++) {
        if (an.sm[y] > BLANK) { if (top < 0) top = y; bot = y; }
      }
      if (top < 0 || (bot - top + 1) < minBand) continue;
      segs.push({
        y0: clamp((top - padY) / ah, 0, 1),
        y1: clamp((bot + padY) / ah, 0, 1),
        sy1: 0, staff: false, lyrics: []
      });
    }
    segs.forEach(function (s) { enrichSeg(p, s); });
    /* 좌우 끝: 격자에서 잉크가 있는 열의 최소·최대 */
    var x0 = an.gw, x1 = -1;
    segs.forEach(function (s) {
      var gy0 = Math.max(0, Math.floor(s.y0 * ah / CELL)), gy1 = Math.min(an.gh - 1, Math.ceil(s.y1 * ah / CELL));
      for (var gy = gy0; gy <= gy1; gy++) {
        for (var gx = 0; gx < an.gw; gx++) {
          if (an.grid[gy * an.gw + gx] >= 2) { if (gx < x0) x0 = gx; if (gx > x1) x1 = gx; }
        }
      }
    });
    if (x1 <= x0) { x0 = 0; x1 = an.gw - 1; }
    p.segs = segs;
    p.X0 = clamp((x0 * CELL - aw * 0.012) / aw, 0, 1);
    p.X1 = clamp(((x1 + 1) * CELL + aw * 0.012) / aw, 0, 1);
    return segs;
  }

  function setLines(p, lines) {
    p.lines = lines.slice().sort(function (a, b) { return a - b; });
    computeSegs(p);
    return p.segs;
  }

  /* 큰 빈 곳에 분할선 하나 더 */
  function addLineAtLargestGap(p) {
    var an = p._an; if (!an) return null;
    var lines = (p.lines || []).slice().sort(function (a, b) { return a - b; });
    var bounds = [0].concat(lines).concat([1]);
    var best = null, bestLen = 0;
    for (var i = 0; i < bounds.length - 1; i++) {
      var y0 = Math.round(bounds[i] * an.ah) + 2, y1 = Math.round(bounds[i + 1] * an.ah) - 2;
      var run = 0, runStart = 0, bestIn = null;
      for (var y = y0; y < y1; y++) {
        if (an.sm[y] <= BLANK) { if (!run) runStart = y; run++; if (run > (bestIn ? bestIn[1] - bestIn[0] : 0)) bestIn = [runStart, y]; }
        else run = 0;
      }
      var len = bestIn ? bestIn[1] - bestIn[0] : 0;
      if (len > bestLen) { bestLen = len; best = bestIn; }
    }
    if (!best || bestLen < Math.max(3, an.ah * 0.008)) return null;
    var cut = Math.round((best[0] + best[1]) / 2) / an.ah;
    lines.push(cut);
    setLines(p, lines);
    return cut;
  }

  /* 가장 가까운 분할선과 너무 붙지 않게 */
  function addLineAt(p, ny) {
    var an = p._an; if (!an) return null;
    var lines = (p.lines || []).slice();
    var minGap = 0.012;
    for (var i = 0; i < lines.length; i++) if (Math.abs(lines[i] - ny) < minGap) return null;
    if (ny < minGap || ny > 1 - minGap) return null;
    lines.push(clamp(ny, 0, 1));
    setLines(p, lines);
    return ny;
  }

  function removeLine(p, idx) {
    var lines = (p.lines || []).slice();
    if (idx < 0 || idx >= lines.length) return;
    lines.splice(idx, 1);
    setLines(p, lines);
  }

  function moveLine(p, idx, ny) {
    var lines = (p.lines || []).slice().sort(function (a, b) { return a - b; });
    if (idx < 0 || idx >= lines.length) return null;
    var lo = idx > 0 ? lines[idx - 1] + 0.008 : 0.008;
    var hi = idx < lines.length - 1 ? lines[idx + 1] - 0.008 : 0.992;
    lines[idx] = clamp(ny, lo, hi);
    setLines(p, lines);
    return lines[idx];
  }

  function resetLines(p) {
    p.lines = (p.aut || []).slice();
    computeSegs(p);
    return p.segs;
  }

  /* ── 1-b) 세로 마디선 찾기 · 마디 나누기 ─────────────────── */
  function barXs(p) {
    if (p._bars) return p._bars;
    var an = p._an; if (!an) return [];
    var luma = an.luma, thr = an.thr, aw = an.aw;
    var staves = (p.staves || []).slice(0, 8);
    if (!staves.length) { p._bars = []; return p._bars; }
    var perStaff = [];
    staves.forEach(function (st) {
      var y0 = Math.round(st.y0), y1 = Math.round(st.y1), sp = st.sp;
      var rows = y1 - y0 + 1;
      if (rows < 6) return;
      var xL = Math.round(p.X0 * aw) + Math.round(sp * 6.0);   /* 높은음자리표·괄호 자리는 뺀다 */
      var xR = Math.round(p.X1 * aw) - Math.round(sp * 2.2);
      var list = [];
      for (var x = xL; x <= xR; x++) {
        var dark = 0, longest = 0, run = 0, y;
        for (y = y0; y <= y1; y++) {
          if (luma[y * aw + x] < thr) { dark++; run++; if (run > longest) longest = run; }
          else run = 0;
        }
        if (dark < rows * 0.90 || longest < rows * 0.85) continue;
        /* 음표 기둥이면 끝에 음표 머리(넓은 덩어리)가 붙는다 → 마디선이 아님.
           단, 마디선 옆에 음표가 붙은 경우도 있으므로 좌우로 고루 퍼진 덩어리만 본다. */
        var blob = false;
        for (var k = 0; k < 4; k++) {
          var yy = Math.round(y0 + sp * (k + 0.5));
          if (yy < 0 || yy >= an.ah) continue;
          var a = x; while (a > 0 && luma[yy * aw + a - 1] < thr) a--;
          var b = x; while (b < aw - 1 && luma[yy * aw + b + 1] < thr) b++;
          var left = x - a, right = b - x;
          if (Math.min(left, right) > sp * 0.42) { blob = true; break; }
        }
        if (blob) continue;
        list.push(x);
      }
      /* 붙어 있는 후보는 하나로 */
      var merged = [];
      list.forEach(function (x) {
        var last = merged[merged.length - 1];
        if (last && x - last[last.length - 1] <= Math.max(2, Math.round(sp * 0.22))) last.push(x);
        else merged.push([x]);
      });
      perStaff.push(merged.map(function (g) { return g[(g.length - 1) >> 1]; }));
    });
    if (!perStaff.length) { p._bars = []; return p._bars; }
    var tol = Math.max(3, Math.round(aw * 0.006));
    var base = perStaff[0];
    var keep = [];
    base.forEach(function (x) {
      var hit = 1;
      for (var i = 1; i < perStaff.length; i++) {
        for (var j = 0; j < perStaff[i].length; j++) {
          if (Math.abs(perStaff[i][j] - x) <= tol) { hit++; break; }
        }
      }
      var need = perStaff.length >= 2 ? Math.ceil(perStaff.length * 0.55) : 1;
      if (hit >= need) keep.push(x);
    });
    /* 한 단짜리 악보: 기둥이 섞여 들어오면 간격이 고르지 않다 → 고르게 남긴다 */
    if (keep.length > 2) {
      var gaps = [];
      for (var i = 1; i < keep.length; i++) gaps.push(keep[i] - keep[i - 1]);
      var med = gaps.slice().sort(function (a, b) { return a - b; })[gaps.length >> 1];
      var even = [keep[0]];
      for (var k = 1; k < keep.length; k++) {
        if (keep[k] - even[even.length - 1] > med * 0.45) even.push(keep[k]);
      }
      keep = even;
    }
    p._bars = keep.map(function (x) { return x / aw; });
    return p._bars;
  }

  /* 한 단을 'per'마디씩 자르는 세로선 위치를 만든다 */
  function autoBars(p, per) {
    per = Math.max(2, Number(per) || 2);
    var xs = barXs(p);
    var cuts = [];
    var x0 = p.X0, x1 = p.X1;
    if (xs.length) {
      for (var i = per - 1; i < xs.length; i += per) cuts.push(xs[i]);
    } else {
      /* 마디선을 못 찾으면 한 줄을 4마디로 보고 반씩 */
      var bars = 4;
      for (var j = per; j < bars; j += per) cuts.push(x0 + (x1 - x0) * j / bars);
    }
    cuts = cuts.filter(function (x) { return x > x0 + 0.04 && x < x1 - 0.04; });
    p.linesV = cuts;
    return cuts;
  }

  function setLinesV(p, xs) {
    p.linesV = (xs || []).filter(function (x) { return x > 0.01 && x < 0.99; }).sort(function (a, b) { return a - b; });
    return p.linesV;
  }
  function addLineV(p, nx) {
    var xs = (p.linesV || []).slice();
    for (var i = 0; i < xs.length; i++) if (Math.abs(xs[i] - nx) < 0.02) return null;
    if (nx < 0.03 || nx > 0.97) return null;
    xs.push(nx);
    return setLinesV(p, xs), nx;
  }
  function removeLineV(p, idx) {
    var xs = (p.linesV || []).slice();
    if (idx < 0 || idx >= xs.length) return;
    xs.splice(idx, 1);
    setLinesV(p, xs);
  }
  function moveLineV(p, idx, nx) {
    var xs = (p.linesV || []).slice().sort(function (a, b) { return a - b; });
    if (idx < 0 || idx >= xs.length) return null;
    var lo = idx > 0 ? xs[idx - 1] + 0.02 : 0.03;
    var hi = idx < xs.length - 1 ? xs[idx + 1] - 0.02 : 0.97;
    xs[idx] = clamp(nx, lo, hi);
    setLinesV(p, xs);
    return xs[idx];
  }
  function clearBars(p) { p.linesV = []; return p.linesV; }

  /* 위 자르기(첫 단 위 제목·빈칸 빼기) */
  function setTopCut(p, ny) {
    p.topCut = (ny == null) ? null : clamp(ny, 0.005, 0.6);
    computeSegs(p);
    return p.topCut;
  }

  /* ── 1-c) 가사 줄 손보기 ─────────────────────────────────── */
  function pageSeg(p, i) { return (p.segs || [])[i]; }

  function nudgeLyric(p, si, li, dy) {
    var s = pageSeg(p, si); if (!s || !s.lyrics[li]) return null;
    var an = p._an, H = an.ah;
    var b = s.lyrics[li];
    var d = dy / H;
    b.y0 = clamp(b.y0 + d, 0, 1);
    b.y1 = clamp(b.y1 + d, 0, 1);
    if (b.y1 - b.y0 < 0.004) { b.y0 -= 0.002; b.y1 += 0.002; }
    return b;
  }

  function growLyric(p, si, li, dy) {
    var s = pageSeg(p, si); if (!s || !s.lyrics[li]) return null;
    var b = s.lyrics[li], d = dy / p._an.ah;
    b.y0 = Math.max(0, b.y0 - d);
    b.y1 = Math.min(1, b.y1 + d);
    return b;
  }

  /* 두 줄이 한 줄로 잡혔을 때 그 안의 가장 빈 줄에서 가른다 */
  function splitLyric(p, si, li) {
    var s = pageSeg(p, si); if (!s || !s.lyrics[li]) return null;
    var an = p._an, b = s.lyrics[li];
    var y0 = Math.round(b.y0 * an.ah), y1 = Math.round(b.y1 * an.ah);
    var best = null, run = 0, st = 0;
    for (var y = y0 + 2; y < y1 - 1; y++) {
      if (an.sm[y] <= BLANK) { if (!run) st = y; run++; if (!best || run > best[1] - best[0]) best = [st, y]; }
      else run = 0;
    }
    if (!best || best[1] - best[0] < 1) return null;
    var cut = (best[0] + best[1]) / 2 / an.ah;
    s.lyrics.splice(li, 1, { y0: b.y0, y1: cut }, { y0: cut, y1: b.y1 });
    return s.lyrics;
  }

  function dropLyric(p, si, li) {
    var s = pageSeg(p, si); if (!s || !s.lyrics[li]) return null;
    s.lyrics.splice(li, 1);
    return s.lyrics;
  }

  function redetectLyrics(p) {
    (p.segs || []).forEach(function (s) { s.lyrics = []; enrichSeg(p, s); });
    return p.segs;
  }

  /* 페이지의 절 수 (가사 시작 절 번호 반영) */
  function pageVerseCount(p) {
    var n = 0;
    (p.segs || []).forEach(function (s) { if (s.lyrics && s.lyrics.length + (p.verseOfs || 0) > n) n = s.lyrics.length + (p.verseOfs || 0); });
    return n;
  }

  /* ── 2) 흰 종이 → 투명 (잉크만 남김) ───────────────────────── */
  function maskOf(p) {
    if (p._mask) return p._mask;
    var img = p.img;
    var iw = img.naturalWidth || p.w, ih = img.naturalHeight || p.h;
    var w = Math.min(S.maxMask, iw), h = Math.max(1, Math.round(ih * w / iw));
    var cv = canvas(w, h), cx = ctx2d(cv);
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, w, h);
    cx.drawImage(img, 0, 0, w, h);
    var id = cx.getImageData(0, 0, w, h), d = id.data;
    var n = w * h, i, x, y;
    var hist = new Uint32Array(256), L = new Uint8Array(n);
    for (i = 0; i < n; i++) {
      var l = (d[i * 4] * 299 + d[i * 4 + 1] * 587 + d[i * 4 + 2] * 114) / 1000 | 0;
      L[i] = l; hist[l]++;
    }
    var acc = 0, black = 30;
    for (i = 0; i < 256; i++) { acc += hist[i]; if (acc >= n * 0.02) { black = i; break; } }

    var B = 24, bw = Math.ceil(w / B), bh = Math.ceil(h / B);
    var wmap = new Float32Array(bw * bh);
    var buf = new Uint8Array(B * B);
    for (var by = 0; by < bh; by++) {
      for (var bx = 0; bx < bw; bx++) {
        var cnt = 0, sum = 0;
        for (y = by * B; y < Math.min(h, by * B + B); y++) {
          for (x = bx * B; x < Math.min(w, bx * B + B); x++) { buf[cnt++] = L[y * w + x]; }
        }
        if (!cnt) { wmap[by * bw + bx] = 255; continue; }
        var sub = buf.subarray(0, cnt).slice().sort();
        var start = Math.floor(cnt * 0.8);
        for (i = start; i < cnt; i++) sum += sub[i];
        wmap[by * bw + bx] = sum / Math.max(1, cnt - start);
      }
    }
    for (i = 0; i < n; i++) {
      x = i % w; y = (i - x) / w;
      var fx = x / B - 0.5, fy = y / B - 0.5;
      var x0 = Math.max(0, Math.min(bw - 1, Math.floor(fx))), y0 = Math.max(0, Math.min(bh - 1, Math.floor(fy)));
      var x1 = Math.min(bw - 1, x0 + 1), y1 = Math.min(bh - 1, y0 + 1);
      var tx = Math.max(0, Math.min(1, fx - x0)), ty = Math.max(0, Math.min(1, fy - y0));
      var a = wmap[y0 * bw + x0], b2 = wmap[y0 * bw + x1], c2 = wmap[y1 * bw + x0], e2 = wmap[y1 * bw + x1];
      var wl = (a * (1 - tx) + b2 * tx) * (1 - ty) + (c2 * (1 - tx) + e2 * tx) * ty;
      wl = Math.max(wl, black + 30);
      var cov = (wl - L[i]) / (wl - black);
      cov = cov <= 0 ? 0 : cov >= 1 ? 1 : cov;
      cov = Math.pow(cov, 1.02);
      d[i * 4] = 255; d[i * 4 + 1] = 255; d[i * 4 + 2] = 255;
      d[i * 4 + 3] = (cov * 255) | 0;
    }
    cx.putImageData(id, 0, 0);
    p._mask = cv;
    p._black = black;
    return cv;
  }

  function tintOf(p, color) {
    if (p._tint && p._tint.color === color) return p._tint.cv;
    var m = maskOf(p);
    var cv = canvas(m.width, m.height), cx = ctx2d(cv);
    cx.fillStyle = color;
    cx.fillRect(0, 0, m.width, m.height);
    cx.globalCompositeOperation = 'destination-in';
    cx.drawImage(m, 0, 0);
    p._tint = { color: color, cv: cv };
    return cv;
  }

  function release(p) {
    if (p) { p._mask = null; p._tint = null; }
  }

  /* ── 3) 슬라이드 짜기 ─────────────────────────────────────── */
  var SLIDE_ASPECT = 16 / 9;

  /* 한 쪽의 조각 목록: 단 × 세로 마디 조각 (읽는 순서: 왼쪽→오른쪽, 위→아래) */
  function pageItems(p, verse) {
    var items = [];
    var segs = p.segs || [];
    var xs = [p.X0].concat((p.linesV || []).slice().sort(function (a, b) { return a - b; })).concat([p.X1]);
    for (var k = 0; k < segs.length; k++) {
      var s = segs[k];
      for (var i = 0; i < xs.length - 1; i++) {
        var x0 = xs[i], x1 = xs[i + 1];
        if (x1 - x0 < 0.03) continue;
        var ly = null;
        if (s.lyrics && s.lyrics.length) {
          if (verse == null) ly = { y0: s.sy1, y1: s.y1 };   /* 전체 가사: 모두 한 덩어리로 */
          else {
            var rel = verse - 1 - (p.verseOfs || 0);
            if (rel >= 0) ly = s.lyrics[Math.min(rel, s.lyrics.length - 1)];
          }
        }
        items.push({ seg: s, x0: x0, x1: x1, ly: ly, si: k });
      }
    }
    return items;
  }

  function verseList(verse, pages) {
    var maxV = 1;
    pages.forEach(function (p) { maxV = Math.max(maxV, pageVerseCount(p)); });
    if (verse === 'all' || verse == null) return { list: [null], max: maxV };
    if (verse === 'seq') {
      var l = [];
      for (var v = 1; v <= maxV; v++) l.push(v);
      return { list: l, max: maxV };
    }
    var n = Math.max(1, Math.min(maxV, Number(verse) || 1));
    return { list: [n], max: maxV };
  }

  function buildSlides(pages, opts) {
    var out = [];
    var W = 1600, H = W / SLIDE_ASPECT;
    var box = contentBox(W, H, opts);
    var vl = verseList(opts.verse, pages);
    vl.list.forEach(function (v) {
      pages.forEach(function (p, pi) {
        if (!p.segs || !p.segs.length) return;
        var hasLyr = pageVerseCount(p) > 0;
        if (v != null && hasLyr) {
          var rel = v - 1 - (p.verseOfs || 0);
          if (rel < 0 || rel >= pageVerseCount(p)) return;   /* 이 쪽에 없는 절 */
        }
        if (v != null && v > 1 && !hasLyr) return;            /* 가사 없는 쪽은 한 번만 */
        if (opts.units === 'page') {
          if (!p.segs.length) return;
          var whole = {
            y0: p.segs[0].y0, y1: p.segs[p.segs.length - 1].y1,
            sy1: p.segs[p.segs.length - 1].y1, lyrics: [], staff: false
          };
          out.push({ pi: pi, items: [{ seg: whole, x0: p.X0, x1: p.X1, ly: null, si: 0 }], verse: v });
          return;
        }
        var items = pageItems(p, v);
        if (!items.length) return;
        var n = opts.units === 'auto' ? autoCount(p, items, box, opts) : Math.max(1, Number(opts.units) || 2);
        for (var i = 0; i < items.length; i += n) out.push({ pi: pi, items: items.slice(i, i + n), verse: v });
      });
    });
    out.forEach(function (s, i) { s.index = i; });
    return out;
  }

  function contentBox(W, H, opts) {
    var padPct = opts.pad != null ? opts.pad : 4;
    var padX = W * padPct / 100;
    var top = (opts.titleOn && opts.title) ? H * 0.135 : H * padPct / 100;
    var bottom = H * (opts.num ? 0.085 : padPct / 100);
    return { x: padX, y: top, w: W - padX * 2, h: H - top - bottom };
  }

  /* 조각 하나의 픽셀 크기 (가사 띠 포함) */
  function itemRects(items, mw, mh) {
    return items.map(function (it) {
      var w = Math.max(1, (it.x1 - it.x0) * mw);
      var h = Math.max(1, (it.seg.sy1 - it.seg.y0) * mh);
      var ly = it.ly ? {
        x: it.x0 * mw, y: it.ly.y0 * mh,
        w: Math.max(1, (it.x1 - it.x0) * mw),
        h: Math.max(1, (it.ly.y1 - it.ly.y0) * mh)
      } : null;
      return { w: w, h: h, ly: ly, x: it.x0 * mw, y: it.seg.y0 * mh };
    });
  }

  function fitScale(rects, box, opts, H) {
    var zw = (opts.zoomW != null ? opts.zoomW : 100) / 100;
    var zh = (opts.zoomH != null ? opts.zoomH : 100) / 100;
    var ls = (opts.lyricScale != null ? opts.lyricScale : 100) / 100;
    var maxS = Infinity;
    rects.forEach(function (r) {
      maxS = Math.min(maxS, box.w / (r.w * zw));
      if (r.ly) maxS = Math.min(maxS, box.w / (r.ly.w * zw * ls));
    });
    var gapH = H * 0.018, lyGap = H * 0.010;
    var hsum = 0, fixed = 0;
    rects.forEach(function (r) {
      hsum += r.h * zh + (r.ly ? r.ly.h * zh * ls : 0);
      if (r.ly) fixed += lyGap;
    });
    fixed += gapH * Math.max(0, rects.length - 1);
    var sH = (box.h - fixed) / Math.max(1, hsum);
    return Math.max(0.0001, Math.min(maxS, sH));
  }

  function groupHeight(group) {
    var h = 0;
    group.forEach(function (it) { h += (it.seg.sy1 - it.seg.y0); });
    return h;
  }

  function autoCount(p, items, box, opts) {
    var best = 1;
    if (!items.length) return 1;
    var mw = 1600, mh = 1600 * (p.h / p.w) * (p.X1 - p.X0 || 1);
    for (var k = 2; k <= 4 && k <= items.length; k++) {
      var g = items.slice(0, k);
      var rects = itemRects(g, mw, mh);
      var sc = fitScale(rects, box, opts, 900);
      var avg = 0;
      rects.forEach(function (r) { avg += r.h * sc; });
      avg /= k;
      if (avg >= box.h * 0.17) best = k; else break;
    }
    return best;
  }

  /* ── 4) 한 장 그리기 ──────────────────────────────────────── */
  function drawCover(cx, img, W, H) {
    var iw = img.naturalWidth || img.width, ih = img.naturalHeight || img.height;
    var s = Math.max(W / iw, H / ih);
    var dw = iw * s, dh = ih * s;
    try { cx.filter = 'blur(' + Math.max(1, Math.round(W * 0.004)) + 'px)'; } catch (e) {}
    cx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
    try { cx.filter = 'none'; } catch (e) {}
  }

  function drawBackground(cx, W, H, opts) {
    var th = THEMES[opts.theme] || THEMES.sunset;
    var img = (opts.theme === 'custom' && S.customBg) ? S.customBg : (th.bg ? S.bg[th.bg] : null);
    if (img) {
      drawCover(cx, img, W, H);
      var w = clamp((opts.wash != null ? opts.wash : 78) / 100, 0.2, 1);
      var aTop = w, aBot = Math.max(0.10, w - 0.38);
      var g = cx.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, rgba(th.wash, aTop));
      g.addColorStop(0.62, rgba(th.wash, (aTop + aBot) / 2));
      g.addColorStop(1, rgba(th.wash, aBot));
      cx.fillStyle = g;
      cx.fillRect(0, 0, W, H);
    } else {
      cx.fillStyle = th.bgColor || (th.dark ? '#0B0F14' : '#F7F2E8');
      cx.fillRect(0, 0, W, H);
    }
    return th;
  }

  function rgba(hex, a) {
    var h = String(hex || '#ffffff').replace('#', '');
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    var r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + a.toFixed(3) + ')';
  }

  function drawTitle(cx, W, H, th, title) {
    if (!title) return;
    var fs = Math.round(W * 0.0295);
    cx.save();
    cx.textAlign = 'left';
    cx.textBaseline = 'middle';
    cx.font = '800 ' + fs + 'px "Malgun Gothic","맑은 고딕","Noto Sans KR","Noto Sans CJK KR",sans-serif';
    cx.shadowColor = th.dark ? 'rgba(0,0,0,.55)' : 'rgba(255,255,255,.85)';
    cx.shadowBlur = fs * 0.35;
    cx.shadowOffsetY = Math.round(fs * 0.05);
    cx.fillStyle = th.gold;
    cx.fillText('\u266A ' + title, W * 0.042, H * 0.072);
    cx.restore();
  }

  function drawNum(cx, W, H, th, n, total) {
    var fs = Math.round(H * 0.026);
    cx.save();
    cx.textAlign = 'right';
    cx.textBaseline = 'alphabetic';
    cx.font = '700 ' + fs + 'px "Malgun Gothic","맑은 고딕","Noto Sans CJK KR",sans-serif';
    cx.fillStyle = th.dark ? 'rgba(240,244,255,.62)' : 'rgba(30,36,48,.5)';
    cx.fillText(n + ' / ' + total, W - W * 0.042, H - H * 0.035);
    cx.restore();
  }

  /* 한 띠를 그린다. bold = 가사를 진하게(살짝 겹쳐 그려 획을 두껍게) */
  function drawBand(cx, src, r, dx, dy, dw, dh, bold) {
    cx.drawImage(src, r.x, r.y, r.w, r.h, dx, dy, dw, dh);
    if (!bold) return;
    var o = Math.max(0.7, dh * 0.009);
    var prev = cx.globalAlpha;
    cx.globalAlpha = prev * 0.8;
    var offs = [[-o, 0], [o, 0], [0, -o], [0, o], [-o * 0.7, -o * 0.7], [o * 0.7, o * 0.7]];
    for (var i = 0; i < offs.length; i++) cx.drawImage(src, r.x, r.y, r.w, r.h, dx + offs[i][0], dy + offs[i][1], dw, dh);
    cx.globalAlpha = prev;
  }

  function renderSlide(slide, pages, opts, W) {
    W = W || 1600;
    var H = Math.round(W / SLIDE_ASPECT);
    var cv = canvas(W, H), cx = ctx2d(cv);
    cx.imageSmoothingEnabled = true;
    cx.imageSmoothingQuality = 'high';
    var th = drawBackground(cx, W, H, opts);
    if (opts.titleOn && opts.title) drawTitle(cx, W, H, th, opts.title);

    var p = pages[slide.pi];
    if (p && slide.items && slide.items.length) {
      var tint = tintOf(p, th.ink);
      var rects = itemRects(slide.items, tint.width, tint.height);
      var box = contentBox(W, H, opts);
      var ls = (opts.lyricScale != null ? opts.lyricScale : 100) / 100;
      var zw = (opts.zoomW != null ? opts.zoomW : 100) / 100;
      var zh = (opts.zoomH != null ? opts.zoomH : 100) / 100;
      var s = fitScale(rects, box, opts, H);
      var sx = s * zw, sy = s * zh;
      var gapH = H * 0.018, lyGap = H * 0.010;
      var tot = 0;
      rects.forEach(function (r, i) {
        tot += r.h * sy + (r.ly ? lyGap + r.ly.h * sy * ls : 0) + (i ? gapH : 0);
      });
      var offX = (opts.offX || 0) * box.w / 100, offY = (opts.offY || 0) * box.h / 100;
      var y = box.y + (box.h - tot) / 2 + offY;
      rects.forEach(function (r, i) {
        if (i) y += gapH;
        var dx = box.x + (box.w - r.w * sx) / 2 + offX;
        drawBand(cx, tint, r, dx, y, r.w * sx, r.h * sy, false);
        y += r.h * sy;
        if (r.ly) {
          y += lyGap;
          var lw = Math.min(box.w * 1.02, r.ly.w * sx * ls);
          var lh = r.ly.h * sy * ls;
          var dxl = dx + (r.w * sx - lw) / 2;
          drawBand(cx, tint, r.ly, dxl, y, lw, lh, !!opts.lyricBold);
          y += lh;
        }
      });
    }
    if (opts.num) drawNum(cx, W, H, th, slide.index + 1, opts.total || 1);
    return cv;
  }

  /* ── 5) 내보내기용 JPEG ──────────────────────────────────── */
  function slideJpeg(slide, pages, opts, W) {
    var cv = renderSlide(slide, pages, opts, W || 2560);
    return new Promise(function (res) {
      cv.toBlob(function (b) {
        var fr = new FileReader();
        fr.onload = function () {
          var s = String(fr.result), i = s.indexOf(',');
          var bin = atob(s.slice(i + 1));
          var arr = new Uint8Array(bin.length);
          for (var k = 0; k < bin.length; k++) arr[k] = bin.charCodeAt(k);
          res({ data: arr, ext: 'jpg' });
        };
        fr.readAsDataURL(b);
      }, 'image/jpeg', 0.93);
    });
  }

  global.ScoreCore = {
    THEMES: THEMES,
    init: init,
    loadFiles: loadFiles,
    prepare: prepare,
    ready: ready,
    deskew: deskew,
    estimateSkew: estimateSkew,
    loadImage: loadImage,
    setCustomBg: function (img) { S.customBg = img; },
    customBg: function () { return S.customBg; },
    analyze: analyze,
    segs: computeSegs,
    setLines: setLines,
    addLineAt: addLineAt,
    addLineAtLargestGap: addLineAtLargestGap,
    removeLine: removeLine,
    moveLine: moveLine,
    autoLines: function (p) { return (p.aut || []).slice(); },
    resetLines: resetLines,
    /* 세로(마디) 분할 */
    bars: autoBars,
    barXs: barXs,
    setLinesV: setLinesV,
    addLineV: addLineV,
    removeLineV: removeLineV,
    moveLineV: moveLineV,
    clearBars: clearBars,
    /* 위 자르기 */
    setTopCut: setTopCut,
    topCutOf: function (p) {
      if (p.topCut != null) return p.topCut;
      if (p.headTrim != null && p._an) return p.headTrim / p._an.ah;
      return 0;
    },
    /* 가사 줄 */
    nudgeLyric: nudgeLyric,
    growLyric: growLyric,
    splitLyric: splitLyric,
    dropLyric: dropLyric,
    redetectLyrics: redetectLyrics,
    pageVerseCount: pageVerseCount,
    /* 슬라이드 */
    buildSlides: buildSlides,
    renderSlide: renderSlide,
    slideJpeg: slideJpeg,
    release: release,
    releaseAll: function (pages) { (pages || []).forEach(release); }
  };
})(window);
