"""L0 executability gate.

The whole point of this layer is to separate "the agent failed" from "our
infrastructure failed" on day one. If that boundary is not drawn up front every
downstream score is polluted and it cannot be fixed after the fact:
  * agent_error   -> terminal, score 0, do not retry
  * harness_error -> does not touch the agent's score, retry then drop the sample

Execution rate is reported as a first-class metric and never folded into any
score, because comparing design quality across agents that cannot even produce
an openable file is meaningless.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass, field
from typing import Any

AGENT_ERROR = "agent_error"
HARNESS_ERROR = "harness_error"

REQUIRED_OPC_ENTRIES = ("[Content_Types].xml",)


@dataclass
class L0Result:
    passed: bool
    error_class: str | None = None       # agent_error | harness_error | None
    reason: str | None = None
    checks: list[dict] = field(default_factory=list)
    slide_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "l0_passed": self.passed,
            "error_class": self.error_class,
            "reason": self.reason,
            "checks": self.checks,
            "slide_count": self.slide_count,
        }


def _ok(checks, name, detail=None):
    checks.append({"check": name, "passed": True, "detail": detail})


def _fail(checks, name, detail):
    checks.append({"check": name, "passed": False, "detail": detail})


def run_l0(pptx_path: str, adapter_status: str | None = None) -> L0Result:
    """Gate a candidate deck.

    `adapter_status` is whatever the producing side reported. It is the only
    reliable way to tell "the agent crashed" from "the sandbox OOMed", so when it
    says harness we believe it even if the file is simply absent.
    """
    checks: list[dict] = []

    if adapter_status == HARNESS_ERROR:
        _fail(checks, "adapter_status", "producer reported harness_error")
        return L0Result(False, HARNESS_ERROR, "producer reported harness_error", checks)

    if not os.path.exists(pptx_path):
        _fail(checks, "file_exists", f"missing: {pptx_path}")
        return L0Result(False, AGENT_ERROR, "output.pptx does not exist", checks)
    _ok(checks, "file_exists", pptx_path)

    size = os.path.getsize(pptx_path)
    if size == 0:
        _fail(checks, "file_non_empty", "0 bytes")
        return L0Result(False, AGENT_ERROR, "output.pptx is empty", checks)
    _ok(checks, "file_non_empty", f"{size} bytes")

    try:
        with zipfile.ZipFile(pptx_path) as zf:
            bad = zf.testzip()
            if bad is not None:
                _fail(checks, "zip_integrity", f"corrupt entry: {bad}")
                return L0Result(False, AGENT_ERROR, f"corrupt zip entry {bad}", checks)
            names = set(zf.namelist())
        missing = [e for e in REQUIRED_OPC_ENTRIES if e not in names]
        if missing:
            _fail(checks, "opc_structure", f"missing {missing}")
            return L0Result(False, AGENT_ERROR, f"not a valid OPC package: missing {missing}", checks)
        _ok(checks, "zip_integrity")
        _ok(checks, "opc_structure", f"{len(names)} parts")
    except zipfile.BadZipFile as exc:
        _fail(checks, "zip_integrity", str(exc))
        return L0Result(False, AGENT_ERROR, f"not a zip: {exc}", checks)
    except OSError as exc:
        # Unreadable file is our problem, not the agent's.
        _fail(checks, "zip_integrity", str(exc))
        return L0Result(False, HARNESS_ERROR, f"cannot read file: {exc}", checks)

    try:
        from pptx import Presentation

        prs = Presentation(pptx_path)
        slide_count = len(prs.slides)
    except (
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        RuntimeError,
        ArithmeticError,
        ImportError,
        SyntaxError,
        zipfile.BadZipFile,
    ) as exc:
        _fail(checks, "parseable", f"{type(exc).__name__}: {exc}")
        return L0Result(False, AGENT_ERROR, f"python-pptx cannot open it: {exc}", checks)
    _ok(checks, "parseable", "python-pptx opened the package")

    if slide_count <= 0:
        _fail(checks, "slide_count_positive", "0 slides")
        return L0Result(False, AGENT_ERROR, "deck has no slides", checks, 0)
    _ok(checks, "slide_count_positive", f"{slide_count} slides")

    return L0Result(True, None, None, checks, slide_count)


def classify_render_failure(render_meta: dict) -> str | None:
    """Rendering failures are harness problems unless the deck itself is malformed.

    Returning None means "degrade this run, do not blame the agent" - which is
    the right default, because a renderer failing to draw something is far more
    often our environment than the agent's output.

    When the renderer runs as an external service rather than a local binary,
    a missing runtime counts as an environment gap and degrades, while a
    reachable service that fails to open the deck or stops listening is
    reported as a harness error so a batch fails visibly instead of scoring
    every deck from estimates.
    """
    if not render_meta or not render_meta.get("error"):
        return None
    err = str(render_meta["error"]).lower()
    if "node not found" in err or "sidecar missing" in err:
        return None  # environment gap, mark degraded
    for signal in ("timed out", "timeout", "econnrefused", "connect",
                   "keyframe", "presentation is not open", "never became open",
                   "cannot be patched", "artefacts are incomplete",
                   "produced no result"):
        if signal in err:
            return HARNESS_ERROR
    return None
