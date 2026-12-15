"""RAIM prediction in the flightplan engine (RAIM3, AER-8027).

makerplane/briefs/flight_plan_plan.md section 3.3.2. The almanac is a real
one: the mp-gnss/1 pack makerplane-data builds from its recorded NAVCEN
fixture (tests/fixtures/raim/gnss/README.md). The outages are scripted as
NANU windows added to that pack, the way an announced satellite outage
reaches the device. With none added, fault detection is available all along
the test route on 2026-11-28 at a 5 deg mask (AUGUR finds no outage there
on that date either: tests/fixtures/raim/augur/README.md).

The route is KSBA, GVO, then the KSMX RNAV (GPS) RWY 30 final: CIMSO (FAF),
RW30 (MAP) and KSMX after it, with the coordinates of the demo5 profile.
"""

import calendar
import json
from pathlib import Path

import pytest

import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine
from fixgw.plugins.flightplan import raim_predict as rp
from fixgw.raim import pack as gnss_pack

from .routes import load
from .test_plugin import make_config, write_route

PACK = Path(__file__).resolve().parents[2] / "fixtures" / "raim" / "gnss" / "gnss_navcen-20261127.json"
NOW = calendar.timegm((2026, 11, 28, 15, 0, 0))
ALL_PRNS = range(1, 33)

KSBA = engine.Waypoint(id="KSBA", lat=34.42619, lon=-119.84149, type=engine.TYPE_AIRPORT)
GVO = engine.Waypoint(id="GVO", lat=34.53142, lon=-120.09106, type=engine.TYPE_VOR)
CIMSO = engine.Waypoint(id="CIMSO", lat=34.820008, lon=-120.39565, type=engine.TYPE_FIX, flags=engine.FLAG_FAF)
RW30 = engine.Waypoint(id="RW30", lat=34.892619, lon=-120.445619, type=engine.TYPE_MAPPOINT,
                       flags=engine.FLAG_MAP | engine.FLAG_FLYOVER)
KSMX = engine.Waypoint(id="KSMX", lat=34.89892, lon=-120.45758, type=engine.TYPE_AIRPORT)
ROUTE = [KSBA, GVO, CIMSO, RW30, KSMX]
# A dogleg out over the Sierra Pelona and back, so the trip is long enough
# for an en-route loss well clear of the FAF and destination windows.
FAR = engine.Waypoint(id="FAR", lat=35.6, lon=-118.6, type=engine.TYPE_FIX)
LONG_ROUTE = [KSBA, FAR, GVO, CIMSO, RW30, KSMX]

# Taking PRNs 4, 9 and 28 out at CIMSO through its window (ETA 15:18Z from
# KSBA at 15:00Z) leaves 6 to 8 satellites with an HPL of up to about
# 1050 m, over the LNAV HAL (0.3 nm, 556 m) for 11 of the 31 minutes and
# under the terminal HAL (1.0 nm, 1852 m) throughout. Found by a search over
# the satellites visible at CIMSO through the FAF window; the tests below
# check both sides of it, so a change to the almanac or the library that
# moves it fails here rather than passing on nothing.
FAF_ONLY_PRNS = (4, 9, 28)
FAF_ETA = calendar.timegm((2026, 11, 28, 15, 18, 0))


