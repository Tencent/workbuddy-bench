"""L2c: instruction compliance — did the deck do what the request asked for?

L2a and L2b both ask whether the deck *misstates* its input. Neither can see an
omission: a deck that quietly drops half the brief contradicts nothing and
invents no numbers, so it scores clean on both. This sublayer closes that gap by
measuring coverage instead of correctness.

The request is turned into an explicit requirement list by a model, because
requirements arrive as prose and no fixed schema survives contact with real
briefs. Verification is then split by what each requirement actually needs:

    arithmetic  page counts, presence of a chart/table/notes, literal keywords.
                The state already holds the answer, so asking a model to count
                pages only buys a new way to be wrong.
    model       bilingualism, tone, audience fit, visual style. No amount of
                XML inspection settles these.

Extraction is the fragile step, so the whole requirement list ships in the
report next to its verdicts: a wrong requirement is visible to a reader, a wrong
score is not. Requirements neither route can settle are `not_verifiable` and
leave the denominator, on the same rule as the rest of L2 — unmeasured is not
the same as failed.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.extract.state import all_text, iter_shapes
from core.pages import page_offset
from core.providers import Provider, ProviderUnavailable, Request, extract_json, read_png

PROMPT_VERSION = "l2c-3.4-gap-required"

MET, PARTIAL, UNMET, NOT_VERIFIABLE = "met", "partial", "unmet", "not_verifiable"
VERDICTS = (MET, PARTIAL, UNMET, NOT_VERIFIABLE)
_CREDIT = {MET: 1.0, PARTIAL: 0.5, UNMET: 0.0}

SLIDE_COUNT, ELEMENT, KEYWORD, KEYWORD_ABSENT, PICTURE_COVERAGE, PERCEPTUAL = (
    "slide_count", "element_present", "keyword_present", "keyword_absent",
    "picture_coverage", "perceptual")
ARITHMETIC_KINDS = (SLIDE_COUNT, ELEMENT, KEYWORD, KEYWORD_ABSENT)

ELEMENTS = ("chart", "table", "picture", "notes")

# A brief can imply dozens of shadings of taste. Scoring all of them turns the
# layer into a style essay and buries the requirements the user actually stated.
MAX_REQUIREMENTS = 24


def max_requirements() -> int:
    """Per-run cap. The default stays 24; a long brief can raise it via env.

    Hitting the cap marks L2c degraded and withholds the canonical score, so a
    case that genuinely states more than 24 requirements cannot be finished
    unless the cap is raised for that run.
    """
    raw = (os.environ.get("PPT_EVAL_L2C_MAX_REQUIREMENTS") or "").strip()
    if not raw:
        return MAX_REQUIREMENTS
    try:
        return max(1, int(raw))
    except ValueError:
        return MAX_REQUIREMENTS

MAX_IMAGES = 20
MAX_ATTACHMENT_IMAGES = 8
MAX_ATTACHMENT_EDGE = 2400
PROMPT_CHUNK_CHARS = 10_000
PROMPT_CHUNK_OVERLAP = 500
MAX_OUTLINE_CHARS = 6_000
ATTACHMENT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

_RECOVERABLE_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    RuntimeError,
    ArithmeticError,
)

# A structural OOXML picture can be a logo, icon, divider or a tiny SVG made of
# lines and circles. These phrases ask for semantic visual support, so they must
# be judged from rendered pages rather than satisfied by `p:pic` existence.
SEMANTIC_IMAGE_RE = re.compile(
    r"配图|图文(?:结合|并茂)|图片丰富|视觉素材|插图|照片|实景图|产品图|人物图|场景图"
)

GLOBAL_SLIDE_COUNT_RE = re.compile(
    r"总页数|页数.{0,8}(?:控制|限制|至少|至多|不超过|不少于|为)|"
    r"(?:整份|整个|全篇|全部|这份).{0,12}(?:PPT|演示|课件)?.{0,8}[一二三四五六七八九十百\d]+\s*页|"
    r"(?:共|总共|一共|只要|做成|制作|做).{0,8}[一二三四五六七八九十百\d]+\s*页|"
    r"(?:至少|至多|不超过|不少于|恰好|正好)\s*[一二三四五六七八九十百\d]+\s*页|"
    r"(?:total|entire|whole|overall|presentation|deck).{0,20}\d+\s*slides?|"
    r"\d+\s*slides?.{0,12}(?:total|in\s+total)", re.IGNORECASE)


def _is_global_slide_count(text: str) -> bool:
    """Reject local material locators such as `Slide 6` as deck totals."""
    compact = re.sub(r"\s+", " ", text).strip()
    if re.fullmatch(r"(?:slide|page|第)\s*\d+\s*(?:页)?(?:\s*[:：].*)?",
                    compact, re.IGNORECASE):
        return False
    if re.fullmatch(r"[一二三四五六七八九十百\d]+\s*页", compact):
        return True
    return bool(GLOBAL_SLIDE_COUNT_RE.search(compact))


def _is_local_slide_locator(text: str) -> bool:
    compact = re.sub(r"\s+", " ", text).strip()
    return bool(re.fullmatch(
        r"(?:slide|page|第)\s*\d+\s*(?:页)?(?:\s*[:：].*)?",
        compact, re.IGNORECASE))


@dataclass
class Requirement:
    id: str
    text: str
    kind: str = PERCEPTUAL
    params: dict = field(default_factory=dict)
    importance: str = "normal"          # "high" for stated hard requirements
    # "deck" for requirements about the PPT, "other" for a sibling deliverable
    # (an Excel model, a Word report) that this run never receives. Judging the
    # latter unmet says the generator failed when all that happened is that the
    # artefact was not handed to the evaluator.
    applies_to: str = "deck"
    verdict: str | None = None
    evidence: str = ""
    slides: list[int] = field(default_factory=list)
    verified_by: str = ""               # "arithmetic" | "model"
    # VLM requirements are graded rather than forced into a yes/no answer.
    # The legacy verdict remains for old report consumers.
    score_5: float | None = None
    occurrence_count: int = 1
    source_chunks: list[int] = field(default_factory=list)
    measurement: dict = field(default_factory=dict)

    @property
    def weight(self) -> float:
        base = 2.0 if self.importance == "high" else 1.0
        # Repeating the same correction is evidence of priority, but cap the
        # effect so a verbose conversation cannot dominate the whole rubric.
        repeat = min(1.5, 1.0 + 0.25 * max(0, self.occurrence_count - 1))
        return base * repeat

    @property
    def counts(self) -> bool:
        return self.score_5 is not None or self.verdict in _CREDIT

    @property
    def credit(self) -> float | None:
        if self.score_5 is not None:
            return max(0.0, min(1.0, self.score_5 / 5.0))
        return _CREDIT.get(self.verdict)

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "kind": self.kind,
                "params": self.params, "importance": self.importance,
                "applies_to": self.applies_to, "verdict": self.verdict,
                "evidence": self.evidence[:300], "slides": self.slides,
                "verified_by": self.verified_by,
                "score_5": (None if self.score_5 is None
                            else round(float(self.score_5), 2)),
                "occurrence_count": self.occurrence_count,
                "source_chunks": self.source_chunks,
                "measurement": self.measurement}


@dataclass
class InstructionResult:
    available: bool = False
    # The request was successfully inspected, but it stated no requirement
    # that can be graded on the PPT.  This is a completed N/A measurement, not
    # an infrastructure failure and not a passing score.
    applicable: bool = True
    not_applicable_reason: str | None = None
    unavailable_reason: str | None = None
    requirements: list[Requirement] = field(default_factory=list)
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    errors: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    measurement_status: str = "unmeasured"
    expected_pages: list[int] = field(default_factory=list)
    observed_pages: list[int] = field(default_factory=list)
    expected_batches: int = 0
    observed_batches: int = 0
    expected_requirement_batches: int = 0
    observed_requirement_batches: int = 0
    outline_complete: bool = True

    @property
    def verifiable(self) -> list[Requirement]:
        return [r for r in self.requirements if r.counts]

    @property
    def observed_weight(self) -> float:
        return sum(r.weight for r in self.verifiable)

    @property
    def earned_weight(self) -> float:
        return sum(r.weight * float(r.credit) for r in self.verifiable)

    @property
    def raw_compliance(self) -> float | None:
        """Weighted share of the extracted requirements the deck meets, as
        measured. Reported for audit; `compliance` is what scoring reads."""
        scored = self.verifiable
        if not scored:
            return None
        return self.earned_weight / self.observed_weight

    @property
    def compliance(self) -> float | None:
        """Canonical v1.3 score: earned_weight / verified_weight, no smoothing."""
        if self.measurement_status != "complete":
            return None
        return self.raw_compliance

    @property
    def unmet_high(self) -> list[Requirement]:
        return [r for r in self.requirements
                if r.importance == "high"
                and (r.verdict == UNMET
                     or (r.score_5 is not None and r.score_5 <= 1.0))]

    def to_dict(self) -> dict:
        comp = self.compliance
        return {
            "available": self.available,
            "applicable": self.applicable,
            "not_applicable_reason": self.not_applicable_reason,
            "measurement_status": self.measurement_status,
            "unavailable_reason": self.unavailable_reason,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "requirements_total": len(self.requirements),
            "requirements_verified": len(self.verifiable),
            "verified_weight": round(self.observed_weight, 3),
            "observed_weight": round(self.observed_weight, 3),
            "earned_weight": round(self.earned_weight, 3),
            "raw_compliance": (None if self.raw_compliance is None
                               else round(self.raw_compliance, 4)),
            "compliance": None if comp is None else round(comp, 4),
            "score_5": None if comp is None else round(comp * 5.0, 2),
            "verdict_counts": {
                v: sum(1 for r in self.requirements if r.verdict == v)
                for v in VERDICTS},
            "unmet_high_count": len(self.unmet_high),
            "requirements": [r.to_dict() for r in self.requirements],
            "attachments": self.attachments,
            "attachments_loaded": len(self.attachments),
            "completeness": {
                "expected_pages": self.expected_pages,
                "observed_pages": self.observed_pages,
                "expected_page_count": len(self.expected_pages),
                "observed_page_count": len(self.observed_pages),
                "expected_batches": self.expected_batches,
                "observed_batches": self.observed_batches,
                "expected_requirement_batches": self.expected_requirement_batches,
                "observed_requirement_batches": self.observed_requirement_batches,
                "outline_complete": self.outline_complete,
            },
            "errors": self.errors,
        }


# --------------------------------------------------------------------------- #
# extraction
# --------------------------------------------------------------------------- #

EXTRACT_SYSTEM = (
    "你是需求分析员。给定用户对「生成一份 PPT」的请求，抽取其中**明确提出**的要求，"
    "逐条列出。你只做抽取，不做评价，也不生成任何用户没说的要求。"
)

EXTRACT_USER = """用户请求：
<<<REQUEST
{prompt}
REQUEST>>>

