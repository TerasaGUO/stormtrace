# REST API

Base URL: `http://localhost:52773/stormtrace`

Everything is `GET`, everything returns JSON (except `/` and `/ui`, which return HTML),
and every response carries `ruleVersion` so a number can always be traced back to the
rule set that produced it. Parameter `asOf` defaults to `STORMTT_ASOF` (`2026-12-11`);
an unparsable date is rejected with an `error` field rather than silently defaulting.

| Route | What it answers |
|---|---|
| `GET /` , `GET /ui` | the one-page dashboard (served by the same REST app) |
| `GET /health` | liveness + rule version + namespace |
| `GET /kpi/supplier?asOf=&basis=` | supplier on-time delivery, both bases, per supplier |
| `GET /lots/next?item=&asOf=&minDays=` | the lot the picker should take next, and why each other lot was skipped |
| `GET /packing?asOf=&minDays=` | BOM-aware packing kernel: packable / blocked / value |
| `GET /dashboard?asOf=` | one-screen KPIs, bottlenecks, revenue by product |
| `GET /policy?asOf=&windows=0,21,35` | the same packing kernel under three shelf-life policies, with delta vs the loosest |
| `GET /trace?asOf=&zones=&peakRh=&hours=` | **the main function**: event → hold → verdict → three layers → receipt body |
| `GET /receipt?asOf=&zones=&peakRh=&hours=` | the same as `/trace`, wrapped with `checksum` and served as a download |
| `GET /receipt/view?asOf=` | the same receipt, rendered as an HTML page a non-technical reader can follow |
| `GET /bi?asOf=&zones=&peakRh=&hours=` | the same decisions flattened for a BI tool: baskets / holds / bottlenecks / policy / kpis, one row per chart element |
| `GET /counts` | row count per `SC_Data` table (proves the data is real, not a CSV shortcut) |
| `GET /schema` | table → column list for `SC_Data` |
| `GET /probe?q=` , `GET /dbg?fn=` | diagnostics (raw SQL / traceback). Delete these first in production. |

## `/lots/next` — the pick decision

`minDays` defaults to `21` (rule R1: a lot must have at least 21 days of shelf life left
to be pickable). The response separates **what to take** from **what was skipped and why**,
so a buyer can argue with the reason instead of guessing:

```json
{
  "item": "PART004", "asOf": "2026-12-11", "minDays": 21,
  "next": {"lot": "7c6c1fec-…", "quantity": 93.0, "expiration": "2027-01-04",
           "remainingDays": 24, "location": "LOC-WARE-001"},
  "usable": [ … FEFO order … ],
  "skipped": [
    {"lot": "dfed08d5-…", "remainingDays": -11, "reason": "EXPIRED"},
    {"lot": "79a7fc07-…", "remainingDays": 4,   "reason": "SHORT_DATED"}
  ],
  "ruleVersion": "2026.12-d0"
}
```

Reasons: `EXPIRED` (already past), `SHORT_DATED` (inside the `minDays` window),
`ZERO_QTY` (on hand but empty). `next` is `null` when nothing qualifies.

## `/packing` — can this basket ship at all?

```json
{
  "asOf": "2026-12-11", "minDays": 21, "ruleVersion": "2026.12-d0",
  "openLines": 916, "packable": 419, "blocked": 497, "valuePackable": 25321.57,
  "blockedByRule": {"ZERO_QTY": 1, "SHORT_DATED": 54, "EXPIRED": 8},
  "bottlenecks": [["PART001", 265], ["PART004", 170], ["PART008", 62]]
}
```

`openLines = packable + blocked`. A basket (gift-basket order line) is packable only if
**every** component expanded from `BOM` can be satisfied by pickable lots — first-come
first-served by due date, FEFO within an item.

## `/policy` — the rule is a policy, so price it

```json
{"asOf": "2026-12-11", "ruleVersion": "2026.12-d0", "openLines": 916,
 "policies": [
   {"minDays": 0,  "packable": 542, "blocked": 374, "valuePackable": 31485.34,
    "deltaVsFirst": {"baskets": 0, "value": 0.0}},
   {"minDays": 21, "packable": 419, "blocked": 497, "valuePackable": 25321.57,
    "deltaVsFirst": {"baskets": -123, "value": -6163.77}},
   {"minDays": 35, "packable": 343, "blocked": 573, "valuePackable": 21514.83,
    "deltaVsFirst": {"baskets": -199, "value": -9970.51}}]}
```

All three rows come from one `_context()` and one allocation kernel — only the shelf-life
window changes, so the delta is attributable to the policy and nothing else.
`windows` takes any comma-separated day list; the first entry is the baseline for deltas.

## `/kpi/supplier` — the number that changes with its basis

```json
{"basis": "committedTimeOfArrival", "totalDelivered": 1667, "totalOnTime": 994,
 "otd": 0.5963,
 "otdBothBases": {"committed": 0.5963, "requested": 0.8284},
 "suppliers": [{"supplier": "SUP-0001", "delivered": 304, "onTime": 169,
                "otd": 0.5559, "lateMedianDays": 2}, …]}
```

