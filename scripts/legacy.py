"""Read-only adapter for research completed before Discovery 2."""

import math

from . import economics, source_coverage, storage, validation

SIGNAL_TEXT = (
    "title",
    "observation",
    "consequence",
    "affected",
    "horizon",
    "opportunity",
    "uncertainty",
)
SCORES = ("trend", "business", "competition")


def _signals(scouts):
    # Count pending scouts too so IDs survive out-of-order completion and restarts.
    for i, scout in enumerate(scouts, 1):
        for j, signal in enumerate(scout["signals"], 1):
            yield scout["id"], dict(signal, id=f"S{i}-{j}")


def _rank(rows):
    eligible = []
    for row in rows:
        report = row["report"]
        if not report:
            continue
        scores = report["scores"]
        priority = (0, 0)
        if report["details"]["competition"] is not None:
            row["product"] = math.prod(scores.values())
            if row["product"] == 0:
                continue
        elif not scores["business"]:
            continue
        elif info := report["details"]["business"].get("validation"):
            if info["action"] != validation.TEST_DEMAND:
                continue
            priority = (-info["attractiveness"], -info["potential"])
        # Older reports without a validation decision keep their original business-first fallback.
        key = (-(row["product"] or 0), *priority, -scores["business"], -scores["trend"], row["id"])
        eligible.append((key, row))

    top = [row for _, row in sorted(eligible)[:5]]
    for place, row in enumerate(top, 1):
        row["place"] = place
    return top


def top_at(data, limit):
    """Replay the selection prefix without altering the snapshot's actual final ranking."""
    selected = (dict(row, place=None) for row in data["signals"] if row["decision"] == "selected")
    return _rank(sorted(selected, key=lambda row: row["rank"])[:limit])


def snapshot(run, records):
    import json

    def _scout_result(result):
        value = json.loads(result) if result else []
        return {"signals": value, "coverage": []} if isinstance(value, list) else value

    plan = run.pop("source_plan")
    scouts = {
        job["id"]: dict(id=job["id"], status=job["status"], **_scout_result(job["result"]))
        for job in records
        if job["phase"] == "discovery"
    }
    pool = {}
    for lens, signal in _signals(scouts.values()):
        pool[signal["id"]] = dict(
            signal,
            lens=lens,
            decision=None,
            reason=None,
            rank=None,
            report=None,
            product=None,
            place=None,
        )
    for job in records:
        result = job.pop("result")
        if result and job["phase"] == "selection":
            for rank, item in enumerate(json.loads(result), 1):
                pool[item["id"]].update(item, rank=rank)
        elif result and job["phase"] == "assessment":
            pool[job["id"]]["report"] = json.loads(result)
    rows = sorted(pool.values(), key=lambda row: row["rank"] or 0)
    return {
        "run": run,
        "jobs": records,
        "signals": rows,
        "top": _rank(rows),
        "source_plan": plan,
        "coverage": source_coverage.report(plan, scouts),
    }


_SIGNAL_FIELDS = [field for field in SIGNAL_TEXT if field != "title"]
COLUMNS = [
    "Place",
    "Scope",
    "Market",
    "Signal ID",
    "Title",
    "Trend",
    "Business",
    "Competition",
    "Product",
    "Assessment status",
    "Assessment error",
    "Selection rank",
    "Decision",
    "Selection reason",
    "Lens",
    *(field.title() for field in _SIGNAL_FIELDS),
    "Signal sources",
    *(f"{name.title()} {field}" for name in SCORES for field in ("finding", "reason", "sources")),
    "Economics",
    "Business idea filter",
    "Matched idea path",
    "Proposed type",
    "Idea fit",
    "Scout idea path",
    "Scout proposed type",
    "Scout idea fit",
    *validation.columns(None),
    "Discovery source family",
    "Discovery source URL",
    "Supporting source families",
    "Business opportunity filter",
    "Matched opportunity path",
    "Proposed opportunity type",
    "Opportunity fit",
    "Scout opportunity path",
    "Scout proposed opportunity type",
    "Scout opportunity fit",
]


def rows(data):
    run = data["run"]
    assessments = {job["id"]: job for job in data["jobs"] if job["phase"] == "assessment"}
    for row in sorted(data["signals"], key=lambda item: item["place"] or 6):
        report = row["report"] or {}
        details = report.get("details", {})
        job = assessments.get(row["id"], {})
        values = [row["place"], run["scope"], run["market"], row["id"], row["title"]]
        for name in SCORES:
            values.append(report["scores"][name] if details.get(name) is not None else None)
        values.extend((row["product"], job.get("status"), job.get("error")))
        values.extend(row[key] for key in ("rank", "decision", "reason", "lens"))
        values.extend(row[field] for field in _SIGNAL_FIELDS)
        values.append(" | ".join(row["sources"]))
        for name in SCORES:
            stage = details.get(name) or {}
            values.extend(
                (stage.get("finding"), stage.get("reason"), " | ".join(stage.get("sources", [])))
            )
        business = details.get("business") or {}
        values.extend((economics.describe(business.get("economics")), run.get("idea_path")))
        for match in (business.get("idea_match"), row.get("idea_match")):
            values.extend(storage.match_values(match))
        values.extend(validation.columns(business.get("validation")).values())
        origin = row.get("origin") or {}
        values.extend((origin.get("family"), origin.get("url")))
        values.append(" | ".join(row.get("source_families", {}).values()))
        values.append(run.get("opportunity_path"))
        for match in (business.get("opportunity_match"), row.get("opportunity_match")):
            values.extend(storage.match_values(match))
        yield values
