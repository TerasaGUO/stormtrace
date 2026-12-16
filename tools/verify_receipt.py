#!/usr/bin/env python3
"""Verify a StormTrace receipt without IRIS.

The receipt is a self-describing JSON: every claim sits in `payload`, and
`checksum` is sha256 over the canonical JSON of the whole document minus the
checksum itself. So anyone who has the file can check that nothing was edited
after the fact — no database, no container.

    python3 tools/verify_receipt.py receipt.json         # verify + print headline
    python3 tools/verify_receipt.py receipt.json --quiet # exit code only
"""
from __future__ import annotations

import hashlib
import json
import sys


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def verify(doc: dict) -> tuple[bool, str]:
    given = doc.get("checksum", "")
    body = {k: v for k, v in doc.items() if k != "checksum"}
    got = hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()
    return got == given, got


def headline(doc: dict) -> str:
    p = doc["payload"]
    lines = [
        f"rule version      {doc.get('ruleVersion')}  (receipt {doc.get('receiptVersion')})",
        f"as of             {p.get('asOf')}",
        f"event             {', '.join(p['event']['zones'])} @ {p['event']['peakRh']}% RH for {p['event']['hours']}h",
        f"packable          {p['baseline']['packable']} -> {p['afterEvent']['packable']} baskets",
        f"value shippable   ${p['baseline']['valuePackable']:,.2f} -> ${p['afterEvent']['valuePackable']:,.2f}",
        f"lost to the event {p['eventDamage']['basketsLost']} baskets / ${p['eventDamage']['valueLost']:,.2f}",
        f"quality hold      {p['qualityHold']['lots']} lots / {p['qualityHold']['units']:,.0f} units",
        f"verdicts          {p['verdicts']}",
        f"layers            {p['layers']['inStockOrders']} orders in stock, "
        f"{p['layers']['inTransitShipments']} shipments in transit, "
        f"{p['layers']['deliveredShipments']} delivered",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    path = argv[1]
    quiet = "--quiet" in argv
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    ok, got = verify(doc)
    if not quiet:
        print(headline(doc))
        print()
        print(f"checksum  {'MATCH' if ok else 'MISMATCH'}")
        print(f"  file    {doc.get('checksum', '')}")
        print(f"  recomputed {got}")
        print()
        print("OK — receipt is internally consistent" if ok
              else "FAILED — the file was modified after it was signed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
