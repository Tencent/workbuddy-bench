// Display only. Labels and IDs in the score maps remain unchanged.
window.WBModel = (() => {
  // Official LobeHub color variants where available. OpenAI, MiMo and Z.ai use currentColor.
  // The entire site reuses this one local sprite (MIT, static/img/bench/LICENSE.txt).
  const marks = {
    Anthropic: "claude", DeepSeek: "deepseek", Google: "gemini", Hunyuan: "hunyuan",
    "Moonshot AI": "kimi", MiniMax: "minimax", OpenAI: "openai", Qwen: "qwen",
    StepFun: "stepfun", Xiaomi: "xiaomimimo", Zhipu: "zai",
  };

  function modelIcon(brand) {
    const id = marks[brand === "Moonshot" ? "Moonshot AI" : brand];
    if (!id) return '<span class="vendor" aria-hidden="true"></span>';
    return `<svg class="vendor" aria-hidden="true" viewBox="0 0 24 24" color="#151817"><use href="/static/img/bench/models.svg?v=ddd686b6#${id}"/></svg>`;
  }

  const brands = {
    Claude: "Anthropic", GPT: "OpenAI", Hy: "Hunyuan", Kimi: "Moonshot AI",
    GLM: "Zhipu", Gemini: "Google", MiMo: "Xiaomi", Step: "StepFun",
  };
  function label(raw) {
    return raw.replace(/^Minimax\b/i, "MiniMax")
      .replace(/\bpreview$/i, "Preview")
      .replace(/^Claude-(Opus|Sonnet)-(\d+)-(\d+)$/, "Claude $1 $2.$3")
      .replace(/^Kimi-K/, "Kimi K");
  }
  function text(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function render(raw, brand) {
    const name = label(raw);
    const main = name.match(/^[A-Za-z]+(?: (?:Opus|Sonnet|Haiku))?/)?.[0] || name;
    const version = name.slice(main.length);
    const family = main.split(" ")[0];
    const mark = modelIcon(brand || brands[family] || family);
    return mark + '<span class="m-name">' + text(main) +
      (version ? '<span class="m-version">' + text(version) + '</span>' : '') + '</span>';
  }
  return { label, render, modelIcon };
})();
