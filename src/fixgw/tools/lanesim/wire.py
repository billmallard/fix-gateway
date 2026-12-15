#  Copyright (c) 2026 MakerPlane contributors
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

"""Wire encoders: one lane's sensor values in the format of the plugin that
reads them in the aircraft.

Each encoder takes the values at one instant (FIX units: deg, kt, ft, ft/min,
degC, g; a dropped channel is None) and returns the bytes or frames a real
unit would send.  A message is sent only when every channel it carries is
present, so a dropout of one channel silences every channel that shares its
message, as it would on the real unit.

    mavlink   ArduPilot's telemetry as the ``mavlink`` plugin requests it:
              ATTITUDE, VFR_HUD and SCALED_PRESSURE every cycle, SCALED_IMU,
              GLOBAL_POSITION_INT, and HEARTBEAT and SYS_STATUS once a second.
              Encoded by pymavlink, in the dialect mavutil selects (the
              plugin's own parser).
    onspeed   The ONSPEED sentence, through the plugin's copy of the
              firmware's sprintf (fixgw.plugins.onspeed.sentence.encode).
    dronecan  uavcan.equipment.air_data.* transfers from dronecan_sim, plus
              NodeStatus once a second, as CAN frames.
"""

import math
import struct

from pymavlink import mavutil

from fixgw import airdata
from fixgw.plugins.onspeed import sentence
from fixgw.tools import dronecan_sim

KT_PER_MPS = 1.9438445  # the mavlink plugin's own factor
FPM_PER_MPS = 196.85039
RHO0 = 1.225  # kg/m^3, ISA sea level: IAS is the speed at this density

# The channels each message carries (sent only when all are present).
MAVLINK_MESSAGES = {
    "ATTITUDE": ("pitch", "roll", "heading", "yaw_rate"),
    "VFR_HUD": ("ias", "tas", "heading", "msl", "vs"),
    "SCALED_PRESSURE": ("palt", "ias", "oat"),
    "SCALED_IMU": ("alat",),
    "GLOBAL_POSITION_INT": ("heading", "msl", "agl"),
}
ONSPEED_CHANNELS = ("pitch", "roll", "ias", "palt", "yaw_rate", "alat", "aoa", "vs")
DRONECAN_CHANNELS = ("ias", "tas", "palt", "oat", "aoa")

# MAV_SYS_STATUS_SENSOR bits a small ArduPilot board reports.
SENSORS = 0x01 | 0x02 | 0x04 | 0x08 | 0x10 | 0x200000  # gyro accel mag baro pitot ahrs

# OnSpeed setpoints for the clean configuration, deg AOA, ordered as the box
# requires (tones-on < fast <= slow <= stall warning).  Made-up values, the
# same as tools/onspeed_sim.py; not any aircraft's calibration.
ONSPEED_SETPOINTS = (6.0, 9.4, 11.2, 13.5)


def _present(values, channels):
    return all(values.get(c) is not None for c in channels)


class MavlinkEncoder:
    """ArduPlane's telemetry, as system 1 component 1."""

    def __init__(self):
        self.mav = mavutil.mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
        self.last_1hz = None

    def encode(self, t, values, health_failed=False):
        mav = self.mav
        boot_ms = int(t * 1000) & 0xFFFFFFFF
        msgs = []
        if _present(values, MAVLINK_MESSAGES["ATTITUDE"]):
            yaw = ((values["heading"] + 180.0) % 360.0) - 180.0
            msgs.append(
                mav.attitude_encode(
                    boot_ms,
                    math.radians(values["roll"]),
                    math.radians(values["pitch"]),
                    math.radians(yaw),
                    0.0,
                    0.0,
                    math.radians(values["yaw_rate"]),
                )
            )
        if _present(values, MAVLINK_MESSAGES["VFR_HUD"]):
            msgs.append(
                mav.vfr_hud_encode(
                    values["ias"] / KT_PER_MPS,
                    values["tas"] / KT_PER_MPS,
                    int(round(values["heading"])) % 360,
                    50,
                    values["msl"] * 0.3048,
                    values["vs"] / FPM_PER_MPS,
                )
            )
        if _present(values, MAVLINK_MESSAGES["SCALED_PRESSURE"]):
            v = values["ias"] / KT_PER_MPS
            msgs.append(
                mav.scaled_pressure_encode(
                    boot_ms,
                    airdata.static_pressure_pa(values["palt"]) / 100.0,  # hPa
                    0.5 * RHO0 * v * v / 100.0,  # hPa
                    int(round(values["oat"] * 100)),  # cdegC
                )
            )
        if _present(values, MAVLINK_MESSAGES["SCALED_IMU"]):
            msgs.append(
                mav.scaled_imu_encode(
                    boot_ms, 0, int(round(values["alat"] * 1000)), -1000, 0, 0, 0, 0, 0, 0
                )
            )
        if _present(values, MAVLINK_MESSAGES["GLOBAL_POSITION_INT"]):
            msgs.append(
                mav.global_position_int_encode(
                    boot_ms,
                    0,
                    0,
                    int(round(values["msl"] * 304.8)),  # mm
                    int(round(values["agl"] * 304.8)),
                    0,
                    0,
                    0,
                    int(round(values["heading"] * 100)) % 36000,  # cdeg
                )
            )
        if self.last_1hz is None or t - self.last_1hz >= 1.0:
            self.last_1hz = t
            msgs.append(
                mav.heartbeat_encode(
                    mavutil.mavlink.MAV_TYPE_FIXED_WING,
                    mavutil.mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA,
                    mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                    0,  # MANUAL
                    mavutil.mavlink.MAV_STATE_ACTIVE,
                    3,
                )
            )
            msgs.append(
                mav.sys_status_encode(
                    SENSORS, SENSORS, 0 if health_failed else SENSORS,
                    0, 12600, -1, -1, 0, 0, 0, 0, 0, 0,
                )
            )
        return b"".join(m.pack(mav) for m in msgs)


