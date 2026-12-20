"""Configure a Discovery run and inspect fresh or saved findings."""

import sqlite3

import streamlit as st

from app import legacy, results
from app.components import idea_filter, opportunity_filter, scope_filter
from app.monitor import monitor, request, runner_for
from scripts import discovery_screen, discovery_store, source_connectors, storage

_CONNECTORS = {"ted": "TED", "openalex": "OpenAlex", "youtube": "YouTube"}


def _connector_name(key):
    return _CONNECTORS.get(key, (key or "").replace(":", " · "))


def _plan_notes(plan):
    st.caption("Search languages · " + " · ".join(plan["languages"]))
    for platform, limit in plan["restrictions"].items():
        st.caption(f"**{platform}** · {limit}")


def _source_plan(plan):
    with st.expander("Source plan"):
        st.caption(
            "Each perspective starts with priority sources. Rotation gives less explored families "
            "a turn. Researchers can follow leads beyond these assignments."
        )
        if terms := plan.get("terms"):
            st.caption("Industry terms · " + " · ".join(terms))
        connectors = set()
        scouts = plan["scouts"]
        tabs = st.tabs([lens.title() for lens in scouts])
        for tab, entries in zip(tabs, scouts.values()):
            tab.dataframe(
                [
                    {
                        "Role": entry["role"].capitalize(),
                        "Source family": entry["name"],
                        "Examples": ", ".join(entry["sources"]),
                        "What to check": entry["guide"],
                        "Bias": entry.get("bias"),
                        "Recheck after (days)": entry.get("freshness_days"),
                        "Access": entry.get("access"),
                        "Publication lag": entry.get("delay"),
                    }
                    for entry in entries
                ],
                hide_index=True,
                width="stretch",
            )
            connectors.update(e["connector"] for e in entries if e.get("connector"))
        for entry in plan["excluded"]:
            st.caption(f"{entry['name']} · {entry['reason']}")
        if connectors:
            names = [
                _connector_name(key) + ("" if source_connectors.configured(key) else " (unavailable)")
                for key in sorted(connectors)
            ]
            st.caption("Optional lookups during research · " + " · ".join(names))
        _plan_notes(plan)


def _filters(runner, busy):
    with st.container(border=True, key="filters"):
        scope = " / ".join(scope_filter(discovery_screen.ALL_INDUSTRIES))
        default = discovery_screen.default_budget(scope) if scope else None
        geography, window, forecast, slots = st.columns([3, 2, 2, 2])
        market = geography.text_input(
            "Market", discovery_screen.DEFAULT_MARKET, key="filter_discovery_market"
        ).strip()
        lookback = window.number_input(
            "Lookback (days)",
            min_value=1,
            value=365,
            help="Observation period. Earlier records can provide the baseline.",
            key="filter_discovery_lookback",
        )
        horizon = forecast.number_input(
            "Horizon (months)", min_value=1, value=36, key="filter_discovery_horizon"
        )
        budget = slots.number_input(
            "Signal limit",
            min_value=1,
            max_value=discovery_screen.MAX_BUDGET,
            value=None,
            placeholder=f"Automatic ({default})" if default else "Automatic",
            help="Maximum signals taken forward for commercial analysis.",
            key="filter_discovery_budget",
        )
        with st.expander("Optional commercial filters"):
            st.caption("These filters apply only after the signals have been scored and selected.")
            opportunity_path = opportunity_filter("discovery")
            idea_path = idea_filter("discovery")
        if opportunity_path or idea_path:
            st.caption(f"Pattern · {opportunity_path or 'Any'}   /   Offer · {idea_path or 'Any'}")
        refresh = st.checkbox(
            "Collect fresh evidence for this run",
            key="filter_discovery_refresh",
            help="Ignore saved observations. By default, Discovery reuses verified evidence "
            "and checks for updates during the run.",
        )
        plan = None
        if scope and market:
            try:
                plan = discovery_screen.preview_sources(scope, market, db_path=runner.path)
            except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
                st.error(f"Cannot prepare the source plan. {exc}")
        with st.container(horizontal=True, vertical_alignment="center"):
            if st.button(
                "Run discovery",
                type="primary",
                icon=":material/play_arrow:",
                disabled=busy or plan is None,
            ):
                request(
                    runner.start,
                    scope,
                    market=market,
                    budget=budget,
                    idea_path=idea_path,
                    opportunity_path=opportunity_path,
                    lookback_days=lookback,
                    horizon_months=horizon,
                    refresh=refresh,
                )
            if scope and market:
                count = budget or default
                st.caption(
                    f"Up to {count} {'signal' if count == 1 else 'signals'}  ·  "
                    f"{count * 4} possible offers  ·  Uses Codex quota"
                )
            else:
                st.caption("Select an industry scope and enter a market to preview sources.")
        if plan:
            _source_plan(plan)


def _coverage(data):
    with st.container():
        if not data.get("coverage"):
            st.caption("No coverage was recorded for this run.")
            return
        assigned = [row for row in data["coverage"] if row["lens"] and row["role"] != "additional"]
        planned = {row["id"] for row in assigned}
        searched = {row["id"] for row in assigned if row["status"] in ("Found", "No findings")}
        if planned:
            st.markdown(
                f"Scouts reported searching **{len(searched)} of {len(planned)}** planned families."
            )
        st.caption(
            "First leads count the signals each scout traced to a family. "
            "Scouts report outcomes. Connector results describe separate automated lookups. "
            "The Observed column counts citations also found in recorded search results. "
            "A match alone cannot confirm the scout read the page."
        )
        st.dataframe(
            [
                {
                    "Source family": row["name"],
                    "Scout": row["lens"].title(),
                    "Role": row["role"].capitalize(),
                    "Outcome": row["status"],
                    "First leads": row.get("origins", 0),
                    "Cited": row["cited"],
                    "Observed": row["observed"],
                    "Connector": _connector_name(row["connector"]),
                    "Lookup result": row["access"],
                    "Reason": row["reason"],
                    "Lookup detail": row.get("access_reason", ""),
                }
                for row in data["coverage"]
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "Source family": st.column_config.TextColumn(width="medium", pinned=True),
                "Reason": st.column_config.TextColumn(width="large"),
            },
        )
        if plan := data.get("source_plan"):
            _plan_notes(plan)


def _results(number=None, view=None):
    if view is None:
        st.html(
            '<div class="empty"><b>No saved runs yet</b><br>'
            "Start a run to see the signal evidence, business hypotheses and reviewed shortlist.</div>"
        )
        return
    data = view.data
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(f"Run #{number}", anchor=False)
        for label, content, mime in (
            ("CSV", view.csv, "text/csv"),
            ("JSON", discovery_store.json_bytes(data), "application/json"),
        ):
            st.download_button(
                f"Download {label}",
                content,
                f"discovery-{number}.{label.lower()}",
                mime,
                icon=":material/download:",
                on_click="ignore",
            )
    if data["run"].get("version", 1) != 2:
        legacy.show(number, data)
        with st.expander("Source coverage"):
            _coverage(data)
        return
    leaders, signals, pool, sources = st.tabs(["Top three", "Signals", "All offers", "Source coverage"])
    with leaders:
        results.leaders(data)
    with signals:
        results.signals(data)
    with pool:
        results.candidates(data)
    with sources:
        results.evidence(data)
        _coverage(data)


def show():
    st.title("Discovery", anchor=False)
    st.write("Find substantial changes, trace their consequences and compare business ideas.")
    runner = runner_for(storage.DEFAULT_DB)
    current = runner.current
    _filters(runner, busy=current is not None)
    monitor(runner, current, _results)
