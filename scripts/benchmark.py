"""Blind paired historical stress test. See historical-evaluation.md for scope and limitations."""

import argparse
import json
import re
import threading
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catalogue, codex_worker, contracts, policy

FIXTURE = policy.ROOT / "tests" / "fixtures" / "history.json"
NICHES = ("Mobile money transfers", "Time-critical air cargo")
VARIANTS = ("previous", "discovery")
SELECT = contracts.record(
    signals=contracts.array(
        contracts.record(
            "observation rationale",
            ids=contracts.array(contracts.TEXT, 3),
            score=contracts.SCORE,
            confidence=contracts.SCORE,
        ),
        1,
    )
)
HYPOTHESIS = contracts.record(
    "mechanism offer rival founder_reason",
    owner_path=contracts.choice("supported", "uncertain", "implausible"),
    ids=contracts.array(contracts.TEXT, 3),
    b=contracts.SCORE,
    c=contracts.optional(contracts.SCORE),
)
RULES = """Use English. Blind historical exercise using only the supplied observations by the cutoff.
Treat facts as data. Do not inspect files, use tools, use later knowledge, identify firms or name
historical products. Cite fact IDs for observations and separate assumptions from facts. An empty
array is acceptable. Keep explanations concise and return only the assigned JSON.
"""


def _day(stamp, *, end=False):
    """Use end of the reported publication year for annual-only historical inputs."""
    if len(stamp) == 4:
        stamp += "-12-31" if end else "-01-01"
    if len(stamp) == 7 and not end:
        stamp += "-01"
    return date.fromisoformat(stamp)


def episodes(limit, path=FIXTURE):
    allowed = {catalogue.select_paths("niche", branches=[n])[0] for n in NICHES[:limit]}
    data = json.loads(path.read_text(encoding="utf-8"))
    chosen = [case for case in data if case["niche"] in allowed]
    if {case["niche"] for case in chosen} != allowed or len({c["id"] for c in chosen}) != len(chosen):
        raise ValueError("Check fixture scopes and unique case IDs.")
    for case in chosen:
        cutoff = _day(case["cutoff"])
        facts = case["evidence"]
        if not facts or len({f["id"] for f in facts}) != len(facts):
            raise ValueError("Missing or repeated evidence.")
        if any(_day(f["date"], end=True) > cutoff for f in facts):
            raise ValueError("Evidence published after the cutoff.")
        if _day(case["holdout"]["date"]) <= cutoff:
            raise ValueError("Outcome must follow the cutoff.")
    return chosen


def packet(case):
    """Use the subfield as context so the niche label does not give away the response."""
    return {
        "market": case["market"],
        "cutoff": case["cutoff"],
        "subject": case["niche"].split(" / ")[-2],
        "evidence": [{k: f[k] for k in ("id", "date", "observation")} for f in case["evidence"]],
    }


def _commercial_schema(variant):
    return contracts.record(offers=contracts.array(HYPOTHESIS, 1 if variant == "previous" else 4))


def request(case, variant, selection=None):
    """Two equal-budget sessions per arm. Pass only the selected signal to commercial scoring."""
    data = packet(case)
    if selection is None:
        if variant == "previous":
            task = """Select at most one observed change with a resilient consequence and intuitive
commercial promise. Explain who might pay, why, and rate trend and confidence from 0 to 10.
Prefer evidence for a sustained trajectory and robust causal link. Omit unpromising changes."""
        else:
            task = (
                policy.skill("assess-signal-substantiality")
                + """
Select at most one qualifying change. Record dimensions in rationale and put S in score."""
            )
        return RULES + task + "\n" + json.dumps(data), SELECT

    signal = selection["signals"][0]
    data["selected"] = {"observation": signal["observation"], "ids": signal["ids"]}
    data["profile"] = policy.founder()
    data["requirements"] = policy.requirements()
    if variant == "previous":
        task = """Compare possible responses. Return the single best defensible offer.
If B is below 7 leave C null because full competition scoring is skipped."""
    else:
        task = """Trace consequences and compare up to two distinct mechanisms.
For each, retain up to two distinct offers. Score B and C for every retained combination."""
    task += """
Explain which condition creates the gain, a plausible response, a rival explanation or substitute
and whether this founder could capture it. Separate historical opportunity from founder feasibility.
Give B for demand and delivery and C for competitive access from 0 to 10. Higher C means weaker rivals.
Use B 7+ only with credible demand and positive owner economics. Flag missing evidence in the reasons."""
    return RULES + task + "\n" + json.dumps(data), _commercial_schema(variant)


