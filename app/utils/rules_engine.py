"""
utils/rules_engine.py  —  Version 7.0
Rule-based transaction categorisation (replaces the flat
clean_subcategory_mapping.csv lookup).

Resolution order for every transaction (first hit wins):
  1. Override   data/category_overrides.csv — one specific transaction
                (date + amount + description), for one-offs.
  2. Rules      data/category_rules.csv — highest priority first, then the most
                specific (exact > regex > contains), then the longest pattern.
                Optional filters: account (regex), amount sign, amount range.
  3. Wealthsimple credit-card category (negative amounts only).
  4. Unmapped   — a fuzzy-match *suggestion* is attached for the review queue
                but never applied automatically.

match_type values:
  override | exact | rule | partial (rule flagged review=yes) |
  wealthsimple | none
Rows with partial / wealthsimple / none are listed for review on Transactions.
"""

from __future__ import annotations

import difflib
import os
import re

import numpy as np
import pandas as pd

from config import PATHS

RULE_COLUMNS = [
    "rule_id", "priority", "match_type", "field", "pattern",
    "account", "amount_sign", "amount_min", "amount_max",
    "subcategory", "category", "category_type", "review", "notes",
]
OVERRIDE_COLUMNS = ["date", "amount", "description", "subcategory", "category", "category_type", "notes"]
VALID_CATEGORY_TYPES = ["Income", "Expense", "Non-budget", "Investments"]
# Categories whose category_type is fixed. Enforced when rules/overrides are
# saved (validation error) and when transactions are categorised.
LOCKED_CATEGORY_TYPES = {"Loans": "Expense"}
MATCH_TYPES = ["exact", "contains", "regex"]
FIELDS = ["description", "payee", "account"]

_SPECIFICITY = {"exact": 3, "regex": 2, "contains": 1}
_REVIEW_TYPES = ["partial", "wealthsimple", "none"]


