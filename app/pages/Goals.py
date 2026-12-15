"""
pages/Goals.py

Financial goal tracker backed by data/goals.csv.

Fix: v5 was a hardcoded placeholder with no persistence.
This version supports full CRUD (add, edit, delete) with CSV persistence.

CSV schema (data/goals.csv):
    name       — goal name
    category   — Savings / Investment / Debt Payoff / Other
    target     — target amount ($)
    current    — current amount ($)
    notes      — optional free-text notes
"""

import streamlit as st
import pandas as pd
import plotly.express as px

from config import GOAL_CATEGORIES, PATHS
from utils.data_loader import load_goals, save_goals

st.header("🎯 Financial Goals")

# ─── Load Goals ───────────────────────────────────────────────────────────────
goals_df = load_goals()

# ─── Add New Goal ─────────────────────────────────────────────────────────────
with st.expander("➕ Add New Goal", expanded=goals_df.empty):
    with st.form("add_goal_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        goal_name     = c1.text_input("Goal Name", placeholder="e.g. Emergency Fund")
        goal_category = c2.selectbox("Category", GOAL_CATEGORIES)
        c3, c4 = st.columns(2)
        goal_target  = c3.number_input("Target ($)", min_value=0.0, step=500.0, format="%.2f")
        goal_current = c4.number_input("Current ($)", min_value=0.0, step=100.0, format="%.2f")
        goal_notes   = st.text_input("Notes (optional)", placeholder="e.g. 6-month emergency fund")
        submitted = st.form_submit_button("Add Goal")

        if submitted:
            if not goal_name.strip():
                st.warning("Please enter a goal name.")
            elif goal_target <= 0:
                st.warning("Target amount must be greater than zero.")
            else:
                new_row = pd.DataFrame(
                    [{
                        "name": goal_name.strip(),
                        "category": goal_category,
                        "target": goal_target,
                        "current": goal_current,
                        "notes": goal_notes.strip(),
                    }]
                )
                goals_df = pd.concat([goals_df, new_row], ignore_index=True)
                save_goals(goals_df)
                st.success(f"✅ Goal **{goal_name}** added!")
                st.rerun()

# ─── Goals Summary Cards ──────────────────────────────────────────────────────
if goals_df.empty:
    st.info("No goals yet. Add your first goal above to get started.")
    st.stop()

goals_df["progress"] = (goals_df["current"] / goals_df["target"]).clip(0, 1)
goals_df["remaining"] = (goals_df["target"] - goals_df["current"]).clip(lower=0)

# Summary metrics
total_goals = len(goals_df)
completed   = int((goals_df["progress"] >= 1).sum())
in_progress = total_goals - completed
avg_progress = float(goals_df["progress"].mean())

m1, m2, m3, m4 = st.columns(4)
m1.metric("Total Goals",    total_goals)
m2.metric("Completed",      completed)
m3.metric("In Progress",    in_progress)
m4.metric("Avg Progress",   f"{avg_progress:.0%}")

# ─── Progress Cards ───────────────────────────────────────────────────────────
st.subheader("Goal Progress")

for idx, goal in goals_df.iterrows():
    progress = float(goal["progress"])
    color = "🟢" if progress >= 1 else ("🟡" if progress >= 0.5 else "🔴")

    with st.container():
        col1, col2, col3 = st.columns([3, 1, 1])
        with col1:
            st.markdown(f"**{color} {goal['name']}** — _{goal['category']}_")
            st.progress(min(progress, 1.0))
            if goal.get("notes"):
                st.caption(goal["notes"])
        with col2:
            st.metric("Progress", f"{progress:.0%}")
            st.metric("Current",  f"${goal['current']:,.0f}")
        with col3:
            st.metric("Target",    f"${goal['target']:,.0f}")
            st.metric("Remaining", f"${goal['remaining']:,.0f}")
        st.divider()

# ─── Chart: Progress by Category ──────────────────────────────────────────────
st.subheader("Progress by Category")
cat_summary = (
    goals_df.groupby("category")
    .agg(total_target=("target", "sum"), total_current=("current", "sum"))
    .reset_index()
)
cat_summary["progress_pct"] = (
    cat_summary["total_current"] / cat_summary["total_target"] * 100
).clip(0, 100)

fig = px.bar(
    cat_summary,
    x="category", y="progress_pct",
    color="progress_pct",
    color_continuous_scale=["red", "orange", "green"],
    range_color=[0, 100],
    labels={"category": "Category", "progress_pct": "% Complete"},
    title="Goal Completion by Category",
    text=cat_summary["progress_pct"].apply(lambda x: f"{x:.0f}%"),
)
fig.update_layout(yaxis_range=[0, 110], coloraxis_showscale=False)
st.plotly_chart(fig, width="stretch")

# ─── Edit / Delete Goals ──────────────────────────────────────────────────────
st.subheader("✏️ Edit Goals")
st.caption("Edit values inline, then click Save. Use the checkbox column to mark goals for deletion.")

edit_df = goals_df[["name", "category", "target", "current", "notes"]].copy()
edited = st.data_editor(
    edit_df,
    width="stretch",
    num_rows="dynamic",
    column_config={
        "name":     st.column_config.TextColumn("Goal Name", required=True),
        "category": st.column_config.SelectboxColumn("Category", options=GOAL_CATEGORIES),
        "target":   st.column_config.NumberColumn("Target ($)", min_value=0, format="$%.2f"),
        "current":  st.column_config.NumberColumn("Current ($)", min_value=0, format="$%.2f"),
        "notes":    st.column_config.TextColumn("Notes"),
    },
)

col_save, col_reset = st.columns([1, 5])
with col_save:
    if st.button("💾 Save Changes", type="primary"):
        save_goals(edited.reset_index(drop=True))
        st.success("✅ Goals saved!")
        st.rerun()
