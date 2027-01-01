import json
import math

import pytest

import fixgw.plugins.gpsd as gpsd_plugin


class FakeLog:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, message):
        self.errors.append(message)

    def warning(self, message):
        self.warnings.append(message)


class FakeItem:
    def __init__(self, parent, key):
        self.parent, self.key = parent, key

    def set(self, value, bad=None):
        self.parent.writes.append((self.key, value))
        self.parent.bad[self.key] = bad


class FakeParent:
    def __init__(self):
        self.log = FakeLog()
        self.writes = []
        self.bad = {}

    def db_write(self, key, value):
        self.writes.append((key, value))

    def db_get_item(self, key):
        return FakeItem(self, key)


def gpsd_for(parent, config=None):
    """The plugin, with its log and database calls sent to parent."""
    p = gpsd_plugin.Plugin("gpsd", config or {}, {})
    p.log = parent.log
    p.db_write = lambda key, value: parent.db_write(key, value)
    p.db_get_item = lambda key: parent.db_get_item(key)
    return p


def test_main_thread_logs_connect_failure(monkeypatch):
    parent = FakeParent()
    thread = gpsd_for(parent)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "connect", lambda: (_ for _ in ()).throw(RuntimeError()))

    thread._work()

    assert parent.log.errors == ["Can't connect to gpsd"]


class FakeStream:
    """gpsd's side of the socket: answers each ?POLL with the next report.

    The plugin and py-gpsd2 both talk to gpsd through gpsd2.gpsd_stream, so
    driving the stream exercises the library's parsing as well as ours.
    """

    def __init__(self, thread, reports):
        self.thread = thread
        self.reports = list(reports)

    def write(self, text):
        pass

    def flush(self):
        pass

    def readline(self):
        report = self.reports.pop(0)
        if not self.reports:
            self.thread.stopping.set()
        return json.dumps(report) + "\n"


def poll(tpv, satellites=4, active=1):
    return {
        "class": "POLL",
        "active": active,
        "tpv": [dict(tpv, **{"class": "TPV"})],
        "sky": [{"class": "SKY", "satellites": [{"used": True}] * satellites}],
    }


def run_thread(monkeypatch, reports, config=None):
    parent = FakeParent()
    thread = gpsd_for(parent, config)
    stream = FakeStream(thread, reports)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "connect", lambda: None)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "gpsd_stream", stream, raising=False)
    monkeypatch.setattr(gpsd_plugin.time, "sleep", lambda _seconds: None)
    thread._work()
    thread.stop()   # gives the position slot back, as at shutdown
    return parent


FULL_3D = {
    "mode": 3,
    "lat": 41.0,
    "lon": -84.0,
    "track": 222.0,
    "speed": 60.0,
    "alt": 1000.0,
    "epx": 1.0,
    "epy": 1.5,
    "epv": 2.0,
    "eps": 3.0,
}


def test_main_thread_writes_2d_and_3d_fix_data_and_warning_path(monkeypatch):
    reports = [
        poll({"mode": 1}, active=0),
        poll(
            {
                "mode": 2,
                "lat": 40.0,
                "lon": -83.0,
                "track": 123.4,
                "speed": 50.0,
                "epx": 2.0,
                "epy": 2.0,
            },
            satellites=9,
        ),
        poll(FULL_3D, satellites=10),
    ]

    parent = run_thread(monkeypatch, reports)

    assert parent.log.warnings == ["gpsd warning: GPS not active"]
    assert ("GPS1SATS_VISIBLE", 9) in parent.writes
    assert ("GPS1FIX_TYPE", 2) in parent.writes
    assert ("GPS1LAT", 40.0) in parent.writes
    assert ("GPS1LONG", -83.0) in parent.writes
    assert ("GPS1TRACK", 123.4) in parent.writes
    assert ("GPS1GS", 50.0 * 1.94384) in parent.writes
    assert ("GPS1ACCURACY_HORIZ", math.hypot(2.0, 2.0) * 3.28084) in parent.writes
    assert ("GPS1SATS_VISIBLE", 10) in parent.writes
    assert ("GPS1FIX_TYPE", 3) in parent.writes
    assert ("GPS1TALT", 1000.0 * 3.28084) in parent.writes
    assert ("GPS1ACCURACY_HORIZ", math.hypot(1.0, 1.5) * 3.28084) in parent.writes
    assert ("GPS1ACCURACY_VERTICAL", 2.0 * 3.28084) in parent.writes
    assert ("GPS1ACCURACY_SPEED", 3.0 * 1.94384) in parent.writes


