# grab.sh <out>: SIGUSR1 screenshot of the bench pyEfis, under the bench lock
P=$(pgrep -f "pyefis-venv/bin/pyefis$" | head -1)
flock -w 120 /tmp/pyefis-bench.lock sh -c "rm -f /tmp/pyefis_screenshot.png; kill -USR1 $P; i=0; while [ \$i -lt 20 ] && [ ! -s /tmp/pyefis_screenshot.png ]; do sleep 0.5; i=\$((i+1)); done; sleep 1; cp /tmp/pyefis_screenshot.png $1"
ls -la $1
