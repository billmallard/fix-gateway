"""fixgw.tools.lanesim: the lane rig's emulator, faults and judge (LRIG0,
AER-7293).

Each emulator encoding goes through the real plugin that reads it in the
aircraft, into the real database: the mavlink plugin's Mav.process on
messages pymavlink parsed from the emulator's bytes, the onspeed plugin's
line reader, and the dronecan plugin on a pty with python-can's serial
interface.  The fault tests drive the emulator on a simulated clock, one
cycle at a time, and read the key the plugin wrote after each cycle.
"""

import math
import statistics
import time

import pytest
from pymavlink import mavutil

import fixgw.plugins.dronecan as dc_plugin
import fixgw.plugins.mavlink as mav_plugin
import fixgw.plugins.onspeed as onspeed
from fixgw import airdata, cfg
from fixgw.tools import dronecan_sim
from fixgw.tools.lanesim import scenario as scn
from fixgw.tools.lanesim import wire
from fixgw.tools.lanesim.faults import Fault, FaultSet
from fixgw.tools.lanesim.lane import LaneEmulator, Pty
from fixgw.tools.lanesim.truth import CHANNELS, SyntheticTruth, XPlaneTruth
from tests.plugins.mavlink.test_mavlink import FakeConn, make_mav
from tests.waiting import wait_until

# Values with no symmetry to hide a swapped or mis-signed field.
TRUTH = {
    "pitch": -3.4,
    "roll": 12.3,
    "heading": 250.0,
    "yaw_rate": 1.7,
    "ias": 104.6,
    "tas": 112.2,
    "palt": 6230.0,
    "msl": 6400.0,
    "agl": 5100.0,
    "vs": -350.0,
    "aoa": 5.6,
    "oat": -4.0,
    "alat": 0.05,
}


def steady(**over):
    return SyntheticTruth("steady", dict(TRUTH, **over))


def indicated(database, palt):
    """ALT for a pressure altitude at the database's BARO (29.92 inHg, not
    ISA's 29.92126, so about 1.2 ft apart)."""
    return palt - airdata.baro_offset_ft(value(database, "BARO"))


def value(database, key):
    v = database.read(key)
    return v[0] if isinstance(v, tuple) else v


def flags(database, key):
    _v, _ann, old, bad, fail, _sec = database.read(key)
    return old, bad, fail


# -- the plugins, in process --------------------------------------------


class MavLane:
    """The mavlink plugin's message handler fed the emulator's bytes."""

    def __init__(self):
        plugin = mav_plugin.Plugin("mavlink", {"type": "serial"}, {})
        self.mav = make_mav(
            parent=plugin,
            options={"airspeed": True, "ahrs": True, "accel": True, "pressure": True},
        )
        self.parser = mavutil.mavlink.MAVLink(None)

    def feed(self, data):
        msgs = self.parser.parse_buffer(data) or []
        self.mav.conn = FakeConn(msgs)
        for _ in msgs:
            self.mav.process()
        return [m.get_type() for m in msgs]


class OnspeedLane:
    def __init__(self):
        self.plugin = onspeed.Plugin(
            "onspeed",
            {"port": "/dev/null", "attitude": True, "airspeed": True, "altitude": True},
            {},
        )
        # The reader drops everything up to the first newline.
        self.plugin.thread.feed(b"\n")

    def feed(self, data):
        self.plugin.thread.feed(data)


def run(emulator, lane, times):
    """Drive the emulator at each simulated time; yield (t, values) after
    the plugin has taken that cycle."""
    for t in times:
        values, _failed, data = emulator.cycle(t)
        lane.feed(data)
        yield t, values


def emulator(protocol, truth, faults=()):
    em = LaneEmulator(protocol, truth, faults, port=_NoPort())
    return em


class _NoPort:
    path = None

    def write(self, data):
        pass

    def drain(self):
        pass

    def close(self):
        pass


def ticks(start, end, rate=10.0):
    n = int(round((end - start) * rate))
    return [start + i / rate for i in range(n)]


# -- encodings: each plugin decodes the emulator to truth -----------------


