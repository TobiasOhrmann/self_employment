import unittest

from scripts.catalogue import LEVELS, children, niches_under, select_paths, select_subset


class CatalogueTests(unittest.TestCase):
    def test_complete_catalogue(self):
        self.assertEqual(select_paths(), select_paths("field"))
        for level, count in zip(LEVELS, (30, 255, 1104, 9885), strict=True):
            with self.subTest(level=level):
                paths = select_paths(level)
                self.assertEqual(len(paths), count)
                self.assertEqual(len(set(paths)), count)
                self.assertTrue(all(path.count(" / ") == LEVELS.index(level) for path in paths))

    def test_dropdown_branches_expand_to_every_descendant_in_order(self):
        all_niches = select_paths("niche")
        self.assertEqual(niches_under(), all_niches)
        self.assertEqual(children(), select_paths("sector"))
        prefix = ()
        for label in ("Energy and utilities", "Solar energy", "Solar project development"):
            self.assertIn(label, children(prefix))
            prefix += (label,)
            with self.subTest(prefix=prefix):
                start = " / ".join(prefix) + " / "
                expected = [path for path in all_niches if path.startswith(start)]
                self.assertEqual(niches_under(prefix), expected)
                options = [path.split(" / ")[len(prefix)] for path in expected]
                self.assertEqual(children(prefix), list(dict.fromkeys(options)))

    def test_duplicated_subfield_labels_stay_with_their_own_parents(self):
        for prefix in (
            ("Real estate and property services", "Property transactions", "Market intelligence"),
            (
                "Professional and business services",
                "Market and audience research",
                "Market intelligence",
            ),
        ):
            with self.subTest(prefix=prefix):
                options = children(prefix)
                self.assertTrue(options)
                self.assertEqual(niches_under(prefix), [" / ".join((*prefix, name)) for name in options])
                options.clear()
                self.assertTrue(children(prefix))

    def test_invalid_or_incomplete_prefix_never_broadens_the_selection(self):
        for prefix in (
            "Solar energy",
            (None,),
            ("",),
            ("Unknown",),
            ("Water and sanitation", "Solar energy"),
            ("Energy and utilities", "Solar energy", "Market intelligence"),
            ("Energy and utilities", "Solar energy", "Solar project development", "Solar carports"),
        ):
            for lookup in (children, niches_under):
                with self.subTest(prefix=prefix, lookup=lookup), self.assertRaises(ValueError):
                    lookup(prefix)

    def test_pilot_resolves_names_and_paths_in_catalogue_order(self):
        pilot = [
            "Industrial equipment services",
            " water AND sanitation/Water reuse and conservation ",
            "Solar energy",
            "Energy and utilities / Solar energy",
        ]
        expected = [
            "Energy and utilities / Solar energy",
            "Water and sanitation / Water reuse and conservation",
            "Repair and remanufacturing / Industrial equipment services",
        ]
        self.assertEqual(select_paths(branches=pilot), expected)
        self.assertEqual(select_subset(select_paths(), pilot), expected)
        self.assertEqual(select_paths(branches=pilot, limit=2), expected[:2])

    def test_sector_filter_resolves_repeated_label(self):
        label = "Market intelligence"
        sector = "Real estate and property services"
        path = f"{sector} / Property transactions / {label}"
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            select_paths("subfield", branches=[label], limit=1)
        self.assertEqual(select_paths("subfield", branches=[path]), [path])
        selected = select_paths("subfield", sectors=[sector.lower(), "ENERGY AND UTILITIES"])
        self.assertEqual(select_subset(selected, [label]), [path])

    def test_unknown_filters_do_not_silently_change_the_queue(self):
        for options in (
            {"level": "other"},
            {"sectors": ["Energy and utilities", "Unknown"]},
            {"branches": ["Solar energy", "Unknown"], "limit": 1},
            {"sectors": ["Arts and culture"], "branches": ["Solar energy"]},
            {"limit": 0},
            {"limit": -1},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                select_paths(**options)

    def test_stored_paths_are_independent_of_current_catalogue(self):
        paths = ["A / Legacy field", "B / Separate field", "A / Legacy field"]
        self.assertEqual(select_subset(paths), paths[:2])
        self.assertEqual(select_subset(paths, ["legacy field"]), paths[:1])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            select_subset(paths, ["Solar energy"])
