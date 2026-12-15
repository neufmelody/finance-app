"""
pages/Investments_Wealthsimple.py  —  Version 7.0
Wealthsimple investment accounts, driven entirely by the activities export(s)
in data/wealthsimple/ (see utils/wealthsimple_loader.py).

v7 changes:
  - Holdings = Trade BUY/SELL + share transfers (average-cost ACB; sells supported)
  - DRIP buys detected from Dividend → matching Trade BUY pairs
  - Dividends are cash income (export 'quantity' on dividends is $ not shares)
  - USD holdings (e.g. NVDA) priced in USD and converted to CAD
  - Cash balances per account, new "Income & Contributions" tab
"""

import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
import os
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import numpy as np
import yfinance as yf
from typing import Dict, List, Tuple, Optional
import warnings
warnings.filterwarnings('ignore')
import time

# Note: page layout is set once in finance_app.py (st.set_page_config removed from here)

# Get main DataFrame from session state (set in finance_app.py)
df = st.session_state.get("df")
if df is None:
    st.warning("No transaction data found. Please upload files in the main dashboard.")
    st.stop()

st.header("💼 Wealthsimple Holdings")

# Enhanced caching with longer TTL for historical data
@st.cache_data(ttl=3600)  # 1 hour cache for historical data
def fetch_historical_prices(symbols_dict: Dict[str, str], start_date: str, end_date: Optional[str] = None) -> pd.DataFrame:
    """
    Fetch historical price data for multiple symbols
    Returns DataFrame with columns: Date, Symbol, Yahoo_Symbol, Close (unadjusted), Adj_Close
    """
    if end_date is None:
        end_date = datetime.now().strftime('%Y-%m-%d')

    yahoo_symbols = list(symbols_dict.values())
    historical_data = []

    # --- ENHANCEMENT: More subtle progress update in sidebar ---
    progress_bar = st.sidebar.progress(0)
    status_text = st.sidebar.empty()

    for i, (original_symbol, yahoo_symbol) in enumerate(symbols_dict.items()):
        try:
            status_text.text(f"Fetching: {original_symbol}...")
            progress_bar.progress((i + 1) / len(symbols_dict))

            ticker = yf.Ticker(yahoo_symbol)
            # Use adjusted close for better return calculations
            hist = ticker.history(start=start_date, end=end_date, auto_adjust=False)

            if not hist.empty:
                hist_df = hist.reset_index()
                hist_df['Symbol'] = original_symbol
                hist_df['Yahoo_Symbol'] = yahoo_symbol
                # Close = unadjusted (TWRR adds dividends explicitly);
                # Adj_Close = total-return price (benchmarks / scenarios)
                if 'Adj Close' not in hist_df.columns:
                    hist_df['Adj Close'] = hist_df['Close']
                hist_df = hist_df[['Date', 'Symbol', 'Yahoo_Symbol', 'Close', 'Adj Close']]
                hist_df.rename(columns={'Adj Close': 'Adj_Close'}, inplace=True)
                hist_df['Date'] = pd.to_datetime(hist_df['Date']).dt.date
                historical_data.append(hist_df)

        except Exception as e:
            st.warning(f"Failed to fetch data for {original_symbol}: {str(e)[:50]}...")
            continue

    progress_bar.empty()
    status_text.empty()

    if historical_data:
        return pd.concat(historical_data, ignore_index=True)
    else:
        return pd.DataFrame()

# --- NEW FUNCTION: Fetch comprehensive data for a single asset ---
@st.cache_data(ttl=3600)
def fetch_asset_details(yahoo_symbol: str):
    """Fetches detailed information for a single stock/ETF."""
    try:
        ticker = yf.Ticker(yahoo_symbol)
        info = ticker.info

        holdings = pd.DataFrame()
        # --- FIX 1 & 2: Changed logic to reliably get holdings for ETFs ---
        # The .info dict is a more stable source for top holdings than other methods.
        if info.get('quoteType') == 'ETF' and 'holdings' in info and info['holdings']:
            holdings_data = pd.DataFrame(info['holdings'])
            # We will select the top 10 based on the 'holdingPercent'
            if 'holdingPercent' in holdings_data.columns:
                holdings_data['holdingPercent'] = holdings_data['holdingPercent'] * 100
                holdings = holdings_data.sort_values('holdingPercent', ascending=False).head(10)
            else:
                holdings = holdings_data.head(10) # Fallback if percent is not available

        dividends = ticker.dividends
        history = ticker.history(period="max", auto_adjust=False)

        return {
            "info": info,
            "holdings": holdings,
            "dividends": dividends,
            "history": history.reset_index()
        }
    except Exception as e:
        st.error(f"Failed to fetch details for {yahoo_symbol}: {e}")
        return None

@st.cache_data(ttl=300)
def fetch_current_prices(symbols_dict):
    """Fetch current prices with error handling and fallback"""
    try:
        import yfinance as yf
    except ImportError:
        st.warning("yfinance not available. Install with: pip install yfinance")
        return {}

    price_lookup = {}
    yahoo_symbols = list(symbols_dict.values())

    if not yahoo_symbols:
        return price_lookup

    try:
        with st.spinner("Fetching current prices..."):
            price_data = yf.download(yahoo_symbols, period='1d', group_by='ticker', progress=False)

            if price_data is not None and not price_data.empty:
                if isinstance(price_data.columns, pd.MultiIndex):
                    for yticker in yahoo_symbols:
                        try:
                            if yticker in price_data.columns.get_level_values(0):
                                ticker_data = price_data[yticker]
                                if isinstance(ticker_data, pd.DataFrame):
                                    if 'Adj Close' in ticker_data.columns:
                                        series = ticker_data['Adj Close'].dropna()
                                    elif 'Close' in ticker_data.columns:
                                        series = ticker_data['Close'].dropna()
                                    else:
                                        continue
                                    if not series.empty:
                                        price_lookup[yticker] = float(series.iloc[-1])
                        except Exception as e:
                            st.warning(f"Price fetch failed for {yticker}: {str(e)[:50]}...")
                else:
                    # Single ticker case
                    try:
                        if 'Adj Close' in price_data.columns:
                            series = price_data['Adj Close'].dropna()
                        elif 'Close' in price_data.columns:
                            series = price_data['Close'].dropna()
                        else:
                            series = pd.Series()
                        if not series.empty and len(yahoo_symbols) == 1:
                            price_lookup[yahoo_symbols[0]] = float(series.iloc[-1])
                    except Exception as e:
                        st.warning(f"Price fetch failed: {str(e)[:50]}...")
    except Exception as e:
        st.error(f"Price fetch error: {str(e)[:100]}...")
    return price_lookup

