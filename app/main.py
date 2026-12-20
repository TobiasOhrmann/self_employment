"""Run from the project root using mise run ui."""

from pathlib import Path

import streamlit as st

from app import discovery, opportunities

APP_TITLE = "Sustainable business idea generator"
# Streamlit shows its own logo when the favicon is omitted.
st.set_page_config(page_title=APP_TITLE, page_icon='<svg width="1" height="1"/>', layout="wide")
pages = [
    st.Page(discovery.show, title="Discovery", default=True),
    st.Page(opportunities.show, title="Opportunities", url_path="opportunities"),
]
page = st.navigation(pages, position="hidden")
st.html(Path(__file__).with_name("style.css"))

# Keep Discovery controls alive on the offline library page. Avoid writing to
# active widgets that also supply defaults on every Discovery rerun.
if page.title != "Discovery":
    for key in list(st.session_state):
        if key.startswith("filter_discovery_"):
            st.session_state[key] = st.session_state[key]

with st.container(horizontal=True, vertical_alignment="center", key="navigation"):
    st.html(f'<div class="brand">{APP_TITLE}</div>')
    for item in pages:
        st.page_link(item)
page.run()