def test_main_thread_writes_satellite_status_without_position_for_no_fix(monkeypatch):
    parent = run_thread(monkeypatch, [poll({"mode": 1})])

    assert parent.writes == [("GPS1SATS_VISIBLE", 4), ("GPS1FIX_TYPE", 1)]


def test_main_thread_sleeps_between_polls(monkeypatch):
    # AER-6406: the sleep sat after the loop, so the thread polled gpsd as
    # fast as gpsd answered. Every poll must be followed by a pause.
    events = []
    parent = FakeParent()
    parent.db_write = lambda key, value: events.append("write")

    class CountingStream(FakeStream):
        def readline(self):
            events.append("poll")
            return super().readline()

    thread = gpsd_for(parent)
    stream = CountingStream(thread, [poll(FULL_3D)] * 3)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "connect", lambda: None)
    monkeypatch.setattr(gpsd_plugin.gpsd2, "gpsd_stream", stream, raising=False)
    monkeypatch.setattr(
        gpsd_plugin.time, "sleep", lambda seconds: events.append(("sleep", seconds))
    )

    thread._work()

    polls = [i for i, e in enumerate(events) if e == "poll"]
    sleeps = [i for i, e in enumerate(events) if isinstance(e, tuple)]
    assert len(polls) == 3
    assert len(sleeps) == 3
    # a pause between each pair of polls, not only after the last one
    assert all(polls[n] < sleeps[n] < polls[n + 1] for n in range(2))
    assert all(events[i][1] > 0 for i in sleeps)


@pytest.mark.parametrize(
    "missing, key",
    [
        ("epx", "GPS1ACCURACY_HORIZ"),
        ("epy", "GPS1ACCURACY_HORIZ"),
        ("alt", "GPS1TALT"),
        ("epv", "GPS1ACCURACY_VERTICAL"),
        ("eps", "GPS1ACCURACY_SPEED"),
        ("lat", "GPS1LAT"),
        ("lon", "GPS1LONG"),
        ("track", "GPS1TRACK"),
        ("speed", "GPS1GS"),
    ],
)
def test_absent_tpv_field_writes_nothing(monkeypatch, missing, key):
    # AER-6406: py-gpsd2 0.1.0 turns an absent TPV field into 0, and 0 ft of
    # GPS_ACCURACY_HORIZ is a perfect fix to the flight plan engine and the
    # best NACp to gdl90_out. An absent field writes nothing, so the key goes
    # old by its tol, the same silence every other source gives.
    tpv = {k: v for k, v in FULL_3D.items() if k != missing}

    parent = run_thread(monkeypatch, [poll(tpv)])

    written = dict(parent.writes)
    assert key not in written
    # the rest of the report is still published
    assert written["GPS1FIX_TYPE"] == 3
    assert len(written) == 9


def horizontal_accuracy_m(parent):
    return [v for k, v in parent.writes if k == "GPS1ACCURACY_HORIZ"][-1] / 3.28084


def test_horizontal_accuracy_covers_the_larger_axis(monkeypatch):
    # ACC1 (AER-6592): the key is a horizontal radius (AER-6461). epx is the
    # longitude error only, and the plugin wrote it alone, so a fix 30 m
    # uncertain in latitude read as 10 m to gdl90_out and the HAL check.
    tpv = dict(FULL_3D, epx=10.0, epy=30.0)

    parent = run_thread(monkeypatch, [poll(tpv)])

    assert horizontal_accuracy_m(parent) >= 30.0
    assert horizontal_accuracy_m(parent) == pytest.approx(math.hypot(10.0, 30.0))


