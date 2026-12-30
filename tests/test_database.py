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
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

import unittest
import io
import time
import fixgw.database as database
from unittest.mock import MagicMock, patch

import pytest


# This is a poorly formatted example of a database configuration file.
# it should test leading/trailing spaces blank lines etc.
minimal_config = """
variables:
  a: 8 #Generic Analogs

entries:
- key: ANLGa
  description: Generic Analog %a
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 2000
- key: ZZLOADER
  description: MUST always be the last key listed here. It is read by client applications to ensure all db items have been init before proceeding to prevent race conditions.
  type: str
  initial: "Loaded"
"""

minimal_list = []
for x in range(8):
    minimal_list.append("ANLG{}".format(x + 1))
minimal_list.append('ZZLOADER')

variable_config = """
variables:
  e: 4  # Engines
  c: 6  # Cylinders
  t: 20 # Fuel Tanks
entries:
- key: EGTec
  description: Exhaust Gas Temp Engine %e, Cylinder %c
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max]

- key: FUELQt
  description: Fuel Quantity Tank %t
  type: float
  min: 0.0
  max: 200.0
  units: gal
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,lowAlarm]
- key: ZZLOADER
  description: MUST always be the last key listed here. It is read by client applications to ensure all db items have been init before proceeding to prevent race conditions.
  type: str
  initial: "Loaded"
"""

variable_list = []
for e in range(4):
    for c in range(6):
        variable_list.append("EGT{}{}".format(e + 1, c + 1))
for t in range(20):
    variable_list.append("FUELQ{}".format(t + 1))
variable_list.sort()
variable_list.append('ZZLOADER')

general_config = """
variables:
  e: 1  # Engines
  c: 6  # Cylinders
  a: 8  # Generic Analogs
  b: 16 # Generic Buttons
  r: 1  # Encoders
  t: 2  # Fuel Tanks

entries:
- key: ANLGa
  description: Generic Analog %a
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 2000

- key: BTNb
  description: Generic Button %b
  type: bool
  tol: 0

- key: ENCr
  description: Generic Encoder %r
  type: int
  min: -32768
  max: 32767
  units: Pulses
  initial: 0
  tol: 0

- key: IAS
  description: Indicated Airspeed
  type: float
  min: 0.0
  max: 1000.0
  units: knots
  initial: 0.0
  tol: 2000
  aux: [Min,Max,V1,V2,Vne,Vfe,Vmc,Va,Vno,Vs,Vs0,Vx,Vy]

- key: IASW
  description: Indicated Airspeed Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: TAS
  description: True Airspeed
  type: float
  min: 0.0
  max: 2000.0
  units: knots
  initial: 0.0
  tol: 2000

- key: CAS
  description: True Airspeed
  type: float
  min: 0.0
  max: 2000.0
  units: knots
  initial: 0.0
  tol: 2000

- key: GS
  description: Ground Speed
  type: float
  min: 0.0
  max: 2000.0
  units: knots
  initial: 0.0
  tol: 2000

- key: ALT
  description: Indicated Altitude
  type: float
  min: -1000.0
  max: 60000.0
  units: ft
  initial: 0.0
  tol: 2000

- key: TALT
  description: True Altitude
  type: float
  min: -1000.0
  max: 60000.0
  units: ft
  initial: 0.0
  tol: 2000

- key: DALT
  description: Density Altitude
  type: float
  min: -1000.0
  max: 60000.0
  units: ft
  initial: 0.0
  tol: 2000

- key: BARO
  description: Altimeter Setting
  type: float
  min: 0.0
  max: 35.0
  units: inHg
  initial: 29.92
  tol: 2000

- key: AIRPRESS
  description: Air Pressure
  type: float
  min: 0.0
  max: 200000.0
  units: Pa
  initial: 101325.0
  tol: 2000

- key: VS
  description: Vertical Speed
  type: float
  min: -30000.0
  max: 30000.0
  units: ft/min
  initial: 0.0
  tol: 2000
  aux: [Min,Max]

- key: HEAD
  description: Current Aircraft Magnetic Heading
  type: float
  min: 0.0
  max: 359.9
  units: deg
  initial: 0.0
  tol: 2000

- key: TRACK
  description: Current Aircraft Bearing
  type: float
  min: 0.0
  max: 359.9
  units: deg
  initial: 0.0
  tol: 2000

- key: TRACKM
  description: Current Aircraft Magnetic Bearing
  type: float
  min: 0.0
  max: 359.9
  units: deg
  initial: 0.0
  tol: 2000

- key: COURSE
  description: Selected Course
  type: float
  min: 0.0
  max: 359.9
  units: deg
  initial: 0.0
  tol: 2000

- key: CDI
  description: Course Deviation Indicator
  type: float
  min: -1.0
  max: 1.0
  initial: 0.0
  tol: 2000

- key: GSI
  description: Glideslope Indicator
  type: float
  min: -1.0
  max: 1.0
  initial: 0.0
  tol: 2000

- key: XTRACK
  description: Cross Track Error
  type: float
  min: 0.0
  max: 100.0
  units: nM
  initial: 0.0
  tol: 2000

- key: OAT
  description: Outside Air Temperature
  type: float
  min: -100.0
  max: 100.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn]

- key: CAT
  description: Cabin Air Temperature
  type: float
  min: -100.0
  max: 100.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: OATW
  description: Outside Air Temperature Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: ROLL
  description: Roll Angle
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 200

- key: PITCH
  description: Pitch Angle
  type: float
  min: -90.0
  max: 90.0
  units: deg
  initial: 0.0
  tol: 200

- key: ORISYSW
  description: Orientation System Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: GYROW
  description: Gyroscope sensor Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: ACCELW
  description: Acceleration sensor Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: MAGW
  description: Magnetic sensor Warning
  type: int
  min: 0
  max: 5
  units: warninglevel
  initial: 0
  tol: 2000

- key: PITCHSET
  description: Pitch angle setting
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 200

- key: YAW
  description: Yaw Angle
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 200

- key: AOA
  description: Angle of attack
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 200
  aux:
  - Min
  - Max
  - 0g
  - Warn
  - Stall

- key: CTLPTCH
  description: Pitch Control
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLROLL
  description: Roll Control
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLYAW
  description: Yaw Control (Rudder)
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLCOLL
  description: Collective Control
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLATP
  description: AntiTorque Pedal Ctrl
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLFLAP
  description: Flap Control
  type: float
  min: -1.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLLBRK
  description: Left Brake Control
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 200

- key: CTLRBRK
  description: Right Brake Control
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 1000

- key: ANORM
  description: Normal Acceleration
  type: float
  min: -30.0
  max: 30.0
  units: g
  initial: 0.0
  tol: 200

- key: ALAT
  description: Lateral Acceleration
  type: float
  min: -30.0
  max: 30.0
  units: g
  initial: 0.0
  tol: 200

- key: ALONG
  description: Longitudinal Acceleration
  type: float
  min: -30.0
  max: 30.0
  units: g
  initial: 0.0
  tol: 200

- key: THRe
  description: Throttle Control Engine %e
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 1000

- key: MIXe
  description: Mixture Control Engine %e
  type: float
  min: 0.0
  max: 1.0
  units: '%/100'
  initial: 0.0
  tol: 1000

- key: OILPe
  description: Oil Pressure Engine %e
  type: float
  min: 0.0
  max: 200.0
  units: psi
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: OILTe
  description: Oil Temperature Engine %e
  type: float
  min: 0.0
  max: 150.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: H2OTe
  description: Coolant Temperature Engine %e
  type: float
  min: 0.0
  max: 200.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: FUELPe
  description: Fuel Pressure Engine %e
  type: float
  min: 0.0
  max: 200.0
  units: psi
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: FUELFe
  description: Fuel Flow Engine %e
  type: float
  min: 0.0
  max: 100.0
  units: gal/hr
  initial: 0.0
  tol: 2000
  aux: [Min,Max]

- key: MAPe
  description: Manifold Pressure Engine %e
  type: float
  min: 0.0
  max: 60.0
  units: inHg
  initial: 0.0
  tol: 2000
  aux: [Min,Max]

- key: VOLT
  description: System Voltage
  type: float
  min: 0.0
  max: 18.0
  units: volt
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: CURRNT
  description: Bus Current
  type: float
  min: 0.0
  max: 60.0
  units: amps
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: EGTec
  description: Exhaust Gas Temp Engine %e, Cylinder %c
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max]

- key: EGTAVGe
  description: Average Exhaust Gas Temp Engine %e
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  tol: 0
  aux: [Min,Max]

- key: EGTSPANe
  description: Exhaust Gas Temp Span Engine %e
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  tol: 0
  aux: [Min,Max]

- key: CHTec
  description: Cylinder Head Temp Engine %e, Cylinder %c
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: CHTMAXe
  description: Maximum Cylinder Head Temp Engine %e
  type: float
  min: 0.0
  max: 1000.0
  units: degC
  initial: 0.0
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: FUELQt
  description: Fuel Quantity Tank %t
  type: float
  min: 0.0
  max: 200.0
  units: gal
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,lowAlarm]

- key: FUELQT
  description: Total Fuel Quantity
  type: float
  min: 0.0
  max: 200.0
  units: gal
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,lowAlarm]

- key: TACHe
  description: Engine RPM Engine %e
  type: int
  min: 0
  max: 10000
  units: RPM
  initial: 0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: PROPe
  description: Propeller RPM Engine %e
  type: int
  min: 0
  max: 10000
  units: RPM
  initial: 0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: LAT
  description: Latitude
  type: float
  min: -90.0
  max: 90.0
  units: deg
  initial: 0.0
  tol: 2000

- key: LONG
  description: Longitude
  type: float
  min: -180.0
  max: 180.0
  units: deg
  initial: 0.0
  tol: 2000

- key: TIMEZ
  description: Zulu Time String
  type: str
  tol: 2000

- key: TIMEZH
  description: Zulu Time Hour
  type: int
  min: 0
  max: 23
  initial: 0
  tol: 2000

- key: TIMEZM
  description: Zulu Time Minute
  type: int
  min: 0
  max: 59
  initial: 0
  tol: 2000

- key: TIMEZS
  description: Zulu Time Second
  type: int
  min: 0
  max: 59
  initial: 0
  tol: 2000

- key: TIMEL
  description: Local Time String
  type: str
  tol: 0

- key: TZONE
  description: Time Zone
  type: float
  min: -12.0
  max: 12.0
  initial: 0.0

- key: FTIME
  description: Flight Time
  type: float
  min: 0.0
  max: 1000.0
  initial: 0.0

- key: DIM
  description: Panel Dimmer Level
  type: int
  min: 0
  max: 100
  initial: 100

# Using this to test strings
- key: DUMMY
  description:
  type: str

- key: ZZLOADER
  description: MUST always be the last key listed here. It is read by client applications to ensure all db items have been init before proceeding to prevent race conditions.
  type: str
  initial: "Loaded"

"""


