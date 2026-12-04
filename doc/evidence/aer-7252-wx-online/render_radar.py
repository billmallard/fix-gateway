"""Paint pyEfis's real MovingMap with the radar layer on, at a chosen
position, its blocks asked of a running gateway through the real
pyefis.weather_client (WXNET1 bench evidence).  Reuses the WXD4 evidence
renderer's build and settle (pyEfis docs/aer-7045-evidence).

Run from a pyEfis tree:

    QT_QPA_PLATFORM=offscreen PYTHONPATH=src python render_radar.py \\
        <out.png> <WxH> <host:port> <lat> <lon> <track> <range_nm> [--tiles DIR]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "docs", "aer-7045-evidence"))
import render_evidence as r  # noqa: E402  (bootstraps the mock FIX db)

from PyQt6.QtWidgets import QApplication  # noqa: E402


def main():
    out, size, gateway = sys.argv[1], sys.argv[2], sys.argv[3]
    lat, lon, track, rng = (float(v) for v in sys.argv[4:8])
    tiles = sys.argv[sys.argv.index("--tiles") + 1] if "--tiles" in sys.argv else ""
    w, h = (int(v) for v in size.split("x"))
    app = QApplication.instance() or QApplication([])
    host, port = gateway.split(":")
    client = r.weather_client.WeatherClient(host, int(port), 15.0)
    m = r.build(w, h, tiles, rng, pos=(lat, lon, track))
    img = r.settle(app, m, client.request_nexrad, r.has_image, timeout=40.0)
    img.save(out)
    lay = r.radar_layer(m)
    print(out, lay._status["result"], [t for t, _ in lay.legend_lines()])


if __name__ == "__main__":
    main()
