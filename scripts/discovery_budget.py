"""Compare repeat runs and isolate stage costs, with replay for legacy selections."""

import json
import math
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime

from . import legacy, telemetry


def _tokens(rows, key):
    counts = [row["usage"][key] for row in rows if key in row.get("usage", {})]
    if not counts:
        return "unknown"
    coverage = f" ({len(counts)}/{len(rows)} attempts)" if len(counts) < len(rows) else ""
    return f"{sum(counts):,}{coverage}"


def _cost(rows, jobs, positive):
    # Retries in one dispatch share a session ID. Resuming a job starts another session.
    sessions = Counter({row["session_id"]: row.get("job_id") for row in rows}.values())
    successes = {row.get("job_id") for row in rows if row.get("outcome", "ok") == "ok"}
    missing = any(
        sessions[job["id"]] < job["attempts"]
        or (job["status"] == "completed" and job["id"] not in successes)
        for job in jobs
    )
    times = [row["elapsed_ms"] for row in rows if "elapsed_ms" in row]
    seconds = sum(times) / 1000
    partial = missing or len(times) < len(rows)
    duration = f"{seconds:.1f}" if times else "unknown"
    rate = f"{positive * 3600 / seconds:.2f}" if seconds and not partial else "unknown"
    return (
        f"worker seconds {duration} | positive per worker-hour {rate} | "
        f"input tokens {_tokens(rows, 'input_tokens')} | output tokens {_tokens(rows, 'output_tokens')}"
        + (" | partial telemetry" if partial else "")
    )


def _legacy_report(data, folder):
    """Compare prefixes of the original order, including common work and recorded retries."""
    run = data["run"]
    selected = sorted(
        (row for row in data["signals"] if row["decision"] == "selected"), key=lambda row: row["rank"]
    )
    count = len(selected)
    full = {row["id"] for row in data["top"]}
    status = "complete" if run["phase"] == "complete" else "partial results"
    print(f"Discovery {run['id']} | {status} | {count} selected")
    print("Replay sums worker time in the saved order, including scouts, review and retries.")
    attempts = list(telemetry.attempts(folder, discovery_id=run["id"]))
    for limit in sorted(n for n in {5, 8, 10, count} if n <= count):
        prefix = selected[:limit]
        ids = {row["id"] for row in prefix}
        top = legacy.top_at(data, limit)
        kept = len(full.intersection(row["id"] for row in top))
        retained = f"{kept}/{len(full)}" if full else "n/a"
        positive = sum(bool(row["product"]) for row in prefix)
        rows = [r for r in attempts if r["stage"] != "assessment" or r.get("job_id") in ids]
        jobs = [
            j
            for j in data["jobs"]
            if (j["phase"] != "assessment" or j["id"] in ids)
            and (j["phase"] != "selection" or data["signals"])
        ]
        print(
            f"n={limit} | top five retained {retained} | positive products {positive} | "
            f"{_cost(rows, jobs, positive)}"
        )


TIMES = "discovery-times.jsonl"


def active_seconds(attempts):
    """Count overlapping workers only once within a stage. Exclude pauses and backoff."""
    intervals = defaultdict(list)
    for row in attempts:
        try:
            start = datetime.fromisoformat(row["started"]).timestamp()
            duration = row["elapsed_ms"] / 1000
            if duration >= 0:
                intervals[row["stage"]].append((start, start + duration))
        except (ValueError, KeyError, TypeError, OSError, OverflowError):
            continue
    result = {}
    for stage, spans in intervals.items():
        end = -math.inf
        seconds = 0
        for start, finish in sorted(spans):
            seconds += max(0, finish - max(end, start))
            end = max(end, finish)
        result[stage] = round(seconds, 3)
    return result


def record(folder, number, started, action):
    """Measure coordinator wall time separately from the sum of worker durations."""
    sample = {
        "run_id": number,
        "action": action,
        "elapsed_ms": round(1000 * (time.monotonic() - started)),
    }
    with (folder / TIMES).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(sample) + "\n")


def report(data, folder, db):
    run = data["run"]
    if run.get("version", 1) == 1:
        return _legacy_report(data, folder)
    times = Counter()
    path = folder / TIMES
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
                if item["action"] in ("run", "resume"):
                    times[item["run_id"]] += item["elapsed_ms"]
            except (ValueError, TypeError, KeyError):
                continue
    groups = {"cold": [], "warm": []}
    for number, context in db.execute(
        """SELECT id,context FROM discovery_runs WHERE version=2 AND phase='complete' AND cancelled=0
           AND scope=? AND market=? AND budget=? AND fingerprint=?""",
        (run["scope"], run["market"], run["budget"], run["fingerprint"]),
    ):
        context = json.loads(context)
        if number in times and all(context[k] == run[k] for k in ("lookback_days", "horizon_months")):
            groups["warm" if context["reused"] else "cold"].append(times[number] / 1000)
    print("Elapsed seconds including export, excluding gaps between resumes")
    for mode, samples in groups.items():
        if samples:
            p95 = sorted(samples)[math.ceil(len(samples) * 0.95) - 1] if len(samples) >= 20 else None
            print(
                f"{mode} n={len(samples)} | median {statistics.median(samples):.2f} | "
                f"p95 {p95 if p95 is not None else 'insufficient sample'}"
            )
    print(
        f"{run['reused']} cached observations | {len(data['signals'])} signals | "
        f"{len(data['candidates'])} candidates | {len(data['top'])} reviewed leaders"
    )
    print("Source coverage", dict(Counter(row["status"] for row in data["coverage"])))
    stages = active_seconds(telemetry.attempts(folder, discovery_id=run["id"]))
    if stages:
        print(
            "Active seconds per stage, counting parallel time once |",
            ", ".join(f"{key} {seconds:.1f}" for key, seconds in stages.items()),
        )
    telemetry.report(folder, discovery_id=run["id"])
