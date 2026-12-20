"""Separate the case for gathering more evidence from the commercial shortlist."""

from .codex_worker import WorkerError
from .guardrails import CREDIBLE

TEST_DEMAND = "Test demand"
RATINGS = ("potential", "confidence", "attractiveness")
DEMAND = ("unknown", "negative", "proxy", "direct")
PLAN = ("alternative", "test", "decision_rule")


def check(business, info, sources):
    """Validate a worker's business diagnostics before accepting that stage."""
    if not business:
        if info is not None:
            raise WorkerError("Unexpected validation for an absent or excluded offer.")
        return
    fields = {*RATINGS, "demand", "market_check", *PLAN}
    if not isinstance(info, dict) or set(info) != fields:
        raise WorkerError("Missing or incomplete business validation.")
    for key in RATINGS:
        if type(info[key]) is not int or not 0 <= info[key] <= 10:
            raise WorkerError(f"Invalid validation rating for {key}.")
    demand = info["demand"]
    if demand not in DEMAND or (demand != "unknown" and not sources):
        raise WorkerError("Supply the evidence for the demand classification.")
    if (business >= CREDIBLE and demand == "negative") or (business >= 9 and demand != "direct"):
        raise WorkerError("Business score contradicts the purchasing evidence.")
    for key in ("market_check", *PLAN):
        value = info[key]
        if key in PLAN and value is None and business < 5 and not _exceptional(info):
            continue
        if not isinstance(value, str) or not value.strip():
            raise WorkerError(f"Missing business validation detail for {key}.")


def _exceptional(info):
    return info["potential"] >= 8 and info["attractiveness"] >= 8


def _action(business, competition, info, sources):
    if competition == 0 or info["demand"] == "negative":
        return "Reject"
    if competition is None:
        return "Incomplete"
    if business >= CREDIBLE:
        if business >= 9 and competition >= 7:
            return "Assess execution"
        return "Validate commercially"
    if business < 5:
        return TEST_DEMAND if _exceptional(info) and sources else "Hold"
    if sources and info["potential"] >= 5 and info["attractiveness"] >= 5:
        return TEST_DEMAND
    return "Hold"


def decision(business, competition, info, sources):
    """Derive the next step only from diagnostics without changing the product."""
    if info is None:
        return None
    return {**info, "action": _action(business, competition, info, sources)}


def columns(info):
    """Shared display and export labels, including blank cells for older results."""
    info = info or {}
    return {
        "Next step": info.get("action"),
        "Opportunity potential": info.get("potential"),
        "Evidence confidence": info.get("confidence"),
        "Validation attractiveness": info.get("attractiveness"),
        "Demand evidence": info.get("demand"),
        "Market check": info.get("market_check"),
        "Alternative offer": info.get("alternative"),
        "Validation test": info.get("test"),
        "Decision rule": info.get("decision_rule"),
    }