def _norm(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.lower()


def _norm1(x) -> str:
    return re.sub(r"\s+", " ", str(x if x is not None and x == x else "")).strip().lower()


# ─── Load / save ──────────────────────────────────────────────────────────────

def load_rules(path: str | None = None) -> pd.DataFrame:
    path = path or PATHS["category_rules"]
    if not os.path.exists(path):
        return pd.DataFrame(columns=RULE_COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for c in RULE_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    df = df[RULE_COLUMNS].copy()
    for c in ["subcategory", "category", "category_type", "pattern", "match_type", "field"]:
        df[c] = df[c].astype(str).str.strip()
    df["match_type"] = df["match_type"].str.lower().replace("", "exact")
    df["field"] = df["field"].str.lower().replace("", "description")
    df["priority"] = pd.to_numeric(df["priority"], errors="coerce").fillna(50)
    for c in ["amount_min", "amount_max"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["review"] = df["review"].str.lower().isin(["yes", "y", "true", "1"])
    return df


def save_rules(df: pd.DataFrame, path: str | None = None) -> None:
    path = path or PATHS["category_rules"]
    out = df.copy()
    for c in RULE_COLUMNS:
        if c not in out.columns:
            out[c] = ""
    out["review"] = out["review"].map(lambda v: "yes" if v in (True, "yes", "y", "true", "1") else "")
    missing = out["rule_id"].astype(str).str.strip().isin(["", "nan"])
    if missing.any():
        existing = pd.to_numeric(out.loc[~missing, "rule_id"].astype(str).str.lstrip("R"), errors="coerce")
        start = int(existing.max()) + 1 if existing.notna().any() else 1
        out.loc[missing, "rule_id"] = [f"R{n:04d}" for n in range(start, start + int(missing.sum()))]
    out[RULE_COLUMNS].to_csv(path, index=False)


def add_rule(pattern: str, subcategory: str, category: str, category_type: str,
             match_type: str = "exact", field: str = "description", priority: int = 100,
             account: str = "", notes: str = "", path: str | None = None) -> None:
    rules = load_rules(path)
    new = pd.DataFrame([{
        "rule_id": "", "priority": priority, "match_type": match_type, "field": field,
        "pattern": pattern.strip(), "account": account, "amount_sign": "",
        "amount_min": np.nan, "amount_max": np.nan, "subcategory": subcategory,
        "category": category, "category_type": category_type.strip(), "review": False,
        "notes": notes,
    }])
    # replace an identical pattern rule rather than stacking duplicates
    same = (rules["pattern"].str.lower() == pattern.strip().lower()) & \
           (rules["match_type"] == match_type) & (rules["field"] == field)
    save_rules(pd.concat([rules[~same], new], ignore_index=True), path)


def load_overrides(path: str | None = None) -> pd.DataFrame:
    path = path or PATHS["category_overrides"]
    if not os.path.exists(path):
        return pd.DataFrame(columns=OVERRIDE_COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for c in OVERRIDE_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    return df[OVERRIDE_COLUMNS]


def add_override(date, amount, description, subcategory, category, category_type,
                 notes: str = "", path: str | None = None) -> None:
    path = path or PATHS["category_overrides"]
    ov = load_overrides(path)
    key = _override_key(pd.Series([str(pd.Timestamp(date).date())]),
                        pd.Series([amount]), pd.Series([description])).iloc[0]
    ov = ov[_override_key(ov["date"], ov["amount"], ov["description"]) != key]
    new = pd.DataFrame([{
        "date": str(pd.Timestamp(date).date()), "amount": f"{float(amount):.2f}",
        "description": description, "subcategory": subcategory, "category": category,
        "category_type": category_type.strip(), "notes": notes,
    }])
    pd.concat([ov, new], ignore_index=True).to_csv(path, index=False)


def _override_key(date: pd.Series, amount: pd.Series, desc: pd.Series) -> pd.Series:
    d = pd.to_datetime(date, errors="coerce", format="mixed").dt.strftime("%Y-%m-%d").fillna("")
    a = pd.to_numeric(amount, errors="coerce").round(2).map(lambda v: f"{v:.2f}" if v == v else "")
    return d.astype(str) + "|" + a.astype(str).set_axis(d.index) + "|" + _norm(desc).astype(str).set_axis(d.index)


# ─── Matching ─────────────────────────────────────────────────────────────────

def _ordered(rules: pd.DataFrame) -> pd.DataFrame:
    if rules.empty:
        return rules
    r = rules.copy()
    r["_spec"] = r["match_type"].map(_SPECIFICITY).fillna(0)
    r["_len"] = r["pattern"].str.len()
    return r.sort_values(["priority", "_spec", "_len"], ascending=False, kind="stable")


def rule_mask(rule, frame: pd.DataFrame, cache: dict | None = None) -> pd.Series:
    """Boolean mask of rows in `frame` matched by one rule (row of rules df)."""
    cache = cache if cache is not None else {}
    field = rule["field"] if rule["field"] in frame.columns else "description"
    if field not in cache:
        cache[field] = _norm(frame[field]) if field in frame.columns else pd.Series("", index=frame.index)
    text = cache[field]
    pat = rule["pattern"]
    mt = rule["match_type"]
    if not pat:
        return pd.Series(False, index=frame.index)
    if mt == "exact":
        m = text == _norm1(pat)
    elif mt == "contains":
        m = text.str.contains(_norm1(pat), regex=False)
    else:
        try:
            m = text.str.contains(pat, flags=re.IGNORECASE, regex=True, na=False)
        except re.error:
            return pd.Series(False, index=frame.index)
    acct = str(rule.get("account", "") or "").strip()
    if acct:
        if "_acct" not in cache:
            cache["_acct"] = frame["account"].fillna("").astype(str) if "account" in frame.columns \
                else pd.Series("", index=frame.index)
        m &= cache["_acct"].str.contains(acct, case=False, regex=True, na=False)
    amt = pd.to_numeric(frame["amount"], errors="coerce")
    sign = str(rule.get("amount_sign", "") or "").strip()
    if sign in ("+", "positive"):
        m &= amt > 0
    elif sign in ("-", "negative"):
        m &= amt < 0
    if pd.notna(rule.get("amount_min")):
        m &= amt.abs() >= float(rule["amount_min"])
    if pd.notna(rule.get("amount_max")):
        m &= amt.abs() <= float(rule["amount_max"])
    return m.fillna(False)


def _suggest(descs: pd.Series, rules: pd.DataFrame, cutoff: float = 0.82) -> pd.DataFrame:
    """Closest exact-rule pattern for each unmapped description (difflib)."""
    ex = rules[(rules["match_type"] == "exact") & (rules["field"] == "description")]
    lookup = {}
    for _, r in ex.iterrows():
        lookup.setdefault(_norm1(r["pattern"]), r)
    keys = list(lookup)
    rows = []
    for d in descs:
        hit = difflib.get_close_matches(_norm1(d), keys, n=1, cutoff=cutoff) if keys else []
        if hit:
            r = lookup[hit[0]]
            rows.append((r["subcategory"], r["category"], r["category_type"], r["pattern"]))
        else:
            rows.append(("", "", "", ""))
    return pd.DataFrame(rows, columns=["suggested_subcategory", "suggested_category",
                                       "suggested_category_type", "suggested_from"], index=descs.index)


def categorize(df: pd.DataFrame, rules: pd.DataFrame | None = None,
               overrides: pd.DataFrame | None = None, suggest: bool = True) -> pd.DataFrame:
    """Add subcategory, category, category_type, match_type, rule_id (+ suggested_*)."""
    df = df.copy().reset_index(drop=True)
    rules = load_rules() if rules is None else rules
    overrides = load_overrides() if overrides is None else overrides

    n = len(df)
    sub = np.full(n, "", dtype=object)
    cat = np.full(n, "", dtype=object)
    typ = np.full(n, "", dtype=object)
    mtype = np.full(n, "none", dtype=object)
    rid = np.full(n, "", dtype=object)
    done = np.zeros(n, dtype=bool)

    # 1. overrides
    if not overrides.empty:
        ov = overrides.assign(_k=_override_key(overrides["date"], overrides["amount"], overrides["description"]))
        ov = ov.drop_duplicates("_k", keep="last").set_index("_k")
        keys = _override_key(df["date"], df["amount"], df["description"]).to_numpy(dtype=str)
        hit = np.isin(keys, ov.index.to_numpy(dtype=str))
        if hit.any():
            m = ov.loc[list(keys[hit])]
            sub[hit], cat[hit], typ[hit] = m["subcategory"].values, m["category"].values, m["category_type"].values
            mtype[hit], rid[hit], done[hit] = "override", "override", True

    # 2. rules
    cache: dict = {}
    for _, r in _ordered(rules).iterrows():
        if done.all():
            break
        m = rule_mask(r, df, cache).to_numpy(dtype=bool) & ~done
        if not m.any():
            continue
        sub[m], cat[m], typ[m] = r["subcategory"], r["category"], r["category_type"].strip()
        mtype[m] = "partial" if r["review"] else ("exact" if r["match_type"] == "exact" else "rule")
        rid[m] = r["rule_id"]
        done |= m

    # 3. Wealthsimple credit-card category
    if "ws_category" in df.columns:
        ws = (~done) & (df["ws_category"].fillna("").astype(str).to_numpy() != "") & \
             (pd.to_numeric(df["amount"], errors="coerce").to_numpy(dtype=float) < 0)
        sub[ws] = cat[ws] = df.loc[ws, "ws_category"].values
        typ[ws], mtype[ws], rid[ws] = "Expense", "wealthsimple", "wealthsimple"
        done |= ws

    for c_name, c_type in LOCKED_CATEGORY_TYPES.items():
        locked = np.char.lower(cat.astype(str)) == c_name.lower()
        typ[locked] = c_type
    df["subcategory"], df["category"], df["category_type"] = sub, cat, typ
    df["match_type"], df["rule_id"] = mtype, rid

    # 4. suggestions for unmapped rows (never applied)
    for c in ["suggested_subcategory", "suggested_category", "suggested_category_type", "suggested_from"]:
        df[c] = ""
    if suggest and (~done).any():
        um = df.index[~done]
        uniq = df.loc[um, "description"].drop_duplicates()
        sug = _suggest(uniq, rules)
        sug.index = uniq.values
        s = sug.reindex(df.loc[um, "description"].values)
        for c in sug.columns:
            df.loc[um, c] = s[c].fillna("").values
    return df


# ─── Validation ───────────────────────────────────────────────────────────────

def validate_rules(rules: pd.DataFrame) -> list[str]:
    issues = []
    for _, r in rules.iterrows():
        rid = str(r["rule_id"]) if str(r["rule_id"]) not in ("", "nan", "None") else "(new rule)"
        if r["match_type"] not in MATCH_TYPES:
            issues.append(f"{rid}: match_type '{r['match_type']}' must be one of {MATCH_TYPES}")
        if r["field"] not in FIELDS:
            issues.append(f"{rid}: field '{r['field']}' must be one of {FIELDS}")
        if r["category_type"] not in VALID_CATEGORY_TYPES:
            issues.append(f"{rid}: category_type '{r['category_type']}' not in {VALID_CATEGORY_TYPES}")
        lock = LOCKED_CATEGORY_TYPES.get(str(r["category"]).strip())
        if lock and r["category_type"] != lock:
            issues.append(f"{rid}: category '{r['category']}' must have category_type '{lock}'")
        if not r["pattern"]:
            issues.append(f"{rid}: empty pattern")
        if r["match_type"] == "regex":
            try:
                re.compile(r["pattern"])
            except re.error as e:
                issues.append(f"{rid}: invalid regex '{r['pattern']}' ({e})")
    return issues


def review_queue(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["match_type"].isin(_REVIEW_TYPES)].copy()