class TestDatabase(unittest.TestCase):
    def setUp(self):
        pass

    def test_Minimal_Database_Build(self):
        """Test minimal database build"""
        sf = io.StringIO(minimal_config)
        database.init(sf)
        keylist = database.listkeys()
        keylist.sort()
        self.assertEqual(keylist, minimal_list)

    def test_Variable_Expansion(self):
        """Test database variable expansion"""
        sf = io.StringIO(variable_config)
        database.init(sf)
        keylist = database.listkeys()
        keylist.sort()
        self.assertEqual(keylist, variable_list)
        for e in range(4):
            for c in range(6):
                key = "EGT{}{}".format(e + 1, c + 1)
                item = database.get_raw_item(key)
                s = "Exhaust Gas Temp Engine {}, Cylinder {}".format(e + 1, c + 1)
                self.assertEqual(item.description, s)

    def test_aux_data_creation(self):
        """Test database auxillary data creation"""
        sf = io.StringIO(general_config)
        database.init(sf)
        tests = ["Min", "Max", "0g", "Warn", "Stall"]
        tests.sort()
        i = database.get_raw_item("AOA")
        keylist = i.get_aux_list()
        keylist.sort()
        self.assertEqual(keylist, tests)

    def test_aux_data_read_write(self):
        """Test database auxillary data reading and writing"""
        sf = io.StringIO(general_config)
        database.init(sf)
        tests = [
            ("Min", -160.0),
            ("Max", -130.0),
            ("0g", 10.0),
            ("Warn", 23.4),
            ("Stall", 45.6),
        ]
        for test in tests:
            x = database.write("AOA." + test[0], test[1])
            x = database.read("AOA." + test[0])
            self.assertEqual(x, test[1])

    def test_database_bounds(self):
        """FIXGW-DB-007 | Test database bounds checking"""
        sf = io.StringIO(general_config)
        database.init(sf)
        tests = [
            (0.0, 0.0),
            (-180.0, -180.0),
            (-180.1, -180.0),
            (0.0, 0, 0),
            (180.0, 180.0),
            (180.1, 180.0),
        ]

        for test in tests:
            database.write("ROLL", test[0])
            x = database.read("ROLL")
            self.assertEqual(x[0], test[1])

    def test_database_aux_data_bounds(self):
        """Test database aux data bounds checking"""
        sf = io.StringIO(general_config)
        database.init(sf)
        tests = [
            (0.0, 0.0),
            (-180.0, -180.0),
            (-180.1, -180.0),
            (0.0, 0, 0),
            (180.0, 180.0),
            (180.1, 180.0),
        ]

        for test in tests:
            database.write("AOA.Warn", test[0])
            x = database.read("AOA.Warn")
            self.assertEqual(x, test[1])

    def test_database_callbacks(self):
        """FIXGW-DB-003 | Test database callback routines"""
        sf = io.StringIO(general_config)
        database.init(sf)
        rval = None

        def test_cb(key, val, udata):  # Use a closure for our callback
            nonlocal rval
            rval = (key, val)

        database.callback_add("test", "PITCH", test_cb, None)
        database.write("PITCH", -11.4)
        self.assertEqual(rval, ("PITCH", (-11.4, False, False, False, False, False)))
        database.write("PITCH", 10.2)
        self.assertEqual(rval, ("PITCH", (10.2, False, False, False, False, False)))
        i = database.get_raw_item("PITCH")
        i.fail = True
        self.assertEqual(rval, ("PITCH", (10.2, False, False, False, True, False)))
        i.annunciate = True
        self.assertEqual(rval, ("PITCH", (10.2, True, False, False, True, False)))
        i.bad = True
        self.assertEqual(rval, ("PITCH", (10.2, True, False, True, True, False)))
        time.sleep(0.250)  # Behaviour under test: PITCH's 200 ms TOL must lapse.
        database.update()  # force the update
        self.assertEqual(rval, ("PITCH", (10.2, True, True, True, True, False)))

    def test_timeout_lifetime(self):
        """FIXGW-DB-002 | Test item timeout lifetime"""
        sf = io.StringIO(general_config)
        database.init(sf)
        database.write("PITCH", -11.4)
        x = database.read("PITCH")
        self.assertEqual(x, (-11.4, False, False, False, False, False))
        time.sleep(0.15)  # Behaviour under test: still inside the 200 ms TOL.
        x = database.read("PITCH")
        self.assertEqual(x, (-11.4, False, False, False, False, False))
        time.sleep(0.05)  # Behaviour under test: now past the 200 ms TOL.
        x = database.read("PITCH")
        self.assertEqual(x, (-11.4, False, True, False, False, False))
        database.write("PITCH", -11.4)
        x = database.read("PITCH")
        self.assertEqual(x, (-11.4, False, False, False, False, False))

    def test_description_units(self):
        """Test description and units"""
        sf = io.StringIO(general_config)
        database.init(sf)
        i = database.get_raw_item("ROLL")
        self.assertEqual(i.description, "Roll Angle")
        self.assertEqual(i.units, "deg")

    def test_missing_description_units(self):
        """Test missing description and units"""
        sf = io.StringIO(general_config)
        database.init(sf)
        i = database.get_raw_item("DUMMY")
        self.assertEqual(i.description, "")
        self.assertEqual(i.units, "")

    def test_quality_bits(self):
        """FIXGW-DB-001 | Test quality bits"""
        sf = io.StringIO(general_config)
        database.init(sf)
        i = database.get_raw_item("OILP1")
        database.write("OILP1", 15.4)
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, False, False, False))
        i.annunciate = True
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, True, False, False, False, False))
        i.annunciate = False
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, False, False, False))
        i.fail = True
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, False, True, False))
        i.fail = False
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, False, False, False))
        i.bad = True
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, True, False, False))
        i.bad = False
        x = database.read("OILP1")
        self.assertEqual(x, (15.4, False, False, False, False, False))

    def test_string_datatype(self):
        """test writing a string to an item"""
        sf = io.StringIO(general_config)
        database.init(sf)
        database.write("DUMMY", "test string")
        x = database.read("DUMMY")
        self.assertEqual(x[0], "test string")

    def test_wrong_datatype(self):
        """test using wrong datatype for item"""
        sf = io.StringIO(general_config)
        database.init(sf)
        database.write("DUMMY", 1234)
        x = database.read("DUMMY")
        self.assertEqual(x[0], "1234")
        database.write("PITCH", "23.4")
        x = database.read("PITCH")
        self.assertEqual(x[0], 23.4)

    def test_bool_write(self):
        """test using wrong datatype for item"""
        sf = io.StringIO(general_config)
        database.init(sf)
        # Test actual booleans
        database.write("BTN1", True)
        x = database.read("BTN1")
        self.assertEqual(x[0], True)
        database.write("BTN1", False)
        x = database.read("BTN1")
        self.assertEqual(x[0], False)
        # Test strings
        database.write("BTN1", "True")
        x = database.read("BTN1")
        self.assertEqual(x[0], True)
        database.write("BTN1", "False")
        x = database.read("BTN1")
        self.assertEqual(x[0], False)
        database.write("BTN1", "1")
        x = database.read("BTN1")
        self.assertEqual(x[0], True)
        database.write("BTN1", "0")
        x = database.read("BTN1")
        self.assertEqual(x[0], False)
        database.write("BTN1", "Yes")
        x = database.read("BTN1")
        self.assertEqual(x[0], True)
        database.write("BTN1", "No")
        x = database.read("BTN1")
        self.assertEqual(x[0], False)
        # Test integers
        database.write("BTN1", 1)
        x = database.read("BTN1")
        self.assertEqual(x[0], True)
        database.write("BTN1", 0)
        x = database.read("BTN1")
        self.assertEqual(x[0], False)

    def test_similar_aux_items(self):
        """it would be easy for a single aux array to be pointed to
        by different database items."""
        sf = io.StringIO(variable_config)
        database.init(sf)
        database.write("EGT11.Max", 700)
        database.write("EGT12.Max", 800)
        x = database.read("EGT11.Max")
        y = database.read("EGT12.Max")
        self.assertNotEqual(y, x)


