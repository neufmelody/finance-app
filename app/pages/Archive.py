"""
pages/Archive.py  —  Version 7.0
Read-only view of CLOSED accounts.

Archive rules (see config.ARCHIVED_ACCOUNTS):
  • Data lives under data/archive/<key>/ — nothing that computes current
    figures (dashboard, Net Worth, Insights, Investments pages,
    load_other_investments_summary) reads that folder.
  • This page only reads; it never writes or uploads.
  • To archive another account: move its files to data/archive/<key>/,
    add an entry to ARCHIVED_ACCOUNTS, remove it from current loaders,
    and add a tab below.
"""

import os
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from config import ARCHIVED_ACCOUNTS

st.header("🗄️ Archive — Closed Accounts")
st.info(
    "Historical, read-only data for closed accounts. **None of these figures are included "
    "in net worth, investment totals, budgets or any other current number in the app.**"
)

summary = pd.DataFrame([
    {"Account": v["label"], "Closed": v["closed"], "Note": v["note"], "Data folder": v["dir"]}
    for v in ARCHIVED_ACCOUNTS.values()
])
st.dataframe(summary, width="stretch", hide_index=True)

_TDI = ARCHIVED_ACCOUNTS["tdi"]
(tab_tdi,) = st.tabs([f"📊 {_TDI['label']}"])

