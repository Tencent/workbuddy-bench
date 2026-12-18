"""Model access for the non-deterministic layers (L2b entailment, L3 perception).

Shared by both layers because they need the same three properties, and getting
any of them wrong makes results undebuggable:

Determinism as far as the API allows. temperature=0 and a fixed seed when the
endpoint honours one. This does not make a model deterministic, which is why L3
reports the spread across repeat runs rather than claiming reproducibility.

Caching keyed by the full request. Without it, re-running a deck to inspect one
slide's rationale silently produces different scores than the run being
inspected. The key covers prompt text, model, and image bytes, so editing a
rubric or re-rendering invalidates it automatically.

An explicit "no model configured" state. A missing API key must surface as
`unavailable`, never as a zero or a neutral score: "we could not measure this"
and "this measured badly" have to stay distinguishable all the way into the
report.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import http.client
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Protocol, Sequence

# Cross-process cap on gateway calls. Cache hits never take a slot. 0 / unset
# means unlimited, which is what tests and single-deck debugging expect.
ENV_QPS = "PPT_EVAL_QPS"
ENV_REASONING_EFFORT = "PPT_EVAL_REASONING_EFFORT"
ENV_QPS_LOCK = "PPT_EVAL_QPS_LOCK"

# Anthropic rejects a single image whose
# *base64* payload exceeds 5 MiB. PNG of a photo-heavy cover at 144 dpi is often
# 4 MB on disk and 5.5 MB after encoding, which then fails the whole L2c/L3 call
# rather than that one page. 5 MiB * 3/4 = 3_932_160 raw bytes; the slack below
# is for JSON escaping of the base64 itself.
MAX_VLM_IMAGE_RAW = 3_700_000


def read_png(path: str) -> bytes | None:
    """Read a model input image, returning None if the file is unavailable."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


class ProviderUnavailable(RuntimeError):
    """No usable model. Callers must degrade, not substitute a default score."""


def _acquire_qps_slot() -> None:
    """Reserve the next send time in a file lock shared by every scorer process.

    Sleeps *after* releasing the lock so waiters queue on the lock itself rather
    than all sleeping the same interval and bursting together. The lock file
    defaults to the system temporary directory. If overriding PPT_EVAL_QPS_LOCK,
    use a path shared by all scorer processes on a filesystem that supports flock.
    """
    raw = (os.environ.get(ENV_QPS) or "").strip()
    if not raw:
        return
    try:
        qps = float(raw)
    except ValueError:
        return
    if qps <= 0:
        return
    interval = 1.0 / qps
    path = os.environ.get(ENV_QPS_LOCK) or os.path.join(
        tempfile.gettempdir(), "ppt_eval_qps.lock")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.seek(0)
            previous = fh.read().strip()
            last = float(previous) if previous else 0.0
            now = time.time()
            slot = now if now >= last + interval else last + interval
            fh.seek(0)
            fh.truncate()
            fh.write(f"{slot:.6f}\n")
            fh.flush()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    delay = slot - time.time()
    if delay > 0:
        time.sleep(delay)


def _image_media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    return "image/png"


def fit_vlm_image(data: bytes, max_raw: int = MAX_VLM_IMAGE_RAW) -> bytes:
    """Shrink a render so its base64 form fits the gateway cap.

    The lossless PNG on disk is left alone (the HTML report still embeds it).
    This only re-encodes the copy that goes on the wire. JPEG first, then a
    geometric shrink if a noisy photograph still will not fit.
    """
    if not data or len(data) <= max_raw:
        return data
    try:
        from PIL import Image
    except ImportError:
        return data

    import io

    image = Image.open(io.BytesIO(data))
    if image.mode != "RGB":
        image = image.convert("RGB")

    def _jpeg(im: Image.Image, quality: int) -> bytes:
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()

    for quality in (85, 75, 65, 55, 45):
        encoded = _jpeg(image, quality)
        if len(encoded) <= max_raw:
            return encoded

    width, height = image.size
    while width >= 64 and height >= 64:
        width = max(64, int(width * 0.8))
        height = max(64, int(height * 0.8))
        shrunk = image.resize((width, height), Image.Resampling.LANCZOS)
        encoded = _jpeg(shrunk, 70)
        if len(encoded) <= max_raw:
            return encoded
    return encoded


