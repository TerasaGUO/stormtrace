# StormTrace — after the humidity alert, what happens to the baskets?

> Entry for the InterSystems Programming Contest: **Holiday Rush Supply Chain**.
> Runs on Supply Chain Orchestrator Community Edition 2026.1 with one command.
> `./run_all.sh` builds the containers, loads the official dataset into `SC_Data`, bootstraps the REST app and prints eleven green checks.

## TL;DR

- **What it is** — a decision engine on Supply Chain Orchestrator Community Edition 2026.1 that answers what
  happens *after* a humidity alert, not just which lots are damp.
- **What goes in / what comes out** — one humidity event in; every open basket gets one of three verdicts
  (ship as-is / swap the lot / hold and notify) across in stock, in transit and delivered, with a dollar value
  and a sha256 receipt any reviewer can recompute offline.
- **Headline numbers (as of 2026-12-11)** — 419 packable order lines before the storm, 393 after; net loss
  **26 baskets / $2,692.80**; of the 419, **243 ship as-is, 123 swap the lot, 53 hold and notify**.
- **Run it** — `./run_all.sh` with Docker + `python3` only (no SCO licence, no manual setup), then open
  `http://localhost:52773/stormtrace/`; the script prints eleven checks and all eleven must read `ok`.
- **Verify without a database** — `python3 tools/verify_receipt.py receipts/sco-receipt-2026-12-11.json`
  recomputes the checksum from the JSON alone and exits non-zero if anything was edited.

## Bonus Table

Rows marked `+` are claimed for this contest; blank rows are not claimed.

