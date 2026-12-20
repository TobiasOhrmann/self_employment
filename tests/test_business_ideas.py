"""Check the idea catalogue, selection boundaries and worker classifications."""

import json
import unittest
from pathlib import Path

from scripts import ideas
from scripts.codex_worker import WorkerError

CATALOGUE = Path(__file__).resolve().parents[1] / "business_ideas.json"
TOOL = (
    "Software and computational tools",
    "Data science and mathematical software",
    "Prediction and estimation",
    "Time series forecasting tools",
)
PATH = " / ".join(TOOL)
GROUP = " / ".join(TOOL[:3])


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key in the business idea catalogue.")
    return result


class BusinessIdeaCatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads(CATALOGUE.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        cls.metadata = data["metadata"]
        cls.tree = data["tree"]

    def test_complete_paths_and_category_index(self):
        self.assertEqual(self.metadata["levels"], ["category", "family", "group", "type"])
        index = self.metadata["category_index"]
        self.assertEqual([row["category"] for row in index], list(self.tree))
        counts = dict.fromkeys(("categories", "families", "groups", "types"), 0)
        seen = set()

        def check(label, level):
            self.assertIsInstance(label, str)
            self.assertTrue(label and label == label.strip())
            self.assertNotIn(" / ", label)
            self.assertNotIn(label.casefold(), seen, label)
            seen.add(label.casefold())
            counts[level] += 1

        for entry in index:
            category = entry["category"]
            check(category, "categories")
            for key in ("inclusion_test", "boundary", "question_to_test"):
                self.assertTrue(entry[key].strip())
            before = counts["types"]
            self.assertTrue(self.tree[category])
            for family, groups in self.tree[category].items():
                check(family, "families")
                self.assertTrue(groups)
                for group, types in groups.items():
                    check(group, "groups")
                    self.assertIsInstance(types, list)
                    self.assertTrue(types)
                    for name in types:
                        check(name, "types")
            self.assertEqual(entry["types"], counts["types"] - before)
        self.assertEqual(self.metadata["counts"], counts)

    def test_examples_resolve_and_cover_every_category(self):
        examples = self.metadata["classification_examples"]
        offers = set()
        covered = set()
        for example in examples:
            offer = example["offer"].strip()
            self.assertTrue(offer)
            self.assertNotIn(offer, offers)
            offers.add(offer)
            category, family, group, name = example["path"].split(" / ")
            self.assertIn(name, self.tree[category][family][group])
            covered.add(category)
        self.assertEqual(covered, set(self.tree))


class IdeaSelectionTests(unittest.TestCase):
    def test_select_by_label_or_path_at_each_depth(self):
        self.assertIsNone(ideas.resolve(None))
        for i, label in enumerate(TOOL):
            with self.subTest(level=label):
                path = " / ".join(TOOL[: i + 1])
                self.assertIn(label, ideas.children(TOOL[:i]))
                self.assertEqual(ideas.resolve(label), path)
                self.assertEqual(ideas.resolve(" /".join(TOOL[: i + 1]).upper()), path)
                context = ideas.context(path)
                self.assertEqual(context["path"], path)
                self.assertEqual(context["level"], ideas.LEVELS[i])
                self.assertTrue(context["inclusion_test"])
                self.assertTrue(context["boundary"])
                if i < 3:
                    self.assertEqual(list(context["subtree"]), ideas.children(TOOL[: i + 1]))
                else:
                    self.assertIsNone(context["subtree"])

    def test_invalid_inputs_never_broaden_the_filter(self):
        for bad in ("", " ", "Unknown", TOOL[1] + " / " + TOOL[2], GROUP + " / Demand forecasts"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ideas.resolve(bad)
        for bad in (TOOL, (TOOL[0], TOOL[2]), ("",), "bad"):
            with self.subTest(prefix=bad), self.assertRaises(ValueError):
                ideas.children(bad)

    def test_match_requires_a_listed_leaf_or_a_new_type_under_a_selected_parent(self):
        match = {"path": PATH, "proposed_type": None, "reason": "The buyer runs the model."}
        proposed = match | {"path": GROUP, "proposed_type": "Crop stress trajectory tools"}
        for scope in (TOOL[0], GROUP, PATH):
            self.assertEqual(ideas.validate_match(match, scope, required=True), match)
        self.assertEqual(ideas.validate_match(proposed, TOOL[0], required=True), proposed)
        self.assertIsNone(ideas.validate_match(None, PATH, required=False))
        self.assertEqual(ideas.validate_match(match, None, required=True), match)
        self.assertEqual(ideas.validate_match(proposed, None, required=True), proposed)
        for scope, wrong in (
            (None, None),
            (GROUP, None),
            (GROUP, match | {"reason": " "}),
            (GROUP, match | {"path": GROUP}),
            (GROUP, match | {"path": GROUP + " / Fictional type"}),
            (GROUP, match | {"path": ideas.resolve("Demand forecasts")}),
            (GROUP, proposed | {"proposed_type": "Demand forecasts"}),
            (GROUP, proposed | {"path": TOOL[0]}),
            (PATH, proposed),
            (PATH, proposed | {"path": PATH}),
        ):
            with self.subTest(scope=scope, wrong=wrong), self.assertRaises(WorkerError):
                ideas.validate_match(wrong, scope, required=True)