def _data_url(img: bytes) -> tuple[str, str]:
    fitted = fit_vlm_image(img)
    media = _image_media_type(fitted)
    return base64.b64encode(fitted).decode("ascii"), media


@dataclass
class Request:
    system: str
    user: str
    images: Sequence[bytes] = ()
    # Headroom, not a budget: reasoning models (gemini-3-pro-preview among them)
    # spend this allowance on hidden thinking before emitting anything, so a cap
    # sized to the visible JSON truncates the answer mid-object. A rubric verdict
    # is ~400 tokens of prose; the rest is slack for that invisible prefix.
    max_tokens: int = 3000
    temperature: float = 0.0
    seed: int | None = 7
    # Passed through to the upstream chat payload. Cache-keyed so a later
    # change cannot be served from a reply produced under a different budget.
    reasoning_effort: str | None = "low"
    # Free-form; participates in the cache key so a rubric or schema edit cannot
    # be served from a stale cache entry.
    tags: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Per-run override, e.g. "none" for reasoning models whose hidden
        # thinking exhausts max_tokens. Applied before cache_key, so replies
        # produced under a different effort are never replayed.
        override = (os.environ.get(ENV_REASONING_EFFORT) or "").strip()
        if override:
            self.reasoning_effort = override

    def cache_key(self, model: str) -> str:
        h = hashlib.sha256()
        for part in (model, self.system, self.user, str(self.max_tokens),
                     str(self.temperature), str(self.seed),
                     str(self.reasoning_effort),
                     json.dumps(self.tags, sort_keys=True, ensure_ascii=False)):
            h.update(part.encode("utf-8"))
            h.update(b"\x00")
        for img in self.images:
            h.update(hashlib.sha256(img).digest())
        return h.hexdigest()


class Provider(Protocol):
    name: str
    model: str

    def complete(self, req: Request) -> str:
        ...


@dataclass
class NullProvider:
    """Stands in when nothing is configured. Refuses rather than inventing."""
    name: str = "null"
    model: str = "none"
    reason: str = "未配置模型（设置 PPT_EVAL_LLM_API_KEY 与 --vlm-model）"

    def complete(self, req: Request) -> str:
        raise ProviderUnavailable(self.reason)


@dataclass
class ScriptedProvider:
    """Test double. `respond` sees the request and returns the raw model text,
    which lets tests exercise prompt assembly, parsing, retry and aggregation
    without a network or a key."""
    respond: Callable[[Request], str]
    name: str = "scripted"
    model: str = "scripted"
    calls: list[Request] = field(default_factory=list)

    def complete(self, req: Request) -> str:
        self.calls.append(req)
        return self.respond(req)


