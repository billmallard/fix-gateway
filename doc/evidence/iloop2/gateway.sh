#!/bin/sh
# ILOOP2 (AER-9184): one private gateway of this tree on the Beelink, beside the
# bench's own fixgw, for one side of the session (ATTKEYS1's gateway.sh):
#   sh gateway.sh <tree> <home> attitude   # xplane_inner on: netfix 3491, udp_in 49032
#   sh gateway.sh <tree> <home> core       # no inner loop:   netfix 3492, udp_in 49033
# The core side's inner loop is the box (box.sh), over its netfix. Both read
# X-Plane at 10.110.10.167 by RREF on their own udp_in, so both can listen at
# once; only one is engaged at a time. The core side's guidance computer is told
# X-Plane's capture lag (capture_lag_s 3.0), the lag the attitude side reads off
# xplane_inner in its own process: across netfix the guidance computer reads no
# attribute off the box, and the comparison is of the inner loops, not the laws.
# <home>/STOP, or a kill of the pid in <home>/gateway.pid, stops it.
# XP, XP_PORT and PY override the X-Plane machine, its port and the python, for a
# rehearsal against doc/evidence/attprobe1/fake_xp.py.
set -eu
XP=${XP:-10.110.10.167}
XP_PORT=${XP_PORT:-49000}
PY=${PY:-$HOME/pyefis-venv/bin/python}
TREE=$(cd "${1:?fix-gateway tree}" && pwd)
HOME_DIR=${2:?home for the private config}
SIDE=${3:?attitude or core}
case "$SIDE" in
  attitude) PORT=3491; UDP=49032; INNER=true ;;
  core) PORT=3492; UDP=49033; INNER=false ;;
  *) echo "side: attitude or core" >&2; exit 2 ;;
esac
mkdir -p "$HOME_DIR"
HOME_DIR=$(cd "$HOME_DIR" && pwd)
CFG=$HOME_DIR/makerplane/fixgw/config
rm -rf "$HOME_DIR/makerplane"
mkdir -p "$CFG"
cp -r "$TREE/src/fixgw/config/." "$CFG/"
mkdir -p "$CFG/connections"
cat > "$CFG/preferences.yaml.custom" <<P
enabled:
  XPLANE: true
  GUIDANCE: true
  XPLANE_INNER: $INNER
  NETFIX: true
  COMPUTE: true
  DEMO: false
  FLIGHTPLAN: false
  STATE_PERSIST: false
  CAS: false
  ANNUNCIATE: false
  HOST_HEALTH: false
P
cat > "$CFG/connections/netfix.yaml.custom" <<P
netfix:
    port: $PORT
P
cat > "$CFG/connections/xplane_inner.yaml.custom" <<P
xplane_inner:
    ipaddress: $XP
    port: $XP_PORT
P
if [ "$SIDE" = core ]; then
cat > "$CFG/connections/guidance.yaml.custom" <<'P'
guidance:
    capture_lag_s: 3.0
P
fi
# The bench's standing RREF block (sim_bench.md), on its own udp_in, with its
# autopilot adapter and crossfill off.
cat > "$CFG/connections/xplane.yaml.custom" <<P
xplane:
    udp_in: $UDP
    udp_out: $XP_PORT
    ipaddress: $XP
    autopilot:
        enabled: false
    crossfill:
        enabled: false
    recv:
        3:  [_, _, _, _, _, _, _, _]
        4:  [_, _, _, _, _, _, _, _]
        17: [_, _, _, _, _, _, _, _]
        18: [_, _, _, _, _, _, _, _]
        20: [_, _, _, _, _, _, _, _]
    datarefs:
        LAT:     sim/flightmodel/position/latitude
        LONG:    sim/flightmodel/position/longitude
        AGL:     [sim/flightmodel/position/y_agl, 3.28084]
        GS:      [sim/flightmodel/position/groundspeed, 1.943844]
        IAS:     sim/flightmodel/position/indicated_airspeed
        TAS:     [sim/flightmodel/position/true_airspeed, 1.943844]
        VS:      sim/flightmodel/position/vh_ind_fpm
        PITCH:   sim/flightmodel/position/true_theta
        ROLL:    sim/flightmodel/position/true_phi
        HEAD:    sim/flightmodel/position/mag_psi
        MAGVAR:  sim/flightmodel/position/magnetic_variation
        TRACK:   sim/flightmodel/position/hpath
        VPATH:   sim/flightmodel/position/vpath
        ALAT:    sim/flightmodel/forces/g_side
    dataref_hz: 30
P
cat "$TREE/HEAD_SHA" > "$HOME_DIR/tree_sha" 2>/dev/null || echo "?" > "$HOME_DIR/tree_sha"
rm -f "$HOME_DIR/STOP"
SNAP_REAL_HOME=$HOME_DIR PYTHONPATH=$TREE/src "$PY" -c "import fixgw.server as s; s.main()" \
    > "$HOME_DIR/gateway.log" 2>&1 &
echo $! > "$HOME_DIR/gateway.pid"
echo "$SIDE gateway pid $(cat "$HOME_DIR/gateway.pid"), netfix $PORT, udp_in $UDP, tree $(cat "$HOME_DIR/tree_sha")"
