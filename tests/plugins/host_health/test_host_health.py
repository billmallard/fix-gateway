"""
The display computer's own health (BOX3, fix-gateway#707; AER-8974).

The plugin reads a fake sysfs tree laid out as each bench computer's was
(sensors.py's docstring), so every sensor can be present, missing or set.
Neither bench has a fan speed sensor, so the fan cases here are the only
proof of DISPLAY FAN short of a fitted fan.

Coverage:
  - Each key from the Beelink's and the Pi 5's sensors; a sensor the
    computer lacks is written failed, never as a good value
  - DSPFANFx: raised only after fan_delay while the fan should turn and
    does not; not for a fan off because the box is cool; cleared when it
    turns; failed without a speed or a way to tell it should turn
  - DSPHOTx: at hot_margin below the slow-down point, with hysteresis; on
    slowing; failed with neither a temperature nor a slowing report
  - CAS: DISPLAY FAN (advisory) and DISPLAY HOT (caution) raised, cleared,
    and silent while the sensor is missing, through the shipped catalogue
"""
import os

import pytest
import yaml

from fixgw.plugins import cas
from fixgw.plugins import host_health
from fixgw.plugins.host_health import sensors

SHIPPED = "src/fixgw/config/connections/host_health.yaml"
CAS_SHIPPED = "src/fixgw/config/connections/cas.yaml"
KEYS = ("DSPTEMP1", "DSPFAN1", "DSPSLOW1", "DSPFANF1", "DSPHOT1")


