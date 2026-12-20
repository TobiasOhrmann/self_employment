"""Reconcile scout reports with the evidence we can actually observe."""

from collections import Counter, defaultdict

from . import telemetry
from .codex_worker import WorkerError

LABELS = {
    "found": "Found",
    "empty": "No findings",
    "restricted": "Restricted",
    "unavailable": "Unavailable",
    "skipped": "Skipped",
    "outside": "Outside scope",
    "unknown": "Unknown",
    "pending": "Pending",
}


def audit(entries, reports, signals, lookups):
    """Missing or conflicting self-reports are gaps, never evidence of a failed search."""
    assigned = {entry["id"]: entry for entry in entries}
    claims = defaultdict(list)
    for row in reports:
        if (
            not isinstance(row, dict)
            or set(row) != {"id", "status", "reason"}
            or not isinstance(row["id"], str)
            or not isinstance(row["reason"], str)
            or row["status"] not in ("found", "empty", "skipped", "restricted", "unavailable", "unknown")
        ):
            raise WorkerError("Invalid source coverage report.")
        if row["id"] in assigned:
            claims[row["id"]].append(row)

    citations = defaultdict(set)
    for signal in signals:
        for url, family in signal["source_families"].items():
            citations[family].add(url)
    observed = telemetry.observed_urls()
    rows = []
    for key in dict.fromkeys([*assigned, *citations]):
        lookup = lookups.get(assigned.get(key, {}).get("connector"), {})
        status, reason = "unknown", "Missing or ambiguous scout report."
        if len(claims[key]) == 1:
            claim = claims[key][0]
            status, reason = claim["status"], claim["reason"].strip()
            if citations[key] and status != "found":
                status, reason = "unknown", "Scout report conflicts with its citations."
        elif key not in assigned:
            reason = "Cited outside this scout's assignment."
        rows.append(
            {
                "id": key,
                "status": status,
                "reason": reason,
                "access": lookup.get("status", ""),
                "access_reason": lookup.get("reason", ""),
                "cited": len(citations[key]),
                "observed": len(citations[key] & observed),
            }
        )
    return rows


def report(plan, scouts):
    """Render a saved plan without consulting today's catalogue or credentials."""
    if not plan:
        return []
    names = {item["id"]: item["name"] for group in plan["scouts"].values() for item in group}
    names.update({item["id"]: item["name"] for item in plan["excluded"]})
    origins = {
        lens: Counter(signal["origin"]["family"] for signal in job["signals"] if signal.get("origin"))
        for lens, job in scouts.items()
    }
    rows = []

    def add(lens, entry, status, reason="", result=None):
        key = entry["id"]
        row = {
            "lens": lens,
            "id": key,
            "name": names.get(key, key.title()),
            "role": entry.get("role", ""),
            "connector": entry.get("connector") or "",
            "status": status,
            "reason": reason,
            "access": "",
            "access_reason": "",
            "origins": origins.get(lens, {}).get(key, 0),
            "cited": 0,
            "observed": 0,
            **(result or {}),
        }
        row["status"] = LABELS[row["status"]]
        row["access"] = LABELS.get(row["access"], "")
        rows.append(row)

    extra = set()
    for lens, entries in plan["scouts"].items():
        job = scouts.get(lens, {"status": "pending", "coverage": []})
        recorded = {item["id"]: item for item in job["coverage"]}
        for key in origins.get(lens, {}):
            recorded.setdefault(key, {"reason": "Reported first lead without a search report."})
        state = "pending" if job["status"] in ("pending", "running") else "unknown"
        for entry in entries:
            add(lens, entry, state, result=recorded.pop(entry["id"], None))
        for key, result in recorded.items():
            extra.add(key)
            add(lens, {"id": key, "role": "additional"}, "unknown", result=result)
    for entry in plan["excluded"]:
        if entry["id"] not in extra:
            add("", entry, entry["status"], entry["reason"])
    return rows
