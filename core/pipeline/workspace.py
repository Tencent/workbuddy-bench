"""Per-deck cache layout and model-provider construction.

Two rules were previously expressed only as repeated `os.path.join` calls inside
`evaluate()`, where getting one wrong is silent and costly:

1. Every artefact lives under a directory keyed by the deck's own hash. Writing
   renders into a flat shared bucket makes every deck in a batch reuse the first
   one's images, which hands them all the same aesthetic score instead of failing
   visibly.
2. Exactly one call is deck-independent - L2c's requirement extraction reads the
   brief, not the deck - and that one is allowed into a cross-deck bucket. That
   is what lets two decks answering the same brief be compared at all: they face
   an identical requirement list.

Naming the buckets here keeps those two rules in one readable place.
"""

from __future__ import annotations

import os

#: Cache bucket names. Distinct buckets keep one layer's cached replies from
#: satisfying another layer's differently-shaped request.
RENDERS = "renders"
METRICS = "metrics"
L1_JUDGE = "l1_judge"
TEXT_LLM = "llm"
VISION_LLM = "vlm"
WHITESPACE_LLM = "whitespace_vlm"
ALIGNMENT_LLM = "alignment_vlm"
#: The one deck-independent bucket, valid only under a shared cache root.
L2C_REQUIREMENTS = "l2c_requirements"


class Workspace:
    """Resolves cache paths and builds providers for one deck."""

    def __init__(self, deck_path: str, cache_dir: str | None = None,
                 shared_cache_dir: str | None = None):
        from ..extract.cache import cache_dir_for

        self.deck_path = deck_path
        self.shared_cache_dir = shared_cache_dir
        self.root = cache_dir_for(deck_path, cache_dir)

    def path(self, *parts: str) -> str:
        """A path inside this deck's cache directory."""
        return os.path.join(self.root, *parts)

    def provider(self, model: str | None, bucket: str):
        """A caching model provider for one layer of this deck."""
        from ..providers import build_provider

        return build_provider(model, cache_dir=self.path(bucket))

    def shared_provider(self, model: str | None, bucket: str,
                        fallback_bucket: str):
        """A provider whose cache is shared across decks when one was given.

        Only correct for calls whose result does not depend on the deck. With no
        shared root configured this degrades to the per-deck bucket, which is
        still correct - just not shared.
        """
        from ..providers import build_provider

        if self.shared_cache_dir:
            return build_provider(
                model, cache_dir=os.path.join(self.shared_cache_dir, bucket))
        return build_provider(model, cache_dir=self.path(fallback_bucket))