def test_mavlink_encoding_decodes_to_truth(database):
    # The truth's heading is true; the plugin makes HEAD magnetic with
    # MAGVAR, positive west (ATTSRC2).
    database.write("MAGVAR", -10.0)
    lane = MavLane()
    em = emulator("mavlink", steady())
    seen = set()
    # 20 cycles: the plugin averages IAS over its last 15 messages.
    for t, _v in run(em, lane, ticks(0, 2)):
        pass
    seen.update(lane.feed(em.cycle(2.0)[2]))
    assert {"ATTITUDE", "VFR_HUD", "SCALED_PRESSURE", "SCALED_IMU", "GLOBAL_POSITION_INT"} <= seen
    assert value(database, "ROLL") == pytest.approx(12.3, abs=0.01)
    assert value(database, "PITCH") == pytest.approx(-3.4, abs=0.01)
    assert value(database, "YAW") == pytest.approx(250.0 - 360.0, abs=0.01)
    assert value(database, "HEAD") == pytest.approx(240.0, abs=0.01)
    assert value(database, "IAS") == pytest.approx(104.6, abs=0.01)
    assert value(database, "VS") == pytest.approx(-350.0, abs=1)
    assert value(database, "ALT") == pytest.approx(indicated(database, 6230.0), abs=0.01)
    assert value(database, "AGL") == pytest.approx(5100.0, abs=0.01)
    assert value(database, "ALAT") == pytest.approx(0.05, abs=0.001)
    for key in ("ROLL", "PITCH", "IAS", "ALT", "VS"):
        assert flags(database, key) == (False, False, False), key


def test_mavlink_tas_is_ias_at_the_isa_density_of_the_pressure_altitude(database):
    # The plugin computes TAS from VFR_HUD.airspeed (IAS) at the ISA density
    # of SCALED_PRESSURE's pressure altitude, at standard temperature
    # (BRF44).  It is not truth TAS: the truth's TAS and OAT are not a
    # standard day, and MAVLink carries no OAT.  Pinned so a scenario author
    # does not judge TAS against truth on this protocol.
    lane = MavLane()
    for _t, _v in run(emulator("mavlink", steady()), lane, ticks(0, 2)):
        pass
    tas = airdata.true_airspeed(TRUTH["ias"], TRUTH["palt"])
    assert value(database, "TAS") == pytest.approx(tas, abs=0.05)
    assert tas != pytest.approx(TRUTH["tas"], abs=1.0)


def test_mavlink_attitude_follows_a_moving_profile_each_cycle(database):
    lane = MavLane()
    truth = SyntheticTruth("gentle")
    for t, v in run(emulator("mavlink", truth), lane, ticks(0, 30)):
        assert value(database, "ROLL") == pytest.approx(v["roll"], abs=0.01), t
        assert value(database, "PITCH") == pytest.approx(v["pitch"], abs=0.01), t


def test_onspeed_encoding_decodes_to_truth(database):
    lane = OnspeedLane()
    for _t, _v in run(emulator("onspeed", steady()), lane, ticks(0, 0.5)):
        pass
    assert value(database, "ROLL") == pytest.approx(12.3, abs=0.05)
    assert value(database, "PITCH") == pytest.approx(-3.4, abs=0.05)
    assert value(database, "IAS") == pytest.approx(104.6, abs=0.05)
    assert value(database, "ALT") == pytest.approx(indicated(database, 6230.0), abs=0.01)
    assert value(database, "AOA") == pytest.approx(5.6, abs=0.05)
    for key in ("ROLL", "PITCH", "IAS", "ALT", "AOA"):
        assert flags(database, key) == (False, False, False), key
    frame = lane.plugin.thread.last_frame
    assert frame.lateral_g == pytest.approx(-0.05)  # + leftward on the wire
    assert frame.yaw_rate == pytest.approx(1.7)


def test_onspeed_attitude_follows_a_moving_profile_each_cycle(database):
    lane = OnspeedLane()
    for t, v in run(emulator("onspeed", SyntheticTruth("gentle")), lane, ticks(0, 30)):
        assert value(database, "ROLL") == pytest.approx(v["roll"], abs=0.051), t
        assert value(database, "ALT") == pytest.approx(indicated(database, v["palt"]), abs=0.51), t


