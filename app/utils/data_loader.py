"""
utils/data_loader.py
Shared data-loading utilities used by multiple pages.
Centralizes file I/O so path and encoding logic lives in one place.

Fixes:
  - net_worth.csv was loaded independently (with duplicated encoding fallback)
    in Dashboard.py, Net_Worth.py, and Insights.py.  All three now call
    load_net_worth() from here.
"""

from __future__ import annotations

import io
import os

import pandas as pd
import streamlit as st

from config import PATHS


# ─── Net Worth ────────────────────────────────────────────────────────────────

def load_net_worth(filepath: str | None = None) -> pd.DataFrame:
    """
    Load net_worth.csv with automatic UTF-8 / cp1252 fallback.
    Returns an empty DataFrame (with correct columns) if the file is missing.

    Expected columns: date, account, amount, is_liquid
    """
    if filepath is None:
        filepath = PATHS["net_worth"]

    if not os.path.exists(filepath):
        return pd.DataFrame(columns=["date", "account", "amount", "is_liquid"])

    for encoding in ("utf-8", "cp1252"):
        try:
            df = pd.read_csv(filepath, parse_dates=["date"], encoding=encoding)
            df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
            df["is_liquid"] = df["is_liquid"].astype(bool)
            # net_worth.csv uses 'asset_holder'; pages expect 'account'
            if "account" not in df.columns and "asset_holder" in df.columns:
                df["account"] = df["asset_holder"]
            return df
        except UnicodeDecodeError:
            continue
        except Exception as e:
            print(f"[Error] Failed to load net worth file: {e}")
            return pd.DataFrame(columns=["date", "account", "amount", "is_liquid"])

    print(f"[Error] Could not decode net worth file with utf-8 or cp1252: {filepath}")
    return pd.DataFrame(columns=["date", "account", "amount", "is_liquid"])


def get_latest_net_worth(nw_df: pd.DataFrame) -> float:
    """Return the most-recent total net worth as a float."""
    if nw_df.empty:
        return 0.0
    return float(
        nw_df.groupby(nw_df["date"].dt.date)["amount"].sum().sort_index().iloc[-1]
    )


def get_liquid_assets(nw_df: pd.DataFrame) -> float:
    """Return the sum of liquid assets as of the most-recent date."""
    if nw_df.empty:
        return 0.0
    latest_date = nw_df["date"].max()
    latest = nw_df[nw_df["date"] == latest_date]
    return float(latest.loc[latest["is_liquid"], "amount"].sum())


# ─── Goals ────────────────────────────────────────────────────────────────────

def load_goals(filepath: str | None = None) -> pd.DataFrame:
    """
    Load goals.csv.  Returns a default empty DataFrame if the file is missing.

    Expected columns: name, category, target, current, notes
    """
    if filepath is None:
        filepath = PATHS["goals"]

    default_cols = ["name", "category", "target", "current", "notes"]

    if not os.path.exists(filepath):
        return pd.DataFrame(columns=default_cols)

    try:
        df = pd.read_csv(filepath)
        for col in ["target", "current"]:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
        return df
    except Exception as e:
        print(f"[Error] Failed to load goals file: {e}")
        return pd.DataFrame(columns=default_cols)


def save_goals(df: pd.DataFrame, filepath: str | None = None) -> None:
    """Persist the goals DataFrame to CSV."""
    if filepath is None:
        filepath = PATHS["goals"]
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    df.to_csv(filepath, index=False)


# ─── Other Investments Summary ────────────────────────────────────────────────

