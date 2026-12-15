"""
pages/Prices.py  —  on-device edition (new page)

Live market prices aren't available in the phone/browser edition, so you keep
them here. They're saved to data/prices.csv on this device and used everywhere
the app used to ask Yahoo Finance (holdings value, returns, benchmark charts,
USD → CAD rate).
"""

from __future__ import annotations

import io
import os
from datetime import date

import pandas as pd
import streamlit as st

from config import PATHS

PRICES = PATHS["prices"]

st.header("💲 Prices")
st.caption(
    "This version of the app can't look up live prices, so enter them here. "
    "Use Yahoo-style symbols: **XEQT.TO** for Canadian listings, **NVDA** for US stocks, "
    "**USDCAD=X** for the US dollar rate. Prices stay on this device."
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

latest = (prices.sort_values("Date").groupby("Symbol").last()
          if not prices.empty else pd.DataFrame(columns=["Date", "Close"]))

# ── Quick update ──────────────────────────────────────────────────────────────
st.subheader("Update today's prices")
extra = st.text_input("Other symbols (comma-separated, e.g. a benchmark like VFV.TO)", "")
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
