"""Prepare case inputs and cache renders and per-layer scores."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.case.conf import ROOT, load_output, work_root
from core.case.result import complete, invalid
from core.case.trajectory import sha256_file

LAYER = {
    "l1_constraints": "l1",
    "l2_fidelity": "l2",
    "l3_quality": "l3",
}


def cache_root(conf: dict[str, Any]) -> Path:
    root = work_root(conf) / "cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def shared_cache_root(conf: dict[str, Any]) -> Path:
    root = work_root(conf) / "shared"
    root.mkdir(parents=True, exist_ok=True)
    return root


def slot_files(traj: dict[str, Any], slot: str) -> list[str]:
    found: list[str] = []
    for turn in traj.get("turns") or []:
        found.extend(turn.get(slot) or [])
    return found


def source_files(traj: dict[str, Any]) -> list[str]:
    return slot_files(traj, "sources")


def attachment_files(traj: dict[str, Any]) -> list[str]:
    return slot_files(traj, "attachments")


def request_text(traj: dict[str, Any]) -> str:
    parts = []
    for turn in traj.get("turns") or []:
        text = (turn.get("request") or "").strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def cid_of(traj: dict[str, Any]) -> str:
    return str((traj.get("manifest") or {}).get("conversation_id") or Path(traj["dir"]).name)


def last_pptx(traj: dict[str, Any]) -> Path | None:
    decks: list[Path] = []
    for turn in traj.get("turns") or []:
        for path in turn.get("deliverables") or []:
            p = Path(path)
            if p.suffix.lower() == ".pptx" and p.is_file():
                decks.append(p)
    return decks[-1] if decks else None


def rubric_path(conf: dict[str, Any]) -> Path | None:
    _ = conf
    return None


def _digest(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(b"\0")
        h.update(part.encode("utf-8"))
    return h.hexdigest()[:24]


def _file_digest(path: str | Path) -> str:
    p = Path(path)
    if p.is_file():
        return sha256_file(p)
    return f"missing:{p}"


def pptx_digest(path: Path) -> str:
    return sha256_file(path)


def framework_digest() -> str:
    """Identity of the active framework weight configuration.

    Missing file is a legitimate state (every dimension falls back to its own
    default weight), and it has to hash to something stable and distinct from
    any real file.
    """
    from core.framework import WEIGHTS_FILENAME

    path = ROOT / "configs" / WEIGHTS_FILENAME
    return _file_digest(path) if path.is_file() else "no-framework-weights"


def render_engine() -> str:
    """Identity of the renderer whose pixels every layer is scoring."""
    from core.extract.render import renderer_cache_identity

    return renderer_cache_identity()


def score_key(name: str, traj: dict[str, Any], conf: dict[str, Any], deck: Path) -> str:
    from core import EXTRACT_VERSION

    pptx = pptx_digest(deck)
    profile = str(conf["profile"])
    vlm = str(conf["l3_vlm_model"])
    # Which renderer drew the pixels is part of every layer's input: L1 measures
    # them and L3 looks at them. Leaving it out of the key means a run on a new
    # renderer is served the previous renderer's scores, which is the one
    # failure a cache must never have.
    engine = render_engine()
    extraction = str(EXTRACT_VERSION)
    if name == "l1_constraints":
        from l1.constraints.defaults import L1_CHECKS_VERSION

        parts = [
            name, pptx, profile, vlm, engine, extraction,
            framework_digest(), L1_CHECKS_VERSION,
        ]
        return _digest(*parts)
    if name == "l2_fidelity":
        sources = tuple(_file_digest(p) for p in source_files(traj))
        atts = tuple(_file_digest(p) for p in attachment_files(traj))
        req = hashlib.sha256(request_text(traj).encode("utf-8")).hexdigest()
        return _digest(
            name,
            pptx,
            profile,
            str(conf["l2_model"]),
            str(conf["l2c_vision_model"]),
            vlm,
            engine,
            extraction,
            req,
            os.environ.get("PPT_EVAL_L2C_MAX_REQUIREMENTS") or "24",
            *sources,
            *atts,
        )
    raise KeyError(name)


def score_cache_path(conf: dict[str, Any], name: str, key: str) -> Path:
    return cache_root(conf) / "scores" / name / f"{key}.json"


def read_score(conf: dict[str, Any], name: str, key: str) -> dict[str, Any] | None:
    path = score_cache_path(conf, name, key)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("status") != "complete":
        return None
    evidence = dict(data.get("evidence") or {})
    evidence["cache"] = "hit"
    evidence["cache_key"] = key
    data["evidence"] = evidence
    return data


def write_score(conf: dict[str, Any], name: str, key: str, result: dict[str, Any]) -> dict[str, Any]:
    payload = dict(result)
    evidence = dict(payload.get("evidence") or {})
    evidence["cache"] = "miss"
    evidence["cache_key"] = key
    payload["evidence"] = evidence
    if payload.get("status") != "complete":
        return payload
    path = score_cache_path(conf, name, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".json.tmp{os.getpid()}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return payload


def eval_kwargs(traj: dict[str, Any], conf: dict[str, Any]) -> dict[str, Any]:
    rubric = rubric_path(conf)
    l3_model = str(conf["l3_vlm_model"]).strip() or None
    l2c_model = str(conf["l2c_vision_model"]).strip() or None
    return {
        "task": {"task_id": cid_of(traj)},
        "profile": str(conf["profile"]),
        "sources": source_files(traj),
        "attachments": attachment_files(traj),
        "request": request_text(traj) or None,
        "l2b_model": str(conf["l2_model"]).strip() or None,
        "vlm_model": l3_model or l2c_model,
        "rubric_path": str(rubric) if rubric else None,
        "l3_runs": int(conf["l3_runs"]),
        "l3_validated": bool(conf["l3_validated"]),
        # None deliberately lets EvalRequest resolve the documented
        # PPT_EVAL_WHITESPACE_VERSION override / default ("service").
        # Supplying a hardcoded default here made that environment switch
        # impossible to use from score.py.
        "whitespace_version": (
            str(conf["whitespace_version"])
            if conf.get("whitespace_version") else None
        ),
        "cache_dir": str(cache_root(conf)),
        "shared_cache_dir": str(shared_cache_root(conf)),
    }


@dataclass
class Prepared:
    traj: dict[str, Any]
    conf: dict[str, Any]
    deck: Path | None
    request: Any
    space: Any
    state: dict[str, Any] | None
    caps: Any
    l0: Any


def prepare(traj: dict[str, Any], conf: dict[str, Any] | None = None) -> Prepared:
    """Prepare the deck and its supporting evidence for evaluation."""
    from core.pipeline.request import EvalRequest
    from core.pipeline.stages import (
        Capabilities,
        extract_and_render,
        gate,
    )
    from core.pipeline.workspace import Workspace

    conf = conf or load_output()
    deck = last_pptx(traj)
    if deck is None:
        return Prepared(
            traj=traj, conf=conf, deck=None, request=None, space=None,
            state=None, caps=None, l0=None,
        )
    kwargs = eval_kwargs(traj, conf)
    request = EvalRequest.build(str(deck.resolve()), **kwargs)
    l0 = gate(request)
    if not l0.passed:
        return Prepared(
            traj=traj, conf=conf, deck=deck, request=request, space=None,
            state=None, caps=None, l0=l0,
        )
    space = Workspace(request.deck_path, request.cache_dir, request.shared_cache_dir)
    caps = Capabilities()
    state = extract_and_render(request, caps)
    return Prepared(
        traj=traj, conf=conf, deck=deck, request=request, space=space,
        state=state, caps=caps, l0=l0,
    )


def layer_from_score_deck(score: Any, name: str) -> float | None:
    layer = LAYER[name]
    value = (score.components or {}).get(layer)
    return None if value is None else float(value)


def gate_result(ctx: Prepared, name: str) -> dict[str, Any] | None:
    from core.l0_exec.gate import HARNESS_ERROR

    layer = LAYER[name]
    if ctx.deck is None:
        return complete(0.0, reason="no_pptx", layer=layer)
    if ctx.l0 is not None and not ctx.l0.passed:
        if ctx.l0.error_class == HARNESS_ERROR:
            return invalid(
                reason=ctx.l0.reason or "l0_harness",
                error_class=ctx.l0.error_class,
                layer=layer,
            )
        return complete(
            0.0,
            reason=ctx.l0.reason or "l0_failed",
            error_class=ctx.l0.error_class,
            layer=layer,
        )
    return None


def with_score_cache(name: str, traj: dict[str, Any], conf: dict[str, Any], compute):
    deck = last_pptx(traj)
    if deck is None:
        return compute(traj, conf)
    key = score_key(name, traj, conf, deck)
    hit = read_score(conf, name, key)
    details = conf.get("l1_details") if name == "l1_constraints" else None
    if hit is not None and (not details or details.is_file()):
        return hit
    result = compute(traj, conf)
    return write_score(conf, name, key, result)


def run_scored_metric(
    name: str,
    trajectory: dict[str, Any],
    conf: dict[str, Any] | None,
    score_fn,
    *,
    unmeasured_reason: str,
    source: str,
) -> dict[str, Any]:
    """Shared cached execution wrapper for output-layer metrics."""
    resolved = conf or load_output()

    def _compute(traj: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        ctx = prepare(traj, cfg)
        early = gate_result(ctx, name)
        if early:
            return early
        score = score_fn(ctx, cfg)
        value = layer_from_score_deck(score, name)
        if value is None:
            return invalid(reason=unmeasured_reason, layer=LAYER[name])
        return complete(round(value, 4), layer=LAYER[name], source=source)

    return with_score_cache(name, trajectory, resolved, _compute)
