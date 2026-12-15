# AER-7613 (AIRSP5) bench hooks, after MAPCTL3's (aer-7532-tessera-tfc-bench).
#   sh session.sh start | stop
# start: under the bench lock, back up the live fixgw tessera.yaml and pyEfis's
#        active bindings and managed screen, then
#        - cut the Tessera rail to the MAP page alone (no script can tap the rail);
#        - add pyEfis's AIRSPACE binding (TSBTN{id}63) from binding.yaml, the
#          block on the pyEfis AIRSP5 branch; the bench's pyEfis is on dev;
#        - point the live map at the airspace pack AIRSP4's run left on the
#          bench (airspace_db_path); the served screen has none;
#        restart pyEfis and fixgw.  The bench fixgw must be on the AER-7613 branch.
# stop:  restore every file from the backup (rm and a fresh copy, then cmp),
#        restart pyEfis and fixgw.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
F=$HOME/makerplane/fixgw/config
P=$HOME/makerplane/pyefis/config
PACK=${PACK:-$HOME/bench-scratch/aer7590/airspace-conus-2612.sqlite}
FILES="$F/connections/tessera.yaml $P/databindings/default.yaml $P/screens/managed.yaml"
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$D/session.log"; }
restart() {
    systemctl --user restart pyefis.service
    sudo -n systemctl restart fixgw.service 2>/dev/null || systemctl restart fixgw.service
    sleep 12
    say "$1: pyefis $(systemctl --user is-active pyefis.service), fixgw $(systemctl is-active fixgw.service)"
}
case "$1" in
start)
    mkdir -p "$D/backup"
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        set -e
        for f in '"$FILES"'; do cp -p "$f" "'"$D"'/backup/$(basename $f)"; done
        "'"$PY"'" - "'"$F"'" "'"$P"'" "'"$D"'" "'"$PACK"'" <<EOF2
import re, sys, yaml
f, p, d, pack = sys.argv[1:5]
t = f + "/connections/tessera.yaml"
lines = open(t).read().split("\n")
i = next(n for n, l in enumerate(lines) if l.startswith("  pages:"))
j = i + 1
while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
    j += 1
lines[i + 1:j] = ["    - file: tessera/map.yaml  # AER-7613 bench run: the MAP page alone"]
open(t + ".new", "w").write("\n".join(lines))
b = p + "/databindings/default.yaml"
cur = open(b).read()
assert list(yaml.safe_load(cur)) == ["items"]
assert "TSBTN{id}63" not in cur
block = open(d + "/binding.yaml").read().rstrip("\n")
open(b + ".new", "w").write(cur.rstrip("\n") + "\n# AER-7613 bench run: the AIRSPACE binding from the pyEfis AIRSP5 branch\n" + block + "\n")
m = p + "/screens/managed.yaml"
s = open(m).read()
assert "airspace_db_path" not in s
k = re.search(r"\n( +)layer_keys: MAP\n", s)
s = s[:k.end()] + "%sairspace_db_path: %s  # AER-7613 bench run\n" % (k.group(1), pack) + s[k.end():]
open(m + ".new", "w").write(s)
EOF2
        for f in '"$FILES"'; do
            "'"$PY"'" -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "$f.new"
            rm -f "$f"; mv "$f.new" "$f"
        done
    '
    say "start: rail cut to MAP, AIRSPACE binding added, live map pointed at the airspace pack"
    restart start
    ;;
stop)
    flock -w 900 /tmp/pyefis-bench.lock sh -c '
        for f in '"$FILES"'; do
            rm -f "$f"; cp -p "'"$D"'/backup/$(basename $f)" "$f"
            cmp "'"$D"'/backup/$(basename $f)" "$f" || echo "RESTORE MISMATCH $f"
        done
    ' | tee -a "$D/session.log"
    say "stop: files restored"
    restart stop
    ;;
esac
