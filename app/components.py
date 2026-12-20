"""Shared catalogue selectors and evidence presentation."""

from urllib.parse import urlsplit

import streamlit as st

from scripts import ideas, opportunities, validation
from scripts.catalogue import children

LABELS = ("Section", "Field", "Subfield", "Niche")


def _cascade(labels, *, mode, get_children=children, any_label=None):
    """Only changes within this selector can invalidate its descendants."""
    selected = ()
    for i, (column, label) in enumerate(zip(st.columns(len(labels)), labels)):
        options = get_children(selected) if len(selected) == i else []
        # A parent change invalidates every descendant, even with repeated labels.
        key = f"filter_{mode}_{label}"
        parent = f"{key}_parent"
        if st.session_state.get(parent) != selected:
            st.session_state.pop(key, None)
            st.session_state[parent] = selected
        placeholder = f"Choose a {label.lower()}"
        if any_label:
            placeholder = f"Any {label.lower()}" if i else any_label
        choice = column.selectbox(
            label,
            options,
            index=None,
            key=key,
            disabled=not options,
            placeholder=placeholder,
        )
        if choice and choice in options:
            selected += (choice,)
    return selected if any_label or len(selected) == len(labels) else ()


def _catalogue_filter(mode, catalogue, placeholder):
    labels = tuple(level.title() for level in catalogue.LEVELS)
    selected = _cascade(labels, mode=mode, get_children=catalogue.children, any_label=placeholder)
    if not selected:
        return None
    path = catalogue.SEPARATOR.join(selected)
    category = catalogue.category_info(selected[0])
    st.caption(f"**{path}**  ·  {category['inclusion_test']} {category['boundary']}")
    return path


def idea_filter(mode):
    st.markdown("**Business idea**  ·  What would a customer buy or an owner hold?")
    return _catalogue_filter(f"{mode}_idea", ideas, "Any business idea")


def opportunity_filter(mode):
    st.markdown(
        "**Opportunity**  ·  Why could this work? Choose a pattern across industries and offers."
    )
    return _catalogue_filter(f"{mode}_opportunity", opportunities, "Any opportunity")


def saved_filters(idea_path, opportunity_path):
    st.caption(f"Opportunity filter  ·  {opportunity_path or 'Any opportunity'}")
    st.caption(f"Business idea filter  ·  {idea_path or 'Any business idea'}")


def scope_filter(all_industries):
    """Select a complete branch without expanding it into niche jobs."""
    key = "filter_discovery_level"
    st.session_state.setdefault(key, LABELS[0])
    level = st.segmented_control("Industry scope", (*LABELS, all_industries), key=key)
    if level == all_industries:
        return (all_industries,)
    return _cascade(LABELS[: LABELS.index(level) + 1], mode="discovery") if level else ()


def source_links(urls):
    if urls:
        with st.container(horizontal=True):
            for i, url in enumerate(dict.fromkeys(urls), 1):
                parts = urlsplit(url)
                if parts.scheme in ("https", "http") and parts.hostname:
                    st.link_button(f"{i} · {parts.hostname}", url, icon=":material/open_in_new:")


def fields(record, pairs):
    """Render variable text as literal text, including untrusted research findings."""
    for key, label in pairs:
        if record.get(key):
            st.markdown(f"**{label}**")
            st.text(record[key])


def matched_path(match):
    """Keep proposals visibly separate from existing catalogue entries."""
    if not match:
        return ""
    if match.get("proposed_type"):
        return f"{match['path']} / {match['proposed_type']} (proposed type)"
    return match["path"]


def show_match(match, label):
    if match:
        st.markdown(f"**{label}**")
        st.text(matched_path(match))
        st.text(match["reason"])


def show_validation(info):
    """Keep the decision to investigate separate from the three screening scores."""
    st.markdown(f"**Next step · {info['action']}**")
    st.caption(
        f"Opportunity potential {info['potential']}/10  ·  Evidence confidence {info['confidence']}/10  ·  "
        f"Validation attractiveness {info['attractiveness']}/10  ·  Demand evidence {info['demand']}"
    )
    fields = validation.columns(info)
    for label in ("Market check", "Alternative offer", "Validation test", "Decision rule"):
        if fields[label]:
            st.markdown(f"**{label}**")
            st.text(fields[label])
