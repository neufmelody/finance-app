"""
config.py
Single source of truth for all constants, file paths, and app settings.
All modules and pages should import from here — never hardcode paths inline.
"""

import os
from typing import Literal

# ─── Base Paths ───────────────────────────────────────────────────────────────
# All paths are relative to the project root (where finance_app.py lives).
# Use os.path.join or these constants everywhere; never hardcode strings.

PATHS = {
    "upload_dir":               "data/uploaded",
    "net_worth":                "data/net_worth.csv",
    "budget":                   "data/budget_config.csv",
    "goals":                    "data/goals.csv",
    "normalization":            "data/subcategory_normalization.csv",
    "mapping":                  "data/clean_subcategory_mapping.csv",   # legacy (v6); source for migration only
    "category_rules":           "data/category_rules.csv",
    "category_overrides":       "data/category_overrides.csv",
    # v7.0: ALL Wealthsimple data comes from raw exports dropped in this folder
    # (activities-export-*.csv, chequing-activities-*.csv,
    #  credit-card-activities-*.csv). Detected by header; see utils/wealthsimple_loader.py.
    "wealthsimple_dir":         "data/wealthsimple",
    # Closed accounts: read only by pages/Archive.py, never by current-status code
    "archive_dir":              "data/archive",
    "sob_stocks":               "data/sob_stocks.csv",
    "sob_prices":               "data/sob_historical_prices.csv",
    "rrsp":                     "data/rrsp_activity.csv",
    "dpsp":                     "data/dpsp_activity.csv",
    # On-device edition: prices you enter by hand (replaces live yfinance)
    "prices":                   "data/prices.csv",
}

# On-device edition: make sure the data folders exist (the data folder lives in
# the browser's own storage on this device).
for _d in ("data", "data/uploaded", "data/wealthsimple", "data/archive"):
    os.makedirs(_d, exist_ok=True)

# ─── Parser Registry ──────────────────────────────────────────────────────────
# Order matters: parsers are tried in sequence until one succeeds.
# v7.0: Wealthsimple parsers removed — Wealthsimple data is loaded from
# PATHS["wealthsimple_dir"] by utils/wealthsimple_loader.py, not data/uploaded.
PARSERS = ["rbc", "historical"]

# ─── App Configuration ────────────────────────────────────────────────────────
# PAGE_LAYOUT is typed as a Literal so st.set_page_config(layout=...) type-checks
# (a plain dict value is inferred as str → Pylance reportArgumentType).
PAGE_LAYOUT: Literal["centered", "wide"] = "wide"

APP_CONFIG = {
    "page_title": "Finance Tracker",
    "layout": PAGE_LAYOUT,
    "page_icon": "💰",
}

# ─── UI Filter Options ────────────────────────────────────────────────────────
TIME_PERIODS = ["Custom Range", "This Month", "Last Month", "This Year", "All Time"]
ANALYSIS_PERIODS = ["Last 3 Months", "Last 6 Months", "Last 12 Months", "Year to Date"]
VIEW_TYPES = ["Daily", "Weekly", "Monthly"]
COMPARE_OPTIONS = ["Previous Period", "Same Period Last Year"]

# ─── Investment Constants ─────────────────────────────────────────────────────
# Historical rows from data/uploaded/historical_transactions.csv whose Account
# starts with one of these prefixes are dropped from the date the Wealthsimple
# chequing export begins (prevents double counting the overlap).
WS_HISTORICAL_ACCOUNT_PREFIXES = ["wealthsimple cash"]

# ─── Archived (closed) accounts ───────────────────────────────────────────────
# Data under each "dir" is shown read-only on pages/Archive.py and is excluded
# from every current figure (net worth, totals, dashboards).
ARCHIVED_ACCOUNTS = {
    "tdi": {
        "label":  "TDI Investments (TD Direct Investing)",
        "closed": "2025-08-23",
        "note":   "Sold TDB900C/TDB902C; VCN & VSP transferred in-kind to Wealthsimple RRSP",
        "dir":    "data/archive/tdi",
    },
}

# ─── Goals Config ─────────────────────────────────────────────────────────────
GOAL_CATEGORIES = ["Savings", "Investment", "Debt Payoff", "Other"]
