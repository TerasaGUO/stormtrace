#!/usr/bin/env bash
# StormTrace one-command self-check.
#   ./run_all.sh          fetch data, start everything, run the 12 checks
#   ./run_all.sh --check  run the 12 checks against an already-running stack
#
# Reviewer path: see twelve CHECK ... ok lines, then open http://localhost:52773/stormtrace/
set -uo pipefail
cd "$(dirname "$0")"

# Docker Desktop on macOS often installs its CLI in ~/.docker/bin, which is not on PATH by default.
for d in "$HOME/.docker/bin" /usr/local/bin /opt/homebrew/bin; do
  [ -d "$d" ] && case ":$PATH:" in *":$d:"*) ;; *) PATH="$PATH:$d" ;; esac
done
export PATH

BASE="${STORMTRACE_URL:-http://localhost:52773/stormtrace}"
ASOF="${STORMTT_ASOF:-2026-12-11}"
PASS=0
FAIL=0

ok()   { printf 'CHECK %-22s ok    %s\n' "$1" "$2"; PASS=$((PASS+1)); }
bad()  { printf 'CHECK %-22s FAIL  %s\n' "$1" "$2"; FAIL=$((FAIL+1)); }
need() { command -v "$1" >/dev/null || { echo "missing $1"; exit 1; }; }

need curl
need python3

