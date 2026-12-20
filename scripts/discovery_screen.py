"""Discover promising changes in one branch or across industries, then assess the strongest signals."""

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from contextlib import closing
from datetime import UTC, datetime
from functools import lru_cache, partial
from pathlib import Path

from scripts import (
    discovery,
    discovery_budget,
    filters,
    policy,
    signal_sources,
    source_connectors,
    storage,
    telemetry,
)
from scripts import discovery_store as store
from scripts.catalogue import select_paths
from scripts.execution import RunControl, RunOptions, dispatch, log, positive

LEVELS = ("section", "field", "subfield", "niche")
ALL_INDUSTRIES = signal_sources.ALL_INDUSTRIES
DEFAULT_MARKET = "European Union"
MAX_BUDGET = discovery.LIMIT


def default_budget(scope):
    return {4: 2, 3: 5, 2: 8}.get(len((scope or "").split(" / ")), 10)


@lru_cache(maxsize=256)
def _digest(path, version):
    return hashlib.sha256(path.read_bytes()).digest()


def _hash(paths, config):
    h = hashlib.sha256(json.dumps(config, sort_keys=True).encode())
    for path in paths:
        h.update(_digest(path, path.stat().st_mtime_ns))
    return h.hexdigest()


def neutral_hash():
    sources = policy.ROOT / "scripts"
    paths = [
        policy.ROOT / "signal_sources.json",
        policy.ROOT / "industries.json",
        *(
            sources / name
            for name in (
                "evidence.py",
                "source_connectors.py",
                "signal_sources.py",
                "source_coverage.py",
                "discovery_output.json",
            )
        ),
    ]
    return _hash(paths, [policy.skill("discover-signals"), discovery.TASKS["discovery"], discovery.LIVE])


def fingerprint(idea_path=None, opportunity_path=None):
    """Freeze all active catalogue trees, instructions, schemas and algorithm inputs."""
    root = policy.ROOT
    paths = [root / name for name in ("AGENTS.md", "business_opportunities.json", "business_ideas.json")]
    modules = (
        "discovery",
        "discovery_store",
        "discovery_screen",
        "classification",
        "filters",
        "ideas",
        "opportunities",
        "policy",
        "contracts",
        "guardrails",
        "economics",
        "validation",
        "ranking",
        "codex_worker",
        "catalogue",
        "execution",
    )
    paths.extend(root / "scripts" / (name + ".py") for name in modules)
    skills = {k: policy.skill(k) for names in discovery.SKILLS.values() for k in names}
    return "discovery2:" + _hash(
        paths,
        [neutral_hash(), skills, policy.requirements(), policy.founder(), idea_path, opportunity_path],
    )


def _settings(scope, market, budget):
    if not market.strip():
        raise ValueError("Specify a market.")
    if budget is None:
        budget = default_budget(scope)
    if type(budget) is not int or not 1 <= budget <= MAX_BUDGET:
        raise ValueError(f"Choose an assessment budget between 1 and {MAX_BUDGET}.")
    return market.strip(), budget


def preview_sources(scope, market, *, db_path=storage.DEFAULT_DB):
    """Preview the same assignments as a new run without creating a database or making requests."""
    scope = ALL_INDUSTRIES if scope is None else scope
    history = []
    if db_path.is_file():
        with closing(storage.connect(db_path)) as db:
            history = store.source_history(db, scope, market)
    return signal_sources.build_plan(scope, market, history=history)


