"""Worker output contracts. Build strict JSON schemas and validate every nested field."""

import json
from pathlib import Path

from .codex_worker import SCHEMA, WorkerError

TEXT = {"type": "string"}
NUMBER = {"type": "number"}
SCORE = {"type": "integer", "minimum": 0, "maximum": 10}


def record(labels="", **fields):
    properties = dict.fromkeys(labels.split(), TEXT) | fields
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def array(item, limit):
    return {"type": "array", "items": item, "maxItems": limit}


def optional(field):
    return {"anyOf": [field, {"type": "null"}]}


def choice(*values):
    return {"type": "string", "enum": list(values)}


DISCOVERY = json.loads(SCHEMA.read_text(encoding="utf-8"))
FACT = DISCOVERY["properties"]["evidence"]["items"]
MATCH = record("path reason", proposed_type=optional(TEXT))
RATING = record(
    "id rationale",
    magnitude=SCORE,
    persistence=SCORE,
    reach=SCORE,
    confidence=SCORE,
    s=SCORE,
    duplicate_of=optional(TEXT),
)
EFFECT = record("effect affected mechanism timing uncertainty")
OPENING = record("consequence_id", match=MATCH)
OFFER = record(
    "payer offer benefit trigger reason",
    match=MATCH,
    policy=choice("eligible", "excluded", "unresolved"),
)
MONEY = record(
    price_eur=NUMBER, units=NUMBER, variable_eur=NUMBER, fixed_eur=NUMBER, downside_units=NUMBER
)
VALIDATION = record(
    "market_check",
    potential=SCORE,
    confidence=SCORE,
    attractiveness=SCORE,
    demand=choice("unknown", "negative", "proxy", "direct"),
    alternative=optional(TEXT),
    test=optional(TEXT),
    decision_rule=optional(TEXT),
)
ASSESSMENT = record(
    "id business_reason competition_reason",
    b=SCORE,
    c=SCORE,
    business_ids=array(TEXT, 5),
    competition_ids=array(TEXT, 5),
    business=choice(
        "excluded", "no_offer", "payer", "volume", "margin", "delivery", "credible", "direct"
    ),
    competition=choice("inconclusive", "barrier", "assessed"),
    economics=optional(MONEY),
    validation=optional(VALIDATION),
)
REVIEW = record("id challenge", correction=optional(ASSESSMENT), duplicate_of=optional(TEXT))
SCHEMAS = {
    "discovery": DISCOVERY,
    "selection": record(items=array(RATING, 24)),
    "consequences": record(items=array(record("id reason", consequences=array(EFFECT, 3)), 24)),
    "opportunities": record(items=array(record("id reason", opportunities=array(OPENING, 2)), 24)),
    "ideas": record(items=array(record("id reason", ideas=array(OFFER, 2)), 48)),
    "assessment": record(items=array(ASSESSMENT, 8), evidence=array(FACT, 32)),
    "review": record(items=array(REVIEW, 6)),
}


def validate(value, schema, path="answer"):
    """Fail closed on malformed nested replies, including missing group members."""
    if "anyOf" in schema:
        if value is not None:
            validate(value, schema["anyOf"][0], path)
        return
    kind = schema["type"]
    if isinstance(kind, list):
        if value is None:
            return
        kind = kind[0]
    if kind == "object" and isinstance(value, dict) and set(value) == set(schema["required"]):
        for key, child in schema["properties"].items():
            validate(value[key], child, f"{path}.{key}")
        return
    if kind == "array" and isinstance(value, list) and len(value) <= schema["maxItems"]:
        for item in value:
            validate(item, schema["items"], path)
        return
    if (
        kind == "string"
        and isinstance(value, str)
        and value.strip()
        and value in schema.get("enum", [value])
    ):
        return
    if kind == "integer" and type(value) is int and schema["minimum"] <= value <= schema["maximum"]:
        return
    if kind == "number" and type(value) in (float, int):
        return
    raise WorkerError(f"Invalid {path} in research response.")


def write_schema(phase, folder):
    if phase == "discovery":
        return SCHEMA
    path = Path(folder) / f"{phase}.json"
    path.write_text(json.dumps(SCHEMAS[phase]), encoding="utf-8")
    return path
