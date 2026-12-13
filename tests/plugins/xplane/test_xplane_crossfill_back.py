"""X-Plane flight plan crossfill, the way back (FPLX6, AER-8025).

With ``XFILL`` 2 an edit made in X-Plane's navigator crosses back: the adapter
puts X-Plane's plan on the ``XFPL`` block, and the pyEfis display configured
as the importer rebuilds it from its own navdata and commits it, or refuses
it, answering on ``XFACK`` (brief FPLX1 sections 3.2, 5.5 and 7).  These
tests run the adapter on the real database against ``Sim``, the stand-in for
X-Plane and its plugin in ``test_xplane_crossfill``, and a stand-in for the
importer: the commit it would make, or its refusal.  The importer itself is
pyEfis's (``flightplan/xp_import.py`` there) and is tested there.

The definition of done's three cases have a test each here: an edit in
X-Plane that is taken, one with a fix our navdata lacks that is refused by
name with our plan unchanged, and an edit on both sides at once that ends
with the glass plan on both and ``XP EDIT LOST``.
"""

import pytest

from fixgw.plugins.xplane import crossfill

from .test_xplane_crossfill import (PLACES, PROC_PLACES, ROUTE, T1, T1_READ, T1_SENT, Bridge,
                                    airspeed, commit)

# The route after a pilot on the G1000 adds BLOSS before the destination.
EDITED = ROUTE[:-1] + [(0, "", ["BLOSS"]), (0, "", ["KSMX"])]
BLOSS = {"type": 512, "id": "BLOSS", "via": "DRCT", "alt": 0,
         "lat": PLACES["BLOSS"][1], "lon": PLACES["BLOSS"][2]}


def both_ways(database, sim=None):
    """A bridge with XFILL 2, connected, our ROUTE loaded and sent (seq 3)."""
    database.write("XFILL", 2)
    b = Bridge(database, sim)
    assert b.xf.back
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    return b


def edit_in_sim(b, gen=20):
    """The pilot adds BLOSS before KSMX on X-Plane's flight plan page."""
    b.sim.entries.insert(len(b.sim.entries) - 1, dict(BLOSS))
    b.xf.handle(b.sim.body("plan", gen, reason="edit"))


def block(database):
    """The XFPL block as the importer reads it."""
    read = lambda key: database.read(key)[0]   # noqa: E731
    count = read("XFCOUNT")
    return {
        "entries": [(read("XF%dID" % n), read("XF%dTYPE" % n), read("XF%dVIA" % n))
                    for n in range(1, count + 1)],
        "header": {key: read(key) for _name, key in crossfill.XF_HEADER if read(key)},
        "cycle": read("XFCYC"), "base": read("XFBASE"), "seq": read("XFSEQ"),
    }


def accept(database, b, segments, seq, places=PLACES):
    """The importer commits X-Plane's plan as an ordinary edit (slots,
    segment table, FPLSEQ last; the engine loads it), then answers."""
    xfseq = database.read("XFSEQ")[0]
    commit(database, segments, seq=seq, places=places)
    database.write("XFAMSG", "")
    database.write("XFACK", xfseq)
    b.run()


def refuse(database, b, reason):
    xfseq = database.read("XFSEQ")[0]
    database.write("XFAMSG", reason)
    database.write("XFACK", -xfseq)
    b.run()


def route_ids(database):
    return [database.read("FPL%dID" % n)[0] for n in range(1, database.read("FPLCOUNT")[0] + 1)]


# --------------------------------------------------------------------------
# X-Plane's plan, read for the block
# --------------------------------------------------------------------------
def test_xp_route_takes_the_saved_texts_en_route_lines_and_procedures():
    # FPLX2's t1 as X-Plane read it back: the SID's and the approach's legs
    # are in the entry lists, and only the saved text tells them from the
    # en-route entries and names the procedures.
    route = crossfill.xfpl_block(T1_READ)
    assert [(e["id"], e["type"], e["via"]) for e in route.entries] == [
        ("KSBA", 1, ""), ("RZS", 2, ""), ("GVO", 2, "V12"), ("KSMX", 1, "")]
    assert route.header == {"DEPRWY": "RW25", "SID": "FLOUT5", "SIDTRANS": "RZS",
                            "DESRWY": "RW30", "APP": "R30", "APPTRANS": "GVO"}
    assert route.cycle == "2611"
    assert route.dropped == []


