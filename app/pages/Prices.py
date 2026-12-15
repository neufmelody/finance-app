"""
pages/Prices.py  —  on-device edition (new page)

Prices come from Alpha Vantage's free API (your own key, saved on this
device), or you can type or paste them. They're saved to data/prices.csv on
this device and used everywhere the app used to ask Yahoo Finance (holdings
value, returns, benchmark charts, USD → CAD rate).
"""

from __future__ import annotations

import io
import os
from datetime import date

import pandas as pd
import streamlit as st

from config import PATHS
from utils import live_prices

PRICES = PATHS["prices"]

st.header("💲 Prices")
st.caption(
    "Prices update by themselves from Alpha Vantage once your free key is saved below. "
    "You can also type or paste them. Use Yahoo-style symbols: **XEQT.TO** for Canadian "
    "listings, **NVDA** for US stocks, **USDCAD=X** for the US dollar rate."
)


def load_prices() -> pd.DataFrame:
    if os.path.exists(PRICES):
        try:
            df = pd.read_csv(PRICES)
            if {"Date", "Symbol", "Close"}.issubset(df.columns):
                df = df[["Date", "Symbol", "Close"]].copy()
                df["Date"] = pd.to_datetime(df["Date"], errors="coerce").dt.date
                df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper()
                df["Close"] = pd.to_numeric(df["Close"], errors="coerce")
                return df.dropna()
        except Exception:
            pass
    return pd.DataFrame({"Date": pd.Series(dtype="object"),
                         "Symbol": pd.Series(dtype="str"),
                         "Close": pd.Series(dtype="float")})