抽取用户**明确写出**的要求。严格遵守：
- 只收请求中明说的内容。不要补充常识性的「PPT 本来就该」的要求（如「排版整齐」「配色协调」），
  除非用户自己写了。
- 不要把请求里的**素材内容**（事实、数据、正文）当成要求。只收对产出形态的要求。
- 但用户明确指定的**内容覆盖**属于对产出的要求，必须抽取，kind 标 perceptual：
  如「请覆盖 A、B、C」「焦点是 X」「需要听众决定 Y」「要讲清楚 Z」。
  一个明确列出的覆盖清单算一条，不要拆成多条。
- 不要把**工具调用指令**当成要求。诸如「使用 xx 技能」「@scene#8」「/command」「@文件名」
  这类是给生成系统的调度指令，不是对成品的要求，一律跳过。
- 请求里可能同时要求多种交付物（Excel、Word、PDF、邮件、代码等）。
  **本次只拿得到那份 PPT**，所以每条要求都要标 applies_to：
  针对 PPT 本身的标 "deck"，针对其他交付物的标 "other"。
  标 "other" 的会记为「无法核验」，绝不能因为没看到 Excel 就说要求没做到。
- 同一条要求不要拆成多条，也不要把多条合并成一条。
- 最多 {cap} 条。宁少勿多。
- 用户用「硬性要求」「必须」「一定要」等措辞强调的，importance 标 high，其余 normal。

每条要求给出 kind，能被程序直接核验的优先选对应类型：
- slide_count：只在请求以明确全局措辞规定整份 PPT 总页数时使用（如“整份共 12 页”、
  “总页数不超过 20 页”）。章节、课次或素材结构中的“Slide 6/第6页”只是局部定位，
  绝不能抽成总页数。params: {{"op": "exact"|"min"|"max"|"range", "value": 整数, "value_max": 整数（op=range 时）}}
