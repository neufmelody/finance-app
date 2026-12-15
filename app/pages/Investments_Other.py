import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, date, timedelta
import os
import requests
import json
import math
from typing import Dict, List, Tuple, Optional
from math import isnan
import numpy as np

# Note: page layout is set once in app_dashboard.py (st.set_page_config removed from here)

class InvestmentTracker:

        # Add this helper method to the InvestmentTracker class
    def filter_contribution_activities(self, df: pd.DataFrame) -> pd.DataFrame:
        """Filter out transfer and withdrawal activities from contribution calculations"""
        if df.empty:
            return df

        # Filter out activities containing "transfer" or "withdrawal" (case insensitive)
        filtered_df = df[~df['Activity'].str.contains('transfer|withdrawal', case=False, na=False)]
        return filtered_df

    def __init__(self):
        self.data_folder = "data"
        self.sob_stocks_file = os.path.join(self.data_folder, "sob_stocks.csv")
        self.sob_prices_file = os.path.join(self.data_folder, "sob_historical_prices.csv")
        self.rrsp_file = os.path.join(self.data_folder, "rrsp_activity.csv")
        self.dpsp_file = os.path.join(self.data_folder, "dpsp_activity.csv")
        self.canada_life_mf_src = pd.DataFrame()
        self.canada_life_fi_src = pd.DataFrame()

        # Ensure data folder exists
        os.makedirs(self.data_folder, exist_ok=True)

        # Initialize historical prices file if it doesn't exist
        if not os.path.exists(self.sob_prices_file):
            self._create_historical_prices_file()

    def _create_historical_prices_file(self):
        """Create the historical prices CSV file"""
        df = pd.DataFrame(columns=['date', 'price_usd', 'price_cad', 'usd_cad_rate'])
        df.to_csv(self.sob_prices_file, index=False)

    def get_forex_rate(self, date_str: str) -> float:
        """
        Get historical USD/CAD exchange rate via yfinance (USDCAD=X).
        Fix: v5 used hardcoded annual approximations; this fetches real historical data.
        Falls back to 1.35 if the fetch fails.
        """
        try:
            import yfinance as yf
            target_date = pd.to_datetime(date_str).date()
            end_date = target_date + pd.Timedelta(days=5)
            hist = yf.Ticker("USDCAD=X").history(
                start=str(target_date), end=str(end_date)
            )
            if not hist.empty:
                return float(hist["Close"].iloc[0])
        except Exception:
            pass
        return 1.35  # fallback

    def load_stock_data(self) -> pd.DataFrame:
        """Load SOB stock data"""
        try:
            df = pd.read_csv(self.sob_stocks_file)
            df['Issue Date'] = pd.to_datetime(df['Issue Date'])
            return df
        except FileNotFoundError:
            st.error("SOB stocks data file not found!")
            return pd.DataFrame()

    def load_historical_prices(self) -> pd.DataFrame:
        """Load historical price data"""
        try:
            df = pd.read_csv(self.sob_prices_file)
            if not df.empty:
                df['date'] = pd.to_datetime(df['date'])
            return df
        except:
            return pd.DataFrame(columns=['date', 'price_usd', 'price_cad', 'usd_cad_rate'])

    def save_historical_prices(self, new_prices: List[Dict]):
        """Save new historical prices to CSV"""
        existing_df = self.load_historical_prices()

        if not existing_df.empty:
            existing_df['date'] = pd.to_datetime(existing_df['date'])

        for price_entry in new_prices:
            # Normalise to Timestamp so new and existing dates compare/sort together
            entry_date = pd.to_datetime(price_entry['date']).normalize()
            # Get forex rate for the date
            forex_rate = self.get_forex_rate(price_entry['date'])
            price_cad = price_entry['price_usd'] * forex_rate

            new_row = {
                'date': entry_date,
                'price_usd': price_entry['price_usd'],
                'price_cad': price_cad,
                'usd_cad_rate': forex_rate
            }

            # Check if date already exists, update if so
            if not existing_df.empty and (existing_df['date'] == entry_date).any():
                existing_df.loc[existing_df['date'] == entry_date,
                               ['price_usd', 'price_cad', 'usd_cad_rate']] = [
                    price_entry['price_usd'], price_cad, forex_rate
                ]
            else:
                existing_df = pd.concat([existing_df, pd.DataFrame([new_row])], ignore_index=True)

        # Sort by date and save
        existing_df['date'] = pd.to_datetime(existing_df['date'])
        existing_df = existing_df.sort_values('date').reset_index(drop=True)
        existing_df.to_csv(self.sob_prices_file, index=False, date_format='%Y-%m-%d')
        return existing_df

    def calculate_metrics(self, stock_df: pd.DataFrame, price_df: pd.DataFrame, currency: str = 'USD') -> Dict:
        """Calculate investment metrics"""
        if price_df.empty:
            return {}

        current_price = price_df.iloc[-1][f'price_{currency.lower()}'] if not price_df.empty else 0

        # Calculate PI (Paid-In Capital) - Cash Cost for vested/exercised shares
        pi_col = f'Cash Cost ({currency})'
        pi = stock_df[pi_col].sum() if pi_col in stock_df.columns else 0

        # Calculate current portfolio value
        total_shares = stock_df['Original Grant/Shares'].sum()
        current_value = total_shares * current_price

        # For this example, assuming no distributions yet (D = 0)
        distributions = 0

        # Calculate metrics
        residual_value = current_value  # All value is unrealized for now

        metrics = {
            'PI (Paid-In Capital)': pi,
            'Current Share Price': current_price,
            'Total Shares': total_shares,
            'Current Portfolio Value': current_value,
            'Distributions (D)': distributions,
            'Residual Value (RV)': residual_value,
            'DPI (Distributions/PI)': distributions / pi if pi > 0 else 0,
            'RVPI (Residual Value/PI)': residual_value / pi if pi > 0 else 0,
            'TVPI (Total Value/PI)': (distributions + residual_value) / pi if pi > 0 else 0,
            'Currency': currency
        }

        return metrics

    def load_canada_life_data(self, account_type: str = 'RRSP') -> pd.DataFrame:
        """Load Canada Life RRSP or DPSP data (adds Txn_Type classification)."""
        try:
            file_path = self.rrsp_file if account_type == 'RRSP' else self.dpsp_file
            df = pd.read_csv(file_path)
            if df.empty:
                return df

            # Parse date & contribution category
            df['Date'] = pd.to_datetime(df['Date'])
            df['Contribution_Category'] = df['Fund'].str.extract(r' - (.+)$')
            df['Fund_Base'] = df['Fund'].str.replace(r' - .+$', '', regex=True)

            # Transaction type classification from Activity (case-insensitive)
            def _txn_type(activity: str) -> str:
                a = str(activity).lower()
                if 'gia' in a:
                    return 'FI Reinvestment'                  # always wins if present
                if 'partial withdrawal' in a or 'withdrawal' in a:
                    return 'Withdrawal'
                if 'contribution' in a:
                    return 'Contribution'
                if 'transfer' in a:
                    return 'Transfer'
                return 'Other'

            df['Txn_Type'] = df['Activity'].apply(_txn_type)

            return df

        except FileNotFoundError:
            st.error(f"{account_type} data file not found!")
            return pd.DataFrame()


    def process_canada_life_data(self, df: pd.DataFrame):
        """
        Prepare Mutual Funds (unit-based) and Fixed Income (lot-based with monthly compounding).
        - Mutual Funds: include ALL rows so unit reductions from transfers/withdrawals are reflected.
        - Fixed Income: treat each positive in-flow as a 'lot' with its own annual % rate (from Unit_Price).
                        Treat out-flows FIFO. Compound monthly per lot; pro-rate within partial months.
        - FI Reinvestments (GIA): handled as internal flows (not contributions). Positive = new lot at new rate;
                                Negative = outflow (FIFO). This moves principal between rates without
                                counting as external cash.
        """
        if df.empty:
            return pd.DataFrame(), pd.DataFrame()

        # ---------- MUTUAL FUNDS (unit-based) ----------
        mf = df[df['Number_of_Units'].notna() & (df['Number_of_Units'] != 0)].copy()
        if not mf.empty:
            mf = mf.sort_values(['Fund', 'Date'])
            mf['Total_Units_Held'] = mf.groupby('Fund')['Number_of_Units'].cumsum()
            mf['Current_Value'] = mf['Unit_Price'] * mf['Total_Units_Held']

        # ---------- FIXED INCOME (lot-based compounding) ----------
        fi = df[df['Number_of_Units'].isna() | (df['Number_of_Units'] == 0)].copy()
        if fi.empty:
            return mf, pd.DataFrame()

        fi = fi.rename(columns={'Unit_Price': 'Interest_Rate'})  # annual percentage
        fi = fi.sort_values(['Fund', 'Date'])
        fi['Activity_Amount'] = pd.to_numeric(fi['Activity_Amount'], errors='coerce').fillna(0.0)

        # Helper: month-end & days-in-month
        import calendar
        def _month_end(ts):
            return pd.Timestamp(ts.year, ts.month, calendar.monthrange(ts.year, ts.month)[1])
        def _days_in_month(ts):
            return calendar.monthrange(ts.year, ts.month)[1]

        # Lot ledger with partial-month accrual (from txn-date to month-end, then monthlies)
        class _FILedger:
            def __init__(self):
                self.lots = []  # each: {'principal_balance', 'rate_apr', 'last_accrual_date'}

            def _accrue_to(self, target):
                target = pd.Timestamp(target)
                for lot in self.lots:
                    current = pd.Timestamp(lot['last_accrual_date'])
                    if current >= target or lot['principal_balance'] <= 0:
                        lot['last_accrual_date'] = target
                        continue
                    while current < target:
                        eom = _month_end(current)
                        if current == eom:
                            # avoid stalling exactly at EOM
                            current = current + pd.Timedelta(days=1)
                            continue
                        period_end = min(eom, target)
                        dpm = _days_in_month(current)
                        day_frac = (period_end - current).days / dpm
                        monthly_rate = (lot['rate_apr'] or 0.0) / 100.0 / 12.0
                        lot['principal_balance'] *= (1.0 + monthly_rate * day_frac)
                        current = period_end
                    lot['last_accrual_date'] = target

            def deposit(self, amount, rate_apr, date):
                self._accrue_to(date)
                self.lots.append({
                    'principal_balance': float(amount),
                    'rate_apr': float(rate_apr) if pd.notna(rate_apr) else 0.0,
                    'last_accrual_date': pd.Timestamp(date)
                })

            def withdraw(self, amount, date, method='FIFO'):
                self._accrue_to(date)
                remaining = float(abs(amount))
                if method == 'FIFO':
                    i = 0
                    while remaining > 1e-8 and i < len(self.lots):
                        bal = self.lots[i]['principal_balance']
                        take = min(bal, remaining)
                        self.lots[i]['principal_balance'] -= take
                        remaining -= take
                        if self.lots[i]['principal_balance'] <= 1e-8:
                            self.lots.pop(i)
                        else:
                            i += 1
                else:  # LIFO (not used, but available)
                    i = len(self.lots) - 1
                    while remaining > 1e-8 and i >= 0:
                        bal = self.lots[i]['principal_balance']
                        take = min(bal, remaining)
                        self.lots[i]['principal_balance'] -= take
                        remaining -= take
                        if self.lots[i]['principal_balance'] <= 1e-8:
                            self.lots.pop(i)
                        i -= 1

            def value(self, asof):
                self._accrue_to(asof)
                return sum(l['principal_balance'] for l in self.lots)

        latest_rows = []
        # Treat FI cashflows:
        #   + Inflows:  Txn_Type in {Contribution, Transfer, FI Reinvestment} & amount > 0  -> deposit
        #   + Outflows: Txn_Type in {Withdrawal,  Transfer, FI Reinvestment} & amount < 0  -> withdraw
        for fund, g in fi.groupby('Fund', sort=False):
            ledger = _FILedger()
            g = g.sort_values('Date')
            for _, r in g.iterrows():
                amt   = float(r['Activity_Amount'])
                ttype = (r['Txn_Type'] or '').strip()
                rate  = r['Interest_Rate']
                d     = r['Date']

                if ttype == 'Withdrawal':
                    ledger.withdraw(abs(amt), d)                    # ALWAYS outflow
                elif ttype == 'Contribution':
                    if amt >= 0:
                        ledger.deposit(amt, rate, d)
                    else:
                        ledger.withdraw(abs(amt), d)
                elif ttype in ('Transfer', 'FI Reinvestment'):
                    if amt >= 0:
                        ledger.deposit(amt, rate, d)                # internal in-flow
                    else:
                        ledger.withdraw(abs(amt), d)                # internal out-flow


            asof = g['Date'].max()
            val = ledger.value(asof)
            # for table: approximate "units" as net cash flow (for display only)
            net_cf = g.loc[(g['Txn_Type'].isin(['Contribution', 'Transfer', 'FI Reinvestment']) & (g['Activity_Amount'] > 0)), 'Activity_Amount'].sum() \
                    + g.loc[(g['Txn_Type'].isin(['Withdrawal', 'Transfer', 'FI Reinvestment']) & (g['Activity_Amount'] < 0)), 'Activity_Amount'].sum()

            # inside process_canada_life_data, when appending each FI "latest row"
            base = (
                g['Fund_Base'].iloc[0]
                if 'Fund_Base' in g.columns
                else str(g['Fund'].iloc[0]).split(' - ')[0]   # fallback if needed
            )

            latest_rows.append({
                'Fund': fund,
                'Fund_Base': base,
                'Contribution_Category': g['Contribution_Category'].iloc[-1] if 'Contribution_Category' in g else None,
                'Interest_Rate': g['Interest_Rate'].ffill().iloc[-1] if 'Interest_Rate' in g else np.nan,
                'Total_Units_Held': net_cf,      # informational for FI
                'Current_Value': val,
                'Date': asof
            })

        fi_latest = pd.DataFrame(latest_rows)
        return mf, fi_latest



    def filter_data_by_date(self, df: pd.DataFrame, date_filter: str, custom_start: Optional[date] = None, custom_end: Optional[date] = None) -> pd.DataFrame:
        """Filter data by date range"""
        if df.empty:
            return df

        today = pd.Timestamp.now().date()

        if date_filter == "All Time":
            return df
        elif date_filter == "Year to Date":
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
                # Last day of previous month
                end_date = pd.Timestamp(today.year, today.month, 1) - pd.Timedelta(days=1)
            return df[(df['Date'] >= start_date) & (df['Date'] <= end_date)]
        elif date_filter == "Custom Range" and custom_start and custom_end:
            return df[(df['Date'] >= pd.Timestamp(custom_start)) & (df['Date'] <= pd.Timestamp(custom_end))]
        else:
            return df

    def calculate_canada_life_kpis(self, mutual_funds: pd.DataFrame, fixed_income: pd.DataFrame, account_type: str = 'RRSP') -> Dict:
        """
        KPIs using Activity-based Txn_Type:
        - Contributions: ONLY rows with Txn_Type == 'Contribution'
        - Withdrawals:  ONLY rows with Txn_Type == 'Withdrawal' (absolute value)
        - Transfers & FI Reinvestment (GIA): internal; excluded from contribution/withdrawal totals
        - Total Return = Ending Value + Withdrawals − Contributions
        - Return % on Net Invested = Total Return / (Contributions − Withdrawals)
        Employer/Member split is from Contributions only. For DPSP: all contributions are Employer.
        """
        kpis = {
            'Total_MF_Value': 0.0,
            'Total_FI_Value': 0.0,
            'Total_Portfolio_Value': 0.0,

            # flow totals
            'Total_Contributions': 0.0,
            'Total_Withdrawals': 0.0,      # signed (withdrawals usually negative)
            'Total_Transfers': 0.0,        # NEW: signed

            # contribution split
            'Employer_Contributions': 0.0,
            'Member_Contributions': 0.0,

            # performance
            'Unrealized_Return': 0.0,
            'Net_Invested': 0.0,
            'Total_Return': 0.0,
            'Return_Percentage': float('nan')
        }

        # ---- Portfolio values (use latest per fund) ----
        if not mutual_funds.empty:
            latest_mf = mutual_funds.groupby('Fund').last(numeric_only=False).reset_index()
            kpis['Total_MF_Value'] = float(latest_mf['Current_Value'].sum())

        if not fixed_income.empty:
            kpis['Total_FI_Value'] = float(fixed_income['Current_Value'].sum())

        kpis['Total_Portfolio_Value'] = kpis['Total_MF_Value'] + kpis['Total_FI_Value']

        # ---- Flow totals from source rows (signed) ----
        mf_src = getattr(self, 'canada_life_mf_src', None)
        fi_src = getattr(self, 'canada_life_fi_src', None)

        def _safe_concat(a, b):
            parts = []
            if a is not None and not a.empty: parts.append(a)
            if b is not None and not b.empty: parts.append(b)
            return pd.concat(parts, axis=0, ignore_index=True) if parts else pd.DataFrame()

        all_src = _safe_concat(mf_src, fi_src)
        if not all_src.empty:
            # contributions (only Txn_Type == 'Contribution')
            contrib_df = all_src[all_src['Txn_Type'] == 'Contribution']
            kpis['Total_Contributions'] = float(contrib_df['Activity_Amount'].sum())

            # withdrawals (signed, usually negative)
            kpis['Total_Withdrawals'] = float(
                all_src.loc[all_src['Txn_Type'] == 'Withdrawal', 'Activity_Amount'].sum()
            )

            # transfers (signed, positive for inbound, negative for outbound)
            kpis['Total_Transfers'] = float(
                all_src.loc[all_src['Txn_Type'] == 'Transfer', 'Activity_Amount'].sum()
            )

            # employer / member split only among contributions
            if account_type == 'DPSP':
                kpis['Employer_Contributions'] = kpis['Total_Contributions']
                kpis['Member_Contributions'] = 0.0
            else:
                emp = contrib_df[contrib_df['Contribution_Category']
                                    .str.contains('Employer', na=False)]['Activity_Amount'].sum()
                mem = contrib_df[contrib_df['Contribution_Category']
                                    .str.contains('Member|Employee|EE', na=False)]['Activity_Amount'].sum()
                kpis['Employer_Contributions'] = float(emp)
                kpis['Member_Contributions'] = float(mem)

        # ---- Performance math (revised per your spec) ----
        # Unrealized return is current value minus contributions (unchanged)
        kpis['Unrealized_Return'] = kpis['Total_Portfolio_Value'] - kpis['Total_Contributions']

        # NEW formulas:
        # Net_Invested = Contributions + Withdrawals + Transfers
        kpis['Net_Invested'] = (
            kpis['Total_Contributions']
            + kpis['Total_Withdrawals']
            + kpis['Total_Transfers']
        )

        # Total_Return = Ending Value + Withdrawals + Transfers − Contributions
        kpis['Total_Return'] = (
            kpis['Total_Portfolio_Value']
            - kpis['Net_Invested']
        )

        # Return % only when denominator is positive and non-trivial
        if kpis['Net_Invested'] > 1e-6:
            kpis['Return_Percentage'] = kpis['Total_Return'] / kpis['Net_Invested'] * 100.0
        else:
            kpis['Return_Percentage'] = float('nan')

        return kpis