def _dronecan_plugin(channel, interface="serial"):
    text = (
        "load: yes\nmodule: fixgw.plugins.dronecan\ninterface: {}\nchannel: {}\n"
        "mapfile: '{}'\nCONFIGPATH: ''\n".format(interface, channel, scn.DRONECAN_MAP)
    )
    pl = dc_plugin.Plugin("dronecan", *cfg.from_yaml(text, metadata=True))
    pl.start()
    wait_until(lambda: pl.thread.node is not None, 10)
    return pl


def test_dronecan_encoding_decodes_to_truth_over_a_serial_pty(database):
    # The plugin on python-can's serial interface reading the emulator's pty:
    # the same link a bench lane uses.
    em = LaneEmulator("dronecan", steady(), rate=20)
    pl = _dronecan_plugin(em.port_path)
    try:
        em.start()
        wait_until(lambda: pl.mapping.write_count >= 25, 10)
        # float16 on the wire: steps of 0.03 m/s (0.06 kt) near 55 m/s and
        # 0.25 K near 270 K.
        assert value(database, "IAS") == pytest.approx(104.6, abs=0.1)
        assert value(database, "TAS") == pytest.approx(112.2, abs=0.1)
        assert value(database, "AIRPRESS") == pytest.approx(
            airdata.static_pressure_pa(6230.0), abs=0.01
        )
        assert value(database, "OAT") == pytest.approx(-4.0, abs=0.13)
        assert value(database, "AOA") == pytest.approx(5.6, abs=0.01)
        for key in ("IAS", "TAS", "AIRPRESS", "OAT", "AOA"):
            assert flags(database, key) == (False, False, False), key
        assert pl.nodes[dronecan_sim.AIR_DATA_NODE]["health"] == 0
    finally:
        em.close()
        pl.stop()


def test_serial_can_frame_is_python_cans_serial_framing():
    import can

    pty = Pty()
    bus = can.Bus(pty.path, interface="serial", timeout=1)
    try:
        pty.write(wire.serial_can_frame(0x1234567, b"\x01\x02\x03"))
        msg = bus.recv(1)
        assert msg.arbitration_id == 0x1234567 and msg.is_extended_id
        assert bytes(msg.data) == b"\x01\x02\x03"
    finally:
        bus.shutdown()
        pty.close()


# -- faults: each deviation reaches the lane's FIX keys as scripted --------


def test_drift_reaches_roll_as_scripted_and_stays_valid(database):
    lane = OnspeedLane()
    em = emulator("onspeed", SyntheticTruth("gentle"),
                  [{"type": "drift", "channel": "roll", "rate": 0.2, "start": 5}])
    for t, _v in run(em, lane, ticks(0, 40)):
        truth = em.truth.sample(t)["roll"]
        expect = truth + (0.2 * (t - 5) if t >= 5 else 0.0)
        assert value(database, "ROLL") == pytest.approx(expect, abs=0.051), t
        assert flags(database, "ROLL") == (False, False, False)
    assert value(database, "ROLL") - em.truth.sample(39.9)["roll"] == pytest.approx(6.98, abs=0.06)


def test_bias_steps_at_its_start_and_ends_at_its_end(database):
    lane = OnspeedLane()
    em = emulator("onspeed", SyntheticTruth("gentle"),
                  [{"type": "bias", "channel": "ias", "offset": -12, "start": 3, "end": 6}])
    for t, v in run(em, lane, ticks(0, 9)):
        expect = em.truth.sample(t)["ias"] - (12 if 3 <= t < 6 else 0)
        assert value(database, "IAS") == pytest.approx(expect, abs=0.051), t
        assert flags(database, "IAS") == (False, False, False)


def test_freeze_holds_the_value_valid_while_truth_moves(database):
    lane = OnspeedLane()
    em = emulator("onspeed", SyntheticTruth("gentle"),
                  [{"type": "freeze", "channel": "roll", "start": 2, "end": 12}])
    held = None
    for t, _v in run(em, lane, ticks(0, 15)):
        roll = value(database, "ROLL")
        if 2 <= t < 12:
            held = roll if held is None else held
            assert roll == held, t
            assert flags(database, "ROLL") == (False, False, False)
        else:
            assert roll == pytest.approx(em.truth.sample(t)["roll"], abs=0.051), t
    # Truth moved several degrees under the frozen value.
    assert abs(em.truth.sample(11.9)["roll"] - held) > 5


