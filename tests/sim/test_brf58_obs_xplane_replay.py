"""BRF58 (AER-7864, fix-gateway#475): X-Plane's G1000 in OBS through VTU,
replayed through the engine.

Two sim-bench sessions on 2026-12-12 flew V27 HENER -> VTU -> EXERT coupled
to X-Plane's G1000 (SR22, XPNavData 2611). About 5.8 nm before VTU a hook on
the Beelink pressed the G1000's OBS softkey (XPB-026), stepped the OBS course
to 144 (the leg is 134) with the CRS key, let the aircraft cross VTU on the
FROM side, and pressed OBS again: 25 s after FROM in the first session, 3 s
after it in the second. The fixtures are the bus of a private gateway beside
the bench's own, at 5 Hz: the ``xplane`` plugin's rows from
``connections/xplane.yaml`` (``EXTSEQ``, ``EXTOBSCRS``, ``EXTCRS``,
``EXTCDI``, ``EXTTF``), with position, speed and variation over RREF. The
hook, the profile and the commands that built the fixtures are in
``doc/evidence/aer-7864-brf58/``.

The engine is flown on the same positions, with the pilot's commands taken
from X-Plane's state as a pilot would make them on our box: ``OBS
<EXTOBSCRS>`` when ``EXTSEQ`` goes to 1 and each time the OBS course moves,
``OBS OFF`` when ``EXTSEQ`` goes back to 0. Rows are compared where X-Plane
is in OBS (``EXTSEQ`` = 1); windows are chosen on X-Plane's sequencing state,
the pilot's OBS course and the engine's distance to VTU, never on a compared
value. The differences found are XPB-025 to XPB-028 in
``src/fixgw/sim/XPLANE_BEHAVIORS.md``.
"""

import csv
import gzip
import json
from pathlib import Path

import pytest

from fixgw.plugins.flightplan.engine import STATE_LEG, STATE_OBS, TF_FROM, TF_TO, Engine

from .engine_replay import ENGINE_CONFIG, _route

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROUTE_BLOCK = FIXTURES / "v27_route_block.json"
ACT = 7                  # the leg into VTU: HENER is behind at each fixture's first row
OBS_CRS = 144.0
EXERT_CRS = 133.17       # X-Plane's course on VTU-EXERT (its own variation)
# XPB-025: X-Plane's course and TO/FROM follow its sequencing within about
# 0.23 nm of the OBS fix. Rows within this distance of VTU, by the engine's
# own WPDIS, are not compared.
XPB025_NM = 0.25
RECORDINGS = {
    # the hook pressed OBS again 25 s after FROM
    "obs": {"trace": "brf58_obs_xplane_2026-12-12.csv.gz", "session": "36d6643c5de4"},
    # and 3 s after it, to watch what X-Plane did next (XPB-028)
    "obs_off": {"trace": "brf58_obs_off_xplane_2026-12-12.csv.gz", "session": "cfcaf30dd0d4"},
}


def w180(a):
    return (a + 180.0) % 360.0 - 180.0


def load(name):
    with gzip.open(FIXTURES / RECORDINGS[name]["trace"], "rt", newline="") as f:
        return [{k: (int(v) if k in ("ext_tf", "ext_seq") else float(v)) for k, v in r.items()}
                for r in csv.DictReader(f)]


