// The score plots use the table's measured 1.0 values. The token plot shares
// the palette, tabs and tooltips, but uses scores from its own paired runs.
const benchPlots = (() => {
  const en = document.documentElement.lang.startsWith('en');
  // Artificial Analysis provider colors at 96% of their original HSL saturation.
  // Only the bar fills receive a white tint.
  const colors = {
    Alibaba: {hue: '#FA711D'},
    Anthropic: {hue: '#CA795E'},
    DeepSeek: {hue: '#2646E2', ink: 'white'},
    MiniMax: {hue: '#E7396A'},
    'Moonshot AI': {hue: '#097AF9'},
    OpenAI: {hue: '#1F1F1F', ink: 'white'},
    StepFun: {hue: '#05F0E3'},
    Tencent: {hue: '#5FB9FC'},
    Xiaomi: {hue: '#FA6A05'},
    Zhipu: {hue: '#207FF4'},
  };
  const color = model => colors[model.vendor] || {hue: '#4F635C', ink: 'white'};
  const tip = document.getElementById('metric-tip');
  let current, linked;
  function clear() {
    if (!current) return;
    tip.hidden = true;
    current.classList.remove('is-current');
    linked?.classList.remove('is-linked');
    current = linked = null;
  }
  function show(button, model, details) {
    clear();
    current = button;
    current.classList.add('is-current');
    linked = document.querySelector(`.lb-table [data-model="${CSS.escape(model.key)}"]`);
    linked?.classList.add('is-linked');
    tip.innerHTML = `<div class="tip-title">${WBModel.render(model.label, model.brand || model.vendor)}</div>${details()}`;
    tip.hidden = false;
    const rect = (button.querySelector('.metric-bar') || button).getBoundingClientRect();
    const x = rect.right + 8 + tip.offsetWidth < innerWidth - 8 ? rect.right + 8 : rect.left - 8 - tip.offsetWidth;
    tip.style.left = Math.max(8, Math.min(x, innerWidth - tip.offsetWidth - 8)) + 'px';
    const mast = document.querySelector('.bench-mast').offsetHeight;
    tip.style.top = Math.max(8, Math.min(Math.max(mast + 8, rect.top + 4), innerHeight - tip.offsetHeight - 8)) + 'px';
  }

  // Selection survives pointer exit, scrolling and rebuilding either track panel.
  let provider = null;
  function updateSelection() {
    for (const button of document.querySelectorAll('.board-body [data-provider]')) {
      const matched = button.dataset.provider === provider;
      button.setAttribute('aria-pressed', matched);
      button.classList.toggle('is-muted', !!provider && !matched && !button.closest('.board-legend'));
    }
    const notice = document.querySelector('.te-absent');
    if (notice) {
      const points = document.querySelectorAll('.te-point');
      notice.hidden = !provider || [...points].some(point => point.dataset.provider === provider);
      if (!notice.hidden) notice.textContent = provider + (en ? ' · No measurements ×' : ' · 暂无实测 ×');
    }
  }
  function choose(name) {
    clear();
    provider = name === provider ? null : name;
    updateSelection();
  }
  const legend = document.querySelector('.board-legend');
  legend.addEventListener('click', event => {
    const button = event.target.closest('[data-provider]');
    if (button) choose(button.dataset.provider);
  });

  // One keyboard stop per chart. Model labels, logos and bars share a target.
  function bind(button, index, model, details) {
    button.type = 'button';
    button.tabIndex = index ? -1 : 0;
    button.dataset.provider = model.vendor;
    const {hue, ink} = color(model);
    button.style.setProperty('--hue', hue);
    if (ink) button.style.setProperty('--score-ink', ink);
    const open = () => show(button, model, details);
    button.addEventListener('pointerenter', e => { if (e.pointerType === 'mouse') open(); });
    button.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') clear(); });
    button.addEventListener('click', event => {
      choose(model.vendor);
      if (event.pointerType === 'touch') open();
    });
    button.addEventListener('blur', clear);
    button.addEventListener('focus', () => {
      const previous = button.parentElement.querySelector('button[tabindex="0"]');
      if (previous) previous.tabIndex = -1;
      button.tabIndex = 0;
      if (button.matches(':focus-visible')) open();
    });
    button.addEventListener('keydown', event => {
      const buttons = [...button.parentElement.querySelectorAll('button')];
      const next = {
        ArrowLeft: buttons[index - 1], ArrowRight: buttons[index + 1],
        Home: buttons[0], End: buttons[buttons.length - 1],
      }[event.key];
      if (next) {
        event.preventDefault();
        next.focus();
      }
    });
  }
  document.addEventListener('pointerdown', event => { if (!current?.contains(event.target)) clear(); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') choose(null); });
  window.addEventListener('scroll', clear, {passive: true, capture: true});
  window.addEventListener('resize', clear);

  // Resume the selections only on a language switch.
  const storageKey = 'bench:languageMetric';
  const language = document.querySelector('.bench-mast [data-language]');
  const selected = {};
  let resume;
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey));
    sessionStorage.removeItem(storageKey);
    if (saved?.path === location.pathname && Date.now() - saved.time < 10000) {
      resume = saved;
      if (PUBLIC_MODELS.some(model => model.vendor === saved.provider)) provider = saved.provider;
    }
  } catch (_) {}
  language?.addEventListener('click', event => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    try {
      sessionStorage.setItem(storageKey, JSON.stringify({
        path: language.pathname, selected, provider, sort: SORT, time: Date.now()
      }));
    } catch (_) {}
  });
  function tabs(sectionId, tracks, render) {
    const section = document.getElementById(sectionId);
    const list = section.querySelector('[role=tablist]');
    const panel = section.querySelector('[role=tabpanel]');
    const buttons = tracks.map((track, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.id = sectionId + '-' + track.short;
      button.textContent = track.short;
      button.setAttribute('role', 'tab');
      button.setAttribute('aria-controls', panel.id);
      button.addEventListener('click', () => select(index));
      button.addEventListener('keydown', event => {
        const count = tracks.length;
        const next = {
          ArrowLeft: (index + count - 1) % count, ArrowRight: (index + 1) % count,
          Home: 0, End: count - 1,
        }[event.key];
        if (next == null) return;
        event.preventDefault();
        buttons[next].focus();
        select(next);
      });
      return button;
    });
    function select(index, initial = false) {
      clear();
      selected[sectionId] = tracks[index].short;
      buttons.forEach((button, i) => {
        button.tabIndex = i === index ? 0 : -1;
        button.setAttribute('aria-selected', i === index);
      });
      panel.setAttribute('aria-labelledby', buttons[index].id);
      render(tracks[index], initial);
      updateSelection();
    }
    list.replaceChildren(...buttons);
    select(Math.max(0, tracks.findIndex(track => track.short === resume?.selected?.[sectionId])), true);
  }
  return {en, color, bind, tabs, choose, sort: resume?.sort};
})();