- element_present：必须包含某种元素。params: {{"element": "chart"|"table"|"picture"|"notes"}}
  （chart=图表, table=表格, picture=图片, notes=演讲者备注栏）
  notes 只在用户点名「演讲者备注」「speaker notes」「备注栏」时使用。
  「讲稿」「脚本」「口播稿」可能直接印在页面上，属 perceptual，不要映射成 notes。
  picture 只用于用户明确要求“插入图片对象/图片文件/至少 N 张图片”这类结构要求。
  “要有配图”“图文结合”“图片丰富”等是在要求有内容意义的照片或插图，必须标 perceptual；
  Logo、图标、时间轴、线条和装饰性 SVG 都不能自动算作配图。
- picture_coverage：内容页需要有语义相关配图。params:
  {{"scope": "content_slides"|"all_slides", "min_ratio": 0 到 1, "require_relevance": true}}
  “要有配图”默认 min_ratio=0.4；“图文结合/图片丰富”默认 0.6；“多数页面有图”默认 0.7；
  “每页有图”使用 scope=all_slides、min_ratio=1.0。Logo、图标、装饰图形不算。
- keyword_present：必须出现某些字面词。params: {{"keywords": ["..."], "mode": "all"|"any"}}
  仅当用户明确要求「写上／标注／必须包含」某个确切字样时使用。
  主题词、标题、素材里出现过的词都不算，指令语法里的引号内容更不算。
- keyword_absent：不得出现某些字面词。params: {{"keywords": ["..."]}}
- perceptual：其余一切需要看图或读懂语义才能判断的要求（双语、语气、面向人群、视觉风格等）。params: {{}}

