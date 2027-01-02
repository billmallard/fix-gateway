# ARCHG1 (AER-6350): the architecture ratchet.  Every FIX key a module writes is
# declared in src/fixgw/database/writers.yaml; no key gains a second live writer
# unless it is on tests/arch/key_writers_baseline.yaml, which only shrinks; and
# no new class takes a route-concept name (tests/arch/concept_names.yaml).
# tools/check_key_writers.py is the scanner; doc/key_writers.md says how to
# declare a writer.  Static: nothing under plugins/ is imported.

import os
import sys
import textwrap

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_key_writers as ckw  # noqa: E402


@pytest.fixture(scope="module")
def catalog():
    return ckw.load_catalog(ROOT)


@pytest.fixture(scope="module")
def checks(catalog):
    return ckw.run_checks(ROOT, catalog)


def report(fails):
    return "\n" + "\n".join(fails)


def test_every_write_is_declared_in_writers_yaml(checks):
    register_fails = checks[0]
    assert not register_fails, report(register_fails)


def test_no_new_multi_writer_key_and_the_baseline_only_shrinks(checks):
    baseline_fails = checks[1]
    assert not baseline_fails, report(baseline_fails)


def test_no_new_class_takes_a_route_concept_name(checks):
    concept_fails = checks[2]
    assert not concept_fails, report(concept_fails)


def test_every_source_key_writer_declares_datum_quality_and_on_loss(checks):
    column_fails = checks[3]
    assert not column_fails, report(column_fails)


def test_no_key_gains_a_second_datum_and_the_datum_baseline_only_shrinks(checks):
    datum_fails = checks[4]
    assert not datum_fails, report(datum_fails)


def test_the_pilot_settings_are_marked_and_their_devices_declare_an_echo(checks):
    setting_fails = checks[5]
    assert not setting_fails, report(setting_fails)


def test_every_declared_reader_reads_the_key_and_declares_its_cells(checks):
    reader_fails = checks[6]
    assert not reader_fails, report(reader_fails)


def test_the_position_group_is_one_select_over_one_writer_per_slot():
    """SRC5a (fix-gateway#313; roadmap 9.1, "Source selection for position")
    retires test_talt_has_the_position_writers, the condition on TALT's place
    on the baseline: LAT, LONG, TALT, GS, TRACK and the GPS_* qualifiers now
    have one writer, compute's position select, and all of them share its one
    selector, so a fix's position, height, speed and track come from one
    receiver. Each source writes its own slot."""
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from fixgw import position
    assert ckw.POSITION_GROUP == position.GROUP and ckw.POSITION_SLOTS == position.SLOTS
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    base = ckw.load_yaml(ROOT, ckw.BASELINE)
    for key in position.GROUP:
        e = reg[key]
        assert ckw.live_writers(e) == {"compute"} and not e.get("sim"), (key, e)
        assert e["selector"] == {"module": "compute", "by": position.SELECTOR,
                                 "sources": [position.slot_key(n, key) for n in (1, 2, 3)]}, key
        assert key not in base, key
    for n in range(1, position.SLOTS + 1):
        for key in position.GROUP:
            e = reg[position.slot_key(n, key)]
            assert e.get("kind") == "slot" and ckw.granted_slot(position.slot_key(n, key), e), (n, key)
        # A slot's height comes with its position (Bill, card 82b0b10b on
        # AER-6458), from the same writers, the sims too.
        for field in ("writers", "sim"):
            got = {k: set(reg[position.slot_key(n, k)].get(field, [])) for k in ("TALT", "LAT", "LONG")}
            assert got["TALT"] == got["LAT"] == got["LONG"], (n, field, got)


def test_a_slot_key_takes_only_the_granted_position_sources():
    reg = {"GPS1LAT": {"units": "deg", "kind": "slot", "writers": ["gpsd", "mavlink"]}}
    assert ckw.check_settings(reg) == []
    assert ckw.check_baseline(reg, {}) == []
    reg["GPS1LAT"]["writers"].append("aaa")
    assert ckw.check_settings(reg) == [
        "GPS1LAT: aaa writes a position slot that grants only avionicsduino, gpsd, mavlink, "
        "navigator_adapter, stratux; "
        "a new source needs its own ruling, then a change to SLOT_WRITERS in "
        "tools/check_key_writers.py"]
    assert ckw.check_baseline(reg, {})[0].startswith("GPS1LAT: 3 live writers")
    reg = {"GPS1LAT": {"units": "deg", "writers": ["gpsd", "mavlink"]}}
    assert ckw.check_baseline(reg, {}) == [
        "GPS1LAT: 2 live writers (gpsd, mavlink), and it is not on the baseline; it is a "
        "position slot key, written by the one source the config puts on the slot "
        "(fixgw.position.claim_slot); mark it `kind: slot` in writers.yaml.  SLOT_WRITERS "
        "grants only avionicsduino, gpsd, mavlink, navigator_adapter, stratux, and another "
        "source needs its own ruling"]
    reg = {"LAT": {"units": "deg", "kind": "slot", "writers": ["gpsd", "mavlink"]}}
    assert ckw.check_settings(reg)[0].startswith(
        "LAT: writers.yaml marks it `kind: slot`, and only the position slot keys")


def test_the_declaration_records_what_arch2_found():
    # SRC4 seeds the columns from ARCH2 section 3.1, wrong parts included.
    # These are the findings a consumer would otherwise rebuild for itself.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)

    def tok(key, col, m):
        return ckw.parse_cell(reg[key][col][m])[0]

    # GALT1/TALTSRC1 (AER-6458): the MSL writers moved to TALT, so the
    # ellipsoid key holds one datum.
    # Each source declares in its position slot (SRC5a); stratux's 0x0B is
    # ellipsoid height (STXPOS1). The sims add the geoid to their MSL
    # height (VNAV4).
    assert {m: tok("GPS1ELLIPSOID_ALT", "datum", m)[0] for m in reg["GPS1ELLIPSOID_ALT"]["datum"]} \
        == {"mavlink": "ellipsoid", "stratux": "ellipsoid", "demo": "ellipsoid", "fgfs": "ellipsoid",
            "xplane": "ellipsoid"}
    # Which position sources say how good the fix is: the AER-4217 question.
    has_acc = {m for m in reg["GPS1LAT"]["quality"]
               if "GPS1ACCURACY_HORIZ" in tok("GPS1LAT", "quality", m)}
    assert has_acc == {"gpsd", "mavlink", "demo", "stratux"}
    assert tok("IAS", "on_loss", "rpi_virtualwire") == ["holds_last"]
    # ARCH2's mavlink "writes_zero" went with SRC3; the cell said so until
    # ATTSRC2 (fix-gateway#724).
    assert tok("PITCH", "on_loss", "mavlink") == ["silence"]
    assert tok("ALT", "on_loss", "onspeed") == ["fail"]
    assert tok("ALT", "quality", "canfix") == ["passthrough"]


def test_a_second_datum_on_alt_fails_the_real_register():
    # The definition of done's throwaway commit, in a test: one ALT writer
    # declares another datum, or a clean key gains a second one.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    base = ckw.load_yaml(ROOT, ckw.DATUM_BASELINE)
    assert ckw.check_datum_baseline(reg, base) == []
    reg["ALT"]["datum"]["canfix"] = "pressure: a mutant"
    assert ckw.check_datum_baseline(reg, base) == [
        "ALT: canfix now declares `pressure`, and the datum baseline has `indicated`"]
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    # A slot counts under its canonical key (SRC5a).
    reg["GPS2LAT"]["datum"]["gpsd"] = "msl: a mutant"
    fails = ckw.check_datum_baseline(reg, base)
    assert len(fails) == 1 and fails[0].startswith(
        "LAT: its writers declare more than one datum (")


def test_the_scan_sees_the_known_writers(catalog):
    # The ratchet proves nothing if the scan goes blind: these are ARCH0's
    # known answers, one per detection path.
    writes = ckw.scan_writes(ROOT, catalog)
    seen = {(w["key"], w["module"]) for w in writes}
    assert ("ALT", "mavlink") in seen                # db_write literal
    assert ("ALT", "canfix") in seen                 # canfix map.yaml inputs
    assert ("CHT16", "canfix") in seen               # canfix `index: c` input
    assert ("CDI", "compute") in seen                # compute.yaml output
    assert ("WPLAT", "flightplan") in seen           # _setval wrapper
    assert ("QVOTE1", "canfix") in seen              # f-string QVOTE{}
    assert ("APLAT", "xplane") in seen               # _write wrapper, sim
    assert ("GPS1TALT", "navigator_adapter") in seen  # fix_map %-format slot key
    assert ("GPS1TALT", "xplane") in seen            # xplane.yaml datarefs, sim
    # Writers that loop over a key table (SRC4, AER-6455).
    assert ("ALT", "onspeed") in seen                # OUTPUT_GROUPS
    assert ("ALT", "demo") in seen                   # SOURCE_KEYS
    assert ("OILT1", "demo") in seen                 # ENGINE_KEYS
    assert ("ALT", "xplane") in seen                 # xplane.yaml recv row
    assert ("EXTCRS", "xplane") in seen              # xplane.yaml datarefs
    assert ("ALT", "fgfs") in seen                   # fix_fgfs.xml <output>
    # Names built at run time, and the rows demo streams (FPA6, AER-6518).
    assert ("FPLIMP100ID", "fpl_exchange") in seen   # "FPLIMP%dID" % i
    assert ("FPLSEQ", "demo") in seen                # loop over literal pairs
    assert ("FPL1LAT", "demo") in seen               # fplroute row, f-string FPL{i}{field}
    assert ("FPLS1KIND", "demo") in seen
    assert ("FPLCMD", "demo") in seen                # generator row["FPLCMD"]
    assert ("FPLFRLAT", "demo") not in seen          # an engine output: {i} is a counter
    # The writes the scan missed until BRF37 (fix-gateway#454).
    assert ("APENG", "guidance") in seen             # w = self.parent.db_write; w("APENG")
    assert ("NAV1SUPP", "sdr_vor") in seen           # self.keys["supp"], f"NAV{n}SUPP"
    assert ("NAV2FREQ", "sdr_vor") in seen           # db_get_item(self.keys["freq"]).set()
    assert ("FUELF2", "shadin") in seen              # the second engine's keys
    assert ("DEMOLIVE", "demo") in seen              # get_raw_item(LIVE_KEY).set()
    selectors = ckw.scan_selectors(ROOT)
    assert selectors["CDI"]["by"] == "NAVSRC"
    assert selectors["BRG1"]["sources"] == ["VOR1BRG", "VOR2BRG", "GPSBRG", "GPSBRG", "ADF1BRG"]


# ---- the rules, on a small tree ------------------------------------------
CAT = {k: {"key": k, "units": "ft", "type": "float", "description": d} for k, d in [
    ("ALT", "Indicated Altitude"), ("VS", "Vertical speed"), ("HEAD", "Heading"),
    ("NAVSRC", "Nav source"), ("NAV1CDI", "Nav 1 CDI"), ("GPSCDI", "GPS CDI"),
    ("CDI", "CDI"), ("BARO", "Altimeter setting")]}


def tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return str(tmp_path)


def plugin(key, wrapper=False):
    if wrapper:
        return """
            KEY = "%s"
            def _put(parent, key, v):
                parent.db_write(key, v)
            def run(parent):
                _put(parent, KEY, 1)
        """ % key
    return 'def run(parent):\n    parent.db_write("%s", 1)\n' % key