with tab_tdi:
    st.caption(f"Closed {_TDI['closed']} — {_TDI['note']}")
    import math
    import re
    def _to_number(x):
        if pd.isna(x):
            return np.nan
        s = str(x).strip()
        # handle (1,234.56) negatives
        neg = s.startswith('(') and s.endswith(')')
        s = s.strip('()')
        # drop $ and commas and spaces
        s = re.sub(r'[\$,]', '', s)
        try:
            v = float(s)
            return -v if neg else v
        except ValueError:
            return np.nan

    class TDIInvestmentTracker:
        def __init__(self, data_folder: str = "data"):
            self.data_folder = data_folder
            self.account_summary_file = os.path.join(data_folder, "tdi_account_summary.csv")
            self.dividend_summary_file = os.path.join(data_folder, "tdi_dividend_summary.csv")
            self.portfolio_allocation_file = os.path.join(data_folder, "tdi_portfolio_allocation.csv")
            self.transaction_summary_file = os.path.join(data_folder, "tdi_transaction_summary.csv")

            # Ensure data folder exists

        def load_account_summary(self) -> pd.DataFrame:
            try:
                df = pd.read_csv(self.account_summary_file)
                if not df.empty:
                    df['Date'] = pd.to_datetime(df['Date'])
                    num_cols = [
                        'Beginning Balance', 'Contributions', 'Ending Balance',
                        'Monthly Change', 'Cumulative Return'
                    ]
                    for c in num_cols:
                        if c in df.columns:
                            df[c] = df[c].apply(_to_number)
                return df
            except FileNotFoundError:
                st.error("TDI Account Summary data file not found!")
                return pd.DataFrame()


        def load_dividend_summary(self) -> pd.DataFrame:
            try:
                df = pd.read_csv(self.dividend_summary_file)
                if not df.empty:
                    df['Date'] = pd.to_datetime(df['Date'])
                    # convert all non-Date columns to numbers (dividend amounts)
                    for c in df.columns:
                        if c != 'Date':
                            df[c] = df[c].apply(_to_number)
                return df
            except FileNotFoundError:
                st.error("TDI Dividend Summary data file not found!")
                return pd.DataFrame()


        def load_portfolio_allocation(self) -> pd.DataFrame:
            try:
                df = pd.read_csv(self.portfolio_allocation_file)
                if not df.empty:
                    df['Date'] = pd.to_datetime(df['Date'])
                    for c in df.columns:
                        if c != 'Date':
                            df[c] = df[c].apply(_to_number)
                return df
            except FileNotFoundError:
                st.error("TDI Portfolio Allocation data file not found!")
                return pd.DataFrame()


        def load_transaction_summary(self) -> pd.DataFrame:
            """Load TDI transaction summary data"""
            try:
                df = pd.read_csv(self.transaction_summary_file)
                if not df.empty:
                    df['Date'] = pd.to_datetime(df['Date'])
                return df
            except FileNotFoundError:
                st.error("TDI Transaction Summary data file not found!")
                return pd.DataFrame()

        def filter_data_by_date(self, df: pd.DataFrame, date_filter: str,
                            custom_start: Optional[date] = None,
                            custom_end: Optional[date] = None) -> pd.DataFrame:
            """Filter data by date range"""
            if df.empty:
                return df

            today = pd.Timestamp.now().date()

            if date_filter == "All Time":
                return df
            elif date_filter == "This Year":
                start_date = pd.Timestamp(today.year, 1, 1)
                return df[df['Date'] >= start_date]
            elif date_filter == "Last Year":
                start_date = pd.Timestamp(today.year - 1, 1, 1)
                end_date = pd.Timestamp(today.year - 1, 12, 31)
                return df[(df['Date'] >= start_date) & (df['Date'] <= end_date)]
            elif date_filter == "This Month":
                start_date = pd.Timestamp(today.year, today.month, 1)
                return df[df['Date'] >= start_date]
            elif date_filter == "Last Month":
                if today.month == 1:
                    start_date = pd.Timestamp(today.year - 1, 12, 1)
                    end_date = pd.Timestamp(today.year - 1, 12, 31)
                else:
                    start_date = pd.Timestamp(today.year, today.month - 1, 1)
                    end_date = pd.Timestamp(today.year, today.month, 1) - pd.Timedelta(days=1)
                return df[(df['Date'] >= start_date) & (df['Date'] <= end_date)]
            elif date_filter == "Custom Range" and custom_start and custom_end:
                return df[(df['Date'] >= pd.Timestamp(custom_start)) &
                        (df['Date'] <= pd.Timestamp(custom_end))]
            else:
                return df

        def filter_transactions_by_security(self, df: pd.DataFrame,
                                        selected_securities: List[str]) -> pd.DataFrame:
            """Filter transactions by selected security types"""
            if df.empty or not selected_securities:
                return df
            return df[df['Security Description'].isin(selected_securities)]

        def calculate_cost_basis(self, transactions_df: pd.DataFrame) -> float:
            """Calculate cost basis from buy transactions"""
            if transactions_df.empty:
                return 0.0

            # Filter for buy transactions (case insensitive)
            buy_mask = transactions_df['Transaction Type'].str.contains('Buy', case=False, na=False)
            buy_transactions = transactions_df[buy_mask]

            if buy_transactions.empty:
                return 0.0

            return float(buy_transactions['Amount'].sum())

        def calculate_monthly_twrr(self, account_df: pd.DataFrame) -> Tuple[float, float]:
            """
            Calculate annualized Time-Weighted Rate of Return and volatility
            using monthly data from account summary
            """
            if account_df.empty or len(account_df) < 2:
                return 0.0, 0.0

            # Sort by date to ensure proper chronological order
            account_df = account_df.sort_values('Date')

            monthly_returns = []

            for i in range(1, len(account_df)):
                prev_ending = account_df.iloc[i-1]['Ending Balance']
                curr_beginning = account_df.iloc[i]['Beginning Balance']
                curr_ending = account_df.iloc[i]['Ending Balance']
                contributions = account_df.iloc[i]['Contributions']

                # Handle case where there might be slight differences between
                # prev ending and curr beginning due to rounding
                if abs(prev_ending - curr_beginning) < 1.0:
                    beginning_value = prev_ending
                else:
                    beginning_value = curr_beginning

                # Time-weighted return calculation
                # TWR = (Ending Value) / (Beginning Value + Contributions) - 1
                if (beginning_value + contributions) > 0:
                    monthly_return = (curr_ending / (beginning_value + contributions)) - 1
                    monthly_returns.append(monthly_return)

            if not monthly_returns:
                return 0.0, 0.0

            # Calculate annualized TWRR
            # Geometric mean of monthly returns, annualized
            monthly_returns_array = np.array(monthly_returns)
            geometric_mean = np.prod(1 + monthly_returns_array) ** (1/len(monthly_returns_array)) - 1
            annualized_twrr = (1 + geometric_mean) ** 12 - 1

            # Calculate annualized volatility (standard deviation of monthly returns)
            monthly_std = np.std(monthly_returns_array, ddof=1) if len(monthly_returns_array) > 1 else 0.0
            annualized_volatility = monthly_std * np.sqrt(12)

            return annualized_twrr, annualized_volatility

        def calculate_tdi_kpis(self, account_df: pd.DataFrame,
                            transactions_df: pd.DataFrame) -> Dict:
            """Calculate TDI investment KPIs"""
            kpis = {
                'Total Portfolio Value': 0.0,
                'Cost Basis': 0.0,
                'Total Return': 0.0,
                'Annualized Return (TWRR)': 0.0,
                'Volatility': 0.0
            }

            if not account_df.empty:
                # Get latest portfolio value - ensure we get a single row
                latest_date = account_df['Date'].max()
                latest_account = account_df[account_df['Date'] == latest_date].iloc[-1]
                kpis['Total Portfolio Value'] = float(latest_account['Ending Balance'])

            # Calculate cost basis from transactions
            kpis['Cost Basis'] = self.calculate_cost_basis(transactions_df)

            # Total return = Current Value - Cost Basis
            kpis['Total Return'] = kpis['Total Portfolio Value'] - kpis['Cost Basis']

            # Calculate TWRR and volatility
            twrr, volatility = self.calculate_monthly_twrr(account_df)
            kpis['Annualized Return (TWRR)'] = twrr
            kpis['Volatility'] = volatility

            return kpis


    def create_tdi_portfolio_allocation_chart(portfolio_df: pd.DataFrame) -> go.Figure:
        """Create portfolio allocation pie chart using latest data"""
        if portfolio_df.empty:
            return go.Figure()

        # Get latest allocation data - ensure we get a single row
        latest_date = portfolio_df['Date'].max()
        latest_allocation = portfolio_df[portfolio_df['Date'] == latest_date].iloc[-1]

        # Prepare data for pie chart (exclude Date column and zero values)
        allocation_data = []
        for col in portfolio_df.columns:
            if col != 'Date':
                value = latest_allocation[col]
                if pd.notna(value) and value > 0:
                    allocation_data.append({
                        'Security': col,
                        'Value': float(value)
                    })

        if not allocation_data:
            return go.Figure()

        allocation_df = pd.DataFrame(allocation_data)

        fig = px.pie(
            allocation_df,
            values='Value',
            names='Security',
            title='TDI Portfolio Allocation (Latest)',
            color_discrete_sequence=px.colors.qualitative.Set3
        )

        fig.update_traces(textposition='inside', textinfo='percent+label')
        fig.update_layout(height=400)

        return fig


    def create_tdi_portfolio_value_chart(account_df: pd.DataFrame) -> go.Figure:
        """Create portfolio value over time chart"""
        if account_df.empty:
            return go.Figure()

        fig = go.Figure()

        fig.add_trace(go.Scatter(
            x=account_df['Date'],
            y=account_df['Ending Balance'],
            mode='lines+markers',
            name='Portfolio Value',
            line=dict(color='#1f77b4', width=2),
            marker=dict(size=6)
        ))

        fig.update_layout(
            title='TDI Portfolio Value Over Time',
            xaxis_title='Date',
            yaxis_title='Portfolio Value (CAD)',
            height=400,
            showlegend=True,
            hovermode='x unified'
        )

        return fig


    def create_tdi_dividend_income_chart(dividend_df: pd.DataFrame) -> go.Figure:
        """Create dividend income over time chart"""
        if dividend_df.empty:
            return go.Figure()

        fig = go.Figure()

        # Individual security dividends as stacked bars
        securities = ['VSP', 'VCN', 'TDB900C', 'TDB902C']
        colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728']

        for i, security in enumerate(securities):
            if security in dividend_df.columns:
                fig.add_trace(go.Bar(
                    x=dividend_df['Date'],
                    y=dividend_df[security],
                    name=security,
                    marker_color=colors[i % len(colors)]
                ))

        # Add total monthly line
        if 'Total Monthly' in dividend_df.columns:
            fig.add_trace(go.Scatter(
                x=dividend_df['Date'],
                y=dividend_df['Total Monthly'],
                mode='lines+markers',
                name='Total Monthly',
                line=dict(color='black', width=2),
                marker=dict(size=8),
                yaxis='y2'
            ))

        fig.update_layout(
            title='TDI Dividend Income Over Time',
            xaxis_title='Date',
            yaxis_title='Individual Security Dividends (CAD)',
            yaxis2=dict(
                title='Total Monthly Dividends (CAD)',
                overlaying='y',
                side='right'
            ),
            height=400,
            barmode='stack',
            hovermode='x unified'
        )

        return fig


    def create_tdi_asset_performance_chart(portfolio_df: pd.DataFrame) -> go.Figure:
        """Create asset performance comparison chart"""
        if portfolio_df.empty:
            return go.Figure()

        fig = go.Figure()

        securities = ['VCN', 'VSP', 'TDB900C', 'TDB902C']
        colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728']

        for i, security in enumerate(securities):
            if security in portfolio_df.columns:
                fig.add_trace(go.Scatter(
                    x=portfolio_df['Date'],
                    y=portfolio_df[security],
                    mode='lines+markers',
                    name=security,
                    line=dict(color=colors[i % len(colors)], width=2),
                    marker=dict(size=4)
                ))

        fig.update_layout(
            title='TDI Asset Performance Comparison',
            xaxis_title='Date',
            yaxis_title='Asset Value (CAD)',
            height=400,
            showlegend=True,
            hovermode='x unified'
        )

        return fig


    def display_tdi_tab():
        """Main function to display the TDI investment tab"""
        st.subheader("📈 TDI Investment Holdings (archived)")

        # Initialize tracker
        tracker = TDIInvestmentTracker(data_folder=_TDI["dir"])

        # Filters section
        st.subheader("🔍 Filters")

        col1, col2, col3 = st.columns([2, 1, 1])

        with col1:
            date_filter = st.selectbox(
                "Date Range",
                ["All Time", "This Year", "Last Year", "This Month", "Last Month", "Custom Range"],
                index=0,
                key="tdi_date_filter"
            )

        custom_start: Optional[date] = None
        custom_end: Optional[date] = None
        if date_filter == "Custom Range":
            with col2:
                custom_start = st.date_input("Start Date",
                                        value=date.today() - timedelta(days=365),
                                        key="tdi_start_date")
            with col3:
                custom_end = st.date_input("End Date",
                                        value=date.today(),
                                        key="tdi_end_date")

        # Security types filter
        security_types = ["VCN", "VSP", "TDB900C", "TDB902C", "Cash"]
        selected_securities = st.multiselect(
            "Security Types",
            security_types,
            default=security_types,
            key="tdi_securities"
        )

        # Load data
        account_df = tracker.load_account_summary()
        dividend_df = tracker.load_dividend_summary()
        portfolio_df = tracker.load_portfolio_allocation()
        transactions_df = tracker.load_transaction_summary()

        # Apply filters
        if not account_df.empty:
            account_df = tracker.filter_data_by_date(account_df, date_filter, custom_start, custom_end)

        if not dividend_df.empty:
            dividend_df = tracker.filter_data_by_date(dividend_df, date_filter, custom_start, custom_end)

        if not portfolio_df.empty:
            portfolio_df = tracker.filter_data_by_date(portfolio_df, date_filter, custom_start, custom_end)

        if not transactions_df.empty:
            transactions_df = tracker.filter_data_by_date(transactions_df, date_filter, custom_start, custom_end)
            transactions_df = tracker.filter_transactions_by_security(transactions_df, selected_securities)

        # --- Total Dividends Earned (from Cumulative Income column) ---
        total_dividends = 0.0
        if not dividend_df.empty and "Cumulative Income" in dividend_df.columns:
            # ensure numeric
            dividend_df["Cumulative Income"] = pd.to_numeric(dividend_df["Cumulative Income"], errors="coerce")

            # filter by date range (re-use your existing date filter helpers)
            filtered_div = tracker.filter_data_by_date(dividend_df, date_filter, custom_start, custom_end)

            # take the last available Cumulative Income value in the filtered range
            if not filtered_div.empty:
                total_dividends = float(filtered_div["Cumulative Income"].iloc[-1])

        # Calculate and display KPIs
        if not account_df.empty or not transactions_df.empty:
            st.subheader("📊 Key Performance Indicators")

            kpis = tracker.calculate_tdi_kpis(account_df, transactions_df)

            # Helper function for formatting
            def fmt_money(x, suffix=" CAD"):
                if x is None or (isinstance(x, float) and math.isnan(x)):
                    return "—"
                return f"${x:,.2f}{suffix}"

            def fmt_pct(x):
                if x is None or (isinstance(x, float) and math.isnan(x)):
                    return "—"
                return f"{x*100:,.2f}%"

            # KPI Display - Row 1
            kpi_col1, kpi_col2, kpi_col3 = st.columns(3)
            with kpi_col1:
                st.metric("Total Portfolio Value", fmt_money(kpis['Total Portfolio Value']))
            with kpi_col2:
                st.metric("Cost Basis", fmt_money(kpis['Cost Basis']))
            with kpi_col3:
                st.metric("Total Return", fmt_money(kpis['Total Return']))

            # KPI Display - Row 2
            kpi_col4, kpi_col5, kpi_col6 = st.columns(3)
            with kpi_col4:
                st.metric("Annualized Return (TWRR)", fmt_pct(kpis['Annualized Return (TWRR)']))
            with kpi_col5:
                st.metric("Volatility (Annualized)", fmt_pct(kpis['Volatility']))
            with kpi_col6:
                st.metric("Total Dividends Earned", fmt_money(total_dividends, suffix=""))

            st.divider()

            # Charts section
            st.subheader("📈 Performance Analysis")

            chart_col1, chart_col2 = st.columns(2)

            with chart_col1:
                # Portfolio allocation chart
                allocation_chart = create_tdi_portfolio_allocation_chart(portfolio_df)
                if allocation_chart.data:
                    st.plotly_chart(allocation_chart, width="stretch")
                else:
                    st.info("No portfolio allocation data available for selected filters.")

                # Dividend income chart
                dividend_chart = create_tdi_dividend_income_chart(dividend_df)
                if dividend_chart.data:
                    st.plotly_chart(dividend_chart, width="stretch")
                else:
                    st.info("No dividend data available for selected filters.")

            with chart_col2:
                # Portfolio value over time
                value_chart = create_tdi_portfolio_value_chart(account_df)
                if value_chart.data:
                    st.plotly_chart(value_chart, width="stretch")
                else:
                    st.info("No account data available for selected filters.")

                # Asset performance comparison
                performance_chart = create_tdi_asset_performance_chart(portfolio_df)
                if performance_chart.data:
                    st.plotly_chart(performance_chart, width="stretch")
                else:
                    st.info("No portfolio allocation data available for selected filters.")

            # Data tables section
            st.subheader("📋 Investment Details")

            # Account Summary Table
            if not account_df.empty:
                with st.expander("💰 Account Summary", expanded=False):
                    display_account = account_df.copy()
                    display_account['Date'] = display_account['Date'].dt.strftime('%Y-%m-%d')
                    # Format monetary columns
                    money_cols = ['Beginning Balance', 'Contributions', 'Ending Balance',
                                'Monthly Change', 'Cumulative Return']
                    for col in money_cols:
                        if col in display_account.columns:
                            display_account[col] = display_account[col].apply(lambda x: f"${x:,.2f}")

                    st.dataframe(display_account, width="stretch")

            # Recent Transactions Table
            if not transactions_df.empty:
                with st.expander("🔍 Recent Transactions", expanded=False):
                    # Show most recent 20 transactions
                    recent_transactions = transactions_df.nlargest(20, 'Date')
                    display_transactions = recent_transactions.copy()
                    display_transactions['Date'] = display_transactions['Date'].dt.strftime('%Y-%m-%d')
                    # Format monetary columns
                    if 'Price' in display_transactions.columns:
                        display_transactions['Price'] = display_transactions['Price'].apply(
                            lambda x: f"${x:,.2f}" if pd.notna(x) else "—")
                    if 'Amount' in display_transactions.columns:
                        display_transactions['Amount'] = display_transactions['Amount'].apply(
                            lambda x: f"${x:,.2f}" if pd.notna(x) else "—")

                    st.dataframe(display_transactions, width="stretch")

            # Portfolio Allocation History
            if not portfolio_df.empty:
                with st.expander("🎯 Portfolio Allocation History", expanded=False):
                    display_portfolio = portfolio_df.copy()
                    display_portfolio['Date'] = display_portfolio['Date'].dt.strftime('%Y-%m-%d')
                    # Format monetary columns (all except Date)
                    for col in display_portfolio.columns:
                        if col != 'Date':
                            display_portfolio[col] = display_portfolio[col].apply(
                                lambda x: f"{x:.2%}" if pd.notna(x) else "—")


                    st.dataframe(display_portfolio, width="stretch")

            # Dividend Summary
            if not dividend_df.empty:
                with st.expander("💵 Dividend Summary", expanded=False):
                    display_dividend = dividend_df.copy()
                    display_dividend['Date'] = display_dividend['Date'].dt.strftime('%Y-%m-%d')

                    # 🔻 remove ghost columns
                    display_dividend = display_dividend.loc[:, ~display_dividend.columns.str.contains(r'^Unnamed')]

                    # Format monetary columns (all except Date)
                    for col in display_dividend.columns:
                        if col != 'Date':
                            display_dividend[col] = display_dividend[col].apply(
                                lambda x: f"${x:,.2f}" if pd.notna(x) else "—")

                    st.dataframe(display_dividend, width="stretch")

        else:
            st.warning("No TDI investment data available. Please check if the data files exist in the data folder.")
            st.info("Expected files:")
            st.code("""
            data/archive/tdi/tdi_account_summary.csv
            data/archive/tdi/tdi_dividend_summary.csv
            data/archive/tdi/tdi_portfolio_allocation.csv
            data/archive/tdi/tdi_transaction_summary.csv
            """)

    display_tdi_tab()
