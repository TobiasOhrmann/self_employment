"""Shared mechanics for independent four-level research catalogues."""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .codex_worker import WorkerError

LEVELS = ("category", "family", "group", "type")
SEPARATOR = " / "


@dataclass(frozen=True)
class _Catalogue:
    tree: dict
    categories: dict
    lookup: dict[str, set[str]]
    labels_digest: bytes


@lru_cache(maxsize=2)
def _read(path, modified_ns):
    data = json.loads(path.read_text(encoding="utf-8"))
    categories = {entry["category"]: entry for entry in data["metadata"]["category_index"]}
    lookup = {}

    def index(node, prefix):
        for label in node:
            parts = (*prefix, label)
            full = SEPARATOR.join(parts)
            for name in (full, label):
                lookup.setdefault(name.casefold(), set()).add(full)
            if len(parts) < len(LEVELS):
                index(node[label], parts)

    index(data["tree"], ())
    for alias, category in data["metadata"].get("aliases", {}).items():
        if category not in categories or alias.casefold() in lookup:
            raise ValueError(f"Invalid category alias {alias!r} in {path.name}.")
        lookup[alias.casefold()] = {category}
    labels = sorted(key for key in lookup if SEPARATOR not in key)
    labels_digest = hashlib.sha256(json.dumps(labels).encode()).digest()
    return _Catalogue(data["tree"], categories, lookup, labels_digest)


@dataclass(frozen=True)
class Taxonomy:
    name: str
    file: Path

    @property
    def catalogue(self):
        return _read(self.file, self.file.stat().st_mtime_ns)

    def resolve(self, value: str | None) -> str | None:
        """Only omission is unrestricted. A partial path must start at the category."""
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Specify a {self.name} label or path, or omit the filter.")
        key = SEPARATOR.join(part.strip() for part in value.split("/")).casefold()
        matches = self.catalogue.lookup.get(key)
        if not matches:
            raise ValueError(f"Unknown {self.name} {value!r}. Check the label or path.")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous {self.name} {value!r}. Supply the full path.")
        return next(iter(matches))

    def _subtree(self, prefix):
        node = self.catalogue.tree
        for level, label in zip(LEVELS, prefix):
            if not isinstance(label, str) or label not in node:
                raise ValueError(f"Unknown {self.name} {level} {label!r} in the current selection.")
            node = node[label] if isinstance(node, dict) else None
        return node

    def children(self, prefix: tuple[str, ...] = ()) -> list[str]:
        if not isinstance(prefix, tuple) or len(prefix) >= len(LEVELS):
            raise ValueError(f"Expected {self.name} labels up to group depth.")
        return list(self._subtree(prefix))

    def category_info(self, category: str) -> dict:
        return dict(self.catalogue.categories[category])

    def context(self, path: str) -> dict:
        """Supply just the selected subtree and the criteria for classifying it."""
        parts = path.split(SEPARATOR)
        if not 1 <= len(parts) <= len(LEVELS):
            raise ValueError(f"Invalid {self.name} path.")
        subtree = self._subtree(parts)
        info = self.category_info(parts[0])
        return {
            "path": path,
            "level": LEVELS[len(parts) - 1],
            "inclusion_test": info["inclusion_test"],
            "boundary": info["boundary"],
            "subtree": subtree,
        }

    def fingerprint(self, selection, rules):
        digest = hashlib.sha256(rules.encode())
        digest.update(json.dumps(selection, ensure_ascii=False).encode())
        if selection["level"] != "type":
            # A proposed name must be new within this catalogue only.
            digest.update(self.catalogue.labels_digest)
        return digest.digest()

    def validate_match(self, match, selection, *, required):
        """Check structure and containment. Researchers judge semantic fit from evidence."""
        if not required:
            if match is not None:
                raise WorkerError(f"Unexpected {self.name} classification.")
            return None
        if not isinstance(match, dict) or set(match) != {"path", "proposed_type", "reason"}:
            raise WorkerError(f"Expected a {self.name} classification.")
        path, proposed, reason = match["path"], match["proposed_type"], match["reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise WorkerError(f"Explain the fit to the selected {self.name}.")
        if (
            not isinstance(path, str)
            or selection is not None
            and not (path == selection or path.startswith(selection + SEPARATOR))
        ):
            raise WorkerError(f"{self.name.capitalize()} outside the selected path.")
        lookup = self.catalogue.lookup
        if path not in lookup.get(path.casefold(), ()):
            raise WorkerError(f"Unknown {self.name} path.")
        is_type = path.count(SEPARATOR) == len(LEVELS) - 1
        if proposed is None:
            if not is_type:
                raise WorkerError("Supply a listed type or propose a new type under the matched parent.")
        else:
            if is_type or not isinstance(proposed, str) or not proposed.strip():
                raise WorkerError("A proposed type needs a name and a valid parent.")
            proposed = proposed.strip()
            if "/" in proposed or proposed.casefold() in lookup:
                raise WorkerError("A proposed type must be a new label.")
        return {"path": path, "proposed_type": proposed, "reason": reason.strip()}
