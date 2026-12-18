"""The normalised description of one evaluation.

`evaluate()` used to take seventeen keyword arguments and spend its first fifteen
lines reconciling them with the task file: sources could arrive as a flag, as a
task field, as a bare string or as a list, and the request could be inline text
or a path. Doing that inline meant the orchestration and the argument shimming
were interleaved, and every reader had to separate them again.

Collecting it here gives the rest of the pipeline one settled object to read, and
gives the coercion rules one place to be stated.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _as_list(value) -> list[str]:
    """Accept a bare string where a list of paths is meant.

    Both the CLI (`--sources a b`) and task files (`"sources": "brief.md"`) feed
    this field, and the second form is a single string often enough that
    rejecting it would only produce a confusing empty-source run.
    """
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _read_request(value: str | None) -> str:
    """The user's request, given either inline or as a path to a text file."""
    if not value:
        return ""
    if os.path.isfile(value):
        with open(value, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    return value


def _clean_optional_str(value) -> str | None:
    if not value:
        return None
    return str(value).strip() or None


def _resolve_l2_setting(explicit: str | None, l2_cfg: dict,
                        key: str, env_var: str) -> str | None:
    raw = explicit or l2_cfg.get(key) or os.environ.get(env_var)
    return _clean_optional_str(raw)


def _resolve_whitespace_version(explicit: str | None, task: dict) -> str:
    raw = (
        explicit
        or task.get("whitespace_version")
        or os.environ.get("PPT_EVAL_WHITESPACE_VERSION")
        or "service"
    )
    return str(raw).lower()


@dataclass(frozen=True)
class EvalRequest:
    """Everything one `evaluate()` call needs, already reconciled."""

    deck_path: str
    task: dict = field(default_factory=dict)
    profile: str | None = None
    do_render: bool = True
    cache_dir: str | None = None
    shared_cache_dir: str | None = None
    adapter_status: str | None = None
    sources: list[str] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
    rag_corpus: list[str] = field(default_factory=list)
    rag_endpoint: str | None = None
    tavily_key: str | None = None
    searxng_url: str | None = None
    request_text: str = ""
    l2b_model: str | None = None
    vlm_model: str | None = None
    l1_judge_model: str | None = None
    rubric_path: str | None = None
    l3_runs: int = 1
    l3_validated: bool = False
    whitespace_version: str = "service"

    @classmethod
    def build(cls, deck_path: str, *, task: dict | None = None,
              profile: str | None = None,
              do_render: bool = True,
              cache_dir: str | None = None,
              shared_cache_dir: str | None = None,
              adapter_status: str | None = None,
              sources: list[str] | None = None,
              attachments: list[str] | None = None,
              rag_corpus: list[str] | None = None,
              rag_endpoint: str | None = None,
              tavily_key: str | None = None,
              searxng_url: str | None = None,
              request: str | None = None,
              l2b_model: str | None = None,
              vlm_model: str | None = None,
              l1_judge_model: str | None = None,
              rubric_path: str | None = None,
              l3_runs: int = 1,
              l3_validated: bool = False,
              whitespace_version: str | None = None) -> "EvalRequest":
        """Resolve flags against the task file; explicit arguments win."""
        task = task or {}
        l2_cfg = task.get("l2") or {}
        return cls(
            deck_path=deck_path,
            task=task,
            profile=profile,
            do_render=do_render,
            cache_dir=cache_dir,
            shared_cache_dir=shared_cache_dir,
            adapter_status=adapter_status,
            sources=_as_list(sources or task.get("sources")),
            attachments=_as_list(attachments or task.get("attachments")),
            rag_corpus=_as_list(rag_corpus or l2_cfg.get("rag_corpus")),
            rag_endpoint=rag_endpoint or l2_cfg.get("rag_endpoint"),
            tavily_key=_resolve_l2_setting(
                tavily_key, l2_cfg, "tavily_key", "PPT_EVAL_TAVILY_API_KEY"),
            searxng_url=_resolve_l2_setting(
                searxng_url, l2_cfg, "searxng_url", "PPT_EVAL_SEARXNG_URL"),
            request_text=_read_request(request or task.get("request")),
            l2b_model=l2b_model,
            vlm_model=vlm_model,
            l1_judge_model=l1_judge_model,
            rubric_path=rubric_path,
            l3_runs=l3_runs,
            l3_validated=l3_validated,
            whitespace_version=_resolve_whitespace_version(
                whitespace_version, task),
        )

    @property
    def task_id(self):
        return self.task.get("task_id")

    @property
    def l3_context(self) -> dict:
        """Only explicit task fields may affect the v3 audience/visual profile."""
        nested = self.task.get("l3_context") or {}
        context = {
            key: self.task.get(key, nested.get(key))
            for key in ("task_requirements", "presentation_goal", "audience", "brand_constraints",
                        "visual_priority")
            if self.task.get(key, nested.get(key)) not in (None, "")
        }
        if self.request_text and not context.get("task_requirements"):
            context["task_requirements"] = self.request_text
        return context

    @property
    def wants_l2(self) -> bool:
        """L2e needs only a deck. Other parts skip independently when their inputs are absent."""
        return bool(self.sources or self.request_text or self.attachments
                    or self.l2b_model or self.vlm_model)

    @property
    def wants_l3(self) -> bool:
        return bool(self.vlm_model)

    @property
    def l2c_vision_model(self) -> str | None:
        """L2c shows the model rendered slides, so it wants the vision-capable
        endpoint; L2a/L2b are text-only and stay on the cheaper one."""
        return self.vlm_model or self.l2b_model
