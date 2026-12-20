"""Browse opportunity mechanisms and historical evidence without starting research."""

import json
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]


def _search(tree, index, cases, query, evidence, illustrations):
    """Keep the associated path visible when a case or illustration matches."""
    categories = {
        category
        for category, entry in index.items()
        if query in (category.casefold(), *entry["search_terms"])
    }
    if evidence not in ("all", "documented"):
        cases = [case for case in cases if case["outcome"] == evidence]
    matches = [
        case
        for case in cases
        if case["path"].split(" / ", 1)[0] in categories
        or any(query in str(value).casefold() for key, value in case.items() if key != "sources")
    ]
    case_paths = {case["path"] for case in matches}
    paths = {}
    for category, families in tree.items():
        for family, groups in families.items():
            for group, types in groups.items():
                for label in types:
                    path = f"{category} / {family} / {group} / {label}"
                    include_type = evidence == "all" and (
                        category in categories
                        or query in path.casefold()
                        or any(query in text.casefold() for text in illustrations.get(path, ()))
                    )
                    if include_type or path in case_paths:
                        paths.setdefault(category, []).append(path)
    return paths, matches


def _show_case(case, *, expanded):
    with st.expander(f"{case['year']} · {case['name']}", expanded=expanded):
        st.caption(f"{case['market']}  ·  {case['outcome'].title()}")
        st.caption(case["path"])
        for label, field in (
            ("Observed outcome", "observation"),
            ("Opportunity hypothesis", "hypothesis"),
            ("Alternative explanation or limit", "rival"),
        ):
            st.markdown(f"**{label}**")
            st.text(case[field])
        for source in case["sources"]:
            st.link_button(
                source["title"],
                source["url"],
                icon=":material/open_in_new:",
                help=source["kind"].title(),
            )


def show():
    catalogue = json.loads((ROOT / "business_opportunities.json").read_text(encoding="utf-8"))
    companion = catalogue["metadata"]["companion"]
    history_data = json.loads((ROOT / companion["case_file"]).read_text(encoding="utf-8"))
    index = {entry["category"]: entry for entry in catalogue["metadata"]["category_index"]}
    st.title("Opportunities", anchor=False)
    st.write(
        "An opportunity pattern explains why a business could work. The industry tells you where "
        "to look and the business idea describes what someone buys or owns. You can use any "
        "pattern in Discovery across all industries, with or without a business idea."
    )
    with st.expander("When would entering early help?"):
        st.write(
            "Choose Early positioning when preparing ahead of demand creates the advantage. "
            "For any pattern, compare the cost of preparing now with the advantage you could "
            "lose by waiting. Check when the first customer would actually pay."
        )
        for stage in catalogue["metadata"]["secondary_dimensions"]["timing"]:
            st.markdown(f"**{stage['window']}**  \n{stage['signal']} {stage['test']}")
    with st.container(border=True, key="filters"):
        search, choose, evidence = st.columns([4, 3, 2])
        query = search.text_input(
            "Search all categories and cases",
            placeholder="Try early entry, bottleneck, zeitgeist or M-Pesa",
        )
        outcomes = history_data["metadata"]["outcomes"]
        filters = {"all": "All types", "documented": "With any case"}
        filters.update({outcome: outcome.title() for outcome in outcomes})
        selected = evidence.selectbox(
            "Historical evidence",
            list(filters),
            format_func=filters.get,
            key="opportunity_evidence",
            help="Choose a headline outcome to show only types with a matching case.",
        )
        illustrations = {}
        if (
            selected == "all"
            and "example_file" in companion
            and st.toggle(
                "Include illustrative situations",
                help="Search and show possible applications of each pattern. These are hypotheses. "
                "Only historical cases count toward the evidence filters.",
            )
        ):
            examples_file = ROOT / companion["example_file"]
            illustrations = json.loads(examples_file.read_text(encoding="utf-8"))["examples"]
        paths, matches = _search(
            catalogue["tree"],
            index,
            history_data["cases"],
            query.strip().casefold(),
            selected,
            illustrations,
        )
        if not paths:
            st.info("No matches. Try a shorter search or change Historical evidence to All types.")
            return
        category = choose.selectbox("Category", list(paths), key="opportunity_category")
        st.caption(
            f"Categories {len(paths)}  ·  Types {sum(map(len, paths.values())):,}  ·  "
            f"Historical cases {len(matches)}"
        )

    entry = index[category]
    with st.container(border=True, key="report"):
        st.subheader(category, anchor=False)
        st.write(entry["inclusion_test"])
        st.caption(entry["boundary"])
        signal, question, weakness = st.columns(3)
        for column, heading, field in (
            (signal, "What to look for", "signal"),
            (question, "Question to test", "question_to_test"),
            (weakness, "What weakens the case", "weakening_evidence"),
        ):
            column.markdown(f"**{heading}**")
            column.write(entry[field])

    types, history = st.columns(2)
    with types:
        st.subheader(f"Opportunity types ({len(paths[category])})", anchor=False)
        if illustrations:
            st.caption("Illustrations are hypothetical applications of the pattern.")
        with st.container(height=420):
            previous = None
            for path in paths[category]:
                branch, label = path.rsplit(" / ", 1)
                if branch != previous:
                    st.caption(branch)
                    previous = branch
                st.markdown(f"• {label}")
                if examples := illustrations.get(path):
                    st.caption("**Illustrations**  ·  " + "  ·  ".join(examples))
    with history:
        related = [case for case in matches if case["path"].startswith(category + " / ")]
        st.subheader(f"Historical cases ({len(related)})", anchor=False)
        st.caption("Selected examples cannot establish success rates. Dates identify the episode.")
        if selected in outcomes:
            st.write(outcomes[selected])
        with st.expander("How to read the outcomes"):
            for label, meaning in outcomes.items():
                st.markdown(f"**{label.title()}**  \n{meaning}")
        if not related:
            st.caption("No historical cases match this selection.")
        for i, case in enumerate(related):
            _show_case(case, expanded=i == 0)
