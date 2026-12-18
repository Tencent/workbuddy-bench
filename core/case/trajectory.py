"""Read prepared evaluation case directories."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _list_files(slot_dir: Path) -> list[Path]:
    if not slot_dir.is_dir():
        return []
    return sorted(p for p in slot_dir.iterdir() if p.is_file() and not p.name.startswith("."))


def is_case_dir(path: Path) -> bool:
    path = Path(path)
    return (path / "manifest.json").is_file() and (path / "turns").is_dir()


def load_case(case_dir: Path) -> dict[str, Any]:
    """Load a case and record missing inputs without inventing replacements."""
    case_dir = Path(case_dir).resolve()
    if not is_case_dir(case_dir):
        raise FileNotFoundError(f"not a case pack: {case_dir}")
    manifest = json.loads((case_dir / "manifest.json").read_text(encoding="utf-8"))
    meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
    turns = []
    turns_root = case_dir / "turns"
    for td in sorted(p for p in turns_root.iterdir() if p.is_dir()):
        steps_path = td / "steps.json"
        steps = json.loads(steps_path.read_text(encoding="utf-8")) if steps_path.is_file() else []
        request_path = td / "request.txt"
        request = request_path.read_text(encoding="utf-8") if request_path.is_file() else ""
        turns.append(
            {
                "id": td.name,
                "dir": str(td),
                "request": request,
                "steps": steps,
                "attachments": [str(p) for p in _list_files(td / "attachments")],
                "sources": [str(p) for p in _list_files(td / "sources")],
                "references": [str(p) for p in _list_files(td / "references")],
                "deliverables": [str(p) for p in _list_files(td / "deliverables")],
            }
        )
    return {
        "dir": str(case_dir),
        "manifest": manifest,
        "meta": meta,
        "turns": turns,
    }


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj
