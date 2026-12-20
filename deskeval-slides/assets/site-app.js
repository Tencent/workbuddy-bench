(() => {
  'use strict';
  const isZh = document.documentElement.lang.startsWith('zh');
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, txt) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt !== null && txt !== undefined) e.textContent = txt;
    return e;
  };
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------------- theme & language controls ---------------- */
  (() => {
    const root = document.documentElement;
    const toggle = $('#themeToggle');
    const applyTheme = (theme) => {
      const next = theme === 'dark' ? 'dark' : 'light';
      root.setAttribute('data-theme', next);
      root.style.colorScheme = next;
      if (toggle) toggle.setAttribute('aria-pressed', String(next === 'dark'));
    };
    const saved = (() => {
      try {
        return localStorage.getItem('cbTheme');
      } catch (_) {
        return null;
      }
    })();
    if (saved === 'dark' || saved === 'light') applyTheme(saved);
    else applyTheme(root.getAttribute('data-theme') || 'light');

    if (toggle) {
      toggle.addEventListener('click', () => {
        const cur = root.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
        const next = cur === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        try {
          localStorage.setItem('cbTheme', next);
        } catch (_) {
          // ignore storage errors
        }
      });
    }

    document.querySelectorAll('.lang-toggle a').forEach((link) => {
      link.addEventListener('click', () => {
        try {
          localStorage.setItem('cbLang', link.dataset.lang || (isZh ? 'en' : 'zh'));
        } catch (_) {
          // ignore storage errors
        }
        const { hash } = window.location;
        if (hash && !link.href.includes('#')) {
          link.href = `${link.getAttribute('href').split('#')[0]}${hash}`;
        }
      });
    });

    /* topbar nav centering + edge fade mask (exact WorkBuddy site.js behavior) */
    const nav = document.querySelector('.topbar__nav');
    if (nav) {
      const centerCurrent = () => {
        if (nav.scrollWidth <= nav.clientWidth) return;
        const cur = Array.from(nav.querySelectorAll('a.is-current')).find(a => a.offsetWidth > 0);
        if (!cur) return;
        const nr = nav.getBoundingClientRect();
        const cr = cur.getBoundingClientRect();
        nav.scrollLeft = Math.max(0, Math.round(nav.scrollLeft + (cr.left - nr.left) - (nr.width - cr.width) / 2));
      };
      const edges = () => {
        const max = nav.scrollWidth - nav.clientWidth;
        let l = max > 1 && nav.scrollLeft > 1 ? 28 : 0;
        let r = max > 1 && nav.scrollLeft < max - 1 ? 28 : 0;
        const cur = nav.querySelector('a.is-current');
        if (cur && cur.offsetWidth) {
          const nr = nav.getBoundingClientRect();
          const cr = cur.getBoundingClientRect();
          if (cr.left >= nr.left && cr.right <= nr.right) {
            l = Math.min(l, Math.floor(cr.left - nr.left));
            r = Math.min(r, Math.floor(nr.right - cr.right));
          }
        }
        nav.style.setProperty('--fade-l', `${l}px`);
        nav.style.setProperty('--fade-r', `${r}px`);
        nav.classList.toggle('is-fade', l > 0 || r > 0);
      };
      centerCurrent();
      edges();
      nav.addEventListener('scroll', edges, { passive: true });
      window.addEventListener('resize', () => {
        centerCurrent();
        edges();
      });
    }

    const ovBar = document.querySelector('.ov-bar');
    const ovCur = ovBar?.querySelector('a.is-current');
    if (ovBar && ovCur) {
      const syncOvScroll = () => {
        if (ovBar.scrollWidth > ovBar.clientWidth) {
          ovBar.scrollLeft = Math.max(0, ovCur.offsetLeft + ovCur.offsetWidth - ovBar.clientWidth + 16);
        }
      };
      syncOvScroll();
      window.addEventListener('resize', syncOvScroll);
    }
  })();

  /* ---------------- left TOC scrollspy ---------------- */
  (() => {
    const tocLinks = Array.from(document.querySelectorAll('.toc-nav a[href^="#"]'));
    if (!tocLinks.length) return;
    const items = tocLinks
      .map(a => ({ link: a, id: a.getAttribute('href').slice(1), target: document.getElementById(a.getAttribute('href').slice(1)) }))
      .filter(it => it.target);
    if (!items.length) return;

    let activeId = '';
    const setActive = (id) => {
      if (!id || id === activeId) return;
      activeId = id;
      items.forEach(it => it.link.classList.toggle('is-active', it.id === id));
    };

    const updateFromScroll = () => {
      const offset = 156;
      let chosen = items[0].id;
      for (const it of items) {
        if (it.target.getBoundingClientRect().top <= offset) {
          chosen = it.id;
        }
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 24) {
        chosen = items[items.length - 1].id;
      }
      setActive(chosen);
    };

    window.addEventListener('scroll', updateFromScroll, { passive: true });
    window.addEventListener('hashchange', updateFromScroll);
    tocLinks.forEach((a) => {
      a.addEventListener('click', () => setActive(a.getAttribute('href').slice(1)));
    });
    updateFromScroll();
  })();

  /* ---------------- floating tooltip ---------------- */
  const tip = $('#tip');
  function showTip(e, build) {
    if (!tip) return;
    tip.textContent = '';
    build(tip);
    tip.classList.add('on');
    const r = (e.currentTarget || e.target).getBoundingClientRect();
    const hasPointer = typeof e.clientX === 'number' && typeof e.clientY === 'number' && e.type !== 'focus';
    const x = hasPointer ? e.clientX : r.left + r.width / 2;
    const y = hasPointer ? e.clientY : r.top;
    const w = tip.offsetWidth;
    const h = tip.offsetHeight;
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, x - w / 2))}px`;
    tip.style.top = `${Math.max(8, y - h - 14)}px`;
  }
  const hideTip = () => {
    if (tip) tip.classList.remove('on');
  };
  window.addEventListener('scroll', hideTip, { passive: true });

  /* ---------------- teaser specimen + synced inspection log ---------------- */
  (() => {
    const specimen = document.querySelector('.specimen');
    if (!specimen) return;
    const logBtns = Array.from(specimen.querySelectorAll('.log-btn'));
    const allBtn = document.getElementById('demo-all');
    const pill = document.getElementById('demo-pill');
    const msg = document.getElementById('demo-msg');
    const nextBtn = document.getElementById('demo-next');
    const stepCounter = document.getElementById('tzCount');

    const STEPS = isZh ? [
      { k: 'orig', p: 'L0 有效', cls: '', t: '文件正常打开并渲染，通过 L0 门控。点击右侧项逐层查看。' },
      { k: 'l1',   p: 'L1 结构', cls: 'p1', t: '蓝框：中间卡片末句超出底边。' },
      { k: 'l2',   p: 'L2 内容', cls: 'p2', t: '绿框：页面写下降 62%，源材料为 26%。' },
      { k: 'l3',   p: 'L3 视觉', cls: 'p3', t: '紫框：右侧卡片配色违和，文字对比度过低。' },
      { k: 'all',  p: 'L1–L3',   cls: '', t: '蓝框 L1 溢出 · 绿框 L2 数值冲突 · 紫框 L3 配色与对比度缺陷。' },
    ] : [
      { k: 'orig', p: 'L0 Valid', cls: '', t: 'Deck opens and renders cleanly. Select any check to inspect defects.' },
      { k: 'l1',   p: 'L1 Structure', cls: 'p1', t: 'Blue: last sentence overflows the middle card.' },
      { k: 'l2',   p: 'L2 Content', cls: 'p2', t: 'Green: slide states 62%, but source says 26%.' },
      { k: 'l3',   p: 'L3 Visual', cls: 'p3', t: 'Purple: clashing card palette with low text contrast.' },
      { k: 'all',  p: 'L1–L3', cls: '', t: 'Blue: L1 overflow · Green: L2 mismatch · Purple: L3 visual clash.' },
    ];

    let idx = 4; let timer = null; let paused = false;
    function setStep(i) {
      idx = (i + STEPS.length) % STEPS.length;
      const s = STEPS[idx];
      specimen.dataset.step = s.k;
      if (s.k === 'all') {
        logBtns.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.step !== 'orig')));
      } else {
        logBtns.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.step === s.k)));
      }
      if (allBtn) allBtn.setAttribute('aria-pressed', String(s.k === 'all'));
      if (pill) {
        pill.textContent = s.p;
        pill.className = `demo-pill${s.cls ? ` ${s.cls}` : ''}`;
      }
      if (msg) msg.textContent = s.t;
      if (stepCounter) {
        let stepLabel = `${idx} / 3`;
        if (s.k === 'orig') stepLabel = '0 / 3';
        else if (s.k === 'all') stepLabel = '3 / 3';
        stepCounter.textContent = stepLabel;
      }
    }
    function startLoop() {
      if (timer) clearInterval(timer);
      timer = setInterval(() => {
        if (!paused) setStep(idx + 1);
      }, 2600);
    }
    logBtns.forEach(b => b.addEventListener('click', () => {
      const target = STEPS.findIndex(s => s.k === b.dataset.step);
      if (target >= 0) {
        setStep(target); startLoop();
      }
    }));
    if (allBtn) allBtn.addEventListener('click', () => {
      setStep(4); startLoop();
    });
    if (nextBtn) nextBtn.addEventListener('click', () => {
      setStep(idx + 1); startLoop();
    });
    specimen.addEventListener('mouseenter', () => {
      paused = true;
    });
    specimen.addEventListener('mouseleave', () => {
      paused = false;
    });
    specimen.addEventListener('focusin', () => {
      paused = true;
    });
    specimen.addEventListener('focusout', () => {
      paused = false;
    });

    if ('IntersectionObserver' in window && !reduceMotion) {
      setStep(4);
      const observer = new IntersectionObserver(([entry]) => {
        if (entry.intersectionRatio < 0.45) return;
        setStep(1);
        startLoop();
        observer.disconnect();
      }, { threshold: 0.45 });
      observer.observe(specimen);
    } else {
      setStep(4);
    }
  })();

  /* ---------------- verified benchmark data (from DeskEval-Slides) ---------------- */
  const MODELS = [

    {
      m: 'Claude-Opus-5-5',
      h: 'Claude Code',
      e: 'Medium',
      l0: 100.00,
      valid: 192,
      l1: 98.71,
      l2: 90.27,
      l3: 64.38,
      cost: 2.07,
      all: 84.16,
    },
    {
      m: 'GPT-6-Astra',
      h: 'Codex',
      e: 'Medium',
      l0: 100.00,
      valid: 192,
      l1: 95.93,
      l2: 91.60,
      l3: 65.10,
      cost: 4.28,
      all: 83.84,
    },
    {
      m: 'GPT-6.1-Sol',
      h: 'Codex',
      e: 'Medium',
      l0: 100.00,
      valid: 192,
      l1: 96.74,
      l2: 92.17,
      l3: 63.70,
      cost: 0.69,
      all: 83.81,
    },
    {
      m: 'Hy4',
      h: 'OpenCode',
      e: 'High',
      l0: 100.00,
      valid: 192,
      l1: 94.99,
      l2: 89.26,
      l3: 63.69,
      cost: 1.14,
      all: 82.32,
    },
    {
      m: 'DeepSeek-V4.1-Flash-1017',
      h: 'OpenCode',
      e: 'High',
      l0: 100.00,
      valid: 192,
      l1: 95.68,
      l2: 84.49,
      l3: 65.52,
      cost: 0.96,
      all: 81.77,
    },
    {
      m: 'Claude-Sonnet-5-5',
      h: 'Claude Code',
      e: 'Medium',
      l0: 100.00,
      valid: 192,
      l1: 97.53,
      l2: 87.85,
      l3: 55.37,
      cost: 0.39,
      all: 79.87,
    },
    {
      m: 'Hy4-Flash',
      h: 'OpenCode',
      e: 'High',
      l0: 99.48,
      valid: 191,
      l1: 93.87,
      l2: 86.35,
      l3: 58.15,
      cost: 0.04,
      all: 79.11,
    },
    {
      m: 'Kimi-K3',
      h: 'OpenCode',
      e: 'Max',
      l0: 97.92,
      valid: 188,
      l1: 94.40,
      l2: 84.68,
      l3: 54.00,
      cost: 1.04,
      all: 77.35,
    },
    {
      m: 'GLM-5.3-Flash',
      h: 'OpenCode',
      e: 'Max',
      l0: 97.92,
      valid: 188,
      l1: 86.24,
      l2: 80.06,
      l3: 54.42,
      cost: 0.09,
      all: 73.25,
    },
    {
      m: 'Qwen3.7-Plus',
      h: 'OpenCode',
      e: 'N/A',
      l0: 99.48,
      valid: 191,
      l1: 92.19,
      l2: 82.45,
      l3: 39.66,
      cost: 0.15,
      all: 70.88,
    },
    {
      m: 'DeepSeek-V4-Pro',
      h: 'OpenCode',
      e: 'High',
      l0: 97.40,
      valid: 187,
      l1: 88.45,
      l2: 82.40,
      l3: 43.17,
      cost: 0.16,
      all: 70.79,
    },
    {
      m: 'GPT-5.6-Luna',
      h: 'Codex',
      e: 'Medium',
      l0: 72.40,
      valid: 139,
      l1: 61.13,
      l2: 61.75,
      l3: 36.39,
      cost: 0.27,
      all: 52.66,
    },

  ];

  const MODEL_ICONS = {
    claude: '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z" fill="#D97757"/></svg>',
    openai: '<svg viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" xmlns="http://www.w3.org/2000/svg"><path d="M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z"/></svg>',
    kimi: '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M21.846 0a1.923 1.923 0 110 3.846H20.15a.226.226 0 01-.227-.226V1.923C19.923.861 20.784 0 21.846 0z" fill="#1783FF"/><path d="M11.065 11.199l7.257-7.2c.137-.136.06-.41-.116-.41H14.3a.164.164 0 00-.117.051l-7.82 7.756c-.122.12-.302.013-.302-.179V3.82c0-.127-.083-.23-.185-.23H3.186c-.103 0-.186.103-.186.23V19.77c0 .128.083.23.186.23h2.69c.103 0 .186-.102.186-.23v-3.25c0-.069.025-.135.069-.178l2.424-2.406a.158.158 0 01.205-.023l6.484 4.772a7.677 7.677 0 003.453 1.283c.108.012.2-.095.2-.23v-3.06c0-.117-.07-.212-.164-.227a5.028 5.028 0 01-2.027-.807l-5.613-4.064c-.117-.078-.132-.279-.028-.381z" fill="currentColor"/></svg>',
    glm: '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M9.671 5.365a1.697 1.697 0 011.099 2.132l-.071.172-.016.04-.018.054c-.07.16-.104.32-.104.498-.035.71.47 1.279 1.186 1.314h.366c1.309.053 2.338 1.173 2.286 2.523-.052 1.332-1.152 2.38-2.478 2.327h-.174c-.715.018-1.274.64-1.239 1.368 0 .124.018.23.053.337.209.373.54.658.96.8.75.23 1.517-.125 1.9-.782l.018-.035c.402-.64 1.17-.96 1.92-.711.854.284 1.378 1.226 1.099 2.167a1.661 1.661 0 01-2.077 1.102 1.711 1.711 0 01-.907-.711l-.017-.035c-.2-.323-.463-.58-.851-.711l-.056-.018a1.646 1.646 0 00-1.954.746 1.66 1.66 0 01-1.065.764 1.677 1.677 0 01-1.989-1.279c-.209-.906.332-1.83 1.257-2.043a1.51 1.51 0 01.296-.035h.018c.68-.071 1.151-.622 1.116-1.333a1.307 1.307 0 00-.227-.693 2.515 2.515 0 01-.366-1.403 2.39 2.39 0 01.366-1.208c.14-.195.21-.444.227-.693.018-.71-.506-1.261-1.186-1.332l-.07-.018a1.43 1.43 0 01-.299-.07l-.05-.019a1.7 1.7 0 01-1.047-2.114 1.68 1.68 0 012.094-1.101zm-5.575 10.11c.26-.264.639-.367.994-.27.355.096.633.379.728.74.095.362-.007.748-.267 1.013-.402.41-1.053.41-1.455 0a1.062 1.062 0 010-1.482zm14.845-.294c.359-.09.738.024.992.297.254.274.344.665.237 1.025-.107.36-.396.634-.756.718-.551.128-1.1-.22-1.23-.781a1.05 1.05 0 01.757-1.26zm-.064-4.39c.314.32.49.753.49 1.206 0 .452-.176.886-.49 1.206-.315.32-.74.5-1.185.5-.444 0-.87-.18-1.184-.5a1.727 1.727 0 010-2.412 1.654 1.654 0 012.369 0zm-11.243.163c.364.484.447 1.128.218 1.691a1.665 1.665 0 01-2.188.923c-.855-.36-1.26-1.358-.907-2.228a1.68 1.68 0 011.33-1.038c.593-.08 1.183.169 1.547.652zm11.545-4.221c.368 0 .708.2.892.524.184.324.184.724 0 1.048a1.026 1.026 0 01-.892.524c-.568 0-1.03-.47-1.03-1.048 0-.579.462-1.048 1.03-1.048zm-14.358 0c.368 0 .707.2.891.524.184.324.184.724 0 1.048a1.026 1.026 0 01-.891.524c-.569 0-1.03-.47-1.03-1.048 0-.579.461-1.048 1.03-1.048zm10.031-1.475c.925 0 1.675.764 1.675 1.706s-.75 1.705-1.675 1.705-1.674-.763-1.674-1.705c0-.942.75-1.706 1.674-1.706z" fill="#3859FF"/></svg>',
    qwen: '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M19.713 2.825h-5.907c0-.251-.066-.503-.196-.728L12.819.728A1.46 1.46 0 0 0 11.559 0h-1.58c-.52 0-1 .275-1.26.728l-2.42 4.19a1.45 1.45 0 0 0 0 1.453l.791 1.37c.26.448.74.727 1.26.727h11.36c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-.79-1.37a1.46 1.46 0 0 0-1.26-.728zM.195 9.905l2.951 5.115a1.46 1.46 0 0 0-.531.531l-.791 1.37a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h4.84c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451L5.086 7.083a1.46 1.46 0 0 0-1.26-.728h-1.58c-.52 0-1 .276-1.26.728l-.79 1.37a1.45 1.45 0 0 0 0 1.452m15.888 13.367 2.951-5.115c.217.125.469.196.728.196h1.582c.52 0 1-.275 1.26-.728l.79-1.37a1.45 1.45 0 0 0 0-1.451l-2.42-4.191a1.46 1.46 0 0 0-1.259-.728h-1.582c-.52 0-1 .276-1.259.728l-5.678 9.838a1.45 1.45 0 0 0 0 1.452l.79 1.37c.26.448.74.727 1.26.727h1.582c.52 0 1-.275 1.26-.728z" fill="#615CED"/></svg>',
    deepseek: '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="M23.748 4.482c-.254-.124-.364.113-.512.234-.051.039-.094.09-.137.136-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.156-.708-.311-.955-.65-.172-.241-.219-.51-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.093.172.187.129.323-.082.28-.18.552-.266.833-.055.179-.137.217-.329.14a5.526 5.526 0 01-1.736-1.18c-.857-.828-1.631-1.742-2.597-2.458a11.365 11.365 0 00-.689-.471c-.985-.957.13-1.743.388-1.836.27-.098.093-.432-.779-.428-.872.004-1.67.295-2.687.684a3.055 3.055 0 01-.465.137 9.597 9.597 0 00-2.883-.102c-1.885.21-3.39 1.102-4.497 2.623C.082 8.606-.231 10.684.152 12.85c.403 2.284 1.569 4.175 3.36 5.653 1.858 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.133-.284 4.994-1.86.47.234.962.327 1.78.397.63.059 1.236-.03 1.705-.128.735-.156.684-.837.419-.961-2.155-1.004-1.682-.595-2.113-.926 1.096-1.296 2.746-2.642 3.392-7.003.05-.347.007-.565 0-.845-.004-.17.035-.237.23-.256a4.173 4.173 0 001.545-.475c1.396-.763 1.96-2.015 2.093-3.517.02-.23-.004-.467-.247-.588zM11.581 18c-2.089-1.642-3.102-2.183-3.52-2.16-.392.024-.321.471-.235.763.09.288.207.486.371.739.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.167-1.361-.802-2.5-1.86-3.301-3.307-.774-1.393-1.224-2.887-1.298-4.482-.02-.386.093-.522.477-.592a4.696 4.696 0 011.529-.039c2.132.312 3.946 1.265 5.468 2.774.868.86 1.525 1.887 2.202 2.891.72 1.066 1.494 2.082 2.48 2.914.348.292.625.514.891.677-.802.09-2.14.11-3.054-.614z" fill="#4D6BFE"/></svg>',
    hy: '<svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M12.0003 24C18.6277 24 24.0003 18.6274 24.0003 12C24.0003 5.37258 18.6277 0 12.0003 0C5.37289 0 0.000303522 5.37258 0.000303522 12C0.000303522 18.6274 5.37289 24 12.0003 24Z" fill="#A7DDF4"/><path d="M12.3076 0.00878906C15.4774 0.169765 18.0003 2.7922 18.0003 6.00001C18.0003 9.20781 15.3135 12 12.0003 12C8.68713 12 6.0003 14.6868 6.0003 18C6.0003 21.3132 8.68713 24 12.0003 24C12.1027 24 12.2081 24 12.3076 23.9912C18.7905 23.8273 24.0003 18.5239 24.0003 12C24.0003 5.47611 18.7935 0.172692 12.3076 0.00878906Z" fill="#0052D9"/><path d="M12.1146 0.00597683C14.6376 0.0674402 16.6659 2.12793 16.6659 4.66549C16.6659 6.80793 15.22 8.66646 13.1068 9.20207C13.1068 9.20207 13.1273 9.19915 13.1537 9.19329C11.3449 9.57963 9.98684 11.1865 9.98684 13.1123C9.98684 15.325 11.781 17.1191 13.9937 17.1191C14.5673 17.1191 15.3517 16.9845 15.8434 16.7679C19.0366 15.4772 21.0503 12.363 21.0503 8.70744C21.0503 3.89866 17.1546 0.000123173 12.3459 0.000123173C12.2698 0.000123173 12.1937 0.00305 12.1146 0.00597683ZM13.3849 9.15524C13.3849 9.15524 13.3937 9.15524 13.3966 9.15524C13.3937 9.15524 13.3878 9.15524 13.3849 9.15524Z" fill="#00BAFF"/><path d="M3.12004 15.1199C3.12004 12.6935 4.09175 10.4984 5.66931 8.89452V8.88866C6.07906 8.44086 6.33077 7.84671 6.33077 7.1911C6.33077 5.80379 5.20687 4.67696 3.81662 4.67696C2.85077 4.67696 2.01077 5.22427 1.59223 6.0233C0.582477 7.78525 3.81181e-05 9.82525 3.81181e-05 11.9999C3.81181e-05 18.474 5.12784 23.7482 11.5435 23.9882C6.85174 23.7511 3.12004 19.8701 3.12004 15.1199Z" fill="#0052D9"/><path d="M11.5435 23.9885C11.6957 23.9973 11.8479 24.0002 12.0001 24.0002C11.8479 24.0002 11.6957 23.9943 11.5435 23.9885Z" fill="#0052D9"/><path d="M12.1147 0.00598255C14.6376 0.067446 16.6659 2.12793 16.6659 4.66549C16.6659 6.80793 15.1967 8.66647 13.1069 9.20208C11.5147 9.57086 10.3411 10.8265 10.063 12.3192C10.063 12.3192 10.9235 12.0001 11.9859 12.0001C11.9859 12.0001 11.9801 12.0001 11.9772 12.0001C11.983 12.0001 11.9918 12.0001 11.9976 12.0001C15.3108 12.0001 17.9976 9.3133 17.9976 6.00013C17.9976 2.68696 15.3752 0.067446 12.1147 0.00598255Z" fill="#FFFFFF"/></svg>',
  };
  const modelIcon = (m) => {
    if (m.startsWith('Claude')) return MODEL_ICONS.claude;
    if (m.startsWith('GPT')) return MODEL_ICONS.openai;
    if (m.startsWith('Kimi')) return MODEL_ICONS.kimi;
    if (m.startsWith('GLM')) return MODEL_ICONS.glm;
    if (m.startsWith('Qwen')) return MODEL_ICONS.qwen;
    if (m.startsWith('DeepSeek')) return MODEL_ICONS.deepseek;
    return MODEL_ICONS.hy;
  };

  /* ---------------- dataset donut chart ---------------- */
  const PIE_PALETTE = ['#7EDDC7', '#5CC8BC', '#75C9E8', '#8FB6E8', '#B7D977', '#E3CB74', '#E9B56A', '#C3CDD1'];
  const PIE_DATA = isZh ? {
    topic: {
      total: 192, unit: '道任务',
      items: [
        {
          k: 'work_report',
          name: '工作汇报',
          n: 34,
          desc: '涵盖月度经营分析、部门总结与专项工作汇报；常含密集表格与多期业绩对比。',
        },
        {
          k: 'training',
          name: '教育培训',
          n: 32,
          desc: '涵盖高校课程、企业内训与中小学安全科普；对受众风格适配（L3）要求高。',
        },
        {
          k: 'product_company',
          name: '产品与公司',
          n: 24,
          desc: '涵盖产品发布、公司介绍与系统架构演进；强调图文排版与功能模块对齐。',
        },
        {
          k: 'marketing',
          name: '营销活动',
          n: 24,
          desc: '涵盖品牌推广、社群获客、售前提案与活动策划方案。',
        },
        {
          k: 'tech_data',
          name: '技术与数据',
          n: 24,
          desc: '涵盖工程规范、电路设计、算法评估与实验数据可视化；常需绘制结构示意图或趋势图。',
        },
        {
          k: 'strategy',
          name: '战略咨询',
          n: 22,
          desc: '涵盖行业研究、项目可行性论证与五年路线图；43 道需外部网页核验的任务多集中于此。',
        },
        {
          k: 'personal_academic',
          name: '个人与学术',
          n: 17,
          desc: '涵盖学术答辩、研究综述、旅行足迹与庆典策划；强调源材料计数忠实度与个性化视觉风格。',
        },
        {
          k: 'policy_process',
          name: '制度流程',
          n: 15,
          desc: '涵盖合规培训、采购标准与作业防混流规程；要求严格遵循流程节点顺序与规范措辞。',
        },
      ],
    },
    mod: {
      total: 192, unit: '道任务',
      items: [
        {
          k: 'text',
          name: '纯文本需求',
          n: 92,
          l0: '47.9%',
          l1: '61 题无网页',
          l2: '31 题需网页',
          l3: '0 题附参考',
          all: '92 / 192',
          desc: '以结构化或口语化自然语言给出主题、页数与版式要求（占 192 题的 47.9%）。',
        },
        {
          k: 'doc',
          name: '文档输入',
          n: 62,
          l0: '32.3%',
          l1: 'DOCX / PDF',
          l2: 'MD 长文',
          l3: '源文核对',
          all: '62 / 192',
          desc: '附带单份或多份研究报告、会议纪要与方案文档（占 192 题的 32.3%），重点考察 L2b 源材料忠实性。',
        },
        {
          k: 'image',
          name: '图片输入',
          n: 23,
          l0: '12.0%',
          l1: 'PNG 素材',
          l2: '参考架构图',
          l3: '视觉融合',
          all: '23 / 192',
          desc: '提供产品照片、技术架构图或视觉参考图（占 192 题的 12.0%），考察素材宽高比保持与图文可读性。',
        },
        {
          k: 'sheet',
          name: '电子表格',
          n: 10,
          l0: '5.2%',
          l1: 'XLSX 多表',
          l2: 'L2a 数值保真',
          l3: '图表选型',
          all: '10 / 192',
          desc: '提供多工作表经营或财务明细（占 192 题的 5.2%），考察数值派生计算（L2a）与图表表达（L3）。',
        },
        {
          k: 'web',
          name: '网页输入',
          n: 5,
          l0: '2.6%',
          l1: 'HTML 附件',
          l2: 'L2d 外部检索',
          l3: '事实核验',
          all: '5 / 192',
          desc: '以网页快照或联网检索需求为主输入（占 192 题的 2.6%），全部任务中有 43 题（22.4%）需外部网页核验。',
        },
      ],
    },
    diff: {
      total: 192, unit: '道任务',
      items: [
        {
          k: 'medium',
          name: '中等 (Medium)',
          n: 88,
          desc: '占 192 题的 45.8%；常结合多章节结构约束、指定图表形式或单份源文档提炼。',
        },
        {
          k: 'hard',
          name: '困难 (Hard)',
          n: 79,
          desc: '占 192 题的 41.1%；涉及多文档综合、复杂多表数值推理或 15–25 页长篇文稿。',
        },
        {
          k: 'easy',
          name: '简单 (Easy)',
          n: 25,
          desc: '占 192 题的 13.0%；目标直接、约束清晰。',
        },
      ],
    },
  } : {
    topic: {
      total: 192, unit: 'tasks',
      items: [
        {
          k: 'work_report',
          name: 'Work reports',
          n: 34,
          desc: 'Monthly operating reviews, department summaries, and business scorecards with dense tables'
            + ' and multi-period comparisons.',
        },
        {
          k: 'training',
          name: 'Training',
          n: 32,
          desc: 'Courseware, corporate onboarding, and K–12 lessons requiring audience-appropriate visual style (L3).',
        },
        {
          k: 'product_company',
          name: 'Product / company',
          n: 24,
          desc: 'Product launches, company profiles, and platform overviews emphasizing multi-card alignmen'
            + 't and asset quality.',
        },
        {
          k: 'marketing',
          name: 'Marketing',
          n: 24,
          desc: 'Campaign proposals, growth playbooks, and pre-sales decks.',
        },
        {
          k: 'tech_data',
          name: 'Tech / data',
          n: 24,
          desc: 'Engineering specs, PCB layout rules, and experimental data analysis requiring accurate dia'
            + 'grams and charts.',
        },
        {
          k: 'strategy',
          name: 'Strategy',
          n: 22,
          desc: 'Feasibility studies, market sizing, and 5-year roadmaps; '
            + 'many of the 43 web-verification tasks fall in this domain.',
        },
        {
          k: 'personal_academic',
          name: 'Personal / academic',
          n: 17,
          desc: 'Research defenses, literature reviews, travel footprints, and event plans testing source-c'
            + 'ount fidelity and style.',
        },
        {
          k: 'policy_process',
          name: 'Policy / process',
          n: 15,
          desc: 'Compliance briefings, procurement workflows, and quality-control SOPs with strict section ordering.',
        },
      ],
    },
    mod: {
      total: 192, unit: 'tasks',
      items: [
        {
          k: 'text',
          name: 'Text only',
          n: 92,
          l0: '47.9%',
          l1: '61 no-web',
          l2: '31 web-req',
          l3: '0 w/ ref',
          all: '92 / 192',
          desc: 'Structured or colloquial natural-language prompts specifying topic, slide count, and layou'
            + 't constraints (47.9% of 192 tasks).',
        },
        {
          k: 'doc',
          name: 'Document',
          n: 62,
          l0: '32.3%',
          l1: 'DOCX / PDF',
          l2: 'MD notes',
          l3: 'L2b grounded',
          all: '62 / 192',
          desc: 'Accompanied by one or more reports, meeting notes, or technical briefs (32.3% of 192 tasks'
            + '), testing L2b source faithfulness.',
        },
        {
          k: 'image',
          name: 'Image',
          n: 23,
          l0: '12.0%',
          l1: 'PNG assets',
          l2: 'Diagrams',
          l3: 'Visual fit',
          all: '23 / 192',
          desc: 'Supplied with product photos, technical diagrams, or visual references (12.0% of 192 tasks'
            + '), testing aspect ratio and legibility.',
        },
        {
          k: 'sheet',
          name: 'Spreadsheet',
          n: 10,
          l0: '5.2%',
          l1: 'Multi-tab XLSX',
          l2: 'L2a numeric',
          l3: 'Chart form',
          all: '10 / 192',
          desc: 'Multi-sheet operating or financial tables (5.2% of 192 tasks), testing derived numeric cal'
            + 'culations (L2a) and chart selection.',
        },
        {
          k: 'web',
          name: 'Web page',
          n: 5,
          l0: '2.6%',
          l1: 'HTML snapshots',
          l2: 'L2d search',
          l3: 'Fact check',
          all: '5 / 192',
          desc: 'HTML inputs or web-grounded briefs (2.6% of 192 tasks); '
            + 'overall, 43 tasks (22.4%) require external web verification.',
        },
      ],
    },
    diff: {
      total: 192, unit: 'tasks',
      items: [
        {
          k: 'medium',
          name: 'Medium',
          n: 88,
          desc: '45.8% of 192 tasks; combines multi-section structure constraints, required chart types, or'
            + ' single-document synthesis.',
        },
        {
          k: 'hard',
          name: 'Hard',
          n: 79,
          desc: '41.1% of 192 tasks; involves multi-document synthesis, multi-sheet numeric reasoning, or 1'
            + '5–25 slide decks.',
        },
        {
          k: 'easy',
          name: 'Easy',
          n: 25,
          desc: '13.0% of 192 tasks; focused objectives and clear constraints.',
        },
      ],
    },
  };

  (() => {
    const svgEl = $('#pie-svg');
    const cNum = $('#pie-c-num');
    const cLabel = $('#pie-c-label');
    const cPct = $('#pie-c-pct');
    const detEl = $('#pie-detail');
    if (!svgEl || !detEl) return;
    let curDim = 'topic';

    const polar = (r, angle) => [r * Math.cos(angle), r * Math.sin(angle)];
    function arcPath(rOut, rIn, a0, a1) {
      const large = (a1 - a0) > Math.PI ? 1 : 0;
      const [x0, y0] = polar(rOut, a0);
      const [x1, y1] = polar(rOut, a1);
      const [x2, y2] = polar(rIn, a1);
      const [x3, y3] = polar(rIn, a0);
      return `M ${x0.toFixed(2)} ${y0.toFixed(2)}`
        + ` A ${rOut} ${rOut} 0 ${large} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`
        + ` L ${x2.toFixed(2)} ${y2.toFixed(2)}`
        + ` A ${rIn} ${rIn} 0 ${large} 0 ${x3.toFixed(2)} ${y3.toFixed(2)} Z`;
    }

    function updateDetail(idx) {
      const d = PIE_DATA[curDim];
      const item = d.items[idx];
      const pct = `${(item.n / d.total * 100).toFixed(1)}%`;
      cNum.textContent = pct;
      cLabel.textContent = item.name;
      cPct.textContent = `${item.n} / ${d.total} ${d.unit}`;
      svgEl.dataset.hasActive = 'true';
      svgEl.querySelectorAll('.pie-slice').forEach((slice, j) => {
        slice.setAttribute('data-active', String(j === idx));
      });

      detEl.innerHTML = `
      <div class="pie-detail-top">
        <h3>${item.name}</h3>
        <span class="num">${item.n} / ${d.total} ${d.unit} (${pct})</span>
      </div>
      <p class="pie-desc">${item.desc}</p>
      <p class="pie-hint">${isZh
      ? '点击扇区查看典型任务 →'
      : 'Click any slice to inspect an example task →'}</p>
    `;
    }

    function renderPie(dim) {
      curDim = dim;
      const d = PIE_DATA[dim];
      let angle = 0;
      const gap = 0.022;
      svgEl.innerHTML = d.items.map((item, i) => {
        const span = (item.n / d.total) * Math.PI * 2;
        const a0 = angle + gap / 2; const a1 = angle + span - gap / 2;
        angle += span;
        const color = PIE_PALETTE[i % PIE_PALETTE.length];
        const [lx, ly] = polar(75, (a0 + a1) / 2);
        const label = item.name.replace(/ \(.*?\)/g, '');
        const words = label.split(' ');
        const lines = label.length > 14 && words.length > 1
          ? [words.slice(0, Math.ceil(words.length / 2)).join(' '), words.slice(Math.ceil(words.length / 2)).join(' ')]
          : [label];
        const labelTexts = lines.map((line, j) => {
          const y = ly - 3 + (j - (lines.length - 1) / 2) * 5;
          return `<text class="pie-ring-label" x="${lx}" y="${y}">${line}</text>`;
        }).join('');
        let labelSvg = `<g transform="rotate(90 ${lx} ${ly})">${labelTexts}`
          + `<text class="pie-ring-label pie-ring-count" x="${lx}" y="${ly + 5}">${item.n}</text></g>`;
        if (item.n / d.total < 0.07) {
          const mid = (a0 + a1) / 2;
          const sx = 94 * Math.sin(mid);
          const sy = -94 * Math.cos(mid);
          const tx = item.n / d.total < 0.035 ? 27 : -43;
          const ty = -104;
          labelSvg = '<g transform="rotate(90)" class="pie-callout">'
            + `<path d="M ${sx} ${sy} L ${sx} -97 L ${tx} ${ty + 4}" fill="none"`
            + ` stroke="${color}" stroke-width=".8"/>`
            + `<text class="pie-ring-label" x="${tx}" y="${ty - 3}">${label}</text>`
            + `<text class="pie-ring-label pie-ring-count" x="${tx}" y="${ty + 3}">${item.n}</text></g>`;
        }
        return '<path class="pie-slice" role="button" tabindex="0"'
          + ` aria-label="${item.name}" data-i="${i}"`
          + ` d="${arcPath(94, 54, a0, a1)}" fill="${color}">`
          + `<title>${item.name}: ${item.n} / ${d.total}</title></path>${labelSvg}`;
      }).join('');

      svgEl.querySelectorAll('.pie-slice').forEach((s, i) => {
        s.addEventListener('mouseenter', () => updateDetail(i));
        s.addEventListener('click', () => updateDetail(i));
      });
      updateDetail(0);
      if (!reduceMotion) {
        svgEl.querySelectorAll('.pie-slice').forEach((slice, i) => {
          slice.animate(
            [
              { opacity: 0, transform: 'scale(.84)' },
              { opacity: 1, transform: 'scale(1)' },
            ],
            {
              duration: 550,
              delay: i * 40,
              easing: 'cubic-bezier(.16,1,.3,1)',
              fill: 'backwards',
            },
          );
        });
      }
    }

    document.querySelectorAll('.pie-dim').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.pie-dim').forEach(x => x.setAttribute('aria-pressed', String(x === btn)));
        renderPie(btn.dataset.dim);
      });
    });
    renderPie('topic');
  })();

  /* ---------------- WorkBuddy-style Bar Leaderboard + Full Sortable Table ---------------- */
  (() => {
    const KEYS = ['l0', 'l1', 'l2', 'l3', 'all', 'cost'];
    const best = {};
    KEYS.forEach((k) => {
      const v = MODELS.map(r => r[k]);
      best[k] = k === 'cost' ? Math.min(...v) : Math.max(...v);
    });
    let sortKey = 'all';
    let dir = -1;
    let harness = 'all';
    let chartMetric = 'all';
    const fmt = (k, v) => (k === 'cost' ? `$${v.toFixed(2)}` : v.toFixed(2));

    const METRIC_META = isZh ? {
      all: { desc: '综合总分 = 0.35 × L1 + 0.30 × L2 + 0.35 × L3', max: 100, asc: false },
      l1: { desc: 'L1 结构质量（溢出 · 重叠 · 分辨率）', max: 100, asc: false },
      l2: { desc: 'L2 内容可靠性（数值 · 源文 · 外部事实）', max: 100, asc: false },
      l3: { desc: 'L3 视觉质量（编码 · 配色 · 一致性）', max: 100, asc: false },
      l0: { desc: 'L0 渲染有效率（%）', max: 100, asc: false },
      cost: { desc: '平均单题成本（$ / 题，越低越省）', max: 4.5, asc: true },
    } : {
      all: { desc: 'Overall = 0.35 × L1 + 0.30 × L2 + 0.35 × L3 (out of 100)', max: 100, asc: false },
      l1: { desc: 'L1 Structural quality: overflow, overlap, aspect ratio, and DPI', max: 100, asc: false },
      l2: { desc: 'L2 Content reliability: math, source grounding, and web facts', max: 100, asc: false },
      l3: { desc: 'L3 Visual quality: encoding, contrast, palette harmony, and flow', max: 100, asc: false },
      l0: { desc: 'L0 Render validity (%): share of tasks opening cleanly', max: 100, asc: false },
      cost: { desc: 'Mean cost ($ / task, lower is better, sorted lowest first)', max: 4.5, asc: true },
    };

    const METRIC_PILLS = isZh ? [
      { k: 'all', label: '总分' },
      { k: 'l1', label: 'L1' },
      { k: 'l2', label: 'L2' },
      { k: 'l3', label: 'L3' },
      { k: 'l0', label: 'L0' },
      { k: 'cost', label: '成本' },
    ] : [
      { k: 'all', label: 'Overall' },
      { k: 'l1', label: 'L1' },
      { k: 'l2', label: 'L2' },
      { k: 'l3', label: 'L3' },
      { k: 'l0', label: 'L0' },
      { k: 'cost', label: 'Cost' },
    ];

    function harnessBadgeClass(h) {
      if (h === 'Codex') return 'is-codex';
      if (h === 'Claude Code') return 'is-claude';
      return 'is-opencode';
    }

    function modelTip(r) {
      return (t) => {
        t.append(el('b', '', `${r.m} · ${r.h}`));
        [
          [isZh ? '总分' : 'Overall', r.all.toFixed(2)],
          ['L0', `${r.l0.toFixed(2)}% (${r.valid}/192)`],
          ['L1', r.l1.toFixed(2)],
          ['L2', r.l2.toFixed(2)],
          ['L3', r.l3.toFixed(2)],
          [isZh ? '成本' : 'Cost', `$${r.cost.toFixed(2)}`],
        ].forEach(([k, v]) => {
          const row = el('div', 'tip-row');
          row.append(el('span', '', k), el('strong', '', v));
          t.append(row);
        });
      };
    }

    function formatMetricVal(k, r) {
      if (k === 'cost') return `$${r.cost.toFixed(2)}`;
      if (k === 'l0') return `${r.l0.toFixed(1)}%`;
      return r[k].toFixed(2);
    }

    function renderMainChart() {
      const meta = METRIC_META[chartMetric];
      const wbLb = $('#wbLb');
      const rowsRoot = $('#wbLbRows');
      const explainEl = $('#wbLbExplain');
      const tabsEl = $('#metricSeg');
      if (!rowsRoot) return;
      if (wbLb) wbLb.dataset.activeMetric = chartMetric;
      if (tabsEl) tabsEl.dataset.activeMetric = chartMetric;
      if (explainEl) explainEl.textContent = meta.desc;

      const filtered = MODELS.filter(r => harness === 'all' || r.h === harness);
      const sorted = [...filtered].sort((a, b) => (
        meta.asc ? a[chartMetric] - b[chartMetric] : b[chartMetric] - a[chartMetric]
      ));
      const topVal = sorted.length ? sorted[0][chartMetric] : null;

      rowsRoot.textContent = '';
      sorted.forEach((r, idx) => {
        const isTop = r[chartMetric] === topVal;
        const row = el('div', `wb-lb-row${isTop ? ' is-top' : ''}`);
        row.style.setProperty('--wb-lb-order', String(idx));

        const rank = el('div', 'wb-lb-rank', String(idx + 1));

        const modelBox = el('div', 'wb-lb-model');
        const ico = el('span', 'model-ico');
        ico.setAttribute('aria-hidden', 'true');
        ico.innerHTML = modelIcon(r.m);
        const info = el('div', 'wb-lb-model-info');
        const topLine = el('div', 'wb-lb-model-top');
        topLine.append(el('b', '', r.m));
        topLine.append(el('span', `wb-lb-tg ${harnessBadgeClass(r.h)}`, r.h));
        info.append(topLine);
        modelBox.append(ico, info);

        const barWrap = el('div', 'wb-lb-bar-wrap');
        const bar = el('div', 'wb-lb-bar');
        bar.tabIndex = 0;
        bar.setAttribute('role', 'img');
        const displayVal = chartMetric === 'l0'
          ? `${r.l0.toFixed(2)}%`
          : fmt(chartMetric, r[chartMetric]);
        bar.setAttribute('aria-label', `${r.m}: ${displayVal}`);
        const pct = Math.max(0, Math.min(100, (r[chartMetric] / meta.max) * 100));
        const fill = el('i');
        fill.style.width = '0%';
        bar.append(fill);
        const barVal = el('span', 'wb-lb-bar-val', displayVal);
        barWrap.append(bar, barVal);

        const tipFn = modelTip(r);
        const onTip = e => showTip(e, tipFn);
        row.addEventListener('pointermove', onTip);
        row.addEventListener('pointerleave', hideTip);
        bar.addEventListener('focus', onTip);
        bar.addEventListener('blur', hideTip);

        row.append(rank, modelBox, barWrap);
        rowsRoot.append(row);
        requestAnimationFrame(() => requestAnimationFrame(() => {
          fill.style.width = `${pct}%`;
        }));
      });
    }

    function cell(k, v) {
      const cls = { l1: 'c-l1', l2: 'c-l2', l3: 'c-l3', all: 'c-all' }[k];
      const isBest = v === best[k] ? ' best' : '';
      if (!cls) return `<td><span class="num${isBest}">${fmt(k, v)}</span></td>`;
      return `<td class="${cls}"><div class="cell">`
        + `<span class="v num${isBest}">${fmt(k, v)}</span>`
        + `<span class="bar" aria-hidden="true"><i style="width:${v}%"></i></span>`
        + '</div></td>';
    }

    function renderLB() {
      const tbody = document.querySelector('#lb tbody');
      if (!tbody) return;
      const rows = MODELS
        .filter(r => harness === 'all' || r.h === harness)
        .sort((a, b) => dir * (a[sortKey] - b[sortKey]));
      tbody.innerHTML = rows.map((r, i) => {
        const modelCell = '<td class="model"><div class="model-wrap">'
          + `<span class="model-ico" aria-hidden="true">${modelIcon(r.m)}</span>`
          + `<div>${r.m}<small>${r.h}${r.e ? ` · ${r.e}` : ''}</small></div>`
          + '</div></td>';
        return `<tr><td class="rank num">${i + 1}</td>${modelCell}`
          + `${KEYS.map(k => cell(k, r[k])).join('')}</tr>`;
      }).join('');
      document.querySelectorAll('#lb th[data-k]').forEach((th) => {
        th.toggleAttribute('aria-sort', th.dataset.k === sortKey);
        if (th.dataset.k === sortKey) th.setAttribute('aria-sort', dir < 0 ? 'descending' : 'ascending');
      });
    }

    document.querySelectorAll('#lb th[data-k] button').forEach(b => b.addEventListener('click', () => {
      const { k } = b.parentElement.dataset;
      if (k === sortKey) dir = -dir;
      else {
        sortKey = k; dir = k === 'cost' ? 1 : -1;
      }
      renderLB();
    }));

    function renderCostScatter() {
      const svg = $('#costScatterSvg');
      if (!svg) return;
      const NS = 'http://www.w3.org/2000/svg';
      const mk = (tag, attrs = {}, text = null) => {
        const node = document.createElementNS(NS, tag);
        Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
        if (text !== null) node.textContent = text;
        return node;
      };

      const filtered = MODELS.filter(r => harness === 'all' || r.h === harness);
      svg.textContent = '';

      const W = 760;
      const H = 360;
      const pad = { l: 64, r: 34, t: 28, b: 48 };
      const plotW = W - pad.l - pad.r;
      const plotH = H - pad.t - pad.b;

      const xMin = Math.log10(0.03);
      const xMax = Math.log10(6.2);
      const yMin = 48;
      const yMax = 90;
      const xPos = c => pad.l + ((Math.log10(Math.max(0.03, c)) - xMin) / (xMax - xMin)) * plotW;
      const yPos = v => pad.t + plotH - ((v - yMin) / (yMax - yMin)) * plotH;

      // Soft mint glow filter for Pareto frontier points
      const defs = mk('defs');
      const filter = mk('filter', { id: 'csGlow', x: '-80%', y: '-80%', width: '260%', height: '260%' });
      filter.append(
        mk('feGaussianBlur', { stdDeviation: '5', result: 'blur' }),
        mk('feMerge', {}),
      );
      filter.lastChild.append(
        mk('feMergeNode', { in: 'blur' }),
        mk('feMergeNode', { in: 'SourceGraphic' }),
      );
      defs.append(filter);
      svg.append(defs);

      // Dashed gridlines
      const xTicks = [0.05, 0.1, 0.2, 0.5, 1, 2, 5];
      xTicks.forEach((tk) => {
        const x = xPos(tk);
        svg.append(mk('line', { class: 'cs-grid', x1: x, y1: pad.t, x2: x, y2: pad.t + plotH }));
        svg.append(mk('text', { class: 'cs-tick', x, y: pad.t + plotH + 16, 'text-anchor': 'middle' }, `$${tk}`));
      });
      const yTicks = [50, 60, 70, 80, 90];
      yTicks.forEach((tk) => {
        const y = yPos(tk);
        svg.append(mk('line', { class: 'cs-grid', x1: pad.l, y1: y, x2: pad.l + plotW, y2: y }));
        if (tk <= 85) {
          svg.append(mk('text', { class: 'cs-tick', x: pad.l - 10, y: y + 3.5, 'text-anchor': 'end' }, String(tk)));
        }
      });

      // Axis titles
      svg.append(mk('text', {
        class: 'cs-axis-title',
        x: pad.l + plotW / 2,
        y: H - 10,
        'text-anchor': 'middle',
      }, isZh ? '单题成本 ($ / 题，对数刻度)  →' : 'Cost per task ($ / task, log scale)  →'));

      svg.append(mk('text', {
        class: 'cs-axis-title',
        x: 18,
        y: pad.t + plotH / 2,
        'text-anchor': 'middle',
        transform: `rotate(-90 18 ${pad.t + plotH / 2})`,
      }, isZh ? '综合总分 (0–100)  →' : 'Overall Score (0–100)  →'));

      // Compute Pareto frontier (lowest cost, highest score)
      const byCost = [...filtered].sort((a, b) => a.cost - b.cost);
      const paretoSet = new Set();
      let maxSoFar = -Infinity;
      byCost.forEach((r) => {
        if (r.all > maxSoFar) {
          paretoSet.add(r.m);
          maxSoFar = r.all;
        }
      });

      // Per-model label offsets to guarantee zero overlap
      const OFFSETS = {
        'Claude-Opus-5-5': { dx: 0, dy: -16, anchor: 'middle' },
        'GPT-6-Astra': { dx: 0, dy: 18, anchor: 'middle' },
        'GPT-6.1-Sol': { dx: 0, dy: -16, anchor: 'middle' },
        Hy4: { dx: 10, dy: -5, anchor: 'start' },
        'DeepSeek-V4.1-Flash-1017': { dx: 12, dy: 13, anchor: 'start' },
        'Claude-Sonnet-5-5': { dx: -14, dy: 4, anchor: 'end' },
        'Hy4-Flash': { dx: 14, dy: 4, anchor: 'start' },
        'Kimi-K3': { dx: -10, dy: 4, anchor: 'end' },
        'GLM-5.3-Flash': { dx: 10, dy: 4, anchor: 'start' },
        'Qwen3.7-Plus': { dx: -10, dy: 14, anchor: 'end' },
        'DeepSeek-V4-Pro': { dx: 10, dy: 4, anchor: 'start' },
        'GPT-5.6-Luna': { dx: 10, dy: 4, anchor: 'start' },
      };

      // Draw non-Pareto first, then Pareto on top
      const ordered = [...filtered].sort((a, b) => Number(paretoSet.has(a.m)) - Number(paretoSet.has(b.m)));
      ordered.forEach((r) => {
        const isPareto = paretoSet.has(r.m);
        const cx = xPos(r.cost);
        const cy = yPos(r.all);
        const g = mk('g', { class: 'cs-dot', tabindex: '0', role: 'img', 'aria-label': `${r.m}: $${r.cost.toFixed(2)}, ${r.all.toFixed(2)}` });

        if (isPareto) {
          g.append(mk('circle', { cx, cy, r: 12, fill: 'rgba(40,184,148,.18)' }));
          g.append(mk('circle', { cx, cy, r: 6.5, class: 'cs-dot-pareto', filter: 'url(#csGlow)' }));
        } else {
          g.append(mk('circle', { cx, cy, r: 5, class: 'cs-dot-muted' }));
        }

        const off = OFFSETS[r.m] || { dx: 10, dy: 4, anchor: 'start' };
        g.append(mk('text', {
          class: isPareto ? 'cs-label-pareto' : 'cs-label',
          x: cx + off.dx,
          y: cy + off.dy,
          'text-anchor': off.anchor,
        }, r.m));

        const tipFn = modelTip(r);
        const onTip = e => showTip(e, tipFn);
        g.addEventListener('pointermove', onTip);
        g.addEventListener('pointerleave', hideTip);
        g.addEventListener('focus', onTip);
        g.addEventListener('blur', hideTip);
        svg.append(g);
      });
    }

    document.querySelectorAll('#harnessSeg button').forEach(b => b.addEventListener('click', () => {
      harness = b.dataset.h;
      document.querySelectorAll('#harnessSeg button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
      renderMainChart();
      renderCostScatter();
      renderLB();
    }));

    document.querySelectorAll('#metricSeg button').forEach(b => b.addEventListener('click', () => {
      chartMetric = b.dataset.m;
      document.querySelectorAll('#metricSeg button').forEach((x) => {
        const active = x === b;
        x.setAttribute('aria-selected', String(active));
        x.setAttribute('aria-pressed', String(active));
      });
      renderMainChart();
    }));

    renderMainChart();
    renderCostScatter();
    renderLB();
  })();

  /* ---------------- BibTeX copy ---------------- */
  (() => {
    const btn = $('#copyBib'); const bib = $('#bib');
    if (!btn || !bib) return;
    const origLabel = btn.textContent;
    btn.addEventListener('click', () => {
      const txt = bib.textContent;
      const done = (m) => {
        btn.textContent = m; setTimeout(() => {
          btn.textContent = origLabel;
        }, 1800);
      };
      const fallback = () => {
        const r = document.createRange();
        r.selectNodeContents(bib);
        const s = window.getSelection();
        s.removeAllRanges();
        s.addRange(r);
        done(isZh ? '已全选，请按 ⌘C' : 'Selected, press ⌘C');
      };
      try {
        navigator.clipboard.writeText(txt).then(() => done(isZh ? '已复制' : 'Copied'), fallback);
      } catch (_) {
        fallback();
      }
    });
  })();
})();
