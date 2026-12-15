"""
utils/wealthsimple_loader.py  —  Version 7.0
Single loader for every Wealthsimple data source. All files live in
data/wealthsimple/ and are the raw CSV exports downloaded from Wealthsimple:

    activities-export-YYYY-MM-DD.csv         investment accounts (RRSP, TFSA,
                                              savings, line of credit, ...)
    chequing-activities-YYYY-MM-DD.csv       Wealthsimple chequing
    credit-card-activities-YYYY-MM-DD.csv    Wealthsimple credit card

File type is detected from the header row, not the file name, so renamed
exports still work. Every export is a full-history snapshot: all files of the
same type are concatenated and exact duplicate rows dropped, so dropping a new
export next to an old one is safe.

Replaces (obsolete in v7):
    data/wealthsimple_etf_purchases.csv, data/wealthsimple_etf_drip.csv,
    data/wealthsimple_investment_activities_export.csv, data/ETFs/*.eml,
    data/uploaded/wealthsimple_*.csv, data/uploaded/wealthsimplevisa_*.csv
"""

from __future__ import annotations

import glob
import os
import re

import numpy as np
import pandas as pd

from config import PATHS

# ─── Export Detection ─────────────────────────────────────────────────────────

_SIGNATURES = {
    "activities":  {"effective_date", "activity_type", "net_cash_amount", "account_name"},
    "chequing":    {"transaction_date", "transaction_type", "transaction_sub_type", "payee", "amount"},
    "credit_card": {"transaction_date", "transaction_type", "merchant", "amount", "category"},
}

# Legacy (pre-v7) Wealthsimple formats — detected so they can be ignored.
_LEGACY_SIGNATURES = [
    {"date", "transaction", "description", "amount", "balance"},       # old cash CSV
    {"transaction_date", "post_date", "type", "details", "amount"},    # old Visa CSV
]


def _header(path_or_buffer) -> set[str]:
    try:
        cols = pd.read_csv(path_or_buffer, nrows=0).columns
    except Exception:
        return set()
    finally:
        if hasattr(path_or_buffer, "seek"):
            path_or_buffer.seek(0)
    return {str(c).strip().lower().lstrip("\ufeff") for c in cols}


def detect_export_type(path_or_buffer) -> str | None:
    """Return 'activities' | 'chequing' | 'credit_card' | None."""
    cols = _header(path_or_buffer)
    for kind, sig in _SIGNATURES.items():
        if sig.issubset(cols):
            return kind
    return None


def is_legacy_wealthsimple(path_or_buffer) -> bool:
    cols = _header(path_or_buffer)
    return any(sig.issubset(cols) for sig in _LEGACY_SIGNATURES)


def find_exports(directory: str | None = None) -> dict[str, list[str]]:
    directory = directory or PATHS["wealthsimple_dir"]
    found: dict[str, list[str]] = {k: [] for k in _SIGNATURES}
    if not os.path.isdir(directory):
        return found
    for path in sorted(glob.glob(os.path.join(directory, "*.csv"))):
        kind = detect_export_type(path)
        if kind:
            found[kind].append(path)
    return found


def _read_all(paths: list[str]) -> pd.DataFrame:
    frames = []
    for p in paths:
        try:
            df = pd.read_csv(p, dtype=str, keep_default_na=False)
            df.columns = [c.strip().lower().lstrip("\ufeff") for c in df.columns]
            # Legit identical rows can exist inside one export (e.g. two equal
            # interest payments on the same day). Number repeats within the file
            # so only cross-file duplicates are dropped below.
            df["_dup_n"] = df.groupby(list(df.columns), dropna=False).cumcount()
            frames.append(df)
        except Exception as e:
            print(f"[Error] Could not read {p}: {e}")
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True).drop_duplicates().reset_index(drop=True)
    df = df.drop(columns="_dup_n")
    return df.where(df != "", np.nan)


def _clean(s: pd.Series) -> pd.Series:
    """Collapse internal whitespace and strip."""
    return s.fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()


# ═════════════════════════════════════════════════════════════════════════════
#  BANKING: chequing + credit card  →  transaction schema used by finance_app
# ═════════════════════════════════════════════════════════════════════════════

