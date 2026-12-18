/* ============================================================
   pelican-viz.js — Interactive runtime for Pelican Judge-Alignment post
   No dependencies; reads specs from child <script type="application/json">.
   ============================================================ */
(function () {
  'use strict';

  var REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var NS = 'http://www.w3.org/2000/svg';
  var IS_EN = /^en/i.test((document.documentElement && document.documentElement.lang) || (document.body && document.body.getAttribute('data-locale')) || '');
  var I18N = IS_EN ? {
    hidePins: 'Hide annotations',
    showPins: 'Show annotations',
    votesHead: 'Votes',
    voteLeft: 'Left',
    voteTie: 'Tie',
    voteRight: 'Right',
    humanRow: function (n) { return 'Human (' + n + ')'; },
    modelRow: function (n) { return 'Models (' + n + ')'; },
    eloFoot: function (m) {
      return m.name + ': Human ' + m.hElo + ' (#' + m.hRank + ') · Pairwise ' +
        m.pwElo + ' (#' + m.pwRank + ') · Rubric ' + m.rElo + ' (#' + m.rRank + ')';
    },
    tieLegend: ['Tie / equal score', 'Slight win', 'Clear win', 'Rubric win'],
    tieCaseTitle: '"Both rough" pair · Artwork comparison',
    voteChips: { left: 'L', tie: 'T', right: 'R' },
    distortionHeaders: ['Judge strategy', 'Majority hit rate', 'Effect on spread'],
    weightBarTitle: 'Implied 8-dimension weights (normalized)',
    weightHint: 'Click legend or bands to filter',
    weightReset: 'Reset',
    zeroAnim: '0.0% anim',
    caseTitles: ['Polished defect vs clean sketch', 'Rich props vs riding pose', 'Seaside motion vs polished static']
  } : {
    hidePins: '隐藏细节标注',
    showPins: '显示细节标注',
    votesHead: '真实选票',
    voteLeft: '选左图',
    voteTie: '平局',
    voteRight: '选右图',
    humanRow: function (n) { return '人类 (' + n + '票)'; },
    modelRow: function (n) { return '模型 (' + n + '票)'; },
    eloFoot: function (m) {
      return m.name + '：人类盲评 ' + m.hElo + ' 分（第 ' + m.hRank + '） · 两两比较 ' +
        m.pwElo + ' 分（第 ' + m.pwRank + '） · 细则合分 ' + m.rElo + ' 分（第 ' + m.rRank + '）';
    },
    tieLegend: ['平局 / 总分持平', '略胜一筹', '明显胜出', '细则合分胜负'],
    tieCaseTitle: '「都很粗糙」对局 · 原画细节对照',
    voteChips: { left: '左', tie: '平', right: '右' },
    distortionHeaders: ['评委策略', '众数命中率', '对分差的影响'],
    weightBarTitle: '八维隐含权重流向（同尺度归一化）',
    weightHint: '点击下方图例或色带筛选维度',
    weightReset: '恢复全部',
    zeroAnim: '0.0% 动画',
    caseTitles: ['精修硬伤 vs 简笔连贯', '场景丰富 vs 动作到位', '海边动图 vs 精修静图']
  };

  function h(tag, cls, parent, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
  }

  function s(tag, attrs, parent) {
    var el = document.createElementNS(NS, tag);
    if (attrs) {
      for (var k in attrs) {
        if (attrs[k] != null) el.setAttribute(k, attrs[k]);
      }
    }
    if (parent) parent.appendChild(el);
    return el;
  }

  function readSpec(root) {
    var tag = root.querySelector('script[type="application/json"]');
    if (!tag) return null;
    try {
      return JSON.parse(tag.textContent);
    } catch (e) {
      console.error('[pelican-viz] invalid JSON spec', root, e);
      return null;
    }
  }

  function onEnterViewport(el, cb) {
    if (REDUCED || !('IntersectionObserver' in window)) {
      cb();
      return;
    }
    var done = false;
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!done && entry.isIntersecting) {
          done = true;
          io.disconnect();
          cb();
        }
      });
    }, { threshold: 0.2 });
    io.observe(el);
  }

  function animateNumber(el, target, digits, suffix, ms) {
    if (REDUCED) {
      el.textContent = target.toFixed(digits) + suffix;
      return;
    }
    var start = null;
    function step(ts) {
      if (start === null) start = ts;
      var p = Math.min(1, (ts - start) / ms);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = (target * eased).toFixed(digits) + suffix;
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  function relaxPositions(items, minGap, minY, maxY) {
    var sorted = items.slice().sort(function (a, b) { return a.rawY - b.rawY; });
    sorted.forEach(function (it) { it.y = it.rawY; });
    for (var pass = 0; pass < 18; pass++) {
      for (var i = 1; i < sorted.length; i++) {
        var diff = sorted[i].y - sorted[i - 1].y;
        if (diff < minGap) {
          var push = (minGap - diff) / 2;
          sorted[i - 1].y -= push;
          sorted[i].y += push;
        }
      }
      if (sorted.length && sorted[0].y < minY) sorted[0].y = minY;
      for (var j = 1; j < sorted.length; j++) {
        if (sorted[j].y < sorted[j - 1].y + minGap) sorted[j].y = sorted[j - 1].y + minGap;
      }
      if (sorted.length && sorted[sorted.length - 1].y > maxY) sorted[sorted.length - 1].y = maxY;
      for (var k = sorted.length - 2; k >= 0; k--) {
        if (sorted[k].y > sorted[k + 1].y - minGap) sorted[k].y = sorted[k + 1].y - minGap;
      }
    }
    return sorted;
  }

  /* ============================================================
     1A. Consensus Bars (680px text width, zero duplication)
     ============================================================ */
  function initConsensusBars(root, spec) {
    if (spec.kicker) {
      h('div', 'pv-bar-kicker', root, spec.kicker);
    }

    var list = h('div', 'pv-agr-list', root);
    var foot = spec.defaultNote ? h('div', 'pv-footnote pv-footnote--fixed', root, spec.defaultNote) : null;

    var rows = [];
    spec.agreements.forEach(function (item, idx) {
      if (idx === 3) {
        h('div', 'pv-agr-sep', list, spec.dividerLabel);
      }
      var row = h('div', 'pv-agr-row', list);
      row.setAttribute('tabindex', '0');
      var lbl = h('div', 'pv-agr-lbl', row);
      h('strong', null, lbl, item.group);
      h('span', null, lbl, item.label);
      var track = h('div', 'pv-agr-track', row);
      var fill = h('div', 'pv-agr-fill', track);
      fill.setAttribute('data-tone', item.tone);
      fill.style.background = 'var(--viz-tone-' + item.tone + ')';
      var val = h('div', 'pv-agr-val', row, REDUCED ? item.value.toFixed(1) + '%' : '0.0%');

      function focusRow() {
        list.classList.add('has-hover');
        row.classList.add('is-hover');
        if (foot) foot.textContent = item.detail;
      }
      function blurRow() {
        list.classList.remove('has-hover');
        row.classList.remove('is-hover');
        if (foot) foot.textContent = spec.defaultNote;
      }
      row.addEventListener('mouseenter', focusRow);
      row.addEventListener('focus', focusRow);
      row.addEventListener('mouseleave', blurRow);
      row.addEventListener('blur', blurRow);
      rows.push({ fill: fill, val: val, target: item.value, delay: idx * 70 });
    });

    onEnterViewport(root, function () {
      rows.forEach(function (r) {
        setTimeout(function () {
          r.fill.style.width = r.target.toFixed(1) + '%';
          animateNumber(r.val, r.target, 1, '%', 720);
        }, REDUCED ? 0 : r.delay);
      });
    });
  }

  /* ============================================================
     1B. 3-Column Elo Slopegraph (10 models equal, #1/#2 colored)
     ============================================================ */
  function initEloSlopegraph(root, spec) {
    var wrap = h('div', 'pv-sg-wrap', root);
    var W = 640, H = 418;
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, 'class': 'pv-sg-svg', role: 'img', 'aria-label': spec.aria }, wrap);

    var colX = [174, 356, 520];
    var yTop = 58;
    var yBot = 396;
    var minElo = 0;
    var maxElo = 2120;

    function yOf(elo) {
      return yBot - (elo - minElo) / (maxElo - minElo) * (yBot - yTop);
    }

    var gGrid = s('g', null, svg);
    [0, 500, 1000, 1500, 2000].forEach(function (tk) {
      var y = yOf(tk);
      s('line', {
        'class': 'pv-sg-grid' + (tk === 1000 ? ' is-ref' : ''),
        x1: colX[0] - 8,
        y1: y,
        x2: colX[2] + 8,
        y2: y
      }, gGrid);
      s('text', {
        'class': 'pv-sg-tick',
        x: W - 4,
        y: y + 3.5,
        'text-anchor': 'end'
      }, gGrid).textContent = String(tk);
    });

    spec.columns.forEach(function (col, idx) {
      var x = colX[idx];
      s('line', { 'class': 'pv-sg-axis', x1: x, y1: yTop - 6, x2: x, y2: yBot + 6 }, gGrid);
      s('text', { 'class': 'pv-sg-col-title', x: x, y: 21, 'text-anchor': 'middle' }, gGrid).textContent = col.label;
      s('text', { 'class': 'pv-sg-col-sub', x: x, y: 37, 'text-anchor': 'middle' }, gGrid).textContent = col.sub;
    });

    var leftLabelsInput = spec.leaderboard.map(function (m) {
      return { model: m, rawY: yOf(m.hElo) };
    });
    relaxPositions(leftLabelsInput, 18.5, yTop + 4, yBot - 4);
    var leftYMap = {};
    leftLabelsInput.forEach(function (it) { leftYMap[it.model.idx] = it.y; });

    var gLines = s('g', null, svg);
    var gBrackets = s('g', null, svg);
    var gDots = s('g', null, svg);
    var gHoverVals = s('g', { 'class': 'pv-sg-hover-vals' }, svg);
    var foot = spec.defaultNote ? h('div', 'pv-footnote pv-footnote--fixed', root, spec.defaultNote) : null;

    var m1 = spec.leaderboard[0];
    var m2 = spec.leaderboard[1];

    // Col 0 Top-2 gap callout above #1 dot
    var hTopY = Math.min(yOf(m1.hElo), yOf(m2.hElo)) - 22;
    var gapW0 = 76;
    s('line', { 'class': 'pv-sg-gap-line', 'data-tone': 'agent', x1: colX[0], y1: hTopY + 5, x2: colX[0], y2: yOf(m1.hElo) - 6 }, gBrackets);
    s('rect', { 'class': 'pv-sg-gap-pill', 'data-tone': 'agent', x: colX[0] - gapW0 / 2, y: hTopY - 12, width: gapW0, height: 17, rx: 3 }, gBrackets);
    s('text', { 'class': 'pv-sg-gap-txt', 'data-tone': 'agent', x: colX[0], y: yOf(m1.hElo) - 21.5, 'text-anchor': 'middle' }, gBrackets).textContent = spec.columns[0].top2Gap;

    // Col 1 Top-2 gap bracket
    var pwY1 = yOf(m2.pwElo), pwY2 = yOf(m1.pwElo);
    var pwBx = colX[1] + 9;
    var gapW1 = 80;
    s('path', {
      'class': 'pv-sg-bracket',
      d: 'M' + (pwBx - 3) + ' ' + pwY1 + ' H' + pwBx + ' V' + pwY2 + ' H' + (pwBx - 3)
    }, gBrackets);
    s('rect', { 'class': 'pv-sg-gap-pill', 'data-tone': 'leak', x: pwBx + 5, y: (pwY1 + pwY2) / 2 - 8.5, width: gapW1, height: 17, rx: 3 }, gBrackets);
    s('text', { 'class': 'pv-sg-gap-txt', 'data-tone': 'leak', x: pwBx + 5 + gapW1 / 2, y: (pwY1 + pwY2) / 2 + 3.5, 'text-anchor': 'middle' }, gBrackets).textContent = spec.columns[1].top2Gap;

    // Col 2 Top-2 gap bracket
    var rY1 = yOf(m2.rElo), rY2 = yOf(m1.rElo);
    var rBx = colX[2] + 9;
    var gapW2 = 80;
    s('path', {
      'class': 'pv-sg-bracket',
      d: 'M' + (rBx - 3) + ' ' + rY1 + ' H' + rBx + ' V' + rY2 + ' H' + (rBx - 3)
    }, gBrackets);
    s('rect', { 'class': 'pv-sg-gap-pill', 'data-tone': 'leak', x: rBx + 5, y: (rY1 + rY2) / 2 - 8.5, width: gapW2, height: 17, rx: 3 }, gBrackets);
    s('text', { 'class': 'pv-sg-gap-txt', 'data-tone': 'leak', x: rBx + 5 + gapW2 / 2, y: (rY1 + rY2) / 2 + 3.5, 'text-anchor': 'middle' }, gBrackets).textContent = spec.columns[2].top2Gap;

    // Draw muted lines first, then #1 & #2 on top
    var drawOrder = spec.leaderboard.slice(2).concat([m1, m2]);

    function showHoverPills(m) {
      gHoverVals.innerHTML = '';
      [
        { x: colX[0], y: yOf(m.hElo), txt: '#' + m.hRank + ' · ' + m.hElo },
        { x: colX[1], y: yOf(m.pwElo), txt: '#' + m.pwRank + ' · ' + m.pwElo },
        { x: colX[2], y: yOf(m.rElo), txt: '#' + m.rRank + ' · ' + m.rElo }
      ].forEach(function (pt, pIdx) {
        var w = pt.txt.length * 6.5 + 10;
        var rawCx = pIdx === 0 ? Math.max(pt.x, colX[0] - 8 + w / 2) : pt.x;
        var cx = Math.min(W - w / 2 - 4, Math.max(w / 2 + 4, rawCx));
        var ry = Math.max(4, pt.y - 24);
        s('rect', { 'class': 'pv-sg-valpill', x: cx - w / 2, y: ry, width: w, height: 16.5, rx: 3 }, gHoverVals);
        s('text', {
          'class': 'pv-sg-valtxt',
          x: cx,
          y: ry + 11.5,
          'text-anchor': 'middle'
        }, gHoverVals).textContent = pt.txt;
      });
    }

    function clearHoverPills() {
      gHoverVals.innerHTML = '';
    }

    drawOrder.forEach(function (m) {
      var role = m.idx === 1 ? 'top1' : (m.idx === 2 ? 'top2' : 'other');
      var yH = yOf(m.hElo);
      var yPW = yOf(m.pwElo);
      var yR = yOf(m.rElo);
      var pts = colX[0] + ',' + yH.toFixed(1) + ' ' + colX[1] + ',' + yPW.toFixed(1) + ' ' + colX[2] + ',' + yR.toFixed(1);

      var grpLine = s('g', { 'class': 'pv-sg-series', 'data-role': role, 'data-idx': String(m.idx), tabindex: '0' }, gLines);
      s('polyline', { 'class': 'pv-sg-line', points: pts }, grpLine);
      s('polyline', { 'class': 'pv-sg-hit', points: pts }, grpLine);

      var ly = leftYMap[m.idx];
      if (Math.abs(ly - yH) > 2.2) {
        s('line', { 'class': 'pv-sg-leader', x1: colX[0] - 5, y1: yH, x2: colX[0] - 13, y2: ly }, grpLine);
      }
      s('text', {
        'class': 'pv-sg-lbl-l',
        x: colX[0] - 16,
        y: ly + 3.5,
        'text-anchor': 'end'
      }, grpLine).textContent = '#' + m.hRank + ' ' + m.short;

      var grpDot = s('g', { 'class': 'pv-sg-dots', 'data-role': role, 'data-idx': String(m.idx) }, gDots);
      [[colX[0], yH], [colX[1], yPW], [colX[2], yR]].forEach(function (pt) {
        s('circle', { 'class': 'pv-sg-dot', cx: pt[0], cy: pt[1], r: (m.idx <= 2 ? 4.3 : 3.1) }, grpDot);
      });

      if (m.idx === 1 || m.idx === 2) {
        var rLbl = m.idx === 2 ? '#1 · ' + m.rElo : '#2 · ' + m.rElo;
        s('text', {
          'class': 'pv-sg-lbl-r',
          x: colX[2] + 14,
          y: yR + 3.5,
          'text-anchor': 'start'
        }, grpLine).textContent = rLbl;
      }

      function focusModel() {
        svg.classList.add('has-hover');
        svg.querySelectorAll('[data-idx="' + m.idx + '"]').forEach(function (el) { el.classList.add('is-hover'); });
        showHoverPills(m);
        if (foot) {
          foot.textContent = I18N.eloFoot(m);
        }
      }
      function blurModel() {
        svg.classList.remove('has-hover');
        svg.querySelectorAll('.is-hover').forEach(function (el) { el.classList.remove('is-hover'); });
        clearHoverPills();
        if (foot) foot.textContent = spec.defaultNote;
      }

      grpLine.addEventListener('mouseenter', focusModel);
      grpLine.addEventListener('focus', focusModel);
      grpLine.addEventListener('mouseleave', blurModel);
      grpLine.addEventListener('blur', blurModel);
      grpDot.addEventListener('mouseenter', focusModel);
      grpDot.addEventListener('mouseleave', blurModel);
    });
  }

  /* ============================================================
     Shared Scrollytelling Driver & Artwork / Vote Board Helpers
     ============================================================ */
  function topbarH() {
    var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h'));
    return isNaN(v) ? 56 : v;
  }

  function attachScrollyDriver(scrollyEl, root, panes, stepsSpec, onShowStep) {
    var stepEls = Array.prototype.slice.call(scrollyEl.querySelectorAll('.scrolly__step'));
    var prose = scrollyEl.querySelector('.pv-scrolly__prose');
    var media = scrollyEl.querySelector('.pv-scrolly__media');

    var bar = h('div', 'wb-viz__bar', root);
    var stepsBar = h('div', 'wb-viz__steps', bar);
    stepsBar.setAttribute('role', 'tablist');

    var tabs = stepsSpec.map(function (st, idx) {
      var b = h('button', 'wb-viz__step', stepsBar);
      b.type = 'button';
      b.setAttribute('role', 'tab');
      h('i', null, b, String(idx + 1).padStart(2, '0'));
      b.appendChild(document.createTextNode(st.label));
      b.addEventListener('click', function () { selectStep(idx, true); });
      return b;
    });

    var noteBar = h('div', 'wb-viz__note', root);
    var currentIdx = -1;
    var lockUntil = 0;

    function setNoteText(stepIdx, text) {
      noteBar.innerHTML = '';
      h('b', null, noteBar, 'STEP ' + String(stepIdx + 1).padStart(2, '0'));
      noteBar.appendChild(document.createTextNode(text));
    }

    function showPane(idx) {
      idx = Math.max(0, Math.min(panes.length - 1, idx));
      if (idx === currentIdx) return;
      currentIdx = idx;
      panes.forEach(function (pn, k) { pn.classList.toggle('is-active', k === idx); });
      tabs.forEach(function (tb, k) {
        tb.classList.toggle('is-current', k === idx);
        tb.classList.toggle('is-done', k < idx);
        tb.setAttribute('aria-selected', k === idx ? 'true' : 'false');
      });
      stepEls.forEach(function (el, k) { el.classList.toggle('is-active', k === idx); });
      setNoteText(idx, stepsSpec[idx].note);
      if (onShowStep) onShowStep(idx);
    }

    function padLayout() {
      var desktop = !!(window.matchMedia && window.matchMedia('(min-width: 960px)').matches);
      if (!prose || !media) return;
      if (!desktop) {
        prose.style.paddingBottom = '';
        media.style.top = '';
        scrollyEl.classList.remove('is-slide', 'is-engaged');
        return;
      }
      var vh = window.innerHeight || document.documentElement.clientHeight;
      var barH = topbarH();
      var stickyTop = Math.max(barH + 16, Math.round(barH + (vh - barH - media.offsetHeight) / 2));
      media.style.top = stickyTop + 'px';
      var ref = scrollyEl.parentElement && scrollyEl.parentElement.querySelector(':scope > p');
      var dx = ref && ref.offsetParent === prose.offsetParent ? ref.offsetLeft - prose.offsetLeft : 0;
      scrollyEl.style.setProperty('--slide-dx', dx + 'px');
      scrollyEl.classList.toggle('is-slide', dx > 8 && !REDUCED);

      var line = vh * 0.44;
      var anchorTop = Math.min(line - 36, Math.max(barH + 40, stickyTop + 16));
      var last = stepEls[stepEls.length - 1];
      if (last) {
        var needPad = Math.max(120, Math.ceil((stickyTop + media.offsetHeight) - anchorTop - last.offsetHeight + 24));
        prose.style.paddingBottom = needPad + 'px';
      }
    }

    function selectStep(idx, scrollToProse) {
      showPane(idx);
      if (scrollToProse && window.matchMedia && window.matchMedia('(min-width: 960px)').matches) {
        var el = stepEls[idx];
        if (el) {
          lockUntil = Date.now() + 800;
          var vh = window.innerHeight || document.documentElement.clientHeight;
          var barH = topbarH();
          var stickyTop = media ? Math.max(barH + 16, Math.round(barH + (vh - barH - media.offsetHeight) / 2)) : barH + 40;
          var anchorTop = Math.min(vh * 0.44 - 36, Math.max(barH + 40, stickyTop + 16));
          var top = window.scrollY + el.getBoundingClientRect().top - anchorTop;
          window.scrollTo({ top: Math.max(0, top), behavior: REDUCED ? 'auto' : 'smooth' });
        }
      }
    }

    stepEls.forEach(function (el, idx) {
      el.addEventListener('click', function (ev) {
        if (ev.target && ev.target.closest && ev.target.closest('a, button, .wb-replay')) return;
        showPane(idx);
      });
    });

    function spy() {
      var desktop = !!(window.matchMedia && window.matchMedia('(min-width: 960px)').matches);
      if (!desktop || !prose || !media) return;
      var vh = window.innerHeight || document.documentElement.clientHeight;
      var rect = scrollyEl.getBoundingClientRect();
      var engaged = rect.top < vh * 0.72 && rect.bottom > 180;
      scrollyEl.classList.toggle('is-engaged', engaged);
      if (Date.now() < lockUntil) return;
      var line = vh * 0.44;
      var next = 0;
      for (var i = 0; i < stepEls.length; i++) {
        if (stepEls[i].getBoundingClientRect().top <= line) next = i;
        else break;
      }
      showPane(next);
    }

    showPane(0);
    padLayout();
    spy();
    var ticking = false;
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(function () {
        spy();
        ticking = false;
      });
    }, { passive: true });
    window.addEventListener('resize', function () {
      padLayout();
      spy();
    }, { passive: true });
    window.addEventListener('load', padLayout);

    return {
      showPane: showPane,
      setStepNote: function (stepIdx, txt) {
        if (currentIdx === stepIdx) setNoteText(stepIdx, txt);
      }
    };
  }

  function renderArtworkPair(container, cards) {
    return cards.map(function (c) {
      var card = h('div', 'pv-art-card', container);
      var head = h('div', 'pv-art-card__head', card);
      h('span', null, head, c.side);

      var mat = h('div', 'pv-art-mat', card);
      mat.style.aspectRatio = c.aspect || '800 / 600';
      var img = h('img', null, mat);
      img.src = c.src;
      img.alt = c.alt;

      var pins = c.pins || [];
      if (pins.length) {
        var pinSvg = s('svg', {
          'class': 'pv-pin-svg',
          viewBox: '0 0 100 75',
          preserveAspectRatio: 'none',
          'aria-hidden': 'true'
        }, mat);

        pins.forEach(function (pin) {
          var tone = pin.tone || 'leak';
          if (pin.lx != null && pin.ly != null) {
            var y1 = pin.y * 0.75;
            var y2 = pin.ly * 0.75;
            s('line', {
              'class': 'pv-pin__halo',
              x1: pin.x,
              y1: y1,
              x2: pin.lx,
              y2: y2
            }, pinSvg);
            s('line', {
              'class': 'pv-pin__stem',
              'data-tone': tone,
              x1: pin.x,
              y1: y1,
              x2: pin.lx,
              y2: y2
            }, pinSvg);
            s('circle', {
              'class': 'pv-pin__dot',
              'data-tone': tone,
              cx: pin.x,
              cy: y1,
              r: '1.15'
            }, pinSvg);

            var lbl = h('span', 'pv-pin-lbl', mat, pin.label);
            lbl.style.left = pin.lx + '%';
            lbl.style.top = pin.ly + '%';
            lbl.setAttribute('data-tone', tone);
            lbl.setAttribute('data-anchor', pin.anchor || 'bottom');
          } else {
            var pn = h('div', 'pv-pin', mat);
            pn.style.left = pin.x + '%';
            pn.style.top = pin.y + '%';
            pn.setAttribute('data-tone', tone);
            if (pin.align) pn.setAttribute('data-align', pin.align);
            if (pin.pos) pn.setAttribute('data-pos', pin.pos);
            h('span', 'pv-pin__ring', pn);
            h('span', 'pv-pin__stem', pn);
            h('span', 'pv-pin__lbl', pn, pin.label);
          }
        });
      }

      return { head: head, img: img, mat: mat };
    });
  }

  function makePinToggleBtn(bar, pairEl) {
    var btn = h('button', 'pv-chip-btn', bar, I18N.hidePins);
    btn.type = 'button';
    btn.setAttribute('aria-pressed', 'true');
    btn.addEventListener('click', function () {
      var on = btn.getAttribute('aria-pressed') === 'true';
      btn.setAttribute('aria-pressed', on ? 'false' : 'true');
      btn.textContent = on ? I18N.showPins : I18N.hidePins;
      pairEl.classList.toggle('is-annotated', !on);
    });
    return btn;
  }

  function renderVoteBoard(parent, votes) {
    var board = h('div', 'pv-vote-board', parent);
    var head = h('div', 'pv-vb-head', board);
    h('span', 'pv-vb-who', head, I18N.votesHead);
    h('span', 'pv-vb-col', head, I18N.voteLeft);
    h('span', 'pv-vb-col', head, I18N.voteTie);
    h('span', 'pv-vb-col', head, I18N.voteRight);

    [
      { label: I18N.humanRow(votes.humanTotal), counts: votes.human, cls: 'human' },
      { label: I18N.modelRow(votes.modelTotal), counts: votes.model, cls: 'model' }
    ].forEach(function (rowSpec) {
      var row = h('div', 'pv-vb-row pv-vb-row--' + rowSpec.cls, board);
      h('span', 'pv-vb-who', row, rowSpec.label);
      ['left', 'tie', 'right'].forEach(function (slot, cIdx) {
        var n = rowSpec.counts[cIdx] || 0;
        var cell = h('div', 'pv-vb-cell' + (n === 0 ? ' is-zero' : ''), row);
        var dots = h('span', 'pv-vb-dots', cell);
        for (var k = 0; k < n; k++) {
          h('i', 'pv-vb-dot pv-vb-dot--' + (rowSpec.cls === 'human' ? (slot === 'tie' ? 'tie' : 'human') : 'model'), dots);
        }
        h('b', 'pv-vb-num', cell, String(n));
      });
    });
    return board;
  }

  /* ============================================================
     2. Chapter 2 Scrollytelling: Missing Tie Band
     ============================================================ */
  function initTieScrolly(scrollyEl) {
    var root = scrollyEl.querySelector('[data-pv="tie-scrolly"]');
    if (!root) return;
    var spec = readSpec(root);
    if (!spec) return;

    var stageBody = h('div', 'pv-stage-body', root);
    var panes = [];

    // Pane 0: Tie rate comparison (clean, no duplicated callout)
    var p0 = h('div', 'pv-stage-pane', stageBody);
    var leg0 = h('div', 'pv-tie-legend', p0);
    [
      ['var(--viz-paper-2);border:1px solid var(--viz-line-strong)', I18N.tieLegend[0]],
      ['color-mix(in srgb, var(--viz-tone-agent) 62%, var(--viz-paper))', I18N.tieLegend[1]],
      ['var(--viz-tone-agent)', I18N.tieLegend[2]],
      ['var(--viz-tone-leak)', I18N.tieLegend[3]]
    ].forEach(function (lg) {
      var sp = h('span', null, leg0);
      var ic = h('i', null, sp);
      ic.style.cssText = 'background:' + lg[0];
      sp.appendChild(document.createTextNode(lg[1]));
    });
    var p0Bars = [];
    spec.distributions.forEach(function (row) {
      var wrap = h('div', 'pv-tie-row', p0);
      var hd = h('div', 'pv-tie-head', wrap);
      h('strong', null, hd, row.name);
      h('span', null, hd, row.sub);
      var bar = h('div', 'pv-tie-bar', wrap);
      row.segments.forEach(function (sg) {
        var segEl = h('div', 'pv-tie-seg pv-tie-seg--' + sg.cls, bar);
        segEl.style.width = REDUCED ? sg.pct + '%' : '0%';
        segEl.textContent = sg.pct >= 8 ? sg.label : '';
        segEl.title = sg.label;
        p0Bars.push({ el: segEl, pct: sg.pct });
      });
    });
    panes.push(p0);

    // Pane 1: Rough Tie Pair + translucent pins + unified vote board
    var p1 = h('div', 'pv-stage-pane', stageBody);
    var p1Bar = h('div', 'pv-case-bar', p1);
    h('div', 'pv-case-tally', p1Bar, spec.tieCase.title || I18N.tieCaseTitle);
    var p1Pair = h('div', 'pv-art-pair is-annotated', p1);
    makePinToggleBtn(p1Bar, p1Pair);
    renderArtworkPair(p1Pair, spec.tieCase.cards);
    renderVoteBoard(p1, spec.tieCase.votes);
    panes.push(p1);

    // Pane 2: Prompt test bars (high-tie sample + clear-winner control)
    var p2 = h('div', 'pv-stage-pane', stageBody);
    h('div', 'pv-case-tally pv-case-tally--mb', p2, spec.promptTest.subtitle);
    var p2Cards = h('div', 'pv-prompt-cards', p2);
    var p2Bars = [];
    function appendPromptRow(container, r) {
      var card = h('div', 'pv-prompt-row', container);
      var top = h('div', 'pv-prompt-row__top', card);
      h('strong', null, top, r.label);
      var valTxt = r.detail ? (r.detail + ' · ' + r.value.toFixed(1) + '%') : (r.value.toFixed(1) + '%');
      var sp = h('span', null, top, valTxt);
      sp.style.color = 'var(--viz-tone-' + r.tone + ')';
      var tr = h('div', 'pv-prompt-track', card);
      var fl = h('div', 'pv-prompt-fill', tr);
      fl.style.background = 'var(--viz-tone-' + r.tone + ')';
      fl.style.width = REDUCED ? r.value + '%' : '0%';
      p2Bars.push({ el: fl, val: r.value });
    }
    spec.promptTest.rows.forEach(function (r) { appendPromptRow(p2Cards, r); });
    if (spec.promptTest.control) {
      var ctrlWrap = h('div', 'pv-prompt-ctrl', p2);
      h('div', 'pv-case-tally pv-case-tally--mb', ctrlWrap, spec.promptTest.control.subtitle);
      var ctrlCards = h('div', 'pv-prompt-cards pv-prompt-cards--compact', ctrlWrap);
      spec.promptTest.control.rows.forEach(function (r) { appendPromptRow(ctrlCards, r); });
    }
    var p2Note = h('div', 'pv-callout-strip', p2, spec.promptTest.note);
    p2Note.setAttribute('data-tone', 'guard');
    panes.push(p2);

    // Pane 3: Two-Sided Consequences (3-Track Full-Board Elo Span + Dual-Regime Majority Scoring)
    var p3 = h('div', 'pv-stage-pane', stageBody);
    var dSpec = spec.distortion;
    var stack = h('div', 'pv-d4-stack', p3);

    // Panel A: 3-Track Full-Board Elo Span (Human 872 vs Rubric 1445 +66% vs Pairwise 2014 +131%)
    var cardA = h('div', 'pv-d4-card', stack);
    var headA = h('div', 'pv-d4-head', cardA);
    h('strong', null, headA, dSpec.eloTitle);
    h('span', null, headA, dSpec.eloSub);

    var svgW = 510, svgH = 122;
    var svgA = s('svg', { viewBox: '0 0 ' + svgW + ' ' + svgH, 'class': 'pv-d4-svg', role: 'img', 'aria-label': dSpec.eloTitle }, cardA);
    var x0 = 132, x1 = 398;
    function xElo(v) { return x0 + (v / 2100) * (x1 - x0); }

    [0, 500, 1000, 1500, 2000].forEach(function (tk) {
      var tx = xElo(tk);
      s('line', { 'class': 'pv-d4-grid', x1: tx, y1: 17, x2: tx, y2: 116 }, svgA);
      s('text', { 'class': 'pv-d4-tick', x: tx, y: 11, 'text-anchor': tk === 0 ? 'start' : 'middle' }, svgA).textContent = String(tk);
    });

    dSpec.tracks.forEach(function (tr, idx) {
      var cy = 34 + idx * 34;
      s('text', { 'class': 'pv-d4-rlbl', x: x0 - 10, y: cy + 3.5, 'text-anchor': 'end' }, svgA).textContent = tr.label;
      var xmin = xElo(tr.min), xmax = xElo(tr.max);
      s('line', { 'class': 'pv-d4-base', x1: xElo(0), y1: cy, x2: xElo(2100), y2: cy }, svgA);
      s('line', { 'class': 'pv-d4-top2', 'data-tone': tr.tone, x1: xmin, y1: cy, x2: xmax, y2: cy }, svgA);
      s('circle', { 'class': 'pv-d4-dot', 'data-tone': tr.tone, cx: xmin, cy: cy, r: 4 }, svgA);
      s('circle', { 'class': 'pv-d4-dot', 'data-tone': tr.tone, cx: xmax, cy: cy, r: 4 }, svgA);
      s('text', { 'class': 'pv-d4-span', x: xmin, y: cy - 8, 'text-anchor': 'start' }, svgA).textContent = String(tr.min);
      s('text', { 'class': 'pv-d4-span', x: xmax, y: cy - 8, 'text-anchor': 'end' }, svgA).textContent = String(tr.max);

      var pillX = 406, pillW = 100;
      s('rect', { 'class': 'pv-d4-pill', 'data-tone': tr.tone, x: pillX, y: cy - 9.5, width: pillW, height: 19, rx: 3 }, svgA);
      var pillText = IS_EN ? (tr.span + ' · ' + tr.delta) : (tr.span.replace(' ', '') + ' · ' + tr.delta);
      s('text', { 'class': 'pv-d4-ptxt', 'data-tone': tr.tone, x: pillX + pillW / 2, y: cy + 3.5, 'text-anchor': 'middle' }, svgA).textContent = pillText;
    });

    // Panel B: Dual-Regime Majority Scoring Contrast
    var cardB = h('div', 'pv-d4-card', stack);
    var headB = h('div', 'pv-d4-head', cardB);
    h('strong', null, headB, dSpec.majTitle);
    h('span', null, headB, dSpec.majSub);

    var flow = h('div', 'pv-d4-flow', cardB);
    var chipsWrap = h('div', 'pv-d4-chips', flow);
    dSpec.humanVotes.forEach(function (v) {
      var cls = v === 'left' ? 'pv-d4-chip--left' : (v === 'tie' ? 'pv-d4-chip--tie-kept' : 'pv-d4-chip--right');
      var txt = I18N.voteChips[v] || v;
      h('span', 'pv-d4-chip ' + cls, chipsWrap, txt);
    });
    h('span', 'pv-d4-rule', flow, dSpec.votesNote || '');

    var tbl = h('div', 'pv-d4-table', cardB);
    var tblHead = h('div', 'pv-d4-trow pv-d4-trow--head', tbl);
    var headers = dSpec.headers || I18N.distortionHeaders;
    headers.forEach(function (hdTxt) { h('span', null, tblHead, hdTxt); });
    dSpec.regimes.forEach(function (rg) {
      var row = h('div', 'pv-d4-trow' + (rg.highlight ? ' is-highlight' : ''), tbl);
      h('span', 'pv-d4-trule', row, rg.rule);
      var c2 = h('span', 'pv-d4-tval', row, rg.col2 || rg.tieJudge);
      c2.setAttribute('data-tone', rg.col2Tone || rg.tieJudgeTone);
      var c3 = h('span', 'pv-d4-tval', row, rg.col3 || rg.noTieModel);
      c3.setAttribute('data-tone', rg.col3Tone || rg.noTieModelTone);
    });
    panes.push(p3);

    attachScrollyDriver(scrollyEl, root, panes, spec.steps, function (idx) {
      if (idx === 0) {
        requestAnimationFrame(function () {
          p0Bars.forEach(function (b) { b.el.style.width = b.pct + '%'; });
        });
      } else if (idx === 2) {
        requestAnimationFrame(function () {
          p2Bars.forEach(function (b) { b.el.style.width = b.val + '%'; });
        });
      }
    });
  }

  /* ============================================================
     3. Chapter 3 Scrollytelling: Weights + 3 Real Case Divergences
     ============================================================ */
  function initWeightScrolly(scrollyEl) {
    var root = scrollyEl.querySelector('[data-pv="weight-scrolly"]');
    if (!root) return;
    var spec = readSpec(root);
    if (!spec) return;

    var stageBody = h('div', 'pv-stage-body', root);
    var panes = [];
    var driver = null;

    // Pane 0: Compact 8-dim weight ribbon chart (clean, zero duplicate cards)
    var p0 = h('div', 'pv-stage-pane', stageBody);
    var wBar = h('div', 'pv-case-bar', p0);
    h('div', 'pv-case-tally', wBar, I18N.weightBarTitle);
    var wActions = h('div', 'pv-wt-actions', wBar);
    var wHint = h('span', 'pv-wt-hint', wActions, I18N.weightHint);
    var wReset = h('button', 'pv-wt-reset', wActions, I18N.weightReset);
    wReset.type = 'button';
    wReset.hidden = true;

    var wSpec = spec.weights;
    var W = 526, H = 226;
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, 'class': 'pv-wt-svg', role: 'img', 'aria-label': wSpec.aria }, p0);
    var gRibbons = s('g', null, svg);
    var gCols = s('g', null, svg);

    var colX = [26, 209, 392];
    var colW = 90;
    var topY = 38;
    var colH = 160;

    var rectsByCol = wSpec.columns.map(function (col, cIdx) {
      var x = colX[cIdx];
      s('text', { 'class': 'pv-wt-col-lbl', x: x + colW / 2, y: 15, 'text-anchor': 'middle' }, gCols).textContent = col.title;
      s('text', { 'class': 'pv-wt-col-sub', x: x + colW / 2, y: 29, 'text-anchor': 'middle' }, gCols).textContent = col.sub;

      var curY = topY;
      var out = {};
      col.slices.forEach(function (sl) {
        var hPx = Math.max(0, sl.pct / 100 * colH);
        var y0 = curY;
        var y1 = curY + hPx;
        curY = y1;
        out[sl.dim] = { x: x, y0: y0, y1: y1, pct: sl.pct };
        if (hPx >= 2) {
          s('rect', {
            'class': 'pv-wt-band',
            'data-dim': sl.dim,
            x: x,
            y: y0,
            width: colW,
            height: hPx,
            rx: 2
          }, gCols);
        }
        if (hPx >= 17) {
          s('text', {
            'class': 'pv-wt-val',
            x: x + colW / 2,
            y: y0 + hPx / 2 + 4,
            'text-anchor': 'middle'
          }, gCols).textContent = sl.pct.toFixed(1) + '%';
        } else if (sl.pct === 0) {
          s('text', {
            'class': 'pv-wt-val pv-wt-val--zero',
            x: x + colW / 2,
            y: topY + colH + 16,
            'text-anchor': 'middle'
          }, gCols).textContent = I18N.zeroAnim;
        } else {
          s('text', {
            'class': 'pv-wt-val pv-wt-val--dark',
            x: x + colW + 6,
            y: y0 + hPx / 2 + 4,
            'text-anchor': 'start'
          }, gCols).textContent = sl.pct.toFixed(1) + '%';
        }
      });
      return out;
    });

    ['struct', 'polish', 'anim'].forEach(function (dim) {
      for (var c = 0; c < 2; c++) {
        var a = rectsByCol[c][dim];
        var b = rectsByCol[c + 1][dim];
        var x1 = a.x + colW;
        var x2 = b.x;
        var mx = (x1 + x2) / 2;
        var d = [
          'M', x1, a.y0,
          'C', mx, a.y0, ',', mx, b.y0, ',', x2, b.y0,
          'L', x2, b.y1,
          'C', mx, b.y1, ',', mx, a.y1, ',', x1, a.y1, 'Z'
        ].join(' ');
        s('path', { 'class': 'pv-wt-ribbon', 'data-dim': dim, d: d }, gRibbons);
      }
    });

    var legRow = h('div', 'pv-wt-inline-leg', p0);
    var legBtns = {};
    wSpec.legend.forEach(function (lg) {
      var item = h('button', 'pv-wt-leg-pill', legRow);
      item.type = 'button';
      item.setAttribute('data-dim', lg.dim);
      var sw = h('i', 'pv-wt-leg-sw', item);
      sw.setAttribute('data-dim', lg.dim);
      var tx = h('div', 'pv-wt-leg-tx', item);
      h('strong', null, tx, lg.title);
      h('span', null, tx, lg.items);
      item.addEventListener('click', function () {
        setFocus(activeDim === lg.dim ? 'all' : lg.dim);
      });
      legBtns[lg.dim] = item;
    });

    var activeDim = 'all';
    function setFocus(dim) {
      activeDim = dim;
      if (dim === 'all') svg.removeAttribute('data-focus');
      else svg.setAttribute('data-focus', dim);
      svg.querySelectorAll('[data-dim]').forEach(function (el) {
        el.classList.toggle('is-focus', el.getAttribute('data-dim') === dim);
      });
      wHint.hidden = (dim !== 'all');
      wReset.hidden = (dim === 'all');
      Object.keys(legBtns).forEach(function (k) {
        legBtns[k].classList.toggle('is-focus', k === dim);
        legBtns[k].classList.toggle('is-dimmed', dim !== 'all' && k !== dim);
      });
      if (driver) driver.setStepNote(0, wSpec.notes[dim]);
    }

    wReset.addEventListener('click', function () { setFocus('all'); });

    svg.querySelectorAll('[data-dim]').forEach(function (el) {
      el.addEventListener('click', function () {
        var d = el.getAttribute('data-dim');
        setFocus(activeDim === d ? 'all' : d);
      });
    });

    setFocus('all');
    panes.push(p0);

    // Panes 1..3: Real Cases 1, 2, 3 (no surgery slider, unified pins & vote board)
    spec.cases.forEach(function (cs, idx) {
      var pane = h('div', 'pv-stage-pane', stageBody);
      var bar = h('div', 'pv-case-bar', pane);
      var titleTxt = cs.title || (cs.kind === 'animation' ? I18N.caseTitles[2] : (idx === 0 ? I18N.caseTitles[0] : I18N.caseTitles[1]));
      h('div', 'pv-case-tally', bar, titleTxt);

      if (cs.kind === 'annotated') {
        var pair = h('div', 'pv-art-pair is-annotated', pane);
        makePinToggleBtn(bar, pair);
        renderArtworkPair(pair, cs.cards);
        renderVoteBoard(pane, cs.votes);
      } else if (cs.kind === 'animation') {
        var pair3 = h('div', 'pv-art-pair', pane);
        var refs = renderArtworkPair(pair3, cs.cards);
        renderVoteBoard(pane, cs.votes);
        if (REDUCED && cs.staticFallbackSrc && refs[0]) {
          refs[0].img.src = cs.staticFallbackSrc;
        }
      }

      panes.push(pane);
    });

    driver = attachScrollyDriver(scrollyEl, root, panes, spec.steps, function (idx) {
      if (idx === 0) setFocus(activeDim);
      else if (idx === 3 && REDUCED && spec.cases[2] && spec.cases[2].reducedNote) {
        driver.setStepNote(3, spec.cases[2].reducedNote);
      }
    });
  }

  /* ---------- boot ---------- */
  function boot() {
    document.querySelectorAll('[data-pv="consensus-bars"]').forEach(function (el) {
      var sp = readSpec(el);
      if (sp) initConsensusBars(el, sp);
    });
    document.querySelectorAll('[data-pv="elo-slopegraph"]').forEach(function (el) {
      var sp = readSpec(el);
      if (sp) initEloSlopegraph(el, sp);
    });
    document.querySelectorAll('.pv-scrolly').forEach(function (sc) {
      if (sc.querySelector('[data-pv="tie-scrolly"]')) initTieScrolly(sc);
      else if (sc.querySelector('[data-pv="weight-scrolly"]')) initWeightScrolly(sc);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
