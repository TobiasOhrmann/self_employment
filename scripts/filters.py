"""Combine explicit constraints only at the research boundary."""

import re
from collections import Counter
from functools import lru_cache

from . import ideas, opportunities

MATCH_RULES = """Treat the industry as the setting. Explain the opening before choosing an offer.
Leave each unspecified dimension open. Never infer a filter from another selection.
Each requested classification must fit the same case independently. Use the
most specific exact path under each selection, joined by ' / '. For a listed
type set proposed_type to null. For a genuine gap under a broader selection,
give the closest listed parent within it and suggest a new type. Never broaden
an exact type. Explain each fit using its inclusion test and boundary.
Catalogue entries are hypotheses. They supply no evidence of viability.
"""


def resolve(idea=None, opportunity=None):
    """Canonicalize each requested path independently. Omitted filters stay unrestricted."""
    return {"idea_path": ideas.resolve(idea), "opportunity_path": opportunities.resolve(opportunity)}


def paths(record):
    """Pass only selected paths to workers, including on legacy rows without filter columns."""
    data = dict(record)
    return {key: data[key] for key in ("idea_path", "opportunity_path") if data.get(key) is not None}


def summary(record):
    selected = paths(record)
    opportunity = selected.get("opportunity_path")
    idea = selected.get("idea_path")
    pattern = f"Opportunity = {opportunity}" if opportunity else "Any opportunity"
    offer = f"Business idea = {idea}" if idea else "Any business idea"
    return f"{pattern} | {offer}"


def _terms(text):
    return {
        word.removesuffix("s")
        for word in re.findall(r"\w{3,}", text.casefold())
        if word not in {"the", "and", "from", "with", "for", "when", "this", "can", "are", "that"}
    }


@lru_cache(maxsize=4)
def _index(file, modified):
    """Keep the original taxonomy order as a stable tiebreaker."""
    catalogue = ideas if file == ideas.CATALOGUE else opportunities
    groups, counts = [], Counter()
    for category in catalogue.children(()):
        for family in catalogue.children((category,)):
            for group in catalogue.children((category, family)):
                parts = (category, family, group)
                labels = catalogue.children(parts)
                words = _terms(" ".join([*parts, *labels]))
                counts.update(words)
                groups.append((" / ".join(parts), labels, words))
    return groups, counts


def criteria(catalogue, paths):
    """Supply the same category tests for initial matching and later verification."""
    categories = dict.fromkeys(path.split(catalogue.SEPARATOR, 1)[0] for path in paths)
    tests = {}
    for category in categories:
        info = catalogue.category_info(category)
        tests[category] = {
            key: info[key] for key in ("inclusion_test", "boundary", "weakening_evidence") if key in info
        }
    return tests


def options(catalogue, selection, text):
    """Suggest branches and expose all leaves in scope for less obvious matches."""
    file = catalogue.CATALOGUE
    groups, counts = _index(file, file.stat().st_mtime_ns)
    terms = _terms(text)
    choices = {}
    weights = {}
    for parent, labels, words in groups:
        if selection and not (
            parent == selection
            or parent.startswith(selection + " / ")
            or selection.startswith(parent + " / ")
        ):
            continue
        choices[parent] = (
            [selection.split(" / ")[-1]]
            if selection and selection.startswith(parent + " / ")
            else labels
        )
        weights[parent] = sum(1 / counts[t] for t in sorted(words & terms))
    return {
        "requested": selection,
        "suggestions": sorted(weights, key=weights.get, reverse=True)[:12],
        "criteria": criteria(catalogue, choices),
        "groups": choices,
    }
