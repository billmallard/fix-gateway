#  Copyright (c) 2023 Eric Blevins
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

from pymavlink import mavutil
from pymavlink.mavextra import rate_of_turn as rot

from fixgw import airdata
from fixgw.plugins.mavlink.inner_loop import NAV_HZ, MavLink

from os import stat
import math
import time
from collections import defaultdict
import statistics
import logging

logger = logging.getLogger(__name__)

# MAVMSG is written only when the autopilot reports, so it has no tol: the
# text can sit unchanged for as long as the mode does.  Its freshness is the
# fixed-wing HEARTBEAT, sent at 1 Hz, so after this many seconds without one
# the link is taken as lost and MAVMSG is marked old (AER-5320).
LINK_TIMEOUT = 3.0

# ArduPlane's own altitude older than this is not held by a GUIDED
# reposition: the same 2 s TALT's tol allowed before APREPOS1.
OWN_ALT_TIMEOUT = 2.0


class Mav:
    # The pressure altitude, ft, TAS is computed at, and whether it came
    # from the static pressure (it then wins over the GPS height).
    _tas_palt_ft = None
    _tas_palt_from_pressure = False
    # ArduPlane's own altitude, m AMSL in its own datum, and when it was
    # heard (time.monotonic()): what a GUIDED reposition holds (APREPOS1).
    _own_alt_m = None
    _own_alt_at = None
    # The guidance computer's inner loop (FGC1), or None: set in __init__.
    inner_loop = None
    # The position slot written (SRC5a), or None for none: set in __init__.
    _slot = 1

    def __init__(
        self,
        parent,
        conn_type="serial",
        port="/dev/ttyACM0",
        baud=57600,
        options={
            "airspeed": True,
            "gps": True,
            "ahrs": True,
            "accel": True,
            "pressure": True,
        },
        inner_loop=None,
    ):
        # Currently all that is supported is serial so conn_type is not yet used
        self.parent = parent
        # The inner loop for the guidance computer (FGC1), or None. With it,
        # no MAVREQ* request or waypoint is acted on here: the guidance
        # computer is the only thing that moves ArduPlane's mode.
        self.inner_loop = inner_loop

        # _apmode is the mode the autopilot's own HEARTBEAT reports, and
        # _apreq the last mode this plugin asked for. They differ while a
        # request is in flight, and after a mode change the plugin did not
        # make (the pilot's transmitter, a failsafe): the plugin must never
        # undo or re-command such a change (AFC7a, AER-5897).
        self._apreq = "INIT"  # Requested mode
        self._apstat = "INIT"  # Current status
        self._apmode = "INIT"  # Reported mode
        self._apwpv = False  # valid waypoint or not

        self._apmodes = dict()  # List of customs modes we use with TRIM being default
        self._apmodes["TRIM"] = 0
        self._apmodes["CRUISE"] = 7
        self._apmodes["AUTOTUNE"] = 8
        self._apmodes["AUTO"] = 10
        self._apmodes["GUIDED"] = 15

        self._airspeed = options.get("airspeed", False)
        self._groundspeed = options.get("groundspeed", False)
        self._gps = options.get("gps", False)
        # The position slot (SRC5a): GPS<n>LAT and the rest, which compute's
        # position select copies into LAT and LONG. None when another source
        # holds the slot: then no position key is written at all.
        self._slot = options.get("position_slot", 1)
        self._ahrs = options.get("ahrs", False)
        self._accel = options.get("accel", False)
        self._pressure = options.get("pressure", False)
        # Pressure sensors are typically quite accurate at detecting pressure change with altitude
        # but they are often quite inaccurate on the exact pressure
        # This option allows adding/subtracting from the reading to make it more accurate
        self._pascal_offset = options.get("pascal_offset", 0)
        self._min_airspeed = options.get("min_airspeed", 10)

        self._outputPitch = 0
        self._outputRoll = 0
        self._outputYaw = 0

        self._apAdjust = False
        self._trimsSaved = False
        self._trimsSavedRoll = 0
        self._trimsSavedPitch = 0
        self._trimsSavedYaw = 0

        self._waypoint = str  # The current known waypoint
        # No heartbeat seen yet, so there is no link to time out.  A MAVMSG
        # left old by an earlier connection stays old until one arrives.
        self._link_ok = False
        self._last_heartbeat = time.monotonic()
        self.setStat("ERROR", "No Communication")

        if not stat(port):
            self.setStat("ERROR", "No Communication")
            raise Exception(f"serial port {port} is not found!")
        # When using USB serial when flight computer boots it creates /dev/ttyASM0
        # But then removes it and re-creates it again, we want to ensure we open the correct one so we wait and check again
        time.sleep(5)
        if not stat(port):
            self.setStat("ERROR", "No Communication")
            raise Exception(f"serial port {port} is not found!")

        self._interval = defaultdict(lambda: 200000)
        self._data = defaultdict(list)
        self._max_average = 15

        # Connect
        self.conn = mavutil.mavlink_connection(port, baud=baud)
        self.ids = []
        self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_SERVO_OUTPUT_RAW)
        self._interval[mavutil.mavlink.MAVLINK_MSG_ID_SERVO_OUTPUT_RAW] = 400000
        if self._airspeed:
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_VFR_HUD)

        # Asked for with every option: its alt is the altitude a GUIDED
        # reposition holds (APREPOS1), even with gps and ahrs off.
        self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT)
        if self._gps or self._ahrs:
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_GPS_RAW_INT)
            # self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_GPS2_RAW)
            # self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_AOA_SSA)
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE)
            self._interval[mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE] = 100000
        if self._accel:
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_SCALED_IMU)
        if self._pressure:
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_SCALED_PRESSURE)
        # The commanded attitude, ILROLL and ILPITCH (FGC1).
        if inner_loop is not None:
            self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_NAV_CONTROLLER_OUTPUT)
            self._interval[mavutil.mavlink.MAVLINK_MSG_ID_NAV_CONTROLLER_OUTPUT] = (
                1000000 // NAV_HZ)
            # Its own attitude, ILAROLL and ILAPITCH, for the guidance
            # computer's miscompare (FGCMON), with or without ahrs.
            if mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE not in self.ids:
                self.ids.append(mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE)
                self._interval[mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE] = 100000
            # The elevator output, ILPEFF, for AP TRIM (APTRIM1): 5 Hz.
            self._interval[mavutil.mavlink.MAVLINK_MSG_ID_SERVO_OUTPUT_RAW] = 200000
            inner_loop.connected()
            self.link = MavLink(self.conn)

        self.request_ids()
        self.no_msg_count = 0
        # No data key is written here. A connect-time 0 read as a valid
        # wings-level, 0 ft attitude until the first real message; the values
        # from before a reconnect age old on their tol instead (SRC3,
        # AER-6542). Without ahrs another source owns them anyway (AER-6068).

    def request_ids(self):
        for msg_id in self.ids:
            logger.debug(f"Requesting msg_id:{msg_id}")
            # Send message requesting info every 100ms
            message = self.conn.mav.command_long_encode(
                self.conn.target_system,
                self.conn.target_component,
                mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                0,
                msg_id,  # param1: message ID
                self._interval[msg_id],  # param2: interval in microseconds
                0,  # param3: not used
                0,  # param4: not used
                0,  # param5: not used
                0,  # param5: not used
                0,  # param6: not used
            )
            # Sent without waiting for its COMMAND_ACK: a recv_match for the
            # ack throws away every other message it reads, the heartbeat
            # among them: on the SITL bench the inner loop missed one every
            # 7 to 37 s (ILCAPS2, AER-8907). process() logs the ack.
            self.conn.mav.send(message)

    def close(self):
        self.conn.close()

    def wait_heartbeat(self):
        self.conn.wait_heartbeat()

    def checkLink(self):
        if (
            self._link_ok
            and time.monotonic() - self._last_heartbeat > LINK_TIMEOUT
        ):
            self._link_ok = False
            self.parent.db_get_item("MAVMSG").old = True

    def process(self):
        self.checkLink()
        if self.inner_loop:
            self.inner_loop.refresh()
        # Process recenived messages
        msg = self.conn.recv_match(timeout=0.1, blocking=True)
        if not msg:
            self.no_msg_count += 1
            if self.no_msg_count > 15:
                self.request_ids()
                self.no_msg_count = 0
            return
        msg_type = msg.get_type()
        if msg_type == "VFR_HUD":
            # We can also get other info like GS, VS, MSL, HEAD from this
            # msg.airspeed is CAS or IAS, at the speeds we fly the different is insignificant
            # I do not think TAS can be obtained from the flight controller
            # Maybe we can calculate it
            if self._airspeed:
                spd = self.avg("IAS", msg.airspeed * 1.9438445, 2)
                if self._min_airspeed < spd:
                    self.parent.db_write("IAS", spd)  # m/s to knots
                else:
                    self.parent.db_write("IAS", 0)
            if self._groundspeed and self._slot:
                spd = self.avg("GS", msg.groundspeed * 1.9438445, 2)
                if spd > 3:
                    self.parent.db_write("GPS%dGS" % self._slot, spd)  # m/s to knots
                else:
                    self.parent.db_write("GPS%dGS" % self._slot, 0)
            if self._ahrs:
                # The AI in pyefis requires TAS.  msg.airspeed is indicated;
                # TAS is that speed at the ISA density of the pressure
                # altitude (BRF44).  Before any altitude is known TAS is not
                # written.
                spd = self.avg("TAS", msg.airspeed * 1.9438445, 2)
                # RTAS, m/s, feeds ROT, which is g tan(bank) / TAS.
                rtas = msg.airspeed
                if self._tas_palt_ft is not None:
                    rtas = airdata.true_airspeed(rtas, self._tas_palt_ft)
                self.avg("RTAS", rtas, 2)
                if self._tas_palt_ft is not None:
                    if self._min_airspeed < spd:
                        self.parent.db_write(
                            "TAS", round(airdata.true_airspeed(spd, self._tas_palt_ft), 2)
                        )
                    else:
                        self.parent.db_write("TAS", 0)
                self.parent.db_write(
                    "VS", round(msg.climb * 196.85039)
                )  # m/s to ft/min
        elif msg_type == "SCALED_IMU":
            # logger.debug(msg.yacc/1000)
            # mavlink is in mG
            # Not exactly sure if G is what pyefis expects for ALAT
            # We can also get other data like xacc and zacc
            if self._accel:
                self.parent.db_write("ALAT", round(msg.yacc / 1000, 4))
                self.parent.db_write("ALONG", round(msg.xacc / 1000, 4))
                # ArduPilot's body z points down, so a level airframe reads
                # zacc about -1000 mG. ANORM is the load factor, +1 g level,
                # as the other writers put it (ANORMSIGN1).
                self.parent.db_write("ANORM", round(-msg.zacc / 1000, 4))
        elif msg_type == "ATTITUDE":
            if self._ahrs:
                self.parent.db_write("ROLL", round(math.degrees(msg.roll), 2))
                # rate_of_turn takes m/s and degrees; msg.roll is radians.
                roll = self.avg("ROLL", math.degrees(msg.roll), 2)
                rtas = self.get_avg("RTAS", 2)
                self.parent.db_write("ROT", rot(rtas, roll))
                self.parent.db_write("PITCH", round(math.degrees(msg.pitch), 2))
                self.parent.db_write("YAW", round(math.degrees(msg.yaw), 2))
            if self.inner_loop:
                self.inner_loop.attitude(msg.roll, msg.pitch)
            # self.parent.db_write("YAW", math.degrees(msg.yaw))
        #        elif msg_type == "GPS2_RAW":
        #            if self._gps:
        #                self.parent.db_write("GPS_ACCURACY_SPEED", round(msg.vel_acc,2))#  * 1.9438445,2)) # float m/s to knots
        #                self.parent.db_write("GPS_ACCURACY_HORIZ", round(msg.h_acc,2))# / 3.048,2)) # float m to ft
        #                self.parent.db_write("GPS_ACCURACY_VERTICAL", round(msg.v_acc,2)) # / 3.048,2)) # float m to ft
        #                self.parent.db_write("GPS_SATS_VISIBLE", msg.satellites_visible) #
        #        elif msg_type == "GPS_STATUS":
        #            if self._gps:
        #                # Count number of 1's in the list of sats
        #                self.parent.db_write("GPS_SATS_TRACKED", msg.satellite_used.count(1))
        elif msg_type == "GPS_RAW_INT":
            if self._ahrs and self._slot:
                # cog is course over ground, the true ground track, so it
                # feeds TRACK's slot (compute derives TRACKM, which the maps read).
                # COURSE is the selected course and belongs to compute's
                # NAVSRC select. Below 3 kt, or with cog unknown (UINT16_MAX),
                # there is no ground track: write nothing and let TRACK go old
                # rather than substitute the magnetic heading.
                rgs = self.get_avg("GS", 2)
                if rgs > 3 and msg.cog != 65535:
                    self.parent.db_write("GPS%dTRACK" % self._slot, round(msg.cog / 100, 2))
            if self._gps and self._slot:
                self.parent.db_write("GPS%dFIX_TYPE" % self._slot, msg.fix_type)
                self.parent.db_write(
                    "GPS%dELLIPSOID_ALT" % self._slot, round(msg.alt_ellipsoid / 304.8, 2)
                )  # int32 mm to ft
                self.parent.db_write("GPS%dSATS_VISIBLE" % self._slot, msg.satellites_visible)  #
                self.parent.db_write(
                    "GPS%dSATS_TRACKED" % self._slot, msg.satellites_visible
                )  # Not found a way to get tracked
                self.parent.db_write(
                    "GPS%dACCURACY_SPEED" % self._slot, round(msg.vel_acc * 0.0019438445, 2)
                )  # int32 mm/s to knots Docs just sa "mm" I assumed/sec
                # The key is a 95 % radius (AER-6461), but h_acc is written
                # unscaled, in unit only. MAVLink names no statistic, and
                # ArduPilot names two (one-sigma where it sends, RMS where it
                # stores) while passing u-blox hAcc through as is. A factor
                # would be a guess; writers.yaml declares it unstated (ACC2).
                self.parent.db_write(
                    "GPS%dACCURACY_HORIZ" % self._slot, round(msg.h_acc / 304.8, 2)
                )  # uint32 mm to ft
                self.parent.db_write(
                    "GPS%dACCURACY_VERTICAL" % self._slot, round(msg.v_acc / 304.8, 2)
                )  # uint32 mm to ft
                # TALT is the receiver's height above MSL, never
                # GLOBAL_POSITION_INT.alt: that is the autopilot's estimate,
                # barometric by default (EK3_SRC1_POSZ), so cold air would
                # move the SVS terrain (TALTSRC2, fix-gateway#538). As gpsd,
                # bad in a 2-D fix; with no fix there is no height, so TALT
                # goes bad at once and keeps its last value.
                talt = self.parent.db_get_item("GPS%dTALT" % self._slot)
                if msg.fix_type >= 2:
                    talt.set(round(msg.alt / 304.8, 2), bad=msg.fix_type < 3)
                else:
                    talt.bad = True

        elif msg_type == "GLOBAL_POSITION_INT":
            # ArduPlane's own altitude, held for a GUIDED reposition whatever
            # the options, since TALT may be another receiver's (APREPOS1).
            self._own_alt_m = msg.alt / 1000.0  # int32_t mm to m
            self._own_alt_at = time.monotonic()
            if self._ahrs:
                self._write_head(self.avg_angle("HEAD", msg.hdg / 100, 2))  # uint16_t cdeg
                self.parent.db_write(
                    "AGL", round(msg.relative_alt / 304.8, 2)
                )  # int32_t mm to ft
            if self._gps and self._slot:
                self.parent.db_write("GPS%dLAT" % self._slot, msg.lat / 10000000.0)  # int32_t degE7 10**7
                self.parent.db_write(
                    "GPS%dLONG" % self._slot, msg.lon / 10000000.0
                )  # int32_t degE7 10**7
                # alt is the autopilot's height estimate, neither ALT (the
                # indicated altitude, AER-6351) nor TALT (GPS_RAW_INT's,
                # TALTSRC2).
            if self.inner_loop:
                # ArduPlane's own altitude: the datum its targets are in.
                self.inner_loop.position(msg.alt)
            if not self._tas_palt_from_pressure:
                # Stands in for pressure altitude in TAS when the pressure
                # stream is off: off by the day's pressure, about 1% of TAS.
                self._set_tas_palt(msg.alt / 304.8, False)
        elif msg_type == "SCALED_PRESSURE":
            if self._pressure:
                static = (msg.press_abs * 100) + self._pascal_offset
                self._set_tas_palt(airdata.pressure_altitude_ft(max(static, 0.0)), True)
                self.parent.db_write("AIRPRESS", round(static, 4))  # float hPa to Pa
                if self._ahrs:
                    self.writeIndicated(static)
                self.parent.db_write(
                    "DIFFAIRPRESS", round(msg.press_diff * 100, 4)
                )  # float hPa to Pa
                # We can also get temperature and temperature_press_diff i cDegC
                # HIGHRES_IMU might also be useful

        # if msg_type == "EKF_STATUS_REPORT":
        # This might be useful to get some info about the state of the
        # imus/gyros
        elif msg_type == "HEARTBEAT":
            # Heartbeat type 27 = ADSB Not sure what to do with this yet so not implemented
            # heartbeat type 1 = fixed wing
            if msg.type == 1:
                self._link_ok = True
                self._last_heartbeat = time.monotonic()
                if self.inner_loop:
                    self.inner_loop.heartbeat(
                        msg.custom_mode,
                        msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED != 0)
                # custom_mode has current flight mode
                # 0 = manual, 8 = autotune, 10 = auto, 7 = cruise https://ardupilot.org/plane/docs/parameters.html#fltmod

                logger.debug(f"custom_mode: {msg.custom_mode}")  # What mode we are in
                # The status follows the heartbeat's armed flag both ways. The
                # plugin never arms or disarms: in ArduPlane arming gates the
                # throttle, and the pilot owns it (Bill's ruling, AFC7b,
                # AER-5898). Disarmed, only TRIM may be requested.
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED != 0:
                    logger.debug("MAV_MODE_FLAG_SAFETY_ARMED")
                    self.setStat("ARMED")
                else:
                    self.setStat("DISARMED")
                if (
                    msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_MANUAL_INPUT_ENABLED
                    != 0
                ):
                    logger.debug("MAV_MODE_FLAG_MANUAL_INPUT_ENABLED")
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_HIL_ENABLED != 0:
                    logger.debug("MAV_MODE_FLAG_HIL_ENABLED")
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_STABILIZE_ENABLED != 0:
                    logger.debug("MAV_MODE_FLAG_STABILIZE_ENABLED")
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_GUIDED_ENABLED != 0:
                    logger.debug("MAV_MODE_FLAG_GUIDED_ENABLED")
                    # self.setStat('ARMED', 'Ready')
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_AUTO_ENABLED != 0:
                    logger.debug("MAV_MODE_FLAG_AUTO_ENABLED")
                if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_TEST_ENABLED != 0:
                    logger.debug("MAV_MODE_FLAG_TEST_ENABLED")
                if (
                    msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
                    != 0
                ):
                    logger.debug("MAV_MODE_FLAG_CUSTOM_MODE_ENABLED")

                # TODO Maybe we only want to do this if the mode in flight controller is different than what we think it is
                # Or having this set could be useful from MAVMODE old
                if msg.custom_mode == self._apmodes["TRIM"]:
                    # TRIM mode allows manual control of servos
                    self.reportMode("TRIM", "Trim Mode")

                elif msg.custom_mode == self._apmodes["CRUISE"]:
                    # CRUISE mode is like heading hold
                    # Using the TRIM inputs you could change
                    # course or altitude
                    self.reportMode("CRUISE", "Heading Hold")

                elif msg.custom_mode == self._apmodes["AUTOTUNE"]:
                    # AUTOTUNE helps to train the auto pilot
                    # You have to make full trim deflections on all axis
                    # numerous times for it to learn how best
                    # to control your aircraft
                    self.reportMode("AUTOTUNE", "Auto Tune")

                elif msg.custom_mode == self._apmodes["GUIDED"]:
                    # Will navigate to a pont defined by fix keys:
                    # WPLON, WPLAT
                    # Also uses WPNAME for the name of the waypoint.
                    # Altitude is set to your current altitude MSL
                    # Trims can be used to change altitude
                    # Maybe we can add other methods in the future.
                    if self.inner_loop:
                        # Flying the guidance computer's targets, not WPNAME.
                        self.reportMode("GUIDED", "Inner loop")
                    else:
                        self.reportMode(
                            "GUIDED", f"Nav to: {self.parent.db_read('WPNAME')[0]}"
                        )

                else:
                    self.parent.db_write("MAVMODE", "UNKNOWN")
                    self._apmode = "UNKNOWN"
                    self.setStat("ERROR", "Unknown Condition")
                    # TODO Likely need to do more here
                    # But we should never end up here in the first place

        elif msg_type == "NAV_CONTROLLER_OUTPUT":
            if self.inner_loop:
                self.inner_loop.nav_controller(msg.nav_roll, msg.nav_pitch, msg.alt_error)

        elif msg_type == "PARAM_VALUE":
            if self.inner_loop:
                self.inner_loop.param(msg.param_id, msg.param_value)

        elif msg_type == "COMMAND_ACK":
            if msg.command == mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL:
                logger.debug("message interval %s", "accepted"
                             if msg.result == mavutil.mavlink.MAV_RESULT_ACCEPTED
                             else "failed: result %d" % msg.result)

        elif msg_type == "SERVO_OUTPUT_RAW":
            # logger.debug(f"SERVO_OUTPUT_RAW:{dir(msg)}")
            # logger.debug(f"roll:servo1_raw:{msg.servo1_raw}:{(msg.servo1_raw - 1500) * 2.5}")
            # logger.debug(f"pich:servo2_raw:{msg.servo2_raw}:{(msg.servo2_raw - 1500) * 2.5}")
            # logger.debug(f"yaw :servo4_raw:{msg.servo4_raw}:{(msg.servo4_raw - 1500) * 2.5}")
            self._outputRoll = int(
                (msg.servo1_raw - 1500) * 2.5
            )  # 1100-1900us 1500 center
            self._outputPitch = int((msg.servo2_raw - 1500) * 2.5)
            self._outputYaw = int((msg.servo4_raw - 1500) * 2.5)
            if self.inner_loop:
                self.inner_loop.servo_output(
                    [getattr(msg, "servo%d_raw" % n, 0) for n in range(1, 17)])

        # TODO We need to drop out of AP mode, alert pilot if system is in a bad state
        # unhealthy GPS signal is one such state
        # Not sure what all we need to check for

    def _set_tas_palt(self, palt_ft, from_pressure):
        """The pressure altitude TAS is computed at.  One beyond ALT's
        range (a bad pressure offset) is not used."""
        if -2000 <= palt_ft <= 60000:
            self._tas_palt_ft = palt_ft
            self._tas_palt_from_pressure = from_pressure

    def writeIndicated(self, static):
        """ALT, indicated altitude: the pressure altitude of the static
        pressure in Pa, read against the altimeter setting, as an altimeter
        shows it (and compute's PALT gives the pressure altitude back).

        BARO is a setting with no tol; its current value is the schema
        initial, 29.92, until someone sets it. ALT is bad while BARO is bad,
        failed or implausible, or when the value is outside ALT's range (the
        database would clamp it to a plausible-looking limit).
        """
        setting, _ann, _old, bad, fail, _sec = self.parent.db_read("BARO")
        # A negative pressure (a bad calibration offset) would make the
        # power complex: take it as 0 Pa, out of range and so bad.
        alt = airdata.pressure_altitude_ft(max(static, 0.0)) - airdata.baro_offset_ft(
            setting
        )
        item = self.parent.db_get_item("ALT")
        bad = bool(bad or fail or not airdata.baro_plausible(setting))
        if (item.min is not None and alt < item.min) or (
            item.max is not None and alt > item.max
        ):
            bad = True
        item.set(round(alt, 2), bad=bad)

    def ownAltitude(self):
        """ArduPlane's own altitude in m, the last GLOBAL_POSITION_INT.alt,
        which a DO_REPOSITION holds; None when none was heard in the last
        OWN_ALT_TIMEOUT seconds. Never TALT: ArduPlane's targets are in its
        own datum, and TALT may be another receiver's GPS height (APREPOS1,
        flight_guidance.md 3.1)."""
        if self._own_alt_at is None:
            return None
        if time.monotonic() - self._own_alt_at > OWN_ALT_TIMEOUT:
            return None
        return self._own_alt_m

    def reportMode(self, mode, msg):
        """The mode a HEARTBEAT reports: the only writer of MAVMODE and
        _apmode, so neither shows a mode the autopilot has not taken."""
        if self._apmode == "INIT":
            # The first report is the request baseline: a MAVREQ* key left
            # set for this mode is not a new request.
            self._apreq = mode
        self._apmode = mode
        self.parent.db_write("MAVMODE", mode)
        self.writeMsg(msg)

    def setStat(self, stat, msg=None):
        self.parent.db_write("MAVSTATE", stat)
        self._apstat = stat
        if msg:
            self.writeMsg(msg)

    def writeMsg(self, msg):
        if self._link_ok:
            # Text and cleared old flag in one update, so the display never
            # shows the new mode greyed or the old one as current.
            self.parent.db_get_item("MAVMSG").set(msg, old=False)
        else:
            self.parent.db_write("MAVMSG", msg)

    def sendTrims(self):
        # TODO I suspect we do not want to send trims sometimes.
        # Also, we need to send only zero when in modes other than TRIM
        # Unless the pilot is wanting to change course/altitude.
        # Seems like some non-latching three position toggle switches
        # might work well
        # Pilot could hold up/down to change altitude or
        # hold right/left to change heading
        # Once on heading let go of switch and AP will maintain

        # TODO
        # When changing out of trim mode save the trims
        # Then start updating TRIM keys with the data from servo outputs

        # IF yaw or pitch trim change while not in trim mode
        # This should be used as input to change altitude or heading
        # Operator can move trims off center, when at desired alt or heading press center

        # How can we detect that the operator is making changes?
        # Seems like we would need another value to set by operator
        # Maybe a fly by wire button?

        # The inner loop (FGC1) flies ArduPlane in GUIDED and leaves it in
        # MANUAL, which this plugin calls TRIM. Neither is the trim system:
        # TRIMP, TRIMR and TRIMY are the trim's measured position (TRIMSRC1),
        # written by the sim or a sensor, so they are not ArduPlane's servo
        # outputs here, nor stick input sent to it in MANUAL.
        if self.inner_loop:
            return

        adj_req = self.parent.db_read("MAVREQADJ")[0]

        if not self._apAdjust and adj_req:
            self._apAdjust = True
            if not self.parent.db_read("MAVADJ")[0] and self.parent.quorum.leader:
                self.parent.db_write("MAVADJ", True)
            if self.parent.quorum.leader:
                self.parent.db_write("TRIMR", 0)
                self.parent.db_write("TRIMP", 0)
                self.parent.db_write("TRIMY", 0)

        elif self._apAdjust and not adj_req:
            self._apAdjust = False
            if self.parent.db_read("MAVADJ")[0] and self.parent.quorum.leader:
                self.parent.db_write("MAVADJ", False)

        if self._apmode == "TRIM" or self._apAdjust:
            if not self._apAdjust and self._trimsSaved:
                self._trimsSaved = False
                if self.parent.quorum.leader:
                    self.parent.db_write("TRIMR", self._trimsSavedRoll / 10)
                    self.parent.db_write("TRIMP", self._trimsSavedPitch / 10)
                    self.parent.db_write("TRIMY", self._trimsSavedYaw / 10)

            if self.parent.quorum.leader:
                self.conn.mav.manual_control_send(
                    self.conn.target_system,
                    int(self.parent.db_read("TRIMP")[0] * 10),  # pitch
                    int(self.parent.db_read("TRIMR")[0] * 10),  # roll
                    0,  # Throttle
                    int(self.parent.db_read("TRIMY")[0] * 10),  # Yaw
                    0,
                )
        elif self.parent.quorum.leader:
            if not self._trimsSaved:
                self._trimsSaved = True
                self._trimsSavedRoll = self.parent.db_read("TRIMR")[0] * 10
                self._trimsSavedPitch = self.parent.db_read("TRIMP")[0] * 10
                self._trimsSavedYaw = self.parent.db_read("TRIMY")[0] * 10
            self.parent.db_write("TRIMP", self._outputPitch / 10)
            self.parent.db_write("TRIMR", self._outputRoll / 10)
            self.parent.db_write("TRIMY", self._outputYaw / 10)

    def checkMode(self):
        if self.inner_loop:
            self.inner_loop.poll(self.link)
            return
        self.checkWaypoint()
        if not self.parent.quorum.leader:
            logger.debug("Nothing else to check because leader = true")
            return

        new_mode = "INIT"
        logger.debug(f"Current mode is {self._apmode}, requested {self._apreq}")
        for f in self._apmodes:
            requested = self.parent.db_read(f"MAVREQ{f}")[0]
            logger.debug(f"Processing {f}: MAVREQ{f}: {requested}")
            # Compared with the last request, not the reported mode: a
            # MAVREQ* key stays set, and after the transmitter leaves the
            # requested mode it would otherwise be sent again.
            if requested and f != self._apreq:
                # Requested and not the last requested mode
                # so this is what we want.
                # If it is the last request, another one might be requested
                logger.debug(f"Mode {f} was requested True")
                new_mode = f
                break

        if new_mode != "INIT":
            for f in self._apmodes:
                if f != new_mode and self.parent.db_read(f"MAVREQ{f}")[0]:
                    # Set all other modes to False if set to True
                    self.parent.db_write(f"MAVREQ{f}", False)
                    logger.debug(f"MAVREQ{f} set to False")
            # Check if a mode change has been requested
            if self._apreq != new_mode and new_mode != "INIT":
                # Set the mode
                self.setMode(new_mode)

    def checkWaypoint(self):
        # We need to take actions when the waypoint changes or is deleted
        # For example, if the pilot deletes the flight plan or communication is lost
        # with whatever is providing the waypoints.
        if (
            self.parent.db_read("WPLAT")[2]
            or self.parent.db_read("WPLON")[2]
            or (
                self.parent.db_read("WPLAT")[0] == 0.0
                or self.parent.db_read("WPLON")[0] == 0.0
            )
        ):
            # The WPLAT/LON are old or not set
            # IF we are in GUIDED mode we want to drop to CRUISE mode,
            # only if the autopilot still reports the GUIDED we asked for:
            # after the pilot took it out, CRUISE would re-engage it.
            if (
                self._apreq == "GUIDED"
                and self._apmode == "GUIDED"
                and self.parent.quorum.leader
            ):
                # drop to CRUISE mode ( Heading Hold )
                # order matters:
                self.parent.db_write("MAVREQGUIDED", False)
                self.parent.db_write("MAVREQCRUISE", True)
                self.setMode("CRUISE")
                self.parent.db_write("MAVMSG", "Drop to Heading Hold")
            if self.parent.quorum.leader:
                # Invalidate the waypoint
                self.parent.db_write("MAVWPVALID", False)
            self._apwpv = False
            return
        else:
            # We do have a valid waypoint
            self._apwpv = True
            if self.parent.quorum.leader:
                self.parent.db_write("MAVWPVALID", True)
            # Did the waypoint change? Follow it only in a GUIDED we asked for
            # and the autopilot still reports, and without the mode-change
            # flag, so ArduPlane takes it only if it is still in GUIDED when
            # the command arrives (the transmitter may have switched since
            # its last heartbeat).
            if (
                self._waypoint
                != f"{self.parent.db_read('WPLON')[0]}{self.parent.db_read('WPLAT')[0]}{self.parent.db_read('WPNAME')[0]}"
                and self._apreq == "GUIDED"
                and self._apmode == "GUIDED"
            ):
                if self.parent.quorum.leader:
                    self.setMode("GUIDED", change_mode=False)

    def setMode(self, mode, change_mode=True):
        logger.debug(f"Trying to set mode {mode}")
        # Can we set that mode?
        if self._apstat in ["DISARMED", "ARMED"] and mode in self._apmodes:
            if mode not in ["TRIM"] and (
                (mode == "GUIDED" and not self._apwpv) or (self._apstat != "ARMED")
            ):
                # Cruise mode requested but we are not armed
                # or do not have a valid waypoint

                self.parent.db_write("MAVMSG", "Invalid Request")
                # This will disrupt AHRS
                # TODO Maybe we need a better way to inform the pilot to the change?
                time.sleep(3)
                return
            if not self.parent.quorum.leader:
                return
            if mode == "GUIDED":
                # MAV_FRAME_GLOBAL altitude is MSL as ArduPlane estimates it,
                # so the reposition holds ArduPlane's own altitude: neither
                # ALT (indicated) nor TALT (possibly a GPS height). With none
                # heard recently, send nothing rather than 0 m MSL.
                own_m = self.ownAltitude()
                if own_m is None:
                    self.parent.db_write("MAVMSG", "No Altitude")
                    return
                # Request is for guided mode so we need to set the mode differently
                self._waypoint = f"{self.parent.db_read('WPLON')[0]}{self.parent.db_read('WPLAT')[0]}{self.parent.db_read('WPNAME')[0]}"
                message = self.conn.mav.command_int_encode(
                    self.conn.target_system,
                    self.conn.target_component,
                    mavutil.mavlink.MAV_FRAME_GLOBAL,
                    mavutil.mavlink.MAV_CMD_DO_REPOSITION,  # Command
                    0,  # not used
                    0,  # not used
                    0,  # default speed
                    # MAV_DO_REPOSITION_FLAGS_CHANGE_MODE: switch to GUIDED.
                    # Without it a reposition only moves an active GUIDED.
                    1 if change_mode else 0,
                    0,  # radius
                    0,  # loiter direction
                    int(self.parent.db_read("WPLAT")[0] * 10**7),  # int32_t degE7
                    int(self.parent.db_read("WPLON")[0] * 10**7),
                    own_m,  # m, as GLOBAL_POSITION_INT reported it
                )
            else:
                message = self.conn.mav.command_long_encode(
                    self.conn.target_system,
                    self.conn.target_component,
                    mavutil.mavlink.MAV_CMD_DO_SET_MODE,  # command to send
                    0,
                    mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,  # custom mode
                    self._apmodes[mode],  # param2: custom mode to set
                    0,  # param3 not used
                    0,  # param4 not used
                    0,  # param5 not used
                    0,  # param5 not used
                    0,  # param6 not used
                )
            # Send the command
            self.conn.mav.send(message)
            # MAVMODE and _apmode follow when the heartbeat reports the mode.
            self._apreq = mode
        else:
            # TODO Likely need more logic here
            pass

    def avg(self, item, value, decimals):
        self._data[item].append(value)
        if len(self._data[item]) > self._max_average:
            self._data[item].pop(0)
        return round(statistics.mean(self._data[item]), decimals)

    def _write_head(self, true_deg):
        # GLOBAL_POSITION_INT.hdg is ArduPilot's EKF yaw, from true north;
        # HEAD is magnetic, as every other source writes it (ATTSRC2,
        # fix-gateway#724). MAGVAR is positive west, so MAG = TRUE + VAR.
        # Before any MAGVAR, nothing: a true heading on HEAD reads the
        # variation as heading error. A bad or failed MAGVAR makes HEAD bad;
        # an old one is still the last position's variation, and is used.
        magvar = self.parent.db_get_item("MAGVAR")
        if not magvar.written:
            return
        var, _, _, bad, fail, _ = magvar.value
        head = round((true_deg + var) % 360, 2) % 360
        self.parent.db_get_item("HEAD").set(head, bad=bool(bad or fail))

    def avg_angle(self, item, value, decimals):
        # The mean on the circle, so 359 and 1 average to 0, not 180.
        self._data[item].append(value)
        if len(self._data[item]) > self._max_average:
            self._data[item].pop(0)
        s = sum(math.sin(math.radians(a)) for a in self._data[item])
        c = sum(math.cos(math.radians(a)) for a in self._data[item])
        # Modulo after rounding too: 359.999 rounds to 360.0, which is 0.
        return round(math.degrees(math.atan2(s, c)) % 360, decimals) % 360

    def get_avg(self, item, decimals):
        if len(self._data[item]) > 0:
            return round(statistics.mean(self._data[item]), decimals)
        else:
            return 0
