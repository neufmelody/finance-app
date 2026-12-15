"""
finance_app.py  —  Finance Tracker  |  Version 7.0
Default landing page: unified dashboard showing a full financial snapshot.

Responsibilities:
  1. Streamlit page configuration (one call, main file only)
  2. Transaction CSV loading, normalisation, categorisation
  3. Global sidebar date filter → session_state for all pages
  4. Comprehensive dashboard UI:
       • Key metrics  (income / expenses / balance / net worth)
       • Investment overview  (Wealthsimple activities export — no yfinance here)

v7.0: every Wealthsimple source (chequing, credit card, investment accounts)
is loaded from the raw exports in data/wealthsimple/ by
utils/wealthsimple_loader.py. Legacy Wealthsimple CSVs in data/uploaded/ are
ignored.
       • Net worth trend chart
       • Income vs Expenses trend
       • Spending by category
       • Recent transactions & investment activity
"""

from __future__ import annotations

import os
from datetime import date

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from config import APP_CONFIG, PAGE_LAYOUT, PARSERS, PATHS, TIME_PERIODS, WS_HISTORICAL_ACCOUNT_PREFIXES
from parsers.parser_framework import parse_transaction_file
from utils.rules_engine import categorize
from utils.data_loader import get_latest_net_worth, get_liquid_assets, load_net_worth, make_uploadable, load_other_investments_summary
from utils.wealthsimple_loader import (
    detect_export_type,
    is_legacy_wealthsimple,
    load_banking_transactions,
    load_investment_activities,
    portfolio_summary,
)
from utils.normalizer import load_normalization_dict, normalize_series

# ─── Page Configuration ───────────────────────────────────────────────────────
st.set_page_config(
    page_title=APP_CONFIG["page_title"],
    layout=PAGE_LAYOUT,
    page_icon=APP_CONFIG["page_icon"],
)

os.makedirs(PATHS["upload_dir"], exist_ok=True)
os.makedirs(PATHS["wealthsimple_dir"], exist_ok=True)

# ─── File Uploader (runs first so new Wealthsimple exports load this run) ─────
with st.sidebar:
    st.header("📂 Upload Data")
    new_files = st.file_uploader(
        "Transaction / Wealthsimple CSVs",
        type="csv",
        accept_multiple_files=True,
        help=(
            "RBC or generic CSVs go to data/uploaded. Wealthsimple exports "
            "(activities, chequing, credit card) are detected automatically and "
            "saved to data/wealthsimple."
        ),
    )

for u in new_files or []:
    if not u.name.lower().endswith(".csv"):
        continue
    buf = make_uploadable(uploaded_file=u)
    ws_kind = detect_export_type(buf)
    if ws_kind:
        dest = os.path.join(PATHS["wealthsimple_dir"], u.name)
        with open(dest, "wb") as f:
            f.write(u.getbuffer())
        st.sidebar.success(f"✅ Wealthsimple {ws_kind.replace('_', ' ')} export saved: **{u.name}**")
    elif is_legacy_wealthsimple(buf):
        st.sidebar.warning(
            f"⚠️ **{u.name}** is an old-format Wealthsimple CSV (obsolete in v7). "
            "Download the new export from Wealthsimple → Activity → Export instead."
        )
    else:
        # Saved before the data/uploaded scan below, so it is parsed exactly once
        # (v6 parsed fresh uploads twice on reruns).
        with open(os.path.join(PATHS["upload_dir"], u.name), "wb") as f:
            f.write(u.getbuffer())

# ─── Load Wealthsimple (all accounts) ─────────────────────────────────────────
inv_df = load_investment_activities()
inv_summary = portfolio_summary(inv_df)
st.session_state["investment_activities"] = inv_df
other_inv = load_other_investments_summary()

ws_bank = load_banking_transactions()

# ─── Load Transaction CSVs ────────────────────────────────────────────────────
df_list: list[pd.DataFrame] = []
if not ws_bank.empty:
    df_list.append(ws_bank)

for fname in os.listdir(PATHS["upload_dir"]):
    if not fname.lower().endswith(".csv"):
        continue
    fpath = os.path.join(PATHS["upload_dir"], fname)
    if is_legacy_wealthsimple(fpath) or detect_export_type(fpath):
        # Old Wealthsimple formats are obsolete; new exports belong in data/wealthsimple
        continue
    for parser in PARSERS:
        try:
            obj = make_uploadable(file_path=fpath)
            df_tmp = parse_transaction_file(obj, parser)
            df_tmp["source_file"] = fname
            df_list.append(df_tmp)
            break
        except Exception:
            continue
    else:
        st.sidebar.warning(f"⚠️ Could not parse **{fname}**.")

