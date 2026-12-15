import streamlit as st
import plotly.express as px

from utils.data_loader import load_net_worth

st.header("💎 Net Worth Tracker")

# ─── Load Data via shared utility (fix: was duplicated in 3 page files) ───────
nw_df = load_net_worth()

if nw_df.empty:
    st.info("No net worth data found. Create **data/net_worth.csv** to get started.")
    st.markdown("""
    **Expected CSV format:**
    ```
    date,account,amount,is_liquid
    2024-01-01,Checking Account,5000,true
    2024-01-01,Investment Account,25000,false
    2024-01-01,Emergency Fund,10000,true
    ```
    """)
    st.stop()

# ─── Net Worth Over Time ──────────────────────────────────────────────────────
nw_over_time = nw_df.groupby(nw_df["date"].dt.date)["amount"].sum().reset_index()
fig_nw = px.line(nw_over_time, x="date", y="amount", title="Net Worth Over Time")
fig_nw.update_layout(yaxis_tickprefix="$", yaxis_tickformat=",.0f")
st.plotly_chart(fig_nw, width="stretch")

# ─── Current Snapshot ─────────────────────────────────────────────────────────
latest_date = nw_df["date"].max()
current_nw = nw_df[nw_df["date"] == latest_date]

col1, col2 = st.columns(2)

with col1:
    st.subheader("Liquid vs Non-Liquid Assets")
    liquid_summary = current_nw.groupby("is_liquid")["amount"].sum()
    if not liquid_summary.empty:
        fig_liquid = px.pie(
            names=["Non-Liquid", "Liquid"],
            values=[liquid_summary.get(False, 0), liquid_summary.get(True, 0)],
        )
        st.plotly_chart(fig_liquid, width="stretch")

with col2:
    st.subheader("Current Net Worth")
    total_nw = current_nw["amount"].sum()
    liquid_nw = current_nw.loc[current_nw["is_liquid"], "amount"].sum()
    non_liquid_nw = total_nw - liquid_nw
    st.metric("Total Net Worth", f"${total_nw:,.2f}")
    st.metric("Liquid Assets",   f"${liquid_nw:,.2f}")
    st.metric("Non-Liquid",      f"${non_liquid_nw:,.2f}")

# ─── Account Breakdown ────────────────────────────────────────────────────────
st.subheader("Account Breakdown (Most Recent Date)")
breakdown = current_nw[["account", "amount", "is_liquid"]].copy()
breakdown["amount"] = breakdown["amount"].map("${:,.2f}".format)
breakdown["is_liquid"] = breakdown["is_liquid"].map({True: "✅ Liquid", False: "🔒 Non-Liquid"})
st.dataframe(breakdown.reset_index(drop=True), width="stretch")