def test_xp_route_leaves_out_an_off_route_direct_to():
    # FPLX2 4.7 item 4: the G1000 appends the fix after the destination.
    msg = dict(T1_READ, plan=T1_READ["plan"] + "3 RZS DRCT 0.000000 34.509533 -119.770988\n")
    route = crossfill.xfpl_block(msg)
    assert [e["id"] for e in route.entries] == ["KSBA", "RZS", "GVO", "KSMX"]
    assert route.dropped == ["RZS"]


def test_xp_route_keeps_a_user_waypoints_whole_ident():
    text = ("I\n1100 Version\nCYCLE 2611\nADEP KSBA\nADES KSMX\nNUMENR 3\n"
            "1 KSBA ADEP 13.000000 34.426193 -119.841499\n"
            "28 BENCH DRCT 0.000000 34.700000 -120.300000\n"
            "1 KSMX ADES 261.000000 34.899933 -120.458076\n")
    msg = {"plan": text, "entries": {"primary": [
        {"type": 1, "id": "KSBA", "lat": 34.426193, "lon": -119.841499},
        {"type": 2048, "id": "BENCH1", "lat": 34.7, "lon": -120.3},
        {"type": 1, "id": "KSMX", "lat": 34.899933, "lon": -120.458076}], "approach": []}}
    route = crossfill.xfpl_block(msg)
    assert route.entries[1] == {"id": "BENCH1", "type": 5, "via": "", "lat": 34.7, "lon": -120.3}


def test_xp_route_drops_a_runway_with_no_procedure():
    text = ("I\n1100 Version\nADEP KSBA\nDEPRWY RW25\nADES KSMX\nAPPTRANS GVO\nNUMENR 2\n"
            "1 KSBA ADEP 0.0 34.426193 -119.841499\n1 KSMX ADES 0.0 34.899933 -120.458076\n")
    route = crossfill.xfpl_block({"plan": text, "entries": {"primary": [], "approach": []}})
    assert route.header == {}


def test_xp_route_refuses_a_save_with_no_en_route_lines():
    # The 737 FMS saves ADEP and ADES only, though its entry list holds the route.
    text = "I\n1100 Version\nCYCLE 2611\nADEP KSBA\nADES KSMX\nNUMENR 0\n"
    msg = {"plan": text, "entries": {"primary": T1_READ["entries"]["primary"], "approach": []}}
    with pytest.raises(crossfill.Refused, match="XP NO ROUTE IN SAVE"):
        crossfill.xfpl_block(msg)


def test_our_plan_and_x_planes_compare_by_content():
    # FPLX2's t1 as sent and as X-Plane read it back: brief 3.3's content
    # forms agree, though X-Plane rewrote the text.
    assert T1_SENT["plan"] != T1_READ["plan"]
    sent = crossfill.xfpl_block({"plan": T1_SENT["plan"], "entries": {}})
    assert sent.canonical() == crossfill.xfpl_block(T1_READ).canonical()