def test_latency_of_10_s_on_altitude_like_cert13h2(database):
    lane = OnspeedLane()
    em = emulator("onspeed", SyntheticTruth("gentle"),
                  [{"type": "latency", "channel": "palt", "delay": 10, "start": 0}])
    for t, _v in run(em, lane, ticks(0, 40)):
        if t >= 10:
            late = em.truth.sample(t - 10)["palt"]
            assert value(database, "ALT") == pytest.approx(indicated(database, late), abs=0.51), t
            assert flags(database, "ALT") == (False, False, False)
    # And it is not the current altitude: the lag is visible.
    assert abs(value(database, "ALT") - em.truth.sample(39.9)["palt"]) > 50


def _deviations(database, em, lane, key, channel, end=60):
    out = []
    for t, _v in run(em, lane, ticks(0, end)):
        out.append(value(database, key) - em.truth.sample(t)[channel])
    return out


def _lag1(xs):
    m = statistics.mean(xs)
    num = sum((a - m) * (b - m) for a, b in zip(xs, xs[1:]))
    return num / sum((a - m) ** 2 for a in xs)


def test_noise_is_white_with_the_scripted_sigma(database):
    em = emulator("onspeed", SyntheticTruth("steady"),
                  [{"type": "noise", "channel": "roll", "sigma": 2.0, "seed": 4}])
    d = _deviations(database, em, OnspeedLane(), "ROLL", "roll")
    assert statistics.pstdev(d) == pytest.approx(2.0, rel=0.15)
    assert abs(statistics.mean(d)) < 0.3
    assert abs(_lag1(d)) < 0.15


def test_turbulence_is_correlated_noise_with_the_scripted_sigma(database):
    em = emulator("onspeed", SyntheticTruth("steady"),
                  [{"type": "turbulence", "channel": "roll", "sigma": 2.0, "tau": 2.0,
                    "seed": 4}])
    d = _deviations(database, em, OnspeedLane(), "ROLL", "roll", end=300)
    # exp(-0.1 s / 2 s) = 0.95 between cycles.
    assert _lag1(d) > 0.85
    assert statistics.pstdev(d) == pytest.approx(2.0, rel=0.35)


def test_dropout_ages_the_key_old_then_recovers(database):
    lane = OnspeedLane()
    em = emulator("onspeed", steady(),
                  [{"type": "dropout", "channel": "roll", "start": 1, "end": 2}])
    list(run(em, lane, ticks(0, 1)))
    assert flags(database, "ROLL") == (False, False, False)
    _v, _f, data = em.cycle(1.0)
    assert data == b""  # the whole sentence goes: it carries every channel
    time.sleep(0.45)  # Behaviour under test: ROLL's 300 ms tol runs out with no write.
    assert flags(database, "ROLL")[0] is True
    lane.feed(em.cycle(2.0)[2])
    assert flags(database, "ROLL") == (False, False, False)
    assert value(database, "ROLL") == pytest.approx(12.3, abs=0.05)


def test_mavlink_dropout_of_roll_drops_attitude_only(database):
    em = emulator("mavlink", steady(), [{"type": "dropout", "channel": "roll", "start": 0}])
    lane = MavLane()
    types = lane.feed(em.cycle(0.0)[2])
    assert "ATTITUDE" not in types and "VFR_HUD" in types


def test_health_fault_on_dronecan_marks_the_keys_bad_with_sane_values(database):
    import can

    channel = "lanesim_health"
    pl = _dronecan_plugin(channel, interface="virtual")
    bus = can.Bus(channel, interface="virtual")
    em = emulator("dronecan", steady(), [{"type": "health", "start": 2, "end": 4}])
    try:
        def send(t):
            for i, d in em.encoder.frames(t, *em.faults.apply(t, em.truth.sample(t))):
                bus.send(can.Message(arbitration_id=i, data=d, is_extended_id=True))

        def ias_flags():
            return flags(database, "IAS")

        # NodeStatus goes last in a cycle, so its health applies from the next.
        for t in (0.0, 1.0):
            send(t)
        wait_until(lambda: pl.mapping.write_count >= 10, 5)
        assert ias_flags() == (False, False, False)
        for t in (2.0, 3.0):
            send(t)
        wait_until(lambda: ias_flags()[1] is True, 5)
        assert value(database, "IAS") == pytest.approx(104.6, abs=0.1)
        for t in (4.0, 5.0):
            send(t)
        wait_until(lambda: ias_flags() == (False, False, False), 5)
    finally:
        pl.stop()
        bus.shutdown()


