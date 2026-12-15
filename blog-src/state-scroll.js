/* Inlined after the article so sticky charts work before external scripts load. */
(function () {
  'use strict';
  var post = document.querySelector('.post');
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
      root.classList.toggle('is-reveal-engaged', bounds.top < height * 0.95 && bounds.bottom > height * 0.1);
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
})();
