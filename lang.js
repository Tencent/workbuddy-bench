// Tencent WorkBuddy Bench bilingual toggle — shared by detail pages and index.
(function () {
  function altHref(lang) {
    if (window.location.protocol === 'file:') return null;
    var want = (lang === 'zh') ? 'zh-hans' : 'en-us';
    var links = document.querySelectorAll('link[rel="alternate"][hreflang][href]');
    for (var i = 0; i < links.length; i++) {
      var hl = (links[i].getAttribute('hreflang') || '').toLowerCase();
      if (hl === want) {
        try { return new URL(links[i].getAttribute('href'), window.location.origin).pathname; }
        catch (e) { return links[i].getAttribute('href'); }
      }
    }
    return null;
  }
  function currentPageLang() {
    if (document.body.classList.contains('lang-en')) return 'en';
    if (document.body.classList.contains('lang-zh')) return 'zh';
    return (document.documentElement.lang || '').toLowerCase().indexOf('zh') === 0 ? 'zh' : 'en';
  }
  function detect() {
    var m = /[?&]lang=(en|zh)/.exec(window.location.search);
    if (m) return { lang: m[1], persist: true };
    if (altHref('zh') && altHref('en')) {
      return { lang: currentPageLang(), persist: false };
    }
    var preset = document.documentElement.getAttribute('data-lang');
    if (preset === 'en' || preset === 'zh') {
      return { lang: preset, persist: false };
    }
    try {
      var saved = localStorage.getItem('cbLang');
      if (saved === 'en' || saved === 'zh') return { lang: saved, persist: false };
    } catch (e) {}
    var nav = (navigator.languages && navigator.languages[0]) || navigator.language || '';
    return { lang: /^zh\b/i.test(nav) ? 'zh' : 'en', persist: false };
  }
  function set(lang, persist, navigate) {
    var l = (lang === 'zh') ? 'zh' : 'en';
    if (persist !== false) {
      try { localStorage.setItem('cbLang', l); } catch (e) {}
    }
    if (navigate && l !== currentPageLang()) {
      var dest = altHref(l);
      if (dest && dest !== window.location.pathname) {
        window.location.href = dest + (window.location.hash || '');
        return;
      }
    }
    document.body.classList.remove('lang-en', 'lang-zh');
    document.body.classList.add('lang-' + l);
    document.documentElement.lang = (l === 'en') ? 'en-US' : 'zh-Hans';
    document.querySelectorAll('[data-lang-btn]').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-lang-btn') === l);
    });
  }
  window.cbSetLang = function (lang) { set(lang, true, true); };
  document.addEventListener('DOMContentLoaded', function () {
    var d = detect();
    set(d.lang, d.persist, !!(/[?&]lang=(en|zh)/.exec(window.location.search)));
    document.querySelectorAll('[data-lang-btn]').forEach(function (b) {
      b.addEventListener('click', function () { set(b.getAttribute('data-lang-btn'), true, true); });
    });
  });
})();
