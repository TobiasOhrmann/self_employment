"""Read the branch screener's completed Discovery candidates from stdin. Never write a run."""

import argparse
import json
import sys

from . import ranking


def winning_tuple(candidates):
    if not isinstance(candidates, list):
        raise TypeError("Supply the list of completed Discovery candidates.")
    signals = {}
    seen = set()
    for row in candidates:
        if not isinstance(row, dict) or row.get("status") not in ("assessed", "excluded"):
            raise ValueError("Do not report a tuple from incomplete research.")
        if row["status"] == "excluded":
            continue
        if not all(isinstance(row.get(k), str) and row[k] for k in ("id", "signal_id")):
            raise ValueError("Expected stable candidate and signal IDs.")
        if row["id"] in seen:
            raise ValueError("Duplicate candidate.")
        seen.add(row["id"])
        if any(type(row.get(k)) is not int or not 0 <= row[k] <= 10 for k in ranking.COMPONENTS):
            raise ValueError("Expected integer scores from 0 to 10.")
        if signals.setdefault(row["signal_id"], row["s"]) != row["s"]:
            raise ValueError("All offers for one signal need the same S.")
        if row["b"] and (
            not isinstance(row.get("validation"), dict)
            or row["validation"].get("demand") not in ("unknown", "negative", "proxy", "direct")
        ):
            raise ValueError("Expected a demand assessment.")
    eligible = ranking.ranked(candidates)
    if not eligible:
        return "(0,0,0)"
    best = eligible[0]
    if not best.get("review"):
        raise ValueError("Review the leader before returning its scores.")
    return f"({best['s']},{best['b']},{best['c']})"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        print(winning_tuple(json.load(sys.stdin)))
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