@dataclass
class OpenAICompatProvider:
    """Chat-completions endpoint, text or image. Uses urllib to keep the package
    free of an HTTP dependency for a feature many runs never touch."""
    model: str
    base_url: str = ""
    api_key: str = ""
    name: str = "openai_compat"
    timeout: float = 120.0
    retries: int = 2
    image_detail: str = "high"

    def __post_init__(self) -> None:
        self.base_url = (self.base_url
                         or os.environ.get("PPT_EVAL_LLM_BASE_URL")
                         or "").rstrip("/")
        self.api_key = (self.api_key
                        or os.environ.get("PPT_EVAL_LLM_API_KEY")
                        or os.environ.get("OPENAI_API_KEY") or "")
        if not self.base_url:
            raise ProviderUnavailable("Set the model API base URL explicitly")
        if not self.api_key:
            raise ProviderUnavailable(
                "缺少 API key：设置 PPT_EVAL_LLM_API_KEY 或 OPENAI_API_KEY")

    def _payload(self, req: Request) -> dict:
        content: list[dict] = [{"type": "text", "text": req.user}]
        for img in req.images:
            b64, media = _data_url(img)
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:{media};base64,{b64}",
                                          "detail": self.image_detail}})
        payload = {
            "model": self.model,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "messages": [{"role": "system", "content": req.system},
                         {"role": "user", "content": content}],
        }
        if req.seed is not None:
            payload["seed"] = req.seed
        if req.reasoning_effort:
            payload["reasoning_effort"] = req.reasoning_effort
        return payload

    def complete(self, req: Request) -> str:
        body = json.dumps(self._payload(req)).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"] or ""
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                last = RuntimeError(f"HTTP {exc.code}: {detail}")
                # 4xx other than rate limiting will not fix themselves.
                if exc.code not in (408, 409, 429) and exc.code < 500:
                    break
            except (
                OSError,
                urllib.error.URLError,
                http.client.HTTPException,
                ValueError,
                TypeError,
                LookupError,
                AttributeError,
                RuntimeError,
            ) as exc:
                last = exc
            if attempt < self.retries:
                time.sleep(1.5 * (attempt + 1))
        raise ProviderUnavailable(f"模型调用失败: {last}")


def _log_usage(model: str, req: Request, usage: dict | None, seconds: float) -> None:
    """Append one line per real call to PPT_EVAL_USAGE_LOG, if set.

    Cost has to be measured per call: the response cache stores only text, and
    the hidden thinking tokens that dominate the bill never appear in it.
    """
    path = os.environ.get("PPT_EVAL_USAGE_LOG")
    if not path or not usage:
        return
    line = json.dumps({"model": model, "tags": req.tags, "images": len(req.images),
                       "seconds": round(seconds, 1), "usage": usage},
                      ensure_ascii=False)
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.write(line + "\n")
        fcntl.flock(fh, fcntl.LOCK_UN)


@dataclass
class GeminiNativeProvider:
    """Google `generateContent` API (v1beta), e.g. a third-party Gemini relay.

    The relay sits behind Cloudflare, which rejects urllib's default
    User-Agent with error 1010, so a browser-like one is sent.
    """
    model: str
    base_url: str = ""
    api_key: str = ""
    name: str = "gemini"
    timeout: float = 300.0
    retries: int = 2

    def __post_init__(self) -> None:
        self.base_url = (self.base_url
                         or os.environ.get("PPT_EVAL_GEMINI_BASE_URL")
                         or ""
                         ).rstrip("/")
        self.api_key = self.api_key or os.environ.get("PPT_EVAL_GEMINI_API_KEY") or ""
        if not self.base_url:
            raise ProviderUnavailable("Set the model API base URL explicitly")
        if not self.api_key:
            raise ProviderUnavailable("缺少 API key：设置 PPT_EVAL_GEMINI_API_KEY")

    def _payload(self, req: Request) -> dict:
        parts: list[dict] = [{"text": req.user}]
        for img in req.images:
            b64, media = _data_url(img)
            parts.append({"inlineData": {"mimeType": media, "data": b64}})
        config: dict = {"maxOutputTokens": req.max_tokens,
                        "temperature": req.temperature}
        if req.seed is not None:
            config["seed"] = req.seed
        if req.reasoning_effort:
            config["thinkingConfig"] = {"thinkingLevel": req.reasoning_effort}
        payload: dict = {"contents": [{"role": "user", "parts": parts}],
                         "generationConfig": config}
        if req.system:
            payload["systemInstruction"] = {"parts": [{"text": req.system}]}
        return payload

    def complete(self, req: Request) -> str:
        body = json.dumps(self._payload(req)).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/models/{self.model}:generateContent", data=body,
            headers={"Content-Type": "application/json",
                     "x-goog-api-key": self.api_key,
                     "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) DeskEval-Slides/0.1"})
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                _acquire_qps_slot()
                started = time.time()
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                candidate = (data.get("candidates") or [{}])[0]
                text = "".join(
                    part.get("text", "")
                    for part in (candidate.get("content") or {}).get("parts") or []
                    if not part.get("thought"))
                _log_usage(self.model, req, data.get("usageMetadata"),
                           time.time() - started)
                if not text.strip():
                    raise ValueError(
                        f"空回复 finishReason={candidate.get('finishReason')}")
                return text.strip()
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                last = RuntimeError(f"HTTP {exc.code}: {detail}")
                if exc.code not in (408, 409, 429) and exc.code < 500:
                    break
            except (
                OSError,
                urllib.error.URLError,
                http.client.HTTPException,
                ValueError,
                TypeError,
                LookupError,
                AttributeError,
                RuntimeError,
            ) as exc:
                last = exc
            if attempt < self.retries:
                time.sleep(3.0 * (attempt + 1))
        raise ProviderUnavailable(f"gemini 调用失败: {last}")






