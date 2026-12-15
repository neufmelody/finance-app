"""
yfinance.py  —  on-device stand-in for the yfinance package.

The phone/browser edition of the app can't reach Yahoo Finance (the browser
blocks it, and sending your ticker list to a third-party relay would break the
"data stays on my device" rule). This small module answers the same calls the
pages make, using prices you enter yourself on the "Prices" page, which are
saved to data/prices.csv on this device:

    Date,Symbol,Close
    2026-12-12,XEQT.TO,36.10
    2026-12-12,USDCAD=X,1.38

Symbols use Yahoo's spelling (XEQT.TO for TSX listings, NVDA for US stocks,
USDCAD=X for the US dollar rate). Between the dates you enter, the last price
is held flat. Anything without prices comes back empty, and the pages already
handle that (manual price box, 1.35 FX fallback).

If an Alpha Vantage key is saved on the Prices page, prices are first brought
up to date automatically (see utils/live_prices.py).
"""

from __future__ import annotations

import os

import pandas as pd

try:
    from utils.live_prices import auto_refresh
except Exception:  # pragma: no cover
    def auto_refresh(_symbols):
        return None

PRICES_FILE = "data/prices.csv"
_COLS = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]


def _load() -> pd.DataFrame:
    if not os.path.exists(PRICES_FILE):
        return pd.DataFrame(columns=["Date", "Symbol", "Close"])
    try:
        df = pd.read_csv(PRICES_FILE)
    except Exception:
        return pd.DataFrame(columns=["Date", "Symbol", "Close"])
    if not {"Date", "Symbol", "Close"}.issubset(df.columns):
        return pd.DataFrame(columns=["Date", "Symbol", "Close"])
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce").dt.normalize()
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper()
    df["Close"] = pd.to_numeric(df["Close"], errors="coerce")
    return df.dropna(subset=["Date", "Close"])


def _empty_history() -> pd.DataFrame:
    out = pd.DataFrame(columns=_COLS, dtype=float)
    out.index = pd.DatetimeIndex([], name="Date")
    return out


_PERIOD_DAYS = {"1d": 7, "5d": 10, "1mo": 31, "3mo": 92, "6mo": 183,
                "1y": 366, "2y": 731, "5y": 1827, "10y": 3653}


class Ticker:
    def __init__(self, symbol: str):
        self.ticker = str(symbol).strip().upper()

    def history(self, period: str | None = None, start=None, end=None,
                auto_adjust: bool = True, _refresh: bool = True, **_kwargs) -> pd.DataFrame:
        if _refresh:
            auto_refresh([self.ticker])
        df = _load()
        df = df[df["Symbol"] == self.ticker]
        if df.empty:
            return _empty_history()
        s = (df.drop_duplicates("Date", keep="last")
               .set_index("Date")["Close"].sort_index().astype(float))
        # Between the dates you entered, hold the last price flat (weekdays up
        # to today), so returns and charts work from a handful of entries.
        last = max(s.index.max(), pd.Timestamp.today().normalize())
        days = pd.bdate_range(s.index.min(), last).union(s.index)
        s = s.reindex(days).ffill()
        if start is not None:
            s = s[s.index >= pd.Timestamp(start)]
        if end is not None:
            s = s[s.index < pd.Timestamp(end)]
        if start is None and end is None and period and period != "max":
            days = _PERIOD_DAYS.get(period)
            if days:
                s = s[s.index >= s.index.max() - pd.Timedelta(days=days)]
        if s.empty:
            return _empty_history()
        out = pd.DataFrame({"Open": s, "High": s, "Low": s, "Close": s,
                            "Adj Close": s, "Volume": 0.0})
        if auto_adjust:
            out = out.drop(columns=["Adj Close"])
        out.index.name = "Date"
        return out

    @property
    def info(self) -> dict:
        return {}

    @property
    def dividends(self) -> pd.Series:
        return pd.Series([], dtype=float, name="Dividends",
                         index=pd.DatetimeIndex([], name="Date"))


def download(tickers, period: str = "1mo", start=None, end=None,
             group_by: str = "column", progress: bool = False, **kwargs) -> pd.DataFrame:
    if isinstance(tickers, str):
        tickers = tickers.replace(",", " ").split()
    tickers = [str(t) for t in tickers]
    auto_refresh(tickers)
    frames = {t: Ticker(t).history(period=period, start=start, end=end, auto_adjust=False,
                                   _refresh=False)
              for t in tickers}
    frames = {t: f for t, f in frames.items() if not f.empty}
    if not frames:
        return pd.DataFrame()
    if len(tickers) == 1:
        return next(iter(frames.values()))
    return pd.concat(frames, axis=1)