def create_price_chart(price_df: pd.DataFrame, currency: str = 'USD'):
    """Create stock price chart"""
    if price_df.empty:
        st.info("No historical price data available. Please add some price points below.")
        return

    fig = go.Figure()

    price_col = f'price_{currency.lower()}'

    fig.add_trace(go.Scatter(
        x=price_df['date'],
        y=price_df[price_col],
        mode='lines+markers',
        name=f'S.O.B Stock Price ({currency})',
        line=dict(color='#1f77b4', width=2),
        marker=dict(size=6)
    ))

    fig.update_layout(
        title=f'S.O.B — Stock Price History ({currency})',
        xaxis_title='Date',
        yaxis_title=f'Share Price ({currency})',
        height=400,
        showlegend=False,
        hovermode='x unified'
    )

    return fig


def create_canada_life_charts(mutual_funds: pd.DataFrame,
                              fixed_income: pd.DataFrame,
                              account_type: str,
                              source_rows: pd.DataFrame):

    """Create Canada Life investment charts"""
    charts = {}

    # Portfolio Allocation Pie Chart
    if not mutual_funds.empty or not fixed_income.empty:
        allocation_data = []

        if not mutual_funds.empty:
            latest_mf = mutual_funds.groupby('Fund_Base').last().reset_index()
            for _, row in latest_mf.iterrows():
                allocation_data.append({
                    'Fund': row['Fund_Base'],
                    'Value': row['Current_Value'],
                    'Type': 'Mutual Fund'
                })

        if not fixed_income.empty:
            fi_plot = fixed_income.copy()
            if 'Fund_Base' not in fi_plot.columns:
                fi_plot['Fund_Base'] = fi_plot['Fund'].str.replace(r' - .+$', '', regex=True)

            # if you have a single latest row per FI fund already, you can just use fi_plot;
            # otherwise take the latest per Fund_Base
            latest_fi = (fi_plot.sort_values('Date')
                                .groupby('Fund_Base', as_index=False)
                                .last())

            for _, row in latest_fi.iterrows():
                allocation_data.append({
                    'Fund': row['Fund_Base'],
                    'Value': row['Current_Value'],
                    'Type': 'Fixed Income'
                })

        if allocation_data:
            allocation_df = pd.DataFrame(allocation_data)

            charts['allocation'] = px.pie(
                allocation_df,
                values='Value',
                names='Fund',
                title=f'{account_type} Portfolio Allocation',
                color='Type',
                color_discrete_map={'Mutual Fund': '#1f77b4', 'Fixed Income': '#ff7f0e'}
            )

    # Performance Over Time
    if not mutual_funds.empty:
        # Portfolio value over time
        mf_performance = mutual_funds.groupby(['Date', 'Fund_Base']).agg({
            'Current_Value': 'last'
        }).reset_index()

        charts['performance'] = px.line(
            mf_performance,
            x='Date',
            y='Current_Value',
            color='Fund_Base',
            title=f'{account_type} Mutual Funds Performance Over Time',
            labels={'Current_Value': 'Portfolio Value (CAD)', 'Date': 'Date'}
        )

    # ---- Contribution History (Activity-driven; uses source_rows) ----
    charts['contributions'] = None
    if source_rows is not None and not source_rows.empty:
        contrib = source_rows[source_rows['Txn_Type'] == 'Contribution'].copy()

        if not contrib.empty:
            # Normalize employer/member split ONLY for contributions
            if account_type == 'DPSP':
                contrib['Employer'] = contrib['Activity_Amount']
                contrib['Member'] = 0.0
            else:
                contrib['Employer'] = np.where(
                    contrib['Contribution_Category'].str.contains('Employer', na=False),
                    contrib['Activity_Amount'], 0.0
                )
                contrib['Member'] = np.where(
                    contrib['Contribution_Category'].str.contains('Member|Employee|EE', na=False),
                    contrib['Activity_Amount'], 0.0
                )

            # Month bucket
            contrib['YearMonth'] = contrib['Date'].dt.to_period('M').dt.to_timestamp()

            monthly = contrib.groupby('YearMonth', as_index=False).agg({
                'Employer': 'sum',
                'Member': 'sum',
                'Activity_Amount': 'sum'
            }).rename(columns={'Activity_Amount': 'Total'})

            # Stacked bar: Employer vs Member
            melt = monthly.melt(id_vars=['YearMonth'],
                                value_vars=['Employer', 'Member'],
                                var_name='Type',
                                value_name='Amount')

            charts['contributions'] = px.bar(
                melt,
                x='YearMonth',
                y='Amount',
                color='Type',
                barmode='stack',
                title=f'{account_type} Monthly Contributions (Employer vs Member)'
            )


    # Asset Class Breakdown - Updated to handle DPSP vs RRSP and filter out transfers/withdrawals
    if not mutual_funds.empty:
        # Filter out transfers and withdrawals
        mf_breakdown = mutual_funds[~mutual_funds['Activity'].str.contains('transfer|withdrawal', case=False, na=False)]

        if not mf_breakdown.empty:
            if account_type == 'DPSP':
                # For DPSP, group by fund instead of contribution category
                category_summary = mf_breakdown.groupby('Fund_Base').agg({
                    'Activity_Amount': 'sum',
                    'Current_Value': 'last'
                }).reset_index()
                category_summary = category_summary.rename(columns={'Fund_Base': 'Category'})
            else:
                # For RRSP, group by contribution category
                category_summary = mf_breakdown.groupby('Contribution_Category').agg({
                    'Activity_Amount': 'sum',
                    'Current_Value': 'last'
                }).reset_index()
                category_summary = category_summary.rename(columns={'Contribution_Category': 'Category'})

            charts['asset_breakdown'] = px.bar(
                category_summary,
                x='Category',
                y=['Activity_Amount', 'Current_Value'],
                title=f'{account_type} Asset Breakdown' + (' by Fund' if account_type == 'DPSP' else ' by Contribution Type') + ' (Excluding Transfers/Withdrawals)',
                labels={'value': 'Amount (CAD)', 'Category': 'Fund' if account_type == 'DPSP' else 'Contribution Type'},
                barmode='group'
            )

    return charts