_EXCLUDED_STATUS = {"cancelled", "canceled", "rejected", "declined", "failed"}

# Mortgage pre-authorized debits carry a changing reference number
# (e.g. "2600902RBC PYT"); strip it so one mapping row covers all of them.
_RBC_PYT = re.compile(r"^\d+\s*RBC PYT$", re.IGNORECASE)


def _chequing_description(row) -> str:
    t = row["transaction_type"]
    s = row["transaction_sub_type"]
    payee = row["payee"]
    if _RBC_PYT.match(payee):
        payee = "RBC PYT"

    if t == "Spend":
        return payee or "Prepaid card purchase"
    if t == "Interest":
        return "Interest earned"
    if t == "Internal Transfer":
        return "Transfer in" if s == "Destination" else "Transfer out"
    if t == "Credit Card Payment":
        return "Credit card payment - To Wealthsimple credit card"
    if t == "Deposit" and s == "Aft":
        return f"Direct deposit from {payee}".strip()
    if t == "Deposit" and s == "E Transfer":
        return f"Interac e-Transfer® Received - {payee}" if payee else "Interac e-Transfer® Received"
    if t == "Withdrawal" and s == "Aft":
        return f"Pre-authorized Debit to {payee}".strip()
    if t == "Withdrawal" and s == "E Transfer":
        return f"Interac e-Transfer® Out - {payee}" if payee else "Interac e-Transfer® Out"
    if t == "Withdrawal" and s == "Bill Pay":
        return f"Online bill payment for {payee}".strip()
    if t == "Promotion":
        return "Giveaway received"
    if t == "Reimbursement" and s == "Cashback":
        return "Cash back - Prepaid card"
    return " - ".join(x for x in [t, s, payee] if x)


def load_chequing(paths: list[str] | None = None) -> pd.DataFrame:
    paths = paths if paths is not None else find_exports()["chequing"]
    raw = _read_all(paths)
    if raw.empty:
        return pd.DataFrame()

    for c in ["transaction_type", "transaction_sub_type", "payee", "status", "notes"]:
        raw[c] = _clean(raw.get(c, pd.Series("", index=raw.index)))
    raw = raw[~raw["status"].str.lower().isin(_EXCLUDED_STATUS)].copy()

    out = pd.DataFrame({
        "date":        pd.to_datetime(raw["transaction_date"], errors="coerce"),
        "description": raw.apply(_chequing_description, axis=1),
        "amount":      pd.to_numeric(raw["amount"], errors="coerce"),
        "account":     "Wealthsimple " + _clean(raw.get("account_name", pd.Series("Chequing", index=raw.index))),
        "payee":       raw["payee"],
        "ws_type":     (raw["transaction_type"] + " " + raw["transaction_sub_type"]).str.strip(),
        "ws_category": "",
        "status":      raw["status"],
        "notes":       raw["notes"],
        "source_file": "wealthsimple/chequing",
    })
    return out.dropna(subset=["date", "amount"]).reset_index(drop=True)


def load_credit_card(paths: list[str] | None = None) -> pd.DataFrame:
    paths = paths if paths is not None else find_exports()["credit_card"]
    raw = _read_all(paths)
    if raw.empty:
        return pd.DataFrame()

    for c in ["transaction_type", "merchant", "status", "category", "notes"]:
        raw[c] = _clean(raw.get(c, pd.Series("", index=raw.index)))
    raw = raw[~raw["status"].str.lower().isin(_EXCLUDED_STATUS)].copy()

    merchant = raw["merchant"].where(
        raw["merchant"] != "",
        np.where(raw["transaction_type"] == "Payment", "From chequing account", ""),
    )
    desc = (raw["transaction_type"] + " - " + merchant).str.strip(" -")

    out = pd.DataFrame({
        "date":        pd.to_datetime(raw["transaction_date"], errors="coerce"),
        "description": desc,
        # Export convention: purchases negative, payments/refunds positive
        # (same sign convention as chequing — no flip needed).
        "amount":      pd.to_numeric(raw["amount"], errors="coerce"),
        "account":     _clean(raw.get("account_name", pd.Series("Wealthsimple credit card", index=raw.index))),
        "payee":       raw["merchant"],
        "ws_type":     raw["transaction_type"],
        "ws_category": raw["category"].replace("Uncategorized", ""),
        "status":      raw["status"],
        "notes":       raw["notes"],
        "source_file": "wealthsimple/credit_card",
    })
    return out.dropna(subset=["date", "amount"]).reset_index(drop=True)


