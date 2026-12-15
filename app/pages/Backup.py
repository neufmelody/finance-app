"""
pages/Backup.py  —  on-device edition (new page)

Your data lives only in this browser on this device (no server, no cloud).
This page is how you get files in, take a backup out, and move everything
between your phone and your computer.
"""

from __future__ import annotations

import io
import os
import posixpath
import zipfile
from datetime import datetime

import pandas as pd
import streamlit as st

DATA = "data"

st.header("🔄 Backup & Move Data")
st.caption(
    "Everything you load is stored only in this browser on this device. "
    "To move it to another device, download a backup here and restore it there. "
    "Clearing this site's data in your browser settings erases it, so keep a recent backup."
)


def _all_files() -> list[str]:
    out = []
    for root, _dirs, files in os.walk(DATA):
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), DATA).replace(os.sep, "/"))
    return sorted(out)


def _safe_rel(name: str) -> str | None:
    """Keep only plain relative paths inside data/ (no .., no absolute paths)."""
    name = name.replace("\\", "/").lstrip("/")
    if name.startswith("data/"):
        name = name[len("data/"):]
    norm = posixpath.normpath(name)
    if norm in ("", ".") or norm.startswith("..") or "/../" in f"/{norm}/":
        return None
    return norm


def _after_change() -> None:
    st.cache_data.clear()
    for k in ("df", "investment_activities"):
        st.session_state.pop(k, None)


# ── 1. Back up ────────────────────────────────────────────────────────────────
st.subheader("1. Download a backup")
files = _all_files()
if not files:
    st.info("Nothing stored on this device yet.")
else:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            z.write(os.path.join(DATA, rel), arcname=f"data/{rel}")
    st.download_button(
        f"⬇️ Download backup ({len(files)} files)",
        data=buf.getvalue(),
        file_name=f"finance-backup-{datetime.now():%Y-%m-%d}.zip",
        mime="application/zip",
        type="primary",
    )

# ── 2. Restore ────────────────────────────────────────────────────────────────
st.subheader("2. Restore a backup")
st.caption("Use a backup zip from this app, or a zip of the `data` folder from your computer's copy of the app.")
zf = st.file_uploader("Backup zip", type="zip", key="restore_zip")
replace_all = st.checkbox("Remove files on this device that aren't in the backup", value=False)
if zf is not None and st.button("Restore", type="primary"):
    try:
        with zipfile.ZipFile(io.BytesIO(zf.getvalue())) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            # If the zip holds a data/ folder (for example a zip of the whole app
            # folder), take only what's inside data/ and drop everything else.
            def _in_data(n: str) -> str | None:
                p = "/" + n.replace("\\", "/")
                i = p.rfind("/data/")
                return p[i + len("/data/"):] if i >= 0 else None

            has_data_dir = any(_in_data(n) for n in names)
            plan = []
            for n in names:
                p = _in_data(n) if has_data_dir else n
                rel = _safe_rel(p) if p else None
                if rel and not any(part.startswith(".") or part == "__MACOSX"
                                   for part in rel.split("/")):
                    plan.append((n, rel))
            if not plan:
                st.error("That zip has no files to restore.")
            else:
                if replace_all:
                    keep = {rel for _, rel in plan}
                    for rel in _all_files():
                        if rel not in keep:
                            os.remove(os.path.join(DATA, rel))
                for n, rel in plan:
                    dest = os.path.join(DATA, rel)
                    os.makedirs(os.path.dirname(dest) or DATA, exist_ok=True)
                    with open(dest, "wb") as f:
                        f.write(z.read(n))
                _after_change()
                st.success(f"Restored {len(plan)} files. Open the dashboard to see them.")
    except zipfile.BadZipFile:
        st.error("That file isn't a zip.")

# ── 3. Add single files ───────────────────────────────────────────────────────
st.subheader("3. Add individual files")
st.caption(
    "Wealthsimple exports and RBC/other transaction CSVs can also go in from the dashboard's sidebar. "
    "Use this for the other files the app reads, such as `net_worth.csv`, `budget_config.csv`, "
    "`goals.csv`, `category_rules.csv`, `rrsp_activity.csv`, `dpsp_activity.csv`, `sob_stocks.csv` "
    "or `rbc_tfsa_account_summary.csv`."
)
folders = {
    "data (main folder)": "",
    "data/uploaded (bank transaction CSVs)": "uploaded",
    "data/wealthsimple (Wealthsimple exports)": "wealthsimple",
    "data/archive/tdi (closed TD account)": "archive/tdi",
}
target = st.selectbox("Save into", list(folders))
ups = st.file_uploader("Files", type=["csv", "md", "txt"], accept_multiple_files=True, key="single_files")
if ups and st.button("Save files"):
    sub = folders[target]
    for u in ups:
        rel = _safe_rel(posixpath.join(sub, os.path.basename(u.name)))
        if not rel:
            continue
        dest = os.path.join(DATA, rel)
        os.makedirs(os.path.dirname(dest) or DATA, exist_ok=True)
        with open(dest, "wb") as f:
            f.write(u.getbuffer())
    _after_change()
    st.success(f"Saved {len(ups)} file(s) to {target.split(' ')[0]}.")

# ── 4. What's stored ──────────────────────────────────────────────────────────
st.subheader("4. Files on this device")
files = _all_files()
if files:
    st.dataframe(
        pd.DataFrame({
            "File": files,
            "Size (KB)": [round(os.path.getsize(os.path.join(DATA, f)) / 1024, 1) for f in files],
            "Changed": [datetime.fromtimestamp(os.path.getmtime(os.path.join(DATA, f))).strftime("%Y-%m-%d %H:%M")
                        for f in files],
        }),
        hide_index=True, width="stretch",
    )
    with st.expander("Delete a file"):
        victim = st.selectbox("File", files, key="del_pick")
        if st.button("Delete this file"):
            os.remove(os.path.join(DATA, victim))
            _after_change()
            st.success(f"Deleted {victim}.")
            st.rerun()
else:
    st.info("No files yet.")