(() => {
  if (typeof SUMMARY === 'undefined' || !SUMMARY?.rows.length || !SUMMARY.cols.length) return;
  const {en, color, bind, tabs, sort} = benchPlots;
  const avg = {name: '__avg', short: 'Avg'};
  const tracks = SUMMARY.cols.map(c => c.track);
  const metrics = [avg, ...tracks];
  const score = (row, metric) => metric === avg ? row.avg : row.cells[metric.name];
  const missing = en ? 'N/A' : '缺测';
  const percentage = num => num == null ? missing : num.toFixed(1) + '%';
  const nameOf = row => WBModel.label(row.model.label);

  const providers = new Map();
  for (const {model} of SUMMARY.rows) {
    const item = providers.get(model.vendor) || {hue: color(model).hue, count: 0};
    item.count++;
    providers.set(model.vendor, item);
  }
  const list = [...providers].sort(([a], [b]) => a.localeCompare(b, 'en'));
  document.querySelector('.board-legend').innerHTML = `
    <h2>${en ? 'Provider' : '机构'}<span>${en ? 'Models' : '模型数'}</span></h2>
    <ul>${list.map(([name, item]) => `<li>
      <button type="button" data-provider="${escapeHtml(name)}" style="--hue:${item.hue}">${escapeHtml(name)}<span>${item.count}</span></button>
    </li>`).join('')}</ul>`;

  // Keep version suffixes, including the date of each Flash checkpoint, legible.
  function caption(row) {
    const name = nameOf(row);
    const parts = name.length > 13 && name.match(/^(.+?)(?:-| )((?:Flash|Preview|Pro)\b.*|[0-9.]+)$/);
    return parts ? escapeHtml(parts[1]) + '<br>' + escapeHtml(parts[2]) : escapeHtml(name);
  }

  function scaleFor(rows, metric) {
    const values = rows.map(row => score(row, metric)).filter(Number.isFinite);
    const min = values.length ? Math.min(...values) : 0;
    const max = values.length ? Math.max(...values) : 100;
    const step = max - min > 35 ? 10 : 5;
    const low = Math.max(0, Math.floor((min - 2) / step) * step);
    // Limit extra headroom on track charts, but keep scores above 85% to scale.
    const topTick = Math.min(metric === avg ? 100 : 85, Math.ceil((max + 2) / step) * step);
    const high = Math.max(topTick, Math.ceil(max));
    const ticks = [];
    for (let n = low; n <= high; n += step) ticks.push(n);
    return {ticks, position: n => (n - low) / (high - low) * 100};
  }

  function details(row, active) {
    return metrics.map(m => {
      const n = score(row, m);
      return `<div class="tip-row${active === m ? ' is-selected' : ''}">
        <span>${escapeHtml(m.short)}</span><span class="tip-strip">${n == null ? '' : `<i style="width:${n}%"></i>`}</span>
        <b>${percentage(n)}</b></div>`;
    }).join('');
  }

  function draw(plot, metric) {
    const rows = sortedRows({key: metric.name, dir: -1});
    const {ticks, position} = scaleFor(rows, metric);
    plot.style.setProperty('--count', rows.length);
    plot.innerHTML = `
      <div class="metric-axis" aria-hidden="true">
        ${ticks.map(tick => `<span style="bottom:${position(tick)}%" data-tick="${tick}%"></span>`).join('')}
      </div>`;
    rows.forEach((row, index) => {
      const num = score(row, metric);
      const height = num == null ? 0 : position(num);
      const button = document.createElement('button');
      button.className = 'metric-column';
      button.setAttribute('aria-label', [nameOf(row), ...metrics.map(m => m.short + ' ' + percentage(score(row, m)))].join(', '));
      button.innerHTML = `
        <span class="metric-bar">
          ${num == null ? `<span class="metric-na">${missing}</span>` : `
            <span class="metric-fill${height < 9 ? ' short' : ''}" style="height:${height}%"><span class="metric-num">${num.toFixed(1)}</span></span>`}
        </span>
        <span class="metric-name">${WBModel.modelIcon(row.model.brand || row.model.vendor)}<span>${caption(row)}</span></span>`;
      bind(button, index, row.model, () => details(row, metric));
      plot.append(button);
    });
    plot.parentElement.scrollLeft = 0;
  }

  draw(document.getElementById('metric-plot'), avg);
  tabs('capabilities', tracks, (metric, initial) => {
    draw(document.querySelector('#track-panel .metric-plot'), metric);
    // Default to Avg when the page opens, then follow explicit track selections.
    if (initial && !sort) return;
    SORT = initial ? sort : {key: metric.name, dir: -1};
    repaintSummary();
  });
})();