def create_growth_chart(price_df: pd.DataFrame, currency: str = 'USD'):
    """Create quarterly growth chart"""
    if len(price_df) < 2:
        return None

    price_col = f'price_{currency.lower()}'

    # Calculate quarterly growth (simplified - using available data points)
    growth_data = []
    for i in range(1, len(price_df)):
        prev_price = price_df.iloc[i-1][price_col]
        curr_price = price_df.iloc[i][price_col]
        growth = ((curr_price - prev_price) / prev_price) * 100 if prev_price > 0 else 0

        growth_data.append({
            'date': price_df.iloc[i]['date'],
            'growth': growth,
            'quarter': f"Q{i}"  # Simplified quarter naming
        })

    if not growth_data:
        return None

    growth_df = pd.DataFrame(growth_data)

    fig = go.Figure()

    # Color bars based on positive/negative growth
    colors = ['green' if x >= 0 else 'red' for x in growth_df['growth']]

    fig.add_trace(go.Bar(
        x=growth_df['quarter'],
        y=growth_df['growth'],
        marker_color=colors,
        name='QoQ Growth %'
    ))

    fig.update_layout(
        title=f'S.O.B - Growth Rate (%) - {currency}',
        xaxis_title='Period',
        yaxis_title='Growth Rate (%)',
        height=300,
        showlegend=False
    )

    return fig


