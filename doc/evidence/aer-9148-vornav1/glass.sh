#!/bin/sh
# VORNAV1: a private pyEfis on its own Xvfb display, drawing the private
# gateway (netfix 3491), for frames of the annunciation. The bench's pyEfis,
# its display :0 and its config are not touched: the config is a copy with
# FixPort 3491, and the code is the bench checkout (~/src/pyEfis) as it is.
#   sh glass.sh start <dir>     # Xvfb :27, pyEfis; pids in <dir>
#   sh glass.sh stop <dir>
set -u
D=${2:?dir}
mkdir -p "$D"
D=$(cd "$D" && pwd)
N=27
case "${1:?start|stop}" in
start)
    [ -e /tmp/.X11-unix/X$N ] && { echo "REFUSED: display :$N exists"; exit 1; }
    rm -rf "$D/pcfg"; cp -r ~/makerplane/pyefis/config "$D/pcfg"
    sed -i "s/FixPort: 3490/FixPort: 3491/" "$D/pcfg/main/default.yaml"
    grep -n FixPort "$D/pcfg/main/default.yaml"
    git -C ~/src/pyEfis rev-parse HEAD > "$D/pyefis_sha"
    setsid Xvfb :$N -screen 0 1920x1080x24 +extension GLX -nolisten tcp > "$D/xvfb.log" 2>&1 < /dev/null &
    echo $! > "$D/xvfb.pid"
    sleep 2
    setsid sh -c "echo \$\$ > '$D/pyefis.pid'; cd ~/src/pyEfis; exec env QT_QPA_PLATFORM=xcb DISPLAY=:$N PYTHONPATH=src ~/pyefis-venv/bin/python pyEfis.py --config-file '$D/pcfg/default.yaml'" \
        > "$D/pyefis.log" 2>&1 < /dev/null &
    sleep 1
    echo "glass: Xvfb $(cat "$D/xvfb.pid"), pyEfis on :$N, pyEfis $(cat "$D/pyefis_sha")"
    ;;
stop)
    for p in pyefis xvfb; do
        [ -f "$D/$p.pid" ] && kill "$(cat "$D/$p.pid")" 2>/dev/null
    done
    sleep 2
    echo "glass: stopped; display :$N $([ -e /tmp/.X11-unix/X$N ] && echo 'STILL UP' || echo gone)"
    ;;
esac
