"""Persist immutable inputs, accepted stage outputs and resumable queues."""

import io
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from . import evidence, legacy, ranking, source_coverage, storage, validation

VERSION = 2


def _enqueue(db, run_id, phase, groups):
    db.executemany(
        "INSERT INTO discovery_jobs(run_id, phase, id, members) VALUES(?, ?, ?, ?)",
        ((run_id, phase, key, json.dumps(members)) for key, members in groups.items()),
    )


def _setup(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(discovery_runs)")}
    filename = db.execute("PRAGMA database_list").fetchone()[2]
    if (
        filename
        and "version" not in columns
        and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
    ):
        # Write the backup completely before making even additive changes.
        backup = Path(filename).with_suffix(".before-discovery-v2.sqlite")
        with tempfile.TemporaryDirectory(dir=backup.parent) as folder:
            temp = Path(folder) / "backup.sqlite"
            with closing(sqlite3.connect(temp)) as target:
                db.backup(target)
            if backup.exists():
                backup = backup.with_name(f"{backup.stem}-{temp.parent.name}.sqlite")
            temp.rename(backup)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
        CREATE TABLE IF NOT EXISTS discovery_runs (
            id INTEGER PRIMARY KEY,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            scope TEXT NOT NULL, market TEXT NOT NULL, budget INTEGER NOT NULL,
            idea_path TEXT, opportunity_path TEXT,
            fingerprint TEXT NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0,
            phase TEXT NOT NULL DEFAULT 'discovery', source_plan TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS discovery_jobs (
            sequence INTEGER PRIMARY KEY,
            run_id INTEGER NOT NULL REFERENCES discovery_runs(id),
            phase TEXT NOT NULL, id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'running', 'completed', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0, error TEXT, result TEXT,
            UNIQUE(run_id, phase, id)
        )""")
        columns = {r["name"] for r in db.execute("PRAGMA table_info(discovery_runs)")}
        for key, definition in {
            "idea_path": "TEXT",
            "opportunity_path": "TEXT",
            "source_plan": "TEXT",
            "version": "INTEGER DEFAULT 1",
            "context": "TEXT",
            "elapsed_ms": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if key not in columns:
                db.execute(f"ALTER TABLE discovery_runs ADD COLUMN {key} {definition}")
        if "members" not in {r["name"] for r in db.execute("PRAGMA table_info(discovery_jobs)")}:
            db.execute("ALTER TABLE discovery_jobs ADD COLUMN members TEXT")
        evidence.setup(db)


def _market(run):
    return dict(run, neutral_hash="market:" + run["neutral_hash"])


def new_run(
    db,
    scope,
    market,
    budget,
    fingerprint,
    scouts,
    *,
    source_plan,
    idea_path=None,
    opportunity_path=None,
    **options,
):
    _setup(db)
    context = {**options, "scope": scope, "market": market}
    neutral = evidence.reuse(db, context)
    commercial = evidence.reuse(db, _market(context))
    context.update(
        reused=len(neutral) + len(commercial), reused_evidence=neutral, market_evidence=commercial
    )
    with db:
        number = db.execute(
            """INSERT INTO discovery_runs(scope,market,budget,fingerprint,idea_path,opportunity_path,
                source_plan,version,context) VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                scope,
                market,
                budget,
                fingerprint,
                idea_path,
                opportunity_path,
                json.dumps(source_plan),
                VERSION,
                json.dumps(context),
            ),
        ).lastrowid
        _enqueue(db, number, "discovery", {key: [] for key in scouts})
    return number


