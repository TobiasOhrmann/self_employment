import json
import tomllib
import unittest
from unittest.mock import patch

from scripts import policy
from tests.workspace import workspace


class ProjectGuidanceTests(unittest.TestCase):
    def test_isolated_documents_and_income_validation(self):
        founder = policy.founder()
        rules = policy.requirements()
        self.assertNotIn("guardrails", founder)
        self.assertNotIn("financial_goal", rules)
        self.assertNotIn("opportunity_selection", rules)
        folder = workspace(self)
        with patch.object(policy, "DOCUMENTS", folder):
            profile = folder / "founder.md"
            for target in (12345, 0, False, "1000", -1, float("inf"), float("nan")):
                founder["financial_goal"]["annual_income_reference_eur"] = target
                profile.write_text("```json\n" + json.dumps(founder) + "\n```\n", encoding="utf-8")
                if target == 12345:
                    self.assertEqual(policy.founder(), founder)
                else:
                    with self.assertRaises(ValueError):
                        policy.founder()
            for body in ("", "{}", "```json\n{}\n```", "```json\n{}\n```\n" * 2):
                (folder / "policy.md").write_text(body, encoding="utf-8")
                with self.assertRaises(ValueError):
                    policy.requirements()

    def test_objective_and_guardrails_suffice(self):
        rules = {"objective": "Build a sustainable business.", "guardrails": ["Check for harm."]}
        with patch.object(policy, "_document", return_value=rules):
            self.assertEqual(policy.requirements(), rules)
            for invalid in ([], [""], "not a list", None):
                rules["guardrails"] = invalid
                with self.assertRaisesRegex(ValueError, "guardrails"):
                    policy.requirements()

    def test_shared_rubrics_and_adapter(self):
        for name in (
            "discover-signals",
            "assess-signal-substantiality",
            "derive-consequences",
            "match-business-opportunities",
            "generate-business-ideas",
            "assess-business-potential",
            "assess-competition",
            "review-discovery-results",
            "brainfart",
        ):
            self.assertTrue(policy.skill(name).startswith("# "))
        agent = policy.ROOT / ".codex" / "agents" / "branch_screener.toml"
        self.assertIn("developer_instructions", tomllib.loads(agent.read_text(encoding="utf-8")))
        with self.assertRaises(ValueError):
            policy.skill("../legacy")

    def test_catalogue_guidance_resolves(self):
        for file in ("industries.json", "business_opportunities.json", "business_ideas.json"):
            metadata = json.loads((policy.ROOT / file).read_text(encoding="utf-8"))["metadata"]
            screen = metadata["project_screen"]
            for key in ("policy", "founder"):
                self.assertEqual(policy.ROOT / screen[key], policy.DOCUMENTS / f"{key}.md")
