# Security model (and why the demo is deliberately open)

StormTrace is a demo a judge has to be able to open in a browser with **zero setup**.
That requirement fights the default SCO security posture, which denies everything to
unauthenticated callers. This page records exactly what was opened, why, and what a
production deployment would change.

## What the demo does

`init/920-webapp.script` (run by `run_all.sh`) creates three things:

| Object | Setting | Why |
|---|---|---|
| Role `StormTraceDemo` | resources `%DB_SC:RW,%DB_IRISSYS:R,%DB_IRISLIB:R,%DB_IRISTEMP:RW`, **no** granted roles | the smallest set that lets dynamic SQL run in namespace `SC` |
| User `UnknownUser` | `Roles = StormTraceDemo` | a web app with `AutheEnabled=64` executes unauthenticated requests *as `UnknownUser`* |
| Web app `/stormtrace` | `NameSpace=SC`, `DispatchClass=StormTrace.API`, `AutheEnabled=64` (`Allow Unauthenticated`), `Type=2` | so `http://localhost:52773/stormtrace/` just works |

Plus one SQL grant on the data itself:

```sql
GRANT SELECT ON SCHEMA SC_Data TO StormTraceDemo
```

### Two traps worth knowing (both cost hours)

1. **A database resource is not an SQL privilege.** `%DB_SC:RW` on the role was not
   enough: `iris.sql.exec()` still failed with
   `User UnknownUser is not privileged for the operation`. Table privileges in IRIS
   are a separate axis, so the grant above is mandatory. It is `SELECT` only —
   the engine never writes to `SC_Data`.
2. **You cannot put role names into `Security.Users` by string.** Writing
   `u("Roles")="StormTraceDemo"` and calling `Modify()` silently keeps whatever was
   there. The role has to exist first (`Security.Roles.Create(name, description,
   resources, grantedRoles)` — four positional arguments, not a properties array),
   and only then does assigning it take effect.

`%DB_SC` must be **RW**, not `R`: dynamic SQL materialises a temporary routine in the
namespace, which is a write. That is also why `%DB_IRISTEMP:RW` is in the list.

## What this means for a reviewer

* The demo is **read-only over `SC_Data`** — every endpoint is a `SELECT`.
  The only writes in the whole project happen once, in `910-load-data`, executed by
  the container's own `irisowner`-owned session during bootstrap.
* The REST app is **not** a general SQL gateway: `/probe?q=…` accepts one statement and
  is there for diagnostics; it is the one endpoint you would delete first in production
  (it is how the `GROUP BY` bug in [`sco-issues.md`](sco-issues.md) was found).
* No credentials are stored in the repo. There is no superuser password anywhere:
  bootstrap runs through `iris session IRIS -U SC` inside the container, which is
  exactly the privilege the container's own process already has.

## What a production deployment would change

1. `AutheEnabled=0` + a real user/role, or OAuth through the web gateway; drop the
   `UnknownUser` role assignment entirely.
2. Revoke `%DB_IRISSYS:R` — it is only there so `%CSP.REST` can read its own class
   metadata; a packaged app with a dedicated role usually manages without it.
3. Replace `GRANT SELECT ON SCHEMA` with per-table grants limited to the seven tables
   the engine actually reads (`SalesOrder`, `SalesOrderLine`, `SalesShipment`,
   `SalesShipmentLine`, `ProductInventory`, `BOM`, `Product`).
4. Remove `/probe` and `/dbg`.
5. Put the checksum key (if receipts ever need signing rather than self-verifying)
   outside the container.

The receipt itself is **not** an authorization artefact: it is a self-describing JSON
whose `checksum` proves the payload was not edited after generation. Anyone can
recompute it with `python3 tools/verify_receipt.py <file>`; nothing secret is involved.