def main():
    st.title("💼 Investments - Other")

    # Initialize tracker
    tracker = InvestmentTracker()

    # Create tabs for different investments
    # v7.0: TDI Investments tab moved to pages/Archive.py (account closed Aug 2025)
    tab1, tab2, tab4, tab5 = st.tabs(["📈 Salas O'Brien Stocks", "🏦 Canada Life Holdings", "🏛️ RBC TFSA", "🔮 Future Investments"])

#region Tab 1: Salas O'Brien Stocks
    with tab1:
        st.header("Salas O'Brien Stock Holdings")

        # Currency selector
        currency = st.selectbox("Display Currency", ["USD", "CAD"], index=0)

        # Load data
        stock_df = tracker.load_stock_data()
        price_df = tracker.load_historical_prices()

        if not stock_df.empty:
            # Display current holdings
            col1, col2 = st.columns([2, 1])

            with col1:
                st.subheader("Current Holdings")

                # Format the display dataframe
                display_df = stock_df.copy()
                display_df['Issue Date'] = display_df['Issue Date'].dt.strftime('%Y-%m-%d')

                # Select relevant columns for display
                display_cols = ['Share Type', 'Security Type', 'Status', 'Issue Date',
                               'Original Grant/Shares', 'Vested', 'Exercised']
                if currency == 'USD':
                    display_cols.extend(['Exercise Price (USD)', 'Cash Cost (USD)'])
                else:
                    display_cols.extend(['Exercise Price (CAD)', 'Cash Cost (CAD)'])

                available_cols = [col for col in display_cols if col in display_df.columns]
                st.dataframe(display_df[available_cols], width="stretch")

            with col2:
                # Calculate and display KPIs
                metrics = tracker.calculate_metrics(stock_df, price_df, currency)

                if metrics:
                    st.subheader("Key Performance Indicators")

                    # Create KPI cards
                    kpi_container = st.container()

                    with kpi_container:
                        st.metric("Current Share Price", f"{metrics['Current Share Price']:.2f} {currency}")
                        st.metric("Total Shares", f"{int(metrics['Total Shares']):,}")
                        st.metric("Current Portfolio Value", f"{metrics['Current Portfolio Value']:,.2f} {currency}")

                        if metrics['PI (Paid-In Capital)'] > 0:
                            st.metric("TVPI (Total Multiple)", f"{metrics['TVPI (Total Value/PI)']:.2f}x")
                            st.metric("RVPI (Unrealized Multiple)", f"{metrics['RVPI (Residual Value/PI)']:.2f}x")

        # Charts section
        st.subheader("Performance Analysis")

        col1, col2 = st.columns(2)

        with col1:
            # Stock price chart
            price_chart = create_price_chart(price_df, currency)
            if price_chart:
                st.plotly_chart(price_chart, width="stretch")

        with col2:
            # Growth chart
            growth_chart = create_growth_chart(price_df, currency)
            if growth_chart:
                st.plotly_chart(growth_chart, width="stretch")
            else:
                st.info("Growth chart will appear when more price data is available.")

        # Historical price input section
        st.subheader("📊 Update Historical Stock Prices")

        with st.expander("Add Historical Price Data", expanded=len(price_df) == 0):
            st.write("Input format: Enter multiple price points (Date: YYYY-MM-DD, Price: USD)")

            # Text area for bulk input
            price_input = st.text_area(
                "Enter historical prices (one per line): Date,Price",
                placeholder="2023-01-01,25.50\n2023-06-01,32.75\n2024-01-01,45.20",
                height=100
            )

            if st.button("💾 Save Historical Prices", type="primary"):
                if price_input.strip():
                    try:
                        lines = price_input.strip().split('\n')
                        new_prices = []

                        for line in lines:
                            if ',' in line:
                                date_str, price_str = line.split(',', 1)
                                date_str = date_str.strip()
                                price_val = float(price_str.strip())

                                # Validate date format
                                pd.to_datetime(date_str)

                                new_prices.append({
                                    'date': date_str,
                                    'price_usd': price_val
                                })

                        if new_prices:
                            updated_df = tracker.save_historical_prices(new_prices)
                            st.success(f"✅ Added {len(new_prices)} price points!")
                            st.rerun()
                        else:
                            st.error("No valid price entries found.")

                    except Exception as e:
                        st.error(f"Error processing price data: {str(e)}")
                        st.error("Please use format: YYYY-MM-DD,price (one per line)")

        # Display current historical data
        if not price_df.empty:
            with st.expander("Current Historical Price Data"):
                display_price_df = price_df.copy()
                display_price_df['date'] = display_price_df['date'].dt.strftime('%Y-%m-%d')
                st.dataframe(display_price_df, width="stretch")
    #endregion
