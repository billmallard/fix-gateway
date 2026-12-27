#!/usr/bin/env python3

#  Copyright (c) 2018 Phil Birkelbach
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307,
#  USA.import plugin

#  This is a compute plugin.  It calculates derivative points like averages,
#  minimums or maximums and the like.  Specific calculations for things like
#  True Airspeed could be done also.

import fixgw.plugin as plugin
import fixgw.database as database
from fixgw.database import read
import fixgw.quorum as quorum
import math
import os
import threading
import time

# Great-circle geodesy helpers live in fixgw.geo (FP2, fix-gateway#23) so the
# flightplan engine plugin can share the exact same implementation. Imported
# here (not re-defined) so this module's behaviour is unchanged.
from fixgw.geo import (
    _radians,
    _initial_bearing_rad,
    _great_circle_distance_rad,
    _normalize_angle_rad,
)

# The altimeter-setting formula lives in fixgw.airdata (CERT13h, AER-6082) so
# the onspeed plugin's ALT uses the same one.  BARO_PLAUSIBLE is re-exported.
from fixgw.airdata import BARO_PLAUSIBLE, baro_offset_ft  # noqa: F401
from fixgw.data_root import pack_path, pack_stamp
from fixgw.position import missing_keys


# The functions below cache each input's tuple from its last callback and OR
# the cached flags on every recompute.  Old is the one flag that changes with
# no write at all: the input simply outlives its tol, and its callback waits
# for the next database.update() tick, up to a second later.  A recompute in
# that window, triggered by a sibling input that is still updating, would
# otherwise publish a good output from a stale input (AER-4450).  So mark as
# old any cached input that reads old now.  Never clear it here: a fresh
# write always fires its own callback, which replaces the cached tuple.
def _refresh_old(vals, parent):
    for each, cached in vals.items():
        if isinstance(cached, tuple) and not cached[2]:
            if parent.db_read(each)[2]:
                vals[each] = cached[:2] + (True,) + cached[3:]


# Write a computed value and its flags as one update, so no callback pairs a
# value computed from a failed or stale input with good flags (AER-4470).  A
# failed output reads 0.0.
def _publish(o, value, old, bad, fail, secfail):
    o.set(0.0 if fail else value, old=old, bad=bad, fail=fail, secfail=secfail)


# Determine pressure altitude
# inputs: BARO, ALT (indicated altitude, read against that BARO setting)
# Pressure Altitude = Indicated Altitude in FT + (145442.2 * ( 1 - ( altimeter setting in inhg/29.92126)^.190261))
#
# This is the stack's one PALT writer (P3c, AER-4459). Quality:
#   - an input failed: PALT fails and reads 0.0.
#   - an input old (ALT stopped arriving): PALT is not recomputed, so it ages
#     out on its own tol at the same moment ALT does, and is flagged old. A
#     recompute would refresh PALT's timestamp and keep it reading fresh for
#     another tol from a dead input.
#   - an input bad, or BARO outside BARO_PLAUSIBLE: PALT is bad.
#   - ALT never published: PALT is never written and reads its initial 0.0,
#     old once its tol expires.
# BARO is a setting, not a measurement: it is written only when someone turns
# the knob, so an untouched BARO never fires a callback. Its current database
# value (the schema initial, 29.92, until set) is what every consumer shows,
# so it is read from the database when it has not been written. ALT is never
# read that way: its schema initial is not an altitude.


def altPressure(inputs, output, require_leader):
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        # This is to set the aux data in the output to one of the inputs
        o = parent.db_get_item(output)
        if type(value) != tuple:
            x = key.split(".")
            # we use the first input in the list to set the aux values
            if x[0] == inputs[0]:
                if o.get_aux_value(x[1]) != value:
                    o.set_aux_value(x[1], value)
            return
        vals[key] = value
        baro = inputs[0]
        alt = inputs[1]
        if vals[baro] is None:
            current = parent.db_get_item(baro).value
            if isinstance(current, tuple):
                vals[baro] = current
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        setting = vals[baro][0]
        if not BARO_PLAUSIBLE[0] <= setting <= BARO_PLAUSIBLE[1]:
            flag_bad = True

        if flag_fail or not flag_old:
            pa = 0.0
            if not flag_fail:
                pa = vals[alt][0] + baro_offset_ft(setting)
            _publish(o, pa, flag_old, flag_bad, flag_fail, flag_secfail)
        else:
            # Old, not failed: flags only.  set() would stamp the value and
            # keep PALT fresh from a dead input (see the quality notes above).
            # Each setter fires the callbacks, so old goes first and fail
            # clears last: coming straight from failed, PALT still holds the
            # 0.0 placeholder, and no step may show it with every flag good.
            o.old = flag_old
            o.bad = flag_bad
            o.secfail = flag_secfail
            o.fail = flag_fail

    return func


