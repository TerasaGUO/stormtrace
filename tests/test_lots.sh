#!/usr/bin/env bash
# Lot API boundary tests — 12 cases, mirrors the acceptance table (A-2) in the plan.
# Requires a running stack:  ./run_all.sh --check  (or docker compose up -d)
set -uo pipefail
BASE="${STORMTRACE_URL:-http://localhost:52773/stormtrace}"
PASS=0; FAIL=0

check() { # name expression-value expected
  if [ "$2" = "$3" ]; then printf '  %-46s ok\n' "$1"; PASS=$((PASS+1));
  else printf '  %-46s FAIL (got %s, want %s)\n' "$1" "$2" "$3"; FAIL=$((FAIL+1)); fi
}
q() { curl -sS --max-time 20 "$BASE$1"; }
f() { q "$1" | python3 -c "import json,sys;d=json.load(sys.stdin);print($2)" 2>/dev/null; }

echo "lot API boundary tests -> $BASE"

# 1-2: an item with only healthy lots
check "PART001 next exists"              "$(f '/lots/next?item=PART001&asOf=2026-12-11' 'd["next"] is not None')" "True"
check "PART001 next has >21 days"        "$(f '/lots/next?item=PART001&asOf=2026-12-11' 'd["next"]["remainingDays"]>21')" "True"

# 3: the 21-day boundary — a 22-day lot is usable at 21, skipped at 25
check "PART002 22-day lot usable @21"    "$(f '/lots/next?item=PART002&asOf=2026-12-11&minDays=21' 'any(u["remainingDays"]==22 for u in d["usable"])')" "True"
check "PART002 22-day lot skipped @25"   "$(f '/lots/next?item=PART002&asOf=2026-12-11&minDays=25' 'any(u["remainingDays"]==22 for u in d["skipped"])')" "True"

# 4-5: expired and short-dated are both reported, with reasons
check "PART004 reports EXPIRED"          "$(f '/lots/next?item=PART004&asOf=2026-12-11' '"EXPIRED" in {s["reason"] for s in d["skipped"]}')" "True"
check "PART004 reports SHORT_DATED"      "$(f '/lots/next?item=PART004&asOf=2026-12-11' '"SHORT_DATED" in {s["reason"] for s in d["skipped"]}')" "True"

# 6: FEFO order — next is the earliest expiration among usable lots
check "next is earliest usable lot"      "$(f '/lots/next?item=PART004&asOf=2026-12-11' 'd["next"]["expiration"]==min(u["expiration"] for u in d["usable"])')" "True"

# 7: minDays=0 still skips expired stock
check "minDays=0 still skips expired"    "$(f '/lots/next?item=PART016&asOf=2026-12-11&minDays=0' 'all(s["reason"]!="EXPIRED" or s["remainingDays"]<0 for s in d["skipped"])')" "True"

# 8: unknown item returns null, not an error
check "unknown item -> next is null"     "$(f '/lots/next?item=NOPE-999&asOf=2026-12-11' 'd["next"] is None')" "True"

# 9: impossible threshold -> nothing usable
check "minDays=999 -> no usable lot"     "$(f '/lots/next?item=PART001&asOf=2026-12-11&minDays=999' 'd["usable"]==[]')" "True"

# 10: time matters — a later as-of expires previously usable lots
# 2029-01-01 is past every lot's expiry in the dataset -> everything lands in skipped(EXPIRED)
check "as-of past every lot -> no next"  "$(f '/lots/next?item=PART001&asOf=2029-01-01' 'd["next"] is None and any(s["reason"]=="EXPIRED" for s in d["skipped"])')" "True"

# 11-12: contract shape
check "ruleVersion present"              "$(f '/lots/next?item=PART001&asOf=2026-12-11' 'd["ruleVersion"]=="2026.12-d0"')" "True"
check "every skipped row has lot+reason" "$(f '/lots/next?item=PART004&asOf=2026-12-11' 'all(s.get("lot") and s.get("reason") for s in d["skipped"])')" "True"

# extra: bad date is rejected rather than silently defaulted
check "invalid asOf -> error payload"    "$(f '/lots/next?item=PART001&asOf=12-11-2026' '"error" in d')" "True"

echo "  PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