#region Tab 2: Canada Life Holdings
    with tab2:
        st.header("🏦 Canada Life Holdings")

        # Account type selector
        account_type = st.selectbox("Select Account Type", ["RRSP", "DPSP"], index=0)

        # Date filter
        col1, col2, col3 = st.columns([2, 1, 1])
        with col1:
            date_filter = st.selectbox(
                "Time Filter",
                ["All Time", "Year to Date", "Last Year", "This Month", "Last Month", "Custom Range"],
                index=0
            )

        custom_start: Optional[date] = None
        custom_end: Optional[date] = None
        if date_filter == "Custom Range":
            with col2:
                custom_start = st.date_input("Start Date", value=date.today() - timedelta(days=365))
            with col3:
                custom_end = st.date_input("End Date", value=date.today())

        # Transaction-type filter (Canada Life only)
        txn_types = ["Contribution", "Withdrawal", "Transfer", "FI Reinvestment", "Other"]
        selected_txn_types = st.multiselect("Transaction Types", txn_types, default=txn_types)

        # Load and process data
        raw_data = tracker.load_canada_life_data(account_type)

        if not raw_data.empty:
            # date filter
            filtered_data = tracker.filter_data_by_date(raw_data, date_filter, custom_start, custom_end)

            # NEW: transaction type filter
            filtered_data = filtered_data[filtered_data['Txn_Type'].isin(selected_txn_types)].copy()

            if not filtered_data.empty:
                # Keep sources for KPI math (Activity_Amount / Txn_Type split)
                tracker.canada_life_mf_src = filtered_data[filtered_data['Number_of_Units'].notna() & (filtered_data['Number_of_Units'] != 0)].copy()
                tracker.canada_life_fi_src = filtered_data[filtered_data['Number_of_Units'].isna() | (filtered_data['Number_of_Units'] == 0)].copy()

                # Process into MF holdings and FI (compounded) positions
                mutual_funds, fixed_income = tracker.process_canada_life_data(filtered_data)


                # Calculate KPIs
                kpis = tracker.calculate_canada_life_kpis(mutual_funds, fixed_income, account_type)
                pass  # math imported at module level

                def fmt_money(x, suffix=" CAD"):
                    if x is None or (isinstance(x, float) and math.isnan(x)):
                        return "—"
                    return f"${x:,.2f}{suffix}"

                def fmt_pct(x):
                    if x is None or (isinstance(x, float) and math.isnan(x)):
                        return "—"
                    return f"{x:,.2f}%"

                # Display KPIs
                st.subheader("📊 Portfolio Overview")

                # ---------- Row 1 ----------
                r1c1, r1c2, r1c3 = st.columns(3)
                with r1c1:
                    st.metric("Total Portfolio Value", fmt_money(kpis['Total_Portfolio_Value']))
                with r1c2:
                    st.metric("Mutual Funds Value", fmt_money(kpis['Total_MF_Value']))
                with r1c3:
                    st.metric("Fixed Income Value", fmt_money(kpis['Total_FI_Value']))

                st.divider()  # subtle separator (or use st.markdown("&nbsp;") for a small gap)

                # ---------- Row 2 ----------
                r2c1, r2c2, r2c3, r2c4 = st.columns(4)
                with r2c1:
                    st.metric("Total Contributions", fmt_money(kpis['Total_Contributions']))
                with r2c2:
                    st.metric("Total Withdrawals", fmt_money(kpis['Total_Withdrawals']))
                with r2c3:
                    st.metric("Total Transfers", fmt_money(kpis['Total_Transfers']))
                with r2c4:
                    st.metric("Total Return", fmt_money(kpis['Total_Return']))

                st.divider()

                # ---------- Row 3 ----------
                r3c1, r3c2, r3c3, r3c4 = st.columns(4)
                with r3c1:
                    st.metric("Employer Contributions", fmt_money(kpis['Employer_Contributions']))
                with r3c2:
                    st.metric("Member Contributions", fmt_money(kpis['Member_Contributions']))
                with r3c3:
                    st.metric("Unrealized Return", fmt_money(kpis['Unrealized_Return']))
                with r3c4:
                    st.metric("Net Invested", fmt_money(kpis['Net_Invested']))


                # Charts
                charts = create_canada_life_charts(mutual_funds, fixed_income, account_type, filtered_data)

                # Display charts in a grid
                if charts:
                    chart_col1, chart_col2 = st.columns(2)

                    with chart_col1:
                        if 'allocation' in charts:
                            st.plotly_chart(charts['allocation'], width="stretch")
                        if 'contributions' in charts:
                            st.plotly_chart(charts['contributions'], width="stretch")

                    with chart_col2:
                        if 'performance' in charts:
                            st.plotly_chart(charts['performance'], width="stretch")
                        if 'asset_breakdown' in charts:
                            st.plotly_chart(charts['asset_breakdown'], width="stretch")

                # Data Tables
                st.subheader("📋 Investment Details")

                # Mutual Funds Table
                if not mutual_funds.empty:
                    with st.expander("💹 Mutual Funds Holdings", expanded=True):
                        # Show latest position for each fund
                        latest_positions = mutual_funds.groupby('Fund').last().reset_index()
                        display_cols = ['Fund', 'Contribution_Category', 'Total_Units_Held',
                                       'Unit_Price', 'Current_Value', 'Date']

                        # Format for display
                        display_df = latest_positions[display_cols].copy()
                        display_df['Date'] = display_df['Date'].dt.strftime('%Y-%m-%d')
                        display_df['Unit_Price'] = display_df['Unit_Price'].round(2)
                        display_df['Current_Value'] = display_df['Current_Value'].round(2)
                        display_df['Total_Units_Held'] = display_df['Total_Units_Held'].round(6)

                        st.dataframe(display_df, width="stretch")

                # Fixed Income Table
                if not fixed_income.empty:
                    with st.expander("🛡️ Fixed Income Holdings", expanded=True):
                        latest_fi_positions = fixed_income.groupby('Fund').last().reset_index()

                        if account_type == 'DPSP':
                            # For DPSP, show simplified view
                            fi_display_cols = ['Fund', 'Total_Units_Held', 'Interest_Rate', 'Current_Value', 'Date']
                            fi_display_df = latest_fi_positions[fi_display_cols].copy()
                            # Add a column showing all contributions as Employer for DPSP
                            fi_display_df.insert(1, 'Contribution_Type', 'Employer')
                        else:
                            # For RRSP, show the contribution category
                            fi_display_cols = ['Fund', 'Contribution_Category', 'Total_Units_Held',
                                            'Interest_Rate', 'Current_Value', 'Date']
                            fi_display_df = latest_fi_positions[fi_display_cols].copy()
                            fi_display_df = fi_display_df.rename(columns={'Contribution_Category': 'Contribution_Type'})

                        # Format for display
                        fi_display_df['Date'] = fi_display_df['Date'].dt.strftime('%Y-%m-%d')
                        fi_display_df['Interest_Rate'] = fi_display_df['Interest_Rate'].round(2)
                        fi_display_df['Current_Value'] = fi_display_df['Current_Value'].round(2)

                        st.dataframe(fi_display_df, width="stretch")
            else:
                st.info(f"No {account_type} transactions found for the selected date range.")
        else:
            st.error(f"No {account_type} data available. Please check if the data file exists.")
    #endregion