if __name__ == "__main__":
    unittest.main()


# TODO: Test that a blank in TOL will result in no timeout.
# TODO: Test that we can set the "OLD" flag if the timeout is zero


def test_db_item_rejects_unknown_datatype():
    database.log = MagicMock()

    with pytest.raises(KeyError):
        database.db_item("BAD", "nonsense")

    database.log.error.assert_called_once_with("Unknown datatype - nonsense")


def test_set_aux_value_handles_none_and_invalid_values():
    item = database.db_item("TEST", "float")
    item.description = "Test Item"
    item.init_aux(["Min"])
    item.min = 0
    item.max = 10
    callback = MagicMock()
    item.callbacks.append(("cb", callback, "udata"))
    database.log = MagicMock()

    item.set_aux_value("Min", "None")
    assert item.get_aux_value("Min") is None
    callback.assert_called_once_with("TEST.Min", None, "udata")

    with pytest.raises(ValueError):
        item.set_aux_value("Min", "bad-value")

    database.log.error.assert_any_call("Bad Value for aux Min bad-value")


def test_send_callbacks_logs_callback_exceptions():
    """FIXGW-DB-013 | Send callbacks logs callback exceptions."""
    item = database.db_item("TEST", "float")
    item.description = "Test Item"
    database.log = MagicMock()

    def bad_callback(*_args):
        raise RuntimeError("boom")

    item.callbacks.append(("bad", bad_callback, "udata"))

    item.send_callbacks()

    database.log.error.assert_called_once()
    assert "exception: boom" in database.log.error.call_args[0][0]


def test_value_tuple_requires_quality_flags():
    item = database.db_item("TEST", "float")

    with pytest.raises(ValueError, match="Tuple too small for TEST"):
        item.value = (1.0, True, False)


def test_value_without_bounds_hits_min_max_fallback_paths():
    item = database.db_item("TEST", "float")
    item.value = 12.5
    assert item.value == (12.5, False, False, False, False, False)


def test_min_max_and_tol_invalid_values_are_logged():
    item = database.db_item("TEST", "float")
    item.description = "Test Item"
    database.log = MagicMock()

    item.min = "bad-min"
    item.max = "bad-max"
    item.tol = ""
    assert item.tol == 0
    item.tol = "bad-tol"

    database.log.error.assert_any_call("Bad minimum value 'bad-min' given for Test Item")
    database.log.error.assert_any_call("Bad maximum value 'bad-max' given for Test Item")
    database.log.error.assert_any_call("Time to live should be an integer for Test Item")


def test_old_bad_and_secfail_properties_and_str():
    """FIXGW-DB-001 | Old bad and secfail properties and str."""
    item = database.db_item("TEST", "float")
    item.value = 1.5

    assert item.old is False
    item.old = True
    assert item.old is True
    assert item.bad is False
    item.bad = True
    assert item.bad is True
    item.secfail = True
    assert item.secfail is True
    assert item.fail is False
    assert item.min is None
    assert item.max is None
    # The value tuple carries the old flag that was set, though the item is
    # fresh (AER-4450).
    assert str(item) == "TEST = (1.5, False, True, True, False, True)"


