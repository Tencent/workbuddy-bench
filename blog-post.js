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

  /* state-pin: four scenes on one pinned canvas, driven by scroll progress */
  Array.prototype.slice.call(post.querySelectorAll('[data-state-pin]')).forEach(function (root) {
    var canvas = root.querySelector('.state-pin__canvas');
    var scenes = Array.prototype.slice.call(root.querySelectorAll('.state-pin__scene'));
    var rail = Array.prototype.slice.call(root.querySelectorAll('.state-pin__rail i'));
    if (!canvas || !scenes.length) return;

    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var mq = window.matchMedia ? window.matchMedia('(min-width: 960px)') : { matches: true };
    var active = false;
    var footer = document.querySelector('.site-footer');

    function topbarH() {
      var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h'));
      return isNaN(v) ? 60 : v;
    }
    function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }

    function reset() {
      scenes.forEach(function (sc) {
        var c = sc.querySelector('.state-pin__copy');
        var m = sc.querySelector('.state-pin__media');
        if (c) {
          c.style.opacity = '';
          c.style.transform = '';
          c.style.pointerEvents = '';
        }
        if (m) m.style.opacity = '';
        sc.style.visibility = '';
      });
      rail.forEach(function (ri) { ri.classList.remove('is-on'); });
      root.classList.add('is-static');
      document.body.classList.remove('state-pin-live');
      active = false;
    }

    function update() {
      if (reduced || !mq.matches) {
        if (active) reset();
        return;
      }
      if (!active) {
        root.classList.remove('is-static');
        active = true;
      }

      var rect = root.getBoundingClientRect();
      var bar = topbarH();
      var canvasH = canvas.offsetHeight;
      var total = root.offsetHeight - canvasH;
      if (total <= 0) return;

      var p = clamp((bar - rect.top) / total, 0, 1);
      var n = scenes.length;

      var vh = window.innerHeight || document.documentElement.clientHeight;
      var cRect = canvas.getBoundingClientRect();
      var footerH = footer ? footer.offsetHeight : 0;
      document.body.classList.toggle('state-pin-live', cRect.top < vh && cRect.bottom > vh - footerH);

      scenes.forEach(function (sc, i) {
        var local = p * n - i;
        var copy = sc.querySelector('.state-pin__copy');
        var media = sc.querySelector('.state-pin__media');

        var enter = i === 0 ? 1 : clamp((local + 0.04) / 0.12, 0, 1);
        var exit = i === n - 1 ? 0 : clamp((local - 0.58) / 0.34, 0, 1);
        var copyOpacity = enter * (1 - exit);
        var copyY = (1 - enter) * 34 - exit * 56;

        if (copy) {
          copy.style.opacity = copyOpacity.toFixed(3);
          copy.style.transform = 'translateY(' + copyY.toFixed(1) + 'px)';
          copy.style.pointerEvents = copyOpacity > 0.5 ? 'auto' : 'none';
        }

        var mediaIn = i === 0 ? 1 : clamp((local + 0.16) / 0.16, 0, 1);
        var mediaOut = i === n - 1 ? 0 : clamp((local - 0.88) / 0.12, 0, 1);
        var mediaOpacity = mediaIn * (1 - mediaOut);
        if (media) media.style.opacity = mediaOpacity.toFixed(3);

        sc.style.visibility = (copyOpacity > 0.005 || mediaOpacity > 0.005) ? 'visible' : 'hidden';
      });

      rail.forEach(function (ri, i) {
        ri.classList.toggle('is-on', p * n >= i);
      });
    }

    var ticking = false;
    function onMove() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        update();
      });
    }

    window.addEventListener('scroll', onMove, { passive: true });
    window.addEventListener('resize', onMove);
    if (mq.addEventListener) mq.addEventListener('change', onMove);
    update();
  });

  /* state-scroll: left prose steps scroll, right stage stays sticky and crossfades */
  var textColumn = post.querySelector(':scope > p');
  Array.prototype.slice.call(post.querySelectorAll('[data-state-scroll]')).forEach(function (root) {
    var steps = Array.prototype.slice.call(root.querySelectorAll('.state-scroll__step'));
    var frames = Array.prototype.slice.call(root.querySelectorAll('.state-scroll__frame'));
    var rail = Array.prototype.slice.call(root.querySelectorAll('.state-scroll__rail i'));
    var stage = root.querySelector('.state-scroll__stage');
    var chartSteps = root.hasAttribute('data-state-scroll-charts');
    var reveal = root.hasAttribute('data-state-scroll-reveal') && stage && textColumn;
    if (!steps.length || !frames.length) return;

    var mq = window.matchMedia ? window.matchMedia('(max-width: 959px)') : { matches: false };
    var active = -1;

    function frameOf(i) {
      var v = steps[i].getAttribute('data-frame');
      return v === null ? i : parseInt(v, 10);
    }

    function set(idx) {
      if (idx === active) return;
      active = idx;
      var f = frameOf(idx);
      steps.forEach(function (s, i) { s.classList.toggle('is-active', i === idx); });
      frames.forEach(function (fr, i) { fr.classList.toggle('is-on', i === f); });
      rail.forEach(function (r, i) { r.classList.toggle('is-on', i <= idx); });
    }

    function vh() {
      return window.innerHeight || document.documentElement.clientHeight;
    }

    function layoutStage() {
      if (!stage) return;
      if (mq.matches) {
        stage.style.removeProperty('--state-stage-top');
        return;
      }
      var bar = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h')) || 60;
      var avail = vh() - bar;
      var stageH = stage.offsetHeight;
      var centered = bar + Math.max(24, (avail - stageH) / 2);
      stage.style.setProperty('--state-stage-top', Math.round(centered) + 'px');
    }

    function layoutReveal() {
      if (!reveal) return;
      var bounds = root.getBoundingClientRect();
      var dx = textColumn.getBoundingClientRect().left - bounds.left;
      var stageDx = Math.min(48, Math.max(0, document.documentElement.clientWidth - bounds.right - 4));
      root.style.setProperty('--state-prose-shift', dx + 'px');
      root.style.setProperty('--state-stage-shift', stageDx + 'px');
      root.classList.toggle('is-reveal-ready', dx > 8);
    }

    function updateReveal() {
      if (!reveal || mq.matches) return;
      var bounds = root.getBoundingClientRect();
      var height = vh();
      var stickyBottom = (parseFloat(getComputedStyle(stage).top) || 0) + stage.offsetHeight;
      root.classList.toggle('is-reveal-engaged', bounds.top < height * 0.7 && bounds.bottom > stickyBottom - height * 0.35);
    }

    /* 桌面：步骤顶边越过视口 45% 线即成为当前步骤。
       窄屏：舞台吸在顶部，当前步骤取舞台下方第一个完整可见的步骤。 */
    function update() {
      updateReveal();
      var idx = 0;
      if (mq.matches && stage) {
        var bottom = stage.getBoundingClientRect().bottom;
        var hidden = -1;
        steps.forEach(function (s, i) {
          if (s.getBoundingClientRect().top <= bottom) hidden = i;
        });
        idx = chartSteps ? Math.max(0, hidden) : Math.min(hidden + 1, steps.length - 1);
      } else {
        var ref = vh() * 0.45;
        steps.forEach(function (s, i) {
          if (s.getBoundingClientRect().top <= ref) idx = i;
        });
      }
      set(idx);
    }

    function jump(i, behavior) {
      var rect = steps[i].getBoundingClientRect();
      var offset;
      if (mq.matches && stage) {
        var bar = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h')) || 60;
        offset = bar + stage.offsetHeight + (chartSteps ? -2 : 8);
      } else {
        offset = vh() * 0.45 - 2;
      }
      var y = rect.top + window.pageYOffset - offset;
      window.scrollTo({ top: Math.max(0, y), behavior: behavior || 'smooth' });
    }

    if (chartSteps) {
      function openFigure() {
        var target = document.getElementById(window.location.hash.slice(1));
        if (!target) return;
        var frame = target.closest('.state-scroll__frame');
        var idx = frames.indexOf(frame);
        if (idx < 0) return;
        var step = steps.findIndex(function (_, i) { return frameOf(i) === idx; });
        if (step < 0) return;
        jump(step, 'instant');
        update();
      }
      window.addEventListener('hashchange', openFigure);
      if (document.readyState === 'complete') openFigure();
      else window.addEventListener('load', openFigure, { once: true });
    }

    steps.forEach(function (s, i) {
      s.addEventListener('click', function () { if (i !== active) jump(i); });
    });
    rail.forEach(function (r, i) {
      r.addEventListener('click', function () { if (i !== active) jump(i); });
    });

    var ticking = false;
    function onMove() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () { ticking = false; update(); });
    }
    window.addEventListener('scroll', onMove, { passive: true });
    window.addEventListener('resize', function () { layoutStage(); layoutReveal(); onMove(); });
    if (stage && window.ResizeObserver) {
      new ResizeObserver(function () { layoutStage(); updateReveal(); }).observe(stage);
    }
    window.addEventListener('load', function () { layoutStage(); onMove(); }, { once: true });
    layoutReveal();
    root.classList.add('is-ready');
    layoutStage();
    update();
  });

  /* rough charts: hand-drawn bars and axes for the data figures */
  (function () {
    if (!window.rough) return;
    var charts = Array.prototype.slice.call(post.querySelectorAll('.cue-chart__svg, .delta-chart__svg, .stack-chart__svg, .budget-chart__svg, .handoff-chart__svg, .testem-chart__svg, .cond-path__svg'));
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
      var isCond = svg.classList.contains('cond-path__svg');
      var vb = svg.viewBox && svg.viewBox.baseVal;
      var w = vb && vb.width ? vb.width : svg.clientWidth;
      var h = vb && vb.height ? vb.height : svg.clientHeight;
      var x0 = vb && vb.width ? vb.x : 0;
      var y0 = vb && vb.height ? vb.y : 0;

      var paperNode = isCond ? null : rc.rectangle(x0 + 3, y0 + 3, w - 6, h - 6, {
        stroke: ink,
        strokeWidth: fine ? 1 : 1.2,
        roughness: fine ? 1.05 : 1.7,
        bowing: fine ? 1.15 : 1.8,
        fill: paper,
        fillStyle: 'solid',
        seed: 2
      });
      if (paperNode) {
        paperNode.setAttribute('aria-hidden', 'true');
        paperNode.setAttribute('class', 'rough-paper');
        svg.insertBefore(paperNode, svg.firstChild);
      }

      var seed = 11;
      Array.prototype.slice.call(svg.querySelectorAll('line')).forEach(function (line) {
        var x1 = parseFloat(line.getAttribute('x1')) || 0;
        var y1 = parseFloat(line.getAttribute('y1')) || 0;
        var x2 = parseFloat(line.getAttribute('x2')) || 0;
        var y2 = parseFloat(line.getAttribute('y2')) || 0;
        var isGrid = !!line.closest('.cue-chart__grid, .budget-chart__grid, .testem-chart__grid');
        var isTick = !!line.closest('.handoff-chart__ticks');
        var node = rc.line(x1, y1, x2, y2, {
          stroke: ink,
          strokeWidth: fine ? (isGrid ? 0.7 : 0.95) : (isGrid ? 0.9 : (isTick ? 1 : 1.15)),
          roughness: fine ? 0.8 : (isGrid ? 1.4 : 1.8),
          bowing: fine ? 0.85 : (isGrid ? 1.2 : 1.6),
          seed: seed++
        });
        node.setAttribute('opacity', isGrid ? '0.18' : (isTick ? '0.42' : '0.55'));
        node.setAttribute('aria-hidden', 'true');
        line.parentNode.insertBefore(node, line);
        line.remove();
      });

      if (isCond) {
        Array.prototype.slice.call(svg.querySelectorAll('circle')).forEach(function (dot) {
          var cx = parseFloat(dot.getAttribute('cx')) || 0;
          var cy = parseFloat(dot.getAttribute('cy')) || 0;
          var r = parseFloat(dot.getAttribute('r')) || 4;
          var cs0 = getComputedStyle(dot);
          var node = rc.circle(cx, cy, r * 2, {
            stroke: cs0.fill,
            strokeWidth: 1,
            fill: cs0.fill,
            fillStyle: 'solid',
            roughness: 1.3,
            bowing: 1.2,
            seed: seed++
          });
          node.setAttribute('aria-hidden', 'true');
          dot.parentNode.insertBefore(node, dot);
          dot.remove();
        });
      }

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
        var isBand = rect.classList.contains('handoff-chart__band') || !!rect.closest('.handoff-chart__band');
        var isChip = rect.classList.contains('delta-chart__chip') ||
                     rect.classList.contains('stack-chart__chip');
        var isSwatch = rw < 14 && rh < 14;
        var isSlot = rect.classList.contains('cond-path__track');
        var isCondBar = rect.classList.contains('cond-path__fill');
        var plain = isChip || isSwatch || isBand || isSlot || isCond;

        var base = rc.rectangle(x, y, rw, rh, {
          stroke: fill,
          strokeWidth: fine ? 0.65 : 1,
          fill: fill,
          fillStyle: 'solid',
          roughness: isCond ? (isSlot ? 0.7 : 1.15) : (fine ? 0.55 : (isBand ? 1.7 : 1.15)),
          bowing: isCond ? (isSlot ? 0.8 : 1.35) : (fine ? 0.65 : (isBand ? 1.8 : 1.35)),
          seed: seed++
        });
        if (op < 1) base.setAttribute('opacity', op);
        base.setAttribute('aria-hidden', 'true');
        rect.parentNode.insertBefore(base, rect);

        if (!plain) {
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
          strokeWidth: isCond ? 0.95 : (fine ? 0.85 : (isBand ? 0.9 : 1.25)),
          roughness: isCond ? 1.25 : (fine ? 0.65 : (isBand ? 1.5 : 1.25)),
          bowing: isCond ? 1.4 : (fine ? 0.75 : (isBand ? 1.7 : 1.45)),
          seed: seed++
        });
        if (isCond) outline.setAttribute('opacity', isSlot ? 0.28 : (isCondBar ? 0.45 : 0.55));
        else if (op < 1) outline.setAttribute('opacity', op);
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
