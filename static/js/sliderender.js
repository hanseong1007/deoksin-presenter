/* 슬라이드 렌더러 — 컨트롤러 편집 화면과 송출창이 함께 사용
 *
 * 슬라이드 모델(pptx_model.py 가 만든 JSON)을 화면에 그린다.
 * 컨테이너 font-size = 슬라이드 1pt 에 해당하는 px 로 두어, 상자 여백·테두리·글자 크기를
 * 모두 'em(1em = 1pt)' 으로 맞춘다. 상자 글자는 넘치면 --k 배율로 자동 축소한다.
 */
(function () {
  const SVGNS = 'http://www.w3.org/2000/svg';
  const FONT_FALLBACK = '"Malgun Gothic","맑은 고딕","Noto Sans KR","Noto Sans CJK KR",' +
    '"Apple SD Gothic Neo","NanumGothic",sans-serif';
  const KFONT_ALIAS = {
    '맑은 고딕': 'Malgun Gothic', 'malgun gothic': 'Malgun Gothic',
    '바탕': 'Batang', '굴림': 'Gulim', '돋움': 'Dotum', '궁서': 'Gungsuh',
    '새굴림': 'New Gulim', '휴먼옛체': 'HumanOld', 'HY헤드라인M': 'HYHeadLine M',
    'HY중고딕': 'HYGothic-Medium', '함초롬바탕': 'HCR Batang', '함초롬돋움': 'HCR Dotum',
    '나눔고딕': 'NanumGothic', '나눔명조': 'NanumMyeongjo',
    'nanumgothic': 'NanumGothic', 'nanummyeongjo': 'NanumMyeongjo',
    'noto sans kr': 'Noto Sans KR', 'arial': 'Arial', 'georgia': 'Georgia',
  };
  const GEOM_CLIP = {
    rtTriangle: 'polygon(0 0, 0 100%, 100% 100%)',
    triangle: 'polygon(50% 0, 100% 100%, 0 100%)',
    diamond: 'polygon(50% 0, 100% 50%, 50% 100%, 0 50%)',
    parallelogram: 'polygon(18% 0, 100% 0, 82% 100%, 0 100%)',
    trapezoid: 'polygon(18% 0, 82% 0, 100% 100%, 0 100%)',
    homePlate: 'polygon(0 0, 78% 0, 100% 50%, 78% 100%, 0 100%)',
    chevron: 'polygon(0 0, 80% 0, 100% 50%, 80% 100%, 0 100%, 20% 50%)',
  };

  function el(tag, cls, css) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (css) e.style.cssText = css;
    return e;
  }

  function fontStack(name) {
    const out = [];
    const n = String(name || '').trim();
    if (n) {
      const clean = n.replace(/["']/g, '');
      out.push('"' + clean + '"');
      const alias = KFONT_ALIAS[clean] || KFONT_ALIAS[clean.toLowerCase()];
      if (alias && alias.toLowerCase() !== clean.toLowerCase()) out.push('"' + alias + '"');
    }
    out.push(FONT_FALLBACK);
    return out.join(',');
  }

  function rgba(hex, alpha) {
    if (!hex) return 'transparent';
    hex = String(hex).trim();
    if (hex[0] !== '#') return hex;
    if (alpha == null || alpha >= 0.999) return hex;
    let hh = hex.slice(1);
    if (hh.length === 3) hh = hh.split('').map(function (c) { return c + c; }).join('');
    const n = parseInt(hh, 16);
    if (isNaN(n)) return hex;
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return 'rgba(' + r + ',' + g + ',' + b + ',' + Math.max(0, Math.min(1, alpha)) + ')';
  }

  function gradientCss(g) {
    const stops = (g.stops || []).map(function (s) {
      return rgba(s.color, s.alpha) + ' ' + Math.round((s.pos || 0) * 1000) / 10 + '%';
    }).join(',');
    if (!stops) return '';
    return 'linear-gradient(' + (g.angle == null ? 90 : g.angle) + 'deg,' + stops + ')';
  }

  function fillStyle(node, sh) {
    if (sh.fill_grad && sh.fill_grad.stops && sh.fill_grad.stops.length) {
      node.style.background = gradientCss(sh.fill_grad);
    } else if (sh.fill_image) {
      node.style.backgroundImage = 'url("' + sh.fill_image + '")';
      node.style.backgroundSize = '100% 100%';
      node.style.backgroundRepeat = 'no-repeat';
    } else if (sh.fill) {
      node.style.background = rgba(sh.fill, sh.fill_alpha);
    }
  }

  function lineStyle(node, sh) {
    if (sh.line && sh.line_width) {
      node.style.boxSizing = 'border-box';
      node.style.borderStyle = (sh.line_dash === 'dash' || sh.line_dash === 'sysDash' ||
        sh.line_dash === 'lgDash' || sh.line_dash === 'dot') ? 'dashed' : 'solid';
      node.style.borderColor = rgba(sh.line, sh.line_alpha);
      node.style.borderWidth = sh.line_width + 'em';
    }
  }

  function geomStyle(node, sh) {
    const g = sh.shape || sh.geom || 'rect';
    if (g === 'ellipse') { node.style.borderRadius = '50%'; return; }
    if (g === 'roundRect') {
      node.style.borderRadius = (sh.radius_pt ? sh.radius_pt + 'em' : '0.4em');
      return;
    }
    if (GEOM_CLIP[g]) node.style.clipPath = GEOM_CLIP[g];
  }

  function transform(node, sh) {
    const parts = [];
    if (sh.flipH || sh.flipV) {
      parts.push('scale(' + (sh.flipH ? -1 : 1) + ',' + (sh.flipV ? -1 : 1) + ')');
    }
    if (sh.rot) parts.push('rotate(' + sh.rot + 'deg)');
    if (parts.length) node.style.transform = parts.join(' ');
  }

  function place(box, sh) {
    box.style.left = (sh.x * 100) + '%';
    box.style.top = (sh.y * 100) + '%';
    box.style.width = (sh.w * 100) + '%';
    box.style.height = (sh.h * 100) + '%';
    transform(box, sh);
  }

  // ---------------------------------------------------------------- 문단
  function bulletText(bullet, counter) {
    if (!bullet) return '';
    if (bullet.auto) {
      const n = (counter[bullet.auto] = (counter[bullet.auto] || (bullet.start || 1) - 1) + 1);
      switch (bullet.auto) {
        case 'alphaLcParenR': return String.fromCharCode(96 + ((n - 1) % 26) + 1) + ') ';
        case 'alphaUcParenR': return String.fromCharCode(64 + ((n - 1) % 26) + 1) + ') ';
        case 'romanLcParenR': return toRoman(n).toLowerCase() + ') ';
        default: return n + '. ';
      }
    }
    return (bullet.char || '•') + ' ';
  }

  function toRoman(num) {
    const map = [[10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']];
    let out = '';
    for (const [v, s] of map) { while (num >= v) { out += s; num -= v; } }
    return out || 'I';
  }

  function paragraphNode(p, shAlign, baseFont, counter) {
    const line = el('div', 'par');
    const size = p.size || 18;
    line.style.textAlign = p.align || shAlign || 'left';
    line.style.fontSize = 'calc(' + size + 'em * var(--k, 1))';
    line.style.fontWeight = p.bold ? 800 : 400;
    line.style.fontStyle = p.italic ? 'italic' : 'normal';
    line.style.color = p.color || '#111';
    line.style.lineHeight = String(p.line_height || 1.2);
    line.style.whiteSpace = 'pre-wrap';
    line.style.wordBreak = 'normal';
    line.style.overflowWrap = 'anywhere';
    if (p.space_before) line.style.marginTop = (p.space_before / size) + 'em';
    if (p.space_after) line.style.marginBottom = (p.space_after / size) + 'em';
    if (p.bullet) {
      const bs = el('span', 'bullet');
      bs.textContent = bulletText(p.bullet, counter);
      line.appendChild(bs);
      const hang = 1.15;
      const marL = p.marL ? Math.max(0, p.marL) / size : 0;
      line.style.paddingLeft = (marL + hang) + 'em';
      line.style.textIndent = (-hang) + 'em';
    }
    const runs = (p.runs && p.runs.length) ? p.runs
      : [{ text: p.text || '', size: size, bold: p.bold, italic: p.italic, color: p.color }];
    runs.forEach(function (r) {
      const sp = el('span');
      sp.textContent = r.text == null ? '' : r.text;
      const rs = r.size || size;
      if (Math.abs(rs - size) > 0.01) sp.style.fontSize = (rs / size) + 'em';
      if (r.bold != null) sp.style.fontWeight = r.bold ? 800 : 400;
      if (r.italic != null) sp.style.fontStyle = r.italic ? 'italic' : 'normal';
      if (r.color) sp.style.color = r.color;
      if (r.font) sp.style.fontFamily = fontStack(r.font);
      if (r.underline) sp.style.textDecoration = 'underline';
      if (r.strike) sp.style.textDecoration = 'line-through';
      if (r.baseline) {
        sp.style.verticalAlign = r.baseline > 0 ? 'super' : 'sub';
        sp.style.fontSize = (rs * 0.68 / size) + 'em';
      }
      line.appendChild(sp);
    });
    if (!line.childNodes.length) line.textContent = '\u00a0';
    return line;
  }

  // ---------------------------------------------------------------- 도형
  function textNode(sh) {
    const box = el('div', 'shape text');
    box.style.display = 'flex';
    box.style.flexDirection = 'column';
    box.style.justifyContent = sh.valign === 'top' ? 'flex-start'
      : (sh.valign === 'bottom' ? 'flex-end' : 'center');
    box.style.alignItems = 'stretch';
    const ins = sh.insets || [7.2, 3.6, 7.2, 3.6]; // [l, t, r, b] pt
    box.style.padding = ins[1] + 'em ' + ins[2] + 'em ' + ins[3] + 'em ' + ins[0] + 'em';
    box.style.fontFamily = fontStack(sh.font);
    box.style.whiteSpace = sh.wrap === 'none' ? 'pre' : 'normal';
    if (sh.vert && sh.vert !== 'horz') box.style.writingMode = 'vertical-rl';
    fillStyle(box, sh);
    lineStyle(box, sh);
    geomStyle(box, sh);
    if (sh.alpha != null && sh.alpha < 1) box.style.opacity = sh.alpha;
    box.dataset.fit = sh.autofit === 'none' && !sh.fit_shrink ? '0' : '1';
    const counter = {};
    (sh.paragraphs || []).forEach(function (p) {
      box.appendChild(paragraphNode(p, sh.align, sh.font, counter));
    });
    return box;
  }

  function imageNode(sh) {
    const box = el('div', 'shape image');
    box.style.overflow = 'hidden';
    const wrap = el('div', '', 'position:absolute;inset:0;overflow:hidden');
    const img = el('img');
    if (sh.src) img.src = sh.src;
    img.draggable = false;
    const c = sh.crop || [0, 0, 0, 0];
    const w = 1 / Math.max(0.05, 1 - (c[0] || 0) - (c[2] || 0));
    const h = 1 / Math.max(0.05, 1 - (c[1] || 0) - (c[3] || 0));
    img.style.cssText =
      'position:absolute;width:' + (w * 100) + '%;height:' + (h * 100) + '%;left:' +
      (-(c[0] || 0) * w * 100) + '%;top:' + (-(c[1] || 0) * h * 100) +
      '%;object-fit:fill;max-width:none;display:block;pointer-events:none';
    wrap.appendChild(img);
    box.appendChild(wrap);
    if (sh.line && sh.line_width) lineStyle(box, sh);
    geomStyle(box, sh);
    if (sh.alpha != null && sh.alpha < 1) box.style.opacity = sh.alpha;
    return box;
  }

  function tableNode(sh) {
    const box = el('div', 'shape table');
    box.style.overflow = 'hidden';
    const table = el('table');
    table.style.cssText = 'width:100%;height:100%;table-layout:fixed;border-collapse:collapse';
    const cols = sh.cols || [];
    if (cols.length) {
      const cg = el('colgroup');
      cols.forEach(function (f) {
        const col = el('col');
        col.style.width = (f * 100) + '%';
        cg.appendChild(col);
      });
      table.appendChild(cg);
    }
    const cells = sh.cells;
    let grid = null;
    if (Array.isArray(cells) && cells.length) grid = cells;
    else if (Array.isArray(sh.rows) && sh.rows.length) {
      grid = sh.rows.map(function (r) {
        return r.map(function (t) { return { text: t, paragraphs: [{ text: t, size: sh.size || 18, color: sh.color || '#111' }] }; });
      });
    }
    (grid || []).forEach(function (row) {
      const tr = el('tr');
      row.forEach(function (c) {
        if (!c || c.skip) return;
        const td = el('td');
        if (c.colspan > 1) td.colSpan = c.colspan;
        if (c.rowspan > 1) td.rowSpan = c.rowspan;
        td.style.border = (c.border === false) ? 'none' : '0.6em solid rgba(120,140,170,.45)';
        td.style.padding = '0';
        td.style.verticalAlign = c.valign === 'middle' ? 'middle' : (c.valign === 'bottom' ? 'bottom' : 'top');
        td.style.overflow = 'hidden';
        if (c.fill_grad && c.fill_grad.stops) td.style.background = gradientCss(c.fill_grad);
        else if (c.fill_image) { td.style.backgroundImage = 'url("' + c.fill_image + '")'; td.style.backgroundSize = '100% 100%'; }
        else if (c.fill) td.style.background = rgba(c.fill, c.fill_alpha);
        const inner = el('div', 'cellin');
        const ins = c.insets || [7.2, 3.6, 7.2, 3.6];
        inner.style.padding = ins[1] + 'em ' + ins[2] + 'em ' + ins[3] + 'em ' + ins[0] + 'em';
        inner.style.height = '100%';
        inner.style.display = 'flex';
        inner.style.flexDirection = 'column';
        inner.style.justifyContent = c.valign === 'middle' ? 'center' : (c.valign === 'bottom' ? 'flex-end' : 'flex-start');
        const paras = c.paragraphs && c.paragraphs.length ? c.paragraphs
          : [{ text: c.text || '', size: c.size || sh.size || 14, color: c.color || sh.color }];
        const counter = {};
        paras.forEach(function (p) { inner.appendChild(paragraphNode(p, 'left', null, counter)); });
        td.appendChild(inner);
        tr.appendChild(td);
      });
      table.appendChild(tr);
    });
    box.appendChild(table);
    return box;
  }

  function decoNode(sh) {
    const box = el('div', 'shape shape-deco');
    fillStyle(box, sh);
    lineStyle(box, sh);
    geomStyle(box, sh);
    if (sh.alpha != null && sh.alpha < 1) box.style.opacity = sh.alpha;
    return box;
  }

  function lineNode(sh, ctx) {
    const box = el('div', 'shape line-deco');
    box.style.overflow = 'visible';
    const svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('viewBox', '0 0 100 100');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;overflow:visible';
    const ln = document.createElementNS(SVGNS, 'line');
    ln.setAttribute('x1', sh.flipH ? 100 : 0);
    ln.setAttribute('y1', sh.flipV ? 100 : 0);
    ln.setAttribute('x2', sh.flipH ? 0 : 100);
    ln.setAttribute('y2', sh.flipV ? 0 : 100);
    ln.setAttribute('stroke', sh.line || '#808080');
    ln.setAttribute('stroke-width', String(Math.max(0.5, (sh.line_width || 1) * (ctx.pxPt || 1))));
    ln.setAttribute('vector-effect', 'non-scaling-stroke');
    ln.setAttribute('stroke-linecap', 'butt');
    if (sh.line_alpha != null && sh.line_alpha < 1) ln.setAttribute('stroke-opacity', String(sh.line_alpha));
    if (sh.line_dash === 'dash' || sh.line_dash === 'sysDash' || sh.line_dash === 'lgDash') {
      ln.setAttribute('stroke-dasharray', '6 4');
    } else if (sh.line_dash === 'dot' || sh.line_dash === 'sysDot') {
      ln.setAttribute('stroke-dasharray', '1.5 3');
    }
    svg.appendChild(ln);
    box.appendChild(svg);
    return box;
  }

  function shapeNode(sh, ctx) {
    const type = sh.type || 'text';
    let box;
    if (type === 'image') box = imageNode(sh);
    else if (type === 'table') box = tableNode(sh);
    else if (type === 'line') box = lineNode(sh, ctx);
    else if (type === 'shape') box = decoNode(sh);
    else box = textNode(sh);
    box.style.position = 'absolute';
    if (sh.id) box.dataset.sid = sh.id;
    place(box, sh);
    return box;
  }

  // 글자가 상자를 넘치면 --k 배율로 줄여 맞춘다 (PowerPoint 자동 맞춤/넘침 방지)
  function autoFit(box) {
    if (!box || box.dataset.fit === '0') return;
    const pars = box.children;
    if (!pars.length) return;
    const cs = getComputedStyle(box);
    const padT = parseFloat(cs.paddingTop) || 0;
    const padB = parseFloat(cs.paddingBottom) || 0;
    const avail = box.clientHeight - padT - padB;
    if (avail <= 0) return;
    let k = 1;
    const measure = function () {
      const first = pars[0], last = pars[pars.length - 1];
      const r1 = first.getBoundingClientRect(), r2 = last.getBoundingClientRect();
      return r2.bottom - r1.top;
    };
    let guard = 0;
    let nat = measure();
    while (nat > avail + 0.5 && k > 0.25 && guard++ < 24) {
      k *= Math.max(0.86, Math.min(0.97, Math.sqrt(avail / nat)));
      box.style.setProperty('--k', k.toFixed(4));
      nat = measure();
    }
  }

  // ---------------------------------------------------------------- 단계별 등장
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
    if ((sh.type || 'text') === 'text') {
      Array.from(node.children).forEach(function (ln, i) {
        const gi = map.get(sh.id + '#' + i);
        if (gi !== undefined && gi >= step) ln.style.visibility = 'hidden';
      });
    }
  }

  // ---------------------------------------------------------------- 그리기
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
    if (slide && slide.bg_grad && slide.bg_grad.stops && slide.bg_grad.stops.length) {
      container.style.background = gradientCss(slide.bg_grad);
    }
    const w = container.clientWidth || 1;
    const h = container.clientHeight || 1;
    container._lastW = w;
    const deckW = (deck && deck.width) || 12192000;
    const pt = Math.max(1, deckW / 12700);
    const pxPt = Math.max(0.02, w / pt);
    container.style.fontSize = pxPt + 'px';
    const ctx = { pxPt: pxPt, w: w, h: h };
    if (slide && slide.bg_image) {
      const b = el('img', '', 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover;pointer-events:none');
      b.src = slide.bg_image;
      b.draggable = false;
      container.appendChild(b);
    }
    const map = revealMap(slide);
    const step = (opts.step === undefined || opts.step === null) ? 1e9 : opts.step;
    ((slide && slide.shapes) || []).forEach(function (sh) {
      try {
        const node = shapeNode(sh, ctx);
        if (opts.selectedId && sh.id === opts.selectedId) node.classList.add('selected');
        if (opts.editable) node.setAttribute('data-editable', '1');
        applyStep(node, sh, map, step);
        container.appendChild(node);
        if ((sh.type || 'text') === 'text') autoFit(node);
      } catch (e) {
        // 한 도형이 그려지지 않아도 나머지 도형은 그린다
      }
    });
    if (!(slide && slide.shapes && slide.shapes.length)) {
      const empty = el('div', '', 'position:absolute;inset:0;display:grid;place-items:center;color:#4a5a78;font-size:14px');
      empty.textContent = '빈 슬라이드';
      container.appendChild(empty);
    }
  }

  window.renderSlide = render;
})();