只输出 JSON，不要任何其他文字：
{{"requirements": [{{"text": "……", "kind": "perceptual", "params": {{}},
                   "importance": "normal", "applies_to": "deck"}}]}}"""


def _normalize_requirement_kind(
        req: Requirement, text: str, kind: str) -> Requirement | None:
    if kind == SLIDE_COUNT and _is_local_slide_locator(text):
        return None
    if kind == SLIDE_COUNT and not _is_global_slide_count(text):
        req.kind = PERCEPTUAL
        req.params = {}
    if kind not in (*ARITHMETIC_KINDS, PICTURE_COVERAGE, PERCEPTUAL) \
            or not _params_usable(req):
        # An arithmetic kind whose parameters did not survive is worse than
        # useless: it would be checked against nothing. Send it to the model.
        req.kind = PERCEPTUAL
        req.params = {}
    # Post-guard model extraction errors. This is the exact failure behind case
    # 14: one decorative SVG was serialized as p:pic and incorrectly satisfied
    if SEMANTIC_IMAGE_RE.search(req.text) and (
            req.kind == PICTURE_COVERAGE
            or (req.kind == ELEMENT and req.params.get("element") == "picture")):
        req.kind = PICTURE_COVERAGE
        req.params = _picture_coverage_params(req.text, req.params)
    return req


def _coerce(raw: dict, index: int) -> Requirement | None:
    text = str(raw.get("text") or "").strip()
    if not text:
        return None
    kind = str(raw.get("kind") or PERCEPTUAL).strip().lower()
    params = raw.get("params") if isinstance(raw.get("params"), dict) else {}
    importance = ("high" if str(raw.get("importance", "")).lower() == "high"
                  else "normal")
    applies_to = ("other" if str(raw.get("applies_to", "")).lower() == "other"
                  else "deck")
    req = Requirement(id=f"r{index}", text=text[:300], kind=kind,
                      params=dict(params), importance=importance,
                      applies_to=applies_to)
    return _normalize_requirement_kind(req, text, kind)


def _params_usable(req: Requirement) -> bool:
    p = req.params
    if req.kind == SLIDE_COUNT:
        try:
            value = int(p.get("value"))
        except (TypeError, ValueError):
            return False
        if value <= 0 or str(p.get("op")) not in ("exact", "min", "max", "range"):
            return False
        if p.get("op") == "range":
            try:
                return int(p.get("value_max")) >= value
            except (TypeError, ValueError):
                return False
        return True
    if req.kind == ELEMENT:
        return str(p.get("element")) in ELEMENTS
    if req.kind == PICTURE_COVERAGE:
        try:
            ratio = float(p.get("min_ratio"))
        except (TypeError, ValueError):
            return False
        return 0 < ratio <= 1 and str(p.get("scope")) in (
            "content_slides", "all_slides")
    if req.kind in (KEYWORD, KEYWORD_ABSENT):
        kws = p.get("keywords")
        return isinstance(kws, list) and any(str(k).strip() for k in kws)
    return True


def _picture_coverage_params(text: str, raw: dict | None = None) -> dict:
    """Normalise vague image language into an auditable coverage target."""
    params = dict(raw or {})
    compact = re.sub(r"\s+", "", text)
    if re.search(r"每(?:一)?页|所有页|逐页", compact):
        scope, default_ratio = "all_slides", 1.0
    elif re.search(r"大多数|多数|绝大部分", compact):
        scope, default_ratio = "content_slides", 0.7
    elif re.search(r"图文并茂|图文结合|图片丰富|丰富.{0,3}图片", compact):
        scope, default_ratio = "content_slides", 0.6
    else:
        scope, default_ratio = "content_slides", 0.4
    try:
        ratio = float(params.get("min_ratio", default_ratio))
    except (TypeError, ValueError):
        ratio = default_ratio
    return {
        "scope": (params.get("scope")
                  if params.get("scope") in ("content_slides", "all_slides")
                  else scope),
        "min_ratio": max(0.05, min(1.0, ratio)),
        "require_relevance": bool(params.get("require_relevance", True)),
    }


def _prompt_chunks(text: str) -> list[str]:
    """Split without discarding the tail; prefer paragraph boundaries."""
    text = text.strip()
    if len(text) <= PROMPT_CHUNK_CHARS:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        hard_end = min(len(text), start + PROMPT_CHUNK_CHARS)
        end = hard_end
        if hard_end < len(text):
            floor = start + int(PROMPT_CHUNK_CHARS * 0.65)
            boundary = max(text.rfind("\n\n", floor, hard_end),
                           text.rfind("\n", floor, hard_end),
                           text.rfind("。", floor, hard_end))
            if boundary > start:
                end = boundary + 1
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = max(start + 1, end - PROMPT_CHUNK_OVERLAP)
    return chunks


def _normalised_requirement(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text.lower())


def _extract_chunk(text: str, provider: Provider,
                   chunk_index: int) -> tuple[list[dict], bool]:
    req = Request(
        system=EXTRACT_SYSTEM,
        user=EXTRACT_USER.format(prompt=text, cap=max_requirements()),
        max_tokens=8000,
        tags={"layer": "l2c", "stage": "extract",
              "prompt_version": PROMPT_VERSION, "chunk": chunk_index},
    )
    data = extract_json(provider.complete(req))
    items = data.get("requirements") if isinstance(data, dict) else data
    if not isinstance(items, list):
        retry = Request(
            system=req.system,
            user=(req.user + "\n\n上一次输出不是完整可解析的 JSON。"
                  "请只输出 {\"requirements\": [...]}，不要截断、不要代码围栏。"),
            max_tokens=8000,
            tags={**req.tags, "retry": 1},
        )
        data = extract_json(provider.complete(retry))
        items = data.get("requirements") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return [], False
    return items, True


def extract_requirements(prompt: str, provider: Provider,
                         result: InstructionResult) -> list[Requirement]:
    chunks = _prompt_chunks(prompt)
    if len(chunks) > 1:
        result.errors.append(
            f"用户请求共 {len(prompt)} 字，已分 {len(chunks)} 段完整抽取；未截断后半段")

    out: list[Requirement] = []
    by_text: dict[str, Requirement] = {}
    result.expected_requirement_batches = len(chunks)
    for chunk_index, chunk in enumerate(chunks, 1):
        items, parsed = _extract_chunk(chunk, provider, chunk_index)
        if parsed:
            result.observed_requirement_batches += 1
        else:
            result.errors.append(f"第 {chunk_index}/{len(chunks)} 段未返回可解析要求 JSON")
        for raw in items:
            if not isinstance(raw, dict):
                continue
            coerced = _coerce(raw, len(out) + 1)
            if coerced is None:
                continue
            key = _normalised_requirement(coerced.text)
            existing = by_text.get(key)
            if existing is not None:
                existing.occurrence_count += 1
                existing.source_chunks.append(chunk_index)
                if coerced.importance == "high" or existing.occurrence_count >= 2:
                    existing.importance = "high"
                continue
            coerced.source_chunks = [chunk_index]
            by_text[key] = coerced
            out.append(coerced)
            cap = max_requirements()
            if len(out) >= cap:
                result.errors.append(
                    f"抽取要求超过上限 {cap}，仅保留前 {cap} 条")
                result.measurement_status = "degraded"
                return out
    return out


# --------------------------------------------------------------------------- #
# arithmetic verification
# --------------------------------------------------------------------------- #

def _slides_with_element(state: dict, element: str) -> list[int]:
    offset = page_offset(state)
    if element == "notes":
        return [s["slide_index"] + offset for s in state.get("slides", [])
                if (s.get("notes") or "").strip()]
    return sorted({slide["slide_index"] + offset
                   for slide, _ in iter_shapes(state, kinds=(element,))})


def _slides_containing(state: dict, needle: str) -> list[int]:
    offset = page_offset(state)
    low = needle.lower()
    hits = []
    for slide in state.get("slides", []):
        blob = " ".join(sh.get("text") or "" for sh in slide.get("shapes", []))
        if low in blob.lower():
            hits.append(slide["slide_index"] + offset)
    return hits


def _verify_slide_count(req: Requirement, n: int) -> None:
    p, op = req.params, req.params.get("op")
    want, want_max = int(p["value"]), int(p.get("value_max") or 0)
    if op == "exact":
        ok, spec = n == want, f"恰好 {want} 页"
    elif op == "min":
        ok, spec = n >= want, f"至少 {want} 页"
    elif op == "max":
        ok, spec = n <= want, f"至多 {want} 页"
    else:
        ok, spec = want <= n <= want_max, f"{want}–{want_max} 页"
    req.verdict = MET if ok else UNMET
    req.evidence = f"要求{spec}，实际 {n} 页"


def verify_arithmetically(state: dict, requirements: list[Requirement]) -> None:
    """Settle every requirement the deck's own structure can answer."""
    slide_total = len(state.get("slides", []))
    deck_text = all_text(state).lower()

    for req in requirements:
        if req.kind == SLIDE_COUNT:
            _verify_slide_count(req, slide_total)
        elif req.kind == ELEMENT:
            element = req.params["element"]
            hits = _slides_with_element(state, element)
            req.verdict = MET if hits else UNMET
            req.slides = hits[:20]
            req.evidence = (f"{len(hits)} 页含 {element}" if hits
                            else f"全 deck 未发现 {element}")
        elif req.kind in (KEYWORD, KEYWORD_ABSENT):
            kws = [str(k).strip() for k in req.params["keywords"] if str(k).strip()]
            found = [k for k in kws if k.lower() in deck_text]
            if req.kind == KEYWORD:
                mode = req.params.get("mode", "all")
                ok = bool(found) if mode == "any" else len(found) == len(kws)
                req.verdict = MET if ok else (PARTIAL if found else UNMET)
                req.evidence = f"命中 {found or '无'}／要求 {kws}"
            else:
                req.verdict = UNMET if found else MET
                req.evidence = (f"出现了应避免的 {found}" if found
                                else f"未出现 {kws}")
            if found:
                req.slides = _slides_containing(state, found[0])[:20]
        else:
            continue
        req.verified_by = "arithmetic"


# --------------------------------------------------------------------------- #
# model verification
# --------------------------------------------------------------------------- #

VERIFY_SYSTEM = (
    "你是演示文稿验收员。给定用户要求、用户原始附件、这份 PPT 的渲染图和文字提纲，"
    "逐条判断每条要求是否达成。只依据看到的内容判断，不臆测。"
    "特别注意：当要求是配图、图文结合或图片丰富时，必须在渲染页里看到有内容意义的照片或插图；"
    "Logo、图标、色块、线条、流程图、时间轴以及装饰性 SVG 均不算配图。"
)

