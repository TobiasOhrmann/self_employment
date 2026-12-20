"""Inspectable signal paths and reviewed offers for the signal-first snapshot."""

import streamlit as st

from app.components import fields, matched_path, show_match, show_validation, source_links
from scripts.economics import describe as describe_economics


def _inspect(rows, label, title, key):
    index = {row["id"]: row for row in rows}
    choice = st.selectbox(
        label,
        list(index),
        format_func=lambda value: f"{value} · {index[value][title]}",
        key=key,
    )
    return index[choice]


def _signal_evidence(signal, data):
    if origin := signal.get("origin"):
        names = {row["id"]: row["name"] for row in data["coverage"]}
        st.caption("First lead · " + names.get(origin["family"], origin["family"]))
        if origin.get("url"):
            source_links([origin["url"]])
    ids = signal.get("evidence_ids", [])
    supporting = [item for item in data["evidence"] if item["id"] in ids]
    if supporting:
        st.markdown("**Supporting observations**")
        for item in supporting:
            st.caption(f"{item['id']}  ·  {item['geography']}  ·  Observed {item['observed']}")
            st.text(item["fact"])
        source_links([item["url"] for item in supporting])


def _trace(signal, candidates):
    """Expand a consequence to see each mechanism and the hypotheses it generated."""
    fields(signal, (("consequences_reason", "Consequences"), ("opportunities_reason", "Opportunities")))
    for effect in signal.get("consequences", []):
        with st.expander(f"Consequence {effect['id']}"):
            fields(
                effect,
                (
                    ("effect", "Expected effect"),
                    ("affected", "Affected parties"),
                    ("mechanism", "Causal mechanism"),
                    ("timing", "Timing"),
                    ("uncertainty", "What could break the link"),
                ),
            )
            for pattern in signal.get("opportunities", []):
                if pattern["consequence_id"] != effect["id"]:
                    continue
                with st.container(border=True):
                    show_match(pattern, f"Opportunity {pattern['id']}")
                    fields(pattern, (("ideas_reason", "Offer selection"),))
                    for row in candidates:
                        if row["opportunity_id"] == pattern["id"]:
                            st.divider()
                            st.caption(f"Offer {row['id']}  ·  {row['status'].capitalize()}")
                            st.text(row["offer"])
                            st.text(matched_path(row["idea_match"]))


