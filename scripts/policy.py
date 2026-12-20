"""Editable project guidance. Read only the documents a research stage needs."""

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = ROOT / "instructions"
SKILLS = ROOT / ".agents" / "skills"


def _document(name):
    path = DOCUMENTS / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8")
        blocks = re.findall(r"^```json[ \t]*\n(.*?)^```[ \t]*$", text, re.MULTILINE | re.DOTALL)
        if len(blocks) != 1:
            raise ValueError
        data = json.loads(blocks[0])
        if not isinstance(data, dict):
            raise TypeError
        return data
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"Expected one JSON object in {path.name}.") from exc


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _items(data, key):
    items = data.get(key)
    if not isinstance(items, list) or not items or not all(_text(v) for v in items):
        raise ValueError(f"Expected a list of instructions for {key}.")


def founder():
    data = _document("founder")
    profile, goal = data.get("founder"), data.get("financial_goal")
    if not isinstance(profile, dict) or not all(
        _text(profile.get(k)) for k in ("education", "experience")
    ):
        raise ValueError("Check founder education and experience in founder.md.")
    if not isinstance(goal, dict) or not _text(goal.get("instruction")):
        raise ValueError("Check financial_goal in founder.md.")
    target = goal.get("annual_income_reference_eur")
    if type(target) not in (int, float) or not 0 < target < math.inf:
        raise ValueError("Expected a positive annual income benchmark in founder.md.")
    _items(data, "preferences")
    return data


def requirements():
    data = _document("policy")
    if not _text(data.get("objective")):
        raise ValueError("Check the objective in policy.md.")
    _items(data, "guardrails")
    return data


def skill(name):
    """Share the complete body between direct skill calls and ephemeral workers."""
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise ValueError("Invalid skill name.")
    path = SKILLS / name / "SKILL.md"
    try:
        header, separator, body = path.read_text(encoding="utf-8").partition("\n---\n")
    except OSError as exc:
        raise ValueError(f"Cannot read skill {name}.") from exc
    if not separator or f"name: {name}" not in header.splitlines() or not body.strip():
        raise ValueError(f"Check skill {name}.")
    return body.strip()
