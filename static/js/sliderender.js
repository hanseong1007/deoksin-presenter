/* 슬라이드 렌더러 — 컨트롤러 편집 화면과 송출창이 함께 사용 */
(function () {
  function el(tag, cls, css) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (css) e.style.cssText = css;
    return e;
  }

  function shapeNode(sh) {
    const box = el('div', 'shape ' + (sh.type || 'text'));
    box.style.left = (sh.x * 100) + '%';
    box.style.top = (sh.y * 100) + '%';
    box.style.width = (sh.w * 100) + '%';
    box.style.height = (sh.h * 100) + '%';
    if (sh.id) box.dataset.sid = sh.id;
    if (sh.type === 'image') {
      const wrap = el('div', '', 'position:absolute;inset:0;overflow:hidden');
      const img = el('img');
      img.src = sh.src || '';
      img.draggable = false;
      const c = sh.crop || [0, 0, 0, 0];
      const w = 1 / Math.max(0.05, 1 - (c[0] || 0) - (c[2] || 0));
      const h = 1 / Math.max(0.05, 1 - (c[1] || 0) - (c[3] || 0));
      img.style.cssText =
        'position:absolute;width:' + (w * 100) + '%;height:' + (h * 100) + '%;left:' +
        (-(c[0] || 0) * w * 100) + '%;top:' + (-(c[1] || 0) * h * 100) + '%;object-fit:fill';
      wrap.appendChild(img);
      box.appendChild(wrap);
      return box;
    }
    if (sh.type === 'table') {
      const table = el('table');
      (sh.rows || []).forEach(function (row) {
        const tr = el('tr');
        row.forEach(function (cell) {
          const td = el('td');
          td.textContent = cell;
          tr.appendChild(td);
        });
        table.appendChild(tr);
      });
      table.style.fontSize = (sh.size || 18) + 'em';
      table.style.color = sh.color || '#fff';
      box.appendChild(table);
      return box;
    }
    // 글자 상자
    if (sh.fill) box.style.background = sh.fill;
    const align = sh.align || 'center';
    box.style.textAlign = align;
    box.style.alignItems = align === 'center' ? 'center' : (align === 'right' ? 'flex-end' : 'flex-start');
    box.style.justifyContent = sh.valign === 'top' ? 'flex-start'
      : (sh.valign === 'bottom' ? 'flex-end' : 'center');
    (sh.paragraphs || []).forEach(function (p) {
      const line = el('div');
      line.textContent = p.text === '' ? '\u00a0' : p.text;
      line.style.fontSize = (p.size || 18) + 'em';
      line.style.fontWeight = p.bold ? 800 : 400;
      line.style.fontStyle = p.italic ? 'italic' : 'normal';
      line.style.color = p.color || '#fff';
      line.style.textAlign = p.align || align;
      line.style.lineHeight = 1.12;
      line.style.width = '100%';
      line.style.fontFamily = 'inherit';
      box.appendChild(line);
    });
    return box;
  }

  function revealMap(slide) {
    const map = new Map();
    ((slide && slide.steps) || []).forEach(function (group, gi) {
      (group || []).forEach(function (it) {
        if (!it || !it.sid) return;
        if (it.from === undefined || it.from === null) {
          map.set(it.sid + '#*', gi);
        } else {
          const to = (it.to === undefined || it.to === null) ? it.from : it.to;
          for (let p = it.from; p <= to; p++) map.set(it.sid + '#' + p, gi);
        }
      });
    });
    return map;
  }

  function applyStep(node, sh, map, step) {
    const g = map.get(sh.id + '#*');
    if (g !== undefined && g >= step) node.style.visibility = 'hidden';
    if (sh.type === 'text') {
      Array.from(node.children).forEach(function (ln, i) {
        const gi = map.get(sh.id + '#' + i);
        if (gi !== undefined && gi >= step) ln.style.visibility = 'hidden';
      });
    }
  }

  function render(container, slide, deck, opts) {
    opts = opts || {};
    container._slide = slide; container._deck = deck; container._opts = opts;
    if (!container._ro && window.ResizeObserver) {
      container._ro = new ResizeObserver(function () {
        const w = container.clientWidth;
        if (Math.abs(w - (container._lastW || 0)) > 1 && w > 0) {
          render(container, container._slide, container._deck, container._opts);
        }
      });
      container._ro.observe(container);
    }
    container.classList.add('slideRender');
    container.innerHTML = '';
    container.style.background = slide && slide.bg ? slide.bg : '#000';
    const h = container.clientHeight || 1;
    const w = container.clientWidth || 1;
    container._lastW = w;
    const pt = Math.max(1, ((deck && deck.width) || 12192000) / 12700);
    container.style.fontSize = Math.max(0.02, w / pt) + 'px';
    if (slide && slide.bg_image) {
      const b = el('img', '', 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover');
      b.src = slide.bg_image;
      container.appendChild(b);
    }
    const map = revealMap(slide);
    const step = (opts.step === undefined || opts.step === null) ? 1e9 : opts.step;
    ((slide && slide.shapes) || []).forEach(function (sh) {
      const node = shapeNode(sh);
      if (opts.selectedId && sh.id === opts.selectedId) node.classList.add('selected');
      if (opts.editable) node.setAttribute('data-editable', '1');
      applyStep(node, sh, map, step);
      container.appendChild(node);
    });
    if (!(slide && slide.shapes && slide.shapes.length)) {
      const empty = el('div', '', 'position:absolute;inset:0;display:grid;place-items:center;color:#4a5a78;font-size:14px');
      empty.textContent = '빈 슬라이드';
      container.appendChild(empty);
    }
  }

  window.renderSlide = render;
})();