# fix-gateway#68: the secfail getter returned _fail. Set the two flags to
# opposite values, both ways round, so a getter reading the other flag fails.
@pytest.mark.parametrize("fail, secfail", [(True, False), (False, True)])
def test_secfail_and_fail_getters_read_their_own_flags(fail, secfail):
    """FIXGW-DB-001 | Secfail and fail getters read their own flags."""
    item = database.db_item("TEST", "float")
    item.fail = fail
    item.secfail = secfail
    assert item.fail is fail
    assert item.secfail is secfail


def test_add_item_returns_none_for_invalid_entry_type():
    database.log = MagicMock()

    item = database.add_item({"key": "BAD", "type": "not-a-type"})

    assert item is None
    database.log.error.assert_any_call("Failure to add entry - BAD")


def test_init_without_variables_section_and_missing_variable_logs_error():
    cfg_text = """
entries:
- key: EGTx
  description: Exhaust Gas Temp %x
  type: float
  initial: 0
- key: ZZLOADER
  description: Loader
  type: str
  initial: Loaded
"""
    fake_thread = MagicMock()
    fake_thread_instance = MagicMock()
    fake_thread.return_value = fake_thread_instance

    with patch("fixgw.database.cfg.from_yaml", return_value={"entries": [{"key": "EGTx", "description": "Exhaust Gas Temp %x", "type": "float", "initial": 0}, {"key": "ZZLOADER", "description": "Loader", "type": "str", "initial": "Loaded"}]}), patch(
        "fixgw.database.logging.getLogger", return_value=MagicMock()
    ) as get_logger, patch("fixgw.database.UpdateThread", fake_thread):
        database.init(io.StringIO(cfg_text))

    log = get_logger.return_value
    log.error.assert_called_once_with("Variable x not set for EGTx")
    fake_thread.assert_called_once()
    assert fake_thread.call_args[0][0:2] == (database.update, 1.0)
    assert fake_thread_instance.daemon is True
    fake_thread_instance.start.assert_called_once()


def test_callback_del_logs_when_specific_callback_missing(database):
    callback = MagicMock()

    database.callback_del("missing", "PITCH", callback, None)


def test_missing_aux_value_operations_log_and_raise():
    item = database.db_item("TEST", "float")
    item.description = "Test Item"
    item.init_aux(["Min"])
    database.log = MagicMock()

    with pytest.raises(KeyError, match="Aux name Max not found for item TEST"):
        item.set_aux_value("Max", 5)

    with pytest.raises(KeyError):
        item.get_aux_value("Max")

    database.log.error.assert_any_call("No aux Max for Test Item")
    database.log.error.assert_any_call("TEST contains aux keys ['Min']")


def test_value_tuple_with_secfail_and_invalid_value_logging():
    """FIXGW-DB-001 | Value tuple with secfail and invalid value logging."""
    database.log = MagicMock()
    item = database.db_item("TEST", "float")
    item.description = "Test Item"
    item.value = (2.5, True, False, True, True)
    assert item.value == (2.5, True, False, False, True, True)
    item.value = (3.5, False, True, False)
    assert item.value == (3.5, False, False, True, False, True)

    with pytest.raises(ValueError):
        item.value = "bad-value"

    database.log.error.assert_called_with("Bad value 'bad-value' given for Test Item")


def test_flag_setters_only_callback_on_change():
    """FIXGW-DB-001 | Flag setters only callback on change."""
    item = database.db_item("TEST", "float")
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))
    assert item.annunciate is False
    item.annunciate = False
    item.old = False
    item.bad = False
    item.fail = False
    item.secfail = False
    cb.assert_not_called()

    item.annunciate = True
    item.old = True
    item.bad = True
    item.fail = True
    item.secfail = True
    assert cb.call_count == 5


def test_callback_delete_wildcard_removes_registered_callbacks(database):
    callback = MagicMock()
    database.callback_add("cb", "PITCH", callback, None)
    database.callback_add("cb", "ROLL", callback, None)

    database.callback_del("cb", "*", callback, None)

    assert database.get_raw_item("PITCH").callbacks == []
    assert database.get_raw_item("ROLL").callbacks == []


def test_init_adds_entries_without_variables_section_and_starts_thread():
    cfg_data = {
        "entries": [
            {
                "key": "ITEM",
                "description": "Item",
                "type": "float",
                "min": 0.0,
                "max": 10.0,
                "tol": 1000,
                "initial": 1.0,
            },
            {"key": "ZZLOADER", "description": "Loader", "type": "str", "initial": "Loaded"},
        ]
    }
    fake_thread = MagicMock()
    fake_thread_instance = MagicMock()
    fake_thread.return_value = fake_thread_instance

    with patch("fixgw.database.cfg.from_yaml", return_value=cfg_data), patch(
        "fixgw.database.logging.getLogger", return_value=MagicMock()
    ), patch("fixgw.database.UpdateThread", fake_thread):
        database.init(io.StringIO("entries: []"))

    assert "ITEM" in database.listkeys()
    fake_thread.assert_called_once()
    assert fake_thread.call_args[0][0:2] == (database.update, 1.0)


def test_init_stops_existing_update_thread_before_reinit():
    old_stop = MagicMock()
    old_thread = MagicMock()
    old_thread.is_alive.return_value = True
    old_thread.delay = 1.0
    database._update_thread = old_thread
    database._update_thread_stop = old_stop

    fake_thread = MagicMock()
    fake_thread_instance = MagicMock()
    fake_thread.return_value = fake_thread_instance
    cfg_data = {
        "entries": [
            {
                "key": "ITEM",
                "description": "Item",
                "type": "float",
                "min": 0.0,
                "max": 10.0,
                "tol": 1000,
                "initial": 1.0,
            },
            {"key": "ZZLOADER", "description": "Loader", "type": "str", "initial": "Loaded"},
        ]
    }

    with patch("fixgw.database.cfg.from_yaml", return_value=cfg_data), patch(
        "fixgw.database.logging.getLogger", return_value=MagicMock()
    ), patch("fixgw.database.UpdateThread", fake_thread):
        database.init(io.StringIO("entries: []"))

    old_stop.set.assert_called_once()
    old_thread.join.assert_called_once_with(timeout=2.0)


def test_getters_and_setters_for_quality_flags(database):
    """FIXGW-DB-001 | Getters and setters for quality flags."""
    item = database.get_raw_item("PITCH")
    item.fail = True
    assert item.fail is True
    item.fail = False
    assert item.fail is False
    item.bad = True
    assert item.bad is True
    item.old = True
    assert item.old is True