def validate_etf_data(df):
    """Validate and clean ETF purchase data"""
    required_cols = {'Symbol', 'Date', 'Shares', 'Average Price', 'Total Cost', 'Account Type', 'Transaction Type'}
    if not required_cols.issubset(df.columns):
        missing = required_cols - set(df.columns)
        st.error(f"Missing required columns: {missing}")
        return pd.DataFrame()

    df = df.copy()
    df['Date'] = pd.to_datetime(df['Date'], errors='coerce')
    df['Shares'] = pd.to_numeric(df['Shares'], errors='coerce')
    df['Average Price'] = pd.to_numeric(df['Average Price'], errors='coerce')
    df['Total Cost'] = pd.to_numeric(df['Total Cost'], errors='coerce')

    # Remove invalid rows
    invalid_rows = df.isnull().any(axis=1)
    if invalid_rows.sum() > 0:
        st.warning(f"Removed {invalid_rows.sum()} invalid rows")
        df = df[~invalid_rows]

    # Check for negative values
    if (df['Shares'] < 0).any() or (df['Average Price'] < 0).any() or (df['Total Cost'] < 0).any():
        st.error("Found negative values in shares, price, or cost")
        return pd.DataFrame()

    return df

def calculate_portfolio_metrics(positions_df):
    """Calculate portfolio performance metrics"""
    if positions_df.empty:
        return {}

    total_value = positions_df['market_value'].sum(skipna=True)
    total_cost = positions_df['total_cost'].sum()

    if total_cost == 0:
        return {}

    metrics = {
        'total_return_pct': (total_value - total_cost) / total_cost,
        'total_return_dollar': total_value - total_cost,
        'portfolio_value': total_value,
        'cost_basis': total_cost
    }

    return metrics

# Initialize historical_prices variable
historical_prices = pd.DataFrame()

def get_time_filter_dates():
    """Get start dates for various time filters"""
    current_date = datetime.now()

    return {
        'All Time': None,
        'This Year': datetime(current_date.year, 1, 1).date(),
        'This Month': datetime(current_date.year, current_date.month, 1).date(),
        'Last Month': (datetime(current_date.year, current_date.month, 1) - timedelta(days=1)).replace(day=1).date(),
        'Last 3 Months': (current_date - timedelta(days=90)).date(),
        'Last 6 Months': (current_date - timedelta(days=180)).date(),
        'Last Year': (current_date - timedelta(days=365)).date(),
    }

def apply_time_filter(df, start_date):
    """Apply time filter to DataFrame"""
    if start_date is None:
        return df

    df_copy = df.copy()
    df_copy['Date'] = pd.to_datetime(df_copy['Date'])
    return df_copy[df_copy['Date'] >= pd.to_datetime(start_date)]

# Initialize variables that might be used later
portfolio_performance = pd.DataFrame()
enable_twrr = False

# ── Load Wealthsimple activities export(s) (v7.0) ─────────────────────────────
# Prefer session_state (already loaded by finance_app.py) to avoid double I/O.
from utils.wealthsimple_loader import (
    cash_balances,
    compute_positions,
    detect_export_type,
    get_contributions,
    get_income,
    get_security_transactions,
    load_investment_activities,
)
from utils.performance import benchmark_metrics, daily_returns, period_metrics
from config import PATHS

inv_activities = st.session_state.get("investment_activities")
if inv_activities is None:
    inv_activities = load_investment_activities()

# Optional: drop a newer Wealthsimple export here (saved to data/wealthsimple/)
uploaded_ws = st.file_uploader(
    "Add a newer Wealthsimple activities export",
    type="csv",
    key="etf_upload",
    help=f"Wealthsimple → Activity → Export. Saved to {PATHS['wealthsimple_dir']}/ and merged "
         "with existing exports (duplicates removed).",
)
if uploaded_ws:
    if detect_export_type(uploaded_ws) == "activities":
        os.makedirs(PATHS["wealthsimple_dir"], exist_ok=True)
        with open(os.path.join(PATHS["wealthsimple_dir"], uploaded_ws.name), "wb") as f:
            f.write(uploaded_ws.getbuffer())
        inv_activities = load_investment_activities()
        st.session_state["investment_activities"] = inv_activities
        st.success(f"Saved {uploaded_ws.name} — {len(inv_activities)} activities loaded")
    else:
        st.error("That file isn't a Wealthsimple activities export (expected columns like "
                 "effective_date, activity_type, net_cash_amount).")

# df_pur = every row that changes share holdings. 'Account Type' holds the
# Wealthsimple account name (TFSA / RRSP / ...) so the rest of the page can
# group by it unchanged.
df_pur = get_security_transactions(inv_activities)
if not df_pur.empty:
    df_pur = df_pur.assign(**{"Account Type": df_pur["Account"]})

if df_pur.empty:
    st.info(
        f"📁 Export your Wealthsimple activity history (Activity → Export) and save the CSV in "
        f"`{PATHS['wealthsimple_dir']}/` to track your investments."
    )

if df_pur.empty:
    st.warning("No investment data available")