def load_banking_transactions() -> pd.DataFrame:
    """Chequing + credit card, in the finance_app transaction schema."""
    parts = [d for d in (load_chequing(), load_credit_card()) if not d.empty]
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True)


def apply_ws_category_fallback(df: pd.DataFrame) -> pd.DataFrame:
    """
    For credit-card rows the user mapping doesn't cover, use Wealthsimple's own
    category so the row isn't blank. match_type='wealthsimple'; these rows are
    listed in the Transactions review queue so they can be saved to the mapping.
    """
    if "ws_category" not in df.columns:
        return df
    df = df.copy()
    mask = (
        (df["category"].fillna("") == "")
        & (df["ws_category"].fillna("") != "")
        & (df["amount"] < 0)
    )
    df.loc[mask, "subcategory"]   = df.loc[mask, "ws_category"]
    df.loc[mask, "category"]      = df.loc[mask, "ws_category"]
    df.loc[mask, "category_type"] = "Expense"
    df.loc[mask, "match_type"]    = "wealthsimple"
    return df


# ═════════════════════════════════════════════════════════════════════════════
#  INVESTMENTS: activities export
# ═════════════════════════════════════════════════════════════════════════════

_FX_RE = re.compile(r"FX Rate:\s*([\d.]+)", re.IGNORECASE)
_FX_CONV_RE = re.compile(r"\$1USD\s*=\s*\$([\d.]+)CAD", re.IGNORECASE)

# Canonical column order of the normalised activities frame
ACTIVITY_COLUMNS = [
    "Date", "Account", "Account Type", "account_id", "activity_type", "activity_sub_type",
    "Transaction Type", "Symbol", "Name", "Currency", "Shares", "Average Price",
    "Amount", "Amount CAD", "Total Cost", "fx_rate", "Description",
]


def _classify(row) -> str:
    t, s = row["activity_type"], row["activity_sub_type"]
    amt = row["Amount"] if pd.notna(row["Amount"]) else 0.0
    if t == "Trade":
        return "Sell" if s == "SELL" or (pd.notna(row["Shares"]) and row["Shares"] < 0) else "Buy"
    if t == "Dividend":
        return "Dividend"
    if t == "SecurityTransfer":
        return "Transfer In (Shares)" if amt >= 0 else "Transfer Out (Shares)"
    if t == "MoneyMovement":
        if s in ("TRANSFER", "TRANSFER_TF"):
            return "Transfer In" if amt >= 0 else "Transfer Out"
        return "Deposit" if amt >= 0 else "Withdrawal"
    return {
        "Interest":              "Interest",
        "InterestCharged":       "Interest Charged",
        "BonusPayment":          "Bonus / Cashback",
        "AdministrativePayment": "Fee Reimbursement",
        "FxExchange":            "FX Conversion",
        "Correction":            "Correction",
    }.get(t, t or "Unknown")


def _mark_drip(df: pd.DataFrame, window_days: int = 7) -> pd.DataFrame:
    """
    The activities export records a DRIP as two rows: a cash Dividend, then a
    Trade BUY of the same symbol/account for ~the same amount 0–7 days later.
    Tag those buys as 'Dividend Reinvestment Buy'.
    """
    divs = df[df["Transaction Type"] == "Dividend"]
    buys = df[df["Transaction Type"] == "Buy"]
    used: set[int] = set()
    for _, d in divs.iterrows():
        cand = buys[
            (buys["Account"] == d["Account"])
            & (buys["Symbol"] == d["Symbol"])
            & (buys["Date"] >= d["Date"])
            & (buys["Date"] <= d["Date"] + pd.Timedelta(days=window_days))
            & ((buys["Amount"].abs() - d["Amount"]).abs() <= max(0.05, 0.01 * abs(d["Amount"])))
            & (~buys.index.isin(used))
        ].sort_values("Date")
        if not cand.empty:
            used.add(cand.index[0])
    df.loc[list(used), "Transaction Type"] = "Dividend Reinvestment Buy"
    return df


