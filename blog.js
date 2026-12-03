/* ============================================================
   blog.js — shared interactions for localized research routes
   Default (Simplified Chinese): /research/...  (alias /cn/research/...)
   English:                      /en-US/research/...
   Future locales (BCP 47):      /zh-Hant/research/..., /ja/research/..., etc.
   Old /blog/... URLs are redirect aliases of the same paths under /research/.
   ============================================================ */
(function () {
  var body = document.body;
  var locale = (body && body.getAttribute('data-locale')) || 'cn';
  var norm = function (s) { return (s || '').toLowerCase(); };

  // Build normalized locale -> pathname map from <link rel="alternate" hreflang="...">
  var altMap = {};
  document.querySelectorAll('link[rel="alternate"][hreflang][href]').forEach(function (link) {
    var hl = norm(link.getAttribute('hreflang'));
    var href = link.getAttribute('href');
    if (!href || hl === 'x-default') return;
    try { href = new URL(href, window.location.origin).pathname; } catch (e) {}
    altMap[hl] = href;
    if (hl === 'zh-hans' || hl === 'zh-cn' || hl === 'zh') altMap.cn = href;
    if (hl === 'en-us' || hl === 'en') altMap['en-us'] = altMap['en-us'] || href;
  });

  // Wire topbar language switcher buttons
  var currentNorm = norm(locale);
  document.querySelectorAll('[data-blog-locale]').forEach(function (btn) {
    var target = btn.getAttribute('data-blog-locale') || '';
    var targetNorm = norm(target);
    btn.classList.toggle('active', targetNorm === currentNorm);
    btn.addEventListener('click', function () {
      if (targetNorm === currentNorm) return;
      try {
        localStorage.setItem('cbLang', (targetNorm === 'cn' || targetNorm.indexOf('zh') === 0) ? 'zh' : 'en');
      } catch (e) {}
      var path = window.location.pathname || '/research/';
      var mPath = /^(?:\/[^/]+)?\/(?:blog|research)(\/.*)?$/i.exec(path);
      var rest = '/research' + ((mPath && mPath[1]) || '/');
      var fallback = (targetNorm === 'cn' ? '' : '/' + target) + rest;
      var dest = altMap[targetNorm] || fallback;
      window.location.href = dest + (window.location.search || '') + (window.location.hash || '');
    });
  });
})();
