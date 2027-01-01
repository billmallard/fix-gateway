"""tools/check_guidance_imports.py (FGC1, AER-8479; doc/flight_guidance.md
3.5): nothing ArduPilot-specific under plugins/guidance/ or in the
interface. Each test plants a file in a copy-shaped tree and runs the check.
"""

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_guidance_imports", ROOT / "tools" / "check_guidance_imports.py")
cgi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cgi)


def tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


CLEAN = '''\
"""Mode logic: requests a heading on ILCMD and reads ILLAT."""
from fixgw import inner_loop


def lateral(bug_mag, magvar, bank):
    return inner_loop.Target("HDG", ((bug_mag + magvar) % 360, bank))


DISC_CAUSE = "AUTO"     # APDISCSRC's cause, not ArduPlane's mode
'''


def test_the_shipped_tree_is_clean():
    assert cgi.check(str(ROOT)) == []
    assert cgi.main([str(ROOT)]) == 0


def test_a_clean_guidance_plugin_passes(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/guidance/__init__.py": CLEAN})
    assert cgi.check(root) == []


@pytest.mark.parametrize("planted, what", [
    ("from pymavlink import mavutil\n", "imports pymavlink"),
    ("import pymavlink.dialects.v20.ardupilotmega as apm\n", "imports pymavlink.dialects.v20.ardupilotmega"),
    ("from fixgw.plugins.mavlink import inner_loop\n", "imports fixgw.plugins.mavlink"),
    ("from fixgw.plugins.mavlink.Mav import Mav\n", "imports fixgw.plugins.mavlink.Mav"),
    ("CMD = 43002  # MAV_CMD_GUIDED_CHANGE_HEADING\n", "names a MAVLink name, MAV_CMD_GUIDED_CHANGE_HEADING"),
    ("# lead the capture like GUIDED does\n", "names an ArduPlane mode, GUIDED"),
    ("FOREIGN = ('FBWA', 'FBWB')\n", "names an ArduPlane mode, FBWA"),
    ("TAU = 5.8  # from TECS_TIME_CONST\n", "names an ArduPilot parameter, TECS_TIME_CONST"),
    ("CHECK = 'SERVO3_FUNCTION'\n", "names an ArduPilot parameter, SERVO3_FUNCTION"),
])
def test_a_planted_name_fails(tmp_path, planted, what):
    root = tree(tmp_path, {"src/fixgw/plugins/guidance/laws.py": CLEAN + planted})
    hits = cgi.check(root)
    assert hits and hits[0][0] == "src/fixgw/plugins/guidance/laws.py"
    assert any(h[2] == what for h in hits), hits
    assert cgi.main([root]) == 1


def test_the_interface_and_the_standin_are_checked_too(tmp_path):
    root = tree(tmp_path, {
        "src/fixgw/inner_loop.py": "import pymavlink\n",
        "tests/standin_inner_loop.py": "# holds like LOITER\n",
    })
    files = {h[0] for h in cgi.check(root)}
    assert files == {"src/fixgw/inner_loop.py", "tests/standin_inner_loop.py"}


def test_the_sitl_sequences_are_checked_and_their_buses_are_not(tmp_path):
    """A sequence flies any inner loop, so it names none; the SITL bus that
    starts ArduPlane may."""
    root = tree(tmp_path, {
        "tests/sitl/inner_loop_sequence.py": "# wait for GUIDED\n",
        "tests/sitl/sitl_bus.py": "from pymavlink import mavutil\n",
    })
    files = {h[0] for h in cgi.check(root)}
    assert files == {"tests/sitl/inner_loop_sequence.py"}
    checked = {os.path.relpath(p, ROOT) for p in cgi.checked_files(str(ROOT))}
    assert "tests/sitl/inner_loop_sequence.py" in checked


def test_a_guidance_config_file_is_read(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/guidance/modes.yaml": "lvl: {mode: STABILIZE}\n"})
    assert cgi.check(root)[0][2] == "names an ArduPlane mode, STABILIZE"


def test_the_mavlink_implementation_is_not_checked():
    """ArduPilot lives behind the interface, in the MAVLink plugin."""
    checked = {os.path.relpath(p, ROOT) for p in cgi.checked_files(str(ROOT))}
    assert "src/fixgw/plugins/mavlink/inner_loop.py" not in checked
    assert "src/fixgw/inner_loop.py" in checked
