"""The node diagram's graph and its drawing (WEB1b, AER-7816, fix-gateway#445).

graph.build() is pure, so these stand up its inputs: a status document, a
writer registry with two CAN-FIX nodes, two engines and three tanks.  A
profile adds the feed paths and labels; without one there is no feed edge
and the document says why.
"""

import copy
import json
import re
import xml.etree.ElementTree as ET

from fixgw.plugins.aircraft_page import diagram
from fixgw.plugins.aircraft_page import graph

STATUS = {
    "api": 1, "version": "0.9.1",
    "plugins": [
        {"name": "can", "running": True, "writes_as": "canfix", "status": {}},
        {"name": "compute", "running": True, "writes_as": "compute", "status": {}},
        {"name": "netfix", "running": True, "writes_as": "netfix", "status": {}},
        {"name": "xplane", "running": False, "writes_as": "xplane", "status": {}},
    ],
    "load_failures": [{"name": "gpsd", "error": "ImportError: No module named 'gps'"}],
}
WRITERS = {
    "TACH1": ["canfix:0x31"], "CHT11": ["canfix:0x31"], "CHT12": ["canfix:0x31"],
    "TACH2": ["canfix:0x32"],
    "FUELQ1": ["canfix:0x40"], "FUELQ2": ["canfix:0x40"],
    "FUELQT": ["compute"],
    "BARO": ["netfix:10.0.0.7"],
}
COUNTS = {"engines": 2, "cylinders": 2, "tanks": 3}


def values(**overrides):
    out = {k: {"value": 0.0, "units": "", "old": False, "bad": False, "fail": False, "secfail": False}
           for k in graph.instrument_keys(COUNTS)}
    out["TACH1"].update(value=2400.0, units="RPM")
    out["CHT11"].update(value=355.0, units="degF")
    out["CHT12"].update(value=361.0, units="degF", old=True)
    out["FUELQ1"].update(value=18.5, units="gal")
    out["FUELQ2"].update(value=17.25, units="gal", bad=True)
    for k, v in overrides.items():
        out[k].update(v)
    return out


PROFILE = {
    "schema_version": 1,
    "meta": {"engines": 2, "tanks": 3, "fuel": {"schema": 2, "tanks": [
        {"id": "tk_l", "label": "L MAIN", "role": "main", "slot": 1, "feeds": [{"to": "engine", "n": 1}]},
        {"id": "tk_r", "label": "R MAIN", "role": "main", "slot": 2,
         "feeds": [{"to": "engine", "n": 2}, {"to": "engine", "n": 1}]},
        {"id": "tk_c", "label": "CENTER", "role": "transfer", "slot": 3, "feeds": [{"to": "tank", "id": "tk_l"}]},
    ]}},
}


def build(profile=None, reason=None, status=STATUS, writers=WRITERS):
    return graph.build(status, writers, COUNTS, values(), profile, reason)


def ids(g, kind):
    return [n["id"] for n in g["nodes"] if n["kind"] == kind]


def edges(g, kind):
    return {(e["from"], e["to"]) for e in g["edges"] if e["kind"] == kind}


def node(g, id_):
    return next(n for n in g["nodes"] if n["id"] == id_)


