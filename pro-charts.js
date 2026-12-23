// The bars, brand marks and accessible scores are static. Only the shared tooltip moves.
(() => {
  const tip = document.querySelector('.pro-tip');
  if (!tip) return;
  const canHover = matchMedia('(any-hover: hover)');
  let active, keyboard, width, height;

  function close() {
    active?.removeAttribute('data-active');
    active = null;
    tip.hidden = true;
  }

  function show(button, x, y) {
    if (button !== active) {
      active?.removeAttribute('data-active');
      active = button;
      active.setAttribute('data-active', '');
      tip.querySelector('strong').textContent = button.dataset.model;
      tip.querySelector('.stack-base b').textContent = button.dataset.base;
      tip.querySelector('.stack-bonus b').textContent = button.dataset.bonus;
      tip.hidden = false;
      width = tip.offsetWidth;
      height = tip.offsetHeight;
    }
    keyboard = x === undefined;
    if (keyboard) {
      const rect = button.getBoundingClientRect();
      x = rect.left + rect.width / 2;
      y = rect.top + rect.height / 2;
      // WebKit can focus an off-screen button before scrolling it into view.
      tip.hidden = y < 0 || y > innerHeight || x < 0 || x > innerWidth;
      if (tip.hidden) return;
    }
    const gap = 14;
    const right = document.documentElement.clientWidth - width - 10;
    const bottom = window.innerHeight - height - 10;
    const left = x + gap <= right ? x + gap : x - width - gap;
    const top = y - height - gap >= 10 ? y - height - gap : y + gap;
    tip.style.left = Math.max(10, Math.min(right, left)) + 'px';
    tip.style.top = Math.max(10, Math.min(bottom, top)) + 'px';
  }

  for (const button of document.querySelectorAll('.pro-column')) {
    const hover = e => {
      // WebKit may synthesize a mouse move at the last tap after a swipe.
      if (e.pointerType !== 'touch' && canHover.matches) show(button, e.clientX, e.clientY);
    };
    button.addEventListener('pointerenter', hover);
    button.addEventListener('pointermove', hover);
    button.addEventListener('pointerleave', e => {
      if (active === button && !keyboard && e.pointerType !== 'touch') close();
    });
    button.addEventListener('focus', () => {
      if (button.matches(':focus-visible')) show(button);
    });
    button.addEventListener('blur', () => {
      if (active === button) close();
    });
    button.addEventListener('click', e => {
      if (!e.detail) show(button);
      else show(button, e.clientX, e.clientY);
    });
  }
  document.addEventListener('pointerdown', e => {
    if (active && !active.contains(e.target)) close();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') close();
  });
  window.addEventListener('scroll', () => {
    // Tabbing to an off-screen column also scrolls it into view.
    if (!active) return;
    if (keyboard) show(active);
    else close();
  }, { capture: true, passive: true });
  window.addEventListener('resize', close);
  window.addEventListener('blur', close);
})();
