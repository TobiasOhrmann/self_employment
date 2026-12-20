"""Verify the transferable patterns, concrete illustrations and historical evidence offline."""

import json
import unittest
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from scripts import ideas, opportunities
from scripts.codex_worker import WorkerError

ROOT = Path(__file__).resolve().parents[1]


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def _read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"), object_pairs_hook=_unique)


class OpportunityCatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        catalogue = _read("business_opportunities.json")
        cls.meta = catalogue["metadata"]
        cls.tree = catalogue["tree"]
        history = _read(cls.meta["companion"]["case_file"])
        cls.history = history["metadata"]
        cls.cases = history["cases"]
        cls.paths = {
            f"{category} / {family} / {group} / {leaf}"
            for category, families in cls.tree.items()
            for family, groups in families.items()
            for group, leaves in groups.items()
            for leaf in leaves
        }

    def test_complete_tree_and_category_boundaries(self):
        self.assertEqual(self.meta["levels"], ["category", "family", "group", "type"])
        index = self.meta["category_index"]
        self.assertEqual([entry["category"] for entry in index], list(self.tree))
        counts = Counter()
        seen = set()

        def check(label, kind):
            self.assertTrue(label and label.strip() == label)
            self.assertNotIn("/", label)
            self.assertNotIn(label.casefold(), seen, label)
            seen.add(label.casefold())
            counts[kind] += 1

        for entry in index:
            name = entry["category"]
            check(name, "categories")
            for field in (
                "inclusion_test",
                "boundary",
                "signal",
                "question_to_test",
                "weakening_evidence",
            ):
                self.assertTrue(entry[field].strip(), name)
            self.assertTrue(entry["search_terms"])
            start = counts["types"]
            self.assertTrue(self.tree[name])
            for family, groups in self.tree[name].items():
                check(family, "families")
                self.assertTrue(groups)
                for group, leaves in groups.items():
                    check(group, "groups")
                    self.assertIsInstance(leaves, list)
                    self.assertTrue(leaves)
                    for leaf in leaves:
                        check(leaf, "types")
            self.assertEqual(entry["types"], counts["types"] - start)
        self.assertEqual(counts, self.meta["counts"])
        self.assertEqual(len(self.paths), counts["types"])

    def test_examples_and_cases_resolve(self):
        self.assertEqual(self.history["catalogue"], "business_opportunities.json")
        for records in (self.meta["classification_examples"], self.cases):
            covered = set()
            for row in records:
                self.assertTrue(row["hypothesis"].strip())
                self.assertIn(row["path"], self.paths, row["path"])
                covered.add(row["path"].split(" / ", 1)[0])
            self.assertEqual(covered, set(self.tree))

    def test_situations_are_illustrations_and_do_not_restrict_the_selection(self):
        examples = _read(self.meta["companion"]["example_file"])
        self.assertEqual(examples["metadata"]["catalogue"], "business_opportunities.json")
        self.assertEqual(set(examples["examples"]), self.paths)
        situations = [s for rows in examples["examples"].values() for s in rows]
        self.assertEqual(len(set(situations)), examples["metadata"]["count"])
        self.assertEqual(len(situations), len(set(situations)))
        self.assertTrue(all(examples["examples"].values()))
        self.assertFalse(set(situations) & {path.rsplit(" / ", 1)[1] for path in self.paths})
        for path in self.paths:
            self.assertEqual(opportunities.resolve(path.rsplit(" / ", 1)[1]), path)
        for phrase in ("Demand forecasts", "Bread wheat", "Test equipment limits product release"):
            with self.assertRaises(ValueError):
                opportunities.resolve(phrase)

    def test_starter_aliases_and_independent_subtrees(self):
        for term, category in (
            ("early entry", "Early positioning"),
            ("bottleneck", "Bottlenecks and scarce capacity"),
            ("zeitgeist", "Culture, identity and experience"),
        ):
            self.assertEqual(opportunities.resolve(term.upper()), category)
            self.assertEqual(opportunities.context(category)["subtree"], self.tree[category])
            with self.assertRaises(ValueError):
                ideas.resolve(term)
        self.assertIsNone(opportunities.resolve(None))
        for name in (
            "",
            " ",
            "early entry / Unknown",
            "Learning before demand grows / Customer learning",
        ):
            with self.assertRaises(ValueError):
                opportunities.resolve(name)

    def test_selection_rejects_misclassified_and_broadened_paths(self):
        path = opportunities.resolve("One saturated step caps completion")
        parts = tuple(path.split(" / "))
        match = {"path": path, "proposed_type": None, "reason": "A queue limits completed orders."}
        for i, label in enumerate(parts):
            selection = " / ".join(parts[: i + 1])
            self.assertIn(label, opportunities.children(parts[:i]))
            self.assertEqual(opportunities.resolve(label), selection)
            info = opportunities.context(selection)
            self.assertEqual(info["level"], opportunities.LEVELS[i])
            self.assertTrue(info["weakening_evidence"])
            self.assertEqual(opportunities.validate_match(match, selection, required=True), match)
        self.assertIsNone(info["subtree"])
        proposal = match | {"path": parts[0], "proposed_type": "A proposed distinction"}
        self.assertEqual(opportunities.validate_match(proposal, parts[0], required=True), proposal)
        self.assertEqual(opportunities.validate_match(match, None, required=True), match)
        for selection, candidate in (
            (path, proposal),
            (None, None),
            (path, None),
            (parts[0], proposal | {"proposed_type": parts[-1]}),
            (parts[0], match | {"path": ideas.resolve("Demand forecasts")}),
        ):
            with self.assertRaises(WorkerError):
                opportunities.validate_match(candidate, selection, required=True)

    def test_case_provenance_and_coverage_counts(self):
        counts = self.history["counts"]
        self.assertEqual(len(self.cases), counts["cases"])
        self.assertEqual(len({case["name"].casefold() for case in self.cases}), len(self.cases))
        self.assertEqual(len({case["path"] for case in self.cases}), counts["distinct_types"])
        for field in ("outcome", "region"):
            self.assertEqual(Counter(case[field] for case in self.cases), counts[field])
        periods = Counter()
        sources = []
        for case in self.cases:
            self.assertIn(case["outcome"], self.history["outcomes"])
            for field in ("name", "market", "region", "observation", "rival"):
                self.assertTrue(case[field].strip())
            year = case["year"]
            self.assertIsInstance(year, int)
            if year < 1900:
                periods["before 1900"] += 1
            elif year < 1980:
                periods["1900–1979"] += 1
            elif year < 2000:
                periods["1980–1999"] += 1
            else:
                periods["2000 onwards"] += 1
            self.assertTrue(case["sources"])
            sources.extend(case["sources"])
        self.assertEqual(periods, counts["period"])
        self.assertEqual(len(sources), counts["source_links"])
        self.assertEqual(len({s["url"] for s in sources}), counts["distinct_urls"])
        self.assertEqual(Counter(s["kind"] for s in sources), counts["source_kind"])
        for source in sources:
            self.assertIn(source["kind"], self.history["source_kinds"])
            self.assertTrue(source["title"].strip())
            url = urlsplit(source["url"])
            self.assertEqual(url.scheme, "https")
            self.assertTrue(url.hostname)
