# Rule specification v1 (`ruleVersion = 2026.12-d0`)

> This file is the **single source of truth for behaviour**, and it is what the
> `ruleVersion` field in every API response and receipt points at. Changing a rule means
> changing this file, bumping `ruleVersion` and updating the receipt in the same commit;
> if the three disagree it is a bug.
>
> Every number quoted below is what the shipped engine produces from the official dataset
> as of `2026-12-11`. They are examples to check against, not constants.

---

## R0. Time base

| Item | Value | Why |
|---|---|---|
| `asOf` | `2026-12-11` (configurable via `STORMTT_ASOF`) | last business day in the data; **every "today" judgement uses it, never the wall clock** |
| Determinism | required | same input + same `ruleVersion` must produce a byte-identical receipt |
| Time zone | UTC, date-only comparison | all dates are compared as `.date()` |

---

## R1. Lot shippability (the 21-day rule)

```
remainingDays(lot) = (ExpirationDate(lot).date - asOf).days

shippable     <=>  remainingDays > 21  AND  Quantity > 0
not shippable <=   remainingDays <= 21   (covers "expired" and "expires within 21 days")
```

- The threshold **21** comes from the contest task text: a lot with less than 21 days of
  shelf life remaining must not be shipped.
- Blocking reasons are always classified: `EXPIRED` (< 0), `SHORT_DATED` (0–21), `ZERO_QTY`.
- Shares are reported on **two denominators** — by lot count and by unit count — because on
  this dataset they differ: 51.7% of lots vs 56.7% of units.

---

## R2. Packing and allocation

### R2.1 Structure

- A sales order line is a finished good (`PROD*`) with quantity 1 on all 7,161 lines.
- Inventory holds components (`PART*`): 120 lots.
- **BOM expansion is mandatory**: `basket -> [(part, qtyPerBasket)]`. Substitution is not
  supported and not invented: `Is Alternate` is `NO` on all 39 BOM rows and
  `SubstituteFor` is empty.

### R2.2 Allocation algorithm (deterministic FEFO)

1. Take unclosed order lines (`orderStatus` not `CLOSED`/`CANCELLED`) with unmet quantity:
   `need = quantity - sum(shipped quantity on that line)`.
2. Sort key, unique so the result is deterministic: `(requestedShipDate, orderId, orderLineId)`.
3. For each line check every component: `available(part) >= need * qtyPerBasket`.
   **One short component blocks the whole line** — there is no half basket.
4. Inside a component, draw in `(expirationDate, lotId)` order, decrementing lot by lot.
5. Output: `packed` / `blocked`, value (order value apportioned by unmet line quantity), and
   **how many baskets each bottleneck component blocks**.

On this dataset: 419 packable, 497 blocked, $25,321.57 shippable; the bottleneck is
PART001 (265 baskets), then PART004 (232) and PART008 (32).

### R2.3 Policy comparison

The 21-day window is a policy, so it has to be priced. `GET /policy` runs the same kernel at
several windows and reports each delta against the loosest one:

| Window | Packable | Blocked | Value shippable | Delta vs loosest |
|---|---:|---:|---:|---:|
| 0 days ("not expired") | 542 | 374 | $31,485.34 | — |
| 21 days (default) | 419 | 497 | $25,321.57 | −123 baskets / −$6,163.77 |
| 35 days (conservative) | 343 | 573 | $21,514.83 | −199 baskets / −$9,970.51 |

The looser policy is not free: it ships lots the stores cannot sell through. That trade-off
is the decision; the engine only does the arithmetic.

---

## R3. The three layers

| Layer | Definition | Deterministic? | What can still be done |
|---|---|---|---|
| in stock | order not closed, line quantity not met | yes, recomputable | swap the lot / hold / re-promise |
| in transit | shipment with `status = Shipped` | yes (ETA based) | intercept / notify the store / flag risk |
| delivered | shipment with `status = Delivered` | estimate only | tell the store / post-mortem |

**The units differ and the payload says so** (`unitNote`): the dataset has no "loaded but
not sent" state, so the in-stock layer is counted in **orders** (504) while the other two
are counted in **shipments** (270 in transit, 3,934 delivered). Mixing them silently would
be a reporting error.

Outside the in-stock layer, lot provenance is `simulated(FEFO)` — a labelled estimate,
never presented as a record. Historical outbound lines carry no lot reference; that is a
data fact, not something to paper over.

---

## R4. The humidity event

### R4.1 Event model

```
HumidityEvent = { zones[], start, end, peakRh, source in {recorded, live, synthetic} }
trigger: peakRh >= 80% sustained for >= 6 hours inside [start, end]
```

- The official dataset has **no weather and no warehouse zones**, which is why the event and
  the zone map ship as a declared synthetic dataset (`bonus-dataset/`, `zoneSource = synthetic`).
- The event source is stamped in both the UI and the receipt; "live" and "replay" are never
  conflated.

### R4.2 Category sensitivity

