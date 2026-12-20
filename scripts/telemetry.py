"""Local, per-attempt research metrics. Never store prompts, transcripts or raw queries."""

import argparse
import hashlib
import json
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

FILENAME = "research-metrics.jsonl"
TOKENS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)
_session = ContextVar("screening_session", default=None)
_attempt = ContextVar("screening_attempt", default=None)
_urls = ContextVar("observed_urls", default=None)
_lock = threading.Lock()


@contextmanager
def session(
    path,
    market,
    mode,
    *,
    folder,
    batch_id=None,
    discovery_id=None,
    job_id=None,
    idea_path=None,
    opportunity_path=None,
):
    """Wrap one dispatch inside its worker thread. Count retries separately for each stage."""
    if folder is None:
        yield
        return
    meta = {
        "session_id": uuid4().hex,
        "batch_id": batch_id,
        "path": path,
        "market": market,
        "idea_path": idea_path,
        "opportunity_path": opportunity_path,
        "mode": mode,
    }
    if discovery_id is not None:
        meta.update(discovery_id=discovery_id, job_id=job_id)
    token = _session.set((folder, meta, Counter()))
    try:
        yield
    finally:
        _session.reset(token)


def _failure(exc):
    # Match fixed categories only. Exception strings can include arbitrary CLI output.
    if isinstance(exc, KeyboardInterrupt):
        return "cancelled"
    text = str(exc).casefold()
    for word, label in (
        ("cancel", "cancelled"),
        ("timed out", "timeout"),
        ("usage limit", "quota"),
        ("authentication", "authentication"),
        ("connection", "connection"),
        ("search", "search"),
        ("source", "sources"),
        ("mise", "installation"),
        ("summary", "summary"),
        ("schema", "schema"),
        ("evidence family", "family"),
        ("evidence date", "date_or_content"),
        ("evidence url", "url"),
        ("evidence reference", "reference"),
        ("evidence", "evidence"),
        ("member of a grouped", "member_ids"),
        ("invalid answer.", "contract"),
        ("economic", "economics"),
        ("income", "economics"),
        ("score", "score"),
        ("json", "json"),
    ):
        if word in text:
            return label
    return "failed"


def _write(folder, row):
    # A missing log or a full disk must never change a score or mask a worker error.
    with suppress(OSError, ValueError, TypeError):
        target = Path(folder) / FILENAME
        row["domains"] = sorted(row["domains"])
        line = (json.dumps(row, separators=(",", ":")) + "\n").encode()
        with _lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("ab") as out:
                out.write(line)


