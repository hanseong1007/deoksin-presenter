/* 휴대폰 리모컨 — 큰 버튼으로 자막·PPT·음악·블랙 제어 */
(function () {
  const $ = (id) => document.getElementById(id);
  let ST = null, LIB = null, listKind = 'lyrics';

  function api(path, opts) {
    return fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}))
      .then((r) => r.json());
  }
  function act(action, extra) {
    return api('/api/do', { method: 'POST', body: JSON.stringify(Object.assign({ action }, extra || {})) })
      .then((r) => { if (r.state) apply(r.state); });
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function label(s) {
    if (s.black) return '⬛ 블랙';
    const map = { standby: '대기화면', text: '자막', bible: '성경', slide: 'PPT', image: '사진', video: '동영상',
                  youtube: '유튜브', blank: '배경만', powerpoint: 'PowerPoint 원본' };
    return map[s.screen] || s.screen;
  }

  function apply(s) {
    ST = s;
    document.title = '덕신 리모컨 · ' + label(s);
    let now = label(s), sub = '';
    if (s.screen === 'text' || s.screen === 'blank') {
      const t = s.text || {};
      now = s.screen === 'blank' ? '자막 없음' : (t.title || (t.lines && t.lines[0]) || '자막');
      const c = t.chunk_count > 1 ? ' (' + (t.chunk + 1) + '/' + t.chunk_count + ')' : '';
      sub = (t.kind === 'lyrics' ? '찬양' : '자막') + c + (t.stanza ? ' · ' + t.stanza : '');
    } else if (s.screen === 'slide') {
      now = 'PPT ' + (s.slide.index + 1) + ' / ' + s.slide.total;
      sub = s.slide.name || '';
    } else if (s.screen === 'bible') {
      const b = s.bible || {};
      now = b.title || '성경';
      const cmp = (b.compare_mode && b.compare_mode !== 'none') ? ' vs ' + (b.compare_name || '') : '';
      sub = '성경 · ' + (b.version_name || '') + cmp + (b.slide_count > 1 ? ' (' + ((b.index || 0) + 1) + '/' + b.slide_count + ')' : '');
    } else if (s.screen === 'video') { now = '동영상'; sub = s.video.name || ''; }
    else if (s.screen === 'youtube') { now = '유튜브'; sub = s.yt.title || ''; }
    else if (s.screen === 'image') sub = s.image.name || '';
    else if (s.screen === 'powerpoint') sub = (s.ppt && s.ppt.file) || 'PowerPoint에서 재생 중';
    else if (s.screen === 'standby') sub = (s.standby && s.standby.sub) || '';
    $('nowText').textContent = now;
    $('nowSub').textContent = sub;
    const bb = s.bible || {};
    $('bName').textContent = bb.title ? (bb.title + ' · ' + (bb.version_name || '') + (bb.slide_count > 1 ? ' (' + ((bb.index || 0) + 1) + '/' + bb.slide_count + ')' : '')) : '송출 중인 성경 없음';
    $('bShow').textContent = (s.screen === 'bible') ? '📖 성경 송출 중' : '📖 성경 송출';

    $('aToggle').textContent = s.audio.playing ? '⏸ 일시정지' : '▶ 재생';
    $('aName').textContent = s.audio.name || '재생 중인 음악 없음';
    if (document.activeElement !== $('aVol')) {
      $('aVol').value = Math.round((s.audio.volume == null ? 0.8 : s.audio.volume) * 100);
      $('aVolV').textContent = $('aVol').value;
    }
    const pptOn = !!(s.ppt && s.ppt.active);
    $('btnPptEnd').style.display = pptOn ? '' : 'none';
    $('vToggle').textContent = s.video.playing ? '⏸' : '▶';
    $('vName').textContent = s.video.name || '동영상 없음';
    const dot = $('connDot');
    dot.classList.add('on');
    dot.querySelector('span').textContent = '연결됨';
    highlight();
  }

  function highlight() {
    const id = ST && ST.text ? ST.text.item_id : '';
    document.querySelectorAll('#quickList button').forEach((b) => {
      b.classList.toggle('active', b.dataset.id === id);
    });
  }

  function renderList() {
    if (!LIB) return;
    const box = $('quickList');
    box.innerHTML = '';
    let items = [];
    if (listKind === 'lyrics') items = LIB.lyrics;
    else if (listKind === 'texts') items = LIB.texts;
    else items = LIB.order;
    items.forEach((it) => {
      const b = document.createElement('button');
      b.dataset.id = it.id;
      b.textContent = (listKind === 'order' ? (it.time ? it.time + ' ' : '') : '') + (it.title || '(제목 없음)');
      b.addEventListener('click', () => {
        act('text.show', { kind: listKind === 'lyrics' ? 'lyrics' : listKind === 'order' ? 'order' : 'text',
          item_id: it.id, chunk: 0 });
      });
      box.appendChild(b);
    });
    if (!items.length) box.innerHTML = '<div class="small muted" style="padding:8px">등록된 항목이 없습니다.</div>';
    highlight();
  }

  $('btnNext').addEventListener('click', () => {
    if (ST && ST.ppt && ST.ppt.active) act('powerpoint.next');
    else if (ST && ST.screen === 'slide') act('slide.next');
    else if (ST && ST.screen === 'image') act('image.next');
    else if (ST && ST.screen === 'bible') act('bible.next');
    else act('text.next');
  });
  $('btnPrev').addEventListener('click', () => {
    if (ST && ST.ppt && ST.ppt.active) act('powerpoint.prev');
    else if (ST && ST.screen === 'slide') act('slide.prev');
    else if (ST && ST.screen === 'image') act('image.prev');
    else if (ST && ST.screen === 'bible') act('bible.prev');
    else act('text.prev');
  });
  $('bPrev').addEventListener('click', () => act('bible.prev'));
  $('bNext').addEventListener('click', () => act('bible.next'));
  $('bShow').addEventListener('click', () => act('bible.resume'));
  $('bClear').addEventListener('click', () => act('bible.clear'));
  $('btnBlack').addEventListener('click', () => {
    if (ST && ST.ppt && ST.ppt.active) act('powerpoint.black');
    else act('black.toggle');
  });
  $('btnPptEnd').addEventListener('click', () => act('powerpoint.end'));
  $('btnClear').addEventListener('click', () => act('text.clear'));
  $('btnStandby').addEventListener('click', () => act('standby.show'));
  $('aToggle').addEventListener('click', () => act('audio.toggle'));
  $('aPrev').addEventListener('click', () => act('audio.prev'));
  $('aNext').addEventListener('click', () => act('audio.next'));
  $('aVol').addEventListener('input', (e) => {
    $('aVolV').textContent = e.target.value;
    act('audio.volume', { volume: Number(e.target.value) / 100 });
  });
  $('vToggle').addEventListener('click', () => {
    const playing = ST && ST.video && ST.video.playing;
    act(playing ? 'video.pause' : 'video.play');
  });
  $('vBack').addEventListener('click', () => {
    const t = ST && ST.video ? (ST.video.time || 0) : 0;
    act('video.seek', { time: Math.max(0, t - 10) });
  });
  $('vFwd').addEventListener('click', () => {
    const t = ST && ST.video ? (ST.video.time || 0) : 0;
    act('video.seek', { time: t + 10 });
  });
  $('ytToggle').addEventListener('click', () => act('yt.toggle'));

  document.querySelectorAll('[data-list]').forEach((b) => {
    b.addEventListener('click', () => {
      listKind = b.dataset.list;
      document.querySelectorAll('[data-list]').forEach((x) => x.classList.toggle('active', x === b));
      renderList();
    });
  });

  async function boot() {
    try { LIB = await api('/api/library'); renderList(); } catch (e) {}
    try { apply(await api('/api/state')); } catch (e) {}
    const es = new EventSource('/api/events?role=remote');
    es.onmessage = (ev) => {
      try {
        const m = JSON.parse(ev.data);
        if (m.type === 'state') apply(m.state);
      } catch (e) {}
    };
    es.onerror = () => {
      const d = $('connDot'); d.classList.remove('on');
      d.querySelector('span').textContent = '끊김';
    };
  }
  boot();

  // 화면 꺼짐 방지 (지원하는 브라우저만)
  if ('wakeLock' in navigator) {
    const lock = () => navigator.wakeLock.request('screen').catch(() => {});
    lock();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) lock(); });
  }
})();