def load_other_investments_summary() -> dict:
    """
    Lightweight summary of non-Wealthsimple investment accounts.
    Reads the CSV files for Canada Life, RBC TFSA, and SOB Stocks (archived
    accounts such as TDI are excluded)
    and returns approximate current balances per source.

    Returns a dict with keys:
        rrsp_canlife  – Canada Life RRSP (MF + FI running balance)
        dpsp_canlife  – Canada Life DPSP (MF)
        rbc_tfsa      – RBC TFSA (latest Account Total)
        sob_value     – Salas O'Brien equity value (vested shares × latest price)
        total         – sum of all above
        sources       – list of (label, value) tuples for display
    """
    result: dict = {
        "rrsp_canlife": 0.0,
        "dpsp_canlife": 0.0,
        "rbc_tfsa":     0.0,
        "sob_value":    0.0,
        "total":        0.0,
        "sources":      [],
    }

    data_dir = "data"

    # ── Canada Life RRSP ──────────────────────────────────────────────────────
    try:
        mf_path = os.path.join(data_dir, "canlife_rrsp_mutual_fund.csv")
        fi_path = os.path.join(data_dir, "canlife_rrsp_fixed_income.csv")
        rrsp_total = 0.0
        if os.path.exists(mf_path):
            mf = pd.read_csv(mf_path)
            mf["Current_Value"] = pd.to_numeric(mf["Current_Value"], errors="coerce")
            # Latest snapshot per fund, positive only (negatives = withdrawal rows)
            latest_mf = (mf[mf["Current_Value"] > 0]
                           .sort_values("Date")
                           .groupby("Fund")["Current_Value"]
                           .last())
            rrsp_total += float(latest_mf.sum())
        if os.path.exists(fi_path):
            fi = pd.read_csv(fi_path)
            fi["Activity_Amount"] = pd.to_numeric(fi["Activity_Amount"], errors="coerce")
            # Cumulative activity amount per fund = running balance
            fi_bal = fi.groupby("Fund")["Activity_Amount"].sum()
            rrsp_total += float(fi_bal[fi_bal > 0].sum())
        result["rrsp_canlife"] = rrsp_total
    except Exception:
        pass

    # ── Canada Life DPSP ─────────────────────────────────────────────────────
    try:
        dpsp_path = os.path.join(data_dir, "canlife_dpsp_mutual_fund.csv")
        if os.path.exists(dpsp_path):
            dpsp = pd.read_csv(dpsp_path)
            dpsp["Current_Value"] = pd.to_numeric(dpsp["Current_Value"], errors="coerce")
            latest_dpsp = (dpsp[dpsp["Current_Value"] > 0]
                             .sort_values("Date")
                             .groupby("Fund")["Current_Value"]
                             .last())
            result["dpsp_canlife"] = float(latest_dpsp.sum())
    except Exception:
        pass

    # TDI Investments: account closed 2025-08 — archived (config.ARCHIVED_ACCOUNTS),
    # deliberately excluded from current totals. See pages/Archive.py.

    # ── RBC TFSA ─────────────────────────────────────────────────────────────
    try:
        rbc_path = os.path.join(data_dir, "rbc_tfsa_account_summary.csv")
        if os.path.exists(rbc_path):
            rbc = pd.read_csv(rbc_path)
            rbc.columns = [c.strip().lstrip("\ufeff") for c in rbc.columns]
            acct = pd.to_numeric(rbc["Account Total"], errors="coerce").dropna()
            if not acct.empty:
                result["rbc_tfsa"] = float(acct.iloc[-1])
    except Exception:
        pass

    # ── SOB Stocks (vested shares × latest price in CAD) ──────────────────────
    try:
        sob_path    = os.path.join(data_dir, "sob_stocks.csv")
        prices_path = os.path.join(data_dir, "sob_historical_prices.csv")
        if os.path.exists(sob_path) and os.path.exists(prices_path):
            sob = pd.read_csv(sob_path)
            prices = pd.read_csv(prices_path)
            latest_cad = pd.to_numeric(prices["price_cad"], errors="coerce").dropna()
            if not latest_cad.empty and not sob.empty:
                price = float(latest_cad.iloc[-1])
                vested = pd.to_numeric(sob.get("Vested", pd.Series()), errors="coerce").fillna(0)
                result["sob_value"] = float(vested.sum() * price)
    except Exception:
        pass

    # ── Totals and sources list ───────────────────────────────────────────────
    sources = []
    if result["rrsp_canlife"] > 0:
        sources.append(("Canada Life RRSP", result["rrsp_canlife"]))
    if result["dpsp_canlife"] > 0:
        sources.append(("Canada Life DPSP", result["dpsp_canlife"]))
    if result["rbc_tfsa"] > 0:
        sources.append(("RBC TFSA", result["rbc_tfsa"]))
    if result["sob_value"] > 0:
        sources.append(("SOB Equity", result["sob_value"]))

    result["total"] = sum(v for _, v in sources)
    result["sources"] = sources
    return result


# ─── Transaction Upload Helpers ───────────────────────────────────────────────

def make_uploadable(file_path: str | None = None, uploaded_file=None) -> io.BytesIO:
    """
    Wrap a file path or Streamlit UploadedFile as a BytesIO object
    with a .name attribute so parser_framework can consume it uniformly.

    Fix: uses context manager for file_path reads (was `open(...).read()` in v5).
    """
    if file_path is not None:
        with open(file_path, "rb") as f:   # context manager — no leaked handle
            data = f.read()
        bio = io.BytesIO(data)
        bio.name = os.path.basename(file_path)
        return bio

    if uploaded_file is not None:
        bio = io.BytesIO(uploaded_file.getbuffer())
        bio.name = uploaded_file.name
        return bio

    raise ValueError("Provide either file_path or uploaded_file.")
