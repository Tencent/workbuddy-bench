#!/usr/bin/env python3
"""Run the requested metrics or derive all scores and the HTML report from a single evaluation."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.case.conf import bootstrap, load_output, work_root
from core.case.ppt_eval import evaluate_trajectory, write_kernel_report
from core.case.trajectory import _jsonable, load_case
from core.case.result import complete, invalid
from core.metrics import REGISTRY, load_metric
from core.metric_utils import LAYER, cid_of, last_pptx, score_key, write_score

bootstrap()


def metrics_from_result(result: dict, wanted: list[str], traj: dict, conf: dict) -> dict:
    """Derive layer metrics from one result so a report never triggers a second model review."""
    from core.l0_exec.gate import HARNESS_ERROR

    l0 = result.get("l0") or {}
    components = (result.get("score") or {}).get("components") or {}
    deck = last_pptx(traj)
    out: dict = {}
    for name in wanted:
        layer = LAYER[name]
        if not l0.get("l0_passed", True):
            if l0.get("error_class") == HARNESS_ERROR:
                value = invalid(reason=l0.get("reason") or "l0_harness",
                                error_class=l0.get("error_class"), layer=layer)
            else:
                value = complete(0.0, reason=l0.get("reason") or "l0_failed",
                                 error_class=l0.get("error_class"), layer=layer)
        elif components.get(layer) is None:
            value = invalid(reason=f"{layer}_unmeasured", layer=layer)
        else:
            value = complete(round(float(components[layer]), 4), layer=layer,
                             source="pipeline.evaluate")
        out[name] = write_score(conf, name, score_key(name, traj, conf, deck), value)
    return out


def main(argv: list[str] | None = None, *, l1_details: Path | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Run evaluate() once and take every layer score from it; "
                    "--no-report runs each output metric independently"
    )
    p.add_argument("case", type=Path, help="会话包目录")
    p.add_argument("--lang", choices=("en", "zh"), default="en", help="Report language (default: en)")
    p.add_argument(
        "--no-report",
        action="store_true",
        help="不写 HTML/result.json。连复合总分一起没有，只剩四个分量",
    )
    p.add_argument(
        "--report-dir",
        type=Path,
        default=None,
        help="报告目录，默认 work/report/<cid>",
    )
    p.add_argument(
        "--metrics",
        default=None,
        help=(
            f"逗号分隔的 metric 子集，默认全跑。可选: {','.join(REGISTRY)}。"
            "HTML 报告走的是完整 evaluate()，想真正只跑便宜的层要配 --no-report"
        ),
    )
    args = p.parse_args(argv)
    if args.metrics:
        wanted = [n.strip() for n in args.metrics.split(",") if n.strip()]
        unknown = [n for n in wanted if n not in REGISTRY]
        if unknown:
            print(f"unknown metric {unknown}; known: {list(REGISTRY)}", file=sys.stderr)
            return 2
    else:
        wanted = list(REGISTRY)
    for name in wanted:
        try:
            load_metric(name)
        except ImportError:
            print(f"unknown metric {name!r}", file=sys.stderr)
            return 2

    traj = load_case(args.case)
    cid = cid_of(traj)
    conf = load_output()
    if l1_details is not None:
        conf["l1_details"] = l1_details
    report_dir = Path(args.report_dir) if args.report_dir else work_root(conf) / "report" / cid
    out: dict = {
        "case": str(Path(args.case).resolve()),
        "cid": cid,
        "metrics": {},
    }

    captured = sys.stdout
    sys.stdout = sys.stderr
    try:
        if args.no_report or last_pptx(traj) is None:
            for name in wanted:
                fn = load_metric(name)
                out["metrics"][name] = fn(traj, conf)
        if not args.no_report:
            result = evaluate_trajectory(traj, conf)
            out["metrics"] = metrics_from_result(result, wanted, traj, conf)
            out["report"] = write_kernel_report(result, report_dir, lang=args.lang)
            score = result.get("score") or {}
            out["total"] = {
                key: score.get(key)
                for key in (
                    "total_100",
                    "grade",
                    "measurement_status",
                    "profile_id",
                    "deterministic_100",
                    "quality_100",
                    "csr",
                    "passed",
                )
            }
    finally:
        sys.stdout = captured

    json.dump(_jsonable(out), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
