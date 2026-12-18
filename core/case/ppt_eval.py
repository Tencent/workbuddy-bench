"""Write reports using the same render cache as the layer runners."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.case.conf import bootstrap
from core.metric_utils import eval_kwargs, last_pptx

bootstrap()


def evaluate_trajectory(traj: dict[str, Any], conf: dict[str, Any], *, cache_dir: Path | None = None) -> dict[str, Any]:
    item = last_pptx(traj)
    if item is None:
        raise FileNotFoundError("trajectory has no pptx deliverable")

    from core.pipeline import evaluate

    kwargs = eval_kwargs(traj, conf)
    if cache_dir is not None:
        kwargs["cache_dir"] = str(cache_dir)
    return evaluate(str(item.resolve()), **kwargs)


def write_reports(result: dict[str, Any], out_dir: Path, *, lang: str = "en") -> dict[str, str]:
    from core.report import render_html, render_scorecard

    slides = (result.get("artifacts") or {}).get("slide_images") or []
    html_path = out_dir / "deck.report.html"
    md_path = out_dir / "deck.scorecard.md"
    html_path.write_text(render_html(result, slide_images=slides, lang=lang), encoding="utf-8")
    md_path.write_text(render_scorecard(result, lang=lang), encoding="utf-8")
    return {"html": str(html_path), "scorecard": str(md_path)}


def write_kernel_report(result: dict[str, Any], out_dir: Path, *, lang: str = "en") -> dict[str, str]:
    """Write the kernel report files using the original output names."""
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "deck.result.json"
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    return {"result": str(result_path), **write_reports(result, out_dir, lang=lang)}