# --------------------------------------------------------------------------
# Done when, case 1: an edit in X-Plane appears in our plan
# --------------------------------------------------------------------------
def test_an_edit_in_x_plane_goes_on_the_block_and_is_taken(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    # Not answered by a push: offered to the importer, XFSEQ last.
    assert b.ops() == ["push"]
    got = block(database)
    assert got["entries"] == [("KSBA", 1, ""), ("RZS", 2, ""), ("GVO", 2, "V12"),
                              ("BLOSS", 4, ""), ("KSMX", 1, "")]
    assert got["header"] == {}
    assert (got["cycle"], got["base"], got["seq"]) == ("2611", 3, 1)
    assert b.bus("XFSTAT") == (crossfill.SYNCING, False)
    # The importer commits it; the engine loads it.  X-Plane holds it already,
    # so nothing goes back, and a later edit is not the first sync: quiet.
    accept(database, b, EDITED, seq=4)
    assert b.ops() == ["push"]
    assert route_ids(database) == ["KSBA", "RZS", "GVO", "BLOSS", "KSMX"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("", False)
    # Five minutes of heartbeats and X-Plane's re-save of the same plan:
    # nothing offered again, nothing sent.
    b.heartbeat(300)
    b.xf.handle(b.sim.body("plan", 21, reason="edit"))
    b.run()
    assert b.ops() == ["push"]
    assert database.read("XFSEQ")[0] == 1


def test_a_second_edit_blanks_the_entries_the_first_left(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    accept(database, b, EDITED, seq=4)
    # The pilot removes BLOSS and RZS again: three entries left.
    b.sim.entries = [e for e in b.sim.entries if e["id"] not in ("BLOSS", "RZS")]
    b.xf.handle(b.sim.body("plan", 22, reason="edit"))
    b.run()
    got = block(database)
    assert [e[0] for e in got["entries"]] == ["KSBA", "GVO", "KSMX"]
    assert got["seq"] == 2 and got["base"] == 4
    assert [database.read("XF%dID" % n)[0] for n in (4, 5)] == ["", ""]


def test_procedures_cross_back_by_coded_ident(database):
    b = both_ways(database)
    # X-Plane now holds FPLX2's t1: the SID, V12 and the RNAV 30 from GVO.
    b.xf.handle(dict(T1_READ, type="plan", reason="edit", gen=30))
    b.run()
    got = block(database)
    assert got["header"] == {"XFDEPRWY": "RW25", "XFSID": "FLOUT5", "XFSIDTR": "RZS",
                             "XFDESRWY": "RW30", "XFAPP": "R30", "XFAPPTR": "GVO"}
    assert [e[0] for e in got["entries"]] == ["KSBA", "RZS", "GVO", "KSMX"]


def test_an_edit_is_taken_in_flight_too(database):
    # Taking X-Plane's plan loads nothing into X-Plane, so FPLX5a's hold
    # does not apply: it crosses in flight, and nothing is sent back.
    b = both_ways(database)
    airspeed(database, ias=120.0)
    edit_in_sim(b)
    b.run()
    accept(database, b, EDITED, seq=4)
    assert b.ops() == ["push"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


def test_our_own_plan_with_a_direct_to_appended_is_not_offered(database):
    b = both_ways(database)
    b.sim.entries.append(dict(BLOSS))
    b.xf.handle(b.sim.body("plan", 20, reason="edit"))
    b.run()
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)


# --------------------------------------------------------------------------
# Done when, case 2: a fix our navdata lacks
# --------------------------------------------------------------------------
def test_an_edit_the_importer_refuses_is_named_and_our_plan_stays(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    refuse(database, b, "XP FIX BLOSS NOT IN 2611")
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == ("XP FIX BLOSS NOT IN 2611", False)
    # Our plan is unchanged, and X-Plane keeps its edit: nothing is sent.
    assert route_ids(database) == ["KSBA", "RZS", "GVO", "KSMX"]
    assert database.read("FPLLDSEQ")[0] == 3
    b.heartbeat(10)
    assert b.ops() == ["push"]
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "RZS", "GVO", "BLOSS", "KSMX"]


def test_the_engine_refusing_the_import_reads_edit_refused(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    # The importer commits, but the engine refuses (FPLLDSEQ stays at 3).
    xfseq = database.read("XFSEQ")[0]
    commit(database, EDITED, seq=4, loaded=False)
    database.write("XFACK", xfseq)
    b.run()
    b.heartbeat(crossfill.IMPORT_LOAD_S + 1)
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == (crossfill.EDIT_REFUSED, False)
    assert b.ops() == ["push"]


def test_no_importer_reads_not_taken(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    b.heartbeat(crossfill.IMPORT_TIMEOUT_S + 1)
    assert b.bus("XFSTAT") == (crossfill.DIFFER, False)
    assert b.bus("XFMSG") == (crossfill.NOT_TAKEN, False)
    assert b.ops() == ["push"]


# --------------------------------------------------------------------------
# Done when, case 3: an edit on both sides at once
# --------------------------------------------------------------------------
def test_a_glass_commit_x_plane_has_not_taken_wins(database):
    b = both_ways(database)
    # The glass commits KSBA GVO KSMX; before the bridge has sent it, the
    # pilot's edit in X-Plane arrives.
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    edit_in_sim(b)
    assert b.bus("XFMSG") == (crossfill.EDIT_LOST, False)
    b.run()
    # Never offered; X-Plane is sent the glass plan, and the loss stays said.
    assert database.read("XFSEQ")[0] == 0
    assert b.ops() == ["push", "push"]
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "GVO", "KSMX"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == (crossfill.EDIT_LOST, False)
    # The next plan sent clears it.
    commit(database, ROUTE, seq=5)
    b.run()
    assert b.ops() == ["push", "push", "push"]
    assert b.bus("XFMSG") == ("", False)


def test_a_glass_commit_after_the_offer_wins(database):
    b = both_ways(database)
    edit_in_sim(b)
    b.run()
    assert block(database)["base"] == 3
    # The glass commits before the importer acts: FPLSEQ is past XFBASE, so
    # the importer refuses with XP EDIT LOST.
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    refuse(database, b, crossfill.EDIT_LOST)
    b.run()
    assert b.ops() == ["push", "push"]
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "GVO", "KSMX"]
    assert route_ids(database) == ["KSBA", "GVO", "KSMX"]
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == (crossfill.EDIT_LOST, False)


def test_a_collision_in_flight_is_lost_and_the_glass_plan_held(database):
    b = both_ways(database)
    airspeed(database, ias=120.0)
    commit(database, [(0, "", ["KSBA"]), (0, "", ["GVO"]), (0, "", ["KSMX"])], seq=4)
    b.run()
    assert b.bus("XFMSG") == ("XP HELD IN FLIGHT", False)
    edit_in_sim(b)
    b.run()
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFMSG") == ("XP EDIT LOST, HELD IN FLIGHT", False)
    airspeed(database, ias=0.0)
    b.run()
    assert [e["id"] for e in b.sim.entries] == ["KSBA", "GVO", "KSMX"]
    assert b.bus("XFMSG") == (crossfill.EDIT_LOST, False)


# --------------------------------------------------------------------------
# The start-up rule (brief 3.2)
# --------------------------------------------------------------------------
def test_at_start_with_no_plan_of_ours_x_planes_is_taken(database):
    database.write("XFILL", 2)
    b = Bridge(database)
    # X-Plane connects holding FPLX2's t1; our engine has nothing loaded.
    b.connect(dict(T1_READ, type="plan", reason="connect", gen=5))
    assert b.ops() == []
    got = block(database)
    assert [e[0] for e in got["entries"]] == ["KSBA", "RZS", "GVO", "KSMX"]
    assert got["base"] == 0
    # The importer builds it from our navdata: FPLX7's t1, SID, V12 and the
    # RNAV 30 by coded ident.
    accept(database, b, T1, seq=1, places=PROC_PLACES)
    # Never quiet: the first sync says what it did.  No push: the content
    # is X-Plane's.
    assert b.ops() == []
    assert b.bus("XFSTAT") == (crossfill.IN_STEP, False)
    assert b.bus("XFMSG") == ("XP TAKEN 4", False)


def test_at_start_send_only_keeps_x_planes_plan_and_says_so(database):
    b = Bridge(database)
    b.connect(dict(T1_READ, type="plan", reason="connect", gen=5))
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFMSG") == ("XP OWN PLAN", False)


def test_at_start_our_plan_wins(database):
    database.write("XFILL", 2)
    b = Bridge(database)
    commit(database, ROUTE, seq=3)
    b.connect(dict(T1_READ, type="plan", reason="connect", gen=5))
    assert b.ops() == ["push"]
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFMSG") == ("XP SENT 4", False)


def test_switching_to_both_ways_takes_x_planes_plan(database):
    b = Bridge(database)
    b.connect(dict(T1_READ, type="plan", reason="connect", gen=5))
    assert database.read("XFSEQ")[0] == 0
    database.write("XFILL", 2)
    b.run()
    assert database.read("XFSEQ")[0] == 1


# --------------------------------------------------------------------------
# Send only, and a database without the block
# --------------------------------------------------------------------------
def test_send_only_still_logs_an_edit_and_offers_nothing(database):
    database.write("XFILL", 1)
    b = Bridge(database)
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    edit_in_sim(b)
    b.run()
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFMSG") == ("XP EDITED IN SIM", False)


def test_without_the_block_both_ways_sends_only(database, monkeypatch):
    monkeypatch.setattr(crossfill, "BACK_KEYS", crossfill.BACK_KEYS + ("XFNOSUCHKEY",))
    database.write("XFILL", 2)
    b = Bridge(database)
    assert not b.xf.back
    b.connect()
    commit(database, ROUTE, seq=3)
    b.run()
    edit_in_sim(b)
    b.run()
    assert database.read("XFSEQ")[0] == 0
    assert b.bus("XFMSG") == ("XP EDITED IN SIM", False)


def test_no_key_description_has_a_semicolon(database):
    """netfix's key report (``@q``) joins a key's description, type, range,
    units and tol with ';', and a client splits it there: a ';' in a
    description shifts every field after it.  An FPLX6 description had one,
    and pyEfis's FIX client then failed on the type of XFfVIA and XFAMSG,
    which hid the whole block (bench rehearsal, 2026-12-13).  The whole
    catalog, since any key can break the same way."""
    bad = [key for key in database.listkeys() if ";" in database.get_raw_item(key).description]
    assert bad == []
