#!/usr/bin/env python3
"""External-search bridge for the bundled Office evaluation engine."""
from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit

VERSION = "2.0.0"
DEFAULT_ENGINE = str(Path(__file__).resolve().parents[2])


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def url_key(url):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Evidence URL must be an absolute HTTP(S) URL")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                       parts.path or "/", parts.query, ""))


def claim_id(claim):
    # Stable before/after the engine assigns verification groups and traces.
    return digest({key: getattr(claim, key) for key in (
        "text", "slide", "entity", "metric", "time", "value", "unit", "geo",
        "cited_urls", "citation_id", "occurrences")})


def plan_hash(plan):
    return digest({key: value for key, value in plan.items() if key != "plan_id"})


def check_plan(plan):
    if plan.get("schema_version") != 1 or plan.get("plan_id") != plan_hash(plan):
        raise ValueError("Unsupported or edited plan; export a fresh plan")
    ids = [task["claim_id"] for task in plan["tasks"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate claim IDs in plan")


_ENTRY_KEYS = {"claim_id", "status", "searches", "passages", "error", "reviewed_sources"}
_PASSAGE_KEYS = {"text", "url", "source", "locator", "retrieved_at", "published_at", "content_kind"}


def _validate_searches(status, attempts):
    if status in {"found", "not_found"} and not attempts:
        raise ValueError("Completed searches require an audit trail")
    for attempt in attempts:
        if not all(isinstance(attempt.get(k), str) and attempt[k].strip()
                   for k in ("query", "tool", "searched_at")):
            raise ValueError("Search requires query, tool and searched_at")


def _validate_passage(passage):
    if set(passage) - _PASSAGE_KEYS:
        raise ValueError("Unknown passage fields; scores/verdicts are not evidence")
    for key in ("text", "url", "source", "locator", "retrieved_at"):
        if not isinstance(passage.get(key), str) or not passage[key].strip():
            raise ValueError("Passage requires " + key)
    url_key(passage["url"])
    if passage.get("content_kind") != "body":
        raise ValueError("Search snippets/summaries cannot be final evidence")
    if len(passage["text"]) > 800:
        raise ValueError("Split body excerpts into passages of at most 800 characters")


def _validate_passages(status, passages, entry):
    if status == "found" and not passages:
        raise ValueError("found requires body evidence")
    if status != "found" and passages:
        raise ValueError("Only found may contain passages")
    if status == "failed" and not entry.get("error"):
        raise ValueError("failed requires error")
    for passage in passages:
        _validate_passage(passage)


def _validate_source_review(review, attempt_queries, passage_urls):
    if not isinstance(review, dict) or review.get('status') != 'read':
        raise ValueError('Source review must describe a source actually read')
    for key in ('url', 'locator', 'scope'):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError('Source review requires ' + key)
    if type(review.get('scope_complete')) is not bool:
        raise ValueError('scope_complete must be boolean')
    queries = review.get('supplemental_queries')
    if not isinstance(queries, list) or any(not isinstance(q, str) for q in queries):
        raise ValueError('supplemental_queries must contain actual query strings')
    if not set(queries).issubset(attempt_queries):
        raise ValueError('Source review queries must exist in searches')
    if url_key(review['url']) not in passage_urls:
        raise ValueError('Source review needs body evidence for the same URL')


def _validate_claim_entry(entry, expected, found, ready):
    if set(entry) - _ENTRY_KEYS:
        raise ValueError("Unknown claim evidence fields; do not supply verdicts")
    cid = entry.get("claim_id")
    if cid not in expected or cid in found:
        raise ValueError("Unknown or duplicate claim_id")
    status = entry.get("status")
    if status not in {"pending", "found", "not_found", "failed"}:
        raise ValueError("Invalid search status")
    if ready and status in {"pending", "failed"}:
        raise ValueError("Search is pending/failed; retry before scoring: " + cid)
    passages = entry.get("passages")
    attempts = entry.get("searches")
    if not isinstance(passages, list) or not isinstance(attempts, list):
        raise ValueError("passages and searches must be arrays")
    _validate_searches(status, attempts)
    _validate_passages(status, passages, entry)
    reviews = entry.get('reviewed_sources', [])
    if not isinstance(reviews, list):
        raise ValueError('reviewed_sources must be an array')
    attempt_queries = {a['query'] for a in attempts}
    passage_urls = {url_key(p['url']) for p in passages}
    for review in reviews:
        _validate_source_review(review, attempt_queries, passage_urls)
    found[cid] = entry


def validate_evidence(plan, evidence, *, ready=False):
    check_plan(plan)
    if evidence.get("schema_version") != 1 or evidence.get("plan_id") != plan["plan_id"]:
        raise ValueError("Evidence belongs to a different plan")
    expected = {task["claim_id"] for task in plan["tasks"]}
    entries = evidence.get("claims")
    if not isinstance(entries, list):
        raise ValueError("claims must be an array")
    found = {}
    for entry in entries:
        _validate_claim_entry(entry, expected, found, ready)
    if set(found) != expected:
        raise ValueError("Evidence must include every claim exactly once")
    return found


class AgentRetriever:
    name = "agent_evidence_v1"
    available = True
    reproducible = True  # Retrieval replay only, not model verdict determinism.
    handles_declared_urls = True  # Host must open those URLs; never implicit fetch.

    def __init__(self, plan, evidence):
        self.entries = validate_evidence(plan, evidence, ready=True)
        self.evidence_id = digest(evidence)

    def search(self, query, k=4):
        raise RuntimeError("Use claim-bound retrieve(); unbound searches are unsupported")

    def retrieve(self, claim, k=3, provider=None):
        from l2.fidelity.retrieval import Passage, _store_ranking
        from l2.fidelity.evidence_rank import rerank
        entry = self.entries[claim_id(claim)]
        declared = {url_key(url): url for url in claim.cited_urls
                    if urlsplit(url).scheme in {"http", "https"}}
        passages = []
        for item in entry["passages"]:
            cited = declared.get(url_key(item["url"]), "")
            passages.append(Passage(
                text=item["text"], source=item["source"], url=item["url"],
                locator=item["locator"], retrieved_at=item["retrieved_at"],
                evidence_origin="declared_url" if cited else "agent_search",
                declared_url=cited))
        ranked, info = rerank(claim, passages, k)
        _store_ranking(claim, info)
        claim.retrieval_trace["agent_search"] = {
            "status": entry["status"], "searches": entry["searches"],
            "evidence_id": self.evidence_id,
            "reviewed_sources": entry.get("reviewed_sources", []),
        }
        claim.search_rounds = len(entry["searches"])
        claim.urls_fetched = list(dict.fromkeys(p.url for p in passages))
        return ranked

    def to_dict(self):
        return {"name": self.name, "available": True, "reproducible": True,
                "evidence_id": self.evidence_id, "implicit_web_fetch": False,
                "task_pool": False}


def connect(engine):
    engine = Path(engine).expanduser().resolve()
    if not (engine / "core/case/conf.py").is_file():
        raise ValueError("Engine not found: " + str(engine))
    sys.path.insert(0, str(engine))
    from core.case.conf import bootstrap
    bootstrap()
    # Existing model assets and native renderer paths are relative to this root.
    os.chdir(engine)
    return engine


def fingerprint(engine, traj, conf):
    from core.metric_utils import source_files, attachment_files, last_pptx, request_text
    from core.case.trajectory import sha256_file
    files = [last_pptx(traj), *source_files(traj), *attachment_files(traj)]
    inputs = [{"path": str(Path(p).resolve()), "sha256": sha256_file(Path(p))}
              for p in files if p is not None]
    source_hash = hashlib.sha256()
    for folder in ("core", "configs", "l1", "l2", "l3"):
        for path in sorted((engine / folder).rglob("*")):
            if path.is_file() and path.suffix in {".py", ".json", ".yaml", ".yml"}:
                source_hash.update(str(path.relative_to(engine)).encode())
                source_hash.update(path.read_bytes())
    # Record only a digest of configuration, never credential values.
    overrides = {key: value for key, value in os.environ.items()
                 if key.startswith("PPT_EVAL_") and not any(
                     secret in key for secret in ("KEY", "TOKEN", "SEC", "PASSWORD"))}
    return {"inputs": inputs, "request_sha256": digest(request_text(traj)),
            "engine_sha256": source_hash.hexdigest(),
            "config_sha256": digest(conf), "overrides_sha256": digest(overrides)}


def export_plan(engine, case, out):
    from core.case.conf import load_output
    from core.case.trajectory import load_case
    from core.metric_utils import prepare
    from core.pipeline import workspace
    from l2.fidelity.external import external_trigger, extract_claims, ExternalResult
    from l2.fidelity.query_plan import plan_queries
    traj, conf = load_case(case), load_output()
    ctx = prepare(traj, conf)
    if ctx.state is None:
        raise ValueError("Preparation/L0 failed; check PPTX and renderer")
    reasons, citations = external_trigger(ctx.request.request_text, ctx.state)
    result = ExternalResult()
    claims = []
    if reasons:
        provider = ctx.space.provider(ctx.request.l2b_model or ctx.request.l2c_vision_model,
                                      workspace.TEXT_LLM)
        claims = extract_claims(ctx.state, provider, citations, result,
                                citation_only=reasons == ["deck_cites_external_source"])
        if result.errors:
            raise ValueError("Claim extraction incomplete: " + "; ".join(result.errors))
    tasks = []
    for claim in claims:
        tasks.append({"claim_id": claim_id(claim), "claim": dataclasses.asdict(claim),
                      "suggested_queries": plan_queries(claim, claim.structured,
                                                        claim.queries, cap=6)})
    plan = {"schema_version": 1, "bridge_version": VERSION, "case": str(case),
            "fingerprint": fingerprint(engine, traj, conf), "trigger": reasons,
            "extraction": {key: getattr(result, key) for key in (
                "extraction_batches", "extraction_batches_completed", "entity_resolution")},
            "tasks": tasks}
    plan["plan_id"] = plan_hash(plan)
    write_new(out / "search-plan.json", plan)
    write_new(out / "evidence.json", {
        "schema_version": 1, "plan_id": plan["plan_id"],
        "claims": [{"claim_id": task["claim_id"], "status": "pending",
                    "searches": [], "passages": []} for task in tasks]})
    return {"plan": str(out / "search-plan.json"), "evidence": str(out / "evidence.json"),
            "claims": len(tasks), "external_applicable": bool(reasons)}


@contextlib.contextmanager
def evidence_bridge(plan, evidence):
    from l2 import fidelity as l2_fidelity
    from l2.fidelity import external, task_pool
    retriever = AgentRetriever(plan, evidence)

    def replay(state, provider, citations, result, **kwargs):
        for key, value in plan["extraction"].items():
            setattr(result, key, copy.deepcopy(value))
        claims = [external.ExternalClaim(**copy.deepcopy(task["claim"]))
                  for task in plan["tasks"]]
        if [claim_id(c) for c in claims] != [task["claim_id"] for task in plan["tasks"]]:
            raise ValueError("Claim identity mismatch")
        return claims

    with patch.object(l2_fidelity, "build_retriever", lambda *a, **kw: retriever), \
         patch.object(external, "extract_claims", replay), \
         patch.object(task_pool, "open_task_pool", lambda: None):
        yield retriever


def score(engine, case, plan_path, evidence_path, out):
    from core.case.conf import load_output
    from core.case.trajectory import load_case
    from core.case.ppt_eval import evaluate_trajectory, write_kernel_report
    plan, evidence = read(plan_path), read(evidence_path)
    validate_evidence(plan, evidence, ready=True)
    traj, conf = load_case(case), load_output()
    if fingerprint(engine, traj, conf) != plan["fingerprint"]:
        raise ValueError("Case/code/config changed since export; export a new plan")
    if out.exists():
        raise ValueError("Report directory already exists; choose a fresh output")
    with evidence_bridge(plan, evidence) as retriever:
        # Full pipeline bypasses metric score caches. Provider caches key on prompts.
        result = evaluate_trajectory(traj, conf)
        result["agent_search_bridge"] = {
            "version": VERSION, "plan_id": plan["plan_id"], **retriever.to_dict()}
    paths = write_kernel_report(result, out)
    write_new(out / "search-plan.json", plan)
    write_new(out / "evidence.json", evidence)
    return {"report": paths, "score": result.get("score"),
            "note": "Inspect measurement status; unavailable layers are not passes."}


def l13(case, out):
    from core.case.conf import load_output
    from core.case.trajectory import load_case
    from core.case.ppt_eval import evaluate_trajectory, write_kernel_report
    from core.pipeline import stages
    if out.exists():
        raise ValueError("Report directory already exists")
    with patch.object(stages, "run_l2", lambda *a, **kw: None):
        result = evaluate_trajectory(load_case(case), load_output())
    result["agent_search_bridge"] = {"version": VERSION, "mode": "l13_only",
                                      "full_score_comparable": False}
    return {"report": write_kernel_report(result, out),
            "note": "L2 omitted; do not compare this partial total with full scores."}


def doctor(engine):
    from core.case.conf import load_output
    from l2.fidelity.external import ExternalClaim
    from l2.fidelity.query_plan import plan_queries
    from l2.fidelity.retrieval import Passage
    import inspect
    import shutil
    load_output()
    return {"engine": str(engine), "python": sys.version.split()[0], "bridge": VERSION,
            "claim_fields": len(dataclasses.fields(ExternalClaim)),
            "passage_fields": len(dataclasses.fields(Passage)),
            "query_signature": str(inspect.signature(plan_queries)),
            "renderer_binary_present": bool(
                os.environ.get("PPT_EVAL_LIBREOFFICE")
                or shutil.which("soffice") or shutil.which("libreoffice")
            ),
            "model_credentials_present": bool(os.environ.get("PPT_EVAL_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
                or os.environ.get("PPT_EVAL_GEMINI_API_KEY")),
            "note": "Import/config check only; does not probe renderer or call a model."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default=os.environ.get("OFFICE_EVAL_ENGINE", DEFAULT_ENGINE))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    for name in ("export", "score", "l13"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--case", required=True, type=Path)
        cmd.add_argument("--out", required=True, type=Path)
        if name == "score":
            cmd.add_argument("--plan", required=True, type=Path)
            cmd.add_argument("--evidence", required=True, type=Path)
    cmd = sub.add_parser("validate")
    cmd.add_argument("--plan", required=True, type=Path)
    cmd.add_argument("--evidence", required=True, type=Path)
    cmd.add_argument("--ready", action="store_true")
    args = parser.parse_args()
    # Resolve paths before changing cwd to the engine root.
    for name in ("case", "out", "plan", "evidence"):
        if hasattr(args, name):
            setattr(args, name, getattr(args, name).expanduser().resolve())
    try:
        with contextlib.redirect_stdout(sys.stderr):
            if args.command == "validate":
                entries = validate_evidence(read(args.plan), read(args.evidence), ready=args.ready)
                result = {"valid": True, "ready_required": args.ready, "claims": len(entries)}
            else:
                engine = connect(args.engine)
                if args.command == "doctor":
                    result = doctor(engine)
                elif args.command == "export":
                    if args.out.exists():
                        raise ValueError("Export directory exists; use a fresh directory")
                    result = export_plan(engine, args.case, args.out)
                elif args.command == "score":
                    result = score(engine, args.case, args.plan, args.evidence, args.out)
                else:
                    result = l13(args.case, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except (ValueError, OSError, KeyError, ImportError, TypeError, AttributeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