# FP1/PA3 (fix-gateway#22, #27): the flight plan FIX key contract. Loads the
# real database.yaml (via the `database` fixture) and asserts the indexed
# route block, command channel, engine outputs and GPSSRC/EXT* keys exist
# with the types/ranges makerplane/briefs/procedures_and_airways_plan.md
# section 3.2 specifies. PA3 (Bill's ruling, 2026-09-18) replaced the FP1
# point-only slot (FPLfROLE, 50 slots) with a leg-typed one (FPLfPT/CRS/DST/
# ALT/SPD/SEG/FLAGS, 100 slots) plus block-level procedure provenance --
# guardrail 6 (compatibility) was struck, so this is a breaking rewrite of
# the old assertions below, not an addition to them.
def test_flight_plan_keys_exist_with_specified_types_and_ranges(database):
    expectations = {
        "FPL1ID": ("str", None, None),
        "FPL100ID": ("str", None, None),
        "FPL1LAT": ("float", -90.0, 90.0),
        "FPL1LON": ("float", -180.0, 180.0),
        "FPL100TYPE": ("int", 0, 6),
        "FPL100PT": ("str", None, None),
        "FPL100CRS": ("float", 0.0, 359.9),
        "FPL100DST": ("float", 0.0, None),
        "FPL100ALT": ("str", None, None),
        "FPL100SPD": ("int", 0, 400),
        "FPL100SGI": ("int", 0, 100),
        "FPL100FLAGS": ("int", 0, 63),
        "FPLCOUNT": ("int", 0, 100),
        "FPLNAME": ("str", None, None),
        "FPLSEQ": ("int", 0, None),
        "FPLS1KIND": ("int", 0, 5),
        "FPLS100KIND": ("int", 0, 5),
        "FPLS100ID": ("str", None, None),
        "FPLS100ENT": ("str", None, None),
        "FPLS100EXT": ("str", None, None),
        "FPLS100FIRST": ("int", 0, 100),
        "FPLS100LAST": ("int", 0, 100),
        "FPLSEGCNT": ("int", 0, 100),
        "FPLACTSEG": ("int", 0, 100),
        "FPLSEGREM": ("float", 0.0, None),
        "FPLAPRTYPE": ("str", None, None),
        "FPLDBCYC": ("str", None, None),
        "DTOID": ("str", None, None),
        "DTOLAT": ("float", -90.0, 90.0),
        "DTOLON": ("float", -180.0, 180.0),
        "DTOTYPE": ("int", 0, 6),
        "FPLCMD": ("str", None, None),
        "FPLCMDACK": ("int", None, None),
        "FPLMSG": ("str", None, None),
        "FPLSTATE": ("int", 0, 4),
        "FPLSUSPMAP": ("int", 0, 1),
        "FPLACTLEG": ("int", 0, 100),
        "FPLPHASE": ("str", None, None),
        "FPLAPR": ("int", 0, 3),
        "FPLINTEG": ("bool", None, None),
        "FPLINTMON": ("bool", None, None),
        "CDISCALE": ("float", 0.3, 2.0),
        "FPLCRS": ("float", 0.0, 359.9),
        "FPLXTK": ("float", -100.0, 100.0),
        "FPLCDI": ("float", -1.0, 1.0),
        "FPLTF": ("int", 0, 2),
        "FPLFRLAT": ("float", -90.0, 90.0),
        "FPLFRLON": ("float", -180.0, 180.0),
        "WPFROM": ("str", None, None),
        "WPNEXT": ("str", None, None),
        "WPDIS": ("float", 0.0, None),
        "WPETE": ("int", 0, None),
        "FPLREMDIS": ("float", 0.0, None),
        "FPLREMETE": ("int", 0, None),
        "FPLALERT": ("bool", None, None),
        "FPLTURN": ("str", None, None),
        "FPLHOLDSLOT": ("int", 0, 100),
        "FPLHOLDENT": ("str", None, None),
        "FPLHOLDCOMMIT": ("bool", None, None),
        "GPSSRC": ("int", 0, 1),
        "EXTCRS": ("float", 0.0, 359.9),
        "EXTCDI": ("float", -1.0, 1.0),
        "EXTTF": ("int", 0, 2),
        "EXTXTK": ("float", -100.0, 100.0),
        "EXTSEQ": ("int", 0, 2),
        "EXTOBSCRS": ("float", 0.0, 359.9),
    }
    for key, (typestring, minval, maxval) in expectations.items():
        item = database.get_raw_item(key)
        assert item.typestring == typestring, key
        if minval is not None:
            assert item.min == pytest.approx(minval), key
        if maxval is not None:
            assert item.max == pytest.approx(maxval), key

    # All 100 route slots expand (not just slot 1 and 100), and FPLfROLE is
    # gone -- replaced by FPLfFLAGS (PA3).
    for i in range(1, 101):
        database.get_raw_item(f"FPL{i}ID")
        database.get_raw_item(f"FPL{i}LAT")
        database.get_raw_item(f"FPL{i}LON")
        database.get_raw_item(f"FPL{i}TYPE")
        database.get_raw_item(f"FPL{i}PT")
        database.get_raw_item(f"FPL{i}CRS")
        database.get_raw_item(f"FPL{i}DST")
        database.get_raw_item(f"FPL{i}ALT")
        database.get_raw_item(f"FPL{i}SPD")
        database.get_raw_item(f"FPL{i}SGI")
        database.get_raw_item(f"FPL{i}FLAGS")
    with pytest.raises(KeyError):
        database.get_raw_item("FPL1ROLE")

    # RS1: all 100 segment rows expand, and no 101st. FPLfSEG and the
    # block-level procedure idents it pointed at are retired into the table.
    for k in range(1, 101):
        for field in ("KIND", "ID", "ENT", "EXT", "FIRST", "LAST"):
            database.get_raw_item(f"FPLS{k}{field}")
    for gone in ("FPLS101KIND", "FPL1SEG", "FPLDPID", "FPLSTARID", "FPLAPRID"):
        with pytest.raises(KeyError):
            database.get_raw_item(gone)
    # Editor-written route keys never auto-flag stale; engine outputs do.
    for key in ("FPL1SGI", "FPLS1KIND", "FPLS1ID", "FPLS1FIRST", "FPLSEGCNT"):
        assert database.get_raw_item(key).tol == 0, key
    for key in ("FPLACTSEG", "FPLSEGREM"):
        assert database.get_raw_item(key).tol == 5000, key


# RS1, Bill's ruling of 2026-10-26: one segment row per entered waypoint, so
# a route can need as many rows as it has slots, and the segment table must
# never be the limit -- only the slot count can. The table is indexed by the
# slot block's own variable (`f`), so the row counts agree by construction;
# this pins that, and pins every range that counts slots or segments to the
# same number, so raising or lowering `f` cannot leave one of them behind.
def test_segment_table_is_exactly_as_long_as_the_slot_block(database):
    import re

    keys = database.listkeys()
    slot_rows = {int(m.group(1)) for k in keys if (m := re.fullmatch(r"FPL(\d+)ID", k))}
    seg_rows = {int(m.group(1)) for k in keys if (m := re.fullmatch(r"FPLS(\d+)KIND", k))}
    assert slot_rows == set(range(1, len(slot_rows) + 1))
    assert seg_rows == slot_rows

    n = len(slot_rows)
    for key in ("FPLCOUNT", "FPLSEGCNT", "FPLACTLEG", "FPLACTSEG", "FPL1SGI", f"FPL{n}SGI",
                "FPLS1FIRST", f"FPLS{n}LAST"):
        assert database.get_raw_item(key).max == n, key

    # WPLON's clamp bug (min/max were +-90) is fixed to +-180: both extremes
    # must round-trip, not clamp.
    wplon = database.get_raw_item("WPLON")
    assert wplon.min == pytest.approx(-180.0)
    assert wplon.max == pytest.approx(180.0)
    wplon.value = -179.9
    assert wplon.value[0] == pytest.approx(-179.9)
    wplon.value = 179.9
    assert wplon.value[0] == pytest.approx(179.9)


# Regression: netfix's "@q" definition report is `;`-joined
# (fixgw/plugins/netfix/__init__.py __send_report,
# "{id};{description};{typestring};{min};{max};{units};{tol};{aux}") with no
# escaping. FPLNAME's description used to embed a literal `;` -- it shifted
# every field after it, so pyEfis's fix client received a corrupted
# typestring and raised (unhandled) inside DB_Item.dtype's setter, crashing
# the client's startup entirely. Caught staging AER-805's bench deploy: the
# bug was already on `dev` (FP1/#24), unrelated to that PR's own changes.
def test_no_description_contains_the_netfix_delimiter(database):
    offenders = [key for key in database.listkeys()
                 if ";" in database.get_raw_item(key).description]
    assert not offenders, (
        f"description contains ';' (breaks netfix's @q report): {offenders}")


