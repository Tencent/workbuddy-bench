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
  var heads = Array.prototype.slice.call(post.querySelectorAll('h2[id]'));

  heads.forEach(function (hd) {
    hd._tocLabel = hd.getAttribute('data-toc') || hd.textContent.trim();
  });

  heads.concat(Array.prototype.slice.call(post.querySelectorAll('h3[id]'))).forEach(function (hd) {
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

  Array.prototype.slice.call(post.querySelectorAll('.bar[data-v]')).forEach(function (b) {
    var fill = b.querySelector('.bar__fill');
    if (fill) fill.style.setProperty('--v', Math.max(0, Math.min(100, +b.getAttribute('data-v') || 0)));
  });
})();
