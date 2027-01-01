"""TFCNET6 (AER-8759, #660): analyse_latency.py places a local receiver's
GDL90 positions on adsb.fi's track of the same ICAO address.

The local side is GDL90 datagrams as measure_latency.py --gdl90-port records
them: one recorded from the bench FlightBox (tests/plugins/stratux/data), the
rest built with gdl90_out's encoder.  The aggregator side is readsb v2
responses built for a known hop, so the expected answer is exact.
"""

import importlib.util
import io
import json
import math
import re
from contextlib import redirect_stdout

from fixgw.plugins.gdl90_out import messages
from fixgw.plugins.stratux import gdl90

_spec = importlib.util.spec_from_file_location(
    "analyse_latency", "doc/evidence/aer-8412-tfcnet1/analyse_latency.py"
)
al = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(al)

RECORDED = "tests/plugins/stratux/data/gdl90_eu023_bench_traffic.jsonl"

T0 = 1766000000.0
HOP = 1.5  # aggregator stamp after the radio, synthetic aircraft
LOCAL = 0.1  # receiver delay, radio to the GDL90 datagram
POLL = 2.0  # adsb.fi poll period, as measure_latency.py
SNAP = 0.9  # snapshot age on arrival, the TFCNET1 median
RTT = 0.15


def _move(lat, lon, trk, kt, dt):
    d = kt * dt / 3600.0 / 60.0
    return (
        lat + d * math.cos(math.radians(trk)),
        lon + d * math.sin(math.radians(trk)) / math.cos(math.radians(lat)),
    )


def _datagram(address, lat, lon, kt, trk, **kw):
    msg = messages.report(gdl90.TRAFFIC, lat=lat, lon=lon, nic=8, nacp=10, alt=5000,
                          gs=kt, vs=0, track=trk, address=address, **kw)
    return gdl90.encode(msg).hex()


def _gdl90(t, hexstr):
    return {"provider": "gdl90", "t_recv": t, "from": "10.110.10.169", "hex": hexstr}


class Aircraft:
    """Straight and level.  The radio hears it every 0.5 s; the aggregator
    stamps each position hop seconds after the radio."""

    def __init__(self, hexid, lat, lon, trk, kt, t_ref, hop):
        self.hexid, self.lat, self.lon, self.trk, self.kt = hexid, lat, lon, trk, kt
        self.t_ref, self.hop = t_ref, hop

    def at(self, t):
        return _move(self.lat, self.lon, self.trk, self.kt, t - self.t_ref)

    def readsb(self, now):
        # newest radio time on the 0.5 s grid whose stamp is not after "now"
        t_rf = self.t_ref + math.floor((now - self.hop - self.t_ref) * 2) / 2.0
        lat, lon = self.at(t_rf)
        return {"hex": self.hexid, "type": "adsb_icao", "lat": lat, "lon": lon,
                "gs": self.kt, "track": self.trk, "seen_pos": now - (t_rf + self.hop)}


def _adsbfi(aircraft, t_from, t_to):
    out = []
    t = t_from
    while t < t_to:
        now = t - SNAP + RTT
        out.append({"provider": "adsbfi", "t_send": t, "t_recv": t + RTT, "status": 200,
                    "body": {"now": now, "ac": [a.readsb(now) for a in aircraft]}})
        t += POLL
    return out


def _recorded():
    with open(RECORDED) as f:
        line = json.loads(f.readline())
    (rep,) = [gdl90.parse_report(m) for m in gdl90.decode_datagram(bytes.fromhex(line["datagram"]))]
    return line["datagram"], rep


def _run(tmp_path, recs):
    path = tmp_path / "run.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in recs))
    buf = io.StringIO()
    with redirect_stdout(buf):
        al.main([str(path)])
    return buf.getvalue()


def _row(text, section, name):
    body = text.split(section, 1)[1]
    m = re.search(r"^  " + name + r" +n=(\d+) +p5= *(\S+) p50= *(\S+) p95= *(\S+) max= *(\S+)", body, re.M)
    assert m, (name, text)
    return int(m.group(1)), [float(g) for g in m.group(2, 3, 4, 5)]


