(function () {
  const zoom = document.getElementById('zoom');
  const inner = zoom ? zoom.querySelector('.zoom-inner') : null;

  let origin = null;
  let selected = null;
  const bar = document.getElementById('evidence-return-bar');
  function locate(target) {
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    target.setAttribute('tabindex', '-1');
    target.scrollIntoView({block: 'start'});
    target.focus({preventScroll: true});
  }

  document.addEventListener('click', function (event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (event.target.closest('[data-evidence-return]') && origin) {
      locate(origin);
      selected.classList.remove('evidence-target');
      bar.hidden = true;
      origin = null;
      return;
    }
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    const target = document.getElementById(link.hash.slice(1));
    if (!target) return;
    event.preventDefault();
    if (selected) selected.classList.remove('evidence-target');
    origin = link.closest('.evidence-jump-item') || link;
    selected = target;
    selected.classList.add('evidence-target');
    locate(target);
    const page = /^slide-(\d+)$/.exec(target.id);
    const zh = document.documentElement.lang === 'zh';
    document.getElementById('evidence-return-label').textContent = page
      ? (zh ? `已定位第 ${page[1]} 页` : `Slide ${page[1]}`) : '';
    bar.hidden = false;
  });

  function applyToCard(card, layer, show) {
    card.classList.toggle(`hide-${layer}`, !show);
    const cb = card.querySelector(
      `.ann-toggle[data-scope="page"][data-layer="${layer}"]`);
    if (cb) cb.checked = show;
  }

  // Restore visibility after browsers restore checkbox values without change events.
  const pageBoxes = document.querySelectorAll('.ann-toggle[data-scope="page"]');
  for (let p = 0; p < pageBoxes.length; p++) {
    const card = pageBoxes[p].closest('.page-card');
    if (card) {
      card.classList.toggle(`hide-${pageBoxes[p].dataset.layer}`,
                            !pageBoxes[p].checked);
    }
  }

  const toggles = document.querySelectorAll('.ann-toggle');
  for (let i = 0; i < toggles.length; i++) {
    toggles[i].addEventListener('change', function () {
      const layer = this.dataset.layer;
      const show = this.checked;
      if (this.dataset.scope === 'all') {
        // Apply the group setting once; individual pages remain adjustable.
        const cards = document.querySelectorAll('.page-card');
        for (let k = 0; k < cards.length; k++) applyToCard(cards[k], layer, show);
      } else {
        const card = this.closest('.page-card');
        if (card) applyToCard(card, layer, show);
      }
    });
  }

  function closeZoom() {
    if (!zoom || zoom.hidden) return;
    zoom.hidden = true;
    inner.innerHTML = '';
    document.body.style.overflow = '';
  }

  if (zoom && inner) {
    const frames = document.querySelectorAll('.ann-frame');
    for (let j = 0; j < frames.length; j++) {
      frames[j].addEventListener('click', function () {
        // Clone the frame so percentage-based boxes scale with the image.
        inner.innerHTML = this.innerHTML;
        // Preserve page-specific visibility in the zoomed view.
        const card = this.closest('.page-card');
        const hidden = [];
        if (card) {
          card.classList.forEach(function (c) {
            if (c.indexOf('hide-') === 0) hidden.push(c);
          });
        }
        inner.className = `zoom-inner ${hidden.join(' ')}`;
        zoom.hidden = false;
        document.body.style.overflow = 'hidden';
      });
    }
    zoom.addEventListener('click', closeZoom);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') closeZoom();
    });
  }
}());