VERIFY_USER = """用户提出的要求（共 {n} 条）：
{reqs}

这份 PPT 的文字提纲（共 {pages} 页）：
<<<OUTLINE
{outline}
OUTLINE>>>

图片输入顺序：
- 前 {attachment_imgs} 张是用户原始附件：{attachment_names}
- 后 {render_imgs} 张是 PPT 渲染图，对应页码依次为：{render_pages}

用户附件是需求上下文，不是生成稿页面。遇到「参考附件/参考图风格」等要求时，
必须把附件与后续 PPT 渲染图进行对照，不得再以“未提供参考图”为由判 not_verifiable。

逐条给出 0–5 档分数 score_5，并给出兼容 verdict：
- 5：完全达成（met）
- 4：基本达成，只有很轻微缺口（partial）
- 3：大体达成，但有清楚可见的不足（partial）
- 2：只达成少部分（partial）
- 1：有一点相关尝试，但基本未达成（unmet）
- 0：完全没有达成（unmet）
- not_verifiable：凭现有材料无法判断（不要滥用；能判就判）

你手上只有这份 PPT。如果某条要求说的是 PPT 之外的东西（Excel 文件、Word 文档、
PDF、邮件、代码等），一律判 not_verifiable —— 你没拿到那个文件，不等于对方没做。
只有「本该出现在这份 PPT 里、而它没有」才判 unmet。

同一条规则适用于「多份 PPT」：如果用户一次要的是多套课件／多个课时／多份演示文稿，
而你只拿到其中一份，那么指向另一份的要求同样判 not_verifiable。判断看要求指向的
主题或课次与这份 PPT 是否一致，而不是看页码对不对得上：要求说「第 6 课的 Slide 8
配电路图」而这份是 Lab 1 时，那说的是另一份文件的第 8 页，不是这份的缺陷，不要判
unmet。只有确认要求指向的正是这份 PPT、而它没做到，才判 unmet。

每条要求独立打分，不要给整批要求统一打同一个分。
score_5 低于 5 时，必须在 gap 中写出这份 PPT 针对该要求具体缺了什么或做错了什么，
并指向页面或元素；「可以更好」「描述较简略」「视觉略单调」这类与要求本身无关的改进意见不算缺口，
「凭渲染图无法确认底层字体文件」这类核验手段的限制也不算缺口。写不出具体缺口就给 5，gap 留空。

evidence 用一句话说明依据，并在 slides 中列出支撑该判断的页码（没有具体页码可留空数组）。
判 unmet 时必须说明「本应出现而没有出现的是什么」。
只输出 JSON，不要任何其他文字：
{{"results": [{{"index": 1, "score_5": 5, "verdict": "met",
"evidence": "……", "gap": "", "slides": [1,2]}}]}}"""


def load_attachment_images(paths: list[str] | str | None) -> tuple[list[bytes],
                                                                    list[dict],
                                                                    list[str]]:
    """Recursively load image attachments and transcode them to PNG for the vision provider."""
    if not paths:
        return [], [], []
    if isinstance(paths, str):
        paths = [paths]

    files: list[Path] = []
    errors: list[str] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            files.extend(sorted(
                p for p in path.rglob("*")
                if p.is_file() and p.suffix.lower() in ATTACHMENT_SUFFIXES
            ))
        elif path.is_file() and path.suffix.lower() in ATTACHMENT_SUFFIXES:
            files.append(path)
        elif not path.exists():
            errors.append(f"附件路径不存在：{path}")
        else:
            errors.append(f"附件不是支持的图片格式：{path}")

    unique: list[Path] = []
    seen: set[str] = set()
    for path in files:
        resolved = str(path.resolve())
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    if len(unique) > MAX_ATTACHMENT_IMAGES:
        errors.append(
            f"附件图片共 {len(unique)} 张，仅取前 {MAX_ATTACHMENT_IMAGES} 张")
        unique = unique[:MAX_ATTACHMENT_IMAGES]

    images: list[bytes] = []
    metadata: list[dict] = []
    try:
        from PIL import Image
    except ImportError:
        return [], [], errors + ["缺少 Pillow，无法加载图片附件"]

    for path in unique:
        try:
            with Image.open(path) as source:
                source.seek(0)
                original_size = list(source.size)
                image = source.convert("RGBA")
                if max(image.size) > MAX_ATTACHMENT_EDGE:
                    image.thumbnail((MAX_ATTACHMENT_EDGE, MAX_ATTACHMENT_EDGE))
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                buf = io.BytesIO()
                background.save(buf, format="PNG", optimize=True)
                images.append(buf.getvalue())
                metadata.append({
                    "path": str(path),
                    "name": path.name,
                    "original_size": original_size,
                    "sent_size": list(background.size),
                })
        except _RECOVERABLE_ERRORS + (Image.DecompressionBombError,) as exc:
            errors.append(
                f"附件加载失败 {path.name}: {type(exc).__name__}: {str(exc)[:120]}")
    return images, metadata, errors


def _render_image_batches(state: dict) -> list[tuple[list[bytes], list[int]]]:
    """Load every rendered page and group them into API-sized batches."""
    offset = page_offset(state)
    paths = [(s.get("slide_index"), (s.get("render") or {}).get("png"))
             for s in state.get("slides", [])]
    paths = [(i, p) for i, p in paths if p and os.path.isfile(p)]
    batches: list[tuple[list[bytes], list[int]]] = []
    for start in range(0, len(paths), MAX_IMAGES):
        images: list[bytes] = []
        pages: list[int] = []
        for index, path in paths[start:start + MAX_IMAGES]:
            img = read_png(path)
            if img:
                images.append(img)
                pages.append(int(index) + offset)
        if images:
            batches.append((images, pages))
    return batches


def _expected_page_numbers(state: dict) -> list[int]:
    offset = page_offset(state)
    return [int(slide.get("slide_index", 0)) + offset
            for slide in state.get("slides", [])]


def _begin_visual_measurement(state: dict, result: InstructionResult,
                              batches: list[tuple[list[bytes], list[int]]]) -> None:
    expected = _expected_page_numbers(state)
    result.expected_pages = expected
    result.expected_batches = ((len(expected) + MAX_IMAGES - 1) // MAX_IMAGES
                               if expected else 0)
    rendered = sorted({page for _, pages in batches for page in pages})
    if rendered != sorted(expected) or len(batches) != result.expected_batches:
        result.measurement_status = "degraded"
        missing = sorted(set(expected) - set(rendered))
        result.errors.append(
            f"视觉输入不完整：期望 {len(expected)} 页/{result.expected_batches} 批，"
            f"实际渲染 {len(rendered)} 页/{len(batches)} 批；缺页 {missing[:20]}")