def signals(data):
    rows = data["signals"]
    if not rows:
        st.info("No signals have been recorded.")
        return
    st.caption(
        "Signal strength (S) uses magnitude, persistence and reach. Confidence in the observations "
        "is shown separately. Scores range from 0 to 10."
    )
    st.dataframe(
        [
            {
                "Signal": row["title"],
                "S": row.get("s"),
                "Magnitude": row.get("magnitude"),
                "Persistence": row.get("persistence"),
                "Reach": row.get("reach"),
                "Confidence": row.get("confidence"),
                "Decision": row.get("decision") or "Pending",
                "Reason": row.get("reason"),
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
        column_config={"Signal": st.column_config.TextColumn(width="medium", pinned=True)},
    )
    signal = _inspect(rows, "Inspect a signal", "title", f"inspect_signal_{data['run']['id']}")
    fields(
        signal,
        (
            ("observation", "Observation"),
            ("affected", "Affected system"),
            ("horizon", "Time horizon"),
            ("uncertainty", "Key uncertainty"),
            ("rationale", "Substantiality assessment"),
            ("reason", "Selection reason"),
        ),
    )
    _signal_evidence(signal, data)
    _trace(signal, [row for row in data["candidates"] if row["signal_id"] == signal["id"]])


def _offer(row, data):
    signal = next(s for s in data["signals"] if s["id"] == row["signal_id"])
    st.caption("Underlying signal")
    st.text(signal["title"])
    fields(signal, (("observation", "Observation"), ("rationale", "Signal strength")))
    for effect in signal.get("consequences", []):
        if effect["id"] == row["consequence_id"]:
            fields(effect, (("effect", "Consequence"), ("mechanism", "Causal mechanism")))
    show_match(row["opportunity_match"], "Opportunity pattern")
    show_match(row["idea_match"], "Business idea")
    fields(
        row,
        (
            ("payer", "Payer or return source"),
            ("trigger", "Payment or return trigger"),
            ("benefit", "Lasting value"),
            ("policy", "Initial policy check"),
            ("reason", "Idea rationale and eligibility"),
        ),
    )
    for key, label in (("business", "Business potential"), ("competition", "Competition")):
        fields(row, ((f"{key}_reason", label),))
        source_links(row.get(f"{key}_sources"))
    if estimate := row.get("economics"):
        st.markdown("**Estimated economics**")
        st.text(describe_economics(estimate))
    if info := row.get("validation"):
        show_validation(info)
    if review := row.get("review"):
        fields(review, (("challenge", "Independent review"), ("duplicate_of", "Duplicate of")))
        if original := review.get("original"):
            st.caption("Before review")
            st.json(original, expanded=False)
    _signal_evidence(signal, data)


def _sensitivity(row, data):
    if bounds := data["sensitivity"].get(row["id"]):
        st.caption(f"One-point product range  ·  {bounds['low']}–{bounds['high']}")
        if bounds["unstable"]:
            st.warning(
                "Changing one rating by one point could change this offer’s top-three membership."
            )
    if row.get("competition") == "inconclusive":
        st.warning("Competition evidence is inconclusive. The competition score of 5 is provisional.")
    signal = next(s for s in data["signals"] if s["id"] == row["signal_id"])
    if signal.get("confidence") is not None and signal["confidence"] < 5:
        st.warning(
            f"Exploratory signal with limited supporting evidence. Confidence {signal['confidence']}/10."
        )


def leaders(data):
    if data["run"]["cancelled"]:
        st.info("Cancelled. Completed observations and assessments remain available in the other tabs.")
        return
    if data["run"]["phase"] != "complete":
        st.info("This run is incomplete. Final rankings appear after independent review.")
        return
    if not data["top"]:
        st.info("No eligible business hypotheses qualified for the top three.")
        return
    st.caption(
        "Ranked by signal strength × business potential × competition, up to 1,000. "
        "A higher competition score means weaker alternatives. "
        "The one-point range varies one score at a time."
    )
    for place, row in enumerate(data["top"], 1):
        info = row["validation"]
        with st.container(border=True):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.subheader(f"#{place}  ·  {row['product']} points", anchor=False)
                st.badge(
                    info["action"],
                    color="blue" if info["action"] in ("Hold", "Test demand") else "green",
                )
            st.text(row["offer"])
            st.text(f"Payer or return source · {row['payer']}")
            st.caption(
                f"Signal {row['s']}/10  ×  Business {row['b']}/10  ×  Competition {row['c']}/10"
                f"  ·  Demand evidence · {info['demand']}"
            )
            if info["demand"] in ("proxy", "unknown"):
                st.caption("Direct sales have yet to be verified for this offer.")
            _sensitivity(row, data)
            with st.expander(f"Evidence, economics and review · {row['id']}"):
                _offer(row, data)


def candidates(data):
    rows = data["candidates"]
    if not rows:
        st.info("No commercial hypotheses have been generated.")
        return
    st.caption("Includes pending and excluded offers. Blank cells indicate unavailable scores.")
    st.dataframe(
        [
            {
                "ID": row["id"],
                "Offer": row["offer"],
                "Status": row["status"],
                "Product": row.get("product"),
                "Signal": row.get("s"),
                "Business": row.get("b"),
                "Competition": row.get("c"),
                "Next step": (row.get("validation") or {}).get("action"),
                "Demand evidence": (row.get("validation") or {}).get("demand"),
                "Payer or return source": row["payer"],
                "Opportunity": matched_path(row["opportunity_match"]),
                "Idea": matched_path(row["idea_match"]),
                "Signal ID": row["signal_id"],
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
        column_config={"Offer": st.column_config.TextColumn(width="medium", pinned=True)},
    )
    row = _inspect(rows, "Inspect an offer", "offer", f"inspect_offer_{data['run']['id']}")
    st.text(row["offer"])
    _sensitivity(row, data)
    _offer(row, data)


def evidence(data):
    observations = data["evidence"]
    commercial = {item["id"] for item in data.get("market_evidence", [])}
    st.caption(
        f"{len(observations)} observations  ·  {data['run']['reused']} reused  ·  "
        "Publication, observation and verification dates may differ."
    )
    if observations:
        st.dataframe(
            [
                {
                    "ID": item["id"],
                    "Observation": item["fact"],
                    "Context": "Market" if item["id"] in commercial else "Signal",
                    "Last checked": item.get("checked"),
                    "Observed": item["observed"],
                    "Published": item["published"],
                    "Family": item["family"],
                    "Geography": item["geography"],
                    "Baseline": item["baseline"],
                    "Unit": item["unit"],
                    "Event": item["event"],
                    "Source": item["url"],
                }
                for item in observations
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "Observation": st.column_config.TextColumn(width="medium"),
                "Source": st.column_config.LinkColumn(display_text="Open source"),
            },
        )
