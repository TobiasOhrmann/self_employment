"""Synthetic evidence for the two allowed niches. Never access a live source."""

import json
from datetime import UTC, datetime

from scripts import ideas, opportunities
from scripts.catalogue import select_paths

MOBILE, CARGO = [
    select_paths("niche", branches=[name])[0]
    for name in ("Mobile money transfers", "Time-critical air cargo")
]
PATTERN = "A different use fills a temporary vacancy"
OFFER = "Freight carriage"


def fact(name="scan"):
    day = datetime.now(UTC).date().isoformat()
    return {
        "id": name,
        "url": f"https://example.org/{name}",
        "published": day,
        "observed": day,
        "geography": "EU",
        "family": "operations",
        "fact": f"Record of {name}",
        "baseline": "2024",
        "unit": "tonnes",
        "event": name,
    }


def match(catalogue, name):
    return {
        "path": catalogue.resolve(name),
        "proposed_type": None,
        "reason": "Independent classification.",
    }


def assessment(key, n=0):
    return {
        "id": key,
        "b": 6,
        "c": 8 - n,
        "business": "volume",
        "competition": "assessed",
        "business_reason": "Uncertain volume",
        "competition_reason": "Rivals sell other routes",
        "economics": None,
        "business_ids": ["market"],
        "competition_ids": ["market"],
        "validation": {
            "potential": 7,
            "confidence": 5,
            "attractiveness": 6,
            "demand": "proxy",
            "market_check": "Related purchases only",
            "alternative": "Reserve space",
            "test": "Request letters of intent",
            "decision_rule": "Stop at zero",
        },
    }


class Research:
    def __init__(self, count=1):
        self.count = count
        self.calls = []

    def __call__(self, prompt, *, schema, stop, timeout, live):
        stage = schema.stem.removesuffix("_output")
        data = json.loads(prompt.rsplit("\nInput\n", 1)[1])
        self.calls.append((stage, data, live))
        if stage == "discovery":
            plan = data["plan"]
            start = 8 * ["structural", "technical", "behavioral"].index(plan["perspective"])
            signals = [
                {
                    "title": f"Signal {i}",
                    "observation": f"Flights fell on route {i}",
                    "affected": "Freight operators",
                    "horizon": "Short",
                    "uncertainty": "Seasonality",
                    "origin": {"family": "operations", "url": None},
                    "evidence_ids": ["scan"],
                }
                for i in range(start, min(start + 8, self.count))
            ]
            return {
                "signals": signals,
                "evidence": [fact()] if signals else [],
                "coverage": [
                    {"id": e["id"], "status": "found", "reason": "Checked"} for e in plan["assigned"]
                ],
            }, 1
        ids = [item["id"] for item in data["items"]]
        if stage == "selection":
            items = [
                {
                    "id": k,
                    "s": 8,
                    "magnitude": 9,
                    "persistence": 3,
                    "reach": 7,
                    "confidence": 8,
                    "duplicate_of": None,
                    "rationale": "Large time-limited impact.",
                }
                for k in ids
            ]
        elif stage == "consequences":
            effect = {
                "effect": "Unused assets",
                "affected": "Airlines",
                "mechanism": "Cancellations",
                "timing": "Now",
                "uncertainty": "Reopening",
            }
            items = [{"id": k, "consequences": [dict(effect)], "reason": "Observed"} for k in ids]
        elif stage == "opportunities":
            items = [
                {
                    "id": k,
                    "reason": "Material",
                    "opportunities": [
                        {"consequence_id": k + "-C1", "match": match(opportunities, name)}
                        for name in (PATTERN, "A disruption concentrates work elsewhere")
                    ],
                }
                for k in ids
            ]
        elif stage == "ideas":
            items = [
                {
                    "id": k,
                    "reason": "Two alternatives",
                    "ideas": [
                        {
                            "match": match(ideas, name),
                            "benefit": "Same-day delivery",
                            "payer": "Shipper",
                            "offer": f"{name} {k}",
                            "trigger": "Delivery",
                            "reason": "Responsible",
                            "policy": "eligible",
                        }
                        for name in (OFFER, "Freight brokerage")
                    ],
                }
                for k in ids
            ]
        elif stage == "assessment":
            items = [assessment(k, i) for i, k in enumerate(ids)]
            return {"items": items, "evidence": [fact("market")]}, 1
        elif stage == "review":
            items = [
                {"id": k, "challenge": "Check actual capacity", "correction": None, "duplicate_of": None}
                for k in ids
            ]
        else:
            raise AssertionError(stage)
        return {"items": items}, 0