PICTURE_PAGE_SYSTEM = """你是 PPT 页面配图检查员。这里的“配图”严格指照片、插画，或明确
描绘人物、产品、地点、物体、场景的视觉素材。表格、柱状图/折线图/饼图等数据图表、流程图、
矩阵、时间轴、文字卡片、图标、Logo、纯几何构图、装饰 SVG、色块和线条都不算配图，
即使它们有信息量也不能把 meaningful_picture 判为 true。只输出 JSON。"""

PICTURE_PAGE_USER = """后附图片依次对应真实页码：{pages}。
逐页返回：
- page：真实页码
- role：cover / contents / section / content
- meaningful_picture：是否存在有内容意义的配图
- picture_type：photo / illustration / scene / product / person / none
- relevant：配图是否与本页主题相关
- quality_5：配图本身的丰富和信息支持程度，0–5
- evidence：一句话证据

只输出：
{{"pages":[{{"page":1,"role":"cover","meaningful_picture":false,"picture_type":"none",
"relevant":false,"quality_5":0,"evidence":"……"}}]}}"""


def _request_picture_batch(
        req: Request, batch_index: int, total_batches: int,
        provider: Provider, result: InstructionResult) -> list | None:
    try:
        data = extract_json(provider.complete(req))
    except _RECOVERABLE_ERRORS as exc:
        result.measurement_status = "degraded"
        result.errors.append(
            f"配图页批次 {batch_index}/{total_batches} 核验失败: "
            f"{type(exc).__name__}: {exc}")
        return None
    items = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(items, list):
        retry = Request(
            system=req.system,
            user=req.user + "\n\n上一次输出不是有效 JSON，请只输出 {\"pages\":[...]}。",
            images=req.images,
            max_tokens=req.max_tokens,
            tags={**req.tags, "retry": 1},
        )
        data = extract_json(provider.complete(retry))
        items = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(items, list):
        result.errors.append(
            f"配图页批次 {batch_index}/{total_batches} 未返回 pages JSON")
        result.measurement_status = "degraded"
        return None
    return items


def _parse_picture_observation(raw: object, allowed: set[int]) -> dict | None:
    if not isinstance(raw, dict):
        return None
    try:
        page = int(raw.get("page"))
    except (TypeError, ValueError):
        return None
    if page not in allowed:
        return None
    role = str(raw.get("role") or "content").lower()
    if role not in ("cover", "contents", "section", "content"):
        role = "content"
    picture_type = str(raw.get("picture_type") or "none").lower()
    pictorial = picture_type in {
        "photo", "illustration", "scene", "product", "person"}
    return {
        "page": page,
        "role": role,
        "meaningful_picture": bool(raw.get("meaningful_picture")) and pictorial,
        "picture_type": picture_type,
        "relevant": bool(raw.get("relevant")),
        "quality_5": max(0.0, min(5.0, float(raw.get("quality_5") or 0))),
        "evidence": str(raw.get("evidence") or "")[:160],
    }


def _analyse_picture_pages(state: dict, provider: Provider,
                           result: InstructionResult) -> list[dict]:
    batches = _render_image_batches(state)
    _begin_visual_measurement(state, result, batches)
    observations: list[dict] = []
    completed_batches = 0
    for batch_index, (images, pages) in enumerate(batches, 1):
        req = Request(
            system=PICTURE_PAGE_SYSTEM,
            user=PICTURE_PAGE_USER.format(pages=pages),
            images=images,
            max_tokens=6000,
            tags={"layer": "l2c", "stage": "picture_pages",
                  "prompt_version": PROMPT_VERSION,
                  "batch": batch_index, "batches": len(batches),
                  "pages": pages},
        )
        items = _request_picture_batch(
            req, batch_index, len(batches), provider, result)
        if items is None:
            continue
        allowed = set(pages)
        for raw in items:
            obs = _parse_picture_observation(raw, allowed)
            if obs is not None:
                observations.append(obs)
        returned = {item["page"] for item in observations if item["page"] in allowed}
        if allowed.issubset(returned):
            completed_batches += 1
        else:
            result.measurement_status = "degraded"
            result.errors.append(
                f"配图页批次 {batch_index}/{len(batches)} 返回页不完整："
                f"期望 {sorted(allowed)}，实际 {sorted(returned & allowed)}")
    result.observed_pages = sorted({item["page"] for item in observations})
    result.observed_batches = completed_batches
    return sorted(observations, key=lambda item: item["page"])


def _coverage_score_5(actual: float, target: float) -> float:
    if target <= 0:
        return 5.0
    attainment = actual / target
    if attainment >= 1.0:
        return 5.0
    if attainment >= 0.8:
        return 4.0
    if attainment >= 0.6:
        return 3.0
    if attainment >= 0.4:
        return 2.0
    if actual > 0:
        return 1.0
    return 0.0


def _verify_picture_coverage(requirements: list[Requirement],
                             observations: list[dict]) -> None:
    for req in requirements:
        scope = req.params.get("scope", "content_slides")
        population = (observations if scope == "all_slides" else
                      [item for item in observations
                       if item["role"] == "content"])
        if not population:
            continue
        require_relevance = bool(req.params.get("require_relevance", True))
        hits = [item for item in population
                if item["meaningful_picture"]
                and (item["relevant"] or not require_relevance)]
        ratio = len(hits) / len(population)
        target = float(req.params.get("min_ratio", 0.4))
        req.score_5 = _coverage_score_5(ratio, target)
        req.verdict = MET if req.score_5 >= 5 else (
            PARTIAL if req.score_5 >= 2 else UNMET)
        req.slides = [item["page"] for item in hits][:20]
        req.evidence = (
            f"有意义且相关的配图覆盖 {len(hits)}/{len(population)} 页 "
            f"({ratio:.0%})，要求至少 {target:.0%}；分档 {req.score_5:.0f}/5")
        req.verified_by = "model+arithmetic"
        req.measurement = {
            "scope": scope,
            "pages_checked": len(observations),
            "population_pages": [item["page"] for item in population],
            "meaningful_picture_pages": [item["page"] for item in hits],
            "coverage_ratio": round(ratio, 4),
            "target_ratio": target,
            "page_observations": observations,
        }


def _outline_lines(state: dict) -> list[str]:
    offset = page_offset(state)
    lines = []
    for slide in state.get("slides", []):
        texts = [t for t in ((sh.get("text") or "").strip()
                             for sh in slide.get("shapes", [])) if t]
        body = " | ".join(re.sub(r"\s+", " ", t) for t in texts)
        lines.append(f"[第 {int(slide.get('slide_index', 0)) + offset} 页] {body}"[:400])
    return lines