def test_health_fault_on_mavlink_does_not_reach_the_keys_today(database):
    # The emulator clears SYS_STATUS sensor health as ArduPilot would; the
    # mavlink plugin does not read sensor health, so ROLL stays good.  Pinned
    # as it is, for the comparator and vote work (CERT13c/d) to change.
    em = emulator("mavlink", steady(), [{"type": "health", "start": 0}])
    lane = MavLane()
    parser = mavutil.mavlink.MAVLink(None)
    _v, failed, data = em.cycle(0.0)
    status = [m for m in parser.parse_buffer(data) if m.get_type() == "SYS_STATUS"]
    assert failed and status[0].onboard_control_sensors_health == 0
    lane.feed(data)
    assert flags(database, "ROLL") == (False, False, False)


def test_health_fault_on_onspeed_is_refused():
    with pytest.raises(ValueError, match="no health flag"):
        LaneEmulator("onspeed", steady(), [{"type": "health"}], port=_NoPort())


# -- the fault and truth layers on their own -------------------------------


def test_fault_spec_errors_are_named():
    with pytest.raises(ValueError, match="not one of"):
        Fault({"type": "wobble", "channel": "roll"})
    with pytest.raises(ValueError, match="needs rate"):
        Fault({"type": "drift", "channel": "roll"})
    with pytest.raises(ValueError, match="not a truth channel"):
        Fault({"type": "bias", "channel": "rol", "offset": 1})
    with pytest.raises(ValueError, match="unknown field"):
        Fault({"type": "bias", "channel": "roll", "offset": 1, "rate": 2})
    with pytest.raises(ValueError, match="ends before"):
        Fault({"type": "bias", "channel": "roll", "offset": 1, "start": 5, "end": 5})


def test_expected_deviation_sums_drift_and_bias():
    fs = FaultSet([
        {"type": "drift", "channel": "roll", "rate": 0.5, "start": 10},
        {"type": "bias", "channel": "roll", "offset": 2, "start": 0, "end": 15},
        {"type": "noise", "channel": "roll", "sigma": 1},
    ])
    assert fs.expected_deviation("roll", 5) == 2
    assert fs.expected_deviation("roll", 14) == pytest.approx(4)
    assert fs.expected_deviation("roll", 20) == pytest.approx(5)
    assert fs.expected_deviation("pitch", 20) == 0


def test_gentle_profile_turns_with_its_bank():
    truth = SyntheticTruth("gentle")
    # Right bank for the first half period: heading increases.
    h = [truth.sample(t)["heading"] for t in (0, 10, 20, 29)]
    assert h == sorted(h) and h[-1] - h[0] > 10
    assert set(truth.sample(3)) == set(CHANNELS)


def test_xplane_truth_reads_rref_and_sends_only_rref():
    import socket
    import struct

    sim = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sim.bind(("127.0.0.1", 0))
    sim.settimeout(2)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        local = s.getsockname()[1]
    xp = XPlaneTruth("127.0.0.1", sim.getsockname()[1], local_port=local)
    try:
        xp.start()
        requests = {}
        while len(requests) < len(xp.index):
            pkt, addr = sim.recvfrom(1024)
            assert pkt[:5] == b"RREF\x00", pkt[:5]
            freq, idx = struct.unpack_from("<ii", pkt, 5)
            requests[idx] = pkt[13:].rstrip(b"\0").decode()
        roll_idx = next(i for i, (ch, _r, _s) in xp.index.items() if ch == "roll")
        tas_idx = next(i for i, (ch, _r, _s) in xp.index.items() if ch == "tas")
        assert requests[roll_idx] == "sim/flightmodel/position/phi"
        sim.sendto(b"RREF," + struct.pack("<ifif", roll_idx, -7.5, tas_idx, 60.0), addr)
        wait_until(lambda: "tas" in xp.values, 2)
        assert xp.sample(0)["roll"] == -7.5
        assert xp.sample(0)["tas"] == pytest.approx(60.0 / 0.514444)
    finally:
        xp.stop()
        sim.close()


# -- the judge ----------------------------------------------------------------