def test_the_fixture_has_the_expected_nodes_and_edges():
    g = build(reason="no aircraft profile on this box")
    assert ids(g, "gateway") == ["gateway"]
    assert ids(g, "plugin") == ["plugin:can", "plugin:compute", "plugin:netfix", "plugin:xplane", "plugin:gpsd"]
    assert ids(g, "bus") == ["bus:canfix"]
    assert ids(g, "canfix_node") == ["canfix:0x31", "canfix:0x32", "canfix:0x40"]
    assert ids(g, "engine") == ["engine:1", "engine:2"]
    assert ids(g, "tank") == ["tank:1", "tank:2", "tank:3"]
    assert edges(g, "runs") == {("gateway", "plugin:" + p) for p in ("can", "compute", "netfix", "xplane", "gpsd")}
    assert edges(g, "bus") == {("plugin:can", "bus:canfix")}
    assert edges(g, "member") == {("bus:canfix", "canfix:0x31"), ("bus:canfix", "canfix:0x32"),
                                  ("bus:canfix", "canfix:0x40")}
    # A tank or engine is linked to the node that writes its keys, and to
    # nothing else.
    assert edges(g, "writes") == {("canfix:0x31", "engine:1"), ("canfix:0x32", "engine:2"),
                                  ("canfix:0x40", "tank:1"), ("canfix:0x40", "tank:2")}
    assert edges(g, "feeds") == set()
    # Each node lists its keys: the plugin all its writes, a CAN-FIX node its own.
    assert node(g, "plugin:can")["keys"] == ["CHT11", "CHT12", "FUELQ1", "FUELQ2", "TACH1", "TACH2"]
    assert node(g, "plugin:netfix")["keys"] == ["BARO"]
    assert node(g, "canfix:0x40")["keys"] == ["FUELQ1", "FUELQ2"]
    assert node(g, "bus:canfix")["keys"] == node(g, "plugin:can")["keys"]
    assert node(g, "engine:1")["keys"] == ["TACH1", "CHT11", "CHT12"]
    assert g["notes"] == []
    json.dumps(g, allow_nan=False)


def test_engines_and_tanks_carry_their_live_values_and_flags():
    g = build()
    e1 = node(g, "engine:1")["values"]
    assert [(r["name"], r["value"], r["flags"], r["written"]) for r in e1] == [
        ("RPM", 2400.0, [], True), ("CHT 1", 355.0, [], True), ("CHT 2", 361.0, ["old"], True)]
    t2 = node(g, "tank:2")["values"][0]
    assert (t2["key"], t2["value"], t2["units"], t2["flags"]) == ("FUELQ2", 17.25, "gal", ["bad"])
    # Tank 3 has a key but nothing writes it: present, not written.
    t3 = node(g, "tank:3")["values"][0]
    assert t3["present"] and not t3["written"]


def test_a_failed_plugin_is_marked_failed_and_a_stopped_one_stopped():
    g = build()
    assert node(g, "plugin:gpsd")["state"] == "failed"
    assert node(g, "plugin:gpsd")["error"] == "ImportError: No module named 'gps'"
    assert node(g, "plugin:xplane")["state"] == "stopped"
    assert node(g, "plugin:compute")["state"] == "running"
    svg = diagram.render(g)
    assert "FAILED TO LOAD" in svg and "STOPPED" in svg


def test_without_a_profile_there_is_no_feed_edge_and_the_page_says_so():
    g = build(reason="no aircraft profile on this box")
    assert edges(g, "feeds") == set()
    assert g["fuel"] == {"delivered": False,
                         "note": "Feed paths not delivered: no aircraft profile on this box."}
    assert [node(g, t)["label"] for t in ids(g, "tank")] == ["Tank 1", "Tank 2", "Tank 3"]
    assert "Feed paths not delivered" in diagram.render(g)


def test_a_profile_adds_the_feed_edges_roles_and_labels():
    g = build(PROFILE)
    assert edges(g, "feeds") == {("tank:1", "engine:1"), ("tank:2", "engine:2"), ("tank:2", "engine:1"),
                                 ("tank:3", "tank:1")}
    assert [(node(g, t)["label"], node(g, t)["role"]) for t in ids(g, "tank")] == [
        ("L MAIN", "main"), ("R MAIN", "main"), ("CENTER", "transfer")]
    assert g["fuel"] == {"delivered": True, "note": None}
    assert g["notes"] == []
    # The bare fuel object (the fuel_system.json shape) reads the same.
    assert edges(build(PROFILE["meta"]["fuel"]), "feeds") == edges(g, "feeds")


def test_a_schema_1_profile_reads_its_positional_feeds():
    fuel = [{"role": "main", "feeds": "E1"}, {"role": "main", "feeds": "E2"}, {"role": "tip", "feeds": "T1"}]
    g = build({"meta": {"fuel": fuel}})
    assert edges(g, "feeds") == {("tank:1", "engine:1"), ("tank:2", "engine:2"), ("tank:3", "tank:1")}
    assert node(g, "tank:3")["label"] == "Tank 3" and node(g, "tank:3")["role"] == "tip"


