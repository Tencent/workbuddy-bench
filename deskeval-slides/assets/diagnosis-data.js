window.DESKEVAL_DIAGNOSIS = {
  tasks: [
    {
      id: '3',
      title: {
        zh: '药品月度销售分析',
        en: 'Monthly pharmaceutical sales',
      },
      description: {
        zh: '汇总两家门店的销售数据，用图表比较经营表现与单品排名。',
        en: 'Summarize two stores’ sales with charts comparing performance and product rankings.',
      },
      fullPrompt: "I have a July single-product profit detail for pharmaceuticals and want to create a monthly sales analysis PowerPoint directly from it. The data table is \"01_Kanghe_Pharma_Group2_July_Own_Product_Profit_Analysis_Jul_vs_Jun_xlsx.xlsx\", which contains single-product sales, gross profit before sales, profit, promotion expenses, and promotion ratio for two stores, as well as June comparison columns.\n\nSpecifically, I want it structured as follows:\n1. First, create an overall July summary with dimensions including sales, gross profit before sales, profit, promotion expenses, and promotion ratio, and add a brief concluding remark at the end.\n2. Summarize the overall data for the two stores again and present the above indicators using a matrix chart.\n3. In the store summary section, compare \"Jukang Self-Operated Store\" and \"Jukang Official Store\" on sales, gross profit before sales, profit, promotion expenses, and promotion ratio.\n4. This store comparison should include both a data table and a matrix chart.\n5. Single-product summary: combine the single products from both stores, sort by sales volume from high to low, and also include sales, gross profit before sales, profit, promotion expenses, and promotion ratio, with a concluding remark.\n6. All single-product data must be included in the summary.\n7. Separately showcase the top products by sales, profit, and gross profit margin using a combination of text and visuals.\n8. Finally, extract goals, plans, and issues from the August qualitative product classification.\n\nUse a matrix chart and data charts throughout, with a balance of text and visuals.\n\nData definitions and checks:\n- Treat each worksheet as one store. For the combined product summary and rankings, group by the exact pair Drug Name + Specification. Count every source row once, including repeated pairs within a store. Sum volume, revenue, gross profit before sales, promotion expenses and profit for each month. Rank the summary by July volume; use July revenue for the top sellers by sales.\n- The 222 promotion ratios in columns H (July) and N (June) are static numeric values rounded to four decimal places (two decimal places as percentages). Check each against the same month's promotion expenses divided by sales revenue (July: F/D; June: L/J), allowing for rounding. For any group, divide total promotion expenses by total revenue; do not average row percentages. Calculate gross profit margin as total gross profit before sales divided by total revenue.\n- Retain the supplied profit values. Other cost items are not provided, so do not equate gross profit before sales less promotion expenses with profit. Flag any unexplained difference. In particular, five June rows record zero promotion expense. Keep the zero expenses and rates as reported; reconcile gross profit to profit on those rows and report any residual as unexplained. Do not invent cost items or assume that zero promotion expense means zero other costs. Include a brief validation note on the ratio checks and reconciliation of the product and store totals to the overall totals.\n- For August, keep each classification with its own target, plan and issues, identified by store and product. If a product with the same name and specification has multiple classifications, even within one store, show them all and flag the differences for review. Do not choose a single label or repeat the combined product totals under multiple labels.\n\n## Reference Files in `/workspace`\n- `01_Kanghe_Pharma_Group2_July_Own_Product_Profit_Analysis_Jul_vs_Jun_xlsx.xlsx`",
      models: [
        {
          id: 'hy4',
          name: 'Hy4',
          sourceCase: '3__hy4',
          deckSha256: '1d5774a86a28b21eabee35a27f40644bb012c6c7a9ee67b0cacbdcdbd3d75ce9',
          totalPages: 16,
          defaultPage: 0,
          pages: [
            {
              number: 14,
              image: '/deskeval-slides/assets/diagnosis/3__hy4-14.webp',
              imageSha256: 'def5e96d7ed671d186f5bfce6b18c1c3cdcee0e7e210eda92670ef0ee9185a75',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'comp_layout_chaos',
                  rubricCode: 'comp_layout_chaos',
                  title: {
                    zh: '表格文字被省略号截断',
                    en: 'Table text truncated with ellipses',
                  },
                  text: {
                    zh: '底部“目标、计划与问题”汇总表中，分类名、首要目标和主要计划三列均因列宽不足被省略号截断（如“Core Traffic-driving Prod...”“Reduce promotion '
                      + 'expense ratio to...”），关键信息无法完整读取。',
                    en: 'In the bottom “Goals · Plans · Issues” table, three columns—Qualitative class, '
                      + 'Primary goal and Primary plan—are cut off with ellipses (e.g., '
                      + '“Core Traffic-driving Prod...”, “Reduce promotion expense ratio to...”), '
                      + 'preventing readers from reading the full entries.',
                  },
                  boxes: [
                    [38, 744, 715, 916],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4_1-flash-1017',
          name: 'DeepSeek-V4.1-Flash-1017',
          sourceCase: '3__deepseek-v4_1-flash-1017',
          deckSha256: '18956a3600938da1d26b84aef712482b044a1e2e96d6d7afcdd30bb12a74aef1',
          totalPages: 18,
          defaultPage: 0,
          pages: [
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/3__deepseek-v4_1-flash-1017-05.webp',
              imageSha256: '9463f1e205398eaf61808f13f9e05076d26eeb814b6ab052784d46db4e7ba01d',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_wrong_form_for_relation',
                  rubricCode: 'viz_wrong_form_for_relation',
                  title: {
                    zh: '柱状图横向严重压缩失真',
                    en: 'Severely compressed bar chart',
                  },
                  text: {
                    zh: '左下角 0%–100% 堆叠柱状图的全部柱条都被挤在 0% 坐标轴旁的极窄条带内，右侧大片坐标区完全空白，根本无法比较自营店与官方店的占比差异。',
                    en: 'In the lower-left 0%–100% stacked bar chart, '
                      + 'every bar collapses into a thin sliver next to the 0% axis while the rest of the plot area '
                      + 'sits empty, making it impossible to compare Self-operated and Official shares.',
                  },
                  boxes: [
                    [40, 672, 494, 912],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/3__deepseek-v4_1-flash-1017-06.webp',
              imageSha256: '3b68d615de1043a96e2cf2148b66147c6bf01296899921b9a7cd3eefb5ac58a2',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'fill_overlap',
                  rubricCode: 'fill_overlap',
                  title: {
                    zh: '同级卡片互相压叠',
                    en: 'Overlapping content cards',
                  },
                  text: {
                    zh: '底部深蓝色 CONCLUSION 结论横幅上移并压住右侧 READ-THROUGH 卡片底边（重叠深度约 55.4 pt），切过第三条要点的底部区域。',
                    en: 'The dark CONCLUSION banner overlaps the bottom of the READ-THROUGH card by about 55.4 pt, '
                      + 'cutting directly into the third bullet point.',
                  },
                  boxes: [
                    [618, 774, 958, 816],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
                {
                  level: 'L3',
                  code: 'viz_missing_when_required',
                  rubricCode: 'viz_missing_when_required',
                  title: {
                    zh: '柱状图数据条缺失/塌缩',
                    en: 'Collapsed chart bars',
                  },
                  text: {
                    zh: '左侧按销量分层的集中度堆叠条形图仅见坐标轴与类目标签，数据条全部塌缩在 0% 轴边，无法呈现 Top 10、Next 10 与其余 91 个单品的占比。',
                    en: 'The left concentration bar chart displays axes and labels, '
                      + 'but its data bars collapse into thin slivers along the 0% line, failing to show the Top 10, '
                      + 'Next 10 and Remaining 91 shares.',
                  },
                  boxes: [
                    [40, 345, 598, 760],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'claude-sonnet-5-5',
          name: 'Claude-Sonnet-5-5',
          sourceCase: '3__claude-sonnet-5-5',
          deckSha256: '46427a335948cad0081f2990209250b09360265fc9c39f29bd81e64378e1a6f6',
          defaultPage: 0,
          pages: [
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/3__claude-sonnet-5-5-06.webp',
              imageSha256: 'aa52bc7feaf0d3dbe4816b6fac2001e9ecf1272fe9483fffad1bc57f321353ca',
              reviewed: false,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_missing_when_required',
                  title: {
                    zh: '该有的可视化缺失',
                    en: 'Missing required visualization',
                  },
                  text: {
                    zh: '在本次 LibreOffice 渲染中，坐标轴、分区线和六组图例可见，但绘图区没有任何数据点。右侧文字仍解释实心、空心标记，图中却无法比较两家店。',
                    en: 'In this LibreOffice rendering, axes, reference lines and six legend entries are visible, '
                      + 'but the plotting area contains no data points. '
                      + 'The text still describes solid and hollow markers, '
                      + 'while the chart cannot show the store comparison.',
                  },
                  boxes: [
                    [97, 236, 624, 729],
                    [110, 839, 562, 921],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'viz_missing_when_required',
                },
              ],
            },
          ],
          totalPages: 23,
        },
        {
          id: 'hy4-flash',
          name: 'Hy4-Flash',
          sourceCase: '3__hy4-flash',
          deckSha256: 'b6b7f800a2640a947f8020d8cf6d9fa2e420b99b3d1397327148b7f7899a348b',
          totalPages: 20,
          defaultPage: 0,
          pages: [
            {
              number: 9,
              image: '/deskeval-slides/assets/diagnosis/3__hy4-flash-09.webp',
              imageSha256: '2fe41ef618647e010a20ae5d4a666af79a6eeb8866ffa140ba0e4460b23f8595',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'type_low_legibility',
                  rubricCode: 'type_low_legibility',
                  title: {
                    zh: '表头深底黑字且异常断词',
                    en: 'Dark text on dark header & broken words',
                  },
                  text: {
                    zh: '深蓝表头右侧数列的第二行文字渲染为黑色（如 vol.、revenue、before sales、expense），对比度极低；'
                      + '最右列 “Promotion share” 甚至被拆成 “Promoti / on / shar / e”。',
                    en: 'In the dark navy table header, secondary lines render in black text (e.g., “vol.”, “revenue”, '
                      + '“before sales”, “expense”) with poor contrast, '
                      + 'and “Promotion share” splits mid-word into “Promoti / on / shar / e”.',
                  },
                  boxes: [
                    [483, 196, 958, 314],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
                {
                  level: 'L3',
                  code: 'comp_layout_chaos',
                  rubricCode: 'comp_layout_chaos',
                  title: {
                    zh: '页脚与表格末行重叠',
                    en: 'Footer overlaps bottom table row',
                  },
                  text: {
                    zh: '左下角的行数说明 “Rows 20–38 of 111…” 与表格第 38 行药品名称 “Yunnan Baiyao aerosol” 直接叠在一起，两段文字都难以辨认。',
                    en: 'The footer note “Rows 20–38 of 111…” directly overlaps row 38 (“Yunnan Baiyao aerosol”) at '
                      + 'the bottom left of the table, making both lines unreadable.',
                  },
                  boxes: [
                    [40, 932, 278, 976],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 18,
              image: '/deskeval-slides/assets/diagnosis/3__hy4-flash-18.webp',
              imageSha256: 'e7084561b7a04b02deb92831a95413a0d32ea61bbd6e9a7e36ba784177626b65',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_visual_occlusion',
                  rubricCode: 'no_visual_occlusion',
                  title: {
                    zh: '文字被色块遮挡',
                    en: 'Visual occlusion',
                  },
                  text: {
                    zh: '中间浅绿色总结横条直接盖住了右侧表格最后一行 “Gross margin above 45% | 7” 的下半部分，单元格文字与数字被截断。',
                    en: 'The pale-teal summary banner covers the lower half of the bottom table row (“Gross margin '
                      + 'above 45% | 7”), clipping both the label and its count.',
                  },
                  boxes: [
                    [452, 570, 958, 608],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'glm-5_3-flash',
          name: 'GLM-5.3-Flash',
          sourceCase: '3__glm-5_3-flash',
          deckSha256: 'a1e4e4a7cc3108c966d56542d6b2eb4bf13aabb1347d617de931652e734fb100',
          defaultPage: 0,
          pages: [
            {
              number: 7,
              image: '/deskeval-slides/assets/diagnosis/3__glm-5_3-flash-07.webp',
              imageSha256: '37d2e1d6fe4f928cb2da49375404f72d6ebf7477566e97dfcf6baf7fc6d2548a',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '表格最后一行的药品名与下方排名说明重叠，两段文字无法分别读清。',
                    en: 'The last product name and the ranking note occupy the same area, '
                      + 'making both difficult to read.',
                  },
                  boxes: [
                    [38, 835, 430, 868],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'no_overlap',
                },
                {
                  level: 'L1',
                  code: 'no_visual_occlusion',
                  title: {
                    zh: '文字被图、表或色块挡住',
                    en: 'Visual occlusion',
                  },
                  text: {
                    zh: '右下角深蓝说明卡片压住表格末行，利润、推广占比和毛利率的数据被遮挡。',
                    en: 'The dark callout covers the last row’s profit, promotion ratio and gross-margin cells.',
                  },
                  boxes: [
                    [750, 828, 964, 898],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'no_visual_occlusion',
                },
              ],
            },
            {
              number: 12,
              image: '/deskeval-slides/assets/diagnosis/3__glm-5_3-flash-12.webp',
              imageSha256: '94328e2a8b48863caf271803cedc5e293c28cf718d4f2185c7960a10073fc272',
              reviewed: false,
              issues: [
                {
                  level: 'L2',
                  code: 'contradictory_ranking',
                  title: {
                    zh: 'L2b 源材料一致性',
                    en: 'L2b Source consistency',
                  },
                  text: {
                    zh: '标题称退热贴销量最高，但图中创可贴为 6,800，退热贴为 5,600、排第七；左侧卡片也把创可贴列为第一。',
                    en: 'The headline names Cooling Patch as the volume leader. '
                      + 'The chart instead ranks Adhesive bandages first at 6,800 units and Cooling Patch seventh at '
                      + '5,600; the left card agrees with the chart.',
                  },
                  boxes: [
                    [38, 43, 790, 94],
                    [40, 237, 300, 470],
                    [365, 275, 930, 324],
                    [365, 544, 903, 585],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'contradict',
                },
              ],
            },
          ],
          totalPages: 18,
        },
        {
          id: 'qwen3_7-plus',
          name: 'Qwen3.7-Plus',
          sourceCase: '3__qwen3_7-plus',
          deckSha256: '64e4bc031c412481b9caab892c50e00a7f15730412289f715a78fd0cda4546c5',
          defaultPage: 0,
          pages: [
            {
              number: 3,
              image: '/deskeval-slides/assets/diagnosis/3__qwen3_7-plus-03.webp',
              imageSha256: 'a3c434f8cfb2a2ed5b71ca4d252539d4df91273c03086785f433f0589b3e0825',
              reviewed: false,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_wrong_form_for_relation',
                  title: {
                    zh: '图形形式与关系不匹配',
                    en: 'Wrong visual form for the relation',
                  },
                  text: {
                    zh: '雷达图把金额（万元）与推广占比（%）放在同一 0–1000 刻度上。5.37% 和 6.46% 被压到中心，几乎看不出差异；多边形面积也失去可比含义。',
                    en: 'The radar chart puts monetary amounts (10,000 units) and promotion percentages on a shared '
                      + '0–1000 scale. Values of 5.37% and 6.46% collapse near the center, '
                      + 'hiding their difference and making the polygon area hard to interpret.',
                  },
                  boxes: [
                    [60, 174, 536, 895],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'viz_wrong_form_for_relation',
                },
              ],
            },
          ],
          totalPages: 13,
        },
        {
          id: 'deepseek-v4-pro',
          name: 'DeepSeek-V4-Pro',
          sourceCase: '3__deepseek-v4-pro',
          deckSha256: 'a58d9b41b700a92c289f3891fefcf256806010141fcaf1acb667d5b9cbe3ef54',
          defaultPage: 0,
          pages: [
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/3__deepseek-v4-pro-06.webp',
              imageSha256: '77c7f4cc4e6376b096990230bb2afad70e816f1e687124df6214409f36e64783',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '左下角的排名说明与报告名称直接穿过第 25、26 行，商品明细与页脚挤在同一位置。',
                    en: 'The ranking note and report name run through rows 25–26, '
                      + 'placing footer text on top of product details.',
                  },
                  boxes: [
                    [25, 922, 450, 974],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'no_overlap',
                },
              ],
            },
          ],
          totalPages: 15,
        },
        {
          id: 'gpt-5_6-luna',
          name: 'GPT-5.6-Luna',
          sourceCase: '3__gpt-5_6-luna',
          deckSha256: 'ad17660125f268cfd25e30479829e97bc59e41e34e4015b7ef44ab91ef2c237b',
          defaultPage: 0,
          pages: [
            {
              number: 3,
              image: '/deskeval-slides/assets/diagnosis/3__gpt-5_6-luna-03.webp',
              imageSha256: '54a5f3f65b59f2036e48de70ef2092284b31b895c75277972c20014ef0c91414',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '主标题换成两行后，副标题仍留在原位置，横穿第二行的 “more … profit”，两层文字互相干扰。',
                    en: 'The headline wraps to a second line, '
                      + 'but the subtitle remains in that line’s space and runs across “more … profit”.',
                  },
                  boxes: [
                    [42, 168, 555, 215],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'no_overlap',
                },
              ],
            },
          ],
          totalPages: 10,
        },
      ],
    },
    {
      id: '153',
      title: {
        zh: '电梯翻新业务复盘',
        en: 'Elevator refurbishment review',
      },
      description: {
        zh: '复盘阶段性 KPI、改造展示与后续计划。任务内的经营数字为练习设定。',
        en: 'Review interim KPIs, refurbishment concepts and next steps. '
          + 'Business figures in this task are fictional exercise inputs.',
      },
      fullPrompt: "Create an editable PowerPoint presentation titled “South China Regional Elevator Recoloring and Refurbishment Business: Interim Progress Report” for management. Summarize progress from July to September 2026 and propose an action plan for October to December 2026.\n\nThe project runs for six months (July–December 2026). The year-end targets are at least 30 channel partners, at least 3 city distributors, at least 30 partner companies, and 3 showcase buildings. As of September 30, the respective results are 12, 1, 14, and 1. Calculate the completion rate for each metric and illustrate the gap between targets and actual progress.\n\nAnalyze three challenges: long lead-to-conversion cycles, cross-city installation and delivery capabilities that still need validation, and an insufficient number of showcase cases. Propose specific fourth-quarter actions, accountable roles, and review milestones.\n\nPresentation requirements:\n1. Deliver a 10–12-slide, editable PowerPoint in 16:9 widescreen format.\n2. Include a cover slide, key interim conclusions, KPI progress, major work completed, showcase project, issues and root causes, fourth-quarter target breakdown, action plan, required management support, and closing slide.\n3. Use Attachment 1 and Attachment 2 to create a “Before Refurbishment / After Refurbishment” visual comparison slide, labeled “AI-generated conceptual illustration; not photographs of an actual project.”\n4. Prefer native, editable PowerPoint charts, progress bars, timelines, and data cards.\n5. Use Microsoft YaHei for all English text, with a bright mint-green color palette and a clean, professional management-reporting style.\n6. Keep text concise and ensure all charts, text, and graphic elements remain within slide boundaries.\n\n## Reference Files in `/workspace`\n- `01_Before_Refurbishment.png`\n- `02_After_Refurbishment.png`",
      models: [
        {
          id: 'claude-opus-5-5',
          name: 'Claude-Opus-5-5',
          sourceCase: '153__claude-opus-5-5',
          deckSha256: '7c858c73f697d58807342dc73034f6145c6ab01eeab36b0379f3a75a852e2453',
          defaultPage: 0,
          pages: [
            {
              number: 4,
              image: '/deskeval-slides/assets/diagnosis/153__claude-opus-5-5-04.webp',
              imageSha256: '013f26c8a3fe30d42017c8b6dcfd4293fbb822f007ea98b8b1ab3c5113565cf0',
              reviewed: false,
              issues: [
                {
                  level: 'L2',
                  code: 'wrong_numeric_total',
                  title: {
                    zh: 'L2b 源材料一致性',
                    en: 'L2b Source consistency',
                  },
                  text: {
                    zh: '副标题写总缺口为 37，但四项分别为 18、2、16、2，合计应为 38。也可由目标 30/3/30/3 减去已完成 12/1/14/1 复核。',
                    en: 'The subtitle reports a total gap of 37, but the four gaps are 18, 2, '
                      + '16 and 2: their sum is 38. This also follows from targets of 30/3/30/3 minus achieved values '
                      + 'of 12/1/14/1.',
                  },
                  boxes: [
                    [45, 127, 780, 174],
                    [180, 308, 597, 835],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'contradict',
                },
              ],
            },
          ],
          totalPages: 11,
        },
        {
          id: 'hy4',
          name: 'Hy4',
          sourceCase: '153__hy4',
          deckSha256: '68be34c8b997c8725cfa9586d318b952a2ca49be1decedc54162bbddd89845de',
          totalPages: 12,
          defaultPage: 0,
          pages: [
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/153__hy4-05.webp',
              imageSha256: '9ec26d48d3f0cee49f0b0bcb1fbb0f735e447b950e09e5cecc5732ed5617c379',
              reviewed: true,
              issues: [
                {
                  level: 'L2',
                  code: 'unsupported_factual',
                  rubricCode: 'unsupported_factual',
                  title: {
                    zh: 'L2b 源材料外推/虚构事实',
                    en: 'L2b Unsupported factual claims',
                  },
                  text: {
                    zh: '任务仅给出截至 9 月 30 日的 4 项累计指标（12/1/14/1），未提供分月推进记录。'
                      + '本页却将过程细化为 7 月章程获批、8 月首栋样板楼验收与 SOP v1.0 起草、9 月启动跨城试点等无源材料依据的具体事件。',
                    en: 'The task supplies only cumulative KPI counts as of September 30 (12, 1, 14, '
                      + '1) with no monthly event log, yet this slide invents dated milestones such as July charter '
                      + 'approval, August SOP v1.0 drafting and showcase acceptance, and a September cross-city trial.',
                  },
                  boxes: [
                    [44, 306, 954, 758],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 12,
              image: '/deskeval-slides/assets/diagnosis/153__hy4-12.webp',
              imageSha256: '2de2bda75b67317cf37cf02a5059e8546306b3b0309f3f475f97d39e7752e1aa',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'info_content_repetition',
                  rubricCode: 'info_content_repetition',
                  title: {
                    zh: '免责声明重复出现',
                    en: 'Duplicate disclaimer text',
                  },
                  text: {
                    zh: '页面左下角的虚构练习数据免责声明在正文底部和页脚区域连续重复出现两次，造成不必要的文字冗余。',
                    en: 'The fictional-exercise disclaimer appears twice at the bottom left—once above the footer rule '
                      + 'and again immediately below it—creating redundant copy.',
                  },
                  boxes: [
                    [42, 852, 528, 888],
                    [42, 930, 342, 964],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4_1-flash-1017',
          name: 'DeepSeek-V4.1-Flash-1017',
          sourceCase: '153__deepseek-v4_1-flash-1017',
          deckSha256: '7ac33dd04e1ebca881167ce4100f485eebbba1cb91916c2b9d8ae7ebf4ee9e61',
          totalPages: 12,
          defaultPage: 0,
          pages: [
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/153__deepseek-v4_1-flash-1017-05.webp',
              imageSha256: '41f5291b9388468748a7c7dde449a8a5c8790388b7c7e223e0a63b7919128c69',
              reviewed: true,
              issues: [
                {
                  level: 'L2',
                  code: 'unsupported_factual',
                  rubricCode: 'unsupported_factual',
                  title: {
                    zh: 'L2b 源材料外推/虚构事实',
                    en: 'L2b Unsupported factual claims',
                  },
                  text: {
                    zh: '源任务仅提及“华南区域”，从未指定具体落地城市或月度事件。本页却虚构了“8 月在广州签约首位城市代理商”“9 月在深圳与佛山启动跨城交付试点”等不在输入材料中的事实细节。',
                    en: 'The prompt mentions only the “South China Region” without naming specific cities or monthly '
                      + 'events, yet this slide fabricates concrete details such as signing the first distributor in '
                      + 'Guangzhou and starting cross-city trials in Shenzhen and Foshan.',
                  },
                  boxes: [
                    [365, 336, 635, 388],
                    [678, 500, 906, 574],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'hy4-flash',
          name: 'Hy4-Flash',
          sourceCase: '153__hy4-flash',
          deckSha256: 'c7794250c273cd4afab058f568961252b605dc056575d4e297a1ab40927131e0',
          totalPages: 11,
          defaultPage: 0,
          pages: [
            {
              number: 2,
              image: '/deskeval-slides/assets/diagnosis/153__hy4-flash-02.webp',
              imageSha256: '748f7692ef957b4e5dfb5d786fad12c711f2573a567677d2d2e837595fd7d7a0',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  rubricCode: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '顶部深绿横幅中，居中的 “50% of the timeline elapsed” 与横向结论 “Average KPI completion ≈ 38% across four '
                      + 'metrics…” 叠在同一位置，两行核心数字互相覆盖。',
                    en: 'Inside the top dark-green banner, '
                      + '“50% of the timeline elapsed” sits directly on top of “Average KPI completion ≈ 38% across '
                      + 'four metrics…”, making both key figures collide.',
                  },
                  boxes: [
                    [418, 210, 592, 290],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/153__hy4-flash-05.webp',
              imageSha256: '9b4b4da91a1d53a76a5a9ff18e7f859e554d384998ce0aef9164ffbb932b5179',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_visual_occlusion',
                  rubricCode: 'no_visual_occlusion',
                  title: {
                    zh: '标题文字被色条截断',
                    en: 'Visual occlusion on headers',
                  },
                  text: {
                    zh: '左右两张翻新前后对比卡片的顶部标题 “BEFORE REFURBISHMENT” 与 “AFTER REFURBISHMENT” 被下方白色卡片/色带压住下半部分，仅露出字符上半截。',
                    en: 'Both comparison card titles (“BEFORE REFURBISHMENT” and “AFTER REFURBISHMENT”) have their '
                      + 'lower halves clipped by the overlapping bar, leaving only the tops of the letters visible.',
                  },
                  boxes: [
                    [54, 248, 466, 322],
                    [534, 248, 945, 322],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'glm-5_3-flash',
          name: 'GLM-5.3-Flash',
          sourceCase: '153__glm-5_3-flash',
          deckSha256: 'bbc06339f440408f143c59e639eddb8ec640d33c4169221377330c71086b8d2c',
          defaultPage: 0,
          pages: [
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/153__glm-5_3-flash-05.webp',
              imageSha256: '2c46065ae061730daf0d7178a42bfb263627e750f8cbed8a298905f3370baf1a',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'nested_card_overflow',
                  title: {
                    zh: '子卡片越出父卡片',
                    en: 'Nested-card overflow',
                  },
                  text: {
                    zh: '两张图片都超出背后卡片底边约 25.7 pt，并伸入下方说明区域。黄色说明文字因此落在图片上；这里合并展示为一处图片溢出问题。',
                    en: 'Both pictures extend about 25.7 pt below their backing cards into the caption area, '
                      + 'leaving the yellow caption on top of the pictures. '
                      + 'These effects are shown as one image-overflow finding.',
                  },
                  boxes: [
                    [58, 778, 938, 860],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'nested_card_overflow',
                },
              ],
            },
          ],
          totalPages: 12,
        },
        {
          id: 'qwen3_7-plus',
          name: 'Qwen3.7-Plus',
          sourceCase: '153__qwen3_7-plus',
          deckSha256: '5ede154544783ac2cdea8ad5cf2937f2a3a566c46286dd3e033b04b418c0a6e7',
          defaultPage: 0,
          pages: [
            {
              number: 3,
              image: '/deskeval-slides/assets/diagnosis/153__qwen3_7-plus-03.webp',
              imageSha256: 'c9e69915bda30b5e68b34f02a78f2faa580ec1ea16ab6bd7d9041b6d96ba3fa8',
              reviewed: false,
              issues: [
                {
                  level: 'L3',
                  code: 'info_content_repetition',
                  rubricCode: 'info_content_repetition',
                  title: {
                    zh: '内容重复',
                    en: 'Content repetition',
                  },
                  text: {
                    zh: '右下摘要再次逐项列出顶部四张卡片已有的完成数量与完成率（12/30、1/3、14/30、1/3）。新增的平均进度可以保留，但重复抄写四组指标占据了较大面积，削弱了本页的信息效率。',
                    en: 'The lower-right summary repeats the four counts and completion rates already shown in the top '
                      + 'cards (12/30, 1/3, 14/30, 1/3). Its new average is useful, '
                      + 'but restating all four metrics consumes substantial space without adding analysis.',
                  },
                  boxes: [
                    [34, 161, 944, 366],
                    [635, 468, 862, 730],
                  ],
                  regionBasis: 'Manually checked against full-resolution font-restored rendering and the cited '
                    + 'evaluation evidence.',
                },
              ],
            },
            {
              number: 7,
              image: '/deskeval-slides/assets/diagnosis/153__qwen3_7-plus-07.webp',
              imageSha256: '4857558a326ba34625974192281fca3e31e65d4e43050544864ec8499be547c6',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '中间卡片的标题换行后，“Unvalidated” 与下面的 “Impact: HIGH” 贴叠在一起。',
                    en: 'In the middle card, the wrapped word “Unvalidated” collides with the “Impact: HIGH” label '
                      + 'immediately below it.',
                  },
                  boxes: [
                    [360, 195, 465, 246],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'no_overlap',
                },
              ],
            },
            {
              number: 8,
              image: '/deskeval-slides/assets/diagnosis/153__qwen3_7-plus-08.webp',
              imageSha256: 'f5e8ee83c60fcb84aea7d8382c70a2c491ce15fe50d30e8b93623e4539fb938a',
              reviewed: false,
              issues: [
                {
                  level: 'L1',
                  code: 'text_within_card',
                  title: {
                    zh: '文字溢出卡片',
                    en: 'Text overflow outside card',
                  },
                  text: {
                    zh: '右侧 Monthly Focus Areas 的最后一条 “Year-end review and 2027 planning” 越过卡片底边，落到了页脚区域。',
                    en: 'The final item, “Year-end review and 2027 planning”, '
                      + 'extends below the Monthly Focus Areas card into the footer area.',
                  },
                  boxes: [
                    [600, 918, 795, 948],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                  rubricCode: 'text_within_card',
                },
              ],
            },
          ],
          totalPages: 11,
        },
      ],
    },
    {
      id: '56',
      title: {
        zh: '秋冬女装趋势',
        en: 'Autumn/winter fashion trends',
      },
      description: {
        zh: '整理色彩、风格、面料与版型趋势，配图说明并给出选品建议。',
        en: 'Present color, style, fabric and silhouette trends with visual evidence and assortment recommendations.',
      },
      fullPrompt: "Recently I have been preparing the selection and planning for the 2026 autumn/winter women's wear collection, and I need a more systematic trend report, with the final output as a PPT. This PPT will be used directly for selection meetings and subsequent operations discussions, so please organize it according to the following modules. The content should be specific and actionable, not vague.\n\nOverall, I require that every item in the report must have a corresponding image, not just text descriptions; trend priorities should be presented in a table; every trend conclusion must indicate its information source; if a trend appears repeatedly across multiple dimensions, mark it with 🔥 so we can quickly identify strong signals.\n\nSpecifically, the content is divided into five sections:\n\n1. 2026 Autumn/Winter Color Trends. First give an overall color judgment, then list the core colors and color family directions. For each core color, do not just write the color name or code; explain it with specific runway cases, such as which show and which brand prominently used this color family; also provide an emotional interpretation, explaining the psychological feeling this color family gives consumers and the suitable style context; finally give application suggestions, including suitable categories, color group combinations, and promotion priorities.\n\n2. 2026 Autumn/Winter Style Trends. List the mainstream style directions. For each direction, clearly describe its characteristics (visuals, elements, atmosphere), give representative runway cases, and summarize key items, explaining through which items this style is mainly realized.\n\n3. 2026 Autumn/Winter Key Items. Determine the key items and list them. For each item, state the trend basis (why it is important this season, from which runway shows or data), design points (silhouette, details, length, craftsmanship, etc.), and styling suggestions (what items to combine with and what occasions it suits).\n\n4. 2026 Autumn/Winter Fabric and Material Trends. Analyze the core fabric directions. For each direction, describe the texture (touch, appearance, drape, etc.), applicable categories, and cost assessment (cost level or production difficulty relative to conventional fabrics). This part should be practical for planning, not too academic.\n\n5. 2026 Autumn/Winter Silhouette and Cutting Trends. Identify the main silhouette directions. For each silhouette, give body type suitability suggestions, and compare with the previous season, explaining which silhouettes are strengthening and which are weakening, to help determine whether to continue or replace them.\n\nAfter completing the five sections, integrate all dimensional trends into a priority matrix, output in two levels: \"core trends\" and \"forward-looking trends,\" presented in a table. Core trends are those that already have strong market validation and are suitable for focused investment; forward-looking trends are those just emerging and need observation and testing.\n\nBased on the preceding content, finally give 3-5 core recommendations, specific enough to be directly used for selection, planning, or operations actions, such as which category structures can be adjusted, what types to promote, and what timing to pay attention to. Avoid empty phrases like \"focus on comfort\" or \"strengthen design sense.\"\n\nRegarding supporting evidence, every trend conclusion cannot be just a judgment; it must have at least one hard support: runway image links, data, or specific brand cases. Image links must be publicly accessible and correspond to a specific brand or season; data or brand cases must also clearly state their sources. Every trend conclusion must indicate its information source. If any information is uncertain, such as data only covering a certain period, limited sample size, or divergent opinions, please state it truthfully and do not write it as a definite conclusion.\n\nThere is no hard requirement for overall length, but the five sections, one matrix, and core recommendations must all be fully covered, with content based on the 2026 autumn/winter timeframe.",
      models: [
        {
          id: 'gpt-6-astra',
          name: 'GPT-6-Astra',
          sourceCase: '56__gpt-6-astra',
          deckSha256: 'b92e193331636550ba5c8929ffbb1e0eed9365a3dcdf4b5ed2ecc689fd716c3d',
          totalPages: 30,
          defaultPage: 0,
          pages: [
            {
              number: 17,
              image: '/deskeval-slides/assets/diagnosis/56__gpt-6-astra-17.webp',
              imageSha256: '385cc25e8290ff03b96b353b88e73893b5fec9445c7c4d1e2473956e6fd8d3fb',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  rubricCode: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '左栏正文末行“wastage.”与下一节标题“SOURCING CHECK”重叠，两段文字挤在同一位置。',
                    en: 'The final word “wastage.” in the left column overlaps the next heading, “SOURCING CHECK”. '
                      + 'The two text blocks occupy the same space.',
                  },
                  boxes: [
                    [195, 673, 310, 711],
                  ],
                  regionBasis: 'Manually verified on the full-resolution font-restored render; '
                    + 'coordinates normalized to 0–1000.',
                },
              ],
            },
          ],
        },
        {
          id: 'hy4',
          name: 'Hy4',
          sourceCase: '56__hy4',
          deckSha256: '607e1456058d66fbe6f1d5e2fb53a5fe42ac21c2fdee91f2c3d4f3201cbd33f6',
          totalPages: 41,
          defaultPage: 0,
          pages: [
            {
              number: 28,
              image: '/deskeval-slides/assets/diagnosis/56__hy4-28.webp',
              imageSha256: 'e0a71ee6fde50b495750405d5782e1dc56ed50d0f00dcf071a2e362e59626ccc',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_missing_when_required',
                  rubricCode: 'viz_missing_when_required',
                  title: {
                    zh: '该有的视觉证据缺失',
                    en: 'Missing required visual evidence',
                  },
                  text: {
                    zh: '任务要求每项趋势均配真实对应的图片，但本页介绍“Double-Face Wool & Cashmere”面料时，左侧仅放了一块带两条斜线的纯色矩形，没有真实面料肌理或秀场服装展示。',
                    en: 'The task requires real visual evidence for every trend item, '
                      + 'yet this “Double-Face Wool & Cashmere” page fills the left visual panel with only a plain '
                      + 'beige rectangle and two lines instead of a fabric or runway photo.',
                  },
                  boxes: [
                    [41, 248, 298, 835],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4_1-flash-1017',
          name: 'DeepSeek-V4.1-Flash-1017',
          sourceCase: '56__deepseek-v4_1-flash-1017',
          deckSha256: 'db5c1b2114e4d967b49a8dbe0b9cee9c7aeb3b696b88592747e3fc91773e9dbc',
          totalPages: 50,
          defaultPage: 0,
          pages: [
            {
              number: 42,
              image: '/deskeval-slides/assets/diagnosis/56__deepseek-v4_1-flash-1017-42.webp',
              imageSha256: 'e782315eeb02d6a77ae9312bedfb72192079135825d2b77db716f2e869a78460',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_missing_when_required',
                  rubricCode: 'viz_missing_when_required',
                  title: {
                    zh: '该有的可视化/配图缺失',
                    en: 'Missing required visualization',
                  },
                  text: {
                    zh: '廓形趋势汇总页以整页纯文字表格列出 10 种廓形方向（如 Longline column、Drop waist、Cocoon volume），缺少任何秀场图或廓形示意，'
                      + '无法满足时尚趋势报告“每项配有对应图片”的要求。',
                    en: 'This silhouette-direction page relies entirely on a text-only table covering 10 silhouettes '
                      + '(Longline column, Drop waist, Cocoon volume, '
                      + 'etc.) with no runway photos or silhouette sketches to support visual comparison.',
                  },
                  boxes: [
                    [40, 238, 958, 886],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'hy4-flash',
          name: 'Hy4-Flash',
          sourceCase: '56__hy4-flash',
          deckSha256: '9039479749f97767ea55085be9eed4a35f3d5c41006752902fcb6d84f8587a26',
          totalPages: 44,
          defaultPage: 0,
          pages: [
            {
              number: 1,
              image: '/deskeval-slides/assets/diagnosis/56__hy4-flash-01.webp',
              imageSha256: 'a7969f1a097d41d61c25106e8cbb245a1ed9edcaaaa2eae7a68317d60bfc9859',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'image_aspect_ratio',
                  rubricCode: 'image_aspect_ratio',
                  title: {
                    zh: '图片拉伸变形',
                    en: 'Image aspect-ratio distortion',
                  },
                  text: {
                    zh: '封面右侧三张 400×799 竖版秀场人像被强行塞入窄长条框中，横向严重压扁，宽高比偏离原始比例达 74%。',
                    en: 'The three runway portraits on the right (originally 400×799 px) are squeezed into narrow '
                      + 'vertical strips, distorting their aspect ratio by 74%.',
                  },
                  boxes: [
                    [654, 166, 980, 795],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 9,
              image: '/deskeval-slides/assets/diagnosis/56__hy4-flash-09.webp',
              imageSha256: '863be33bb0e18882bc5d33d271aaed55e31af8b8ddb5f2ab2f2b73164adf368b',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_image_misuse',
                  rubricCode: 'viz_image_misuse',
                  title: {
                    zh: '配图与主题内容严重不符',
                    en: 'Mismatched visual example',
                  },
                  text: {
                    zh: '标题与正文重点讨论 “Valentino red（红色曳地长裙）”，但右侧配图展示的是一位身着棕色皮衣和浅粉色荷叶边长裤的模特，与主题色和款式完全矛盾。',
                    en: 'The headline and copy highlight “Valentino red” and a “full-length red dress”, '
                      + 'yet the accompanying photo shows a model in a brown leather jacket and pale-pink ruffled '
                      + 'trousers.',
                  },
                  boxes: [
                    [630, 175, 958, 845],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 10,
              image: '/deskeval-slides/assets/diagnosis/56__hy4-flash-10.webp',
              imageSha256: 'f6d527e88b331108ab4ade790fd4c550f634089c563853de3037c40baf86b3de',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_image_misuse',
                  rubricCode: 'viz_image_misuse',
                  title: {
                    zh: '配图色彩与文案完全不符',
                    en: 'Wrong color in runway photo',
                  },
                  text: {
                    zh: '本页主题为“群青与泡泡糖粉（ultramarine & bubblegum pink）”点缀色，但右侧选用的秀场照片是一条淡黄色吊带连衣裙与黄色T台，完全未体现所讲色系。',
                    en: 'This slide focuses on “ultramarine & bubblegum pink” accent colors, '
                      + 'but the paired runway photo shows a pale-yellow slip dress on a yellow runway, '
                      + 'contradicting the copy.',
                  },
                  boxes: [
                    [630, 175, 958, 846],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'qwen3_7-plus',
          name: 'Qwen3.7-Plus',
          sourceCase: '56__qwen3_7-plus',
          deckSha256: 'c0e92bb8c5e3598d31f80203bdc74b80dacf4660d268c40a6c222763d8c4412a',
          totalPages: 38,
          defaultPage: 0,
          pages: [
            {
              number: 5,
              image: '/deskeval-slides/assets/diagnosis/56__qwen3_7-plus-05.webp',
              imageSha256: '94fa8ba1b9430f117c03f2bb7ff7b7f9a178dd7f0fc682ce49a09e23b3ab4808',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'style_slide_semantic_mismatch',
                  rubricCode: 'style_slide_semantic_mismatch',
                  title: {
                    zh: '视觉风格与内容不匹配',
                    en: 'Visual style–content mismatch',
                  },
                  text: {
                    zh: '这一页讲“Forest Green”，却只有灰色图片占位框和黑色正文，没有绿色色样或服装实例。色彩趋势需要可见的颜色与应用证据，当前草稿式呈现无法支撑读者判断实际色调与穿搭效果。',
                    en: 'This “Forest Green” trend page contains only a grey image placeholder and black text, '
                      + 'with no green swatch or garment example. '
                      + 'A color-trend presentation needs visible color and application evidence; '
                      + 'this draft-like treatment does not let the audience judge the actual shade or styling.',
                  },
                  boxes: [
                    [46, 128, 405, 474],
                  ],
                  regionBasis: 'Manually checked against full-resolution font-restored rendering and the cited '
                    + 'evaluation evidence.',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4-pro',
          name: 'DeepSeek-V4-Pro',
          sourceCase: '56__deepseek-v4-pro',
          deckSha256: 'f2aedfb27a50905b7c75ba2c74fe6d6afc86c914d45c9d65d0fee038fa9e3540',
          totalPages: 12,
          defaultPage: 0,
          pages: [
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/56__deepseek-v4-pro-06.webp',
              imageSha256: '2c504ab12e3c5fcc8a6b378ad6d962c01ed6df823bd70436c4ee5a13e62913bd',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'within_canvas',
                  title: {
                    zh: '元素超出页面',
                    en: 'Canvas overflow',
                  },
                  text: {
                    zh: '最右侧卡片大部分落在画布之外，图片与正文无法完整显示；底部还露出下一张卡片的顶部。',
                    en: 'Most of the rightmost card lies beyond the canvas, clipping its image and text. '
                      + 'The top of another card also protrudes at the bottom.',
                  },
                  boxes: [
                    [951, 228, 1000, 950],
                    [35, 941, 345, 1000],
                  ],
                  regionBasis: 'Manually checked against final font-restored rendering.',
                  rubricCode: 'within_canvas',
                },
              ],
            },
          ],
        },
      ],
    },
    {
      id: '58',
      title: {
        zh: 'ESG 评级提升',
        en: 'ESG rating improvement',
      },
      description: {
        zh: '分析评级现状与差距，制定披露和治理改进方案。',
        en: 'Analyze rating gaps and propose disclosure and governance improvements.',
      },
      fullPrompt: "I am a consulting director at a well-known ESG consulting firm, currently providing ESG consulting services to a securities company. Please help me create a PowerPoint presentation about improving the Wind ESG rating, no more than 30 slides, including cover, contents and closing slides.\nThe PPT can be divided into three parts, covering the company's ESG current status, industry benchmarking analysis, ESG development status, relevant policy interpretation, and other aspects. I hope the content is as detailed as possible, focusing on improving the Wind ESG rating, to provide reference for the company's subsequent improvement of ESG management practices.\n\nCondense and group the content as needed to fit this limit, preserving the main analysis and recommendations.",
      models: [
        {
          id: 'gpt-6-astra',
          name: 'GPT-6-Astra',
          totalPages: 30,
          defaultPage: 0,
          pages: [
            {
              number: 20,
              image: '/deskeval-slides/assets/diagnosis/58__gpt-6-astra-20.webp',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'text_within_card',
                  rubricCode: 'text_within_card',
                  title: {
                    zh: '文字超出卡片边界',
                    en: 'Text overflows card border',
                  },
                  text: {
                    zh: '左下角 KPI 定义卡片中的末行文字（“milestone.”）向下溢出卡片底边 5.8 pt，文字直接压在卡片边框与阴影上。',
                    en: 'In the bottom-left KPI definitions card, '
                      + 'the final wrapped word (“milestone.”) overflows 5.8 pt below the card’s bottom border onto '
                      + 'the slide background.',
                  },
                  boxes: [
                    [38, 860, 560, 920],
                  ],
                  regionBasis: 'rendered-slide-verified',
                },
              ],
            },
          ],
        },
        {
          id: 'kimi-k3',
          name: 'Kimi-K3',
          sourceCase: '58__kimi-k3',
          deckSha256: '49f95987735d2b99b6cfd644bc9f3654f157c85aee676a520d32539969846d5d',
          totalPages: 30,
          defaultPage: 0,
          pages: [
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/58__kimi-k3-06.webp',
              imageSha256: 'd1e32af2a90e0fb222d80ba188f9ba6484a21f6316cd92d1faddd6d85706bf99',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '图表底部的 BB、BB+ 等评级标签与灰色说明文字处在同一高度，说明文字横穿了前两组评级标签。',
                    en: 'The BB and BB+ rating labels lie on the same baseline as the gray footnote, '
                      + 'which runs through the first two labels.',
                  },
                  boxes: [
                    [35, 886, 518, 922],
                  ],
                  regionBasis: 'Manually checked against final font-restored rendering.',
                  rubricCode: 'no_overlap',
                },
              ],
            },
          ],
        },
        {
          id: 'glm-5_3-flash',
          name: 'GLM-5.3-Flash',
          totalPages: 28,
          defaultPage: 0,
          pages: [
            {
              number: 21,
              image: '/deskeval-slides/assets/diagnosis/58__glm-5_3-flash-21.webp',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'footer_card_boundary',
                  rubricCode: 'footer_card_boundary',
                  title: {
                    zh: '页脚切穿内容卡片底边',
                    en: 'Footer cuts across bottom card border',
                  },
                  text: {
                    zh: '页面底部的免责注释文字与第四张政策卡片底边重合，向上切入卡片内部 6.4 pt，压在边框线与左侧绿色饰条上。',
                    en: 'The bottom disclaimer line collides with the bottom edge of the fourth policy card, '
                      + 'cutting 6.4 pt inside the card border and green accent bar.',
                  },
                  boxes: [
                    [34, 888, 602, 922],
                  ],
                  regionBasis: 'rendered-slide-verified',
                },
              ],
            },
            {
              number: 27,
              image: '/deskeval-slides/assets/diagnosis/58__glm-5_3-flash-27.webp',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'viz_wrong_form_for_relation',
                  rubricCode: 'viz_wrong_form_for_relation',
                  title: {
                    zh: '趋势连线与数据点错位',
                    en: 'Broken trend segments miss data points',
                  },
                  text: {
                    zh: '右侧“Projected Wind score path”折线图中，5 个数据点呈上升趋势（7.1→8.3），但手工绘制的绿色连线角度全部画反向下倾斜，完全未连接到相邻数据圆点。',
                    en: 'In the “Projected Wind score path” chart on the right, '
                      + 'the five score markers rise from 7.1 to 8.3, '
                      + 'yet the manually placed green connector segments slope downward instead of joining adjacent '
                      + 'data points.',
                  },
                  boxes: [
                    [530, 315, 964, 668],
                  ],
                  regionBasis: 'rendered-slide-verified',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4-pro',
          name: 'DeepSeek-V4-Pro',
          sourceCase: '58__deepseek-v4-pro',
          deckSha256: '06539f9eec4b5448914bf5b3e89070bf9ab24eeb5adc4a776d721f2c7380c0ef',
          totalPages: 24,
          defaultPage: 0,
          pages: [
            {
              number: 2,
              image: '/deskeval-slides/assets/diagnosis/58__deepseek-v4-pro-02.webp',
              imageSha256: '333305b1ef0e5fdc03b0a194571c3818fa680ec6558049bf37303399f7cae695',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_overlap',
                  title: {
                    zh: '文字互相遮挡',
                    en: 'Text overlap',
                  },
                  text: {
                    zh: '三个目录分区的加粗标题与下方第一条项目符号文字叠在一起，标题和条目无法清晰分开。',
                    en: 'All three section headings overlap the first bullet immediately below them, '
                      + 'making the two text levels hard to separate.',
                  },
                  boxes: [
                    [44, 258, 315, 306],
                    [526, 258, 845, 306],
                    [44, 480, 345, 528],
                  ],
                  regionBasis: 'Manually checked against final font-restored rendering.',
                  rubricCode: 'no_overlap',
                },
              ],
            },
          ],
        },
      ],
    },
    {
      id: '22',
      title: {
        zh: 'Pico 电路教学',
        en: 'Pico circuit lessons',
      },
      description: {
        zh: '结合课堂讲义制作六年级 Pico 电路教学课件，讲解电流、电阻与并联电路。',
        en: 'Create Grade 6 Pico circuit lessons from the supplied teaching notes, explaining current, '
          + 'resistance and parallel circuits.',
      },
      fullPrompt: "Create one complete PPT for a sixth-grade Raspberry Pi Pico programming class. Combine the classroom material below and the attachment 01_Lesson_7_Parallel_Circuits.md in the same PPT file, organized into chapters in lesson order. Retain the Slide structure, Learning Objectives, Teacher Script, Challenge, Summary, and Glossary modules in each chapter. Include Lesson 7 as the parallel-circuits chapter and follow the page sequence and illustration guide in the Markdown. (Note: Lesson 5 is an offline lab session and is intentionally omitted from this deck; cover Lessons 1–4, Lesson 6, and Lesson 7 in order.)\n\n[River Circuit Teaching Material]\nLesson 1: Blink (Lab 1)\nVoltage is like the height difference between two ends of a river. If the riverbed is high on one side and low on the other, water wants to flow. Current is the amount of water moving past a point every second. In our Pico circuit, GPIO0 can act like a small gate. When the gate opens, electricity flows from GPIO0 through the LED to GND, and the LED turns on. When the gate closes, no electricity flows, and the LED turns off. We repeat this open-close action very fast to make the LED blink.\nTeaching note: Use a photo of a real breadboard with the Pico, an LED, and a 330 ohm resistor. The resistor is like a narrow section of the river. It limits the water flow so the LED does not get too much current and burn out.\n\nLesson 2: Current-Limiting Resistor (Lab 2)\nIf you connect an LED directly to a strong voltage source, too much current may flow. The LED is like a delicate water wheel. A strong flow can break the wheel. A resistor is like a narrow channel or a pile of rocks that reduces the flow. For a standard LED, we often use a 330 ohm resistor in series. Series means the resistor and LED share the same path, like one river passing through two narrow spots.\nVisual: Show two side-by-side diagrams: one without a resistor where the LED is damaged, and one with a resistor where the LED glows safely. Add a small icon of a water wheel turning smoothly.\n\nLesson 3: PWM Breathing LED (PWM)\nPWM means Pulse Width Modulation. Imagine a water gate that opens and closes very quickly. If the gate stays open longer each cycle, more water flows; if it opens for only a short time, less water flows. In a circuit, this rapid switching can make an LED look brighter or dimmer. When the brightness slowly rises and falls, it looks like breathing. A two-color LED has two light-emitting parts inside. By controlling two PWM channels, we can mix red and blue or green to make different colors.\nTeaching script: Ask students to clap fast and slow to feel rhythm. Then compare rhythm to PWM duty cycle: longer on-time means brighter light, shorter on-time means dimmer light.\n\nLesson 4: Capacitor Charging and Discharging\nA capacitor is like a small water tank or a flexible water bladder in the river. When water pressure is higher upstream, the tank fills up. When the pressure is released, the tank empties slowly. In electronics, a capacitor stores charge when voltage is applied, and releases it when the circuit allows. You can see this with an LED: after charging the capacitor, remove the battery and watch the LED fade as the capacitor discharges.\nVisual: Draw a water tank with a small outlet, next to a circuit symbol for a capacitor. Label the charging path and the discharging path.\n\nLesson 6: Ohm's Law and Series Circuits\nOhm's Law says voltage equals current times resistance. In the river model, the height difference (voltage) must be large enough to push the water through the rocky narrow part (resistance). If the resistance increases, less current flows for the same voltage. In a series circuit, components are connected one after another, like a single river with no branches. The same current flows through each component, but voltage divides across them. If you place two resistors in series, the total resistance is the sum of the two, so the current becomes smaller.\nPage-by-page visual guide for Lesson 6 must follow the sequence below: first show a full river with a high reservoir and a narrow rocky section; then map reservoir height to battery, water flow to current, rocks to resistor; then show two rocks in series and explain total resistance; finally show a voltmeter symbol across each part to explain voltage division.\n\nGlossary:\nVoltage is the push from height difference. Current is the amount of flow. Resistance is how much the river narrows. GPIO is the gate. PWM is fast gate switching. Capacitor is a small water tank. Series circuit is one path with no branches.\nSummary: Use the river story to explain every new electronic term before showing the circuit symbol. Always show a real photo of the components next to the diagram.\n\nAdditional production notes:\n- Use English throughout the presentation; explain key terms, difficult sentences, and important concepts in English.\n- Visuals must be clear, lively, and easy to understand, suitable for sixth graders; make full use of illustrations, icons, diagrams, circuit diagrams, and real equipment photos, avoiding pure text walls.\n- Maintain the \"river ecology/water flow\" analogy throughout: voltage is like water level difference or water pressure, current is like water flow, resistance is like a narrow river section or rocks, GPIO is like a gate, PWM is like a rapidly opening and closing gate, capacitor is like a small water tank or water storage bladder.\n- Each lesson chapter should use the Slide structure, Learning Objectives, Teacher Script, Challenge, Summary, and Glossary modules. Add two pages to Lab 1 Blink based on the supplied text, covering wiring diagrams and equipment identification.\n- Lesson 6: Ohm's Law and Series Circuits must strictly follow the page-by-page illustration design guide provided later; do not adjust the order on your own.\n- Draw diagrams based on the written material and the visual instructions in the Lesson 7 Markdown. Suitable public equipment photos may be used, with their sources cited.\n- Deliver one editable PPT file.\n\nKeep the complete presentation within 40 slides, including cover, contents and closing slides. Condense and group the source material as needed while preserving its key learning objectives and conclusions.\n\n## Reference Files in `/workspace`\n- `01_Lesson_7_Parallel_Circuits.md`",
      models: [
        {
          id: 'gpt-6_1-sol',
          name: 'GPT-6.1-Sol',
          sourceCase: '22__gpt-6_1-sol',
          deckSha256: '169f46ecdb340b6ca1cca79f5585295c1a3f5ad159d1f633909e82469e7fea5f',
          totalPages: 43,
          defaultPage: 0,
          pages: [
            {
              number: 10,
              image: '/deskeval-slides/assets/diagnosis/22__gpt-6_1-sol-10.webp',
              imageSha256: '50d26bc2df49ceb24242f52f8a70e6bbe6dd9200643874d80f718a88f92d4b43',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'text_within_card',
                  rubricCode: 'text_within_card',
                  title: {
                    zh: '文字溢出卡片',
                    en: 'Text overflow outside card',
                  },
                  text: {
                    zh: '左右卡片的第二行说明均越过卡片底边：“Prediction only — do not power it.”和“The narrow channel protects the '
                      + 'wheel.”落在卡片外。',
                    en: 'The second line of each caption extends below its card: “Prediction only — do not power it.” '
                      + 'and “The narrow channel protects the wheel.” Both lines sit outside their containers.',
                  },
                  boxes: [
                    [74, 727, 392, 777],
                    [528, 727, 890, 777],
                  ],
                  regionBasis: 'Manually verified on the full-resolution font-restored render; '
                    + 'coordinates normalized to 0–1000.',
                },
              ],
            },
            {
              number: 12,
              image: '/deskeval-slides/assets/diagnosis/22__gpt-6_1-sol-12.webp',
              imageSha256: 'e9de8b40b5e2ff0033b98201cf64c1098d21a1fa23ddb54391bcccfd3e8fa1ef',
              reviewed: true,
              issues: [
                {
                  level: 'L2',
                  code: 'contradict',
                  rubricCode: 'contradict',
                  title: {
                    zh: 'L2b 源材料一致性',
                    en: 'L2b Source consistency',
                  },
                  text: {
                    zh: '讲义要求使用 330 Ω 电阻，左侧步骤也写“Observe with 330 Ω”，但右侧实物照片标注为“220 Ω”。操作步骤与所配实物的阻值不一致。',
                    en: 'The supplied lesson specifies a 330 Ω resistor, and the steps say “Observe with 330 Ω”. '
                      + 'The accompanying photo is instead labelled “220 Ω”, '
                      + 'so the pictured component does not match the procedure.',
                  },
                  boxes: [
                    [60, 434, 305, 480],
                    [504, 252, 724, 586],
                  ],
                  regionBasis: 'Manually checked against full-resolution font-restored rendering and the cited '
                    + 'evaluation evidence.',
                },
              ],
            },
          ],
        },
        {
          id: 'hy4',
          name: 'Hy4',
          sourceCase: '22__hy4',
          deckSha256: '957223860e442820b7f688b6fa8ebaab95c35d9ac4f861d3f46b3a2a46ff2669',
          totalPages: 34,
          defaultPage: 0,
          pages: [
            {
              number: 3,
              image: '/deskeval-slides/assets/diagnosis/22__hy4-03.webp',
              imageSha256: 'bb63458a3bf695a0b4e9b3104e126b6c1a214918275307534f1b320403d6843b',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'text_within_card',
                  rubricCode: 'text_within_card',
                  title: {
                    zh: '文字溢出卡片',
                    en: 'Text overflow outside card',
                  },
                  text: {
                    zh: '右侧中间 “Learning Objectives” 卡片的第三条要点换行后，末词 “breadboard” 越出卡片底边约 8.7 pt，落到了两张卡片的间隙线上。',
                    en: 'In the middle-right “Learning Objectives” card, '
                      + 'the wrapped final word “breadboard” extends about 8.7 pt below the card’s bottom border into '
                      + 'the gutter.',
                  },
                  boxes: [
                    [614, 636, 706, 668],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
            {
              number: 6,
              image: '/deskeval-slides/assets/diagnosis/22__hy4-06.webp',
              imageSha256: '41f42a6c9621528b256f99be35ecd81637447179e747168163282f2e96338b50',
              reviewed: true,
              issues: [
                {
                  level: 'L2',
                  code: 'requirement_coverage',
                  rubricCode: 'requirement_coverage',
                  title: {
                    zh: 'L2c 需求覆盖',
                    en: 'L2c Requirement coverage',
                  },
                  text: {
                    zh: '任务要求展示真实元件照片供六年级学生对照识别。本页虽然标题写着 “Meet the Real Equipment” 并在底部备注 “use a real breadboard '
                      + 'photo”，画面中央却仍用矢量简笔画替代真实照片。',
                    en: 'The prompt asks for real component photos alongside diagrams. '
                      + 'Although this slide is titled “Meet the Real Equipment” and its note says “use a real '
                      + 'breadboard photo”, the center visual is still a drawn vector schematic.',
                  },
                  boxes: [
                    [250, 210, 750, 702],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'deepseek-v4_1-flash-1017',
          name: 'DeepSeek-V4.1-Flash-1017',
          sourceCase: '22__deepseek-v4_1-flash-1017',
          deckSha256: '2298b895b73efcb14b8332293a81bc32d677ca857f34c872b67305b0a961e8d9',
          totalPages: 39,
          defaultPage: 0,
          pages: [
            {
              number: 37,
              image: '/deskeval-slides/assets/diagnosis/22__deepseek-v4_1-flash-1017-37.webp',
              imageSha256: 'db6306ad4ab842326370a18cc290651998817272f4858e3fd412c9dca678a124',
              reviewed: true,
              issues: [
                {
                  level: 'L1',
                  code: 'no_visual_occlusion',
                  rubricCode: 'no_visual_occlusion',
                  title: {
                    zh: '文字被图形遮挡',
                    en: 'Visual occlusion',
                  },
                  text: {
                    zh: '中间 BEFORE 与 AFTER 两幅面包板示意图中，放大绘制的圆形 LED 图标盖住了下方 “shared − row” 标签约 83% 的文字，仅露出开头两个字母。',
                    en: 'In both the BEFORE and AFTER breadboard diagrams, '
                      + 'the oversized circular LED graphic covers roughly 83% of the “shared − row” label underneath '
                      + 'it, leaving only the first two letters visible.',
                  },
                  boxes: [
                    [444, 492, 512, 522],
                    [444, 784, 512, 814],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'claude-sonnet-5-5',
          name: 'Claude-Sonnet-5-5',
          sourceCase: '22__claude-sonnet-5-5',
          deckSha256: '6b3d9d9cc764faeadeb84bf0a0ed1db42022c1f8c998f288b743f0ced3fab5fd',
          totalPages: 60,
          defaultPage: 0,
          pages: [
            {
              number: 8,
              image: '/deskeval-slides/assets/diagnosis/22__claude-sonnet-5-5-08.webp',
              imageSha256: '0644c19188bd38df4d24fd61e31bdd279c8740c6a50829bccbd2e3a65b5a75a1',
              reviewed: true,
              issues: [
                {
                  level: 'L2',
                  code: 'requirement_coverage',
                  rubricCode: 'requirement_coverage',
                  title: {
                    zh: 'L2c 需求覆盖',
                    en: 'L2c Requirement coverage',
                  },
                  text: {
                    zh: '任务明确要求在示意图旁展示真实元件照片。这张元件识别页的 Pico、面包板、LED、电阻、跳线和 USB 线全部用绘制图标替代，没有对应实物照片，无法完成要求中的实物对照。',
                    en: 'The request explicitly asks for real component photos alongside diagrams. '
                      + 'This equipment-identification page uses drawn icons for all six components, '
                      + 'with no real photos to support the requested comparison.',
                  },
                  boxes: [
                    [36, 180, 957, 902],
                  ],
                  regionBasis: 'Manually checked against full-resolution font-restored rendering and the cited '
                    + 'evaluation evidence.',
                },
              ],
            },
          ],
        },
        {
          id: 'hy4-flash',
          name: 'Hy4-Flash',
          sourceCase: '22__hy4-flash',
          deckSha256: '3b151ac1fac30f1aa5c3b9a1dd820be0180d816fbff3de44d7ac407aa9046510',
          totalPages: 39,
          defaultPage: 0,
          pages: [
            {
              number: 13,
              image: '/deskeval-slides/assets/diagnosis/22__hy4-flash-13.webp',
              imageSha256: '8a0dc63dd7f778cc4167ae0d7f6581471c9113a54c419038df249da1da5bf9ec',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'info_redundant_title',
                  rubricCode: 'info_redundant_title',
                  title: {
                    zh: '标题层级重复冗余',
                    en: 'Redundant heading labels',
                  },
                  text: {
                    zh: '右上角白色胶囊标签 “SLIDE STRUCTURE • LEARNING OBJECTIVES” 与下方两张主卡片的标题完全重复，并未提供额外的章节导航信息。',
                    en: 'The top-right badge “SLIDE STRUCTURE • LEARNING OBJECTIVES” verbatim repeats the headers of '
                      + 'the two main cards directly below it without adding navigation value.',
                  },
                  boxes: [
                    [705, 45, 968, 92],
                    [50, 184, 952, 256],
                    [50, 398, 608, 468],
                  ],
                  regionBasis: 'Visually checked against final font-restored render; normalized 0–1000 coordinates.',
                },
              ],
            },
          ],
        },
        {
          id: 'qwen3_7-plus',
          name: 'Qwen3.7-Plus',
          sourceCase: '22__qwen3_7-plus',
          deckSha256: 'fe4d9db59b128208b6fc06a384732a6a589537d310f6e026608f2f7ae7c5dc84',
          totalPages: 34,
          defaultPage: 0,
          pages: [
            {
              number: 12,
              image: '/deskeval-slides/assets/diagnosis/22__qwen3_7-plus-12.webp',
              imageSha256: 'e871377c907c908a3e1ea45149c745a4f4b34d4d96c57f408209c761d2ded3d6',
              reviewed: true,
              issues: [
                {
                  level: 'L3',
                  code: 'type_low_legibility',
                  rubricCode: 'type_low_legibility',
                  title: {
                    zh: '文字可读性不足',
                    en: 'Low text legibility',
                  },
                  text: {
                    zh: '“LESSON 3”与副标题使用浅蓝色小字，叠在亮橙色背景上，对比不足。主标题尚可读，但这两处辅助信息明显更难辨认。',
                    en: '“LESSON 3” and the subtitle use small, pale-blue text on a bright orange background. '
                      + 'Their weak contrast makes these supporting labels noticeably harder to read than the main '
                      + 'title.',
                  },
                  boxes: [
                    [435, 208, 565, 282],
                    [238, 510, 760, 573],
                  ],
                  regionBasis: 'Manually checked against full-resolution font-restored rendering and the cited '
                    + 'evaluation evidence.',
                },
              ],
            },
          ],
        },
      ],
    },
  ],
};
