"""Offline catalogue checks. These tests never dispatch research workers."""

import json
import unittest
from unittest.mock import patch

from scripts import catalogue, ideas, opportunities, source_coverage
from scripts import signal_sources as sources

NETWORKS = "Energy and utilities / Electricity networks"
EU = "European Union"


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate key in signal source catalogue.")
    return dict(pairs)


def _assigned(plan):
    return {entry["id"] for entries in plan["scouts"].values() for entry in entries}


class SourceLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(sources.CATALOGUE.read_text(encoding="utf-8"), object_pairs_hook=_unique)

    def test_source_definitions_and_specialist_routes(self):
        ids = sources.family_ids()
        self.assertEqual(len(ids), 20)
        priority = []
        for profile in self.data["perspectives"].values():
            groups = profile["priority"] + profile["complementary"]
            self.assertEqual(len(groups), len(set(groups)))
            self.assertTrue(set(groups) <= ids)
            priority.extend(profile["priority"])
        self.assertCountEqual(priority, ids)
        self.assertEqual(set(self.data["languages"]), set(sources.source_connectors.eu_countries(EU)))
        self.assertEqual(
            set(self.data["restrictions"]), {"X", "Instagram", "TikTok", "YouTube", "Reddit"}
        )
        for source in self.data["families"].values():
            for key in ("name", "access", "delay", "guide", "bias", "match_terms"):
                self.assertTrue(source[key].strip())
            self.assertTrue(source["sources"])
            self.assertGreater(source["freshness_days"], 0)
            self.assertIn(source.get("connector"), (None, "ted", "openalex", "youtube"))

    def test_each_source_profile_matches_its_own_catalogue(self):
        profiles = self.data["industries"]
        self.assertEqual({name for name in profiles if " / " not in name}, set(catalogue.children()))
        for path in profiles:
            *prefix, label = path.split(" / ")
            self.assertIn(label, catalogue.children(tuple(prefix)))
        for axis, tree in (("ideas", ideas), ("opportunities", opportunities)):
            self.assertEqual({key for key in self.data[axis] if " / " not in key}, set(tree.children()))
            for path in self.data[axis]:
                self.assertEqual(tree.resolve(path), path)
        for axis in ("industries", "ideas", "opportunities"):
            for families in self.data[axis].values():
                self.assertTrue(families)
                self.assertEqual(len(set(families)), len(families))
                self.assertTrue(set(families) <= sources.family_ids())
            for path, examples in self.data["examples_by_path"][axis].items():
                self.assertIn(path, self.data[axis])
                self.assertTrue(set(examples) <= sources.family_ids())

    def test_neutral_plan_has_no_commercial_influence(self):
        pattern = opportunities.resolve("One saturated step caps completion")
        idea = ideas.resolve("Time series forecasting tools")
        for scope in (sources.ALL_INDUSTRIES, NETWORKS):
            neutral = sources.build_plan(scope, EU)
            for opportunity, offer in ((None, idea), (pattern, None), (pattern, idea)):
                self.assertEqual(
                    neutral, sources.build_plan(scope, EU, offer, opportunity_path=opportunity)
                )
            self.assertNotIn("forecast errors", json.dumps(neutral))
            self.assertNotIn("queue growth", json.dumps(neutral))
            self.assertEqual("connection queues" in json.dumps(neutral), scope == NETWORKS)

    def test_plan_covers_all_families_once_and_explores_specialists(self):
        for scope in [*catalogue.children(), sources.ALL_INDUSTRIES, NETWORKS]:
            with self.subTest(scope=scope):
                plan = sources.build_plan(scope, EU)
                self.assertEqual(json.loads(json.dumps(plan)), sources.build_plan(scope, EU))
                self.assertEqual(set(plan["scouts"]), {"structural", "technical", "behavioral"})
                assigned = [e for entries in plan["scouts"].values() for e in entries]
                self.assertCountEqual([e["id"] for e in assigned], sources.family_ids())
                self.assertEqual(sum(e["role"] == "rotation" for e in assigned), 4)
                self.assertEqual(plan["excluded"], [])
                self.assertGreater(len(plan["terms"]), 0)
                for e in assigned:
                    self.assertTrue(e["retention"] and e["bias"] and e["freshness_days"])
                if scope == sources.ALL_INDUSTRIES:
                    self.assertFalse(any(e["connector"] for e in assigned))

    def test_specific_examples_extend_ancestor_context(self):
        plan = sources.build_plan("Energy and utilities / Solar energy", EU)
        self.assertIn("Solar operating services", plan["terms"])
        self.assertIn("patents", [e["id"] for e in plan["scouts"]["technical"][:3]])
        self.assertIn("supply", [e["id"] for e in plan["scouts"]["structural"][:3]])
        sources_text = json.dumps(plan["scouts"])
        self.assertIn("Fraunhofer", sources_text)
        self.assertIn("energy market settlements", sources_text)
        self.assertIn("patents", _assigned(sources.build_plan("Unprofiled subject", EU)))

    def test_exploratory_assignments_rotate_and_favor_gaps(self):
        plan = sources.build_plan(NETWORKS, EU)
        self.assertNotEqual(plan, sources.build_plan(NETWORKS, EU, history=[_assigned(plan)]))
        for entries in plan["scouts"].values():
            gap = entries[3]["id"]
            history = [_assigned(plan) - {gap}]
            new = sources.build_plan(NETWORKS, EU, history=history)
            rotation = [
                e["id"] for rows in new["scouts"].values() for e in rows if e["role"] == "rotation"
            ]
            self.assertIn(gap, rotation)

    def test_market_and_unmapped_scope_have_useful_web_fallbacks(self):
        plan = sources.build_plan("Music", "France")
        self.assertEqual(plan["languages"], ["French", "English"])
        self.assertEqual(
            {x["connector"] for rows in plan["scouts"].values() for x in rows},
            {None, "openalex", "ted", "youtube", "feed:eurostat", "feed:eurlex"},
        )
        self.assertIn("German", sources.build_plan(NETWORKS, "DE")["languages"])
        elsewhere = sources.build_plan(NETWORKS, "Canada")
        entry = next(x for x in elsewhere["scouts"]["structural"] if x["id"] == "procurement")
        self.assertIsNone(entry["connector"])
        self.assertIn("national tender portals", entry["sources"])
        self.assertNotIn("TED", entry["sources"])
        self.assertNotIn("Eurostat", json.dumps(elsewhere))
        self.assertIn("local", elsewhere["languages"][0])
        usa = sources.build_plan("Finance and insurance", "US")
        self.assertIn("feed:bis", json.dumps(usa))
        self.assertIn("federal_register", json.dumps(usa))

    def test_coverage_distinguishes_lookups_and_actual_searches(self):
        plan = sources.build_plan(NETWORKS, EU)
        entries = plan["scouts"]["structural"]
        reports = [{"id": "policy", "status": "empty", "reason": "No changes."}]
        lookup = {"feed:eurlex": {"status": "found", "reason": "Lead only.", "leads": ["ephemeral"]}}
        rows = source_coverage.audit(entries, reports, [], lookup)
        policy = next(e for e in rows if e["id"] == "policy")
        self.assertEqual((policy["status"], policy["access"]), ("empty", "found"))
        self.assertNotIn("ephemeral", str(rows))
        self.assertTrue(any(e["status"] == "unknown" for e in rows))
        summary = source_coverage.report(
            plan, {"structural": {"status": "completed", "signals": [], "coverage": rows}}
        )
        self.assertTrue(any(e["status"] == "Pending" for e in summary))

    def test_edits_invalidate_fingerprint_and_returned_plans_are_independent(self):
        original = sources.fingerprint()
        with patch.object(sources, "CATALOGUE", ideas.CATALOGUE):
            self.assertNotEqual(sources.fingerprint(), original)
        plan = sources.build_plan(NETWORKS, EU)
        plan["restrictions"].clear()
        plan["scouts"]["technical"][0]["sources"].clear()
        fresh = sources.build_plan(NETWORKS, EU)
        self.assertTrue(fresh["restrictions"])
        self.assertTrue(fresh["scouts"]["technical"][0]["sources"])
