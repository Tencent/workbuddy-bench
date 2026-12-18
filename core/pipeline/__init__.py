"""Deck evaluation pipeline: L0 -> extract -> L1 -> whitespace -> L2 -> L3 -> score.

`evaluate()` is the programmatic entry point; the CLI is one caller of it. It
lived inside `cli.py` and had grown to interleave four separate jobs - argument
reconciliation, cache-path construction, provider wiring and the layer order
itself. They are now `request.py`, `workspace.py`, `stages.py` and `run.py`.
"""

from __future__ import annotations

from .request import EvalRequest
from .run import evaluate
from .stages import Capabilities, L1Outcome
from .workspace import Workspace

__all__ = ["Capabilities", "EvalRequest", "L1Outcome", "Workspace", "evaluate"]