def load_investment_activities(paths: list[str] | None = None) -> pd.DataFrame:
    """
    Normalised activities frame. Key columns:
        Date, Account (account_name e.g. 'TFSA', 'Registered savings account'),
        Account Type (RRSP / TFSA / Non-registered margin), Transaction Type,
        Symbol, Currency, Shares (securities only), Average Price,
        Amount (net_cash_amount, native ccy), Amount CAD, Total Cost (CAD, >=0,
        securities only), fx_rate, Description
    """
    paths = paths if paths is not None else find_exports()["activities"]
    raw = _read_all(paths)
    if raw.empty:
        return pd.DataFrame(columns=ACTIVITY_COLUMNS)

    df = pd.DataFrame({
        "Date":              pd.to_datetime(raw["effective_date"], errors="coerce"),
        "Account":           _clean(raw["account_name"] if "account_name" in raw.columns else raw["account_type"]),
        "Account Type":      _clean(raw["account_type"]),
        "account_id":        _clean(raw.get("account_id", pd.Series("", index=raw.index))),
        "activity_type":     _clean(raw["activity_type"]),
        "activity_sub_type": _clean(raw.get("activity_sub_type", pd.Series("", index=raw.index))).replace("-", ""),
        "Symbol":            _clean(raw.get("symbol", pd.Series("", index=raw.index))).replace("", np.nan),
        "Name":              _clean(raw.get("name", pd.Series("", index=raw.index))),
        "Currency":          _clean(raw.get("currency", pd.Series("CAD", index=raw.index))).replace("", "CAD"),
        "quantity":          pd.to_numeric(raw.get("quantity", pd.Series(np.nan, index=raw.index)), errors="coerce"),
        "Average Price":     pd.to_numeric(raw.get("unit_price", pd.Series(np.nan, index=raw.index)), errors="coerce"),
        "Amount":            pd.to_numeric(raw["net_cash_amount"], errors="coerce"),
        "Description":       _clean(raw.get("description", pd.Series("", index=raw.index))),
    })

    df = df.sort_values(["Date", "Account"], kind="stable").reset_index(drop=True)

    # quantity = share count only for securities; for cash rows it's the cash amount
    is_security = df["activity_type"].isin(["Trade", "SecurityTransfer"])
    df["Shares"] = df["quantity"].where(is_security)
    df.loc[(df["activity_type"] == "Trade") & (df["activity_sub_type"] == "SELL"), "Shares"] = (
        -df["Shares"].abs()
    )

    # FX: USD trades carry "FX Rate: x" in the description
    fx = df["Description"].str.extract(_FX_RE, expand=False).astype(float)
    df["fx_rate"] = np.where(df["Currency"] == "CAD", 1.0, fx)
    # fall back to the nearest FxExchange conversion rate for USD rows without one
    conv = df[df["activity_type"] == "FxExchange"]["Description"].str.extract(_FX_CONV_RE, expand=False).astype(float)
    fallback_rate = float(conv.dropna().iloc[-1]) if not conv.dropna().empty else np.nan
    df["fx_rate"] = df["fx_rate"].fillna(fallback_rate)
    df["Amount CAD"] = df["Amount"] * df["fx_rate"]

    df["Transaction Type"] = df.apply(_classify, axis=1)
    df = _mark_drip(df)

    # Total Cost (CAD, positive) for security rows: buys use cash paid; share
    # transfers-in use the book value Wealthsimple records in net_cash_amount.
    df["Total Cost"] = np.where(is_security, df["Amount CAD"].abs(), np.nan)
    # Average Price for transfers-in = book value / shares
    xfer = df["activity_type"] == "SecurityTransfer"
    df.loc[xfer, "Average Price"] = df.loc[xfer, "Total Cost"] / df.loc[xfer, "Shares"].abs()

    return df[ACTIVITY_COLUMNS].copy()


# ─── Views ────────────────────────────────────────────────────────────────────

SECURITY_TXN_TYPES = [
    "Buy", "Dividend Reinvestment Buy", "Sell",
    "Transfer In (Shares)", "Transfer Out (Shares)",
]