@dataclass
class CachingProvider:
    """Disk cache in front of any provider. Cache hits are counted so a report
    can say whether a score came from a fresh call or a replay."""
    inner: Provider
    cache_dir: str
    hits: int = 0
    misses: int = 0

    @property
    def name(self) -> str:
        return f"cached({self.inner.name})"

    @property
    def model(self) -> str:
        return self.inner.model

    def complete(self, req: Request) -> str:
        key = req.cache_key(self.inner.model)
        path = os.path.join(self.cache_dir, f"{key}.json")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    self.hits += 1
                    return json.load(fh)["response"]
            except (OSError, ValueError, KeyError):
                pass
        text = self.inner.complete(req)
        self.misses += 1
        os.makedirs(self.cache_dir, exist_ok=True)
        tmp = f"{path}.tmp{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"model": self.inner.model, "tags": req.tags,
                       "response": text}, fh, ensure_ascii=False)
        os.replace(tmp, path)
        return text


def build_provider(model: str | None, *, cache_dir: str | None = None,
                   base_url: str | None = None,
                   backend: str | None = None) -> Provider:
    """Resolve a provider from config. Never raises: an unusable configuration
    becomes a NullProvider carrying the reason, so the caller reports
    `unavailable` with a cause instead of crashing a batch run."""
    if not model:
        return NullProvider(reason="未指定模型（--vlm-model / --l2b-model）")
    try:
        selected = (
            backend
            or os.environ.get("PPT_EVAL_LLM_BACKEND")
            or "openai"
        ).lower()
        if selected == "openai":
            provider = OpenAICompatProvider(model=model, base_url=base_url or "")
        elif selected == "gemini":
            provider = GeminiNativeProvider(model=model, base_url=base_url or "")
        else:
            return NullProvider(
                reason=f"未知模型后端 '{selected}'；可用: openai, gemini"
            )
    except ProviderUnavailable as exc:
        return NullProvider(reason=str(exc))
    if cache_dir:
        provider = CachingProvider(inner=provider, cache_dir=cache_dir)
    return provider


def extract_json(text: str) -> dict | list | None:
    """Pull the first JSON object or array out of a model reply.

    Models wrap JSON in prose or fences no matter how the prompt is worded, so
    tolerating that is cheaper than a retry. Brace counting rather than a regex
    because nested objects are the normal case here.
    """
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("```")[1]
        if stripped.lstrip().lower().startswith("json"):
            stripped = stripped.lstrip()[4:]
    for opener, closer in (("{", "}"), ("[", "]")):
        start = stripped.find(opener)
        if start < 0:
            continue
        depth = 0
        in_str = False
        escape = False
        for i, ch in enumerate(stripped[start:], start):
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        # Model replies sometimes quote TSV evidence with a
                        # literal tab/newline inside the JSON string. Python's
                        # strict decoder rejects those control characters even
                        # though the object is otherwise complete.
                        return json.loads(stripped[start:i + 1], strict=False)
                    except json.JSONDecodeError:
                        break
    try:
        return json.loads(stripped, strict=False)
    except json.JSONDecodeError:
        return None
