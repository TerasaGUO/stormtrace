# SCO Community Edition defects found while building StormTrace

Environment: `containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3`,
namespace `SC`, official contest dataset loaded into `SC_Data`
(17 tables, 30,938 rows). Queries were executed from **Embedded Python** via
`iris.sql.exec()` inside a `%CSP.REST` request.

---

## ISSUE 1 — `GROUP BY` on a sorted (non-indexed) column fails with `<FRAMESTACK>` and cascading `SQLCODE=-52`

**Severity**: blocks ordinary reporting SQL. A `GROUP BY` that a reviewer would write in
the first five minutes of exploring the dataset simply does not run.

**Reproduce** (one line each, both fail):

```sql
SELECT "status", COUNT(*) FROM SC_Data."SalesShipment" GROUP BY "status"
SELECT "orderStatus", COUNT(*) FROM SC_Data."SalesOrder" GROUP BY "orderStatus"
```

Unquoted / aliased spellings fail identically:

```sql
SELECT status, COUNT(*)   FROM SC_Data.SalesShipment GROUP BY status
SELECT s."status", COUNT(*) FROM SC_Data."SalesShipment" s GROUP BY s."status"
```

**Observed error** (the last line is the informative one — the first is the real failure):

```
ERROR: %sqlcq.SC.cls100.1(9)  : <FRAMESTACK>lvtree^%qaqpnl :
ERROR: %sqlcq.SC.cls100.1(20) : SQLCODE=-52 : 'OPEN QRS' failed to compile …
ERROR: %sqlcq.SC.cls100.1(38) : SQLCODE=-52 : 'FETCH QRS' failed to compile …
...
irisbuiltins.SQLError: Exception caught during dSQL statement %Execute: %sqlcq.SC.cls100
```

The generated class is reported as *failing to compile*, but the trigger is inside the
generated class's runtime: `<FRAMESTACK>` in `lvtree^%qaqpnl` suggests a stack overflow
while the query tree is walked, and every subsequent cursor operation inherits the
broken state (`-52` on `OPEN`, `FETCH` **and** `CLOSE`).

**Scope measured** (same session, same dataset):

| Query | Rows scanned | Result |
|---|---:|---|
| `GROUP BY "status"` on `SalesShipment` | 4,204 | ❌ FRAMESTACK |
| `GROUP BY "transportMode"` on `SalesShipment` | 4,204 | ❌ FRAMESTACK |
| `GROUP BY "orderStatus"` on `SalesOrder` | 3,620 | ❌ FRAMESTACK |
| `GROUP BY "customerId"` on `SalesShipment` | 4,204 | ✅ |
| `GROUP BY "productId"` on `SalesShipmentLine` | 6,625 | ✅ |
| `GROUP BY "type"` on `Location` | 17 | ✅ |
| `GROUP BY "status"` on `ProductInventory` | 120 | ✅ |

So it is **not** row count and **not** identifier quoting. The pattern in our tests:
grouping on a column that has an index (`customerId`, `productId`) or on a tiny table
works; grouping on an unindexed, low-cardinality column (`status`, `transportMode`,
`orderStatus`) — i.e. a plan that has to sort — fails.

`GROUP BY 1` (ordinal) also runs, and this is the **more dangerous** variant: it returns

```
[['Shipped', 1379], ['Shipped', 1388], ['Shipped', 1437]]
```

— three rows, no `Delivered` at all, counts summing to 4,204. The truth is
270 `Shipped` / 3,934 `Delivered`. That is a silent wrong answer, so the ordinal form is
not a workaround either.

**Impact on StormTrace**: the three-layer split (504 / 270 / 3,934) is exactly a
`GROUP BY status` question. It is computed instead as two `COUNT(*) … WHERE`, which is
equivalent and is asserted against the offline CSV oracle in `run_all.sh`.

**Suggested fix / ask**: whatever `lvtree^%qaqpnl` recursion is doing for sort-based
grouping, it should not be able to overflow the stack on 4k rows; and a compile failure
inside a generated class should surface as one clean `SQLCODE`, not as `-52` on every
cursor verb.

---

## ISSUE 2 (minor) — a `%CSP.Response` object has no `Write` method

In `%CSP.REST` code, `Do %response.Write(stream.Read(stream.Size))` raises:

```
<METHOD DOES NOT EXIST> *Write,%CSP.Response
```

`Write` (the command) works; the object method does not exist, even though
`%response` is documented as a response object. Minor, but the natural first
attempt (write a file's bytes through the response object) fails with a message that
points at the caller rather than at the API.

**Workaround used**: `Do tFile.Rewind()` then `Write tFile.Read(tFile.Size)`.

---

## Not a defect, but worth documenting

* `$system.OBJ.LoadDir(path,"ck",.err)` does **not** recurse into subdirectories and still
  prints `Load finished successfully`. A whole package under `cls/StormTrace/` is
  silently skipped. Passing the 4th argument (`1`) enables recursion.
* The Community Edition image does **not** execute `/docker-entrypoint-initdb.d/*.script`;
  a first start is `healthy` with an empty database. Loading has to be triggered
  explicitly (see `run_all.sh`).