def test_a_profile_edge_with_no_node_here_is_noted_never_drawn():
    p = copy.deepcopy(PROFILE)
    tanks = p["meta"]["fuel"]["tanks"]
    tanks[0]["feeds"] = [{"to": "engine", "n": 3}]
    tanks.append({"id": "tk_x", "label": "TIP", "role": "tip", "slot": 5, "feeds": [{"to": "tank", "id": "tk_l"}]})
    g = build(p)
    assert ("tank:1", "engine:3") not in edges(g, "feeds") and "engine:3" not in ids(g, "engine")
    assert ids(g, "tank") == ["tank:1", "tank:2", "tank:3"]
    assert any("slot 5, past this gateway's 3 tanks" in n for n in g["notes"])
    assert any("tank L MAIN to engine 3" in n for n in g["notes"])


def test_a_profile_without_a_fuel_system_or_feeds_says_so():
    g = build({"schema_version": 1, "meta": {"engines": 2}})
    assert edges(g, "feeds") == set()
    assert g["fuel"]["note"] == "Feed paths not delivered: the aircraft profile has no fuel system."
    g = build({"meta": {"fuel": {"schema": 2, "tanks": [{"id": "a", "label": "LEFT", "slot": 1}]}}})
    assert g["fuel"] == {"delivered": True, "note": "The aircraft profile lists no feed paths."}
    assert node(g, "tank:1")["label"] == "LEFT"
    g = build({"meta": {"fuel": {"schema": 9, "tanks": []}}})
    assert not g["fuel"]["delivered"] and "schema 9" in g["fuel"]["note"]


def test_writes_as_falls_back_to_the_plugin_name():
    status = copy.deepcopy(STATUS)
    for p in status["plugins"]:
        p.pop("writes_as")
    g = build(status=status)
    assert node(g, "plugin:compute")["keys"] == ["FUELQT"]
    # "can" is not the canfix module's name, so without writes_as the bus
    # has no plugin, but still its nodes, and the orphan writer is noted.
    assert edges(g, "bus") == set() and ids(g, "canfix_node") == ["canfix:0x31", "canfix:0x32", "canfix:0x40"]
    assert "canfix wrote keys but no loaded plugin writes as it" in g["notes"]


def test_no_canfix_no_bus():
    status = copy.deepcopy(STATUS)
    status["plugins"] = status["plugins"][1:]
    g = build(status=status, writers={"FUELQT": ["compute"]})
    assert ids(g, "bus") == [] and ids(g, "canfix_node") == []


def test_the_drawing_is_valid_svg_with_a_link_per_box_and_nothing_external():
    for profile in (None, PROFILE):
        g = build(profile, "no aircraft profile on this box")
        svg = diagram.render(g)
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        hrefs = {a.get("href") for a in root.iter(ns + "a")}
        for n in g["nodes"]:
            if n["kind"] != "gateway":
                assert "/keys?node=" + n["id"].replace(":", "%3A") in hrefs, n["id"]
        for needle in ("<script", "src=", "url(", "https:", "@import"):
            assert needle not in svg.lower()
        # Arrowheads are drawn: one per feed edge.
        assert len(list(root.iter(ns + "polygon"))) == len(edges(g, "feeds"))


def test_names_are_escaped_in_the_drawing():
    status = copy.deepcopy(STATUS)
    status["load_failures"] = [{"name": "<b>x</b>", "error": "<script>alert(1)</script>"}]
    p = copy.deepcopy(PROFILE)
    p["meta"]["fuel"]["tanks"][0]["label"] = "L & <R>"
    svg = diagram.render(build(p, status=status))
    ET.fromstring(svg)
    assert "<script" not in svg and "<b>" not in svg and "L &amp; &lt;R&gt;" in svg


def test_flagged_values_are_drawn_red_with_the_flag():
    svg = diagram.render(build())
    # FUELQ2 is BAD: its value and the flag are red.
    assert re.search(r'fill="#a00">17\.2 gal</tspan><tspan font-weight="700" fill="#a00"> BAD', svg)
    assert "CHT flags: OLD" in svg
    # An unwritten tank reads "no data", not its initial value.
    assert "no data" in svg
