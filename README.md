# Finance Tracker (on-device edition)

Your v7 Streamlit finance app, running entirely inside the browser on your
phone or computer. There is no server: Python runs on the device (Pyodide via
stlite), and your data is saved in that browser's own storage. Only the app's
code is ever published. Your CSV files are never uploaded anywhere.

## Try it on your computer first

1. Open a terminal in this folder (`finance_app_ondevice`).
2. Run: `python -m http.server 8000`
3. Open http://localhost:8000 in Chrome, Edge or Safari.
4. The first start downloads the app engine (about 40 MB) and takes a minute.

## Move your data in

1. On your computer, zip your current `v7/data` folder.
2. In the app, open **Backup**, go to **2. Restore a backup**, pick the zip
   and tap **Restore**. The app reads only the files inside `data/`.

This includes your `category_rules.csv`, `clean_subcategory_mapping.csv` and
the `archive/` files. They are personal, so they are not part of the published
app and only arrive with your restore.

Each device keeps its own copy. To move data between phone and computer,
download a backup zip on one (**Backup → 1. Download a backup**) and restore it on
the other.

## Prices

Prices update by themselves from Alpha Vantage once you save a free key:

1. Get a free key at https://www.alphavantage.co/support/#api-key.
2. In the app, open **Prices → Alpha Vantage key**, paste it and tap **Save key**.
   The key is saved only on that device (and inside your backup zip, so keep
   the zip private). Never paste it into a chat or into this repository.
3. Leave **Update prices automatically** on. Each symbol is looked up about
   once a day when a page needs it, or tap **Update prices now**.

The free plan allows 25 lookups a day. A new symbol uses two (daily and
monthly), after that one a day. The last 100 days use daily closes; older
history uses month-end closes. Prices are plain closes, not adjusted for
dividends. Toronto symbols like `XEQT.TO` and exchange rates like `USDCAD=X`
work as written. You can still type prices or paste `Date,Symbol,Close` lines
on the same page.

### Symbols Alpha Vantage doesn't carry (XGRO.TO, VSP.TO)

A nightly GitHub job (`.github/workflows/prices.yml`) fetches daily closes from
Yahoo Finance for the symbols listed in `prices/symbols.txt` and saves them to
`prices/nightly.csv` on this site. The app downloads that file, so these
symbols need no key and no lookups. It runs weeknights at 22:30 UTC; to run it
now, open the repo's **Actions** tab → **Nightly prices** → **Run workflow**.
To add a symbol, edit `prices/symbols.txt` on GitHub. Everything in this repo
is public, so the symbol names (never your amounts) are visible.

**Backup source:** an optional EODHD key (Prices → EODHD key) prices any symbol
that neither of the above can. Free plan: 20 lookups a day, one year of history.

## Put it online for free (GitHub Pages)

1. Create a new **public** repository on GitHub (Pages is free for public repos).
2. Upload everything in this folder. The `.gitignore` keeps any `data/`,
   `.csv` and `.zip` files out.
3. In the repository: **Settings → Pages → Build and deployment → Deploy from
   a branch**, branch `main`, folder `/ (root)`, then **Save**.
4. After a minute the app is at `https://<your-username>.github.io/<repo-name>/`.

The code is public. Your data is not in it.

## Add it to your home screen

- **iPhone (Safari):** open the link, tap **Share → Add to Home Screen**.
- **Android (Chrome):** open the link in the Chrome app itself (not inside
  another app), tap Chrome's **⋮ → Install**, then **Create shortcut**, then
  **Add to Home screen**.
- **Computer (Chrome/Edge):** click the install icon in the address bar.

## Good to know

- Clearing the browser's site data deletes the app's data on that device.
  Download a backup now and then.
- On iPhone, Safari may clear storage for sites not used for a few weeks.
  Adding the app to the home screen avoids this.
- The app engine and the plotly package are downloaded from public CDNs
  (jsDelivr, PyPI). They only send code to you; your data never leaves.

## Updating the app's code

If you add or rename a `.py` file under `app/`, run
`python tools/make_index.py` so `index.html` lists it.

## What changed from v7

- `yfinance` is replaced by `app/yfinance.py`, which reads saved prices and
  fetches new ones from Alpha Vantage (`app/utils/live_prices.py`). Company info, holdings and dividend history in the
  Asset Deep Dive are empty.
- New pages: **Prices** and **Backup**.
- `utils/normalizer.py` was missing from v7 and was rewritten.
- Two small crash fixes: Budget with no expenses yet, and the Wealthsimple
  benchmark chart with too few prices.
