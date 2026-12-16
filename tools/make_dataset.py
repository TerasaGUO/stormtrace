#!/usr/bin/env python3
"""Generate the synthetic side dataset (Technology Bonus: Build Your Own Dataset).

The official snapshot has no warehouse zones and no weather or humidity records at all, so
on that data the whole humidity story is empty. This script produces three reproducible
supplementary files (committed under bonus-dataset/):

  zone_map.csv         16 components -> 7 warehouse zones (candy, cookies, dock, ...)
  sensor_readings.csv  hourly relative humidity 2026-12-04 -> 2026-12-11 (7 zones x 192 h)
  storm_log.csv        one auditable weather event, the source of the receipt's event block

The seed is fixed, so anyone re-running this gets byte-identical files (sha256 of each file
is written into manifest.json).
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "bonus-dataset")

# Category from products.csv -> physical zone (an operational assumption, stated in README)
PART_CATEGORY = {
    "PART001": "Candy", "PART002": "Candy",
    "PART003": "Cookies", "PART004": "Cookies", "PART005": "Cookies", "PART006": "Cookies",
    "PART007": "Chocolate", "PART008": "Chocolate",
    "PART009": "Beverage",
    "PART010": "Nuts", "PART011": "Nuts", "PART012": "Nuts",
    "PART013": "Snacks", "PART014": "Snacks", "PART015": "Snacks",
    "PART016": "Packaging",
}
ZONE = {"Candy": "ZONE-CANDY", "Cookies": "ZONE-COOKIES", "Chocolate": "ZONE-CHOC",
        "Beverage": "ZONE-DRY", "Nuts": "ZONE-NUTS", "Snacks": "ZONE-SNACKS",
        "Packaging": "ZONE-PACK"}
ZONE_NAME = {"ZONE-CANDY": "Candy & confection", "ZONE-COOKIES": "Baked goods",
             "ZONE-CHOC": "Chocolate (cool room)", "ZONE-DRY": "Dry goods",
             "ZONE-NUTS": "Nuts", "ZONE-SNACKS": "Snacks", "ZONE-PACK": "Packaging & dock"}
BASE_RH = {"ZONE-COOKIES": 61, "ZONE-CANDY": 58, "ZONE-CHOC": 52, "ZONE-DRY": 55,
           "ZONE-NUTS": 57, "ZONE-SNACKS": 58, "ZONE-PACK": 63}


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main():
    os.makedirs(OUT, exist_ok=True)
    manifest = {"generator": "tools/make_dataset.py", "seed": 20261211,
                "note": "synthetic; no weather or zone master data exists in the official snapshot",
                "files": {}}

    # 1) zone mapping
    rows = [[part, cat, ZONE[cat], ZONE_NAME[ZONE[cat]]] for part, cat in sorted(PART_CATEGORY.items())]
    manifest["files"]["zone_map.csv"] = write_csv(
        os.path.join(OUT, "zone_map.csv"),
        ["PartId", "Category", "ZoneId", "ZoneName"], rows)

    # 2) hourly sensor readings, with one damp-air intrusion 12-09 18:00 -> 12-10 06:00
    rng = random.Random(20261211)
    t0 = datetime(2026, 12, 4, 0, 0, 0)
    zones = sorted(ZONE_NAME)
    readings = []
    for h in range(24 * 8):
        ts = t0 + timedelta(hours=h)
        storm = datetime(2026, 12, 9, 18) <= ts < datetime(2026, 12, 10, 6)
        for z in zones:
            rh = BASE_RH[z] + rng.uniform(-3, 3) + 2.2 * ((h % 24) / 24)
            if storm and z in ("ZONE-COOKIES", "ZONE-CANDY"):
                rh += 24 + rng.uniform(-1.5, 2.5)   # peak ~88-90%
            readings.append([ts.strftime("%Y-%m-%d %H:%M:%S"), z,
                             round(min(rh, 91.0), 1), "sensor-01" if z != "ZONE-PACK" else "sensor-02"])
    manifest["files"]["sensor_readings.csv"] = write_csv(
        os.path.join(OUT, "sensor_readings.csv"),
        ["ReadingAt", "ZoneId", "RelativeHumidity", "SensorId"], readings)

    # 3) event log: the auditable source of the receipt's event block
    storm_rows = []
    for z in ("ZONE-COOKIES", "ZONE-CANDY"):
        zs = [r for r in readings if r[1] == z and r[2] >= 80]
        if zs:
            storm_rows.append([z, zs[0][0], zs[-1][0], max(r[2] for r in zs), len(zs),
                               "draft door 3 left open during delivery", "synthetic"])
    manifest["files"]["storm_log.csv"] = write_csv(
        os.path.join(OUT, "storm_log.csv"),
        ["ZoneId", "StartedAt", "EndedAt", "PeakRh", "HoursAbove80", "SuspectedCause", "Source"],
        storm_rows)

    peak = max(r[2] for r in readings)
    manifest["summary"] = {"readings": len(readings), "zones": len(zones),
                           "hours": 24 * 8, "peakRh": peak,
                           "stormHours": max(r[4] for r in storm_rows) if storm_rows else 0}
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)

    print(f"wrote {len(manifest['files'])} files to bonus-dataset/")
    print(json.dumps(manifest["summary"], ensure_ascii=False))
    for name, sha in manifest["files"].items():
        print(f"  {name:24} sha256={sha[:16]}…")


if __name__ == "__main__":
    main()