def rules(root, register, baseline, selectors=None):
    writes = ckw.scan_writes(root, CAT)
    sel = ckw.scan_selectors(root) if selectors is None else selectors
    return ckw.check_register(CAT, writes, sel, register) + ckw.check_baseline(register, baseline)


def test_an_undeclared_write_fails_and_names_the_fix(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS")})
    fails = rules(root, {}, {})
    assert len(fails) == 1
    assert "VS: aaa writes it (src/fixgw/plugins/aaa/__init__.py:2)" in fails[0]
    assert "declare it in src/fixgw/database/writers.yaml and add the roadmap 9.1 block" in fails[0]


AVD_MAP = "src/fixgw/config/avionicsduino/probe.yaml"


def test_an_avionicsduino_mapfile_mapping_lat_fails(tmp_path, catalog):
    # AVDPOS1 (fix-gateway#687): the scan reads AvionicsDuino mapfiles.  A row
    # naming LAT is a second writer beside the position select; before the
    # scan read them, this reported nothing.
    root = tree(tmp_path, {AVD_MAP: "inputs:\n  - { canid: 36, field: lat_deg, fixid: LAT }\n"})
    writes = ckw.scan_writes(root, catalog)
    assert [(w["key"], w["module"], w["line"]) for w in writes] == [("LAT", "avionicsduino", 2)]
    register = {"LAT": {"units": "deg", "writers": ["compute"]}}
    fails = ckw.check_register(catalog, writes, {}, register)
    assert [f for f in fails if f.startswith("LAT: avionicsduino writes it (%s:2)" % AVD_MAP)]


def test_an_avionicsduino_position_row_writes_every_slot(tmp_path, catalog):
    # `position: LAT` lands on the slot the connection names, so the scan
    # counts it as a write of each slot's key.
    root = tree(tmp_path, {AVD_MAP: "inputs:\n  - { canid: 36, field: lat_deg, position: LAT }\n"
                                    "  - { canid: 20, field: roll_rad, fixid: ROLL }\n"})
    keys = sorted(w["key"] for w in ckw.scan_writes(root, catalog))
    assert keys == ["GPS1LAT", "GPS2LAT", "GPS3LAT", "ROLL"]


def test_the_scan_reads_the_shipped_avionicsduino_mapfile(catalog):
    writes = [w for w in ckw.scan_writes(ROOT, catalog) if w["module"] == "avionicsduino"]
    keys = {w["key"] for w in writes}
    assert {"ROLL", "HEAD", "GPS1LAT", "GPS3TRACK"} <= keys
    assert not keys & {"LAT", "LONG", "GS", "TRACK", "GPS_SATS_VISIBLE"}


def test_a_wrapper_and_a_module_constant_are_writes(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS", wrapper=True)})
    assert [(w["key"], w["module"], w["how"]) for w in ckw.scan_writes(root, CAT)] == \
        [("VS", "aaa", "_put(constant)")]


def test_a_write_through_a_name_bound_to_the_write_is_a_write(tmp_path):
    # mavlink's autopilot wrote APENG through `w = self.parent.db_write`, and
    # the scan, which matched write calls by name, did not see it (BRF37).
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        class Ap:
            def publish(self):
                w = self.parent.db_write
                w("VS", 1)
            def _put(self, key, v):
                self.parent.db_write(key, v)
            def other(self):
                put = self._put
                put("HEAD", 2)
    """})
    assert sorted((w["key"], w["line"], w["how"]) for w in ckw.scan_writes(root, CAT)) == \
        [("HEAD", 10, "put(literal)"), ("VS", 5, "w(literal)")]
    fails = rules(root, {}, {})
    assert [f.split(";")[0] for f in fails] == [
        "HEAD: aaa writes it (src/fixgw/plugins/aaa/__init__.py:10) and writers.yaml does not "
        "list aaa under `writers`",
        "VS: aaa writes it (src/fixgw/plugins/aaa/__init__.py:5) and writers.yaml does not "
        "list aaa under `writers`"]


def test_a_key_name_built_into_a_dict_is_a_write(tmp_path):
    # sdr_vor builds its slot's names once, `self.keys = {"cdi":
    # f"NAV{n}CDI"}`, and writes `self.keys[word]` directly or through a
    # wrapper; the scan saw none of them, so NAV1SUPP had readers and no
    # writer (BRF37).  A word the map does not hold names no key.
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        class Slot:
            def __init__(self, n):
                self.keys = {"cdi": f"NAV{n}CDI", "head": "HEAD", "src": "NAVSRC"}
            def _set(self, word, v):
                self.db_get_item(self.keys[word]).set(v)
            def publish(self):
                self._set("cdi", 0.5)
                self.db_get_item(self.keys["head"]).set(90)
                self._set("nothing", 1)
                self.db_read(self.keys["src"])
    """})
    assert sorted((w["key"], w["line"], w["how"]) for w in ckw.scan_writes(root, CAT)) == [
        ("HEAD", 9, "db_get_item(self.keys['head'] literal).set()"),
        ("NAV1CDI", 8, "_set(self.keys['cdi'] f-string NAV{}CDI)")]
    fails = rules(root, {}, {})
    assert [f.split(" (")[0] for f in fails] == ["HEAD: aaa writes it", "NAV1CDI: aaa writes it"]


def test_the_scan_reads_the_database_with_two_engines(catalog):
    # shadin writes FUELF2 when the database has it; with one engine
    # configured it was outside the catalog, and the scan skipped the write.
    assert ckw.CATALOG_VARS == {"e": 2}
    assert {"FUELF1", "FUELF2", "CHT21", "CHT26"} <= set(catalog)
    assert "FUELF3" not in catalog


def test_a_key_table_is_read_as_the_plugin_s_writes(tmp_path):
    # demo, onspeed, xplane and fgfs write in a loop over a table; the scan
    # reads the table.  A key the sim sends the other way is not a write.
    root = tree(tmp_path, {
        "src/fixgw/plugins/aaa/__init__.py":
            'OUTPUT_GROUPS = (("air", ("VS",)), ("alt", ("ALT",)))\n'
            'OTHER = ("HEAD",)\n',
        "src/fixgw/config/connections/xplane.yaml": """
            xplane:
                recv:
                    3: [_, ALT, _]
                datarefs:
                    VS: sim/vvi
                dataref_writes:
                    BARO: sim/baro
        """,
        "src/fixgw/config/connections/fgfs/fix_fgfs.xml": """
            <PropertyList><generic>
              <output><chunk><name>HEAD: Heading</name></chunk></output>
              <input><chunk><name>BARO: setting</name></chunk></input>
            </generic></PropertyList>
        """})
    assert sorted((w["key"], w["module"], w["how"]) for w in ckw.scan_writes(root, CAT)) == [
        ("ALT", "aaa", "table OUTPUT_GROUPS"), ("ALT", "xplane", "yaml:recv"),
        ("HEAD", "fgfs", "xml:output"), ("VS", "aaa", "table OUTPUT_GROUPS"),
        ("VS", "xplane", "yaml:datarefs")]


CAT_FPL = {k: {"key": k, "units": "", "type": t, "description": d} for k, t, d in
           [("FPL%d%s" % (i, f), t, d) for i in (1, 2, 10)
            for f, t, d in (("ID", "str", "Slot ident"), ("LAT", "float", "Slot latitude"),
                            ("ALT", "str", "Slot altitude constraint"))]
           + [("FPLFRLAT", "float", "FROM point latitude"), ("FPLSEQ", "int", "Commit counter"),
              ("FPLNAME", "str", "Route name")]}


def scanned(root, cat=CAT_FPL):
    return sorted({(w["key"], w["how"]) for w in ckw.scan_writes(root, cat)})


def test_a_percent_formatted_key_name_is_a_write(tmp_path):
    # fpl_exchange writes its 400 point keys as "FPLIMP%dID" % i, and the
    # scan saw none of them (FPA6).
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        def run(parent, points):
            for i, p in enumerate(points, start=1):
                parent.write("FPL%dID" % i, p)
            parent.write("FPL%dLAT" % (2,), 0.0)
            parent.write("FPL%sALT" % "10", "")
    """})
    hows = {h for _, h in scanned(root)}
    assert hows == {"write(%-format FPL{n}ID)", "write(%-format FPL{n}LAT)",
                    "write(%-format FPL{}ALT)"}
    keys = {k for k, _ in scanned(root)}
    assert keys == {"FPL1ID", "FPL2ID", "FPL10ID", "FPL1LAT", "FPL2LAT", "FPL10LAT",
                    "FPL1ALT", "FPL2ALT", "FPL10ALT"}


def test_format_and_loop_names_resolve_and_a_counter_is_digits(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        def run(parent, slots):
            parent.write("FPL{}ID".format(1), "")
            parent.write("FPL{n}ALT".format(n=2), "")
            for key, value in (("FPLSEQ", 1), ("FPLNAME", "")):
                parent.write(key, value)
            for i, slot in enumerate(slots, start=1):
                for field in ("LAT",):
                    parent.write(f"FPL{i}{field}", slot)
    """})
    keys = {k for k, _ in scanned(root)}
    # {i} counts slots, so FPLFRLAT (an engine output) is not one of them.
    assert keys == {"FPL1ID", "FPL2ID", "FPL10ID", "FPL1ALT", "FPL2ALT", "FPL10ALT",
                    "FPLSEQ", "FPLNAME", "FPL1LAT", "FPL2LAT", "FPL10LAT"}


def test_demo_writes_the_rows_it_streams(tmp_path):
    root = tree(tmp_path, {"src/fixgw/sim/fplroute.py": """
        def route_block_writes(slots, name, seq):
            writes = []
            for i, slot in enumerate(slots, start=1):
                for field in ("ID", "LAT"):
                    writes.append((f"FPL{i}{field}", slot[field]))
            writes += [("FPLNAME", name), ("FPLSEQ", seq)]
            return writes
    """, "src/fixgw/sim/generator.py": """
        def rows(route):
            row = {}
            row["REFLAT"] = 0.0
            row["FPLSEQ"] = 1
            return row
    """})
    cat = dict(CAT_FPL, REFLAT={"key": "REFLAT", "units": "", "type": "float", "description": ""})
    w = ckw.scan_writes(root, cat)
    assert {(x["key"], x["module"], x["category"]) for x in w} == \
        {(k, "demo", "sim") for k in ("FPL1ID", "FPL2ID", "FPL10ID", "FPL1LAT", "FPL2LAT",
                                      "FPL10LAT", "FPLNAME", "FPLSEQ")}


def test_row_streams_names_what_demo_streams():
    # ROW_STREAMS is a declaration the scan trusts: demo streams the sim
    # generator's rows through live.stream, all but the REF* keys.
    src = ckw.read(os.path.join(ROOT, "src/fixgw/plugins/demo/__init__.py"))
    assert "live.stream(_Run(renumber(rows" in src
    assert "k.startswith(REF_PREFIX)" in src and 'REF_PREFIX = "%s"' % ckw.ROW_SKIP in src
    gen = ckw.read(os.path.join(ROOT, "src/fixgw/sim/generator.py"))
    assert "fplroute.route_block_writes(" in gen
    for rel in ckw.ROW_STREAMS["demo"]:
        assert os.path.exists(os.path.join(ROOT, rel)), rel