# Density altitude
# Standard Temperature = 15 – 1.98 * (A in ft) /1000
# Density Altitude = Pressure Altitude + (120 * (OAT deg C - Standard Temperature))
# inputs PALT OAT
# ISA temperature is defined on pressure altitude, so A is PALT, the first
# input, in both terms.  OAT is the last input.  Installed configs copied from
# before DALT1 (AER-6594) list PALT, TALT, OAT: a middle input is ignored and
# never waited on, so a panel with no TALT writer still gets DALT.
def altDensity(inputs, output, require_leader):
    palt = inputs[0]
    oat = inputs[-1]
    vals = {palt: None, oat: None}

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        # This is to set the aux data in the output to one of the inputs
        o = parent.db_get_item(output)
        if type(value) != tuple:
            x = key.split(".")
            # we use the first input in the list to set the aux values
            if x[0] == inputs[0]:
                if o.get_aux_value(x[1]) != value:
                    o.set_aux_value(x[1], value)
            return
        if key not in vals:
            return  # An ignored middle input
        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        da = None
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        st = 15 - (1.98 * (vals[palt][0]) / 1000)
        da = vals[palt][0] + (120 * (vals[oat][0] - st))
        _publish(o, da, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


# Determines the average of the inputs and writes that to output.  Like sum,
# average, max and span leave out an input no source has written: the shipped
# config names every cylinder up to the database's cylinder count, and a
# four-cylinder install on c: 6 would otherwise never publish (AER-6244).
# min still waits for every input: NAV1GSV is a min that must wait for both.
def averageFunction(inputs, output, require_leader):
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        o = parent.db_get_item(output)
        # This is to set the aux data in the output to one of the inputs
        if type(value) != tuple:
            x = key.split(".")
            # we use the first input in the list to set the aux values
            if x[0] == inputs[0]:
                if o.get_aux_value(x[1]) != value:
                    o.set_aux_value(x[1], value)
            return
        if vals[key] is None and not parent.db_get_item(key).written:
            return  # The expiry of a key nobody has written

        vals[key] = value
        _refresh_old(vals, parent)
        arrsum = 0
        count = 0
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                continue  # Not written yet
            arrsum += vals[each][0]
            count += 1
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        _publish(o, arrsum / count, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


def encoderFunction(inputs, output, multiplier, require_leader):
    """Multiplies the input by the multiplier and adds the result to the output"""

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations

        o = parent.db_get_item(output)
        try:
            total = (value[0] * multiplier) + o.value[0]
        except TypeError:
            print(f"WTF Encoder output {output}")
            raise
        o.value = total

    return func


def setFunction(inputs, output, val, require_leader):
    """When fixids in inputs are True, set to output to val"""

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        if value[0]:
            o = parent.db_get_item(output)
            o.value = val

    return func


def sumFunction(inputs, output, require_leader):
    """Sums the inputs that have been written and writes that to output.

    An input no source has written yet, such as a fuel tank the aircraft
    does not have or no plugin maps, is left out rather than waited for, so
    the sum publishes from the first input written.  Once written, an input
    stays in and its old, bad and fail flags carry to the output.  FUELQT on
    a 2-tank CAN install was never written while the sum waited for FUELQ3
    (AER-5391)."""
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        if vals[key] is None and not parent.db_get_item(key).written:
            return  # The expiry of a key nobody has written

        vals[key] = value
        _refresh_old(vals, parent)
        arrsum = 0
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                continue  # Not written yet
            try:
                arrsum += vals[each][0]
                if vals[each][2]:
                    flag_old = True
                if vals[each][3]:
                    flag_bad = True
                if vals[each][4]:
                    flag_fail = True
                if vals[each][5]:
                    flag_secfail = True
            except TypeError:
                print("WTF {} {}".format(key, value))
                raise
        o = parent.db_get_item(output)
        _publish(o, arrsum, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


# Determines the max of the inputs and writes that to output
def maxFunction(inputs, output, require_leader):
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        # This is to set the aux data in the output to one of the inputs
        o = parent.db_get_item(output)
        if type(value) != tuple:
            x = key.split(".")
            # we use the first input in the list to set the aux values
            if x[0] == inputs[0]:
                if o.get_aux_value(x[1]) != value:
                    o.set_aux_value(x[1], value)
            return
        if vals[key] is None and not parent.db_get_item(key).written:
            return  # The expiry of a key nobody has written
        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        vmax = None
        for each in vals:
            if vals[each] is None:
                continue  # Not written yet
            if vmax is not None:
                if vals[each][0] > vmax:
                    vmax = vals[each][0]
            else:  # The first time through we just set vmax to the value
                vmax = vals[each][0]
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        _publish(o, vmax, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


# Which input is the fullest: the 1-based position in `inputs` of the
# greatest value among those written, valid and above their own `above` aux
# point, or 0 when none is.  An input whose aux point is unset never counts.
# FUELXFER, the fullest tank above its lowWarn, which CAS names on a tank's
# FUEL n LOW line (FUELMM3, AER-8928).  A tie goes to the lower position.
# The output carries no flags: an input that cannot be trusted is left out,
# and with none left the answer is 0, "no tank to name".
def fullestFunction(inputs, output, above, require_leader):
    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        best, best_value = 0, None
        for n, each in enumerate(inputs, 1):
            item = parent.db_get_item(each)
            v = parent.db_read(each)
            limit = item.get_aux_value(above)
            if not item.written or v[2] or v[3] or v[4] or limit is None:
                continue
            if v[0] > limit and (best_value is None or v[0] > best_value):
                best, best_value = n, v[0]
        o = parent.db_get_item(output)
        if o.value[0] != best or not o.written:
            o.set(best, old=False, bad=False, fail=False)

    return func


# Determines the min of the inputs and writes that to output
def minFunction(inputs, output, require_leader):
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        # This is to set the aux data in the output to one of the inputs
        o = parent.db_get_item(output)
        if type(value) != tuple:
            x = key.split(".")
            # we use the first input in the list to set the aux values
            if x[0] == inputs[0]:
                if o.get_aux_value(x[1]) != value:
                    o.set_aux_value(x[1], value)
            return
        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        vmin = None
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vmin is not None:
                if vals[each][0] < vmin:
                    vmin = vals[each][0]
            else:  # The first time through we just set vmin to the value
                vmin = vals[each][0]
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        _publish(o, vmin, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


# Determines the span between the highest and lowest of the inputs
# and writes that to output
def spanFunction(inputs, output, require_leader):
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        if type(value) != tuple:
            return  # This might be a meta data update
        if vals[key] is None and not parent.db_get_item(key).written:
            return  # The expiry of a key nobody has written
        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        vmin = None
        vmax = None
        for each in vals:
            if vals[each] is None:
                continue  # Not written yet
            if vmin is not None:
                if vals[each][0] < vmin:
                    vmin = vals[each][0]
                if vals[each][0] > vmax:
                    vmax = vals[each][0]
            else:  # The first time through we just set vmax to the value
                vmin = vals[each][0]
                vmax = vals[each][0]

            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        o = parent.db_get_item(output)
        _publish(o, vmax - vmin, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


AOA_pitch_history = list()
AOA_ias_history = list()
AOA_acc_history = list()
AOA_vs_history = list()
AOA_heading_history = list()
AOA_lift_constant = None


def AOAFunction(inputs, output, require_leader):
    vals = {}
    # pitch_root: the pitch of the wing relative to the aircraft at the root
    (
        AOA_pitch_root,
        AOA_smooth_min_len,
        AOA_max_mean_vs,
        AOA_max_vs_dev,
        AOA_max_vs_trend,
        AOA_max_heading_dev,
        AOA_max_heading_trend,
        AOA_max_pitch_dev,
        AOA_max_pitch_trend,
    ) = inputs[5:]
    AOA_hist_count = 0
    for each in inputs[:5]:
        vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        global AOA_lift_constant
        nonlocal AOA_hist_count
        if not isinstance(key, str):
            return
        # This is to set the aux data in the output to one of the inputs
        o = parent.db_get_item(output)
        vals[key] = value
        _refresh_old(vals, parent)
        Vs = read("IAS.Vs")
        if Vs is None:
            Vs = 9999
        #
        # Accumulate history values for estimating a lift constant
        #
        if key == "PITCH":
            AOA_pitch_history.append(value[0])
            if len(AOA_pitch_history) > AOA_smooth_min_len:
                del AOA_pitch_history[0]
        if key == "IAS":
            AOA_ias_history.append(value[0])
            if len(AOA_ias_history) > AOA_smooth_min_len:
                del AOA_ias_history[0]
        if key == "ANORM":
            AOA_acc_history.append(value[0])
            if len(AOA_acc_history) > AOA_smooth_min_len:
                del AOA_acc_history[0]
        if key == "VS":
            AOA_vs_history.append(value[0])
            if len(AOA_vs_history) > AOA_smooth_min_len:
                del AOA_vs_history[0]
            AOA_hist_count += 1
        if key == "HEAD":
            AOA_heading_history.append(value[0])
            if len(AOA_heading_history) > AOA_smooth_min_len:
                del AOA_heading_history[0]
        #
        # Restart value history accumulation if any input is
        # not perfect quality
        #
        for each in vals:
            ve = vals[each]
            if not isinstance(ve, tuple):
                continue
            if ve[2]:
                AOA_hist_count = 0
                break
            if ve[3]:
                AOA_hist_count = 0
                break
            if ve[4]:
                AOA_hist_count = 0
                break
            if ve[5]:
                AOA_hist_count = 0
                break
        #
        # Compute AOA, one way or another
        #
        if len(AOA_ias_history):
            ias = AOA_ias_history[-1]
        else:
            ias = 0
        if AOA_lift_constant is not None and ias > Vs:
            # We're flying with a known lift constant, so compute alpha directly
            AOA_pitch_0 = read("AOA.0g")
            # Alpha (AOA) = lift_constant * acc[NORMAL/Z axis] / ias^2 -
            #               AOA_pitch_0
            alpha = (
                AOA_lift_constant * AOA_acc_history[-1] / (ias * ias) - AOA_pitch_0
            )
            flag_old = False
            flag_bad = False
            flag_fail = False
            flag_secfail = False
            for each in ["IAS", "ANORM"]:
                if vals[each] is None:
                    flag_fail = True
                if vals[each][2]:
                    flag_old = True
                if vals[each][3]:
                    flag_bad = True
                if vals[each][4]:
                    flag_fail = True
                if vals[each][5]:
                    flag_secfail = True
            o.set(
                alpha,
                old=flag_old,
                bad=flag_bad,
                fail=flag_fail,
                secfail=flag_secfail,
            )
            if flag_old or flag_bad or flag_fail or flag_secfail:
                AOA_hist_count = 0
        elif ias < Vs and vals["PITCH"] is not None:
            # Give an answer for taxi'ing and/or takeoff roll
            pitch = vals["PITCH"]
            o.set(
                AOA_pitch_root + pitch[0],
                old=pitch[2],
                bad=pitch[3],
                fail=pitch[4],
                secfail=pitch[5],
            )
            # Since we're taxi'ing, we might have just refueled,
            # or changed the weight and balance, which drastically changes
            # the lift constant. Mark it as unknown to re-estimate
            # when possible.
            AOA_lift_constant = None
        elif vals["PITCH"] is not None:
            # Flying, but the lift constant is not yet established.
            # Give a guesstimate
            pitch = vals["PITCH"]
            o.set(AOA_pitch_root + pitch[0], old=pitch[2], bad=True, fail=pitch[4])
        else:
            # We're not getting any basic data. Fail out.
            o.fail = True
        #
        # Update lift constant, if possible
        #
        if (
            AOA_hist_count > AOA_smooth_min_len
            and len(AOA_vs_history)
            and len(AOA_ias_history)
        ):
            # Check if we've been straight and level for a sufficient time
            AOA_hist_count = 0
            mean_vs = sum(AOA_vs_history) / len(AOA_vs_history)
            if (
                mean_vs < AOA_max_mean_vs
                and is_calm(AOA_vs_history, AOA_max_vs_dev, AOA_max_vs_trend)
                and is_calm(AOA_pitch_history, AOA_max_pitch_dev, AOA_max_pitch_trend)
                and is_calm(
                    AOA_heading_history,
                    AOA_max_heading_dev,
                    AOA_max_heading_trend,
                    wrap=360,
                )
            ):
                # Flying straight and level! We can estimate a lift constant
                acc_mean = sum(AOA_acc_history) / len(AOA_acc_history)
                ias_mean = sum(AOA_ias_history) / len(AOA_ias_history)
                pitch_mean = sum(AOA_pitch_history) / len(AOA_pitch_history)
                AOA_pitch_0 = read("AOA.0g")
                # The steady state angle of attack at wing root
                # Alpha [steady state] + AOA_pitch_0 = lift_constant * acc[NORMAL/Z axis] / ias^2
                alpha_ss = pitch_mean + AOA_pitch_root
                # (Alpha [steady state] + AOA_pitch_0) * ias^2 = lift_constant * acc
                # lift_constant = (Alpha [steady state] + AOA_pitch_0) * ias^2 / acc
                new_lift_constant = (
                    (alpha_ss + AOA_pitch_0) * ias_mean * ias_mean / acc_mean
                )
                if AOA_lift_constant is None:
                    AOA_lift_constant = new_lift_constant
                else:
                    filter_coefficient = 0.9
                    anti_filter_coefficient = 1 - filter_coefficient
                    AOA_lift_constant = (
                        new_lift_constant * anti_filter_coefficient
                        + AOA_lift_constant * filter_coefficient
                    )
                print("AOA estimation lift constant %g" % AOA_lift_constant)

    return func


def is_calm(samples, max_sample_dev, max_trend_dev, end_size=10, wrap=None):
    if wrap is None:
        mean = sum(samples) / len(samples)
        deviation = [abs(x - mean) for x in samples]
    else:
        mean = mean_wrap(samples, wrap)
        deviation = [abs_wrap(x, mean, wrap) for x in samples]
    deviation = max(deviation)
    end_count = int(round(float(len(samples)) * float(end_size) / 100.0))
    if end_count > 0:
        end_mean = sum(samples[-end_count:]) / end_count
        beg_mean = sum(samples[:end_count]) / end_count
        trend = abs(end_mean - beg_mean)
    else:
        trend = 0
    return deviation < max_sample_dev and trend < max_trend_dev


def mean_wrap(samples, wrap):
    standard = samples[0]
    sm = 0
    for s in samples:
        diff = s - standard
        if diff > wrap / 2:
            sm += s - wrap
        elif diff < -wrap / 2:
            sm += s + wrap
        else:
            sm += s
    ret = sm / len(samples)
    if ret < 0:
        ret += wrap
    elif ret >= wrap:
        ret -= wrap
    return ret


def abs_wrap(x, mean, wrap):
    diff = x - mean
    if diff > wrap / 2:
        diff -= wrap
    elif diff < -wrap / 2:
        diff += wrap
    return abs(diff)


def xteFunction(inputs, output, require_leader):
    """Computes signed cross-track error in nautical miles.

    inputs order:
      [aircraft_lat, aircraft_lon, waypoint_lat, waypoint_lon, desired_course]
    desired_course is expected in degrees true.
    """

    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations

        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True

        o = parent.db_get_item(output)
        if flag_fail:
            _publish(o, 0.0, flag_old, flag_bad, True, flag_secfail)
            return

        own_lat = vals[inputs[0]][0]
        own_lon = vals[inputs[1]][0]
        wp_lat = vals[inputs[2]][0]
        wp_lon = vals[inputs[3]][0]
        desired_course_deg = vals[inputs[4]][0]

        if own_lat == wp_lat and own_lon == wp_lon:
            xte_nm = 0.0
        else:
            theta13 = _initial_bearing_rad(wp_lat, wp_lon, own_lat, own_lon)
            theta12 = _radians(desired_course_deg)
            delta13 = _great_circle_distance_rad(wp_lat, wp_lon, own_lat, own_lon)
            angle = _normalize_angle_rad(theta13 - theta12)
            xte_rad = math.asin(math.sin(delta13) * math.sin(angle))
            earth_radius_nm = 3440.065
            xte_nm = xte_rad * earth_radius_nm

        _publish(o, xte_nm, flag_old, flag_bad, False, flag_secfail)

    return func


def bearingFunction(inputs, output, require_leader):
    """Great-circle initial bearing FROM the aircraft TO the active waypoint.

    inputs order: [aircraft_lat, aircraft_lon, waypoint_lat, waypoint_lon]
    output: a single numeric key, degrees TRUE, wrapped to [0, 360).

    This is the GPS bearing-to-waypoint source for an HSI bearing pointer -- the
    direction from the aircraft toward the active waypoint. It reuses the same
    great-circle helper as xteFunction (_initial_bearing_rad), called
    aircraft -> waypoint so the value points AT the waypoint.

    The value is TRUE. An HSI compass rose is magnetic, so the magnetic pointer
    source (GPSBRG) is produced downstream by a wrap360 of this true bearing +
    MAGVAR -- exactly the TRACK -> TRACKM idiom (see connections/compute.yaml).
    Keeping the trig here true-referenced keeps this function a pure geometric
    compute and leaves the one magnetic-variation seam in one place.
    """
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations

        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True

        o = parent.db_get_item(output)
        if flag_fail:
            _publish(o, 0.0, flag_old, flag_bad, True, flag_secfail)
            return

        own_lat = vals[inputs[0]][0]
        own_lon = vals[inputs[1]][0]
        wp_lat = vals[inputs[2]][0]
        wp_lon = vals[inputs[3]][0]

        bearing_rad = _initial_bearing_rad(own_lat, own_lon, wp_lat, wp_lon)
        bearing = math.degrees(bearing_rad) % 360.0
        _publish(o, bearing, flag_old, flag_bad, False, flag_secfail)

    return func


def selectFunction(inputs, output, require_leader, unwritten=None, valid=None,
                   group=None, auto=None, empty=None):
    if group is not None:
        if unwritten is not None or valid is not None:
            raise ValueError("select: a group select takes neither unwritten nor valid")
        return groupSelect(inputs, output, group, auto, require_leader, empty)
    if auto is not None or empty is not None:
        raise ValueError("select: auto and empty need a group")
    # inputs[0] is the selector key; inputs[1:] are the source options. The
    # selector's (rounded, clamped) value picks which source is copied to the
    # output, so ONE canonical key (e.g. CDI / COURSE) always carries the
    # selected source -- which the HSI display and the autopilot both read.
    # Models an EFIS nav-source selector (GPS / NAV1 / NAV2).
    # A source option may be a number instead of a key: a constant that is
    # always fresh and valid (e.g. CDIV's GPS slot is 1.0 because no GPS
    # lateral-validity signal exists to route there).
    # unwritten="initial": a source key no plugin has written reads as its
    # database value and flags (its initial value) instead of failing the
    # output. For a flag whose initial value is the honest answer when no
    # source claims it: NAVSUPP, where only a supplemental receiver writes
    # its slot and a real radio's slot stays 0 (SDRVOR3, AER-6245).
    # valid: one entry per source option, a key or None. A source whose
    # entry reads 0, or is failed, has no guidance, and the output fails
    # while it is selected: an external navigator's TO/FROM off (EXTTF 0) is
    # its only "no active leg" signal, since X-Plane's FMS course and
    # deviation rows carry no flag (NOLEG1, fix-gateway#578). A valid key
    # never written leaves the option ungated.
    if unwritten not in (None, "initial"):
        raise ValueError(f"select: unwritten must be 'initial', not {unwritten!r}")
    if valid is not None and len(valid) != len(inputs) - 1:
        raise ValueError(f"select: valid needs one entry per source option, {len(inputs) - 1}")
    gates = list(valid) if valid is not None else [None] * (len(inputs) - 1)
    vals = {}
    for each in inputs:
        vals[each] = None
    for each in gates:
        if each is not None:
            vals[each] = None

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        if type(value) != tuple:
            return  # aux data, ignore
        vals[key] = value
        _refresh_old(vals, parent)
        sel = vals[inputs[0]]
        if sel is None:
            return  # no selection yet -- leave the output untouched at boot
        o = parent.db_get_item(output)
        idx = max(0, min(len(inputs) - 2, int(round(sel[0]))))
        option = inputs[idx + 1]
        if isinstance(option, str):
            src = vals[option]
        else:
            src = (float(option), False, False, False, False, False)
        if src is None and unwritten == "initial":
            src = parent.db_read(option)
        if src is None:
            # The selected source has never published a value. Do NOT leave the
            # previously selected source's value showing as if it were valid --
            # mark the canonical output FAILED so the HSI removes/flags the
            # needle (an honest "no source"), rather than a stale, sourceless
            # indication. Self-heals when the source starts publishing.
            o.fail = True
            return
        gate = vals[gates[idx]] if gates[idx] is not None else None
        off = gate is not None and (gate[4] or int(round(gate[0])) == 0)
        # Copy the selected source's value AND its quality flags, so a stale,
        # bad or failed source reads honestly downstream (the HSI greys/flags
        # instead of showing a frozen or sourceless needle). Mirrors
        # wrap360Function's flag handling.
        _publish(o, src[0], src[2], src[3], src[4] or off, src[5])

    return func


AUTO_FIELDS = {"priority", "settle", "healthy", "min_fix"}


def group_keys(group):
    """Every source key of a group select, slot by slot."""
    return [keys[n] for n in range(len(next(iter(group.values())))) for keys in group.values()]


def groupSelect(inputs, output, group, auto, require_leader, empty=None):
    """The select for a group of keys that must come from one source (SRC5a,
    fix-gateway#313; roadmap 9.1, "Source selection for position").

    inputs: [selector]. group: {canonical key: [slot 1 key, slot 2 key, ...]},
    one list per key, every list as long. output: the key that reports the
    slot in use (POSUSED), written when it changes; 0 until one is chosen.

    The selector's value, rounded, picks the slot: 1 to N pins it, healthy
    or not, so the pilot's choice always wins; 0 is automatic. A selector
    never written reads its database value (POSSRC's initial 0).

    The whole group moves together: on a change of slot every canonical key
    is copied from the new slot, value and flags, and while a slot is in use
    each write to one of its keys is copied as it comes. A slot key no source
    has written fails its canonical key, so it never keeps another slot's
    value; a canonical key that has never been written stays unwritten, so a
    reader's "never written" substitute still applies (gdl90_out's TALT for
    GPS_ELLIPSOID_ALT, its assumed accuracy). One that only some other client
    wrote, never a slot, goes back to unwritten (FIXLATCH1): a test feed's
    fix type must not read as a receiver that went silent.

    auto (needed for selector 0; without it, 0 holds the slot in use):
      priority  the slots automatic may choose, best first (default all)
      healthy   canonical keys a slot needs written and not old, bad or failed
      min_fix   {canonical key: least value}: where the slot has written it,
                it must be at least that and not old, bad or failed
      settle    seconds a better slot must stay healthy before automatic
                moves back to it from a healthy slot

    Automatic moves off the slot in use as soon as it is unhealthy, to the
    first healthy slot in priority order, and returns to a better slot only
    after it has been healthy for `settle` seconds, so a flickering receiver
    cannot make the selection flap. With no slot healthy it holds the slot in
    use, whose own flags already say why, and the canonical keys keep showing
    them; before any slot has been chosen it copies nothing.

    empty: {canonical key: value}, written to those keys, fresh and good, on
    a change of slot before anything is copied.  For a block whose entries
    commit on one key (the traffic block's TFCkTGT, -1 empty; TFCNET4): no
    entry pairs one slot's identity with another slot's fields while the
    copy runs.  The copy is in group order, so list a commit key after its
    fields."""
    if len(inputs) != 1 or not isinstance(inputs[0], str):
        raise ValueError("select: a group select has one input, the selector key")
    if not isinstance(group, dict) or not group:
        raise ValueError("select: group maps each canonical key to its slot keys")
    lists = list(group.values())
    count = len(lists[0])
    if count < 1 or any(not isinstance(v, list) or len(v) != count
                        or not all(isinstance(k, str) for k in v) for v in lists):
        raise ValueError("select: every group list names one key per slot, %d" % count)
    auto = dict(auto or {})
    if not set(auto) <= AUTO_FIELDS:
        raise ValueError("select: auto takes only %s, not %s"
                         % (", ".join(sorted(AUTO_FIELDS)), ", ".join(sorted(set(auto) - AUTO_FIELDS))))
    priority = list(auto.get("priority", range(1, count + 1)))
    if (len(set(priority)) != len(priority)
            or any(isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= count
                   for n in priority)):
        raise ValueError("select: auto priority lists slots 1 to %d, once each" % count)
    healthy_keys = list(auto.get("healthy", []))
    min_fix = dict(auto.get("min_fix", {}))
    for each in healthy_keys + list(min_fix):
        if each not in group:
            raise ValueError("select: auto names %s, which is not in the group" % each)
    settle = float(auto.get("settle", 0.0))
    empty = dict(empty or {})
    for each in empty:
        if each not in group:
            raise ValueError("select: empty names %s, which is not in the group" % each)
    selector = inputs[0]
    slot_of = {}  # source key -> (slot, canonical key)
    for canon, keys in group.items():
        for n, each in enumerate(keys, 1):
            slot_of[each] = (n, canon)
    lock = threading.RLock()
    # published: the canonical keys this select has copied a slot's value to.
    state = {"used": 0, "since": {n: None for n in range(1, count + 1)}, "published": set()}

    def _bad(t):
        return t[2] or t[3] or t[4]

    def _healthy(parent, n):
        for canon in healthy_keys:
            key = group[canon][n - 1]
            if not parent.db_get_item(key).written or _bad(parent.db_read(key)):
                return False
        for canon, least in min_fix.items():
            key = group[canon][n - 1]
            if not parent.db_get_item(key).written:
                continue
            t = parent.db_read(key)
            if _bad(t) or t[0] < least:
                return False
        return True

    def _choose(parent, now, healthy):
        used = state["used"]
        if used in priority and healthy[used]:
            for n in priority[:priority.index(used)]:
                since = state["since"][n]
                if since is not None and now - since >= settle:
                    return n
            return used
        for n in priority:
            if healthy[n]:
                return n
        return used

    def _copy(parent, n, canon, t=None):
        o = parent.db_get_item(canon)
        key = group[canon][n - 1]
        # Also on the live path: the database calls back when a slot key no
        # source has written expires, and that is not a value to copy.
        if not parent.db_get_item(key).written:
            if canon in state["published"]:
                o.fail = True
            elif o.written:
                # No slot wrote it: a client on the bus did, a test feed on a
                # bench (FIXLATCH1). It goes back to never written.
                o.withdraw()
            return
        if t is None:
            t = parent.db_read(key)
        state["published"].add(canon)
        _publish(o, t[0], t[2], t[3], t[4], t[5])

    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return
        if type(value) != tuple:
            return  # aux data, ignore
        with lock:
            now = _now()
            sel = value if key == selector else parent.db_read(selector)
            pin = max(0, min(count, int(round(sel[0]))))
            healthy = {n: _healthy(parent, n) for n in state["since"]}
            for n, h in healthy.items():
                if not h:
                    state["since"][n] = None
                elif state["since"][n] is None:
                    state["since"][n] = now
            target = pin if pin else (_choose(parent, now, healthy) if auto else state["used"])
            if target != state["used"]:
                state["used"] = target
                parent.db_get_item(output).set(target, old=False, bad=False, fail=False,
                                               secfail=False)
                for canon, value in empty.items():
                    parent.db_get_item(canon).set(value, old=False, bad=False, fail=False,
                                                  secfail=False)
                for canon in group:
                    _copy(parent, target, canon)
            elif target and slot_of.get(key, (None,))[0] == target:
                _copy(parent, target, slot_of[key][1], value)

    return func


def remapFunction(inputs, output, table, require_leader):
    # inputs[0] is an index key; table is a list of output values. Emits
    # table[round(index)] (clamped). Translates one selector scheme into
    # another -- e.g. collapsing NAVSRC's optional dual GPS (GPS1=2, GPS2=3) onto
    # X-Plane's single HSI_source_select GPS (2) via table [0, 1, 2, 2].
    # The output carries the index's old, bad, fail and secfail flags, so a
    # failed glideslope flag (NAV1GSF -> NAV1GSNF) reads failed, not as a
    # valid glideslope stamped fresh by the callback that carried the failure
    # (CMP1, AER-6834).  Like every other function, a failed output reads 0.0.
    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return
        if type(value) != tuple:
            return
        i = max(0, min(len(table) - 1, int(round(value[0]))))
        o = parent.db_get_item(output)
        _publish(o, float(table[i]), value[2], value[3], value[4], value[5])

    return func


def xpdr_special(code):
    """Which special series a transponder code is in (XPDR1,
    doc/transponder_keys.md): 0 none, 1 7500 (hijack), 2 7600-7677 (radio
    failure), 3 7700-7776 (emergency), 4 7777 (military interceptors).  AIM
    4-1-20.e.1 and .e.2.  ``code`` is four octal digits written in decimal."""
    code = int(round(code))
    if code == 7500:
        return 1
    if 7600 <= code <= 7677:
        return 2
    if 7700 <= code <= 7776:
        return 3
    if code == 7777:
        return 4
    return 0


def xpdrSpecialFunction(inputs, output, require_leader):
    # inputs[0] is XPDRCODE.  The output carries the code's old, bad, fail
    # and secfail flags, so a stale code is never annunciated as an
    # emergency, nor as none: the heads show the stale look.  A failed code
    # reads 0 (none), failed, as every failed compute output reads 0.
    def func(key, value, parent):
        if not quorum.leader and require_leader:
            return
        if type(value) != tuple:
            return
        o = parent.db_get_item(output)
        _publish(o, xpdr_special(value[0]), value[2], value[3], value[4], value[5])

    return func


def wrap360Function(inputs, output, require_leader):
    """Sum of the inputs wrapped to [0, 360) -- modular heading/track addition.
    e.g. magnetic ground track = true ground track + magnetic variation
    (TRACKM = TRACK + MAGVAR), since MAG = TRUE + VAR."""
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        vals[key] = value
        _refresh_old(vals, parent)
        arrsum = 0
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            arrsum += vals[each][0]
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        o = parent.db_get_item(output)
        _publish(o, arrsum % 360.0, flag_old, flag_bad, flag_fail, flag_secfail)

    return func


# The position writers that supply their own MAGVAR: the simulators.
MAGVAR_SIMS = ("demo", "fgfs", "xplane")


# Where the device's updater installs a magmodel pack (MAGVAR2, AER-7889):
# <data root>/magmodel/current/magmodel.json, the root as fixgw.data_root
# reads it.
MAGMODEL_PACK = os.path.join("magmodel", "current", "magmodel.json")
# How often to look for a new pack, seconds: the updater flips `current` at
# most a few times a day, and a look is one stat() and one small read.
MAGMODEL_CHECK_S = 60.0


def magvarFunction(inputs, output, require_leader, altitude=None, stand_aside_for=MAGVAR_SIMS,
                   pack=None, status=None, model_output=None):
    """Magnetic variation at the aircraft from the World Magnetic Model
    (BRF49, fix-gateway#466), so an install whose position comes from a GPS
    has a MAGVAR writer.  MAGVAR is positive west: MAGVAR = -declination.

    inputs: [LAT, LONG].  altitude: an optional key, ft MSL (TALT), used while
    it is fresh and good, else sea level; it moves the value by hundredths of
    a degree.  The date is the system clock's.

    One writer of MAGVAR, never two.  A simulator writes its own, so the
    function stands aside, for the rest of the run, the first time it sees a
    position written by one of `stand_aside_for`, or MAGVAR written by any
    other module.  Standing aside is logged once.

    The model (MAGVAR2, AER-7889): the built-in one, or a newer one from a
    magmodel data pack (`pack`, else the one under the updater's data root).
    It is chosen at the first position and again whenever the pack file
    changes, looked for every MAGMODEL_CHECK_S; each choice logs one line.
    A pack that is missing, damaged or not newer leaves the built-in model in
    use (fixgw.magmodel.select).  `status`, a dict, is kept up to date with
    the model in use for the plugin's get_status().  `model_output` (the
    shipped config names MAGMODEL) is written with the model and its source,
    "WMM2025 BUILTIN" or "WMM2025v2 PACK", so a display can show it; its
    annunciate flag is the expired caution.  It is emptied when the function
    stands aside for a simulator.  Standing aside also clears the quality
    flags the model last wrote on MAGVAR, which the new writer's bare writes
    would otherwise keep.

    Quality: LAT/LONG's old, bad and fail flags pass through, so an old
    position gives an old MAGVAR.  Bad as well when the date is before the
    model's epoch (a clock that was never set), in the WMM's blackout zone
    near the magnetic poles, or when the variation is beyond MAGVAR's range
    (+-30) and the database would clamp it.  A model past its validity is a
    caution, never a lockout: MAGVAR stays good, a warning is logged once,
    and status says expired.  Its error grows by a fraction of a degree a
    year, while a bad MAGVAR takes the SVS off the display.
    """
    import time

    import fixgw.magmodel as magmodel

    vals = {}
    for each in inputs:
        vals[each] = None
    state = {"aside": False, "key": None, "value": None, "h": None,
             "model": None, "stamp": None, "checked": None, "expired": False}
    if status is None:
        status = {}

    def _model_item(parent):
        if model_output is None:
            return None
        try:
            return parent.db_get_item(model_output)
        except KeyError:
            if not state.get("no_model_key"):
                state["no_model_key"] = True
                parent.log.warning("magvar: no {} key in this database; the model in use "
                                   "is in the log and status only".format(model_output))
            return None

    def _publish_model(parent, text, expired):
        m = _model_item(parent)
        if m is not None:
            m.set(text, old=False, bad=False, fail=False)  # writes: MAGMODEL
            m.annunciate = expired

    def _choose(year, now, parent):
        """Pick the model when nothing is picked yet or the pack changed."""
        if state["checked"] is not None and now - state["checked"] < MAGMODEL_CHECK_S:
            return
        state["checked"] = now
        path = pack_path(MAGMODEL_PACK, pack)
        stamp = pack_stamp(path)
        if state["model"] is not None and stamp == state["stamp"]:
            return
        state["stamp"] = stamp
        chosen, note = magmodel.select(magmodel.model(), path, year)
        where = "built-in" if chosen.source == "built-in" else "pack {}".format(path)
        line = "magvar: using {} ({}, valid to {})".format(chosen.label(), where, chosen.valid_until)
        if note:
            line += "; pack {} {}".format(path, note)
        if chosen is not state["model"]:
            state.update(model=chosen, key=None, expired=False)
            _publish_model(parent, "{} {}".format(
                chosen.label(), "BUILTIN" if chosen.source == "built-in" else "PACK"), False)
        if note is None:
            parent.log.info(line)
        else:
            parent.log.warning(line)
        status.update({"MAGVAR model": chosen.label(), "MAGVAR model source": chosen.source,
                       "MAGVAR model valid until": chosen.valid_until,
                       "MAGVAR model pack": path if stamp else "none at {}".format(path),
                       "MAGVAR model note": note or ""})

    def _others(item):
        return [w for w in item.writers if w.split(":")[0] != "compute"]

    def func(key, value, parent):
        if type(value) != tuple:
            return  # This might be a meta data update
        if not quorum.leader and require_leader:
            return  # Only the leader can do calculations
        if state["aside"]:
            return
        # A position nobody wrote is not a position: the expiry of an
        # unwritten LAT fires this callback too, and a MAGVAR at 0N 0E
        # written then would stop a demo that has not yet started.
        if not parent.db_get_item(key).written:
            return
        o = parent.db_get_item(output)
        sims = [w for w in parent.db_get_item(inputs[0]).writers
                if w.split(":")[0] in stand_aside_for]
        if sims or _others(o):
            state["aside"] = True
            if state["model"] is not None:
                _publish_model(parent, "", False)  # MAGVAR is no longer the model's
            # The model's last flags go with the other writer's first value
            # write (the database's handover, WOLD1), not here: an old
            # position at the handover had left MAGVAR, and TRACKM with it,
            # old all run (MAGV1, fix-gateway#591).
            parent.log.info("magvar: {} comes from {}; the magnetic model stands aside".format(
                output, ", ".join(_others(o) or sims)))
            return
        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return  # We don't have one of each yet
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        if flag_fail:
            _publish(o, 0.0, flag_old, flag_bad, True, flag_secfail)
            return

        alt_km = 0.0
        if altitude is not None:
            a = parent.db_get_item(altitude)
            av = a.value
            if a.written and not (av[2] or av[3] or av[4]):
                alt_km = av[0] * magmodel.FT_TO_KM
        now = time.time()
        year = magmodel.decimal_year(now)
        _choose(year, now, parent)
        model = state["model"]
        lat = vals[inputs[0]][0]
        lon = vals[inputs[1]][0]
        # About 0.6 nm, a kilometre of height and 3.7 days:
        # the model is ~1.4 ms a call, and moves far less than that between.
        ckey = (round(lat, 2), round(lon, 2), round(alt_km), round(year, 2))
        if ckey != state["key"]:
            d, h = model.field(lat, lon, alt_km, year)
            state.update(key=ckey, value=-d, h=h)
        magvar = state["value"]
        if (year < model.epoch or state["h"] < magmodel.BLACKOUT_NT
                or abs(magvar) > 30.0):
            flag_bad = True
        expired = year >= model.valid_until
        if expired != state["expired"]:
            state["expired"] = expired
            if expired:
                parent.log.warning("magvar: {} expired at {}; MAGVAR still uses it".format(
                    model.label(), model.valid_until))
            m = _model_item(parent)
            if m is not None:
                m.annunciate = expired
        status["MAGVAR model expired"] = expired
        _publish(o, magvar, flag_old, flag_bad, False, flag_secfail)

    return func


WIND_GATE_FIELDS = {"max", "min", "smooth"}


def _wind_gate(gate):
    """Parse a wind_triangle `gate:` mapping, {KEY: {max|min: limit[,
    smooth: s]}}, into {KEY: (min, max, smooth)}."""
    limits = {}
    for key, spec in (gate or {}).items():
        if (not isinstance(spec, dict) or not set(spec) <= WIND_GATE_FIELDS
                or not {"max", "min"} & set(spec)):
            raise ValueError(
                f"wind_triangle: gate {key} needs max and/or min, and may "
                f"have smooth; got {spec!r}")
        limits[key] = (spec.get("min"), spec.get("max"), float(spec.get("smooth", 0.0)))
    return limits


# The wind gate's clock, a module function so a test can step it.
def _now():
    return time.monotonic()


def windTriangle(inputs, output, require_leader, gate=None, settle=0.0):
    """Computes wind speed and direction from GPS wind triangle.

    inputs order: [GS, TRACKM, TAS, HEAD]
    output: [windspd_key, winddir_key] or [windspd_key, winddir_key, windheld_key]
    Both angles must be in the same frame, degrees magnetic: the ground track
    is TRACKM (magnetic), never TRACK (true), because HEAD is magnetic.  A true
    track reads as a phantom wind of about 2 x TAS x sin(MAGVAR / 2), about
    21 kt at 120 kt with 10 deg of variation (fix-gateway#423).  Speeds in
    knots.
    Writes windspd_key (knots) and winddir_key (degrees, FROM direction),
    and windheld_key when given (WINDHELD, below).

    The validity gate (WIND2, fix-gateway#546).  The triangle assumes the air
    moves along HEAD and the aircraft along TRACKM at the same instant, which
    a turn (the GPS track lags the heading) and a slip (the air vector is off
    the nose) both break.  `gate` names keys that must stay inside limits for
    the wind to be trusted: `max` bounds the key's magnitude, `min` its value,
    and `smooth` (seconds) passes the key through a first-order low-pass
    first, so zero-mean turbulence averages out and a sustained slip does
    not.  Out of limits, both outputs are flagged bad at once.  Back inside,
    they stay bad for `settle` seconds, so the wind cannot flicker in and out
    of bad faster than that.  A gate key that is old, bad or failed closes
    the gate, since its condition cannot be checked.  A gate key no source
    has ever written is skipped: the install has no sensor for it.
    While the gate is closed, the outputs hold the last wind computed with
    the gate open and every input good, still flagged bad (SAFETY's ruling,
    AER-8365, H1-H3): a consumer that ignores the flag reads the wind from
    before the turn, not the turn's phantom wind, and wind_components
    resolves it against the current HEAD.  With nothing held (from start, or
    after a failure) the computed value goes out under bad.  A failed input
    writes 0.0 with fail set, and drops the held wind.  There is no age cap:
    a held wind stays bad however long the gate stays closed (Bill,
    2026-12-22, fix-gateway#638).

    WINDHELD (GLIDE-WIND, fix-gateway#638), an optional third output, says
    which of the two bad winds is on the bus: true while the gate is closed
    or settling and the held wind is out, false otherwise (the wind is live,
    or nothing is held and the computed value goes out), failed with the
    wind.  It carries the inputs' old, bad and secfail flags, so it is fresh
    and true only when the gate alone made the wind bad.  It is written after
    WINDSPD and WINDDIR, so a reader between the writes sees a held wind with
    WINDHELD not yet true, never a phantom wind with WINDHELD true.
    """
    vals = {}
    for each in inputs:
        vals[each] = None
    limits = _wind_gate(gate)
    gate_vals = {each: None for each in limits}  # the last callback's tuple
    smoothed = {}  # gate key -> (filtered value, time)
    open_since = [None]
    held = [None]  # (WINDSPD, WINDDIR) last computed with the gate open

    def _gate_open(parent, now):
        _refresh_old(gate_vals, parent)
        for each, (lo, hi, _) in limits.items():
            if not parent.db_get_item(each).written:
                continue
            cached = gate_vals[each]
            if cached is None:  # written before this callback was added
                cached = gate_vals[each] = parent.db_read(each)
                smoothed[each] = (cached[0], now)
            if cached[2] or cached[3] or cached[4]:
                return False
            x = smoothed[each][0]
            if hi is not None and abs(x) > hi:
                return False
            if lo is not None and x < lo:
                return False
        return True

    def func(key, value, parent):
        if type(value) != tuple:
            return
        if not quorum.leader and require_leader:
            return

        now = _now()
        if key in limits:
            gate_vals[key] = value
            smooth = limits[key][2]
            if key in smoothed and smooth > 0.0:
                x, t = smoothed[key]
                x += (value[0] - x) * (1.0 - math.exp(-(now - t) / smooth))
                smoothed[key] = (x, now)
            else:
                smoothed[key] = (value[0], now)
        if key in vals:
            vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True
        closed = False
        if limits:
            if not _gate_open(parent, now):
                open_since[0] = None
                closed = True
            else:
                if open_since[0] is None:
                    open_since[0] = now
                closed = now - open_since[0] < settle


        o_spd = parent.db_get_item(output[0])
        o_dir = parent.db_get_item(output[1])
        o_held = parent.db_get_item(output[2]) if len(output) > 2 else None

        if flag_fail:
            held[0] = None
            _publish(o_spd, 0.0, flag_old, flag_bad or closed, True, flag_secfail)
            _publish(o_dir, 0.0, flag_old, flag_bad or closed, True, flag_secfail)
            if o_held is not None:
                o_held.set(False, old=flag_old, bad=flag_bad, fail=True, secfail=flag_secfail)
            return

        gs = vals[inputs[0]][0]
        track_rad = math.radians(vals[inputs[1]][0])
        tas = vals[inputs[2]][0]
        head_rad = math.radians(vals[inputs[3]][0])

        # Ground velocity vector (north/east components)
        gv_n = gs * math.cos(track_rad)
        gv_e = gs * math.sin(track_rad)

        # Air velocity vector (north/east components)
        av_n = tas * math.cos(head_rad)
        av_e = tas * math.sin(head_rad)

        # Wind velocity vector (direction wind is blowing TO)
        wv_n = gv_n - av_n
        wv_e = gv_e - av_e

        windspd = math.sqrt(wv_n ** 2 + wv_e ** 2)
        # Wind FROM direction = atan2 of wind-to vector + 180
        winddir = (math.degrees(math.atan2(wv_e, wv_n)) + 180.0) % 360.0

        is_held = closed and held[0] is not None
        input_bad = flag_bad
        if closed:
            if is_held:
                windspd, winddir = held[0]
            flag_bad = True
        elif limits and not (flag_old or flag_bad or flag_secfail):
            held[0] = (windspd, winddir)
        _publish(o_spd, windspd, flag_old, flag_bad, False, flag_secfail)
        _publish(o_dir, winddir, flag_old, flag_bad, False, flag_secfail)
        if o_held is not None:
            o_held.set(is_held, old=flag_old, bad=input_bad, fail=False, secfail=flag_secfail)

    return func


def windComponents(inputs, output, require_leader):
    """Computes headwind and crosswind components from wind speed/direction and heading.

    inputs order: [WINDSPD, WINDDIR, HEAD]
    output: [hwind_key, xwind_key]
    WINDDIR and HEAD in degrees magnetic.  WINDSPD in knots.
    HWIND positive = headwind, negative = tailwind.
    XWIND positive = wind from right, negative = wind from left.
    """
    vals = {}
    for each in inputs:
        vals[each] = None

    def func(key, value, parent):
        if type(value) != tuple:
            return
        if not quorum.leader and require_leader:
            return

        vals[key] = value
        _refresh_old(vals, parent)
        flag_old = False
        flag_bad = False
        flag_fail = False
        flag_secfail = False
        for each in vals:
            if vals[each] is None:
                return
            if vals[each][2]:
                flag_old = True
            if vals[each][3]:
                flag_bad = True
            if vals[each][4]:
                flag_fail = True
            if vals[each][5]:
                flag_secfail = True

        o_hw = parent.db_get_item(output[0])
        o_xw = parent.db_get_item(output[1])

        if flag_fail:
            _publish(o_hw, 0.0, flag_old, flag_bad, True, flag_secfail)
            _publish(o_xw, 0.0, flag_old, flag_bad, True, flag_secfail)
            return

        windspd = vals[inputs[0]][0]
        winddir_rad = math.radians(vals[inputs[1]][0])
        head_rad = math.radians(vals[inputs[2]][0])

        # Angle between wind-from direction and heading
        # Headwind = wind_from projected onto heading axis
        # Crosswind = wind_from projected onto 90-deg-right axis
        relative_rad = winddir_rad - head_rad

        hwind = windspd * math.cos(relative_rad)
        xwind = windspd * math.sin(relative_rad)

        _publish(o_hw, hwind, flag_old, flag_bad, False, flag_secfail)
        _publish(o_xw, xwind, flag_old, flag_bad, False, flag_secfail)

    return func


# Expand an input named with a database variable, as the database expands its
# keys: with t: 3 in variables.yaml, FUELQt is FUELQ1, FUELQ2, FUELQ3.  So a
# function over every tank follows the tank count (AER-5391).
def _expand_inputs(inputs):
    expanded = []
    for each in inputs:
        if isinstance(each, str):
            expanded.extend(database.expand_key(each))
        else:
            expanded.append(each)
    return expanded


# Expand a group select's keys the same way: with k: 32, the row
# TFCkTGT: [TFS1_kTGT, TFS2_kTGT] is 32 rows, TFC1TGT: [TFS1_1TGT, TFS2_1TGT]
# and on (TFCNET4).  A row whose names expand to different counts is a config
# error.  An `empty` mapping's keys expand alike.
def _expand_group(group):
    if not isinstance(group, dict):
        return group
    out = {}
    for canon, keys in group.items():
        names = database.expand_key(canon)
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            out[canon] = keys  # groupSelect says what is wrong with it
            continue
        lists = [database.expand_key(k) for k in keys]
        if any(len(each) != len(names) for each in lists):
            raise ValueError("select: group row %s does not expand to one key per slot" % canon)
        for i, name in enumerate(names):
            out[name] = [each[i] for each in lists]
    return out


def _expand_empty(empty):
    if not isinstance(empty, dict):
        return empty
    return {name: value for key, value in empty.items() for name in database.expand_key(key)}


# The group selects every installation needs: each is its block's only
# writer, so with the database's slot keys present and no select loaded the
# block is never written.  An installation that edited compute.yaml before a
# select existed keeps its own file (server.py writes the new one beside it
# as compute.yaml.dist), and its sources then fill slots nothing copies:
# say so at start, rather than let position or traffic vanish silently.
REQUIRED_SELECTS = {
    "POSUSED": ("position", "LAT, LONG and the rest of the position group (SRC5a)"),
    "TFCUSED": ("traffic", "the TFC traffic block (TFCNET4)"),
}


class Plugin(plugin.PluginBase):
    # def __init__(self, name, config):
    #     super(Plugin, self).__init__(name, config)

    def run(self):
        self._callbacks = []  # (key, function) for each callback added
        self.status = {}  # filled by functions that report (magvar's model)
        # This directory of functions are functions that aggregate a list
        # of inputs and produce a single output.
        aggregate_functions = {
            "average": averageFunction,
            "sum": sumFunction,
            "max": maxFunction,
            "fullest": fullestFunction,
            "min": minFunction,
            "span": spanFunction,
            "xte": xteFunction,
            "bearing": bearingFunction,
            "aoa": AOAFunction,
            "altp": altPressure,
            "altd": altDensity,
            "encoder": encoderFunction,
            "set": setFunction,
            "select": selectFunction,
            "remap": remapFunction,
            "wrap360": wrap360Function,
            "magvar": magvarFunction,
            "wind_triangle": windTriangle,
            "wind_components": windComponents,
            "xpdr_special": xpdrSpecialFunction,
        }

        selected = set()  # the outputs of the selects that loaded
        for function in self.config["functions"]:
            req_lead = True
            if "require_leader" in function:
                if not function["require_leader"]:
                    req_lead = False

            fname = function["function"].lower()
            function = dict(function, inputs=_expand_inputs(function["inputs"]))
            if fname in aggregate_functions:
                if fname == "encoder":
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        function["multiplier"],
                        req_lead,
                    )
                elif fname == "fullest":
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        function.get("above", "lowWarn"),
                        req_lead,
                    )
                elif fname == "set":
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        function["value"],
                        req_lead,
                    )
                elif fname == "select":
                    function = dict(function, group=_expand_group(function.get("group")),
                                    empty=_expand_empty(function.get("empty")))
                    group = function["group"]
                    if group is not None:
                        # A database without the slot keys is a start-up
                        # error naming them, not a select left half wired
                        # (roadmap 9.1, SRC5a version skew).
                        missing = missing_keys(
                            self, function["inputs"] + [function["output"]]
                            + list(group) + group_keys(group))
                        if missing:
                            shown = missing[:6] + (["and %d more" % (len(missing) - 6)]
                                                   if len(missing) > 6 else [])
                            self.log.error(
                                "compute: select %s off: the database has no %s "
                                "(add its database file: database/position.yaml, SRC5a, "
                                "or database/traffic_slots.yaml, TFCNET4)",
                                function["output"], ", ".join(shown))
                            selected.add(function["output"])  # said already
                            continue
                    else:
                        # A source key the database lacks (an edited, older
                        # database beside a refreshed compute.yaml) reads as
                        # the constant 0, which is what that slot read before
                        # the key existed, and is said once. Left as a key,
                        # its callback raised KeyError and every function
                        # after it went unwired (VNAV2b, fix-gateway#790).
                        options = function["inputs"][1:]
                        missing = missing_keys(self, [k for k in options if isinstance(k, str)])
                        if missing:
                            self.log.error(
                                "compute: select %s reads 0 for %s: the database has no such key "
                                "(merge the database/*.yaml.dist beside an edited copy)",
                                function["output"], ", ".join(missing))
                            function = dict(function, inputs=function["inputs"][:1] + [
                                0.0 if k in missing else k for k in options])
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        req_lead,
                        function.get("unwritten"),
                        function.get("valid"),
                        group,
                        function.get("auto"),
                        function["empty"],
                    )
                    selected.add(function["output"])
                elif fname == "magvar":
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        req_lead,
                        function.get("altitude"),
                        tuple(function.get("stand_aside_for", MAGVAR_SIMS)),
                        function.get("pack"),
                        self.status,
                        function.get("model_output"),
                    )
                elif fname == "wind_triangle":
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        req_lead,
                        function.get("gate"),
                        float(function.get("settle", 0.0)),
                    )
                elif fname == "remap":
                    # An edited compute.yaml may still remap NAVSRC into
                    # XPHSISRC, which left the database (PROV3): said once
                    # here, not as a callback error on every write.
                    if missing_keys(self, [function["output"]]):
                        self.log.error(
                            "compute: remap %s off: the database has no %s%s",
                            function["output"], function["output"],
                            " (it is retired: the xplane plugin sends NAVSRC "
                            "itself; delete the block)"
                            if function["output"] == "XPHSISRC" else "")
                        continue
                    f = aggregate_functions[fname](
                        function["inputs"],
                        function["output"],
                        function["table"],
                        req_lead,
                    )
                else:
                    f = aggregate_functions[fname](
                        function["inputs"], function["output"], req_lead
                    )
                # A key both an input and a gate key (wind_triangle's TAS) is
                # called back once.
                keys = function["inputs"] + [k for k in function.get("valid") or () if k]
                keys += group_keys(function["group"]) if function.get("group") else []
                keys += [k for k in function.get("gate") or () if k not in keys]
                for each in keys:
                    if isinstance(each, str):
                        self.db_callback_add(each, f, self)
                        self._callbacks.append((each, f))

            else:
                self.log.warning("Unknown function - {}".format(function["function"]))

        for output, (name, block) in REQUIRED_SELECTS.items():
            if output not in selected and not missing_keys(self, [output]):
                self.log.error(
                    "compute: no %s select: this compute config has no select writing "
                    "%s, so nothing writes %s. Merge it from the shipped "
                    "connections/compute.yaml (beside an edited one as "
                    "compute.yaml.dist)", name, output, block)

    # Remove every callback run() added, so a stopped compute no longer
    # writes its outputs (BRF34).
    def stop(self):
        for key, f in getattr(self, "_callbacks", []):
            self.db_callback_del(key, f, self)
        self._callbacks = []

    def get_status(self):
        """The model behind MAGVAR and where it came from (MAGVAR2), once a
        magvar function has chosen one."""
        return dict(getattr(self, "status", {}))


# TODO: Add a check for Warns and alarms and annunciate appropriatly
# TODO: Add tests for this plugin
