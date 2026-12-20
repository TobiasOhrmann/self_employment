"""Deterministic Discovery ranking. Diagnostics do not add points to a product."""

from math import prod

COMPONENTS = ("s", "b", "c")


def _key(row):
    return (-row["product"], -row["b"], -row["s"], -row["c"], row["id"])


def ranked(candidates):
    """Return eligible rows in rank order, leaving persisted observations untouched."""
    eligible = []
    for row in candidates:
        info = row.get("validation") or {}
        if row.get("status") != "assessed" or info.get("demand") not in {"direct", "proxy", "unknown"}:
            continue
        scores = [row.get(k) for k in COMPONENTS]
        if all(type(n) is int and 1 <= n <= 10 for n in scores):
            eligible.append({**row, "product": prod(scores)})
    return sorted(eligible, key=_key)


def _scenarios(rows, deltas):
    """Move S for an entire signal. Move commercial components only for a single offer."""
    for key in COMPONENTS:
        group = "signal_id" if key == "s" else "id"
        for identifier in dict.fromkeys(row[group] for row in rows):
            for delta in deltas:
                changed = [
                    row | {key: max(0, min(10, row[key] + delta))} if row[group] == identifier else row
                    for row in rows
                ]
                yield ranked(changed)[:3]


def challengers(candidates):
    """Review leaders and at most three outsiders that could enter on a one-point improvement."""
    rows = ranked(candidates)
    if len(rows) <= 3:
        return rows
    possible = {row["id"] for top in _scenarios(rows, [1]) for row in top}
    return [row for row in rows if row["id"] in possible][:6]


def sensitivity(candidates):
    """Report each product's one-point range and whether top-three membership could change."""
    rows = ranked(candidates)
    leaders = {row["id"] for row in rows[:3]}
    unstable = set()
    for top in _scenarios(rows, [-1, 1]):
        unstable.update(leaders ^ {row["id"] for row in top})
    bounds = {}
    for row in rows:
        scores = [row[k] for k in COMPONENTS]
        delta = row["product"] // min(scores)
        bounds[row["id"]] = {
            "low": row["product"] - delta,
            "high": row["product"] + delta if min(scores) < 10 else row["product"],
            "unstable": row["id"] in unstable,
        }
    return bounds