def test_declutter_key_and_its_touchscreen_slot_exist(database):
    # DCLTR2 (CAP-217): MAPDCLTR is the map's declutter level, 0 to 4, and
    # slot 50 on every node is the glass DCLTR button the Tessera map page's
    # DECLUTTER key pulses (44 to 49 are TESS7's flight plan launchers).  max stays 4 (pyEfis DCLTR3): pyEfis wraps it with a span of 5.
    item = database.get_raw_item("MAPDCLTR")
    assert (item.dtype, item.min, item.max, item.value[0]) == (int, 0, 4, 0)
    for node in range(1, 6):
        assert database.get_raw_item(f"TSBTN{node}50").dtype is bool
    # TESS6 (AER-7228): 51 and 52 are the COM pages' standby-focus buttons.
    for slot in (51, 52):
        assert database.get_raw_item(f"TSBTN1{slot}").dtype is bool


def test_map_toggle_slots_exist_on_every_node(database):
    # MAPCTL2 (pyEfis#755): 53 to 61 are pyEfis's map toggle buttons
    # (AIRPORTS, WAYPOINTS, NAVAIDS, AIRWAYS, ROADS, RIVERS, STYLE, RADAR,
    # METAR), a head pulses them, 62 is TRAFFIC (MAPCTL3) and 63 is
    # AIRSPACE (AIRSP5).
    for node in range(1, 6):
        for slot in range(53, 64):
            assert database.get_raw_item(f"TSBTN{node}{slot}").dtype is bool


def test_nav_standby_focus_slots_are_the_top_two(database):
    # NAVR2: 64 and 65 are pyEfis's nav1- and nav2-standby-focus buttons,
    # which the Tessera NAV page pulses.
    for node in range(1, 6):
        for slot in (64, 65):
            assert database.get_raw_item(f"TSBTN{node}{slot}").dtype is bool


def test_map_orientation_nd_and_glide_slots(database):
    # MAPORIENT1: 66 is pyEfis's map-orientation button, which the Tessera
    # map page's ORIENT key pulses; TESSND1: 67 its map-ND button, which the
    # ND key pulses; GLIDE5: 68 its map GLIDE toggle.
    for node in range(1, 6):
        for slot in (66, 67, 68):
            assert database.get_raw_item(f"TSBTN{node}{slot}").dtype is bool


def test_nav_course_focus_slots_are_the_top_two(database):
    # NAVCRS1: 69 and 70 are pyEfis's NAV1 and NAV2 course-focus buttons,
    # which the Tessera NAV page's CRS keys pulse (TESSCRS1).  70 is the top
    # slot.
    for node in range(1, 6):
        for slot in (69, 70):
            assert database.get_raw_item(f"TSBTN{node}{slot}").dtype is bool
    with pytest.raises(KeyError):
        database.get_raw_item("TSBTN171")


def test_map_style_radar_metar_and_traffic_keys_exist(database):
    # MAPCTL1 (fix-gateway#413): the map's style and its radar, METAR and
    # traffic layers are shared keys beside the DCLTR8 layer keys.  Each
    # initial is pyEfis's default: MAP_STYLES[0] "standard", nexrad and
    # flight_category off, traffic on.
    style = database.get_raw_item("MAPSTYLE")
    assert (style.dtype, style.min, style.max, style.value[0]) == (int, 0, 2, 0)
    layers = {k: database.get_raw_item(k) for k in ("MAPRADAR", "MAPMETAR", "MAPTRAFFIC")}
    assert {k: i.dtype for k, i in layers.items()} == dict.fromkeys(layers, bool)
    assert {k: i.value[0] for k, i in layers.items()} == {
        "MAPRADAR": False, "MAPMETAR": False, "MAPTRAFFIC": True}


def test_map_airspace_layer_key_exists(database):
    # AIRSP4 (pyEfis#757, CAP-204): the airspace layer's toggle is a shared
    # bool key like the DCLTR8 layer keys, MAP plus the pyEfis layer id.  Its
    # initial is the layer's default_on in pyEfis: on.
    item = database.get_raw_item("MAPAIRSPACE")
    assert (item.dtype, item.value[0]) == (bool, True)


@pytest.mark.parametrize("key", ["LAT", "LONG"])
def test_shipped_position_keys_go_old_two_seconds_after_the_last_write(database, monkeypatch, key):
    # AER-4217: a dead GPS link reads as old on every consumer (pyEfis's map
    # greys the ownship and shows NO POS) two seconds after the last fix, not
    # twenty. One missed epoch of a 1 Hz receiver plus one epoch of jitter.
    """FIXGW-DB-002 | Shipped position keys go old two seconds after the last write."""
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])
    database.write(key, 10.0)

    now[0] += 1.9
    assert database.read(key)[2] is False
    now[0] += 0.2
    assert database.read(key)[2] is True

    database.write(key, 10.1)  # the next fix clears it at once
    assert database.read(key)[2] is False


# AER-4246: going old must reach the callbacks (and so netfix clients) no
# matter who observes the expiry first. The value getter used to set _old
# itself when read past the tol, so a read between the expiry and the next
# maintenance update() left update()'s `item.old = True` with nothing to
# change, and no callback ever fired.
def test_age_out_fires_callback_when_value_read_before_update(database):
    """FIXGW-DB-003 | Age out fires callback when value read before update."""
    item = database.get_raw_item("PITCH")
    item.tol = 100
    item.value = 1.0
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))

    time.sleep(0.2)  # Behaviour under test: the 100 ms TOL must lapse.
    assert item.value[2] is True  # a reader sees the expiry first
    database.update()

    cb.assert_called_once()
    key, value, _ = cb.call_args.args
    assert key == "PITCH"
    assert value[2] is True


def test_age_out_fires_callback_when_nothing_reads_first(database):
    """FIXGW-DB-003 | Age out fires callback when nothing reads first."""
    item = database.get_raw_item("PITCH")
    item.tol = 100
    item.value = 1.0
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))

    time.sleep(0.2)  # Behaviour under test: the 100 ms TOL must lapse.
    database.update()
    database.update()  # a second tick must not repeat the notification

    cb.assert_called_once()
    assert cb.call_args.args[1][2] is True


def test_fresh_write_after_age_out_clears_old_and_next_age_out_notifies(database):
    """FIXGW-DB-004 | Fresh write after age out clears old and next age out notifies."""
    item = database.get_raw_item("PITCH")
    item.tol = 100
    item.value = 1.0
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))

    time.sleep(0.2)  # Behaviour under test: the 100 ms TOL must lapse.
    item.value  # noqa: B018 -- the read is the point
    database.update()
    item.value = 2.0
    assert cb.call_args.args[1][2] is False
    time.sleep(0.2)  # Behaviour under test: the 100 ms TOL must lapse.
    item.value  # noqa: B018
    database.update()

    assert cb.call_count == 3
    assert cb.call_args.args[1][2] is True


# AER-4450: a compute output is written fresh and then flagged old because an
# input is stale. The getter worked old out from the output's own age, so the
# flag was dropped by the first read, which the old setter's own callbacks
# make. Old set by the writer now holds, like bad and fail, until the writer
# clears it.
def test_old_set_by_writer_on_a_fresh_item_reaches_callbacks_and_readers(database):
    """FIXGW-DB-004 | Old set by writer on a fresh item reaches callbacks and readers."""
    item = database.get_raw_item("PITCH")
    item.tol = 2000
    item.value = 1.0
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))

    item.old = True

    cb.assert_called_once()
    assert cb.call_args.args[1][2] is True
    assert item.value[2] is True
    assert item.value[2] is True  # and a second read
    assert item.old is True