def _iso(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _doc(outages=()):
    """The recorded pack, plus scripted NANU windows (prn, start, stop)."""
    doc = json.loads(PACK.read_text())
    for n, (prn, start, stop) in enumerate(outages):
        doc["nanu"]["outages"].append({"nanu": 2026900 + n, "prn": prn, "ref": None, "svn": 0,
                                       "type": "FCSTMX", "start": _iso(start), "stop": _iso(stop)})
    return doc


def _pack(outages=()):
    return gnss_pack.parse(_doc(outages))


def _write_pack(tmp_path, outages=(), name="gnss.json"):
    path = tmp_path / name
    path.write_text(json.dumps(_doc(outages)))
    return path


def _engine(route=ROUTE):
    e = engine.Engine()
    load(e, list(route), "KSBA-KSMX", 1)
    return e


def _plan(e=None):
    return rp.build_plan(e or _engine(), (KSBA.lat, KSBA.lon))


S = rp.Settings()


def _eta(plan, ident, now=NOW, gs=0.0):
    i = next(i for i, p in enumerate(plan.points) if p.id == ident)
    return rp.etas(plan, now, gs, S)[i]


# ---- the plan the prediction flies ---------------------------------------------

def test_the_plan_runs_from_the_aircraft_through_the_map_to_the_airport_after_it():
    plan = _plan()
    assert [p.id for p in plan.points] == ["", "KSBA", "GVO", "CIMSO", "RW30", "KSMX"]
    assert plan.points[plan.faf].id == "CIMSO" and plan.points[plan.map].id == "RW30"
    assert plan.destination.id == "KSMX"


def test_the_missed_approach_is_not_part_of_the_trip():
    winch = engine.Waypoint(id="WINCH", lat=35.0, lon=-120.6, type=engine.TYPE_FIX, flags=engine.FLAG_MAHP)
    plan = _plan(_engine([KSBA, GVO, CIMSO, RW30, winch]))
    assert [p.id for p in plan.points][-1] == "RW30"


def test_etas_use_the_groundspeed_when_moving_and_the_planning_speed_on_the_ground():
    plan = _plan()
    nm = rp.distances_nm(plan)[-1]
    assert rp.etas(plan, NOW, 0.0, S)[-1] == pytest.approx(NOW + nm / S.plan_speed_kt * 3600)
    assert rp.etas(plan, NOW, 150.0, S)[-1] == pytest.approx(NOW + nm / 150.0 * 3600)


# ---- automatic prediction --------------------------------------------------------

def test_available_along_the_whole_route():
    r = rp.predict_auto(_pack(), _plan(), NOW, 0.0, S)
    assert (r.status, r.msg, r.outages) == (rp.RAIM_AVAILABLE, "", ())


def test_unavailable_at_the_faf_eta_only():
    plan = _plan()
    faf = _eta(plan, "CIMSO")
    assert abs(faf - FAF_ETA) < 60
    window = [(prn, faf - 600, faf + 600) for prn in FAF_ONLY_PRNS]
    r = rp.predict_auto(_pack(window), plan, NOW, 0.0, S)
    assert r.status == rp.RAIM_UNAVAILABLE and r.msg == rp.MSG_FAF
    # The other side of the HAL: the same satellites out leave the terminal
    # HAL (the destination's) and the en-route HAL with fault detection.
    pack = _pack(window)
    for phase in ("term", "enr"):
        assert rp.predict_point(pack, CIMSO.lat, CIMSO.lon, faf, phase, S).status == rp.RAIM_AVAILABLE
    assert rp.predict_point(pack, CIMSO.lat, CIMSO.lon, faf, "lnav", S).status == rp.RAIM_UNAVAILABLE


def test_unavailable_at_the_destination_eta():
    plan = _plan()
    dest = _eta(plan, "KSMX")
    faf = _eta(plan, "CIMSO")
    # Past the FAF window's last step, inside the destination's.
    start = faf + S.window_s + 30
    assert start < dest + S.window_s
    window = [(prn, start, dest + S.window_s + 1) for prn in ALL_PRNS]
    r = rp.predict_auto(_pack(window), plan, NOW, 0.0, S)
    assert r.status == rp.RAIM_UNAVAILABLE and r.msg == rp.MSG_DEST


def test_an_en_route_loss_over_five_minutes_is_unavailable():
    plan = _plan(_engine(LONG_ROUTE))
    start = NOW + 30 * 60  # on the way to FAR, an hour before the FAF window
    assert _eta(plan, "CIMSO") - S.window_s > start + 3600
    r = rp.predict_auto(_pack([(prn, start, start + 6 * 60) for prn in ALL_PRNS]), plan, NOW, 0.0, S)
    assert r.status == rp.RAIM_UNAVAILABLE and r.msg == rp.MSG_ENROUTE
    assert r.outages == ((start, start + 6 * 60),)


def test_an_en_route_loss_of_five_minutes_or_less_is_not():
    # AC 90-100A 10.a(5): "more than 5 minutes".
    plan = _plan(_engine(LONG_ROUTE))
    start = NOW + 30 * 60
    r = rp.predict_auto(_pack([(prn, start, start + 5 * 60) for prn in ALL_PRNS]), plan, NOW, 0.0, S)
    assert r.status == rp.RAIM_AVAILABLE


def test_the_advisory_names_the_first_place_the_pilot_reaches():
    plan = _plan(_engine(LONG_ROUTE))
    start = NOW + 30 * 60
    faf = _eta(plan, "CIMSO")
    early = [(prn, start, start + 6 * 60) for prn in ALL_PRNS]
    at_faf = [(prn, faf - 120, faf + 120) for prn in ALL_PRNS]
    r = rp.predict_auto(_pack(early + at_faf), plan, NOW, 0.0, S)
    assert r.msg == rp.MSG_ENROUTE and len(r.outages) >= 3
    # A loss at the FAF that is also long enough to count en route, and
    # inside the destination window, is the FAF's.
    long_at_faf = [(prn, faf - 240, faf + 240) for prn in ALL_PRNS]
    r = rp.predict_auto(_pack(long_at_faf), plan, NOW, 0.0, S)
    assert r.msg == rp.MSG_FAF
    assert any(w[1] - w[0] > rp.ENROUTE_LIMIT_S for w in rp.predict_route(_pack(long_at_faf), plan, NOW, 0.0, S))


def test_no_pack_is_no_data():
    r = rp.predict_auto(None, _plan(), NOW, 0.0, S)
    assert (r.status, r.reason) == (rp.RAIM_NO_DATA, rp.NO_PACK)


def test_an_almanac_past_the_age_limit_is_no_data():
    pack = _pack()
    toa_unix = NOW - pack.age_days(NOW) * 86400.0
    plan = _plan()
    trip = rp.etas(plan, 0.0, 0.0, S)[-1] + S.window_s
    stale = toa_unix + 90.5 * 86400.0
    r = rp.predict_auto(pack, plan, stale, 0.0, S)
    assert (r.status, r.reason) == (rp.RAIM_NO_DATA, rp.STALE_PACK)
    # Inside the limit at the last time checked, it predicts.
    fresh = toa_unix + 90 * 86400.0 - trip - 60.0
    assert rp.predict_auto(pack, plan, fresh, 0.0, S).status in (rp.RAIM_AVAILABLE, rp.RAIM_UNAVAILABLE)


def test_no_plan_is_none():
    assert rp.predict_auto(_pack(), None, NOW, 0.0, S).status == rp.RAIM_NONE


# ---- the pack --------------------------------------------------------------------

def test_the_pack_reads_the_recorded_almanac_and_nanus():
    pack = _pack()
    assert len(pack.entries) == 32 and len(pack.exclusions) == 9
    assert pack.nanu_latest == "2026-11-25T16:57:00Z"
    assert -2.0 < pack.age_days(NOW) < -1.0  # NAVCEN's TOA, 2026-11-29T17:04Z GPS, is ahead


@pytest.mark.parametrize("damage", ["schema", "satellite field", "prn twice", "outage time", "no outages"])
def test_a_damaged_pack_is_no_pack(damage):
    doc = _doc()
    if damage == "schema":
        doc["schema"] = "mp-gnss/2"
    elif damage == "satellite field":
        del doc["almanac"]["satellites"][5]["sqrt_a"]
    elif damage == "prn twice":
        doc["almanac"]["satellites"][1]["prn"] = doc["almanac"]["satellites"][0]["prn"]
    elif damage == "outage time":
        doc["nanu"]["outages"][0]["start"] = "yesterday"
    else:
        del doc["nanu"]["outages"]
    with pytest.raises(gnss_pack.PackError):
        gnss_pack.parse(doc)


# ---- through the plugin -------------------------------------------------------------

def _plugin(database, tmp_path, outages=(), pack=True, now=NOW):
    path = _write_pack(tmp_path, outages) if pack else tmp_path / "absent.json"
    pl = flightplan.Plugin("flightplan", make_config(tmp_path, raim={"pack": str(path)}), {})
    pl.thread.raim_clock = lambda: now
    database.write("GPS_FIX_TYPE", 3)
    database.write("MAGVAR", 0.0)
    database.write("GS", 0.0)
    database.write("LAT", KSBA.lat)
    database.write("LONG", KSBA.lon)
    return pl


def _cmd(database, pl, line):
    database.write("FPLCMD", line)
    pl.thread._raim_drain()
    return database.read("FPLCMDACK")[0], database.read("FPLMSG")[0]


def _faf_window(pl):
    plan = rp.build_plan(pl.thread.engine, (KSBA.lat, KSBA.lon))
    faf = _eta(plan, "CIMSO")
    return [(prn, faf - 600, faf + 600) for prn in FAF_ONLY_PRNS]


def test_raim_with_no_argument_predicts_the_destination_at_its_eta(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    assert _cmd(database, pl, "5 RAIM")[0] == 5
    plan = rp.build_plan(pl.thread.engine, (KSBA.lat, KSBA.lon))
    assert database.read("RAIMPREDID")[0] == "KSMX"
    assert database.read("RAIMPREDT")[0] == round(_eta(plan, "KSMX"))
    assert database.read("RAIMPRED")[0] == rp.RAIM_AVAILABLE
    assert database.read("RAIMPREDOUT")[0] == ""


def test_raim_at_a_waypoint_and_time_reports_the_first_outage(database, tmp_path):
    t = FAF_ETA
    out = [(prn, t - 600, t + 600) for prn in FAF_ONLY_PRNS]
    pl = _plugin(database, tmp_path, out)
    write_route(database, ROUTE, seq=1)
    assert _cmd(database, pl, "6 RAIM cimso 2026-11-28T15:18Z")[0] == 6
    assert database.read("RAIMPREDID")[0] == "CIMSO"
    assert database.read("RAIMPREDT")[0] == t
    assert database.read("RAIMPRED")[0] == rp.RAIM_UNAVAILABLE  # the FAF, at the LNAV HAL
    window = database.read("RAIMPREDOUT")[0]
    assert len(window) == 13 and window.endswith("Z") and "-" in window
    # GVO, the same time and satellites, at the terminal HAL: available.
    assert _cmd(database, pl, "7 RAIM GVO %d" % t)[0] == 7
    assert database.read("RAIMPRED")[0] == rp.RAIM_AVAILABLE


def test_raim_at_a_staged_waypoint_off_the_plan(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    database.write("DTOID", "KLPC")
    database.write("DTOLAT", 34.6656)
    database.write("DTOLON", -120.4677)
    assert _cmd(database, pl, "8 RAIM KLPC")[0] == 8
    assert database.read("RAIMPREDID")[0] == "KLPC"
    assert database.read("RAIMPRED")[0] == rp.RAIM_AVAILABLE


@pytest.mark.parametrize("line,reason", [
    ("9 RAIM NOWHR", engine.RAIM_NO_WPT_REASON),
    ("9 RAIM KSMX 15:44", engine.RAIM_BAD_TIME_REASON),
])
def test_raim_refusals(database, tmp_path, line, reason):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    assert _cmd(database, pl, line) == (-9, reason)
    assert database.read("RAIMPRED")[0] == rp.RAIM_NONE


def test_raim_with_no_plan_is_refused(database, tmp_path):
    pl = _plugin(database, tmp_path)
    assert _cmd(database, pl, "3 RAIM") == (-3, engine.RAIM_NO_WPT_REASON)


def test_a_new_request_is_never_shown_an_older_answer(database, tmp_path):
    # Architecture's review of #544: request B arrives while the worker is
    # writing A's answer. B's computing state and ident must not be
    # followed by A's answer. Here B is sent from another thread at A's
    # first answer write and given half a second; without the lock across
    # both sides it finishes in that time and A's RAIMPRED lands over it.
    import threading

    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    assert _cmd(database, pl, "4 RAIM KSMX")[0] == 4  # warm: the pack is read
    database.write("FPLCMD", "5 RAIM KSMX")  # A, queued and not yet run
    real = pl.thread._setval
    sent = []

    def setval(key, value, **kw):
        if key == "RAIMPREDOUT" and not sent:
            t = threading.Thread(target=database.write, args=("FPLCMD", "6 RAIM GVO"))
            sent.append(t)
            t.start()
            t.join(0.5)
        return real(key, value, **kw)

    job, pl.thread._raim_req_job = pl.thread._raim_req_job, None  # taken, as the drain does
    pl.thread._setval = setval
    pl.thread._raim_answer_request(job, pl.thread._raim_load_pack())
    sent[0].join(5.0)
    assert not sent[0].is_alive()
    assert database.read("FPLCMDACK")[0] == 6
    assert database.read("RAIMPREDID")[0] == "GVO"
    assert database.read("RAIMPRED")[0] == rp.RAIM_COMPUTING  # B's, not A's answer
    pl.thread._setval = real
    pl.thread._raim_drain()
    assert database.read("RAIMPRED")[0] == rp.RAIM_AVAILABLE


def test_raim_reads_computing_until_the_answer(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    database.write("FPLCMD", "4 RAIM")
    assert database.read("FPLCMDACK")[0] == 4
    assert database.read("RAIMPRED")[0] == rp.RAIM_COMPUTING
    pl.thread._raim_drain()
    assert database.read("RAIMPRED")[0] == rp.RAIM_AVAILABLE


def test_route_commit_predicts_automatically(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_AVAILABLE
    write_route(database, [], seq=2)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_NONE


def test_unavailable_at_the_faf_raises_the_advisory_and_the_approach_still_arms(database, tmp_path):
    # The definition of done: the prediction advises, the live gate alone
    # restricts. Activation predicts the FAF out; the approach arms at 30 nm
    # (which predicts again and repeats the advisory) and goes active at the
    # FAF with integrity, as it would with no prediction at all.
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_drain()
    out = _faf_window(pl)
    pl.thread._raim_pack_cfg = str(_write_pack(tmp_path, out, "scripted.json"))
    assert _cmd(database, pl, "1 ACT 3")[0] == 1  # GVO-CIMSO
    assert database.read("RAIMAUTO")[0] == rp.RAIM_UNAVAILABLE
    assert database.read("FPLMSG")[0] == rp.MSG_FAF
    assert database.read("FPLAPR")[0] == engine.APR_NONE

    database.write("FPLMSG", "")
    database.write("GS", 120.0)
    # 20 nm before the FAF on the GVO-CIMSO leg, inside 30 nm of the MAP:
    # armed, with nothing sequenced.
    lat, lon = flightplan.geo.destination_point(CIMSO.lat, CIMSO.lon,
                                                flightplan.geo.bearing_deg(CIMSO.lat, CIMSO.lon, GVO.lat, GVO.lon),
                                                20.0)
    database.write("LAT", lat)
    database.write("LONG", lon)
    pl.thread._run_update_cycle()
    assert database.read("FPLAPR")[0] == engine.APR_ARMED
    pl.thread._raim_drain()
    assert database.read("FPLMSG")[0] == rp.MSG_FAF
    assert database.read("RAIMAUTO")[0] == rp.RAIM_UNAVAILABLE

    # 1 nm before the FAF, then onto the final: active, LNAV, integrity.
    lat, lon = flightplan.geo.destination_point(CIMSO.lat, CIMSO.lon,
                                                flightplan.geo.bearing_deg(CIMSO.lat, CIMSO.lon, GVO.lat, GVO.lon),
                                                0.5)
    database.write("LAT", lat)
    database.write("LONG", lon)
    pl.thread._run_update_cycle()
    assert database.read("FPLAPR")[0] == engine.APR_ACTIVE
    assert database.read("FPLINTEG")[0] is True
    assert database.read("FPLPHASE")[0] == "LNAV"


def test_the_advisory_does_not_overwrite_the_commits_own_message(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    out = _faf_window(pl)
    pl.thread._raim_pack_cfg = str(_write_pack(tmp_path, out, "scripted.json"))
    assert _cmd(database, pl, "1 ACT 3")[0] == 1
    # The edit removes the active leg's TO fix: the commit says so, and the
    # prediction it starts answers on RAIMAUTO without overwriting that.
    write_route(database, [KSBA, GVO, RW30, KSMX], seq=2)
    assert database.read("FPLMSG")[0] == engine.ACTIVE_LEG_REMOVED_REASON
    pl.thread._raim_drain()
    assert database.read("FPLMSG")[0] == engine.ACTIVE_LEG_REMOVED_REASON


def test_no_pack_is_no_data_and_a_failed_age(database, tmp_path):
    pl = _plugin(database, tmp_path, pack=False)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_NO_DATA
    age = database.read("RAIMDATAAGE")
    assert age[4] is True  # fail
    _cmd(database, pl, "2 RAIM")
    assert database.read("RAIMPRED")[0] == rp.RAIM_NO_DATA


def test_a_stale_pack_is_no_data_with_its_age(database, tmp_path):
    later = NOW + 120 * 86400
    pl = _plugin(database, tmp_path, now=later)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_NO_DATA
    age = database.read("RAIMDATAAGE")
    assert age[4] is False and 118 <= age[0] <= 119


def test_a_fresh_pack_reports_its_age(database, tmp_path):
    # The route commit's update cycle writes the age, before any prediction.
    _plugin(database, tmp_path, now=NOW + 10 * 86400)
    write_route(database, ROUTE, seq=1)
    assert database.read("RAIMDATAAGE")[0] == 8  # TOA 2026-11-29T17:04Z GPS
    assert database.read("RAIMDATAAGE")[4] is False


def test_a_new_pack_is_read_when_the_file_changes(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_AVAILABLE
    path = Path(pl.thread._raim_pack_cfg)
    doc = json.loads(path.read_text())
    doc["schema"] = "not-a-pack"
    path.write_text(json.dumps(doc) + "\n")
    write_route(database, ROUTE, seq=2)
    pl.thread._raim_drain()
    assert database.read("RAIMAUTO")[0] == rp.RAIM_NO_DATA


def test_the_prediction_never_writes_the_approach_or_integrity(database, tmp_path):
    pl = _plugin(database, tmp_path)
    write_route(database, ROUTE, seq=1)
    pl.thread._raim_pack_cfg = str(_write_pack(tmp_path, [(prn, NOW, NOW + 7200) for prn in ALL_PRNS], "dark.json"))
    _cmd(database, pl, "1 ACT 2")
    assert database.read("RAIMAUTO")[0] == rp.RAIM_UNAVAILABLE
    writes = []
    for key in ("FPLAPR", "FPLINTEG"):
        database.callback_add("t", key, lambda k, v, u: writes.append(k), None)
    pl.thread._raim_auto("approach arm")
    pl.thread._raim_drain()
    assert writes == []


def test_a_raim_request_does_not_stand_the_restore_down(database, tmp_path):
    pl = _plugin(database, tmp_path)
    pl.thread._restore_done = False
    write_route(database, ROUTE, seq=1)
    assert pl.thread._bus_intent_before_restore  # the commit did
    pl.thread._bus_intent_before_restore = False
    _cmd(database, pl, "2 RAIM")
    assert pl.thread._bus_intent_before_restore is False
