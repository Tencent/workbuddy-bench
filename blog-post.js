/* ============================================================
   blog-post.js — article page behaviour
   - TOC rail + inline TOC generated from .post h2[id]
   - scrollspy and reading progress on the rail
   - heading anchors, sidenote toggles, citation previews
   ============================================================ */
(function () {
  'use strict';

  var post = document.querySelector('.post');
  if (!post) return;

  var isEn = /^en/i.test(document.documentElement.lang || (document.body && document.body.getAttribute('data-locale')) || '');
  var heads = Array.prototype.slice.call(post.querySelectorAll('h2[id], h3[id][data-toc]'));

  heads.forEach(function (hd) {
    hd._tocLabel = hd.getAttribute('data-toc') || hd.textContent.trim();
  });

  Array.prototype.slice.call(post.querySelectorAll('h2[id], h3[id]')).forEach(function (hd) {
    var a = document.createElement('a');
    a.className = 'anchor';
    a.href = '#' + hd.id;
    a.textContent = '#';
    a.setAttribute('aria-label', isEn ? 'Link to this section' : '本节链接');
    hd.appendChild(a);
  });

  function label(hd) {
    return hd._tocLabel || hd.getAttribute('data-toc') || hd.textContent.replace(/#$/, '').trim();
  }

  function build(list, onPick) {
    return heads.map(function (hd) {
      var li = document.createElement('li');
      if (hd.tagName === 'H3') li.className = 'is-sub';
      var a = document.createElement('a');
      a.href = '#' + hd.id;
      a.textContent = label(hd);
      if (onPick) a.addEventListener('click', onPick);
      li.appendChild(a);
      list.appendChild(li);
      return a;
    });
  }

  var rail = document.querySelector('.post-toc ol');
  var inlineDetails = document.querySelector('.post-toc-inline');
  var inline = inlineDetails ? inlineDetails.querySelector('ol') : null;
  var railLinks = rail ? build(rail) : [];
  if (inline) build(inline, function () { inlineDetails.removeAttribute('open'); });
  var bar = document.querySelector('.post-toc__progress');
  var pctEl = document.querySelector('[data-read-pct]');

  function onScroll() {
    var line = (parseInt(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h'), 10) || 60) + 40;
    var cur = 0;
    heads.forEach(function (hd, i) { if (hd.getBoundingClientRect().top <= line) cur = i; });
    var atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
    if (atBottom) cur = heads.length - 1;
    railLinks.forEach(function (a, i) { a.classList.toggle('is-active', i === cur); });
    var r = post.getBoundingClientRect();
    var total = r.height - window.innerHeight;
    var pct = atBottom ? 1 : (total > 0 ? Math.min(1, Math.max(0, -r.top / total)) : 1);
    if (bar && rail) bar.style.height = (pct * rail.clientHeight) + 'px';
    if (pctEl) pctEl.textContent = Math.round(pct * 100) + '%';
  }
  if (heads.length) {
    var ticking = false;
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () { onScroll(); ticking = false; });
    }, { passive: true });
    window.addEventListener('resize', onScroll);
    onScroll();
  }

  /* sidenotes: numbered automatically; tap to open below 1360px */
  Array.prototype.slice.call(post.querySelectorAll('.sn')).forEach(function (sn, i) {
    var n = String(i + 1);
    sn.setAttribute('data-n', n);
    var ref = document.createElement('button');
    ref.type = 'button';
    ref.className = 'sn-ref';
    ref.textContent = n;
    ref.setAttribute('aria-label', (isEn ? 'Note ' : '旁注 ') + n);
    ref.addEventListener('click', function () { sn.classList.toggle('is-open'); });
    sn.parentNode.insertBefore(ref, sn);
  });

  /* citations: <a class="cite" href="#S01">S01</a> previews the matching .sources li */
  var pop = document.createElement('div');
  pop.className = 'cite-pop';
  pop.setAttribute('role', 'tooltip');
  document.body.appendChild(pop);
  var hideT = null;

  function showPop(a) {
    var id = a.getAttribute('href').slice(1);
    var src = document.getElementById(id);
    if (!src) return;
    clearTimeout(hideT);
    pop.innerHTML = '<span class="cite-pop__id">' + id + '</span>' + src.innerHTML;
    var r = a.getBoundingClientRect();
    var left = Math.min(window.innerWidth - 336, Math.max(12, r.left + r.width / 2 - 160));
    pop.style.left = (left + window.scrollX) + 'px';
    pop.style.top = (r.bottom + window.scrollY + 8) + 'px';
    pop.classList.add('is-on');
  }
  function hidePop() { hideT = setTimeout(function () { pop.classList.remove('is-on'); }, 80); }

  Array.prototype.slice.call(post.querySelectorAll('a.cite')).forEach(function (a) {
    a.addEventListener('mouseenter', function () { showPop(a); });
    a.addEventListener('focus', function () { showPop(a); });
    a.addEventListener('mouseleave', hidePop);
    a.addEventListener('blur', hidePop);
  });

  /* rough charts: hand-drawn bars and axes for the data figures */
  (function () {
    if (!window.rough) return;
    var charts = Array.prototype.slice.call(post.querySelectorAll('svg[data-rough]'));
    if (!charts.length) return;

    function token(name, fallback) {
      var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return v || fallback;
    }

    function roughify(svg) {
      if (!svg.__roughOriginal) svg.__roughOriginal = svg.innerHTML;
      else svg.innerHTML = svg.__roughOriginal;

      var rc = window.rough.svg(svg);
      var fine = svg.getAttribute('data-rough') === 'fine';
      var ink = token('--rough-ink', '#2E2A4A');
      var paper = token('--rough-paper', '#FFF8EE');
      var vb = svg.viewBox && svg.viewBox.baseVal;
      var w = vb && vb.width ? vb.width : svg.clientWidth;
      var h = vb && vb.height ? vb.height : svg.clientHeight;
      var x0 = vb && vb.width ? vb.x : 0;
      var y0 = vb && vb.height ? vb.y : 0;

      var paperNode = rc.rectangle(x0 + 3, y0 + 3, w - 6, h - 6, {
        stroke: ink,
        strokeWidth: fine ? 1 : 1.2,
        roughness: fine ? 1.05 : 1.7,
        bowing: fine ? 1.15 : 1.8,
        fill: paper,
        fillStyle: 'solid',
        seed: 2
      });
      paperNode.setAttribute('aria-hidden', 'true');
      paperNode.setAttribute('class', 'rough-paper');
      svg.insertBefore(paperNode, svg.firstChild);

      var seed = 11;
      Array.prototype.slice.call(svg.querySelectorAll('line')).forEach(function (line) {
        var x1 = parseFloat(line.getAttribute('x1')) || 0;
        var y1 = parseFloat(line.getAttribute('y1')) || 0;
        var x2 = parseFloat(line.getAttribute('x2')) || 0;
        var y2 = parseFloat(line.getAttribute('y2')) || 0;
        var isGrid = !!line.closest('.budget-chart__grid, .testem-chart__grid');
        var node = rc.line(x1, y1, x2, y2, {
          stroke: ink,
          strokeWidth: fine ? (isGrid ? 0.7 : 0.95) : (isGrid ? 0.9 : 1.15),
          roughness: fine ? 0.8 : (isGrid ? 1.4 : 1.8),
          bowing: fine ? 0.85 : (isGrid ? 1.2 : 1.6),
          seed: seed++
        });
        node.setAttribute('opacity', isGrid ? '0.18' : '0.55');
        node.setAttribute('aria-hidden', 'true');
        line.parentNode.insertBefore(node, line);
        line.remove();
      });

      Array.prototype.slice.call(svg.querySelectorAll('rect')).forEach(function (rect) {
        if (rect.closest('defs, clipPath')) return;
        var x = parseFloat(rect.getAttribute('x')) || 0;
        var y = parseFloat(rect.getAttribute('y')) || 0;
        var rw = parseFloat(rect.getAttribute('width')) || 0;
        var rh = parseFloat(rect.getAttribute('height')) || 0;
        if (rw <= 0 || rh <= 0) { rect.remove(); return; }
        var cs = getComputedStyle(rect);
        var fill = cs.fill;
        var op = parseFloat(cs.opacity);
        if (isNaN(op)) op = 1;
        var isSwatch = rw < 14 && rh < 14;

        var base = rc.rectangle(x, y, rw, rh, {
          stroke: fill,
          strokeWidth: fine ? 0.65 : 1,
          fill: fill,
          fillStyle: 'solid',
          roughness: fine ? 0.55 : 1.15,
          bowing: fine ? 0.65 : 1.35,
          seed: seed++
        });
        if (op < 1) base.setAttribute('opacity', op);
        base.setAttribute('aria-hidden', 'true');
        rect.parentNode.insertBefore(base, rect);

        if (!isSwatch) {
          var hatch = rc.rectangle(x, y, rw, rh, {
            stroke: '#FFFFFF',
            strokeWidth: fine ? 0.25 : 0.4,
            fill: '#FFFFFF',
            fillStyle: 'hachure',
            hachureGap: 4,
            fillWeight: fine ? 0.65 : 1.1,
            roughness: fine ? 0.65 : 1.2,
            bowing: fine ? 0.7 : 1.4,
            seed: seed++
          });
          hatch.setAttribute('opacity', ((fine ? 0.20 : 0.26) * op).toFixed(2));
          hatch.setAttribute('aria-hidden', 'true');
          rect.parentNode.insertBefore(hatch, rect);
        }

        var outline = rc.rectangle(x, y, rw, rh, {
          stroke: ink,
          strokeWidth: fine ? 0.85 : 1.25,
          roughness: fine ? 0.65 : 1.25,
          bowing: fine ? 0.75 : 1.45,
          seed: seed++
        });
        if (op < 1) outline.setAttribute('opacity', op);
        outline.setAttribute('aria-hidden', 'true');
        rect.parentNode.insertBefore(outline, rect);
        rect.remove();
      });
    }

    charts.forEach(roughify);
    var timer = null;
    if (window.MutationObserver) {
      new MutationObserver(function () {
        clearTimeout(timer);
        timer = setTimeout(function () { charts.forEach(roughify); }, 80);
      }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    }
  })();

  Array.prototype.slice.call(post.querySelectorAll('.bar[data-v]')).forEach(function (b) {
    var fill = b.querySelector('.bar__fill');
    if (fill) fill.style.setProperty('--v', Math.max(0, Math.min(100, +b.getAttribute('data-v') || 0)));
  });
})();