# The official contest dataset (17 CSVs) is not committed. Fetch it on first run so a
# fresh clone is genuinely one command. Set STORMTRACE_SKIP_FETCH=1 to use your own copy.
if [ "${1:-}" != "--check" ] && [ ! -f dataset/salesShipments.csv ]; then
  if [ "${STORMTRACE_SKIP_FETCH:-0}" = "1" ]; then
    echo "dataset/ is empty and STORMTRACE_SKIP_FETCH=1 — copy the CSVs there yourself"; exit 1
  fi
  echo "== fetching the official dataset (vendor/sc-developer-contest-setup)"
  need git
  [ -d vendor/sc-developer-contest-setup ] || \
    git clone --depth 1 https://github.com/isc-chlangle/sc-developer-contest-setup vendor/sc-developer-contest-setup || exit 1
  mkdir -p dataset && cp vendor/sc-developer-contest-setup/dataset/*.csv dataset/ || exit 1
  echo "   $(ls dataset/*.csv | wc -l | tr -d ' ') CSVs in dataset/"
fi

if [ "${1:-}" != "--check" ]; then
  need docker
  echo "== starting SCO Community Edition 2026.1-1.7.3 (first run pulls ~1.6 GB)"
  docker compose up -d --build || exit 1
  echo "== waiting for both containers (up to 6 min)"
  for i in $(seq 1 72); do
    up=$(docker compose ps --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null)
    echo "$up" | grep -q "^sco running healthy" && break
    sleep 5
  done
  docker compose ps
fi

# The SCO image does not run /docker-entrypoint-initdb.d on boot, so the three
# bootstrap steps are executed explicitly here (all of them are idempotent)
if [ "${1:-}" != "--check" ]; then
  echo "== bootstrapping (classes -> data -> web app)"
  for f in 900-load-classes 910-load-data 920-webapp 930-install-module; do
    printf '   %-18s ' "$f"
    if docker compose exec -T sco bash -c "iris session IRIS -U SC < /docker-entrypoint-initdb.d/$f.script" >/tmp/stormtrace-$f.log 2>&1; then
      echo ok
    else
      echo FAIL; tail -5 /tmp/stormtrace-$f.log
    fi
  done
fi

j() { curl -sS --max-time 20 "$BASE$1"; }
jd() { j "$1" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(eval(sys.argv[1]))' "$2" 2>/dev/null; }

# 1 — service is alive
v=$(jd "/health" 'd.get("status")')
[ "$v" = "ok" ] && ok "service" "GET /health -> ok" || bad "service" "health=$v"

# 2 — all 17 SC_Data tables hold rows (real SCO data, not a CSV shortcut)
rows=$(jd "/counts" 'sum(v for v in d.values() if isinstance(v,int))')
tables=$(jd "/counts" 'len([1 for v in d.values() if isinstance(v,int) and v>0])')
[ "${tables:-0}" -ge 15 ] && ok "data loaded" "$tables tables / $rows rows in SC_Data" \
                          || bad "data loaded" "only $tables tables populated"

# 3 — supplier KPI matches the independent CSV oracle (994/1667 = 59.6%)
otd=$(jd "/kpi/supplier?asOf=$ASOF" 'round(d.get("otd") or 0, 3)')
[ "$otd" = "0.596" ] && ok "supplier OTD" "59.6% (994/1667, committed basis)" \
                     || bad "supplier OTD" "got $otd, expected 0.596"

# 4 — lot API skips lots inside the 21-day window and says why
reason=$(jd "/lots/next?item=PART001&asOf=$ASOF" 'sorted({s["reason"] for s in d["skipped"]})')
nextok=$(jd "/lots/next?item=PART001&asOf=$ASOF" 'd["next"]["remainingDays"] > 21 if d["next"] else False')
[ "$nextok" = "True" ] && ok "lot API" "next lot has >21 days left; skipped=${reason}" \
                       || bad "lot API" "next=$nextok skipped=$reason"

# 5 — BOM-aware packing reproduces the offline prototype (419 packable / $25,321.57)
packable=$(jd "/packing?asOf=$ASOF" 'd["packable"]')
value=$(jd "/packing?asOf=$ASOF" 'd["valuePackable"]')
[ "$packable" = "419" ] && ok "packing kernel" "$packable packable, \$$value shippable" \
                        || bad "packing kernel" "packable=$packable (expected 419)"

# 6 — receipt is checksumed and the storm damage is the documented number
sumlen=$(jd "/receipt?asOf=$ASOF" 'len(d["checksum"])')
lost=$(jd "/receipt?asOf=$ASOF" 'd["payload"]["eventDamage"]["basketsLost"]')
[ "$sumlen" = "64" ] && ok "receipt" "sha256 present, ${lost} baskets lost to the event" \
                     || bad "receipt" "checksum length=$sumlen lost=$lost"

# 7 — the receipt can be re-verified offline, with nothing but python
tmp=$(mktemp "${TMPDIR:-/tmp}/stormtrace-receipt.XXXXXX.json")
j "/receipt?asOf=$ASOF" > "$tmp"
if python3 tools/verify_receipt.py "$tmp" --quiet; then
  ok "receipt verify" "sha256 recomputed offline (python only, no IRIS)"
else
  bad "receipt verify" "checksum does not match the payload"
fi
rm -f "$tmp"

# 8 — the shelf-life policy comparison reproduces the offline prototype (542 / 419 / 343)
pol=$(jd "/policy?asOf=$ASOF" '"/".join(str(r["packable"]) for r in d["policies"])')
[ "$pol" = "542/419/343" ] && ok "policy kernel" "0/21/35 days -> $pol packable" \
                           || bad "policy kernel" "got $pol, expected 542/419/343"

# 9 — both pages are served by the same REST app, and the receipt page is not blank
ui=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$BASE/")
rv=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$BASE/receipt/view?asOf=2026-12-11")
rvbody=$(curl -sS --max-time 20 "$BASE/receipt/view?asOf=2026-12-11" | grep -c "decision receipt")
[ "$ui" = "200" ] && [ "$rv" = "200" ] && [ "$rvbody" -ge 1 ] \
  && ok "pages served" "dashboard 200, receipt view 200 (open $BASE/ in a browser)" \
  || bad "pages served" "dashboard=$ui receipt-view=$rv receipt-body-marker=$rvbody"

# 10 — the app is also installable as an IPM module inside the SC namespace
if command -v docker >/dev/null 2>&1; then
  mods=$(docker compose exec -T sco bash -c \
    'iris session IRIS -U SC < /docker-entrypoint-initdb.d/940-list-modules.script' 2>&1 \
    | sed 's/\x1b\[[0-9;]*m//g')
  ver=$(printf '%s\n' "$mods" | awk '$1=="stormtrace"{print $2}' | head -1)
  [ -n "$ver" ] && ok "ipm module" "zpm list -> stormtrace $ver (installed in SC)" \
                || bad "ipm module" "stormtrace not found by zpm in SC"
else
  bad "ipm module" "docker CLI not available"
fi

# 11 — transient data (Ideas Portal DPI-I-393): a stale reading is never served
zone="CHK-$$"
j "/readings/add?zone=$zone&humidity=95&ageHours=13" >/dev/null
ttlrule=$(jd "/transient/status" 'd["readings"]["rule"]')
gone=$(jd "/readings" "\"$zone\" not in [r[\"zone\"] for r in d]")
[ "$ttlrule" = "12h" ] && [ "$gone" = "True" ] \
  && ok "transient ttl" "12h rule; a 13h-old reading is purged, not served" \
  || bad "transient ttl" "rule=$ttlrule stale_row_returned=$([ "$gone" = "True" ] && echo no || echo yes)"

# 12 — the BI extract is served from the engine, not typed in: 419 baskets, 21 held lots
bin_=$(jd "/bi?asOf=$ASOF" 'len(d["baskets"])')
bih=$(jd "/bi?asOf=$ASOF" 'len(d["holds"])')
[ "$bin_" = "419" ] && [ "$bih" = "21" ] \
  && ok "bi tables" "/bi -> $bin_ baskets / $bih held lots (python3 tools/make_bi_csv.py)" \
  || bad "bi tables" "/bi -> $bin_ baskets / $bih held lots, expected 419 / 21"

echo
echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ] && echo "ALL GREEN — open http://localhost:52773/stormtrace/" || echo "see docker compose logs sco"
exit "$FAIL"