def test_the_restore_republish_relays_only_the_route_block(tmp_path):
    # The engine's restore writes back the editor's last commit: its
    # route-block writes are a relay.  Anything else it writes, and the same
    # keys written from any other function, stay the engine's own writes.
    root = tree(tmp_path, {"src/fixgw/plugins/flightplan/__init__.py": """
        class Plugin:
            def _republish_route(self):
                self.parent.db_write("FPL1ID", "")
                self.parent.db_write("FPLSEQ", 1)
                self.parent.db_write("FPLLDSEQ", 1)
                self.parent.db_write("FPLFRLAT", 0.0)

            def _load(self):
                self.parent.db_write("FPLSEQ", 2)
    """})
    cat = dict(CAT_FPL, FPLLDSEQ={"key": "FPLLDSEQ", "units": "", "type": "int",
                                  "description": "Loaded commit"})
    got = sorted((w["key"], w["line"], w["category"]) for w in ckw.scan_writes(root, cat))
    assert got == [("FPL1ID", 4, "relay"), ("FPLFRLAT", 7, "compute"), ("FPLLDSEQ", 6, "compute"),
                   ("FPLSEQ", 5, "relay"), ("FPLSEQ", 10, "compute")]


def test_relay_sites_names_the_restore_republish(catalog):
    # RELAY_SITES is a declaration the scan trusts: the function exists, it
    # ignores its own FPLSEQ while it runs, and on the real tree no relay
    # write from flightplan comes from anywhere else or names a key outside
    # the route block.
    (rel, fn), = ckw.RELAY_SITES
    src = ckw.read(os.path.join(ROOT, rel))
    assert "def %s(self):" % fn in src
    # The guard sits under the restore lock (BRF46).
    assert ("with self._restore_lock:\n            if self._restoring:\n                return\n"
            "            self._load_route_from_db()") in src
    w = [x for x in ckw.scan_writes(ROOT, catalog) if x["module"] == "flightplan"]
    relayed = {x["key"] for x in w if x["category"] == "relay"}
    assert {x["file"] for x in w if x["category"] == "relay"} == {rel}
    assert relayed and all(ckw.ROUTE_BLOCK.fullmatch(k) for k in relayed)
    assert {"FPL1ID", "FPL100TURN", "FPLS100LAST", "FPLCOUNT", "FPLSEQ"} <= relayed
    assert "FPLLDSEQ" not in relayed and "FPL1TA" not in relayed


def test_a_datum_on_a_text_key_fails(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py":
                           'def run(parent):\n    parent.write("FPL1ALT", "")\n'})
    writes = ckw.scan_writes(root, CAT_FPL)
    reg = {"FPL1ALT": {"units": "", "datum": "geodetic degrees", "writers": ["aaa"]}}
    assert ckw.check_register(CAT_FPL, writes, {}, reg) == [
        "FPL1ALT: writers.yaml gives a datum for a str key; a datum describes an altitude or "
        "position number, so remove it"]
    # --generate drops it.
    assert "datum" not in ckw.build_register(CAT_FPL, writes, {}, reg)["FPL1ALT"]


def test_the_register_records_the_flight_plan_writers():
    # FPA6 (AER-6518): ARCH1 section 2.3 finding 6, on the real register.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    imp = [k for k in reg if k.startswith("FPLIMP") and k[6:7].isdigit()]
    assert len(imp) == 400 and all(reg[k]["writers"] == ["fpl_exchange"] for k in imp)
    assert reg["FPLIMP1LAT"]["datum"]["fpl_exchange"].startswith("wgs84:")
    for i in range(1, 101):
        for f in ("ALT", "PT"):
            assert "datum" not in reg["FPL%d%s" % (i, f)]
    for k in ("FPL1ID", "FPL100TURN", "FPLS1KIND", "FPLCOUNT", "FPLSEQ"):
        assert reg[k]["pyefis"] == ["pyefis/flightplan"] and reg[k]["sim"] == ["demo"], k
        # The engine's restore passes the editor's commit back on: a relay.
        assert reg[k]["relay"] == ["flightplan"] and "writers" not in reg[k], k
    assert reg["FPLLDSEQ"]["writers"] == ["flightplan"]
    # The HSI sends its own FPLCMD (OBS, through _fix_item; OUT1 found it).
    assert reg["FPLCMD"]["pyefis"] == ["pyefis/flightplan", "pyefis/instruments/hsi"]
    # X-Plane's crossfill moves our engine to X-Plane's leg with GPSSRC 1 (FPLX5).
    assert reg["FPLCMD"]["sim"] == ["demo", "xplane"]
    for k in ("DTOID", "DTOLAT", "DTOLON", "DTOTYPE"):
        assert reg[k]["pyefis"] == ["pyefis/flightplan"], k
    assert reg["BRG1SRC"]["pyefis"] == ["pyefis/instruments/hsi"]
    # The pyEfis editor answers a pending import (EFB4b, AER-6706); the
    # plugin only reads it.
    assert reg["FPLIMPDONE"] == {"units": "", "pyefis": ["pyefis/flightplan"],
                                 "readers": {"fpl_exchange": "optional: the pilot's answer to an upload"}}
    # A pasted route string (RTE2, AER-6956): the same split.
    assert reg["FPLRTEDONE"] == {"units": "", "pyefis": ["pyefis/flightplan"],
                                 "readers": {"fpl_exchange": "optional: the pilot's answer to a route string"}}
    assert reg["FPLRTE"]["writers"] == reg["FPLRTESEQ"]["writers"] == ["fpl_exchange"]


def test_a_second_live_writer_fails_even_when_declared(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS"),
                           "src/fixgw/plugins/bbb/__init__.py": plugin("VS")})
    register = {"VS": {"units": "ft", "writers": ["aaa", "bbb"]}}
    fails = rules(root, register, {})
    assert len(fails) == 1
    assert fails[0].startswith("VS: 2 live writers (aaa, bbb), and it is not on the baseline")
    assert "add a selector" in fails[0]


def test_a_pyefis_writer_counts_as_a_live_writer(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("BARO")})
    register = {"BARO": {"units": "inHg", "writers": ["aaa"],
                         "pyefis": ["pyefis/instruments/altimeter"]}}
    assert "not on the baseline" in rules(root, register, {})[0]
    assert rules(root, register, {"BARO": ["aaa", "pyefis"]}) == []


def test_a_sim_writer_is_declared_but_is_not_a_second_writer(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS"),
                           "src/fixgw/plugins/xplane/__init__.py": plugin("VS")})
    assert rules(root, {"VS": {"units": "ft", "writers": ["aaa"]}}, {})[0].startswith(
        "VS: xplane writes it")
    assert rules(root, {"VS": {"units": "ft", "writers": ["aaa"], "sim": ["xplane"]}}, {}) == []


def test_a_baseline_key_cannot_gain_a_writer(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/%s/__init__.py" % m: plugin("HEAD") for m in "abc"})
    register = {"HEAD": {"units": "deg", "writers": ["a", "b", "c"]}}
    fails = rules(root, register, {"HEAD": ["a", "b"]})
    assert len(fails) == 1
    assert fails[0].startswith("HEAD: gained live writer(s) c; the baseline allows only a, b")


def test_the_baseline_only_shrinks(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/a/__init__.py": plugin("HEAD"),
                           "src/fixgw/plugins/b/__init__.py": plugin("HEAD")})
    register = {"HEAD": {"units": "deg", "writers": ["a", "b"]}}
    assert rules(root, register, {"HEAD": ["a", "b", "c"]}) == \
        ["HEAD: lost writer(s) c; remove them from its baseline entry"]
    os.remove(os.path.join(root, "src/fixgw/plugins/b/__init__.py"))
    fails = rules(root, {"HEAD": {"units": "deg", "writers": ["a"]}}, {"HEAD": ["a", "b"]})
    assert fails == ["HEAD: now has 1 live writer(s) and is still on the baseline; remove "
                     "it from tests/arch/key_writers_baseline.yaml"]


