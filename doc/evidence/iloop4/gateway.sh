#!/bin/sh
# ILOOP4 (AER-9634): the core side's private gateway, ILOOP2's (../iloop2/gateway.sh
# core) with the flight plan engine on for NAV. Beside the bench's own fixgw,
# which flies ArduPlane on the standing service's ours position: netfix 3492,
# the xplane plugin on UDP 49033, reading X-Plane by RREF only (the session's
# data output goes to the clutch relay on 49001, so no DATA rows come here).
# No inner loop in the gateway: the box (box.sh) is its inner loop, over netfix.
#   sh gateway.sh <tree> <home>
# <home>/STOP, or a kill of the pid in <home>/gateway.pid, stops it. XP, XP_PORT
# and PY override the X-Plane machine, its port and the python, for a rehearsal
# against standin_xp.py.
set -eu
XP=${XP:-10.110.10.167}
XP_PORT=${XP_PORT:-49000}
PY=${PY:-$HOME/pyefis-venv/bin/python}
TREE=$(cd "${1:?fix-gateway tree}" && pwd)
HOME_DIR=${2:?home for the private config}
mkdir -p "$HOME_DIR"
HOME_DIR=$(cd "$HOME_DIR" && pwd)
CFG=$HOME_DIR/makerplane/fixgw/config
rm -rf "$HOME_DIR/makerplane"
mkdir -p "$CFG"
cp -r "$TREE/src/fixgw/config/." "$CFG/"
mkdir -p "$CFG/connections"
cat > "$CFG/preferences.yaml.custom" <<'P'
enabled:
  XPLANE: true
  GUIDANCE: true
  XPLANE_INNER: false
  NETFIX: true
  COMPUTE: true
  FLIGHTPLAN: true
  DEMO: false
  STATE_PERSIST: false
  CAS: false
  ANNUNCIATE: false
  HOST_HEALTH: false
P
cat > "$CFG/connections/netfix.yaml.custom" <<'P'
netfix:
    port: 3492
P
cat > "$CFG/connections/xplane.yaml.custom" <<P
xplane:
    udp_in: 49033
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
rm -f "$HOME_DIR/STOP" "$CFG/flightplan_state.json"
SNAP_REAL_HOME=$HOME_DIR PYTHONPATH=$TREE/src "$PY" -c "import fixgw.server as s; s.main()" \
    > "$HOME_DIR/gateway.log" 2>&1 &
echo $! > "$HOME_DIR/gateway.pid"
echo "core gateway pid $(cat "$HOME_DIR/gateway.pid"), netfix 3492, udp_in 49033, tree $(cat "$HOME_DIR/tree_sha")"
