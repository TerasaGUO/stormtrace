#!/usr/bin/env python3
"""Write the BI extracts as CSV from a running stack.

    python3 tools/make_bi_csv.py                       # http://localhost:52773/stormtrace
    python3 tools/make_bi_csv.py --base http://host/x

Each CSV is one table a BI tool can drop straight onto a sheet; see bi/README.md for the
chart recipes. The data is the same run the dashboard and the receipt describe.
"""
import argparse
import csv
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "bi"
ASOF = "2026-12-11"

TABLES = ["baskets", "holds", "bottlenecks", "policy", "kpis"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:52773/stormtrace")
    args = ap.parse_args()

    url = f"{args.base}/bi?asOf={ASOF}"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))

    OUT.mkdir(exist_ok=True)
    for name in TABLES:
        rows = data[name]
        path = OUT / f"{name}.csv"
        # utf-8-sig so Excel opens the product names correctly; Tableau reads it too.
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"{path.relative_to(ROOT)}  {len(rows)} rows")

    meta = {"asOf": data["asOf"], "ruleVersion": data["ruleVersion"], "event": data["event"]}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print("bi/meta.json  written")


if __name__ == "__main__":
    main()