def _outline(state: dict) -> str:
    """Build a bounded outline without silently dropping trailing slides.

    The old global string slice meant that a text-heavy 16+ page deck often
    omitted every page after the character limit. L2c then deliberately refused
    to publish a score, even though rendered evidence covered those pages. When
    compaction is necessary, give every slide an equal per-line budget instead:
    the VLM retains whole-deck coverage and the rendered batches carry the
    detailed visual evidence.
    """
    lines = _outline_lines(state)
    if not lines:
        return ""
    out = "\n".join(lines)
    if len(out) <= MAX_OUTLINE_CHARS:
        return out

    content_budget = max(0, MAX_OUTLINE_CHARS - (len(lines) - 1))
    per_line, remainder = divmod(content_budget, len(lines))
    compacted = [line[:per_line + (1 if index < remainder else 0)]
                 for index, line in enumerate(lines)]
    return "\n".join(compacted)


def _outline_is_complete(state: dict) -> bool:
    expected = len(state.get("slides", []))
    return len(_outline(state).splitlines()) == expected


def _build_verify_request(
        state: dict, num_pending: int, numbered: str,
        attachment_images: list[bytes], attachment_names: str,
        render_images: list[bytes], render_pages: list[int],
        batch_index: int, total_batches: int) -> Request:
    batch_note = (
        f"\n\n当前是第 {batch_index}/{total_batches} 批页面。"
        "请评价这批页面提供的证据，不要把未出现在本批的页面当成整份 PPT 缺失。"
        if total_batches > 1 else ""
    )
    user_text = VERIFY_USER.format(
        n=num_pending, reqs=numbered,
        pages=len(state.get("slides", [])), outline=_outline(state),
        attachment_imgs=len(attachment_images),
        attachment_names=attachment_names,
        render_imgs=len(render_images), render_pages=render_pages or "无",
    ) + batch_note
    return Request(
        system=VERIFY_SYSTEM,
        user=user_text,
        images=attachment_images + render_images,
        max_tokens=8000,
        tags={"layer": "l2c", "stage": "verify",
              "prompt_version": PROMPT_VERSION, "n": num_pending,
              "batch": batch_index, "batches": total_batches,
              "pages_checked": len(render_pages),
              "render_pages": render_pages,
              "attachments": len(attachment_images)},
    )


def _fetch_verify_items(
        req: Request, batch_index: int, total_batches: int,
        provider: Provider, result: InstructionResult) -> list | None:
    data = extract_json(provider.complete(req))
    items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        retry = Request(
            system=req.system,
            user=(req.user + "\n\n上一次输出不是完整可解析的 JSON。"
                  "请只输出 {\"results\": [...]}，不要截断、不要代码围栏。"),
            images=req.images,
            max_tokens=8000,
            tags={**req.tags, "retry": 1},
        )
        data = extract_json(provider.complete(retry))
        items = data.get("results") if isinstance(data, dict) else data
    if not isinstance(items, list):
        result.errors.append(
            f"要求核验第 {batch_index}/{total_batches} 批未返回可解析 JSON")
        result.measurement_status = "degraded"
        return None
    return items


def _parse_verify_score(item: dict, verdict: str) -> float:
    try:
        score_5 = float(item.get("score_5"))
    except (TypeError, ValueError):
        score_5 = _CREDIT.get(verdict, 0.0) * 5.0
    return max(0.0, min(5.0, score_5))


def _parse_item_slides(slides: object) -> list[int]:
    if not isinstance(slides, list):
        return []
    return [
        int(s) for s in slides
        if isinstance(s, (int, float, str))
        and str(s).strip().lstrip("-").isdigit()
    ]


def _parse_verify_item(
        item: object, num_pending: int, render_pages: list[int],
        batch_index: int) -> tuple[int, dict] | None:
    if not isinstance(item, dict):
        return None
    try:
        idx = int(item.get("index", 0)) - 1
    except (TypeError, ValueError):
        return None
    if not 0 <= idx < num_pending:
        return None
    verdict = str(item.get("verdict", "")).strip().lower()
    score_5 = _parse_verify_score(item, verdict)
    # The final verdict is derived from score_5 alone. A deduction the
    # model cannot name is a hedge, not a finding, and must not turn a
    # satisfied requirement into "partial".
    gap = str(item.get("gap") or "").strip()
    if verdict in (MET, PARTIAL) and score_5 < 5.0 and not gap:
        score_5 = 5.0
        verdict = MET
    if verdict not in VERDICTS:
        verdict = MET if score_5 >= 4.5 else (
            PARTIAL if score_5 >= 1.5 else UNMET)
    evidence_prefix = str(item.get("evidence") or "")
    gap_suffix = f"（缺口：{gap}）" if gap else ""
    obs = {
        "score_5": score_5,
        "verdict": verdict,
        "evidence": (evidence_prefix + gap_suffix)[:300],
        "slides": _parse_item_slides(item.get("slides")),
        "weight": max(1, len(render_pages)),
        "batch": batch_index,
        "pages": render_pages,
    }
    return idx, obs


def _aggregate_requirement_observations(
        target: Requirement, raw_observations: list[dict],
        result: InstructionResult, total_batches: int) -> None:
    observations = [
        item for item in raw_observations
        if item["verdict"] != NOT_VERIFIABLE
    ]
    if not observations:
        target.verdict = NOT_VERIFIABLE
        target.evidence = "所有页面批次均无法核验"
        target.verified_by = "model"
        return
    total_weight = sum(item["weight"] for item in observations)
    target.score_5 = sum(
        item["score_5"] * item["weight"] for item in observations
    ) / total_weight
    target.verdict = MET if target.score_5 >= 4.5 else (
        PARTIAL if target.score_5 >= 1.5 else UNMET)
    target.evidence = "；".join(
        f"第{item['batch']}批: {item['evidence']}" for item in observations
        if item["evidence"])[:300]
    target.slides = sorted(
        {page for item in observations for page in item["slides"]})[:20]
    target.verified_by = "model"
    target.measurement = {
        "expected_pages": result.expected_pages,
        "observed_pages": sorted(
            {page for item in observations for page in item["pages"]}),
        "expected_batches": result.expected_batches,
        "observed_batches": len(observations),
        "pages_checked": sum(len(item["pages"]) for item in observations),
        "batches": total_batches,
        "batch_scores_5": [
            {"batch": item["batch"], "pages": item["pages"],
             "score_5": item["score_5"]}
            for item in observations
        ],
    }


