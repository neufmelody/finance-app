import streamlit as st
import pandas as pd
import plotly.express as px
import os

from config import PATHS

df = st.session_state.get("df")
if df is None:
    st.warning("No transaction data. Upload files on the main page.")
    st.stop()

st.header("💰 Budget Tracker")

bfile = PATHS["budget"]
if not os.path.exists(bfile):
    st.info(f"Create **{bfile}** to use the Budget Tracker.")
    st.markdown("""
    **Expected CSV format:**
    ```
    category,monthly_budget
    Groceries,600
    Dining,300
    Transport,200
    ```
    """)
    st.stop()

# ─── Load Budget Config ───────────────────────────────────────────────────────
bd = pd.read_csv(bfile)

# ─── Monthly Expense Summary ──────────────────────────────────────────────────
df_exp = df[df["category_type"] == "Expense"].copy()
df_exp["month"] = pd.to_datetime(df_exp["date"]).dt.to_period("M").dt.to_timestamp()
month_sum = (
    df_exp.groupby("month")["amount"]
    .sum()
    .abs()
    .reset_index(name="Actual")
)

total_budget = bd["monthly_budget"].sum()
month_sum["Budget"] = total_budget
month_sum["Difference"] = month_sum["Budget"] - month_sum["Actual"]
month_sum["Utilization"] = month_sum["Actual"] / month_sum["Budget"]

def status(u):
    if u > 1:
        return "🔴 Over"
    if u > 0.8:
        return "🟡 Close"
    return "🟢 Under"

month_sum["Status"] = month_sum["Utilization"].apply(status)

# ─── Top KPIs ─────────────────────────────────────────────────────────────────
total_spent = month_sum["Actual"].sum()
avg_months = month_sum.shape[0]
avg_monthly_spend = total_spent / avg_months if avg_months else 0
budget_util_pct = avg_monthly_spend / total_budget if total_budget else 0
over_months = month_sum["Status"].astype(str).str.contains("🔴").sum()  # on-device: works with no expenses yet

m1, m2, m3, m4 = st.columns(4)
m1.metric("Total Spent", f"${total_spent:,.2f}")
m2.metric(
    "Budget Utilization", f"{budget_util_pct:.1%}",
    delta=f"{over_months}/{avg_months} months over",
    delta_color="inverse",
)
diff_vs_target = avg_monthly_spend - total_budget
sign = "+" if diff_vs_target > 0 else ""
m3.metric(
    "Avg Monthly Spend", f"${avg_monthly_spend:,.0f}",
    delta=f"{sign}${abs(diff_vs_target):,.0f} vs target",
    delta_color="inverse",
)
fig_donut = px.pie(
    names=["Used", "Remaining"],
    values=[avg_monthly_spend, max(total_budget - avg_monthly_spend, 0)],
    hole=0.5,
)
fig_donut.update_traces(textposition="inside", textinfo="percent+label")
m4.plotly_chart(fig_donut, width="stretch")

# ─── Utilization Bar Chart ────────────────────────────────────────────────────
fig_bar = px.bar(
    month_sum,
    x="month", y="Utilization", color="Status",
    color_discrete_map={"🔴 Over": "red", "🟡 Close": "orange", "🟢 Under": "green"},
    text=month_sum["Utilization"].apply(lambda x: f"{x:.0%}"),
    labels={"month": "Month", "Utilization": "% Utilization"},
    title="Budget Utilization by Month",
)
fig_bar.add_hline(y=1, line_dash="dash", annotation_text="100% Budget")
fig_bar.update_layout(yaxis_tickformat=".0%")
st.plotly_chart(fig_bar, width="stretch")

# ─── Detailed Budget Table ────────────────────────────────────────────────────
table_df = month_sum.copy()
table_df["Actual"] = table_df["Actual"].map("${:,.2f}".format)
table_df["Budget"] = table_df["Budget"].map("${:,.2f}".format)
table_df["Difference"] = table_df["Difference"].map("${:,.2f}".format)
table_df["Utilization"] = table_df["Utilization"].apply(lambda x: f"{x:.0%}")
table_df = table_df.rename(columns={"month": "Month"})
st.dataframe(
    table_df[["Month", "Actual", "Budget", "Difference", "Utilization", "Status"]],
    width="stretch",
)

# ─── Category Performance ─────────────────────────────────────────────────────
st.subheader("Category Performance Analysis")
months_count = month_sum.shape[0]
bd_cat = bd.rename(columns={"category": "Category", "monthly_budget": "Budget"})
bd_cat["Budget"] = bd_cat["Budget"] * months_count

actuals = (
    df_exp.groupby("category")["amount"]
    .sum()
    .abs()
    .reset_index(name="Actual")
    .rename(columns={"category": "Category"})
)

perf = pd.merge(bd_cat[["Category", "Budget"]], actuals, on="Category", how="left")
perf["Actual"] = perf["Actual"].fillna(0)
perf["Variance"] = perf["Actual"] - perf["Budget"]
perf["% of Budget"] = perf.apply(
    lambda row: row["Actual"] / row["Budget"] if row["Budget"] else 0, axis=1
)
perf["Status"] = perf["% of Budget"].apply(
    lambda u: "🔴 Over" if u > 1 else ("🟡 Close" if u > 0.8 else "🟢 Under")
)
perf["Variance_val"] = perf["Variance"]
perf["Actual"] = perf["Actual"].map("${:,.2f}".format)
perf["Budget"] = perf["Budget"].map("${:,.2f}".format)
perf["Variance"] = perf["Variance_val"].map(
    lambda v: f"+${v:,.2f}" if v > 0 else f"-${abs(v):,.2f}"
)
perf["% of Budget"] = perf["% of Budget"].apply(lambda x: f"{x:.1%}")

sel = st.multiselect("Filter categories", perf["Category"].tolist(), perf["Category"].tolist())
perf = perf[perf["Category"].isin(sel)]
st.dataframe(
    perf[["Category", "Actual", "Budget", "Variance", "% of Budget", "Status"]],
    width="stretch",
)

# ─── Smart Alerts ─────────────────────────────────────────────────────────────
over_months_int = int((month_sum["Status"] == "🔴 Over").sum())
if over_months_int > 0:
    top_over = (
        perf[perf["Status"] == "🔴 Over"]
        .nlargest(2, "Variance_val")["Category"]
        .tolist()
        if "Variance_val" in perf.columns
        else []
    )
    st.error(f"⚠️ Exceeded budget in {over_months_int} of {avg_months} months.")
    if top_over:
        st.info(f"Consider reviewing: **{', '.join(top_over)}**")

pct_over = (budget_util_pct - 1) * 100
if pct_over > 0:
    st.warning(
        f"⚠️ Current spending rate suggests **${avg_monthly_spend:,.0f}/month** "
        f"— {pct_over:.0f}% over budget."
    )