def put(root, path, text):
    p = os.path.join(str(root), path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("{}\n".format(text))


def zone(root, n, kind, milli, trips=()):
    d = "/sys/class/thermal/thermal_zone{}".format(n)
    put(root, d + "/type", kind)
    put(root, d + "/temp", milli)
    for i, (t, m) in enumerate(trips):
        put(root, "{}/trip_point_{}_type".format(d, i), t)
        put(root, "{}/trip_point_{}_temp".format(d, i), m)


def beelink(root, pkg=48000, counts=6303):
    """The Beelink's tree: acpitz first, then the package; coretemp's
    throttle point; per-CPU throttle counters; no fan speed."""
    zone(root, 0, "acpitz", 27800, [("critical", 110000), ("active", 40000)])
    zone(root, 2, "x86_pkg_temp", pkg)
    put(root, "/sys/class/hwmon/hwmon0/name", "acpitz")
    put(root, "/sys/class/hwmon/hwmon2/name", "coretemp")
    put(root, "/sys/class/hwmon/hwmon2/temp1_input", pkg)
    put(root, "/sys/class/hwmon/hwmon2/temp1_max", 105000)
    for cpu in range(4):
        throttle(root, cpu, counts)


def throttle(root, cpu, count):
    d = "/sys/devices/system/cpu/cpu{}/thermal_throttle".format(cpu)
    put(root, d + "/core_throttle_count", count)
    put(root, d + "/package_throttle_count", count)


def pi5(root, milli=52900):
    """The Pi 5's tree: cpu-thermal with the cooler's active trips; no fan."""
    put(root, "/proc/device-tree/model", "Raspberry Pi 5 Model B Rev 1.1")
    zone(root, 0, "cpu-thermal", milli,
         [("critical", 110000), ("active", 50000), ("active", 60000),
          ("active", 67500), ("active", 75000)])
    put(root, "/sys/class/hwmon/hwmon0/name", "cpu_thermal")


def fan(root, rpm, pwm=None):
    """A Pi 5 active cooler: pwmfan with its speed and, if given, drive."""
    put(root, "/sys/class/hwmon/hwmon4/name", "pwmfan")
    put(root, "/sys/class/hwmon/hwmon4/fan1_input", rpm)
    if pwm is not None:
        put(root, "/sys/class/hwmon/hwmon4/pwm1", pwm)


class Throttled:
    """vcgencmd get_throttled."""

    def __init__(self, word=0xE0000):
        self.word = word

    def __call__(self, args, **kw):
        assert args == ["vcgencmd", "get_throttled"]

        class R:
            returncode = 0
            stdout = "throttled=0x{:x}\n".format(self.word)
        return R()


def shipped():
    with open(SHIPPED) as f:
        return yaml.safe_load(f)["host_health"]


def make(database, root, run=None, **options):
    config = shipped()
    config.update(options, root=str(root))
    p = host_health.Plugin("host_health", config, None)
    p.monitor.run = run or Throttled()
    return p


def step(p, now):
    p.publish(p.monitor.step(now))


def value(database, key):
    v, _a, old, bad, fail, _s = database.read(key)
    return None if (old or bad or fail) else v


# -- the sensors, as each bench computer has them ----------------------------

def test_the_beelink_reports_temperature_limit_and_slowing_but_no_fan(
        database, tmp_path):
    beelink(tmp_path)
    p = make(database, tmp_path)
    step(p, 0.0)
    assert value(database, "DSPTEMP1") == 48.0
    assert p.status["Slows itself at C"] == 105.0
    # The first pass has no earlier count to compare with.
    assert value(database, "DSPSLOW1") is None
    assert value(database, "DSPFAN1") is None
    assert value(database, "DSPFANF1") is None
    assert value(database, "DSPHOT1") is False
    step(p, 2.0)
    assert value(database, "DSPSLOW1") is False
    throttle(tmp_path, 1, 6304)
    step(p, 4.0)
    assert value(database, "DSPSLOW1") is True
    assert value(database, "DSPHOT1") is True
    step(p, 6.0)
    assert value(database, "DSPSLOW1") is False


def test_the_temperature_is_the_package_not_the_board(tmp_path):
    beelink(tmp_path)
    assert sensors.cpu_temp(str(tmp_path)) == 48.0
    assert sensors.cpu_temp(str(tmp_path), zone="acpitz") == 27.8


def test_the_pi_reports_temperature_and_the_firmware_limit(database, tmp_path):
    pi5(tmp_path)
    p = make(database, tmp_path, run=Throttled(0xE0000))
    step(p, 0.0)
    assert value(database, "DSPTEMP1") == 52.9
    assert p.status["Slows itself at C"] == 80.0
    # 0xe0000: throttling has happened since boot, not now.
    assert value(database, "DSPSLOW1") is False
    assert value(database, "DSPHOT1") is False
    assert value(database, "DSPFAN1") is None
    assert value(database, "DSPFANF1") is None


@pytest.mark.parametrize("word, slowing", [
    (0x0, False), (0x2, True), (0x4, True), (0x8, True),
    # Capped or throttled under an under-voltage is the supply, not heat.
    (0x3, False), (0x5, False), (0x50005, False), (0xE0000, False),
    # The soft temperature limit is heat whatever the voltage (AER-9001 A).
    (0x9, True), (0xF, True),
])
def test_pi_throttle_bits(word, slowing):
    assert sensors.pi_slowing(word) is slowing


def test_no_vcgencmd_is_no_slowing_report(database, tmp_path):
    pi5(tmp_path)

    def missing(args, **kw):
        raise FileNotFoundError("vcgencmd")

    p = make(database, tmp_path, run=missing)
    step(p, 0.0)
    assert value(database, "DSPSLOW1") is None
    # The temperature still judges DISPLAY HOT.
    assert value(database, "DSPHOT1") is False


def test_a_computer_with_no_sensors_writes_every_key_failed(database, tmp_path):
    p = make(database, tmp_path)
    step(p, 0.0)
    step(p, 2.0)
    for key in KEYS:
        assert database.read(key)[4] is True, key
        assert value(database, key) is None, key


def test_a_key_that_comes_back_is_valid_again(database, tmp_path):
    p = make(database, tmp_path)
    step(p, 0.0)
    assert value(database, "DSPTEMP1") is None
    pi5(tmp_path)
    step(p, 2.0)
    assert value(database, "DSPTEMP1") == 52.9


# -- DSPFANFx ----------------------------------------------------------------

def test_a_commanded_fan_that_does_not_turn_fails_after_the_delay(
        database, tmp_path):
    pi5(tmp_path)
    fan(tmp_path, rpm=0, pwm=75)
    p = make(database, tmp_path)
    step(p, 0.0)
    assert value(database, "DSPFAN1") == 0
    assert value(database, "DSPFANF1") is False
    step(p, 29.9)
    assert value(database, "DSPFANF1") is False
    step(p, 30.0)
    assert value(database, "DSPFANF1") is True
    fan(tmp_path, rpm=3100, pwm=75)
    step(p, 32.0)
    assert value(database, "DSPFAN1") == 3100
    assert value(database, "DSPFANF1") is False


def test_a_fan_off_because_the_box_is_cool_never_fails(database, tmp_path):
    pi5(tmp_path, milli=45000)
    fan(tmp_path, rpm=0, pwm=0)
    p = make(database, tmp_path)
    for t in range(0, 600, 2):
        step(p, float(t))
        assert value(database, "DSPFANF1") is False


def test_a_turning_fan_never_fails(database, tmp_path):
    pi5(tmp_path, milli=70000)
    fan(tmp_path, rpm=4200, pwm=180)
    p = make(database, tmp_path)
    for t in range(0, 120, 2):
        step(p, float(t))
        assert value(database, "DSPFANF1") is False


def test_a_spin_up_inside_the_delay_does_not_fail(database, tmp_path):
    pi5(tmp_path)
    fan(tmp_path, rpm=0, pwm=75)
    p = make(database, tmp_path)
    step(p, 0.0)
    step(p, 20.0)
    fan(tmp_path, rpm=2500, pwm=75)
    step(p, 22.0)
    fan(tmp_path, rpm=0, pwm=75)
    # The delay starts again from the new stop.
    step(p, 24.0)
    step(p, 50.0)
    assert value(database, "DSPFANF1") is False
    step(p, 54.0)
    assert value(database, "DSPFANF1") is True


def test_without_a_drive_the_first_active_trip_says_the_fan_should_turn(
        database, tmp_path):
    pi5(tmp_path, milli=49000)
    fan(tmp_path, rpm=0)
    p = make(database, tmp_path)
    step(p, 0.0)
    step(p, 40.0)
    assert value(database, "DSPFANF1") is False
    pi5(tmp_path, milli=51000)
    step(p, 42.0)
    step(p, 72.0)
    assert value(database, "DSPFANF1") is True


def test_fan_on_temp_overrides_the_trip(database, tmp_path):
    pi5(tmp_path, milli=55000)
    fan(tmp_path, rpm=0)
    p = make(database, tmp_path, fan_on_temp=60)
    step(p, 0.0)
    step(p, 40.0)
    assert value(database, "DSPFANF1") is False


def test_no_way_to_tell_the_fan_should_turn_is_failed(database, tmp_path):
    zone(tmp_path, 0, "x86_pkg_temp", 60000)
    fan(tmp_path, rpm=0)
    p = make(database, tmp_path)
    step(p, 0.0)
    step(p, 40.0)
    assert value(database, "DSPFAN1") == 0
    assert value(database, "DSPFANF1") is None


def test_fan_files_name_a_fan_the_search_does_not_find(database, tmp_path):
    beelink(tmp_path)
    put(tmp_path, "/fan/rpm", 0)
    put(tmp_path, "/fan/pwm", 120)
    p = make(database, tmp_path,
             fan_rpm_file=str(tmp_path / "fan/rpm"),
             fan_pwm_file=str(tmp_path / "fan/pwm"))
    step(p, 0.0)
    step(p, 30.0)
    assert value(database, "DSPFANF1") is True


# -- DSPHOTx -----------------------------------------------------------------

def test_hot_at_the_margin_below_the_limit_with_hysteresis(database, tmp_path):
    pi5(tmp_path, milli=74900)
    p = make(database, tmp_path, run=Throttled(0))
    step(p, 0.0)
    assert value(database, "DSPHOT1") is False
    pi5(tmp_path, milli=75000)
    step(p, 2.0)
    assert value(database, "DSPHOT1") is True
    pi5(tmp_path, milli=72100)
    step(p, 4.0)
    assert value(database, "DSPHOT1") is True
    pi5(tmp_path, milli=71900)
    step(p, 6.0)
    assert value(database, "DSPHOT1") is False


def test_slowing_is_hot_at_any_temperature(database, tmp_path):
    pi5(tmp_path, milli=50000)
    p = make(database, tmp_path, run=Throttled(0x8))
    step(p, 0.0)
    assert value(database, "DSPSLOW1") is True
    assert value(database, "DSPHOT1") is True


def test_slow_limit_sets_the_point_where_the_computer_does_not_say(
        database, tmp_path):
    zone(tmp_path, 0, "x86_pkg_temp", 81000)
    p = make(database, tmp_path)
    step(p, 0.0)
    assert value(database, "DSPHOT1") is None
    p = make(database, tmp_path, slow_limit=85)
    step(p, 0.0)
    assert value(database, "DSPHOT1") is True


def test_a_second_display_computer_writes_its_own_set(database, tmp_path):
    pi5(tmp_path)
    p = make(database, tmp_path, box=2)
    step(p, 0.0)
    assert value(database, "DSPTEMP2") == 52.9
    assert database.read("DSPTEMP1")[0] == 0.0


def test_a_box_past_the_database_is_refused(database, tmp_path):
    with pytest.raises(KeyError):
        make(database, tmp_path, box=3)


def test_the_plugin_thread_writes_and_stops(database, tmp_path):
    pi5(tmp_path)
    p = make(database, tmp_path, interval=0.05)
    p.start()
    try:
        from tests.waiting import wait_until
        wait_until(lambda: value(database, "DSPTEMP1") == 52.9,
                   message="DSPTEMP1 written by the thread")
    finally:
        p.shutdown()
    assert not p.is_running()


# -- CAS: the two lines through the shipped catalogue ------------------------

class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_cas(database):
    with open(CAS_SHIPPED) as f:
        config = yaml.safe_load(f)["cas"]
    c = cas.Plugin("cas", config, None)
    c.clock = Clock()
    c.setup()
    c.step(now=c.clock.t)
    database.write("CASACK", database.read("CASSEQ")[0])
    cas_step(c, 0.1)
    return c


def cas_step(c, dt=0.0):
    c.clock.t += dt
    c.step(now=c.clock.t)


def cas_lines(database):
    out = []
    for k in cas.SLOT_KEYS:
        s = database.read(k)[0]
        if s:
            level, _ack, ident, text, detail = s.split("|")
            out.append((int(level), ident, text, detail))
    return out


def cas_ids(database):
    return [line[1] for line in cas_lines(database)]


def test_display_fan_is_an_advisory_raised_and_cleared(database, tmp_path):
    pi5(tmp_path)
    fan(tmp_path, rpm=0, pwm=75)
    p = make(database, tmp_path)
    c = make_cas(database)
    step(p, 0.0)
    cas_step(c)
    assert "DSPFAN1" not in cas_ids(database)
    step(p, 30.0)
    cas_step(c)
    assert (1, "DSPFAN1", "DISPLAY FAN", "DISPLAY COMPUTER 1") in \
        cas_lines(database)
    fan(tmp_path, rpm=3000, pwm=75)
    step(p, 32.0)
    cas_step(c)
    assert "DSPFAN1" not in cas_ids(database)


def test_display_hot_is_a_caution_held_10_s_after_it_clears(database, tmp_path):
    pi5(tmp_path, milli=78000)
    p = make(database, tmp_path, run=Throttled(0))
    c = make_cas(database)
    step(p, 0.0)
    cas_step(c)
    assert (2, "DSPHOT1", "DISPLAY HOT", "DISPLAY COMPUTER 1") in \
        cas_lines(database)
    pi5(tmp_path, milli=60000)
    step(p, 2.0)
    cas_step(c)
    cas_step(c, 9.9)
    assert "DSPHOT1" in cas_ids(database)
    cas_step(c, 0.2)
    assert "DSPHOT1" not in cas_ids(database)


def test_both_lines_silent_on_a_computer_without_the_sensors(database, tmp_path):
    p = make(database, tmp_path)
    c = make_cas(database)
    for t in range(0, 120, 2):
        step(p, float(t))
        cas_step(c, 2.0)
        assert not {"DSPFAN1", "DSPHOT1"} & set(cas_ids(database))


def test_a_line_raised_goes_when_its_sensor_is_lost(database, tmp_path):
    """A failed key is not a good value, and not a reason to keep the line:
    the line goes, and the sensor's loss is not itself an alert here."""
    pi5(tmp_path)
    fan(tmp_path, rpm=0, pwm=75)
    p = make(database, tmp_path)
    c = make_cas(database)
    step(p, 0.0)
    step(p, 30.0)
    cas_step(c)
    assert "DSPFAN1" in cas_ids(database)
    os.remove(str(tmp_path / "sys/class/hwmon/hwmon4/fan1_input"))
    step(p, 32.0)
    cas_step(c)
    assert value(database, "DSPFANF1") is None
    assert "DSPFAN1" not in cas_ids(database)


def test_a_second_computers_lines_stay_silent_on_a_one_display_install(
        database, tmp_path):
    pi5(tmp_path, milli=79000)
    fan(tmp_path, rpm=0, pwm=75)
    p = make(database, tmp_path)
    c = make_cas(database)
    step(p, 0.0)
    step(p, 30.0)
    cas_step(c)
    ids = cas_ids(database)
    assert {"DSPFAN1", "DSPHOT1"} <= set(ids)
    assert not {"DSPFAN2", "DSPHOT2"} & set(ids)
