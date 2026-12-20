"""Display the active Discovery queue and inspect saved runs without starting research."""

import sqlite3

import streamlit as st

from app.components import saved_filters
from app.runs import DiscoveryRunner, history, snapshot

_HISTORY = "filter_discovery_history"
_PHASES = {
    "discovery": "Collect evidence",
    "selection": "Score signals",
    "consequences": "Trace consequences",
    "opportunities": "Match patterns",
    "ideas": "Generate offers",
    "assessment": "Assess offers",
    "review": "Challenge leaders",
}


@st.cache_resource
def runner_for(path):
    return DiscoveryRunner(path)


def request(action, selection, **kwargs):
    """Keep the saved table visible if e.g. another coordinator holds the lock."""
    try:
        number = action(selection, **kwargs)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        st.error(str(exc))
        return
    if number is not None and number != st.session_state.get(_HISTORY):
        st.session_state[_HISTORY] = number
    st.rerun()


def _phase_progress(data):
    run = data["run"]
    signals, candidates = data["signals"], data.get("candidates", [])
    assessed = sum(row["status"] == "assessed" for row in candidates)
    st.caption(
        f"{len(signals)} signals found  ·  Up to {run['budget']} selected  ·  "
        f"{assessed} of {len(candidates)} offers assessed  ·  {run.get('reused', 0)} observations reused"
    )
    for phase in dict.fromkeys(job["phase"] for job in data["jobs"]):
        jobs = [job for job in data["jobs"] if job["phase"] == phase]
        done = sum(job["status"] == "completed" for job in jobs)
        name = _PHASES.get(phase, phase.title())
        st.progress(done / len(jobs), text=f"{name}  ·  {done} / {len(jobs)}")


def _controls(runner, number, data, current):
    run = data["run"]
    errors = [
        f"{job['phase']} {job['id']} — {job['error']}"
        for job in data["jobs"]
        if job["status"] == "failed"
    ]
    if run.get("version", 1) != 2:
        st.caption("Legacy run · Read-only. Start a new run to use signal-first Discovery.")
    else:
        running = current == number
        finished = run["phase"] == "complete"
        state = "Running" if running else "Paused"
        if run["cancelled"]:
            state = "Cancelled"
        elif errors and not running:
            state = "Incomplete"
        elif finished:
            state = "Completed"
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(state, color="green" if state == "Completed" else "gray")
            if not (finished or run["cancelled"]) and (not current or running):
                if running:
                    if st.button("Pause", icon=":material/pause:"):
                        request(runner.pause, number)
                else:
                    if st.button("Retry failed" if errors else "Resume", icon=":material/play_arrow:"):
                        request(runner.resume, number)
                with st.popover("Cancel", icon=":material/stop:"):
                    st.write(f"End run #{number} permanently? Completed results will stay available.")
                    if st.button("Cancel discovery", type="primary", key=f"cancel_discovery_{number}"):
                        request(runner.cancel, number)
        _phase_progress(data)
    if errors:
        with st.expander(f"Failed tasks ({len(errors)})"):
            st.text("\n".join(errors))


def _monitor(runner, current, results):
    if runner.current != current:
        # Re-enable the top-level Run button and stop periodic refreshes.
        st.rerun()
    names = history(runner.path)
    if not names:
        results()
        return
    if st.session_state.get(_HISTORY) not in names:
        st.session_state[_HISTORY] = current or next(iter(names))
    with st.container(border=True, key="monitor"):
        history_panel, activity = st.columns(2, gap="medium")
        with history_panel:
            number = st.selectbox("Discovery history", list(names), format_func=names.get, key=_HISTORY)
            view = snapshot(runner.path, number)
            run = view.data["run"]
            st.text(run["scope"])
            if run.get("version") == 2:
                mode = "Fresh research" if run["refresh"] else "Evidence reuse enabled"
                st.caption(
                    f"{run['market']}  ·  {run['lookback_days']} days through {run['as_of']}  ·  "
                    f"{run['horizon_months']}-month horizon  ·  {mode}"
                )
                elapsed = runner.active_seconds(number)
                if elapsed is not None:
                    mins, secs = divmod(int(elapsed), 60)
                    st.caption(f"Since start or resume  ·  {mins} min {secs:02} s")
                elif run.get("elapsed_ms"):
                    st.caption(f"Recorded processing time  ·  {run['elapsed_ms'] / 1000:,.1f} seconds")
            saved_filters(run.get("idea_path"), run.get("opportunity_path"))
            if current and current != number:
                st.caption(f"Select run #{current} to view or pause it.")
            with st.expander("Activity log  ·  Newest first", expanded=current == number):
                st.code(view.log or "No events recorded.", language=None, wrap_lines=True, height=132)
        with activity:
            _controls(runner, number, view.data, current)
    results(number, view)


def monitor(runner, current, results):
    try:
        render = st.fragment(run_every=2)(_monitor) if current else _monitor
        render(runner, current, results)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        st.error(str(exc))