def new_run(
    db,
    scope,
    market,
    budget=None,
    *,
    idea_path=None,
    opportunity_path=None,
    lookback_days=365,
    horizon_months=36,
    refresh=False,
):
    """Persist the optional parent without expanding it into a queue of niches."""
    if any(type(n) is not int or n < 1 for n in (lookback_days, horizon_months)):
        raise ValueError("Both time windows must be positive integers.")
    if scope is None or scope == ALL_INDUSTRIES:
        scope = ALL_INDUSTRIES
    else:
        depth = len(scope.split(" / "))
        if depth not in (1, 2, 3, 4):
            raise ValueError("Choose a section, field, subfield, niche or all industries.")
        (scope,) = select_paths(("sector", "field", "subfield", "niche")[depth - 1], branches=[scope])
    market, budget = _settings(scope, market, budget)
    selection = filters.resolve(idea_path, opportunity_path)
    history = store.source_history(db, scope, market)
    plan = signal_sources.build_plan(scope, market, history=history)
    return store.new_run(
        db,
        scope,
        market,
        budget,
        fingerprint(**selection),
        discovery.SCOUTS,
        source_plan=plan,
        as_of=datetime.now(UTC).date().isoformat(),
        neutral_hash=neutral_hash(),
        lookback_days=lookback_days,
        horizon_months=horizon_months,
        refresh=refresh,
        **selection,
    )


def _phase(db, run, args, control, emit, worker, lookup, delays):
    number, phase = run["id"], run["phase"]
    scope, market = run["scope"], run["market"]
    selection = filters.paths(run)
    jobs = store.jobs(db, number, phase)
    eligible = {"pending", "failed"} if args.retry_failed else {"pending"}
    keys = {job["id"]: json.loads(job["members"]) for job in jobs if job["status"] in eligible}
    if not keys:
        log(emit, "No pending work. Resume with --retry-failed to retry failed jobs.", error=True)
        return 1
    snapshot = store.snapshot(db, number)
    database = db.execute("PRAGMA database_list").fetchone()[2]
    folder = Path(database).parent if database else None
    lookups = {}
    if phase == "discovery":
        plan = run["source_plan"]
        providers = sorted(
            {entry["connector"] for key in keys for entry in plan["scouts"][key] if entry["connector"]}
        )
        if providers:
            lookups = lookup(
                scope,
                market,
                providers,
                control.stop,
                lookback_days=run["lookback_days"],
                as_of=run["as_of"],
            )
        log(emit, f"Reusing {run['reused']} verified observations")
        for key, item in lookups.items():
            log(emit, f"Lookup {key} | {item['status']}")

    def research(key):
        with telemetry.session(
            scope, market, "discovery", folder=folder, discovery_id=number, job_id=key, **selection
        ):
            data = discovery.context(phase, key, keys[key], snapshot, lookups)
            return discovery.research(
                phase, data, control.stop, args.timeout, worker=worker, delays=delays
            )

    def finish(key, result):
        store.finish_job(db, number, phase, key, result)
        count = len(result["signals" if phase == "discovery" else "items"])
        log(emit, f"Saved {key} | {count} records")

    log(emit, f"Discovery {number} | {phase} | {len(keys)} jobs")
    return dispatch(
        keys,
        args.workers,
        control=control,
        research=research,
        start=partial(store.start_job, db, number, phase),
        finish=finish,
        fail=partial(store.fail_job, db, number, phase),
        current=lambda: fingerprint(**selection) == run["fingerprint"],
        emit=emit,
    )