class OnspeedEncoder:
    """The OnSpeed Gen2 box at 10 Hz, clean flaps."""

    def encode(self, t, values, health_failed=False):
        if health_failed:
            raise ValueError("the ONSPEED sentence has no health flag")
        if not _present(values, ONSPEED_CHANNELS):
            return b""
        tones, fast, slow, warn = ONSPEED_SETPOINTS
        aoa = values["aoa"]
        raw = [
            round(values["pitch"] * 10),
            round(values["roll"] * 10),
            max(0, round(values["ias"] * 10)),
            round(values["palt"]),
            round(values["yaw_rate"] * 10),
            round(-values["alat"] * 100),  # + leftward on the wire
            10,  # vertical G, 0.1 g
            max(0, min(99, round(aoa / warn * 90))),
            round(aoa * 10),
            math.floor(values["vs"] / 10),
            0,  # OAT: hardcoded zero in the firmware
            round((values["pitch"] - aoa) * 10),  # flight path
            0,  # flaps
            round(warn * 10),
            round(slow * 10),
            round(fast * 10),
            round(tones * 10),
            0,  # G onset rate: hardcoded zero
            0,  # spin recovery cue: hardcoded zero
            0,  # DataMark
        ]
        return (sentence.encode(raw) + "\r\n").encode("ascii")


class DronecanEncoder:
    """An air-data node (dronecan_sim.AIR_DATA_NODE) at the run's rate."""

    def __init__(self, node=dronecan_sim.AIR_DATA_NODE):
        self.node = node
        self.transfer_ids = {}
        self.last_1hz = None

    def frames(self, t, values, health_failed=False):
        """[(can_id, data)], all 29-bit."""
        msgs = dronecan_sim.air_data_messages(values, self.node)
        if self.last_1hz is None or t - self.last_1hz >= 1.0:
            self.last_1hz = t
            health = dronecan_sim.HEALTH["error" if health_failed else "ok"]
            msgs.append((self.node, dronecan_sim.node_status(t, health)))
        return dronecan_sim.cycle_frames(msgs, self.transfer_ids)

    def encode(self, t, values, health_failed=False):
        """The frames in python-can's serial framing, for a pty or serial
        port the plugin reads with ``interface: serial``."""
        return b"".join(
            serial_can_frame(i, d) for i, d in self.frames(t, values, health_failed)
        )


CAN_EFF_FLAG = 0x80000000


def serial_can_frame(can_id, data, extended=True, timestamp=0.0):
    """One frame as python-can's ``serial`` interface writes it:
    0xAA, uint32 ms timestamp, DLC, uint32 id (bit 31: extended), data, 0xBB."""
    arb = (can_id & 0x1FFFFFFF) | CAN_EFF_FLAG if extended else can_id & 0x7FF
    return (
        b"\xaa"
        + struct.pack("<I", int(timestamp * 1000) & 0xFFFFFFFF)
        + bytes([len(data)])
        + struct.pack("<I", arb)
        + bytes(data)
        + b"\xbb"
    )


ENCODERS = {
    "mavlink": MavlinkEncoder,
    "onspeed": OnspeedEncoder,
    "dronecan": DronecanEncoder,
}
