"""
pages/Insights.py

Fixes vs v5:
  - Removed duplicate time-period filter (was layered on top of global filter
    set in app_dashboard.py, creating two conflicting filter UIs).
    Insights now uses the already-filtered df from session_state.
  - Income calculation no longer hardcoded to category == 'Salary'.
    All transactions with category_type == 'Income' are now included.
    An optional multiselect lets users exclude specific income categories.
  - net_worth.csv loaded via shared load_net_worth() utility.
"""

import streamlit as st
import pandas as pd
import plotly.express as px

from utils.data_loader import get_liquid_assets, load_net_worth
from config import VIEW_TYPES

st.markdown("## 🧠 Insights & Financial Health")
st.caption("Metrics and trends for the date range selected in the sidebar.")

# ─── Data ─────────────────────────────────────────────────────────────────────
df = st.session_state.get("df")
if df is None:
    st.warning("No transaction data. Upload files on the main page.")
    st.stop()

# Show the active filter period for context
period = st.session_state.get("filter_period", "")
start_d = st.session_state.get("filter_start")
end_d   = st.session_state.get("filter_end")
if start_d and end_d:
    st.info(f"📅 Showing data: **{start_d.strftime('%b %d, %Y')}** – **{end_d.strftime('%b %d, %Y')}**")

# ─── View Type (chart granularity only — not a period filter) ─────────────────
view_type = st.selectbox("Chart granularity", VIEW_TYPES)

# ─── Income Category Selector ─────────────────────────────────────────────────
# Fix: was hardcoded to category == 'Salary' in v5, silently excluding other income.
all_income_cats = sorted(df.loc[df["category_type"] == "Income", "category"].dropna().unique())
selected_income_cats = st.multiselect(
    "Include income categories in metrics",
    options=all_income_cats,
    default=all_income_cats,
    help="Deselect a category to exclude it from Savings Rate and Debt-to-Income calculations.",
)

# ─── Period Metrics ───────────────────────────────────────────────────────────
df_period = df.copy()

total_income = abs(
    df_period[
        (df_period["category_type"] == "Income") &
        (df_period["category"].isin(selected_income_cats))
    ]["amount"].sum()
)
total_expense = abs(df_period[df_period["category_type"] == "Expense"]["amount"].sum())

savings_rate = (total_income - total_expense) / total_income if total_income else 0

# Count months in the filtered period
dates = pd.to_datetime(df_period["date"])
if not dates.empty:
    months_n = max(
        (dates.max().to_period("M") - dates.min().to_period("M")).n + 1, 1
    )
else:
    months_n = 1

avg_monthly_expense = total_expense / months_n
avg_monthly_income  = total_income  / months_n

# Net worth / liquid assets — via shared utility
nw_df = load_net_worth()
liquid_assets = get_liquid_assets(nw_df)

# Monthly debt payments (Loans, excluding credit card payments)
monthly_debt = abs(
    df_period[
        (df_period["category_type"] == "Expense") &
        (df_period["category"] == "Loans") &
        (df_period["subcategory"] != "Credit card payments")
    ]["amount"].sum()
)
dti = monthly_debt / total_income if total_income else 0

# ─── Metric Cards ─────────────────────────────────────────────────────────────
m1, m2, m3, m4 = st.columns(4)
m1.metric("Savings Rate",      f"{savings_rate:.1%}")
m2.metric(
    "Emergency Fund",
    f"{(liquid_assets / avg_monthly_expense):.1f} months"
    if avg_monthly_expense else "N/A",
)
m3.metric("Debt-to-Income",    f"{dti:.1%}")
m4.metric("Avg Monthly Income", f"${avg_monthly_income:,.0f}")

st.caption("**Savings Rate** = (Income − Expenses) / Income")
st.caption("**Emergency Fund** = Liquid Assets / Avg Monthly Expenses")
st.caption("**Debt-to-Income** = Monthly Loan Payments (excl. CC) / Income")

# ─── Income vs Expenses Trend ─────────────────────────────────────────────────
st.subheader("💹 Income vs Expenses Trend")

df_trend = df_period.copy()
df_trend["period"] = pd.to_datetime(df_trend["date"])
if view_type == "Weekly":
    df_trend["period"] = df_trend["period"] - pd.to_timedelta(
        df_trend["period"].dt.weekday, unit="d"
    )
elif view_type == "Monthly":
    df_trend["period"] = df_trend["period"].dt.to_period("M").dt.to_timestamp()

df_trend["income"] = df_trend.apply(
    lambda r: r["amount"]
    if r["category_type"] == "Income" and r["category"] in selected_income_cats
    else 0,
    axis=1,
)
df_trend["expense"] = df_trend.apply(
    lambda r: -r["amount"] if r["category_type"] == "Expense" else 0, axis=1
)
trend = df_trend.groupby("period")[["income", "expense"]].sum().reset_index()

fig_trend = px.line(
    trend, x="period", y=["income", "expense"], markers=True,
    labels={"period": "Period", "value": "Amount ($)", "variable": "Metric"},
    title="Income vs Expenses Trend",
)
st.plotly_chart(fig_trend, width="stretch")

# ─── Top Expense Categories ───────────────────────────────────────────────────
st.subheader("🍽️ Top Expense Categories")
top5 = (
    df_period[df_period["category_type"] == "Expense"]
    .groupby("category")["amount"]
    .sum()
    .abs()
    .nlargest(5)
)
if not top5.empty:
    fig_top = px.bar(
        x=top5.index, y=top5.values,
        labels={"x": "Category", "y": "Total Expense ($)"},
        title="Top 5 Expense Categories",
    )
    st.plotly_chart(fig_top, width="stretch")
else:
    st.info("No expense data in the selected period.")