@contextmanager
def attempt(stage):
    """Include CLI startup, generation and validation. Retry backoff is outside this timer."""
    if _session.get() is None:
        yield
        return
    folder, meta, counts = _session.get()
    counts[stage] += 1
    row = {
        **meta,
        "stage": stage,
        "attempt": counts[stage],
        "started": datetime.now(UTC).isoformat(),
        "usage": {},
        "actions": Counter(),
        "query_hashes": [],
        "domains": set(),
        "outcome": "ok",
    }
    token = _attempt.set(row)
    urls_token = _urls.set(set())
    start = time.monotonic()
    try:
        yield
    except BaseException as exc:
        row["outcome"] = _failure(exc)
        raise
    finally:
        _urls.reset(urls_token)
        _attempt.reset(token)
        row["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        _write(folder, row)


def record_prompt(prompt):
    if row := _attempt.get():
        row["prompt_chars"] = len(prompt)


def record_search_budget(queries):
    if row := _attempt.get():
        row["query_budget"] = queries


def record_usage(usage):
    row = _attempt.get()
    if row and isinstance(usage, dict):
        row["usage"] = {k: usage[k] for k in TOKENS if type(usage.get(k)) is int and usage[k] >= 0}


def observed_urls():
    """Exact search result URLs for in-memory checks, discarded after this attempt."""
    return set(_urls.get() or ())


def _domain(row, url, *, result=False):
    if isinstance(url, str):
        with suppress(ValueError):
            parts = urlsplit(url)
            if parts.scheme in ("http", "https") and parts.hostname:
                row["domains"].add(parts.hostname)
                if result:
                    _urls.get().add(url)


def record_web_action(item, is_search):
    """Called once per completed web item. Returned domains need not have been visited."""
    row = _attempt.get()
    if not row:
        return
    action = item.get("action") if isinstance(item.get("action"), dict) else {}
    kind = str(action.get("type", "")).lower().replace("_", "")
    category = "search" if is_search else {"openpage": "open", "findinpage": "find"}.get(kind, "other")
    row["actions"][category] += 1
    if category == "search":
        queries = action.get("queries")
        if not isinstance(queries, list) or not queries:
            queries = [action.get("query") or item.get("query")]
        for query in queries:
            if isinstance(query, str) and query.strip():
                normalized = " ".join(query.casefold().split()).encode("utf-8", errors="replace")
                row["query_hashes"].append(hashlib.sha256(normalized).hexdigest()[:16])
    _domain(row, action.get("url"))
    if isinstance(item.get("results"), list):
        for result in item["results"]:
            if isinstance(result, dict):
                _domain(row, result.get("url"), result=is_search)


def record_hints(offered, cited):
    if row := _attempt.get():
        row.update(hints_offered=offered, hints_cited=cited)


def record_result(scores, reason=None):
    if row := _attempt.get():
        row["scores"] = [scores] if isinstance(scores, int) else list(scores)
        if isinstance(reason, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", reason):
            row["reason"] = reason


def attempts(folder, *, batch_id=None, discovery_id=None):
    """Read the recorded attempts without mixing Batch and Discovery identifiers."""
    path = Path(folder) / FILENAME
    if path.exists():
        with path.open("rb") as source:
            for line in source:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # Concurrent or interrupted write.
                if not isinstance(row, dict) or not row.get("session_id"):
                    continue
                if batch_id is not None and row.get("batch_id") != batch_id:
                    continue
                if discovery_id is not None and row.get("discovery_id") != discovery_id:
                    continue
                yield row


def report(folder, batch_id=None, discovery_id=None):
    """Summarize observed attempts only, distinguishing missing token reports from zero."""
    counts, outcomes, actions = Counter(), Counter(), Counter()
    domains, tokens, coverage = Counter(), Counter(), Counter()
    stages, reasons = Counter(), Counter()
    queries = set()
    sessions, business = Counter(), {}
    for row in attempts(folder, batch_id=batch_id, discovery_id=discovery_id):
        session_id = row["session_id"]
        sessions[session_id] += row["elapsed_ms"]
        scores = row.get("scores", [])
        if row["outcome"] == "ok" and scores:
            if len(scores) == 3 and scores[0] >= 5:
                business[session_id] = scores[1]
            elif row["stage"] == "assess-business-potential":
                business[session_id] = scores[0]
        counts["attempts"] += 1
        counts["retries"] += row["attempt"] > 1
        for key in ("elapsed_ms", "prompt_chars", "hints_offered", "hints_cited"):
            counts[key] += row.get(key, 0)
        stages[row["stage"]] += row["elapsed_ms"]
        if row.get("reason"):
            reasons[row["reason"]] += 1
        outcomes[row["outcome"]] += 1
        actions.update(row["actions"])
        if "query_budget" in row:
            counts["guided"] += 1
            volume = max(row["actions"].get("search", 0), len(row["query_hashes"]))
            counts["above_budget"] += volume > row["query_budget"]
        domains.update(row["domains"])
        tokens.update(row["usage"])
        coverage.update(row["usage"].keys())
        counts["queries"] += len(row["query_hashes"])
        queries.update(row["query_hashes"])
    n = counts["attempts"]
    if not n:
        print("No matching research attempts recorded.")
        return
    print(
        f"Dispatches {len(sessions)} | attempts {n} | retries {counts['retries']} "
        f"| {counts['prompt_chars']:,} prompt characters"
    )
    print(
        f"Worker seconds {counts['elapsed_ms'] / 1000:.1f} |",
        ", ".join(f"{k} {v / 1000:.1f}" for k, v in stages.most_common()),
    )
    print("Outcomes |", ", ".join(f"{k} {v}" for k, v in outcomes.most_common()))
    if counts["guided"]:
        print(
            "Attempts above suggested search budget | "
            f"{counts['above_budget']} of {counts['guided']} with guidance"
        )
    if business:
        borderline = [key for key, score in business.items() if score in (5, 6)]
        elapsed = sum(sessions[key] for key in borderline)
        share = elapsed / max(counts["elapsed_ms"], 1)
        print(
            f"Business 5–6 | {len(borderline)}/{len(business)} assessed | "
            f"{elapsed / 1000:.1f}s ({share:.1%} of all worker time including retries)"
        )
    if reasons:
        print("Reasons |", ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    print("Reported tokens (cached input is included in input)")
    for key in TOKENS:
        total = f"{tokens[key]:,}" if coverage[key] else "unknown"
        print(f"  {key} {total} ({coverage[key]}/{n} attempts)")
    if coverage["input_tokens"] == coverage["cached_input_tokens"] == n:
        print(f"  uncached input {tokens['input_tokens'] - tokens['cached_input_tokens']:,}")
    print(
        f"Search {actions['search']} | open {actions['open']} | find {actions['find']} | other {actions['other']}"
    )
    print(
        f"Repeated queries {counts['queries'] - len(queries)}/{counts['queries']} | "
        f"subfield links cited/offered {counts['hints_cited']}/{counts['hints_offered']}"
    )
    if domains:
        print("Attempts mentioning domain |", ", ".join(f"{k} {v}" for k, v in domains.most_common(10)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    filters = parser.add_mutually_exclusive_group()
    filters.add_argument("--batch-id", type=int)
    filters.add_argument("--discovery-id", type=int)
    parser.add_argument("--folder", type=Path, default=Path(__file__).resolve().parents[1] / "results")
    args = parser.parse_args()
    report(args.folder, args.batch_id, args.discovery_id)


if __name__ == "__main__":
    main()
