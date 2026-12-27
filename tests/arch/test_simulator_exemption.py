"""The simulator exemption is tied to the register (ATTKEYS1;
doc/flight_guidance.md 9.11, accepted by Bill 2026-12-26).

An inner loop that declares itself a simulator's (``SIMULATOR = True``) has
the guidance computer's "Monitor not independent" refusal waived on a
monitored key that its own plugin alone writes (``Guidance._independence``).
The run time reads the class attribute, never ``writers.yaml``: the register
must not become run-time config, where a bench edit would grant the waiver.
So the tie is this check, in CI. Every class that sets ``SIMULATOR = True``:

- lives in a plugin (``src/fixgw/plugins/<name>/``);
- whose plugin the register lists as a ``sim:`` writer, and in no
  ``writers:`` list, so it writes no key on an aircraft;
- whose package opens no serial, CAN or MAVLink output: it imports none of
  ``serial``, ``can``, ``pymavlink``, or the ``mavlink`` or ``canfix``
  plugins.
"""

import ast
from pathlib import Path

import yaml

SRC = Path("src/fixgw")
REGISTER = SRC / "database" / "writers.yaml"
OUTPUTS = ("serial", "can", "pymavlink", "fixgw.plugins.mavlink", "fixgw.plugins.canfix")


def simulator_classes(src):
    """(path, class name) for each class whose body sets SIMULATOR = True."""
    found = []
    for path in sorted(Path(src).rglob("*.py")):
        tree = ast.parse(path.read_text(), str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if (isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
                        and stmt.value.value is True
                        and any(isinstance(t, ast.Name) and t.id == "SIMULATOR"
                                for t in stmt.targets)):
                    found.append((path, node.name))
    return found


def imports(package):
    """Every module a package's files import, by its full name."""
    names = set()
    for path in sorted(Path(package).rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module)
                names |= {"%s.%s" % (node.module, a.name) for a in node.names}
    return names


def check(src, register):
    """The failures, as lines; [] when every simulator class is tied down."""
    fails = []
    src = Path(src)
    writers = {w for row in register.values() for w in (row.get("writers") or [])}
    sims = {w for row in register.values() for w in (row.get("sim") or [])}
    for path, name in simulator_classes(src):
        where = "%s %s" % (path.as_posix(), name)
        rel = path.relative_to(src).parts
        if len(rel) < 3 or rel[0] != "plugins":
            fails.append("%s: SIMULATOR = True outside a plugin" % where)
            continue
        plugin = rel[1]
        if plugin in writers:
            fails.append("%s: %s is a writers: writer in writers.yaml, not a simulator's"
                         % (where, plugin))
        if plugin not in sims:
            fails.append("%s: %s is no sim: writer in writers.yaml" % (where, plugin))
        bad = sorted(m for m in imports(src / "plugins" / plugin)
                     if any(m == o or m.startswith(o + ".") for o in OUTPUTS))
        if bad:
            fails.append("%s: %s opens an output a simulator does not: %s"
                         % (where, plugin, ", ".join(bad)))
    return fails


def test_every_simulator_class_is_a_sim_writer_with_no_aircraft_output():
    register = yaml.safe_load(REGISTER.read_text())
    assert simulator_classes(SRC), "no SIMULATOR class found: the scan is broken"
    assert check(SRC, register) == []


def tree(tmp_path, plugin, body, extra=""):
    pkg = tmp_path / "fixgw" / "plugins" / plugin
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(extra)
    (pkg / "inner.py").write_text(body)
    return tmp_path / "fixgw"


SIM = "class Inner:\n    SIMULATOR = True\n"


def test_a_simulator_class_in_a_sim_writer_passes(tmp_path):
    src = tree(tmp_path, "xsim", SIM)
    assert check(src, {"ROLL": {"writers": ["ahrs"], "sim": ["xsim"]}}) == []


def test_the_exemption_is_refused_to_a_writers_writer(tmp_path):
    """A plugin that writes a key on an aircraft cannot declare itself a
    simulator: the waiver would reach real sensors."""
    src = tree(tmp_path, "ahrs", SIM)
    fails = check(src, {"ROLL": {"writers": ["ahrs"]}, "PITCH": {"sim": ["ahrs"]}})
    assert fails == ["%s/plugins/ahrs/inner.py Inner: ahrs is a writers: writer in "
                     "writers.yaml, not a simulator's" % src.as_posix()]


def test_the_exemption_is_refused_to_a_plugin_that_is_no_sim_writer(tmp_path):
    src = tree(tmp_path, "box", SIM)
    assert check(src, {"ROLL": {"writers": ["ahrs"]}}) == [
        "%s/plugins/box/inner.py Inner: box is no sim: writer in writers.yaml" % src.as_posix()]


def test_the_exemption_is_refused_to_a_plugin_with_a_serial_can_or_mavlink_output(tmp_path):
    for i, line in enumerate(("import serial\n", "from can import Bus\n",
                              "from pymavlink import mavutil\n",
                              "from fixgw.plugins.mavlink import Mav\n")):
        src = tree(tmp_path / str(i), "xsim", SIM, extra=line)
        fails = check(src, {"ROLL": {"sim": ["xsim"]}})
        assert len(fails) == 1 and "opens an output a simulator does not" in fails[0], line


def test_a_simulator_class_outside_a_plugin_fails(tmp_path):
    src = tmp_path / "fixgw"
    src.mkdir()
    (src / "inner_loop.py").write_text(SIM)
    assert check(src, {}) == ["%s/inner_loop.py Inner: SIMULATOR = True outside a plugin"
                              % src.as_posix()]
