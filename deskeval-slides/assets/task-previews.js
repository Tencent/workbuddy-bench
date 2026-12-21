(() => {
  const previews = {
    zh: [
    // 0..7: topic (应用领域 · 8 类)
      {
        title: '医药单品月度销售利润明细分析汇报',
        goal: '基于提供的药品单品利润明细电子表格，生成月度销售与毛利分析文稿，准确呈现各品类销量排名、毛利贡献与异常波动原因。',
        topic: 'work_report', mod: 'sheet', diff: 'medium',
        modName: '电子表格 (XLSX)',
      },
      {
        title: '小学六年级树莓派 Pico 并联电路编程教学课件',
        goal: '结合课堂讲义附件制作完整教学 PPT，包含并联电路原理、330 欧姆电阻色环辨认、动手接线活动卡片与课堂练习。',
        topic: 'training', mod: 'doc', diff: 'hard',
        modName: '文档 (MD 讲义)',
      },
      {
        title: '青少年海洋科学探索实验室建设方案与安全管理体系汇报',
        goal: '基于提供的项目任务书与前期方案文档，制作实验室功能分区、课程体系与安全管理规范汇报。',
        topic: 'product_company', mod: 'doc', diff: 'medium',
        modName: '文档 (2 份 DOCX)',
      },
      {
        title: '7 天社群快闪获客训练营活动策划方案',
        goal: '参考提供的运营流程图，设计一套通过朋友圈招募、7 天社群打卡转化的线上获客方案 PPT，包含引流-留存-转化-裂变全链路。',
        topic: 'marketing', mod: 'image', diff: 'medium',
        modName: '图片 (PNG 参考图)',
      },
      {
        title: '三年营收对齐与季节性分析',
        goal: '仅依据三份 Excel 原表，将 2024、2025 全年与 2026 年 1–7 月营收对齐到同一张月度折线图；'
          + '不得补造 2026 年后五个月数据。逐年识别淡旺季，比较季节变化，并结合原始数据解释变化规律。',
        topic: 'tech_data', mod: 'sheet', diff: 'hard',
        modName: '电子表格 (3 份 XLSX)',
      },
      {
        title: '度假村草坪婚礼项目可行性 5 页咨询汇报',
        goal: '围绕环沪草坪婚礼市场规模与增速、目标客群画像与场地要求、竞品商业模式、实施路径及户外婚礼负面清单，制作一份 5 页咨询风格汇报，所有数据需图表化。',
        topic: 'strategy', mod: 'text', diff: 'medium',
        modName: '纯文本 + 联网核验',
      },
      {
        title: '2016–2025 个人旅行足迹地图与年度行程回顾',
        goal: '采用浅色清新配色，左侧放置中国地图标出到访省份，右侧按时间轴整理题面给定的历年出行记录与亮点。',
        topic: 'personal_academic', mod: 'text', diff: 'medium',
        modName: '纯文本（含行程清单）',
      },
      {
        title: '产线多版本防混流管控规程与跨阶段质量复盘汇报',
        goal: '依据题面给出的管控要点，制作面向客户的产线多版本防混流管控汇报。',
        topic: 'policy_process', mod: 'text', diff: 'hard',
        modName: '纯文本',
      },

      // 8..12: mod (主要输入 · 5 类，与 topic / diff 完全不重合)
      {
        title: '15,000W 大功率高电流 PCB 布局设计规范与回流路径分析',
        goal: '以 15,000W、48V 大功率电源设计为例，制作高电流 PCB 布局设计规则汇报，重点展示大电流回路元件排布与返回路径闭合示意。',
        topic: 'tech_data', mod: 'text', diff: 'medium',
        modName: '纯文本 + 联网核验',
      },
      {
        title: '季度渠道业务复盘与运营质量分析 (20 页)',
        goal: '根据提供的季度渠道复盘 Word 材料，生成 20 页业务回顾文稿，覆盖月度营收趋势、渠道转化漏斗、运营质量诊断与下季度策略。',
        topic: 'work_report', mod: 'doc', diff: 'hard',
        modName: '文档 (DOCX)',
      },
      {
        title: 'AI 护理穿刺技能与沟通评估系统四层架构图设计',
        goal: '参考提供的四层系统架构图，保留用户层、应用服务层、AI 能力层与感知设备层结构，重绘护理穿刺评估系统架构，并新增三段上行数据流箭头及音视频/状态标注。',
        topic: 'tech_data', mod: 'image', diff: 'medium',
        modName: '图片 (PNG 架构图)',
      },
      {
        title: '手游外观付费活动 2025–2026 营收明细可视化分析报告',
        goal: '基于包含 2025 与 2026 两年外观消费明细的两张 Excel 工作表，统计各运营活动月度流水与峰谷表现，汇总 2026 年截至 8 月 18 日的营收进展，并对比两年 1–7 月同口径同比变化。',
        topic: 'tech_data', mod: 'sheet', diff: 'hard',
        modName: '电子表格 (2 工作表 XLSX)',
      },
      {
        title: '摄影基础与构图用光知识分享培训课件',
        goal: '阅读摄影知识参考材料并结合网页示例，制作摄影基础培训课件，包含曝光三角、构图法则、常见参数对照卡片与固定页脚。',
        topic: 'training', mod: 'web', diff: 'hard',
        modName: '文档 + 网页核验',
      },

      // 13..15: diff (任务难度 · 3 档，与 topic / mod 完全不重合)
      {
        title: '小学生安全教育、时间管理与防溺水三章节主题班会课件',
        goal: '面向小学低年级学生制作包含安全教育、时间管理与防溺水三章的课程演示文稿，要求语言浅显、视觉活泼且结构清晰。',
        topic: 'training', mod: 'text', diff: 'easy',
        modName: '纯文本',
      },
      {
        title: '储能电池资产运营（供应链）岗位 5 分钟面试自我介绍汇报',
        goal: '结合个人简历 DOCX 与岗位职责/任职要求 XLSX 两份附件，组织个人背景、4 年供应链与资产运营核心经历、岗位职责拆解与人岗匹配度分析，输出结构清晰的 5 分钟面试汇报。',
        topic: 'personal_academic', mod: 'doc', diff: 'medium',
        modName: '双附件 (DOCX 简历 + XLSX 岗位 JD)',
      },
      {
        title: '以案论企：5 起合同纠纷 13 份附件跨文档合规专题汇报 (≥20 页)',
        goal: '通读 5 起液压设备销售合同纠纷对应的 13 份原始附件（8 份采购/项目合同与诉讼函件 PDF + 5 份合规分析 DOCX），逐案比对合同条款与履约争议，从法律与管理双维度提炼风险漏洞与合规整改体系，'
          + '输出不少于 20 页的企业专题汇报。',
        topic: 'training', mod: 'doc', diff: 'hard',
        modName: '13 份多格式附件 (8 PDF + 5 DOCX)',
      },
    ],
    en: [
    // 0..7: topic (8 domains)
      {
        title: 'Monthly Pharmaceutical Single-Product Sales & Margin Analysis',
        goal: 'Generate a monthly sales and gross-margin analysis deck directly from a multi-column pharmaceutical '
          + 'product profit spreadsheet, highlighting top-selling SKUs, margin contributions, and drivers.',
        topic: 'work_report', mod: 'sheet', diff: 'medium',
        modName: 'Spreadsheet (XLSX)',
      },
      {
        title: 'Sixth-Grade Raspberry Pi Pico Parallel-Circuit Programming Courseware',
        goal: 'Combine classroom notes and a Markdown lesson attachment into a complete teaching deck covering '
          + 'parallel circuits, 330-ohm resistor color bands, hands-on wiring cards, and exercises.',
        topic: 'training', mod: 'doc', diff: 'hard',
        modName: 'Document (MD lesson)',
      },
      {
        title: 'Youth Marine Science Exploration Lab Plan & Safety Management',
        goal: 'Synthesize two project planning DOCX files into a presentation covering functional zones,'
          + ' curriculum modules, equipment specs, and laboratory safety management.',
        topic: 'product_company', mod: 'doc', diff: 'medium',
        modName: 'Document (2 DOCX files)',
      },
      {
        title: '7-Day Community Flash-Camp Customer Acquisition Proposal',
        goal: 'Reference the supplied workflow image to design a 7-day social-community acquisition proposal covering '
          + 'recruitment, daily engagement, conversion, and referral loops.',
        topic: 'marketing', mod: 'image', diff: 'medium',
        modName: 'Image (PNG diagram)',
      },
      {
        title: 'Three-Year Revenue Alignment and Seasonality Analysis',
        goal: 'Use only the three source workbooks to align full-year 2024 and 2025 revenue with January–July 2026 on '
          + 'one monthly line chart. Do not invent the remaining 2026 months. Identify each year’s peak and off-peak '
          + 'seasons, compare their shifts, and explain patterns from the source data.',
        topic: 'tech_data', mod: 'sheet', diff: 'hard',
        modName: 'Spreadsheet (3 XLSX files)',
      },
      {
        title: '5-Slide Consulting Feasibility Deck for a Resort Lawn-Wedding Project',
        goal: 'Produce a 5-slide consulting-style feasibility briefing covering Shanghai-area market size and growth,'
          + ' target customer profile and lawn requirements, competitor models, implementation roadmap,'
          + ' and outdoor risk precautions, visualizing all data with charts.',
        topic: 'strategy', mod: 'text', diff: 'medium',
        modName: 'Text + Web verification',
      },
      {
        title: '2016–2025 Travel Footprint Map and Chronological Journey Log',
        goal: 'Use a light palette with a map of China on the left marking visited provinces and a chronological '
          + 'timeline on the right summarizing every trip supplied in the prompt.',
        topic: 'personal_academic', mod: 'text', diff: 'medium',
        modName: 'Text (with itinerary)',
      },
      {
        title: 'Production-Line Anti-Mixing Control SOP and Cross-Stage Quality Review',
        goal: 'Create a customer-facing briefing on production-line anti-mixing controls using the control points '
          + 'provided in the task.',
        topic: 'policy_process', mod: 'text', diff: 'hard',
        modName: 'Text only',
      },

      // 8..12: mod (5 primary input types — completely disjoint from topic & diff)
      {
        title: '15,000W High-Current PCB Layout Design Rules and Return-Path Loop',
        goal: 'Create a technical briefing on high-power (15,000W, 48V) PCB layout rules,'
          + ' illustrating component placement in the high-current loop and how the return path closes.',
        topic: 'tech_data', mod: 'text', diff: 'medium',
        modName: 'Text + Web verification',
      },
      {
        title: '20-Slide Quarterly Channel Review and Operational Quality Deck',
        goal: 'Synthesize a 20-slide quarterly business review from a channel review DOCX report,'
          + ' covering monthly revenue trends, conversion funnels, operational quality diagnosis,'
          + ' and next-quarter priorities.',
        topic: 'work_report', mod: 'doc', diff: 'hard',
        modName: 'Document (DOCX)',
      },
      {
        title: 'Four-Layer System Architecture for AI Nursing Puncture Assessment',
        goal: 'Adapt the supplied four-layer architecture diagram (User, Application Service, AI Capability,'
          + ' and Sensing & Device layers) into a product architecture slide,'
          + ' adding three upward data-flow arrows with explicit video/voice and feedback labels.',
        topic: 'tech_data', mod: 'image', diff: 'medium',
        modName: 'Image (PNG diagram)',
      },
      {
        title: 'Mobile Game Cosmetic Item Revenue Visual Analysis (2025–2026)',
        goal: 'Analyze two Excel worksheets of 2025–2026 cosmetic item consumption to report total and monthly '
          + 'activity revenue, peak and trough records, 2026 YTD progress through August 18, '
          + 'and January–July year-over-year changes.',
        topic: 'tech_data', mod: 'sheet', diff: 'hard',
        modName: 'Spreadsheet (2-sheet XLSX)',
      },
      {
        title: 'Photography Basics and Lighting Composition Training Deck',
        goal: 'Extract core concepts from a photography reference document and web examples to build a training deck '
          + 'covering the exposure triangle, composition rules, and camera settings.',
        topic: 'training', mod: 'web', diff: 'hard',
        modName: 'Document + Web',
      },

      // 13..15: diff (3 difficulty levels — completely disjoint from topic & mod)
      {
        title: 'Primary School Safety, Time Management, and Drowning Prevention Lesson',
        goal: 'Create a three-chapter educational deck for primary school students covering campus safety,'
          + ' time management, and drowning prevention.',
        topic: 'training', mod: 'text', diff: 'easy',
        modName: 'Text only',
      },
      {
        title: '5-Minute Interview Deck for Battery Asset Operations (Supply Chain)',
        goal: 'Synthesize a personal resume (DOCX) and a two-sheet job description workbook (XLSX) into a 5-minute '
          + 'interview presentation covering background, 4-year supply chain and asset operations highlights,'
          + ' role understanding, and competency alignment.',
        topic: 'personal_academic', mod: 'doc', diff: 'medium',
        modName: '2 files (DOCX resume + XLSX JD)',
      },
      {
        title: 'Enterprise Contract Compliance Across 5 Dispute Cases & 13 Files (≥20 Slides)',
        goal: 'Cross-reference 13 source files across five hydraulic-equipment contract disputes (8 PDF procurement '
          + 'contracts, reply letters and court filings + 5 DOCX compliance reports) to diagnose legal and governance '
          + 'loopholes and produce a ≥20-slide compliance deck.',
        topic: 'training', mod: 'doc', diff: 'hard',
        modName: '13 multi-format files (8 PDF + 5 DOCX)',
      },
    ],
  };

  const attachmentPreviews = {
    0: {
      qid: '3',
      filename: '01_Kanghe_Pharma_Group2_July_Own_Product_Profit_Analysis_Jul_vs_Jun_xlsx.xlsx',
      src: '/deskeval-slides/assets/attachment-previews/3.png',
      format: 'xlsx',
    },
    1: {
      qid: '22',
      filename: '01_Lesson_7_Parallel_Circuits.md',
      src: '/deskeval-slides/assets/attachment-previews/22.png',
      format: 'md',
    },
    2: {
      qid: '142',
      filename: '01_Marine_Exploration_Science_Center_Project_Application_Materials.docx',
      src: '/deskeval-slides/assets/attachment-previews/142.png',
      format: 'docx',
    },
    3: {
      qid: '40',
      filename: '01_reference_image.png',
      src: '/deskeval-slides/assets/attachment-previews/40.png',
      format: 'png',
    },
    4: {
      qid: '96',
      filename: '01_2024_event_operations_project_revenue.xlsx',
      src: '/deskeval-slides/assets/attachment-previews/96.png',
      format: 'xlsx',
    },
    9: {
      qid: '13',
      filename: '01_2025_Q3_Channel_Review_Material.docx',
      src: '/deskeval-slides/assets/attachment-previews/13.png',
      format: 'docx',
    },
    10: {
      qid: '90',
      filename: '01_Layered_Intelligent_System_Architecture_Diagram_png.png',
      src: '/deskeval-slides/assets/attachment-previews/90.png',
      format: 'png',
    },
    11: {
      qid: '98',
      filename: '01_2025-2026_Appearance_Consumption_Details_xlsx.xlsx',
      src: '/deskeval-slides/assets/attachment-previews/98.png',
      format: 'xlsx',
    },
    12: {
      qid: '113',
      filename: '01_photography_basics.docx',
      src: '/deskeval-slides/assets/attachment-previews/113.png',
      format: 'docx',
    },
    14: {
      qid: '104',
      filename: '01_Supply_Chain_and_Asset_Operations_Resume.docx + 02_Battery_Asset_Operations_Job_Description.xlsx',
      src: '/deskeval-slides/assets/attachment-previews/104.png',
      format: 'docx+xlsx',
    },
    15: {
      qid: '121',
      filename: '13_attachments_5_dispute_cases_8_PDF_5_DOCX',
      src: '/deskeval-slides/assets/attachment-previews/121.png',
      format: 'pdf+docx',
    },
  };

  Object.values(previews).forEach((rows) => {
    rows.forEach((row, i) => {
      Object.assign(row, { attachment: attachmentPreviews[i] });
    });
  });

  const section = document.getElementById('dataset');
  if (!section) return;
  const zh = document.documentElement.lang.startsWith('zh');
  const lang = zh ? 'zh' : 'en';
  const keys = {
    topic: [
      'work_report', 'training', 'product_company', 'marketing',
      'tech_data', 'strategy', 'personal_academic', 'policy_process',
    ],
    mod: ['text', 'doc', 'image', 'sheet', 'web'],
    diff: ['medium', 'hard', 'easy'],
    fmt: ['docx', 'png', 'pdf', 'xlsx', 'html', 'md'],
  };
  const esc = s => String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    '\'': '&#39;',
  }[c]));

  const box = section.querySelector('.pie-box');
  const left = section.querySelector('.pie-left');
  const detail = section.querySelector('.pie-detail');
  const panel = document.createElement('div');
  panel.className = 'task-drilldown';
  panel.hidden = true;
  left.after(panel);
  let previous = '';
  let lastSlice = null;
  let transitionId = 0;
  let animation = null;

  function stopTransition() {
    transitionId += 1;
    if (animation) {
      animation.cancel(); animation = null;
    }
  }

  async function fadeChange(change) {
    stopTransition();
    const id = transitionId;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      change(); return;
    }
    animation = box.animate(
      [
        { opacity: 1, transform: 'translateY(0) scale(1)', filter: 'blur(0px)' },
        { opacity: 0, transform: 'translateY(-12px) scale(.975)', filter: 'blur(4px)' },
      ],
      { duration: 180, easing: 'cubic-bezier(.4,0,1,1)', fill: 'forwards' },
    );
    try {
      await animation.finished;
    } catch {
      return;
    }
    if (id !== transitionId) return;
    change();
    animation.cancel();
    box.querySelectorAll('.task-brief > *, .task-attachment').forEach((el, i) => {
      el.animate(
        [
          { opacity: 0, transform: 'translateY(18px)' },
          { opacity: 1, transform: 'translateY(0)' },
        ],
        {
          duration: 520,
          delay: 65 + i * 55,
          easing: 'cubic-bezier(.16,1,.3,1)',
          fill: 'backwards',
        },
      );
    });
    animation = box.animate(
      [
        { opacity: 0, transform: 'translateY(24px) scale(.985)', filter: 'blur(4px)' },
        { opacity: 1, transform: 'translateY(0) scale(1)', filter: 'blur(0px)' },
      ],
      { duration: 480, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'forwards' },
    );
    try {
      await animation.finished;
    } catch {
      return;
    }
    if (id === transitionId) {
      animation.cancel(); animation = null;
    }
  }

  function reset(focus = false) {
    if (!panel.hidden) {
      panel.hidden = true;
      left.hidden = false;
      box.classList.remove('is-exploring', 'example-text-only');
      detail.hidden = false;
      detail.innerHTML = previous;
      if (focus && lastSlice) lastSlice.focus({ preventScroll: true });
    }
  }

  function openPreview(index, slice, keyboard = false) {
    const { dim } = section.querySelector('.pie-dim[aria-pressed="true"]').dataset;
    const key = keys[dim][index];
    previous = detail.innerHTML;
    lastSlice = slice;
    const title = detail.querySelector('h3').textContent;
    const desc = detail.querySelector('.pie-desc').textContent;
    const representative = {
      topic: {
        work_report: 0,
        training: 1,
        product_company: 2,
        marketing: 3,
        tech_data: 4,
        strategy: 5,
        personal_academic: 6,
        policy_process: 7,
      },
      mod: { text: 8, doc: 9, image: 10, sheet: 11, web: 12 },
      diff: { easy: 13, medium: 14, hard: 15 },
    };
    const idx = representative[dim]?.[key];
    const rows = idx !== undefined ? [previews[lang][idx]].filter(Boolean) : [];
    left.hidden = true;
    panel.hidden = false;
    box.classList.add('is-exploring');
    panel.innerHTML = '<button class="task-back" type="button">'
      + `← ${zh ? '全部分类' : 'All categories'}</button>`
      + '<div class="task-brief"></div>';
    panel.querySelector('.task-back').onclick = e => fadeChange(() => reset(e.detail === 0));
    const show = (i) => {
      const t = rows[i];
      panel.querySelector('.task-brief').innerHTML = ''
        + `<span class="task-example-label">${zh ? '典型任务示例' : 'EXAMPLE TASK'}</span>`
        + `<h3 class="task-example-title">${esc(t.title)}</h3>`
        + `<p class="pie-desc">${esc(t.goal)}</p>`
        + `<span class="task-example-input">${esc(t.modName)}</span>`;
      detail.innerHTML = '';
      detail.hidden = !t.attachment;
      box.classList.toggle('example-text-only', !t.attachment);
      if (t.attachment) {
        const a = t.attachment;
        detail.insertAdjacentHTML(
          'beforeend',
          `<a class="task-attachment" href="${esc(a.src)}" target="_blank" rel="noopener">`
        + `<img src="${esc(a.src)}" alt="${esc(a.filename)}">`
        + `<span>${zh ? '附件预览 · 点击放大' : 'Attachment preview · Open image'}</span></a>`,
        );
      }
    };
    if (rows.length) show(0);
    else {
      detail.innerHTML = `<h3>${esc(title)}</h3>`
        + `<p class="pie-desc">${esc(desc)}</p>`
        + `<p class="task-list-hint">${zh
          ? '该分类暂未收录任务示例。'
          : 'No example tasks are available for this category yet.'}</p>`;
    }
    if (keyboard) panel.querySelector('.task-back').focus({ preventScroll: true });
  }

  section.addEventListener('click', (e) => {
    const slice = e.target.closest('.pie-slice');
    if (slice) fadeChange(() => openPreview(Number(slice.dataset.i), slice, e.detail === 0));
  });
  section.querySelectorAll('.pie-dim').forEach(b => b.addEventListener('click', () => {
    stopTransition(); reset();
  }, true));
  section.addEventListener('keydown', (e) => {
    const slice = e.target.closest('.pie-slice');
    if (slice && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      slice.dispatchEvent(new MouseEvent('mouseenter'));
      fadeChange(() => openPreview(Number(slice.dataset.i), slice, true));
    }
    if (e.key === 'Escape') fadeChange(() => reset(true));
  });
})();