#region Tab 4: RBC TFSA Investments
    with tab4:
        st.header("🏛️ RBC TFSA Holdings")

        class RBCTFSATracker:
            def __init__(self, data_folder: str = "data"):
                self.data_folder = data_folder
                self.account_summary_file = os.path.join(data_folder, "rbc_tfsa_account_summary.csv")
                os.makedirs(self.data_folder, exist_ok=True)

            def load_account_summary(self) -> pd.DataFrame:
                """Load RBC TFSA account summary data"""
                try:
                    df = pd.read_csv(self.account_summary_file)
                    if not df.empty:
                        df['Date'] = pd.to_datetime(df['Date'])
                        # Convert monetary columns to float
                        money_cols = ['Contribution', 'Earned Interest', 'Withdrawals', 'Account Total']
                        for col in money_cols:
                            if col in df.columns:
                                df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
                    return df
                except FileNotFoundError:
                    st.error("RBC TFSA Account Summary data file not found!")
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

            def calculate_monthly_twrr(self, account_df: pd.DataFrame) -> Tuple[float, float]:
                """Calculate annualized Time-Weighted Rate of Return and volatility"""
                if account_df.empty or len(account_df) < 2:
                    return 0.0, 0.0

                # Sort by date to ensure proper chronological order
                account_df = account_df.sort_values('Date')

                monthly_returns = []

                for i in range(1, len(account_df)):
                    # Previous period ending balance
                    prev_ending = account_df.iloc[i-1]['Account Total']

                    # Current period values
                    curr_ending = account_df.iloc[i]['Account Total']
                    contributions = account_df.iloc[i]['Contribution']
                    withdrawals = account_df.iloc[i]['Withdrawals']

                    # Beginning value for this period (previous ending balance)
                    beginning_value = prev_ending

                    # Time-weighted return calculation
                    # TWR = (Ending Value) / (Beginning Value + Net Cash Flow) - 1
                    net_cash_flow = contributions - abs(withdrawals)  # withdrawals are usually negative

                    if (beginning_value + net_cash_flow) > 0:
                        monthly_return = (curr_ending / (beginning_value + net_cash_flow)) - 1
                        monthly_returns.append(monthly_return)

                if not monthly_returns:
                    return 0.0, 0.0

                # Calculate annualized TWRR
                monthly_returns_array = np.array(monthly_returns)

                # Geometric mean of monthly returns, annualized
                if len(monthly_returns_array) > 0:
                    # Add 1 to each return, take geometric mean, subtract 1
                    geometric_mean = np.prod(1 + monthly_returns_array) ** (1/len(monthly_returns_array)) - 1
                    annualized_twrr = (1 + geometric_mean) ** 12 - 1
                else:
                    annualized_twrr = 0.0

                # Calculate annualized volatility (standard deviation of monthly returns)
                monthly_std = np.std(monthly_returns_array, ddof=1) if len(monthly_returns_array) > 1 else 0.0
                annualized_volatility = monthly_std * np.sqrt(12)

                return annualized_twrr, annualized_volatility

            def calculate_rbc_tfsa_kpis(self, account_df: pd.DataFrame) -> Dict:
                """Calculate RBC TFSA KPIs"""
                kpis = {
                    'Total Portfolio Value': 0.0,
                    'Total Contributions': 0.0,
                    'Total Withdrawals': 0.0,
                    'Total Return': 0.0,
                    'Annualized Return (TWRR)': 0.0,
                    'Volatility': 0.0,
                    'Total Interest Earned': 0.0
                }

                if account_df.empty:
                    return kpis

                # Sort by date
                account_df = account_df.sort_values('Date')

                # Get latest portfolio value
                kpis['Total Portfolio Value'] = float(account_df['Account Total'].iloc[-1])

                # Sum all contributions and withdrawals
                kpis['Total Contributions'] = float(account_df['Contribution'].sum())
                kpis['Total Withdrawals'] = float(account_df['Withdrawals'].sum())
                kpis['Total Interest Earned'] = float(account_df['Earned Interest'].sum())

                # Total Return = Current Value - Total Contributions - Total Withdrawals
                kpis['Total Return'] = kpis['Total Portfolio Value'] - (kpis['Total Contributions'] - kpis['Total Withdrawals'])

                # Total Return (%) = Total Return / (Total Contributions - Total Withdrawals)
                net_contrib = kpis['Total Contributions'] - kpis['Total Withdrawals']
                kpis['Total Return %'] = (kpis['Total Return'] / net_contrib) if net_contrib != 0 else 0.0


                # Calculate TWRR and volatility
                twrr, volatility = self.calculate_monthly_twrr(account_df)
                kpis['Annualized Return (TWRR)'] = twrr
                kpis['Volatility'] = volatility

                return kpis

        def create_rbc_tfsa_portfolio_value_chart(account_df: pd.DataFrame) -> go.Figure:
            """Create portfolio value over time chart"""
            if account_df.empty:
                return go.Figure()

            account_df = account_df.sort_values('Date')

            fig = go.Figure()

            fig.add_trace(go.Scatter(
                x=account_df['Date'],
                y=account_df['Account Total'],
                mode='lines+markers',
                name='Portfolio Value',
                line=dict(color='#1f77b4', width=2),
                marker=dict(size=6),
                hovertemplate='<b>%{x}</b><br>Portfolio Value: $%{y:,.2f}<extra></extra>'
            ))

            fig.update_layout(
                title='RBC TFSA Portfolio Value Over Time',
                xaxis_title='Date',
                yaxis_title='Portfolio Value (CAD)',
                height=400,
                showlegend=False,
                hovermode='x unified'
            )

            return fig

        def create_rbc_tfsa_contribution_growth_chart(account_df: pd.DataFrame) -> go.Figure:
            """Create contribution vs growth breakdown chart"""
            if account_df.empty:
                return go.Figure()

            account_df = account_df.sort_values('Date')

            # Calculate cumulative contributions and growth
            account_df['Cumulative_Contributions'] = account_df['Contribution'].cumsum()
            account_df['Cumulative_Interest'] = account_df['Earned Interest'].cumsum()
            account_df['Cumulative_Withdrawals'] = account_df['Withdrawals'].cumsum()

            fig = go.Figure()

            # Add cumulative contributions
            fig.add_trace(go.Scatter(
                x=account_df['Date'],
                y=account_df['Cumulative_Contributions'],
                mode='lines',
                name='Cumulative Contributions',
                fill='tonexty',
                fillcolor='rgba(31, 119, 180, 0.3)',
                line=dict(color='#1f77b4', width=2),
                hovertemplate='<b>%{x}</b><br>Cumulative Contributions: $%{y:,.2f}<extra></extra>'
            ))

            # Add cumulative interest on top
            fig.add_trace(go.Scatter(
                x=account_df['Date'],
                y=account_df['Cumulative_Contributions'] + account_df['Cumulative_Interest'],
                mode='lines',
                name='Total Value (Contributions + Interest)',
                fill='tonexty',
                fillcolor='rgba(255, 127, 14, 0.3)',
                line=dict(color='#ff7f0e', width=2),
                hovertemplate='<b>%{x}</b><br>Total Value: $%{y:,.2f}<extra></extra>'
            ))

            fig.update_layout(
                title='RBC TFSA Contribution vs Growth Breakdown',
                xaxis_title='Date',
                yaxis_title='Amount (CAD)',
                height=400,
                showlegend=True,
                hovermode='x unified'
            )

            return fig

        def create_rbc_tfsa_interest_earned_chart(account_df: pd.DataFrame) -> go.Figure:
            """Create interest earned over time chart"""
            if account_df.empty:
                return go.Figure()

            account_df = account_df.sort_values('Date')

            fig = go.Figure()

            # Monthly interest earned (bar chart)
            fig.add_trace(go.Bar(
                x=account_df['Date'],
                y=account_df['Earned Interest'],
                name='Monthly Interest',
                marker_color='#2ca02c',
                hovertemplate='<b>%{x}</b><br>Interest Earned: $%{y:,.2f}<extra></extra>'
            ))

            # Cumulative interest earned (line chart)
            fig.add_trace(go.Scatter(
                x=account_df['Date'],
                y=account_df['Earned Interest'].cumsum(),
                mode='lines+markers',
                name='Cumulative Interest',
                line=dict(color='#d62728', width=2),
                marker=dict(size=6),
                yaxis='y2',
                hovertemplate='<b>%{x}</b><br>Cumulative Interest: $%{y:,.2f}<extra></extra>'
            ))

            fig.update_layout(
                title='RBC TFSA Interest Earned Over Time',
                xaxis_title='Date',
                yaxis_title='Monthly Interest (CAD)',
                yaxis2=dict(
                    title='Cumulative Interest (CAD)',
                    overlaying='y',
                    side='right'
                ),
                height=400,
                showlegend=True,
                hovermode='x unified'
            )

            return fig

        # Initialize tracker
        tfsa_tracker = RBCTFSATracker()

        # Filters section
        st.subheader("🔍 Filters")

        col1, col2, col3 = st.columns([2, 1, 1])

        with col1:
            date_filter = st.selectbox(
                "Date Range",
                ["All Time", "This Year", "Last Year", "This Month", "Last Month", "Custom Range"],
                index=0,
                key="rbc_tfsa_date_filter"
            )

        custom_start: Optional[date] = None
        custom_end: Optional[date] = None
        if date_filter == "Custom Range":
            with col2:
                custom_start = st.date_input("Start Date",
                                           value=date.today() - timedelta(days=365),
                                           key="rbc_tfsa_start_date")
            with col3:
                custom_end = st.date_input("End Date",
                                         value=date.today(),
                                         key="rbc_tfsa_end_date")

        # Load and filter data
        account_df = tfsa_tracker.load_account_summary()

        if not account_df.empty:
            # Apply date filter
            filtered_df = tfsa_tracker.filter_data_by_date(account_df, date_filter, custom_start, custom_end)

            if not filtered_df.empty:
                # Calculate and display KPIs
                st.subheader("📊 Key Performance Indicators")

                kpis = tfsa_tracker.calculate_rbc_tfsa_kpis(filtered_df)

                # Helper functions for formatting
                def fmt_money(x, suffix=" CAD"):
                    if x is None or (isinstance(x, float) and math.isnan(x)):
                        return "—"
                    return f"${x:,.2f}{suffix}"

                def fmt_pct(x):
                    if x is None or (isinstance(x, float) and math.isnan(x)):
                        return "—"
                    return f"{x*100:,.2f}%"

                # KPI Display - Row 1
                kpi_col1, kpi_col2, kpi_col3, kpi_col4 = st.columns(4)
                with kpi_col1:
                    st.metric("Total Portfolio Value", fmt_money(kpis['Total Portfolio Value']))
                with kpi_col2:
                    st.metric("Total Contributions", fmt_money(kpis['Total Contributions']))
                with kpi_col3:
                    st.metric("Total Withdrawals", fmt_money(kpis['Total Withdrawals']))
                with kpi_col4:
                    st.metric("Total Return", fmt_money(kpis['Total Return']))

                # KPI Display - Row 2
                kpi_col5, kpi_col6, kpi_col7, kpi_col8 = st.columns(4)
                with kpi_col5:
                    st.metric("Annualized Return (TWRR)", fmt_pct(kpis['Annualized Return (TWRR)']))
                with kpi_col6:
                    st.metric("Total Return %", fmt_pct(kpis['Total Return %']))
                with kpi_col7:
                    st.metric("Total Interest Earned", fmt_money(kpis['Total Interest Earned']))
                with kpi_col8:
                    st.metric("Volatility (Annualized)", fmt_pct(kpis['Volatility']))

                st.divider()

                # Charts section
                st.subheader("📈 Performance Analysis")

                chart_col1, chart_col2 = st.columns(2)

                with chart_col1:
                    # Portfolio value over time
                    value_chart = create_rbc_tfsa_portfolio_value_chart(filtered_df)
                    if value_chart.data:
                        st.plotly_chart(value_chart, width="stretch")
                    else:
                        st.info("No account data available for selected filters.")

                    # Interest earned over time
                    interest_chart = create_rbc_tfsa_interest_earned_chart(filtered_df)
                    if interest_chart.data:
                        st.plotly_chart(interest_chart, width="stretch")
                    else:
                        st.info("No interest data available for selected filters.")

                with chart_col2:
                    # Contribution vs growth breakdown
                    breakdown_chart = create_rbc_tfsa_contribution_growth_chart(filtered_df)
                    if breakdown_chart.data:
                        st.plotly_chart(breakdown_chart, width="stretch")
                    else:
                        st.info("No contribution data available for selected filters.")

                # Transaction table section
                st.subheader("📋 Account Transaction History")

                with st.expander("💰 RBC TFSA Account Summary", expanded=False):
                    display_df = filtered_df.copy()
                    display_df['Date'] = display_df['Date'].dt.strftime('%Y-%m-%d')

                    # Format monetary columns
                    money_cols = ['Contribution', 'Earned Interest', 'Withdrawals', 'Account Total']
                    for col in money_cols:
                        if col in display_df.columns:
                            display_df[col] = display_df[col].apply(
                                lambda x: f"${x:,.2f}" if pd.notna(x) else "$0.00")

                    # Sort by date descending (most recent first)
                    display_df = display_df.sort_values('Date', ascending=False)

                    st.dataframe(display_df, width="stretch")

            else:
                st.info("No RBC TFSA data found for the selected date range.")

        else:
            st.warning("No RBC TFSA data available. Please check if the data file exists in the data folder.")
            st.info("Expected file: `data/rbc_tfsa_account_summary.csv`")
            st.code("Headers: Date | Contribution | Earned Interest | Withdrawals | Account Total")
#endregion

#region Tab 5: Future Investments
    with tab5:
        st.header("🔮 Future Investment Tracking")
        st.info("Additional investment categories can be added here (Real Estate, Bonds, Crypto, etc.)")
        st.write("Coming soon...")
#endregion

if __name__ == "__main__":
    main()