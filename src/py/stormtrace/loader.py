"""StormTrace data loader for InterSystems Supply Chain Orchestrator.

Why not a schema of our own: the SC_Data model ships inside the image, and the official
Workbench loader (sco-workbench/backend/src/iris/sc-data-load-ops.ts) does the same thing:
  * a CSV file name is a table name (case/separator insensitive, singular-plural tolerated)
  * CSV headers are column names
  * the primary key column is `uid`; the bundled data spells it `ID`, so it is renamed
  * load order follows the foreign-key graph, parents first
  * rows go in through native `LOAD DATA FROM FILE ... USING {"from":{"file":{"header":"1"}}}`

This module reimplements those rules in Embedded Python. It does not need Workbench.
"""

from __future__ import annotations

import csv
import os
import re
import shutil

import iris

SCHEMA = "SC_Data"
KEY_HEADERS = ("UID", "ID")
STAGE_DIR = "/tmp/stormtrace-stage"

# Parents first, matching the SC_Data foreign-key graph
LOAD_ORDER = [
    # Location before Customer/Supplier: both reference primaryLocationId
    "Location", "Carrier", "Customer", "Supplier", "Product",
    "BOM", "ProductInventory", "InventoryThreshold", "DemandPlan",
    "PurchaseOrder", "PurchaseOrderLine", "SupplyShipment", "SupplyShipmentLine",
    "SalesOrder", "SalesOrderLine", "SalesShipment", "SalesShipmentLine",
]


# The bundled CSVs use the historic contest headers; SC_Data uses the SCO names
# (compare vendor/sco-workbench/SampleData). Registered per table as
#   normalised table name -> {normalised CSV header: real SC_Data column (lower case)}
# Anything not registered is matched exactly through norm(), then falls back to
# a primary key mapping of ID/UID -> uid.
TABLE_MAP = {
    "carrier": {"id": "uid"},
    "customer": {"id": "uid", "primarylocation": "primarylocationid"},
    "location": {"id": "uid", "state": "stateprovince", "zip": "postalcode"},
    "supplier": {"id": "uid", "primarylocation": "primarylocationid"},
    "product": {
        "id": "uid",
        "brand": "productbrand",
        "category": "productcategory",
        "family": "productfamily",
        "imageurl": "url",
    },
    "bom": {
        "bomid": "uid",
        "unitofmeasure": "unitofmeasure",
        "isalternate": "isalternate",
        "substitutefor": "substitutefor",
    },
    "productinventory": {
        "id": "uid",
        "locationid": "sitelocationid",
        "uom": "quantityuom",
        "expirationdate": "expirationdate",
    },
    "inventorythreshold": {
        "id": "uid",
        "locationid": "sitelocationid",
        "upperthreshold": "quantityupperthreshold",
        "lowerthreshold": "quantitylowerthreshold",
    },
    "demandplan": {
        "id": "uid",
        "product": "productid",
        "location": "locationid",
        "periodlength": "timeframedays",
        "quantityuom": "quantityuom",
    },
    "purchaseorder": {
        "id": "uid",
        "status": "orderstatus",
        "placeddate": "orderplaceddate",
        "shipto": "shiptolocationid",
        "valuecurrency": "ordercurrency",
        "requestshipdate": "requestedshipdate",
    },
    "purchaseorderline": {
        "id": "uid",
        "orderid": "purchaseorderid",
        "uom": "unitofmeasure",
        "currency": "valuecurrency",
    },
    "salesorder": {
        "id": "uid",
        "status": "orderstatus",
        "placeddate": "orderplaceddate",
        "shipto": "shiptolocationid",
        "valuecurrency": "ordercurrency",
        "requestshipdate": "requestedshipdate",
    },
    "salesorderline": {
        "id": "uid",
        "orderid": "salesorderid",
        "uom": "unitofmeasure",
        "currency": "valuecurrency",
    },
    "salesshipment": {
        "id": "uid",
        "originid": "originlocationid",
        "destinationid": "destinationlocationid",
        "shipdate": "actualshipdate",
        "eta": "estimatedtimeofarrival",
        "deliverydate": "delivereddatetime",
        "requesteddeliverydate": "requestedtimeofarrival",
        "committeddeliverydate": "committedtimeofarrival",
    },
    "salesshipmentline": {
        "id": "uid",
        "shipmentid": "salesshipmentid",
        "orderlineid": "salesorderlineid",
        "orderid": "salesorderid",
        "orderlinenumber": "salesorderlinenumber",
        "quantity": "quantityshipped",
        "uom": "unitofmeasure",
    },
    "supplyshipment": {
        "id": "uid",
        "originid": "originlocationid",
        "destinationid": "destinationlocationid",
        "shipdate": "actualshipdate",
        "eta": "estimatedtimeofarrival",
        "deliverydate": "delivereddatetime",
        "requesteddeliverydate": "requestedtimeofarrival",
        "committeddeliverydate": "committedtimeofarrival",
    },
    "supplyshipmentline": {
        "id": "uid",
        "shipmentid": "supplyshipmentid",
        "orderlineid": "purchaseorderlineid",
        "orderid": "purchaseorderid",
        "orderlinenumber": "purchaseorderlinenumber",
        "quantity": "quantityshipped",
        "uom": "unitofmeasure",
    },
}

