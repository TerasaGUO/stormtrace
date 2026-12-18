# IPM module installation

StormTrace ships both as a Docker stack and as an IPM package. `module.xml` at the repo root
declares `stormtrace 1.0.2`; `zpm "load"` in the `SC` namespace produces the same
`StormTrace.*` classes the Docker bootstrap compiles, so the REST app behaves identically.

```
docker compose exec -T sco bash -c 'iris session IRIS -U SC < /docker-entrypoint-initdb.d/940-list-modules.script'
# → stormtrace  1.0.0  /opt/stormtrace-module
```

## Why the package needs a CPF merge first

In the SCO Community Edition 2026.1-1.7.3 image, `%IPM` exists in `%SYS` but is **not mapped
into `SC`**. Calling `zpm` there fails while resolving the module document class:

```
ERROR #5844: User defined document 'stormtrace.ZPM' not supported.
             No user defined document class in this namespace.
```

`merge.cpf` (one stanza, `[Map.SC]` / `Package_%IPM=IRISSYS`) publishes `%IPM` into `SC`.
Applied after IPM is installed, `zpm "load /opt/stormtrace-module"` then resolves
`stormtrace.ZPM` and installs the module.

## The three paths we tried, and the two that do not work

| Path | Result |
|---|---|
| `ISC_CPF_MERGE_FILE=/merge.cpf` as a container **environment variable** (merge at every boot) | **Broken.** On a fresh data directory the merge runs before the system finishes initialising; the first boot logs `An error was encountered while initializing the system / iris start exited 256`, and `%SYS` ends up with no IPM at all. Reverted. |
| Import the `%IPM` classes **physically** into `SC` (`$system.OBJ.LoadDir`) | **Broken.** `%IPM.ExtensionBase.ServerMenu.Interface is mapped from a database you do not have write permission on` — package mapping and physical import cannot coexist. `Too many errors`, aborted. |
| Install IPM into `%SYS`, merge the mapping into `SC`, then `zpm "load"` | **Works.** This is what `init/930-install-module.script` does. |

A fourth dead end worth recording: editing `/usr/irissys/iris.cpf` has no effect in this image,
because `ISC_DATA_DIRECTORY=/external/dur` and the live configuration is
`/external/dur/iris.cpf`.

## What the bootstrap script does

`init/930-install-module.script` runs during container start, before the REST app is exercised:

1. `zn "%SYS"` — the target namespace, no package mapping to fight.
2. If `%IPM.Main` is absent, load the two include files **individually**
   (`src/inc/IPM/Common.inc`, `Formatting.inc`). A `LoadDir` over `inc/` misses
   `%IPM.Formatting` and the class compile fails in bulk.
3. `LoadDir` the class directory **twice** — IPM classes reference each other in both
   directions, and one pass leaves compile-order errors.
4. `iris merge IRIS /merge.cpf` via `$ZF(-100,...)` — publishes `%IPM` into `SC`.
5. `zn "SC"` and `zpm "load /opt/stormtrace-module"`.

The IPM sources themselves are **not vendored**: the Dockerfile downloads
`intersystems/ipm` tag `v0.10.11` during the build (MIT licensed) into `/opt/ipm-src/src`, so the
repository carries no third-party code.

`init/940-list-modules.script` prints `zpm list` for verification; it ends with `halt`, otherwise
the session leaves an `<ENDOFFILE><ERRTRAP>` trailer. Because `zpm list` writes ANSI colour
codes, `run_all.sh` strips them (`sed 's/\x1b\[[0-9;]*m//g'`) before matching `stormtrace`.

## Verification

`run_all.sh` check 10 (`CHECK ipm module`) asserts that `zpm list` reports `stormtrace 1.0.2`
in `SC`. It is part of the eleven checks, so a cold start that loses IPM fails loudly instead
of quietly dropping the bonus:

```
$ bash run_all.sh
...
CHECK ipm module             ok    zpm list -> stormtrace 1.0.2 (installed in SC)
PASS=11 FAIL=0
```

The check needs the `docker` CLI on `PATH`; set
`export PATH="$HOME/.docker/bin:$PATH"` on Docker Desktop for macOS.

## Scope

The module installs the decision engine classes only. Data loading, the REST application and
the demo grants are `StormTrace.Install`'s job and are not part of the package: a `zpm install`
into an existing namespace is expected to leave the caller's data alone.

## One more trap when re-loading by hand

`zpm "load"` fails with `ERROR! SAX XML Parser Error: invalid document structure` if `module.xml`
is not readable by the `iris` user. `docker cp` keeps the source file's mode, so a `600` copy makes
`zpm` read an empty stream and blame the XML. Fix the mode, not the XML:

```
docker exec -u root stormtrace-sco chmod a+r /opt/stormtrace-module/module.xml
```

The image build sets this correctly; only a hand-copied `module.xml` hits it.