def process(
    db, run, args: RunOptions, *, control=None, emit=None, worker=None, lookup=None, delays=(2, 8)
):
    """Resume from the last committed phase under the existing coordinator lock."""
    number = run["id"]
    run = store.get_run(db, number)
    if run.get("version") != store.VERSION:
        raise ValueError("Older research is read-only. Start a new Discovery run.")
    started = time.monotonic()
    if run["cancelled"]:
        raise ValueError("This Discovery run was cancelled. Start a new run instead.")
    if run["phase"] == "complete":
        return 0
    if run["fingerprint"] != fingerprint(**filters.paths(run)):
        raise ValueError("Discovery instructions changed. Restore them or start a new run.")
    control = control or RunControl()
    store.recover(db, number)
    try:
        while run["phase"] != "complete" and not control.stop.is_set():
            result = _phase(
                db,
                run,
                args,
                control,
                emit,
                worker,
                lookup or source_connectors.lookup,
                delays,
            )
            if result:
                return result
            run = store.get_run(db, number)
        return 130 if control.stop.is_set() else 0
    except KeyboardInterrupt:
        control.pause()
        return 130
    finally:
        with db:
            db.execute(
                "UPDATE discovery_runs SET elapsed_ms=elapsed_ms+? WHERE id=?",
                (round(1000 * (time.monotonic() - started)), number),
            )
        if control.cancelled.is_set() and store.get_run(db, number)["phase"] != "complete":
            store.cancel_run(db, number)
            log(emit, f"Cancelled Discovery {number}. Saved research is preserved.")
        else:
            store.recover(db, number)
            if control.paused.is_set():
                log(emit, f"Paused Discovery {number}. Resume to continue.")
        log(emit, f"Discovery {number} | {store.get_run(db, number)['phase']}")


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run", help="Discover changes within or across industries.")
    run.add_argument(
        "--scope",
        choices=(*LEVELS, "all"),
        help="Choose a branch level or all industries. Defaults to all with --opportunity or --idea.",
    )
    run.add_argument("--branch", "--section", help="Industry name or full path at the selected level.")
    run.add_argument(
        "--opportunity", help="Why the opening exists. Use a unique opportunity label or full path."
    )
    run.add_argument(
        "--idea", help="What the buyer receives. Use a unique business idea label or full path."
    )
    run.add_argument("--market", default=DEFAULT_MARKET)
    run.add_argument("--budget", "--limit", type=positive, help="Maximum signals to assess.")
    run.add_argument("--lookback-days", type=positive, default=365)
    run.add_argument("--horizon-months", type=positive, default=36)
    run.add_argument("--refresh", action="store_true", help="Ignore reusable evidence for this scan.")
    run.add_argument("--dry-run", action="store_true", help="Preview without research or writes.")
    resume = actions.add_parser("resume", help="Continue from the saved phase.")
    resume.add_argument("--retry-failed", action="store_true")
    for action in (run, resume):
        action.add_argument("--workers", type=positive, default=RunOptions.workers)
        action.add_argument("--timeout", type=positive, default=RunOptions.timeout)
    for action in ("status", "export", "compare", "cancel"):
        sub = actions.add_parser(action)
        sub.add_argument("--run-id", type=positive, required=action == "cancel")
    resume.add_argument("--run-id", type=positive)
    return parser.parse_args(argv)


def _industry(args):
    if args.scope in LEVELS:
        if args.branch is None:
            raise ValueError(f"Specify --branch to select the {args.scope}.")
        level = "sector" if args.scope == "section" else args.scope
        (scope,) = select_paths(level, branches=[args.branch])
        return scope
    if args.branch is not None:
        raise ValueError("A branch requires --scope section, field, subfield or niche.")
    if args.scope is None and args.idea is None and args.opportunity is None:
        raise ValueError("Select a branch, opportunity or business idea, or specify --scope all.")
    return ALL_INDUSTRIES


def _show_plan(plan):
    print("Source plan | " + ", ".join(plan["languages"]))
    for lens, entries in plan["scouts"].items():
        for role in dict.fromkeys(entry["role"] for entry in entries):
            names = [e["name"] for e in entries if e["role"] == role]
            print(f"  {lens} | {role} | {', '.join(names)}")
    for entry in plan["excluded"]:
        print(f"  Unassigned | {entry['name']} | {entry['reason']}")
    providers = {e["connector"] for entries in plan["scouts"].values() for e in entries}
    for provider in sorted(providers - {None}):
        state = "enabled" if source_connectors.configured(provider) else "key missing"
        print(f"  Lookup | {provider} | {state}")
    for platform, limit in plan["restrictions"].items():
        print(f"  {platform} | {limit}")


