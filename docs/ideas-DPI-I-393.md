# Implementing Ideas Portal DPI-I-393 — data that expires on its own

> Idea: *"Transient data support"* — https://ideas.intersystems.com/ideas/DPI-I-393
> Status at implementation time: `Community Opportunity`, marked by Benjamin De Boe on
> 2024-10-28, with a suggested approach in the comments: a `%Persistent` subclass, class
> parameters for the retention rule, and a scheduled purge.

## What the idea asks for and what we built

The idea asks for persistent classes whose rows retire themselves after a declared lifetime,
so that short-lived data (sensor samples, session state, staging rows) does not accumulate or,
worse, keep being read after it stopped being true.

StormTrace has exactly that problem. A humidity reading is only evidence about *now*: the storm
it describes is over in twelve hours. If a stale 90% RH sample stays in the table, the quality
hold it triggered never lifts and the packing kernel keeps withholding lots for weather that has
already passed.

So the implementation is narrow on purpose — **an expired row must not be readable**, not "a
framework for TTLs":

| Piece | Where |
|---|---|
| Declarative rule on the class | `Parameter TRANSIENTRULE = "12h"` on `StormTrace.Data.HumidityReading`, `"24h"` on `StormTrace.Data.DecisionDraft` |
| Rule → seconds, shared | `StormTrace.Persistent.Transient.RuleSeconds()` / `TTLSeconds()` — parses `<n><unit>` segments joined by `:` (`1h:10m` = 4200 s; units `s/m/h/d`) |
| Insert stamps its own expiry | `%OnBeforeSave`, so no caller can forget it |
| Expired rows are purged before any read | `PurgeExpired()`, called at the top of every list endpoint |
| Counts and the next expiry, for the UI | `CountLive()`, `CountExpired()`, `NextExpiry()` |

The second source of truth in the contest (Second-Source's TTL base class) is a general
framework; this one is the opinionated version: **expiry is anchored on when the reading was
taken, never on when it was uploaded**, so replaying yesterday's buffer does not resurrect it.

## Endpoints

| Route | Purpose |
|---|---|
| `GET /transient/status` | live / expired counts and the next expiry, per store |
| `GET /transient/rule?expr=1h:10m` | rule parser, `{"expr":"1h:10m","seconds":4200}`; bad input → HTTP 400 |
| `GET /readings`, `GET /readings/add?zone=&humidity=&ageHours=&source=` | sensor readings |
| `GET /drafts`, `GET /drafts/add?order=&verdict=&note=&ageHours=` | decision drafts |

```json
{"readings":{"rule":"12h","ttlSeconds":43200,"live":3,"expired":0,"nextExpiry":"2026-12-18 12:52:34"},
 "drafts":{"rule":"24h","ttlSeconds":86400,"live":0,"expired":0,"nextExpiry":""}}
```

`ageHours` exists so a reviewer can create the past without waiting for it. The dashboard shows
the same two rows under *"How fresh is the data behind these decisions"*.

## Four ObjectScript details that cost time

1. **`$ZDT` will not take a fractional `$HOROLOG`.** `$ZDT($HOROLOG-0.0416,3)` and
   `$ZDATETIME(...,3,1)` both throw `<ILLEGAL VALUE>`. All arithmetic goes through
   `$SYSTEM.SQL.Functions.DATEADD("second", n, $ZDT($HOROLOG,3))`.
2. **`%TimeStamp` assignment throws `<ILLEGAL VALUE>`** for the strings we build. Every time
   property is `%String(MAXLEN=19)` in `YYYY-MM-DD HH:MM:SS`, which also sorts correctly in SQL.
3. **`%SQL.Statement` has no `%ROWCOUNT`**, and `SELECT COUNT(*)` is read with `%GetData(1)`;
   a `MIN(...) AS x` alias is read as `tRS.x`. `%ExecDirect(.sc, arg)` parses the argument as SQL
   text, so literals are concatenated instead.
4. **CSP runs anonymous requests as `UnknownUser`.** Object access works, SQL does not:
   `User UnknownUser is not privileged for the operation`. `StormTrace.Install.Grant()` now also
   issues `GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA StormTrace_Data TO StormTraceDemo`.

## What it does not do

No background task. The contest image runs one container and a scheduled purge would be a
second thing to keep alive; purging on read has the property that matters here — a reader can
never observe an expired row. A production deployment would add the task for table hygiene, and
`PurgeExpired()` is already the method it would call.

## Proof

`tests/test_transient.sh` — 18 cases: rule parsing (`1h:10m`, `90m`, `2d`, `45s`, bad input),
declared rules and TTLs, a 13-hour reading that never appears in `/readings`, purge idempotency,
the 24-hour draft boundary, expiry anchored on reading time, and one regression check that the
packing kernel still returns 419.

```
$ bash tests/test_transient.sh
PASS=18 FAIL=0
```

`run_all.sh` check 11 repeats the decay round-trip on a cold start.
