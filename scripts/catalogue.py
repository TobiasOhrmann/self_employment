"""Resolve industry names to stable, ordered catalogue paths."""

import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

LEVELS = ("sector", "field", "subfield", "niche")
CATALOGUE = Path(__file__).resolve().parents[1] / "industries.json"


@lru_cache(maxsize=1)
def _read_tree(path: Path, modified_ns: int) -> dict:
    """Share one parse across dropdowns and refresh when the catalogue changes."""
    return json.loads(path.read_text(encoding="utf-8"))["tree"]


def _subtree(prefix: tuple[str, ...]):
    if not isinstance(prefix, tuple) or len(prefix) >= len(LEVELS):
        raise ValueError("Expected a tuple of catalogue labels up to subfield depth.")
    node = _read_tree(CATALOGUE, CATALOGUE.stat().st_mtime_ns)
    for level, label in zip(LEVELS, prefix):
        if not isinstance(label, str) or label not in node:
            raise ValueError(f"Unknown {level} {label!r} in the current selection")
        node = node[label]
    return node


def children(prefix: tuple[str, ...] = ()) -> list[str]:
    """Return immediate options in catalogue order for a chain of selected labels."""
    return list(_subtree(prefix))


def niches_under(prefix: tuple[str, ...] = ()) -> list[str]:
    """Expand a section, field or subfield to all fully qualified niche paths."""
    return list(_paths(_subtree(prefix), len(LEVELS), prefix))


def select_subset(paths: list[str], names=(), *, kind="branch") -> list[str]:
    """Resolve full paths or unambiguous leaf names within an existing selection."""
    paths = list(dict.fromkeys(paths))
    if not names:
        return paths

    lookup = defaultdict(set)
    for path in paths:
        lookup[path.casefold()].add(path)
        lookup[path.rsplit(" / ", 1)[-1].casefold()].add(path)

    selected = set()
    for name in names:
        key = " / ".join(part.strip() for part in name.split("/")).casefold()
        matches = lookup[key]
        if not matches:
            raise ValueError(f"Unknown {kind} {name!r} in the current selection")
        if len(matches) > 1:
            choices = " or ".join(sorted(matches))
            raise ValueError(f"Ambiguous {kind} {name!r}. Use a full path such as {choices}")
        selected.update(matches)
    return [path for path in paths if path in selected]


def _paths(node, depth, prefix=()):
    # Sectors, fields and subfields are dictionary keys. Niches are list entries.
    for label in node:
        parts = (*prefix, label)
        if len(parts) == depth:
            yield " / ".join(parts)
        else:
            yield from _paths(node[label], depth, parts)


def select_paths(level="field", *, sectors=(), branches=(), limit=None) -> list[str]:
    """Filter by sector before resolving branches and applying the path limit."""
    if level not in LEVELS:
        raise ValueError(f"Unknown level {level!r}. Choose from {', '.join(LEVELS)}")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("The branch limit must be a positive integer")
    tree = _subtree(())
    roots = select_subset(list(tree), sectors, kind="sector")
    paths = _paths({root: tree[root] for root in roots}, LEVELS.index(level) + 1)
    return select_subset(list(paths), branches)[:limit]