else:
    # Investment Filtering Controls
    st.sidebar.subheader("🔍 Investment Filters")

    # --- ENHANCEMENT: Move filters to sidebar for cleaner main page ---
    with st.sidebar:
        # Quick Time Filter
        time_filter_options = get_time_filter_dates()
        selected_time_filter = st.selectbox(
            "📅 Quick Time Filter",
            options=list(time_filter_options.keys()),
            index=0,  # Default to "All Time"
            key="quick_time_filter"
        )

        # Transaction Type filter
        transaction_types = df_pur['Transaction Type'].unique()
        selected_trans_types = st.multiselect(
            "Transaction Type",
            options=transaction_types,
            default=transaction_types,
            key="inv_trans_type_filter"
        )

        # Account Type filter
        account_types = df_pur['Account Type'].unique()
        selected_account_types = st.multiselect(
            "Account Type",
            options=account_types,
            default=account_types,
            key="inv_account_type_filter"
        )

        # Symbol filter
        symbols = df_pur['Symbol'].unique()
        selected_symbols = st.multiselect(
            "Symbol",
            options=symbols,
            default=symbols,
            key="inv_symbol_filter"
        )

        # Custom Date range filter (optional - overrides quick filter if used)
        min_date = pd.to_datetime(df_pur['Date']).min().date()
        max_date = pd.to_datetime(df_pur['Date']).max().date()

        use_custom_date = st.checkbox("Use Custom Date Range", key="use_custom_date")

        if use_custom_date:
            date_range = st.date_input(
                "Custom Date Range",
                value=(min_date, max_date),
                min_value=min_date,
                max_value=max_date,
                key="inv_date_filter"
            )
        else:
            date_range = None

    # Show current filter selection
    if selected_time_filter != 'All Time':
        filter_start = time_filter_options[selected_time_filter]
        st.info(f"📊 Displaying data for filter: **{selected_time_filter}** (from {filter_start})")

    # Apply filters to investment data
    df_pur_filtered = df_pur.copy()
    df_pur_filtered = df_pur_filtered[df_pur_filtered['Transaction Type'].isin(selected_trans_types)]
    df_pur_filtered = df_pur_filtered[df_pur_filtered['Account Type'].isin(selected_account_types)]
    df_pur_filtered = df_pur_filtered[df_pur_filtered['Symbol'].isin(selected_symbols)]

    # Apply time filter
    if use_custom_date and date_range:
        # Use custom date range
        if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
            start_date, end_date = date_range
            df_pur_filtered = df_pur_filtered[
                (pd.to_datetime(df_pur_filtered['Date']).dt.date >= start_date) &
                (pd.to_datetime(df_pur_filtered['Date']).dt.date <= end_date)
            ]
    else:
        # Use quick time filter
        filter_start_date = time_filter_options[selected_time_filter]
        if filter_start_date is not None:
            df_pur_filtered = apply_time_filter(df_pur_filtered, filter_start_date)

    if df_pur[df_pur['Account Type'].isin(selected_account_types)
              & df_pur['Symbol'].isin(selected_symbols)].empty:
        st.warning("No investment data matches the selected filters")
        st.stop()

    # Performance period from the date filter
    if use_custom_date and isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        perf_start, perf_end = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1])
    else:
        _fs = time_filter_options[selected_time_filter]
        perf_start, perf_end = (pd.Timestamp(_fs) if _fs else None), None

    # Same account/date filters applied to cash activity (income, contributions)
    def _filter_cash_activity(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame
        out = frame[frame['Account'].isin(selected_account_types) | ~frame['Account'].isin(account_types)]
        d = pd.to_datetime(out['Date']).dt.date
        if use_custom_date and isinstance(date_range, (list, tuple)) and len(date_range) == 2:
            out = out[(d >= date_range[0]) & (d <= date_range[1])]
        elif time_filter_options[selected_time_filter] is not None:
            out = out[d >= time_filter_options[selected_time_filter]]
        return out

    income_filtered = _filter_cash_activity(get_income(inv_activities))
    contrib_filtered = _filter_cash_activity(get_contributions(inv_activities))

    # Holdings = full history for the selected accounts/symbols (NOT date-filtered):
    # cost basis and value are always "as of today". The date filter sets the
    # performance period and the activity lists.
    df_hold = df_pur[df_pur['Account Type'].isin(selected_account_types) & df_pur['Symbol'].isin(selected_symbols)]
    positions = compute_positions(df_hold.assign(Account=df_hold['Account Type']))
    positions = positions.drop(columns=['Account Type']).rename(columns={'Account': 'Account Type'})
    if positions.empty:
        st.warning("No open positions for the selected filters")
        st.stop()

    # Prepare symbols for price lookup: CAD listings → .TO, USD listings as-is
    original_symbols = positions['Symbol'].unique()
    symbol_currency = df_pur.groupby('Symbol')['Currency'].last().to_dict()
    symbol_to_yahoo = {}
    for symbol in original_symbols:
        if '.' in symbol or symbol_currency.get(symbol, 'CAD') != 'CAD':
            symbol_to_yahoo[symbol] = symbol
        else:
            symbol_to_yahoo[symbol] = f"{symbol}.TO"
    usd_symbols = [s_ for s_ in original_symbols if symbol_currency.get(s_, 'CAD') == 'USD']

    # Fetch current prices
    if st.sidebar.button("🔄 Refresh Market Data", help="Update current market prices and historical data"):
        st.cache_data.clear()
        st.rerun()

    price_lookup = fetch_current_prices(symbol_to_yahoo)

    # USD → CAD rate for USD-listed holdings
    usdcad = 1.0
    if usd_symbols:
        usdcad = fetch_current_prices({'USDCAD': 'USDCAD=X'}).get('USDCAD=X')
        if not usdcad:
            fallback_fx = inv_activities.loc[inv_activities['Currency'] == 'USD', 'fx_rate'].dropna()
            usdcad = float(fallback_fx.iloc[-1]) if not fallback_fx.empty else 1.0
            st.caption(f"⚠️ Live USD/CAD unavailable — using last Wealthsimple FX rate {usdcad:.4f}")

    # Map prices back to original symbols (CAD) and calculate metrics
    positions['current_price'] = positions['Symbol'].map(
        lambda s_: float(price_lookup.get(symbol_to_yahoo[s_]) or np.nan)
                   * (float(usdcad or 1.0) if s_ in usd_symbols else 1.0)
    )

    # Handle missing prices
    missing_prices = positions[positions['current_price'].isna()]['Symbol'].unique()
    if len(missing_prices) > 0:
        with st.expander(f"⚠️ Missing prices for: {', '.join(missing_prices)} - Click to set manually"):
            for symbol in missing_prices:
                manual_price = st.number_input(
                    f"Enter price for {symbol} (CAD)",
                    min_value=0.01,
                    value=1.00,
                    step=0.01,
                    key=f"price_{symbol}"
                )
                if manual_price > 0:
                    positions.loc[positions['Symbol'] == symbol, 'current_price'] = manual_price

    # Calculate market values and P/L
    positions['market_value'] = positions['Shares'] * positions['current_price']
    positions['unrealized_pl'] = positions['market_value'] - positions['Total Cost']
    positions['unrealized_pct'] = positions['unrealized_pl'] / positions['Total Cost']
    positions = positions.rename(columns={
        'Total Cost': 'total_cost',
        'Shares': 'total_shares'
    })

    # Portfolio metrics
    metrics = calculate_portfolio_metrics(positions)

    st.subheader("📈 Portfolio Overview")
    st.caption("Holdings, cost basis and value are as of today (all history). "
               "The date filter sets the performance period and the activity lists.")
    if metrics:
        # Display KPIs
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric(
                "Portfolio Value",
                f"${metrics['portfolio_value']:,.2f}"
            )

        with col2:
            st.metric(
                "Cost Basis",
                f"${metrics['cost_basis']:,.2f}"
            )

        with col3:
            st.metric(
                "Total Return",
                f"${metrics['total_return_dollar']:,.2f}",
                delta=f"{metrics['total_return_pct']:.1%}"
            )

        with col4:
            current_time = datetime.now().strftime("%H:%M:%S")
            st.metric("Last Updated (Prices)", current_time)

    # Cash balances (all Wealthsimple accounts in the account filter, not date-filtered)
    cash_df = cash_balances(inv_activities)
    cash_df = cash_df[cash_df['Account'].isin(selected_account_types) | ~cash_df['Account'].isin(account_types)]
    if not cash_df.empty:
        cash_df['Cash CAD'] = np.where(cash_df['Currency'] == 'USD', cash_df['Cash'] * usdcad, cash_df['Cash'])
        cash_pos = cash_df.loc[cash_df['Cash CAD'] > 0, 'Cash CAD'].sum()
        debt = cash_df.loc[cash_df['Cash CAD'] < 0, 'Cash CAD'].sum()
        cc1, cc2, cc3 = st.columns(3)
        cc1.metric("Cash (incl. savings account)", f"${cash_pos:,.2f}")
        cc2.metric("Line of Credit / Margin Owed", f"${-debt:,.2f}")
        cc3.metric("Total Account Value", f"${metrics.get('portfolio_value', 0) + cash_pos + debt:,.2f}",
                   help="Holdings market value + cash − borrowing")
        with st.expander("Cash by account"):
            st.dataframe(cash_df[['Account', 'Account Type', 'Currency', 'Cash', 'Cash CAD']]
                         .style.format({'Cash': '${:,.2f}', 'Cash CAD': '${:,.2f}'}),
                         width="stretch", hide_index=True)

    # --- ENHANCEMENT: Use tabs for a cleaner layout ---
    tab1, tab2, tab_inc, tab3, tab4, tab5, tab6 = st.tabs([
        "📊 Performance Analysis",
        "📋 Detailed Holdings",
        "💰 Income & Contributions",
        "💸 Rebalancing Tool",
        "⚖️ Scenario Comparison",
        "💡 Investment Insights",
        "🏦 Asset Deep Dive"
    ])

    with tab1:
        st.subheader("📈 Advanced Portfolio Performance (TWRR)")

        # --- ENHANCEMENT: Add Benchmark Comparison ---
        benchmark_ticker = st.text_input("Benchmark Ticker", "VFV.TO", help="Enter a Yahoo Finance ticker to compare against (e.g., VFV.TO, XEQT.TO, SPY)").upper()

        # Prices from the first holding transaction (needed for the period's opening value)
        start_date = pd.to_datetime(df_hold['Date']).min().strftime('%Y-%m-%d')

        with st.spinner("Fetching historical price data for TWRR calculation..."):
            all_symbols_to_fetch = symbol_to_yahoo.copy()
            all_symbols_to_fetch['__BENCHMARK__'] = benchmark_ticker
            historical_prices = fetch_historical_prices(all_symbols_to_fetch, start_date)

        # --- FIX 3 & 4: Initialize variables before the conditional block ---
        twrr_metrics = {}
        bench_m = {}
        benchmark_prices = pd.DataFrame()
        portfolio_performance = pd.DataFrame()

        if not historical_prices.empty:
            # Separate portfolio and benchmark data
            benchmark_prices = historical_prices[historical_prices['Symbol'] == '__BENCHMARK__']
            portfolio_prices = historical_prices[historical_prices['Symbol'] != '__BENCHMARK__']

            # Convert USD-listed price history to CAD
            if usd_symbols:
                fx_hist = fetch_historical_prices({'USDCAD': 'USDCAD=X'}, start_date)
                if not fx_hist.empty:
                    fx_map = fx_hist.set_index('Date')['Close'].sort_index()
                    is_usd = portfolio_prices['Symbol'].isin(usd_symbols)
                    rates = (portfolio_prices.loc[is_usd, 'Date']
                             .map(lambda d: fx_map.asof(d) if d >= fx_map.index[0] else fx_map.iloc[0]))
                    portfolio_prices = portfolio_prices.copy()
                    portfolio_prices.loc[is_usd, 'Close'] = portfolio_prices.loc[is_usd, 'Close'] * rates.values
                else:
                    portfolio_prices = portfolio_prices.copy()
                    is_usd = portfolio_prices['Symbol'].isin(usd_symbols)
                    portfolio_prices.loc[is_usd, 'Close'] *= usdcad

            # Daily TWRR over full history, then chained for the selected period
            divs_sel = inv_activities[(inv_activities['Transaction Type'] == 'Dividend')
                                      & inv_activities['Account'].isin(selected_account_types)
                                      & inv_activities['Symbol'].isin(selected_symbols)]
            daily = daily_returns(df_hold, portfolio_prices, divs_sel)
            portfolio_performance, twrr_metrics = period_metrics(daily, perf_start, perf_end)

            if not portfolio_performance.empty and twrr_metrics:
                benchmark_prices, bench_m = benchmark_metrics(
                    benchmark_prices, twrr_metrics['start'], twrr_metrics['end'])

                ann = twrr_metrics['annualized_return']
                period_label = f"{twrr_metrics['start']:%b %d, %Y} – {twrr_metrics['end']:%b %d, %Y}"
                st.caption(f"Period: {period_label} ({twrr_metrics['days']} days)")

                c1, c2, c3, c4, c5 = st.columns(5)
                c1.metric("TWRR (period)", f"{twrr_metrics['period_return']:.1%}",
                          delta=(f"{twrr_metrics['period_return'] - bench_m['period_return']:+.1%} vs {benchmark_ticker}"
                                 if bench_m else None),
                          help="Time-weighted return: deposits/withdrawals don't affect it. "
                               "Dividends count as return; DRIP buys are not new money.")
                c2.metric("Annualized TWRR", f"{ann:.1%}" if ann is not None else "n/a (< 1 yr)",
                          help="Only shown for periods of a year or more — annualizing a shorter "
                               "period exaggerates it.")
                c3.metric("Volatility", f"{twrr_metrics['volatility']:.1%}",
                          help="Std. dev. of daily returns × √252")
                c4.metric("Sharpe Ratio", f"{twrr_metrics['sharpe_ratio']:.2f}",
                          help="(mean daily return × 252 − 2%) ÷ volatility")
                c5.metric("Max Drawdown", f"{twrr_metrics['max_drawdown']:.1%}",
                          help="Largest peak-to-trough fall of the TWRR growth index in the period")
                g1, g2, g3, g4 = st.columns(4)
                g1.metric("Value at start", f"${twrr_metrics['start_value']:,.0f}")
                g2.metric("Net new money", f"${twrr_metrics['net_flows']:,.0f}",
                          help="Buys − sells (DRIP buys included; offset by dividends)")
                g3.metric("Dividends", f"${twrr_metrics['dividends']:,.0f}")
                g4.metric("Investment gain", f"${twrr_metrics['gain']:,.0f}",
                          help="Value at end − value at start − net new money + dividends")

                fig_performance = make_subplots(
                    rows=2, cols=1,
                    subplot_titles=['Portfolio Value vs Net Invested', f'Cumulative TWRR vs {benchmark_ticker}'],
                    vertical_spacing=0.15, row_heights=[0.6, 0.4])
                pp = portfolio_performance
                fig_performance.add_trace(go.Scatter(x=pp['Date'], y=pp['Value'], name='Portfolio Value',
                                                     line=dict(color='green', width=2)), row=1, col=1)
                fig_performance.add_trace(go.Scatter(x=pp['Date'], y=pp['Net_Invested'], name='Net Invested (all time)',
                                                     line=dict(color='blue', width=2, dash='dash')), row=1, col=1)
                fig_performance.add_trace(go.Scatter(x=pp['Date'], y=pp['Cumulative_Return'] * 100, name='Your Portfolio (TWRR) %',
                                                     line=dict(color='green', width=2)), row=2, col=1)
                if not benchmark_prices.empty and 'Cumulative_Return' in benchmark_prices.columns:  # on-device: guard sparse benchmark prices
                    fig_performance.add_trace(go.Scatter(x=benchmark_prices['Date'], y=benchmark_prices['Cumulative_Return'] * 100,
                                                         name=f'{benchmark_ticker} total return %',
                                                         line=dict(color='grey', width=2, dash='dot')), row=2, col=1)
                fig_performance.update_layout(title='Portfolio Performance vs. Benchmark', height=600, hovermode='x unified')
                fig_performance.update_yaxes(title_text="Value ($)", row=1, col=1)
                fig_performance.update_yaxes(title_text="Return (%)", row=2, col=1)
                st.plotly_chart(fig_performance, width="stretch")
            else:
                st.warning("Unable to calculate TWRR for this period. Check transaction and price data.")
        else:
            st.warning("No historical price data available for TWRR calculation.")

    with tab2:
        # Detailed holdings table
        st.subheader("📋 Detailed Holdings")

        if not positions.empty:
            # Format for display
            display_df = positions.copy()
            display_df['portfolio_pct'] = (display_df['market_value'] / metrics['portfolio_value']) * 100

            # Formatting
            display_df['total_shares'] = display_df['total_shares'].round(4)
            display_df['avg_cost'] = display_df['avg_cost'].map('${:.2f}'.format)
            display_df['current_price'] = display_df['current_price'].apply(lambda x: '${:.2f}'.format(x) if pd.notna(x) and x > 0 else 'N/A')
            display_df['market_value'] = display_df['market_value'].map('${:,.2f}'.format)
            display_df['unrealized_pl'] = display_df['unrealized_pl'].map('${:,.2f}'.format)
            display_df['unrealized_pct'] = display_df['unrealized_pct'].map('{:.1%}'.format)
            display_df['portfolio_pct'] = display_df['portfolio_pct'].map('{:.1f}%'.format)

            display_df = display_df.rename(columns={
                'Symbol': 'Symbol', 'Account Type': 'Account', 'total_shares': 'Shares',
                'avg_cost': 'Avg Cost', 'current_price': 'Current Price', 'market_value': 'Market Value',
                'unrealized_pl': 'Unrealized P/L', 'unrealized_pct': 'Return %', 'portfolio_pct': 'Portfolio %'
            })

            st.dataframe(
                display_df[['Symbol', 'Account', 'Portfolio %', 'Shares', 'Avg Cost', 'Current Price', 'Market Value', 'Unrealized P/L', 'Return %']],
                width="stretch", hide_index=True
            )
        else:
            st.info("No position data available to display")

        # Recent activity with Transaction Type
        st.subheader("🕒 Recent Activity")
        recent_purchases = df_pur_filtered.sort_values('Date', ascending=False).head(10)

        if not recent_purchases.empty:
            recent_display = recent_purchases[['Date', 'Symbol', 'Shares', 'Average Price', 'Total Cost', 'Account Type', 'Transaction Type', 'Currency']].copy()
            recent_display['Date'] = pd.to_datetime(recent_display['Date']).dt.date
            recent_display['Shares'] = recent_display['Shares'].round(4)
            recent_display['Average Price'] = recent_display['Average Price'].map(
                lambda v: f"${v:.2f}" if pd.notna(v) else "")
            recent_display['Total Cost'] = recent_display['Total Cost'].map('${:,.2f}'.format)

            st.dataframe(recent_display, width="stretch")

        # 📊 Transaction Type Summary (by Asset)
        st.subheader("📊 Transaction Type Summary")

        trans_summary = (
            df_pur_filtered
                .groupby(['Transaction Type', 'Symbol'], as_index=False)
                .agg({'Total Cost': 'sum', 'Shares': 'sum'})
                .sort_values(['Transaction Type', 'Symbol'])
        )

        # Format columns
        trans_summary['Total Cost'] = trans_summary['Total Cost'].map('${:,.2f}'.format)
        trans_summary['Shares'] = trans_summary['Shares'].round(4)

        # Optional: column order
        trans_summary = trans_summary[['Transaction Type', 'Symbol', 'Total Cost', 'Shares']]

        st.dataframe(trans_summary, width="stretch")


    # --- ENHANCEMENT: Add pie charts for allocation ---
        # PIE CHARTS
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("🏦 Account Allocation")
            account_summary = positions.groupby('Account Type')['market_value'].sum().reset_index()
            if not account_summary.empty:
                fig_accounts = px.pie(account_summary, names='Account Type', values='market_value', title='Allocation by Account')
                fig_accounts.update_traces(textposition='inside', textinfo='percent+label')
                st.plotly_chart(fig_accounts, width="stretch")

        with col2:
            st.subheader("🥧 Asset Allocation by ETF")
            valid_positions = positions.dropna(subset=['market_value'])
            if not valid_positions.empty and valid_positions['market_value'].sum() > 0:
                fig_alloc = px.pie(valid_positions, names='Symbol', values='market_value', title='Allocation by ETF')
                fig_alloc.update_traces(textposition='inside', textinfo='label+percent')
                st.plotly_chart(fig_alloc, width="stretch")

    # --- v7: Income & Contributions ---
    with tab_inc:
        st.subheader("💰 Dividends, Interest & Other Income")
        if income_filtered.empty:
            st.info("No income activity in the selected period/accounts.")
        else:
            inc = income_filtered.copy()
            inc['Year'] = pd.to_datetime(inc['Date']).dt.year
            by_type = inc.groupby('Transaction Type')['Amount CAD'].sum()
            ic = st.columns(max(len(by_type), 1))
            for col, (t, v) in zip(ic, by_type.items()):
                col.metric(str(t), f"${float(v):,.2f}")

            divs = inc[inc['Transaction Type'] == 'Dividend']
            if not divs.empty:
                c_a, c_b = st.columns(2)
                with c_a:
                    by_month = (divs.assign(Month=pd.to_datetime(divs['Date']).dt.to_period('M').dt.to_timestamp())
                                    .groupby(['Month', 'Symbol'], as_index=False)['Amount CAD'].sum())
                    fig_d = px.bar(by_month, x='Month', y='Amount CAD', color='Symbol',
                                   title='Dividends by Month')
                    fig_d.update_layout(yaxis_tickprefix='$')
                    st.plotly_chart(fig_d, width="stretch")
                with c_b:
                    by_sym = pd.DataFrame(divs.groupby(['Symbol', 'Account'], as_index=False)['Amount CAD'].sum())
                    by_sym = by_sym.sort_values(by='Amount CAD', ascending=False)
                    fig_s = px.bar(by_sym, x='Symbol', y='Amount CAD', color='Account', barmode='group',
                                   title='Dividends by Holding')
                    fig_s.update_layout(yaxis_tickprefix='$')
                    st.plotly_chart(fig_s, width="stretch")

                drip_total = df_pur_filtered.loc[
                    df_pur_filtered['Transaction Type'] == 'Dividend Reinvestment Buy', 'Total Cost'].sum()
                div_total = divs['Amount CAD'].sum()
                st.caption(f"DRIP reinvested: ${drip_total:,.2f} of ${div_total:,.2f} "
                           f"({(drip_total / div_total if div_total else 0):.0%})")

            st.dataframe(
                inc.sort_values('Date', ascending=False)[
                    ['Date', 'Account', 'Transaction Type', 'Symbol', 'Amount', 'Currency', 'Description']],
                width="stretch", hide_index=True,
            )

        st.subheader("🏦 Contributions & Transfers")
        if contrib_filtered.empty:
            st.info("No deposits, withdrawals or transfers in the selected period/accounts.")
        else:
            con = contrib_filtered.copy()
            con['Year'] = pd.to_datetime(con['Date']).dt.year
            yearly = con.pivot_table(index=['Year', 'Account'], columns='Transaction Type',
                                     values='Amount CAD', aggfunc='sum', fill_value=0).reset_index()
            value_cols = [c for c in yearly.columns if c not in ('Year', 'Account')]
            yearly['Net'] = yearly[value_cols].sum(axis=1)
            st.dataframe(yearly.style.format({c: '${:,.2f}' for c in value_cols + ['Net']}),
                         width="stretch", hide_index=True)
            fig_c = px.bar(con.groupby(['Year', 'Account'], as_index=False)['Amount CAD'].sum(),
                           x='Year', y='Amount CAD', color='Account', barmode='group',
                           title='Net Contributions by Year')
            fig_c.update_layout(yaxis_tickprefix='$')
            st.plotly_chart(fig_c, width="stretch")
            st.caption("Deposits + transfers in − withdrawals − transfers out. "
                       "Use the RRSP/TFSA rows to check contribution room.")

    # --- NEW FEATURE: Portfolio Rebalancing ---
    with tab3:
        st.subheader("💸 Portfolio Rebalancing Tool")

        positions_summary = positions.groupby('Symbol').agg(
            market_value=('market_value', 'sum')
        ).reset_index()

        positions_summary['current_allocation'] = (positions_summary['market_value'] / metrics['portfolio_value']) * 100

        st.write("Define your target allocation for each asset. The total must equal 100%.")

        target_allocations = {}
        for index, row in positions_summary.iterrows():
            target_allocations[row['Symbol']] = st.number_input(
                f"Target % for {row['Symbol']}",
                min_value=0.0, max_value=100.0, value=row['current_allocation'], step=1.0,
                key=f"target_{row['Symbol']}"
            )

        total_target = sum(target_allocations.values())
        if not np.isclose(total_target, 100.0):
            st.warning(f"Total target allocation is {total_target:.1f}%. It should be 100%.")
        else:
            st.success("Total target allocation is 100%.")

        positions_summary['target_allocation'] = positions_summary['Symbol'].map(target_allocations)
        positions_summary['target_value'] = (positions_summary['target_allocation'] / 100) * metrics['portfolio_value']
        positions_summary['rebalance_action'] = positions_summary['target_value'] - positions_summary['market_value']

        # Display comparison chart
        chart_data = positions_summary.melt(
            id_vars='Symbol',
            value_vars=['current_allocation', 'target_allocation'],
            var_name='Allocation Type',
            value_name='Percentage'
        )
        fig_rebalance = px.bar(chart_data, x='Symbol', y='Percentage', color='Allocation Type', barmode='group',
                               title="Current vs. Target Allocation")
        st.plotly_chart(fig_rebalance, width="stretch")

        # Display rebalancing actions
        st.subheader("✅ Recommended Actions")
        rebalance_df = positions_summary[~np.isclose(positions_summary['rebalance_action'], 0)].copy()

        rebalance_df['Action'] = np.where(rebalance_df['rebalance_action'] > 0, 'BUY', 'SELL')
        rebalance_df['Amount (CAD)'] = rebalance_df['rebalance_action'].abs()

        if rebalance_df.empty:
            st.info("🎉 Your portfolio is already balanced according to the target!")
        else:
            st.dataframe(
                rebalance_df[['Symbol', 'Action', 'Amount (CAD)']].style.format({'Amount (CAD)': '${:,.2f}'}),
                width="stretch", hide_index=True
            )

    # --- NEW FEATURE: Scenario Comparison ---
    with tab4:
        st.subheader("⚖️ Alternate Strategy Scenario Comparison")
        st.write("Compare your portfolio's performance against investing the same cash flows into a single benchmark ETF.")

        scenario_ticker = st.text_input("Scenario Benchmark Ticker", "XEQT.TO", key="scenario_ticker").upper()

        if st.button("Run Scenario Comparison"):
            with st.spinner(f"Running simulation for {scenario_ticker}..."):
                # Get historical data for the scenario ticker
                scenario_hist = fetch_historical_prices({'scenario': scenario_ticker}, start_date)

                if not scenario_hist.empty:
                    # Simulate the portfolio
                    # External cash flows only: DRIP buys are internal; sells/transfers-out negative
                    # Same full history as the holdings it is compared with
                    cash_flows = df_hold[
                        df_hold['Transaction Type'] != 'Dividend Reinvestment Buy'
                    ][['Date', 'Total Cost', 'Shares']].copy()
                    cash_flows['Total Cost'] = np.sign(cash_flows['Shares']) * cash_flows['Total Cost']
                    cash_flows = cash_flows.drop(columns='Shares')
                    cash_flows['Date'] = pd.to_datetime(cash_flows['Date']).dt.date

                    scenario_portfolio_value = 0
                    scenario_shares = 0

                    # Merge prices onto cash flow dates
                    cash_flows = cash_flows.merge(
                        scenario_hist[['Date', 'Adj_Close']].rename(columns={'Adj_Close': 'Close'}),
                        on='Date', how='left').ffill()

                    # Simulate transactions
                    cash_flows['shares_bought'] = cash_flows['Total Cost'] / cash_flows['Close']
                    total_scenario_shares = cash_flows['shares_bought'].sum()

                    # Final value
                    final_price = scenario_hist['Adj_Close'].iloc[-1]
                    final_scenario_value = total_scenario_shares * final_price
                    total_cost_basis = cash_flows['Total Cost'].sum()
                    scenario_return_pct = (final_scenario_value - total_cost_basis) / total_cost_basis

                    # Display results
                    st.subheader("📊 Scenario Results")
                    results_data = {
                        'Metric': ['Final Portfolio Value', 'Total Cost Basis', 'Total Return', 'Total Return %'],
                        'Your Portfolio': [
                            f"${metrics['portfolio_value']:,.2f}",
                            f"${metrics['cost_basis']:,.2f}",
                            f"${metrics['total_return_dollar']:,.2f}",
                            f"{metrics['total_return_pct']:.1%}"
                        ],
                        f'Scenario ({scenario_ticker})': [
                            f"${final_scenario_value:,.2f}",
                            f"${total_cost_basis:,.2f}",
                            f"${final_scenario_value - total_cost_basis:,.2f}",
                            f"{scenario_return_pct:.1%}"
                        ]
                    }
                    st.dataframe(pd.DataFrame(results_data), width="stretch", hide_index=True)

                    # Visual comparison
                    final_values_df = pd.DataFrame({
                        'Strategy': ['Your Portfolio', f'Scenario ({scenario_ticker})'],
                        'Final Value': [metrics['portfolio_value'], final_scenario_value]
                    })
                    fig_scenario = px.bar(final_values_df, x='Strategy', y='Final Value', color='Strategy',
                                          title='Final Portfolio Value Comparison')
                    st.plotly_chart(fig_scenario, width="stretch")
                else:
                    st.error(f"Could not fetch data for scenario ticker {scenario_ticker}.")

    with tab5:
        st.subheader("💡 Investment Insights")
        insights = []

        # Check if the necessary variables from tab1 exist and are not empty
        if not positions.empty and twrr_metrics and not benchmark_prices.empty:
            # Performance Insights (same period, total-return benchmark)
            my_r = twrr_metrics['period_return']
            bm_r = bench_m.get('period_return') if bench_m else None
            if bm_r is not None:
                verb = "beating" if my_r > bm_r else "trailing"
                icon = "🚀 **Outperformance**" if my_r > bm_r else "📉 **Underperformance**"
                insights.append(f"{icon}: Your time-weighted return of **{my_r:.1%}** for the period is "
                                f"{verb} {benchmark_ticker} ({bm_r:.1%}).")

            # Top and worst performers
            valid_positions_for_insights = positions.dropna(subset=['unrealized_pct'])
            if not valid_positions_for_insights.empty:
                _pct = valid_positions_for_insights['unrealized_pct'].astype(float)
                top_performer = valid_positions_for_insights.iloc[int(_pct.to_numpy().argmax())]
                worst_performer = valid_positions_for_insights.iloc[int(_pct.to_numpy().argmin())]
                insights.append(f"🏆 **Best Performer**: {top_performer['Symbol']} is up {top_performer['unrealized_pct']:.1%}.")
                insights.append(f"📉 **Worst Performer**: {worst_performer['Symbol']} is down {worst_performer['unrealized_pct']:.1%}.")

            # Portfolio concentration
            positions_summary = positions.groupby('Symbol')['market_value'].sum()
            max_allocation = (positions_summary.max() / positions_summary.sum())
            if max_allocation > 0.4:
                insights.append(f"⚠️ **High Concentration**: Your largest holding represents {max_allocation:.1%} of the portfolio. Consider diversifying.")

            # Dividend insights
            dividend_transactions = income_filtered[income_filtered['Transaction Type'] == 'Dividend']
            if not dividend_transactions.empty:
                total_dividends = dividend_transactions['Amount CAD'].sum()
                drip_total = df_pur_filtered.loc[
                    df_pur_filtered['Transaction Type'] == 'Dividend Reinvestment Buy', 'Total Cost'].sum()
                insights.append(
                    f"💰 **Dividend Income**: You've received **${total_dividends:,.2f}** in dividends in the "
                    f"selected period; **${drip_total:,.2f}** was reinvested via DRIP."
                )

            for insight in insights:
                st.markdown(f"- {insight}")
        else:
            st.info("Run performance analysis on the first tab to generate insights.")


    # --- NEW FEATURE: Asset Deep Dive ---
    with tab6:
        st.subheader("🏦 Asset Deep Dive")

        selected_symbol_deep_dive = st.selectbox("Select an asset to analyze:", options=original_symbols)

        if selected_symbol_deep_dive:
            yahoo_symbol = symbol_to_yahoo[selected_symbol_deep_dive]
            asset_details = fetch_asset_details(yahoo_symbol)

            if asset_details:
                info = asset_details['info']
                st.header(f"{info.get('longName', selected_symbol_deep_dive)} ({selected_symbol_deep_dive})")

                # Key Metrics
                col1, col2, col3, col4 = st.columns(4)
                col1.metric("Current Price", f"${info.get('currentPrice', 0):.2f}" if info.get('currentPrice') else "N/A")
                col2.metric("Market Cap", f"${info.get('marketCap', 0)/1e9:.2f}B" if info.get('marketCap') else "N/A")
                col3.metric("Dividend Yield", f"{info.get('dividendYield', 0)*100:.2f}%" if info.get('dividendYield') else "N/A")
                col4.metric("P/E Ratio", f"{info.get('trailingPE', 0):.2f}" if info.get('trailingPE') else "N/A")

                # Tabs for detailed view
                d_tab1, d_tab2, d_tab3, d_tab4, d_tab5 = st.tabs(["Chart", "Overview", "Holdings", "Dividends", "History"])

                with d_tab1: # Chart
                    hist_df = asset_details['history']
                    hist_df['Date'] = pd.to_datetime(hist_df['Date'])

                    fig_chart = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03,
                                              subplot_titles=('Price', 'Volume'), row_heights=[0.7, 0.3])

                    fig_chart.add_trace(go.Candlestick(x=hist_df['Date'], open=hist_df['Open'], high=hist_df['High'],
                                                       low=hist_df['Low'], close=hist_df['Close'], name='Price'), row=1, col=1)
                    fig_chart.add_trace(go.Bar(x=hist_df['Date'], y=hist_df['Volume'], name='Volume'), row=2, col=1)

                    fig_chart.update_layout(xaxis_rangeslider_visible=False, title=f"{selected_symbol_deep_dive} Price Chart")
                    st.plotly_chart(fig_chart, width="stretch")

                with d_tab2: # Overview
                    st.subheader("Business Summary")
                    st.write(info.get('longBusinessSummary', 'No summary available.'))

                with d_tab3: # Holdings
                    if not asset_details['holdings'].empty:
                        st.subheader("Top 10 Holdings")
                        st.dataframe(asset_details['holdings'], width="stretch", hide_index=True)
                    else:
                        st.info("Holdings information is not available for this asset (it may not be an ETF).")

                with d_tab4: # Dividends
                    div_df = asset_details['dividends'].reset_index()
                    if not div_df.empty:
                        st.subheader("Dividend History")
                        div_df['Year'] = pd.to_datetime(div_df['Date']).dt.year
                        annual_divs = div_df.groupby('Year')['Dividends'].sum().reset_index()

                        fig_div = px.bar(annual_divs, x='Year', y='Dividends', title="Dividends per Share per Year")
                        st.plotly_chart(fig_div, width="stretch")

                        st.write("Recent Dividend Payments")
                        st.dataframe(div_df.sort_values('Date', ascending=False).head(10), width="stretch", hide_index=True)
                    else:
                        st.info("No dividend history found for this asset.")

                with d_tab5: # History
                    st.subheader("Historical Price Data")
                    st.dataframe(asset_details['history'].sort_values('Date', ascending=False).head(252), width="stretch", hide_index=True)