| Category | Weight | Why (an operational assumption, not physics) |
|---|---:|---|
| Candy | 1.00 | sugar bloom, sticking; blocks the most baskets |
| Cookies | 0.90 | goes soft; the largest short-dated population |
| Chocolate | 0.85 | fat bloom |
| Beverage | 0.70 | cocoa powder cakes |
| Nuts / Snacks | 0.40 | texture, low safety impact |
| Packaging | 0.20 | appearance only |

The weights are declared in the receipt's `assumptions` array, not presented as constants.

### R4.3 Exposure test and hold decision

```
exposed(lot) = lot.zone in event.zones AND lot.remainingDays <= 21 + shelfBufferDays(7)
```

- `21 + 7`: 21 days is the shipping threshold, plus 7 days of transit and shelf time.
- **An exposed lot is held as a whole, never discounted by a percentage.** Half a damp box of
  cookies has no physical meaning; the only useful states are shippable / not shippable.

```
for each lot:
    if lot.zone not in event.zones                -> no hold
    if lot.remainingDays > 21 + shelfBufferDays   -> no hold (it still reaches the store)
    else by category weight w:
        w >= 0.85                                 -> hold (candy / cookies / chocolate)
        w >= 0.40 and zone peakRh >= 85 for >= 8h -> hold (nuts / snacks / beverage)
        otherwise                                 -> no hold (packaging and similar)
```

- Already-expired lots never appear in the hold list: they are blocked by R1 and counting
  them again would double-count. On this dataset that removes exactly one 320-unit lot,
  which is why the hold reads **21 lots / 28,561 units** (4 candy + 17 cookies).
- A hold only reduces availability in the in-stock layer. In-transit and delivered layers get
  an exposure estimate and a store notification, never a retroactive hold.

---

## R5. The three-way verdict (core output)

| Verdict | Trigger (priority order) | What must be shown |
|---|---|---|
| `SHIP_AS_IS` | the line's components are still satisfiable outside the held lots | lots used + remaining days |
| `SWAP_LOT` | the planned lot is held, but the same part has a lot with enough shelf life left | replacement lot, days gained, **value delta** |
| `HOLD_AND_NOTIFY` | no replacement lot, or still short after swapping | shortfall, affected stores, suggested re-promise |

The priority order is not negotiable: ship as-is if possible, swap if not, hold last. Every
verdict drills down to order line -> component demand -> candidate lots -> excluded lots and
the reason for each exclusion.

Of the 419 baskets shippable before the event, **243 ship as-is, 123 are rescued by a lot
swap, 53 are held and re-promised** — 26 of them lost outright to the event.

---

## R6. Receipt schema

```json
{
  "receiptVersion": "1.0",
  "ruleVersion": "2026.12-d0",
  "generatedBy": "SCO/SC_Data",
  "payload": {
    "asOf": "2026-12-11",
    "event": {"zones": ["ZONE-CANDY", "ZONE-COOKIES"], "peakRh": 90.0, "hours": 12,
              "source": "synthetic", "zoneSource": "synthetic"},
    "baseline":    {"packable": 419, "blocked": 497, "valuePackable": 25321.57},
    "afterEvent":  {"packable": 393, "blocked": 523, "valuePackable": 24045.99},
    "eventDamage": {"basketsLost": 26, "valueLost": 2692.80},
    "qualityHold": {"lots": 21, "units": 28561.0, "byCategory": {"CANDY": 4, "COOKIES": 17},
                    "lotsDetail": [{"lot": "...", "part": "PART002", "category": "CANDY",
                                    "zone": "ZONE-CANDY", "units": 2239.0,
                                    "remainingDays": 4, "expiration": "2026-12-15"}]},
    "verdicts":  {"SHIP_AS_IS": 243, "SWAP_LOT": 123, "HOLD_AND_NOTIFY": 53},
    "layers":    {"inStockOrders": 504, "inTransitShipments": 270, "deliveredShipments": 3934},
    "detail":    [{"order": "...", "line": "...", "product": "PROD008",
                   "verdict": "HOLD_AND_NOTIFY", "originalLots": ["..."],
                   "replacementLots": [], "blockedBy": "PART004"}]
  },
  "assumptions": ["..."],
  "checksum": "<sha256 over the canonical JSON of this object minus the checksum>"
}
```

Verification rules:

- `tools/verify_receipt.py` needs Python 3 only — no IRIS, no container, no database.
- Changing any numeric field breaks `checksum`, and the verifier exits non-zero.
- `ruleVersion` in the receipt must match this file's version.

---

## R7. Disclose the basis next to every number

| Metric | Definition used here | Common misreading |
|---|---|---|
| Supplier OTD | share of delivered shipments with `delivery <= committedTimeOfArrival` (994/1667 = 59.6%) | using requested dates gives 82.8% — both are returned, always |
| Share of unshippable lots | reported both by lot (51.7%) and by unit (56.7%) | reporting only one gets called wrong |
| Late orders | open orders past `requestedShipDate` (234) | whether partially shipped lines count |
| Value | `SalesOrder.orderValue` apportioned by unmet line quantity | unit price x quantity does not reconcile to the order value |
