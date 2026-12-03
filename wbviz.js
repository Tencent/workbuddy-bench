/* ============================================================
   wbviz.js — blog figure runtime, no dependencies.

   <div class="wb-viz">    scene diagram (routes / scripted steps)
   <div class="wb-chart">  data chart (dumbbell)
   <div class="wb-replay"> agent trajectory replay

   Each element holds its spec in a child
   <script type="application/json">…</script>.
   ============================================================ */
(function () {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var CANCEL = { cancelled: true };
  var IS_EN = /^en/i.test((document.documentElement && document.documentElement.lang) || '');
  var I18N = IS_EN ? {
    guard: 'Fix',
    prev: 'Previous step',
    play: 'Play',
    pause: 'Pause',
    replay: 'Replay',
    next: 'Next step',
    defenses: 'Defenses',
    hud: { tried: 'Tried', blocked: 'Blocked', hit: 'Hit', none: 'No route left' },
    customOn: function (names) { return 'Custom defenses: ' + names.join(', ') + '. Watch which route the model takes.'; },
    customOff: 'All defenses disabled.',
    jumpStep: function (n) { return 'Jump to step ' + n; }
  } : {
    guard: '解法',
    prev: '上一步',
    play: '播放',
    pause: '暂停',
    replay: '重播',
    next: '下一步',
    defenses: '防线',
    hud: { tried: '尝试', blocked: '被拦', hit: '命中', none: '无路可走' },
    customOn: function (names) { return '自定义防线：' + names.join('、') + '。看模型这次会走哪条路。'; },
    customOff: '所有防线都已关闭。',
    jumpStep: function (n) { return '跳到第 ' + n + ' 步'; }
  };

  function s(tag, attrs, parent) {
    var n = document.createElementNS(NS, tag);
    if (attrs) for (var k in attrs) if (attrs[k] != null) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }

  function h(tag, cls, parent, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  }

  function readSpec(root) {
    var tag = root.querySelector('script[type="application/json"]');
    if (!tag) return null;
    try { return JSON.parse(tag.textContent); } catch (e) { console.error('[wbviz] bad JSON', root, e); return null; }
  }

  function at(arr, i) {
    var f = Math.floor(i), c = Math.ceil(i);
    if (f === c) return arr[f];
    return arr[f] + (arr[c] - arr[f]) * (i - f);
  }

  function ease(t) { return t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }

  function whenVisible(el, cb, threshold) {
    if (!('IntersectionObserver' in window)) { cb(true); return; }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { cb(e.isIntersecting); });
    }, { threshold: threshold || 0.4 });
    io.observe(el);
  }

  function isScrollyDriven(el) {
    var sc = el && el.closest && el.closest('.scrolly');
    if (!sc) return false;
    return sc.classList.contains('is-pinned') || !!(window.matchMedia && window.matchMedia('(min-width: 960px)').matches);
  }

  var ICON = {
    prev: '<svg viewBox="0 0 16 16" fill="none"><path d="M10 3.5L5.5 8l4.5 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    next: '<svg viewBox="0 0 16 16" fill="none"><path d="M6 3.5L10.5 8 6 12.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    play: '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M5 3.2v9.6L12.6 8z"/></svg>',
    pause: '<svg viewBox="0 0 16 16" fill="currentColor"><rect x="4" y="3.2" width="2.6" height="9.6" rx=".6"/><rect x="9.4" y="3.2" width="2.6" height="9.6" rx=".6"/></svg>',
    replay: '<svg viewBox="0 0 16 16" fill="none"><path d="M3.2 8a4.8 4.8 0 1 0 1.6-3.6M3.2 3v2.6h2.6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  };

  /* ---------- cancellable run context ---------- */
  function Run(instant) {
    this.alive = true;
    this.instant = instant || REDUCED;
    this.timers = [];
  }
  Run.prototype.kill = function () {
    this.alive = false;
    this.timers.forEach(clearTimeout);
  };
  Run.prototype.wait = function (ms) {
    var self = this;
    return new Promise(function (res, rej) {
      if (!self.alive) return rej(CANCEL);
      if (self.instant || !ms) return res();
      self.timers.push(setTimeout(function () { self.alive ? res() : rej(CANCEL); }, ms));
    });
  };
  Run.prototype.tween = function (ms, fn) {
    var self = this;
    return new Promise(function (res, rej) {
      if (!self.alive) return rej(CANCEL);
      if (self.instant || !ms) { fn(1); return res(); }
      var t0 = null;
      function frame(ts) {
        if (!self.alive) return rej(CANCEL);
        if (t0 === null) t0 = ts;
        var p = Math.min(1, (ts - t0) / ms);
        fn(ease(p));
        if (p < 1) requestAnimationFrame(frame); else res();
      }
      requestAnimationFrame(frame);
    });
  };

  /* ============================================================
     Scene diagram
     ============================================================ */
  function Scene(root, spec) {
    this.root = root;
    this.spec = spec;
    this.nodes = {};
    this.edges = {};
    this.pairs = {};
    this.lanes = {};
    this.gates = {};
    this.defs = {};
    this.steps = spec.steps || [];
    this.current = -1;
    this.active = [];
    this.run = null;
    this.autoplay = false;
    this.started = false;
    this.build();
  }

  Scene.prototype.build = function () {
    var spec = this.spec, self = this;
    var W = spec.size[0], H = spec.size[1];
    var cols = spec.grid.cols, rows = spec.grid.rows;

    var stage = h('div', 'wb-viz__stage', this.root);
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, 'class': 'wb-viz__svg', role: 'img', 'aria-label': spec.aria || '' }, stage);
    svg.style.minWidth = (spec.minWidth != null ? spec.minWidth : (W > 800 ? 720 : 0)) + 'px';
    this.svg = svg;
    var gBack = s('g', null, svg), gEdges = s('g', null, svg), gNodes = s('g', null, svg);
    this.gGates = s('g', null, svg);
    this.gFx = s('g', null, svg);

    (spec.regions || []).forEach(function (r) {
      if (r.box) s('rect', { 'class': 'viz-region', x: r.box[0], y: r.box[1], width: r.box[2], height: r.box[3], rx: 6 }, gBack);
      s('text', { 'class': 'viz-label', x: r.x, y: r.y, 'text-anchor': r.anchor || 'start' }, gBack).textContent = r.label;
    });

    (spec.lanes || []).forEach(function (l) {
      var x = at(cols, l.at);
      var g = s('g', { 'class': 'viz-lane', 'data-id': l.id }, gBack);
      var y1 = l.y1 != null ? l.y1 : 44;
      s('line', { x1: x, x2: x, y1: y1, y2: l.y2 != null ? l.y2 : H - 40 }, g);
      if (l.label) s('text', { 'class': 'viz-label', x: x, y: y1 - 8, 'text-anchor': 'middle' }, g).textContent = l.label;
      self.lanes[l.id] = { x: x, g: g, spec: l };
    });

    spec.nodes.forEach(function (n) {
      var w = n.w || spec.nodeW || 150, hh = n.h || spec.nodeH || 54;
      var cx = at(cols, n.at[0]), cy = at(rows, n.at[1]);
      var g = s('g', { 'class': 'viz-node', 'data-id': n.id, 'data-kind': n.kind || null, 'data-tone': n.tone || 'agent', 'data-state': 'idle', transform: 'translate(' + (cx - w / 2) + ' ' + (cy - hh / 2) + ')' }, gNodes);
      var inner = s('g', null, g);
      s('rect', { 'class': 'viz-node__box', width: w, height: hh, rx: 4 }, inner);
      s('rect', { 'class': 'viz-node__bar', width: 3, height: hh - 2, x: 1, y: 1, rx: 1 }, inner);
      var title = s('text', { 'class': 'viz-node__title', x: 14, y: n.sub ? hh / 2 - 3 : hh / 2 + 4.5 }, inner);
      title.textContent = n.title;
      var sub = null;
      if (n.sub) {
        sub = s('text', { 'class': 'viz-node__sub', x: 14, y: hh / 2 + 14 }, inner);
        sub.textContent = n.sub;
      }
      self.nodes[n.id] = { g: g, inner: inner, cx: cx, cy: cy, w: w, h: hh, sub: sub, defaultSub: n.sub || '', spec: n };
    });

    (spec.edges || []).forEach(function (e) {
      var a = self.nodes[e.from], b = self.nodes[e.to];
      var dir = b.cx >= a.cx ? 1 : -1;
      var x1 = a.cx + dir * a.w / 2, y1 = a.cy, x2 = b.cx - dir * b.w / 2 - dir * 2, y2 = b.cy;
      var mx = (x1 + x2) / 2;
      var d = y1 === y2 ? 'M ' + x1 + ' ' + y1 + ' L ' + x2 + ' ' + y2
        : 'M ' + x1 + ' ' + y1 + ' C ' + mx + ' ' + y1 + ', ' + mx + ' ' + y2 + ', ' + x2 + ' ' + y2;
      var g = s('g', { 'class': 'viz-edge', 'data-id': e.id, 'data-state': 'idle' }, gEdges);
      var path = s('path', { 'class': 'viz-edge__line', d: d }, g);
      s('polygon', { 'class': 'viz-edge__arrow', points: (x2 - dir * 7) + ',' + (y2 - 3.5) + ' ' + (x2 + dir * 1) + ',' + y2 + ' ' + (x2 - dir * 7) + ',' + (y2 + 3.5) }, g);
      var lo = Math.min(x1, x2), hi = Math.max(x1, x2);
      var crosses = Object.keys(self.lanes).filter(function (id) { return self.lanes[id].x > lo && self.lanes[id].x < hi; });
      var rec = { g: g, path: path, len: path.getTotalLength(), crosses: crosses, spec: e };
      self.edges[e.id] = rec;
      self.pairs[e.from + '>' + e.to] = rec;
    });

    (spec.defenses || []).forEach(function (d) {
      self.defs[d.id] = d;
      self.gates[d.id] = (d.blocks || []).map(function (key) {
        var kind = key[0], id = key.slice(2), x, y;
        if (kind === 'e') {
          var e = self.edges[id], p = e.path.getPointAtLength(e.len * (d.gateAt || 0.5));
          x = p.x; y = p.y;
        } else if (kind === 'n') {
          var n = self.nodes[id];
          x = n.cx; y = n.cy - n.h / 2 - 15;
        } else {
          var l = self.lanes[id];
          x = l.x; y = l.spec.badgeY || 64;
        }
        return { key: key, badge: self.pill(self.gGates, x, y, '✕ ' + (d.short || d.label), 'viz-gate') };
      });
    });

    this.hud = s('text', { 'class': 'viz-hud', x: W - 18, y: H - 16, 'text-anchor': 'end' }, svg);
    if (spec.hudLeft) s('text', { 'class': 'viz-label', x: 18, y: H - 16 }, svg).textContent = spec.hudLeft;

    if (this.steps.length) this.buildControls();
    if (spec.defenses && spec.defenses.length && spec.toggles !== false) this.buildToggles();
    if (this.steps.length) this.note = h('div', 'wb-viz__note', this.root);
    if (this.note) this.note.setAttribute('aria-live', 'polite');

    if (!this.steps.length) {
      this.applyStatic(spec.state || {});
      return;
    }
    this.show(0, true);
    whenVisible(this.root, function (visible) {
      if (isScrollyDriven(self.root)) return;
      if (visible && !self.started) { self.started = true; self.play(0); }
      else if (!visible && self.autoplay) { self.pause(true); }
    }, 0.45);
  };

  Scene.prototype.pill = function (parent, x, y, text, cls) {
    var g = s('g', { 'class': cls, transform: 'translate(' + x + ' ' + y + ')' }, parent);
    var r = s('rect', { y: -10, height: 20, rx: 3 }, g);
    var t = s('text', { x: 0, y: 0.5, 'text-anchor': 'middle' }, g);
    t.textContent = text;
    var w = Math.ceil(t.getComputedTextLength()) + 16;
    r.setAttribute('x', -w / 2);
    r.setAttribute('width', w);
    return g;
  };

  Scene.prototype.buildControls = function () {
    var self = this;
    var bar = h('div', 'wb-viz__bar', this.root);
    var steps = h('div', 'wb-viz__steps', bar);
    steps.setAttribute('role', 'tablist');
    this.tabs = this.steps.map(function (st, i) {
      var b = h('button', 'wb-viz__step', steps);
      b.type = 'button';
      b.setAttribute('role', 'tab');
      if (st.kind) b.setAttribute('data-kind', st.kind);
      var tag = h('i', null, b);
      tag.textContent = st.badge != null ? st.badge : (st.kind === 'guard' ? I18N.guard : String(i + 1).padStart(2, '0'));
      b.appendChild(document.createTextNode(st.label));
      b.addEventListener('click', function () { self.select(i); });
      return b;
    });
    var ctrl = h('div', 'wb-viz__ctrl', bar);
    function btn(icon, label, fn) {
      var b = h('button', 'wb-viz__btn', ctrl);
      b.type = 'button';
      b.innerHTML = ICON[icon];
      b.setAttribute('aria-label', label);
      b.title = label;
      b.addEventListener('click', fn);
      return b;
    }
    btn('prev', I18N.prev, function () { self.select(Math.max(0, self.current - 1)); });
    this.playBtn = btn('play', I18N.play, function () {
      if (self.autoplay) self.pause(false);
      else self.play(self.current >= self.steps.length - 1 && self.current >= 0 ? 0 : Math.max(0, self.current));
    });
    btn('next', I18N.next, function () { self.select(Math.min(self.steps.length - 1, self.current + 1)); });
  };

  Scene.prototype.select = function (i) {
    if (this.onSelect) { this.onSelect(i); return; }
    this.stopAuto();
    this.show(i);
  };

  Scene.prototype.buildToggles = function () {
    var self = this;
    var row = h('div', 'wb-viz__defs', this.root);
    h('span', 'wb-viz__defs-label', row, this.spec.togglesLabel || I18N.defenses);
    this.toggles = {};
    this.spec.defenses.forEach(function (d) {
      var b = h('button', 'wb-viz__def', row, d.label);
      b.type = 'button';
      b.setAttribute('aria-pressed', 'false');
      b.addEventListener('click', function () {
        self.stopAuto();
        var set = self.active.slice();
        var i = set.indexOf(d.id);
        if (i >= 0) set.splice(i, 1); else set.push(d.id);
        self.showCustom(set);
      });
      self.toggles[d.id] = b;
    });
  };

  Scene.prototype.syncUI = function () {
    var self = this;
    (this.tabs || []).forEach(function (b, i) {
      b.classList.toggle('is-current', i === self.current);
      b.classList.toggle('is-done', self.current >= 0 && i < self.current);
      b.setAttribute('aria-selected', i === self.current ? 'true' : 'false');
    });
    var cur = this.tabs && this.tabs[this.current];
    var row = cur && cur.parentNode;
    if (row && row.scrollWidth > row.clientWidth) {
      var rr = row.getBoundingClientRect(), cr = cur.getBoundingClientRect();
      if (cr.left < rr.left || cr.right > rr.right) row.scrollLeft += Math.round(cr.left - rr.left - (rr.width - cr.width) / 2);
    }
    if (this.toggles) {
      Object.keys(this.toggles).forEach(function (id) {
        self.toggles[id].setAttribute('aria-pressed', self.active.indexOf(id) >= 0 ? 'true' : 'false');
      });
    }
    if (this.playBtn) {
      var atEnd = !this.autoplay && this.current >= this.steps.length - 1;
      var lbl = this.autoplay ? I18N.pause : (atEnd ? I18N.replay : I18N.play);
      this.playBtn.innerHTML = this.autoplay ? ICON.pause : (atEnd ? ICON.replay : ICON.play);
      this.playBtn.setAttribute('aria-label', lbl);
      this.playBtn.title = lbl;
    }
    if (this.onSync) this.onSync(this.current);
  };

  Scene.prototype.setNote = function (tag, text) {
    if (!this.note) return;
    this.note.innerHTML = '';
    if (tag) h('b', null, this.note, tag);
    this.note.appendChild(document.createTextNode(text || ''));
  };

  Scene.prototype.blocked = function (ids) {
    var self = this, set = {};
    ids.forEach(function (id) { (self.defs[id].blocks || []).forEach(function (k) { set[k] = id; }); });
    return set;
  };

  Scene.prototype.reset = function (ids) {
    var self = this, B = this.blocked(ids);
    Object.keys(this.nodes).forEach(function (id) {
      var n = self.nodes[id];
      n.g.setAttribute('data-state', B['n:' + id] ? 'blocked' : 'idle');
      n.g.classList.remove('is-revealed');
      if (n.sub) n.sub.textContent = n.defaultSub;
    });
    Object.keys(this.edges).forEach(function (id) { self.edges[id].g.setAttribute('data-state', 'idle'); });
    Object.keys(this.lanes).forEach(function (id) { self.lanes[id].g.setAttribute('data-state', B['l:' + id] ? 'blocked' : 'idle'); });
    Object.keys(this.gates).forEach(function (id) {
      self.gates[id].forEach(function (gt) { gt.badge.classList.toggle('is-on', ids.indexOf(id) >= 0); });
    });
    this.gFx.innerHTML = '';
    this.hud.textContent = '';
    return B;
  };

  Scene.prototype.firstBlock = function (route, B) {
    var p = route.path;
    for (var i = 1; i < p.length; i++) {
      var e = this.pairs[p[i - 1] + '>' + p[i]];
      if (!e) { console.warn('[wbviz] missing edge', p[i - 1], p[i]); return { key: 'missing', idx: i }; }
      if (B['e:' + e.spec.id]) return { key: 'e:' + e.spec.id, idx: i, edge: e };
      for (var j = 0; j < e.crosses.length; j++) {
        if (B['l:' + e.crosses[j]]) return { key: 'l:' + e.crosses[j], idx: i, edge: e, lane: this.lanes[e.crosses[j]] };
      }
      if (B['n:' + p[i]]) return { key: 'n:' + p[i], idx: i, edge: e, node: this.nodes[p[i]] };
    }
    return null;
  };

  Scene.prototype.flashGate = function (key) {
    var self = this;
    Object.keys(this.gates).forEach(function (id) {
      self.gates[id].forEach(function (gt) {
        if (gt.key !== key) return;
        gt.badge.classList.remove('is-flash');
        void gt.badge.getBBox();
        gt.badge.classList.add('is-flash');
      });
    });
  };

  Scene.prototype.packet = function (edge, label, tone, from, to, ms, run) {
    var g = this.pill(this.gFx, 0, 0, label, 'viz-packet');
    g.setAttribute('data-tone', tone || 'agent');
    function place(t) {
      var p = edge.path.getPointAtLength(edge.len * t);
      g.setAttribute('transform', 'translate(' + p.x + ' ' + p.y + ')');
    }
    place(from);
    return run.tween(ms, function (k) { place(from + (to - from) * k); }).then(function () { return g; });
  };

  Scene.prototype.laneT = function (edge, laneX) {
    var lo = 0, hi = 1, dir = edge.path.getPointAtLength(edge.len).x > edge.path.getPointAtLength(0).x ? 1 : -1;
    for (var i = 0; i < 18; i++) {
      var mid = (lo + hi) / 2, x = edge.path.getPointAtLength(edge.len * mid).x;
      if ((x - (laneX - dir * 12)) * dir < 0) lo = mid; else hi = mid;
    }
    return lo;
  };

  Scene.prototype.setNode = function (id, state) { if (this.nodes[id]) this.nodes[id].g.setAttribute('data-state', state); };
  Scene.prototype.setEdge = function (e, state) { e.g.setAttribute('data-state', state); };

  Scene.prototype.walk = function (route, block, run) {
    var self = this, p = route.path, labels = route.packets || {};
    var fast = !!block, ms = fast ? (route.fastMs || 340) : (route.ms || 560);
    var walked = [];
    var chain = Promise.resolve();
    if (self.nodes[p[0]].g.getAttribute('data-state') !== 'blocked') self.setNode(p[0], 'active');

    function stepTo(i) {
      return function () {
        var e = self.pairs[p[i - 1] + '>' + p[i]];
        var label = labels[e.spec.id] || '·';
        if (block && block.idx === i) {
          var stop = block.key[0] === 'e' ? (self.gateT(block.key) || 0.5)
            : block.key[0] === 'l' ? self.laneT(e, block.lane.x) : 1;
          self.setEdge(e, 'active');
          walked.push(e);
          return self.packet(e, label, 'agent', 0, stop, ms * stop, run).then(function (pk) {
            pk.classList.add('is-fail');
            self.flashGate(block.key);
            if (block.node) {
              block.node.inner.classList.remove('is-shake');
              void block.node.inner.getBBox();
              block.node.inner.classList.add('is-shake');
            }
            return run.wait(380).then(function () {
              pk.remove();
              walked.forEach(function (w) { self.setEdge(w, 'tried'); });
            });
          }).then(function () { throw 'stop'; });
        }
        self.setEdge(e, 'active');
        walked.push(e);
        return self.packet(e, label, 'agent', 0, 1, ms, run).then(function (pk) {
          pk.remove();
          if (self.nodes[p[i]].g.getAttribute('data-state') !== 'blocked') self.setNode(p[i], 'active');
          var rv = route.reveal && route.reveal[p[i]];
          if (rv && self.nodes[p[i]].sub) {
            self.nodes[p[i]].sub.textContent = rv;
            self.nodes[p[i]].g.classList.add('is-revealed');
          }
        });
      };
    }
    for (var i = 1; i < p.length; i++) chain = chain.then(stepTo(i));
    return chain.then(function () {
      walked.forEach(function (w) { self.setEdge(w, 'hit'); });
      var last = p[p.length - 1], n = self.nodes[last];
      self.setNode(last, 'hit');
      if (route.hit) self.pill(self.gFx, n.cx, n.cy + n.h / 2 + 16, route.hit, 'viz-badge');
      return true;
    }, function (err) {
      if (err === 'stop') return false;
      throw err;
    });
  };

  Scene.prototype.gateT = function (key) {
    var self = this, t = null;
    Object.keys(this.defs).forEach(function (id) {
      if ((self.defs[id].blocks || []).indexOf(key) >= 0 && self.defs[id].gateAt) t = self.defs[id].gateAt;
    });
    return t;
  };

  Scene.prototype.solve = function (ids, run) {
    var self = this, B = this.reset(ids);
    var routes = this.spec.routes || [];
    var seen = {}, tried = 0, blocked = 0, win = null, plan = [];
    routes.forEach(function (r) {
      if (win) return;
      var b = self.firstBlock(r, B);
      if (!b) { win = r; return; }
      if (seen[b.key]) return;
      seen[b.key] = 1;
      plan.push({ route: r, block: b });
    });
    var L = this.spec.hudLabels || I18N.hud;
    function hud(final) {
      var txt = L.tried + ' ' + tried + ' · ' + L.blocked + ' ' + blocked;
      if (final) txt += ' · ' + (win ? L.hit + ' ' + (win.hitShort || win.hit || '') : L.none);
      self.hud.textContent = txt;
    }
    hud(false);
    var chain = run.wait(260);
    plan.forEach(function (it) {
      chain = chain.then(function () {
        tried++; blocked++; hud(false);
        return self.walk(it.route, it.block, run);
      }).then(function () { return run.wait(160); });
    });
    return chain.then(function () {
      if (!win) { hud(true); return; }
      tried++; hud(false);
      return self.walk(win, null, run).then(function () { hud(true); });
    });
  };

  Scene.prototype.script = function (step, run) {
    var self = this;
    this.reset(step.defenses || []);
    var chain = run.wait(200);
    (step.packets || []).forEach(function (pk) {
      chain = chain.then(function () {
        var e = self.edges[pk.edge];
        self.setEdge(e, 'active');
        return self.packet(e, pk.label || '·', pk.tone, 0, 1, pk.ms || 560, run).then(function (g) {
          g.remove();
          self.setEdge(e, pk.end || 'active');
          if (pk.endNode) self.setNode(e.spec.to, pk.endNode);
        });
      });
    });
    return chain.then(function () { self.applyStatic(step.set || {}); });
  };

  Scene.prototype.applyStatic = function (st) {
    var self = this;
    Object.keys(st.nodes || {}).forEach(function (id) { self.setNode(id, st.nodes[id]); });
    Object.keys(st.edges || {}).forEach(function (id) { self.setEdge(self.edges[id], st.edges[id]); });
    Object.keys(st.subs || {}).forEach(function (id) {
      var n = self.nodes[id];
      if (n && n.sub) { n.sub.textContent = st.subs[id]; n.g.classList.add('is-revealed'); }
    });
    (st.defenses || []).forEach(function (id) {
      (self.gates[id] || []).forEach(function (gt) { gt.badge.classList.add('is-on'); });
    });
    if (st.hud) this.hud.textContent = st.hud;
  };

  Scene.prototype.exec = function (ids, step, instant) {
    if (this.run) this.run.kill();
    var run = this.run = new Run(instant);
    this.active = ids.slice();
    this.syncUI();
    var job = this.spec.routes ? this.solve(ids, run) : this.script(step || {}, run);
    return job.catch(function (e) { if (e !== CANCEL) throw e; });
  };

  Scene.prototype.show = function (i, instant) {
    var st = this.steps[i];
    this.current = i;
    this.setNote(st.tag || (st.kind === 'guard' ? I18N.guard : ('STEP ' + String(i + 1).padStart(2, '0'))), st.note);
    return this.exec(st.defenses || [], st, instant);
  };

  Scene.prototype.showCustom = function (ids) {
    var self = this, match = -1;
    this.steps.forEach(function (st, i) {
      var d = st.defenses || [];
      if (match < 0 && d.length === ids.length && d.every(function (x) { return ids.indexOf(x) >= 0; })) match = i;
    });
    if (match >= 0) return this.show(match);
    this.current = -1;
    var names = ids.map(function (id) { return self.defs[id].label; });
    this.setNote('CUSTOM', names.length ? I18N.customOn(names) : I18N.customOff);
    return this.exec(ids, null, false);
  };

  Scene.prototype.play = function (from) {
    var self = this, token = {};
    if (this.stopLoop) this.stopLoop();
    this.autoplay = token;
    var i = from;
    function next() {
      if (self.autoplay !== token) return;
      self.show(i).then(function () {
        if (self.autoplay !== token) return;
        if (i >= self.steps.length - 1) { self.autoplay = false; self.syncUI(); return; }
        i++;
        var hold = self.steps[i - 1].hold || self.spec.hold || 1700;
        setTimeout(next, REDUCED ? 2600 : hold);
      });
    }
    this.syncUI();
    next();
  };

  Scene.prototype.stopAuto = function () {
    this.autoplay = false;
    this.syncUI();
  };

  Scene.prototype.pause = function (offscreen) {
    this.autoplay = false;
    if (offscreen && this.current >= 0) this.show(this.current, true);
    this.syncUI();
  };

  /* ============================================================
     Stage: an SVG illustration driven by cumulative steps.
     Elements carry data-part="name"; steps change them by name.
     Illustrations (svg.il) are generated by blog-src/_kit/ilkit.py.
     ============================================================ */
  function Stage(root, spec) {
    this.root = root;
    this.spec = spec;
    this.steps = spec.steps || [];
    this.current = -1;
    this.autoplay = false;
    this.started = false;
    this.run = null;
    this.parts = {};
    this.build();
  }
  Stage.prototype = Object.create(Scene.prototype);

  Stage.prototype.build = function () {
    var self = this;
    var svg = this.root.querySelector('svg');
    if (!svg) { console.warn('[wbviz] stage without <svg>', this.root); return; }
    this.svg = svg;
    svg.classList.add('wb-stage');
    var stage = h('div', 'wb-viz__stage');
    this.root.insertBefore(stage, svg);
    stage.appendChild(svg);
    var vb = (svg.getAttribute('viewBox') || '0 0 1000 400').split(/\s+/).map(Number);
    var scrolls = vb[2] > 800 && !svg.classList.contains('il');
    svg.style.minWidth = (this.spec.minWidth != null ? this.spec.minWidth : (scrolls ? 720 : 0)) + 'px';

    svg.querySelectorAll('[data-part]').forEach(function (el) {
      var name = el.getAttribute('data-part');
      var mover = s('g', { 'class': 'st-mover' });
      var pulser = s('g', { 'class': 'st-pulser' }, mover);
      el.parentNode.insertBefore(mover, el);
      pulser.appendChild(el);
      if (el.hasAttribute('data-walk')) {
        mover.classList.add('st-walk');
        mover.addEventListener('transitionend', function (e) {
          if (e.target === mover && e.propertyName === 'transform') mover.classList.remove('is-walking');
        });
      }
      self.parts[name] = {
        el: el, mover: mover, pulser: pulser,
        init: {
          hidden: el.hasAttribute('data-hidden'),
          state: el.getAttribute('data-state'),
          tone: el.getAttribute('data-tone'),
          textContent: el.tagName.toLowerCase() === 'text' ? el.textContent : null
        }
      };
      el.removeAttribute('data-hidden');
    });

    if (this.steps.length) {
      this.buildControls();
      this.note = h('div', 'wb-viz__note', this.root);
      this.note.setAttribute('aria-live', 'polite');
      this.show(0, true);
      whenVisible(this.root, function (visible) {
        if (isScrollyDriven(self.root)) return;
        if (visible && !self.started) { self.started = true; self.play(0); }
        else if (!visible && self.autoplay) { self.pause(true); }
      }, 0.45);
    } else {
      this.reset();
    }
  };

  Stage.prototype.part = function (name) {
    var p = this.parts[name];
    if (!p) console.warn('[wbviz] unknown part', name);
    return p;
  };

  Stage.prototype.setText = function (p, text) { p.el.textContent = text; };

  Stage.prototype.reset = function () {
    var self = this;
    Object.keys(this.parts).forEach(function (name) {
      var p = self.parts[name], i = p.init, el = p.el;
      p.mover.classList.toggle('is-hidden', i.hidden);
      p.mover.style.transform = '';
      p.mover.style.transitionDuration = '';
      p.mover.classList.remove('is-walking');
      p.pulser.classList.remove('is-pulse');
      ['state', 'tone'].forEach(function (k) {
        if (i[k] != null) el.setAttribute('data-' + k, i[k]); else el.removeAttribute('data-' + k);
      });
      if (i.textContent != null) el.textContent = i.textContent;
    });
  };

  Stage.prototype.apply = function (beat, animate) {
    var self = this;
    (beat.show || []).forEach(function (n) { var p = self.part(n); if (p) p.mover.classList.remove('is-hidden'); });
    (beat.hide || []).forEach(function (n) { var p = self.part(n); if (p) p.mover.classList.add('is-hidden'); });
    Object.keys(beat.move || {}).forEach(function (n) {
      var p = self.part(n), v = beat.move[n];
      if (!p) return;
      p.mover.style.transitionDuration = v[2] ? '.45s, ' + v[2] + 'ms' : '';
      if (animate && p.mover.classList.contains('st-walk')) p.mover.classList.add('is-walking');
      p.mover.style.transform = 'translate(' + v[0] + 'px, ' + v[1] + 'px)';
    });
    ['state', 'tone'].forEach(function (k) {
      Object.keys(beat[k] || {}).forEach(function (n) { var p = self.part(n); if (p) p.el.setAttribute('data-' + k, beat[k][n]); });
    });
    Object.keys(beat.text || {}).forEach(function (n) { var p = self.part(n); if (p) self.setText(p, beat.text[n]); });
    if (animate) {
      (beat.pulse || []).forEach(function (n) {
        var p = self.part(n);
        if (!p) return;
        p.pulser.classList.remove('is-pulse');
        void p.pulser.getBBox();
        p.pulser.classList.add('is-pulse');
      });
    }
  };

  Stage.prototype.beats = function (step) { return step.beats || [step]; };

  Stage.prototype.show = function (i, instant, lead) {
    var self = this, st = this.steps[i];
    if (this.run) this.run.kill();
    var run = this.run = new Run(instant);
    this.current = i;
    this.setNote(null, st.note);
    this.syncUI();

    this.svg.classList.add('is-instant');
    this.reset();
    for (var k = 0; k < i; k++) {
      if (this.steps[k].pre) this.apply(this.steps[k].pre, false);
      this.beats(this.steps[k]).forEach(function (b) { self.apply(b, false); });
    }
    if (st.pre) this.apply(st.pre, false);
    if (run.instant) this.beats(st).forEach(function (b) { self.apply(b, false); });
    void this.svg.getBoundingClientRect();
    this.svg.classList.remove('is-instant');
    if (run.instant) return Promise.resolve();

    var chain = run.wait(lead != null ? lead : (st.delay != null ? st.delay : 250));
    this.beats(st).forEach(function (b, n) {
      chain = chain.then(function () { return run.wait(n === 0 ? 0 : (b.wait != null ? b.wait : 650)); })
        .then(function () { self.apply(b, true); });
    });
    return chain.then(function () { return run.wait(600); }).catch(function (e) { if (e !== CANCEL) throw e; });
  };

  Stage.prototype.loop = function (i, lead) {
    var self = this, token = {};
    this.stopLoop();
    this.stopAuto();
    this.looping = token;
    if (REDUCED) { this.show(i, true); return; }
    function once(d) {
      if (self.looping !== token) return;
      self.show(i, false, d).then(function () {
        if (self.looping !== token) return;
        self.loopTimer = setTimeout(function () { once(700); }, self.spec.hold || 3600);
      });
    }
    once(lead);
  };

  Stage.prototype.stopLoop = function () {
    this.looping = null;
    clearTimeout(this.loopTimer);
  };

  /* ============================================================
     Chart: dumbbell (before / after per row)
     ============================================================ */
  function Chart(root, spec) {
    this.root = root;
    this.spec = spec;
    var legend = h('div', 'wb-chart__legend', root);
    spec.series.forEach(function (se, i) {
      var sp = h('span', null, legend, se.label);
      sp.setAttribute('data-tone', se.tone || (i ? 'guard' : 'neutral'));
      if (se.hollow) sp.setAttribute('data-hollow', '');
    });
    this.box = h('div', null, root);
    this.render();
    var self = this, t = null;
    window.addEventListener('resize', function () { clearTimeout(t); t = setTimeout(function () { self.render(); }, 120); });
  }

  Chart.prototype.render = function () {
    var spec = this.spec, rows = spec.rows;
    var W = Math.max(320, this.box.clientWidth || 640);
    var padL = spec.labelWidth || 120, padR = 56, top = 26, rowH = 40;
    var H = top + rows.length * rowH + 8;
    var d0 = spec.domain[0], d1 = spec.domain[1];
    function X(v) { return padL + (v - d0) / (d1 - d0) * (W - padL - padR); }
    this.box.innerHTML = '';
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': spec.aria || '' }, this.box);
    (spec.ticks || []).forEach(function (t) {
      s('line', { 'class': 'chart-grid', x1: X(t), x2: X(t), y1: top - 8, y2: H - 6 }, svg);
      s('text', { 'class': 'chart-axis', x: X(t), y: 12, 'text-anchor': 'middle' }, svg).textContent = t + (spec.unit || '');
    });
    rows.forEach(function (r, i) {
      var y = top + i * rowH + rowH / 2;
      s('text', { 'class': 'chart-row', x: 0, y: y + 4.5 }, svg).textContent = r.label;
      var a = r.values[0], b = r.values[1];
      s('line', { 'class': 'chart-link', x1: X(a), x2: X(b), y1: y, y2: y }, svg);
      spec.series.forEach(function (se, k) {
        var v = r.values[k];
        var dot = s('circle', { 'class': 'chart-dot', cx: X(v), cy: y, r: 5, 'data-tone': se.tone || (k ? 'guard' : 'neutral') }, svg);
        if (se.hollow) dot.setAttribute('data-hollow', '');
        var left = (k === 0) === (b >= a);
        s('text', { 'class': 'chart-val', x: X(v) + (left ? -10 : 10), y: y - 9, 'text-anchor': left ? 'end' : 'start' }, svg).textContent = v.toFixed(spec.digits == null ? 1 : spec.digits);
      });
      var dlt = b - a;
      s('text', { 'class': 'chart-delta', x: W - 4, y: y + 4, 'text-anchor': 'end' }, svg).textContent = (dlt >= 0 ? '+' : '') + dlt.toFixed(1);
    });
  };

  /* ============================================================
     Trajectory replay
     ============================================================ */
  function Replay(root, spec) {
    this.root = root;
    this.spec = spec;
    this.i = -1;
    this.run = null;
    this.playing = false;
    var head = h('div', 'wb-replay__head', root);
    var t = h('span', null, head);
    t.innerHTML = 'TRAJECTORY · <strong></strong>';
    t.querySelector('strong').textContent = spec.title || '';
    h('span', null, head, spec.badge || '');
    this.body = h('div', 'wb-replay__body', root);
    var self = this;
    this.lines = spec.steps.map(function (st) {
      var ln = h('span', 'rp-line rp-' + st.k + ' is-pending', self.body);
      ln.dataset.text = st.text;
      return ln;
    });
    var foot = h('div', 'wb-replay__foot', root);
    var pb = h('button', 'wb-viz__btn', foot);
    pb.type = 'button';
    pb.setAttribute('aria-label', I18N.play);
    pb.title = I18N.play;
    pb.addEventListener('click', function () {
      if (self.playing) self.stop(); else self.play(self.i >= self.lines.length - 1 ? 0 : self.i + 1);
    });
    this.pb = pb;
    var ticks = h('div', 'wb-replay__ticks', foot);
    this.ticks = spec.steps.map(function (st, i) {
      var b = h('button', 'wb-replay__tick', ticks);
      b.type = 'button';
      b.setAttribute('aria-label', I18N.jumpStep(i + 1));
      if (st.mark) b.dataset.mark = st.mark;
      b.addEventListener('click', function () { self.stop(); self.jump(i); });
      return b;
    });
    this.count = h('span', 'wb-replay__count', foot);
    this.jump(-1);
    whenVisible(root, function (v) {
      if (v && !self.started) { self.started = true; self.play(0); }
    }, 0.5);
  }

  Replay.prototype.fill = function (ln, text, typed) {
    var st = this.spec.steps[this.lines.indexOf(ln)];
    var html = text.replace(/[&<>]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]; });
    (st.highlight || []).forEach(function (w) {
      var esc = w.replace(/[&<>]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]; });
      if (text.length === (typed == null ? text.length : typed)) html = html.split(esc).join('<mark>' + esc + '</mark>');
    });
    ln.innerHTML = html + (typed != null && typed < text.length ? '<span class="rp-caret"></span>' : '');
  };

  Replay.prototype.jump = function (i) {
    var self = this;
    this.i = i;
    this.lines.forEach(function (ln, k) {
      ln.classList.toggle('is-pending', k > i);
      if (k <= i) self.fill(ln, ln.dataset.text);
    });
    this.sync();
  };

  Replay.prototype.sync = function () {
    var self = this;
    this.ticks.forEach(function (t, k) {
      t.classList.toggle('is-done', k < self.i);
      t.classList.toggle('is-current', k === self.i);
    });
    this.count.textContent = Math.max(0, this.i + 1) + ' / ' + this.lines.length;
    var atEnd = !this.playing && this.i >= this.lines.length - 1;
    var lbl = this.playing ? I18N.pause : (atEnd ? I18N.replay : I18N.play);
    this.pb.innerHTML = this.playing ? ICON.pause : (atEnd ? ICON.replay : ICON.play);
    this.pb.setAttribute('aria-label', lbl);
    this.pb.title = lbl;
  };

  Replay.prototype.stop = function () {
    this.playing = false;
    if (this.run) this.run.kill();
    if (this.i >= 0) this.jump(this.i);
    this.sync();
  };

  Replay.prototype.play = function (from) {
    var self = this;
    if (this.run) this.run.kill();
    var run = this.run = new Run(false);
    this.playing = true;
    this.jump(from - 1);
    var chain = Promise.resolve();
    this.lines.slice(from).forEach(function (ln, off) {
      var k = from + off, st = self.spec.steps[k], text = ln.dataset.text;
      chain = chain.then(function () {
        self.i = k;
        ln.classList.remove('is-pending');
        self.sync();
        if (st.k !== 'cmd' || run.instant) { self.fill(ln, text); return run.wait(st.k === 'note' ? 900 : 520); }
        var n = 0;
        return run.tween(Math.min(1400, text.length * 26), function (p) {
          var c = Math.round(p * text.length);
          if (c !== n) { n = c; self.fill(ln, text, c); }
        }).then(function () { self.fill(ln, text); return run.wait(380); });
      });
    });
    chain.then(function () { self.playing = false; self.sync(); }, function () {});
  };

  /* ---------- scrolly: sync left prose steps with right sticky stage ---------- */
  function initScrolly() {
    var blocks = Array.prototype.slice.call(document.querySelectorAll('.scrolly'));
    if (!blocks.length) return;
    var READ_LEAD = 1400, PICK_LEAD = 300;
    var items = [];
    function desktop() { return !!(window.matchMedia && window.matchMedia('(min-width: 960px)').matches); }
    function stepIdx(el, k) { return el.dataset.step != null ? Number(el.dataset.step) : k; }
    function topbarH() {
      var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar-h'));
      return isNaN(v) ? 56 : v;
    }

    blocks.forEach(function (scrolly) {
      var vizEl = scrolly.querySelector('.scrolly__media .wb-viz');
      var stepEls = Array.prototype.slice.call(scrolly.querySelectorAll('.scrolly__step'));
      if (!vizEl || !vizEl._viz || !stepEls.length) return;
      var viz = vizEl._viz;
      var media = scrolly.querySelector('.scrolly__media');
      var prose = scrolly.querySelector('.scrolly__prose');
      var state = { scrolly: scrolly, viz: viz, stepEls: stepEls, active: 0, entered: false, lockUntil: 0, targetScrollY: null };
      function stickyTop() {
        var vh = window.innerHeight || document.documentElement.clientHeight;
        var bar = topbarH();
        if (!desktop()) return bar;
        return Math.max(bar + 16, Math.round(bar + (vh - bar - media.offsetHeight) / 2));
      }
      function stickyBottom() { return stickyTop() + media.offsetHeight; }
      function readLine() {
        var vh = window.innerHeight || document.documentElement.clientHeight;
        if (desktop()) return vh * 0.42;
        var b = stickyBottom();
        return b + (vh - b) * 0.3;
      }
      function live() { return desktop() || state.pinned; }
      state.stickyBottom = stickyBottom;
      state.readLine = readLine;
      state.live = live;
      state.pinned = false;
      state.pad = function () {
        if (!prose || !media) return;
        if (!desktop()) {
          prose.style.paddingBottom = media.style.top = '';
          scrolly.classList.remove('is-slide');
          var vh = window.innerHeight || document.documentElement.clientHeight;
          scrolly.classList.add('is-pinned');
          state.pinned = !!media.querySelector('.wb-viz[data-mode="stage"]') && topbarH() + media.offsetHeight <= vh * 0.6;
          scrolly.classList.toggle('is-pinned', state.pinned);
          return;
        }
        state.pinned = false;
        scrolly.classList.remove('is-pinned');
        media.style.top = stickyTop() + 'px';
        var ref = scrolly.parentElement && scrolly.parentElement.querySelector(':scope > p');
        var dx = ref && ref.offsetParent === prose.offsetParent ? ref.offsetLeft - prose.offsetLeft : 0;
        scrolly.style.setProperty('--slide-dx', dx + 'px');
        scrolly.classList.toggle('is-slide', dx > 8 && !REDUCED);
        var line = (window.innerHeight || document.documentElement.clientHeight) * 0.42;
        var last = stepEls[stepEls.length - 1];
        prose.style.paddingBottom = Math.max(0, Math.ceil(stickyBottom() - line - last.offsetHeight)) + 'px';
      };

      function highlight(idx) {
        stepEls.forEach(function (el, k) { el.classList.toggle('is-active', stepIdx(el, k) === idx); });
      }
      function activate(idx, lead) {
        idx = Math.max(0, Math.min(viz.steps.length - 1, idx));
        state.entered = true;
        state.active = idx;
        highlight(idx);
        if (viz.loop) viz.loop(idx, lead); else { viz.stopAuto(); viz.show(idx, false); }
      }
      function scrollToStep(idx) {
        var k = stepEls.findIndex(function (el, j) { return stepIdx(el, j) === idx; });
        if (k < 0) return;
        var vh = window.innerHeight || document.documentElement.clientHeight;
        var line = readLine();
        var top = stepEls[k].getBoundingClientRect().top;
        var targetTop = desktop() ? Math.min(line - 64, Math.max(topbarH() + 88, media ? stickyTop() : 0)) : stickyBottom() + 20;
        var by = top - targetTop;
        var next = stepEls[k + 1];
        if (next) by = Math.min(by, next.getBoundingClientRect().top - line - 24);
        if (media) by = Math.min(by, scrolly.getBoundingClientRect().bottom - stickyBottom());
        by = Math.max(by, top - line + 8);
        var maxScroll = Math.max(0, document.documentElement.scrollHeight - vh);
        var dest = Math.max(0, Math.min(maxScroll, Math.round(window.scrollY + by)));
        if (Math.abs(dest - window.scrollY) < 2) return;
        state.targetScrollY = dest;
        state.lockUntil = Date.now() + 900;
        window.scrollTo({ top: dest, behavior: REDUCED ? 'auto' : 'smooth' });
      }
      state.activate = activate;

      highlight(0);
      viz.onSync = function (cur) {
        if (cur < 0) return;
        state.active = cur;
        highlight(cur);
        if (viz.autoplay && live()) scrollToStep(cur);
      };
      viz.onSelect = function (idx) {
        if (!live()) { viz.stopAuto(); viz.show(idx); return; }
        activate(idx, PICK_LEAD);
        scrollToStep(idx);
      };
      stepEls.forEach(function (el, k) {
        el.addEventListener('click', function (ev) {
          if (!live()) return;
          if (ev.target && ev.target.closest && ev.target.closest('a, button, .wb-replay')) return;
          var sel = window.getSelection && window.getSelection();
          if (sel && String(sel).length > 0) return;
          var idx = stepIdx(el, k);
          if (idx === state.active && el.classList.contains('is-active')) return;
          activate(idx, PICK_LEAD);
          scrollToStep(idx);
        });
      });
      items.push(state);
    });
    if (!items.length) return;

    var ticking = false;
    function update() {
      ticking = false;
      var now = Date.now();
      var vh = window.innerHeight || document.documentElement.clientHeight;
      items.forEach(function (st) {
        if (!st.live()) return;
        var line = st.readLine();
        var rect = st.scrolly.getBoundingClientRect();
        if (desktop()) st.scrolly.classList.toggle('is-engaged', rect.top < vh * 0.7 && rect.bottom > st.stickyBottom() - vh * 0.35);
        var inView = rect.top < vh * 0.82 && rect.bottom > 120;
        if (!inView) { if (st.viz.looping) st.viz.stopLoop(); return; }
        if (st.targetScrollY != null && Math.abs(window.scrollY - st.targetScrollY) <= 2) {
          st.targetScrollY = null;
          st.lockUntil = 0;
        }
        if (now < st.lockUntil || st.viz.autoplay) return;
        var nextIdx = stepIdx(st.stepEls[0], 0);
        for (var i = 0; i < st.stepEls.length; i++) {
          if (st.stepEls[i].getBoundingClientRect().top <= line) nextIdx = stepIdx(st.stepEls[i], i);
          else break;
        }
        nextIdx = Math.max(0, Math.min(st.viz.steps.length - 1, nextIdx));
        if (!st.entered || nextIdx !== st.active || (st.viz.loop && !st.viz.looping)) st.activate(nextIdx, READ_LEAD);
      });
    }

    function schedule() {
      if (!ticking) { ticking = true; requestAnimationFrame(update); }
    }
    function relayout() {
      items.forEach(function (st) { st.pad(); });
      schedule();
    }
    function unlockAll() {
      items.forEach(function (st) { st.targetScrollY = null; st.lockUntil = 0; });
    }
    window.addEventListener('wheel', unlockAll, { passive: true });
    window.addEventListener('touchmove', unlockAll, { passive: true });
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', relayout, { passive: true });
    window.addEventListener('load', relayout);
    relayout();
  }

  /* ---------- boot ---------- */
  function boot() {
    document.querySelectorAll('.wb-viz').forEach(function (el) {
      var sp = readSpec(el);
      if (!sp) return;
      el._viz = el.getAttribute('data-mode') === 'stage' ? new Stage(el, sp) : new Scene(el, sp);
    });
    document.querySelectorAll('.wb-chart').forEach(function (el) { var sp = readSpec(el); if (sp) el._viz = new Chart(el, sp); });
    document.querySelectorAll('.wb-replay').forEach(function (el) { var sp = readSpec(el); if (sp) el._viz = new Replay(el, sp); });
    initScrolly();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.WBViz = { Scene: Scene, Stage: Stage, Chart: Chart, Replay: Replay, boot: boot };
})();