def test_horizontal_accuracy_takes_gpsd_eph_when_present(monkeypatch):
    # eph is gpsd's own 2-D figure, from the receiver or from hdop.
    tpv = dict(FULL_3D, epx=10.0, epy=30.0, eph=40.0)

    parent = run_thread(monkeypatch, [poll(tpv)])

    assert horizontal_accuracy_m(parent) == pytest.approx(40.0)


def test_eph_alone_writes_horizontal_accuracy(monkeypatch):
    tpv = {k: v for k, v in FULL_3D.items() if k not in ("epx", "epy")}
    tpv["eph"] = 12.0

    parent = run_thread(monkeypatch, [poll(tpv)])

    assert horizontal_accuracy_m(parent) == pytest.approx(12.0)


def test_talt_is_bad_in_a_2d_fix_and_good_in_a_3d_fix(monkeypatch):
    # In a 2-D fix gpsd's height is held or invented: TALT goes out bad, so
    # the SVS camera does not fly on it (Elon's review on AER-6458).
    parent = run_thread(monkeypatch, [poll(dict(FULL_3D, mode=2, altMSL=300.0))])
    assert dict(parent.writes)["GPS1TALT"] == pytest.approx(300.0 * 3.28084)
    assert parent.bad["GPS1TALT"] is True
    parent = run_thread(monkeypatch, [poll(dict(FULL_3D, altMSL=300.0))])
    assert parent.bad["GPS1TALT"] is False


def test_talt_prefers_altmsl_over_the_deprecated_alt(monkeypatch):
    # gpsd 3.20+ sends altMSL and calls alt deprecated; TALT is MSL, so it
    # takes altMSL when gpsd sends one (GALT1/TALTSRC1, AER-6458).
    tpv = dict(FULL_3D, alt=1000.0, altMSL=970.0)
    parent = run_thread(monkeypatch, [poll(tpv)])
    written = dict(parent.writes)
    assert written["GPS1TALT"] == pytest.approx(970.0 * 3.28084)
    assert "GPS1ELLIPSOID_ALT" not in written


def test_present_zero_is_still_written(monkeypatch):
    # A real 0 (stationary, on the ellipsoid) is a value, not an absence.
    tpv = dict(FULL_3D, speed=0.0, alt=0.0, track=0.0)

    parent = run_thread(monkeypatch, [poll(tpv)])

    assert ("GPS1GS", 0.0) in parent.writes
    assert ("GPS1TALT", 0.0) in parent.writes
    assert ("GPS1TRACK", 0.0) in parent.writes


def test_the_configured_slot_is_the_one_written(monkeypatch):
    # SRC5a: a receiver writes only its own position slot; compute's select
    # copies one slot into LAT and the rest.
    parent = run_thread(monkeypatch, [poll(FULL_3D)], {"position_slot": 2})
    keys = {w[0] for w in parent.writes}
    assert {"GPS2LAT", "GPS2LONG", "GPS2TALT", "GPS2GS", "GPS2TRACK", "GPS2FIX_TYPE",
            "GPS2SATS_VISIBLE", "GPS2ACCURACY_HORIZ"} <= keys
    assert all(k.startswith("GPS2") for k in keys), keys


def test_a_slot_another_source_holds_is_refused(monkeypatch):
    from fixgw import position
    holder = object()
    assert position.claim_slot(1, "mavlink", holder) is None
    parent = run_thread(monkeypatch, [poll(FULL_3D)])
    assert parent.writes == []
    assert parent.log.errors == ["gpsd: no position written: position slot 1 is already "
                                 "mavlink's; give this plugin another position_slot (1 to 3)"]


@pytest.mark.parametrize("slot", [0, 4, "1", True])
def test_a_bad_position_slot_is_a_config_error(slot):
    with pytest.raises(ValueError, match="position_slot must be 1 to 3"):
        gpsd_plugin.Plugin("gpsd", {"position_slot": slot}, {})
