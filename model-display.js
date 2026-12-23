// Display only. Labels and IDs in the score maps remain unchanged.
window.WBModel = (() => {
  // LobeHub Icons, MIT (static/img/bench/LICENSE.txt). One same-origin SVG for all boards.
  const marks = {
    Anthropic:     ["claude",     "#ad6045"],
    DeepSeek:      ["deepseek",   "#536cbb"],
    Google:        ["gemini",     "#476faf"],
    Hunyuan:       ["hunyuan",    "#376da5"],
    "Moonshot AI": ["kimi",       "#36465e"],
    MiniMax:       ["minimax",    "#b45268"],
    OpenAI:        ["openai",     "#267661"],
    Qwen:          ["qwen",       "#575da8"],
    StepFun:       ["stepfun",    "#3975ad"],
    Xiaomi:        ["xiaomimimo", "#bc622e"],
    Zhipu:         ["zai",        "#4859a1"],
  };

  function modelIcon(brand) {
    const mark = marks[brand === "Moonshot" ? "Moonshot AI" : brand];
    if (!mark) return '<span class="vendor" aria-hidden="true"></span>';
    const [id, color] = mark;
    return `<svg class="vendor" aria-hidden="true" viewBox="0 0 24 24" fill="${color}"><use href="/static/img/bench/models.svg#${id}"/></svg>`;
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