# ─── Normalize & Categorize ───────────────────────────────────────────────────
has_transactions = bool(df_list)

if has_transactions:
    norm_dict = load_normalization_dict()

    df = pd.concat(df_list, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])

    # Trim historical Wealthsimple Cash rows that overlap the chequing export
    if "account" in df.columns and not ws_bank.empty:
        ws_cheq = ws_bank[ws_bank["source_file"] == "wealthsimple/chequing"]
        if not ws_cheq.empty:
            ws_start = ws_cheq["date"].min()
            acct = df["account"].fillna("").astype(str).str.strip().str.lower()
            is_old_ws = acct.str.startswith(tuple(WS_HISTORICAL_ACCOUNT_PREFIXES)) & (
                df["source_file"] != "wealthsimple/chequing"
            )
            df = df[~(is_old_ws & (df["date"] >= ws_start))]

    df["date"]        = df["date"].dt.date
    df["description"] = df["description"].astype(str).str.strip()
    df["normalized_description"] = normalize_series(df["description"], norm_dict)
    # v7: overrides → rules (data/category_rules.csv) → Wealthsimple category → suggestion
    df = categorize(df)
    df["category_type"] = df["category_type"].astype(str).str.strip()
else:
    df = pd.DataFrame()

# ─── Sidebar: Global Date Filter ─────────────────────────────────────────────
with st.sidebar:
    st.header("🗓 Date Filter")
    period = st.selectbox("Period", TIME_PERIODS)

today = pd.Timestamp.today().date()

if not df.empty:
    data_min = df["date"].min()
    data_max = df["date"].max()
else:
    data_min = data_max = today

if period == "This Month":
    start_d: date = today.replace(day=1)
    end_d:   date = today
elif period == "Last Month":
    first = today.replace(day=1)
    lme   = first - pd.Timedelta(days=1)
    start_d = lme.replace(day=1)
    end_d   = lme
elif period == "This Year":
    start_d = today.replace(month=1, day=1)
    end_d   = today
elif period == "All Time":
    start_d = data_min
    end_d   = data_max
else:  # Custom Range
    raw_range = st.sidebar.date_input(
        "Select range", value=(data_min, data_max),
        min_value=data_min, max_value=data_max,
    )
    if isinstance(raw_range, (list, tuple)) and len(raw_range) == 2:
        start_d, end_d = raw_range[0], raw_range[1]
    else:
        val = raw_range if isinstance(raw_range, date) else today
        start_d = end_d = val

if not df.empty:
    df = df[(df["date"] >= start_d) & (df["date"] <= end_d)]

# Store shared state
st.session_state["df"]             = df
st.session_state["filter_period"]  = period
st.session_state["filter_start"]   = start_d
st.session_state["filter_end"]     = end_d

# ─── Net Worth Data ───────────────────────────────────────────────────────────
nw_df     = load_net_worth()
net_worth = get_latest_net_worth(nw_df)
liquid    = get_liquid_assets(nw_df)

# ─── ═══════════════  DASHBOARD UI  ════════════════════════════════════════ ──

st.title("💰 Finance Tracker")
if has_transactions:
    st.caption(
        f"📅 {start_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}  "
        f"· {len(df):,} transactions"
    )

# ── Section 1: Key Financial Metrics ─────────────────────────────────────────
st.subheader("📊 Financial Snapshot")

if has_transactions and not df.empty:
    income_amt  = pd.Series(df.loc[df["category_type"] == "Income",  "amount"]).abs().sum()
    expense_amt = pd.Series(df.loc[df["category_type"] == "Expense", "amount"]).abs().sum()
    balance_amt = income_amt - expense_amt
    savings_rate = (balance_amt / income_amt) if income_amt else 0.0
else:
    income_amt = expense_amt = balance_amt = savings_rate = 0.0

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Net Worth",     f"${net_worth:,.0f}")
c2.metric("Liquid Assets", f"${liquid:,.0f}")
c3.metric("Income",        f"${income_amt:,.0f}")
c4.metric("Expenses",      f"${expense_amt:,.0f}")
c5.metric("Savings Rate",  f"{savings_rate:.1%}",
          delta=f"${balance_amt:,.0f} surplus" if balance_amt >= 0 else f"${abs(balance_amt):,.0f} deficit",
          delta_color="normal" if balance_amt >= 0 else "inverse")