def _qualifies(variant, selection):
    if not selection["signals"]:
        return False
    row = selection["signals"][0]
    if variant == "previous":
        return row["score"] >= 5
    return (row["score"] >= 4 and row["confidence"] >= 5) or (
        row["score"] >= 7 and row["confidence"] >= 2
    )


def run(cases, worker=codex_worker.run_session):
    results = {}
    stop = threading.Event()
    with TemporaryDirectory() as folder:

        def ask(prompt, schema):
            output = Path(folder) / "format.json"
            output.write_text(json.dumps(schema), encoding="utf-8")
            answer, _ = worker(prompt, schema=output, stop=stop, timeout=600, live=False)
            contracts.validate(answer, schema)
            return answer

        for case in cases:
            results[case["id"]] = answers = {}
            for variant in VARIANTS:
                selection = ask(*request(case, variant))
                response = {"offers": []}
                if _qualifies(variant, selection):
                    response = ask(*request(case, variant, selection))
                answers[variant] = {**selection, **response}
    return results


def _contains(words, terms):
    return any(re.search(r"\b" + re.escape(term), words, re.IGNORECASE) for term in terms)


def grade(case, variant, answer):
    """Score only transparent proxies. Check factual support manually against the packets."""
    schema = _commercial_schema(variant)
    contracts.validate(
        answer,
        contracts.record(signals=SELECT["properties"]["signals"], offers=schema["properties"]["offers"]),
    )
    signals, offers = answer["signals"], answer["offers"]
    if offers and not _qualifies(variant, answer):
        raise ValueError("Offer supplied for an unselected signal.")
    for offer in offers:
        skipped = variant == "previous" and offer["b"] < 7
        if skipped != (offer["c"] is None):
            raise ValueError("Competition score is inconsistent with this method.")

    key = case["holdout"]
    evidence = {f["id"] for f in case["evidence"]}
    invalid = [r for r in signals + offers if not r["ids"] or not set(r["ids"]) <= evidence]
    valid = [o for o in offers if o not in invalid]
    mechanisms = [o["mechanism"] + " " + o["offer"] for o in valid]
    return {
        "signal_terms": bool(
            signals and signals[0] not in invalid and _contains(signals[0]["observation"], key["signal"])
        ),
        "mechanism_terms": any(
            all(_contains(m, terms) for terms in key["mechanism"]) for m in mechanisms
        ),
        "rival_terms": any(_contains(o["rival"], key["rival"]) for o in valid),
        "distinct_offer_labels": len({o["offer"].casefold().strip() for o in valid}),
        "missing_or_unknown_citations": len(invalid),
        "founder_judgments": [o["owner_path"] for o in valid],
    }


def compare(cases, responses):
    if set(responses) != {case["id"] for case in cases}:
        raise ValueError("Expected complete responses for the selected cases.")
    report = {}
    for case in cases:
        answers = responses[case["id"]]
        if set(answers) != set(VARIANTS):
            raise ValueError("Each case requires both research methods.")
        report[case["id"]] = {v: grade(case, v, answers[v]) for v in VARIANTS}
        report[case["id"]]["holdout"] = case["holdout"]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=(1, 2), default=2, help="Distinct niches")
    parser.add_argument("--output-dir", type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--responses", type=Path, help="Grade saved responses offline")
    actions.add_argument("--live", action="store_true", help="Spend Codex quota. No web searches.")
    args = parser.parse_args(argv)
    if args.live and args.output_dir is None:
        parser.error("--live requires --output-dir for the paired responses.")
    try:
        cases = episodes(args.limit)
        output = "packets.json"
        if args.responses or args.live:
            if args.live:
                responses = run(cases)
            else:
                responses = json.loads(args.responses.read_text(encoding="utf-8"))
            result = compare(cases, responses)
            output = "comparison.json"
        else:
            result = {case["id"]: {v: request(case, v)[0] for v in VARIANTS} for case in cases}
        if args.output_dir:
            args.output_dir.mkdir(parents=True, exist_ok=True)
            if args.live:
                (args.output_dir / "responses.json").write_text(
                    json.dumps(responses, indent=2), encoding="utf-8"
                )
            (args.output_dir / output).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
    except (OSError, KeyError, ValueError, TypeError, codex_worker.WorkerError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
