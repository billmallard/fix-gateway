#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.

"""The display computer's own sensors, read from Linux sysfs (BOX3).

Every reader returns None when the computer does not report the thing, and
never a made-up good value. ``root`` is the filesystem root, so a test can
lay out a fake ``sys`` tree. Seen on the two benches (AER-8974, 2026-12-25):

  Beelink (Intel N150)  thermal zone ``x86_pkg_temp``; hwmon ``coretemp``
                        with ``temp1_max`` 105 C, where the processor slows
                        itself; ``thermal_throttle/*_throttle_count`` per
                        CPU; ACPI ``Fan`` cooling devices, but no fan speed.
  Raspberry Pi 5        thermal zone ``cpu-thermal`` with active trip points
                        from 50 C; ``vcgencmd get_throttled``; no fan
                        fitted, so no ``pwmfan`` hwmon and no fan speed.
"""

import glob
import os
import subprocess

# Thermal zone types that are the processor, best first. ``acpitz`` is not:
# on the Beelink it reads the board, 20 C below the package.
CPU_ZONES = ("x86_pkg_temp", "cpu-thermal", "cpu_thermal", "soc-thermal",
             "soc_thermal")
# The Raspberry Pi firmware throttles the ARM cores from 80 C (Raspberry Pi
# documentation, "Frequency management and thermal control"). It publishes
# no file with the point; temp_limit=0 from vcgencmd means the default.
PI_SLOW_C = 80.0
# vcgencmd get_throttled bits: 0 under-voltage now, 1 ARM frequency capped,
# 2 throttled now, 3 soft temperature limit active. Capped or throttled
# under an under-voltage is the supply, not heat; the soft temperature limit
# is heat whatever the voltage, so a sagging bus on a hot day still reads
# slowing (Safety and Compliance, AER-9001 finding A).
PI_UNDERVOLT = 0x1
PI_CAPPED_BITS = 0x2 | 0x4
PI_SOFT_TEMP = 0x8


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, ValueError):
        return None


def _number(path):
    text = _read(path)
    if text is None:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _p(root, path):
    return os.path.join(root, path.lstrip("/"))


def _hwmons(root):
    """(name, directory) for each hwmon device."""
    out = []
    for d in sorted(glob.glob(_p(root, "/sys/class/hwmon/hwmon*"))):
        out.append((_read(os.path.join(d, "name")) or "", d))
    return out


def cpu_zone(root, zone=None):
    """The processor's thermal zone directory, or None. ``zone`` names its
    type and overrides the search."""
    wanted = (zone,) if zone else CPU_ZONES
    zones = {}
    for d in sorted(glob.glob(_p(root, "/sys/class/thermal/thermal_zone*"))):
        zones.setdefault(_read(os.path.join(d, "type")), d)
    for t in wanted:
        if t in zones:
            return zones[t]
    return None


def cpu_temp(root, zone=None):
    """The processor temperature, degrees C, or None."""
    d = cpu_zone(root, zone)
    if d is None:
        return None
    milli = _number(os.path.join(d, "temp"))
    return None if milli is None else milli / 1000.0


def first_active_trip(root, zone=None):
    """The lowest ``active`` trip point of the processor zone, degrees C:
    where the kernel starts a fan it drives. None if there is none."""
    d = cpu_zone(root, zone)
    if d is None:
        return None
    temps = []
    for t in glob.glob(os.path.join(d, "trip_point_*_type")):
        if _read(t) == "active":
            milli = _number(t[: -len("_type")] + "_temp")
            if milli is not None and milli > 0:
                temps.append(milli / 1000.0)
    return min(temps) if temps else None


def is_raspberry_pi(root):
    model = _read(_p(root, "/proc/device-tree/model")) or ""
    return model.startswith("Raspberry Pi")


def slow_limit(root):
    """The temperature at which this processor slows itself, degrees C, or
    None. Intel's ``coretemp`` reports it (``temp1_max``, the package's
    throttle point); the Raspberry Pi firmware's is fixed."""
    for name, d in _hwmons(root):
        if name == "coretemp":
            for f in ("temp1_max", "temp1_crit"):
                milli = _number(os.path.join(d, f))
                if milli is not None and milli > 0:
                    return milli / 1000.0
    if is_raspberry_pi(root):
        return PI_SLOW_C
    return None


def fan_dir(root, hwmon=None):
    """The hwmon directory with a fan speed (``fan1_input``), or None.
    ``hwmon`` names the device and overrides the search."""
    for name, d in _hwmons(root):
        if hwmon and name != hwmon:
            continue
        if os.path.exists(os.path.join(d, "fan1_input")):
            return d
    return None


def fan_rpm(d):
    """The fan speed in RPM from a fan hwmon directory or file, or None."""
    if d is None:
        return None
    path = d if os.path.isfile(d) else os.path.join(d, "fan1_input")
    rpm = _number(path)
    return None if rpm is None or rpm < 0 else int(rpm)


def fan_pwm(d):
    """The drive the kernel commands on the fan, 0 to 255, or None when the
    fan's driver does not say (``pwm1`` beside the speed)."""
    if d is None:
        return None
    path = d if os.path.isfile(d) else os.path.join(d, "pwm1")
    pwm = _number(path)
    return None if pwm is None or pwm < 0 else int(pwm)


def throttle_count(root):
    """Intel's count of thermal slow-downs since boot, summed over the
    processors' core and package counters, or None."""
    files = glob.glob(_p(root, "/sys/devices/system/cpu/cpu[0-9]*/"
                                "thermal_throttle/*_throttle_count"))
    total = None
    for f in files:
        n = _number(f)
        if n is not None:
            total = (total or 0) + int(n)
    return total


def vcgencmd_throttled(run=subprocess.run):
    """The Raspberry Pi firmware's throttle word, or None without vcgencmd
    or its permission (``/dev/vcio``, group video)."""
    try:
        r = run(["vcgencmd", "get_throttled"], capture_output=True,
                text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or "=" not in r.stdout:
        return None
    try:
        return int(r.stdout.strip().split("=", 1)[1], 16)
    except ValueError:
        return None


def pi_slowing(word):
    """True when the Pi firmware is slowing the processor for heat now."""
    if word is None:
        return None
    if word & PI_SOFT_TEMP:
        return True
    return bool(word & PI_CAPPED_BITS) and not word & PI_UNDERVOLT
