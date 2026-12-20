import unittest

from scripts import branch_screen, ranking


def candidate(i, s, b, c, **changes):
    return {
        "id": i,
        "signal_id": f"group-{i}",
        "s": s,
        "b": b,
        "c": c,
        "validation": {"demand": "unknown"},
        "status": "assessed",
        **changes,
    }


class RankingTests(unittest.TestCase):
    def test_sparse_demand_can_lead_without_reusing_old_totals(self):
        a = candidate("a", 9, 6, 8, product=0)
        rows = [
            candidate("b", 7, 7, 7),
            candidate("c", 10, 10, 10, status="excluded"),
            candidate("d", 9, 9, None),
            candidate("e", 9, 8, 0),
            candidate("f", 10, 9, 10, validation={"demand": "negative"}),
            a,
        ]
        self.assertEqual([r["product"] for r in ranking.ranked(rows)], [432, 343])
        self.assertEqual(a["product"], 0)

    def test_stable_ties_and_challenger_limits(self):
        rows = [candidate(i, 8, 8, 8) for i in "gfedcba"]
        rows += [candidate("h", 1, 1, 1)]
        self.assertEqual([r["id"] for r in ranking.challengers(rows)], list("abcdef"))
        self.assertEqual(ranking.ranked(rows), ranking.ranked(reversed(rows)))
        self.assertTrue(ranking.sensitivity(rows)["a"]["unstable"])
        self.assertFalse(ranking.sensitivity(rows)["h"]["unstable"])
        tied = [candidate("a", 8, 5, 6), candidate("b", 5, 8, 6), candidate("c", 6, 8, 5)]
        self.assertEqual([r["id"] for r in ranking.ranked(tied)], ["c", "b", "a"])

    def test_one_point_applies_to_the_whole_signal(self):
        rows = [
            candidate("a", 10, 10, 10),
            candidate("b", 10, 10, 10),
            candidate("c", 4, 10, 10, signal_id="same"),
            candidate("d", 4, 9, 9, signal_id="same"),
        ]
        self.assertEqual(len(ranking.challengers(rows)), 3)
        bounds = ranking.sensitivity(rows)
        self.assertEqual(bounds["a"], {"low": 900, "high": 1000, "unstable": False})
        self.assertFalse(bounds["d"]["unstable"])
        rows[3]["signal_id"] = "other"
        self.assertEqual(len(ranking.challengers(rows)), 4)
        self.assertTrue(ranking.sensitivity(rows)["d"]["unstable"])

    def test_tuple_adapter_uses_one_reviewed_leader(self):
        a = candidate("a", 9, 6, 8, review="Checked volume")
        b = candidate("b", 8, 8, 5, review="Checked competitors")
        self.assertEqual(branch_screen.winning_tuple([b, a]), "(9,6,8)")
        self.assertEqual(branch_screen.winning_tuple([]), "(0,0,0)")
        for rows in ([a, a], [a | {"review": None}], [a, b | {"signal_id": a["signal_id"]}]):
            with self.assertRaises(ValueError):
                branch_screen.winning_tuple(rows)
