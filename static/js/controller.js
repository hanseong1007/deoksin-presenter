/* 덕신예배송출기 — 컨트롤러 */
(function () {
  const $ = (id) => document.getElementById(id);
  const uid = () => Math.random().toString(36).slice(2, 10);
  let LIB = { texts: [], lyrics: [], order: [], audio: [], video: [], images: [],
              standby: {}, style: {}, yt_recent: [] };
  let ST = null;
  let curTab = 'text';
  let sel = { text: null, lyric: null };
  let deck = null, deckId = '', slideIndex = 0, selectedShape = null, deckDirty = false;
  let viewStep = 0, PP = null;
  let currentImage = null;
  let styleTimer = null;
  let lastVideoConverting = false;
  let lastVideoJobs = {};
  let lastVideoJobKeys = '';
  let lastVideoJobsDone = false;
  // 성경 탭 상태
  const BV = { versions: [], books: [], chapters: [], verses: [], templates: [], fonts: { system: [], uploaded: [] },
               version: '', book: '', chapter: 1, compareMode: 'none', loaded: false, searchResults: [] };
  let bibleTimer = null;
  let bImportToken = null;

  // ------------------------------------------------------------ 공통
  async function api(path, opts) {
    const r = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}));
    if (!r.ok) {
      let msg = r.status + ' ' + r.statusText;
      try { const j = await r.json(); if (j.error) msg = j.error; } catch (e) {}
      throw new Error(msg);
    }
    return r.json();
  }
  function toast(msg, kind) {
    const t = document.createElement('div');
    t.className = 'toast ' + (kind || '');
    t.textContent = msg;
    $('toasts').appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .3s'; }, 2600);
    setTimeout(() => t.remove(), 3000);
  }
  function doAction(action, extra) {
    return api('/api/do', { method: 'POST', body: JSON.stringify(Object.assign({ action }, extra || {})) })
      .then((r) => { if (r.state) applyState(r.state); return r; })
      .catch((e) => { toast('실행 실패: ' + e.message, 'err'); throw e; });
  }
  function fmt(t) {
    if (!t || !isFinite(t)) return '0:00';
    t = Math.max(0, Math.floor(t));
    const m = Math.floor(t / 60), s = t % 60;
    return m + ':' + String(s).padStart(2, '0');
  }
  function escapeHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // 서버(app.py _chunks)와 같은 규칙으로 페이지 수를 센다: 빈 줄·[1절]·[후렴] 표시로 절을 나눔
  const STANZA_LABEL = /^\s*(?:제?\s*\d{1,2}\s*절|[1-9]\s*[.)]|후렴(?:구|절)?|찬양\s*후렴|refrain|chorus)\s*[:：.]?\s*$/i;
  function countChunks(body, maxLines) {
    const raw = String(body || '').replace(/\r/g, '').split('\n');
    const ml = Math.max(1, parseInt(maxLines, 10) || 2);
    let pages = 0, cur = 0;
    const flush = () => { if (cur > 0) { pages += Math.ceil(cur / ml); cur = 0; } };
    raw.forEach((ln) => {
      const s = (ln || '').trim();
      if (!s) { flush(); return; }
      if (s.length <= 14 && STANZA_LABEL.test(s)) { flush(); return; }
      cur += 1;
    });
    flush();
    return Math.max(1, pages);
  }

  // ------------------------------------------------------------ 상태 반영
  const SCREEN_LABEL = { standby: '대기화면', text: '자막', bible: '성경', slide: 'PPT', image: '사진',
                         video: '동영상', youtube: '유튜브', blank: '배경만',
                         powerpoint: 'PowerPoint' };

  function applyState(s) {
    ST = s;
    const out = (s.clients && s.clients.output) || 0;
    const rem = (s.clients && s.clients.remote) || 0;
    $('chipOut').classList.toggle('on', out > 0);
    $('chipRemote').classList.toggle('on', rem > 0);
    $('chipRemote').lastChild.textContent = '리모컨 ' + rem;
    $('mBlack').classList.toggle('active', !!s.black);

    let label = s.black ? '블랙' : (SCREEN_LABEL[s.screen] || s.screen);
    let now = label, sub = '';
    if (s.black) { now = '⬛ 블랙 화면'; sub = '화면을 가렸습니다'; }
    else if (s.screen === 'standby') { now = '대기화면'; sub = (s.standby && s.standby.sub) || ''; }
    else if (s.screen === 'text' || s.screen === 'blank') {
      const t = s.text || {};
      if (s.screen === 'blank') { now = '자막 없음 (배경만)'; sub = t.title || ''; }
      else {
        now = (t.title ? t.title : (t.lines && t.lines[0]) || '자막');
        const chunk = t.chunk_count > 1 ? ' (' + (t.chunk + 1) + '/' + t.chunk_count + ')' : '';
        sub = '자막' + chunk + (t.kind === 'lyrics' ? ' · 찬양' : t.kind === 'order' ? ' · 예배순서' : '') +
          (t.stanza ? ' · ' + t.stanza : '');
      }
    } else if (s.screen === 'bible') {
      const b = s.bible || {};
      now = b.title || '성경';
      const cmp = b.compare_mode && b.compare_mode !== 'none'
        ? ' · ' + (b.version_name || '') + ' vs ' + (b.compare_name || '') : ' · ' + (b.version_name || '');
      sub = '성경' + cmp + (b.slide_count > 1 ? ' (' + ((b.index || 0) + 1) + '/' + b.slide_count + ')' : '');
    } else if (s.screen === 'slide') {
      now = 'PPT ' + (s.slide.index + 1) + ' / ' + s.slide.total;
      sub = s.slide.name || '';
    } else if (s.screen === 'image') { now = '사진'; sub = s.image.name || ''; }
    else if (s.screen === 'video') { now = '동영상'; sub = s.video.name || ''; }
    else if (s.screen === 'youtube') { now = '유튜브'; sub = s.yt.title || ''; }
    else if (s.screen === 'powerpoint') { now = '🖥️ PowerPoint 원본'; sub = (s.ppt && s.ppt.file) || ''; }
    $('chipNow').textContent = label + (now !== label ? ' · ' + now : '');
    $('nowText').textContent = now;
    $('nowSub').textContent = sub;
    $('screenLabel').textContent = label;

    // 재생 상태 표시
    const a = s.audio || {};
    $('audioNow').textContent = a.name || '재생 중인 음악 없음';
    $('audioToggle').textContent = a.playing ? '⏸' : '▶';
    $('audioVol').value = Math.round((a.volume == null ? 0.8 : a.volume) * 100);
    $('audioRepeat').value = a.repeat || 'all';
    $('audioDur').textContent = fmt(a.duration);
    $('audioCur').textContent = fmt(a.time != null ? a.time : a.seek);
    if (!audioDragging && a.duration) $('audioSeek').value = Math.round(((a.time || 0) / a.duration) * 1000);

    const v = s.video || {};
    $('videoNow').textContent = v.name ? v.name + (v.converting ? ' — H.264로 변환 중…' : '') : '선택한 동영상 없음';
    $('videoStatus').textContent = v.converting
      ? ('🎞️ H.265 등 지원하지 않는 영상을 H.264로 바꾸는 중' + (v.convert_pct ? ' (' + v.convert_pct + '%)' : ' — 잠시만 기다려 주세요'))
      : (v.error ? ('⚠️ ' + v.error) : '');
    $('videoStatus').style.color = v.error ? '#ff8a8a' : '#ffb454';
    if (lastVideoConverting && !v.converting) {
      if (v.error) toast(v.error, 'err');
      else toast('동영상을 H.264로 변환해 재생했습니다.', 'ok');
    }
    lastVideoConverting = !!v.converting;
    // 업로드한 동영상의 백그라운드 변환 진행률 배지 갱신
    const vj = s.video_jobs || {};
    const vkeys = Object.keys(vj).filter((k) => vj[k] && vj[k].status === 'converting').sort().join('|');
    if (vkeys !== lastVideoJobKeys) {
      const before = lastVideoJobKeys ? lastVideoJobKeys.split('|') : [];
      const nowKeys = vkeys ? vkeys.split('|') : [];
      const newJobs = nowKeys.some((k) => before.indexOf(k) < 0);
      const finished = before.some((k) => nowKeys.indexOf(k) < 0);
      if (finished) {
        // 변환이 끝난 동영상이 있으면 라이브러리를 다시 불러온다(주소가 _h264.mp4로 바뀜)
        loadLibrary().then(() => { if (!lastVideoJobsDone) { lastVideoJobsDone = true; toast('동영상 변환이 끝났습니다.', 'ok'); setTimeout(() => { lastVideoJobsDone = false; }, 4000); } });
      } else if (newJobs) {
        // 다른 곳(휴대폰 등)에서 올려 변환이 시작된 경우에도 목록에 바로 보이게 한다
        loadLibrary();
      }
      lastVideoJobKeys = vkeys;
    }
    lastVideoJobs = vj;
    paintVideoJobs();
    if (ST && $('bPosInfo') && s.bible && s.bible.slide_count) {
      $('bPosInfo').textContent = ((s.bible.index || 0) + 1) + ' / ' + s.bible.slide_count;
    }
    $('videoToggle').textContent = v.playing ? '⏸' : '▶';
    $('videoVol').value = Math.round((v.volume == null ? 0.9 : v.volume) * 100);
    $('videoRepeat').checked = !!v.repeat;
    $('videoDur').textContent = fmt(v.duration);
    $('videoCur').textContent = fmt(v.time != null ? v.time : v.seek);
    if (!videoDragging && v.duration) $('videoSeek').value = Math.round(((v.time || 0) / v.duration) * 1000);

    const yt = s.yt || {};
    $('ytVol').value = Math.round((yt.volume == null ? 0.9 : yt.volume) * 100);
    if (yt.play_url && yt.title) {
      const live = yt.is_live ? ' (실시간)' : '';
      if (yt.kind === 'embed') {
        $('ytStatus').textContent = '기본 재생(임베드) 모드 · ' + yt.title + live + ' — 광고가 나올 수 있습니다.';
      } else {
        $('ytStatus').textContent = '광고 없이 재생 중: ' + yt.title + live;
      }
    }

    if (LIB.style && s.style) LIB.style = Object.assign({}, LIB.style, s.style);
    updateLyricChunkInfo();
  }

  // ------------------------------------------------------------ 라이브러리
  async function loadLibrary() {
    LIB = await api('/api/library');
    renderTextList(); renderLyricList(); renderOrder(); renderImages();
    renderAudio(); renderVideo(); renderYtRecent(); fillStandby(); fillStyle();
    if (LIB.texts.length) selectText(LIB.texts[0].id, false);
    if (LIB.lyrics.length) selectLyric(LIB.lyrics[0].id, false);
  }
  async function saveLib(partial) {
    const r = await api('/api/library', { method: 'POST', body: JSON.stringify(partial) });
    LIB = r.library;
    return r;
  }

  // ------------------------------------------------------------ 탭
  document.querySelectorAll('.tab').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });
  function switchTab(tab) {
    curTab = tab;
    document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    document.querySelectorAll('.panel').forEach((p) => p.classList.toggle('active', p.dataset.panel === tab));
    document.body.classList.toggle('tab-ppt', tab === 'ppt');
    if (tab === 'ppt') { loadDecks(); setTimeout(fitCanvas, 80); }
    if (tab === 'bible') ensureBibleLoaded();
    setTimeout(fitCanvas, 120);
  }

  // ------------------------------------------------------------ 자막
  function textMatches(t, q) {
    if (!q) return true;
    q = q.toLowerCase();
    return (t.title || '').toLowerCase().includes(q) || (t.body || '').toLowerCase().includes(q);
  }
  function renderTextList() {
    const q = ($('textSearch').value || '').trim();
    const items = LIB.texts.filter((t) => textMatches(t, q));
    $('textCount').textContent = LIB.texts.length;
    const box = $('textList');
    box.innerHTML = '';
    items.forEach((t, i) => {
      const row = document.createElement('div');
      row.className = 'li' + (sel.text === t.id ? ' active' : '');
      row.innerHTML = '<div class="lt">' + escapeHtml(t.title || '(제목 없음)') +
        '<span class="badge">' + ((t.body || '').split('\n').filter((x) => x.trim()).length) + '줄</span></div>' +
        '<div class="lb">' + escapeHtml((t.body || '').split('\n')[0] || '') + '</div>';
      row.addEventListener('click', () => selectText(t.id, true));
      row.addEventListener('dblclick', () => showText(t.id));
      box.appendChild(row);
    });
    if (!items.length) box.innerHTML = '<div class="li muted">저장된 자막이 없습니다. [＋ 새 자막]을 눌러 추가하세요.</div>';
  }
  function selectText(id, scroll) {
    sel.text = id;
    const t = LIB.texts.find((x) => x.id === id);
    $('textTitle').value = t ? t.title || '' : '';
    $('textBody').value = t ? t.body || '' : '';
    if (t) {
      const ml = (ST && ST.style && ST.style.max_lines) || LIB.style.max_lines || 2;
      const n = countChunks(t.body || '', ml);
      $('textChunkInfo').textContent = n > 1 ? (n + '장') : '';
    } else {
      $('textChunkInfo').textContent = '';
    }
    renderTextList();
    if (scroll) $('textBody').focus();
  }
  function currentTextValues() {
    return { title: $('textTitle').value.trim(), body: $('textBody').value.replace(/\r/g, '') };
  }
  async function saveText(silent) {
    if (!sel.text) sel.text = uid();
    const vals = currentTextValues();
    let t = LIB.texts.find((x) => x.id === sel.text);
    if (!t) { t = { id: sel.text, title: '', body: '' }; LIB.texts.push(t); }
    t.title = vals.title; t.body = vals.body;
    await saveLib({ texts: LIB.texts });
    renderTextList();
    if (!silent) toast('자막을 저장했습니다.', 'ok');
  }
  async function showText(id) {
    if (id && id !== sel.text) selectText(id, false);
    if (!sel.text) { toast('먼저 자막을 선택하세요.', 'err'); return; }
    await saveText(true);
    await doAction('text.show', { kind: 'text', item_id: sel.text, chunk: 0 });
  }
  $('textSearch').addEventListener('input', renderTextList);
  $('btnTextNew').addEventListener('click', () => {
    const t = { id: uid(), title: '새 자막', body: '' };
    LIB.texts.unshift(t);
    renderTextList();
    selectText(t.id, true);
    $('textTitle').select();
  });
  $('btnTextSave').addEventListener('click', () => saveText(false));
  $('btnTextShow').addEventListener('click', () => showText());
  $('btnTextDelete').addEventListener('click', async () => {
    if (!sel.text) return;
    if (!confirm('이 자막을 삭제할까요?')) return;
    LIB.texts = LIB.texts.filter((x) => x.id !== sel.text);
    sel.text = LIB.texts[0] ? LIB.texts[0].id : null;
    await saveLib({ texts: LIB.texts });
    renderTextList();
    if (sel.text) selectText(sel.text, false);
    toast('삭제했습니다.');
  });
  $('btnTextPrev').addEventListener('click', () => nav('prev'));
  $('btnTextNext').addEventListener('click', () => nav('next'));
  $('textBody').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); showText(); }
  });

  // ------------------------------------------------------------ 찬양
  function renderLyricList() {
    const q = ($('lyricSearch').value || '').trim().toLowerCase();
    const items = LIB.lyrics.filter((t) => !q || (t.title || '').toLowerCase().includes(q) ||
      (t.body || '').toLowerCase().includes(q));
    $('lyricCount').textContent = LIB.lyrics.length;
    const box = $('lyricList');
    box.innerHTML = '';
    items.forEach((t) => {
      const row = document.createElement('div');
      row.className = 'li' + (sel.lyric === t.id ? ' active' : '');
      row.innerHTML = '<div class="lt">' + escapeHtml(t.title || '(제목 없음)') + '</div>' +
        '<div class="lb">' + escapeHtml((t.body || '').split('\n')[0] || '') + '</div>';
      row.addEventListener('click', () => selectLyric(t.id, true));
      row.addEventListener('dblclick', () => showLyric(t.id));
      box.appendChild(row);
    });
    if (!items.length) box.innerHTML = '<div class="li muted">저장된 찬양이 없습니다. [＋ 새 찬양]을 눌러 추가하세요.</div>';
  }
  function selectLyric(id, focus) {
    sel.lyric = id;
    const t = LIB.lyrics.find((x) => x.id === id);
    $('lyricTitle').value = t ? t.title || '' : '';
    $('lyricBody').value = t ? t.body || '' : '';
    updateLyricChunkInfo();
    renderLyricList();
    if (focus) $('lyricBody').focus();
  }
  function updateLyricChunkInfo() {
    const el = $('lyricChunkInfo');
    if (!el) return;
    const t = LIB.lyrics.find((x) => x.id === sel.lyric);
    if (!t) { el.textContent = ''; return; }
    const ml = (ST && ST.style && ST.style.max_lines) || LIB.style.max_lines || 2;
    const body = $('lyricBody') ? $('lyricBody').value : (t.body || '');
    const n = countChunks(body, ml);
    const showing = ST && ST.screen === 'text' && ST.text && ST.text.kind === 'lyrics' && ST.text.item_id === t.id;
    el.textContent = showing && ST.text.chunk_count > 1
      ? ((ST.text.chunk + 1) + ' / ' + ST.text.chunk_count + '장')
      : (n > 1 ? (n + '장') : '');
  }
  async function saveLyric(silent) {
    if (!sel.lyric) sel.lyric = uid();
    let t = LIB.lyrics.find((x) => x.id === sel.lyric);
    if (!t) { t = { id: sel.lyric, title: '', body: '' }; LIB.lyrics.push(t); }
    t.title = $('lyricTitle').value.trim();
    t.body = $('lyricBody').value.replace(/\r/g, '');
    await saveLib({ lyrics: LIB.lyrics });
    renderLyricList();
    if (!silent) toast('찬양 가사를 저장했습니다.', 'ok');
  }
  async function showLyric(id) {
    if (id && id !== sel.lyric) selectLyric(id, false);
    if (!sel.lyric) { toast('먼저 찬양을 선택하세요.', 'err'); return; }
    await saveLyric(true);
    await doAction('text.show', { kind: 'lyrics', item_id: sel.lyric, chunk: 0 });
  }
  $('lyricSearch').addEventListener('input', renderLyricList);
  $('btnLyricNew').addEventListener('click', () => {
    const t = { id: uid(), title: '새 찬양', body: '' };
    LIB.lyrics.unshift(t);
    renderLyricList();
    selectLyric(t.id, true);
  });
  $('btnLyricSave').addEventListener('click', () => saveLyric(false));
  $('btnLyricShow').addEventListener('click', () => showLyric());
  $('btnLyricPrev').addEventListener('click', () => nav('prev'));
  $('btnLyricNext').addEventListener('click', () => nav('next'));
  $('lyricBody').addEventListener('input', updateLyricChunkInfo);
  $('btnLyricDelete').addEventListener('click', async () => {
    if (!sel.lyric) return;
    if (!confirm('이 찬양을 삭제할까요?')) return;
    LIB.lyrics = LIB.lyrics.filter((x) => x.id !== sel.lyric);
    sel.lyric = LIB.lyrics[0] ? LIB.lyrics[0].id : null;
    await saveLib({ lyrics: LIB.lyrics });
    renderLyricList();
    if (sel.lyric) selectLyric(sel.lyric, false);
  });

  // ------------------------------------------------------------ 예배 순서
  function renderOrder() {
    const body = $('orderBody');
    body.innerHTML = '';
    LIB.order.forEach((o, i) => {
      const tr = document.createElement('tr');
      tr.innerHTML =
        '<td class="tnum">' + (i + 1) + '</td>' +
        '<td><input data-f="time" value="' + escapeHtml(o.time || '') + '" placeholder="11:00"></td>' +
        '<td><input data-f="title" value="' + escapeHtml(o.title || '') + '" placeholder="순서 이름"></td>' +
        '<td><input data-f="who" value="' + escapeHtml(o.who || '') + '" placeholder="담당"></td>' +
        '<td><input data-f="note" value="' + escapeHtml(o.note || '') + '" placeholder="메모"></td>' +
        '<td><div class="row" style="gap:4px"><button class="btn small" data-act="show">▶</button>' +
        '<button class="btn small ghost" data-act="up">↑</button>' +
        '<button class="btn small ghost" data-act="down">↓</button>' +
        '<button class="btn small danger" data-act="del">✕</button></div></td>';
      tr.querySelectorAll('input').forEach((inp) => {
        inp.addEventListener('input', () => {
          // 저장이 끝나 LIB 가 새로 바뀌어도 같은 id 의 항목을 찾아 고친다
          const cur = LIB.order.find((x) => x.id === o.id) || o;
          cur[inp.dataset.f] = inp.value;
        });
      });
      tr.querySelector('[data-act="show"]').addEventListener('click', async () => {
        await saveOrder(true);
        if (o.ref) {
          await doAction('bible.show', { ref: o.ref, version: o.version || undefined });
        } else {
          await doAction('text.show', { kind: 'order', item_id: o.id, chunk: 0 });
        }
      });
      tr.querySelector('[data-act="up"]').addEventListener('click', () => moveOrder(i, -1));
      tr.querySelector('[data-act="down"]').addEventListener('click', () => moveOrder(i, 1));
      tr.querySelector('[data-act="del"]').addEventListener('click', async () => {
        LIB.order.splice(i, 1);
        await saveLib({ order: LIB.order });
        renderOrder();
      });
      body.appendChild(tr);
    });
    if (ST && ST.screen === 'text' && ST.text && ST.text.kind === 'order') {
      const idx = LIB.order.findIndex((x) => x.id === ST.text.item_id);
      if (idx >= 0 && body.children[idx]) body.children[idx].classList.add('now');
    }
  }
  function moveOrder(i, d) {
    const j = i + d;
    if (j < 0 || j >= LIB.order.length) return;
    const [x] = LIB.order.splice(i, 1);
    LIB.order.splice(j, 0, x);
    saveLib({ order: LIB.order }).then(renderOrder);
  }
  async function saveOrder(silent) {
    await saveLib({ order: LIB.order });
    if (!silent) toast('예배 순서를 저장했습니다.', 'ok');
  }
  $('btnOrderAdd').addEventListener('click', async () => {
    LIB.order.push({ id: uid(), time: '', title: '새 순서', who: '', note: '' });
    renderOrder();
    await saveLib({ order: LIB.order });
  });
  $('btnOrderSave').addEventListener('click', () => saveOrder(false));
  $('btnOrderStart').addEventListener('click', async () => {
    if (!LIB.order.length) return;
    await saveOrder(true);
    await doAction('text.show', { kind: 'order', item_id: LIB.order[0].id, chunk: 0 });
  });

  // ------------------------------------------------------------ PPT
  async function loadDecks(selectId, force) {
    const r = await api('/api/pptx');
    const selEl = $('deckSelect');
    selEl.innerHTML = '';
    if (!r.decks.length) {
      selEl.innerHTML = '<option value="">등록된 PPT 없음</option>';
      deck = null; deckId = ''; $('slideRail').innerHTML = ''; $('pptCanvas').innerHTML =
        '<div style="display:grid;place-items:center;height:100%;color:#4a5a78;font-size:14px">[📂 PPTX 등록]으로 파워포인트 파일(.pptx · .ppt)을 올려 주세요.</div>';
      $('slidePos').textContent = '- / -'; $('deckInfo').textContent = '';
      updateAspectBanner();
      return;
    }
    r.decks.forEach((d) => {
      const o = document.createElement('option');
      o.value = d.id;
      const tag = d.converted_16x9 ? ' [16:9 변환됨]' : (d.is_4x3 ? ' [4:3]' : (d.is_16x9 ? '' : ' [' + (d.aspect_label || '') + ']'));
      o.textContent = d.name + ' (' + d.slides + '장' + tag + ')';
      selEl.appendChild(o);
    });
    const target = selectId || deckId || r.decks[0].id;
    selEl.value = target;
    if (force || target !== deckId || !deck) await openDeck(target);
  }
  async function openDeck(id) {
    if (!id) return;
    const r = await api('/api/pptx/' + encodeURIComponent(id));
    deck = r.deck; deckId = deck.id; slideIndex = 0; selectedShape = null; deckDirty = false;
    viewStep = 0;
    $('stepMode').checked = deck.step_mode !== false;
    $('slideAudioChk').checked = deck.slide_audio !== false;
    const pngMode = deck.render === 'powerpoint-png';
    const ai = aspectInfo(deck);
    const conv = deck.aspect_converted || null;
    const aspectText = conv ? '16:9 변환됨' : (ai.is16 ? '16:9' : ai.label);
    $('deckInfo').textContent = deck.slides.length + '장 · ' + aspectText + ' · ' + (deck.name || '') +
      (pngMode ? ' · PowerPoint PNG(원본 그대로)' : '');
    $('deckSelect').value = deckId;
    updatePngButton();
    updateAspectBanner();
    renderRail(); renderSlideEditor();
  }
  function updatePngButton() {
    const btn = $('btnDeckPng');
    if (!btn) return;
    const ok = !!(PP && PP.available && deck && deck.source && deck.render !== 'powerpoint-png');
    btn.disabled = !ok;
    if (!PP || !PP.available) btn.title = (PP && PP.message) || 'Windows PC에 Microsoft PowerPoint가 있어야 합니다.';
    else if (!deck) btn.title = '먼저 PPT를 불러오세요.';
    else if (deck.render === 'powerpoint-png') btn.title = '이미 PowerPoint PNG로 가져온 덱입니다.';
    else if (!deck.source) btn.title = '원본 pptx 파일이 없어 다시 가져올 수 없습니다.';
    else btn.title = '이 PPT를 PowerPoint로 고화질 PNG 슬라이드로 다시 가져옵니다 (깨짐 0%)';
  }
  function renderRail() {
    const rail = $('slideRail');
    rail.innerHTML = '';
    if (!deck) return;
    deck.slides.forEach((s, i) => {
      const th = document.createElement('div');
      th.className = 'thumb' + (i === slideIndex ? ' active' : '');
      const n = document.createElement('div'); n.className = 'n'; n.textContent = i + 1;
      const inner = document.createElement('div');
      inner.style.cssText = 'position:absolute;inset:0';
      th.appendChild(inner); th.appendChild(n);
      th.addEventListener('click', () => { slideIndex = i; selectedShape = null; renderRail(); renderSlideEditor(); });
      rail.appendChild(th);
      requestAnimationFrame(() => {
        window.renderSlide(inner, s, deck, {});
        inner.style.pointerEvents = 'none';
      });
    });
  }
  function fitCanvas() {
    const box = $('canvasBox');
    const canvas = $('pptCanvas');
    if (!deck || !box || !canvas) return;
    const aw = box.clientWidth, ah = box.clientHeight;
    if (!aw || !ah) return;
    const ar = deck.width / deck.height;
    let w = aw, h = w / ar;
    if (h > ah) { h = ah; w = h * ar; }
    canvas.style.width = Math.floor(w) + 'px';
    canvas.style.height = Math.floor(h) + 'px';
    canvas.style.flex = 'none';
    if (deck.slides[slideIndex]) {
      window.renderSlide(canvas, deck.slides[slideIndex], deck,
        { editable: true, selectedId: selectedShape, step: deck.step_mode === false ? undefined : viewStep });
    }
  }
  function renderSlideEditor() {
    if (!deck || !deck.slides[slideIndex]) return;
    const slide = deck.slides[slideIndex];
    $('slidePos').textContent = (slideIndex + 1) + ' / ' + deck.slides.length;
    $('slideBg').value = slide.bg || '#000000';
    const total = (slide.steps || []).length;
    if (deck.step_mode === false) viewStep = total;
    viewStep = Math.max(0, Math.min(viewStep, total));
    $('stepPos').textContent = viewStep + ' / ' + total;
    $('stepHint').textContent = total ? '' : '이 슬라이드는 애니메이션이 없습니다.';
    $('btnStepPrev').disabled = !(deck.step_mode !== false && viewStep > 0);
    $('btnStepNext').disabled = !(deck.step_mode !== false && viewStep < total);
    fitCanvas();
    renderShapeTools();
  }
  function selectedShapeObj() {
    if (!deck) return null;
    const slide = deck.slides[slideIndex];
    return (slide.shapes || []).find((s) => s.id === selectedShape) || null;
  }
  function renderShapeTools() {
    const sh = selectedShapeObj();
    $('shapeEmpty').style.display = sh ? 'none' : '';
    $('shapeTools').style.display = sh ? '' : 'none';
    if (!sh) return;
    if (sh.type === 'text') {
      $('shapeText').value = (sh.paragraphs || []).map((p) => p.text).join('\n');
      $('shapeText').disabled = false;
      const p0 = (sh.paragraphs || [])[0] || {};
      $('shapeSize').value = Math.round(p0.size || 18);
      $('shapeColor').value = (p0.color || '#ffffff').slice(0, 7);
      $('shapeBold').checked = !!p0.bold;
      $('shapeAlign').value = p0.align || sh.align || 'center';
      $('shapeValign').value = sh.valign || 'middle';
    } else {
      $('shapeText').value = sh.type === 'image' ? '(사진)' : sh.type === 'table' ? '(표)' : '';
      $('shapeText').disabled = true;
    }
    $('shapeX').value = Math.round(sh.x * 100);
    $('shapeY').value = Math.round(sh.y * 100);
    $('shapeW').value = Math.round(sh.w * 100);
    $('shapeH').value = Math.round(sh.h * 100);
  }
  function markDirty() {
    deckDirty = true;
    if (deck) { deck.slides[slideIndex]._dirty = true; }
    $('deckInfo').textContent = (deck ? deck.slides.length + '장 · ' : '') + '수정됨 (저장 필요)';
    renderSlideEditor();
  }
  $('pptCanvas').addEventListener('click', (e) => {
    if (!deck) return;
    const node = e.target.closest('.shape');
    selectedShape = node ? node.dataset.sid : null;
    renderSlideEditor();
  });
  // ------------------------------------------------------------ 4:3 → 16:9 (v1.4.1)
  const W16 = 12192000, H16 = 6858000;
  const CONVERT_MODES = { pad: '비율 유지 · 배경 채움', stretch: '가로 늘리기', fill: '폭 맞춤 확대' };
  let convertMode = 'pad';
  let pptBusyTimer = null;

  function aspectInfo(d) {
    const w = Number(d && d.width) || W16, h = Number(d && d.height) || H16;
    const r = w / h;
    const is16 = Math.abs(r - 16 / 9) < 0.05;
    const is43 = Math.abs(r - 4 / 3) < 0.08 || r < 1.65;
    let label = '기타';
    if (is16) label = '16:9';
    else if (Math.abs(r - 1.6) < 0.03) label = '16:10';
    else if (Math.abs(r - 4 / 3) < 0.08) label = '4:3';
    return { w: w, h: h, ratio: r, is16: is16, is43: is43,
      needs: is43 && !is16, label: label, badge: is43 ? '4:3' : label };
  }
  function convertParams(w0, h0, mode) {
    const W1 = W16, H1 = H16;
    if (mode === 'pad') {
      const s = Math.min(W1 / w0, H1 / h0);
      const cw = w0 * s, ch = h0 * s, ox = (W1 - cw) / 2, oy = (H1 - ch) / 2;
      return { ax: cw / W1, bx: ox / W1, ay: ch / H1, by: oy / H1, font: s };
    }
    if (mode === 'stretch') return { ax: 1, bx: 0, ay: 1, by: 0, font: H1 / h0 };
    const s = W1 / w0, ch = h0 * s, oy = (H1 - ch) / 2;
    return { ax: 1, bx: 0, ay: ch / H1, by: oy / H1, font: s };
  }
  // 서버(presenter/pptx_model.py convert_deck_16x9)와 같은 규칙으로 미리보기용 슬라이드를 변환한다
  function previewConvertSlide(slide, deck, mode) {
    const info = aspectInfo(deck);
    const p = convertParams(info.w, info.h, mode);
    const out = JSON.parse(JSON.stringify(slide));
    const r2 = (v) => Math.round(v * 100) / 100;
    const scalePara = (paras, f) => {
      (paras || []).forEach((q) => {
        if (q.size != null) q.size = r2(q.size * f);
        (q.runs || []).forEach((r) => { if (r.size != null) r.size = r2(r.size * f); });
      });
    };
    (out.shapes || []).forEach((sh) => {
      sh.x = Math.round((sh.x * p.ax + p.bx) * 100000) / 100000;
      sh.w = Math.round(sh.w * p.ax * 100000) / 100000;
      sh.y = Math.round((sh.y * p.ay + p.by) * 100000) / 100000;
      sh.h = Math.round(sh.h * p.ay * 100000) / 100000;
      if (Math.abs(p.font - 1) > 1e-6) {
        if (sh.size != null) sh.size = r2(sh.size * p.font);
        if (sh.radius_pt != null) sh.radius_pt = r2(sh.radius_pt * p.font);
        if (sh.line_width) sh.line_width = r2(sh.line_width * p.font);
        if (sh.insets) sh.insets = sh.insets.map((v) => r2(v * p.font));
        scalePara(sh.paragraphs, p.font);
        (sh.cells || []).forEach((row) => (row || []).forEach((c) => {
          if (!c) return;
          if (c.size != null) c.size = r2(c.size * p.font);
          if (c.insets) c.insets = c.insets.map((v) => r2(v * p.font));
          scalePara(c.paragraphs, p.font);
        }));
      }
    });
    return out;
  }
  function updateAspectBanner() {
    const bar = $('aspectBanner');
    if (!bar) return;
    if (!deck) { bar.style.display = 'none'; bar.innerHTML = ''; return; }
    const a = aspectInfo(deck);
    const conv = deck.aspect_converted || null;
    bar.style.display = '';
    if (conv && a.is16) {
      const label = conv.mode_label || CONVERT_MODES[conv.mode] || conv.mode || '';
      bar.className = 'aspectbanner ok';
      bar.innerHTML =
        '<span class="ab-badge">16:9</span>' +
        '<b>16:9로 변환됨</b><span class="small muted">방식: ' + escapeHtml(label) +
        (conv.from_label ? ' · 원본 ' + escapeHtml(conv.from_label) : '') + '</span>' +
        '<span class="ab-actions">' +
        '<button class="btn small" id="btnReconvert16x9">다른 방식으로 다시 변환</button>' +
        '<button class="btn small" id="btnRevert16x9">4:3 원본으로 되돌리기</button></span>';
      $('btnReconvert16x9').addEventListener('click', openConvertModal);
      $('btnRevert16x9').addEventListener('click', revert16x9);
      return;
    }
    if (a.needs) {
      bar.className = 'aspectbanner';
      bar.innerHTML =
        '<span class="ab-badge">4:3</span>' +
        '<b>이 PPT는 4:3 비율입니다</b>' +
        '<span class="small muted">16:9 화면에 맞게 바꾸면 여백·잘림 없이 깔끔하게 나갑니다.</span>' +
        '<span class="ab-actions"><button class="btn gold small" id="btnConvert16x9">16:9로 변환</button></span>';
      $('btnConvert16x9').addEventListener('click', openConvertModal);
      return;
    }
    bar.style.display = 'none';
    bar.innerHTML = '';
  }
  function renderConvertPreview() {
    if (!deck) return;
    const box = $('cmPreview');
    if (!box) return;
    box.innerHTML = '';
    const slide = previewConvertSlide(deck.slides[slideIndex], deck, convertMode);
    window.renderSlide(box, slide, { width: W16, height: H16 }, {});
    $('cmPreviewLabel').textContent = '16:9 미리보기 · ' + (slideIndex + 1) + '번 슬라이드 · ' + CONVERT_MODES[convertMode];
    const hints = {
      pad: '좌우 여백은 슬라이드 배경색(또는 배경 사진)으로 채워집니다. 글자·도형은 비율 그대로입니다.',
      stretch: '가로로 늘어나 도형·사진이 넓어 보입니다(글자 크기는 유지).',
      fill: '폭에 맞춰 확대되어 글자가 커지지만 위·아래가 잘릴 수 있습니다.'
    };
    $('cmHint').textContent = hints[convertMode] || '';
  }
  function setConvertMode(mode) {
    convertMode = CONVERT_MODES[mode] ? mode : 'pad';
    document.querySelectorAll('#cmOpts .cmopt').forEach((el) => {
      const on = el.getAttribute('data-mode') === convertMode;
      el.classList.toggle('on', on);
      const inp = el.querySelector('input[type=radio]');
      if (inp) inp.checked = on;
    });
    renderConvertPreview();
  }
  function openConvertModal() {
    if (!deck) return;
    const modal = $('convertModal');
    modal.hidden = false;
    modal.classList.add('open');
    setConvertMode((deck.aspect_converted && deck.aspect_converted.mode) || convertMode || 'pad');
  }
  function closeConvertModal() {
    const modal = $('convertModal');
    modal.classList.remove('open');
    modal.hidden = true;
  }
  async function showConvertedOnOutput() {
    if (!deck) return;
    if (ST && ST.screen === 'slide' && ST.slide && ST.slide.deck_id === deck.id) {
      await doAction('slide.show', { deck_id: deck.id, index: slideIndex,
        step: deck.step_mode === false ? 10 ** 6 : viewStep });
    }
  }
  async function applyConvert16x9(mode) {
    if (!deck || !deck.id) return;
    const btn = $('cmodalApply');
    const old = btn.textContent;
    btn.disabled = true; btn.textContent = '⏳ 16:9로 변환 중…';
    try {
      const r = await api('/api/pptx/' + encodeURIComponent(deck.id) + '/convert16x9', {
        method: 'POST', body: JSON.stringify({ mode: mode }) });
      if (!r.ok) throw new Error(r.error || '변환 실패');
      closeConvertModal();
      const id = deck.id;
      await loadDecks(id, true);
      await showConvertedOnOutput();
      toast('16:9로 변환했습니다 (' + (CONVERT_MODES[mode] || mode) + ')', 'ok');
    } catch (err) {
      toast('16:9 변환 실패: ' + err.message, 'err');
    } finally {
      btn.disabled = false; btn.textContent = old;
    }
  }
  async function revert16x9() {
    if (!deck) return;
    if (!confirm('16:9로 변환하기 전 4:3 원본으로 되돌릴까요?\n(변환 후에 고친 내용은 사라집니다)')) return;
    try {
      const r = await api('/api/pptx/' + encodeURIComponent(deck.id) + '/revert16x9', {
        method: 'POST', body: JSON.stringify({}) });
      if (!r.ok) throw new Error(r.error || '되돌리기 실패');
      const id = deck.id;
      await loadDecks(id, true);
      await showConvertedOnOutput();
      toast('4:3 원본으로 되돌렸습니다.', 'ok');
    } catch (err) {
      toast('되돌리기 실패: ' + err.message, 'err');
    }
  }
  document.querySelectorAll('#cmOpts input[name=cmMode]').forEach((inp) => {
    inp.addEventListener('change', () => { if (inp.checked) setConvertMode(inp.value); });
  });
  $('cmodalClose').addEventListener('click', closeConvertModal);
  $('cmodalCancel').addEventListener('click', closeConvertModal);
  $('cmodalApply').addEventListener('click', () => applyConvert16x9(convertMode));
  $('convertModal').addEventListener('click', (e) => { if (e.target === $('convertModal')) closeConvertModal(); });

  // PPT 가져오기 진행 안내 (버튼 비활성 + 경과 시간)
  function setPptBusy(on, opts) {
    const input = $('deckFile'); const lab = $('deckFileLabel'); const note = $('pptImportNote');
    if (pptBusyTimer) { clearInterval(pptBusyTimer); pptBusyTimer = null; }
    if (!input || !lab || !note) return;
    if (!on) {
      input.disabled = false;
      lab.textContent = '📂 PPTX 등록';
      note.style.display = 'none'; note.textContent = '';
      return;
    }
    opts = opts || {};
    const t0 = Date.now();
    const base = opts.note || '⏳ PPT 불러오는 중…';
    input.disabled = true;
    lab.textContent = opts.label || '⏳ PPT 불러오는 중…';
    note.style.display = '';
    const paint = () => {
      const sec = Math.floor((Date.now() - t0) / 1000);
      note.textContent = base + (sec >= 1 ? ' (' + sec + '초)' : '');
    };
    paint();
    pptBusyTimer = setInterval(paint, 1000);
  }

  $('deckSelect').addEventListener('change', (e) => openDeck(e.target.value));
  $('deckFile').addEventListener('change', async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const usePng = $('deckPng').checked;
    const auto16 = $('auto16x9') && $('auto16x9').checked;
    const convMode = ($('auto16x9Mode') && $('auto16x9Mode').value) || 'pad';
    const fd = new FormData(); fd.append('file', f);
    const q = [];
    if (usePng) q.push('render=png');
    if (auto16) q.push('convert_16x9=' + encodeURIComponent(convMode));
    const isPpt = /\.ppt$/i.test(f.name || '');
    const busyLabel = '⏳ PPT 불러오는 중…';
    let busyNote = '⏳ PPT 불러오는 중…';
    if (usePng) busyNote = '⏳ PowerPoint로 슬라이드를 이미지로 변환하므로 장수에 따라 수 초~수십 초 걸릴 수 있습니다';
    else if (isPpt) busyNote = '⏳ 구형 .ppt 파일을 .pptx로 자동 변환한 뒤 불러오는 중… (수 초~수십 초 걸릴 수 있습니다)';
    else if (auto16) busyNote = '⏳ PPT를 불러오는 중… (4:3이면 16:9로 자동 변환합니다)';
    setPptBusy(true, { label: busyLabel, note: busyNote });
    try {
      const url = '/api/pptx/upload' + (q.length ? '?' + q.join('&') : '');
      const r = await fetch(url, { method: 'POST', body: fd }).then((x) => x.json());
      if (!r.ok) throw new Error(r.error || '업로드 실패');
      await loadDecks(r.deck.id);
      const convNote = r.converted ? ' · 16:9 자동 변환됨(' + (CONVERT_MODES[convMode] || convMode) + ')' : '';
      const fromNote = r.from_ppt ? '구형 .ppt를 변환해 불러왔습니다: ' : 'PPT를 불러왔습니다: ';
      if (r.mode === 'png') toast('PowerPoint PNG로 깨짐 없이 가져왔습니다: ' + r.deck.name + convNote, 'ok');
      else if (r.deck && r.deck.warning_count) toast(fromNote + r.deck.name + convNote + ' — 일부 요소 ' + r.deck.warning_count + '건을 변환하지 못했습니다. PowerPoint PNG 가져오기를 써 보세요.', 'err');
      else toast(fromNote + r.deck.name + convNote, 'ok');
    } catch (err) { toast('PPT 등록 실패: ' + err.message, 'err'); }
    finally { setPptBusy(false); e.target.value = ''; }
  });
  $('btnDeckPng').addEventListener('click', async () => {
    if (!deck || !deck.source) return;
    if (!confirm('이 PPT를 PowerPoint로 고화질 PNG 슬라이드로 다시 가져올까요?\n원본 모양 그대로 나가지만 글자 편집과 한 컷씩 등장은 되지 않습니다.')) return;
    const btn = $('btnDeckPng');
    btn.disabled = true; btn.textContent = '⏳ PowerPoint에서 그림을 만드는 중...';
    setPptBusy(true, { label: '⏳ PPT 불러오는 중…',
      note: '⏳ PowerPoint로 슬라이드를 이미지로 변환하므로 장수에 따라 수 초~수십 초 걸릴 수 있습니다' });
    try {
      const r = await api('/api/pptx/' + encodeURIComponent(deck.id) + '/render-png', { method: 'POST', body: '{}' });
      if (!r.ok) throw new Error(r.error || 'PNG 가져오기 실패');
      await loadDecks(deck.id, true);
      toast('PowerPoint PNG로 다시 가져왔습니다: ' + deck.name, 'ok');
    } catch (err) {
      toast('PNG 가져오기 실패: ' + err.message, 'err');
    } finally {
      setPptBusy(false);
      btn.textContent = '🖼 PNG로 다시 가져오기';
      updatePngButton();
    }
  });
  $('btnDeckNew').addEventListener('click', async () => {
    const name = prompt('새 발표 이름', '새 발표');
    if (name === null) return;
    const n = parseInt(prompt('슬라이드 수', '3') || '3', 10);
    const r = await fetch('/api/pptx/new', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, slides: isNaN(n) ? 3 : n }) }).then((x) => x.json());
    if (r.ok) { await loadDecks(r.deck.id); toast('새 발표를 만들었습니다.', 'ok'); }
  });
  async function saveDeck(silent) {
    if (!deck) return false;
    deck.slides.forEach((s) => delete s._dirty);
    const r = await api('/api/pptx/' + encodeURIComponent(deck.id), {
      method: 'POST', body: JSON.stringify(deck) }).catch((e) => ({ ok: false, error: e.message }));
    if (r.ok) {
      deckDirty = false;
      $('deckInfo').textContent = deck.slides.length + '장 · ' + (deck.name || '');
      if (!silent) toast('PPT를 저장했습니다.', 'ok');
      loadDecks(deckId);
      return true;
    }
    toast('저장 실패: ' + (r.error || ''), 'err');
    return false;
  }
  $('btnDeckSave').addEventListener('click', () => saveDeck(false));
  $('btnDeckExport').addEventListener('click', async () => {
    if (!deck) return;
    if (!(await saveDeck(true))) return;
    window.location = '/api/pptx/' + encodeURIComponent(deck.id) + '/export';
  });
  $('btnDeckShow').addEventListener('click', async () => {
    if (!deck) { toast('먼저 PPT를 등록하세요.', 'err'); return; }
    if (deckDirty && !(await saveDeck(true))) return;
    await doAction('slide.show', { deck_id: deck.id, index: slideIndex,
      step: deck.step_mode === false ? 10 ** 6 : viewStep });
  });
  $('btnSlidePrev').addEventListener('click', () => navSlide(-1));
  $('btnSlideNext').addEventListener('click', () => navSlide(1));
  async function navSlide(d) {
    if (!deck) return;
    const ni = Math.max(0, Math.min(deck.slides.length - 1, slideIndex + d));
    slideIndex = ni; selectedShape = null; viewStep = 0;
    renderRail(); renderSlideEditor();
    if (ST && ST.screen === 'slide') {
      await doAction('slide.show', { deck_id: deck.id, index: ni, step: 0 });
    }
  }
  function blankSlide() {
    return { id: uid(), bg: '#000000', bg_image: '', shapes: [], notes: '' };
  }
  $('btnSlideAdd').addEventListener('click', () => {
    if (!deck) return;
    deck.slides.splice(slideIndex + 1, 0, blankSlide());
    slideIndex++; selectedShape = null; markDirty(); renderRail();
  });
  $('btnSlideDup').addEventListener('click', () => {
    if (!deck) return;
    const copy = JSON.parse(JSON.stringify(deck.slides[slideIndex]));
    copy.id = uid();
    (copy.shapes || []).forEach((s) => { s.id = uid(); });
    deck.slides.splice(slideIndex + 1, 0, copy);
    slideIndex++; markDirty(); renderRail();
  });
  $('btnSlideDel').addEventListener('click', () => {
    if (!deck || deck.slides.length <= 1) return;
    if (!confirm('이 슬라이드를 삭제할까요?')) return;
    deck.slides.splice(slideIndex, 1);
    slideIndex = Math.max(0, slideIndex - 1);
    selectedShape = null; markDirty(); renderRail();
  });
  $('btnSlideUp').addEventListener('click', () => moveSlide(-1));
  $('btnSlideDown').addEventListener('click', () => moveSlide(1));
  function moveSlide(d) {
    if (!deck) return;
    const j = slideIndex + d;
    if (j < 0 || j >= deck.slides.length) return;
    const [x] = deck.slides.splice(slideIndex, 1);
    deck.slides.splice(j, 0, x);
    slideIndex = j; markDirty(); renderRail();
  }
  $('slideBg').addEventListener('input', () => {
    if (!deck) return;
    deck.slides[slideIndex].bg = $('slideBg').value;
    markDirty();
  });
  $('btnSlideBgNone').addEventListener('click', () => {
    if (!deck) return;
    deck.slides[slideIndex].bg = '#000000';
    markDirty();
  });
  $('btnSlideBgClear').addEventListener('click', () => {
    if (!deck) return;
    deck.slides[slideIndex].bg_image = '';
    markDirty();
  });
  $('slideBgFile').addEventListener('change', async (e) => {
    const f = e.target.files[0]; if (!f || !deck) return;
    const item = await uploadOne('image', f);
    if (item) { deck.slides[slideIndex].bg_image = item.url; markDirty(); toast('배경 사진을 넣었습니다.', 'ok'); }
    e.target.value = '';
  });
  function setStep(n) {
    const slide = deck && deck.slides[slideIndex];
    if (!slide) return;
    const total = (slide.steps || []).length;
    viewStep = Math.max(0, Math.min(n, total));
    renderSlideEditor();
    if (ST && ST.screen === 'slide') {
      doAction('slide.show', { deck_id: deck.id, index: slideIndex, step: viewStep });
    }
  }
  $('btnStepPrev').addEventListener('click', () => setStep(viewStep - 1));
  $('btnStepNext').addEventListener('click', () => setStep(viewStep + 1));
  $('stepMode').addEventListener('change', (e) => {
    if (!deck) return;
    deck.step_mode = e.target.checked;
    if (!deck.step_mode) viewStep = (deck.slides[slideIndex].steps || []).length;
    else viewStep = 0;
    markDirty();
  });
  $('slideAudioChk').addEventListener('change', (e) => {
    if (!deck) return;
    deck.slide_audio = e.target.checked;
    markDirty();
  });

  function applyShapeText() {
    const sh = selectedShapeObj();
    if (!sh || sh.type !== 'text') return;
    const lines = $('shapeText').value.split('\n');
    const size = Number($('shapeSize').value) || 18;
    const color = $('shapeColor').value;
    const bold = $('shapeBold').checked;
    const align = $('shapeAlign').value;
    sh.align = align;
    sh.valign = $('shapeValign').value;
    sh.paragraphs = lines.map((t) => ({ text: t, size: size, bold: bold, italic: false,
      color: color, align: align }));
    markDirty();
  }
  ['shapeText', 'shapeSize', 'shapeColor', 'shapeBold', 'shapeAlign', 'shapeValign']
    .forEach((id) => $(id).addEventListener('change', applyShapeText));
  function applyShapeBox() {
    const sh = selectedShapeObj();
    if (!sh) return;
    sh.x = Math.max(0, Math.min(100, Number($('shapeX').value) || 0)) / 100;
    sh.y = Math.max(0, Math.min(100, Number($('shapeY').value) || 0)) / 100;
    sh.w = Math.max(1, Math.min(100, Number($('shapeW').value) || 1)) / 100;
    sh.h = Math.max(1, Math.min(100, Number($('shapeH').value) || 1)) / 100;
    markDirty();
  }
  ['shapeX', 'shapeY', 'shapeW', 'shapeH'].forEach((id) => $(id).addEventListener('change', applyShapeBox));
  $('btnShapeDel').addEventListener('click', () => {
    const slide = deck && deck.slides[slideIndex];
    if (!slide) return;
    slide.shapes = slide.shapes.filter((s) => s.id !== selectedShape);
    selectedShape = null; markDirty();
  });

  // ------------------------------------------------------------ PowerPoint 원본
  async function loadPpStatus() {
    try {
      PP = await api('/api/powerpoint/status');
    } catch (e) {
      PP = { available: false, message: 'PowerPoint 상태를 확인할 수 없습니다.', monitors: [] };
    }
    const sel = $('ppMonitor');
    const cur = sel.value;
    sel.innerHTML = '';
    (PP.monitors || []).forEach((m) => {
      const o = document.createElement('option');
      o.value = m.index;
      o.textContent = m.index + '번' + (m.primary ? ' (주 화면)' : '') +
        ' · ' + m.width + '×' + m.height;
      sel.appendChild(o);
    });
    if (cur) sel.value = cur;
    $('btnPpOpen').disabled = !PP.available;
    $('btnPpPrev').disabled = !PP.available;
    $('btnPpNext').disabled = !PP.available;
    $('btnPpBlack').disabled = !PP.available;
    $('btnPpEnd').disabled = !PP.available;
    $('ppStatus').textContent = PP.message || (PP.available ? '사용 가능' : '사용할 수 없음');
    $('btnPpOpen').title = PP.available ? 'PowerPoint 원본 슬라이드쇼를 엽니다' : (PP.message || '');
    $('deckPng').disabled = !PP.available;
    $('deckPng').title = PP.available
      ? 'PowerPoint가 직접 그린 PNG 슬라이드로 가져옵니다 (깨짐 0%, 글자 편집은 안 됨)'
      : ((PP.message || 'Windows PC에 Microsoft PowerPoint가 있어야 합니다.'));
    if (!PP.available) $('deckPng').checked = false;
    updatePngButton();
  }
  loadPpStatus();
  async function ppOpen() {
    if (!deck) { toast('먼저 PPT를 등록하세요.', 'err'); return; }
    const res = await doAction('powerpoint.open', { deck_id: deck.id, monitor: Number($('ppMonitor').value) });
    if (res.ppt && res.ppt.ok) toast('PowerPoint 원본 슬라이드쇼를 열었습니다. (애니메이션·소리 그대로)', 'ok');
    else toast('PowerPoint 열기 실패: ' + ((res.ppt && res.ppt.error) || '원인을 확인해 주세요.'), 'err');
    await loadPpStatus();
  }
  $('btnPpOpen').addEventListener('click', ppOpen);
  $('btnPpPrev').addEventListener('click', () => doAction('powerpoint.prev'));
  $('btnPpNext').addEventListener('click', () => doAction('powerpoint.next'));
  $('btnPpBlack').addEventListener('click', () => doAction('powerpoint.black'));
  $('btnPpEnd').addEventListener('click', () => doAction('powerpoint.end'));

  // ------------------------------------------------------------ 업로드
  async function uploadOne(kind, file) {
    const fd = new FormData();
    fd.append('file', file);
    try {
      const r = await fetch('/api/upload?kind=' + kind, { method: 'POST', body: fd }).then((x) => x.json());
      if (!r.ok || !r.items.length) throw new Error(r.error || '업로드 실패');
      return r.items[0];
    } catch (e) { toast('업로드 실패: ' + e.message, 'err'); return null; }
  }
  async function uploadMany(kind, files, done) {
    if (!files || !files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append('file', f);
    toast(kind === 'video'
      ? files.length + '개 동영상을 등록하는 중... (H.265 영상은 등록 후 백그라운드에서 H.264로 변환합니다)'
      : files.length + '개 파일을 올리는 중...');
    try {
      const r = await fetch('/api/upload?kind=' + kind, { method: 'POST', body: fd }).then((x) => x.json());
      if (!r.ok) throw new Error(r.error || '업로드 실패');
      await loadLibrary();
      if (done) done(r.items);
      if (kind === 'video' && r.converting) {
        toast('동영상 ' + files.length + '개를 등록했습니다. H.265 등은 백그라운드에서 H.264로 변환 중입니다.', 'ok');
      } else if (kind === 'video' && r.converted) {
        toast('H.265 영상 ' + r.converted + '개를 H.264로 변환해 등록했습니다.', 'ok');
      } else {
        toast(files.length + '개 파일을 등록했습니다.', 'ok');
      }
      (r.warnings || []).forEach((w) => toast('⚠ ' + w, 'err'));
    } catch (e) { toast('업로드 실패: ' + e.message, 'err'); }
  }

  // ------------------------------------------------------------ 사진
  function renderImages() {
    const grid = $('imageGrid');
    grid.innerHTML = '';
    LIB.images.forEach((it) => {
      const card = document.createElement('div');
      card.className = 'pcard';
      card.innerHTML = '<img src="' + it.url + '" alt="">' +
        '<div class="pmeta"><div class="pname">' + escapeHtml(it.name) + '</div>' +
        '<div class="prow"><button class="btn small primary" data-a="show">▶ 송출</button>' +
        '<button class="btn small danger" data-a="del">삭제</button></div></div>';
      card.querySelector('[data-a="show"]').addEventListener('click', () => {
        currentImage = it;
        doAction('image.show', { url: it.url, name: it.name });
      });
      card.querySelector('[data-a="del"]').addEventListener('click', async () => {
        LIB.images = LIB.images.filter((x) => x.id !== it.id);
        await saveLib({ images: LIB.images });
        renderImages();
      });
      grid.appendChild(card);
    });
    if (!LIB.images.length) grid.innerHTML = '<div class="drop" style="grid-column:1/-1">등록된 사진이 없습니다.</div>';
  }
  $('imageFile').addEventListener('change', (e) => { uploadMany('image', e.target.files); e.target.value = ''; });

  // ------------------------------------------------------------ 음악
  function renderAudio() {
    const grid = $('audioGrid');
    grid.innerHTML = '';
    LIB.audio.forEach((it, i) => {
      const card = document.createElement('div');
      card.className = 'pcard';
      card.style.padding = '10px';
      card.innerHTML = '<div class="pname">🎵 ' + escapeHtml(it.name) + '</div>' +
        '<div class="prow" style="margin-top:8px"><button class="btn small primary" data-a="play">▶ 재생</button>' +
        '<button class="btn small danger" data-a="del">삭제</button></div>';
      card.querySelector('[data-a="play"]').addEventListener('click', () => doAction('audio.load', { index: i, autoplay: true }));
      card.querySelector('[data-a="del"]').addEventListener('click', async () => {
        LIB.audio = LIB.audio.filter((x) => x.id !== it.id);
        await saveLib({ audio: LIB.audio });
        renderAudio();
      });
      grid.appendChild(card);
    });
    if (!LIB.audio.length) grid.innerHTML = '<div class="drop" style="grid-column:1/-1">등록된 음악이 없습니다.</div>';
  }
  $('audioFile').addEventListener('change', (e) => { uploadMany('audio', e.target.files); e.target.value = ''; });
  $('audioToggle').addEventListener('click', () => doAction('audio.toggle'));
  $('audioPrev').addEventListener('click', () => doAction('audio.prev'));
  $('audioNext').addEventListener('click', () => doAction('audio.next'));
  $('audioRepeat').addEventListener('change', (e) => doAction('audio.repeat', { repeat: e.target.value }));
  $('audioFade').addEventListener('change', (e) => doAction('audio.fade', { fade_ms: Number(e.target.value) }));
  let audioDragging = false;
  $('audioSeek').addEventListener('input', () => { audioDragging = true; });
  $('audioSeek').addEventListener('change', () => {
    const a = (ST && ST.audio) || {};
    if (a.duration) doAction('audio.seek', { time: (Number($('audioSeek').value) / 1000) * a.duration });
    audioDragging = false;
  });
  let volTimer = null;
  $('audioVol').addEventListener('input', (e) => {
    clearTimeout(volTimer);
    const v = Number(e.target.value) / 100;
    volTimer = setTimeout(() => doAction('audio.volume', { volume: v }), 80);
  });

  // ------------------------------------------------------------ 동영상
  function videoJobFor(url) {
    const j = (ST && ST.video_jobs) || {};
    const hit = j[url];
    if (hit && hit.status === 'converting') return hit;
    return null;
  }
  function paintVideoJobs() {
    document.querySelectorAll('#videoGrid .pcard[data-url]').forEach((card) => {
      const u = card.dataset.url;
      const label = card.querySelector('.vtag');
      if (!label) return;
      const job = videoJobFor(u);
      if (job) {
        const pct = job.pct || 0;
        label.innerHTML = '<span style="color:#ffb454">⏳ 변환 중 ' + pct + '%</span>';
        card.classList.add('converting');
      } else {
        card.classList.remove('converting');
        const it = LIB.video.find((x) => x.url === u);
        if (it && it.converted) label.innerHTML = '<span style="color:#7fe0a0">H.264 변환됨</span>';
        else if (it && (it.needs_convert || it.warning)) label.innerHTML = '<span style="color:#ffb454">⚠ H.265 변환 필요</span>';
        else if (it && it.codec) label.innerHTML = '<span style="color:#7c8ba6">' + escapeHtml(it.codec) + '</span>';
        else label.innerHTML = '';
      }
    });
  }
  function renderVideo() {
    const grid = $('videoGrid');
    grid.innerHTML = '';
    LIB.video.forEach((it) => {
      const card = document.createElement('div');
      card.className = 'pcard';
      card.dataset.id = it.id;
      card.dataset.url = it.url || '';
      card.style.padding = '10px';
      const job = videoJobFor(it.url || '');
      card.innerHTML = '<div class="pname">🎞️ ' + escapeHtml(it.name) + ' <span class="vtag"></span></div>' +
        '<div class="prow" style="margin-top:8px"><button class="btn small primary" data-a="play">▶ 재생</button>' +
        '<button class="btn small danger" data-a="del">삭제</button></div>';
      if (job) card.classList.add('converting');
      card.querySelector('[data-a="play"]').addEventListener('click', () =>
        doAction('video.load', { url: it.url, name: it.name, autoplay: true }));
      card.querySelector('[data-a="del"]').addEventListener('click', async () => {
        LIB.video = LIB.video.filter((x) => x.id !== it.id);
        await saveLib({ video: LIB.video });
        renderVideo();
      });
      grid.appendChild(card);
    });
    if (!LIB.video.length) grid.innerHTML = '<div class="drop" style="grid-column:1/-1">등록된 동영상이 없습니다.</div>';
    paintVideoJobs();
  }
  $('videoFile').addEventListener('change', (e) => { uploadMany('video', e.target.files); e.target.value = ''; });
  $('videoToggle').addEventListener('click', () => doAction('video.toggle'));
  $('videoRepeat').addEventListener('change', (e) => doAction('video.repeat', { repeat: e.target.checked }));
  $('videoBack10').addEventListener('click', () => {
    const v = (ST && ST.video) || {}; doAction('video.seek', { time: Math.max(0, (v.time || 0) - 10) });
  });
  $('videoFwd10').addEventListener('click', () => {
    const v = (ST && ST.video) || {}; doAction('video.seek', { time: (v.time || 0) + 10 });
  });
  let videoDragging = false;
  $('videoSeek').addEventListener('input', () => { videoDragging = true; });
  $('videoSeek').addEventListener('change', () => {
    const v = (ST && ST.video) || {};
    if (v.duration) doAction('video.seek', { time: (Number($('videoSeek').value) / 1000) * v.duration });
    videoDragging = false;
  });
  let vvolTimer = null;
  $('videoVol').addEventListener('input', (e) => {
    clearTimeout(vvolTimer);
    const val = Number(e.target.value) / 100;
    vvolTimer = setTimeout(() => doAction('video.volume', { volume: val }), 80);
  });

  // ------------------------------------------------------------ 유튜브
  function renderYtRecent() {
    const box = $('ytRecent');
    box.innerHTML = '';
    (LIB.yt_recent || []).forEach((r) => {
      const row = document.createElement('div');
      row.className = 'li';
      row.innerHTML = '<div class="lt">▶️ ' + escapeHtml(r.title || r.url) + '</div>' +
        '<div class="lb">' + escapeHtml(r.url) + '</div>';
      row.addEventListener('click', () => { $('ytUrl').value = r.url; playYt(); });
      box.appendChild(row);
    });
    if (!(LIB.yt_recent || []).length) box.innerHTML = '<div class="li muted">최근 재생한 유튜브가 없습니다.</div>';
  }
  async function playYt() {
    const url = $('ytUrl').value.trim();
    if (!url) { toast('유튜브 주소를 넣어 주세요.', 'err'); return; }
    const btn = $('btnYtPlay');
    btn.disabled = true; btn.textContent = '⏳ 불러오는 중...';
    $('ytStatus').textContent = '유튜브에서 재생 주소를 가져오는 중입니다...';
    try {
      const r = await doAction('yt.load', { url: url });
      if (r.yt && r.yt.ok) {
        $('ytStatus').textContent = '광고 없이 재생 중: ' + r.yt.title + (r.yt.is_live ? ' (실시간)' : '');
        toast('광고 없이 재생합니다.', 'ok');
      } else if (r.yt && r.yt.embed) {
        $('ytStatus').textContent = '기본 재생(임베드) 모드 · ' + (r.yt.title || '유튜브') +
          ' — 광고가 나올 수 있습니다.';
        toast(r.yt.message || '기본 재생(임베드)으로 열었습니다.', 'ok');
      } else {
        $('ytStatus').textContent = '재생 실패: ' + ((r.yt && r.yt.error) || '알 수 없는 오류');
        toast('유튜브 재생 실패 — 주소를 확인해 주세요.', 'err');
      }
    } catch (e) {
      $('ytStatus').textContent = '재생 실패: ' + e.message;
    } finally {
      btn.disabled = false; btn.textContent = '▶ 광고 없이 재생';
    }
  }
  $('btnYtPlay').addEventListener('click', playYt);
  $('ytUrl').addEventListener('keydown', (e) => { if (e.key === 'Enter') playYt(); });
  $('ytToggle').addEventListener('click', () => doAction('yt.toggle'));
  $('ytStop').addEventListener('click', () => doAction('yt.stop'));
  $('btnYtEmbed').addEventListener('click', async () => {
    try {
      const r = await doAction('yt.fallback_embed');
      if (r.yt && r.yt.ok) {
        $('ytStatus').textContent = r.yt.kind === 'embed' && !r.yt.message
          ? ('기본 재생(임베드) 모드 · ' + (r.yt.title || '유튜브'))
          : (r.yt.message || ('기본 재생(임베드)으로 전환: ' + (r.yt.title || '유튜브')));
        toast('기본 재생(임베드)으로 전환했습니다.', 'ok');
      } else {
        $('ytStatus').textContent = '전환 실패: ' + ((r.yt && r.yt.error) || '재생 중인 유튜브가 없습니다.');
        toast('기본 재생으로 전환할 수 없습니다.', 'err');
      }
    } catch (e) {}
  });
  let ytvolTimer = null;
  $('ytVol').addEventListener('input', (e) => {
    clearTimeout(ytvolTimer);
    const v = Number(e.target.value) / 100;
    ytvolTimer = setTimeout(() => doAction('yt.volume', { volume: v }), 80);
  });

  // ------------------------------------------------------------ 대기화면/설정
  function fillStandby() {
    const sb = LIB.standby || {};
    $('sbTitle').value = sb.title || '';
    $('sbSub').value = sb.sub || '';
    $('sbNote').value = sb.note || '';
    $('sbBg').value = sb.bg || '#0b1020';
    $('sbLogoName').textContent = sb.logo ? '로고 있음' : '';
  }
  $('btnSbSave').addEventListener('click', async () => {
    const sb = Object.assign({}, LIB.standby, {
      title: $('sbTitle').value, sub: $('sbSub').value, note: $('sbNote').value, bg: $('sbBg').value });
    await saveLib({ standby: sb });
    await doAction('standby.update', { standby: sb });
    toast('대기화면을 저장했습니다.', 'ok');
  });
  $('btnSbShow').addEventListener('click', () => doAction('standby.show'));
  $('sbLogoFile').addEventListener('change', async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const item = await uploadOne('image', f);
    if (item) {
      const sb = Object.assign({}, LIB.standby, { logo: item.url });
      await saveLib({ standby: sb });
      await doAction('standby.update', { standby: sb });
      fillStandby(); toast('로고를 넣었습니다.', 'ok');
    }
    e.target.value = '';
  });
  $('btnSbLogoClear').addEventListener('click', async () => {
    const sb = Object.assign({}, LIB.standby, { logo: '' });
    await saveLib({ standby: sb });
    await doAction('standby.update', { standby: sb });
    fillStandby();
  });

  // ------------------------------------------------------------ 스타일
  function fillStyle() {
    const st = Object.assign({}, LIB.style, (ST && ST.style) || {});
    $('stFont').value = st.font || 'Malgun Gothic';
    $('stSize').value = st.size || 64;
    $('stSizeRange').value = st.size || 64;
    $('stColor').value = (st.color || '#ffffff').slice(0, 7);
    $('stAlign').value = st.align || 'center';
    $('stValign').value = st.valign || 'bottom';
    $('stMaxLines').value = String(st.max_lines || 2);
    $('stBold').checked = !!st.bold;
    $('stOutline').checked = !!st.outline;
    $('stShadow').checked = st.shadow !== false;
    $('stTitleShow').checked = st.title_show !== false;
    $('stOutlineColor').value = (st.outline_color || '#000000').slice(0, 7);
    $('stOutlineWidth').value = st.outline_width == null ? 3 : st.outline_width;
    $('stOutlineWidthV').textContent = st.outline_width == null ? 3 : st.outline_width;
    $('stLineHeight').value = st.line_height || 1.3;
    $('stLetterSpacing').value = st.letter_spacing || 0;
    $('stTitleColor').value = (st.title_color || '#ffc247').slice(0, 7);
    $('stBg').value = (st.bg || '#0b1020').slice(0, 7);
    $('stBgDim').value = st.bg_dim == null ? 0.45 : st.bg_dim;
    $('stFooter').value = st.footer || '';
    $('stBgName').textContent = st.bg_image ? '배경 사진 있음' : '';
  }
  function collectStyle() {
    return {
      font: $('stFont').value || 'Malgun Gothic',
      size: Number($('stSize').value) || 64,
      color: $('stColor').value,
      align: $('stAlign').value,
      valign: $('stValign').value,
      max_lines: Number($('stMaxLines').value) || 2,
      bold: $('stBold').checked,
      outline: $('stOutline').checked,
      shadow: $('stShadow').checked,
      title_show: $('stTitleShow').checked,
      outline_color: $('stOutlineColor').value,
      outline_width: Number($('stOutlineWidth').value),
      line_height: Number($('stLineHeight').value),
      letter_spacing: Number($('stLetterSpacing').value),
      title_color: $('stTitleColor').value,
      bg: $('stBg').value,
      bg_dim: Number($('stBgDim').value),
      footer: $('stFooter').value,
    };
  }
  function pushStyle() {
    clearTimeout(styleTimer);
    styleTimer = setTimeout(async () => {
      const st = Object.assign({}, LIB.style, collectStyle());
      LIB.style = st;
      try {
        await api('/api/library', { method: 'POST', body: JSON.stringify({ style: st }) });
        await doAction('style.update', { style: st });
        $('stOutlineWidthV').textContent = $('stOutlineWidth').value;
      } catch (e) { toast('스타일 적용 실패: ' + e.message, 'err'); }
    }, 140);
  }
  ['stFont', 'stSize', 'stColor', 'stAlign', 'stValign', 'stMaxLines', 'stBold', 'stOutline',
   'stShadow', 'stTitleShow', 'stOutlineColor', 'stOutlineWidth', 'stLineHeight',
   'stLetterSpacing', 'stTitleColor', 'stBg', 'stBgDim', 'stFooter'].forEach((id) => {
    $(id).addEventListener('input', pushStyle);
    $(id).addEventListener('change', pushStyle);
  });
  $('stSizeRange').addEventListener('input', (e) => { $('stSize').value = e.target.value; pushStyle(); });
  $('stSize').addEventListener('input', (e) => { $('stSizeRange').value = e.target.value; });
  $('stBgFile').addEventListener('change', async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const item = await uploadOne('image', f);
    if (item) {
      const st = Object.assign({}, LIB.style, collectStyle(), { bg_image: item.url });
      LIB.style = st;
      await api('/api/library', { method: 'POST', body: JSON.stringify({ style: st }) });
      await doAction('style.update', { style: st });
      $('stBgName').textContent = '배경 사진 있음';
    }
    e.target.value = '';
  });
  $('btnStBgClear').addEventListener('click', async () => {
    const st = Object.assign({}, LIB.style, collectStyle(), { bg_image: '' });
    LIB.style = st;
    await api('/api/library', { method: 'POST', body: JSON.stringify({ style: st }) });
    await doAction('style.update', { style: st });
    $('stBgName').textContent = '';
  });
  $('btnStyle').addEventListener('click', () => { fillStyle(); $('styleModal').classList.add('open'); });
  document.querySelectorAll('[data-close]').forEach((el) => {
    el.addEventListener('click', () => $('styleModal').classList.remove('open'));
  });

  // ------------------------------------------------------------ 성경
  const B_NUM = {
    bBodySize: ['body_size', (v) => v], bTitleSize: ['title_size', (v) => v],
    bLineHeight: ['line_height', (v) => v], bLetterSpacing: ['letter_spacing', (v) => v],
    bOutlineWidth: ['outline_width', (v) => v],
    bX: ['x', (v) => v], bY: ['y', (v) => v], bWidth: ['width', (v) => v],
    bPadTop: ['pad_top', (v) => v], bPadBottom: ['pad_bottom', (v) => v],
    bPadLeft: ['pad_left', (v) => v], bPadRight: ['pad_right', (v) => v],
    bBgBoxOpacity: ['bg_box_opacity', (v) => v], bBgBoxBlur: ['bg_box_blur', (v) => v],
    bBgBoxRadius: ['bg_box_radius', (v) => v], bBgDim: ['bg_dim', (v) => v],
    bCompareScale: ['compare_scale', (v) => Math.round(Number(v) * 100) + '%'],
  };
  const B_CHECK = {
    bBold: 'bold', bTitleBold: 'title_bold', bOutline: 'outline', bShadow: 'shadow',
    bBgBox: 'bg_box', bCompareLabel: 'compare_label',
  };
  const B_COLOR = { bColor: 'color', bTitleColor: 'title_color', bBg: 'bg', bBgBoxColor: 'bg_box_color', bCompareColor: 'compare_color' };
  const POS9 = {
    tl: { x: 5, y: 6, width: 90, align: 'left', valign: 'top' },
    tc: { x: 6, y: 6, width: 88, align: 'center', valign: 'top' },
    tr: { x: 5, y: 6, width: 90, align: 'right', valign: 'top' },
    ml: { x: 5, y: 6, width: 90, align: 'left', valign: 'middle' },
    mc: { x: 6, y: 6, width: 88, align: 'center', valign: 'middle' },
    mr: { x: 5, y: 6, width: 90, align: 'right', valign: 'middle' },
    bl: { x: 5, y: 6, width: 90, align: 'left', valign: 'bottom' },
    bc: { x: 6, y: 6, width: 88, align: 'center', valign: 'bottom' },
    br: { x: 5, y: 6, width: 90, align: 'right', valign: 'bottom' },
  };
  function bibleCfg() {
    if (!LIB.bible || typeof LIB.bible !== 'object') {
      LIB.bible = { settings: {}, style: {}, templates: [], favorites: [], recent: [] };
    }
    LIB.bible.settings = LIB.bible.settings || {};
    LIB.bible.style = LIB.bible.style || {};
    LIB.bible.favorites = LIB.bible.favorites || [];
    LIB.bible.recent = LIB.bible.recent || [];
    return LIB.bible;
  }
  function opt(sel, value, text) {
    const o = document.createElement('option');
    o.value = value; o.textContent = text;
    sel.appendChild(o);
    return o;
  }
  function hex6(c, def) {
    const s = String(c || def || '#ffffff').trim();
    return /^#[0-9a-fA-F]{6}$/.test(s) ? s : (/^#[0-9a-fA-F]{3}$/.test(s) ? '#' + s.slice(1).split('').map((x) => x + x).join('') : (def || '#ffffff'));
  }
  async function loadBibleFonts() {
    try {
      const r = await api('/api/bible/fonts');
      BV.fonts = { system: r.system || [], uploaded: r.uploaded || [] };
    } catch (e) { BV.fonts = { system: ['Malgun Gothic', 'Batang', 'Gulim', 'Dotum', 'Noto Sans KR', 'NanumGothic'], uploaded: [] }; }
  }
  function fillFontOptions(st) {
    const sel = $('bFont'); if (!sel) return;
    sel.innerHTML = '';
    const sys = document.createElement('optgroup'); sys.label = '시스템 글꼴';
    const names = (BV.fonts.system || []).slice();
    const cur = (st && st.font) || 'Malgun Gothic';
    if (names.indexOf(cur) < 0 && !(st && st.font_file)) names.unshift(cur);
    names.forEach((n) => { const o = document.createElement('option'); o.value = 'sys:' + n; o.textContent = n; sys.appendChild(o); });
    sel.appendChild(sys);
    if ((BV.fonts.uploaded || []).length) {
      const up = document.createElement('optgroup'); up.label = '올린 글꼴';
      BV.fonts.uploaded.forEach((u) => { const o = document.createElement('option'); o.value = 'up:' + u.file; o.textContent = u.name; up.appendChild(o); });
      sel.appendChild(up);
    }
    if (st && st.font_file) sel.value = 'up:' + st.font_file;
    else sel.value = 'sys:' + cur;
    if (sel.selectedIndex < 0) sel.selectedIndex = 0;
  }
  function fillBibleImageOptions(st) {
    const sel = $('bBgImage'); if (!sel) return;
    const cur = (st && st.bg_image) || '';
    sel.innerHTML = '<option value="">(사진 없음)</option>';
    (LIB.images || []).forEach((it) => opt(sel, it.url, '🖼 ' + it.name));
    if (cur && !Array.from(sel.options).some((o) => o.value === cur)) opt(sel, cur, '🖼 ' + cur.split('/').pop());
    sel.value = cur;
  }
  async function loadBibleVersions(selectId) {
    const r = await api('/api/bible/versions');
    BV.versions = r.versions || [];
    const sel = $('bVersion'), csel = $('bCompareVersion'), scope = $('bSearchScope');
    sel.innerHTML = ''; csel.innerHTML = '';
    scope.innerHTML = '<option value="all">전체 역본</option>';
    BV.versions.forEach((v) => {
      opt(sel, v.id, v.name + (v.builtin ? '' : ' (추가)'));
      opt(csel, v.id, v.name + (v.builtin ? '' : ' (추가)'));
      opt(scope, v.id, v.name + (v.builtin ? '' : ' (추가)'));
    });
    const want = selectId || $('bVersion').value || (bibleCfg().settings.version) || 'NKRV';
    if (Array.from(sel.options).some((o) => o.value === want)) sel.value = want;
    const cs = bibleCfg().settings.compare_version || 'NKT';
    if (Array.from(csel.options).some((o) => o.value === cs)) csel.value = cs;
    updateBibleVersionInfo();
  }
  function updateBibleVersionInfo() {
    const v = BV.versions.find((x) => x.id === $('bVersion').value);
    $('bVersionInfo').textContent = v ? (v.books + '권 ' + v.chapters + '장 ' + v.verses.toLocaleString() + '절 · ' + (v.builtin ? '기본 내장' : '직접 추가')) : '';
    $('bVersionDelete').disabled = !!(v && v.builtin);
    $('bVersionDelete').title = (v && v.builtin) ? '기본 역본은 삭제할 수 없습니다(이름 변경은 가능)' : '역본 삭제';
  }
  async function loadBibleBooks(version) {
    const r = await api('/api/bible/books?version=' + encodeURIComponent(version));
    BV.version = r.version || version;
    BV.books = r.books || [];
    const sel = $('bBook'); const cur = sel.value;
    sel.innerHTML = '';
    BV.books.forEach((b) => opt(sel, b.id, b.name));
    if (cur && BV.books.some((b) => b.id === cur)) sel.value = cur;
    else if (BV.books.length) sel.value = BV.books[0].id;
  }
  async function loadBibleChapters(version, book) {
    const r = await api('/api/bible/chapters?version=' + encodeURIComponent(version) + '&book=' + encodeURIComponent(book));
    BV.chapters = r.chapters || [];
    const sel = $('bChapter'); const cur = sel.value;
    sel.innerHTML = '';
    BV.chapters.forEach((c) => opt(sel, String(c.chapter), c.chapter + '장'));
    if (cur && BV.chapters.some((c) => String(c.chapter) === cur)) sel.value = cur;
    else if (BV.chapters.length) sel.value = '1';
  }
  async function loadBibleVerses(version, book, chapter) {
    const r = await api('/api/bible/verses?version=' + encodeURIComponent(version) + '&book=' + encodeURIComponent(book) + '&chapter=' + chapter);
    BV.verses = r.verses || [];
    const s1 = $('bVerse'), s2 = $('bVerseEnd');
    const c1 = s1.value, c2 = s2.value;
    s1.innerHTML = ''; s2.innerHTML = '';
    BV.verses.forEach((v) => { opt(s1, String(v.verse), String(v.verse)); opt(s2, String(v.verse), String(v.verse)); });
    if (c1 && BV.verses.some((v) => String(v.verse) === c1)) s1.value = c1; else if (BV.verses.length) s1.value = '1';
    if (c2 && BV.verses.some((v) => String(v.verse) === c2)) s2.value = c2; else s2.value = s1.value;
  }
  function biblePickers() {
    return {
      version: $('bVersion').value, book: $('bBook').value, chapter: Number($('bChapter').value) || 1,
      verse: Number($('bVerse').value) || 1, verse_end: Number($('bVerseEnd').value) || Number($('bVerse').value) || 1,
      per_slide: $('bPerSlide').value, ref_style: $('bRefStyle').value,
      show_version: $('bShowVersion').checked, compare_mode: bibleCfg().settings.compare_mode || 'none',
      compare_version: $('bCompareVersion').value,
    };
  }
  function updateBiblePreview() {
    const box = $('bSelPreview'); if (!box) return;
    const p = biblePickers();
    const v1 = Math.min(p.verse, p.verse_end), v2 = Math.max(p.verse, p.verse_end);
    const lines = (BV.verses || []).filter((v) => v.verse >= v1 && v.verse <= v2 && v.text).map((v) => v.text);
    const bookName = ($('bBook').selectedOptions[0] || {}).textContent || '';
    const ref = bookName + ' ' + p.chapter + ':' + v1 + (v2 > v1 ? '-' + v2 : '');
    const cmp = p.compare_mode !== 'none' ? '<div class="cmp">비교 역본: ' + escapeHtml(($('bCompareVersion').selectedOptions[0] || {}).textContent || '') + ' · ' + (p.compare_mode === 'vertical' ? '상/하' : '좌/우') + '</div>' : '';
    box.innerHTML = '<span class="ref">' + escapeHtml(ref) + '</span>' + (lines.length ? lines.map(escapeHtml).join('<br>') : '<span class="muted">이 절에는 본문이 없습니다.</span>') + cmp;
  }
  function fillBibleSettings() {
    const s = bibleCfg().settings;
    $('bPerSlide').value = String(s.per_slide || '1');
    $('bRefStyle').value = s.ref_style || 'full';
    $('bShowVersion').checked = !!s.show_version;
    if (Array.from($('bCompareVersion').options).some((o) => o.value === s.compare_version)) $('bCompareVersion').value = s.compare_version;
    const m = (s.compare_mode && ['none', 'vertical', 'horizontal'].indexOf(s.compare_mode) >= 0) ? s.compare_mode : 'none';
    BV.compareMode = m;
    document.querySelectorAll('#bCompareMode button').forEach((b) => b.classList.toggle('on', b.dataset.m === m));
  }
  function setRangeLabel(id, val, suffix) {
    const lab = $(id + 'V');
    if (lab) lab.textContent = String(val) + (suffix || '');
  }
  function fillBibleStyle() {
    const st = bibleCfg().style;
    Object.keys(B_NUM).forEach((id) => {
      const el = $(id); if (!el) return;
      const [key, fmt] = B_NUM[id];
      const v = st[key];
      if (v != null && v !== '') el.value = v;
      const lab = $(id + 'V'); if (lab) lab.textContent = fmt(el.value);
    });
    Object.keys(B_CHECK).forEach((id) => { const el = $(id); if (el) el.checked = !!st[B_CHECK[id]]; });
    Object.keys(B_COLOR).forEach((id) => { const el = $(id); if (el) el.value = hex6(st[B_COLOR[id]]); });
    if ($('bAlign')) $('bAlign').value = st.align || 'center';
    if ($('bValign')) $('bValign').value = st.valign || 'middle';
    if ($('bBgType')) $('bBgType').value = st.bg_type || 'gradient';
    fillFontOptions(st);
    fillBibleImageOptions(st);
    $('bPosV').textContent = 'X ' + Math.round(st.x == null ? 0 : st.x) + '% · Y ' + Math.round(st.y == null ? 0 : st.y) + '%';
  }
  function collectBibleStyle() {
    const st = {};
    Object.keys(B_NUM).forEach((id) => { const el = $(id); if (el) st[B_NUM[id][0]] = Number(el.value); });
    Object.keys(B_CHECK).forEach((id) => { const el = $(id); if (el) st[B_CHECK[id]] = el.checked; });
    Object.keys(B_COLOR).forEach((id) => { const el = $(id); if (el) st[B_COLOR[id]] = el.value; });
    if ($('bAlign')) st.align = $('bAlign').value;
    if ($('bValign')) st.valign = $('bValign').value;
    if ($('bBgType')) st.bg_type = $('bBgType').value;
    if ($('bBgImage')) st.bg_image = $('bBgImage').value || '';
    const fv = $('bFont') ? $('bFont').value : '';
    if (fv.indexOf('sys:') === 0) { st.font = fv.slice(4); st.font_file = ''; }
    else if (fv.indexOf('up:') === 0) {
      const file = fv.slice(3);
      const u = (BV.fonts.uploaded || []).find((x) => x.file === file);
      st.font_file = file; st.font = u ? u.name : file.replace(/\.[^.]+$/, '');
    }
    return st;
  }
  function collectBibleSettings() {
    return {
      version: $('bVersion').value, compare_version: $('bCompareVersion').value,
      compare_mode: bibleCfg().settings.compare_mode || 'none',
      per_slide: $('bPerSlide').value, show_version: $('bShowVersion').checked,
      ref_style: $('bRefStyle').value,
    };
  }
  function scheduleBibleUpdate(ms) {
    clearTimeout(bibleTimer);
    bibleTimer = setTimeout(pushBibleUpdateNow, ms == null ? 150 : ms);
  }
  async function pushBibleUpdateNow() {
    clearTimeout(bibleTimer);
    const cfg = bibleCfg();
    const st = collectBibleStyle(); const se = collectBibleSettings();
    cfg.style = Object.assign({}, cfg.style, st);
    cfg.settings = Object.assign({}, cfg.settings, se);
    try {
      const r = await doAction('bible.update', { style: st, settings: se });
      if (r && r.bible && r.bible.slide_count && ST && ST.bible) { /* state applied in doAction */ }
    } catch (e) {}
  }
  async function refreshBibleConfig() {
    const r = await api('/api/bible/templates');
    const cfg = bibleCfg();
    cfg.settings = r.settings || cfg.settings; cfg.style = r.style || cfg.style;
    cfg.favorites = r.favorites || []; cfg.recent = r.recent || [];
    BV.templates = r.templates || [];
    renderBibleTemplates(); renderBibleFavorites(); renderBibleRecent();
    fillBibleSettings();
    fillBibleStyle();
  }
  function renderBibleTemplates() {
    const sel = $('bTemplate'); if (!sel) return;
    const cur = bibleCfg().settings.template_id || '';
    sel.innerHTML = '';
    BV.templates.forEach((t) => opt(sel, t.id, t.name + (t.builtin ? '' : ' ★')));
    if (Array.from(sel.options).some((o) => o.value === cur)) sel.value = cur;
    updateBibleTemplateDesc();
  }
  function updateBibleTemplateDesc() {
    const t = BV.templates.find((x) => x.id === $('bTemplate').value);
    $('bTemplateDesc').textContent = t ? (t.desc || '') : '';
    $('bTplDel').disabled = !!(t && t.builtin);
  }
  function renderBibleFavorites() {
    const box = $('bFavList'); if (!box) return;
    box.innerHTML = '';
    (bibleCfg().favorites || []).forEach((f) => {
      const el = document.createElement('div'); el.className = 'bli';
      el.innerHTML = '<button class="x" title="즐겨찾기에서 빼기">✕</button><b>' + escapeHtml(f.ref) + '</b><span>' + escapeHtml((f.version_name || f.version || '')) + '</span>';
      el.addEventListener('click', async (e) => {
        if (e.target.classList.contains('x')) {
          e.stopPropagation();
          try { await doAction('bible.favorite.remove', { id: f.id }); await refreshBibleConfig(); } catch (err) {}
          return;
        }
        bibleJump(f.ref, f.version);
      });
      box.appendChild(el);
    });
    if (!(bibleCfg().favorites || []).length) box.innerHTML = '<div class="empty">⭐ 현재 구절을 즐겨찾기에 넣어 보세요.</div>';
  }
  function renderBibleRecent() {
    const box = $('bRecentList'); if (!box) return;
    box.innerHTML = '';
    (bibleCfg().recent || []).forEach((f) => {
      const el = document.createElement('div'); el.className = 'bli';
      el.innerHTML = '<b>' + escapeHtml(f.ref) + '</b><span>' + escapeHtml(f.version_name || f.version || '') + '</span>';
      el.addEventListener('click', () => bibleJump(f.ref, f.version));
      box.appendChild(el);
    });
    if (!(bibleCfg().recent || []).length) box.innerHTML = '<div class="empty">최근 송출한 구절이 없습니다.</div>';
  }
  async function syncBibleSelectors(b) {
    if (!b || !b.book) return;
    if ($('bVersion').value !== b.version) {
      if (Array.from($('bVersion').options).some((o) => o.value === b.version)) $('bVersion').value = b.version;
      await loadBibleBooks(b.version);
    }
    if (!$('bBook').value || $('bBook').value !== b.book) $('bBook').value = b.book;
    await loadBibleChapters(b.version, b.book);
    $('bChapter').value = String(b.chapter);
    await loadBibleVerses(b.version, b.book, b.chapter);
    $('bVerse').value = String(b.verse);
    $('bVerseEnd').value = String(b.verse_end || b.verse);
    updateBiblePreview();
    updateBibleVersionInfo();
  }
  async function bibleJump(q, version) {
    q = String(q || '').trim();
    if (!q) return;
    const cfg = bibleCfg(); const s = cfg.settings || {};
    try {
      const payload = { ref: q, compare_mode: s.compare_mode || 'none', compare_version: s.compare_version || 'NKT',
                        per_slide: s.per_slide || '1', show_version: !!s.show_version, ref_style: s.ref_style || 'full' };
      if (version) payload.version = version;
      const r = await doAction('bible.show', payload);
      if (r.state && r.state.bible) await syncBibleSelectors(r.state.bible);
      toast('성경 송출: ' + ((r.bible && r.bible.title) || q), 'ok');
    } catch (e) {}
  }
  async function bibleShowFromPickers() {
    const p = biblePickers();
    if (!p.book || !p.chapter) { toast('책과 장을 먼저 고르세요.', 'err'); return; }
    const v1 = Math.min(p.verse, p.verse_end), v2 = Math.max(p.verse, p.verse_end);
    const st = collectBibleStyle(); const se = collectBibleSettings();
    const cfg = bibleCfg(); cfg.style = Object.assign({}, cfg.style, st); cfg.settings = Object.assign({}, cfg.settings, se);
    try {
      const r = await doAction('bible.show', {
        version: p.version, book: p.book, chapter: p.chapter, verse: v1, verse_end: v2,
        per_slide: p.per_slide, compare_mode: p.compare_mode, compare_version: p.compare_version,
        show_version: p.show_version, ref_style: p.ref_style, style: st,
      });
      if (r.state && r.state.bible) {
        $('bVerse').value = String(v1); $('bVerseEnd').value = String(v2);
        $('bPosInfo').textContent = ((r.state.bible.index || 0) + 1) + ' / ' + r.state.bible.slide_count;
        renderBibleRecent();
      }
      toast('성경 송출: ' + ((r.bible && r.bible.ref) || ''), 'ok');
    } catch (e) {}
  }
  async function ensureBibleLoaded() {
    if (BV.loaded) { updateBiblePreview(); return; }
    BV.loaded = true;
    try {
      await loadBibleFonts();
      await refreshBibleConfig();
      await loadBibleVersions();
      const stB = (ST && ST.bible && ST.bible.book) ? ST.bible : null;
      const cfg = bibleCfg();
      const version = stB ? stB.version : (cfg.settings.version || 'NKRV');
      if (Array.from($('bVersion').options).some((o) => o.value === version)) $('bVersion').value = version;
      await loadBibleBooks(version);
      const book = stB ? stB.book : ($('bBook').value || 'GEN');
      if (Array.from($('bBook').options).some((o) => o.value === book)) $('bBook').value = book;
      await loadBibleChapters(version, book);
      $('bChapter').value = String(stB ? stB.chapter : 1);
      await loadBibleVerses(version, book, Number($('bChapter').value) || 1);
      $('bVerse').value = String(stB ? stB.verse : 1);
      $('bVerseEnd').value = String(stB ? (stB.verse_end || stB.verse) : 1);
      updateBibleVersionInfo();
      updateBiblePreview();
      fillBibleSettings();
      fillBibleStyle();
    } catch (e) { BV.loaded = false; }
  }
  // --- 성경 이벤트
  $('bVersion').addEventListener('change', async () => {
    const v = $('bVersion').value; BV.loaded = true;
    try {
      await loadBibleBooks(v);
      await loadBibleChapters(v, $('bBook').value);
      $('bChapter').value = '1';
      await loadBibleVerses(v, $('bBook').value, 1);
      $('bVerse').value = '1'; $('bVerseEnd').value = '1';
      updateBibleVersionInfo(); updateBiblePreview(); pushBibleUpdateNow();
    } catch (e) { toast('역본을 불러오지 못했습니다: ' + e.message, 'err'); }
  });
  $('bBook').addEventListener('change', async () => {
    const v = $('bVersion').value, b = $('bBook').value;
    await loadBibleChapters(v, b); $('bChapter').value = '1';
    await loadBibleVerses(v, b, 1); $('bVerse').value = '1'; $('bVerseEnd').value = '1';
    updateBiblePreview();
  });
  $('bChapter').addEventListener('change', async () => {
    const v = $('bVersion').value, b = $('bBook').value, c = Number($('bChapter').value) || 1;
    await loadBibleVerses(v, b, c); $('bVerse').value = '1'; $('bVerseEnd').value = '1';
    updateBiblePreview();
  });
  ['bVerse', 'bVerseEnd'].forEach((id) => $(id).addEventListener('change', updateBiblePreview));
  $('bQuickGo').addEventListener('click', () => bibleJump($('bQuick').value));
  $('bQuick').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); bibleJump($('bQuick').value); } });
  $('bShow').addEventListener('click', bibleShowFromPickers);
  $('bClear').addEventListener('click', () => doAction('bible.clear').catch(() => {}));
  $('bPrev').addEventListener('click', async () => { try { await doAction('bible.prev'); } catch (e) {} });
  $('bNext').addEventListener('click', async () => { try { await doAction('bible.next'); } catch (e) {} });
  $('bPerSlide').addEventListener('change', () => { updateBiblePreview(); pushBibleUpdateNow(); });
  $('bRefStyle').addEventListener('change', () => pushBibleUpdateNow());
  $('bShowVersion').addEventListener('change', () => pushBibleUpdateNow());
  $('bCompareVersion').addEventListener('change', () => { updateBiblePreview(); pushBibleUpdateNow(); });
  document.querySelectorAll('#bCompareMode button').forEach((btn) => {
    btn.addEventListener('click', () => {
      const m = btn.dataset.m;
      bibleCfg().settings.compare_mode = m; BV.compareMode = m;
      document.querySelectorAll('#bCompareMode button').forEach((b) => b.classList.toggle('on', b === btn));
      updateBiblePreview();
      pushBibleUpdateNow();
    });
  });
  // 범위/체크/색/셀렉트 → 스타일 갱신
  Object.keys(B_NUM).forEach((id) => {
    const el = $(id); if (!el) return;
    el.addEventListener('input', () => {
      const lab = $(id + 'V'); if (lab) lab.textContent = B_NUM[id][1](el.value);
      if (id === 'bX' || id === 'bY') $('bPosV').textContent = 'X ' + Math.round(Number($('bX').value)) + '% · Y ' + Math.round(Number($('bY').value)) + '%';
      scheduleBibleUpdate(140);
    });
  });
  Object.keys(B_CHECK).forEach((id) => { const el = $(id); if (el) el.addEventListener('change', () => scheduleBibleUpdate(60)); });
  Object.keys(B_COLOR).forEach((id) => { const el = $(id); if (el) el.addEventListener('input', () => scheduleBibleUpdate(140)); });
  ['bAlign', 'bValign', 'bBgType', 'bFont', 'bBgImage'].forEach((id) => { const el = $(id); if (el) el.addEventListener('change', () => scheduleBibleUpdate(40)); });
  document.querySelectorAll('#bPad9 button').forEach((btn) => {
    btn.addEventListener('click', () => {
      const pos = POS9[btn.dataset.pos]; if (!pos) return;
      const st = collectBibleStyle();
      Object.assign(st, pos);
      const cfg = bibleCfg(); cfg.style = Object.assign({}, cfg.style, st);
      fillBibleStyle();
      pushBibleUpdateNow();
    });
  });
  // 템플릿
  $('bTemplate').addEventListener('change', updateBibleTemplateDesc);
  $('bTplApply').addEventListener('click', async () => {
    const id = $('bTemplate').value; if (!id) return;
    try {
      const r = await doAction('bible.template.apply', { id });
      await refreshBibleConfig();
      if (r.state) applyState(r.state);
      toast('템플릿을 적용했습니다: ' + ((r.template && r.template.name) || ''), 'ok');
    } catch (e) {}
  });
  $('bTplSave').addEventListener('click', async () => {
    const name = prompt('템플릿 이름', '내 성경 템플릿');
    if (name === null) return;
    try {
      const r = await doAction('bible.template.save', { name: name.trim() || '내 성경 템플릿', style: collectBibleStyle() });
      await refreshBibleConfig();
      if (r.template) $('bTemplate').value = r.template.id;
      updateBibleTemplateDesc();
      toast('템플릿을 저장했습니다: ' + ((r.template && r.template.name) || ''), 'ok');
    } catch (e) {}
  });
  $('bTplDel').addEventListener('click', async () => {
    const id = $('bTemplate').value;
    const t = BV.templates.find((x) => x.id === id);
    if (!t) return;
    if (t.builtin) { toast('기본 템플릿은 삭제할 수 없습니다.', 'err'); return; }
    if (!confirm('템플릿 "' + t.name + '"을(를) 삭제할까요?')) return;
    try {
      await doAction('bible.template.delete', { id });
      await refreshBibleConfig();
      toast('템플릿을 삭제했습니다.');
    } catch (e) {}
  });
  // 즐겨찾기
  $('bFavAdd').addEventListener('click', async () => {
    try {
      let payload = { from_state: true };
      if (!(ST && ST.bible && ST.bible.ref_full)) {
        const p = biblePickers();
        payload = { version: p.version, book: p.book, chapter: p.chapter,
                    verse: Math.min(p.verse, p.verse_end), verse_end: Math.max(p.verse, p.verse_end) };
      }
      const r = await doAction('bible.favorite.add', payload);
      await refreshBibleConfig();
      toast('즐겨찾기에 넣었습니다: ' + ((r.favorite && r.favorite.ref) || ''), 'ok');
    } catch (e) {}
  });
  // 검색
  async function runBibleSearch() {
    const q = $('bSearchQ').value.trim(); if (!q) return;
    const scope = $('bSearchScope').value || 'all';
    const box = $('bSearchResults');
    box.innerHTML = '<div class="empty">검색 중...</div>';
    try {
      const r = await api('/api/bible/search?q=' + encodeURIComponent(q) + '&version=' + encodeURIComponent(scope) + '&limit=80');
      BV.searchResults = r.results || [];
      box.innerHTML = '';
      BV.searchResults.forEach((res) => {
        const el = document.createElement('div'); el.className = 'bli';
        el.innerHTML = '<b>' + escapeHtml(res.ref) + ' <span style="color:#8fa1c2;font-weight:400">' + escapeHtml(res.version_name) + '</span></b><span>' + escapeHtml(res.text) + '</span>';
        el.addEventListener('click', () => bibleJump(res.ref, res.version));
        box.appendChild(el);
      });
      if (!BV.searchResults.length) box.innerHTML = '<div class="empty">검색 결과가 없습니다.</div>';
    } catch (e) { box.innerHTML = '<div class="empty">검색 실패: ' + escapeHtml(e.message) + '</div>'; }
  }
  $('bSearchBtn').addEventListener('click', runBibleSearch);
  $('bSearchQ').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); runBibleSearch(); } });
  // 배경 사진 업로드
  $('bBgFile').addEventListener('change', async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const item = await uploadOne('image', f);
    if (item) {
      await loadLibrary();
      const st = Object.assign({}, bibleCfg().style, collectBibleStyle(), { bg_image: item.url, bg_type: 'image' });
      bibleCfg().style = st;
      fillBibleStyle();
      await pushBibleUpdateNow();
      toast('성경 배경 사진을 연결했습니다.', 'ok');
    }
    e.target.value = '';
  });
  // 복사 / 순서 추가 / PPTX
  $('bCopy').addEventListener('click', async () => {
    const b = ST && ST.bible;
    let text = '';
    if (b && b.ref_full && b.slides && b.slides.length) {
      text = (b.primary_label ? b.primary_label + ' ' : '') + b.title + '\n' + (b.lines || []).join('\n');
      if (b.compare_mode && b.compare_mode !== 'none') {
        text += '\n\n' + (b.compare_label || ('[' + (b.compare_name || '') + ']')) + '\n' + (b.compare_lines || []).join('\n');
      }
    } else {
      text = $('bSelPreview').innerText;
    }
    try { await navigator.clipboard.writeText(text); toast('클립보드에 복사했습니다.', 'ok'); }
    catch (e) { toast('복사하지 못했습니다 — 브라우저 권한을 확인하세요.', 'err'); }
  });
  $('bAddOrder').addEventListener('click', async () => {
    let ref = '', version = '';
    if (ST && ST.bible && ST.bible.ref_full && ST.bible.slides && ST.bible.slides.length) {
      ref = ST.bible.ref_full; version = ST.bible.version;
    } else {
      const p = biblePickers();
      const bn = ($('bBook').selectedOptions[0] || {}).textContent || '';
      const v1 = Math.min(p.verse, p.verse_end), v2 = Math.max(p.verse, p.verse_end);
      ref = bn + ' ' + p.chapter + ':' + v1 + (v2 > v1 ? '-' + v2 : ''); version = p.version;
    }
    LIB.order.push({ id: uid(), time: '', title: '성경봉독', who: '', note: ref, ref: ref, version: version });
    await saveLib({ order: LIB.order });
    renderOrder();
    toast('예배 순서에 성경 구절을 추가했습니다: ' + ref, 'ok');
  });
  $('biblePptxBtn').addEventListener('click', () => {
    const p = biblePickers();
    const v1 = Math.min(p.verse, p.verse_end), v2 = Math.max(p.verse, p.verse_end);
    const q = new URLSearchParams({
      version: p.version, book: p.book, chapter: String(p.chapter), verse: String(v1), verse_end: String(v2),
      per_slide: p.per_slide, compare_mode: p.compare_mode, compare_version: p.compare_version,
      show_version: p.show_version ? '1' : '0', ref_style: p.ref_style,
    });
    window.location = '/api/bible/pptx?' + q.toString();
  });
  // 역본 가져오기 / 이름 변경 / 삭제
  $('bibleImportBtn').addEventListener('click', () => $('bibleImportFile').click());
  $('bibleImportFile').addEventListener('change', async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    toast('성경 파일을 읽는 중...');
    try {
      const r = await fetch('/api/bible/import?preview_only=1', { method: 'POST', body: fd }).then((x) => x.json());
      if (!r.ok) throw new Error(r.error || '가져오기 실패');
      bImportToken = r.token;
      const p = r.preview;
      $('bImportFileInfo').textContent = f.name + ' · ' + (p.ext || '') + ' · ' + p.books + '권 ' + p.chapters + '장 ' + p.verses.toLocaleString() + '절';
      $('bImportPreview').innerHTML =
        '<div><b>' + p.books + '권</b> / <b>' + p.chapters + '장</b> / <b>' + p.verses.toLocaleString() + '절</b></div>' +
        '<div class="small muted">' + escapeHtml(p.first_book || '') + ' ~ ' + escapeHtml(p.last_book || '') + '</div>' +
        (p.samples || []).map((s) => '<div class="smp">' + escapeHtml(s) + '</div>').join('');
      $('bImportName').value = f.name.replace(/\.[^.]+$/, '');
      $('bibleImportModal').classList.add('open');
    } catch (err) { toast('가져오기 실패: ' + err.message, 'err'); }
    e.target.value = '';
  });
  $('bImportSave').addEventListener('click', async () => {
    if (!bImportToken) return;
    const name = $('bImportName').value.trim();
    try {
      const r = await api('/api/bible/import/confirm', { method: 'POST', body: JSON.stringify({ token: bImportToken, name: name }) });
      if (!r.ok) throw new Error(r.error || '저장 실패');
      bImportToken = null;
      $('bibleImportModal').classList.remove('open');
      toast('역본 "' + r.version.name + '"을(를) 추가했습니다. (' + r.version.books + '권 ' + r.version.chapters + '장 ' + r.version.verses.toLocaleString() + '절)', 'ok');
      await loadBibleVersions(r.version.id);
      await loadBibleBooks(r.version.id);
      await loadBibleChapters(r.version.id, $('bBook').value);
      await loadBibleVerses(r.version.id, $('bBook').value, 1);
      updateBibleVersionInfo(); updateBiblePreview(); pushBibleUpdateNow();
    } catch (err) { toast('저장 실패: ' + err.message, 'err'); }
  });
  document.querySelectorAll('[data-bclose]').forEach((el) => el.addEventListener('click', () => {
    $('bibleImportModal').classList.remove('open'); bImportToken = null;
  }));
  $('bVersionRename').addEventListener('click', async () => {
    const id = $('bVersion').value; const v = BV.versions.find((x) => x.id === id);
    const name = prompt('역본 이름', v ? v.name : '');
    if (name === null) return;
    try {
      const r = await api('/api/bible/rename', { method: 'POST', body: JSON.stringify({ id: id, name: name.trim() }) });
      toast('역본 이름을 바꿨습니다: ' + r.version.name, 'ok');
      await loadBibleVersions(id);
      await refreshBibleConfig();
    } catch (err) { toast('이름 변경 실패: ' + err.message, 'err'); }
  });
  $('bVersionDelete').addEventListener('click', async () => {
    const id = $('bVersion').value; const v = BV.versions.find((x) => x.id === id);
    if (!v) return;
    if (v.builtin) { toast('기본 역본은 삭제할 수 없습니다.', 'err'); return; }
    if (!confirm('역본 "' + v.name + '"을(를) 삭제할까요?')) return;
    try {
      await api('/api/bible/delete', { method: 'POST', body: JSON.stringify({ id: id }) });
      toast('역본을 삭제했습니다.');
      await loadBibleVersions('NKRV');
      await loadBibleBooks('NKRV');
      await loadBibleChapters('NKRV', $('bBook').value);
      await loadBibleVerses('NKRV', $('bBook').value, 1);
      updateBibleVersionInfo(); updateBiblePreview(); pushBibleUpdateNow();
    } catch (err) { toast('삭제 실패: ' + err.message, 'err'); }
  });

  // ------------------------------------------------------------ 드래그&드롭
  function bindDrop(elId, kind) {
    const el = $(elId);
    ['dragenter', 'dragover'].forEach((ev) => el.addEventListener(ev, (e) => {
      e.preventDefault(); el.classList.add('over');
    }));
    ['dragleave', 'drop'].forEach((ev) => el.addEventListener(ev, (e) => {
      e.preventDefault(); el.classList.remove('over');
    }));
    el.addEventListener('drop', (e) => {
      if (e.dataTransfer.files && e.dataTransfer.files.length) uploadMany(kind, e.dataTransfer.files);
    });
  }
  bindDrop('imageDrop', 'image');
  bindDrop('audioDrop', 'audio');
  bindDrop('videoDrop', 'video');

  // ------------------------------------------------------------ 송출창/리모컨
  let outputWin = null;
  $('btnOpenOutput').addEventListener('click', () => {
    const w = Math.min(1600, screen.availWidth - 40);
    const h = Math.round(w * 9 / 16) + 40;
    outputWin = window.open('/output?window=1', 'DeoksinOutput',
      'width=' + w + ',height=' + h + ',menubar=no,toolbar=no,location=no,status=no');
    if (!outputWin) toast('팝업이 차단되었습니다. 주소창 오른쪽 팝업 허용을 눌러 주세요.', 'err');
    else toast('송출창을 열었습니다. 보조 모니터로 옮기고 F키를 누르면 전체화면입니다.', 'ok');
  });
  $('btnOpenRemote').addEventListener('click', () => window.open('/remote', 'DeoksinRemote', 'width=430,height=900'));

  // ------------------------------------------------------------ 마스터
  $('mBlack').addEventListener('click', () => {
    if (ST && ST.ppt && ST.ppt.active) return doAction('powerpoint.black');
    return doAction('black.toggle');
  });
  $('mClear').addEventListener('click', () => doAction('text.clear'));
  $('mStandby').addEventListener('click', () => doAction('standby.show'));
  $('mPrev').addEventListener('click', () => nav('prev'));
  $('mNext').addEventListener('click', () => nav('next'));
  async function nav(dir) {
    // 탭이 아니라 '지금 화면에 나가 있는 것'을 기준으로 넘긴다
    if (ST && ST.ppt && ST.ppt.active) {
      return doAction(dir === 'next' ? 'powerpoint.next' : 'powerpoint.prev');
    }
    if (ST && ST.screen === 'slide' && ST.slide && ST.slide.deck_id) {
      const r = await doAction(dir === 'next' ? 'slide.next' : 'slide.prev');
      const s = (r && r.state) || ST;
      if (deck && s && s.screen === 'slide' && s.slide.deck_id === deck.id) {
        slideIndex = s.slide.index;
        viewStep = s.slide.step;
        if (curTab === 'ppt') { renderRail(); renderSlideEditor(); }
      }
      return r;
    }
    if (ST && ST.screen === 'image') {
      return doAction(dir === 'next' ? 'image.next' : 'image.prev');
    }
    if (ST && ST.screen === 'bible') {
      return doAction(dir === 'next' ? 'bible.next' : 'bible.prev');
    }
    return doAction(dir === 'next' ? 'text.next' : 'text.prev');
  }
  $('mShow').addEventListener('click', showCurrent);
  async function showCurrent() {
    if (curTab === 'text') return showText();
    if (curTab === 'bible') return bibleShowFromPickers();
    if (curTab === 'lyrics') return showLyric();
    if (curTab === 'order') {
      if (!LIB.order.length) return;
      await saveOrder(true);
      const idx = ST && ST.screen === 'text' && ST.text.kind === 'order'
        ? LIB.order.findIndex((x) => x.id === ST.text.item_id) : 0;
      const cur = LIB.order[Math.max(0, idx)];
      if (cur && cur.ref) return doAction('bible.show', { ref: cur.ref, version: cur.version || undefined });
      return doAction('text.show', { kind: 'order', item_id: LIB.order[Math.max(0, idx)].id, chunk: 0 });
    }
    if (curTab === 'ppt') return $('btnDeckShow').click();
    if (curTab === 'image') {
      if (currentImage) return doAction('image.show', { url: currentImage.url, name: currentImage.name });
      toast('사진을 먼저 고르세요.', 'err'); return;
    }
    if (curTab === 'audio') {
      const i = (ST && ST.audio && ST.audio.index >= 0) ? ST.audio.index : 0;
      return doAction('audio.load', { index: i, autoplay: true });
    }
    if (curTab === 'video') {
      const v = (ST && ST.video) || {};
      return doAction('video.toggle');
    }
    if (curTab === 'youtube') return doAction('yt.play');
    if (curTab === 'settings') return doAction('standby.show');
  }
  $('qLyrics').addEventListener('click', () => switchTab('lyrics'));
  $('qPpt').addEventListener('click', () => switchTab('ppt'));
  $('qAudio').addEventListener('click', () => switchTab('audio'));
  $('qOrder').addEventListener('click', () => switchTab('order'));

  // ------------------------------------------------------------ 단축키
  function handleKey(k) {
    if (k === 'PageDown') { nav('next'); return true; }
    if (k === 'PageUp') { nav('prev'); return true; }
    if (k === 'b' || k === 'B') { doAction('black.toggle'); return true; }
    if (k === 'c' || k === 'C') { doAction('text.clear'); return true; }
    if (k === 's' || k === 'S') { doAction('standby.show'); return true; }
    if (k === 'Enter') { showCurrent(); return true; }
    return false;
  }
  document.addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    const tag = (e.target.tagName || '').toLowerCase();
    const editing = tag === 'input' || tag === 'textarea' || tag === 'select';
    // PageUp/PageDown 은 글자를 치는 키가 아니므로 입력칸에 포커스가 있어도(리스트를 누르면
    // 가사 입력칸으로 포커스가 옮겨감) 항상 슬라이드를 넘긴다.
    if ((e.key === 'PageDown' || e.key === 'PageUp') && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      handleKey(e.key);
      return;
    }
    if (editing) return;
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (handleKey(e.key)) e.preventDefault();
  });
  // 미리보기(iframe) 안을 클릭해도 PageDown·PageUp 이 컨트롤러로 전달되도록
  window.addEventListener('message', (e) => {
    if (e.origin !== location.origin || !e.data || e.data.type !== 'presenter-key') return;
    if (e.data.key === 'PageDown' || e.data.key === 'PageUp') handleKey(e.data.key);
  });

  // ------------------------------------------------------------ 초기화
  async function init() {
    try {
      const info = await api('/api/info');
      $('remoteUrl').textContent = info.remote_url.replace('http://', '');
      $('qrImg').src = '/qr.png?size=120&text=' + encodeURIComponent(info.remote_url) + '&v=' + Date.now();
      $('infoLan').textContent = info.lan_url;
      $('infoRemote').textContent = info.remote_url;
      $('infoRemote').href = info.remote_url;
      $('infoData').textContent = info.data_dir;
    } catch (e) {}
    await loadLibrary();
    try {
      ST = await api('/api/state');
      applyState(ST);
    } catch (e) {}
    connect();
  }
  function connect() {
    const es = new EventSource('/api/events?role=controller');
    es.onmessage = (ev) => {
      try {
        const m = JSON.parse(ev.data);
        if (m.type === 'state') applyState(m.state);
      } catch (e) {}
    };
    es.onopen = () => { $('chipOut').classList.remove('on'); };
    es.onerror = () => {};
  }
  window.addEventListener('resize', () => setTimeout(fitCanvas, 50));
  setInterval(() => { if (curTab === 'ppt') fitCanvas(); }, 1500);

  // 컨트롤러 창을 닫으면 서버에 알려 송출창·프로그램도 함께 종료되게 한다.
  // (새로고침은 곧바로 SSE가 다시 붙어 서버가 종료 예약을 취소한다)
  window.addEventListener('pagehide', () => {
    const body = JSON.stringify({ action: 'app.controller_closed' });
    try {
      const blob = new Blob([body], { type: 'application/json' });
      if (navigator.sendBeacon && navigator.sendBeacon('/api/do', blob)) return;
    } catch (e) {}
    try { fetch('/api/do', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body, keepalive: true }).catch(() => {}); } catch (e) {}
  });

  // 🎼 악보→PPT 패널이 덱을 등록하면 PPT 탭에서 바로 연다
  window.presenterDecksChanged = async function (id) {
    switchTab('ppt');
    try { await loadDecks(id); } catch (e) {}
  };

  // 재생 중인 음악이 없으면 첫 곡을 현재로 표시
  init();
})();