def verify_with_model(state: dict, pending: list[Requirement],
                      provider: Provider, result: InstructionResult,
                      attachment_images: list[bytes] | None = None) -> None:
    attachment_images = attachment_images or []
    batches = _render_image_batches(state)
    _begin_visual_measurement(state, result, batches)
    result.outline_complete = _outline_is_complete(state)
    if not result.outline_complete:
        result.measurement_status = "degraded"
        result.errors.append(
            f"文字提纲超过 {MAX_OUTLINE_CHARS} 字，感知要求未获得完整提纲")
    if not batches:
        result.errors.append(
            "无渲染图，感知类要求仅凭文字提纲判断，视觉风格类结论可靠性下降")
        batches = [([], [])]

    numbered = "\n".join(f"{i + 1}. {r.text}" for i, r in enumerate(pending))
    attachment_names = "、".join(
        a.get("name", "") for a in result.attachments) or "无"
    collected: dict[int, list[dict]] = {i: [] for i in range(len(pending))}
    complete_batch_pages: set[int] = set()
    completed_batches = 0
    for batch_index, (render_images, render_pages) in enumerate(batches, 1):
        req = _build_verify_request(
            state, len(pending), numbered, attachment_images,
            attachment_names, render_images, render_pages,
            batch_index, len(batches))
        items = _fetch_verify_items(
            req, batch_index, len(batches), provider, result)
        if items is None:
            continue
        returned_indices: set[int] = set()
        for item in items:
            parsed = _parse_verify_item(
                item, len(pending), render_pages, batch_index)
            if parsed is not None:
                idx, obs = parsed
                returned_indices.add(idx)
                collected[idx].append(obs)
        if returned_indices == set(range(len(pending))):
            completed_batches += 1
            complete_batch_pages.update(render_pages)
        else:
            result.measurement_status = "degraded"
            result.errors.append(
                f"要求核验第 {batch_index}/{len(batches)} 批只返回 "
                f"{len(returned_indices)}/{len(pending)} 条要求")

    result.observed_batches = completed_batches
    result.observed_pages = sorted(complete_batch_pages)
    for idx, target in enumerate(pending):
        _aggregate_requirement_observations(
            target, collected[idx], result, len(batches))


# --------------------------------------------------------------------------- #

def _mark_non_deck_requirements(requirements: list[Requirement]) -> None:
    for req in requirements:
        if req.applies_to != "deck":
            req.verdict = NOT_VERIFIABLE
            req.evidence = "该要求针对 PPT 之外的交付物，本次只收到 PPT，无从核验"


def _run_picture_verification(
        state: dict, requirements: list[Requirement],
        provider: Provider, result: InstructionResult) -> None:
    picture_requirements = [
        r for r in requirements
        if r.kind == PICTURE_COVERAGE and r.verdict is None
    ]
    if not picture_requirements:
        return
    try:
        observations = _analyse_picture_pages(state, provider, result)
    except _RECOVERABLE_ERRORS as exc:
        observations = []
        result.measurement_status = "degraded"
        result.errors.append(
            f"配图页核验失败: {type(exc).__name__}: {exc}")
    if observations:
        _verify_picture_coverage(picture_requirements, observations)


def _finalize_l2c_result(
        requirements: list[Requirement],
        result: InstructionResult) -> InstructionResult:
    for req in requirements:
        if req.verdict is None:
            req.verdict = NOT_VERIFIABLE
            req.evidence = req.evidence or "未获得判定"

    if not result.verifiable:
        result.available = True
        result.applicable = False
        result.not_applicable_reason = "所有要求均无法核验"
        result.measurement_status = "complete_not_applicable"
        return result

    if result.measurement_status == "degraded":
        result.unavailable_reason = "要求、视觉批次或提纲未完整处理，canonical L2c 不发布"
        result.available = False
        return result

    result.measurement_status = "complete"
    result.available = True
    return result


def run_l2c(state: dict, prompt: str, provider: Provider,
            attachments: list[str] | str | None = None,
            extract_provider: Provider | None = None) -> InstructionResult:
    """`extract_provider` reads the brief; `provider` judges this deck against
    the result. They are separated so a comparison run can point extraction at a
    cache shared by every deck answering the same brief.

    Extraction is a property of the request alone, but it is a model call, so
    running it per deck quietly gives each deck its own rubric. Two decks for
    one brief were scored against 4 and 3 requirements respectively - different
    denominators, different items - and the resulting gap measured the sampling,
    not the decks. One brief must yield one requirement list.
    """
    result = InstructionResult(model=getattr(provider, "model", None))
    attachment_images, result.attachments, attachment_errors = \
        load_attachment_images(attachments)
    result.errors.extend(attachment_errors)

    if not (prompt or "").strip():
        result.unavailable_reason = "无用户请求文本，L2c 未运行"
        return result

    try:
        requirements = extract_requirements(
            prompt, extract_provider or provider, result)
    except ProviderUnavailable as exc:
        result.unavailable_reason = str(exc)
        return result
    except _RECOVERABLE_ERRORS as exc:
        result.unavailable_reason = f"要求抽取失败: {type(exc).__name__}: {exc}"
        return result

    result.requirements = requirements
    if result.observed_requirement_batches < result.expected_requirement_batches:
        result.measurement_status = "degraded"
        result.errors.append(
            f"要求抽取批次不完整：期望 {result.expected_requirement_batches}，"
            f"实际 {result.observed_requirement_batches}")
    if not requirements:
        # that 0 would punish the deck for the brevity of its brief.
        result.available = True
        result.applicable = False
        result.not_applicable_reason = "用户请求中未提出可核验的具体要求"
        result.measurement_status = "complete_not_applicable"
        return result

    _mark_non_deck_requirements(requirements)
    verify_arithmetically(state, [r for r in requirements if r.verdict is None])
    _run_picture_verification(state, requirements, provider, result)

    pending = [r for r in requirements if r.verdict is None]
    if pending:
        try:
            verify_with_model(state, pending, provider, result,
                              attachment_images=attachment_images)
        except ProviderUnavailable as exc:
            result.measurement_status = "degraded"
            result.errors.append(str(exc))
        except _RECOVERABLE_ERRORS as exc:
            result.measurement_status = "degraded"
            result.errors.append(f"感知类核验失败: {type(exc).__name__}: {exc}")

    return _finalize_l2c_result(requirements, result)
