"""Check the model's declared evidence against the project rules. Never adjust a score."""

from . import economics
from .codex_worker import WorkerError

# This boundary governs evidence requirements. It never suppresses competition research.
CREDIBLE = 7
BUSINESS_LIMITS = {
    "excluded": (0, 0),
    "no_offer": (0, 0),
    "payer": (1, 6),
    "volume": (1, 6),
    "margin": (1, 6),
    "delivery": (1, 6),
    "credible": (7, 8),
    "direct": (9, 10),
}
COMPETITION_LIMITS = {"inconclusive": (5, 5), "barrier": (0, 6), "assessed": (0, 10)}


def _check(stage, label, score, limits):
    if not isinstance(label, str) or label not in limits:
        raise WorkerError(f"Invalid {stage} review.")
    lo, hi = limits[label]
    if not lo <= score <= hi:
        raise WorkerError(f"The {stage} score contradicts its evidence or guardrail.")


def check(scores, review):
    """Return derived financials when a defensible estimate was supplied."""
    if not isinstance(review, dict) or set(review) != {"business", "competition", "economics"}:
        raise WorkerError("Missing or incomplete scoring review.")
    if (
        not isinstance(scores, (list, tuple))
        or len(scores) != 3
        or any(type(n) is not int or not 0 <= n <= 10 for n in scores)
    ):
        raise WorkerError("Expected three integer scores from 0 to 10.")
    _, b, c = scores
    _check("business", review["business"], b, BUSINESS_LIMITS)
    _check("competition", review["competition"], c, COMPETITION_LIMITS)
    inputs = review["economics"]
    if inputs is None:
        if b >= CREDIBLE:
            raise WorkerError("Qualifying business score without economic assumptions.")
        return None
    if not b:
        raise WorkerError("Unexpected economics for an excluded or missing business.")
    try:
        estimate = economics.assess(inputs)
    except ValueError as exc:
        raise WorkerError("Invalid economic assumptions.") from exc
    if b >= CREDIBLE and estimate["owner_income_eur"] <= 0:
        raise WorkerError("Qualifying business score with no positive owner income.")
    if b >= 9 and (inputs["downside_units"] >= inputs["units"] or estimate["downside_income_eur"] <= 0):
        raise WorkerError("Top business score without a viable lower-volume scenario.")
    # The personal income reference is a benchmark, not an automatic exclusion.
    return {"assumptions": inputs, **estimate}
