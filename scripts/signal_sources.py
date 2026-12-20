"""Choose complementary starting points for Discovery without performing network requests."""

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import catalogue, source_connectors

CATALOGUE = Path(__file__).resolve().parents[1] / "signal_sources.json"
ALL_INDUSTRIES = "All industries"


@lru_cache(maxsize=1)
def _read(path, modified_ns):
    return json.loads(path.read_text(encoding="utf-8"))


def _catalogue():
    return _read(CATALOGUE, CATALOGUE.stat().st_mtime_ns)


def family_ids() -> set[str]:
    return set(_catalogue()["families"])


def fingerprint() -> str:
    """Only factual research context affects reusable observations."""
    data = _catalogue()
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for name in (
        "families",
        "languages",
        "perspectives",
        "industries",
        "public_feeds",
        "public_apis",
        "publication_schedules",
        "restrictions",
        "metadata",
    ):
        digest.update(json.dumps(data.get(name), sort_keys=True).encode())
    digest.update(json.dumps(data.get("examples_by_path", {}).get("industries", {})).encode())
    tree = json.loads(catalogue.CATALOGUE.read_text(encoding="utf-8")).get("tree", {})
    digest.update(json.dumps(tree).encode())
    return digest.hexdigest()


def freshness_days(family):
    """The conservative default for unclassified sources is a single day."""
    return _catalogue()["families"].get(family, {}).get("freshness_days", 1)


def _languages(data, countries):
    if len(countries) == 1:
        local = data["languages"][countries[0]]
    elif countries:
        local = ["local languages of affected EU member states"]
    else:
        local = ["local languages of the requested market"]
    return list(dict.fromkeys([*local, "English"]))


def _context(scope, turn):
    """Sample terminology evenly across siblings, varying the start on later runs."""
    parts = [] if scope == ALL_INDUSTRIES else scope.split(" / ")
    ancestors = [" / ".join(parts[:end]) for end in range(len(parts), 0, -1)]
    try:
        children = catalogue.children(tuple(parts)) if len(parts) < 4 else []
    except ValueError:
        children = []  # A direct skill can supply free text.
    count = min(12, len(children))
    terms = [children[(i * len(children) // count + turn) % len(children)] for i in range(count)]
    return ancestors, terms


def build_plan(scope: str, market: str, idea_path=None, *, opportunity_path=None, history=()) -> dict:
    """Accept legacy filter arguments without ever using them for neutral routing."""
    data = _catalogue()
    families = data["families"]
    countries = source_connectors.eu_countries(market)
    history = list(history)
    last_attempt = {key: i for i, attempted in enumerate(history) for key in attempted}
    ancestors, terms = _context(scope, len(history))
    examples = [data["examples_by_path"]["industries"].get(path, {}) for path in ancestors]
    relevance = Counter()
    for depth, path in enumerate(ancestors):
        for rank, key in enumerate(data["industries"].get(path, ())):
            relevance[key] += 1 / ((1 + rank) * (1 + depth))
    words = set(re.findall(r"\w+", " ".join([scope, *terms]).casefold()))
    for key, row in families.items():
        relevance[key] += 0.25 * len(words.intersection(row["match_terms"].split()))

    # Only public, locally configured adapters are considered. Leads are temporary.
    connectors = {}
    if scope and scope != ALL_INDUSTRIES:
        for key, family in families.items():
            name = family.get("connector")
            if name and (name != "ted" or countries):
                connectors[key] = name
        for registry, prefix in (("public_feeds", "feed:"), ("public_apis", "")):
            for name, config in data[registry].items():
                if config.get("section") and config["section"] not in ancestors:
                    continue
                if source_connectors.market_matches(config["market"], market):
                    connectors.setdefault(config["family"], prefix + name)

    def entry(key, role):
        family = families[key]
        sources = [group[key] for group in examples if key in group]
        if countries:
            sources.extend(family.get("eu_sources", []))
        sources.extend(family["sources"])
        return {
            "id": key,
            "role": role,
            "sources": list(dict.fromkeys(sources)),
            "connector": connectors.get(key),
            "retention": family.get("retention", data["metadata"]["retention"]),
            **{k: family[k] for k in ("name", "access", "delay", "bias", "guide", "freshness_days")},
        }

    # Priority lists partition all families. Every specialist is eligible, even
    # without a specific profile. Rotate less obvious starting points by actual
    # search history instead of favouring families that previously yielded hits.
    scouts = {}
    fraction = data["metadata"]["exploration_fraction"]
    assigned = rotated = 0
    for lens, profile in data["perspectives"].items():
        ordered = sorted(profile["priority"], key=lambda key: -relevance[key])
        remaining = ordered[3:]
        shift = len(history) % len(remaining)
        candidates = remaining[shift:] + remaining[:shift]
        candidates.sort(key=lambda key: last_attempt.get(key, -1))
        assigned += len(ordered)
        n = round(assigned * fraction) - rotated
        rotated += n
        rotation = candidates[:n]
        scouts[lens] = [entry(k, "priority") for k in ordered[:3]]
        scouts[lens].extend(entry(k, "complementary") for k in remaining if k not in rotation)
        scouts[lens].extend(entry(k, "rotation") for k in rotation)
    assignments = [e["id"] for entries in scouts.values() for e in entries]
    if len(assignments) != len(families) or set(assignments) != set(families):
        raise ValueError("Assign each source family to exactly one perspective.")
    return {
        "languages": _languages(data, countries),
        "terms": terms,
        "exploration_fraction": fraction,
        "restrictions": dict(data["restrictions"]),
        "scouts": scouts,
        "excluded": [],
    }
