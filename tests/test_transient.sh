#!/usr/bin/env bash
# Transient data tests (InterSystems Ideas DPI-I-393).
#
# A row lives exactly as long as its rule: 12h for sensor readings, 24h for decision drafts.
# Expired rows must disappear before anyone can read them, otherwise Sam decides on weather
# that already happened. Requires a running stack:  ./run_all.sh --check
set -uo pipefail
BASE="${STORMTRACE_URL:-http://localhost:52773/stormtrace}"
RUN="$(date +%s)"
PASS=0; FAIL=0

check() { # name got expected
  if [ "$2" = "$3" ]; then printf '  %-52s ok\n' "$1"; PASS=$((PASS+1));
  else printf '  %-52s FAIL (got %s, want %s)\n' "$1" "${2:-<empty>}" "$3"; FAIL=$((FAIL+1)); fi
}
q() { curl -sS --max-time 20 "$BASE$1"; }
j() { q "$1" | python3 -c "import json,sys;d=json.load(sys.stdin);print($2)" 2>/dev/null; }

echo "transient data tests -> $BASE"

# 1-5: the rule parser. A typo in TRANSIENTRULE must fail loudly, not silently never expire.
check "rule 1h:10m -> 4200s"        "$(j '/transient/rule?expr=1h:10m' 'd["seconds"]')" "4200"
check "rule 90m -> 5400s"           "$(j '/transient/rule?expr=90m' 'd["seconds"]')"     "5400"
check "rule 2d -> 172800s"          "$(j '/transient/rule?expr=2d' 'd["seconds"]')"      "172800"
check "rule 45s -> 45s"             "$(j '/transient/rule?expr=45s' 'd["seconds"]')"     "45"
check "bad rule rejected (HTTP 400)" \
  "$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/transient/rule?expr=12x")" "400"

# 6-8: the declared rules of the two shipped classes
check "readings use the 12h rule"   "$(j '/transient/status' 'd["readings"]["rule"]')"   "12h"
check "readings TTL is 43200s"      "$(j '/transient/status' 'd["readings"]["ttlSeconds"]')" "43200"
check "drafts use the 24h rule"     "$(j '/transient/status' 'd["drafts"]["rule"]')"     "24h"

# 9-12: a stale reading is never returned, a fresh one always is
q "/readings/add?zone=FRESH-$RUN&humidity=88&ageHours=1"  >/dev/null
q "/readings/add?zone=STALE-$RUN&humidity=91&ageHours=13" >/dev/null
check "13h reading counts as expired" "$(j '/transient/status' "d['readings']['expired'] >= 1")" "True"
check "fresh reading still live"      "$(j '/readings' "'FRESH-$RUN' in [r['zone'] for r in d]")" "True"
check "stale reading never returned"  "$(j '/readings' "'STALE-$RUN' not in [r['zone'] for r in d]")" "True"
check "purge is idempotent"           "$(j '/transient/status' "d['readings']['expired'] == 0")" "True"

# 13-16: the same rule applied to decision drafts, on a 24h clock
q "/drafts/add?order=SO-KEEP-$RUN&verdict=SWAP_LOT&ageHours=2"  >/dev/null
q "/drafts/add?order=SO-DROP-$RUN&verdict=HOLD_AND_NOTIFY&ageHours=25" >/dev/null
check "2h draft is still live"        "$(j '/drafts' "'SO-KEEP-$RUN' in [x['orderId'] for x in d]")" "True"
check "25h draft has expired"         "$(j '/drafts' "'SO-DROP-$RUN' not in [x['orderId'] for x in d]")" "True"
check "draft verdict is preserved"    "$(j '/drafts' "next((x['verdict'] for x in d if x['orderId']=='SO-KEEP-$RUN'), '')")" "SWAP_LOT"
check "drafts purge leaves no expired" "$(j '/transient/status' "d['drafts']['expired'] == 0")" "True"

# 17: expiry is anchored on when the reading was taken, not on when it was uploaded
exp_new=$(q "/readings/add?zone=ANCHOR-$RUN&humidity=70&ageHours=0" | python3 -c 'import json,sys;print(json.load(sys.stdin)["expiresAt"])' 2>/dev/null)
exp_old=$(q "/readings/add?zone=ANCHOR-$RUN&humidity=70&ageHours=11" | python3 -c 'import json,sys;print(json.load(sys.stdin)["expiresAt"])' 2>/dev/null)
check "an 11h-old reading expires sooner" "$([ "${exp_old:-z}" \< "${exp_new:-a}" ] && echo True || echo False)" "True"

# 18: the decision kernels are untouched by any of this (the contest numbers still hold)
check "packing kernel still 419"      "$(j '/packing?asOf=2026-12-11' 'd["packable"]')" "419"

echo
echo "PASS=$PASS FAIL=$FAIL"
exit "$FAIL"
