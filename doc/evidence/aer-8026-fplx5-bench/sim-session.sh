#!/bin/sh
# sim-session.sh -- the QNAP side of a sim-bench session (SIM2, AER-4111).
# Runs in an agent container, where XPBENCH_TOKEN lives. The bench side
# (start/end hooks around the flight) is sim_follow.py. Contract:
# makerplane/processes/sim_bench.md.
#
#   sh sim-session.sh health
#   sh sim-session.sh submit <profile-name | path/to/profile.yaml> <ISSUE>   -> prints the session id
#   sh sim-session.sh status <sid>
#   sh sim-session.sh fetch  <sid> <outdir>   -> session.json, timeline.jsonl, truth.jsonl
#
# Exit: 0 ok, 2 usage, 3 no token, 4 the driver refused or is unreachable.
set -eu
XPB=${XPBENCH_URL:-http://10.110.10.167:8770}
die() { echo "sim-session: $2" >&2; exit "$1"; }
auth() { [ -n "${XPBENCH_TOKEN:-}" ] || die 3 "XPBENCH_TOKEN not set"; }
get() { curl -sf -m 30 -H "Authorization: Bearer $XPBENCH_TOKEN" "$XPB$1" || die 4 "GET $1 failed"; }

case "${1:-}" in
health)
  curl -sf -m 15 "$XPB/health" || die 4 "driver unreachable at $XPB" ;;
submit)
  [ $# -eq 3 ] || die 2 "submit <profile> <ISSUE>"
  auth
  if [ -f "$2" ]; then
    body=$(jq -n --rawfile y "$2" --arg i "$3" '{profile_yaml: $y, issue: $i}')
  else
    body=$(jq -n --arg p "$2" --arg i "$3" '{profile: $p, issue: $i}')
  fi
  r=$(curl -s -m 30 -X POST -H "Authorization: Bearer $XPBENCH_TOKEN" \
        -H "Content-Type: application/json" -d "$body" "$XPB/sessions") || die 4 "POST /sessions failed"
  sid=$(printf '%s' "$r" | jq -r '.id // empty')
  [ -n "$sid" ] || die 4 "driver refused: $r"
  echo "$sid" ;;
status)
  [ $# -eq 2 ] || die 2 "status <sid>"
  auth; get "/sessions/$2" ;;
fetch)
  [ $# -eq 3 ] || die 2 "fetch <sid> <outdir>"
  auth; mkdir -p "$3"
  get "/sessions/$2" > "$3/session.json"
  get "/sessions/$2/timeline" > "$3/timeline.jsonl"
  get "/sessions/$2/truth" > "$3/truth.jsonl"
  jq -c '{state, result: (.result | if . then {outcome, reason} else null end)}' "$3/session.json" 2>/dev/null || true
  wc -l "$3/truth.jsonl" ;;
*)
  sed -n '2,14p' "$0"; exit 2 ;;
esac
