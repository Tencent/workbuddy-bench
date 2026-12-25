/* Navigation works with ordinary links. JS adds the drawer, scroll state and language preference. */
(() => {
  const root = document.documentElement;
  const body = document.body;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  // Land directly on the translated chapter. Keep smooth scrolling for
  // subsequent in-page navigation.
  if (location.hash) {
    root.style.scrollBehavior = 'auto';
    window.addEventListener('load', () => requestAnimationFrame(() => {
      root.style.removeProperty('scroll-behavior');
    }), { once: true });
  }
  // Download the chart library in parallel, but keep its parse and first draw
  // out of the first paint and the mast's animation, even with a warm cache.
  const charts = document.querySelector('link[data-echarts]');
  if (charts) {
    function loadCharts() {
      const script = document.createElement('script');
      script.src = charts.href;
      script.onload = () => document.dispatchEvent(new Event('bench:charts'));
      document.head.append(script);
    }
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const fold = document.querySelector('.bench-mast').getAnimations?.()
        .find(animation => animation.animationName === 'bench-fold');
      if (fold) fold.finished.then(loadCharts, loadCharts);
      else loadCharts();
    }));
  }

  // Speculate only on sustained interest in a navigation link, never on the whole site.
  const network = navigator.connection;
  if (!network?.saveData && !/2g$/.test(network?.effectiveType) &&
      document.createElement('link').relList.supports?.('prefetch')) {
    const warmed = new Set();
    for (const link of document.querySelectorAll('.bench-nav a, .bench-directory a, .bench-card, .metrics-head a, [data-language]')) {
      if (link.origin !== location.origin || link.pathname === location.pathname ||
          !/\/$|\.html$/.test(link.pathname)) continue;
      let timer;
      link.addEventListener('pointerenter', event => {
        if (event.pointerType !== 'mouse') return;
        timer = setTimeout(() => {
          if (warmed.size >= 3 || warmed.has(link.href)) return;
          warmed.add(link.href);
          const hint = document.createElement('link');
          hint.rel = 'prefetch';
          hint.href = link.href;
          document.head.append(hint);
        }, 100);
      });
      link.addEventListener('pointerleave', () => clearTimeout(timer));
    }
  }
  if (body.classList.contains('bench-home')) {
    // Tabbing to a partially visible card can leave its label outside the scroll area.
    document.querySelector('.more-links')?.addEventListener('focusin', ({ target }) => {
      if (target.matches('a:focus-visible')) {
        target.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
      }
    });
    const spacer = document.querySelector('.bench-spacer');
    let travel = 0, progress;
    function resize() {
      const small = parseFloat(getComputedStyle(root).getPropertyValue('--topbar-h'));
      travel = Math.max(0, spacer.offsetHeight - small);
      compact();
    }
    function compact() {
      const amount = travel ? Math.min(1, Math.max(0, window.scrollY / travel)) : 1;
      if (amount === progress) return;
      progress = amount;
      body.style.setProperty('--collapse', amount);
    }
    // Let native navigation start immediately. Only the destination animates, from
    // the visible part of the mast. Do not affect another tab or change scroll history.
    document.addEventListener('click', event => {
      if (progress >= 1 || reduced.matches || event.defaultPrevented || event.button ||
          event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const link = event.target.closest('.bench-nav a, .metrics-head a');
      if (!link || link.target || link.hasAttribute('download') ||
          link.origin !== location.origin || link.pathname === location.pathname) return;
      try {
        sessionStorage.setItem('bench:fold', JSON.stringify({
          path: link.pathname, time: Date.now(), height: travel * (1 - progress), progress
        }));
      } catch (_) {}
    });
    window.addEventListener('scroll', compact, { passive: true });
    window.addEventListener('resize', resize);
    window.addEventListener('pageshow', resize);
    reduced.addEventListener('change', resize);
    resize();
  }

  const button = document.querySelector('.bench-menu');
  const side = document.querySelector('.bench-side');
  if (button && side) {
    const main = document.querySelector('.bench-content');
    const open = () => button.getAttribute('aria-expanded') === 'true';
    function toggle(show) {
      button.setAttribute('aria-expanded', String(show));
      root.classList.toggle('menu-open', show);
      main.inert = show;
      if (show) side.scrollTop = 0;
    }
    button.addEventListener('click', () => toggle(!open()));
    document.addEventListener('click', e => {
      if (open() && !button.contains(e.target) && (!side.contains(e.target) || e.target.closest('a'))) toggle(false);
    });
    document.addEventListener('keydown', e => {
      if (open() && e.key === 'Escape') {
        toggle(false);
        button.focus();
      }
    });
    matchMedia('(max-width: 775px)').addEventListener('change', () => toggle(false));
    window.addEventListener('pagehide', () => toggle(false));
  }

  const language = document.querySelector('.bench-mast [data-language]');
  if (language) {
    // Both translations use the same section IDs. Follow the reader when
    // they scroll beyond a TOC link, but leave explicit deep links intact.
    const updateLanguageLink = () => {
      const url = new URL(language.href);
      url.search = location.search;
      url.searchParams.delete('lang');
      url.hash = location.hash;
      const chapter = document.querySelector('.toc-nav a.is-active, .post-toc a.is-active, .board-index a.is-active');
      if (chapter && window.scrollY > 0) {
        const top = document.getElementById(chapter.hash.slice(1))?.getBoundingClientRect().top;
        const fromToc = !url.hash || Array.from(chapter.closest('nav').querySelectorAll('a'))
          .some(item => item.hash === url.hash);
        if (fromToc && top <= parseFloat(getComputedStyle(root).getPropertyValue('--topbar-h')) + 42) {
          url.hash = chapter.hash;
        }
      }
      if (language.href !== url.href) language.href = url.href;
    };
    updateLanguageLink();
    language.addEventListener('pointerenter', updateLanguageLink);
    language.addEventListener('focus', updateLanguageLink);
    language.addEventListener('click', () => {
      updateLanguageLink();
      try { localStorage.setItem('cbLang', language.dataset.language); } catch (_) {}
    });
  }

  const toc = document.querySelector('.toc-nav, .board-index');
  if (!toc) return;
  const items = Array.from(toc.querySelectorAll('a[href^="#"]'), link => ({
    link, section: document.getElementById(link.hash.slice(1))
  })).filter(item => item.section);
  if (!items.length) return;
  const meta = document.createElement('div');
  const percent = document.createElement('span');
  meta.className = 'toc-meta';
  percent.setAttribute('data-read-pct', '');
  meta.append(root.lang.startsWith('en') ? 'Read ' : '已读 ', percent);
  const heading = side?.querySelector('.toc-head');
  function placeProgress() {
    if (!heading) return;
    // Keep the percentage in view if the list exceeds the available sidebar height.
    toc.after(meta);
    if (side.clientHeight && side.scrollHeight > side.clientHeight) heading.append(meta);
  }

  let active, pending;
  function highlight() {
    pending = false;
    const top = parseFloat(getComputedStyle(root).getPropertyValue('--topbar-h')) + 26;
    let current = items[0];
    for (const item of items) {
      if (item.section.getBoundingClientRect().top <= top) current = item;
    }
    const distance = root.scrollHeight - innerHeight;
    const progress = distance > 2 ? Math.min(1, Math.max(0, window.scrollY / distance)) : 1;
    if (heading) {
      toc.style.setProperty('--read-progress', progress * 100 + '%');
      const label = Math.round(progress * 100) + '%';
      if (percent.textContent !== label) percent.textContent = label;
    }
    if (distance <= 2) {
      current = items.find(item => item.link.hash === location.hash) || items[0];
    } else if (window.scrollY >= distance - 2) {
      current = items[items.length - 1];
    }
    if (current === active) return;
    if (active) {
      active.link.classList.remove('is-active');
      active.link.removeAttribute('aria-current');
    }
    active = current;
    current.link.classList.add('is-active');
    current.link.setAttribute('aria-current', 'location');
  }
  function scheduleHighlight() {
    if (!pending) requestAnimationFrame(highlight);
    pending = true;
  }
  window.addEventListener('scroll', scheduleHighlight, { passive: true });
  window.addEventListener('hashchange', highlight);
  button?.addEventListener('click', placeProgress);
  window.addEventListener('resize', placeProgress);
  window.addEventListener('resize', highlight);
  window.addEventListener('load', highlight);
  new ResizeObserver(scheduleHighlight).observe(document.querySelector('.bench-content'));
  highlight();
  placeProgress();
  document.fonts.ready.then(placeProgress);
})();