Both bases are always reported. `basis=committed` (default) compares delivery against the
date the supplier committed to; `basis=requested` against the date the buyer asked for.
Quoting one without the other is how a 59.6% supplier becomes an 82.8% supplier.

## `/trace` — the main function

```json
{
  "asOf": "2026-12-11", "ruleVersion": "2026.12-d0",
  "event": {"zones": ["ZONE-CANDY","ZONE-COOKIES"], "peakRh": 90.0, "hours": 12,
            "zoneSource": "synthetic"},
  "baseline":   {"packable": 419, "blocked": 497, "valuePackable": 25321.57},
  "afterEvent": {"packable": 393, "blocked": 523, "valuePackable": 24045.99},
  "eventDamage":{"basketsLost": 26, "valueLost": 2692.80},
  "qualityHold":{"lots": 21, "units": 28561.0, "byCategory": {"CANDY": 4, "COOKIES": 17},
                 "lotsDetail": [{"lot": "…", "part": "PART002", "category": "CANDY",
                                 "zone": "ZONE-CANDY", "units": 40.0}, …]},
  "verdicts": {"SHIP_AS_IS": 243, "SWAP_LOT": 123, "HOLD_AND_NOTIFY": 53},
  "bottlenecks": [["PART004", 259], ["PART001", 232], ["PART008", 32]],
  "layers": {"inStockOrders": 504, "inTransitShipments": 270, "deliveredShipments": 3934,
             "openOrderLines": 1351, "shippedLines": 6245,
             "unitNote": "inStockOrders counts orders with an unmet line; inTransit/delivered count shipments"},
  "detail": [{"order": "172a12a3-…", "line": "…-10", "product": "PROD008", "value": 49.99,
              "verdict": "HOLD_AND_NOTIFY", "originalLots": [ … ],
              "replacementLots": [], "blockedBy": "PART004"}, … up to 40 rows ],
  "assumptions": [ … three strings … ]
}
```

Three things a reviewer should notice:

1. **`baseline` and `afterEvent` are computed by the same function** — the event only
   changes which lots are excluded. That is why the difference is attributable: nothing
   else moved between the two runs.
2. **`layers` mixes units on purpose and says so.** `inStockOrders` counts *orders* with at
   least one unmet line; the other two count *shipments*, because `SalesShipment` only has
   `Shipped` and `Delivered` — there is no "loaded but not sent" state in this dataset.
3. **`verdicts` are computed on the baskets that were shippable in the morning**, not on all
   orders: 243 + 123 + 53 = 419 = `baseline.packable`.

## `/receipt` — the artefact you can hand to a customer

Same payload, plus:

```json
{"receiptVersion": "1.0", "ruleVersion": "2026.12-d0", "generatedBy": "SCO/SC_Data",
 "payload": { … the /trace body … }, "assumptions": [ … ],
 "checksum": "cd759a8cca366bbca8b05197ae4d107f6225b835f88b2b8ac7b7ec555b26f3f2"}
```

`checksum` is `sha256` over canonical JSON (`sort_keys`, no whitespace, UTF-8) of the whole
document **minus the checksum field**. Verify without IRIS:

```bash
curl -s "http://localhost:52773/stormtrace/receipt?asOf=2026-12-11" -o receipt.json
python3 tools/verify_receipt.py receipt.json
```

A sample is committed at [`receipts/sco-receipt-2026-12-11.json`](../receipts/sco-receipt-2026-12-11.json).

## `/transient/status` and `/transient/rule` — data that expires

```json
{"readings":{"rule":"12h","ttlSeconds":43200,"live":3,"expired":0,"nextExpiry":"2026-12-18 12:52:34"},
 "drafts":{"rule":"24h","ttlSeconds":86400,"live":0,"expired":0,"nextExpiry":""}}
```

`GET /transient/rule?expr=1h:10m` parses a retention rule — `<n><unit>` segments joined by `:`,
units `s/m/h/d` — and returns `{"expr":"1h:10m","seconds":4200}`. Bad input is HTTP 400, not a
silent zero.

`GET /readings` and `GET /drafts` return only rows whose lifetime has not run out; expired rows
are purged before the query answers, so a caller never has to filter by time itself.
`GET /readings/add?zone=&humidity=&ageHours=&source=` and
`GET /drafts/add?order=&verdict=&note=&ageHours=` create rows, `ageHours` back-dating them for
review. Expiry is anchored on when the reading was *taken*, not on when it was uploaded.
Implemented for Ideas Portal [#DPI-I-393](https://ideas.intersystems.com/ideas/DPI-I-393) —
see [`ideas-DPI-I-393.md`](ideas-DPI-I-393.md).

## Errors

Bad input returns `{"error": "..."}` with HTTP 400 (e.g. `item` missing, unparsable `asOf`).
An unhandled engine exception returns the `%CSP.REST` error envelope with
`code 5002` — `/dbg?fn=<engine function>` exists to get the Python traceback behind it.