def get_security_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Rows that change share holdings (buys, DRIP buys, sells, share transfers)."""
    if df.empty:
        return df
    return df[df["Transaction Type"].isin(SECURITY_TXN_TYPES) & df["Symbol"].notna()].copy()


def get_dividends(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["Transaction Type"] == "Dividend"].copy() if not df.empty else df


def get_contributions(df: pd.DataFrame) -> pd.DataFrame:
    """External deposits / withdrawals and account transfers."""
    if df.empty:
        return df
    return df[df["Transaction Type"].isin(["Deposit", "Withdrawal", "Transfer In", "Transfer Out"])].copy()


def get_income(df: pd.DataFrame) -> pd.DataFrame:
    """Dividends, interest, bonuses/cashback, fee reimbursements."""
    if df.empty:
        return df
    return df[df["Transaction Type"].isin(
        ["Dividend", "Interest", "Bonus / Cashback", "Fee Reimbursement", "Interest Charged"]
    )].copy()


def compute_positions(sec_txns: pd.DataFrame) -> pd.DataFrame:
    """
    Current holdings per (Symbol, Account) using the average-cost (ACB) method.
    Sells / transfers-out remove cost proportionally.

    Returns columns: Symbol, Account, Account Type, Currency, Shares,
                     Total Cost (CAD), avg_cost (CAD/share)
    """
    cols = ["Symbol", "Account", "Account Type", "Currency", "Shares", "Total Cost", "avg_cost"]
    if sec_txns is None or sec_txns.empty:
        return pd.DataFrame(columns=cols)

    rows = []
    for (sym, acct), g in sec_txns.sort_values("Date").groupby(["Symbol", "Account"], sort=False):
        shares = cost = 0.0
        for _, r in g.iterrows():
            q = float(r["Shares"] or 0)
            if q >= 0:
                shares += q
                cost += float(r["Total Cost"] or 0)
            else:
                if shares > 0:
                    cost -= cost * min(abs(q) / shares, 1.0)
                shares += q
        if shares > 1e-6:
            rows.append({
                "Symbol": sym, "Account": acct,
                "Account Type": g["Account Type"].iloc[-1],
                "Currency": g["Currency"].iloc[-1],
                "Shares": shares, "Total Cost": cost,
                "avg_cost": cost / shares,
            })
    return pd.DataFrame(rows, columns=cols)


def cash_balances(df: pd.DataFrame) -> pd.DataFrame:
    """
    Cash per account/currency = running sum of net_cash_amount, excluding
    share transfers (their net_cash_amount is book value, not cash).
    Negative balances (e.g. line of credit) are debt.
    """
    if df.empty:
        return pd.DataFrame(columns=["Account", "Account Type", "Currency", "Cash", "Cash CAD"])
    cash = df[df["activity_type"] != "SecurityTransfer"]
    out = (cash.groupby(["Account", "Account Type", "Currency"], as_index=False)
               .agg(Cash=("Amount", "sum")))
    out["Cash"] = out["Cash"].round(2)
    return out


def portfolio_summary(df: pd.DataFrame) -> dict:
    """Lightweight stats for the dashboard (no network calls)."""
    if df is None or df.empty:
        return {}
    sec = get_security_transactions(df)
    pos = compute_positions(sec)
    divs = get_dividends(df)
    contribs = get_contributions(df)
    cash = cash_balances(df)
    cash_cad = float(cash.loc[cash["Currency"] == "CAD", "Cash"].sum())
    return {
        "total_invested":      float(pos["Total Cost"].sum()),       # ACB of current holdings
        "num_holdings":        int(pos["Symbol"].nunique()),
        "num_trades":          int((sec["Transaction Type"].isin(["Buy", "Sell"])).sum()),
        "num_dividends":       len(divs),
        "total_dividends":     float(divs["Amount CAD"].sum()),
        "total_contributions": float(contribs.loc[contribs["Transaction Type"] == "Deposit", "Amount CAD"].sum()),
        "net_contributions":   float(contribs.loc[contribs["Transaction Type"].isin(["Deposit", "Withdrawal"]), "Amount CAD"].sum()),
        "cash_cad":            cash_cad,
        "accounts":            sorted(df["Account"].dropna().unique().tolist()),
        "latest_date":         df["Date"].max(),
        "positions":           pos,
        "cash":                cash,
    }