def _status(data):
    run = data["run"]
    state = "cancelled" if run["cancelled"] else run["phase"]
    print(f"Discovery {run['id']} | {run['scope']} | {run['market']} | {state} | {filters.summary(run)}")
    for job in data["jobs"]:
        if job["status"] == "failed":
            print(f"Failed {job['id']} | {job['error']}")
    if data["coverage"]:
        print("Source coverage | Scout reports and citations matching recorded search results")
        for row in data["coverage"]:
            lookup = f" | {row['connector']} {row['access']}" if row["access"] else ""
            print(
                f"  {row['lens'] or 'Unassigned'} | {row['name']} | {row['status']} | "
                f"{row['origins']} first leads | {row['observed']}/{row['cited']} citations observed"
                f"{lookup} | {row['reason']}"
            )
    if run.get("version") == store.VERSION:
        print(
            f"{len(data['signals'])} signals | {len(data['candidates'])} candidates | "
            f"{run['reused']} reusable facts | {run['elapsed_ms'] / 1000:.1f}s active research"
        )
        for row in data["top"]:
            info = row["validation"]
            print(
                f"{row['place']}. {row['offer']} | {row['payer']} | "
                f"{row['s']} x {row['b']} x {row['c']} = {row['product']}"
            )
            print(f"   {info['action']} | demand {info['demand']} | {row['competition']}")
            print(f"   {row['review']['challenge']}")
        return
    print(f"{len(data['signals'])} signals | {len(data['top'])} in the top five")
    for row in data["top"]:
        report = row["report"]
        scores = tuple(report["scores"][name] for name in ("trend", "business", "competition"))
        total = row["product"] if row["product"] is not None else "competition skipped"
        print(f"{row['place']}. {row['title']} | {scores} | {total}")
        business = report["details"]["business"]
        print(f"   {business['finding']}")
        if info := business.get("validation"):
            print(
                f"   {info['action']} | potential {info['potential']} | "
                f"confidence {info['confidence']} | validation attractiveness {info['attractiveness']}"
            )
            print(f"   {info['test']} {info['decision_rule']}")
        for label, key in (("Opportunity", "opportunity_match"), ("Business idea", "idea_match")):
            if match := business.get(key):
                proposed = f" | Proposed type {match['proposed_type']}" if match["proposed_type"] else ""
                print(f"   {label} {match['path']}{proposed} | {match['reason']}")


def _number(db, number):
    if number is not None:
        return number
    runs = store.history(db)
    if not runs:
        raise ValueError("No saved Discovery runs.")
    return runs[0]["id"]


def main(argv=None, *, db_path=storage.DEFAULT_DB):
    started = time.monotonic()
    args = parse_args(argv)
    try:
        if args.action == "run":
            scope = _industry(args)
            market, budget = _settings(scope, args.market, args.budget)
            selection = filters.resolve(args.idea, args.opportunity)
            print(
                f"{scope} | {market} | {len(discovery.SCOUTS)} scouts | "
                f"up to {budget} signals / {budget * 4} combinations | {filters.summary(selection)}"
            )
            if args.dry_run:
                _show_plan(preview_sources(scope, market, db_path=db_path))
                return 0

        if args.action in ("status", "export", "compare"):
            with closing(storage.connect(db_path)) as db:
                number = _number(db, args.run_id)
                if args.action == "export":
                    print(*store.export(db, number, db_path.parent), sep="\n")
                elif args.action == "compare":
                    data = store.snapshot(db, number)
                    print(filters.summary(data["run"]))
                    discovery_budget.report(data, db_path.parent, db)
                else:
                    _status(store.snapshot(db, number))
            return 0

        with (
            storage.coordinator_lock(db_path),
            closing(storage.connect(db_path, create=args.action == "run")) as db,
        ):
            if args.action == "run":
                number = new_run(
                    db,
                    scope,
                    market,
                    budget,
                    **selection,
                    lookback_days=args.lookback_days,
                    horizon_months=args.horizon_months,
                    refresh=args.refresh,
                )
            else:
                number = _number(db, args.run_id)
            run = store.get_run(db, number)
            if args.action == "cancel":
                store.cancel_run(db, number)
                store.export(db, number, db_path.parent)
                print(f"Cancelled Discovery {number}.")
                return 0
            options = RunOptions(
                workers=args.workers,
                timeout=args.timeout,
                retry_failed=args.action == "resume" and args.retry_failed,
            )
            result = process(db, run, options)
            _status(store.snapshot(db, number))
            print(*store.export(db, number, db_path.parent), sep="\n")
            discovery_budget.record(db_path.parent, number, started, args.action)
            return result
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(f"Discovery error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
