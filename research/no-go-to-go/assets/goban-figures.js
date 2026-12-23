/* ============================================================
   goban-figures.js — standalone interactive figures for No-Go to Go
   Hydrates <div class="goban-fig"><script type="application/json">...</script></div>
   ============================================================ */
(function () {
  'use strict';

  // Inject sibling stylesheet once
  var curScript = document.currentScript;
  var scriptSrc = curScript ? curScript.src : '';
  var base = scriptSrc ? scriptSrc.replace(/[^/]+(\?.*)?$/, '') : './assets/';
  var verMatch = scriptSrc.match(/(\?.*)$/);
  var ver = verMatch ? verMatch[1] : '';
  if (!document.querySelector('[data-goban-css]')) {
    var link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = base + 'goban-figures.css' + ver;
    link.setAttribute('data-goban-css', '1');
    document.head.appendChild(link);
  }

  var NS = 'http://www.w3.org/2000/svg';
  var COLS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J'];
  var IS_EN = (document.documentElement.lang || '').toLowerCase().indexOf('en') === 0;
  function T(zh, en) { return IS_EN ? en : zh; }

  function toneVar(tone) {
    var map = {
      opus: 'var(--gf-opus)',
      astra: 'var(--gf-astra)',
      sol: 'var(--gf-sol)',
      gemini: 'var(--gf-gemini)',
      kimi: 'var(--gf-kimi)',
      deepseek: 'var(--gf-deepseek)',
      flash: 'var(--gf-flash)',
      good: 'var(--gf-good)',
      warn: 'var(--gf-warn)',
      bad: 'var(--gf-bad)',
    };
    return map[tone] || 'var(--gf-ink)';
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === 'class') node.className = attrs[k];
        else if (k === 'text') node.textContent = attrs[k];
        else if (k === 'html') node.innerHTML = attrs[k];
        else if (k === 'style' && typeof attrs[k] === 'object') {
          Object.assign(node.style, attrs[k]);
        } else if (k.indexOf('on') === 0) {
          node.addEventListener(k.slice(2).toLowerCase(), attrs[k]);
        } else {
          node.setAttribute(k, attrs[k]);
        }
      });
    }
    if (children) {
      (Array.isArray(children) ? children : [children]).forEach(function (c) {
        if (c == null) return;
        node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
      });
    }
    return node;
  }

  function svgEl(tag, attrs, children) {
    var node = document.createElementNS(NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === 'text') node.textContent = attrs[k];
        else if (k === 'style' && typeof attrs[k] === 'object') Object.assign(node.style, attrs[k]);
        else if (k.indexOf('on') === 0) node.addEventListener(k.slice(2).toLowerCase(), attrs[k]);
        else node.setAttribute(k, String(attrs[k]));
      });
    }
    if (children) {
      (Array.isArray(children) ? children : [children]).forEach(function (c) {
        if (c == null) return;
        node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
      });
    }
    return node;
  }

  /* --- Model Provider Icons (WorkBuddy Bench style, 100% inline SVG for Clu CSP) --- */
  var PROVIDERS = {
    anthropic: {
      name: 'Anthropic',
      bg: '#D97757',
      fg: '#FFFFFF',
      vb: '0 0 24 24',
      d: 'M17.3041 3.541h-3.6718l6.696 16.918H24Zm-10.6082 0L0 20.459h3.7442l1.3693-3.5527h7.0052l1.3693 3.5528h3.7442L10.5363 3.5409Zm-.3712 10.2232 2.2914-5.9456 2.2914 5.9456Z',
    },
    openai: {
      name: 'OpenAI',
      bg: '#10A37F',
      fg: '#FFFFFF',
      vb: '0 0 24 24',
      d: 'M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z',
    },
    google: {
      name: 'Google',
      bg: '#4285F4',
      fg: '#FFFFFF',
      vb: '0 0 24 24',
      d: 'M12 2C12.35 7.3 16.7 11.65 22 12C16.7 12.35 12.35 16.7 12 22C11.65 16.7 7.3 12.35 2 12C7.3 11.65 11.65 7.3 12 2Z',
    },
    moonshot: {
      name: 'Moonshot AI',
      bg: '#16191E',
      fg: '#FFFFFF',
      vb: '0 0 24 24',
      d: 'm1.053 16.91 9.538 2.55a21 20.981 0 0 0 .06 2.031l5.956 1.592a12 11.99 0 0 1-15.554-6.172m-1.02-5.79 11.352 3.035a21 20.981 0 0 0-.469 2.01l10.817 2.89a12 11.99 0 0 1-1.845 2.004L.658 15.918a12 11.99 0 0 1-.625-4.796m1.593-5.146L13.573 9.17a21 20.981 0 0 0-1.01 1.874l11.297 3.02a21 20.981 0 0 1-.67 2.362l-11.55-3.087L.125 10.26a12 11.99 0 0 1 1.499-4.285ZM6.067 1.58l11.285 3.016a21 20.981 0 0 0-1.688 1.719l7.824 2.091a21 20.981 0 0 1 .513 2.664L2.107 5.218a12 11.99 0 0 1 3.96-3.638M21.68 4.866 7.222 1.003A12 11.99 0 0 1 21.68 4.866',
    },
    deepseek: {
      name: 'DeepSeek',
      bg: '#4D6BFE',
      fg: '#FFFFFF',
      vb: '0 0 24 24',
      d: 'M23.748 4.651c-.254-.124-.364.113-.512.233-.051.04-.094.09-.137.137-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.155-.708-.311-.955-.65-.172-.24-.219-.509-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.094.172.187.129.323-.082.28-.18.553-.266.833-.055.179-.137.218-.328.14a5.5 5.5 0 0 1-1.737-1.179c-.857-.828-1.631-1.743-2.597-2.46a12 12 0 0 0-.689-.47c-.985-.957.13-1.743.387-1.836.27-.098.094-.433-.778-.428-.872.003-1.67.295-2.687.685a3 3 0 0 1-.465.136 9.6 9.6 0 0 0-2.883-.101c-1.885.21-3.39 1.1-4.497 2.622C.082 8.776-.231 10.854.152 13.02c.403 2.284 1.568 4.175 3.36 5.653 1.857 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.132-.284 4.994-1.86.47.234.962.328 1.78.398.629.058 1.235-.031 1.705-.129.735-.155.684-.836.418-.961-2.155-1.004-1.682-.595-2.112-.926 1.095-1.295 2.768-3.598 3.284-6.733.05-.346.115-.834.108-1.114-.004-.171.035-.238.23-.257a4.2 4.2 0 0 0 1.545-.475c1.397-.763 1.96-2.016 2.093-3.517.02-.23-.004-.467-.247-.588M11.58 18.168c-2.088-1.642-3.101-2.183-3.52-2.16-.39.024-.32.472-.234.763.09.288.207.487.371.74.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.168-1.361-.801-2.5-1.86-3.301-3.306-.775-1.393-1.225-2.888-1.299-4.482-.02-.385.094-.522.477-.592a4.7 4.7 0 0 1 1.53-.038c2.131.311 3.946 1.264 5.467 2.774.868.86 1.525 1.887 2.202 2.89.72 1.066 1.494 2.082 2.48 2.915.348.291.626.513.892.677-.802.09-2.14.109-3.055-.615zm1.001-6.44a.306.306 0 0 1 .415-.287.3.3 0 0 1 .113.074.3.3 0 0 1 .086.214c0 .17-.136.307-.308.307a.303.303 0 0 1-.306-.307m3.11 1.596c-.2.081-.4.151-.591.16a1.25 1.25 0 0 1-.798-.254c-.274-.23-.47-.358-.551-.758a1.7 1.7 0 0 1 .015-.588c.07-.327-.007-.537-.238-.727-.188-.156-.426-.199-.689-.199a.6.6 0 0 1-.254-.078.253.253 0 0 1-.114-.358 1 1 0 0 1 .192-.21c.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.392.451.462.576.685.915.176.264.336.536.446.848.066.194-.02.353-.25.45',
    },
    qwen: {
      name: 'Alibaba Qwen',
      bg: '#EEF2FF',
      fg: '#082DFF',
      vb: '0 0 24 24',
      d: 'M19.713 2.825h-5.907c0-.251-.066-.503-.196-.728L12.819.728A1.46 1.46 0 0 0 11.559 0h-1.58c-.52 0-1 .275-1.26.728l-2.42 4.19a1.45 1.45 0 0 0 0 1.453l.791 1.37c.26.448.74.727 1.26.727h11.36c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-.79-1.37a1.46 1.46 0 0 0-1.26-.728zM.195 9.905l2.951 5.115a1.46 1.46 0 0 0-.531.531l-.791 1.37a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h4.84c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451L5.086 7.083a1.46 1.46 0 0 0-1.26-.728h-1.58c-.52 0-1 .276-1.26.728l-.79 1.37a1.45 1.45 0 0 0 0 1.452m15.888 13.367 2.951-5.115c.217.125.469.196.728.196h1.582c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-2.42-4.191a1.46 1.46 0 0 0-1.259-.728h-1.582c-.52 0-1 .276-1.259.728l-5.678 9.838a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h1.582c.52 0 1-.275 1.26-.728z',
    },
  };

  function detectProvider(text) {
    if (!text) return null;
    var s = String(text).toLowerCase();
    if (/claude|opus|sonnet|anthropic/.test(s)) return 'anthropic';
    if (/gpt|astra|\bsol\b|openai/.test(s)) return 'openai';
    if (/gemini|google/.test(s)) return 'google';
    if (/kimi|moonshot/.test(s)) return 'moonshot';
    if (/deepseek|ds-v4|ds-v/.test(s)) return 'deepseek';
    if (/qwen|alibaba/.test(s)) return 'qwen';
    return null;
  }

  function makeIconEl(provider, sizeCls) {
    var meta = PROVIDERS[provider];
    if (!meta) return null;
    var cls = 'm-icon' + (sizeCls ? ' m-icon--' + sizeCls : '');
    var svg = svgEl('svg', { viewBox: meta.vb, 'aria-hidden': 'true' }, [
      svgEl('path', { d: meta.d, fill: meta.fg }),
    ]);
    return el('span', { class: cls, style: { background: meta.bg }, title: meta.name }, svg);
  }

  function makeSvgIcon(provider, x, y, size) {
    var meta = PROVIDERS[provider];
    if (!meta) return null;
    var s = size || 14;
    var pad = s * 0.16;
    var sc = (s - 2 * pad) / 24;
    var g = svgEl('g', { transform: 'translate(' + x.toFixed(1) + ',' + y.toFixed(1) + ')' });
    g.appendChild(svgEl('rect', { x: 0, y: 0, width: s, height: s, rx: s * 0.25, fill: meta.bg }));
    g.appendChild(svgEl('path', {
      d: meta.d, fill: meta.fg,
      transform: 'translate(' + pad.toFixed(2) + ',' + pad.toFixed(2) + ') scale(' + sc.toFixed(4) + ')',
    }));
    return g;
  }

  function shortModelName(label) {
    if (!label) return '';
    return label
      .replace(/^Claude\s+/i, '')
      .replace(/^claude-/, '')
      .replace(/^DeepSeek-/i, 'DS-')
      .replace(/^deepseek-/, 'ds-')
      .replace(/\s*\(1214\)$/, '');
  }

  function decollide(items, minGap, minVal, maxVal) {
    // items: [{ y, ... }] — returns array of adjusted y values in original order
    var sorted = items.map(function (it, idx) { return { idx: idx, y: it.y, orig: it.y }; });
    sorted.sort(function (a, b) { return a.y - b.y; });
    for (var pass = 0; pass < 18; pass++) {
      var moved = false;
      for (var i = 1; i < sorted.length; i++) {
        var diff = sorted[i].y - sorted[i - 1].y;
        if (diff < minGap) {
          var push = (minGap - diff) / 2;
          sorted[i - 1].y -= push;
          sorted[i].y += push;
          moved = true;
        }
      }
      for (var j = 0; j < sorted.length; j++) {
        if (sorted[j].y < minVal) sorted[j].y = minVal;
        if (sorted[j].y > maxVal) sorted[j].y = maxVal;
      }
      if (!moved) break;
    }
    var out = new Array(items.length);
    sorted.forEach(function (s) { out[s.idx] = s.y; });
    return out;
  }

  /* --- 9x9 Go board engine (captures + SVG renderer) --- */
  function parseCoord(coord) {
    if (!coord || coord === 'pass' || coord === 'resign') return null;
    var c = COLS.indexOf(coord[0].toUpperCase());
    var r = 9 - parseInt(coord.slice(1), 10);
    if (c < 0 || isNaN(r) || r < 0 || r >= 9) return null;
    return [r, c];
  }

  function simulateBoard(moves, upto) {
    var board = Array.from({ length: 9 }, function () { return Array(9).fill(null); });
    var last = null;
    function neighbors(r, c) {
      var res = [];
      if (r > 0) res.push([r - 1, c]);
      if (r < 8) res.push([r + 1, c]);
      if (c > 0) res.push([r, c - 1]);
      if (c < 8) res.push([r, c + 1]);
      return res;
    }
    function groupAndLibs(r, c) {
      var color = board[r][c];
      var visited = {}, group = [], libs = 0, q = [[r, c]];
      visited[r + ',' + c] = true;
      while (q.length) {
        var cur = q.shift();
        group.push(cur);
        neighbors(cur[0], cur[1]).forEach(function (nb) {
          var key = nb[0] + ',' + nb[1];
          var val = board[nb[0]][nb[1]];
          if (val === null) libs++;
          else if (val === color && !visited[key]) {
            visited[key] = true;
            q.push(nb);
          }
        });
      }
      return { group: group, libs: libs };
    }
    var n = Math.min(upto, moves.length);
    for (var i = 0; i < n; i++) {
      var mv = moves[i];
      var col = mv[0], pt = parseCoord(mv[1]);
      if (!pt) { last = null; continue; }
      var r = pt[0], c = pt[1];
      board[r][c] = col;
      last = [r, c];
      var opp = col === 'B' ? 'W' : 'B';
      neighbors(r, c).forEach(function (nb) {
        if (board[nb[0]][nb[1]] === opp) {
          var gl = groupAndLibs(nb[0], nb[1]);
          if (gl.libs === 0) gl.group.forEach(function (s) { board[s[0]][s[1]] = null; });
        }
      });
      var selfGl = groupAndLibs(r, c);
      if (selfGl.libs === 0) selfGl.group.forEach(function (s) { board[s[0]][s[1]] = null; });
    }
    return { board: board, last: last };
  }

  function renderBoardSvg(moves, upto, size) {
    var S = size || 280;
    var pad = 26;
    var step = (S - 2 * pad) / 8;
    var state = simulateBoard(moves, upto);
    var svg = svgEl('svg', { viewBox: '0 0 ' + S + ' ' + S, class: 'gfig-svg' });

    for (var i = 0; i < 9; i++) {
      var pos = pad + i * step;
      svg.appendChild(svgEl('line', { x1: pad, y1: pos, x2: S - pad, y2: pos, stroke: '#5C421E', 'stroke-width': 1 }));
      svg.appendChild(svgEl('line', { x1: pos, y1: pad, x2: pos, y2: S - pad, stroke: '#5C421E', 'stroke-width': 1 }));
      svg.appendChild(svgEl('text', { x: pos, y: pad - 10, 'text-anchor': 'middle', fill: '#4A3415', 'font-size': 9.5, 'font-family': 'monospace', text: COLS[i] }));
      svg.appendChild(svgEl('text', { x: pad - 12, y: pos + 3.5, 'text-anchor': 'end', fill: '#4A3415', 'font-size': 9.5, 'font-family': 'monospace', text: String(9 - i) }));
    }
    [[2, 2], [2, 6], [6, 2], [6, 6], [4, 4]].forEach(function (h) {
      svg.appendChild(svgEl('circle', { cx: pad + h[1] * step, cy: pad + h[0] * step, r: 2.7, fill: '#4A3415' }));
    });
    for (var r = 0; r < 9; r++) {
      for (var c = 0; c < 9; c++) {
        var st = state.board[r][c];
        if (!st) continue;
        var cx = pad + c * step, cy = pad + r * step, rad = step * 0.44;
        svg.appendChild(svgEl('circle', {
          cx: cx, cy: cy, r: rad,
          fill: st === 'B' ? '#1A1F24' : '#FAF8F3',
          stroke: st === 'B' ? '#0B0E11' : '#9C9486',
          'stroke-width': 1.1,
        }));
        if (state.last && state.last[0] === r && state.last[1] === c) {
          svg.appendChild(svgEl('circle', {
            cx: cx, cy: cy, r: rad * 0.42,
            fill: 'none',
            stroke: st === 'B' ? '#3FD0A6' : '#D2562B',
            'stroke-width': 2,
          }));
        }
      }
    }
    return svg;
  }

  /* --- 1. Ruler Figure (HTML/CSS bar + 95% CI whisker + dot, matching ludus .nruler) --- */
  function renderRuler(spec) {
    var root = el('div', { class: 'gfig' });
    var maxVal = spec.max || 5.4;
    var pct = function (v) { return Math.max(0, Math.min(100, (v / maxVal) * 100)); };

    // Top bar: zone legend on left + direction hint on right
    var topBar = el('div', { class: 'gfig-ruler-top' });
    if (spec.zones && spec.zones.length) {
      var zbar = el('div', { class: 'gfig-ruler-zones' });
      spec.zones.forEach(function (z) {
        var col = toneVar(z.tone);
        zbar.appendChild(el('span', { class: 'gfig-ruler-zone', style: { color: col } }, [
          el('i', { style: { background: col } }),
          z.label + (IS_EN ? ' (' : '（') + z.from + '–' + z.to + (IS_EN ? ')' : '）'),
        ]));
      });
      topBar.appendChild(zbar);
    }
    topBar.appendChild(el('span', { class: 'gfig-hint', text: T('↓ 点损越低越强（目/手）', '↓ Lower point loss is stronger (pts/move)') }));
    root.appendChild(topBar);

    var wrap = el('div', { class: 'gfig-ruler' });
    var rowsEl = el('div', { class: 'gfig-ruler-rows' });
    var rowNodes = [];

    spec.items.forEach(function (it, idx) {
      var col = toneVar(it.tone);
      var track = el('div', { class: 'gfig-ruler-track' });

      // Subtle zone shading inside track
      (spec.zones || []).forEach(function (z) {
        track.appendChild(el('div', {
          class: 'gfig-ruler-zband',
          style: {
            left: pct(z.from) + '%',
            width: Math.max(0, pct(z.to) - pct(z.from)) + '%',
            background: toneVar(z.tone),
          },
        }));
      });

      // Mean fill bar
      track.appendChild(el('div', {
        class: 'gfig-ruler-bar',
        style: { width: pct(it.mean) + '%', background: col },
      }));

      // 95% CI whisker with end-caps
      track.appendChild(el('div', {
        class: 'gfig-ruler-ci',
        style: {
          left: pct(it.ci[0]) + '%',
          width: Math.max(0.6, pct(it.ci[1]) - pct(it.ci[0])) + '%',
        },
        title: '95% CI: [' + it.ci[0].toFixed(2) + ', ' + it.ci[1].toFixed(2) + ']',
      }));

      // Mean dot
      track.appendChild(el('div', {
        class: 'gfig-ruler-dot',
        style: { left: pct(it.mean) + '%', background: col },
      }));

      var valCol = el('div', { class: 'gfig-ruler-val' }, [
        el('strong', { text: it.mean.toFixed(2) }),
        el('span', { class: 'gfig-ruler-ci-txt', text: ' [' + it.ci[0].toFixed(2) + ', ' + it.ci[1].toFixed(2) + ']' }),
      ]);

      var row = el('div', {
        class: 'gfig-ruler-row',
        onMouseenter: function () {
          rowNodes.forEach(function (n, j) {
            n.classList.toggle('is-active', j === idx);
            n.classList.toggle('is-dim', j !== idx);
          });
        },
        onMouseleave: function () {
          rowNodes.forEach(function (n) {
            n.classList.remove('is-active');
            n.classList.remove('is-dim');
          });
        },
      }, [
        el('div', { class: 'gfig-ruler-label' }, [
          el('span', { class: 'gfig-ruler-name', text: it.label }),
          el('span', { class: 'gfig-ruler-rec', text: it.record }),
        ]),
        el('div', { class: 'gfig-ruler-track-col' }, track),
        valCol,
      ]);

      rowNodes.push(row);
      rowsEl.appendChild(row);
    });
    wrap.appendChild(rowsEl);

    // Axis row
    var ticksEl = el('div', { class: 'gfig-ruler-ticks' });
    for (var t = 0; t <= Math.floor(maxVal); t++) {
      ticksEl.appendChild(el('span', { style: { left: pct(t) + '%' }, text: IS_EN ? (t + ' pts') : (t + ' 目') }));
    }
    var axis = el('div', { class: 'gfig-ruler-axis', 'aria-hidden': 'true' }, [
      el('div', { class: 'gfig-ruler-label' }),
      ticksEl,
      el('div', { class: 'gfig-ruler-val gfig-ruler-axmeta', text: T('均值 [95% CI]', 'Mean [95% CI]') }),
    ]);
    wrap.appendChild(axis);

    root.appendChild(wrap);
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 2. Divergence Figure --- */
  function renderDivergence(spec) {
    var root = el('div', { class: 'gfig' });
    var focus = null;
    var detailBox = el('div', { class: 'gfig-detail', text: T('悬停或点击图中任意数据点查看完整对局详情与费用估算。', 'Hover or click any point to inspect full game stats and cost estimate.') });
    var pills = {};
    var groups = {};
    var paths = {};
    var seriesLayer = null;

    function updateFocus() {
      Object.keys(pills).forEach(function (id) {
        pills[id].classList.toggle('is-on', focus === id);
        pills[id].classList.toggle('is-dim', focus !== null && focus !== id);
      });
      Object.keys(groups).forEach(function (id) {
        var on = focus === id;
        groups[id].style.opacity = (focus !== null && !on) ? '0.16' : '1';
        if (paths[id]) paths[id].setAttribute('stroke-width', on ? '2.8' : '2.0');
      });
      if (focus && groups[focus] && seriesLayer) {
        seriesLayer.appendChild(groups[focus]);
      }
    }

    var leg = el('div', { class: 'gfig-legend' });
    spec.series.forEach(function (s) {
      var prov = detectProvider(s.label);
      var btn = el('button', {
        type: 'button', class: 'gfig-pill',
        onClick: function () { focus = focus === s.id ? null : s.id; updateFocus(); },
        onMouseenter: function () { focus = s.id; updateFocus(); },
        onMouseleave: function () { focus = null; updateFocus(); },
      }, [
        prov ? makeIconEl(prov, 'sm') : null,
        el('i', { style: { background: toneVar(s.tone) } }),
        s.label,
      ]);
      pills[s.id] = btn;
      leg.appendChild(btn);
    });
    root.appendChild(el('div', { class: 'gfig-head' }, leg));

    var W = 740, H = 342, pad = { top: 26, right: 38, bottom: 48, left: 56 };
    var iw = W - pad.left - pad.right, ih = H - pad.top - pad.bottom;
    var logMin = Math.log10(spec.xDomain[0]), logMax = Math.log10(spec.xDomain[1]);
    var sx = function (x) { return pad.left + ((Math.log10(x) - logMin) / (logMax - logMin)) * iw; };
    var sy = function (y) { return pad.top + ((y - spec.yDomain[0]) / (spec.yDomain[1] - spec.yDomain[0])) * ih; };
    var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'gfig-svg' });

    spec.yTicks.forEach(function (t) {
      svg.appendChild(svgEl('line', { x1: pad.left, x2: W - pad.right, y1: sy(t), y2: sy(t), class: 'gfig-grid' }));
      svg.appendChild(svgEl('text', { x: pad.left - 10, y: sy(t) + 4, 'text-anchor': 'end', class: 'gfig-tick', text: String(t) }));
    });
    spec.xTicks.forEach(function (t) {
      svg.appendChild(svgEl('line', { x1: sx(t), x2: sx(t), y1: pad.top, y2: H - pad.bottom, class: 'gfig-grid subtle' }));
      svg.appendChild(svgEl('text', { x: sx(t), y: H - pad.bottom + 18, 'text-anchor': 'middle', class: 'gfig-tick', text: t >= 1000 ? (t / 1000) + 'k' : String(t) }));
    });
    (spec.refs || []).forEach(function (r) {
      svg.appendChild(svgEl('line', { x1: pad.left, x2: W - pad.right, y1: sy(r.y), y2: sy(r.y), class: 'gfig-refline', stroke: toneVar(r.tone) }));
      svg.appendChild(svgEl('text', { x: W - pad.right - 4, y: sy(r.y) - 6, 'text-anchor': 'end', class: 'gfig-reflabel gfig-label-halo', fill: toneVar(r.tone), text: r.label }));
    });
    svg.appendChild(svgEl('text', { x: pad.left + iw / 2, y: H - 6, 'text-anchor': 'middle', class: 'gfig-axlabel', text: spec.xLabel }));
    svg.appendChild(svgEl('text', {
      x: 15, y: pad.top + ih / 2, 'text-anchor': 'middle', class: 'gfig-axlabel',
      transform: 'rotate(-90 15 ' + (pad.top + ih / 2) + ')', text: spec.yLabel,
    }));

    // Collect all label positions to avoid nearby vertical overlaps
    var allLabels = [];
    spec.series.forEach(function (s) {
      s.points.forEach(function (p, pi) {
        var cx = sx(p.x), cy = sy(p.y);
        var dx = p.pos === 'left' ? -10 : (p.pos === 'right' ? 10 : 0);
        var dy = p.pos === 'bottom' ? 17 : (p.pos === 'left' || p.pos === 'right' ? 4 : -10);
        var anc = p.pos === 'left' ? 'end' : (p.pos === 'right' ? 'start' : 'middle');
        allLabels.push({ sid: s.id, pi: pi, x: cx + dx, y: cy + dy, anc: anc, cx: cx, cy: cy });
      });
    });
    // Light 2D separation for labels whose x centers are within 84px
    for (var pass = 0; pass < 14; pass++) {
      for (var a = 0; a < allLabels.length; a++) {
        for (var b = a + 1; b < allLabels.length; b++) {
          var la = allLabels[a], lb = allLabels[b];
          if (Math.abs(la.x - lb.x) < 84 && Math.abs(la.y - lb.y) < 16) {
            var push = (16 - Math.abs(la.y - lb.y)) / 2;
            if (la.y <= lb.y) { la.y -= push; lb.y += push; }
            else { la.y += push; lb.y -= push; }
          }
        }
      }
      allLabels.forEach(function (l) {
        if (l.y < pad.top + 10) l.y = pad.top + 10;
        if (l.y > H - pad.bottom - 6) l.y = H - pad.bottom - 6;
      });
    }
    var labelMap = {};
    allLabels.forEach(function (l) { labelMap[l.sid + ':' + l.pi] = l; });

    seriesLayer = svgEl('g');
    svg.appendChild(seriesLayer);

    spec.series.forEach(function (s) {
      var g = svgEl('g', {
        style: { transition: 'opacity .15s ease' },
        onMouseenter: function () { focus = s.id; updateFocus(); },
        onMouseleave: function () { focus = null; updateFocus(); },
      });
      var col = toneVar(s.tone);
      if (s.points.length > 1) {
        var d = s.points.map(function (p, i) { return (i === 0 ? 'M ' : 'L ') + sx(p.x).toFixed(1) + ' ' + sy(p.y).toFixed(1); }).join(' ');
        // White halo under-stroke cleanly separates crossing curves
        g.appendChild(svgEl('path', { d: d, fill: 'none', stroke: 'var(--gf-halo)', 'stroke-width': 5.2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
        var mainPath = svgEl('path', { d: d, fill: 'none', stroke: col, 'stroke-width': 2.0, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
        paths[s.id] = mainPath;
        g.appendChild(mainPath);
      }
      var prov = detectProvider(s.label);
      s.points.forEach(function (p, pi) {
        var cx = sx(p.x), cy = sy(p.y);
        var showDetail = function () {
          detailBox.textContent = IS_EN
            ? (s.label + ' · ' + p.label + ' (' + p.x.toLocaleString() + ' tok/move, loss ' + p.y.toFixed(2) + ' pts): ' + (p.detail || ''))
            : (s.label + ' · ' + p.label + '（' + p.x.toLocaleString() + ' tok/手，点损 ' + p.y.toFixed(2) + '）：' + (p.detail || ''));
        };
        var c = svgEl('circle', {
          cx: cx, cy: cy, r: 4.5, fill: col, stroke: 'var(--gf-halo)', 'stroke-width': 1.8, style: { cursor: 'pointer' },
          onMouseenter: showDetail,
          onClick: showDetail,
        });
        g.appendChild(c);
        var lp = labelMap[s.id + ':' + pi];
        var txt = p.label + ' ' + p.y.toFixed(2);
        var isLast = pi === s.points.length - 1;
        if (isLast && prov) {
          var iconSize = 14;
          var tx = lp.x;
          var ix;
          if (lp.anc === 'start') {
            ix = lp.x;
            tx = lp.x + iconSize + 4;
          } else if (lp.anc === 'end') {
            ix = lp.x - iconSize;
            tx = lp.x - iconSize - 4;
          } else {
            // Centered above/below: place icon on left and nudge text slightly right
            ix = lp.x - 38;
            tx = lp.x + 8;
          }
          var ico = makeSvgIcon(prov, ix, lp.y - 10.5, iconSize);
          if (ico) g.appendChild(ico);
          g.appendChild(svgEl('text', {
            x: tx, y: lp.y, 'text-anchor': lp.anc, fill: col, class: 'gfig-label-halo',
            'font-size': 10.8, 'font-weight': 700,
            text: txt,
          }));
        } else {
          g.appendChild(svgEl('text', {
            x: lp.x, y: lp.y, 'text-anchor': lp.anc, fill: col, class: 'gfig-label-halo',
            'font-size': 10.5, 'font-weight': 650,
            text: txt,
          }));
        }
      });
      groups[s.id] = g;
      seriesLayer.appendChild(g);
    });

    root.appendChild(el('div', { class: 'gfig-svg-wrap' }, svg));
    root.appendChild(detailBox);
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 3. Trace Split Figure --- */
  function renderTrace(spec) {
    var root = el('div', { class: 'gfig' });
    var grid = el('div', { class: 'gfig-trace-grid' });
    (spec.cases || []).forEach(function (c) {
      var prov = detectProvider(c.label);
      var verdict = c.verdict;
      if (!verdict) {
        var hs = (c.steps || []).map(function (st) { return st.highlight; });
        if (hs.indexOf('bad') !== -1) verdict = 'bad';
        else if (hs.indexOf('good') !== -1) verdict = 'good';
        else if (hs.indexOf('warn') !== -1) verdict = 'warn';
      }
      var cardCls = 'gfig-trace-card' + (verdict ? ' is-' + verdict : '');
      var card = el('div', { class: cardCls }, [
        el('div', { class: 'gfig-trace-top' }, [
          el('span', { class: 'gfig-trace-name' }, [
            prov ? makeIconEl(prov, 'md') : null,
            c.label,
          ]),
          el('span', { class: 'gfig-trace-badge', text: c.badge }),
        ]),
        el('p', { class: 'gfig-trace-sum', text: c.summary }),
      ]);
      (c.steps || []).forEach(function (st) {
        var cls = 'gfig-trace-step' + (st.highlight ? ' is-' + st.highlight : '');
        card.appendChild(el('div', { class: cls }, [
          el('div', { class: 'gfig-trace-sthead' }, [
            el('span', { class: 'gfig-trace-tag', text: st.tag }),
            el('span', { text: st.title }),
          ]),
          el('pre', { class: 'gfig-trace-body', text: st.body }),
        ]));
      });
      grid.appendChild(card);
    });
    root.appendChild(grid);
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 4. Slope Figure --- */
  function renderSlope(spec) {
    var root = el('div', { class: 'gfig' });
    var focus = null;
    var pills = {}, groups = {}, paths = {};
    var seriesLayer = null;

    function updateFocus() {
      Object.keys(pills).forEach(function (id) {
        pills[id].classList.toggle('is-on', focus === id);
        pills[id].classList.toggle('is-dim', focus !== null && focus !== id);
      });
      Object.keys(groups).forEach(function (id) {
        var on = focus === id;
        groups[id].style.opacity = (focus !== null && !on) ? '0.15' : '1';
        if (paths[id]) paths[id].setAttribute('stroke-width', on ? '2.8' : '2.0');
      });
      if (focus && groups[focus] && seriesLayer) {
        seriesLayer.appendChild(groups[focus]);
      }
    }

    var leg = el('div', { class: 'gfig-legend' });
    spec.rows.forEach(function (r) {
      var prov = detectProvider(r.label);
      var btn = el('button', {
        type: 'button', class: 'gfig-pill',
        onClick: function () { focus = focus === r.id ? null : r.id; updateFocus(); },
        onMouseenter: function () { focus = r.id; updateFocus(); },
        onMouseleave: function () { focus = null; updateFocus(); },
      }, [
        prov ? makeIconEl(prov, 'sm') : null,
        el('i', { style: { background: toneVar(r.tone) } }),
        r.label,
      ]);
      pills[r.id] = btn;
      leg.appendChild(btn);
    });
    root.appendChild(el('div', { class: 'gfig-head' }, leg));

    var W = 790, H = 350, pad = { top: 36, right: 256, bottom: 26, left: 96 };
    var cw = (W - pad.left - pad.right) / (spec.columns.length - 1);
    var ih = H - pad.top - pad.bottom;
    var sx = function (i) { return pad.left + i * cw; };
    var sy = function (v) { return pad.top + (v / spec.yMax) * ih; };
    var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'gfig-svg' });

    spec.columns.forEach(function (col, i) {
      svg.appendChild(svgEl('line', { x1: sx(i), x2: sx(i), y1: pad.top - 4, y2: H - pad.bottom, class: 'gfig-grid' }));
      svg.appendChild(svgEl('text', { x: sx(i), y: 19, 'text-anchor': 'middle', fill: 'var(--gf-ink)', 'font-size': 12, 'font-weight': 650, text: col }));
    });
    [0, 2, 4, 6, 8, 10].forEach(function (t) {
      svg.appendChild(svgEl('line', { x1: pad.left, x2: W - pad.right, y1: sy(t), y2: sy(t), class: 'gfig-grid subtle' }));
      svg.appendChild(svgEl('text', { x: pad.left - 12, y: sy(t) + 4, 'text-anchor': 'end', class: 'gfig-tick', text: String(t) }));
    });

    // Pre-compute de-collided label positions for left, middle, and right columns
    var leftYs = decollide(spec.rows.map(function (r) { return { y: sy(r.values[0]) }; }), 18, pad.top + 8, H - pad.bottom - 4);
    var rightYs = decollide(spec.rows.map(function (r) { return { y: sy(r.values[r.values.length - 1]) }; }), 20, pad.top + 8, H - pad.bottom - 4);

    // Middle column: sort by y; place top one above, bottom of a tight cluster below, or stagger horizontally
    var midOrder = spec.rows.map(function (r, idx) { return { idx: idx, y: sy(r.values[1]) }; });
    midOrder.sort(function (a, b) { return a.y - b.y; });
    var midOffsets = new Array(spec.rows.length);
    for (var mi = 0; mi < midOrder.length; mi++) {
      var cur = midOrder[mi];
      var closePrev = mi > 0 && (cur.y - midOrder[mi - 1].y) < 22;
      var closeNext = mi < midOrder.length - 1 && (midOrder[mi + 1].y - cur.y) < 22;
      if (closePrev && closeNext) {
        // Middle of a 3-point tight cluster: place cleanly to the right of the dot
        midOffsets[cur.idx] = { dx: 10, dy: 4, anc: 'start' };
      } else if (closePrev && !closeNext) {
        // Bottom of a tight cluster: place cleanly below its dot
        midOffsets[cur.idx] = { dx: 0, dy: 16, anc: 'middle' };
      } else {
        // Default / top of cluster: cleanly above its dot
        midOffsets[cur.idx] = { dx: 0, dy: -10, anc: 'middle' };
      }
    }

    seriesLayer = svgEl('g');
    svg.appendChild(seriesLayer);

    spec.rows.forEach(function (r, ri) {
      var g = svgEl('g', {
        style: { transition: 'opacity .15s ease', cursor: 'pointer' },
        onMouseenter: function () { focus = r.id; updateFocus(); },
        onMouseleave: function () { focus = null; updateFocus(); },
        onClick: function () { focus = focus === r.id ? null : r.id; updateFocus(); },
      });
      var col = toneVar(r.tone);

      // Smooth cubic Bezier path between columns
      var d = '';
      for (var i = 0; i < r.values.length; i++) {
        var x = sx(i), y = sy(r.values[i]);
        if (i === 0) {
          d = 'M ' + x.toFixed(1) + ' ' + y.toFixed(1);
        } else {
          var px = sx(i - 1), py = sy(r.values[i - 1]);
          var dx = (x - px) * 0.38;
          d += ' C ' + (px + dx).toFixed(1) + ' ' + py.toFixed(1) + ', ' + (x - dx).toFixed(1) + ' ' + y.toFixed(1) + ', ' + x.toFixed(1) + ' ' + y.toFixed(1);
        }
      }
      // White halo under-stroke so crossing lines read effortlessly
      g.appendChild(svgEl('path', { d: d, fill: 'none', stroke: 'var(--gf-halo)', 'stroke-width': 5.2, 'stroke-linecap': 'round' }));
      var mainPath = svgEl('path', { d: d, fill: 'none', stroke: col, 'stroke-width': 2.0, 'stroke-linecap': 'round' });
      paths[r.id] = mainPath;
      g.appendChild(mainPath);

      // Nodes
      r.values.forEach(function (v, ci) {
        g.appendChild(svgEl('circle', { cx: sx(ci), cy: sy(v), r: 4.4, fill: col, stroke: 'var(--gf-halo)', 'stroke-width': 1.8 }));
      });

      // Left column value (de-collided)
      var ly = leftYs[ri];
      var origLy = sy(r.values[0]);
      if (Math.abs(ly - origLy) > 3) {
        g.appendChild(svgEl('line', { x1: pad.left - 6, y1: origLy, x2: pad.left - 24, y2: ly, stroke: col, 'stroke-width': 0.9, opacity: 0.45 }));
      }
      g.appendChild(svgEl('text', {
        x: pad.left - 28, y: ly + 3.5, 'text-anchor': 'end', fill: col, class: 'gfig-label-halo',
        'font-size': 10.5, 'font-family': 'monospace', 'font-weight': 700,
        text: r.values[0].toFixed(2),
      }));

      // Middle column value label (staggered around dots, zero overlap)
      var mo = midOffsets[ri];
      g.appendChild(svgEl('text', {
        x: sx(1) + mo.dx, y: sy(r.values[1]) + mo.dy, 'text-anchor': mo.anc, fill: col, class: 'gfig-label-halo',
        'font-size': 10.5, 'font-family': 'monospace', 'font-weight': 700,
        text: r.values[1].toFixed(2),
      }));

      // Right column: value + provider icon + distinct short model name + delta (de-collided)
      var ry = rightYs[ri];
      var lastVal = r.values[r.values.length - 1];
      var origRy = sy(lastVal);
      if (Math.abs(ry - origRy) > 3) {
        g.appendChild(svgEl('line', { x1: W - pad.right + 5, y1: origRy, x2: W - pad.right + 14, y2: ry, stroke: col, 'stroke-width': 0.9, opacity: 0.45 }));
      }
      var rx = W - pad.right + 16;
      var prov = detectProvider(r.label);
      if (prov) {
        var iconNode = makeSvgIcon(prov, rx, ry - 7, 13);
        if (iconNode) g.appendChild(iconNode);
        rx += 17;
      }
      g.appendChild(svgEl('text', {
        x: rx, y: ry + 3.5, fill: col, class: 'gfig-label-halo',
        'font-size': 10.2, 'font-family': 'monospace', 'font-weight': 700,
        text: lastVal.toFixed(2) + ' ' + shortModelName(r.label) + ' ' + r.delta,
      }));

      groups[r.id] = g;
      seriesLayer.appendChild(g);
    });

    root.appendChild(el('div', { class: 'gfig-svg-wrap' }, svg));

    if (spec.preview) {
      var st = simulateBoard(spec.preview.positionMoves, spec.preview.positionMoves.length);
      var asciiLines = ['  ' + COLS.join(' ')];
      for (var ar = 0; ar < 9; ar++) {
        var rowChars = [];
        for (var ac = 0; ac < 9; ac++) {
          var cell = st.board[ar][ac];
          rowChars.push(cell === 'B' ? 'X' : (cell === 'W' ? 'O' : '.'));
        }
        asciiLines.push(String(9 - ar) + ' ' + rowChars.join(' '));
      }
      var prev = el('div', { class: 'gfig-preview' }, [
        el('div', { class: 'gfig-preview-head', text: T('同一盘面的三种等价表达：404px 纯图 vs. ASCII 文本棋盘 vs. 着法历史', 'Three equivalent representations of one position: 404px image vs. ASCII board vs. move history') }),
        el('div', { class: 'gfig-preview-grid' }, [
          el('div', { class: 'gfig-preview-col' }, [
            el('span', { class: 'gfig-preview-tag', text: T('1. 404px 纯图', '1. 404px Image') }),
            el('div', { class: 'gfig-board-box' }, renderBoardSvg(spec.preview.positionMoves, spec.preview.positionMoves.length, 134)),
          ]),
          el('div', { class: 'gfig-preview-col' }, [
            el('span', { class: 'gfig-preview-tag', text: T('2. ASCII 文本（X=黑 O=白）', '2. ASCII Board (X=Black O=White)') }),
            el('pre', { class: 'gfig-pre-ascii', text: asciiLines.join('\n') }),
          ]),
          el('div', { class: 'gfig-preview-col' }, [
            el('span', { class: 'gfig-preview-tag', text: T('3. 完整着法历史', '3. Full Move History') }),
            el('pre', { class: 'gfig-pre-code', style: { whiteSpace: 'pre-wrap' }, text: spec.preview.historySnippet }),
          ]),
        ]),
      ]);
      root.appendChild(prev);
    }
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 5. Board Replay Figure --- */
  function renderGameView(game) {
    var ply = game.moves.length;
    var timer = null;
    var wrap = el('div', { class: 'gfig-replay-wrap' });
    var boardBox = el('div', { class: 'gfig-board-box' });
    var plyInfo = el('span', { class: 'gfig-ply-info' });
    var barWrap = el('div', { class: 'gfig-svg-wrap' });
    var calloutBtns = [];

    function stopPlay() {
      if (timer) { clearInterval(timer); timer = null; playBtn.textContent = T('▶ 播放', '▶ Play'); }
    }

    function draw() {
      boardBox.innerHTML = '';
      boardBox.appendChild(renderBoardSvg(game.moves, ply, 280));
      var curMv = ply > 0 ? game.moves[ply - 1] : null;
      var lossStr = curMv && curMv[2] != null
        ? (IS_EN ? (' · loss ' + curMv[2].toFixed(2) + ' pts') : (' · 点损 ' + curMv[2].toFixed(2) + ' 目'))
        : '';
      plyInfo.textContent = IS_EN
        ? ('Move ' + ply + '/' + game.moves.length + (curMv ? ' (' + curMv[0] + ' ' + curMv[1] + lossStr + ')' : ''))
        : ('第 ' + ply + '/' + game.moves.length + ' 手' + (curMv ? ' (' + curMv[0] + ' ' + curMv[1] + lossStr + ')' : ''));

      // Mini point-loss bar chart (click any bar to jump!)
      var W = 400, H = 108, p = { l: 28, r: 8, t: 10, b: 18 };
      var maxL = 10;
      game.moves.forEach(function (m) { if (m[0] === game.modelColour && m[2] != null && m[2] > maxL) maxL = m[2]; });
      var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'gfig-svg' });
      svg.appendChild(svgEl('line', { x1: p.l, x2: W - p.r, y1: H - p.b, y2: H - p.b, class: 'gfig-grid' }));
      svg.appendChild(svgEl('text', { x: p.l - 4, y: p.t + 4, 'text-anchor': 'end', class: 'gfig-tick', text: Math.round(maxL) + (IS_EN ? 'p' : '目') }));
      svg.appendChild(svgEl('text', { x: p.l - 4, y: H - p.b, 'text-anchor': 'end', class: 'gfig-tick', text: '0' }));
      var bw = (W - p.l - p.r) / Math.max(1, game.moves.length);
      game.moves.forEach(function (m, idx) {
        var isModel = m[0] === game.modelColour;
        var val = isModel && m[2] != null ? Math.max(0, m[2]) : 0;
        var bh = val > 0 ? Math.max(2, (val / maxL) * (H - p.t - p.b)) : 2;
        var x = p.l + idx * bw;
        var col = !isModel ? 'var(--gf-bd)' : (val >= 10 ? 'var(--gf-bad)' : (val >= 3 ? 'var(--gf-warn)' : 'var(--gf-good)'));
        var isCur = idx + 1 === ply;
        svg.appendChild(svgEl('rect', {
          x: x + 0.5, y: H - p.b - bh, width: Math.max(2, bw - 1), height: bh,
          fill: col, opacity: isCur ? 1 : (isModel ? 0.8 : 0.35),
          stroke: isCur ? 'var(--gf-ink)' : 'none', 'stroke-width': isCur ? 1.2 : 0,
          style: { cursor: 'pointer' },
          onClick: function () { stopPlay(); ply = idx + 1; draw(); },
        }));
      });
      barWrap.innerHTML = '';
      barWrap.appendChild(svg);

      calloutBtns.forEach(function (cb) {
        cb.btn.classList.toggle('is-active', Math.abs(cb.ply - ply) <= 2);
      });
    }

    var playBtn = el('button', {
      type: 'button', class: 'gfig-btn', text: T('▶ 播放', '▶ Play'),
      onClick: function () {
        if (timer) { stopPlay(); return; }
        if (ply >= game.moves.length) ply = 0;
        playBtn.textContent = T('⏸ 暂停', '⏸ Pause');
        timer = setInterval(function () {
          if (ply < game.moves.length) { ply++; draw(); }
          else stopPlay();
        }, 420);
      },
    });

    var left = el('div', {}, [
      boardBox,
      el('div', { class: 'gfig-controls' }, [
        el('button', { type: 'button', class: 'gfig-btn', 'aria-label': T('跳到开局', 'Jump to start'), text: '|<', onClick: function () { stopPlay(); ply = 0; draw(); } }),
        el('button', { type: 'button', class: 'gfig-btn', 'aria-label': T('上一手', 'Previous move'), text: '◀', onClick: function () { stopPlay(); ply = Math.max(0, ply - 1); draw(); } }),
        playBtn,
        el('button', { type: 'button', class: 'gfig-btn', 'aria-label': T('下一手', 'Next move'), text: '▶', onClick: function () { stopPlay(); ply = Math.min(game.moves.length, ply + 1); draw(); } }),
        el('button', { type: 'button', class: 'gfig-btn', 'aria-label': T('跳到终局', 'Jump to end'), text: '>|', onClick: function () { stopPlay(); ply = game.moves.length; draw(); } }),
      ]),
    ]);

    var right = el('div', {}, [
      el('div', { style: { fontWeight: '650', color: 'var(--gf-ink)', fontSize: '14px', marginBottom: '4px' }, text: game.title }),
      game.subtitle ? el('div', { style: { fontSize: '12.5px', color: 'var(--gf-muted)', marginBottom: '8px' }, text: game.subtitle }) : null,
      el('div', { class: 'gfig-meta-line' }, [
        el('span', {}, [T('黑：', 'Black: '), detectProvider(game.blackName) ? makeIconEl(detectProvider(game.blackName), 'sm') : null, ' ', el('strong', { text: game.blackName })]),
        el('span', {}, [T('白：', 'White: '), detectProvider(game.whiteName) ? makeIconEl(detectProvider(game.whiteName), 'sm') : null, ' ', el('strong', { text: game.whiteName })]),
        el('span', { html: T('结果：', 'Result: ') + '<strong>' + game.result + '</strong>' }),
        el('span', { html: T('平均点损：', 'Mean loss: ') + '<strong>' + game.meanLoss.toFixed(2) + (IS_EN ? ' pts' : ' 目') + '</strong>' }),
      ]),
      el('div', { style: { display: 'flex', alignItems: 'center', marginBottom: '4px' } }, [
        el('span', { style: { fontSize: '11.5px', color: 'var(--gf-muted)' }, text: T('逐手点损（点击柱条跳转）：', 'Per-move loss (click bar to jump):') }),
        plyInfo,
      ]),
      barWrap,
    ]);

    if (game.callouts && game.callouts.length) {
      var cl = el('div', { class: 'gfig-callouts' });
      game.callouts.forEach(function (co) {
        var btn = el('button', {
          type: 'button', class: 'gfig-callout',
          style: { borderLeft: '3px solid ' + toneVar(co.tone) },
          text: co.text,
          onClick: function () { stopPlay(); ply = co.ply; draw(); },
        });
        calloutBtns.push({ ply: co.ply, btn: btn });
        cl.appendChild(btn);
      });
      right.appendChild(cl);
    }

    wrap.appendChild(left);
    wrap.appendChild(right);
    wrap._stopPlay = stopPlay;
    draw();
    return wrap;
  }

  function stopReplayIn(container) {
    var wraps = container.querySelectorAll('.gfig-replay-wrap');
    for (var i = 0; i < wraps.length; i++) {
      if (typeof wraps[i]._stopPlay === 'function') wraps[i]._stopPlay();
    }
  }

  function renderBoardReplay(spec) {
    var root = el('div', { class: 'gfig' });
    var active = 0;
    var content = el('div');
    if (spec.games.length > 1) {
      var tabs = el('div', { class: 'gfig-tabs' });
      var btns = [];
      spec.games.forEach(function (g, i) {
        var prov = detectProvider(g.tab || g.title);
        var b = el('button', {
          type: 'button', class: 'gfig-tab' + (i === 0 ? ' is-active' : ''),
          onClick: function () {
            active = i;
            btns.forEach(function (x, j) { x.classList.toggle('is-active', j === i); });
            stopReplayIn(content);
            content.innerHTML = '';
            content.appendChild(renderGameView(spec.games[active]));
          },
        }, [prov ? makeIconEl(prov, 'sm') : null, g.tab]);
        btns.push(b);
        tabs.appendChild(b);
      });
      root.appendChild(tabs);
    }
    content.appendChild(renderGameView(spec.games[0]));
    root.appendChild(content);

    if (spec.fork) {
      var fk = el('div', { class: 'gfig-fork' }, [
        el('div', { class: 'gfig-fork-head', text: spec.fork.heading }),
      ]);
      spec.fork.tracks.forEach(function (tr) {
        var trProv = detectProvider(tr.label);
        fk.appendChild(el('div', { class: 'gfig-fork-row' }, [
          el('span', { class: 'm-cell', style: { fontFamily: 'var(--gf-mono)', fontWeight: '600', color: 'var(--gf-ink)' } }, [
            trProv ? makeIconEl(trProv, 'sm') : null,
            tr.label,
          ]),
          el('div', { class: 'gfig-fork-bar' }, el('div', { class: 'gfig-fork-fill', style: { width: tr.pct + '%', background: toneVar(tr.tone) } })),
          el('span', { style: { fontFamily: 'var(--gf-mono)', textAlign: 'right', color: 'var(--gf-ink)' }, text: tr.loss }),
          el('div', { class: 'gfig-fork-sub', text: tr.strategy + ' · ' + tr.detail }),
        ]));
      });
      root.appendChild(fk);
    }
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 6. Elo + Matrix Figure --- */
  function renderEloMatrix(spec) {
    var root = el('div', { class: 'gfig' });
    var mode = 'elo';
    var body = el('div');

    function renderMain() {
      stopReplayIn(body);
      body.innerHTML = '';
      if (mode === 'game' && spec.featuredGame) {
        body.appendChild(renderGameView(spec.featuredGame));
        return;
      }
      var grid = el('div', { class: 'gfig-elo-grid' });
      // Left: Elo bars
      var W = 468, rowH = 42, pad = { l: 172, r: 50, t: 24, b: 28 };
      var H = pad.t + spec.engines.length * rowH + pad.b;
      var sx = function (v) { return pad.l + ((v - spec.domain[0]) / (spec.domain[1] - spec.domain[0])) * (W - pad.l - pad.r); };
      var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'gfig-svg' });

      (spec.refs || []).forEach(function (r) {
        svg.appendChild(svgEl('line', { x1: sx(r.elo), x2: sx(r.elo), y1: pad.t - 6, y2: H - pad.b, class: 'gfig-grid subtle' }));
        svg.appendChild(svgEl('text', { x: sx(r.elo), y: pad.t - 10, 'text-anchor': 'middle', class: 'gfig-tick', text: r.label }));
      });
      spec.engines.forEach(function (en, i) {
        var y = pad.t + i * rowH + 14;
        var col = toneVar(en.tone);
        var prov = detectProvider(en.name) || detectProvider(en.model);
        if (prov) {
          var ico = makeSvgIcon(prov, 4, y - 5, 16);
          if (ico) svg.appendChild(ico);
        }
        svg.appendChild(svgEl('text', { x: pad.l - 8, y: y + 3, 'text-anchor': 'end', fill: 'var(--gf-ink)', 'font-size': 11.5, 'font-family': 'monospace', 'font-weight': 600, text: en.name }));
        svg.appendChild(svgEl('text', { x: pad.l - 8, y: y + 16, 'text-anchor': 'end', fill: 'var(--gf-muted)', 'font-size': 10, text: en.model + (en.crash ? (IS_EN ? ' · crash ' : ' · 崩溃 ') + en.crash + '%' : '') }));
        svg.appendChild(svgEl('rect', { x: pad.l, y: y - 6, width: Math.max(4, sx(en.elo) - pad.l), height: 14, rx: 4, fill: col, opacity: 0.88 }));
        svg.appendChild(svgEl('text', { x: sx(en.elo) + 6, y: y + 5, fill: 'var(--gf-ink)', 'font-size': 11.5, 'font-family': 'monospace', 'font-weight': 700, text: String(en.elo) }));
      });
      grid.appendChild(el('div', { class: 'gfig-svg-wrap' }, svg));

      // Right: 5x5 round-robin matrix
      var tbl = el('table', { class: 'gfig-matrix' });
      var thead = el('thead'), hr = el('tr', {}, el('th', { text: T('对阵', 'Match') }));
      spec.matrixLabels.forEach(function (lb) { hr.appendChild(el('th', { text: lb.split(' ')[0] })); });
      thead.appendChild(hr);
      tbl.appendChild(thead);
      var tbody = el('tbody');
      spec.matrix.forEach(function (row, i) {
        var rProv = detectProvider(spec.matrixLabels[i]);
        var tr = el('tr', {}, el('th', {}, el('span', { class: 'm-cell' }, [
          rProv ? makeIconEl(rProv, 'sm') : null,
          spec.matrixLabels[i],
        ])));
        row.forEach(function (cell) {
          if (cell == null) tr.appendChild(el('td', { class: 'diag', text: '—' }));
          else tr.appendChild(el('td', { class: cell.indexOf('4–0') === 0 ? 'win' : 'loss', text: cell }));
        });
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody);
      grid.appendChild(el('div', {}, [
        el('div', { style: { fontSize: '12px', fontWeight: '600', color: 'var(--gf-ink)', marginBottom: '8px' }, text: T('五台引擎循环赛（40 局全 4–0 零平局）', '5-Engine Round-Robin (40 games, all 4–0 sweeps)') }),
        tbl,
      ]));
      body.appendChild(grid);
    }

    if (spec.featuredGame) {
      var tabs = el('div', { class: 'gfig-tabs' });
      var b1 = el('button', { type: 'button', class: 'gfig-tab is-active', text: T('Elo 阶梯与循环赛矩阵', 'Elo Ladder & Round-Robin Matrix') });
      var b2 = el('button', { type: 'button', class: 'gfig-tab', text: spec.featuredGame.tab });
      b1.addEventListener('click', function () { mode = 'elo'; b1.classList.add('is-active'); b2.classList.remove('is-active'); renderMain(); });
      b2.addEventListener('click', function () { mode = 'game'; b2.classList.add('is-active'); b1.classList.remove('is-active'); renderMain(); });
      tabs.appendChild(b1); tabs.appendChild(b2);
      root.appendChild(tabs);
    }
    renderMain();
    root.appendChild(body);
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 7. Bump Chart Figure --- */
  function renderBump(spec) {
    var root = el('div', { class: 'gfig' });
    var focus = null;
    var bumpHint = T('悬停或点击上方模型标签可高亮单条名次轨迹。', 'Hover or click a model pill above to highlight its rank trajectory.');
    var detailBox = el('div', { class: 'gfig-detail', text: bumpHint });
    var pills = {}, groups = {};

    function updateFocus() {
      var focused = null;
      Object.keys(pills).forEach(function (id) {
        pills[id].classList.toggle('is-on', focus === id);
        pills[id].classList.toggle('is-dim', focus !== null && focus !== id);
      });
      spec.series.forEach(function (s) {
        if (s.id === focus) focused = s;
        groups[s.id].style.opacity = (focus !== null && focus !== s.id) ? '0.16' : '1';
      });
      detailBox.textContent = focused ? (focused.label + (IS_EN ? ': ' : '：') + focused.summary) : bumpHint;
    }

    var leg = el('div', { class: 'gfig-legend' });
    spec.series.forEach(function (s) {
      var prov = detectProvider(s.label);
      var btn = el('button', {
        type: 'button', class: 'gfig-pill',
        onClick: function () { focus = focus === s.id ? null : s.id; updateFocus(); },
        onMouseenter: function () { focus = s.id; updateFocus(); },
        onMouseleave: function () { focus = null; updateFocus(); },
      }, [
        prov ? makeIconEl(prov, 'sm') : null,
        el('i', { style: { background: toneVar(s.tone) } }),
        s.label,
      ]);
      pills[s.id] = btn;
      leg.appendChild(btn);
    });
    root.appendChild(el('div', { class: 'gfig-head' }, leg));

    var W = 852, H = 360, pad = { top: 68, right: 148, bottom: 28, left: 180 };
    var cols = spec.stages.length;
    var sx = function (i) { return pad.left + (i / (cols - 1)) * (W - pad.left - pad.right); };
    var sy = function (r) { return pad.top + ((r - 1) / (spec.maxRank - 1)) * (H - pad.top - pad.bottom); };
    var svg = svgEl('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'gfig-svg' });

    for (var r = 1; r <= spec.maxRank; r++) {
      svg.appendChild(svgEl('line', { x1: pad.left, x2: W - pad.right, y1: sy(r), y2: sy(r), class: 'gfig-grid subtle' }));
      svg.appendChild(svgEl('text', { x: pad.left - 24, y: sy(r) + 4, 'text-anchor': 'end', class: 'gfig-tick', text: '#' + r }));
    }
    spec.stages.forEach(function (st, i) {
      svg.appendChild(svgEl('line', { x1: sx(i), x2: sx(i), y1: pad.top - 10, y2: H - pad.bottom + 8, class: 'gfig-grid' }));
      svg.appendChild(svgEl('text', { x: sx(i), y: 20, 'text-anchor': 'middle', fill: 'var(--gf-ink)', 'font-size': 12, 'font-weight': 650, text: st.label }));
      if (st.sub) svg.appendChild(svgEl('text', { x: sx(i), y: 36, 'text-anchor': 'middle', class: 'gfig-tick', text: st.sub }));
    });

    var pathLayer = svgEl('g');
    var nodeLayer = svgEl('g');
    svg.appendChild(pathLayer);
    svg.appendChild(nodeLayer);

    spec.series.forEach(function (s) {
      var gp = svgEl('g', { style: { transition: 'opacity .15s ease', cursor: 'pointer' } });
      var gn = svgEl('g', { style: { transition: 'opacity .15s ease', cursor: 'pointer' } });
      function bindHover(target) {
        target.addEventListener('mouseenter', function () { focus = s.id; updateFocus(); });
        target.addEventListener('mouseleave', function () { focus = null; updateFocus(); });
        target.addEventListener('click', function () { focus = focus === s.id ? null : s.id; updateFocus(); });
      }
      bindHover(gp); bindHover(gn);
      var col = toneVar(s.tone);
      var prov = detectProvider(s.label);
      var prev = null;
      s.ranks.forEach(function (rank, ci) {
        if (rank == null) return;
        var x = sx(ci), y = sy(rank);
        if (prev) {
          var mx = (prev.x + x) / 2;
          var pd = 'M ' + prev.x.toFixed(1) + ' ' + prev.y.toFixed(1) + ' C ' + mx.toFixed(1) + ' ' + prev.y.toFixed(1) + ', ' + mx.toFixed(1) + ' ' + y.toFixed(1) + ', ' + x.toFixed(1) + ' ' + y.toFixed(1);
          gp.appendChild(svgEl('path', { d: pd, fill: 'none', stroke: 'var(--gf-halo)', 'stroke-width': 5.4, 'stroke-linecap': 'round' }));
          gp.appendChild(svgEl('path', {
            d: pd,
            fill: 'none', stroke: col, 'stroke-width': 2.2,
            'stroke-dasharray': (ci - prev.ci > 1) ? '5 4' : 'none',
            opacity: 0.9,
          }));
        }
        prev = { x: x, y: y, ci: ci };
      });
      s.ranks.forEach(function (rank, ci) {
        if (rank == null) return;
        var x = sx(ci), y = sy(rank);
        gn.appendChild(svgEl('circle', { cx: x, cy: y, r: 16, fill: 'var(--wb-bg-page, #FAFAFA)', stroke: col, 'stroke-width': 2.4 }));
        gn.appendChild(svgEl('text', {
          x: x, y: y + 3.5, 'text-anchor': 'middle', fill: col, 'font-size': 9.5, 'font-family': 'monospace', 'font-weight': 700,
          text: s.scores[ci] || '',
        }));
      });
      // Left-side model icon + short name aligned to starting rank (col 0)
      if (s.ranks[0] != null) {
        var ly0 = sy(s.ranks[0]);
        if (prov) {
          var lIco = makeSvgIcon(prov, 6, ly0 - 7, 14);
          if (lIco) gn.appendChild(lIco);
        }
        gn.appendChild(svgEl('text', {
          x: 24, y: ly0 + 3.5, 'text-anchor': 'start', fill: col,
          'font-size': 10.5, 'font-family': 'monospace', 'font-weight': 700,
          text: shortModelName(s.label).replace(/ \(1214\)$/, ''),
        }));
      }
      // Right-side model icon + short name aligned to final rank (last col)
      var lastRank = s.ranks[cols - 1];
      if (lastRank != null) {
        var ryN = sy(lastRank);
        var rxN = W - pad.right + 22;
        if (prov) {
          var rIco = makeSvgIcon(prov, rxN, ryN - 7, 14);
          if (rIco) gn.appendChild(rIco);
          rxN += 18;
        }
        gn.appendChild(svgEl('text', {
          x: rxN, y: ryN + 3.5, 'text-anchor': 'start', fill: col,
          'font-size': 10.5, 'font-family': 'monospace', 'font-weight': 700,
          text: shortModelName(s.label).replace(/ \(1214\)$/, ''),
        }));
      }
      groups[s.id] = { style: { set opacity(v) { gp.style.opacity = v; gn.style.opacity = v; } } };
      pathLayer.appendChild(gp);
      nodeLayer.appendChild(gn);
    });

    root.appendChild(el('div', { class: 'gfig-svg-wrap' }, svg));
    root.appendChild(detailBox);
    if (spec.caption) root.appendChild(el('p', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  /* --- 8. Interactive 7x7 Mini Go Rules Primer --- */
  function renderGoPrimer() {
    var root = el('div', { class: 'gfig' });
    var N = 7;
    var PCOLS = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];
    var stepIdx = 0;

    function cloneBoard(b) { return b.map(function (row) { return row.slice(); }); }
    function emptyBoard() { return Array.from({ length: N }, function () { return Array(N).fill(null); }); }
    function nbs(r, c) {
      var res = [];
      if (r > 0) res.push([r - 1, c]);
      if (r < N - 1) res.push([r + 1, c]);
      if (c > 0) res.push([r, c - 1]);
      if (c < N - 1) res.push([r, c + 1]);
      return res;
    }
    function groupInfo(board, r, c) {
      var col = board[r][c];
      var vis = {}, grp = [], libMap = {}, libs = [], q = [[r, c]];
      vis[r + ',' + c] = true;
      while (q.length) {
        var cur = q.shift();
        grp.push(cur);
        nbs(cur[0], cur[1]).forEach(function (nb) {
          var k = nb[0] + ',' + nb[1];
          var v = board[nb[0]][nb[1]];
          if (v === null) {
            if (!libMap[k]) { libMap[k] = true; libs.push(nb); }
          } else if (v === col && !vis[k]) {
            vis[k] = true;
            q.push(nb);
          }
        });
      }
      return { group: grp, libs: libs };
    }
    function ptName(r, c) { return PCOLS[c] + String(N - r); }

    // 5 self-contained interactive micro-lessons
    var lessons = [
      {
        tab: T('① 落子与“气”', '1. Stones & Liberties'),
        title: T('棋子下在交叉点上，相邻空点叫“气”', 'Stones sit on intersections; adjacent empty points are liberties'),
        desc: T(
          '黑先白后，棋子落在纵横线的交叉点上。一颗棋子上下左右紧邻的空交叉点就是它的“气”（Liberties）；相连的同色棋子组成一块棋，共享所有的气。',
          'Black plays first, placing stones on grid intersections. The empty orthogonally adjacent intersections around a stone are its liberties; orthogonally connected stones of the same color form a group and share liberties.'
        ),
        init: function () {
          var b = emptyBoard();
          b[3][3] = 'B'; // D4 center (4 libs)
          b[0][3] = 'W'; // D7 edge (3 libs)
          b[6][0] = 'B'; // A1 corner (2 libs)
          return {
            board: b, selected: [3, 3],
            msg: T(
              '点任意棋子或空点试试：中央 D4 有 4 气，边上 D7 有 3 气，角上 A1 只有 2 气。',
              'Click any stone or empty point: center D4 has 4 liberties, edge D7 has 3, and corner A1 has only 2.'
            ),
            tone: '',
          };
        },
        onClick: function (st, r, c) {
          if (!st.board[r][c]) {
            st.board[r][c] = 'B';
          }
          st.selected = [r, c];
          var gi = groupInfo(st.board, r, c);
          var who = st.board[r][c] === 'B' ? T('黑棋', 'Black') : T('白棋', 'White');
          st.msg = IS_EN
            ? ('Selected ' + ptName(r, c) + ' (' + who + ', ' + gi.group.length + ' stone' + (gi.group.length > 1 ? 's' : '') + '): teal rings mark its ' + gi.libs.length + ' libert' + (gi.libs.length === 1 ? 'y' : 'ies') + '.')
            : ('已选中 ' + ptName(r, c) + '（' + who + '，共 ' + gi.group.length + ' 子）：青色圆环标出了它的 ' + gi.libs.length + ' 口气。');
          st.tone = 'ok';
        },
        glossary: IS_EN ? [
          ['Intersection', 'A 9×9 board has 81 playable intersections (the board size used throughout this study).'],
          ['Liberty', 'An orthogonally adjacent empty point next to a stone; more liberties mean a safer group.'],
        ] : [
          ['交叉点', '9×9 棋盘共有 81 个可落子交叉点（本文实验尺寸）。'],
          ['气（Liberty）', '紧邻棋子上下左右的空点；气越多，棋块越安全。'],
        ],
      },
      {
        tab: T('② 提子与禁自杀', '2. Capture & Suicide'),
        title: T('封死最后一口气即可提子；自投罗网算非法', 'Fill the last liberty to capture; self-capture is illegal'),
        desc: T(
          '当对方一块棋只剩最后一口气（叫“打吃”），你落子把这口气堵上，对方气尽就会被立刻从棋盘上提走。反过来，如果落子后自己 0 气且没能提掉对方，就是“禁自杀”非法落子。',
          'When an opponent group is down to its last liberty (atari), playing there removes the group from the board. Conversely, playing a stone with zero liberties that captures nothing is an illegal suicide move.'
        ),
        init: function () {
          var b = emptyBoard();
          b[3][3] = 'W'; // D4
          b[2][3] = 'B'; // D5
          b[3][2] = 'B'; // C4
          b[3][4] = 'B'; // E4
          return {
            board: b, targets: [[4, 3]], solved: false,
            msg: T(
              '轮到黑棋：点一下高亮的 D3，堵死白子最后一口气，亲手提掉它！',
              'Black to play: click the highlighted D3 to fill White\'s last liberty and capture the stone.'
            ),
            tone: '',
          };
        },
        onClick: function (st, r, c) {
          if (st.solved) return;
          if (st.board[r][c]) return;
          var nb = cloneBoard(st.board);
          nb[r][c] = 'B';
          var captured = 0;
          nbs(r, c).forEach(function (p) {
            if (nb[p[0]][p[1]] === 'W') {
              var gi = groupInfo(nb, p[0], p[1]);
              if (gi.libs.length === 0) {
                captured += gi.group.length;
                gi.group.forEach(function (s) { nb[s[0]][s[1]] = null; });
              }
            }
          });
          if (captured > 0) {
            st.board = nb;
            st.targets = [];
            st.solved = true;
            st.last = [r, c];
            st.msg = IS_EN
              ? ('✓ Captured! Playing ' + ptName(r, c) + ' removes the White stone. Text-only LLMs often miscount liberties and drop entire groups.')
              : ('✓ 提子成功！黑棋落 ' + ptName(r, c) + ' 后白子气尽被提走。模型在纯文本里经常算错气数而白送棋子。');
            st.tone = 'ok';
          } else {
            st.msg = T(
              '这一步还没堵住白子的最后一口气，试试点青色提示圈所在的 D3！',
              'That move does not fill White\'s last liberty. Try the teal target at D3.'
            );
            st.tone = 'err';
          }
        },
        glossary: IS_EN ? [
          ['Capture', 'Filling the opponent group\'s final liberty removes the entire group from the board.'],
          ['No Suicide', 'A move leaving your own group with 0 liberties without capturing is rejected as illegal.'],
        ] : [
          ['提子（Capture）', '把对方棋块的最后一气堵死，整块提走计入战果。'],
          ['禁自杀', '落子后自己 0 气且未提掉对方，裁判直接判非法着法。'],
        ],
      },
      {
        tab: T('③ 眼与活棋', '3. Two Eyes & Life'),
        title: T('做出两只“真眼”，就永远杀不死', 'Two separate eyes make a group unconditionally alive'),
        desc: T(
          '被己方棋子完全围住的单个空点叫“眼”。只要一块棋拥有两只互不相连的真眼，对手无论往哪只眼里填子都是 0 气自杀，永远无法一口气堵死两口气，这就是“活棋”。',
          'A single empty point completely surrounded by your stones is an eye. If a group has two separate eyes, the opponent cannot play into either without committing suicide, so the group can never be captured.'
        ),
        init: function () {
          var b = emptyBoard();
          // Black living corner group with two eyes at A7 (0,0) and C7 (0,2)
          b[0][1] = 'B'; b[0][3] = 'B';
          b[1][0] = 'B'; b[1][1] = 'B'; b[1][2] = 'B'; b[1][3] = 'B';
          // White surrounding outside
          b[0][4] = 'W'; b[1][4] = 'W';
          b[2][0] = 'W'; b[2][1] = 'W'; b[2][2] = 'W'; b[2][3] = 'W'; b[2][4] = 'W';
          return {
            board: b, targets: [[0, 0], [0, 2]],
            msg: T(
              '现在你是白棋：试着往黑棋的两个眼位（A7 或 C7）里落子，看看会发生什么。',
              'You are White: try playing into either of Black\'s two eyes (A7 or C7) to see what happens.'
            ),
            tone: '',
          };
        },
        onClick: function (st, r, c) {
          if (st.board[r][c]) return;
          if ((r === 0 && c === 0) || (r === 0 && c === 2)) {
            var other = (r === 0 && c === 0) ? 'C7' : 'A7';
            st.msg = IS_EN
              ? ('✗ Blocked as illegal suicide! White at ' + ptName(r, c) + ' has 0 liberties while Black still has a liberty at ' + other + '. That is two-eye life.')
              : ('✗ 禁自杀被裁判拦下！白子填进 ' + ptName(r, c) + ' 后自己 0 气，但黑棋在 ' + other + ' 还有一口气，提不掉黑棋。这就是“两眼活棋”。');
            st.tone = 'err';
          } else {
            st.msg = T(
              '试试点击高亮的眼位 A7 或 C7，体验一下为什么白棋进不去。',
              'Try clicking one of the highlighted eye points (A7 or C7) to see why White cannot enter.'
            );
            st.tone = '';
          }
        },
        glossary: IS_EN ? [
          ['Life & Death', 'Reading whether a group can make two eyes is the sharpest tactical test in Go.'],
          ['Blunder', 'A single misread that turns a live group dead can cost 10–20 points on one move.'],
        ] : [
          ['死活（Life & Death）', '判断一块棋能否做出两只真眼，是围棋最考验算路的部分。'],
          ['恶手（Blunder）', '一步走错导致整块活棋变死棋，单步点损可达 10–20 目。'],
        ],
      },
      {
        tab: T('④ 计分与贴目', '4. Scoring & Komi'),
        title: T('围地盘算胜负，黑先下要给白棋“贴目”', 'Area scoring plus a 7.5-point komi for White'),
        desc: T(
          '双方都无处可下、连续停一手（Pass）即终局。面积计分下，每方得分为“己方活子 + 围住的空点”。因为黑棋先下占优势，9×9 规则规定终局给白棋补 7.5 目（贴目 Komi），多出半目即胜。',
          'The game ends after two consecutive passes. Under area scoring, each player scores their stones on the board plus surrounded empty points. Because Black moves first, White receives a 7.5-point komi on 9×9, preventing ties.'
        ),
        init: function () {
          var b = emptyBoard();
          // Clean 7x7 finished position: Black left 4 cols (28 pts), White right 3 cols (21 pts)
          for (var r = 0; r < N; r++) {
            b[r][3] = 'B';
            b[r][4] = 'W';
          }
          var terr = emptyBoard();
          for (var r2 = 0; r2 < N; r2++) {
            for (var c2 = 0; c2 < 3; c2++) terr[r2][c2] = 'B';
            for (var c3 = 5; c3 < N; c3++) terr[r2][c3] = 'W';
          }
          return {
            board: b, territory: terr,
            msg: T(
              '示例终局：黑棋 28 目（7 子 + 21 空），白棋 21 目（7 子 + 14 空）。若按 9×9 贴 7.5 目给白棋，白棋总分 28.5 > 28，白胜 0.5 目！',
              'Example endgame: Black has 28 pts (7 stones + 21 empty), White has 21 pts (7 + 14). With 7.5 komi, White reaches 28.5 > 28 and wins by 0.5 pts.'
            ),
            tone: 'ok',
          };
        },
        onClick: function (st) {
          st.msg = T(
            '面积计分下，只要黑棋比白棋多围不到 7.5 目，就是白棋获胜；“.5”的设计让围棋几乎不存在平局。',
            'Under area scoring with 7.5 komi, Black must outscore White by at least 8 points on the board; the half-point eliminates draws.'
          );
          st.tone = 'ok';
        },
        glossary: IS_EN ? [
          ['Area Scoring', 'Final score equals your stones on the board plus empty intersections you surround (Tromp-Taylor).'],
          ['Komi (7.5)', 'Standard 9×9 compensation for White moving second.'],
        ] : [
          ['面积计分', '终局按“己方棋子数 + 围住的空点数”算总分，规则最简洁无歧义。'],
          ['贴目（Komi 7.5）', '补偿白棋后手劣势的 7.5 目，也是 9×9 围棋的标准平衡值。'],
        ],
      },
      {
        tab: T('⑤ AI 引擎与点损', '5. Engines & Point Loss'),
        title: T('GNU Go 当陪练，超人类 KataGo 当裁判算“点损”', 'GNU Go as sparring partner; superhuman KataGo as judge'),
        desc: T(
          '本文会出现两台开源 AI 引擎，棋力相差一个时代：GNU Go 是 1999 年起的经典规则引擎（无神经网络，约人类业余 15 级以下），用来和模型对弈；KataGo 是当今最强的 AlphaZero 系神经网络引擎（远超人类职业九段），负责终局后逐手打分。',
          'Two open-source engines appear throughout this post: GNU Go (1999–2009), a classical rule-based engine with no neural network used as our sparring opponent, and KataGo, a superhuman AlphaZero-style engine used after each game to score every move.'
        ),
        init: function () {
          var b = emptyBoard();
          b[2][2] = 'B'; b[2][4] = 'W'; b[4][2] = 'W'; b[3][3] = 'B'; b[3][4] = 'W';
          return {
            board: b,
            candidates: [
              { r: 4, c: 3, label: '0.0', tone: 'good', desc: T('D3（KataGo 首选，点损 0.0 目）：紧贴作战要害，守住中央联系。', 'D3 (KataGo top choice, 0.0 pts loss): holds the vital center connection.') },
              { r: 4, c: 4, label: '1.5', tone: 'warn', desc: T('E3（普通着法，点损 1.5 目）：稍显保守，被白棋抢到先手。', 'E3 (ordinary move, 1.5 pts loss): slightly passive, handing initiative to White.') },
              { r: 0, c: 6, label: '8.2', tone: 'bad', desc: T('G7（严重恶手，点损 8.2 目）：脱离主战场随手一落，预期少赢 8.2 目！', 'G7 (blunder, 8.2 pts loss): ignores the main fight and drops 8.2 expected points.') },
            ],
            msg: T(
              '点棋盘上三个带数字的候选点（绿/黄/红），看看 KataGo 如何给每一步计算“点损（目）”。',
              'Click the three numbered circles (green/amber/red) to see how KataGo scores per-move point loss.'
            ),
            tone: '',
          };
        },
        onClick: function (st, r, c) {
          var hit = (st.candidates || []).find(function (x) { return x.r === r && x.c === c; });
          if (hit) {
            st.msg = hit.desc;
            st.tone = hit.tone === 'bad' ? 'err' : 'ok';
          } else {
            st.msg = T(
              '点绿（0.0）、黄（1.5）或红（8.2）三个候选圆圈，体验 KataGo 的逐手点损评分！',
              'Click the green (0.0), amber (1.5), or red (8.2) circle to inspect KataGo\'s per-move point loss.'
            );
            st.tone = '';
          }
        },
        glossary: IS_EN ? [
          ['GNU Go vs. KataGo', 'GNU Go is our classical baseline opponent (~0.86 pts/move); KataGo is our superhuman judge.'],
          ['Mean Point Loss', 'Average expected points lost per move relative to KataGo\'s top move: 0 is optimal, ~4.4 is random.'],
        ] : [
          ['GNU Go vs. KataGo', 'GNU Go 是基础老牌陪练（点损 ~0.86 目）；KataGo 是远超人类九段的裁判引擎。'],
          ['平均每手点损', '每步相比 KataGo 首选少赢的预期目数均值：0 目最佳，~4.4 目等于随机乱下。'],
        ],
      },
    ];

    var state = lessons[0].init();
    var stepBtns = [];
    var stepBar = el('div', { class: 'gp-steps' });
    var boardBox = el('div', { class: 'gp-board-box' });
    var titleEl = el('h4', { class: 'gp-title' });
    var descEl = el('p', { class: 'gp-desc' });
    var promptEl = el('div', { class: 'gp-prompt' });
    var glossEl = el('div', { class: 'gp-glossary' });

    function selectStep(i) {
      stepIdx = i;
      state = lessons[i].init();
      stepBtns.forEach(function (b, j) { b.classList.toggle('is-active', j === i); });
      draw();
    }

    lessons.forEach(function (ls, i) {
      var b = el('button', {
        type: 'button',
        class: 'gp-step-btn' + (i === 0 ? ' is-active' : ''),
        text: ls.tab,
        onClick: function () { selectStep(i); },
      });
      stepBtns.push(b);
      stepBar.appendChild(b);
    });

    function drawBoard() {
      var S = 236, pad = 27, step = (S - 2 * pad) / (N - 1);
      var svg = svgEl('svg', { viewBox: '0 0 ' + S + ' ' + S, class: 'gfig-svg' });

      // Territory shading (lesson 4)
      if (state.territory) {
        for (var tr = 0; tr < N; tr++) {
          for (var tc = 0; tc < N; tc++) {
            var tv = state.territory[tr][tc];
            if (!tv) continue;
            svg.appendChild(svgEl('rect', {
              x: pad + tc * step - step * 0.34,
              y: pad + tr * step - step * 0.34,
              width: step * 0.68, height: step * 0.68, rx: 4,
              fill: tv === 'B' ? 'rgba(26,31,36,0.22)' : 'rgba(255,255,255,0.55)',
            }));
          }
        }
      }

      // Grid lines & coordinates
      for (var i = 0; i < N; i++) {
        var pos = pad + i * step;
        svg.appendChild(svgEl('line', { x1: pad, y1: pos, x2: S - pad, y2: pos, stroke: '#5C421E', 'stroke-width': 1 }));
        svg.appendChild(svgEl('line', { x1: pos, y1: pad, x2: pos, y2: S - pad, stroke: '#5C421E', 'stroke-width': 1 }));
        svg.appendChild(svgEl('text', { x: pos, y: pad - 15, 'text-anchor': 'middle', fill: '#4A3415', 'font-size': 9, 'font-family': 'monospace', text: PCOLS[i] }));
        svg.appendChild(svgEl('text', { x: pad - 15, y: pos + 3, 'text-anchor': 'end', fill: '#4A3415', 'font-size': 9, 'font-family': 'monospace', text: String(N - i) }));
      }
      // Center star point
      svg.appendChild(svgEl('circle', { cx: pad + 3 * step, cy: pad + 3 * step, r: 2.4, fill: '#4A3415' }));

      // Highlight liberties for selected stone in lesson 1
      if (state.selected && state.board[state.selected[0]][state.selected[1]]) {
        var gi = groupInfo(state.board, state.selected[0], state.selected[1]);
        gi.libs.forEach(function (lb) {
          svg.appendChild(svgEl('circle', {
            cx: pad + lb[1] * step, cy: pad + lb[0] * step, r: step * 0.25,
            fill: 'rgba(40, 184, 148, 0.26)', stroke: '#1E9E7B', 'stroke-width': 1.8,
          }));
        });
      }

      // Interactive target hints (lessons 2 & 3)
      (state.targets || []).forEach(function (tg) {
        svg.appendChild(svgEl('circle', {
          cx: pad + tg[1] * step, cy: pad + tg[0] * step, r: step * 0.29,
          fill: 'rgba(40, 184, 148, 0.22)', stroke: '#1E9E7B', 'stroke-width': 1.8, 'stroke-dasharray': '3 2',
        }));
      });

      // Interactive KataGo candidate moves (lesson 5)
      (state.candidates || []).forEach(function (cd) {
        var cx = pad + cd.c * step, cy = pad + cd.r * step;
        var col = toneVar(cd.tone);
        svg.appendChild(svgEl('circle', {
          cx: cx, cy: cy, r: step * 0.42,
          fill: col, stroke: '#FFFFFF', 'stroke-width': 1.6, opacity: 0.94,
        }));
        svg.appendChild(svgEl('text', {
          x: cx, y: cy + 3.2, 'text-anchor': 'middle', fill: '#FFFFFF',
          'font-size': 8.5, 'font-family': 'monospace', 'font-weight': 700,
          text: cd.label,
        }));
      });

      // Stones
      for (var r = 0; r < N; r++) {
        for (var c = 0; c < N; c++) {
          var st = state.board[r][c];
          if (st) {
            var cx = pad + c * step, cy = pad + r * step, rad = step * 0.43;
            svg.appendChild(svgEl('circle', {
              cx: cx, cy: cy, r: rad,
              fill: st === 'B' ? '#1A1F24' : '#FAF8F3',
              stroke: st === 'B' ? '#0B0E11' : '#9C9486',
              'stroke-width': 1.1,
            }));
            if ((state.selected && state.selected[0] === r && state.selected[1] === c) ||
                (state.last && state.last[0] === r && state.last[1] === c)) {
              svg.appendChild(svgEl('circle', {
                cx: cx, cy: cy, r: rad * 0.4, fill: 'none',
                stroke: st === 'B' ? '#3FD0A6' : '#D2562B', 'stroke-width': 2,
              }));
            }
          }
          // Clickable hit target
          (function (rr, cc) {
            svg.appendChild(svgEl('circle', {
              cx: pad + cc * step, cy: pad + rr * step, r: step * 0.46,
              fill: 'transparent', style: { cursor: 'pointer' },
              onClick: function () {
                lessons[stepIdx].onClick(state, rr, cc);
                draw();
              },
            }));
          })(r, c);
        }
      }
      boardBox.innerHTML = '';
      boardBox.appendChild(svg);
    }

    function draw() {
      var ls = lessons[stepIdx];
      drawBoard();
      titleEl.textContent = ls.title;
      descEl.textContent = ls.desc;
      promptEl.className = 'gp-prompt' + (state.tone ? ' is-' + state.tone : '');
      promptEl.textContent = state.msg;
      glossEl.innerHTML = '';
      ls.glossary.forEach(function (pair) {
        glossEl.appendChild(el('div', { class: 'gp-term' }, [
          el('strong', { text: pair[0] + (IS_EN ? ': ' : '：') }),
          pair[1],
        ]));
      });
    }

    var nav = el('div', { class: 'gp-nav' }, [
      el('button', {
        type: 'button', class: 'gfig-btn', text: T('重置本步', 'Reset'),
        onClick: function () { state = lessons[stepIdx].init(); draw(); },
      }),
      el('div', { style: { display: 'flex', gap: '6px' } }, [
        el('button', {
          type: 'button', class: 'gfig-btn', text: T('← 上一步', '← Prev'),
          onClick: function () { selectStep((stepIdx + lessons.length - 1) % lessons.length); },
        }),
        el('button', {
          type: 'button', class: 'gfig-btn', text: T('下一步 →', 'Next →'),
          onClick: function () { selectStep((stepIdx + 1) % lessons.length); },
        }),
      ]),
    ]);

    root.appendChild(stepBar);
    root.appendChild(el('div', { class: 'gp-grid' }, [
      el('div', { class: 'gp-board-wrap' }, [boardBox, nav]),
      el('div', { class: 'gp-info' }, [titleEl, descEl, promptEl, glossEl]),
    ]));

    draw();
    return root;
  }

  /* --- Auto-decorate HTML data tables with provider icons --- */
  function decorateTables() {
    var cells = document.querySelectorAll('.post table tbody tr td:first-child');
    Array.prototype.forEach.call(cells, function (td) {
      if (td.getAttribute('data-iconized') || td.closest('.gfig')) return;
      var prov = detectProvider(td.textContent);
      if (!prov) return;
      td.setAttribute('data-iconized', '1');
      var wrap = el('span', { class: 'm-cell' });
      var ico = makeIconEl(prov, 'sm');
      if (ico) wrap.appendChild(ico);
      while (td.firstChild) wrap.appendChild(td.firstChild);
      td.appendChild(wrap);
    });
  }

  /* ============================================================
     0. PARADIGM OVERVIEW (AlphaGo vs 3 LLM Play Modes)
     ============================================================ */
  function renderParadigmOverview(spec) {
    var root = el('div', { class: 'gfig' });
    var wrap = el('div', { class: 'po-wrap' });

    // Top reference bar: AlphaGo (2016)
    var refFlow = el('div', { class: 'po-flow' }, [
      el('span', { class: 'po-node', text: T('棋盘', 'Board') }),
      el('span', { class: 'po-arr', text: '→' }),
      el('span', { class: 'po-node po-node--hi', text: T('策略/价值网', 'Policy + Value') }),
      el('span', { class: 'po-arr', text: '⇄' }),
      el('span', { class: 'po-node po-node--hi', text: T('MCTS 万级模拟', 'MCTS (10k+)') }),
      el('span', { class: 'po-arr', text: '→' }),
      el('span', { class: 'po-node', text: T('落子', 'Move') }),
    ]);

    var refDiff = el('p', { class: 'po-ref__diff' });
    refDiff.innerHTML = T(
      '<strong>与通用大模型的根本差异：</strong>AlphaGo 把“棋盘直觉网络”和“显式树搜索”焊死在一起；通用大模型默认既没有为棋盘特化的价值网，也没有外部前瞻搜索树，只能靠上下文窗口一步猜出坐标。',
      '<strong>Core gap vs. general LLMs:</strong> AlphaGo fuses specialized board intuition with explicit lookahead search. A bare LLM has neither a Go-trained value net nor an external search tree, predicting one move directly from context.'
    );

    var refBox = el('div', { class: 'po-ref' }, [
      el('div', {}, [
        el('div', { class: 'po-ref__head' }, [
          el('span', { class: 'po-badge po-badge--ref', text: T('参照系 · 2016', 'Reference · 2016') }),
          el('span', { class: 'po-ref__title', text: T('AlphaGo：专用神经直觉 + 显式树搜索', 'AlphaGo: Specialized Nets + Tree Search') }),
        ]),
        refFlow,
      ]),
      refDiff,
    ]);
    wrap.appendChild(refBox);

    wrap.appendChild(el('div', {
      class: 'po-divider',
      text: T('vs. 本实验：让通用大模型下 9×9 围棋的三种方式', 'vs. This study: three ways to put general LLMs on a 9×9 Go board'),
    }));

    // Mini SVG visualizers for each mode
    function miniTextSvg() {
      var s = svgEl('svg', { viewBox: '0 0 210 56', style: { width: '100%', height: '56px' } });
      s.appendChild(svgEl('rect', { x: 4, y: 4, width: 88, height: 48, rx: 5, fill: 'var(--gf-bg)', stroke: 'var(--gf-grid)' }));
      var lines = ['5 . . X O .', '4 . X O . .', '3 . . . X .', 'hist: E5 D4...'];
      lines.forEach(function (ln, idx) {
        s.appendChild(svgEl('text', {
          x: 11, y: 16 + idx * 10.5, fill: idx === 3 ? 'var(--gf-muted)' : 'var(--gf-ink)',
          'font-size': 8.2, 'font-family': 'ui-monospace, monospace', text: ln,
        }));
      });
      s.appendChild(svgEl('text', { x: 102, y: 31, fill: 'var(--gf-muted)', 'font-size': 11, 'font-weight': 700, text: '→' }));
      s.appendChild(svgEl('rect', { x: 118, y: 8, width: 88, height: 40, rx: 5, fill: 'rgba(59,130,246,0.10)', stroke: '#3B82F6', 'stroke-width': 1.2 }));
      s.appendChild(svgEl('text', { x: 162, y: 24, 'text-anchor': 'middle', fill: 'var(--gf-ink)', 'font-size': 8.8, 'font-weight': 700, text: T('CoT 文字推演', 'Text CoT') }));
      s.appendChild(svgEl('text', { x: 162, y: 38, 'text-anchor': 'middle', fill: '#3B82F6', 'font-size': 8.5, 'font-family': 'ui-monospace, monospace', text: 'move: D5' }));
      return s;
    }

    function miniVisionSvg() {
      var s = svgEl('svg', { viewBox: '0 0 210 56', style: { width: '100%', height: '56px' } });
      // Mini wooden board
      s.appendChild(svgEl('rect', { x: 14, y: 4, width: 48, height: 48, rx: 4, fill: '#E0B973', stroke: '#8C6730', 'stroke-width': 1 }));
      for (var i = 0; i < 5; i++) {
        var p = 21 + i * 8.5;
        var q = 11 + i * 8.5;
        s.appendChild(svgEl('line', { x1: 21, y1: q, x2: 55, y2: q, stroke: '#6B4E23', 'stroke-width': 0.7 }));
        s.appendChild(svgEl('line', { x1: p, y1: 11, x2: p, y2: 45, stroke: '#6B4E23', 'stroke-width': 0.7 }));
      }
      [[29.5, 19.5, '#1A1F24'], [38, 28, '#FFFFFF'], [38, 19.5, '#1A1F24'], [29.5, 36.5, '#FFFFFF'], [46.5, 28, '#1A1F24']].forEach(function (st) {
        s.appendChild(svgEl('circle', { cx: st[0], cy: st[1], r: 3.4, fill: st[2], stroke: '#1A1F24', 'stroke-width': 0.6 }));
      });
      s.appendChild(svgEl('text', { x: 70, y: 23, fill: '#D97706', 'font-size': 7.8, 'font-family': 'ui-monospace, monospace', 'font-weight': 700, text: '404px PNG' }));
      s.appendChild(svgEl('text', { x: 70, y: 36, fill: 'var(--gf-muted)', 'font-size': 7.5, text: T('无文字历史', 'No move text') }));
      s.appendChild(svgEl('text', { x: 128, y: 31, fill: 'var(--gf-muted)', 'font-size': 11, 'font-weight': 700, text: '→' }));
      s.appendChild(svgEl('rect', { x: 142, y: 10, width: 64, height: 36, rx: 5, fill: 'rgba(217,119,6,0.10)', stroke: '#D97706', 'stroke-width': 1.2 }));
      s.appendChild(svgEl('text', { x: 174, y: 25, 'text-anchor': 'middle', fill: 'var(--gf-ink)', 'font-size': 8.5, 'font-weight': 700, text: T('空间直觉', '2D Vision') }));
      s.appendChild(svgEl('text', { x: 174, y: 38, 'text-anchor': 'middle', fill: '#D97706', 'font-size': 8.2, 'font-family': 'ui-monospace, monospace', text: 'move: E4' }));
      return s;
    }

    function miniCodeSvg() {
      var s = svgEl('svg', { viewBox: '0 0 210 56', style: { width: '100%', height: '56px' } });
      s.appendChild(svgEl('rect', { x: 4, y: 5, width: 92, height: 46, rx: 5, fill: '#181C22', stroke: 'var(--gf-grid)' }));
      s.appendChild(svgEl('text', { x: 10, y: 18, fill: '#34D399', 'font-size': 7.8, 'font-family': 'ui-monospace, monospace', text: '$ g++ -O3 bot.cpp' }));
      s.appendChild(svgEl('text', { x: 10, y: 30, fill: '#E5E7EB', 'font-size': 7.6, 'font-family': 'ui-monospace, monospace', text: 'MCTS + RAVE' }));
      s.appendChild(svgEl('text', { x: 10, y: 42, fill: '#9CA3AF', 'font-size': 7.4, 'font-family': 'ui-monospace, monospace', text: 'self-play & profile' }));
      s.appendChild(svgEl('text', { x: 103, y: 31, fill: 'var(--gf-muted)', 'font-size': 11, 'font-weight': 700, text: '→' }));
      s.appendChild(svgEl('rect', { x: 118, y: 8, width: 88, height: 40, rx: 5, fill: 'rgba(40,184,148,0.12)', stroke: '#28B894', 'stroke-width': 1.2 }));
      s.appendChild(svgEl('text', { x: 162, y: 24, 'text-anchor': 'middle', fill: 'var(--gf-ink)', 'font-size': 8.5, 'font-weight': 700, text: T('自造独立引擎', 'Built Engine') }));
      s.appendChild(svgEl('text', { x: 162, y: 38, 'text-anchor': 'middle', fill: 'var(--gf-good)', 'font-size': 7.5, 'font-family': 'ui-monospace, monospace', text: '1s/mv · 1717 Elo' }));
      return s;
    }

    var modes = [
      {
        cls: 'text',
        badge: T('路径 ① · 纯文本', 'Mode 1 · Text'),
        title: T('文本下棋（Text-Only）', 'Text-Only Play'),
        svg: miniTextSvg(),
        rows: [
          [T('输入', 'Input'), T('ASCII 字符棋盘 + 完整着法历史', 'ASCII board + full move history')],
          [T('机制', 'How'), T('纯语言长思考推演，无外部搜索', 'Pure language CoT, no external search')],
          [T('胜负手', 'Key knob'), T('思考档位（low vs. high）与真实 token 预算', 'Thinking level (low vs. high) & real tokens')],
        ],
        peak: T('最高：1.59 点损（3–1 胜 GNU Go）', 'Peak: 1.59 loss (3–1 vs GNU Go)'),
        href: '#chapter-2',
        jump: T('→ 第 2 节', '→ Sec 2'),
      },
      {
        cls: 'vision',
        badge: T('路径 ② · 纯视觉', 'Mode 2 · Vision'),
        title: T('视觉下棋（Pure Vision）', 'Pure-Vision Play'),
        svg: miniVisionSvg(),
        rows: [
          [T('输入', 'Input'), T('仅单张 404×404 棋盘截图，撤掉文字历史', 'Single 404×404 board PNG, no move history')],
          [T('机制', 'How'), T('端到端二维视觉读盘，切断文本重建捷径', 'End-to-end 2D perception, zero text shortcuts')],
          [T('胜负手', 'Key knob'), T('真视觉直觉 vs. 依赖文字历史的伪视觉', 'True visual reading vs. text-history reliance')],
        ],
        peak: T('最高：1.98 点损（较文本降损 60%）', 'Peak: 1.98 loss (−60% vs text)'),
        href: '#chapter-3',
        jump: T('→ 第 3 节', '→ Sec 3'),
      },
      {
        cls: 'code',
        badge: T('路径 ③ · 代码工程', 'Mode 3 · Code'),
        title: T('代码与造引擎（Agent）', 'Code & Engine Build'),
        svg: miniCodeSvg(),
        rows: [
          [T('输入', 'Input'), T('离线 Linux 沙箱 + 编译器 + 限时预算', 'Offline Linux sandbox + compiler + clock')],
          [T('机制', 'How'), T('先写脚本算一步，再 30 分钟从零造 C++ 引擎', 'Scripted play → 30-min standalone C++ MCTS')],
          [T('胜负手', 'Key knob'), T('正确性守护 + 自弈剖析的工程闭环', 'Correctness + self-play profiling loop')],
        ],
        peak: T('最高：1717 Elo（16–0 夺冠，胜 15 级）', 'Peak: 1717 Elo (16–0, beats 15k)'),
        href: '#chapter-4',
        jump: T('→ 第 4 节', '→ Sec 4'),
      },
    ];

    var grid = el('div', { class: 'po-grid' });
    modes.forEach(function (m) {
      var ul = el('ul', { class: 'po-kv' });
      m.rows.forEach(function (r) {
        var li = el('li');
        li.appendChild(el('strong', { text: r[0] + (IS_EN ? ': ' : '：') }));
        li.appendChild(document.createTextNode(r[1]));
        ul.appendChild(li);
      });
      var card = el('div', { class: 'po-card po-card--' + m.cls }, [
        el('div', { class: 'po-card__top' }, [
          el('span', { class: 'po-badge po-badge--' + m.cls, text: m.badge }),
        ]),
        el('h4', { class: 'po-card__title', text: m.title }),
        el('div', { class: 'po-mini' }, [m.svg]),
        ul,
        el('div', { class: 'po-card__foot' }, [
          el('span', { class: 'po-peak', text: m.peak }),
          el('a', { class: 'po-jump', href: m.href, text: m.jump }),
        ]),
      ]);
      grid.appendChild(card);
    });
    wrap.appendChild(grid);
    root.appendChild(wrap);
    if (spec.caption) root.appendChild(el('div', { class: 'gfig-cap', text: spec.caption }));
    return root;
  }

  var RENDERERS = {
    'paradigm-overview': renderParadigmOverview,
    ruler: renderRuler,
    divergence: renderDivergence,
    trace: renderTrace,
    slope: renderSlope,
    'board-replay': renderBoardReplay,
    'elo-matrix': renderEloMatrix,
    bump: renderBump,
    'go-primer': renderGoPrimer,
  };

  function hydrate() {
    var nodes = document.querySelectorAll('.goban-fig');
    Array.prototype.forEach.call(nodes, function (host) {
      if (host.getAttribute('data-hydrated')) return;
      var sc = host.querySelector('script[type="application/json"]');
      if (!sc) return;
      try {
        var spec = JSON.parse(sc.textContent);
        var fn = RENDERERS[spec.type];
        if (!fn) return;
        host.setAttribute('data-hydrated', '1');
        host.appendChild(fn(spec));
      } catch (e) {
        console.error('goban-fig render failed:', e);
      }
    });
    decorateTables();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hydrate);
  else hydrate();
})();