# Some source columns are entirely empty but unambiguous in meaning: fill them from
# another column at load time. In BOM.csv all 39 rows have an empty "Parent Item Id",
# while ProductId *is* the parent (the gift basket).
FILL_FROM = {
    "bom": (("parentitemid", "productid"),),
}

# The source data writes booleans as YES/NO; SC_Data stores them as bit
BIT_VALUES = {"YES": "1", "Y": "1", "TRUE": "1", "NO": "0", "N": "0", "FALSE": "0"}

def q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def rows(sql: str, *args):
    """Run SQL and drain every row.

    On this IRIS build SQLResultSet.__next__ raises EOFError (not StopIteration) when
    the result set is exhausted, so both termination signals are caught by hand.
    """
    res = iris.sql.exec(sql, *args)
    out, it = [], res.__iter__()
    while True:
        try:
            r = it.__next__()
        except (StopIteration, EOFError):
            break
        out.append(list(r))
    return out


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def singular(key: str) -> str:
    if key.endswith("ies") and len(key) > 3:
        return key[:-3] + "y"
    if re.search(r"(?:ch|sh|s|x|z)es$", key):
        return key[:-2]
    if key.endswith("s") and not key.endswith("ss"):
        return key[:-1]
    return key


def sc_tables() -> dict:
    """Installed SC_Data tables: {normalised name: real table name}."""
    out = {}
    for (name,) in rows(
        f"SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = '{SCHEMA}'"
    ):
        out.setdefault(norm(name), name)
    return out


def resolve_table(csv_path: str, tables: dict):
    wanted = norm(os.path.basename(csv_path).rsplit(".", 1)[0])
    if not wanted:
        return None
    if wanted in tables:
        return tables[wanted]
    hits = [t for k, t in tables.items() if singular(k) == singular(wanted)]
    return hits[0] if len(hits) == 1 else None


def table_columns(table: str) -> dict:
    """{lower-case column: real column}, excluding IDENTITY columns (LOAD DATA cannot write them)."""
    cols = {}
    for name, is_identity in rows(
        "SELECT COLUMN_NAME, IS_IDENTITY FROM INFORMATION_SCHEMA.COLUMNS "
        f"WHERE TABLE_SCHEMA = '{SCHEMA}' AND TABLE_NAME = '{table}'"
    ):
        if str(is_identity).upper() in ("1", "TRUE"):
            continue
        cols[str(name).lower()] = name
    return cols


def bit_columns(table: str) -> set:
    """Columns whose DATA_TYPE is bit (lower-cased). YES/NO has to become 1/0 first."""
    out = set()
    for name, dtype in rows(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        f"WHERE TABLE_SCHEMA = '{SCHEMA}' AND TABLE_NAME = '{table}'"
    ):
        if str(dtype).lower() == "bit":
            out.add(str(name).lower())
    return out


