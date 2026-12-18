"""Accumulate reusable L2d evidence per task."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from .retrieval import BM25_B, BM25_K1, tokenize

MIN_BODY_CHARS = 80
ENV_PATH = "PPT_EVAL_TASK_POOL"
_OFF = {"0", "off", "false", "no", "none"}


def pool_path() -> Path | None:
    raw = os.environ.get(ENV_PATH, "").strip()
    if raw.lower() in _OFF:
        return None
    if raw:
        return Path(raw)
    try:
        from core.case.conf import ROOT
        base = ROOT / "work" / "cache"
    except (ImportError, ModuleNotFoundError, AttributeError, TypeError):
        base = Path("work") / "cache"
    return base / "l2d-task-pool.sqlite3"


def open_task_pool() -> "TaskEvidencePool | None":
    path = pool_path()
    if path is None:
        return None
    return TaskEvidencePool(path)


def settled_without_web(claim: object) -> bool:
    """Identify claims that do not need external retrieval."""
    trace = getattr(claim, "retrieval_trace", None) or {}
    if (trace.get("declared_url") or {}).get("matched"):
        return True
    return getattr(claim, "verdict", None) == "support"


def release_for_web(claim: object) -> None:
    """Select claims that still require external evidence."""
    claim._task_pool_prior = {  # type: ignore[attr-defined]
        "verdict": getattr(claim, "verdict", None),
        "reason": getattr(claim, "reason", ""),
        "miss_reason": getattr(claim, "miss_reason", ""),
    }
    claim.passages = []
    claim.verdict = None
    claim.evidence = ""
    claim.reason = ""
    claim.miss_reason = ""
    claim.confidence = None
    claim.numeric_check = []
    claim.judgment_trace = {}
    claim.search_rounds = 0
    claim.urls_fetched = []
    claim.retrieval_trace = {}


class _Index:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.tokens = [tokenize(d["title"] + "\n" + d["body"]) for d in docs]
        self.counts = []
        df: dict[str, int] = {}
        lengths = []
        for tokens in self.tokens:
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.counts.append(counts)
            lengths.append(sum(counts.values()) or 1)
            for token in counts:
                df[token] = df.get(token, 0) + 1
        self.lengths = lengths
        self.df = df
        self.avg = (sum(lengths) / len(lengths)) if lengths else 1.0

    def query(self, query: str, n: int) -> list[dict]:
        terms = set(tokenize(query))
        if not terms or not self.docs:
            return []
        total = len(self.docs)
        scored: list[tuple[float, int]] = []
        for index, counts in enumerate(self.counts):
            score = 0.0
            length = self.lengths[index]
            for term in terms:
                freq = counts.get(term, 0)
                if not freq:
                    continue
                doc_freq = self.df.get(term, 0)
                idf = math.log(1.0 + (total - doc_freq + 0.5) / (doc_freq + 0.5))
                denom = freq + BM25_K1 * (1.0 - BM25_B + BM25_B * length / self.avg)
                score += idf * freq * (BM25_K1 + 1.0) / denom
            if score > 0:
                scored.append((score, index))
        scored.sort(key=lambda item: (-item[0], item[1]))
        hits = []
        for score, index in scored[:max(1, n)]:
            doc = self.docs[index]
            hits.append({
                "url": doc["url"],
                "title": doc["title"],
                "content": doc["body"][:300],
                "raw_content": doc["body"],
                "score": round(score, 4),
            })
        return hits


class TaskEvidencePool:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS documents (
                task_id TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (task_id, url)
            )""")
        self._db.commit()
        self._indexes: dict[str, _Index] = {}

    def count(self, task_id: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM documents WHERE task_id=?", (task_id,)).fetchone()
        return int(row[0]) if row else 0

    def search(self, task_id: str, query: str, n: int) -> list[dict]:
        with self._lock:
            index = self._indexes.get(task_id)
            if index is None:
                rows = self._db.execute(
                    "SELECT url, title, body FROM documents WHERE task_id=?",
                    (task_id,)).fetchall()
                index = _Index([
                    {"url": url, "title": title, "body": body}
                    for url, title, body in rows])
                self._indexes[task_id] = index
        return index.query(query, n)

    def retriever(self, task_id: str, cache_dir: str | None):
        """Use cached text for local search while preserving passage ranking and source URLs."""
        from .web_evidence import WebEvidenceRetriever

        def search(query: str, n: int) -> list[dict]:
            return self.search(task_id, query, n)

        return WebEvidenceRetriever(
            api_key="", cache_dir=cache_dir, search_fn=search, name="taskpool")

    def ingest_cache(self, task_id: str, cache_dir: str | None) -> int:
        """Import retrieved evidence into the task pool."""
        if not cache_dir or not task_id:
            return 0
        root = Path(cache_dir)
        docs: list[tuple[str, str, str]] = []
        search_dir = root / "search"
        if search_dir.is_dir():
            for path in search_dir.glob("*.json"):
                try:
                    hits = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(hits, list):
                    continue
                for hit in hits:
                    if not isinstance(hit, dict):
                        continue
                    docs.append((
                        str(hit.get("url") or ""),
                        str(hit.get("title") or ""),
                        str(hit.get("raw_content") or "")))
        document_dir = root / "document"
        if document_dir.is_dir():
            for path in document_dir.glob("*.json"):
                try:
                    doc = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(doc, dict):
                    continue
                docs.append((
                    str(doc.get("final_url") or ""),
                    str(doc.get("title") or ""),
                    str(doc.get("body") or "")))
        return self._upsert_many(task_id, docs)

    def _upsert_many(self, task_id: str, docs: list[tuple[str, str, str]]) -> int:
        changed = 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            for url, title, body in docs:
                body = body.strip()
                url = url.strip()
                if not url or len(body) < MIN_BODY_CHARS:
                    continue
                row = self._db.execute(
                    "SELECT length(body) FROM documents WHERE task_id=? AND url=?",
                    (task_id, url)).fetchone()
                if row is not None and int(row[0]) >= len(body):
                    continue
                self._db.execute(
                    """INSERT INTO documents (task_id, url, title, body, updated_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(task_id, url) DO UPDATE SET
                         title=excluded.title,
                         body=excluded.body,
                         updated_at=excluded.updated_at""",
                    (task_id, url, title.strip()[:300], body, now))
                changed += 1
            if changed:
                self._db.commit()
                self._indexes.pop(task_id, None)
        return changed
