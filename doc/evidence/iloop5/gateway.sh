#!/bin/sh
# ILOOP5: ../vslim1/gateway.sh with a stall speed for the speed protection. A private gateway of this tree on
# the Beelink, beside the bench's own fixgw: xplane (its shipped NAV1 rows and
# nav block included), guidance, xplane_inner and compute on, nothing else that writes flight keys or opens a port the
# bench's gateway holds. netfix on 127.0.0.1:3491, the xplane plugin on UDP
# 49032 (the session's data_out), X-Plane at 10.110.10.167.
#   sh gateway.sh <tree> <home>      # builds <home>, runs fixgw from <tree>
# <home>/STOP, or a kill of the pid in <home>/gateway.pid, stops it.
set -eu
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
  XPLANE_INNER: true
  NETFIX: true
  COMPUTE: true
  DEMO: false
  FLIGHTPLAN: false
  STATE_PERSIST: false
  CAS: false
  ANNUNCIATE: false
  HOST_HEALTH: false
P
cat > "$CFG/connections/netfix.yaml.custom" <<'P'
netfix:
    port: 3491
P
cat > "$CFG/connections/xplane_inner.yaml.custom" <<'P'
xplane_inner:
    ipaddress: 10.110.10.167
P
# The speed protection's minimum, which IAS needs (ILOOP5): the SR22's clean
# stall, taken as 70 KIAS, so 1.3 Vs is 91 kt and IAS flies 96 kt and
# up. The profile's IAS aux on this private config are the package's, which
# set no limit.
cat > "$CFG/connections/guidance.yaml.custom" <<'P'
guidance:
    stall_vs_kias: 70
P
# The bench's standing RREF block (sim_bench.md), on its own udp_in, with its
# autopilot adapter and crossfill off.
cat > "$CFG/connections/xplane.yaml.custom" <<'P'
xplane:
    udp_in: 49032
    ipaddress: 10.110.10.167
    autopilot:
        enabled: false
    crossfill:
        enabled: false
    recv:
        3:  [_, _, _, _, _, _, _, _]
        4:  [_, _, _, _, _, _, _, _]
        17: [_, _, _, _, _, _, _, _]
        18: [AOA, _, _, _, _, _, _, _]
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
SNAP_REAL_HOME=$HOME_DIR PYTHONPATH=$TREE/src ~/pyefis-venv/bin/python -c "import fixgw.server as s; s.main()" \
    > "$HOME_DIR/gateway.log" 2>&1 &
echo $! > "$HOME_DIR/gateway.pid"
echo "gateway pid $(cat "$HOME_DIR/gateway.pid"), tree $(cat "$HOME_DIR/tree_sha")"
