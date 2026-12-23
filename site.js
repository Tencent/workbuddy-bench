/* Navigation works with ordinary links. JS adds the drawer, scroll state and language preference. */
(() => {
  const root = document.documentElement;
  const body = document.body;
  if (body.classList.contains('bench-home')) {
    // Bookmarks into the former home page still refer to the measured base results.
    if (/^#(leaderboard|takeaways|token-efficiency)$/.test(location.hash)) {
      location.replace('base.html' + location.hash);
      return;
    }
    const spacer = document.querySelector('.bench-spacer');
    let travel = 0;
    function resize() {
      const small = parseFloat(getComputedStyle(root).getPropertyValue('--topbar-h'));
      travel = Math.max(0, spacer.offsetHeight - small);
      compact();
    }
    function compact() {
      const amount = travel ? Math.min(1, Math.max(0, window.scrollY / travel)) : 1;
      body.style.setProperty('--collapse', amount);
    }
    window.addEventListener('scroll', compact, { passive: true });
    window.addEventListener('resize', resize);
    window.addEventListener('pageshow', resize);
    matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', resize);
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

  document.querySelectorAll('[data-language]').forEach(link => {
    link.addEventListener('click', () => {
      try { localStorage.setItem('cbLang', link.dataset.language); } catch (_) {}
      const url = new URL(link.href);
      const params = new URLSearchParams(location.search);
      params.delete('lang');
      url.search = params;
      url.hash = location.hash;
      link.href = url;
    });
  });

  const toc = document.querySelector('.toc-nav');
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
  const heading = side.querySelector('.toc-head');
  function placeProgress() {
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
    toc.style.setProperty('--read-progress', progress * 100 + '%');
    const label = Math.round(progress * 100) + '%';
    if (percent.textContent !== label) percent.textContent = label;
    if (distance <= 2) {
      current = items.find(item => item.link.hash === location.hash) || items[0];
    } else if (window.scrollY >= distance - 2) {
      current = items[items.length - 1];
    }
    if (current === active) return;
    if (active) active.link.classList.remove('is-active');
    active = current;
    current.link.classList.add('is-active');
  }
  window.addEventListener('scroll', () => {
    if (!pending) requestAnimationFrame(highlight);
    pending = true;
  }, { passive: true });
  window.addEventListener('hashchange', highlight);
  button?.addEventListener('click', placeProgress);
  window.addEventListener('resize', placeProgress);
  window.addEventListener('resize', highlight);
  window.addEventListener('load', highlight);
  new ResizeObserver(highlight).observe(document.querySelector('.bench-content'));
  highlight();
  placeProgress();
  document.fonts.ready.then(placeProgress);
})();
