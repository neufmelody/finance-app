"""Regenerate index.html's file list after adding or removing app files.

Run from the finance_app_ondevice folder:  python tools/make_index.py
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")

files = []
for dirpath, _dirs, names in os.walk(APP):
    if "__pycache__" in dirpath or os.sep + "data" in dirpath[len(APP):]:
        continue
    for n in sorted(names):
        if n.endswith(".py"):
            rel = os.path.relpath(os.path.join(dirpath, n), APP).replace(os.sep, "/")
            files.append(rel)
files.sort(key=lambda p: (p.count("/"), p))

block = "const APP_FILES = " + json.dumps(files, indent=2) + ";"
path = os.path.join(ROOT, "index.html")
html = open(path, encoding="utf-8").read()
html = re.sub(r"const APP_FILES = \[.*?\];", lambda _m: block, html, flags=re.S)
open(path, "w", encoding="utf-8").write(html)
print(f"index.html lists {len(files)} files")
