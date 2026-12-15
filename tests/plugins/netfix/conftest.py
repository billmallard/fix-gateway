import os
import pytest
import fixgw.plugins.netfix
from collections import namedtuple
import yaml
import socket
from fixgw import cfg
from tests.waiting import wait_until
@pytest.fixture
def db_config():
    return """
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

- key: ALT
  description: Indicated Altitude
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

- key: OILPe
  description: Oil Pressure Engine %e
  type: float
  min: 0.0
  max: 200.0
  units: psi
  initial: 0.0
  tol: 2000
  aux: [Min,Max,lowWarn,highWarn,lowAlarm,highAlarm]

- key: TIMEZ
  description: Zulu Time String
  type: str
  tol: 2000

- key: ACID
  description: Aircraft ID
  type: str

- key: ZZLOADER
  description: MUST always be the last key listed here. It is read by client applications to ensure all db items have been init before proceeding to prevent race conditions.
  type: str
  initial: "Loaded"
"""

# CIFAST: CI runs these tests on parallel pytest-xdist workers, and two workers
# serving on one fixed port collide (OSError 98, Address already in use). Each
# worker gets its own port: 34901 for gw0 or a serial run, 35001 for gw1, and so on.
NETFIX_PORT = 34901 + 100 * int(os.environ.get("PYTEST_XDIST_WORKER", "gw0")[2:])


@pytest.fixture
def netfix_port():
    return NETFIX_PORT


@pytest.fixture
def netfix_config():
    return f"""
type: server
host: 0.0.0.0
port: {NETFIX_PORT}
buffer_size: 1024
timeout: 1.0
"""


def connect_when_listening(port):
    """A client socket connected to the netfix server on port.

    The server thread has no ready flag; its listening socket accepting a
    connect is the readiness signal. Retry while the connect is refused
    (thread not yet at bind/listen)."""

    def _connect():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(1.0)
        try:
            sock.connect(("127.0.0.1", port))
        except ConnectionRefusedError:
            sock.close()
            return None
        return sock

    return wait_until(_connect, message="netfix server listening on port {}".format(port))


@pytest.fixture
def netfix_connect():
    return connect_when_listening


Objects = namedtuple(
    "Objects",
    ["pl", "sock"],
)


@pytest.fixture
def plugin(netfix_config,database):

    nc,nc_meta = cfg.from_yaml(netfix_config,metadata=True)

    pl = fixgw.plugins.netfix.Plugin("netfix", nc, nc_meta)
    pl.start()
    # Grab a client socket as soon as the server thread is listening
    sock = connect_when_listening(NETFIX_PORT)

    yield Objects(
        pl=pl,
        sock=sock
    )
    sock.shutdown(socket.SHUT_RDWR)
    sock.close()
    pl.stop()