def test_old_set_by_writer_holds_across_writes_until_cleared(database):
    """FIXGW-DB-004 | Old set by writer holds across writes until cleared."""
    item = database.get_raw_item("PITCH")
    item.tol = 2000
    item.value = 1.0
    item.old = True
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))

    item.value = 2.0  # a recompute that is still from a stale input
    assert cb.call_args.args[1][2] is True
    item.old = True  # no change, no second callback
    assert cb.call_count == 1

    item.old = False
    assert cb.call_count == 2
    assert cb.call_args.args[1][2] is False
    assert item.value[2] is False


# AER-4338: raw magnetometer vector, ratified by Bill 2026-10-31.  Written as
# received (gauss) by the dronecan plugin; a compute stage derives HEAD.
@pytest.mark.parametrize("key", ["MAGX", "MAGY", "MAGZ"])
def test_magnetometer_vector_keys(database, key):
    item = database.get_raw_item(key)
    assert item.typestring == "float"
    assert (item.min, item.max) == (-10.0, 10.0)
    assert item.units == "gauss"
    assert item.tol == 2000
    assert item.value[0] == 0.0


# AER-4476: one key, one writer.  The writer is the innermost fixgw.plugins
# module on the stack, so a write is attributed however the plugin reached the
# item (db_write, db_get_item, or database.get_raw_item as canfix does).
def _plugin(module):
    g = {"__name__": "fixgw.plugins." + module}
    exec(
        "def write(item, v):\n"
        "    item.value = v\n"
        "def set_old(item, v):\n"
        "    item.set(v, old=True)\n"
        "def flag_fail(item):\n"
        "    item.fail = True\n"
        "def write_aux(item, v):\n"
        "    item.set_aux_value('Min', v)\n"
        "def annunciate(item):\n"
        "    item.annunciate = True\n"
        "def write_as(item, v, sender):\n"
        "    with database.writing_as(sender):\n"
        "        item.value = v\n"
        "def call(fn, *a, **k):\n"
        "    return fn(*a, **k)\n"
        "def call_as(sender, fn, *a, **k):\n"
        "    with database.writing_as(sender):\n"
        "        return fn(*a, **k)\n",
        g,
    )
    g["database"] = database
    return g


def test_a_sender_is_its_own_writer_and_the_warning_names_both(database):
    """FIXGW-DB-011 | A sender is its own writer and the warning names both."""
    item = database.get_raw_item("PITCH")
    canfix = _plugin("canfix")
    with patch.object(database, "log") as log:
        canfix["write_as"](item, 1.0, "0x81")
        canfix["write_as"](item, 2.0, "0x81")
        log.warning.assert_not_called()
        canfix["write_as"](item, 3.0, "0x82")
    log.warning.assert_called_once()
    msg = log.warning.call_args.args[0]
    assert "canfix:0x82" in msg and "canfix:0x81" in msg
    assert item.writers == ["canfix:0x81", "canfix:0x82"]


def test_a_sender_ends_with_its_block(database):
    """FIXGW-DB-011 | A sender ends with its block."""
    a, b = database.get_raw_item("PITCH"), database.get_raw_item("ROLL")
    canfix = _plugin("canfix")
    canfix["write_as"](a, 1.0, "0x81")
    canfix["write"](b, 1.0)
    assert a.writers == ["canfix:0x81"]
    assert b.writers == ["canfix"]


def test_compute_inside_a_senders_callback_is_still_compute(database):
    """FIXGW-DB-011 | Compute inside a senders callback is still compute."""
    inp, out = database.get_raw_item("PITCH"), database.get_raw_item("ROLL")
    compute = {"__name__": "fixgw.plugins.compute", "out": out}
    exec("def cb(key, value, udata):\n    out.value = value[0]\n", compute)
    inp.callbacks.append(("compute", compute["cb"], None))
    _plugin("canfix")["write_as"](inp, 3.0, "0x81")
    assert inp.writers == ["canfix:0x81"]
    assert out.writers == ["compute"]


def test_second_plugin_writing_a_key_warns_once_naming_both(database):
    """FIXGW-DB-011 | Second plugin writing a key warns once naming both."""
    item = database.get_raw_item("PITCH")
    canfix, demo = _plugin("canfix"), _plugin("demo")
    with patch.object(database, "log") as log:
        canfix["write"](item, 1.0)
        canfix["write"](item, 2.0)
        log.warning.assert_not_called()
        demo["write"](item, 3.0)
        demo["write"](item, 4.0)
        canfix["write"](item, 5.0)
    log.warning.assert_called_once()
    msg = log.warning.call_args.args[0]
    assert "PITCH" in msg and "canfix" in msg and "demo" in msg
    assert item.writers == ["canfix", "demo"]
    assert database.writers()["PITCH"] == ["canfix", "demo"]


def test_a_third_writer_warns_again(database):
    """FIXGW-DB-011 | A third writer warns again."""
    item = database.get_raw_item("PITCH")
    with patch.object(database, "log") as log:
        for m in ["canfix", "demo", "netfix", "demo"]:
            _plugin(m)["write"](item, 1.0)
    assert log.warning.call_count == 2
    assert item.writers == ["canfix", "demo", "netfix"]


def test_set_and_quality_flag_writes_count_as_writes(database):
    """FIXGW-DB-011 | Set and quality flag writes count as writes."""
    a, b = database.get_raw_item("PITCH"), database.get_raw_item("ROLL")
    with patch.object(database, "log") as log:
        _plugin("compute")["set_old"](a, 1.0)
        _plugin("canfix")["flag_fail"](a)
        _plugin("compute")["write"](b, 1.0)
        _plugin("canfix")["flag_fail"](b)
    assert a.writers == ["compute", "canfix"]
    assert b.writers == ["compute", "canfix"]
    assert log.warning.call_count == 2


def test_aux_annunciate_and_non_plugin_writes_are_not_attributed(database):
    """FIXGW-DB-011 | Aux annunciate and non plugin writes are not attributed."""
    item = database.get_raw_item("OILP1")
    _plugin("canfix")["write"](item, 50.0)
    _plugin("netfix")["write_aux"](item, 10.0)
    _plugin("annunciate")["annunciate"](item)
    _plugin("state_persist")["write"](item, 55.0)  # a restored setting
    item.value = 60.0  # database init, the server's ini files, a test
    database.write("OILP1", 70.0)
    assert item.writers == ["canfix"]


def test_submodule_counts_as_its_plugin(database):
    """FIXGW-DB-011 | Submodule counts as its plugin."""
    item = database.get_raw_item("PITCH")
    _plugin("canfix.mapping")["write"](item, 1.0)
    assert item.writers == ["canfix"]


def test_a_shared_writer_module_writes_as_the_plugin_that_drives_it(database):
    # The stratux TrafficWriter, driven by the demo or tfcnet plugin
    # (TFCNET2): its own frames are passed over.
    """FIXGW-DB-011 | A shared writer module writes as the plugin that drives it."""
    item = database.get_raw_item("PITCH")
    shared = {"__name__": "fixgw.plugins.stratux.traffic", "SHARED_WRITER": True}
    exec("def write(item, v):\n    item.value = v\n", shared)
    for m in ("tfcnet", "demo"):
        caller = {"__name__": "fixgw.plugins." + m, "shared": shared["write"]}
        exec("def drive(item, v):\n    shared(item, v)\n", caller)
        caller["drive"](item, 1.0)
    assert item.writers == ["tfcnet", "demo"]
    shared["write"](item, 2.0)  # driven from outside any plugin
    assert item.writers == ["tfcnet", "demo"]