| Bonus Title | Proof | Added |
|---|---|---|
| Build Your Own Dataset | `bonus-dataset/` — synthetic warehouse zones, hourly humidity per zone and the storm log that drives the humidity event, regenerated offline by `tools/make_dataset.py` (fixed seed). Extends the official CrunchCo snapshot, which has no zones and no weather; every consumer labels it `zoneSource = synthetic`. | + |
| Business Intelligence Visualization | | |
| Embedded Python | The whole decision engine (`src/py/stormtrace/engine.py`, SQL included) runs as Embedded Python inside IRIS. `src/cls/StormTrace/API.cls` imports it with `##class(%SYS.Python).Import("stormtrace.engine")` and holds no business logic of its own. | + |
| Docker Container Usage | `docker-compose.yml` + `run_all.sh`: fetches the official dataset, builds the SCO CE 2026.1-1.7.3 image, loads 17 CSVs / 30,938 rows into `SC_Data`, registers the REST app, installs the IPM module and prints eleven checks. Cold start measured 235 s, second run 34 s (idempotent). | + |
| IPM Package Deployment | `module.xml` declares `stormtrace 1.0.0`; the container installs IPM v0.10.11 into `%SYS` at boot, publishes `%IPM` into `SC` through `merge.cpf`, then `zpm "load"`. `run_all.sh` check 10 asserts `zpm list` reports the module. Why each alternative fails: [`docs/ipm.md`](docs/ipm.md). | + |
| Online Demo | | |
| Implement an InterSystems Community Idea | [#DPI-I-393 Transient data support](https://ideas.intersystems.com/ideas/DPI-I-393): `StormTrace.Persistent.Transient` gives any class a `TRANSIENTRULE` (12h for sensor readings, 24h for decision drafts); expiry is stamped on insert, anchored on when the reading was taken, and expired rows are purged before they can be read — so a stale 90% RH sample cannot keep lots on hold for a storm that already passed. [`docs/ideas-DPI-I-393.md`](docs/ideas-DPI-I-393.md) | + |
| Find a Bug in Supply Chain Orchestrator | Two reproducible defects, both filed with reproduction steps and measured scope: [#94 — `GROUP BY` on an unindexed low-cardinality column fails to compile its generated class (`<FRAMESTACK>lvtree^%qaqpnl`), and `GROUP BY 1` silently returns 3 wrong rows](https://github.com/intersystems-community/sco-bug-reports/issues/94) and [#95 — `%CSP.Response` has no `Write()` method](https://github.com/intersystems-community/sco-bug-reports/issues/95). Longer write-up with the full query matrix: [`docs/sco-issues.md`](docs/sco-issues.md). | + |
| Complete the Survey | Completed the SCO contest participant questionnaire (https://forms.cloud.microsoft/r/AGuRKF5Jpn) on 2026-12-17, including the two defects above and the Community Edition onboarding gaps. | + |
| First Article on Developer Community | Published 2026-12-17: [The hour after the humidity alert: turning one weather event into shipping decisions on SCO](https://community.intersystems.com/post/hour-after-humidity-alert-turning-one-weather-event-shipping-decisions-sco) — the data limits, the three-layer decision, and the receipt. | + |
| Second Article on Developer Community | | |
| Video | | |

## The gap this fills

Most holiday-rush entries stop at the same place: a humidity alert opens an issue and lists
the affected lots. **StormTrace answers the question that comes next.** On the Monday morning
after the storm you do not only need to know which cookies are damp — you need to know
**which baskets can still be packed, which trucks can still be stopped, and which stores have
to be told**.

One humidity event goes in; a three-layer, dollar-quantified decision comes out — plus a
**receipt** any reviewer can recompute offline with a single command.

| Layer | What you can still do | Deterministic? |
|---|---|---|
| In stock (504 orders) | swap the lot / hold / re-promise | yes, fully recomputable |
| In transit (270 shipments) | intercept or notify the store | yes (ETA based) |
| Delivered (3,934 shipments) | tell the store, close the loop | estimate only, clearly labelled |

![StormTrace dashboard](docs/img/ui-top.png)

## What it produces (as of 2026-12-11)

**Before the storm** — 916 open order lines: 419 packable, 497 blocked, $25,321.57
shippable. The bottleneck is PART001 / candy canes (265 baskets), then PART004 (232) and
PART008 (32) — exactly the humidity-sensitive categories.

**After a 12-hour, 90% RH spike over the candy and cookie zones:**

| | Packable | Blocked | Value shippable |
|---|---:|---:|---:|
| Before the storm | 419 | 497 | $25,321.57 |
| After the storm | 393 | 523 | $24,045.99 |
| **Net loss caused by the event** | **−26 baskets** | | **−$2,692.80** |

![Verdicts per basket](docs/img/ui-verdicts.png)

Of the 419 baskets that were shippable, **243 ship as-is, 123 are recovered by swapping lots,
53 are held and the store re-promised**. 21 lots / 28,561 units went on quality hold (a
further expired lot never reaches the hold list — it is already blocked by the expiry rule,
and counting it twice would inflate the number).

The 21-day rule is a policy, not a law, so `GET /policy` prices it:

| Shelf-life window | Packable | Value shippable | Δ vs loosest |
|---|---:|---:|---:|
| 0 days ("not expired") | 542 | $31,485.34 | — |
| 21 days (default) | 419 | $25,321.57 | −123 baskets / −$6,163.77 |
| 35 days (conservative) | 343 | $21,514.83 | −199 baskets / −$9,970.51 |

The looser policy is not free: it ships lots the stores cannot sell through. **That trade-off
is the decision; StormTrace does the arithmetic and shows the price of each answer.**

## Readings age, decisions do not

The humidity reading is evidence about *now*: twelve hours later the storm it describes is
over. If that row stays in the table, the quality hold it triggered never lifts and the packing
kernel keeps withholding lots for weather that already happened. So sensor readings carry a
`12h` retention rule and decision drafts `24h`, declared on the class
(`Parameter TRANSIENTRULE`), stamped at insert against the moment the reading was **taken**, and
purged before any read can see them.

![Freshness panel](docs/img/ui-freshness.png)

This implements Ideas Portal [#DPI-I-393](https://ideas.intersystems.com/ideas/DPI-I-393);
how it is wired and what ObjectScript fought back: [`docs/ideas-DPI-I-393.md`](docs/ideas-DPI-I-393.md).

## Quick start (one command)

Requires Docker and `python3`. Nothing else — no SCO licence, no manual setup.

```bash
git clone https://github.com/TerasaGUO/stormtrace.git && cd stormtrace
./run_all.sh          # fetch data + build + load + bootstrap + 11 checks (~5 min first time)
open http://localhost:52773/stormtrace/
```

`run_all.sh` prints one line per check; all eleven must read `ok`:

```
CHECK service                ok    GET /health -> ok
CHECK data loaded            ok    17 tables / 30938 rows in SC_Data
CHECK supplier OTD           ok    59.6% (994/1667, committed basis)
CHECK lot API                ok    next lot has >21 days left; skipped=['ZERO_QTY']
CHECK packing kernel         ok    419 packable, $25321.57 shippable
CHECK receipt                ok    sha256 present, 26 baskets lost to the event
CHECK receipt verify         ok    sha256 recomputed offline (python only, no IRIS)
CHECK policy kernel          ok    0/21/35 days -> 542/419/343 packable
CHECK ui served              ok    GET http://localhost:52773/stormtrace/ -> 200
CHECK ipm module             ok    zpm list -> stormtrace 1.0.0 (installed in SC)
CHECK transient ttl          ok    12h rule; a 13h-old reading is purged, not served
```

Already have the stack up? `./run_all.sh --check` runs only the eleven checks.

The official dataset is not committed (4.5 MB, and it is not ours to redistribute).
`run_all.sh` clones the public starter repo into `vendor/` and copies the CSVs on first run.

## Verify a receipt with no database

```bash
python3 tools/verify_receipt.py receipts/sco-receipt-2026-12-11.json
# checksum ok, 26 baskets lost, 21 lots on hold -> exit 0
```

Edit any number in the JSON and it exits non-zero. The verifier is pure standard library: no
IRIS, no Docker, no network.

## How it is built

```
src/py/stormtrace/engine.py     the whole decision engine (Embedded Python, in-process in IRIS)
src/py/stormtrace/loader.py     LOAD DATA loader: 17 CSVs -> SC_Data, idempotent
src/py/stormtrace/jsonutil.py   minimal dict/list -> JSON, so ObjectScript never builds JSON
src/cls/StormTrace/API.cls      %CSP.REST router: 20 routes, nothing else
src/cls/StormTrace/Persistent/Transient.cls  retention rule base class (Ideas DPI-I-393)
src/cls/StormTrace/Data/HumidityReading.cls  sensor readings, 12h rule
src/cls/StormTrace/Data/DecisionDraft.cls    decision drafts, 24h rule
src/cls/StormTrace/Install.cls  role, schema grant, anonymous web app (idempotent)
src/cls/StormTrace/Loader.cls   ObjectScript entry point for the loader
src/ui/index.html               single-page dashboard, no build step, no framework
module.xml                      IPM package definition (stormtrace 1.0.0)
merge.cpf                       publishes %IPM into SC so zpm can install the module
init/                           900 classes -> 910 data -> 920 web app -> 930 IPM module
tests/test_lots.sh              14 boundary cases for the 21-day rule
tests/test_transient.sh         18 cases: retention rules, expiry, purge idempotency
tools/make_dataset.py           regenerates bonus-dataset/ (fixed seed, reproducible)
tools/verify_receipt.py         offline receipt verifier
bonus-dataset/                  synthetic zones + hourly humidity + storm log
receipts/                       emitted decision receipts (checksumed)
```

`StormTrace.API` maps routes to `engine.py` and serialises the return value; all logic,
including the SQL, lives in Python. Rewriting a module and restarting the container is the
whole edit-run loop — no compile step for the engine.

Endpoints: `/` and `/ui` (dashboard), `/health`, `/counts`, `/schema`, `/kpi/supplier`,
`/lots/next`, `/packing`, `/policy`, `/trace`, `/receipt`, `/dashboard`, `/transient/status`,
`/transient/rule`, `/readings`, `/readings/add`, `/drafts`, `/drafts/add`, plus `/probe` and
`/dbg` for diagnosis. Contracts and real response samples: [`docs/api.md`](docs/api.md).

## Docs

| File | What is in it |
|---|---|
| [`docs/rules.md`](docs/rules.md) | the rule specification (`ruleVersion 2026.12-d0`) — single source of truth, and what the receipt version points at |
| [`docs/api.md`](docs/api.md) | every endpoint, parameters, real response samples |
| [`docs/security.md`](docs/security.md) | why the REST app is anonymous, what the role can actually do, what is deliberately not exposed |
| [`docs/sco-issues.md`](docs/sco-issues.md) | two defects found in SCO while building this, with reproductions |
| [`docs/ipm.md`](docs/ipm.md) | how `zpm "load"` is made to work in `SC`, and the three approaches that do not |
| [`docs/ideas-DPI-I-393.md`](docs/ideas-DPI-I-393.md) | the Community Idea implemented, the ObjectScript details it cost, its limits |

## Honest limitations

- **The IPM module takes a detour to work.** `zpm` is unusable in `SC` until `%IPM` is mapped there,
  and mapping it at boot from an environment variable breaks the first start of a fresh data directory.
  The module is therefore installed during the bootstrap script (`init/930-install-module.script`),
  after the system is up. It is a workaround, and [`docs/ipm.md`](docs/ipm.md) records the failures.
- **Transient rows purge on read, not on a schedule.** No background task runs; the guarantee is
  that a reader never sees an expired row, not that the table is empty at any given instant.
- `salesShipmentLines` has **no lot reference**, so historical basket→lot links cannot be
  reconstructed. Only forward allocation is deterministic; anything already shipped is
  labelled `allocationSource = simulated(FEFO)`, in the UI and in the receipt.
- The dataset has **no warehouse zones and no weather**. Zone mapping and sensor readings ship
  as a declared synthetic dataset (`zoneSource = synthetic`), which is the reason the
  synthetic-data bonus applies at all.
- `Is Alternate` is `NO` on every BOM row, so StormTrace swaps **lots**, never ingredients.
- 380 of 6,625 shipment lines carry `Quantity = 0`. They are treated as placeholders and never
  counted as shipped.
- The three layers use different units on purpose (orders vs shipments); the payload carries a
  `unitNote` so no reader can add them up by accident.

## License

MIT — see [LICENSE](LICENSE).
