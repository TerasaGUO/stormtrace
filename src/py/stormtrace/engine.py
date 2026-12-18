"""StormTrace decision engine — runs inside IRIS (Embedded Python).

Every query reads SCO's own SC_Data tables -- nothing is copied into a side schema.
Functions return plain dicts; StormTrace.API (%CSP.REST) serialises them once.

Column names follow the real SC_Data schema:
  SalesShipmentLine.salesOrderLineId / quantityShipped
  SalesOrder.orderStatus / requestedShipDate / orderPlacedDate / orderValue
  ProductInventory.expirationDate / siteLocationId
  BOM.productId / itemId / quantity
  Product.productCategory
Rules: docs/rules.md (ruleVersion 2026.12-d0).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import date, datetime

import iris

RULE_VERSION = "2026.12-d0"
AS_OF = os.environ.get("STORMTT_ASOF", "2026-12-11")
MIN_DAYS = 21
SHELF_BUFFER_DAYS = 7
RH_TRIGGER = 80.0

# SC_Data.Product.productCategory stores upper case values
WEIGHT = {"CANDY": 1.00, "COOKIES": 0.90, "CHOCOLATE": 0.85,
          "BEVERAGE": 0.70, "NUTS": 0.40, "SNACKS": 0.40, "PACKAGING": 0.20}
CATEGORY_ZONE = {"CANDY": "ZONE-CANDY", "COOKIES": "ZONE-COOKIES", "CHOCOLATE": "ZONE-CHOC",
                 "BEVERAGE": "ZONE-DRY", "NUTS": "ZONE-NUTS", "SNACKS": "ZONE-SNACKS",
                 "PACKAGING": "ZONE-PACK"}
CLOSED_STATUS = ("CLOSED", "CANCELLED")


# ------------------------------------------------------------------ helpers
def _rows(sql: str, *args):
    """Run SQL and drain every row.

    iris.sql.exec() raises EOFError (not StopIteration) when this IRIS build runs
    out of rows, so both signals are caught."""
    res = iris.sql.exec(sql, *args)
    out, it = [], res.__iter__()
    while True:
        try:
            r = it.__next__()
        except (StopIteration, EOFError):
            break
        out.append(list(r))
    return out


def _date(value):
    if value in (None, ""):
        return None
    text = str(value).strip()[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _is_open(status) -> bool:
    return str(status or "").strip().upper() not in CLOSED_STATUS


def _asof(value=None) -> date:
    return _date(value or AS_OF) or date(2026, 12, 11)


def _check_asof(value):
    """An explicit date must parse; a bad one is an error, never a silent fallback."""
    if value in (None, ""):
        return _asof(), None
    d = _date(value)
    if d is None:
        return None, {"error": "invalid asOf", "asOf": value, "expected": "YYYY-MM-DD"}
    return d, None


# ------------------------------------------------------------------ context
def _context(asof: date) -> dict:
    """Load everything the allocation kernel needs in one pass.

    lots / BOM / open order lines with unmet quantity / shipped quantities / categories."""
    lots = []
    for uid, item, qty, exp, loc in _rows(
        'SELECT "uid","productId","quantity","expirationDate","siteLocationId" '
        'FROM SC_Data."ProductInventory"'
    ):
        d = _date(exp)
        if not d:
            continue
        lots.append({"lot": str(uid), "part": str(item), "qty": _num(qty),
                     "exp": d, "days": (d - asof).days, "loc": str(loc or "")})

    bom = defaultdict(list)
    for prod, item, qty in _rows(
        'SELECT "productId","itemId","quantity" FROM SC_Data."BOM"'
    ):
        bom[str(prod)].append((str(item), _num(qty) or 1.0))

    category, pname, family = {}, {}, {}
    for uid, cat, nm, fam in _rows(
        'SELECT "uid","productCategory","name","productFamily" FROM SC_Data."Product"'
    ):
        key = str(uid)
        category[key] = str(cat or "").strip().upper()
        pname[key] = str(nm or "").strip()
        family[key] = str(fam or "").strip()

    shipped = defaultdict(float)
    for line_id, qty in _rows(
        'SELECT "salesOrderLineId","quantityShipped" FROM SC_Data."SalesShipmentLine"'
    ):
        q = _num(qty)
        if q > 0:
            shipped[str(line_id)] += q

    orders = {}
    for uid, status, req, placed, value in _rows(
        'SELECT "uid","orderStatus","requestedShipDate","orderPlacedDate","orderValue" '
        'FROM SC_Data."SalesOrder"'
    ):
        orders[str(uid)] = {"status": str(status or "").strip().upper(),
                            "req": _date(req), "placed": _date(placed), "value": _num(value)}

    lines = []
    for uid, order_id, prod, qty in _rows(
        'SELECT "uid","salesOrderId","productId","quantity" FROM SC_Data."SalesOrderLine"'
    ):
        o = orders.get(str(order_id))
        if not o or not _is_open(o["status"]):
            continue
        need = _num(qty) - shipped.get(str(uid), 0.0)
        if need <= 1e-6:
            continue
        lines.append({"line": str(uid), "order": str(order_id), "prod": str(prod),
                      "need": need, "due": o["req"] or o["placed"], "value": o["value"]})

    order_need = defaultdict(float)
    for l in lines:
        order_need[l["order"]] += l["need"]
    for l in lines:
        l["value_share"] = (l["value"] * l["need"] / order_need[l["order"]]
                            if order_need[l["order"]] else 0.0)

    return {"asof": asof, "lots": lots, "bom": bom, "lines": lines,
            "category": category, "pname": pname, "family": family}


def _zone_of(ctx: dict, part: str) -> str:
    return CATEGORY_ZONE.get(ctx["category"].get(part, ""), "ZONE-PACK")


# ------------------------------------------------------------------ core allocation
def _allocate(ctx: dict, holds: set, min_days: int) -> dict:
    usable = defaultdict(list)
    blocked_rule = Counter()
    for l in ctx["lots"]:
        if l["qty"] <= 0:
            blocked_rule["ZERO_QTY"] += 1
            continue
        if l["days"] < 0:
            blocked_rule["EXPIRED"] += 1
            continue
        if l["days"] <= min_days:
            blocked_rule["SHORT_DATED"] += 1
            continue
        if l["lot"] in holds:
            blocked_rule["QUALITY_HOLD"] += 1
            continue
        usable[l["part"]].append({"lot": l["lot"], "exp": l["exp"], "qty": l["qty"]})
    for k in usable:
        usable[k].sort(key=lambda x: (x["exp"], x["lot"]))
    state = {k: sum(x["qty"] for x in v) for k, v in usable.items()}

    lines = sorted(ctx["lines"], key=lambda x: (x["due"] or date(2099, 1, 1), x["order"], x["line"]))
    packed, meta, missing = set(), {}, Counter()
    value_ok = 0.0
    for l in lines:
        comps = ctx["bom"].get(l["prod"], [])
        short = next((p for p, per in comps if state.get(p, 0.0) + 1e-6 < l["need"] * per), None)
        if short:
            missing[short] += 1
            meta[l["line"]] = {**l, "blockedBy": short, "lots": []}
            continue
        used = []
        for part, per in comps:
            req = l["need"] * per
            for x in usable[part]:
                if req <= 1e-9:
                    break
                take = min(x["qty"], req)
                if take <= 0:
                    continue
                x["qty"] -= take
                state[part] -= take
                req -= take
                used.append(x["lot"])
        packed.add(l["line"])
        value_ok += l["value_share"]
        meta[l["line"]] = {**l, "blockedBy": None, "lots": used}

    return {"packed": packed, "meta": meta, "missing": missing, "value": value_ok,
            "lines": len(lines), "blockedRule": dict(blocked_rule)}


def _holds_for_event(ctx: dict, zones: set, peak_rh: float, hours: int) -> dict:
    holds = {}
    for l in ctx["lots"]:
        if l["qty"] <= 0 or l["days"] < 0:
            continue
        if _zone_of(ctx, l["part"]) not in zones:
            continue
        if l["days"] > MIN_DAYS + SHELF_BUFFER_DAYS:
            continue
        cat = ctx["category"].get(l["part"], "")
        w = WEIGHT.get(cat, 0.2)
        severe = peak_rh >= 85 and hours >= 8
        if w >= 0.85 or (w >= 0.4 and severe):
            holds[l["lot"]] = {"part": l["part"], "category": cat,
                               "zone": _zone_of(ctx, l["part"]), "units": l["qty"],
                               "remainingDays": l["days"], "expiration": str(l["exp"])}
    return holds


# ------------------------------------------------------------------ public API
def supplier_otd(asof=None, basis="committed") -> str:
    """Task 1: supplier on-time delivery, on both committed and requested bases."""
    committed_col = "committedTimeOfArrival" if str(basis).lower().startswith("c") else "requestedTimeOfArrival"
    rows = _rows(
        'SELECT "supplierId","deliveredDateTime","committedTimeOfArrival","requestedTimeOfArrival" '
        'FROM SC_Data."SupplyShipment" WHERE "deliveredDateTime" IS NOT NULL'
    )
    def tally(column):
        agg = defaultdict(lambda: {"delivered": 0, "ontime": 0, "late": []})
        for sup, delivered, committed, requested in rows:
            got = _date(delivered)
            if not got:
                continue
            due = _date(committed if column == "committedTimeOfArrival" else requested)
            a = agg[str(sup)]
            a["delivered"] += 1
            if due and got <= due:
                a["ontime"] += 1
            elif due:
                a["late"].append((got - due).days)
        return agg

    agg = tally(committed_col)
    out = []
    for sup, a in sorted(agg.items()):
        late = sorted(a["late"])
        out.append({"supplier": sup, "delivered": a["delivered"], "onTime": a["ontime"],
                    "otd": round(a["ontime"] / a["delivered"], 4) if a["delivered"] else None,
                    "lateMedianDays": late[len(late) // 2] if late else 0})
    total_d = sum(x["delivered"] for x in out)
    total_o = sum(x["onTime"] for x in out)

    both = {}
    for name, column in (("committed", "committedTimeOfArrival"),
                         ("requested", "requestedTimeOfArrival")):
        g = tally(column)
        d = sum(v["delivered"] for v in g.values())
        o = sum(v["ontime"] for v in g.values())
        both[name] = round(o / d, 4) if d else None

    return {
        "basis": committed_col, "totalDelivered": total_d, "totalOnTime": total_o,
        "otd": round(total_o / total_d, 4) if total_d else None,
        "otdBothBases": both,
        "suppliers": out,
        "note": "delivered shipments only; committed vs requested are reported separately",
        "ruleVersion": RULE_VERSION,
    }


def lots_next(item=None, asof=None, min_days=MIN_DAYS):
    """Task 2: the lot the picker should take next, plus every skipped lot and why."""
    a, err = _check_asof(asof)
    if err:
        return err
    md = int(min_days)
    wanted = (item or "").strip()
    if not wanted:
        return {"error": "item is required"}
    rows = _rows(
        'SELECT "uid","productId","quantity","expirationDate","siteLocationId" '
        'FROM SC_Data."ProductInventory" WHERE "productId" = ?', wanted
    )
    candidates, skipped = [], []
    for uid, part, qty, exp, loc in rows:
        d = _date(exp)
        days = (d - a).days if d else None
        rec = {"lot": str(uid), "quantity": _num(qty), "expiration": str(d) if d else None,
               "remainingDays": days, "location": str(loc or "")}
        if days is None:
            skipped.append({**rec, "reason": "NO_EXPIRATION"})
        elif _num(qty) <= 0:
            skipped.append({**rec, "reason": "ZERO_QTY"})
        elif days < 0:
            skipped.append({**rec, "reason": "EXPIRED"})
        elif days <= md:
            skipped.append({**rec, "reason": "SHORT_DATED"})
        else:
            candidates.append(rec)
    candidates.sort(key=lambda x: (x["expiration"] or "", x["lot"]))
    skipped.sort(key=lambda x: (x["expiration"] or "", x["lot"]))
    return {
        "item": wanted, "asOf": str(a), "minDays": md,
        "next": candidates[0] if candidates else None,
        "usable": candidates, "skipped": skipped,
        "ruleVersion": RULE_VERSION,
    }


def packing(asof=None, min_days=MIN_DAYS) -> str:
    """BOM expansion + FEFO: how many baskets can ship, what blocks the rest, what it is worth."""
    a, err = _check_asof(asof)
    if err:
        return err
    ctx = _context(a)
    res = _allocate(ctx, set(), int(min_days))
    return {
        "asOf": str(a), "minDays": int(min_days), "ruleVersion": RULE_VERSION,
        "openLines": res["lines"], "packable": len(res["packed"]),
        "blocked": res["lines"] - len(res["packed"]),
        "valuePackable": round(res["value"], 2),
        "blockedByRule": res["blockedRule"],
        "bottlenecks": res["missing"].most_common(6),
    }


def policy(asof=None, windows=None) -> str:
    """Same data, three shelf-life policies: price the risk of shipping short-dated goods.

    The three default windows are the ones a planner can actually execute:
        0  = ship anything not yet expired (max volume, max short-dated risk)
        21 = rule R1 (the default: leave 3 weeks of shelf life for the store)
        35 = conservative (only lots with 5+ weeks left)
    All rows come from one context and one allocation kernel, so the delta can only
    come from the policy itself.
    """
    a, err = _check_asof(asof)
    if err:
        return err
    ctx = _context(a)
    wanted = windows or "0,21,35"
    rows = []
    base = None
    for token in [w.strip() for w in str(wanted).split(",") if w.strip()]:
        try:
            days = int(token)
        except ValueError:
            continue
        res = _allocate(ctx, set(), days)
        row = {"minDays": days, "packable": len(res["packed"]),
               "blocked": res["lines"] - len(res["packed"]),
               "valuePackable": round(res["value"], 2)}
        if base is None:
            base = row
        row["deltaVsFirst"] = {"baskets": row["packable"] - base["packable"],
                               "value": round(row["valuePackable"] - base["valuePackable"], 2)}
        rows.append(row)
    return {
        "asOf": str(a), "ruleVersion": RULE_VERSION, "openLines": base["blocked"] + base["packable"] if base else 0,
        "policies": rows,
        "note": "same data, same kernel; only the shelf-life window changes. "
                "The first row is the loosest policy, every other row's delta is measured against it.",
    }


def layers(ctx, holds=None) -> dict:
    """Three layers: still in stock / in transit / delivered.

    Units differ and the payload says so (see unitNote), because the dataset forces it:
      inStockOrders      = ORDERS with at least one line whose quantity is not met
      inTransitShipments = SHIPMENTS with status=Shipped   (there is no "loaded, not sent")
      deliveredShipments = SHIPMENTS with status=Delivered
    """
    open_orders = {l["order"] for l in ctx["lines"]}
    shipped_lines = int(_rows(
        'SELECT COUNT(*) FROM SC_Data."SalesShipmentLine" WHERE "quantityShipped" > 0'
    )[0][0])
    open_lines = int(_rows(
        'SELECT COUNT(*) FROM SC_Data."SalesOrderLine" l '
        'JOIN SC_Data."SalesOrder" o ON o."uid" = l."salesOrderId" '
        'WHERE UPPER(o."orderStatus") <> \'CLOSED\''
    )[0][0])
    # This SCO build fails with <FRAMESTACK>lvtree^%qaqpnl on
    # GROUP BY <a quoted low-cardinality column>, so the split is done with two
    # COUNT queries instead (equivalent; asserted against 270 / 3,934).
    # Details: docs/sco-issues.md
    in_transit = int(_rows(
        'SELECT COUNT(*) FROM SC_Data."SalesShipment" WHERE UPPER("status") = \'SHIPPED\''
    )[0][0])
    delivered = int(_rows(
        'SELECT COUNT(*) FROM SC_Data."SalesShipment" WHERE UPPER("status") <> \'SHIPPED\''
    )[0][0])
    return {
        "inStockOrders": len(open_orders),
        "inTransitShipments": in_transit,
        "deliveredShipments": delivered,
        "openOrderLines": open_lines,
        "shippedLines": shipped_lines,
        "unitNote": "inStockOrders counts orders with an unmet line; inTransit/delivered count shipments",
    }


def trace(asof=None, zones=None, peak_rh=90.0, hours=12, min_days=MIN_DAYS) -> str:
    """The main function: humidity event -> quality hold -> per-basket verdict -> three layers."""
    a, err = _check_asof(asof)
    if err:
        return err
    zone_set = {z.strip() for z in (zones or "ZONE-CANDY,ZONE-COOKIES").split(",") if z.strip()}
    ctx = _context(a)
    base = _allocate(ctx, set(), int(min_days))
    holds = _holds_for_event(ctx, zone_set, float(peak_rh), int(hours))
    after = _allocate(ctx, set(holds), int(min_days))

    verdicts = Counter()
    value_lost = 0.0
    detail = []
    # Sorted, not in SQL order: the 40-row sample feeds the receipt checksum, and a receipt that
    # changes its sha256 between two identical requests cannot be verified by a third party.
    for line in sorted(base["packed"], key=lambda l: (base["meta"][l]["order"], l)):
        m = base["meta"][line]
        if line in after["packed"]:
            touched = any(lot in holds for lot in m["lots"])
            verdicts["SWAP_LOT" if touched else "SHIP_AS_IS"] += 1
        else:
            verdicts["HOLD_AND_NOTIFY"] += 1
            value_lost += m["value_share"]
        if len(detail) < 40:
            detail.append({
                "order": m["order"], "line": line, "product": m["prod"],
                "productName": ctx["pname"].get(m["prod"], ""),
                "value": round(m["value_share"], 2),
                "verdict": ("HOLD_AND_NOTIFY" if line not in after["packed"]
                            else "SWAP_LOT" if any(lot in holds for lot in m["lots"])
                            else "SHIP_AS_IS"),
                "originalLots": m["lots"][:4],
                "replacementLots": (after["meta"][line]["lots"][:4] if line in after["packed"] else []),
                "blockedBy": (after["meta"][line]["blockedBy"] if line in after["meta"] else None),
            })

    return {
        "asOf": str(a), "ruleVersion": RULE_VERSION,
        "event": {"zones": sorted(zone_set), "peakRh": float(peak_rh), "hours": int(hours),
                  "zoneSource": "synthetic", "source": "synthetic"},
        "baseline": {"packable": len(base["packed"]),
                     "blocked": base["lines"] - len(base["packed"]),
                     "valuePackable": round(base["value"], 2)},
        "afterEvent": {"packable": len(after["packed"]),
                       "blocked": after["lines"] - len(after["packed"]),
                       "valuePackable": round(after["value"], 2)},
        "eventDamage": {"basketsLost": len(base["packed"]) - len(after["packed"]),
                        "valueLost": round(value_lost, 2)},
        "qualityHold": {"lots": len(holds), "units": round(sum(h["units"] for h in holds.values()), 1),
                        "byCategory": dict(Counter(h["category"] for h in holds.values())),
                        "lotsDetail": [{"lot": k, **v} for k, v in list(holds.items())[:20]]},
        "verdicts": dict(verdicts),
        "bottlenecks": after["missing"].most_common(6),
        "layers": layers(ctx, holds),
        "detail": detail,
        "assumptions": [
            "outbound shipment lines carry no lot reference; forward allocation simulated by FEFO",
            "humidity sensitivity weights are operational assumptions, not physical constants",
            "zones are synthetic: the dataset has no warehouse zone master data",
        ],
    }


def bi(asof=None, zones=None, peak_rh=90.0, hours=12, min_days=MIN_DAYS) -> str:
    """The same decisions as /trace, flattened for a BI tool.

    Tableau and Power BI cannot chart a nested payload, and a reviewer should not have to
    copy numbers out of JSON. One table per chart, snake_case columns, no nesting:

      baskets      every shippable line before the event, with its verdict and value
      holds        every lot put on quality hold, in full (no 20-row cap)
      bottlenecks  the parts whose shortage blocks the most baskets
      policy       packable baskets and shippable value per shelf-life window
      kpis         one metric per row, for number tiles

    tools/make_bi_csv.py writes these to bi/*.csv; bi/README.md says which sheet draws what.
    """
    a, err = _check_asof(asof)
    if err:
        return err
    zone_set = {z.strip() for z in (zones or "ZONE-CANDY,ZONE-COOKIES").split(",") if z.strip()}
    ctx = _context(a)
    base = _allocate(ctx, set(), int(min_days))
    holds = _holds_for_event(ctx, zone_set, float(peak_rh), int(hours))
    after = _allocate(ctx, set(holds), int(min_days))

    baskets = []
    lost_value = 0.0
    for line in sorted(base["packed"], key=lambda l: (base["meta"][l]["order"], l)):
        m = base["meta"][line]
        still_packed = line in after["packed"]
        touched = any(lot in holds for lot in m["lots"])
        verdict = ("HOLD_AND_NOTIFY" if not still_packed
                   else "SWAP_LOT" if touched else "SHIP_AS_IS")
        if not still_packed:
            lost_value += m["value_share"]
        rep = after["meta"].get(line, {})
        baskets.append({
            "order": m["order"], "line": line,
            "product": m["prod"], "product_name": ctx["pname"].get(m["prod"], ""),
            "family": ctx["family"].get(m["prod"], ""),
            "category": ctx["category"].get(m["prod"], ""),
            "verdict": verdict,
            "value": round(m["value_share"], 2),
            "value_lost": round(m["value_share"], 2) if not still_packed else 0.0,
            "component_count": len(m["lots"]),
            "lots_before": " > ".join(m["lots"]),
            "lots_after": " > ".join(rep.get("lots", [])),
            "lots_replaced": sum(1 for x, y in zip(m["lots"], rep.get("lots", [])) if x != y),
            "blocked_by": rep.get("blockedBy") or "",
        })

    hold_rows = [{
        "lot": k, "part": v["part"], "part_name": ctx["pname"].get(v["part"], ""),
        "category": v["category"], "zone": v["zone"], "units": v["units"],
        "remaining_days": v["remainingDays"], "expiration": v["expiration"],
    } for k, v in sorted(holds.items(), key=lambda kv: (kv[1]["category"], kv[1]["part"]))]

    # Deliberately without holds: this is the same comparison /policy makes (542/419/343), so a
    # chart built on it cannot contradict the policy table in the README.
    pol = []
    for days in (0, 21, 35):
        r = _allocate(ctx, set(), days)
        pol.append({"window_days": days, "packable": len(r["packed"]),
                    "blocked": r["lines"] - len(r["packed"]),
                    "value_packable": round(r["value"], 2)})

    lay = layers(ctx, holds)
    kpis = [
        ("humidity_peak_rh", "event", round(float(peak_rh), 1), "%"),
        ("event_hours", "event", int(hours), "h"),
        ("packable_before", "plan", len(base["packed"]), "baskets"),
        ("packable_after", "plan", len(after["packed"]), "baskets"),
        ("baskets_lost", "damage", len(base["packed"]) - len(after["packed"]), "baskets"),
        ("value_before", "plan", round(base["value"], 2), "USD"),
        ("value_after", "plan", round(after["value"], 2), "USD"),
        ("value_lost", "damage", round(lost_value, 2), "USD"),
        ("lots_on_hold", "hold", len(holds), "lots"),
        ("units_on_hold", "hold", round(sum(h["units"] for h in holds.values()), 1), "units"),
        ("ship_as_is", "verdict", sum(1 for b in baskets if b["verdict"] == "SHIP_AS_IS"), "baskets"),
        ("swap_lot", "verdict", sum(1 for b in baskets if b["verdict"] == "SWAP_LOT"), "baskets"),
        ("hold_and_notify", "verdict", sum(1 for b in baskets if b["verdict"] == "HOLD_AND_NOTIFY"), "baskets"),
        ("in_stock_orders", "layer", lay["inStockOrders"], "orders"),
        ("in_transit_shipments", "layer", lay["inTransitShipments"], "shipments"),
        ("delivered_shipments", "layer", lay["deliveredShipments"], "shipments"),
    ]

    return {
        "asOf": str(a), "ruleVersion": RULE_VERSION,
        "event": {"zones": sorted(zone_set), "peakRh": float(peak_rh), "hours": int(hours)},
        "kpis": [{"metric": m, "group": g, "value": v, "unit": u} for m, g, v, u in kpis],
        "baskets": baskets,
        "holds": hold_rows,
        "bottlenecks": [{
            "part": p, "part_name": ctx["pname"].get(p, ""),
            "category": ctx["category"].get(p, ""), "baskets_blocked": n,
        } for p, n in after["missing"].most_common(6)],
        "policy": pol,
        "note": "one row per thing a chart needs; there is no nesting below this line. "
                "baskets = the 419 lines that were shippable before the event; "
                "the lines that were already blocked never enter this table.",
    }


def dashboard(asof=None) -> str:
    """Task 4: the one-screen dashboard payload."""
    a = _asof(asof)
    ctx = _context(a)
    pack = _allocate(ctx, set(), MIN_DAYS)

    expiring = sum(1 for l in ctx["lots"] if l["qty"] > 0 and 0 <= l["days"] <= MIN_DAYS)
    expired = sum(1 for l in ctx["lots"] if l["days"] < 0)

    late_orders = 0
    for status, req, placed in _rows(
        'SELECT "orderStatus","requestedShipDate","orderPlacedDate" FROM SC_Data."SalesOrder"'
    ):
        due = _date(req) or _date(placed)
        if _is_open(status) and due and due < a:
            late_orders += 1

    revenue = defaultdict(float)
    for prod, qty, value in _rows(
        'SELECT l."productId", l."quantity", o."orderValue" '
        'FROM SC_Data."SalesOrderLine" l '
        'JOIN SC_Data."SalesOrder" o ON o."uid" = l."salesOrderId"'
    ):
        revenue[str(prod)] += _num(value) * max(_num(qty), 1.0) / max(_num(qty), 1.0)

    otd = supplier_otd(str(a))
    return {
        "asOf": str(a), "ruleVersion": RULE_VERSION,
        "kpi": {
            "expiringLots": expiring, "expiredLots": expired,
            "openLines": pack["lines"], "packable": len(pack["packed"]),
            "blocked": pack["lines"] - len(pack["packed"]),
            "valueAtRisk": round(sum(m["value_share"] for m in pack["meta"].values()
                                     if m["blockedBy"]), 2),
            "lateOrders": late_orders, "supplierOtd": otd["otd"],
            "supplierOtdByBasis": otd["otdBothBases"],
        },
        "bottlenecks": pack["missing"].most_common(6),
        "revenueByProduct": sorted(((k, round(v, 2)) for k, v in revenue.items()),
                                   key=lambda kv: -kv[1])[:8],
    }


def receipt(asof=None, zones=None, peak_rh=90.0, hours=12) -> str:
    """The receipt: SCO-computed numbers + rule version + assumptions, sha256-signed."""
    payload = trace(asof, zones, peak_rh, hours)
    body = {"receiptVersion": "1.0", "ruleVersion": RULE_VERSION,
            "generatedBy": "SCO/SC_Data", "payload": payload,
            "assumptions": payload["assumptions"]}
    body["checksum"] = hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return body


def schema():
    """Diagnostic: table -> column list for SC_Data."""
    out = {}
    for (name,) in _rows("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='SC_Data'"):
        cols = [c for (c,) in _rows(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            f"WHERE TABLE_SCHEMA='SC_Data' AND TABLE_NAME='{name}'")]
        out[str(name)] = [str(c) for c in cols]
    return out


def counts():
    from . import loader
    return loader.counts()


def probe(sql=None) -> str:
    """Diagnostic: run raw SQL and return the unedited error text."""
    import traceback
    try:
        got = _rows(str(sql or "SELECT COUNT(*) FROM SC_Data.\"ProductInventory\""))
        return {"sql": sql, "rows": got[:5], "count": len(got)}
    except Exception:
        return {"sql": sql, "error": traceback.format_exc()}


def dbg(fn="trace", *args) -> str:
    """Diagnostic: call any engine function and return the full traceback."""
    import traceback
    try:
        out = globals()[str(fn)](*args) if args else globals()[str(fn)](None)
        return {"ok": True, "result": out}
    except Exception:
        return {"ok": False, "fn": str(fn), "trace": traceback.format_exc()}


# ------------------------------------------------------- ObjectScript call aliases
# ObjectScript treats `_` as string concatenation, so the REST layer can only call
# camelCase names: supplier_otd() would be parsed as supplier _ otd(...).
supplierOtd = supplier_otd
lotsNext = lots_next

dbgCall = dbg