def _scenario():
    fast = Aircraft("a1b2c3", 36.0, -83.5, 90.0, 200, T0, HOP)
    slow = Aircraft("c0ffee", 36.1, -83.4, 180.0, 90, T0, HOP)  # under 100 kt: left out
    raw, rep = _recorded()
    # the recorded ENY3839 report, heard at T0 + 30, stamped 0.9 s later
    eny = Aircraft("{:06x}".format(rep.address), rep.lat, rep.lon, rep.trk, rep.gs, T0 + 30, 0.9)
    recs = []
    for k in range(60):
        t_rf = T0 + k
        for a in (fast, slow):
            lat, lon = a.at(t_rf)
            dg = _datagram(int(a.hexid, 16), lat, lon, a.kt, a.trk)
            recs.append(_gdl90(t_rf + LOCAL, dg))
            recs.append(_gdl90(t_rf + LOCAL + 0.5, dg))  # Stratux resends: a repeat
    lat, lon = fast.at(T0 + 70)
    recs.append(_gdl90(T0 + 70 + LOCAL, _datagram(0xA1B2C3, lat, lon, 200, 90.0, extrapolated=True)))
    recs.append(_gdl90(T0 + 71, _datagram(0xA1B2C3, lat, lon, 200, 90.0, address_type=1)))
    recs.append(_gdl90(T0 + 30, raw))
    recs += _adsbfi([fast, slow, eny], T0 - 10, T0 + 80)
    return recs


def test_local_positions_keep_new_adsb_reports_only():
    recs = [r for r in _scenario() if r["provider"] == "gdl90"]
    local, skipped = al.local_positions(recs, gdl90)
    assert len(local["a1b2c3"]) == 60
    assert len(local["c0ffee"]) == 60
    assert skipped == {"repeat": 120, "extrapolated": 1, "not ADS-B ICAO": 1}
    _raw, rep = _recorded()
    ((t, (lat, lon, gs, trk)),) = local["{:06x}".format(rep.address)].items()
    assert (t, gs, trk) == (T0 + 30, 346, 8.4375)


def test_hop_is_the_aggregator_stamp_minus_the_local_arrival(tmp_path):
    out = _run(tmp_path, _scenario())
    assert "local receiver (gdl90): 243 datagrams" in out
    n, (p5, p50, p95, mx) = _row(out, "local receiver vs adsbfi", "hop")
    # the fast aircraft's 60 positions and the recorded ENY3839 one; the
    # slow one is under 100 kt
    assert n == 61
    assert abs(p5 - (HOP - LOCAL)) < 0.03
    assert abs(mx - (HOP - LOCAL)) < 0.03


def test_the_recorded_flightbox_report_lands_on_its_track(tmp_path):
    recs = [r for r in _scenario() if r["provider"] == "adsbfi" or r["t_recv"] == T0 + 30]
    out = _run(tmp_path, recs)
    assert "new ADS-B positions: 1, from 1 aircraft" in out
    assert "aircraft in both 1" in out
    n, (_p5, p50, _p95, _mx) = _row(out, "local receiver vs adsbfi", "hop")
    assert n == 1
    assert abs(p50 - 0.9) < 0.03  # stamped 0.9 s after the datagram arrived


def test_behind_counts_the_poll_and_the_snapshot(tmp_path):
    out = _run(tmp_path, _scenario())
    n, (p5, p50, p95, mx) = _row(out, "local receiver vs adsbfi", "behind")
    # a place stamped at T + HOP is in the first snapshot at or after that,
    # which arrives SNAP later; the poll grid adds up to one period
    lo = HOP - LOCAL + SNAP
    assert n == 61
    assert lo - 0.03 <= p50 and mx <= lo + POLL + 0.03


def test_no_gdl90_records_prints_no_local_section(tmp_path):
    recs = [r for r in _scenario() if r["provider"] != "gdl90"]
    out = _run(tmp_path, recs)
    assert "adsbfi: 45 requests, 45 ok" in out
    assert "local receiver" not in out
