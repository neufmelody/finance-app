"""
utils/live_prices.py  —  on-device edition: automatic prices from Alpha Vantage.

Yahoo Finance can't be reached from a browser app, so prices come from
Alpha Vantage's free API instead, called straight from this device. Your free
key is saved in data/settings.json on this device only; the only thing sent to
Alpha Vantage is the symbol being looked up (plus the key).

Prices land in data/prices.csv (Date, Symbol, Close), the same file the Prices
page edits, so everything that used to ask Yahoo keeps working.

Free-key limits (Alpha Vantage): 25 lookups a day, daily prices for the last
100 trading days, and full month-end history. So:
  • each symbol's daily prices are refreshed at most once a day (twice on a
    weekday if the first look was before the close),
  • the first time a symbol is seen, its month-end history is fetched once,
    so long-term returns have something to work with.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pandas as pd

SETTINGS_FILE = "data/settings.json"
META_FILE = "data/price_meta.json"
PRICES_FILE = "data/prices.csv"
API = "https://www.alphavantage.co/query"
DAILY_LIMIT = 25
# Toronto market close (4 PM Eastern) in UTC, standard time. In summer this is
# an hour late, which only delays the after-close refresh a little.
CLOSE_UTC_HOUR = 21

_last_call = 0.0                     # time of the last request to Alpha Vantage
_last_check: dict[str, float] = {}   # symbol -> time of last automatic check


# ── settings ─────────────────────────────────────────────────────────────────
def _read_json(path: str) -> dict:
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=1)


def get_key() -> str:
    return str(_read_json(SETTINGS_FILE).get("alpha_vantage_key", "")).strip()


def set_key(key: str) -> None:
    s = _read_json(SETTINGS_FILE)
    s["alpha_vantage_key"] = key.strip()
    _write_json(SETTINGS_FILE, s)


def auto_enabled() -> bool:
    return bool(_read_json(SETTINGS_FILE).get("auto_update", True))


def set_auto(on: bool) -> None:
    s = _read_json(SETTINGS_FILE)
    s["auto_update"] = bool(on)
    _write_json(SETTINGS_FILE, s)


# ── symbols ──────────────────────────────────────────────────────────────────
def to_alpha_vantage(symbol: str) -> tuple[str, dict] | None:
    """Yahoo-style symbol -> (kind, params) for Alpha Vantage."""
    s = str(symbol).strip().upper()
    if not s or s.startswith("__"):
        return None
    if s.endswith("=X") and len(s) == 8:           # USDCAD=X
        return "fx", {"from_symbol": s[:3], "to_symbol": s[3:6]}
    for yahoo, av in ((".TO", ".TRT"), (".V", ".TRV"), (".NE", ".NEO"), (".L", ".LON")):
        if s.endswith(yahoo):
            return "stock", {"symbol": s[: -len(yahoo)] + av}
    return "stock", {"symbol": s}


# ── HTTP (works in the browser and on a computer) ────────────────────────────
def _get_json(params: dict) -> dict:
    url = f"{API}?{urlencode(params)}"
    if sys.platform == "emscripten":                # running in the browser
        from pyodide.http import open_url
        text = open_url(url).read()
    else:
        from urllib.request import urlopen
        with urlopen(url, timeout=30) as r:
            text = r.read().decode()
    return json.loads(text)


class LimitReached(Exception):
    pass


def _series(payload: dict) -> pd.Series:
    for msg_key in ("Information", "Note"):
        if msg_key in payload:
            msg = str(payload[msg_key])
            if "per day" in msg.lower():
                raise LimitReached("Today's 25 free Alpha Vantage lookups are used up.")
            if "premium" in msg.lower():
                raise RuntimeError("This lookup needs a paid Alpha Vantage plan")
            if "api key" in msg.lower() or "apikey" in msg.lower():
                raise LimitReached("Alpha Vantage didn't accept the key.")
            raise RuntimeError(msg[:120])
    if "Error Message" in payload:
        raise RuntimeError("Alpha Vantage doesn't know this symbol")
    key = next((k for k in payload if "Time Series" in k), None)
    if key is None:
        raise RuntimeError("Unexpected reply from Alpha Vantage")
    rows = {d: float(v.get("4. close", "nan")) for d, v in payload[key].items()}
    s = pd.Series(rows, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index().dropna()


def _fetch(symbol: str, monthly: bool, key: str) -> pd.Series:
    kind, params = to_alpha_vantage(symbol)
    if kind == "fx":
        params = {**params, "function": "FX_MONTHLY" if monthly else "FX_DAILY"}
    else:
        params = {**params, "function": "TIME_SERIES_MONTHLY" if monthly else "TIME_SERIES_DAILY"}
    if not monthly:
        params["outputsize"] = "compact"
    params["apikey"] = key
    return _series(_get_json(params))


# ── bookkeeping ──────────────────────────────────────────────────────────────
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _calls_today(meta: dict) -> int:
    return int(meta.get("calls", {}).get(_now().strftime("%Y-%m-%d"), 0))


def _count_call(meta: dict) -> None:
    day = _now().strftime("%Y-%m-%d")
    meta["calls"] = {day: _calls_today(meta) + 1}   # keep only today


def _needs_daily(meta: dict, symbol: str) -> bool:
    last = meta.get("symbols", {}).get(symbol, {}).get("daily")
    if not last:
        return True
    last = datetime.fromisoformat(last)
    now = _now()
    if last.date() < now.date():
        return True
    close = now.replace(hour=CLOSE_UTC_HOUR, minute=30, second=0, microsecond=0)
    return now.weekday() < 5 and now >= close > last


def _save_prices(new: pd.DataFrame) -> None:
    cols = ["Date", "Symbol", "Close"]
    if os.path.exists(PRICES_FILE):
        try:
            old = pd.read_csv(PRICES_FILE)[cols]
        except Exception:
            old = pd.DataFrame(columns=cols)
    else:
        old = pd.DataFrame(columns=cols)
    df = pd.concat([old, new[cols]], ignore_index=True)
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper()
    df = (df.dropna(subset=["Date", "Close"])
            .drop_duplicates(["Date", "Symbol"], keep="last")
            .sort_values(["Symbol", "Date"]))
    os.makedirs(os.path.dirname(PRICES_FILE), exist_ok=True)
    df.to_csv(PRICES_FILE, index=False)


def _frame(symbol: str, s: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"Date": s.index, "Symbol": symbol, "Close": s.values})


# ── main entry points ────────────────────────────────────────────────────────
def refresh(symbols, force: bool = False, key: str | None = None) -> dict:
    """Update prices for these Yahoo-style symbols. Returns a short report."""
    key = key or get_key()
    report = {"updated": [], "up_to_date": [], "errors": {}, "limit": None}
    if not key:
        report["limit"] = "No Alpha Vantage key saved yet."
        return report
    meta = _read_json(META_FILE)
    meta.setdefault("symbols", {})
    global _last_call
    for sym in dict.fromkeys(str(s).strip().upper() for s in symbols):
        if to_alpha_vantage(sym) is None:
            continue
        info = meta["symbols"].setdefault(sym, {})
        jobs = []
        if force or _needs_daily(meta, sym):
            jobs.append(False)
        if not info.get("monthly"):
            jobs.append(True)
        if not jobs:
            report["up_to_date"].append(sym)
            continue
        try:
            for monthly in jobs:
                if _calls_today(meta) >= DAILY_LIMIT:
                    raise LimitReached("Today's 25 free lookups are used up.")
                wait = 1.2 - (time.time() - _last_call)   # free keys allow ~1 call a second
                if wait > 0:
                    time.sleep(wait)
                _last_call = time.time()
                _count_call(meta)
                s = _fetch(sym, monthly, key)
                if monthly:
                    # Month-end closes only fill in what the daily data can't reach.
                    s = s[s.index < pd.Timestamp.today() - pd.Timedelta(days=140)]
                    info["monthly"] = _now().isoformat()
                else:
                    info["daily"] = _now().isoformat()
                if not s.empty:
                    _save_prices(_frame(sym, s))
            report["updated"].append(sym)
        except LimitReached as e:
            report["limit"] = str(e)
            _write_json(META_FILE, meta)
            break
        except Exception as e:
            report["errors"][sym] = str(e)[:120]
            info["daily"] = _now().isoformat()    # don't retry a bad symbol all day
            if "know this symbol" in str(e):
                info["monthly"] = info.get("monthly") or "n/a"
        _write_json(META_FILE, meta)
    meta["last_report"] = {"at": _now().isoformat(), **report}
    _write_json(META_FILE, meta)
    return report


def auto_refresh(symbols) -> None:
    """Called quietly whenever the app asks for a price. Never raises."""
    try:
        now = time.time()
        todo = [str(s).upper() for s in symbols
                if now - _last_check.get(str(s).upper(), 0) > 1800]
        if not todo or not get_key() or not auto_enabled():
            return
        _last_check.update({s: now for s in todo})
        refresh(todo)
    except Exception:
        pass


def last_report() -> dict:
    return _read_json(META_FILE).get("last_report", {})


def calls_used_today() -> int:
    return _calls_today(_read_json(META_FILE))
