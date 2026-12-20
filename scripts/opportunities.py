"""Identify the transferable condition that makes action worthwhile."""

from pathlib import Path

from .classification import LEVELS, SEPARATOR, Taxonomy

__all__ = ["LEVELS", "SEPARATOR", "category_info", "children", "context", "resolve", "validate_match"]

CATALOGUE = Path(__file__).resolve().parents[1] / "business_opportunities.json"
_taxonomy = Taxonomy("business opportunity", CATALOGUE)
resolve = _taxonomy.resolve
children = _taxonomy.children
category_info = _taxonomy.category_info
validate_match = _taxonomy.validate_match

MATCH_RULES = """Stay within catalogue.requested if set. Test the causal pattern independently
of industry and offer. Explain in match.reason what would change if
the key condition disappeared and what evidence would weaken the explanation.
For early positioning compare preparing now with waiting. Neither a growing
market alone nor an offer label establishes a match. Any proposed opportunity
type must generalize to other industries and ways of meeting the need.
"""


def context(path: str) -> dict:
    selection = _taxonomy.context(path)
    info = category_info(path.split(SEPARATOR, 1)[0])
    return {**selection, **{k: info[k] for k in ("signal", "question_to_test", "weakening_evidence")}}


def fingerprint(opportunity_path: str) -> bytes:
    return _taxonomy.fingerprint(context(opportunity_path), MATCH_RULES)