st.divider()

# ── Section 2: Investment Portfolio Overview ──────────────────────────────────
st.subheader("💼 Investment Portfolio Overview")

# ── Combined total banner ─────────────────────────────────────────────────────
ws_total   = inv_summary.get("total_invested", 0.0) if inv_summary else 0.0
ws_cash    = inv_summary.get("cash_cad", 0.0) if inv_summary else 0.0
other_total = other_inv.get("total", 0.0)
grand_total = ws_total + other_total

t1, t2, t3 = st.columns(3)
t1.metric("🏦 Wealthsimple (Cost Basis)", f"${ws_total:,.0f}")
t2.metric("📂 Other Accounts",             f"${other_total:,.0f}")
t3.metric("💰 Total Invested",             f"${grand_total:,.0f}")

st.markdown("---")

# ── Left: Wealthsimple detail  |  Right: Other accounts breakdown ─────────────
left_col, right_col = st.columns(2)

with left_col:
    st.markdown("**Wealthsimple**")
    if inv_summary:
        ws_c1, ws_c2 = st.columns(2)
        ws_c1.metric("Unique Holdings",    str(inv_summary.get("num_holdings", 0)))
        ws_c2.metric("Dividends Received", f"${inv_summary.get('total_dividends', 0):,.0f}")
        ws_c1.metric("Net Contributions",  f"${inv_summary.get('net_contributions', 0):,.0f}")
        ws_c2.metric("Cash (net of LOC)",  f"${ws_cash:,.0f}")
        st.caption("Accounts: " + (", ".join(inv_summary.get("accounts", [])) or "—"))

        # Cost basis donut by Wealthsimple account (ACB of current holdings)
        pos = inv_summary.get("positions", pd.DataFrame())
        if not pos.empty:
            acct_breakdown = (
                pos.groupby("Account")["Total Cost"]
                .sum().reset_index()
                .rename(columns={"Total Cost": "Cost Basis ($)"})
            )
            fig_ws = px.pie(
                acct_breakdown,
                values="Cost Basis ($)", names="Account",
                title="Wealthsimple — Cost Basis by Account",
                hole=0.4,
            )
            fig_ws.update_traces(textinfo="label+percent")
            fig_ws.update_layout(margin=dict(t=40, b=0, l=0, r=0))
            st.plotly_chart(fig_ws, width="stretch")
    else:
        st.info(
            f"Export activities from Wealthsimple and save the CSV in `{PATHS['wealthsimple_dir']}/`."
        )

with right_col:
    st.markdown("**Other Accounts**")
    if other_inv["sources"]:
        # Summary table
        other_df = pd.DataFrame(other_inv["sources"], columns=["Account", "Value ($)"])
        # Totals row
        total_row = pd.DataFrame([["**Total**", other_total]], columns=["Account", "Value ($)"])
        display_df = pd.concat([other_df, total_row], ignore_index=True)
        display_df["Value ($)"] = display_df["Value ($)"].apply(
            lambda v: f"${v:,.0f}" if isinstance(v, (int, float)) else v
        )
        st.dataframe(display_df, width="stretch", hide_index=True)

        # Donut chart of other accounts
        fig_other = px.pie(
            other_df,
            values="Value ($)", names="Account",
            title="Other Accounts — Balance Breakdown",
            hole=0.4,
        )
        fig_other.update_traces(textinfo="label+percent")
        fig_other.update_layout(margin=dict(t=40, b=0, l=0, r=0))
        st.plotly_chart(fig_other, width="stretch")
    else:
        st.info("Other account data files not found in `data/`.")

# ── Recent Wealthsimple activity ──────────────────────────────────────────────
if not inv_df.empty:
    st.markdown("**Recent Investment Activity**")
    recent_inv = inv_df.sort_values("Date", ascending=False).head(8)  # type: ignore[call-overload]
    display_inv_cols = [c for c in ["Date", "Account", "Symbol", "Transaction Type", "Shares",
                                     "Average Price", "Amount", "Currency"]
                        if c in recent_inv.columns]
    st.dataframe(recent_inv[display_inv_cols].reset_index(drop=True),
                 width="stretch")