def _has_runs(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_runs'").fetchone()


def history(db):
    if not _has_runs(db):
        return []
    columns = {row["name"] for row in db.execute("PRAGMA table_info(discovery_runs)")}
    fields = (
        "id",
        "created",
        "scope",
        "market",
        "budget",
        "idea_path",
        "opportunity_path",
        "fingerprint",
        "cancelled",
        "phase",
        "version",
        "elapsed_ms",
    )
    query = ", ".join(name for name in fields if name in columns)
    rows = db.execute(f"SELECT {query} FROM discovery_runs ORDER BY id DESC")
    return [{"idea_path": None, "opportunity_path": None, "version": 1, **r} for r in rows]


def source_history(db, scope, market):
    """Rotation follows public research coverage, independently of commercial filters."""
    if "version" not in {r["name"] for r in db.execute("PRAGMA table_info(discovery_runs)")}:
        return []
    rows = db.execute(
        """SELECT r.id, r.source_plan, j.result FROM discovery_runs r
           JOIN discovery_jobs j ON j.run_id=r.id AND j.phase='discovery'
           WHERE r.phase='complete' AND r.cancelled=0 AND r.version=?
             AND r.scope=? AND r.market=? COLLATE NOCASE ORDER BY r.id, j.sequence""",
        (VERSION, scope, market),
    )
    attempts = {}
    for number, plan, result in rows:
        if number not in attempts:
            attempts[number] = {
                item["id"]
                for entries in json.loads(plan)["scouts"].values()
                for item in entries
                if item["role"] == "rotation"
            }
        attempts[number].update(
            item["id"] for item in json.loads(result)["coverage"] if item["status"] in ("found", "empty")
        )
    return [sorted(ids) for ids in attempts.values()]


def get_run(db, run_id):
    if _has_runs(db):
        row = db.execute("SELECT * FROM discovery_runs WHERE id=?", (run_id,)).fetchone()
        if row:
            run = {"idea_path": None, "opportunity_path": None, **row}
            plan = run.get("source_plan")
            run["source_plan"] = json.loads(plan) if plan else None
            context = run.pop("context", None)
            if context:
                run.update(json.loads(context))
            return run
    raise ValueError("Discovery run not found.")


def jobs(db, run_id, phase):
    rows = db.execute(
        """SELECT id, status, error, attempts, members FROM discovery_jobs
           WHERE run_id=? AND phase=? ORDER BY sequence""",
        (run_id, phase),
    )
    return [dict(row) for row in rows]


def start_job(db, run_id, phase, job_id):
    with db:
        changed = db.execute(
            """UPDATE discovery_jobs SET status='running', attempts=attempts+1, error=NULL
               WHERE run_id=? AND phase=? AND id=? AND status IN ('pending', 'failed')
                 AND EXISTS (SELECT 1 FROM discovery_runs r WHERE r.id=run_id
                             AND r.phase=discovery_jobs.phase AND r.cancelled=0)""",
            (run_id, phase, job_id),
        )
        if changed.rowcount != 1:
            raise RuntimeError(f"Discovery job is unavailable: {job_id}")


def _finish(db, run_id, phase, job_id, status, result=None, error=None):
    changed = db.execute(
        """UPDATE discovery_jobs SET status=?, result=?, error=?
           WHERE run_id=? AND phase=? AND id=? AND status='running'""",
        (status, result, error, run_id, phase, job_id),
    )
    if changed.rowcount != 1:
        raise RuntimeError(f"Discovery job was not running: {job_id}")


def fail_job(db, run_id, phase, job_id, error):
    with db:
        _finish(db, run_id, phase, job_id, "failed", error=error)


def finish_job(db, run_id, phase, job_id, result):
    """Commit a successful job and any queue transition in a single transaction."""
    with db:
        _finish(db, run_id, phase, job_id, "completed", json.dumps(result, ensure_ascii=False))
        run = get_run(db, run_id)
        if result.get("evidence"):
            evidence.save(db, _market(run) if phase == "assessment" else run, result["evidence"])
        if any(job["status"] != "completed" for job in jobs(db, run_id, phase)):
            return
        data = snapshot(db, run_id)
        stage, groups = _next(data, phase)
        if groups:
            _enqueue(db, run_id, stage, groups)
        db.execute("UPDATE discovery_runs SET phase=? WHERE id=?", (stage, run_id))


def _reset(db, run_id):
    db.execute(
        "UPDATE discovery_jobs SET status='pending' WHERE run_id=? AND status='running'", (run_id,)
    )


def recover(db, run_id):
    """Call under the coordinator lock after all worker sessions have stopped."""
    with db:
        _reset(db, run_id)


def cancel_run(db, run_id):
    with db:
        run = get_run(db, run_id)
        if run.get("version") != VERSION or run["phase"] == "complete":
            raise ValueError("Only unfinished Discovery 2 runs can be cancelled.")
        _reset(db, run_id)
        if not db.execute("UPDATE discovery_runs SET cancelled=1 WHERE id=?", (run_id,)).rowcount:
            raise ValueError("Discovery run not found.")


def _next(data, stage):
    signals = data["signals"]
    candidates = data["candidates"]
    selected = [s for s in signals if s["decision"] == "selected"]
    if stage == "discovery":
        if signals:
            return "selection", {"selection": [s["id"] for s in signals]}
    elif stage in ("selection", "consequences", "opportunities"):
        key = {"selection": "consequences", "consequences": "opportunities", "opportunities": "ideas"}[
            stage
        ]
        ids = [row["id"] for row in selected if stage == "selection" or row.get(stage)]
        if ids:
            return key, {f"{key}-{i // 4 + 1}": ids[i : i + 4] for i in range(0, len(ids), 4)}
    elif stage == "ideas":
        groups = {}
        for candidate in candidates:
            if candidate["status"] == "pending":
                groups.setdefault(candidate["signal_id"], []).append(candidate["id"])
        if groups:
            return "assessment", groups
    elif stage in ("assessment", "review"):
        leaders = (
            ranking.challengers(candidates) if stage == "assessment" else ranking.ranked(candidates)[:3]
        )
        remaining = [row["id"] for row in leaders if not row.get("review")]
        if remaining:
            round_id = 1 + sum(j["phase"] == "review" for j in data["jobs"])
            return "review", {f"review-{round_id}": remaining}
    return "complete", {}


def _equivalent(candidates):
    seen = {}
    for row in candidates:
        if row["status"] == "excluded":
            continue
        key = tuple(
            re.sub(r"\W+", " ", row[k].casefold()).strip()
            for k in ("opportunity_id", "payer", "offer", "benefit", "trigger")
        )
        if key in seen:
            row.update(status="excluded", reason=f"Equivalent offer to {seen[key]}.")
        else:
            seen[key] = row["id"]


def _reviewed_equivalents(offers):
    """Keep the highest eligible product for equivalent offers after all corrections."""
    peers = {
        key: row["review"]["duplicate_of"]
        for key, row in offers.items()
        if row.get("review") and row["review"]["duplicate_of"]
    }
    if not peers:
        return
    representatives = {}
    # A review may only link to a distinct peer in its group or a prior review.
    for row in ranking.ranked(offers.values()):
        key = root = row["id"]
        while root in peers:
            root = peers[root]
        best = representatives.setdefault(root, key)
        candidate = offers[key]
        if key != best:
            candidate.update(status="excluded", reason=f"Reviewed duplicate of {best}.")
        if key in peers or key != best:
            candidate["review"].update(
                reported_duplicate_of=peers.get(key), duplicate_of=best if key != best else None
            )


def _project(run, records):
    plan = run.pop("source_plan")
    cached = run.pop("reused_evidence")
    market = run.pop("market_evidence")
    cached_market_ids = [item["id"] for item in market]
    scouts, signals, offers = {}, {}, {}
    observations = {item["id"]: item for item in cached + market}
    openings = {}
    scored = False
    for job in records:
        raw = job.pop("result")
        result = json.loads(raw) if raw else {}
        stage = job["phase"]
        facts = result.get("evidence", [])
        observations.update({item["id"]: item for item in facts})
        if stage == "assessment":
            market.extend(facts)
        if stage == "assessment" and not scored:
            _equivalent(offers.values())
            scored = True
        if stage == "discovery":
            lens = job["id"]
            scouts[lens] = {
                "id": lens,
                "status": job["status"],
                "signals": result.get("signals", []),
                "coverage": result.get("coverage", []),
            }
            for i, row in enumerate(scouts[lens]["signals"], 1):
                key = f"S{len(scouts)}-{i}"
                signals[key] = dict(
                    row,
                    id=key,
                    lens=lens,
                    decision=None,
                    reason=None,
                    rank=None,
                    opportunities=[],
                    consequences=[],
                )
        for i, row in enumerate(result.get("items", []), 1):
            key = row["id"]
            if stage == "selection":
                signals[key].update(row, rank=i)
                if row["duplicate_of"]:
                    target = signals[row["duplicate_of"]]
                    target["evidence_ids"] = list(
                        dict.fromkeys(target["evidence_ids"] + signals[key]["evidence_ids"])
                    )
            elif stage in ("consequences", "opportunities"):
                signals[key][stage] = row[stage]
                signals[key][stage + "_reason"] = row["reason"]
                if stage == "opportunities":
                    openings.update({v["id"]: v for v in row[stage]})
            elif stage == "ideas":
                openings[key]["ideas_reason"] = row["reason"]
                offers.update({v["id"]: v for v in row["ideas"]})
            elif stage == "assessment":
                offers[key].update(row)
            elif stage == "review":
                candidate = offers[key]
                correction = row["correction"]
                original = {k: candidate[k] for k in correction} if correction else None
                if correction:
                    candidate.update(correction)
                candidate["review"] = {
                    "challenge": row["challenge"],
                    "original": original,
                    "duplicate_of": row["duplicate_of"],
                }
    _reviewed_equivalents(offers)
    candidates = list(offers.values())
    if not scored:
        _equivalent(candidates)
    top = []
    if run["phase"] == "complete":
        for i, row in enumerate(ranking.ranked(candidates)[:3], 1):
            offers[row["id"]]["place"] = i
            top.append(offers[row["id"]])
    return {
        "run": run,
        "jobs": records,
        "signals": sorted(signals.values(), key=lambda s: s["rank"] or 0),
        "source_plan": plan,
        "coverage": source_coverage.report(plan, scouts),
        "evidence": list(observations.values()),
        "candidates": candidates,
        "top": top,
        "reused_evidence": cached,
        "market_evidence": market,
        "cached_market_ids": cached_market_ids,
        "sensitivity": ranking.sensitivity(candidates) if top else {},
    }


def snapshot(db, run_id):
    """Assemble the entire small pool, its decisions and reports from one committed revision."""

    def read():
        run = get_run(db, run_id)
        records = db.execute(
            """SELECT phase, id, status, error, attempts, result FROM discovery_jobs
               WHERE run_id=? ORDER BY sequence""",
            (run_id,),
        )
        return run, [dict(job) for job in records]

    if db.in_transaction:
        run, records = read()
    else:
        with db:
            db.execute("BEGIN")
            run, records = read()

    if run.get("version", 1) == 1:
        return legacy.snapshot(run, records)
    if run["version"] != VERSION:
        raise ValueError("This research was created in a newer version.")
    return _project(run, records)


_COLUMNS = [
    "Place",
    "Scope",
    "Market",
    "Signal ID",
    "Signal",
    "Consequence",
    "Candidate ID",
    "Payer",
    "Offer",
    "Benefit",
    "Trigger",
    "Opportunity filter",
    "Matched opportunity",
    "Proposed pattern",
    "Opportunity fit",
    "Idea filter",
    "Matched idea",
    "Proposed idea",
    "Idea fit",
    "Status",
    "Policy",
    "Reason",
    "S",
    "B",
    "C",
    "Product",
    "Confidence",
    "Business reason",
    "Competition reason",
    "Competition finding",
    "Signal sources",
    "Business sources",
    "Competition sources",
    "Economics",
    "Review",
    "Sensitivity",
    *validation.columns(None),
]


def _rows(data):
    signals = {s["id"]: s for s in data["signals"]}
    urls = {e["id"]: e["url"] for e in data["evidence"]}
    run = data["run"]
    for row in sorted(
        data["candidates"], key=lambda r: (r.get("place", 4), -(r["product"] or 0), r["id"])
    ):
        signal = signals[row["signal_id"]]
        effect = next(c["effect"] for c in signal["consequences"] if c["id"] == row["consequence_id"])
        yield [
            row.get("place"),
            run["scope"],
            run["market"],
            signal["id"],
            signal["title"],
            effect,
            row["id"],
            row["payer"],
            row["offer"],
            row["benefit"],
            row["trigger"],
            run["opportunity_path"],
            *storage.match_values(row["opportunity_match"]),
            run["idea_path"],
            *storage.match_values(row["idea_match"]),
            row["status"],
            row["policy"],
            row["reason"],
            row["s"],
            row["b"],
            row["c"],
            row["product"],
            signal["confidence"],
            row.get("business_reason"),
            row.get("competition_reason"),
            row.get("competition"),
            " | ".join(urls[k] for k in signal["evidence_ids"]),
            " | ".join(row.get("business_sources", [])),
            " | ".join(row.get("competition_sources", [])),
            *[
                json.dumps(v, ensure_ascii=False) if v else None
                for v in (row.get("economics"), row.get("review"), data["sensitivity"].get(row["id"]))
            ],
            *validation.columns(row.get("validation")).values(),
        ]


def _table(data):
    if data["run"].get("version", 1) == 1:
        return legacy.COLUMNS, legacy.rows(data)
    return _COLUMNS, _rows(data)


def csv_bytes(snapshot):
    handle = io.StringIO(newline="")
    storage._write_rows(handle, *_table(snapshot))
    return handle.getvalue().encode("utf-8-sig")


def json_bytes(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")


def export(db, run_id, folder):
    data = snapshot(db, run_id)
    csv_path = folder / f"discovery-{run_id}.csv"
    json_path = csv_path.with_suffix(".json")
    storage.write_csv(csv_path, *_table(data))
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(json_bytes(data))
        temp.replace(json_path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return csv_path, json_path