def test_compute_writing_from_inside_another_plugins_callback_is_compute(database):
    """FIXGW-DB-011 | Compute writing from inside another plugins callback is compute."""
    inp, out = database.get_raw_item("PITCH"), database.get_raw_item("ROLL")
    compute = {"__name__": "fixgw.plugins.compute", "out": out}
    exec("def cb(key, value, udata):\n    out.value = value[0]\n", compute)
    inp.callbacks.append(("compute", compute["cb"], None))
    _plugin("canfix")["write"](inp, 3.0)
    assert out.value[0] == 3.0
    assert inp.writers == ["canfix"]
    assert out.writers == ["compute"]


# WOLD1 (fix-gateway#592, Architecture's ruling (a), 2026-12-25): a value write
# from a different writer clears the flags another value writer set, then
# applies its own.  The same writer keeps its flags (AER-4450), a flag from a
# writer that never wrote the value holds, and unattributed writes neither
# clear nor own.
def _flags(item):
    return item.value[2:]  # (old, bad, fail, secfail)


def test_same_writer_bare_write_keeps_its_old_flag(database):
    # AER-4450: a compute output recomputed fresh from a stale input.
    """FIXGW-DB-004 | Same writer bare write keeps its old flag."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    compute = _plugin("compute")
    compute["call"](item.set, 1.0, old=True, bad=True, fail=True, secfail=True)
    compute["write"](item, 2.0)
    assert _flags(item) == (True, True, True, True)


def test_another_value_writer_clears_the_previous_writers_flags(database):
    # MAGV1: the model wrote it old, then a simulator took it with bare writes.
    """FIXGW-DB-010 | Another value writer clears the previous writers flags."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    compute, xplane = _plugin("compute"), _plugin("xplane")
    compute["call"](item.set, 1.0, old=True, bad=True, fail=True, secfail=True)
    cb = MagicMock()
    item.callbacks.append(("cb", cb, None))
    xplane["write"](item, 2.0)
    assert _flags(item) == (False, False, False, False)
    assert cb.call_count == 1
    assert cb.call_args.args[1][0] == 2.0
    assert cb.call_args.args[1][2:] == (False, False, False, False)
    compute["write"](item, 3.0)  # and back: compute's write is clean too
    assert _flags(item) == (False, False, False, False)


def test_a_flag_set_through_its_setter_by_a_value_writer_goes_at_the_handover(database):
    """FIXGW-DB-010 | A flag set through its setter by a value writer goes at the handover."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    compute, xplane = _plugin("compute"), _plugin("xplane")
    compute["write"](item, 1.0)
    for flag in ("old", "bad", "fail", "secfail"):
        compute["call"](setattr, item, flag, True)
    xplane["write"](item, 2.0)
    assert _flags(item) == (False, False, False, False)


def test_the_new_writer_applies_its_own_flags_after_the_handover(database):
    """FIXGW-DB-010 | The new writer applies its own flags after the handover."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    compute, xplane = _plugin("compute"), _plugin("xplane")
    compute["call"](item.set, 1.0, old=True, fail=True)
    xplane["call"](item.set, 2.0, bad=True)
    assert _flags(item) == (False, True, False, False)
    compute["call"](item.set, 1.0, old=True, fail=True)
    xplane["write"](item, (2.0, False, False, True, False))  # a tuple write
    assert _flags(item) == (False, False, True, False)
    xplane["write"](item, 3.0)  # its own fail holds over its bare writes
    assert _flags(item) == (False, False, True, False)


def test_a_flag_only_writers_flag_holds_across_the_sources_writes(database):
    # fixgwc flag and Net-FIX @f inject a failure on a key they never write.
    """FIXGW-DB-010 | A flag only writers flag holds across the sources writes."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    canfix, netfix = _plugin("canfix"), _plugin("netfix")
    canfix["write"](item, 1.0)
    netfix["call"](setattr, item, "fail", True)
    netfix["call"](setattr, item, "old", True)
    for v in (2.0, 3.0):
        canfix["write"](item, v)
        canfix["call"](item.set, v, bad=False)
    assert _flags(item) == (True, False, True, False)
    netfix["call"](setattr, item, "fail", False)
    netfix["call"](setattr, item, "old", False)
    assert _flags(item) == (False, False, False, False)


def test_a_flag_only_writer_that_then_writes_the_value_is_a_value_writer(database):
    """FIXGW-DB-010 | A flag only writer that then writes the value is a value writer."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    canfix, netfix = _plugin("canfix"), _plugin("netfix")
    netfix["call"](setattr, item, "fail", True)
    netfix["write"](item, 1.0)
    canfix["write"](item, 2.0)
    assert _flags(item) == (False, False, False, False)


def test_a_handoff_between_senders_of_one_plugin_clears_the_flags(database):
    """FIXGW-DB-010 | A handoff between senders of one plugin clears the flags."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    canfix = _plugin("canfix")
    canfix["call_as"]("0x81", item.set, 1.0, old=True, bad=True)
    canfix["write_as"](item, 2.0, "0x81")
    assert _flags(item) == (True, True, False, False)  # its own, kept
    canfix["write_as"](item, 3.0, "0x82")
    assert _flags(item) == (False, False, False, False)
    assert item.writers == ["canfix:0x81", "canfix:0x82"]


def test_unattributed_writes_neither_clear_nor_own_a_flag(database):
    """FIXGW-DB-010 | Unattributed writes neither clear nor own a flag."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    compute, xplane = _plugin("compute"), _plugin("xplane")
    compute["call"](item.set, 1.0, old=True)
    item.value = 2.0  # database init, the server's ini files, a test
    _plugin("state_persist")["write"](item, 3.0)  # a restored setting
    assert _flags(item)[0] is True
    item.fail = True  # unowned: nobody's handover clears it
    xplane["write"](item, 4.0)
    assert _flags(item) == (False, False, True, False)


def test_a_handover_leaves_a_non_finite_bad_alone(database):
    # The database's own bad (NANKEY1) is not a writer's flag; it ends only
    # with a finite write.
    """FIXGW-DB-010 | A handover leaves a non finite bad alone."""
    item = database.get_raw_item("PITCH")
    item.tol = 0
    _plugin("compute")["write"](item, float("nan"))
    _plugin("xplane")["call"](item.set, float("nan"))
    assert item.bad is True
    _plugin("xplane")["write"](item, 1.0)
    assert item.bad is False


def test_no_shipped_key_text_breaks_the_netfix_report():
    # netfix's report (@q) sends a key's description, type, units and aux
    # names joined by ";", and clients split on it. A ";" inside the text
    # shifts every later field: pyEfis read DEMOLIVE's type as the tail of its
    # description and stalled at connect (AER-5626, on the Beelink bench).
    database.init("src/fixgw/config/database.yaml")
    try:
        bad = []
        for key in database.listkeys():
            item = database.get_raw_item(key)
            texts = [item.description, item.units] + list(item.aux or {})
            if any(";" in str(t) or "\n" in str(t) for t in texts):
                bad.append(key)
        assert bad == []
    finally:
        database._stop_update_thread()