def load_csv(csv_path: str, table: str, columns: dict, force: bool = False) -> dict:
    """Load one CSV into SC_Data.<table>: align columns, map ID->uid, append by uid."""
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        headers = [h.strip() for h in (reader.fieldnames or [])]
        data = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in reader]

    # Header -> real column: compare normalised first (strip spaces/case,
    # "Parent Item Id" -> parentitemid), then look up the alias table, because the
    # bundled headers and the SC_Data names differ by history.
    mapping, ignored = {}, []
    by_norm = {norm(c): c for c in columns}
    table_map = TABLE_MAP.get(norm(table), {})
    for h in headers:
        target = table_map.get(norm(h))
        if target and target in columns:
            mapping[h] = columns[target]
        elif h.upper() in KEY_HEADERS and "uid" in columns:
            mapping[h] = columns["uid"]
        elif norm(h) in by_norm:
            mapping[h] = columns[by_norm[norm(h)]]
        else:
            ignored.append(h)
    if not mapping:
        return {"table": table, "skipped": True, "reason": "no matching columns",
                "headers": headers, "ignoredHeaders": ignored}

    target_cols = list(mapping.values())

    # Keep only mappable columns and stage a file IRIS can read (header = target column)
    os.makedirs(STAGE_DIR, exist_ok=True)
    stage = os.path.join(STAGE_DIR, f"{table}.csv")
    bits = bit_columns(table)
    fills = FILL_FROM.get(norm(table), ())
    with open(stage, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(target_cols)
        for r in data:
            rec = {mapping[h]: r.get(h, "") for h in headers if h in mapping}
            for c, v in list(rec.items()):
                if c.lower() in bits:
                    rec[c] = BIT_VALUES.get(v.strip().upper(), v)
            for dest, src in fills:
                if not rec.get(columns.get(dest, dest)) and rec.get(columns.get(src, src)):
                    rec[columns.get(dest, dest)] = rec[columns.get(src, src)]
            w.writerow([rec.get(c, "") for c in target_cols])

    before = rows(f'SELECT COUNT(*) FROM {q(SCHEMA)}.{q(table)}')[0][0]
    if int(before) > 0:
        # Idempotent: skip a table that already has rows, so re-running never doubles data
        return {"table": table, "skipped": True, "reason": f"table already has {before} rows"}
    collist = ",".join(q(c) for c in target_cols)
    sql = (
        f"LOAD DATA FROM FILE '{stage}' INTO {q(SCHEMA)}.{q(table)}({collist}) "
        f'VALUES ({collist}) USING {{"from":{{"file":{{"header":"1"}}}}}}'
    )
    iris.sql.exec(sql)
    after = rows(f'SELECT COUNT(*) FROM {q(SCHEMA)}.{q(table)}')[0][0]
    try:
        shutil.rmtree(STAGE_DIR, ignore_errors=True)
    except Exception:
        pass
    return {"table": table, "sent": len(data), "loaded": int(after) - int(before),
            "ignoredHeaders": ignored, "stage": stage}


def load_all(dataset_dir: str = "/stormtrace/dataset", only=None, force: bool = False) -> dict:
    """Load the whole dataset in LOAD_ORDER and return a per-table result."""
    tables = sc_tables()
    files = {}
    for name in sorted(os.listdir(dataset_dir)):
        if name.lower().endswith(".csv"):
            t = resolve_table(name, tables)
            if t:
                files[t] = os.path.join(dataset_dir, name)

    results, order = [], [t for t in LOAD_ORDER if t in files] + \
                         [t for t in files if t not in LOAD_ORDER]
    if only:
        order = [t for t in order if t in only]
    truncate_failures = []
    if force:
        # Truncate in reverse foreign-key order (children first); one failure does not abort
        for table in reversed(order):
            try:
                iris.sql.exec(f'DELETE FROM {q(SCHEMA)}.{q(table)}')
            except Exception as exc:  # noqa: BLE001
                truncate_failures.append(f"{table}: {type(exc).__name__}")
    for table in order:
        cols = table_columns(table)
        results.append(load_csv(files[table], table, cols, force))
    return {"dataset": dataset_dir, "tables": len(files), "results": results,
            "truncateFailures": truncate_failures}


def counts() -> dict:
    """Row count per SC_Data table (used by the self-check)."""
    tables = sc_tables()
    out = {}
    for t in LOAD_ORDER:
        real = tables.get(norm(t))
        if not real:
            continue
        try:
            out[real] = int(rows(f'SELECT COUNT(*) FROM {q(SCHEMA)}.{q(real)}')[0][0])
        except Exception as exc:  # noqa: BLE001
            out[real] = f"ERR {exc}"
    return out


# ObjectScript call aliases (`_` is string concatenation there)
loadAll = load_all


def loadAllForce(dataset_dir: str = "/stormtrace/dataset"):
    return load_all(dataset_dir, force=True)
