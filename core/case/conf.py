"""Load required configuration without silently defaulting scoring parameters."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

OUTPUT_REQUIRED = (
    "work_root",
    "l2_model",
    "l2c_vision_model",
    "l3_vlm_model",
    "l3_rubric",
    "l3_runs",
    "l3_validated",
    "profile",
)

# Per-run model overrides. Model names are part of every score cache key, so an
# override never replays scores produced by a different model.
MODEL_ENV = {
    "l2_model": "PPT_EVAL_L2_MODEL",
    "l2c_vision_model": "PPT_EVAL_L2C_VISION_MODEL",
    "l3_vlm_model": "PPT_EVAL_L3_VLM_MODEL",
}


def bootstrap() -> Path:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    return ROOT


def resolve_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _require(data: dict[str, Any], keys: tuple[str, ...], path: Path) -> dict[str, Any]:
    missing = [k for k in keys if k not in data]
    if missing:
        raise KeyError(f"{path} missing keys: {missing}")
    return data


def load_json(path: Path, required: tuple[str, ...]) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"conf not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"{path} must be a JSON object")
    return _require(data, required, path)


def load_output(path: Path | None = None) -> dict[str, Any]:
    bootstrap()
    conf_path = Path(path) if path else ROOT / "configs" / "output.json"
    conf = load_json(conf_path, OUTPUT_REQUIRED)
    for key, env in MODEL_ENV.items():
        value = (os.environ.get(env) or "").strip()
        if value:
            conf[key] = value
    env_profile = (os.environ.get("PPT_EVAL_PROFILE") or "").strip()
    if env_profile:
        conf["profile"] = env_profile
    return conf


def work_root(conf: dict[str, Any]) -> Path:
    return resolve_path(
        os.environ.get("PPT_EVAL_WORK_ROOT") or conf["work_root"])
