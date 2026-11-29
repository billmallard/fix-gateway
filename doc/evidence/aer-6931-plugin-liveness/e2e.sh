#!/bin/sh
# BUS1 (AER-6931) end-to-end: a real gateway with dynon on a port that does
# not exist and a connection whose module does not exist; ask netfix for
# status.  Usage: e2e.sh <fix-gateway tree> <deps dir> <port>
TREE=$1; DEPS=$2; PORT=$3
W=$(mktemp -d)
cp -r "$TREE/src/fixgw/config/." "$W/"
cat > "$W/e2e.yaml" <<YAML
database file: "{CONFIG}/database.yaml"
auto start: true
connections:
  netfix:
    load: yes
    module: fixgw.plugins.netfix
    type: server
    host: 127.0.0.1
    port: $PORT
    buffer_size: 1024
    timeout: 1.0
  dynon:
    load: yes
    module: fixgw.plugins.dynon
    port: /dev/ttyNOPE
  broken:
    load: yes
    module: fixgw.plugins.no_such_plugin
YAML
PYTHONPATH="$TREE/src:$DEPS" python3 -m fixgw.server --config-file "$W/e2e.yaml" > "$W/gw.log" 2>&1 &
GW=$!
sleep 4
python3 - "$PORT" <<'PY'
import json, socket, sys
s = socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5)
s.sendall(b"@xstatus\n")
buf = b""
while not buf.endswith(b"\n"):
    buf += s.recv(65536)
d = json.loads(buf.decode().split(";", 1)[1])
for k in d:
    if k.startswith("Connection: "):
        print(k, json.dumps(d[k]))
PY
kill $GW; sleep 2; kill -9 $GW 2>/dev/null
echo "--- gateway log lines naming dynon or broken, or a traceback:"
grep -n -i -E "dynon|broken|Traceback|SerialException|Exception in thread" "$W/gw.log" | head -12
rm -rf "$W"
