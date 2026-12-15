"""
utils/performance.py  —  Version 7.0
Daily time-weighted return (TWRR) for the Wealthsimple holdings.

Method (Modified-Dietz-free daily chain, flows at end of day):
    r_t = (V_t + D_t − F_t) / V_{t−1} − 1
  V_t  market value of holdings at day-t close (unadjusted Close × shares, CAD)
  F_t  external flows into holdings on day t:
         buys (incl. DRIP buys) = +cash paid, sells = −proceeds,
         share transfers in/out = ±shares × that day's close (market value,
         not book value — avoids a fake gain/loss on the transfer day)
  D_t  cash dividends received on day t (income)
A DRIP therefore nets to zero (D_t = F_t). Unadjusted Close is used on purpose:
dividends are added explicitly, so Adj Close would count them twice.

Holdings are built from the FULL history; the date filter only selects which
days' returns are chained, so the opening value of the period is correct.

Metrics over the period:
  period_return      Π(1+r_t) − 1
  annualized_return  only when the period is ≥ 365 days (None otherwise)
  volatility         std(r_t) × √252
  sharpe             (mean(r_t) × 252 − rf) / volatility
  max_drawdown       on the TWRR growth index (deposits can't hide losses)
  gain               V_end − V_start − ΣF + ΣD  (investment gain in $)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _to_bday(dates: pd.Series) -> pd.Series:
    d = pd.to_datetime(dates).dt.normalize()
    return d.where(d.dt.dayofweek < 5, d + pd.offsets.BDay(1))


def daily_returns(sec_txns: pd.DataFrame, prices: pd.DataFrame,
                  dividends: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    sec_txns : Date, Symbol, Shares (signed), Total Cost (CAD, >=0), activity_type
    prices   : Date, Symbol, Close (CAD, unadjusted)
    dividends: Date, Amount CAD  (optional)
    Returns daily frame: Date, Value, Flow, Dividend, Return, Net_Invested
    """
    if sec_txns.empty or prices.empty:
        return pd.DataFrame()

    tx = sec_txns.copy()
    tx["Date"] = _to_bday(tx["Date"])
    px = prices.copy()
    px["Date"] = pd.to_datetime(px["Date"]).dt.normalize()
    px = px.pivot_table(index="Date", columns="Symbol", values="Close", aggfunc="last")

    start, end = tx["Date"].min(), px.index.max()
    days = pd.bdate_range(start, end)
    if len(days) < 2:
        return pd.DataFrame()
    syms = sorted(set(tx["Symbol"]) & set(px.columns))
    if not syms:
        return pd.DataFrame()
    px = px.reindex(days.union(pd.DatetimeIndex(px.index))).sort_index().ffill().reindex(days)[syms]

    tx = tx[tx["Symbol"].isin(syms)]
    shares = (tx.pivot_table(index="Date", columns="Symbol", values="Shares", aggfunc="sum")
                .reindex(days).fillna(0).cumsum().reindex(columns=syms, fill_value=0))
    value = (shares * px).sum(axis=1, min_count=1).fillna(0)

    # external flows
    sign = np.sign(tx["Shares"].to_numpy(dtype=float))
    is_xfer = tx["activity_type"].eq("SecurityTransfer")
    px_on_day = [px.at[d, s] if d in px.index and s in px.columns else np.nan
                 for d, s in zip(tx["Date"], tx["Symbol"])]
    mkt = tx["Shares"].astype(float).abs().reset_index(drop=True) * np.array(px_on_day, dtype=float)
    mkt_arr = mkt.to_numpy(dtype=float)
    flow_amt = np.where(is_xfer.to_numpy(dtype=bool) & np.isfinite(mkt_arr), mkt_arr,
                        tx["Total Cost"].to_numpy(dtype=float)) * sign
    flow = pd.Series(flow_amt, index=tx["Date"]).groupby(level=0).sum().reindex(days).fillna(0)

    div = pd.Series(0.0, index=days)
    if dividends is not None and not dividends.empty:
        dd = dividends.assign(Date=_to_bday(dividends["Date"]))
        div = dd.groupby("Date")["Amount CAD"].sum().reindex(days).fillna(0)

    prev = value.shift(1)
    ret = (value + div - flow) / prev - 1
    ret[(prev <= 1e-9) | prev.isna()] = np.nan

    return pd.DataFrame({
        "Date": days, "Value": value.values, "Flow": flow.values, "Dividend": div.values,
        "Return": ret.values, "Net_Invested": flow.cumsum().values,
    })


def period_metrics(daily: pd.DataFrame, start=None, end=None, rf: float = 0.02) -> tuple[pd.DataFrame, dict]:
    """Chain daily returns between start and end (inclusive)."""
    if daily.empty:
        return daily, {}
    d = daily.copy()
    if start is not None:
        d = d[d["Date"] >= pd.Timestamp(start)]
    if end is not None:
        d = d[d["Date"] <= pd.Timestamp(end)]
    r = d["Return"].dropna()
    if len(r) < 2:
        return d, {}

    d["Growth"] = (1 + d["Return"].fillna(0)).cumprod()
    d["Cumulative_Return"] = d["Growth"] - 1
    period_return = float(d["Growth"].iloc[-1] - 1)
    n_days = (d["Date"].iloc[-1] - d["Date"].iloc[0]).days + 1
    annualized = (1 + period_return) ** (365.25 / n_days) - 1 if n_days >= 365 else None
    vol = float(r.std(ddof=1) * np.sqrt(TRADING_DAYS))
    sharpe = (float(r.mean()) * TRADING_DAYS - rf) / vol if vol > 0 else 0.0
    dd = d["Growth"] / d["Growth"].cummax() - 1

    first = int(np.flatnonzero(daily.index == d.index[0])[0])
    v_start = float(daily["Value"].iloc[first - 1]) if first > 0 else 0.0
    gain = (float(d["Value"].iloc[-1]) - v_start
            - float(d["Flow"].sum()) + float(d["Dividend"].sum()))

    return d, {
        "period_return": period_return,
        "annualized_return": annualized,
        "volatility": vol,
        "sharpe_ratio": sharpe,
        "max_drawdown": float(dd.min()),
        "gain": gain,
        "start_value": v_start,
        "end_value": float(d["Value"].iloc[-1]),
        "net_flows": float(d["Flow"].sum()),
        "dividends": float(d["Dividend"].sum()),
        "days": n_days,
        "start": d["Date"].iloc[0],
        "end": d["Date"].iloc[-1],
    }


def benchmark_metrics(bench: pd.DataFrame, start, end) -> tuple[pd.DataFrame, dict]:
    """bench: Date, Adj_Close (total-return price). Rebased at period start."""
    if bench.empty:
        return bench, {}
    b = bench.copy()
    b["Date"] = pd.to_datetime(b["Date"])
    b = b[(b["Date"] >= pd.Timestamp(start)) & (b["Date"] <= pd.Timestamp(end))].sort_values("Date")
    if len(b) < 2:
        return b, {}
    col = "Adj_Close" if "Adj_Close" in b.columns else "Close"
    b["Cumulative_Return"] = b[col] / b[col].iloc[0] - 1
    total = float(b["Cumulative_Return"].iloc[-1])
    n_days = (b["Date"].iloc[-1] - b["Date"].iloc[0]).days + 1
    ann = (1 + total) ** (365.25 / n_days) - 1 if n_days >= 365 else None
    return b, {"period_return": total, "annualized_return": ann}
