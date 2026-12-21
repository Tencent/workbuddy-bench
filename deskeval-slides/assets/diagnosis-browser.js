(() => {
  const root = document.getElementById('diagnosis-browser');
  if (!root || !window.DESKEVAL_DIAGNOSIS) return;
  const lang = document.documentElement.lang.startsWith('zh') ? 'zh' : 'en';
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const AUTO_MS = 3400;

  const tasks = window.DESKEVAL_DIAGNOSIS.tasks.map(task => ({ ...task,
    models: task.models.map(model => ({ ...model, totalPages: model.totalPages || model.pages.length,
      defaultPage: 0, pages: model.pages.filter(page => page.issues.length > 0),
    })).filter(model => model.pages.length > 0),
  })).filter(task => task.models.length > 0);

  const copy = lang === 'zh' ? {
    noReview: '该页未收录精选问题，不代表该页没有问题。可点击带圆点的缩略图查看已核对的标注。',
    noIssues: '该页的已收录诊断记录中没有问题标注。',
    overview: '整页观察', localized: '框选区域', marked: '有问题标注',
    play: '自动演示', pause: '暂停演示',
    playLabel: '开始自动切换页面与标注', pauseLabel: '暂停自动切换',
  } : {
    noReview: 'No curated findings for this slide; this does not imply it is issue-free. '
      + 'Dotted thumbnails indicate slides with verified annotations.',
    noIssues: 'The available diagnosis record contains no findings for this slide.',
    overview: 'Whole-slide finding', localized: 'Highlighted region', marked: 'Has annotations',
    play: 'Auto-play', pause: 'Pause',
    playLabel: 'Start automatic slide and finding tour', pauseLabel: 'Pause automatic tour',
  };

  const ICONS = {
    play: '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">'
      + '<path d="M4.2 2.6a.6.6 0 0 1 .9-.5l8.1 5.4a.6.6 0 0 1 0 1L5.1 13.9a.6.6 0 0 1-.9-.5V2.6Z"/></svg>',
    pause: '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">'
      + '<rect x="3.5" y="2.5" width="3.2" height="11" rx="1"/>'
      + '<rect x="9.3" y="2.5" width="3.2" height="11" rx="1"/></svg>',
  };

  const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\'': '&#39;' };
  const escape = value => String(value).replace(/[&<>"']/g, c => HTML_ESCAPES[c]);
  const taskButtons = root.querySelector('.dx-tasks');
  const modelButtons = root.querySelector('.dx-models');
  const taskSummary = root.querySelector('.dx-summary');
  const strip = root.querySelector('.dx-filmstrip');
  const viewer = root.querySelector('.dx-viewer');
  const issuesPanel = root.querySelector('.dx-issues');
  const pageLabel = root.querySelector('.dx-page-label');
  const pagination = root.querySelector('.dx-pagination');
  const shell = root.querySelector('.dx-shell') || root;

  const previous = root.querySelector('.dx-prev');
  const next = root.querySelector('.dx-next');
  const marks = root.querySelector('.dx-show-marks');

  // Inject compact play/pause control next to pagination
  const playBtn = document.createElement('button');
  playBtn.type = 'button';
  playBtn.className = 'dx-play';
  if (pagination) pagination.prepend(playBtn);

  // Subtle progress bar docked at bottom of slide viewer
  const progressBar = document.createElement('div');
  progressBar.className = 'dx-progress';
  progressBar.setAttribute('aria-hidden', 'true');
  progressBar.style.setProperty('--dx-dur', `${AUTO_MS}ms`);
  const progressFill = document.createElement('i');
  progressBar.append(progressFill);

  const memory = new Map();
  let taskIndex = 0;
  let modelId = 'glm-5_3-flash';
  let pageIndex = 0;
  let issueIndex = 0;
  let renderToken = 0;
  let hasMounted = false;
  let hasEnteredView = false;

  // Autoplay state
  let autoEnabled = !reduceMotion;
  let inView = false;
  let hovered = false;
  let zoomOpen = false;
  let autoTimer = null;
  let remainingMs = AUTO_MS;
  let stepStartedAt = 0;

  const currentTask = () => tasks[taskIndex];
  const currentDeck = () => currentTask().models.find(model => model.id === modelId);
  const currentPage = () => currentDeck().pages[pageIndex];
  const key = () => `${currentTask().id}/${modelId}`;
  const pageName = n => (lang === 'zh' ? `第 ${n} 页` : `Slide ${n}`);

  function preloadImage(src) {
    if (!src) return;
    const img = new Image();
    img.decoding = 'async';
    img.src = src;
  }

  function preloadUpcoming() {
    const task = currentTask();
    const deck = currentDeck();
    if (pageIndex + 1 < deck.pages.length) {
      preloadImage(deck.pages[pageIndex + 1].image);
    } else if (task.models.length > 1) {
      const mIdx = task.models.findIndex(m => m.id === modelId);
      const nextModel = task.models[(mIdx + 1) % task.models.length];
      if (nextModel && nextModel.pages[0]) preloadImage(nextModel.pages[0].image);
    }
  }

  function updatePlayButton() {
    playBtn.setAttribute('aria-pressed', String(autoEnabled));
    playBtn.setAttribute('aria-label', autoEnabled ? copy.pauseLabel : copy.playLabel);
    playBtn.innerHTML = `${autoEnabled ? ICONS.pause : ICONS.play}<span>${autoEnabled ? copy.pause : copy.play}</span>`;
  }

  function isFlowing() {
    return autoEnabled && inView && !hovered && !zoomOpen && !document.hidden;
  }

  function restartProgressBar(durationMs = AUTO_MS) {
    progressBar.classList.remove('is-running', 'is-paused');
    if (!autoEnabled) {
      progressBar.classList.remove('is-active');
      return;
    }
    progressBar.style.setProperty('--dx-dur', `${durationMs}ms`);
    progressBar.classList.add('is-active');
    void progressFill.offsetWidth; // restart CSS keyframe cleanly
    progressBar.classList.add('is-running');
    if (!isFlowing()) progressBar.classList.add('is-paused');
  }

  function clearTimer() {
    if (autoTimer) {
      clearTimeout(autoTimer);
      autoTimer = null;
    }
  }

  function scheduleNext(reset = true, customMs = null) {
    clearTimer();
    if (reset) {
      remainingMs = customMs !== null ? customMs : AUTO_MS;
      restartProgressBar(remainingMs);
    }
    if (!isFlowing()) {
      if (autoEnabled) progressBar.classList.add('is-paused');
      return;
    }
    progressBar.classList.remove('is-paused');
    stepStartedAt = performance.now();
    autoTimer = setTimeout(() => {
      autoTimer = null;
      advanceAuto();
    }, remainingMs);
  }

  function pauseTemporarily() {
    if (!autoTimer) return;
    const elapsed = performance.now() - stepStartedAt;
    remainingMs = Math.max(400, remainingMs - elapsed);
    clearTimer();
    progressBar.classList.add('is-paused');
  }

  function resumeTemporarily() {
    if (isFlowing() && !autoTimer) {
      scheduleNext(false);
    }
  }

  function stopAuto() {
    if (!autoEnabled) return;
    autoEnabled = false;
    clearTimer();
    updatePlayButton();
    progressBar.classList.remove('is-active', 'is-running', 'is-paused');
  }

  function startAuto() {
    autoEnabled = true;
    inView = true;
    updatePlayButton();
    scheduleNext(true);
  }

  function advanceAuto() {
    const task = currentTask();
    const deck = currentDeck();
    const page = currentPage();
    if (issueIndex + 1 < page.issues.length) {
      selectIssue(issueIndex + 1, { pulse: true });
      scheduleNext(true);
      return;
    }
    if (pageIndex + 1 < deck.pages.length) {
      selectPage(pageIndex + 1, { scroll: true, transition: 'next' });
      scheduleNext(true);
      return;
    }
    if (task.models.length > 1) {
      const mIdx = task.models.findIndex(m => m.id === modelId);
      const nextModel = task.models[(mIdx + 1) % task.models.length];
      modelId = nextModel.id;
      memory.set(key(), 0);
      renderDeck({ transition: 'fade' });
      scheduleNext(true);
      return;
    }
    // Single-model fallback: cycle back to first slide/issue
    selectPage(0, { scroll: true, transition: 'next' });
    scheduleNext(true);
  }

  function renderRegions({ animateEnter = false, pulseSelected = false } = {}) {
    viewer.querySelectorAll('.dx-region').forEach(region => region.remove());
    if (!marks.checked) return;
    const page = currentPage();
    page.issues.forEach((issue, findingIndex) => {
      const isSelected = findingIndex === issueIndex;
      issue.boxes.forEach((box, boxIdx) => {
        const region = document.createElement('span');
        region.className = 'dx-region';
        if (animateEnter && !reduceMotion) {
          region.classList.add('is-entering');
          region.style.animationDelay = `${100 + findingIndex * 55 + boxIdx * 25}ms`;
        } else if (pulseSelected && isSelected && !reduceMotion) {
          region.classList.add('is-pulsing');
        }
        region.dataset.level = issue.level;
        region.dataset.selected = String(isSelected);
        region.style.left = `${box[0] / 10}%`;
        region.style.top = `${box[1] / 10}%`;
        region.style.width = `${(box[2] - box[0]) / 10}%`;
        region.style.height = `${(box[3] - box[1]) / 10}%`;
        region.setAttribute('aria-hidden', 'true');
        const badge = document.createElement('b');
        badge.textContent = findingIndex + 1;
        region.append(badge);
        viewer.append(region);
      });
    });
  }

  function selectIssue(index, { pulse = true } = {}) {
    issueIndex = index;
    issuesPanel.querySelectorAll('.dx-finding').forEach((button, i) => {
      button.setAttribute('aria-pressed', String(i === index));
      if (i === index) button.scrollIntoView({ block: 'nearest', behavior: reduceMotion ? 'instant' : 'smooth' });
    });
    renderRegions({ animateEnter: false, pulseSelected: pulse });
  }

  function swapSlideImage(page, transition) {
    renderToken += 1;
    const token = renderToken;
    const altText = `${currentTask().title[lang]} · ${currentDeck().name} · ${pageName(page.number)}`;
    const nextImg = document.createElement('img');
    nextImg.className = 'dx-slide';
    nextImg.loading = 'eager';
    nextImg.decoding = 'async';
    nextImg.fetchPriority = !hasMounted ? 'high' : 'auto';
    nextImg.alt = altText;
    nextImg.src = page.image;

    const syncAspect = () => {
      if (token === renderToken && nextImg.naturalWidth && nextImg.naturalHeight) {
        viewer.style.aspectRatio = `${nextImg.naturalWidth} / ${nextImg.naturalHeight}`;
      }
    };

    let committed = false;
    const isInitialMount = !hasMounted;

    const commit = () => {
      if (committed || token !== renderToken) return;
      committed = true;
      const oldSlides = Array.from(viewer.querySelectorAll('.dx-slide'));
      const animateSlide = !reduceMotion && hasMounted && oldSlides.length > 0 && transition !== 'none';

      if (animateSlide) {
        let cls = 'is-enter-fade';
        if (transition === 'prev') cls = 'is-enter-prev';
        else if (transition === 'next') cls = 'is-enter-next';
        nextImg.classList.add(cls);
        oldSlides.forEach((old) => {
          old.classList.remove('is-enter-next', 'is-enter-prev', 'is-enter-fade');
          old.classList.add('is-leaving');
          setTimeout(() => old.remove(), 340);
        });
      } else {
        oldSlides.forEach(old => old.remove());
      }

      if (!nextImg.complete) {
        viewer.classList.add('is-loading');
      } else {
        viewer.classList.remove('is-loading');
        syncAspect();
      }
      nextImg.addEventListener('load', () => {
        if (token !== renderToken) return;
        viewer.classList.remove('is-loading');
        syncAspect();
      }, { once: true });
      nextImg.addEventListener('error', () => {
        if (token === renderToken) viewer.classList.remove('is-loading');
      }, { once: true });

      const refNode = viewer.querySelector('.dx-region') || (progressBar.parentNode === viewer ? progressBar : null);
      viewer.insertBefore(nextImg, refNode);
      if (progressBar.parentNode !== viewer) viewer.append(progressBar);
      renderRegions({ animateEnter: animateSlide || isInitialMount, pulseSelected: false });
      hasMounted = true;
      preloadUpcoming();
    };

    if (isInitialMount || transition === 'none' || nextImg.complete) {
      commit();
      return;
    }
    const fallbackTimer = setTimeout(commit, 180);
    const done = () => {
      clearTimeout(fallbackTimer);
      commit();
    };
    nextImg.addEventListener('load', done, { once: true });
    nextImg.addEventListener('error', done, { once: true });
    if (typeof nextImg.decode === 'function') {
      nextImg.decode().then(done, () => {});
    }
  }

  function selectPage(index, options = {}) {
    const scroll = typeof options === 'boolean' ? options : (options.scroll ?? true);
    const prevIdx = pageIndex;
    const nextIdx = Math.max(0, Math.min(currentDeck().pages.length - 1, index));
    let transition = typeof options === 'object' && options.transition ? options.transition : 'fade';
    if (typeof options === 'boolean' || !options.transition) {
      if (!hasMounted) {
        transition = 'none';
      } else if (nextIdx > prevIdx) {
        transition = 'next';
      } else if (nextIdx < prevIdx) {
        transition = 'prev';
      } else {
        transition = 'fade';
      }
    }

    pageIndex = nextIdx;
    issueIndex = 0;
    memory.set(key(), pageIndex);
    const page = currentPage();

    const slideTotal = currentDeck().pages.length;
    pageLabel.textContent = `${pageName(page.number)} (${pageIndex + 1}/${slideTotal})`;
    previous.disabled = pageIndex === 0;
    next.disabled = pageIndex === slideTotal - 1;
    strip.querySelectorAll('.dx-thumbnail').forEach((button, i) => {
      button.setAttribute('aria-pressed', String(i === pageIndex));
      if (scroll && i === pageIndex) {
        button.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: reduceMotion ? 'instant' : 'smooth' });
      }
    });

    const animateCards = hasMounted && !reduceMotion;
    issuesPanel.innerHTML = page.issues.length ? page.issues.map((issue, i) => {
      const enterCls = animateCards ? ' is-entering' : '';
      const delayAttr = animateCards ? ` style="animation-delay:${i * 45}ms"` : '';
      const code = escape(issue.rubricCode || issue.code);
      return `<button type="button" class="dx-finding${enterCls}"${delayAttr}`
        + ` data-level="${issue.level}" aria-pressed="${i === 0}" data-issue="${i}">`
        + `<span class="dx-finding-head"><b class="dx-issue-number">${i + 1}</b>`
        + `<strong>${escape(issue.title[lang])}</strong></span>`
        + `<span class="dx-finding-text">${escape(issue.text[lang])}</span>`
        + `<span class="dx-finding-location"><b>${issue.level}</b> · ${code}</span>`
        + '</button>';
    }).join('')
      : `<p class="dx-empty">${page.reviewed ? copy.noIssues : copy.noReview}</p>`;

    swapSlideImage(page, transition);
  }

  function renderDeck({ transition = 'fade' } = {}) {
    const task = currentTask();
    const deck = currentDeck();
    taskButtons.querySelectorAll('button').forEach((button, i) => {
      button.setAttribute('aria-pressed', String(i === taskIndex));
    });
    modelButtons.innerHTML = task.models.map((model) => {
      const count = model.pages.reduce((n, p) => n + p.issues.length, 0);
      return `<button type="button" class="dx-model" aria-pressed="${model.id === modelId}"`
        + ` data-model="${model.id}">${escape(model.name)} <small>· ${count}</small></button>`;
    }).join('');
    const selLabel = lang === 'zh' ? ' 个问题页 / 原稿 ' : ' selected / ';
    const pagesSuffix = lang === 'zh' ? ' 页' : ' slides';
    const promptToggle = lang === 'zh' ? '查看完整示例 Prompt' : 'View full task prompt';
    const promptHtml = task.fullPrompt
      ? `<details class="dx-prompt-box"><summary>${promptToggle}</summary><pre class="dx-prompt-text">${escape(task.fullPrompt)}</pre></details>`
      : '';
    taskSummary.innerHTML = `<div><strong>${escape(task.description[lang])}</strong></div>`
      + `<span>${escape(task.id)} · ${deck.pages.length}${selLabel}${deck.totalPages}${pagesSuffix}</span>`
      + promptHtml;
    strip.innerHTML = deck.pages.map((page, i) => `<button type="button" class="dx-thumbnail" data-page="${i
    }" aria-pressed="false" aria-label="${pageName(page.number)}${page.issues.length ? ` · ${copy.marked}` : ''}">`
      + `<img src="${page.image}" decoding="async" alt=""><span>${pageName(page.number)
      }${page.issues.length ? '<i aria-hidden="true"></i>' : ''}</span></button>`).join('');
    selectPage(memory.get(key()) ?? deck.defaultPage, { scroll: false, transition: hasMounted ? transition : 'none' });
    strip.scrollLeft = pageIndex * 136;
  }

  taskButtons.innerHTML = tasks.map((task, i) => `<button type="button" class="dx-task" data-task="${i
  }" aria-pressed="false">${escape(task.title[lang])}</button>`).join('');

  taskButtons.addEventListener('click', (event) => {
    const button = event.target.closest('[data-task]');
    if (!button) return;
    stopAuto();
    taskIndex = Number(button.dataset.task);
    if (!currentTask().models.some(model => model.id === modelId)) modelId = currentTask().models[0].id;
    renderDeck({ transition: 'fade' });
  });

  modelButtons.addEventListener('click', (event) => {
    const button = event.target.closest('[data-model]');
    if (!button) return;
    stopAuto();
    modelId = button.dataset.model;
    renderDeck({ transition: 'fade' });
  });

  strip.addEventListener('click', (event) => {
    const button = event.target.closest('[data-page]');
    if (!button) return;
    stopAuto();
    selectPage(Number(button.dataset.page), { scroll: true });
  });

  strip.addEventListener('keydown', (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    stopAuto();
    selectPage(pageIndex + (event.key === 'ArrowRight' ? 1 : -1), { scroll: true });
    strip.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  });

  issuesPanel.addEventListener('click', (event) => {
    const button = event.target.closest('[data-issue]');
    if (!button) return;
    stopAuto();
    selectIssue(Number(button.dataset.issue), { pulse: true });
  });

  previous.addEventListener('click', () => {
    stopAuto();
    selectPage(pageIndex - 1, { scroll: true, transition: 'prev' });
  });

  next.addEventListener('click', () => {
    stopAuto();
    selectPage(pageIndex + 1, { scroll: true, transition: 'next' });
  });

  playBtn.addEventListener('click', () => {
    if (autoEnabled) stopAuto();
    else startAuto();
  });

  marks.addEventListener('change', () => renderRegions({ animateEnter: true }));

  shell.addEventListener('mouseenter', () => {
    hovered = true;
    pauseTemporarily();
  });
  shell.addEventListener('mouseleave', () => {
    hovered = false;
    resumeTemporarily();
  });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) pauseTemporarily();
    else resumeTemporarily();
  });

  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver((entries) => {
      const visible = entries.some(e => e.isIntersecting);
      if (visible === inView) return;
      inView = visible;
      if (inView) {
        if (!hasEnteredView) {
          hasEnteredView = true;
          if (!reduceMotion && hasMounted) {
            renderRegions({ animateEnter: true, pulseSelected: true });
          }
          if (autoEnabled) scheduleNext(true, 1600);
        } else if (autoEnabled) {
          scheduleNext(true);
        }
      } else {
        pauseTemporarily();
      }
    }, { threshold: 0.15 });
    io.observe(shell);
  } else {
    inView = true;
  }

  const zoom = document.createElement('dialog');
  zoom.className = 'dx-zoom';
  zoom.setAttribute('aria-label', lang === 'zh' ? 'PPT 放大预览' : 'Enlarged slide');
  document.body.append(zoom);
  viewer.setAttribute('role', 'button');
  viewer.tabIndex = 0;
  viewer.setAttribute('aria-label', lang === 'zh' ? '点击放大 PPT' : 'Enlarge slide');

  function openZoom() {
    zoomOpen = true;
    pauseTemporarily();
    const closeLabel = lang === 'zh' ? '关闭' : 'Close';
    zoom.innerHTML = `<button class="dx-zoom-close" type="button" aria-label="${closeLabel}">×</button>`;
    const copyViewer = viewer.cloneNode(true);
    copyViewer.removeAttribute('role');
    copyViewer.removeAttribute('tabindex');
    copyViewer.removeAttribute('aria-label');
    copyViewer.querySelectorAll('.is-leaving, .dx-progress').forEach(n => n.remove());
    copyViewer.querySelectorAll('.dx-slide, .dx-region').forEach((n) => {
      n.classList.remove('is-enter-next', 'is-enter-prev', 'is-enter-fade', 'is-entering', 'is-pulsing');
      n.style.removeProperty('animation-delay');
    });
    zoom.append(copyViewer);
    zoom.querySelector('button').onclick = () => zoom.close();
    zoom.showModal();
  }

  zoom.addEventListener('close', () => {
    zoomOpen = false;
    resumeTemporarily();
  });
  viewer.addEventListener('click', openZoom);
  viewer.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      openZoom();
    }
  });
  zoom.addEventListener('click', (e) => {
    if (e.target === zoom) zoom.close();
  });

  if (tasks.length && !tasks[0].models.some(m => m.id === modelId)) {
    modelId = tasks[0].models[0].id;
  }
  updatePlayButton();
  renderDeck({ transition: 'none' });
  if (autoEnabled && inView) scheduleNext(true);
})();
