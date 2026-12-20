"""Estimate annual owner income at baseline and downside sales volumes."""

import argparse
import json
import math
import sys
from fractions import Fraction

from . import policy

INPUTS = ("price_eur", "units", "variable_eur", "fixed_eur", "downside_units")


def _number(value):
    if (
        type(value) not in (int, float)
        or value < 0
        or (isinstance(value, float) and not math.isfinite(value))
    ):
        raise ValueError("Expected finite nonnegative numbers.")
    # Keep decimal assumptions exact until the comparison and whole-unit ceiling are done.
    return Fraction(str(value))


def _income_target():
    return _number(policy.founder()["financial_goal"]["annual_income_reference_eur"])


def assess(inputs: dict) -> dict:
    """Price and variable cost are per unit. Volumes and fixed costs are annual."""
    if not isinstance(inputs, dict) or set(inputs) != set(INPUTS):
        raise ValueError(f"Expected exactly these fields: {', '.join(INPUTS)}.")
    price, units, variable, fixed, downside = (_number(inputs[key]) for key in INPUTS)
    if downside > units:
        raise ValueError("Downside volume exceeds baseline volume.")
    target = _income_target()
    contribution = price - variable
    income = units * contribution - fixed
    try:
        return {
            "revenue_eur": float(units * price),
            "contribution_eur": float(contribution),
            "owner_income_eur": float(income),
            "downside_income_eur": float(downside * contribution - fixed),
            "target_eur": float(target),
            "target_met": income >= target,
            "minimum_units": math.ceil((target + fixed) / contribution) if contribution > 0 else None,
        }
    except OverflowError as exc:
        raise ValueError("Amounts exceed the supported numeric range.") from exc


def describe(estimate: dict | None) -> str:
    """Render a saved scenario using its original assumptions and income benchmark."""
    if not estimate:
        return ""
    inputs = estimate["assumptions"]
    minimum = estimate["minimum_units"]
    requirement = (
        f"requires {minimum:,} units" if minimum is not None else "is unreachable at this margin"
    )
    return (
        f"Assuming {inputs['units']:,} units at €{inputs['price_eur']:,} each, "
        f"€{inputs['variable_eur']:,} per unit in costs and €{inputs['fixed_eur']:,} in annual fixed costs, "
        f"estimated annual revenue is €{estimate['revenue_eur']:,.2f} "
        f"and owner income is €{estimate['owner_income_eur']:,.2f}. "
        f"At {inputs['downside_units']:,} units, owner income would be €{estimate['downside_income_eur']:,.2f}. "
        f"The €{estimate['target_eur']:,.2f} income benchmark {requirement}."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "inputs", nargs="?", help=f"JSON object with {', '.join(INPUTS)}. Defaults to stdin."
    )
    args = parser.parse_args(argv)
    try:
        inputs = json.load(sys.stdin) if args.inputs is None else json.loads(args.inputs)
        print(json.dumps(assess(inputs), indent=2, allow_nan=False))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
