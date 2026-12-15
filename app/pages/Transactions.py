"""
pages/Transactions.py  —  Version 7.0
Transaction list, review queue and category-rule management.

Categorisation is done by utils/rules_engine.py:
  overrides (one transaction) → rules → Wealthsimple category → suggestion.
"""

import pandas as pd
import streamlit as st

from utils.rules_engine import (
    FIELDS,
    LOCKED_CATEGORY_TYPES,
    MATCH_TYPES,
    VALID_CATEGORY_TYPES,
    add_override,
    add_rule,
    categorize,
    load_overrides,
    load_rules,
    review_queue,
    rule_mask,
    save_rules,
    validate_rules,
)

st.header("🔍 Transactions")

df = st.session_state.get("df")
if df is None:
    st.warning("No transaction data. Upload files on the main page.")
    st.stop()

SAVE_SKIP = "Skip"
SAVE_EXACT = "Rule: this description"
SAVE_CONTAINS = "Rule: description contains pattern"
SAVE_REGEX = "Rule: regex pattern"
SAVE_ONE = "Just this transaction"
SAVE_OPTIONS = [SAVE_SKIP, SAVE_EXACT, SAVE_CONTAINS, SAVE_REGEX, SAVE_ONE]

# ─── Filters ─────────────────────────────────────────────────────────────────
sel_types = st.multiselect(
    "Filter by Type",
    options=df["category_type"].unique(),
    default=list(df["category_type"].unique()),
)
df_view = df[df["category_type"].isin(sel_types)]

search = st.text_input("🔎 Search transactions...", key="trans_search")
if search:
    df_view = df_view[
        df_view.apply(lambda r: r.astype(str).str.contains(search, case=False).any(), axis=1)
    ]

c1, c2 = st.columns(2)
c1.metric("Total Transactions", len(df_view))

# ─── Review Queue ─────────────────────────────────────────────────────────────
rev = review_queue(df_view)
c2.metric("Needs Review", len(rev))

# Result of the last Save survives the rerun
if "review_flash" in st.session_state:
    n_saved, errs = st.session_state.pop("review_flash")
    st.success(f"✅ Saved {n_saved} row(s) as rules / one-offs and re-categorised.")
    for e in errs:
        st.error(f"Not saved — {e}")

if not rev.empty:
    st.subheader("🔧 Transactions Needing Review")
    st.caption(
        "Unmapped rows are pre-filled with a fuzzy-match suggestion (not applied until saved). "
        "Clicking **Save** stores every row as a rule for that exact description (past and future "
        "transactions). Change **Save as** to use a contains/regex pattern, *Just this transaction* "
        "for a one-off, or *Skip* to leave a row in the queue."
    )
    ed = rev.copy()
    for c in ["subcategory", "category", "category_type"]:
        sug = ed.get(f"suggested_{c}", pd.Series("", index=ed.index)).fillna("")
        ed[c] = ed[c].where(ed[c].fillna("") != "", sug)
    ed["category_type"] = ed["category_type"].astype(str).str.strip()
    # Default: saving confirms each row as an exact rule (v7 fix — rows used to
    # default to "skip", so edits were silently discarded).
    ed["save_as"] = SAVE_EXACT
    ed["pattern"] = ed["description"]
    ed["status"] = ed["match_type"].map({
        "none": "unmapped (suggested)", "partial": "partial match", "wealthsimple": "Wealthsimple category",
    }).fillna(ed["match_type"])
    cols = [c for c in ["date", "account", "description", "payee", "amount", "status",
                        "subcategory", "category", "category_type", "save_as", "pattern"]
            if c in ed.columns]
    edt = st.data_editor(
        ed[cols].reset_index(drop=True),
        width="stretch",
        num_rows="fixed",
        disabled=[c for c in cols if c not in ("subcategory", "category", "category_type", "save_as", "pattern")],
        column_config={
            "save_as": st.column_config.SelectboxColumn("Save as", options=SAVE_OPTIONS, required=True),
            "category_type": st.column_config.SelectboxColumn("category_type", options=VALID_CATEGORY_TYPES),
            "pattern": st.column_config.TextColumn("Rule pattern", help="Used for contains / regex rules"),
        },
        key="review_editor",
    )
    if st.button("💾 Save"):
        saved, errors = 0, []
        for rec in edt.to_dict("records"):
            row = pd.Series(rec).fillna("").astype(str)
            if row.save_as == SAVE_SKIP:
                continue
            if not (str(row.category).strip() and row.category_type in VALID_CATEGORY_TYPES):
                errors.append(f"{row.description}: category and a valid category_type are required")
                continue
            lock = LOCKED_CATEGORY_TYPES.get(str(row.category).strip())
            if lock and row.category_type != lock:
                errors.append(f"{row.description}: {row.category} must be {lock}")
                continue
            if row.save_as == SAVE_ONE:
                add_override(rec["date"], float(rec["amount"]), row.description,
                             row.subcategory, row.category, row.category_type)
            else:
                mt = {SAVE_EXACT: "exact", SAVE_CONTAINS: "contains", SAVE_REGEX: "regex"}[row.save_as]
                pattern = row.description if mt == "exact" else str(row.pattern)
                add_rule(pattern, row.subcategory, row.category, row.category_type, match_type=mt)
            saved += 1
        for e in errors:
            st.error(e)
        if not saved and not errors:
            st.warning("Nothing was saved — every row is set to Skip.")
        if saved:
            st.session_state["df"] = categorize(df)
            st.session_state["review_flash"] = (saved, errors)
            st.rerun()

