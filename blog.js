/* ============================================================
   blog.js — shared interactions for localized blog routes
   Default (Simplified Chinese): /blog/...  (alias /cn/blog/...)
   English:                      /en-US/blog/...
   Future locales (BCP 47):      /zh-Hant/blog/..., /ja/blog/..., etc.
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
      var path = window.location.pathname || '/blog/';
      var mPath = /^(?:\/[^/]+)?(\/blog(?:\/.*)?)$/i.exec(path);
      var blogRest = mPath ? ('/blog' + mPath[1].slice(5)) : '/blog/';
      if (blogRest === '/blog') blogRest = '/blog/';
      var fallback = (targetNorm === 'cn' ? '' : '/' + target) + blogRest;
      var dest = altMap[targetNorm] || fallback;
      window.location.href = dest + (window.location.search || '') + (window.location.hash || '');
    });
  });
})();