st.divider()

# ── Section 3: Charts ─────────────────────────────────────────────────────────
if not nw_df.empty or (has_transactions and not df.empty):
    left_col, right_col = st.columns(2)

    # Net Worth Over Time
    with left_col:
        st.subheader("📈 Net Worth Over Time")
        if not nw_df.empty:
            nw_ts = nw_df.groupby(nw_df["date"].dt.date)["amount"].sum().reset_index()
            fig_nw = px.area(nw_ts, x="date", y="amount",
                             labels={"date": "Date", "amount": "Net Worth ($)"})
            fig_nw.update_layout(showlegend=False, yaxis_tickprefix="$", yaxis_tickformat=",.0f")
            st.plotly_chart(fig_nw, width="stretch")
        else:
            st.info("Add `data/net_worth.csv` to track net worth over time.")

    # Income vs Expenses
    with right_col:
        st.subheader("💹 Income vs Expenses (Monthly)")
        if has_transactions and not df.empty:
            trend = (
                df.assign(
                    month=lambda d: pd.Series(pd.to_datetime(d["date"])).dt.to_period("M").dt.to_timestamp(),
                    income=lambda d: d.apply(
                        lambda r: r["amount"] if r["category_type"] == "Income" else 0, axis=1),
                    expense=lambda d: d.apply(
                        lambda r: -r["amount"] if r["category_type"] == "Expense" else 0, axis=1),
                )
                .groupby("month")[["income", "expense"]].sum()
                .reset_index()
            )
            fig_trend = go.Figure()
            fig_trend.add_bar(x=trend["month"], y=trend["income"],  name="Income",  marker_color="#2ecc71")
            fig_trend.add_bar(x=trend["month"], y=trend["expense"], name="Expenses", marker_color="#e74c3c")
            fig_trend.update_layout(barmode="group", xaxis_title="Month",
                                    yaxis_title="Amount ($)", yaxis_tickprefix="$",
                                    yaxis_tickformat=",.0f")
            st.plotly_chart(fig_trend, width="stretch")
        else:
            st.info("Upload transaction CSVs to see income vs expenses.")

    # Spending by Category + Balance trend
    left2, right2 = st.columns(2)

    with left2:
        st.subheader("🥧 Spending by Category")
        if has_transactions and not df.empty:
            cat = df[df["category_type"] == "Expense"].groupby("category")["amount"].sum().abs()
            if not cat.empty:
                fig_pie = px.pie(values=cat.values, names=cat.index, hole=0.3)
                fig_pie.update_traces(
                    textinfo="label+percent",
                    hovertemplate="%{label}: $%{value:,.2f} (%{percent})",
                )
                st.plotly_chart(fig_pie, width="stretch")
            else:
                st.info("No expense data in the selected period.")
        else:
            st.info("Upload transaction CSVs to see spending breakdown.")

    with right2:
        st.subheader("📉 Cumulative Balance")
        if has_transactions and not df.empty:
            daily = (
                df.assign(
                    signed=lambda d: d.apply(
                        lambda r: r["amount"] if r["category_type"] == "Income"
                        else (-r["amount"] if r["category_type"] == "Expense" else 0),
                        axis=1)
                )
                .groupby("date")["signed"].sum()
                .cumsum()
                .reset_index()
                .rename(columns={"signed": "Cumulative Balance"})
            )
            fig_bal = px.area(daily, x="date", y="Cumulative Balance",
                              labels={"date": "Date", "Cumulative Balance": "Balance ($)"})
            fig_bal.update_layout(showlegend=False, yaxis_tickprefix="$", yaxis_tickformat=",.0f")
            st.plotly_chart(fig_bal, width="stretch")
        else:
            st.info("Upload transaction CSVs to see balance trend.")

st.divider()

# ── Section 4: Recent Transactions ────────────────────────────────────────────
st.subheader("🔍 Recent Transactions")
if has_transactions and not df.empty:
    recent = df.sort_values(by="date", ascending=False).head(15)  # type: ignore[call-overload]
    st.dataframe(
        recent[[c for c in ["date", "account", "description", "amount", "category", "category_type"]
                if c in recent.columns]].reset_index(drop=True),
        width="stretch",
    )
else:
    st.info("Upload your bank/credit card CSVs using the sidebar uploader to get started.")