def _scenario(criteria, faults=()):
    return scn.Scenario({
        "duration": 30,
        "lanes": {1: {"protocol": "mavlink"}, 2: {"protocol": "onspeed"}},
        "faults": list(faults),
        "criteria": criteria,
    })


def _record(roll1, roll2, flags2="00000", dt=0.1, end=30):
    samples = {(1, "ROLL"): [], (2, "ROLL"): []}
    truth = []
    for i in range(int(end / dt)):
        t = i * dt
        truth.append((t, {"roll": roll1(t)}))
        samples[(1, "ROLL")].append((t + 0.05, str(roll1(t)), "00000"))
        samples[(2, "ROLL")].append((t + 0.05, str(roll2(t)), flags2))
    return scn.Record(samples, truth)


def test_judge_scripted_difference_passes_on_the_scripted_drift():
    sc = _scenario(
        [{"type": "difference", "key": "ROLL", "lanes": [2, 1], "at": [20, 25],
          "expect": "scripted", "channel": "roll", "tol": 0.2}],
        [{"lane": 2, "type": "drift", "channel": "roll", "rate": 0.5, "start": 10}],
    )
    good = _record(lambda t: math.sin(t), lambda t: math.sin(t) + 0.5 * max(0, t - 10))
    assert scn.judge(sc, good)[0][1] is True
    half = _record(lambda t: math.sin(t), lambda t: math.sin(t) + 0.25 * max(0, t - 10))
    assert scn.judge(sc, half)[0][1] is False


def test_judge_scripted_difference_subtracts_lane_bs_own_faults():
    sc = _scenario(
        [{"type": "difference", "key": "ROLL", "lanes": [2, 1], "at": [20, 25],
          "expect": "scripted", "channel": "roll", "tol": 0.2}],
        [{"lane": 2, "type": "drift", "channel": "roll", "rate": 0.5, "start": 10},
         {"lane": 1, "type": "bias", "channel": "roll", "offset": 2.0}],
    )
    # At 22.5 s: lane 2 is +6.25, lane 1 is +2, so 2 - 1 is +4.25.
    rec = _record(lambda t: math.sin(t) + 2.0,
                  lambda t: math.sin(t) + 0.5 * max(0, t - 10))
    assert scn.judge(sc, rec)[0][1] is True


def test_judge_valid_fails_on_a_flag_or_a_gap():
    sc = _scenario([{"type": "valid", "lane": 2, "key": "ROLL", "window": [1, 29]}])
    assert scn.judge(sc, _record(math.sin, math.sin))[0][1] is True
    assert scn.judge(sc, _record(math.sin, math.sin, flags2="00100"))[0][1] is False
    gappy = _record(math.sin, math.sin, dt=0.5)
    assert scn.judge(sc, gappy)[0][1] is False


def test_judge_departs_needs_the_lane_to_be_wrong():
    crit = {"type": "departs", "lane": 2, "key": "ROLL", "channel": "roll",
            "window": [1, 29], "min": 0.5, "lag": 0.0}
    sc = _scenario([crit])
    assert scn.judge(sc, _record(math.sin, math.sin))[0][1] is False
    assert scn.judge(sc, _record(math.sin, lambda t: math.sin(t) + 1))[0][1] is True


def test_judge_track_and_flagged():
    sc = _scenario([
        {"type": "track", "lane": 1, "key": "ROLL", "channel": "roll", "window": [1, 29],
         "tol": 0.01, "lag": 0.0},
        {"type": "flagged", "lane": 2, "key": "ROLL", "flag": "bad", "window": [1, 29]},
    ])
    res = scn.judge(sc, _record(math.sin, math.sin, flags2="00100"))
    assert [r[1] for r in res] == [True, True]


def test_scenario_refuses_what_it_cannot_run():
    with pytest.raises(ValueError, match="no health flag"):
        scn.Scenario({"duration": 1, "lanes": {1: {"protocol": "onspeed"}},
                      "faults": [{"lane": 1, "type": "health"}]})
    with pytest.raises(ValueError, match="lacks"):
        scn.Scenario({"duration": 1, "lanes": {1: {"protocol": "mavlink"}},
                      "faults": [{"lane": 3, "type": "health"}]})
    with pytest.raises(ValueError, match="unknown protocol"):
        scn.Scenario({"duration": 1, "lanes": {1: {"protocol": "arinc429"}}})