def fly(rows, obs_offset=0.0):
    """-> (samples, events). One sample per row: the engine's outputs beside
    X-Plane's. ``obs_offset`` is added to every OBS course the pilot sets, to
    show the comparison can fail."""
    block = json.loads(ROUTE_BLOCK.read_text())
    wps, segs = _route(block)
    e = Engine(dict(ENGINE_CONFIG))
    e.load_route(wps, block.get("FPLNAME", ""), 1, segs, dbcyc=block.get("FPLDBCYC", ""))
    n = [0]
    events = []

    def command(verb, r):
        n[0] += 1
        ack, msg = e.handle_command(f"{n[0]} {verb}", (r["lat"], r["lon"], True), None)
        events.append((r["t"], verb, msg or ack))

    prev_seq, set_crs, prev = 0, None, None
    samples = []
    for i, r in enumerate(rows):
        if i == 0:
            command(f"ACT {ACT}", r)
        if r["ext_seq"] == 1 and (prev_seq != 1 or abs(w180(r["ext_obscrs"] - set_crs)) >= 0.05):
            set_crs = r["ext_obscrs"]
            command("OBS %.2f" % ((set_crs + obs_offset) % 360.0), r)
        elif r["ext_seq"] != 1 and prev_seq == 1:
            command("OBS OFF", r)
        prev_seq = r["ext_seq"]
        out = e.update(r["lat"], r["lon"], r["gs_kt"], r["magvar"], True, None, None, r["t"], r["alt_ft"])
        if prev is not None and out["act_leg"] != prev["act_leg"]:
            events.append((r["t"], "sequence", f"{prev['wp_name']} -> {out['wp_name']}"))
        samples.append({**out, **r})
        prev = out
    return samples, events


@pytest.fixture(scope="module", params=sorted(RECORDINGS))
def flown(request):
    rows = load(request.param)
    samples, events = fly(rows)
    return request.param, rows, samples, events


def in_obs(samples):
    return [s for s in samples if s["ext_seq"] == 1]


def settled(samples):
    """OBS rows after the pilot's last course change: the course is set."""
    obs = in_obs(samples)
    last = max(i for i, (a, b) in enumerate(zip(obs, obs[1:])) if a["ext_obscrs"] != b["ext_obscrs"])
    return obs[last + 1:]


def compared(samples):
    """OBS rows away from VTU (XPB-025)."""
    return [s for s in in_obs(samples) if s["wp_dis"] > XPB025_NM]


def course_misses(samples, tol=0.1):
    """Course is compared once the pilot has set it: in the slew, X-Plane's
    EXTCRS can trail its own EXTOBSCRS by a frame (one row in 54 on the
    second flight, 148.95 against 148.00), a step the engine never sees."""
    rows = [s for s in compared(samples) if s in settled(samples)]
    return [s for s in rows if abs(w180(s["crs"] - s["ext_crs"])) > tol]


def cdi_misses(samples, tol=0.005):
    return [s for s in compared(samples) if abs(s["cdi"] - s["ext_cdi"]) > tol]


# -- the recording ------------------------------------------------------------

def test_xplane_is_in_obs_through_vtu_with_the_course_set(flown):
    _name, rows, samples, _ = flown
    seq = [r["ext_seq"] for r in rows]
    # Normal, then one stretch of OBS, then normal again.
    edges = [(a, b) for a, b in zip(seq, seq[1:]) if a != b]
    assert seq[0] == 0 and edges == [(0, 1), (1, 0)]
    obs = in_obs(samples)
    assert len(obs) > 900            # over 180 s at 5 Hz
    s = settled(samples)
    assert {r["ext_obscrs"] for r in s} == {OBS_CRS}
    # TO VTU, then FROM it, once, with VTU active throughout on both sides.
    tf = [r["ext_tf"] for r in s]
    assert tf[0] == TF_TO and tf[-1] == TF_FROM
    assert sum(1 for a, b in zip(tf, tf[1:]) if a != b) == 1


def test_xplane_starts_obs_at_the_nav1_course_not_the_leg(flown):
    # XPB-027: the first OBS row reads 255 to 256 (the bench's NAV1CRS was
    # 256.0), not the leg's 134.2 (the row before).
    _name, rows, _, _ = flown
    i = next(i for i, r in enumerate(rows) if r["ext_seq"] == 1)
    assert rows[i - 1]["ext_crs"] == pytest.approx(134.2, abs=0.1)
    assert 255.0 <= rows[i]["ext_obscrs"] <= 256.0


def test_xplanes_course_is_the_obs_course_away_from_vtu(flown):
    _name, _, samples, _ = flown
    rows = [s for s in compared(samples) if s in settled(samples)]
    assert len(rows) > 750
    assert max(abs(w180(s["ext_crs"] - s["ext_obscrs"])) for s in rows) < 0.06


