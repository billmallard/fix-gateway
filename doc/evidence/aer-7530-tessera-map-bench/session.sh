# AER-7530 (TESS9) bench hooks.  sh session.sh start | stop
# start: under the bench lock, back up the live fixgw tessera.yaml and pyEfis's
#        active bindings and managed screen, then
#        - cut the Tessera rail to the MAP page alone (no script can tap the rail);
#        - add pyEfis's MAPCTL2 bindings (TSBTN{id}53 to 61) from its shipped
#          default.yaml.dist to the active bindings, which predate them;
#        - bind the live map to the map keys (layer_keys MAP, map_style_key,
#          nexrad_key, flight_category_key), which the served screen does not;
#        restart pyEfis and fixgw.  The bench fixgw must be on the AER-7530 branch.
# stop:  restore every file from the backup (rm and a fresh copy, then cmp),
#        restart pyEfis and fixgw.
D=$(cd "$(dirname "$0")" && pwd)
PY=${PY:-$HOME/pyefis-venv/bin/python}
F=$HOME/makerplane/fixgw/config
P=$HOME/makerplane/pyefis/config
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
        "'"$PY"'" - "'"$F"'" "'"$P"'" <<EOF
import re, sys, yaml
f, p = sys.argv[1], sys.argv[2]
t = f + "/connections/tessera.yaml"
lines = open(t).read().split("\n")
i = next(n for n, l in enumerate(lines) if l.startswith("  pages:"))
j = i + 1
while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
    j += 1
lines[i + 1:j] = ["    - file: tessera/map.yaml  # AER-7530 bench run: the MAP page alone"]
open(t + ".new", "w").write("\n".join(lines))
b = p + "/databindings/default.yaml"
cur = open(b).read()
assert list(yaml.safe_load(cur)) == ["items"]
dist = open(p + "/databindings/default.yaml.dist").read()
blocks = re.findall(r"(  - key: TSBTN\{id\}(?:5[3-9]|6[01])\b.*?)(?=\n  - key:|\n  #|\Z)", dist, re.S)
assert len(blocks) == 9, len(blocks)
open(b + ".new", "w").write(cur.rstrip("\n") + "\n# AER-7530 bench run: MAPCTL2 bindings from default.yaml.dist\n" + "\n".join(blocks) + "\n")
m = p + "/screens/managed.yaml"
s = open(m).read()
k = re.search(r"\n( +)range_key: MAPRANGE\n", s)
ind = k.group(1)
add = "".join("%s%s  # AER-7530 bench run\n" % (ind, x) for x in (
    "layer_keys: MAP", "map_style_key: MAPSTYLE", "nexrad_key: MAPRADAR",
    "flight_category_key: MAPMETAR"))
s = s[:k.end()] + add + s[k.end():]
open(m + ".new", "w").write(s)
EOF
        for f in '"$FILES"'; do
            "'"$PY"'" -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" "$f.new"
            rm -f "$f"; mv "$f.new" "$f"
        done
    '
    say "start: rail cut to MAP, MAPCTL2 bindings added, live map bound to the map keys"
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
