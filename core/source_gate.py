"""Decide whether a user request is evidence or merely instructions.

Some jobs have no separate source bundle: the request itself may be an article
or data table, or it may be a long production specification.  Length cannot
distinguish the two.  Treating a long production specification as source makes
L2a falsely penalise decks for structural constraints such as per-page speaking
times required by the prompt.

This module stays at package top level deliberately.  Batch orchestration needs
the gate before it starts a scorer, and importing it must not pull in
python-pptx or the extraction stack on a lightweight host.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import http.client

from .providers import Provider, ProviderUnavailable, Request, extract_json

_PROVIDER_ERRORS = (
    OSError,
    http.client.HTTPException,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
)

PROMPT_VERSION = "request-source-gate-1.3"
VERDICTS = {"source", "spec", "thin", "none"}

SYSTEM_PROMPT = """你在判断一段用户请求能不能当作 PPT 数值核对的基准材料。

只回 JSON：
{"verdict":"source|spec|thin|none","use_for_l2a":true|false,
 "use_for_l2b":true|false,"n_fact":整数,"n_spec":整数,"why":"一句话"}

- source：含成体系的世界事实数字（金额、数量、规格参数、日期），PPT 复现它们可核验。
  文本同时含制作要求不妨碍判 source，只要事实主体足够完整。
- spec：数字只描述要交付的 PPT 本身（页数、字号、时长、配色数、每页要点数）。
- thin：有零星可核验事实，样本很小；仍送入 L2a/L2b，但报告 low_sample。
- none：没有可核验的数字。

注意：
1. 制表符或换行排出的数据表，即使很短也是 source。
2. “效果必须量化，如提升XX分、减少XX%”是在要求 PPT 填数，属于 spec；
   XX 不是已经给出的事实。
3. 列表序号不是事实数字。"""


@dataclass
class RequestSourceVerdict:
    available: bool
    verdict: str | None = None
    use_for_l2a: bool = False
    use_for_l2b: bool = False
    low_sample: bool = False
    n_fact: int | None = None
    n_spec: int | None = None
    why: str = ""
    model: str | None = None
    unavailable_reason: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "verdict": self.verdict,
            "use_for_l2a": self.use_for_l2a,
            "use_for_l2b": self.use_for_l2b,
            "low_sample": self.low_sample,
            # Deprecated v1.2 compatibility alias. New consumers must route the
            # two sublayers independently.
            "use_as_source": self.use_as_source,
            "n_fact": self.n_fact,
            "n_spec": self.n_spec,
            "why": self.why,
            "model": self.model,
            "prompt_version": PROMPT_VERSION,
            "unavailable_reason": self.unavailable_reason,
            "errors": self.errors,
        }

    @property
    def use_as_source(self) -> bool:
        return self.use_for_l2a or self.use_for_l2b


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return max(0, parsed)


def classify_request_source(text: str, provider: Provider) -> RequestSourceVerdict:
    """Classify one request; malformed or failed calls never enable L2a."""
    if not text.strip():
        return RequestSourceVerdict(
            available=True, verdict="none",
            n_fact=0, n_spec=0, why="请求为空", model=provider.model)

    request = Request(
        system=SYSTEM_PROMPT,
        user=text,
        # Gemini reasoning models spend part of this allowance on hidden
        # thinking.  1,200 truncated before emitting JSON on some prompts;
        # 3,000 is tested headroom for short verdicts.
        max_tokens=3000,
        tags={"layer": "l2_source_gate", "version": PROMPT_VERSION},
    )
    try:
        raw = provider.complete(request)
    except ProviderUnavailable as exc:
        return RequestSourceVerdict(
            available=False, model=provider.model,
            unavailable_reason=str(exc), errors=[str(exc)])
    except _PROVIDER_ERRORS as exc:  # provider implementations may raise transport errors
        reason = f"{type(exc).__name__}: {exc}"
        return RequestSourceVerdict(
            available=False, model=provider.model,
            unavailable_reason=reason, errors=[reason])

    payload = extract_json(raw)
    if not isinstance(payload, dict):
        retry = Request(
            system=request.system,
            user=(request.user + "\n\n上一次输出不是有效 JSON。请只输出一个 JSON 对象。"),
            max_tokens=request.max_tokens,
            tags={**request.tags, "retry": 1},
        )
        try:
            payload = extract_json(provider.complete(retry))
        except _PROVIDER_ERRORS as exc:  # fail closed after the single retry
            reason = f"{type(exc).__name__}: {exc}"
            return RequestSourceVerdict(
                available=False, model=provider.model,
                unavailable_reason=reason, errors=[reason])
    if not isinstance(payload, dict):
        reason = "模型未返回有效 JSON 判定"
        return RequestSourceVerdict(
            available=False, model=provider.model,
            unavailable_reason=reason, errors=[reason])

    verdict = str(payload.get("verdict") or "").strip().lower()
    if verdict not in VERDICTS:
        reason = f"模型返回未知 verdict: {verdict or '(empty)'}"
        return RequestSourceVerdict(
            available=False, model=provider.model,
            unavailable_reason=reason, errors=[reason])

    defaults = {
        "source": (True, True),
        "spec": (False, False),
        "thin": (True, True),
        "none": (False, False),
    }
    default_l2a, default_l2b = defaults[verdict]
    # `thin` must remain measurable even if an older/cached model response
    # omitted or contradicted the new routing booleans.
    use_for_l2a = (default_l2a if "use_for_l2a" not in payload
                   else bool(payload.get("use_for_l2a")))
    use_for_l2b = (default_l2b if "use_for_l2b" not in payload
                   else bool(payload.get("use_for_l2b")))
    if verdict == "thin":
        use_for_l2a = use_for_l2b = True
    elif verdict in ("spec", "none"):
        use_for_l2a = use_for_l2b = False

    return RequestSourceVerdict(
        available=True,
        verdict=verdict,
        use_for_l2a=use_for_l2a,
        use_for_l2b=use_for_l2b,
        low_sample=verdict == "thin",
        n_fact=_nonnegative_int(payload.get("n_fact")),
        n_spec=_nonnegative_int(payload.get("n_spec")),
        why=str(payload.get("why") or "").strip(),
        model=provider.model,
    )