def test_a_writer_that_stopped_writing_must_leave_the_register(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS")})
    fails = rules(root, {"VS": {"units": "ft", "writers": ["aaa", "gone"]}}, {"VS": ["aaa", "gone"]})
    assert fails == ["VS: writers.yaml lists gone under `writers`, and the scan finds no "
                     "write from it; remove it from writers.yaml"]


# ---- writers by class (ARCHG3b, AER-6683) ----------------------------------
# Roadmap 9.1 (Bill, 2026-11-26, card 08ec3c22 on AER-6623): the panel is one
# writer, and a pilot setting may have the panel and external devices as
# writers, each device under the echo rule.
def test_one_panel_with_two_widget_writers_is_one_writer():
    reg = {"HEADBUG": {"units": "deg", "pyefis": ["pyefis/instruments/autopilot",
                                                  "pyefis/instruments/hsi"]}}
    assert ckw.check_baseline(reg, {}) == []
    assert ckw.build_baseline(reg) == {}
    # The panel and a plugin are still two writers, and the panel is named once.
    reg = {"VS": {"units": "ft", "writers": ["aaa"],
                  "pyefis": ["pyefis/instruments/a", "pyefis/instruments/b"]}}
    assert ckw.check_baseline(reg, {})[0].startswith(
        "VS: 2 live writers (aaa, pyefis), and it is not on the baseline")
    assert ckw.check_baseline(reg, {"VS": ["aaa", "pyefis"]}) == []


def baro(**cols):
    e = {"units": "inHg", "kind": "setting", "writers": ["canfix", "grand_rapids_eis"],
         "pyefis": ["pyefis/instruments/altimeter"]}
    e.update(cols)
    return {"BARO": e}


def test_a_setting_s_device_writer_must_declare_an_echo():
    assert ckw.check_settings(baro()) == [
        "BARO: %s writes a pilot setting and declares no `echo` in writers.yaml; say how it "
        "keeps from fighting the panel: echo_rule, on_request, overwrites "
        "(doc/key_writers.md)" % m for m in ("canfix", "grand_rapids_eis")]
    # Without an echo, the key is counted as any other.
    assert ckw.check_baseline(baro(), {})[0].startswith("BARO: 3 live writers")
    reg = baro(echo={"canfix": "echo_rule: note", "grand_rapids_eis": "echo_rule"})
    assert ckw.check_settings(reg) == []
    assert ckw.check_baseline(reg, {}) == []
    assert ckw.build_baseline(reg) == {}


def test_a_setting_with_a_device_that_overwrites_the_panel_stays_on_the_baseline():
    reg = baro(echo={"canfix": "echo_rule", "grand_rapids_eis": "overwrites: every frame"})
    assert ckw.check_settings(reg) == []
    assert ckw.check_baseline(reg, {})[0].startswith(
        "BARO: 3 live writers (canfix, grand_rapids_eis, pyefis), and it is not on the baseline")
    assert ckw.check_baseline(reg, {"BARO": ["canfix", "grand_rapids_eis", "pyefis"]}) == []
    # When every device follows the panel, the entry must come off.
    reg = baro(echo={"canfix": "echo_rule", "grand_rapids_eis": "echo_rule"})
    assert ckw.check_baseline(reg, {"BARO": ["canfix", "grand_rapids_eis", "pyefis"]}) == [
        "BARO: a pilot setting whose external writers all follow the panel (roadmap 9.1), "
        "and still on the baseline; remove it from tests/arch/key_writers_baseline.yaml"]


def test_a_key_not_on_the_settings_list_cannot_be_marked_a_setting():
    reg = {"VS": {"units": "ft", "kind": "setting", "writers": ["aaa", "bbb"],
                  "echo": {"aaa": "echo_rule", "bbb": "echo_rule"}}}
    fails = ckw.check_settings(reg)
    assert fails == [
        "VS: writers.yaml marks it `kind: setting`, and roadmap 9.1 names only ALTSEL, VSSEL, "
        "IASSEL, HEADBUG, NAV1CRS, NAV2CRS, BARO as pilot settings.  Adding one is Bill's "
        "ruling, then a change to SETTING_KEYS in tools/check_key_writers.py",
        "VS: writers.yaml gives `echo` on a key that is not a pilot setting; remove it"]
    # Nor does the mark let its writers past the baseline.
    assert ckw.check_baseline(reg, {})[0].startswith("VS: 2 live writers (aaa, bbb)")


def test_a_listed_setting_must_be_marked_and_kind_has_one_value():
    assert ckw.check_settings({"BARO": {"units": "inHg", "writers": ["canfix"]}}) == [
        "BARO: a pilot setting (roadmap 9.1); mark it `kind: setting` in writers.yaml"]
    assert ckw.check_settings(baro(kind="value", echo=None)) == [
        "BARO: writers.yaml `kind` is 'value'; a kind is one of setting, command, claimed, slot"]


# Roadmap 9.1(c): a command channel is arbitrated by `seq` rather than held to
# one writer (AER-7036).  Elon granted the panel and the Tessera head on APCMD
# (AER-7033); FPLCMD's grant is the panel.
def apcmd(**cols):
    e = {"units": "", "kind": "command", "writers": ["tessera"],
         "pyefis": ["pyefis/instruments/autopilot"]}
    e.update(cols)
    return {"APCMD": e}


def test_a_command_channel_may_have_the_writers_granted_to_it():
    # Before the class, the second head failed the baseline and `kind:
    # command` was refused.
    reg = apcmd()
    assert ckw.check_settings(reg) == []
    assert ckw.check_baseline(reg, {}) == []
    assert ckw.build_baseline(reg) == {}
    # Unmarked, the key is counted as any other, and the failure says how to mark it.
    reg = apcmd(kind=None)
    del reg["APCMD"]["kind"]
    assert ckw.check_baseline(reg, {}) == [
        "APCMD: 2 live writers (pyefis, tessera), and it is not on the baseline; it is a "
        "command channel (roadmap 9.1(c)); mark it `kind: command` in writers.yaml.  "
        "COMMAND_KEYS grants it only pyefis, tessera, and another writer needs its own ruling"]


def test_a_command_channel_writer_it_does_not_grant_fails():
    # 9.1's FPLCMD block: a third writer needs its own ruling.
    reg = {"FPLCMD": {"units": "", "kind": "command", "writers": ["aaa"],
                      "pyefis": ["pyefis/flightplan", "pyefis/instruments/hsi"]}}
    assert ckw.check_settings(reg) == [
        "FPLCMD: aaa writes a command channel that grants only pyefis; a new writer needs "
        "its own ruling (roadmap 9.1(c)), then a change to COMMAND_KEYS in "
        "tools/check_key_writers.py"]
    assert ckw.check_baseline(reg, {})[0].startswith(
        "FPLCMD: 2 live writers (aaa, pyefis), and it is not on the baseline")
    # More panel modules are still the panel, one writer.
    reg["FPLCMD"]["writers"] = []
    assert ckw.check_settings(reg) == [] and ckw.check_baseline(reg, {}) == []


def test_a_key_off_the_command_list_cannot_be_marked_a_command():
    reg = {"VS": {"units": "ft", "kind": "command", "writers": ["aaa", "bbb"]}}
    assert ckw.check_settings(reg) == [
        "VS: writers.yaml marks it `kind: command`, and roadmap 9.1(c) grants only APCMD, "
        "FPLCMD, COMCMD1, COMCMD2, COMCMD3, COMCMD4, AUDCMD, NAVCMD1, NAVCMD2, FUELCMD, XPDRCMD as command channels.  "
        "Adding one is a ruling, then a change to COMMAND_KEYS in tools/check_key_writers.py"]
    assert ckw.check_baseline(reg, {})[0].startswith("VS: 2 live writers (aaa, bbb)")
    # Nor is a setting a command channel.
    assert ckw.check_settings(baro(kind="command", echo=None))[0].startswith(
        "BARO: writers.yaml marks it `kind: command`")


def test_a_granted_command_channel_must_come_off_the_baseline():
    assert ckw.check_baseline(apcmd(), {"APCMD": ["pyefis", "tessera"]}) == [
        "APCMD: a command channel whose writers are all granted (roadmap 9.1(c)), and "
        "still on the baseline; remove it from tests/arch/key_writers_baseline.yaml"]


def test_the_shipped_command_channels_are_marked_and_granted():
    reg = ckw.load_yaml(ckw.ROOT, "src/fixgw/database/writers.yaml")
    assert reg["FPLCMD"].get("kind") == "command"
    assert ckw.granted_command("FPLCMD", reg["FPLCMD"])
    # TESS6: one radio command channel per COM radio (Bill, AER-7243).
    for key in ("COMCMD1", "COMCMD2"):
        assert reg[key].get("kind") == "command"
        assert ckw.granted_command(key, reg[key])
    # AUD1: the audio panel's one request channel.
    assert reg["AUDCMD"].get("kind") == "command"
    assert ckw.granted_command("AUDCMD", reg["AUDCMD"])


def test_an_echo_cell_outside_its_vocabulary_fails():
    reg = baro(echo={"canfix": "polite", "grand_rapids_eis": "echo_rule"})
    assert ckw.check_columns(CAT, reg, provider_keys=()) == [
        "BARO: writers.yaml `echo` for canfix is 'polite'; echo is one of echo_rule, "
        "on_request, overwrites, then \": note\""]
    assert ckw.check_baseline(reg, {})[0].startswith("BARO: 3 live writers")
    # 9.1(b) names only the echo rule (MAOS-DESIGN 3c3970f): a device that
    # holds the setting itself, as a CAN-FIX node does, is not a token of its own.
    reg = baro(echo={"canfix": "device_holds", "grand_rapids_eis": "echo_rule"})
    assert len(ckw.check_columns(CAT, reg, provider_keys=())) == 1


# The pyEfis CAS model's acknowledge (pyEfis instruments/cas/model.py, #552):
# an item from an injected lookup, behind a caching method, sent with
# output_value().  fix-gateway's CI has no pyEfis checkout, so the shape is
# copied here.
CAS_MODEL = """
    ACK_KEY = "CASACK"

    class CASModel:
        def __init__(self, lookup):
            self.lookup = lookup
            self._items = {}

        def _item(self, key):
            item = self._items.get(key)
            if item is None:
                item = self.lookup(key)
                self._items[key] = item
            return item

        def acknowledge(self, seq):
            item = self._item(ACK_KEY)
            item.value = seq
            item.output_value()
"""


def test_the_cas_contract_is_in_the_register(catalog, tmp_path):
    # OUT1 (AER-6521): every CAS key has its writers recorded, so ORG-018's
    # ratchet sees a second writer of any of them.
    seen = {(w["key"], w["module"]) for w in ckw.scan_writes(ROOT, catalog)}
    slots = ["CASMSG%d" % n for n in range(1, 13)]
    assert {k for k, m in seen if m == "cas" and k.startswith("CASMSG")} == set(slots)
    pyefis = tree(tmp_path, {"src/pyefis/instruments/cas/model.py": CAS_MODEL})
    assert {(w["key"], w["module"], w["how"]) for w in ckw.scan_writes(pyefis, catalog, repo="pyEfis")} == \
        {("CASACK", "pyefis/instruments/cas", "item.value ="),
         ("CASACK", "pyefis/instruments/cas", "item.output_value()")}
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    for k in slots + ["CASCNT", "CASTOP", "CASSEQ"]:
        assert reg[k]["writers"] == ["cas"], k
    assert reg["CASACK"]["pyefis"] == ["pyefis/instruments/cas"]
    assert "rpi_button" in reg["CASACKBTN"]["no_writer"]
    assert not any(reg["CASACKBTN"].get(f) for f in ckw.REGISTER_LISTS)
    # And the ratchet now sees a second writer: a plugin that also wrote
    # CASACK would make it a two-writer key that is not on the baseline.
    two = dict(reg, CASACK=dict(reg["CASACK"], writers=["aaa"]))
    assert any(f.startswith("CASACK: 2 live writers (aaa, pyefis)")
               for f in ckw.check_baseline(two, ckw.load_yaml(ROOT, ckw.BASELINE)))


def test_a_loop_over_a_key_table_is_a_write(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        OUT = ["VS", "HEAD"]
        BOTH = OUT + list(("BARO",))
        READ = ["ALT"]
        def run(parent, vals):
            for key, v in zip(OUT, vals):
                parent.db_write(key, v)
            for key in READ:
                parent.db_read(key)
            for i, key in enumerate(BOTH):
                parent.db_write(key, i)
            parent.db_write(key, 0)
    """})
    assert sorted((w["key"], w["line"]) for w in ckw.scan_writes(root, CAT)) == \
        [("BARO", 11), ("HEAD", 7), ("HEAD", 11), ("VS", 7), ("VS", 11)]


def test_output_value_on_a_fetched_item_is_a_write(tmp_path):
    root = tree(tmp_path, {"src/pyefis/instruments/knob/__init__.py": """
        def turn(db, v):
            item = db.get_item("BARO")
            item.output_value()
            other = make("VS")
            other.output_value()
    """})
    # make() is not known to return an item, so VS is not claimed.
    assert [(w["key"], w["how"]) for w in ckw.scan_writes(root, CAT, repo="pyEfis")] == \
        [("BARO", "item.output_value()")]


def test_a_declared_key_with_no_writer_needs_a_reason(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("VS")})
    reg = {"VS": {"units": "ft", "writers": ["aaa"]}, "HEAD": {"units": "deg"}}
    assert rules(root, reg, {}) == ["HEAD: writers.yaml lists no writer; remove the entry, or "
                                    "say why it has none in `no_writer`"]
    reg["HEAD"]["no_writer"] = "a panel button's key; no shipped config wires one"
    assert rules(root, reg, {}) == []
    # Once something writes it, the reason is stale.
    with open(os.path.join(root, "src/fixgw/plugins/aaa/__init__.py"), "a") as f:
        f.write('    parent.db_write("HEAD", 1)\n')
    reg["HEAD"]["writers"] = ["aaa"]
    assert rules(root, reg, {}) == ["HEAD: writers.yaml says `no_writer`, and aaa writes it; "
                                    "remove `no_writer`"]


SELECT = """
    compute:
      functions:
        - function: select
          inputs: ["NAVSRC", "NAV1CDI", "GPSCDI"]
          output: CDI
"""


def test_the_bearing_pointer_pattern_passes(tmp_path):
    # Sources write their own keys, one compute select writes the shared key.
    root = tree(tmp_path, {"src/fixgw/plugins/nav/__init__.py": plugin("NAV1CDI"),
                           "src/fixgw/plugins/gps/__init__.py": plugin("GPSCDI"),
                           "src/fixgw/config/connections/compute.yaml": SELECT})
    sel = {"module": "compute", "by": "NAVSRC", "sources": ["NAV1CDI", "GPSCDI"]}
    register = {"NAV1CDI": {"units": "", "writers": ["nav"]},
                "GPSCDI": {"units": "", "writers": ["gps"]},
                "CDI": {"units": "", "writers": ["compute"], "selector": sel}}
    assert rules(root, register, {}) == []
    # A source that writes the shared key as well breaks the pattern.
    with open(os.path.join(root, "src/fixgw/plugins/gps/__init__.py"), "a") as f:
        f.write('    parent.db_write("CDI", 1)\n')
    register["CDI"]["writers"] = ["compute", "gps"]
    fails = rules(root, register, {})
    assert fails == ["CDI: has a selector, so compute must be its only live writer; gps also "
                     "write it.  Write a source key instead and add it to the selector's inputs"]


def test_an_altitude_key_needs_a_datum(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": plugin("ALT")})
    fails = rules(root, {"ALT": {"units": "ft", "writers": ["aaa"]}}, {})
    assert fails == ["ALT: an altitude or position key needs a `datum` in writers.yaml "
                     "(`unrecorded` if nobody has read the writer)"]
    assert rules(root, {"ALT": {"units": "ft", "datum": {"aaa": "MSL"}, "writers": ["aaa"]}}, {}) == []


def test_a_new_waypoint_class_fails(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py": "class Waypoint:\n    pass\n",
                           "src/fixgw/plugins/bbb/model.py": "import collections\n"
                                                             "Leg = collections.namedtuple('Leg', 'a b')\n"
                                                             "class Waypoint:\n    pass\n"})
    fails = ckw.check_concepts(root, {"Waypoint": ["src/fixgw/plugins/aaa/model.py"],
                                      "Leg": [], "Route": ["src/fixgw/plugins/gone.py"]})
    assert len(fails) == 3
    assert fails[0].startswith("class Leg: defined in src/fixgw/plugins/bbb/model.py")
    assert fails[1] == ("class Route: concept_names.yaml lists src/fixgw/plugins/gone.py, which "
                        "no longer defines it; remove the file from the list")
    assert fails[2].startswith("class Waypoint: defined in src/fixgw/plugins/bbb/model.py, and "
                               "concept_names.yaml allows it only in src/fixgw/plugins/aaa/model.py")


def test_a_class_named_for_a_concept_by_its_suffix_fails(tmp_path):
    # CONCEPT1 (AER-7294): `StagedPoint` passed an exact-name check.  A name
    # that ends with a guarded one falls under it, unless it is listed itself.
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py": "class FooPoint:\n    pass\n"
                                                             "class RefLeg:\n    pass\n"
                                                             "class Pointer:\n    pass\n",
                           "src/fixgw/plugins/bbb/model.py": "import typing\n"
                                                             "FlightPlan = typing.NamedTuple('FlightPlan', [])\n"})
    allowed = {"Point": [], "Leg": [], "Plan": [], "RefLeg": ["src/fixgw/plugins/aaa/model.py"]}
    fails = ckw.check_concepts(root, allowed)
    assert len(fails) == 2
    assert fails[0].startswith("class FlightPlan: defined in src/fixgw/plugins/bbb/model.py; the "
                               "name ends with Plan, a route concept, and concept_names.yaml does "
                               "not list FlightPlan.")
    assert fails[1].startswith("class FooPoint: defined in src/fixgw/plugins/aaa/model.py; the "
                               "name ends with Point")
    # Listed under its own name, it is allowed where listed and nowhere else.
    allowed["FooPoint"] = ["src/fixgw/plugins/aaa/model.py"]
    allowed["FlightPlan"] = ["src/fixgw/plugins/bbb/model.py"]
    assert ckw.check_concepts(root, allowed) == []
    allowed["FooPoint"] = ["src/fixgw/plugins/ccc/model.py"]
    fails = ckw.check_concepts(root, allowed)
    assert fails[0].startswith("class FooPoint: defined in src/fixgw/plugins/aaa/model.py, and "
                               "concept_names.yaml allows it only in src/fixgw/plugins/ccc/model.py")
    assert fails[1].startswith("class FooPoint: concept_names.yaml lists src/fixgw/plugins/ccc/")


def test_a_class_with_waypoint_fields_fails_whatever_its_name(tmp_path):
    # CONCEPT2 (AER-8410): `PathFix(id, lat, lon, slot)` and
    # `XfplEntry(id, type, via, lat, lon)` passed the name check.
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py": "class Foo:\n    id: str\n"
                                                             "    lat: float\n    lon: float\n"})
    fails = ckw.check_concepts(root, {"Waypoint": []})
    assert fails == ["class Foo: defined in src/fixgw/plugins/aaa/model.py; its fields hold an "
                     "ident and lat/lon, so it is a waypoint shape, and concept_names.yaml does "
                     "not list Foo.  Use an existing waypoint shape; listing Foo in "
                     "tests/arch/concept_names.yaml (under `exempt` if it is not a waypoint) is "
                     "an architecture change (ORG-018) for review"]
    # Listed by name, it is allowed where listed and nowhere else.
    assert ckw.check_concepts(root, {"Foo": ["src/fixgw/plugins/aaa/model.py"]}) == []
    assert ckw.check_concepts(root, {"Foo": ["src/fixgw/plugins/bbb/model.py"]})[0].startswith(
        "class Foo: defined in src/fixgw/plugins/aaa/model.py, and concept_names.yaml allows it "
        "only in src/fixgw/plugins/bbb/model.py")


def test_waypoint_fields_are_read_from_each_class_form(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py":
                           "import collections, typing, dataclasses\n"
                           "A = collections.namedtuple('A', 'ident lat lon')\n"
                           "B = collections.namedtuple('B', ['fix_id', 'lat', 'lon'])\n"
                           "C = typing.NamedTuple('C', [('icao', str), ('lat', float), ('lon', float)])\n"
                           "D = typing.TypedDict('D', {'id': str, 'lat': float, 'lon': float})\n"
                           "E = dataclasses.make_dataclass('E', ['id', ('lat', float), 'lon'])\n"
                           "class F(typing.NamedTuple):\n    ident: str\n    lat: float\n    lon: float\n"
                           # Not shapes: no ident, or only one of lat/lon, or a name not a field.
                           "class G:\n    name: str\n    lat: float\n    lon: float\n"
                           "class H:\n    id: str\n    lat: float\n    lng: float\n"
                           "class I:\n    id = 0\n    lat: float\n    lon: float\n"})
    fails = ckw.check_concepts(root, {})
    assert [f.split(":")[0] for f in fails] == ["class %s" % c for c in "ABCDEF"]


def test_a_class_setting_waypoint_fields_in_init_fails(tmp_path):
    # CONCEPTINIT1 (AER-8911): the scan read annotated fields only, and most
    # classes here set theirs in __init__ (stratux's traffic `Slot` passed).
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py":
                           "class Foo:\n    def __init__(self, ident):\n"
                           "        self.ident = ident\n        self.lat, self.lon = 0.0, 0.0\n"
                           # Not shapes: a local, or another object's attribute.
                           "class Bar:\n    def __init__(self, o):\n"
                           "        ident = o\n        self.lat = 0.0\n        o.lon = 0.0\n"
                           "class Baz:\n    def setup(self):\n"
                           "        self.id = self.lat = self.lon = 0\n"})
    fails = ckw.check_concepts(root, {})
    assert fails == ["class Foo: defined in src/fixgw/plugins/aaa/model.py; its fields hold an "
                     "ident and lat/lon, so it is a waypoint shape, and concept_names.yaml does "
                     "not list Foo.  Use an existing waypoint shape; listing Foo in "
                     "tests/arch/concept_names.yaml (under `exempt` if it is not a waypoint) is "
                     "an architecture change (ORG-018) for review"]


def test_a_class_with_waypoint_slots_fails(tmp_path):
    # CONCEPTINIT1 (AER-8911): `__slots__ = ('id', 'lat', 'lon')` passed.
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py":
                           "class Foo:\n    __slots__ = ('id', 'lat', 'lon')\n"
                           "class Bar:\n    __slots__ = ['icao', 'lat', 'lon']\n"
                           "class Baz:\n    __slots__ = 'fix_id lat lon'\n"
                           "class Qux:\n    __slots__ = ('id', 'lat')\n"})
    fails = ckw.check_concepts(root, {})
    assert [f.split(";")[0] for f in fails] == [
        "class %s: defined in src/fixgw/plugins/aaa/model.py" % c for c in ("Bar", "Baz", "Foo")]


def test_a_dict_with_waypoint_keys_fails(tmp_path):
    # CONCEPTINIT1 (AER-8911): glide's airport rows and the engine's
    # raim_request were dicts of an ident and lat/lon, which no class rule sees.
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/model.py":
                           "ROW = {'icao': 'KPDX', 'lat': 45.6, 'lon': -122.6}\n"
                           "class Engine:\n    def ask(self, i):\n"
                           "        self.req = {'ident': i, 'lat': 0.0, 'lon': 0.0}\n"
                           # A listed shape's own serialization is that shape.
                           "class Point:\n    __slots__ = ('id', 'lat', 'lon')\n"
                           "    def to_dict(self):\n"
                           "        return {'id': self.id, 'lat': self.lat, 'lon': self.lon}\n"
                           # Not shapes: no ident, or keys that are not literal.
                           "A = {'lat': 0.0, 'lon': 0.0}\n"
                           "def f(k):\n    return {k: 1, 'lat': 0.0, 'lon': 0.0}\n"})
    allowed = {"Point": ["src/fixgw/plugins/aaa/model.py"]}
    fails = ckw.check_concepts(root, allowed)
    assert fails == [
        "dict in %s: built in src/fixgw/plugins/aaa/model.py; its keys hold an ident and "
        "lat/lon, so it is a waypoint shape.  Use an existing waypoint shape; listing %s under "
        "`exempt` in tests/arch/concept_names.yaml is an architecture change (ORG-018) for "
        "review" % (n, n) for n in ("<module>", "Engine.ask")]
    allowed["exempt"] = {"Engine.ask": ["src/fixgw/plugins/aaa/model.py"],
                         "<module>": ["src/fixgw/plugins/aaa/model.py"]}
    assert ckw.check_concepts(root, allowed) == []


def test_an_exempt_shape_passes_and_a_stale_exemption_fails(tmp_path):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/traffic.py": "class Target:\n    ident: str\n"
                                                               "    lat: float\n    lon: float\n",
                           "src/fixgw/plugins/aaa/fd.py": "class FDTarget:\n    pass\n"})
    exempt = {"Target": ["src/fixgw/plugins/aaa/traffic.py"]}
    # An exempt name is not guarded: FDTarget, which ends with it, passes.
    assert ckw.check_concepts(root, {"Waypoint": [], "exempt": exempt}) == []
    exempt["Target"].append("src/fixgw/plugins/aaa/gone.py")
    assert ckw.check_concepts(root, {"exempt": exempt}) == [
        "class Target: concept_names.yaml exempts it in src/fixgw/plugins/aaa/gone.py, which no "
        "longer defines it as a waypoint shape; remove the file from the list"]


def test_generate_reproduces_the_committed_records(catalog, tmp_path):
    # The committed register and baseline are exactly what the scan states,
    # with the datum and pyEfis entries carried over.
    import yaml
    writes = ckw.scan_writes(ROOT, catalog)
    old = ckw.load_yaml(ROOT, ckw.REGISTER)
    reg = ckw.build_register(catalog, writes, ckw.scan_selectors(ROOT), old)
    assert reg == old
    assert ckw.build_baseline(reg) == ckw.load_yaml(ROOT, ckw.BASELINE)
    assert ckw.build_datum_baseline(reg) == ckw.load_yaml(ROOT, ckw.DATUM_BASELINE)
    assert yaml.safe_load(ckw.dump_register(reg)) == reg


# ---- the provider declaration, on a small register (SRC4) ------------------
def columns(register, keys=("ALT",)):
    return ckw.check_columns(CAT, register, provider_keys=keys)


def alt(**cols):
    e = {"units": "ft", "writers": ["aaa", "bbb"]}
    e.update(cols)
    return {"ALT": e, "VS": {"units": "ft", "writers": ["bbb"]}}


GOOD = dict(datum={"aaa": "indicated", "bbb": "indicated: note"},
            quality={"aaa": "none", "bbb": "bad, VS: note"},
            on_loss={"aaa": "silence", "bbb": "fail, writes_zero"},
            rate_hz={"aaa": 10})


def test_a_complete_declaration_passes():
    assert columns(alt(**GOOD)) == []


def test_each_writer_of_a_source_key_declares_each_column():
    reg = alt(**dict(GOOD, quality={"aaa": "none"}))
    assert columns(reg) == ["ALT: bbb writes it and declares no `quality` in writers.yaml"]
    reg = alt(**{k: v for k, v in GOOD.items() if k != "on_loss"})
    assert columns(reg) == ["ALT: a source key needs a `on_loss` mapping, one cell per writer, in "
                            "writers.yaml (doc/key_writers.md)"]
    # A key that is not a source key may leave the columns out.
    assert columns(alt(), keys=()) == []


def test_a_cell_for_a_module_that_does_not_write_the_key_fails():
    reg = alt(**dict(GOOD, on_loss=dict(GOOD["on_loss"], ccc="silence")))
    assert columns(reg) == ["ALT: writers.yaml gives `on_loss` for ccc, which is not one of its writers"]


def test_a_cell_outside_its_vocabulary_fails():
    reg = alt(**dict(GOOD, datum={"aaa": "indicated", "bbb": "baro"},
                     on_loss={"aaa": "silence", "bbb": "explodes"},
                     quality={"aaa": "none, bad", "bbb": "HEAD"},
                     rate_hz={"aaa": "fast"}))
    fails = columns(reg)
    assert len(fails) == 5
    assert fails[0].startswith("ALT: writers.yaml `datum` for bbb is 'baro'; a datum is one of")
    assert fails[1] == "ALT: writers.yaml `quality` for aaa says `none` and also bad"
    assert fails[2] == "ALT: writers.yaml `quality` for bbb names HEAD, which bbb does not write"
    assert fails[3].startswith("ALT: writers.yaml `on_loss` for bbb names explodes; on_loss is")
    assert fails[4].startswith("ALT: writers.yaml `rate_hz` for aaa is 'fast'")


def test_two_datums_fail_unless_on_the_datum_baseline():
    reg = alt(datum={"aaa": "indicated", "bbb": "msl"})
    assert ckw.check_datum_baseline(reg, {}) == [
        "ALT: its writers declare more than one datum (aaa indicated, bbb msl), and it is not on "
        "tests/arch/datum_baseline.yaml.  A key has one datum: give the other datum its own key, "
        "as GALT1 does, or fix the writer, as MAVALT1 did"]
    assert ckw.check_datum_baseline(reg, {"ALT": {"aaa": "indicated", "bbb": "msl"}}) == []
    # Two writers that cannot be shown to agree count as two datums.
    assert ckw.check_datum_baseline(alt(datum={"aaa": "unrecorded", "bbb": "unrecorded"}), {})
    assert ckw.check_datum_baseline(alt(datum={"aaa": "msl", "bbb": "msl"}), {}) == []


def test_the_datum_baseline_only_shrinks():
    base = {"ALT": {"aaa": "indicated", "bbb": "msl"}}
    reg = alt(datum={"aaa": "indicated", "bbb": "msl", "ccc": "pressure"})
    assert ckw.check_datum_baseline(reg, base) == [
        "ALT: ccc declares `pressure` and the datum baseline does not list it; a new writer takes "
        "the key's one datum"]
    assert ckw.check_datum_baseline(alt(datum={"aaa": "indicated", "bbb": "indicated"}), base) == [
        "ALT: its writers now agree on one datum and it is still on the datum baseline; remove it "
        "from tests/arch/datum_baseline.yaml"]
    base3 = {"ALT": {"aaa": "indicated", "bbb": "msl", "ccc": "pressure"}}
    assert ckw.check_datum_baseline(alt(datum={"aaa": "indicated", "bbb": "msl"}), base3) == [
        "ALT: the datum baseline lists ccc, which no longer declares a datum; remove it from the entry"]


# ---- pyEfis's item helpers (ARCHG2b, AER-6541) -----------------------------
# Shapes copied from pyEfis `dev` (fix-gateway's CI has no pyEfis checkout):
# the flight plan editor's bridge (flightplan/fixbridge.py), a widget's
# BugBinding (instruments/ai/ai_widget.py) and an editor over a binding it is
# handed (instruments/altimeter/altsel.py).
CAT_UI = dict(CAT_FPL, **{k: {"key": k, "units": "", "type": "float", "description": k}
                          for k in ("DTOID", "FPLS1KIND", "FPLS2KIND", "FPLS1ID", "FPLS2ID",
                                    "ALTSEL", "BANKBUG", "HEADBUG")})

FIXBRIDGE = """
    SLOT_FIELDS = (("ID", "str", ""), ("LAT", "float", 0.0))
    SEGMENT_FIELDS = (("KIND", "int", 0), ("ID", "str", ""))


    def _slot_key(n, name):
        return f"FPL{n}{name}"


    def _seg_key(k, name):
        return "FPLS%d%s" % (k, name)


    class FixBridge:
        def _get(self, key):
            db = self._fix.db
            item = self._items.get(key)
            if item is None:
                item = self._items[key] = db.get_item(key)
            return item

        def _set(self, key, value):
            item = self._get(key)
            item.value = value
            item.output_value()

        def publish(self, plan):
            for i in range(1, len(plan) + 1):
                for name, _, blank in SLOT_FIELDS:
                    self._set(_slot_key(i, name), blank)
            for k in range(1, 3):
                for name, _, _ in SEGMENT_FIELDS:
                    self._set(_seg_key(k, name), plan)
            self._set("FPLSEQ", int(self._get("FPLSEQ").value) + 1)
            self._set("DTOID", "KSFO")
"""


def pyefis_writes(root, cat=CAT_UI):
    return sorted({(w["key"], w["module"], w["how"])
                   for w in ckw.scan_writes(root, cat, repo="pyEfis")})


def test_a_write_through_a_method_that_returns_the_item_is_a_write(tmp_path):
    # fixbridge's _set(key, v) gets its item from self._get(key), not from
    # get_item(); the scan saw none of the editor's literal writes.
    root = tree(tmp_path, {"src/pyefis/flightplan/fixbridge.py": FIXBRIDGE})
    lit = {(k, h) for k, _, h in pyefis_writes(root) if "literal" in h}
    assert lit == {("FPLSEQ", "_set(literal)"), ("DTOID", "_set(literal)")}


def test_a_key_built_by_a_name_function_is_a_write(tmp_path):
    # _slot_key(i, name) builds FPL<i><name> for each name of SLOT_FIELDS.
    root = tree(tmp_path, {"src/pyefis/flightplan/fixbridge.py": FIXBRIDGE})
    built = {k for k, _, h in pyefis_writes(root) if "literal" not in h}
    assert built == {"FPL1ID", "FPL2ID", "FPL10ID", "FPL1LAT", "FPL2LAT", "FPL10LAT",
                     "FPLS1KIND", "FPLS2KIND", "FPLS1ID", "FPLS2ID"}
    # FPL<n>ALT is not a slot field here, and FPLFRLAT is no slot at all.
    assert {h for k, _, h in pyefis_writes(root) if k == "FPL1ID"} == \
        {"_set(_slot_key() f-string FPL{n}{name})"}


def test_an_item_from_a_binding_the_module_makes_is_a_write(tmp_path):
    root = tree(tmp_path, {"src/pyefis/instruments/ai/ai_widget.py": """
        class AI:
            def __init__(self):
                self._bank_bug = bugs.BugBinding("BANKBUG", self)
                self._other = bugs.BugBinding("HEADBUG", self)

            def step(self, v):
                item = self._bank_bug.item
                item.value = v
                item.output_value()
                return self._other.value
    """})
    assert pyefis_writes(root) == [
        ("BANKBUG", "pyefis/instruments/ai", "item.output_value()"),
        ("BANKBUG", "pyefis/instruments/ai", "item.value =")]


EDITOR = """
    class AltSelEditor:
        def __init__(self, binding):
            self.binding = binding

        def write(self, value):
            item = self.binding.item
            item.value = value
            %s
"""


def test_a_writes_comment_declares_an_item_handed_in_from_elsewhere(tmp_path):
    # The key comes from the panel config, through another module: the scan
    # cannot follow it, so the write says which keys it reaches.
    root = tree(tmp_path, {
        "src/pyefis/instruments/altimeter/altsel.py":
            EDITOR % "item.output_value()  # writes: ALTSEL",
        "src/pyefis/instruments/autopilot/__init__.py":
            EDITOR % "# writes: HEADBUG, ALTSEL\n            item.output_value()"})
    assert pyefis_writes(root) == [
        ("ALTSEL", "pyefis/instruments/altimeter", "item.output_value() (# writes:)"),
        ("ALTSEL", "pyefis/instruments/autopilot", "item.output_value() (# writes:)"),
        ("HEADBUG", "pyefis/instruments/autopilot", "item.output_value() (# writes:)")]


@pytest.mark.parametrize("line, error", [
    ("item.output_value()  # writes: ALTSEL, NOSUCHKEY",
     "NOSUCHKEY is not a key in the database"),
    ("self.update()  # writes: ALTSEL", "is on no write"),
    ("item = db.get_item('ALTSEL'); item.output_value()  # writes: ALTSEL",
     "the scan already names the key"),
])
def test_a_writes_comment_must_name_keys_on_a_write_the_scan_cannot_name(tmp_path, line, error):
    root = tree(tmp_path, {"src/pyefis/instruments/altimeter/altsel.py": EDITOR % line})
    with pytest.raises(ckw.ScanError, match=error) as e:
        ckw.scan_writes(root, CAT_UI, repo="pyEfis")
    assert "src/pyefis/instruments/altimeter/altsel.py:9" in str(e.value)


def test_the_register_records_the_pyefis_item_helper_writes():
    # ARCHG2b (AER-6541), on the real register: what the scan finds in pyEfis
    # `dev` through fixbridge's _set, a BugBinding and `# writes:`.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    pyefis = {k: e["pyefis"] for k, e in reg.items() if e.get("pyefis")}
    # GOMISS5 (pyEfis#1158): Fly the missed sets the missed approach altitude.
    assert pyefis["ALTSEL"] == ["pyefis/instruments/altimeter", "pyefis/instruments/flight_plan"]
    assert pyefis["IASSEL"] == ["pyefis/instruments/airspeed", "pyefis/instruments/autopilot"]
    assert pyefis["VSSEL"] == ["pyefis/instruments/autopilot"]
    assert pyefis["HEADBUG"] == ["pyefis/instruments/autopilot", "pyefis/instruments/hsi"]
    # NAVCRS1: each nav_radio sets its own radio's course, as the HSI's CRS
    # sets the selected one.
    assert pyefis["NAV1CRS"] == pyefis["NAV2CRS"] == ["pyefis/instruments/hsi",
                                                      "pyefis/instruments/radio"]
    assert pyefis["BANKBUG"] == ["pyefis/instruments/ai"]
    # X-Plane's autopilot adapter copies its dials into the same keys, from
    # its TARGETS table: a sim writer, so not a second live writer.
    for k in ("ALTSEL", "VSSEL", "IASSEL", "HEADBUG", "NAV1CRS", "NAV2CRS", "BARO"):
        assert "xplane" in reg[k]["sim"], k
    # Two pyEfis surfaces edit one key.  They were on the baseline by Bill's
    # ruling on the ARCHG2b packet (AER-6493); they are the panel, one writer,
    # since roadmap 9.1 counts by class (ARCHG3b), so they are off it.
    base = ckw.load_yaml(ROOT, ckw.BASELINE)
    for k in ("FPLCMD", "HEADBUG", "IASSEL", "NAV1CRS", "NAV2CRS"):
        assert len(pyefis[k]) == 2 and k not in base, k


# ---- the reader half (PROV1, AER-7016) -------------------------------------
GDL90 = "src/fixgw/plugins/gdl90_out/__init__.py"


def test_the_read_scan_sees_gdl90_out_through_its_wrappers(catalog):
    # gdl90_out reads through FixReader: accuracy_ft(key) -> valid(key) ->
    # item(key) -> get_item(key), three wrappers deep, and `v = self.r.valid`
    # then `v("PALT")`; its geo altitude key is a shipped setting.
    reads = ckw.scan_reads(ROOT, catalog)
    got = {(r["key"], r["how"].split("(")[0]) for r in reads if r["module"] == "gdl90_out"}
    assert ("GPS_ACCURACY_VERTICAL", "accuracy_ft") in got
    assert ("LAT", "valid") in got
    assert ("PALT", "v") in got
    assert ("GPS_ELLIPSOID_ALT", "yaml:gdl90_out/geo_altitude_key") in got
    seen = ckw.proven_reads(reads)
    assert ("NAVSRC", "compute") in seen             # compute.yaml inputs
    assert ("CHT16", "compute") in seen              # templated input CHT1c
    assert ("ROLL", "compute") in seen               # a wind_triangle `gate` key (WIND2)
    assert ("ALAT", "compute") in seen
    assert ("ALTSEL", "canfix") in seen              # map.yaml outputs
    assert ("NAVSRC", "xplane") in seen              # xplane.yaml dataref_writes
    assert ("MAPRANGE", "tessera") in seen           # tessera page `show`
    assert ("APCMD", "guidance") in seen             # _read wrapper
    # A read in a fixgw base class is each subclass's (PROV4 moved the
    # adapters' request reads and `_read` into fixgw/autopilot.py).
    inherited = {(r["key"], r["module"]) for r in reads if "fixgw.autopilot.Adapter" in r["how"]}
    assert {("APCMD", "xplane"), ("APCMD", "guidance")} <= inherited
    assert ("ALTSEL", "xplane") in seen              # self._read, inherited from Adapter


def test_a_declared_reader_with_no_read_in_its_code_fails(catalog, tmp_path):
    # The positive control: a copy of gdl90_out without its read of
    # GPS_ACCURACY_VERTICAL fails the declared-reader check; the copy as
    # shipped passes it.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    row = reg["GPS_ACCURACY_VERTICAL"]
    # Only gdl90_out's cells: the tree below holds only its code.
    reg = {"GPS_ACCURACY_VERTICAL": dict(row, readers={"gdl90_out": row["readers"]["gdl90_out"]},
                                         on_invalid={"gdl90_out": row["on_invalid"]["gdl90_out"]})}
    settings = ckw.module_settings(ROOT)
    with open(os.path.join(ROOT, GDL90)) as f:
        text = f.read()
    read = 'self.accuracy_ft("GPS_ACCURACY_VERTICAL")'
    assert text.count(read) == 1
    for name, body, want in (("shipped", text, []),
                             ("mutant", text.replace(read, "None"), [
                                 "GPS_ACCURACY_VERTICAL: writers.yaml lists gdl90_out as a reader, "
                                 "and the scan finds no read of it in gdl90_out's code; remove the "
                                 "reader, or read the key under a name the scan sees "
                                 "(doc/key_writers.md)"])):
        root = tree(tmp_path / name, {GDL90: body})
        reads = ckw.scan_reads(root, catalog)
        assert ckw.check_readers(catalog, reads, reg, settings) == want, name


COMPUTE_YAML = "src/fixgw/config/connections/compute.yaml"


def test_a_wind_gate_key_is_a_compute_read_both_ways(catalog, tmp_path):
    # WIND2 (fix-gateway#546): ROLL is read only as a mapping key under
    # wind_triangle's `gate:`. A compute.yaml whose gate drops ROLL fails the
    # declared-reader check; a register without ROLL's compute cell gets the
    # undeclared-read notice; the shipped pair passes both.
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    roll = {"ROLL": dict(reg["ROLL"], readers={"compute": reg["ROLL"]["readers"]["compute"]},
                         on_invalid={"compute": reg["ROLL"]["on_invalid"]["compute"]})}
    settings = ckw.module_settings(ROOT)
    with open(os.path.join(ROOT, COMPUTE_YAML)) as f:
        text = f.read()
    gate = "        ROLL: {max: 10.0}\n"
    assert text.count(gate) == 1
    for name, body, want in (("shipped", text, []),
                             ("mutant", text.replace(gate, ""), [
                                 "ROLL: writers.yaml lists compute as a reader, and the scan "
                                 "finds no read of it in compute's code; remove the reader, or "
                                 "read the key under a name the scan sees (doc/key_writers.md)"])):
        root = tree(tmp_path / name, {COMPUTE_YAML: body})
        reads = ckw.scan_reads(root, catalog)
        assert ckw.check_readers(catalog, reads, roll, settings) == want, name
    reads = ckw.scan_reads(tree(tmp_path / "unregistered", {COMPUTE_YAML: text}), catalog)
    bare = {"ROLL": dict(roll["ROLL"], readers={}, on_invalid={}), "TAS": reg["TAS"]}
    assert "notice: compute reads ROLL, and writers.yaml does not list it as a reader" \
        in ckw.reader_notices(reads, bare)


CAT_RD = dict(CAT, **{k: {"key": k, "units": "", "type": "int", "description": k}
                      for k in ("FPLSEQ", "FPL1ID")})


def reader_tree(tmp_path):
    return tree(tmp_path, {
        "src/fixgw/plugins/aaa/__init__.py": """
            def run(parent):
                parent.db_read("VS")
                parent.db_read("HEAD")
                parent.db_read("BARO")
        """,
        "src/fixgw/config/connections/aaa.yaml": """
            aaa:
              load: AAA
              module: fixgw.plugins.aaa
              stand_in_ft:
        """})


def readers(tmp_path, register):
    root = reader_tree(tmp_path)
    reads = ckw.scan_reads(root, CAT_RD)
    return ckw.check_readers(CAT_RD, reads, register, ckw.module_settings(root))


def test_a_complete_reader_declaration_passes(tmp_path):
    reg = {"VS": {"units": "ft", "writers": ["bbb"], "readers": {"aaa": "requires: note"},
                  "on_invalid": {"aaa": "not_available, substitute: note"},
                  "substitute": {"aaa": "stand_in_ft: only while VS was never written"}},
           "HEAD": {"units": "deg", "readers": {"aaa": "optional"},
                    "substitute": {"aaa": "BARO: a key it reads"},
                    "on_invalid": {"aaa": "substitute"}}}
    assert readers(tmp_path, reg) == []


def test_a_requires_reader_says_what_it_does_on_an_invalid_key(tmp_path):
    reg = {"VS": {"units": "ft", "readers": {"aaa": "requires"}}}
    fails = readers(tmp_path, reg)
    assert len(fails) == 1 and fails[0].startswith(
        "VS: aaa requires it and declares no `on_invalid` in writers.yaml")


def test_a_reader_cell_outside_its_vocabulary_fails(tmp_path):
    reg = {"VS": {"units": "ft", "readers": {"aaa": "needs", "ccc": "optional"},
                  "on_invalid": {"aaa": "explodes, substitute", "ddd": "ignores"},
                  "substitute": {"aaa": "no_such_setting"}}}
    fails = readers(tmp_path, reg)
    assert fails == [
        "VS: writers.yaml `readers` for aaa is 'needs'; a reader is one of optional, requires, "
        "then \": note\"",
        "VS: writers.yaml lists ccc as a reader, and the scan finds no read of it in ccc's code; "
        "remove the reader, or read the key under a name the scan sees (doc/key_writers.md)",
        "VS: writers.yaml `on_invalid` for aaa names explodes; on_invalid is one or more of "
        "flags_output, ignores, not_available, substitute, unrecorded, uses_value, withholds",
        "VS: writers.yaml `on_invalid` for ddd: ddd is not one of its readers",
        "VS: writers.yaml `substitute` for aaa is 'no_such_setting', neither a FIX key nor a "
        "setting in aaa's shipped connection config",
    ]


def test_a_substitute_must_be_named_in_on_invalid(tmp_path):
    reg = {"VS": {"units": "ft", "readers": {"aaa": "optional"},
                  "substitute": {"aaa": "stand_in_ft: note"}}}
    assert readers(tmp_path, reg) == [
        "VS: aaa declares a substitute, and its `on_invalid` does not say `substitute`"]
    reg["VS"]["on_invalid"] = {"aaa": "ignores"}
    assert readers(tmp_path, reg) == [
        "VS: aaa declares a substitute, and its `on_invalid` does not say `substitute`"]


def test_a_handoff_must_hold():
    reg = {"FPL1ID": {"units": "", "pyefis": ["pyefis/flightplan"], "handoff": "staging: FPLSEQ"},
           "FPLSEQ": {"units": "", "pyefis": ["pyefis/flightplan"]},
           "HEAD": {"units": "deg", "writers": ["aaa"], "handoff": "echo_rule"},
           "VS": {"units": "ft", "writers": ["bbb"], "handoff": "staging: FPLSEQ"},
           "BARO": {"units": "inHg", "kind": "setting", "handoff": "echo_rule: 9.1(b)"},
           "ALT": {"units": "ft", "handoff": "staging: NOPE"}}
    assert [f for k in sorted(reg) for f in ckw.handoff_fails(k, reg[k], reg, CAT_RD)] == [
        "ALT: writers.yaml `handoff` names 'NOPE' as its staging key, which is not a key in the "
        "database",
        "HEAD: writers.yaml `handoff` is echo_rule, which roadmap 9.1(b) gives only the pilot "
        "settings",
        "VS: writers.yaml `handoff` stages on FPLSEQ, and no writer of VS writes FPLSEQ; the "
        "block's writer writes its SEQ key last",
    ]


def test_an_origin_cell_is_own_or_names_the_device_it_relays():
    reg = alt(**dict(GOOD, origin={"aaa": "own", "bbb": "relayed"}))
    assert columns(reg) == [
        "ALT: writers.yaml `origin` for bbb says `relayed` and names no device; write "
        "\"relayed: <device> ...\""]
    reg = alt(**dict(GOOD, origin={"aaa": "copied: x", "bbb": "own, relayed: the EFIS, in one build"}))
    assert columns(reg) == ["ALT: writers.yaml `origin` for aaa names copied; origin is one or "
                            "both of own, relayed"]


def test_the_register_records_the_efb5_reads_and_the_relayed_airspeed():
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    for k in ("GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL"):
        assert ckw.parse_cell(reg[k]["readers"]["gdl90_out"])[0] == ["requires"]
        assert ckw.substitute_of(reg[k]["substitute"]["gdl90_out"]) == "assumed_accuracy_ft"
    assert ckw.substitute_of(reg["GPS_ELLIPSOID_ALT"]["substitute"]["gdl90_out"]) == "TALT"
    assert "relayed" in ckw.parse_cell(reg["IAS"]["origin"]["onspeed"])[0]
    assert ckw.parse_cell(reg["FPLIMP1ID"]["handoff"]) == (["staging"], "FPLIMPSEQ, written last")


def apeng(**cols):
    e = {"units": "", "kind": "claimed", "writers": ["guidance"], "sim": ["xplane"]}
    e.update(cols)
    return {"APENG": {k: v for k, v in e.items() if v is not None}}


def test_an_autopilot_key_has_one_granted_live_writer():
    # SITLAP1 granted the guidance computer beside the MAVLink plugin's own
    # source; FGCSRC (D6) retired the MAVLink source, so guidance alone.
    reg = apeng()
    assert ckw.check_settings(reg) == []
    assert ckw.check_baseline(reg, {}) == []
    reg = apeng(kind=None, writers=["guidance", "mavlink"])
    assert ckw.check_baseline(reg, {}) == [
        "APENG: 2 live writers (guidance, mavlink), and it is not on the baseline; it is an "
        "autopilot state key, held by one source per process (fixgw.autopilot.claim); mark "
        "it `kind: claimed` in writers.yaml.  CLAIMED_WRITERS grants only guidance, "
        "and another writer needs its own ruling"]


def test_a_claimed_key_writer_it_does_not_grant_fails():
    # mavlink included: it left the grant with AFC7 (FGCSRC, D6).
    reg = apeng(writers=["guidance", "mavlink"])
    assert ckw.check_settings(reg) == [
        "APENG: mavlink writes an autopilot state key, claimed, and the claim grants only "
        "guidance; a new source needs its own ruling, then a change to CLAIMED_WRITERS in "
        "tools/check_key_writers.py"]
    assert ckw.check_baseline(reg, {})[0].startswith("APENG: 2 live writers")


def test_only_the_autopilot_state_keys_can_be_claimed():
    reg = {"ROLL": {"units": "deg", "kind": "claimed", "writers": ["guidance", "mavlink"]}}
    assert ckw.check_settings(reg)[0].startswith(
        "ROLL: writers.yaml marks it `kind: claimed`, and only the autopilot state keys")
    assert ckw.check_baseline(reg, {})[0].startswith("ROLL: 2 live writers")
    # With one grantee a claimed key has one live writer, so a baseline row
    # left from the two-source grant is a stale one-writer row (FGCSRC).
    assert ckw.check_baseline(apeng(), {"APENG": ["guidance", "mavlink"]}) == [
        "APENG: now has 1 live writer(s) and is still on the baseline; remove it from "
        "tests/arch/key_writers_baseline.yaml"]


def test_the_claimed_keys_are_the_keys_the_claim_holds():
    sys.path.insert(0, os.path.join(ckw.ROOT, "src"))
    from fixgw import autopilot
    assert tuple(ckw.CLAIMED_KEYS) == autopilot.STATE_KEYS
    reg = ckw.load_yaml(ckw.ROOT, "src/fixgw/database/writers.yaml")
    for key in autopilot.STATE_KEYS:
        assert reg[key].get("kind") == "claimed", key
        assert ckw.granted_claim(key, reg[key]), key
        assert reg[key]["writers"] == ["guidance"], key     # FGCSRC: one live writer


# ---- the traffic source slots (TFCNET4; the grant from TFCREG1) --------------
def traffic_keys(catalog):
    return sorted(k for k in catalog if ckw.is_traffic_slot_key(k))


def test_the_traffic_slots_are_slots_granted_to_their_sources(catalog):
    # One source per traffic slot (fixgw.plugins.stratux.traffic.open_slot);
    # the grant is Elon's ruling for the TFC block (ORG-019, on AER-8760,
    # 2026-12-23), carried to the slots.
    import yaml
    with open(os.path.join(ROOT, ckw.TRAFFIC_CATALOG)) as f:
        items = [i["key"] for i in yaml.safe_load(f)["items"]]
    with open(os.path.join(ROOT, "src/fixgw/config/database/variables.yaml")) as f:
        k = yaml.safe_load(f)["variables"]["k"]
    keys = traffic_keys(catalog)
    assert len(keys) == sum(k if "k" in i else 1 for i in items) == 2 * (18 * 32 + 3)
    assert {"TFS1_1TGT", "TFS2_32EMRG", "TFS1_COUNT", "TFS2_DROP", "TFS2_SRC"} <= set(keys)
    assert not ckw.is_traffic_slot_key("TFC1TGT") and ckw.is_traffic_slot_key("TFS1_33TGT")
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    for key in keys:
        e = reg.get(key) or {}
        assert e.get("kind") == "slot", key
        assert e.get("writers") == ["stratux", "tfcnet"] and e.get("sim") == ["demo"], key
        assert e["units"] == (catalog[key].get("units") or ""), key
        assert ckw.granted_slot(key, e) and not ckw.multi_writer(key, e), key


def test_the_tfc_block_has_one_writer_the_traffic_select(catalog):
    reg = ckw.load_yaml(ROOT, ckw.REGISTER)
    block = sorted(k for k in catalog if k.startswith("TFC") and k not in ("TFCSEL", "TFCUSED"))
    assert len(block) == 18 * 32 + 3
    for key in block:
        e = reg[key]
        assert e["writers"] == ["compute"] and "sim" not in e and "kind" not in e, key
        assert e["selector"] == {"module": "compute", "by": "TFCSEL",
                                 "sources": ["TFS1_" + key[3:], "TFS2_" + key[3:]]}, key
    assert reg["TFCUSED"]["writers"] == ["compute"]
    assert "writers" not in reg["TFCSEL"]


def tfc(**cols):
    e = {"units": "deg", "kind": "slot", "writers": ["stratux", "tfcnet"], "sim": ["demo"]}
    e.update(cols)
    return {"TFS1_1LAT": {k: v for k, v in e.items() if v is not None}}


def test_a_third_live_traffic_writer_fails():
    assert ckw.check_settings(tfc()) == [] and ckw.check_baseline(tfc(), {}) == []
    reg = tfc(writers=["gdl90_out", "stratux", "tfcnet"])
    assert ckw.check_settings(reg) == [
        "TFS1_1LAT: gdl90_out writes a traffic source slot that grants only stratux, "
        "tfcnet; a new source needs its own ruling, then a change to TRAFFIC_WRITERS in "
        "tools/check_key_writers.py"]
    assert ckw.check_baseline(reg, {}) == [
        "TFS1_1LAT: 3 live writers (gdl90_out, stratux, tfcnet), and it is not on the baseline; "
        "it is a traffic source slot key, written by the one source the config puts on the "
        "slot (fixgw.plugins.stratux.traffic.open_slot); mark it `kind: slot` in writers.yaml.  "
        "TRAFFIC_WRITERS grants only stratux, tfcnet, and another source needs its own ruling"]
    # Unmarked, the two granted sources are two writers.
    assert ckw.check_baseline(tfc(kind=None), {})[0].startswith("TFS1_1LAT: 2 live writers")
    # The TFC block itself is no longer claimed.
    assert ckw.check_settings({"TFC1LAT": {"units": "deg", "kind": "claimed",
                                           "writers": ["compute"]}})[0].startswith(
        "TFC1LAT: writers.yaml marks it `kind: claimed`, and only the autopilot")


def test_a_module_that_takes_a_traffic_slot_writes_both_slots(tmp_path, catalog):
    root = tree(tmp_path, {"src/fixgw/plugins/aaa/__init__.py": """
        from fixgw.plugins.stratux import traffic as block
        def start(self):
            return block.open_slot(None, "aaa", self, 1)
    """, "src/fixgw/plugins/bbb/__init__.py": """
        from fixgw.plugins.stratux.traffic import claim
        def start(self):
            claim("bbb", self, 2)
    """, "src/fixgw/plugins/ccc/__init__.py": """
        from fixgw.plugins.stratux import traffic
        def start(self):
            traffic.release(self)
    """})
    keys = traffic_keys(catalog)
    w = ckw.scan_writes(root, catalog)
    assert {(x["module"], x["line"]) for x in w} == {("aaa", 4), ("bbb", 4)}
    assert sorted(x["key"] for x in w if x["module"] == "aaa") == keys
    # A fourth source is an undeclared writer of every key of both slots.
    fails = ckw.check_register(catalog, w, {}, {})
    assert len(fails) == 2 * len(keys)
    assert fails[0].startswith("TFS1_10ADDR: aaa writes it (src/fixgw/plugins/aaa/__init__.py:4)")


def test_the_shipped_traffic_sources_take_a_slot(catalog):
    w = [x for x in ckw.scan_writes(ROOT, catalog) if x["key"] == "TFS1_1TGT"]
    assert {(x["module"], x["category"]) for x in w} == \
        {("stratux", "source"), ("tfcnet", "source"), ("demo", "sim")}
    assert all(x["how"] == "takes a traffic slot" for x in w)
    # and compute's select writes the block
    w = [x for x in ckw.scan_writes(ROOT, catalog) if x["key"] == "TFC1TGT"]
    assert {x["module"] for x in w} == {"compute"}


def test_a_variable_group_row_expands_like_the_database():
    assert ckw.expand_variables(ROOT, "TFCkTGT")[:2] == ["TFC1TGT", "TFC2TGT"]
    assert len(ckw.expand_variables(ROOT, "TFS2_kTGT")) == 32
    assert ckw.expand_variables(ROOT, "TFCCOUNT") == ["TFCCOUNT"]
    sel = ckw.scan_selectors(ROOT)
    assert sel["TFC32TGT"] == {"module": "compute", "by": "TFCSEL",
                               "sources": ["TFS1_32TGT", "TFS2_32TGT"]}


def test_an_annunciate_flag_key_is_a_write_of_each_key_it_stands_for(catalog):
    # FUELMM3: annunciate writes FUELLOWt from each tank's lowWarn, and
    # FUELPLOWe from fuel pressure's, named in annunciate.yaml only.
    w = [x for x in ckw.scan_writes(ROOT, catalog)
         if x["key"] in ("FUELLOW1", "FUELLOW3", "FUELPLOW1")]
    assert {(x["key"], x["module"]) for x in w} == {
        ("FUELLOW1", "annunciate"), ("FUELLOW3", "annunciate"),
        ("FUELPLOW1", "annunciate")}
    assert all(x["how"].endswith("flag_key") for x in w)
    # and compute's fullest block writes FUELXFER
    w = [x for x in ckw.scan_writes(ROOT, catalog) if x["key"] == "FUELXFER"]
    assert {x["module"] for x in w} == {"compute"}


def test_a_setting_written_only_on_the_pilots_request_follows_the_panel():
    # D2: the guidance computer sets VSSEL to the rate AP engages at, only when
    # the pilot presses AP or cancels VS.
    reg = ckw.load_yaml(ckw.ROOT, "src/fixgw/database/writers.yaml")
    e = reg["VSSEL"]
    assert ckw.echo_of(e, "guidance") == "on_request"
    assert ckw.settled_setting("VSSEL", e)
    e = dict(e, echo={"guidance": "overwrites: x"})
    assert not ckw.settled_setting("VSSEL", e)
