"""
utils/normalizer.py  —  on-device edition

finance_app.py imports this module, but it wasn't in the v7 project files, so
this is a compatible rewrite. It tidies transaction descriptions for display:
collapses extra spaces and, if data/subcategory_normalization.csv exists,
swaps whole descriptions using that file's first two columns
(original text → cleaned text, matched ignoring case).
Categorizing does not depend on it (utils/rules_engine.py matches on the
raw description).
"""

from __future__ import annotations

import os

import pandas as pd

from config import PATHS


def load_normalization_dict(path: str | None = None) -> dict[str, str]:
    path = path or PATHS.get("normalization", "data/subcategory_normalization.csv")
    if not os.path.exists(path):
        return {}
    try:
        df = pd.read_csv(path, dtype=str).fillna("")
    except Exception:
        return {}
    if df.shape[1] < 2:
        return {}
    src, dst = df.columns[0], df.columns[1]
    return {
        " ".join(str(k).split()).lower(): str(v).strip()
        for k, v in zip(df[src], df[dst])
        if str(k).strip() and str(v).strip()
    }


def normalize_series(series: pd.Series, norm_dict: dict[str, str] | None = None) -> pd.Series:
    cleaned = series.fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    if not norm_dict:
        return cleaned
    keys = cleaned.str.lower()
    return keys.map(norm_dict).fillna(cleaned)
