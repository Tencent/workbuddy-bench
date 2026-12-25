// Pair usage only with scores from the same runs, never with a newer leaderboard
// snapshot. Input token accounting varies across harness configurations.
(() => {
  const host = document.getElementById('ch-token-eff');
  const stats = window.TOKEN_STATS;
  if (!host || !stats?.subsets) return;
  const {en, bind, tabs, choose} = benchPlots;
  const roster = new Map();
  for (const model of PUBLIC_MODELS) {
    roster.set(model.key, model);
    roster.set(model.label, model);
  }
  const tracks = TRACKS.filter(t => stats.subsets[t.short]?.cbc);
  // Explicit roster keys keep new model versions out of existing comparisons.
  const comparisons = new Map([['DeepSeek-v4-flash', 'DeepSeek-V4-Pro']]);
  const compact = n => Number(n.toFixed(3));
  const median = values => {
    const sorted = [...values].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  };

  function scale(values, cap = Infinity) {
    const lo = Math.min(...values), hi = Math.max(...values);
    const pad = Math.max(.5, (hi - lo) * .09);
    const target = (hi - lo + 2 * pad) / 6;
    const power = 10 ** Math.floor(Math.log10(target));
    const step = [1, 2, 2.5, 5, 10].find(n => n * power >= target) * power;
    const min = Math.max(0, Math.floor((lo - pad) / step) * step);
    const max = Math.min(cap, Math.ceil((hi + pad) / step) * step);
    const ticks = [];
    for (let n = min; n <= max + 1e-6; n += step) ticks.push(compact(n));
    return {ticks, position: n => (n - min) / (max - min) * 100};
  }

  // Anchor the neutral line to its first point so it follows the provider filter.
  function placeLinks(boxes, occupied) {
    for (const start of boxes) {
      const path = start.button.querySelector('.te-link path');
      if (!path) continue;
      const end = boxes.find(box => box.key === comparisons.get(start.key));
      if (!end) continue;
      const dx = end.x - start.x, dy = end.y - start.y;
      path.setAttribute('d', `M0 0 L${dx} ${dy}`);
      // Reserve a narrow strip for the line in the label placement pass.
      const size = Math.hypot(dx, dy);
      for (let s = 0; s < size; s += 6) {
        const x = start.x + dx * s / size, y = start.y + dy * s / size;
        occupied.push({left: x - 4, top: y - 4, right: x + 4, bottom: y + 4});
      }
    }
  }

  // Try positions against the actual label sizes after font loading or resize.
  // Keep every measured point in place even when there is no room for its label.
  function placeLabels() {
    const plot = host.querySelector('.te-plot');
    if (!plot) return;
    const buttons = [...plot.querySelectorAll('button')];
    const width = plot.clientWidth, height = plot.clientHeight;
    const boxes = buttons.map(button => ({
      button, key: button.dataset.model,
      x: button.offsetLeft + button.offsetWidth / 2, y: button.offsetTop + button.offsetHeight / 2,
      w: button.lastElementChild.offsetWidth, h: button.lastElementChild.offsetHeight,
    }));
    const occupied = boxes.map(({x,y}) => ({left: x - 8, top: y - 8, right: x + 8, bottom: y + 8}));
    placeLinks(boxes, occupied);
    boxes.forEach(({button, x, y, w, h}) => {
      const candidates = [0, -h / 3, h / 3, -h / 2, h / 2].flatMap(offset => [
        [x + 12, y - h / 2 + offset], [x - 12 - w, y - h / 2 + offset],
      ]);
      candidates.push([x - w / 2, y - 12 - h], [x - w / 2, y + 12]);
      const label = button.lastElementChild;
      label.style.visibility = 'hidden';
      for (let [left, top] of candidates) {
        left = Math.max(0, Math.min(width - w, left));
        const right = left + w, bottom = top + h;
        if (top < 0 || bottom > height || right > width) continue;
        if (occupied.some(a => a.left < right && a.right > left && a.top < bottom && a.bottom > top)) continue;
        occupied.push({left: left - 3, top: top - 2, right: right + 3, bottom: bottom + 2});
        label.style.visibility = '';
        label.style.transform = `translate(${left - x}px,${top - y}px)`;
        break;
      }
    });
  }

  function draw(track) {
    const key = track.short;
    const rows = stats.subsets[key].cbc
      .filter(r => roster.has(r.model) && Number.isFinite(r.avgOutputK) && Number.isFinite(r.score))
      .sort((a, b) => a.avgOutputK - b.avgOutputK);
    document.getElementById('te-note-security').hidden = key !== 'Security';
    if (!rows.length) {
      host.textContent = en ? 'No measurements yet' : '暂无数据';
      return;
    }
    const outputs = rows.map(r => r.avgOutputK), scores = rows.map(r => r.score);
    const x = scale(outputs), y = scale(scores, 100);
    const xMid = median(outputs), yMid = median(scores);
    const yTitle = key + (en ? ' score (%)' : ' 得分 (%)');
    const xTitle = en ? 'Average output tokens per run' : '每次运行平均输出 Token';
    const {harnesses, runs, mode} = stats.meta;
    host.innerHTML = `
      <div class="te-meta">
        <button type="button" class="te-absent" hidden></button>
        <span class="te-key">${en ? 'Medians' : '组内中位数'} · ${en ? 'Output' : '输出'} ≤ ${compact(xMid)}k · ${en ? 'Score' : '得分'} ≥ ${compact(yMid)}%</span>
        <span>${escapeHtml(harnesses.cbc)} · ${escapeHtml(mode)} · ${runs}${en ? ' runs' : ' 次运行'}</span>
      </div>
      <div class="te-plot" role="group" aria-label="${yTitle} / ${xTitle}">
        <div class="te-quadrant" style="width:${x.position(xMid)}%;bottom:${y.position(yMid)}%"></div>
        <div class="te-grid" aria-hidden="true">
          ${x.ticks.map(n => `<span class="te-x" style="left:${x.position(n)}%"><i>${n}k</i></span>`).join('')}
          ${y.ticks.map(n => `<span class="te-y" style="bottom:${y.position(n)}%"><i>${n}</i></span>`).join('')}
        </div>
        <span class="te-y-title">${yTitle}</span><span class="te-x-title">${xTitle}</span>
      </div>`;
    host.querySelector('.te-absent').addEventListener('click', () => choose(null));
    const plot = host.querySelector('.te-plot');
    const measured = new Set(rows.map(row => roster.get(row.model).key));
    rows.forEach((row, index) => {
      const model = roster.get(row.model);
      const name = WBModel.label(model.label);
      const score = row.score.toFixed(2) + '%';
      const output = compact(row.avgOutputK) + 'k';
      const turns = compact(row.avgTurns);
      const fields = [
        [key, score], [en ? 'Output' : '平均输出', output + ' tokens'], [en ? 'Turns' : '平均轮数', turns],
      ];
      const button = document.createElement('button');
      button.className = 'te-point';
      button.dataset.model = model.key;
      button.setAttribute('aria-label', [name, ...fields.map(f => f.join(' '))].join(', '));
      button.style.left = x.position(row.avgOutputK) + '%';
      button.style.top = (100 - y.position(row.score)) + '%';
      button.innerHTML = `<span>${escapeHtml(name)}<small>${score} · ${output}</small></span>`;
      if (measured.has(comparisons.get(model.key))) {
        button.insertAdjacentHTML('afterbegin', '<svg class="te-link" aria-hidden="true"><path/></svg>');
      }
      bind(button, index, model, () => fields.map(([label, value]) =>
        `<div class="te-tip-row"><span>${label}</span><b>${value}</b></div>`).join(''));
      plot.append(button);
    });
    placeLabels();
  }

  if (!tracks.length) return;
  tabs('token-efficiency', tracks, draw);
  new ResizeObserver(() => requestAnimationFrame(placeLabels)).observe(host);
  document.fonts.ready.then(placeLabels);
})();
