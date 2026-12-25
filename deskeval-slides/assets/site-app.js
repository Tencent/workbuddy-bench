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

    function modelTip(r) {
      return (t) => {
        t.append(el('b', '', `${window.WBModel.label(r.m)} · ${r.h}`));
        [
          [isZh ? '总分' : 'Overall', r.all.toFixed(2)],
          ['L0', `${r.l0.toFixed(2)} (${r.valid}/192)`],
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
        modelBox.innerHTML = window.WBModel.render(r.m);
        const harnessName = el('span', 'wb-lb-harness', r.h);

        const barWrap = el('div', 'wb-lb-bar-wrap');
        const bar = el('div', 'wb-lb-bar');
        bar.tabIndex = 0;
        bar.setAttribute('role', 'img');
        const displayVal = fmt(chartMetric, r[chartMetric]);
        bar.setAttribute('aria-label', `${window.WBModel.label(r.m)}: ${displayVal}`);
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

        row.append(rank, modelBox, harnessName, barWrap);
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
          + window.WBModel.render(r.m)
          + `<div><small>${r.h}${r.e ? ` · ${r.e}` : ''}</small></div>`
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
        const g = mk('g', { class: 'cs-dot', tabindex: '0', role: 'img', 'aria-label': `${window.WBModel.label(r.m)}: $${r.cost.toFixed(2)}, ${r.all.toFixed(2)}` });

        if (isPareto) {
          g.append(mk('circle', { cx, cy, r: 12, fill: 'var(--wb-brand-primary)', 'fill-opacity': .18 }));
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
        }, window.WBModel.label(r.m)));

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
