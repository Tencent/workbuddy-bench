// Shared model roster + track definitions — SINGLE SOURCE for the homepage
// leaderboard (app_v2.js) and every per-subset leaderboard (subset-lb.js).
// Scores live in data.js; this file only defines who's on the board and the tracks.
//   real=true  -> has scores in data.js
//   real=false -> roster member, evaluation pending
//   access     -> which harnesses the model can run on
//   track.preview=true -> shown as a column but excluded from the cross-track Average
window.WB_ROSTER = [
  // --- proprietary models ---
  // Roster policy: the public board follows the team's consolidated results
  // table (2026-12-18); score-map keys absent from the roster stay in data.js
  // as history and are not displayed.
  { key: "Claude Opus 5.5",   label: "Claude Opus 5.5",   vendor: "Anthropic", type: "proprietary", access: "CodeBuddy Code",               real: true  },
  { key: "Qwen4-Max",        label: "Qwen4-Max",        vendor: "Alibaba", brand: "Qwen",   type: "proprietary", access: "CodeBuddy Code",               real: true  },
  { key: "GPT-5.5",           label: "GPT-5.5",           vendor: "OpenAI",    type: "proprietary", access: "CodeBuddy Code",               real: true  },
  // --- open-weight models ---
  { key: "Hy4",             label: "Hy4",             vendor: "Tencent",    brand: "Hunyuan", type: "open", access: "CodeBuddy Code",               real: true  },
  { key: "Hy4-Flash",           label: "Hy4-Flash",           vendor: "Tencent",    brand: "Hunyuan", type: "open", access: "CodeBuddy Code",               real: true  },
  { key: "Kimi K3.1-Pro",       label: "Kimi K3.1-Pro",       vendor: "Moonshot AI", type: "open",      access: "CodeBuddy Code",               real: true  },
  { key: "Hy4 preview",        label: "Hy4 preview",        vendor: "Tencent",   brand: "Hunyuan", type: "open", access: "CodeBuddy Code",               real: true  },
  { key: "Kimi K3",           label: "Kimi K3",           vendor: "Moonshot AI", type: "open",      access: "CodeBuddy Code",               real: true  },
  { key: "GLM-5.3",           label: "GLM-5.3",           vendor: "Zhipu",     type: "open",        access: "CodeBuddy Code",               real: true  },
  { key: "GLM-5.2",           label: "GLM-5.2",           vendor: "Zhipu",     type: "open",        access: "CodeBuddy Code · Claude Code", real: true  },
  { key: "MiMo-V2.6-Pro",       label: "MiMo-V2.6-Pro",       vendor: "Xiaomi",     type: "open",      access: "CodeBuddy Code",               real: true  },
  { key: "DeepSeek-V4-Pro",   label: "DeepSeek-V4-Pro",   vendor: "DeepSeek",  type: "open",        access: "CodeBuddy Code · Claude Code", real: true  },
  { key: "DeepSeek-v4.1-flash-1017", label: "DeepSeek-V4.1-Flash-1017", vendor: "DeepSeek", type: "open", access: "CodeBuddy Code",          real: true  },
  { key: "DeepSeek-v4-flash", label: "DeepSeek-V4-Flash", vendor: "DeepSeek",  type: "open",        access: "CodeBuddy Code · Claude Code", real: true  },
  { key: "MiniMax-M3.1-Flash", label: "MiniMax-M3.1-Flash", vendor: "MiniMax",  type: "open",       access: "CodeBuddy Code",               real: true  },
  { key: "Minimax-M4",          label: "Minimax-M4",          vendor: "MiniMax",  type: "open",       access: "CodeBuddy Code",               real: true  },
  { key: "DeepSeek-V4.1-Flash-1214", label: "DeepSeek-V4.1-Flash-1214", vendor: "DeepSeek", type: "open", access: "CodeBuddy Code",            real: true  },
  { key: "DeepSeek-V4.1-Flash", label: "DeepSeek-V4.1-Flash", vendor: "DeepSeek", type: "open", access: "CodeBuddy Code",                     real: true  },
  { key: "GLM-5.4",             label: "GLM-5.4",             vendor: "Zhipu",    type: "open", access: "CodeBuddy Code",                     real: true  },
  { key: "MiMo-V2.6-Flash",     label: "MiMo-V2.6-Flash",     vendor: "Xiaomi",   type: "open", access: "CodeBuddy Code",                     real: true  },
  { key: "Kimi K2.8 Preview",   label: "Kimi K2.8 Preview",   vendor: "Moonshot AI", type: "open", access: "CodeBuddy Code",                  real: true  },
  { key: "GLM-5.3-Flash",       label: "GLM-5.3-Flash",       vendor: "Zhipu",    type: "open", access: "CodeBuddy Code",                     real: true  },
  { key: "Step-5 Preview",      label: "Step-5 Preview",      vendor: "StepFun",    type: "open",      access: "CodeBuddy Code",               real: true  },
  { key: "MiniMax-M3",        label: "MiniMax-M3",        vendor: "MiniMax",   type: "open",        access: "CodeBuddy Code · Claude Code", real: true  },
  { key: "Hy3",              label: "Hy3",              vendor: "Tencent",   brand: "Hunyuan", type: "open", access: "CodeBuddy Code · Claude Code", real: true  },
];

window.WB_TRACKS = [
  { name: "WorkBuddyBench-Code",     short: "Code",     metric: "Reward / Hidden-test" },
  { name: "WorkBuddyBench-Web",      short: "Web",      metric: "Rubric-item" },
  { name: "WorkBuddyBench-Office",   short: "Office",   metric: "Rubric" },
  // preview:true is an internal flag that excludes Security from the cross-track
  // Average (Security uses security-specific red/blue scoring). It is NOT a
  // preview status — Security is the official/current version. The key name is
  // kept as-is to avoid touching the Avg-exclusion logic in app_v2.js.
  { name: "WorkBuddyBench-Security", short: "Security", metric: "Red/blue security", preview: true },
];