# ─── Rule tester ──────────────────────────────────────────────────────────────
with st.expander("🧪 Rule tester"):
    t1, t2, t3 = st.columns([3, 1, 1])
    t_pat = t1.text_input("Pattern", key="rt_pattern")
    t_type = t2.selectbox("Match", MATCH_TYPES, index=1, key="rt_type")
    t_field = t3.selectbox("Field", FIELDS, key="rt_field")
    if t_pat:
        probe = pd.Series({"pattern": t_pat, "match_type": t_type, "field": t_field,
                           "account": "", "amount_sign": "", "amount_min": None, "amount_max": None})
        hits = df[rule_mask(probe, df).values]
        st.write(f"**{len(hits)}** transactions in the current date range match.")
        if not hits.empty:
            st.dataframe(
                hits[[c for c in ["date", "account", "description", "amount", "subcategory",
                                  "category", "category_type", "rule_id"] if c in hits.columns]].head(50),
                width="stretch", hide_index=True,
            )

# ─── Rule manager ─────────────────────────────────────────────────────────────
with st.expander("📐 Category rules"):
    st.caption(
        "Highest priority wins, then exact > regex > contains, then the longest pattern. "
        "Optional filters: account (regex), amount_sign (+ / -), amount_min / amount_max (absolute $). "
        "review = yes keeps matches in the review queue."
    )
    rules = load_rules()
    usage = df["rule_id"].value_counts() if "rule_id" in df.columns else pd.Series(dtype=int)
    rules_view = rules.assign(hits=rules["rule_id"].map(usage).fillna(0).astype(int))
    rq = st.text_input("Filter rules", key="rule_filter")
    if rq:
        rules_view = rules_view[rules_view.apply(
            lambda r: r.astype(str).str.contains(rq, case=False).any(), axis=1)]
    rules_edit = st.data_editor(
        rules_view, width="stretch", num_rows="dynamic", key="rules_editor",
        disabled=["rule_id", "hits"],
        column_config={
            "match_type": st.column_config.SelectboxColumn(options=MATCH_TYPES),
            "field": st.column_config.SelectboxColumn(options=FIELDS),
            "category_type": st.column_config.SelectboxColumn(options=VALID_CATEGORY_TYPES),
            "review": st.column_config.CheckboxColumn(),
        },
    )
    if st.button("💾 Save rules"):
        edited = rules_edit.drop(columns="hits")
        for c in ["match_type", "field", "pattern", "category_type", "subcategory", "category"]:
            edited[c] = edited[c].fillna("").astype(str).str.strip()
        issues = validate_rules(edited)
        if issues:
            for i in issues:
                st.error(i)
        else:
            # rows hidden by the filter are kept unchanged
            kept = rules[~rules["rule_id"].isin(rules_view["rule_id"])]
            save_rules(pd.concat([kept, edited], ignore_index=True))
            st.session_state["df"] = categorize(df)
            st.success("✅ Rules saved and re-applied.")
            st.rerun()
    ov = load_overrides()
    st.caption(f"One-off overrides: {len(ov)} (data/category_overrides.csv)")
    if not ov.empty:
        st.dataframe(ov, width="stretch", hide_index=True)

# ─── Full Transaction Table ───────────────────────────────────────────────────
st.subheader("All Transactions")
display_cols = [
    "date", "account", "description", "payee", "amount", "source_file",
    "subcategory", "category", "category_type", "match_type", "rule_id", "ws_category",
]
display_cols = [c for c in display_cols if c in df_view.columns]
st.dataframe(df_view[display_cols].reset_index(drop=True), width="stretch")