def test_near_vtu_xplane_shows_the_next_legs_course_in_obs(flown):
    # XPB-025: within about 0.23 nm of VTU, X-Plane's EXTCRS is VTU-EXERT's
    # course while EXTOBSCRS stays 144, and it is still TO 0.2 nm past VTU.
    _name, _, samples, _ = flown
    near = [s for s in settled(samples) if s["wp_dis"] <= XPB025_NM]
    nxt = [s for s in near if abs(w180(s["ext_crs"] - EXERT_CRS)) < 0.1]
    assert len(nxt) >= 50            # about 13 s
    assert all(s["ext_obscrs"] == OBS_CRS for s in nxt)
    assert any(s["ext_tf"] == TF_TO and s["tf"] == TF_FROM for s in near)
    away = [s for s in settled(samples) if s["wp_dis"] > XPB025_NM]
    assert not any(abs(w180(s["ext_crs"] - EXERT_CRS)) < 1.0 for s in away)


# -- the engine against X-Plane, in OBS ----------------------------------------

def test_the_engine_holds_obs_on_vtu_while_xplane_does(flown):
    _name, _, samples, events = flown
    obs = in_obs(samples)
    assert all(s["state"] == STATE_OBS and s["wp_name"] == "VTU" for s in obs)
    seqs = [ev for ev in events if ev[1] == "sequence"]
    assert all(ev[0] > obs[-1]["t"] for ev in seqs)


def test_the_engines_course_is_xplanes_in_obs(flown):
    # 0.053 deg at most on both flights, about the sphere against X-Plane
    # (XPB-002).
    _name, _, samples, _ = flown
    assert len([s for s in compared(samples) if s in settled(samples)]) > 750
    assert course_misses(samples) == []


def test_the_engines_cdi_is_xplanes_in_obs(flown):
    # 0.0019 of full scale at most, through a real deflection: pegged during
    # the slew, half scale at the start of the intercept, and FROM past VTU.
    _name, _, samples, _ = flown
    rows = compared(samples)
    assert cdi_misses(samples) == []
    assert min(s["ext_cdi"] for s in rows) == -1.0
    assert any(-0.6 < s["ext_cdi"] < -0.4 for s in rows)
    assert any(s["ext_cdi"] > 0.0 and s["ext_tf"] == TF_FROM for s in rows)
    nonzero = [s for s in rows if abs(s["ext_cdi"]) > 0.01]
    assert all((s["cdi"] > 0) == (s["ext_cdi"] > 0) for s in nonzero)


def test_the_engines_to_from_is_xplanes_once_the_course_is_set(flown):
    # While the course slews through the abeam line, X-Plane's flag flips
    # about 1.4 s after the engine's (XPB-025), so TO/FROM is compared once
    # the pilot has set the course.
    _name, _, samples, _ = flown
    rows = [s for s in settled(samples) if s["wp_dis"] > XPB025_NM]
    assert {s["ext_tf"] for s in rows} == {TF_TO, TF_FROM}
    assert all(s["tf"] == s["ext_tf"] for s in rows)


def test_a_course_two_degrees_off_fails_the_course_and_cdi_checks():
    samples, _ = fly(load("obs"), obs_offset=2.0)
    assert len(course_misses(samples)) > 750
    assert cdi_misses(samples)


# -- OBS cancelled past the fix ------------------------------------------------

def test_past_vtu_obs_off_sequences_the_engine_but_not_xplane(flown):
    # XPB-028. The engine follows the GNS 430W (p.198): past the fix, OBS off
    # goes on to the next waypoint. X-Plane stayed FROM VTU on the OBS course
    # until each trace ends: 12 s in the first, 34 s in the second.
    name, _, samples, events = flown
    off = next(ev for ev in events if ev[1] == "OBS OFF")
    assert off[2] == "SEQ VTU -> EXERT"
    after = [s for s in samples if s["t"] >= off[0]]
    assert after[-1]["t"] - off[0] >= {"obs": 12.0, "obs_off": 34.0}[name]
    assert all(s["ext_seq"] == 0 and s["ext_tf"] == TF_FROM for s in after)
    assert all(abs(w180(s["ext_crs"] - OBS_CRS)) < 0.06 for s in after)
    assert all(s["state"] == STATE_LEG and s["wp_name"] == "EXERT" and s["tf"] == TF_TO for s in after)