def save_prices(df: pd.DataFrame) -> None:
    df = df.dropna(subset=["Date", "Symbol", "Close"]).copy()
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper()
    df = df[df["Symbol"] != ""]
    df["Date"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    df = df.drop_duplicates(["Date", "Symbol"], keep="last").sort_values(["Symbol", "Date"])
    os.makedirs(os.path.dirname(PRICES), exist_ok=True)
    df.to_csv(PRICES, index=False)
    st.cache_data.clear()  # pages cache prices for an hour; refresh them now


prices = load_prices()

# ── Symbols the app will look for ─────────────────────────────────────────────
needed: list[str] = []
try:
    from utils.wealthsimple_loader import get_security_transactions, load_investment_activities

    acts = st.session_state.get("investment_activities")
    if acts is None:
        acts = load_investment_activities()
    sec = get_security_transactions(acts)
    if not sec.empty:
        cur = sec.groupby("Symbol")["Currency"].last().to_dict()
        for s, c in cur.items():
            s = str(s)
            needed.append(s if ("." in s or c != "CAD") else f"{s}.TO")
        if any(c == "USD" for c in cur.values()):
            needed.append("USDCAD=X")
except Exception:
    pass

# ── Automatic prices (Alpha Vantage) ─────────────────────────────────────────
st.subheader("Automatic prices")
have_key = bool(live_prices.get_key())
with st.expander("Alpha Vantage key" + (" (saved)" if have_key else ""), expanded=not have_key):
    st.markdown(
        "Get a free key at [alphavantage.co](https://www.alphavantage.co/support/#api-key), "
        "then paste it here. It's saved only on this device (and in your backups). "
        "The free key allows 25 lookups a day, so each symbol is checked about once a day."
    )
    with st.form("av_key"):
        new_key = st.text_input("Key", type="password", placeholder="Paste your key")
        if st.form_submit_button("Save key", type="primary"):
            if new_key.strip():
                live_prices.set_key(new_key)
                st.success("Key saved on this device.")
                st.rerun()
            else:
                st.warning("Paste a key first.")
    if have_key and st.button("Remove key from this device"):
        live_prices.set_key("")
        st.rerun()

have_eod = bool(live_prices.get_eodhd_key())
with st.expander("EODHD key, a backup source" + (" (saved)" if have_eod else ""), expanded=False):
    st.markdown(
        "Optional. Used only for symbols that Alpha Vantage and the nightly job can't price. "
        "Get a free key at [eodhd.com](https://eodhd.com/register), then paste it here. "
        "It's saved only on this device (and in your backups). The free key allows "
        "20 lookups a day and one year of history."
    )
    with st.form("eod_key"):
        new_eod = st.text_input("Key", type="password", placeholder="Paste your EODHD key",
                                key="eod_key_input")
        if st.form_submit_button("Save EODHD key", type="primary"):
            if new_eod.strip():
                live_prices.set_eodhd_key(new_eod)
                st.success("EODHD key saved on this device.")
                st.rerun()
            else:
                st.warning("Paste a key first.")
    if have_eod and st.button("Remove EODHD key from this device"):
        live_prices.set_eodhd_key("")
        st.rerun()

auto_on = st.toggle("Update prices automatically when I open the app", value=live_prices.auto_enabled())
if auto_on != live_prices.auto_enabled():
    live_prices.set_auto(auto_on)

_extra_auto = st.session_state.get("extra_symbols", "")
auto_symbols = list(dict.fromkeys(
    needed + [s.strip().upper() for s in _extra_auto.split(",") if s.strip()]))
c1, c2 = st.columns(2)
with c1:
    update_now = st.button("Update prices now", disabled=not auto_symbols,
                           help="Fetch the latest prices for your holdings now")
with c2:
    _used = f"Lookups used today: {live_prices.calls_used_today()} of {live_prices.DAILY_LIMIT}"
    if have_eod:
        _used += (f" (EODHD: {live_prices.calls_used_today('eodhd_calls')} "
                  f"of {live_prices.EODHD_LIMIT})")
    st.caption(_used)
if update_now:
    with st.spinner(f"Getting prices for {len(auto_symbols)} symbols…"):
        rep = live_prices.refresh(auto_symbols, force=True)
    st.cache_data.clear()
    st.session_state["price_report"] = rep
    st.rerun()

rep = st.session_state.pop("price_report", None) or live_prices.last_report()
if rep:
    if rep.get("updated"):
        st.success("Updated: " + ", ".join(rep["updated"]))
    if rep.get("nightly"):
        st.success("From the nightly job: " + ", ".join(rep["nightly"])
                   + (f" (prices to {rep['nightly_latest']})" if rep.get("nightly_latest") else ""))
    if rep.get("limit"):
        st.warning(rep["limit"] + (" The rest will update tomorrow." if "used up" in rep["limit"] else ""))
    for sym, msg in (rep.get("errors") or {}).items():
        msg = str(msg)
        if "http" in msg or "XMLHttpRequest" in msg:   # older reports could hold an address with a key
            msg = "Couldn't reach the price site."
        st.error(f"{sym}: {msg}")
if not auto_symbols:
    st.info("Restore your Wealthsimple activities on the Backup page so the app knows your symbols.")

prices = load_prices()

latest = (prices.sort_values("Date").groupby("Symbol").last()
          if not prices.empty else pd.DataFrame(columns=["Date", "Close"]))

# ── Quick update ──────────────────────────────────────────────────────────────
st.subheader("Type prices yourself")
extra = st.text_input("Other symbols (comma-separated, e.g. a benchmark like VFV.TO)",
                      key="extra_symbols")
symbols = list(dict.fromkeys(needed + [s.strip().upper() for s in extra.split(",") if s.strip()]))
if not symbols:
    st.info("Add your Wealthsimple activities export on the Backup page, or type symbols above.")
else:
    with st.form("quick_prices"):
        as_of = st.date_input("Price date", value=date.today())
        new_vals = {}
        for s in symbols:
            prev = latest["Close"].get(s) if s in latest.index else None
            help_txt = f"Last saved {latest.loc[s, 'Date']}: {prev:,.4f}" if prev is not None else "No price saved yet"
            new_vals[s] = st.number_input(s, min_value=0.0, value=float(prev or 0.0),
                                          step=0.01, format="%.4f", help=help_txt, key=f"q_{s}")
        if st.form_submit_button("Save prices", type="primary"):
            rows = [{"Date": as_of, "Symbol": s, "Close": v} for s, v in new_vals.items() if v > 0]
            if rows:
                save_prices(pd.concat([prices, pd.DataFrame(rows)], ignore_index=True))
                st.success(f"Saved {len(rows)} prices for {as_of}.")
                st.rerun()
            else:
                st.warning("Enter at least one price above 0.")

# ── Paste many at once ────────────────────────────────────────────────────────
with st.expander("Paste price history (Date,Symbol,Close)"):
    st.caption("One per line, for example `2026-11-28,XEQT.TO,35.42`. "
               "A header line is fine. Existing prices for the same date and symbol are replaced.")
    pasted = st.text_area("Prices", height=150, label_visibility="collapsed")
    if st.button("Add pasted prices"):
        try:
            text = pasted.strip()
            if not text.lower().startswith("date"):
                text = "Date,Symbol,Close\n" + text
            add = pd.read_csv(io.StringIO(text))
            add = add.rename(columns=lambda c: str(c).strip().title())[["Date", "Symbol", "Close"]]
            add["Date"] = pd.to_datetime(add["Date"], errors="raise").dt.date
            add["Close"] = pd.to_numeric(add["Close"], errors="raise")
            save_prices(pd.concat([prices, add], ignore_index=True))
            st.success(f"Added {len(add)} prices.")
            st.rerun()
        except Exception as e:
            st.error(f"Couldn't read that: {e}")

# ── All saved prices ──────────────────────────────────────────────────────────
st.subheader("Saved prices")
if prices.empty:
    st.info("No prices saved yet.")
else:
    edited = st.data_editor(
        prices.sort_values(["Symbol", "Date"], ascending=[True, False]),
        num_rows="dynamic", hide_index=True, width="stretch",
        column_config={
            "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD"),
            "Close": st.column_config.NumberColumn("Price", format="%.4f"),
        },
        key="price_editor",
    )
    if st.button("Save changes to the table"):
        save_prices(edited)
        st.success("Saved.")
        st.rerun()
