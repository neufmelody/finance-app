"""Fetch daily closes for the symbols in prices/symbols.txt into prices/nightly.csv.

Run by .github/workflows/prices.yml every weeknight. Only public market prices
go into the file; nothing about your holdings.
"""
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "prices" / "symbols.txt"
OUT = ROOT / "prices" / "nightly.csv"
START = "2015-01-01"


def main() -> int:
    symbols = [ln.strip().upper() for ln in SYMBOLS.read_text().splitlines()
               if ln.strip() and not ln.strip().startswith("#")]
    frames, failed = [], []
    for sym in symbols:
        try:
            hist = yf.Ticker(sym).history(start=START, auto_adjust=False)
        except Exception as e:  # keep going with the others
            print(f"{sym}: {e}")
            hist = pd.DataFrame()
        if hist.empty or "Close" not in hist:
            failed.append(sym)
            continue
        frames.append(pd.DataFrame({
            "Date": hist.index.tz_localize(None).strftime("%Y-%m-%d"),
            "Symbol": sym,
            "Close": hist["Close"].round(4).values,
        }))
    if not frames:
        print("No prices fetched; keeping the old file.")
        return 1
    new = pd.concat(frames, ignore_index=True)
    if OUT.exists() and failed:  # keep yesterday's rows for any symbol that failed today
        old = pd.read_csv(OUT)
        new = pd.concat([old[old["Symbol"].isin(failed)], new], ignore_index=True)
    new = new.dropna().drop_duplicates(["Date", "Symbol"]).sort_values(["Symbol", "Date"])
    new.to_csv(OUT, index=False)
    print(f"Saved {len(new)} rows for {new['Symbol'].nunique()} symbols. Failed: {failed or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
