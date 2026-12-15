"""
parsers/parser_framework.py
CSV transaction parsers for each supported bank/institution format.

v7.0:
  - Wealthsimple / Wealthsimple Visa parsers removed. Wealthsimple data now
    comes from the raw exports in data/wealthsimple/ via
    utils/wealthsimple_loader.py.
  - parse_historical keeps the source 'account' column when present so
    overlapping Wealthsimple history can be trimmed in finance_app.py.
"""

from __future__ import annotations

import pandas as pd
from io import StringIO


# ─── Individual Parsers ───────────────────────────────────────────────────────

def parse_rbc(file) -> pd.DataFrame:
    """Parse RBC CSV format — handles both Mastercard and Chequing exports."""
    df = pd.read_csv(file)

    if "USD$" in df.columns:          # Mastercard format
        df = df.rename(columns={
            "Transaction Date": "date",
            "Description 1": "description",
            "CAD$": "amount",
        })
    elif "Description" in df.columns:  # Chequing format
        df = df.rename(columns={
            "Transaction Date": "date",
            "Description": "description",
            "CAD$": "amount",
        })
    else:
        raise ValueError("Unrecognized RBC format — missing expected columns")

    df = df[["date", "description", "amount"]]
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df


def parse_historical(file) -> pd.DataFrame:
    """
    Generic/historical CSV parser with flexible column detection.
    Tries common column name patterns for date, amount, and description.
    """
    try:
        content = file.read().decode("utf-8", errors="replace")
    except Exception:
        file.seek(0)
        content = file.read().decode("latin1", errors="replace")

    file.seek(0)
    df = pd.read_csv(StringIO(content))
    df.columns = [c.lower().strip() for c in df.columns]
    lower_cols = list(df.columns)

    column_map: dict[str, str] = {}

    date_patterns = ["transaction date", "date", "trans date", "transaction_date"]
    for p in date_patterns:
        if p in lower_cols:
            column_map[p] = "date"
            break

    amount_patterns = ["amount", "cad$", "usd$", "value", "transaction amount"]
    for p in amount_patterns:
        if p in lower_cols:
            column_map[p] = "amount"
            break

    desc_patterns = ["description", "memo", "details", "transaction details", "description 1"]
    for p in desc_patterns:
        if p in lower_cols:
            column_map[p] = "description"
            break

    if "account" in lower_cols:
        column_map["account"] = "account"

    df = df.rename(columns=column_map)

    required = {"date", "description", "amount"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(
            f"Missing required columns: {missing}. Available columns: {list(df.columns)}"
        )

    keep = ["date", "description", "amount"] + (["account"] if "account" in df.columns else [])
    df = df[keep]
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], errors="coerce", format="mixed")
    df = df.dropna(subset=["date", "description"])
    return df


# ─── Dispatch ─────────────────────────────────────────────────────────────────

def parse_transaction_file(file, parser_name: str) -> pd.DataFrame:
    """
    Dispatch to the appropriate parser.

    Wealthsimple files are NOT handled here in v7 — see utils/wealthsimple_loader.py.
    """
    parsers = {
        "rbc":              parse_rbc,
        "historical":       parse_historical,
    }

    if parser_name not in parsers:
        raise ValueError(
            f"Unknown parser: '{parser_name}'. "
            f"Available parsers: {', '.join(parsers.keys())}"
        )

    return parsers[parser_name](file)
