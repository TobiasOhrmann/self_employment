"""Read-only support for snapshots from the original three-stage Discovery."""

import streamlit as st

from app.components import fields, matched_path, show_match, show_validation, source_links
from scripts.economics import describe as describe_economics

SCORES = ("trend", "business", "competition")


def assessment(result):
    """Include every evaluated stage. Only a missing detail means skipped."""
    info = (result["details"]["business"] or {}).get("validation")
    if info and info["action"] == "Test demand":
        st.badge("Validation candidate", color="blue")
    else:
        st.badge("Shortlisted" if result["shortlisted"] else "Outside shortlist")
    for column, key in zip(st.columns(3), SCORES):
        value = f"{result['scores'][key]} / 10" if result["details"][key] else "Skipped"
        column.metric(key.title(), value, border=True)
    for key in SCORES:
        detail = result["details"][key]
        if detail is None:
            continue
        st.subheader(key.title(), anchor=False)
        st.text(detail["finding"])
        if key == "business":
            show_match(detail.get("opportunity_match"), "Matched opportunity")
            show_match(detail.get("idea_match"), "Matched business idea")
            if detail.get("economics"):
                st.info(describe_economics(detail["economics"]))
        st.markdown("**Why this score**")
        st.text(detail["reason"])
        if key == "business" and info:
            show_validation(info)
        if detail["sources"]:
            source_links(detail["sources"])
        else:
            st.caption("No supporting sources found for this stage.")


def _scores(signal):
    report = signal["report"]
    return {
        name.title(): report["scores"][name] if report and report["details"][name] else None
        for name in SCORES
    }


def _validation(row):
    details = (row["report"] or {}).get("details", {})
    return (details.get("business") or {}).get("validation") or {}


def show(number, data):
    st.subheader("Legacy top five", anchor=False)
    st.caption("Original ordering retained. A blank score means the check was skipped.")
    if data["top"]:
        st.dataframe(
            [
                {
                    "Place": row["place"],
                    "Signal": row["title"],
                    "Next step": _validation(row).get("action"),
                    "Product": row["product"],
                    **_scores(row),
                    "Offer": matched_path(row["report"]["details"]["business"].get("idea_match")),
                }
                for row in data["top"]
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("No ranked results.")
    if not data["signals"]:
        return
    signals = {row["id"]: row for row in data["signals"]}
    ordered = list(dict.fromkeys([row["id"] for row in data["top"]] + list(signals)))
    selected = st.selectbox(
        "Inspect a legacy signal",
        ordered,
        format_func=lambda key: f"{key} · {signals[key]['title']}",
        key=f"legacy_signal_{number}",
    )
    row = signals[selected]
    st.caption(f"{row['lens'].title()} · {row.get('decision') or 'Pending'}")
    fields(
        row,
        (
            ("observation", "Observation"),
            ("affected", "Who is affected"),
            ("consequence", "Likely consequence"),
            ("horizon", "Time horizon"),
            ("opportunity", "Why someone might pay"),
            ("uncertainty", "Key uncertainty"),
            ("reason", "Selection reason"),
        ),
    )
    show_match(row.get("opportunity_match"), "Initial opportunity pattern")
    show_match(row.get("idea_match"), "Initial business idea")
    if origin := row.get("origin"):
        st.caption("Discovery source · " + origin["family"])
        if origin.get("url"):
            source_links([origin["url"]])
    st.markdown("**Supporting evidence**")
    source_links(row["sources"])
    if row["report"]:
        assessment(row["report"])
