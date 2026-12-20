"""Classify the primary offer or source of return independently of its setting."""

from pathlib import Path

from .classification import LEVELS, SEPARATOR, Taxonomy

__all__ = ["LEVELS", "SEPARATOR", "category_info", "children", "context", "resolve", "validate_match"]

CATALOGUE = Path(__file__).resolve().parents[1] / "business_ideas.json"
_taxonomy = Taxonomy("business idea", CATALOGUE)
resolve = _taxonomy.resolve
children = _taxonomy.children
category_info = _taxonomy.category_info
context = _taxonomy.context
validate_match = _taxonomy.validate_match

MATCH_RULES = """Each input match describes the fixed opportunity. For each offer return
its own match within catalogue.requested if set. Classify the primary benefit
the payer buys or the source of the owner's return. An internal tool, payment
model or incidental feature cannot establish a match. Classify independently
purchasable offers separately.
"""


def fingerprint(idea_path: str) -> bytes:
    return _taxonomy.fingerprint(context(idea_path), MATCH_RULES)
