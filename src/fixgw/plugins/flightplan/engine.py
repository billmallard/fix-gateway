#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The flightplan navigation engine (FP2, fix-gateway#23).
#
#  Pure Python -- no fixgw.database dependency -- so it is directly unit
#  testable. fixgw/plugins/flightplan/__init__.py wires this to the FIX
#  database (callbacks in, key writes out) and to disk persistence.
#
#  Spec: makerplane/briefs/flight_plan_plan.md section 3.3 (the maos-workspace
#  repo), Appendix A/C; Bill's ruling of 2026-09-08 makes CDI scaling the full
#  DO-229 lateral behaviour including the approach phase -- there is no
#  VFR-advisory mode.
#
#  PA3 (fix-gateway#27; makerplane/briefs/procedures_and_airways_plan.md
#  section 3.2) widened the route slot from a bare point to a leg: a path
#  terminator, course, distance, altitude/speed constraint and a flags
#  bitfield (FAF/MAP/MAHP/IAF/fly-over/from-procedure) replacing the old
#  single-value FPLfROLE.
#
#  PA4 (fix-gateway#28; section 2/9 of the same brief) adds the Tier-1 leg
#  types -- IF/TF/CF/DF are 70% of approach legs and 91% of SID/STAR legs,
#  all great-circle or course-to-a-point geometry this engine already had
#  (IF/TF/DF fly the prior fix to this fix exactly as the old implicit-TF
#  engine always did; CF is the one that needs a real published course
#  rather than a computed bearing, _leg_from_anchor below) -- and the
#  guardrail-1 safety gate: a leg whose path terminator this engine cannot
#  fly rejects the WHOLE route, never a silent coercion to TF and never a
#  partial load (unsupported_leg_reason, raised from load_route as
#  RouteRejected). Vector legs (VA/VM/FM/VI -- a SID/STAR problem, not an
#  approach one) cannot be flown by the box at all; guardrail 4 makes
#  reaching one a SUSP annunciated VECTORS, never an invented heading.
#
#  PA13 (fix-gateway#29; section 2/6/9 of the same brief) adds the Tier-2
#  leg types the brief phased out of PA4: RF/AF constant-radius arcs
#  (_arc_geometry -- real circular geometry, not a straight-line trick),
#  CA/FA altitude-terminated legs (course held until a live altitude input
#  crosses the coded constraint, never a distance guess -- _leg_geometry's
#  course-anchor branch, extended from CF), and HM/HF/HA holds plus PI
#  procedure turns (_advance_hold_or_pt) -- the inbound leg reuses the exact
#  CF anchor trick. A PI's outbound leg is a synthetic point on the coded
#  reciprocal +-45 deg. A hold (fix-gateway#45) flies its AIM 5-3-8 entry
#  and then the racetrack, turns included (_hold_geometry). VA stays a vector leg (PT_VECTOR,
#  unchanged): it has no fix to fly to or from, only a heading, and
#  guardrail 4 ("the box does not invent a heading") already covers it --
#  moving it to Tier 2 would soften, not shrink, the rejected set. See
#  doc/plugins/flightplan.md for the full behaviour writeup and the scoping
#  decisions.
#
#  RS1 (fix-gateway#39; makerplane/briefs/route_segments_plan.md sections 3
#  and 5) makes route segments first-class: every slot carries FPLfSGI, a
#  1-based index into a segment table (FPLS1..100: kind, ident, entry/exit
#  fix, first/last slot -- as many rows as there are slots), replacing PA3's kind-only FPLfSEG and the
#  block-level FPLDPID/FPLSTARID/FPLAPRID. The engine still sequences legs
#  exactly as before; it validates the table on every commit
#  (segment_integrity_reason, the same whole-commit rejection as an
#  unsupported leg), reports the active segment and the distance left in it,
#  and persists the table with the route.
#
#  OBS2 (AER-6084; makerplane/briefs/gps_obs_mode.md) adds GPS OBS mode: a
#  pilot course through the active waypoint (FPLCMD OBS <deg>, FPLSTATE 4).
#  The needle measures from that course line, TO/FROM follows the geometry
#  and nothing sequences until the pilot cancels it (OBS OFF) or activates
#  something else: Garmin's rule, Bill's ruling on packet AER-6048.
#
#  FUELRING4 (fix-gateway#681; pyEfis docs/fuel_range_rings.md sections 3.2
#  and 7, Bill's ruling of 2026-12-25 on packet AER-8899) gives the plan its
#  flight rules and its alternate (FPLCMD RULES, ALTN): the fuel plugin picks
#  the reserve from them. The engine has no navdata, so the panel resolves
#  the alternate's ident and sends its position, as for a direct-to. Both are
#  persisted with the plan and cleared with it, and nothing the engine flies
#  depends on them.

import calendar
import math
import time

from fixgw import command_line, geo
from fixgw.plugins.flightplan import vertical as vnav

# The FPLCMD verbs, one Engine._dispatch branch each.
VERBS = ("ACT", "DTO", "DTOX", "SUSP", "RESUME", "SCALE", "OBS", "RAIM", "RULES", "ALTN")

# The verbs that activate the plan, or a direct-to: each starts an automatic
# RAIM prediction (RAIM3). RAIM itself changes nothing the engine flies.
ACTIVATING_VERBS = ("ACT", "DTO", "DTOX")

# --- FPLRULES (FUELRING4) -------------------------------------------------
RULES_UNSET = 0
RULES_VFR = 1
RULES_IFR = 2
RULES_WORDS = {"VFR": RULES_VFR, "IFR": RULES_IFR}

# --- FPLfTYPE -------------------------------------------------------------
TYPE_UNKNOWN = 0
TYPE_AIRPORT = 1
TYPE_VOR = 2
TYPE_NDB = 3
TYPE_FIX = 4
TYPE_USER = 5
TYPE_MAPPOINT = 6

# --- FPLSfKIND (RS1) ---------------------------------------------------------
SEGKIND_WAYPOINT = 0   # one waypoint the pilot entered -- not a Direct-To
SEGKIND_AIRWAY = 1
SEGKIND_DEPARTURE = 2
SEGKIND_ARRIVAL = 3
SEGKIND_APPROACH = 4
SEGKIND_MISSED = 5
SEGKINDS = frozenset(range(SEGKIND_WAYPOINT, SEGKIND_MISSED + 1))

SEG_ID_MAX = 24      # FPLSfID length limit
# A procedure row's coded ident, transition and runway (FPLX7): the segment
# table fields FPLSfPID/TRN/RWY, optional in the database.
PROC_FIELDS = ("PID", "TRN", "RWY")

# --- FPLfFLAGS ---------------------------------------------------------
FLAG_FLYOVER = 0x01
FLAG_IAF = 0x02
FLAG_FAF = 0x04
FLAG_MAP = 0x08
FLAG_MAHP = 0x10
FLAG_FROM_PROCEDURE = 0x20

# --- FPLfPT ------------------------------------------------------------
PT_DEFAULT = "TF"  # the enroute/point-list default: a great-circle leg

# --- Tier-1 leg-type support (PA4) --------------------------------------
# Measured over FAACIFP18 (procedures_and_airways_plan.md section 2): IF +
# TF + CF + DF is 70% of approach legs and 91% of SID/STAR legs, and all
# four are great-circle or course-to-a-point geometry the engine already
# has -- IF/TF/DF fly the prior fix to this fix exactly as the old
# implicit-TF engine always did (no code change), CF needs the leg's
# published course rather than a computed bearing (_leg_from_anchor).
PT_TIER1 = frozenset({"IF", "TF", "CF", "DF"})

# Vector legs cannot be flown by the box at all -- they terminate on pilot
# or ATC action, never on geometry (a SID/STAR problem: VA/VM/FM/VI are
# 6,705 SID/STAR legs, essentially zero approach legs). Guardrail 4: a
# vector leg is a SUSP annunciated VECTORS, and the box never invents a
# heading for it.
PT_VECTOR = frozenset({"VA", "VM", "FM", "VI"})

# MISSHDG1 (fix-gateway#899): a heading the procedure codes, and whose end it
# codes too, is flown. In a missed approach a VI or a VA followed by a CF is a
# heading leg (_heading_leg): turn the coded way to the coded heading, hold
# it, and join the CF where the heading meets its course (a VI) or at the
# altitude (a VA). 1,121 of the 1,134 heading legs in cycle 2613's missed
# approaches are a VI then a CF. Every other vector leg -- a VM or FM, which
# end on ATC's word, a heading leg followed by anything else, and every
# heading leg outside a missed approach -- stays guardrail 4's VECTORS.
PT_HEADING = frozenset({"VI", "VA"})
# The coded turn directions a heading leg may carry: "" and "E" (either) are
# the short way. Anything else leaves the leg VECTORS, never a guessed turn.
HDG_TURNS = frozenset({"", "L", "R", "E"})
# The track is steady enough to judge the intercept from once it has stayed
# within HDG_STEADY_DEG for HDG_STEADY_S, within HDG_DRIFT_MAX_DEG of the
# heading: the drift of 25 kt of wind at 60 kt is 25 deg. Before that the
# airplane is still turning to the heading, and nothing is judged from it.
HDG_STEADY_S = 3.0
HDG_STEADY_DEG = 2.0
HDG_DRIFT_MAX_DEG = 30.0
# A track that is not that quiet (chop, a loose heading hold, a drift over
# 30 deg) is judged from its mean once it has settled: the circular means of
# the last two HDG_SETTLED_S / 2 halves within HDG_SETTLED_DEG, which a turn
# at 3 deg/s never is (Safety and Compliance, AER-9651, R1).
HDG_SETTLED_S = 10.0
HDG_SETTLED_DEG = 5.0
# And in any case: HDG_JUDGE_MAX_S into the heading leg's hold, a leg that
# has not closed on its course at all over the last HDG_CLOSING_S is judged
# DIVERGING, settled or not.
HDG_JUDGE_MAX_S = 120.0
HDG_CLOSING_S = 20.0
# The coded turn is owed (FPLTURN) while the heading is more than this the
# coded way round from the track. Nearer, the short way is the coded way
# whatever the drift (180 less HDG_DRIFT_MAX_DEG).
HDG_TURN_OWED_DEG = 180.0 - HDG_DRIFT_MAX_DEG
# Within this of the course, on an intercept of at most HDG_JOIN_MAX_DEG, the
# heading leg has met the course: NAV's intercept is then at most 23 deg at
# 130 kt, with no overshoot. 35 of cycle 2613's VI legs are within 5 deg of
# their CF's course, most straight on from the runway (KABE ILS 06: heading
# 063, then 063 to MUDRE), and the heading would never cross it.
HDG_JOIN_NM = 0.3
HDG_JOIN_MAX_DEG = 45.0
# The widest coded intercept in cycle 2613's missed approaches is 150 deg
# (KANB ILS 05: heading 110, then 260); 10 deg more for the drift. Past it
# the heading leg does not join, and says so. Up to it the turn onto the
# course is flown fly-by, MAX_FLYBY_TURN_DEG or not (_heading_join).
HDG_INTERCEPT_MAX_DEG = 160.0

# --- Tier-2 leg-type support (PA13) --------------------------------------
# Measured over FAACIFP18 (procedures_and_airways_plan.md section 2): holds
# are 16,915 approach legs (13%) and arcs 2,603 (2%) -- real, not Tier 1,
# and now flown rather than blanket-rejected.
PT_ARC = frozenset({"RF", "AF"})          # constant-radius arc to a fix
PT_ALT_TERM = frozenset({"CA", "FA"})     # course/fix held until an altitude
PT_HOLD = frozenset({"HM", "HF", "HA"})   # hold: manual / single-circuit / to-altitude
PT_PROC_TURN = frozenset({"PI"})          # 45/180 procedure turn
PT_TIER2 = PT_ARC | PT_ALT_TERM | PT_HOLD | PT_PROC_TURN

# CALEG1 (fix-gateway#849): a CA/FA leg or an HA hold counts its altitude
# reached this far short of it. An autopilot told to level at the coded
# altitude can settle a few feet short; with no band the leg never ends and
# NAV flies its course on. Neither the Garmin GTN Xi nor the Avidyne IFD5XX
# pilot's guide publishes a band, and AC 20-138D and FAA-H-8083-16B name the
# legs without one. 20 ft is the altimeter's own allowed scale error from
# sea level to 1,000 ft, the smallest anywhere in 14 CFR 43 App. E Table I
# (30 ft at 2,000-3,000 ft). Climbing at 500 fpm it starts the turn 2.4 s early.
ALT_TERM_BAND_FT = 20.0

# Every path terminator this engine will load.
PT_SUPPORTED = PT_TIER1 | PT_VECTOR | PT_TIER2

# Distance behind a CF leg's fix, along the reciprocal of its published
# course, used to synthesize a FROM anchor so the existing great-circle
# cross-track/along-track math (built for a real fix-to-fix leg) applies
# unchanged to a course-to-a-fix leg. Comfortably beyond any real
# interception distance without courting antipodal weirdness. PA13 reuses
# this same trick for CA (course-to-altitude) and for the inbound leg of a
# hold/procedure-turn -- both are, geometrically, "hold course into this
# fix" exactly like CF.
CF_VIRTUAL_FROM_NM = 50.0

# A hold/PT slot whose fix is within this of the point just sequenced past
# is coded at that same fix (TF X, HM X): its fix has already been reached,
# so it starts on its outbound leg rather than on a zero-length leg to the
# fix (fix-gateway#44). Well under any real distance between two fixes.
COINCIDENT_FIX_NM = 0.01

# A fly-by course change below this has no arc to measure cross-track from
# (AER-4715): the arc would be its two legs to within a few feet, and its
# centre is 0/0 at a straight-through fix.
ARC_MIN_DEG = 0.5
# The largest course change flown fly-by (TURN2, AER-4760). Doc 9613 and
# AC 90-105A define fly-by transitions only up to 120 deg below FL195; a
# larger turn (a pilot-built reversal) is flown as a fly-over: no
# anticipation, sequenced abeam, needle from the next leg (brief 3.3.1 row 3).
MAX_FLYBY_TURN_DEG = 120.0
# TURN2b (AER-5324): such a turn also sequences where the aircraft, turned
# back short of the fix, has passed its closest approach to it -- within the
# lead a fly-by turn would have taken (turn_anticipation_nm at the full
# course change). The distance must open by this much past the closest
# point, so position noise does not read as the turn back.
REVERSAL_PASSED_NM = 0.05

# --- Hold entries and racetrack (fix-gateway#45) ----------------------------
# AIM 5-3-8 (the Instrument Flying Handbook, FAA-H-8083-15B ch. 10, still
# cites it as 5-3-7): a line through the fix at 70 deg to the holding course
# splits the arrivals into a parallel sector (110 deg), a teardrop sector
# (70 deg) and a direct sector (180 deg). Parallel and teardrop fly an
# entry leg for one minute -- the teardrop 30 deg off the outbound course
# toward the holding side -- then turn back to the inbound course.
HOLD_ENTRY_DIRECT = "DIRECT"
HOLD_ENTRY_TEARDROP = "TEARDROP"
HOLD_ENTRY_PARALLEL = "PARALLEL"
HOLD_TEARDROP_SECTOR_DEG = 70.0
HOLD_PARALLEL_SECTOR_DEG = 110.0
HOLD_TEARDROP_OFFSET_DEG = 30.0
HOLD_ENTRY_LEG_S = 60.0
# A hold turn sweeps 180 deg. Its start can be read a little short of the
# start radial (an entry that reaches the fix at an angle), so only a
# remaining sweep beyond this is "past the end of the turn".
HOLD_TURN_AHEAD_MAX_DEG = 270.0
# --- PI procedure turn (PTURN1) ---------------------------------------------
# AIM 5-4-9 a.1: where the turn starts and its rate are the pilot's choice,
# "limited by the charted remain within xx NM distance". These are the usual
# timings, at the GS the turn is started at; the outbound one is shortened so
# the whole turn stays PT_MARGIN_NM inside the coded distance. A 5 nm distance,
# charted for Category A and helicopters only (FAA-H-8083-16B ch. 4), does not
# hold a turn at 200 kt: the smallest turn is flown.
PT_OUTBOUND_S = 120.0
PT_45_LEG_S = 60.0
PT_MARGIN_NM = 0.5
PT_MIN_GS_KT = 60.0   # floor for the GS the turn is sized from
PT_OFFSET_DEG = 45.0
# A CF course further than this from the one the PI's own coding gives is not
# the course this turn joins. The widest in CIFP cycle 2613 is 12.3 deg.
PT_INBOUND_TOLERANCE_DEG = 15.0

HOLD_MIN_NM = 0.1   # floor for the turn radius and entry leg at a near-zero GS


def hold_entry(inbound_true, turn, arrival_true):
    """The AIM 5-3-8 entry for a hold with this inbound course (true) and
    turn direction, reached on arrival_true (the track into the fix, true).

    Measured from the outbound course, an arrival that turns up to 70 deg
    toward the holding side is a teardrop, one that turns up to 110 deg
    away from it a parallel, and every other arrival a direct entry. The
    holding side is right of the inbound course for a right-turn hold, so
    seen along the outbound course it is on the left; a left-turn hold is
    the mirror image."""
    outbound_true = geo.wrap360(inbound_true + 180.0)
    rel = (arrival_true - outbound_true + 180.0) % 360.0 - 180.0   # + is right of outbound
    toward_holding_side = rel if turn == "L" else -rel
    if 0.0 <= toward_holding_side <= HOLD_TEARDROP_SECTOR_DEG:
        return HOLD_ENTRY_TEARDROP
    if -HOLD_PARALLEL_SECTOR_DEG <= toward_holding_side < 0.0:
        return HOLD_ENTRY_PARALLEL
    return HOLD_ENTRY_DIRECT


def unsupported_leg_reason(waypoints):
    """None if every leg's path terminator is one this engine can fly, and
    (PA13) every Tier-2 leg carries the fields its geometry needs;
    otherwise a <=64-char FPLMSG reason naming the first offender.

    Guardrail 1: an unsupported leg type rejects the WHOLE procedure, with
    a reason on FPLMSG -- never a silent coercion to TF, never a partial
    load. The most important test in PA4 is this one, run negative. PA13
    extends the same rule to a *supported* Tier-2 type whose coded data is
    incomplete (e.g. an arc with no center, a hold with no turn direction)
    -- flying it would mean inventing a center, a radius or a turn
    direction, which is exactly what guardrail 1 forbids for an
    unrecognized terminator; incomplete data for a recognized one is no
    safer a guess.
    """
    for i, w in enumerate(waypoints, start=1):
        ident = w.id or f"SLOT{i}"
        if w.pt not in PT_SUPPORTED:
            return f"UNSUPP {w.pt or '??'} {ident}"[:64]
        try:
            charted_variation_deg(w)
        except ValueError:
            return f"BADVAR {w.pt} {ident}"[:64]
        bad = _tier2_data_reason(w)
        if bad is not None:
            return f"{bad} {w.pt} {ident}"[:64]
    return None


def charted_variation_deg(w):
    """The variation slot w's coded course was charted in (FPLfCRSVAR,
    CRSVAR2): degrees, positive west like MAGVAR, or None when the editor
    gave none (""), and the course is made true with the live MAGVAR as it
    always was. 0.0 is a value, not none: the agonic line's airports are
    coded E0000. Raises ValueError for text that is not a number in
    -180..180; unsupported_leg_reason rejects the route for it (BADVAR)
    rather than guess."""
    if w.crsvar == "":
        return None
    var = float(w.crsvar)
    if not -180.0 <= var <= 180.0:
        raise ValueError(w.crsvar)
    return var


def course_true(w, magvar_deg, course=None):
    """A magnetic course from slot w -- its own coded course, or course,
    read off w -- made true with the variation w was charted in, else the
    live magvar_deg (CRSVAR2). The one conversion of a coded course to
    true; the engine's outputs stay true plus the live MAGVAR."""
    var = charted_variation_deg(w)
    return geo.wrap360((w.crs if course is None else course) - (magvar_deg if var is None else var))


def _tier2_data_reason(w):
    """None if a Tier-2 leg's type-specific fields are complete enough to
    fly without inventing anything; otherwise a short FPLMSG reason code.
    A DF (Tier 1) is checked here too: it may carry a turn direction, and
    one the engine cannot read rejects the route rather than being flown
    the short way (AER-4541)."""
    if w.pt == "DF":
        if w.turn not in DF_TURNS:
            return "BADTURN"
    elif w.pt in PT_ARC:
        if w.turn not in ("L", "R"):
            return "BADTURN"
        if w.dst <= 0.0:
            return "BADRADIUS"
        if w.ctrlat == 0.0 and w.ctrlon == 0.0:
            return "BADCENTER"
    elif w.pt in PT_ALT_TERM:
        if _parse_alt_constraint(w.alt) is None:
            return "BADALT"
    elif w.pt in PT_HOLD:
        if w.turn not in ("L", "R"):
            return "BADTURN"
        if w.dst <= 0.0:
            return "BADLEGLEN"
        if w.pt == "HA" and _parse_alt_constraint(w.alt) is None:
            return "BADALT"
    elif w.pt in PT_PROC_TURN:
        if w.turn not in ("L", "R"):
            return "BADTURN"
        if w.dst <= 0.0:
            return "BADLEGLEN"
    return None


def _parse_alt_constraint(alt_desc):
    """Parse FPLfALT's packed guide notation into (threshold_ft,
    at_or_above) -- the termination test for an altitude-terminated leg
    (CA/FA) or an HA hold: "reached" is alt_ft >= threshold if
    at_or_above else alt_ft <= threshold, to within ALT_TERM_BAND_FT
    (_alt_reached_wp). None if alt_desc does not carry
    a form this engine can evaluate (including "" -- a CA/FA/HA leg with
    no altitude at all has no way to terminate, which unsupported_leg_reason
    treats as incomplete data, not a free pass). "B lo,hi" (between) uses
    the lower bound -- the first one reached climbing or descending into
    it -- since a single-leg altitude termination has no way to express
    "stop somewhere in this band" more precisely than that.
    """
    if not alt_desc:
        return None
    sign, rest = alt_desc[0], alt_desc[1:]
    try:
        if sign == "+":
            return float(rest), True
        if sign == "-":
            return float(rest), False
        if sign == "@":
            return float(rest), True
        if sign == "B":
            lo, _hi = rest.split(",")
            return float(lo), True
    except ValueError:
        return None
    return None


def _alt_reached_wp(w, alt_ft):
    parsed = _parse_alt_constraint(w.alt)
    if parsed is None:
        return False
    threshold, at_or_above = parsed
    if at_or_above:
        return alt_ft >= threshold - ALT_TERM_BAND_FT
    return alt_ft <= threshold + ALT_TERM_BAND_FT


def segment_integrity_reason(waypoints, segments):
    """None if the segment table (RS1) is consistent with the slots;
    otherwise a <=64-char FPLMSG reason naming the first offender.

    Guardrail 1, applied to route meaning rather than leg geometry: a
    table that does not describe the slots exactly rejects the WHOLE
    commit. The rules, in the order they are checked:

    - FPLSEGCNT is 0 for an empty route and 1..FPLCOUNT otherwise
      (SEGCNT). The table has as many rows as the slot block (both are
      indexed by `f`), so it can never be the limit; only the slot count is.
    - Every slot's FPLfSGI is 1..FPLSEGCNT (SEGSGI).
    - Slots of a segment are contiguous (SEGNONCONTIG), and segments
      appear in table order with none skipped: slot 1 is in segment 1 and
      each slot is in the same segment as the one before it or the next
      (SEGORDER). Together with SEGSGI this is "every slot belongs to
      exactly one segment, and the table is the route's order".
    - FPLSkKIND is 0..5 (SEGKIND).
    - FPLSkFIRST/FPLSkLAST equal the first and last slot whose FPLfSGI
      is k (SEGRANGE).
    - FPLSkENT/FPLSkEXT equal the FPLfID of that first/last slot (SEGENT,
      SEGEXT).
    - A waypoint row holds exactly one slot -- one row per entered
      waypoint (Bill, 2026-10-26) -- and an airway at least 2, its entry
      and exit fixes (SEGLEN).
    - FPLSkID is at most 24 chars, empty for a waypoint row and present
      for an airway (SEGID).
    """
    n = len(waypoints)
    cnt = len(segments)
    if (n == 0 and cnt != 0) or (n > 0 and not 1 <= cnt <= n):
        return f"SEGCNT {cnt}"

    for i, w in enumerate(waypoints, start=1):
        if not 1 <= w.sgi <= cnt:
            return f"SEGSGI {i} {w.id or f'SLOT{i}'} {w.sgi}"[:64]

    seen_closed = set()
    prev = 0
    for i, w in enumerate(waypoints, start=1):
        k = w.sgi
        if k == prev:
            continue
        if k in seen_closed:
            return f"SEGNONCONTIG S{k} {w.id or f'SLOT{i}'}"[:64]
        if k != prev + 1:
            return f"SEGORDER S{k} {w.id or f'SLOT{i}'}"[:64]
        if prev:
            seen_closed.add(prev)
        prev = k
    if n and prev != cnt:
        return f"SEGORDER S{prev + 1} UNUSED"

    first = {}
    last = {}
    for i, w in enumerate(waypoints, start=1):
        first.setdefault(w.sgi, i)
        last[w.sgi] = i

    for k, seg in enumerate(segments, start=1):
        if seg.kind not in SEGKINDS:
            return f"SEGKIND S{k} {seg.kind}"
        if seg.first != first[k] or seg.last != last[k]:
            return f"SEGRANGE S{k} {seg.first}-{seg.last}"[:64]
        if seg.ent != waypoints[seg.first - 1].id:
            return f"SEGENT S{k} {seg.ent or '??'}"[:64]
        if seg.ext != waypoints[seg.last - 1].id:
            return f"SEGEXT S{k} {seg.ext or '??'}"[:64]
        legs = seg.last - seg.first + 1
        if (seg.kind == SEGKIND_AIRWAY and legs < 2) or (seg.kind == SEGKIND_WAYPOINT and legs != 1):
            return f"SEGLEN S{k} {seg.id or '-'} {legs}"[:64]
        if (
            len(seg.id) > SEG_ID_MAX
            or (seg.kind == SEGKIND_WAYPOINT and seg.id)
            or (seg.kind == SEGKIND_AIRWAY and not seg.id)
        ):
            return f"SEGID S{k} {seg.id or '-'}"[:64]
    return None


def waypoint_segments(waypoints):
    """Describe a plain point list as RS1 segments: one waypoint row per
    slot. Sets each waypoint's sgi to its own slot number and returns the
    matching table. Used to migrate a pre-RS1 persisted plan, which carried
    no segment table; a waypoint row claims nothing about airways or
    procedures, so it adds no meaning the old file did not have."""
    segments = []
    for i, w in enumerate(waypoints, start=1):
        w.sgi = i
        segments.append(Segment(SEGKIND_WAYPOINT, "", w.id, w.id, i, i))
    return segments


# --- FPLSTATE ------------------------------------------------------------
STATE_NONE = 0
STATE_LEG = 1
STATE_DIRECT = 2
STATE_SUSP = 3
STATE_OBS = 4   # OBS2 (AER-6084): a pilot course through the TO waypoint

# --- Tier-2 internal sub-leg phase (PA13; not on the wire, persisted only
# for restart continuity) -- HM/HF/HA/PI fly the sub-legs below around the
# fix; FA flies to the fix, then continues on
# course past it. None means "flying the initial approach to the fix" for
# all of these (indistinguishable from a plain DF/TF arrival).
LEGPHASE_OUTBOUND = "OUTBOUND"
LEGPHASE_INBOUND = "INBOUND"
LEGPHASE_FA_COURSE = "FA_COURSE"
# A hold (fix-gateway#45) also has a parallel/teardrop entry leg and the
# two 180 deg turns of its racetrack: fix -> [ENTRY -> INBOUND -> fix] ->
# TURN_OUT -> OUTBOUND -> TURN_IN -> INBOUND -> fix -> TURN_OUT ...
LEGPHASE_ENTRY = "ENTRY"
LEGPHASE_TURN_OUT = "TURN_OUT"
LEGPHASE_TURN_IN = "TURN_IN"
# A PI (PTURN1) flies the charted 45/180 turn: fix -> OUTBOUND on the
# reciprocal of the inbound course -> PT_OUT on the coded course, 45 deg off
# it -> PT_REVERSE, the 180 back in the coded direction -> PT_IN, 45 deg to
# the inbound course -> INBOUND (or the CF that follows, _pt_next_fix_out_nm).
LEGPHASE_PT_OUT = "PT_OUT"
LEGPHASE_PT_REVERSE = "PT_REVERSE"
LEGPHASE_PT_IN = "PT_IN"
LEGPHASES_PT = frozenset({LEGPHASE_OUTBOUND, LEGPHASE_PT_OUT, LEGPHASE_PT_REVERSE,
                          LEGPHASE_PT_IN, LEGPHASE_INBOUND})
LEGPHASES_PATTERN = frozenset({LEGPHASE_ENTRY, LEGPHASE_TURN_OUT, LEGPHASE_OUTBOUND,
                               LEGPHASE_TURN_IN, LEGPHASE_INBOUND})
# A DF whose turn direction is coded (AER-4541) starts with a turn that way:
# a circle from where the leg began, tangent to the track the aircraft
# arrived on, until the tangent from it points at the fix. Then the leg is
# the great circle from that tangent point (_df_turn_start).
LEGPHASE_DF_TURN = "DF_TURN"
# A heading leg (MISSHDG1): None while the coded turn to the heading is still
# owed, HDG_HOLD once the track is within the short way of it (it is never
# owed again, so a drift or an overshoot past the heading never reads as a
# 330 deg turn), and HDG_NO_INTC once the heading was found not to meet the
# course: from then on the leg is VECTORS, until the pilot activates a leg.
LEGPHASE_HDG_HOLD = "HDG_HOLD"
LEGPHASE_HDG_NO_INTC = "HDG_NO_INTC"

# FPLfTURN values a DF may carry (AER-4541). A DF's turn direction is
# optional: "" is the short way, and so is "E" (ARINC 424 "either", coded on
# 2 SID DFs in cycle 2611). Anything else is BADTURN.
DF_TURNS = frozenset({"", "L", "R", "E"})

# --- FPLAPR ----------------------------------------------------------------
APR_NONE = 0
APR_ARMED = 1
APR_ACTIVE = 2
APR_MISSED = 3

# --- FPLTF -----------------------------------------------------------------
TF_OFF = 0
TF_TO = 1
TF_FROM = 2

TERMINAL_NM_DEFAULT = 30.0
APPROACH_RAMP_NM_DEFAULT = 2.0
TURN_RATE_DEG_S_DEFAULT = 3.0
# TURN1 (AER-4759): fly-by turns are sized from a nominal 15 deg bank, the
# figure every Garmin guide that states one gives ("smooths adjacent leg
# transitions based upon a nominal 15 deg bank angle"). Hold turns stay at
# standard rate, bounded at 25 deg of bank (AIM 5-3-8).
TURN_BANK_DEG_DEFAULT = 15.0
HOLD_BANK_MAX_DEG = 25.0
# ROLLIN1 (fix-gateway#719): the guidance computer rolls into a turn at this
# rate (fixgw.plugins.guidance.laws.ROLL_RATE_DPS), so a fly-by turn starts
# early by the roll-in lead (roll_in_lead_nm). 0 turns the lead off.
ROLL_RATE_DPS_DEFAULT = 5.0
# R = GS^2 / (G_KT2_PER_NM tan(bank)): g = 9.80665 m/s^2 in kt^2 per nm,
# 3600^2 * 9.80665 / 1852 (FAA Order 8260.58D formula 1-2-10's 68625.4).
G_KT2_PER_NM = 3600.0 ** 2 * 9.80665 / 1852.0
ALERT_S_DEFAULT = 10.0
HAL_NM_DEFAULT = {"enr": 2.0, "term": 1.0, "lnav": 0.3}
# How long after the fix it was computed from a position may still drive
# guidance (AER-4217). Measured from the fix (the time LAT/LONG were written),
# not from the last cycle that saw them, and not stacked on the database tol.
# The slowest navigation source we take is a 1 Hz receiver (NMEA GGA/RMC, a
# gpsd TPV per 1 Hz epoch); 2.0 s is one whole missed epoch plus a full epoch
# of delivery jitter, so the second consecutive missing fix flags. It matches
# the 2 s tol the database already gives GPS_FIX_TYPE and GPS_ACCURACY_HORIZ,
# which arrive in the same receiver message. Frozen-position error at the bound
# is ground speed x 2 s: 0.08 nm at 150 kt.
POSITION_TIMEOUT_S = 2.0
DTO_MATCH_TOLERANCE_DEG = 0.001
DIRECT_TO_NEEDS_POSITION_REASON = "NO POSITION"
# OBS2 refusals (FPLMSG). Garmin: "OBS not available" with no active waypoint
# or no position (GNS 430W p.186), and "Cannot be set for final approach
# course or published holding patterns" (p.198).
OBS_NO_WPT_REASON = "OBS N/A NO WPT"
OBS_NO_POSITION_REASON = "OBS N/A NO POSITION"
OBS_FINAL_REASON = "OBS N/A FINAL APPROACH"
OBS_HOLD_REASON = "OBS N/A HOLD"
OBS_PROC_TURN_REASON = "OBS N/A PROC TURN"
OBS_VECTORS_REASON = "OBS N/A VECTORS"
OBS_NO_FIX_REASON = "OBS N/A NO FIX"
# AER-6144: the installed database/flightplan.yaml caps FPLSTATE below
# STATE_OBS (a config dir from before OBS2), so the bus would clamp OBS to
# SUSP. Refused rather than flown under the wrong annunciation.
OBS_DATABASE_REASON = "OBS N/A DATABASE"

# RAIM3 (AER-8027): FPLCMD RAIM refusals.
RAIM_NO_WPT_REASON = "RAIM N/A NO WPT"     # no destination, or an ident not in the plan nor staged
RAIM_BAD_TIME_REASON = "RAIM N/A BAD TIME"  # not epoch seconds nor YYYY-MM-DDTHH:MM[:SS]Z
RAIM_DATABASE_REASON = "RAIM N/A DATABASE"  # the installed database has no RAIM keys
# HOLDFIX0 (AER-6165): a commit that does not keep the active leg drops the
# activation, as every commit did before, and says why on FPLMSG (Bill,
# 2026-11-20, packet AER-6048).
ACTIVE_LEG_REMOVED_REASON = "ACTIVE LEG REMOVED"      # the TO fix is gone
ACTIVE_LEG_CHANGED_REASON = "ACTIVE LEG CHANGED"      # TO fix kept, its FROM or its path is not
ACTIVE_LEG_AMBIGUOUS_REASON = "ACTIVE LEG AMBIGUOUS"  # the leg is in the plan more than once
# ACT on a DF with a coded turn (Bill, AER-6294): refused, pointing the pilot
# to Direct-To, where the coded turn cannot be flown as ruled. The aircraft
# has already turned toward the fix (it is within ACT_DF_TURNED_DEG of the
# nose, on the side away from the coded turn), there is no good TRACK to
# turn from, or the fix is inside the turn's circle.
ACT_DF_TURNED_DEG = 90.0
ACT_DF_TURNED_REASON = "ACT N/A TURNED"
ACT_DF_NO_TRACK_REASON = "ACT N/A NO TRACK"
ACT_DF_TOO_CLOSE_REASON = "ACT N/A TOO CLOSE"
# MISSHDG1: why a heading leg will not meet the course it joins (FPLMSG,
# "HDG 340 NO INTERCEPT BZM: PAST FIX"). The leg then reads VECTORS.
HDG_NO_INTERCEPT_MSG = "HDG {hdg:03.0f} NO INTERCEPT {fix}: {why}"
HDG_PAST_FIX = "PAST FIX"          # abeam the fix, or the track meets the course past it
HDG_DIVERGING = "DIVERGING"        # the track is parallel to the course or leads away from it
HDG_TOO_WIDE = "TOO WIDE"          # past HDG_INTERCEPT_MAX_DEG
HDG_WRONG_TURN = "WRONG TURN"      # the turn onto the course is not the CF's coded one


class Waypoint:
    """A route slot -- a leg (PA3): a point (id/lat/lon/type) plus the leg
    that terminates on it (path terminator, course, distance, altitude/speed
    constraint, flags) and, since RS1, the 1-based index of the segment it
    belongs to (sgi, FPLfSGI). See doc/flightplan_keys.md for the wire
    encoding this mirrors 1:1.

    PA13 adds ctrlat/ctrlon (an RF/AF arc's center point) and turn (the "L"/
    "R" turn direction an arc, hold or procedure turn needs and a Tier-1 leg
    never did) -- the two fields PA3 scoped out of the leg struct as "rare"
    before Tier 2 existed to need them (procedures_and_airways_plan.md
    section 3.2).

    CRSVAR2 adds crsvar, FPLfCRSVAR as the editor wrote it: the variation
    crs was charted in ("" none; charted_variation_deg reads it).
    """

    __slots__ = ("id", "lat", "lon", "type", "pt", "crs", "dst", "alt", "spd", "sgi", "flags",
                 "ctrlat", "ctrlon", "turn", "crsvar")

    def __init__(self, id="", lat=0.0, lon=0.0, type=TYPE_UNKNOWN, pt=PT_DEFAULT,
                 crs=0.0, dst=0.0, alt="", spd=0, sgi=0, flags=0,
                 ctrlat=0.0, ctrlon=0.0, turn="", crsvar=""):
        self.id = id
        self.lat = lat
        self.lon = lon
        self.type = type
        self.pt = pt
        self.crs = crs
        self.dst = dst
        self.alt = alt
        self.spd = spd
        self.sgi = sgi
        self.flags = flags
        self.ctrlat = ctrlat
        self.ctrlon = ctrlon
        self.turn = turn
        self.crsvar = crsvar

    def to_dict(self):
        return {
            "id": self.id, "lat": self.lat, "lon": self.lon, "type": self.type,
            "pt": self.pt, "crs": self.crs, "dst": self.dst, "alt": self.alt,
            "spd": self.spd, "sgi": self.sgi, "flags": self.flags,
            "ctrlat": self.ctrlat, "ctrlon": self.ctrlon, "turn": self.turn,
            "crsvar": self.crsvar,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            d.get("id", ""), d.get("lat", 0.0), d.get("lon", 0.0), d.get("type", TYPE_UNKNOWN),
            d.get("pt", PT_DEFAULT), d.get("crs", 0.0), d.get("dst", 0.0), d.get("alt", ""),
            d.get("spd", 0), d.get("sgi", 0), d.get("flags", 0),
            d.get("ctrlat", 0.0), d.get("ctrlon", 0.0), d.get("turn", ""),
            d.get("crsvar", ""),
        )


class Segment:
    """A route segment (RS1): one row of the FPLS1..100 table. kind is
    SEGKIND_*, id the airway or procedure ident ("" for a waypoint), ent/ext the
    entry and exit fix idents, first/last the 1-based slot range. The legs
    themselves stay in the slot block; this says where they came from.
    pid/trn/rwy are a procedure's coded ident, transition and runway
    (FPLX7): carried, persisted and republished, never checked or flown."""

    __slots__ = ("kind", "id", "ent", "ext", "first", "last", "pid", "trn", "rwy")

    def __init__(self, kind=SEGKIND_WAYPOINT, id="", ent="", ext="", first=0, last=0,
                 pid="", trn="", rwy=""):
        self.kind = kind
        self.id = id
        self.ent = ent
        self.ext = ext
        self.first = first
        self.last = last
        self.pid = pid
        self.trn = trn
        self.rwy = rwy

    def to_dict(self):
        return {
            "kind": self.kind, "id": self.id, "ent": self.ent, "ext": self.ext,
            "first": self.first, "last": self.last,
            "pid": self.pid, "trn": self.trn, "rwy": self.rwy,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            d.get("kind", SEGKIND_WAYPOINT), d.get("id", ""), d.get("ent", ""), d.get("ext", ""),
            d.get("first", 0), d.get("last", 0),
            d.get("pid", ""), d.get("trn", ""), d.get("rwy", ""),
        )


class Point:
    """A FROM/TO anchor: either a plan waypoint or an ad hoc activation
    point / direct-to target -- always has a position, an ident is optional
    (empty for an activation point, e.g. "FROM = present position")."""

    __slots__ = ("lat", "lon", "id")

    def __init__(self, lat, lon, id=""):
        self.lat = lat
        self.lon = lon
        self.id = id

    def to_dict(self):
        return {"lat": self.lat, "lon": self.lon, "id": self.id}

    @classmethod
    def from_dict(cls, d):
        return cls(d["lat"], d["lon"], d.get("id", ""))

    @classmethod
    def from_waypoint(cls, wp):
        return cls(wp.lat, wp.lon, wp.id)


class RouteRejected(Exception):
    """Raised by Engine.load_route (PA4, guardrail 1) when a leg's path
    terminator is not one this engine can fly, or (RS1) when the segment
    table does not describe the slots. The previously loaded route,
    activation state and all, is left completely untouched -- there is no
    partial load."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def bank_turn_radius_nm(gs_kt, bank_deg):
    """Radius of a coordinated turn at this ground speed and bank, nm."""
    return gs_kt * gs_kt / (G_KT2_PER_NM * math.tan(math.radians(bank_deg)))


def turn_anticipation_nm(gs_kt, delta_deg, turn_bank_deg=TURN_BANK_DEG_DEFAULT):
    """d_ta = R_turn * tan(delta/2), R_turn the radius at turn_bank_deg
    (TURN1: a nominal 15 deg, 0.783 nm at 120 kt; standard rate before).

    No floor (AER-4675): a straight-through fix has no turn to anticipate,
    so its course changes at the fix, where its waypoint does. No cap on
    delta either (TURN2, AER-4760): the engine does not anticipate a turn
    over MAX_FLYBY_TURN_DEG at all, so capping it here only hid that.
    """
    delta_deg = abs(delta_deg)
    r_turn = bank_turn_radius_nm(gs_kt, turn_bank_deg)
    d_ta = r_turn * math.tan(math.radians(delta_deg) / 2.0)
    return min(5.0, d_ta)


def roll_in_lead_nm(gs_kt, d_ta, turn_bank_deg=TURN_BANK_DEG_DEFAULT,
                    roll_rate_dps=ROLL_RATE_DPS_DEFAULT):
    """ROLLIN1: how far before the arc's start a fly-by turn starts, so an
    airplane rolling in at ``roll_rate_dps`` joins the arc rather than
    swinging wide of it.

    Rolling from wings level to the arc's bank takes T = bank / rate, over a
    distance L = GS * T, and the bank, so the turn rate, grows linearly over
    it. Such a transition curve meets a circle tangent at its own end only
    once the circle's tangent point is L / 2 along it: the path's heading
    change over the roll-in is half the circle's over the same distance. So
    the lead is GS * bank / (2 rate): 0.054 nm at 130 kt, 15 deg and
    5 deg/s. Never more than ``d_ta``: a small course change is over before
    the bank is reached. 0 with no rate."""
    if roll_rate_dps <= 0 or d_ta <= 0:
        return 0.0
    lead = gs_kt / 3600.0 * turn_bank_deg / roll_rate_dps / 2.0
    return min(d_ta, lead)


def hold_turn_radius_nm(gs_kt, turn_rate_deg_s=TURN_RATE_DEG_S_DEFAULT):
    """Radius of a hold's turns: AIM 5-3-8, standard rate (188.5 = GS per
    nm of radius at 3 deg/s) or 25 deg of bank, whichever needs less bank,
    so the wider of the two radii. Not the fly-by turn's 15 deg (TURN1)."""
    r_rate = (gs_kt / 188.5) * (TURN_RATE_DEG_S_DEFAULT / turn_rate_deg_s)
    return max(HOLD_MIN_NM, r_rate, bank_turn_radius_nm(gs_kt, HOLD_BANK_MAX_DEG))


def _circular_mean(degs):
    """The mean of a set of directions, deg [0, 360)."""
    s = sum(math.sin(math.radians(d)) for d in degs)
    c = sum(math.cos(math.radians(d)) for d in degs)
    return math.degrees(math.atan2(s, c)) % 360.0


def _course_change_deg(course_a, course_b):
    diff = (course_b - course_a + 180.0) % 360.0 - 180.0
    return abs(diff)


def _same_fix(a, b):
    """Two slots at one fix: the ident, and the position to within the
    tolerance a staged direct-to is matched to its slot with (Appendix C)."""
    return (a.id == b.id and abs(a.lat - b.lat) <= DTO_MATCH_TOLERANCE_DEG
            and abs(a.lon - b.lon) <= DTO_MATCH_TOLERANCE_DEG)


def _leg_path_key(w):
    """What the engine flies into the slot's fix, beyond the fix itself:
    two slots at the same fix with the same key are the same leg
    (HOLDFIX0). Only the fields the slot's path terminator is flown from
    count. IF and TF are the same great circle from the slot before, so a
    plain waypoint the editor merges into a procedure's IF stays the same
    leg. Fly-over and MAP change how the fix is sequenced and are part of
    the leg. Altitude, speed, a hold's or a procedure turn's leg length and
    the other flags are read from the route every cycle, so an edit to
    them applies to the leg as it is flown."""
    pt = "TF" if w.pt == "IF" else w.pt
    flags = w.flags & (FLAG_FLYOVER | FLAG_MAP)
    if pt == "TF":
        fields = ()
    elif pt == "DF":
        fields = (w.turn,)
    elif pt in PT_ARC:
        fields = (w.turn, w.ctrlat, w.ctrlon, w.dst)
    elif pt in (PT_HOLD | PT_PROC_TURN):
        fields = (w.crs, charted_variation_deg(w), w.turn)
    else:   # CF, CA, FA and the vector legs: a course or heading
        fields = (w.crs, charted_variation_deg(w))
    return (pt, flags) + fields


def _same_leg(a, b):
    return _same_fix(a, b) and _leg_path_key(a) == _leg_path_key(b)


def _path_to_fix_key(w):
    """What the engine flies into a slot's fix before a hold or procedure
    turn there has started: a pattern leg is reached by the same great
    circle a TF is, and the circuit is begun only at the fix
    (_start_pattern). So, until then, the course reversal and the plain fix
    are the same leg (NOPT1, pyEfis #1055: "Cleared Straight In" turns the
    reversal back into the plain fix, and the reverse brings it back)."""
    if w.pt in (PT_HOLD | PT_PROC_TURN):
        return ("TF", w.flags & (FLAG_FLYOVER | FLAG_MAP))
    return _leg_path_key(w)


def _check_route(waypoints, segments):
    reason = unsupported_leg_reason(waypoints)
    if reason is None:
        reason = segment_integrity_reason(waypoints, segments)
    if reason is not None:
        raise RouteRejected(reason)


class Engine:
    def __init__(self, config=None):
        config = config or {}
        self.terminal_nm = float(config.get("terminal_nm", TERMINAL_NM_DEFAULT))
        self.approach_ramp_nm = float(config.get("approach_ramp_nm", APPROACH_RAMP_NM_DEFAULT))
        self.turn_rate_deg_s = float(config.get("turn_rate_deg_s", TURN_RATE_DEG_S_DEFAULT))
        self.turn_bank_deg = float(config.get("turn_bank_deg", TURN_BANK_DEG_DEFAULT))
        self.roll_rate_dps = float(config.get("roll_rate_dps", ROLL_RATE_DPS_DEFAULT))
        self.alert_s = float(config.get("alert_s", ALERT_S_DEFAULT))
        self.hal_nm = dict(config.get("hal_nm", HAL_NM_DEFAULT))
        # AER-6144: False when the bus cannot carry FPLSTATE = STATE_OBS. The
        # plugin decides it from the database's declared range.
        self.obs_available = bool(config.get("obs_available", True))
        # RAIM3: False when the database has no RAIM keys to answer on.
        self.raim_available = bool(config.get("raim_available", True))
        # FUELRING4: False when the database has no FPLRULES/FPLALTN* keys;
        # RULES and ALTN are then refused as an older engine refuses them.
        self.rules_available = bool(config.get("rules_available", True))
        # MISSHDG1: False when the database has no FPLTURN to carry a heading
        # leg's coded turn; every heading leg is then VECTORS, as before.
        self.heading_legs = bool(config.get("heading_legs", True))
        # VNAV2b: the approach service level and the vertical deviation. The
        # plugin gives it the loaded approach's coded path and FAS block
        # (set_vertical_path); vertical_levels caps the levels it may offer.
        self.vertical = vnav.Vertical(config.get("vertical_levels", vnav.LEVELS))
        self._fas_hal_nm = None       # this cycle's lateral HAL of a held LP/LPV level
        # The last accepted FPLCMD RAIM, for the plugin to run: a dict
        # (ident, lat, lon, slot, utc), or None. Set by handle_command only.
        self.raim_request = None

        self.route = []          # list[Waypoint]
        self.route_name = ""
        self.seq = None          # last-applied FPLSEQ

        # Route segments (RS1) -- FPLS1..FPLSEGCNT, list[Segment]. Each
        # waypoint's sgi indexes this list, 1-based.
        self.segments = []

        # Block-level provenance (PA3) -- FPLAPRTYPE/FPLDBCYC. Carried
        # through, not yet acted on (PA9 annunciates FPLDBCYC's currency).
        # The procedure idents PA3 also kept here (FPLDPID/FPLSTARID/
        # FPLAPRID) moved into the segment table in RS1.
        self.aprtype = ""
        self.dbcyc = ""

        # FUELRING4: the flight's rules (RULES_*) and its alternate, a Point
        # or None. They belong to the plan, not to what is flown.
        self.rules = RULES_UNSET
        self.altn = None

        self.mode = "NONE"       # NONE | LEG | DIRECT
        self.suspended = False
        # OBS2: the pilot's OBS course, magnetic, or None out of OBS. In OBS
        # from_point is kept on that course line, CF_VIRTUAL_FROM_NM behind
        # the TO waypoint, so whatever reads the leg's FROM point (the map,
        # a hold entry predicted after it, OBS OFF) sees the course flown.
        self.obs_crs = None
        self.act_leg = 0         # 1-based slot of the TO waypoint, 0 = none
        self.from_point = None   # Point
        self.to_point = None     # Point

        # Tier-2 sub-leg state (PA13) -- see LEGPHASE_* above.
        self._leg_phase = None
        self._hold_exit_requested = False  # RESUME on an HM hold: exit at next fix passage
        # The hold being flown (fix-gateway#45): its entry, and the turn
        # radius and entry-leg length fixed from the GS on reaching the fix.
        self._hold_entry = None
        self._hold_r_nm = None
        self._hold_entry_nm = None
        self._pt_gs_kt = None   # the GS a PI's turn is sized from, fixed as the turn starts (PTURN1)
        # The coded turn that opens a DF (AER-4541), fixed when the DF leg
        # starts: its circle and the tangent point it leaves the circle at.
        # Kept after the turn, as the anchor of the line to the fix.
        self._df_turn = None
        # This cycle's GS and MAGVAR, for a hold started mid-cycle, and the
        # true desired track of the leg flown this cycle, the track a DF's
        # coded turn starts from.
        self._cycle_gs_kt = 0.0
        # GS at the last update, whatever was active (AER-6294): ACT on a
        # coded DF sizes its turn from it, also from NONE or vectors, where
        # no guidance cycle records _cycle_gs_kt.
        self._last_gs_kt = 0.0
        self._cycle_magvar_deg = 0.0
        self._cycle_dtk_true = None
        # MISSHDG1: this cycle's true ground track (None when not good) and
        # time, and on a heading leg the recent (time, track) pairs and the
        # last cross-track from the course it joins. Not persisted: each
        # takes a few seconds to rebuild.
        self._cycle_track = None
        self._cycle_now = None
        self._hdg_tracks = []
        self._hdg_prev_xtk = None
        self._hdg_xtks = []         # (time, |cross-track| from the course joined)
        self._hdg_hold_since = None  # when HDG_HOLD was first seen on this leg

        self.scale_manual = None  # None (AUTO) or 0.3/1.0/2.0

        self.apr = APR_NONE
        self._map_suspended = False   # sitting at the MAP awaiting RESUME
        self._missed = False          # RESUME past the MAP has been actioned
        self._approach_suppressed = False  # DTO between FAF and MAP

        self._integrity_msg_posted = True  # nothing active yet -> nothing to post
        self._prev_atd = None
        # In a fly-by turn (AER-4675): past turn start, the desired track is
        # the next leg's, but the waypoint does not sequence until the turn
        # bisector. See _compute_guidance.
        self._turning = False
        # The arc of that turn (AER-4715), fixed at turn start: cross-track
        # is measured from it until the aircraft is past its end, on both
        # sides of the bisector. None outside a fly-by turn.
        self._turn_arc = None
        # Closest approach to the TO fix of a turn over MAX_FLYBY_TURN_DEG
        # (TURN2b): (leg key, nm). A new key starts it again.
        self._reversal_closest = None

        self._last_good_time = None
        self._last_lat = None
        self._last_lon = None
        self._cmd_msg = None
        self._pending_msg = None

    # ------------------------------------------------------------------
    # Route loading
    # ------------------------------------------------------------------
    def load_route(self, waypoints, name, seq, segments, aprtype="", dbcyc=""):
        """waypoints: list[Waypoint]; segments: list[Segment], the RS1
        segment table the waypoints' sgi index into.

        An edit to the active plan keeps the active leg (HOLDFIX0,
        AER-6165): a commit that still contains it keeps it active, moved
        to its new slot, with everything about how far along it the
        aircraft is -- its phase, a hold's entry and dimensions, a DF's
        turn, a fly-by turn in progress, SUSP and OBS. The leg is still
        there when its TO fix is, with the same FROM fix in the slot before
        it and the same path into it (_leg_path_key). A direct-to a plan
        fix is flown from where the aircraft was, so only its TO counts. An
        off-route direct-to is not in the plan and is kept as it is.
        Anything else drops the activation (mode -> NONE), as every commit
        did before, and the pilot re-activates with ACT/DTO.

        aprtype/dbcyc: block-level provenance (PA3) -- FPLAPRTYPE/FPLDBCYC.

        Returns the FPLMSG reason an activation was dropped for, or None.

        Raises RouteRejected (guardrail 1) -- leaving the previously loaded
        route and activation state completely untouched -- if any leg's
        path terminator is not in PT_SUPPORTED (PA4), or the segment table
        does not describe the slots (RS1, segment_integrity_reason)."""
        _check_route(waypoints, segments)
        if not waypoints:
            # The plan cleared: its rules and alternate go with it (FUELRING4).
            self.rules = RULES_UNSET
            self.altn = None
        old_route = self.route
        self.route = list(waypoints)
        self.segments = list(segments)
        self.route_name = name
        self.seq = seq
        self.aprtype = aprtype
        self.dbcyc = dbcyc
        if self.mode == "NONE":
            self._reset_activation()
            return None
        if not self.act_leg:
            return None   # an off-route direct-to: the plan is not flown
        k, reason = self._find_active_leg(old_route)
        if k is None:
            self._reset_activation()
            return reason
        self._move_active_leg(old_route, k)
        return None

    def _find_active_leg(self, old_route):
        """(slot, None): the active leg's slot in the new route; or (None,
        reason) when the commit does not keep it. A leg found more than
        once is not guessed at."""
        old_to = old_route[self.act_leg - 1]
        old_fr = old_route[self.act_leg - 2] if self.act_leg > 1 else None

        def from_kept(j):
            # Slot 1 is flown from the aircraft (ACT 1): it has no FROM slot.
            if old_fr is None:
                return j == 1
            return j > 1 and _same_fix(self.route[j - 2], old_fr)

        at_fix = [j for j in range(1, self.count + 1) if _same_fix(self.route[j - 1], old_to)]
        if not at_fix:
            return None, ACTIVE_LEG_REMOVED_REASON
        if self.mode == "LEG":
            at_fix = [j for j in at_fix if from_kept(j)]
        legs = [j for j in at_fix if _same_leg(self.route[j - 1], old_to)]
        if not legs and self._leg_phase is None and (
                old_to.pt in (PT_HOLD | PT_PROC_TURN)
                or any(self.route[j - 1].pt in (PT_HOLD | PT_PROC_TURN) for j in at_fix)):
            # A course reversal not yet begun, coded away or back in: the
            # path into the fix is unchanged, and what happens at the fix
            # is decided there.
            legs = [j for j in at_fix
                    if _path_to_fix_key(self.route[j - 1]) == _path_to_fix_key(old_to)]
        if self.mode == "DIRECT" and len(legs) > 1:
            # The slot before is not part of a direct-to, but it still says
            # which of two copies of the fix the pilot went direct to.
            legs = [j for j in legs if from_kept(j)] or legs
        if len(legs) > 1:
            return None, ACTIVE_LEG_AMBIGUOUS_REASON
        if not legs:
            return None, ACTIVE_LEG_CHANGED_REASON
        return legs[0], None

    def _move_active_leg(self, old_route, k):
        """Re-index the activation from its slot in old_route to slot k of
        the new route. A fly-by turn in progress is toward the next leg, so
        it goes when the next leg changed, and the turn is judged again
        against the new one on the next cycle."""
        old = self.act_leg
        old_next = old_route[old] if old < len(old_route) else None
        new_next = self.route[k] if k < self.count else None
        same_next = (old_next is None and new_next is None) or (
            old_next is not None and new_next is not None and _same_leg(old_next, new_next))
        self.act_leg = k
        if self._turn_arc is not None:
            self._turn_arc = dict(self._turn_arc, leg=self._turn_arc["leg"] + k - old)
        if self._reversal_closest is not None:
            key, dist = self._reversal_closest
            self._reversal_closest = ((k,) + key[1:], dist)
        if not same_next:
            self._reversal_closest = None
            if self._turning:
                self._turning = False
                self._turn_arc = None

    def _reset_activation(self):
        self.mode = "NONE"
        self.suspended = False
        self.obs_crs = None
        self.act_leg = 0
        self.from_point = None
        self.to_point = None
        self.apr = APR_NONE
        self._map_suspended = False
        self._missed = False
        self._approach_suppressed = False
        self._integrity_msg_posted = True
        self._prev_atd = None
        self._turning = False
        self._turn_arc = None
        self._clear_leg_phase()

    # ------------------------------------------------------------------
    # Persistence (state_persist discipline: atomic JSON, restored after a
    # delay by the plugin wrapper -- this is just the (de)serialization).
    # ------------------------------------------------------------------
    def to_persisted_dict(self):
        return {
            "route": [wp.to_dict() for wp in self.route],
            "segments": [seg.to_dict() for seg in self.segments],
            "name": self.route_name,
            "seq": self.seq,
            "aprtype": self.aprtype,
            "dbcyc": self.dbcyc,
            "rules": self.rules,
            "altn": self.altn.to_dict() if self.altn else None,
            "mode": self.mode,
            "suspended": self.suspended,
            "obs_crs": self.obs_crs,
            "act_leg": self.act_leg,
            "from_point": self.from_point.to_dict() if self.from_point else None,
            "to_point": self.to_point.to_dict() if self.to_point else None,
            "scale_manual": self.scale_manual,
            "apr": self.apr,
            "map_suspended": self._map_suspended,
            "missed": self._missed,
            "approach_suppressed": self._approach_suppressed,
            "integrity_msg_posted": self._integrity_msg_posted,
            "leg_phase": self._leg_phase,
            "hold_exit_requested": self._hold_exit_requested,
            "hold_entry": self._hold_entry,
            "hold_r_nm": self._hold_r_nm,
            "hold_entry_nm": self._hold_entry_nm,
            "pt_gs_kt": self._pt_gs_kt,
            "turning": self._turning,
            "turn_arc": self._turn_arc,
            "df_turn": self._df_turn,
            "vlevel_held": self.vertical.held,
        }

    def restore_from_dict(self, d):
        """Restore a persisted plan. The route and its segment table are
        checked exactly as a bus commit is, before anything is changed: a
        state file that would not load from the bus is not flown either
        (RouteRejected, engine untouched). A pre-RS1 file has no segment
        table; each slot is migrated to its own waypoint row
        (waypoint_segments), which is all the old file ever said about it."""
        route = [Waypoint.from_dict(w) for w in d.get("route", [])]
        if "segments" in d:
            segments = [Segment.from_dict(sg) for sg in d["segments"]]
        else:
            segments = waypoint_segments(route)
        _check_route(route, segments)
        self.route = route
        self.segments = segments
        self.route_name = d.get("name", "")
        self.seq = d.get("seq")
        self.aprtype = d.get("aprtype", "")
        self.dbcyc = d.get("dbcyc", "")
        # A file from before FUELRING4 has no rules and no alternate.
        self.rules = d.get("rules", RULES_UNSET)
        altn = d.get("altn")
        self.altn = Point.from_dict(altn) if altn else None
        self.mode = d.get("mode", "NONE")
        self.suspended = d.get("suspended", False)
        # A file from before OBS2 has no OBS course: not in OBS. Nor is a
        # file restored onto a bus that cannot carry STATE_OBS (AER-6144).
        self.obs_crs = d.get("obs_crs") if self.obs_available else None
        self.act_leg = d.get("act_leg", 0)
        fp = d.get("from_point")
        tp = d.get("to_point")
        self.from_point = Point.from_dict(fp) if fp else None
        self.to_point = Point.from_dict(tp) if tp else None
        self.scale_manual = d.get("scale_manual")
        self.apr = d.get("apr", APR_NONE)
        self._map_suspended = d.get("map_suspended", False)
        self._missed = d.get("missed", False)
        self._approach_suppressed = d.get("approach_suppressed", False)
        self._integrity_msg_posted = d.get("integrity_msg_posted", True)
        self._leg_phase = d.get("leg_phase")
        self._hold_exit_requested = d.get("hold_exit_requested", False)
        # A pre-#45 file has none of these; the radius and entry leg are
        # then re-derived from the GS on the next cycle.
        self._hold_entry = d.get("hold_entry")
        self._hold_r_nm = d.get("hold_r_nm")
        self._hold_entry_nm = d.get("hold_entry_nm")
        # A file from before PTURN1 has none: the turn is sized from the GS
        # on the next cycle.
        self._pt_gs_kt = d.get("pt_gs_kt")
        self._turning = d.get("turning", False)
        # A file from before AER-4715 has no arc: the rest of that turn
        # measures cross-track from the next leg's line, as it did then.
        self._turn_arc = d.get("turn_arc")
        # A file from before AER-4541 has no DF turn, and no DF_TURN phase
        # either: its DF flies the line from the FROM point, as it did then.
        self._df_turn = d.get("df_turn")
        # VNAV2b: the level held when the file was written; a file from
        # before it holds none, and the next activation latches one.
        self.vertical.held = d.get("vlevel_held")
        if self._leg_phase == LEGPHASE_DF_TURN and self._df_turn is None:
            self._leg_phase = None
        self._prev_atd = None

    # ------------------------------------------------------------------
    # Plan geometry helpers
    # ------------------------------------------------------------------
    @property
    def count(self):
        return len(self.route)

    def _segment_index(self, slot):
        """FPLACTSEG for a TO slot (RS1): the segment the slot belongs to,
        0 for no slot (no plan active, or an off-route direct-to)."""
        if not 1 <= slot <= self.count:
            return 0
        return self.route[slot - 1].sgi

    def _segment_remaining_nm(self, wp_dis):
        """FPLSEGREM (RS1): distance to the active TO fix plus the legs
        from it to the active segment's last slot."""
        k = self._segment_index(self.act_leg)
        if k == 0:
            return 0.0
        return self._along_plan_nm(wp_dis, self.segments[k - 1].last)

    def _along_plan_nm(self, wp_dis, last):
        """Distance to the active TO fix plus the legs from it to slot
        `last`. With no TO slot (an off-route direct-to) it is the
        distance to the fix alone."""
        rem = wp_dis
        if self.act_leg > 0:
            for i in range(self.act_leg, last):
                rem += geo.distance_nm(
                    self.route[i - 1].lat, self.route[i - 1].lon, self.route[i].lat, self.route[i].lon
                )
        return rem

    def _destination_slot(self):
        """FPLDESTDIS's end (FUELC5): the last slot before the first
        missed-approach segment still ahead of the active TO slot, or the
        plan's last slot when there is none. A loaded approach brings its
        missed with it, and fuel at the destination must not be charged
        for flying it. None while the TO slot is inside a missed segment:
        the destination is behind, and the keys read `fail` until the plan
        points at one again (Bill, AER-8050)."""
        for seg in self.segments:
            if seg.kind != SEGKIND_MISSED:
                continue
            if seg.first <= self.act_leg <= seg.last:
                return None
            if seg.first > self.act_leg:
                return seg.first - 1
        return self.count

    def _faf_map_idx(self):
        faf_idx = map_idx = None
        for i, wp in enumerate(self.route, start=1):
            if wp.flags & FLAG_FAF and faf_idx is None:
                faf_idx = i
            if wp.flags & FLAG_MAP and map_idx is None:
                map_idx = i
        if faf_idx is not None and map_idx is not None and faf_idx < map_idx:
            return faf_idx, map_idx
        return None, None

    def _is_final(self, slot):
        """A slot that never auto-sequences: the last waypoint, or a waypoint
        marked MAP."""
        if slot <= 0:
            return True
        if slot >= self.count:
            return True
        return bool(self.route[slot - 1].flags & FLAG_MAP)

    def _on_vector_leg(self):
        """True when the active (TO) leg is a vector type (PA4, guardrail
        4) -- derived fresh from route data every call, not a persisted
        flag, so a pilot RESUME (which moves act_leg off the vector leg,
        see _resume_from_vectors) is never fought by a stale flag on the
        next cycle. A heading leg (MISSHDG1) is flown, not a vector leg,
        until it is found not to meet its course."""
        if not (1 <= self.act_leg <= self.count):
            return False
        if self.route[self.act_leg - 1].pt not in PT_VECTOR:
            return False
        return not self._heading_leg(self.act_leg) or self._leg_phase == LEGPHASE_HDG_NO_INTC

    def _heading_leg(self, slot):
        """True for a slot the engine flies as a heading leg (MISSHDG1): a
        VI, or a VA with an altitude it can end at, in a missed-approach
        segment, with a CF after it and a turn direction it can read."""
        if not self.heading_legs or not (1 <= slot < self.count):
            return False
        wp = self.route[slot - 1]
        if wp.pt not in PT_HEADING or wp.turn not in HDG_TURNS or self.route[slot].pt != "CF":
            return False
        if wp.pt == "VA" and _parse_alt_constraint(wp.alt) is None:
            return False
        return 1 <= wp.sgi <= len(self.segments) and self.segments[wp.sgi - 1].kind == SEGKIND_MISSED

    def _on_hm_hold(self):
        """True while the active leg is a published HM hold actually being
        flown (PA13) -- outbound or inbound, not still on the initial
        approach to the fix. RESUME's meaning here ("exit at the next fix
        passage") only makes sense once the aircraft is in the pattern."""
        if not (1 <= self.act_leg <= self.count):
            return False
        wp = self.route[self.act_leg - 1]
        return wp.pt == "HM" and self._leg_phase in LEGPHASES_PATTERN

    def _clear_leg_phase(self):
        self._leg_phase = None
        self._hold_exit_requested = False
        self._hold_entry = None
        self._hold_r_nm = None
        self._hold_entry_nm = None
        self._pt_gs_kt = None
        self._df_turn = None
        self._hdg_tracks = []
        self._hdg_prev_xtk = None
        self._hdg_xtks = []
        self._hdg_hold_since = None

    @staticmethod
    def _df_coded_turn(wp):
        """True for a DF whose coded turn direction the engine flies."""
        return wp is not None and wp.pt == "DF" and wp.turn in ("L", "R")

    def _df_turn_start(self, wp, start, arrival_true, gs_kt):
        """Start a DF's coded turn (AER-4541) at `start`, the point the leg
        begins, on arrival_true, the true track the aircraft arrives on.

        The path is the one FAA Order 8260.58D appendix C checks a DF
        against: a turn of a set radius from the turn point, in the coded
        direction, then direct to the fix. The radius is a hold's
        (hold_turn_radius_nm: standard rate, or 25 deg of bank if wider),
        from the GS now. The circle is tangent to arrival_true at `start`;
        the turn ends at the tangent point whose tangent, flown the coded
        way, points at the fix. A turn is set up whenever one is coded,
        also when the coded side is the short way.

        No turn is set up -- the leg is the line from `start`, the short
        way -- with no arrival track (a DTO or a RESUME off vectors, which
        fly the line by rule; ACT refuses instead, _act_df_refusal), or with the
        fix inside the turn's circle, where no tangent reaches it. 8260.58D
        C-3.a requires a DF's fix outside every such path, so a published
        DF does not do that."""
        turn = self._df_turn_path(wp, start, arrival_true, gs_kt)
        if turn is not None:
            self._df_turn = turn
            self._leg_phase = LEGPHASE_DF_TURN

    def _df_turn_path(self, wp, start, arrival_true, gs_kt):
        """The coded turn _df_turn_start would fly, or None where it flies
        none. Sets nothing, so ACT can check it before it activates."""
        if arrival_true is None or not self._df_coded_turn(wp):
            return None
        cw = wp.turn == "R"
        r = hold_turn_radius_nm(gs_kt, self.turn_rate_deg_s)
        c_lat, c_lon = geo.destination_point(start.lat, start.lon,
                                             geo.wrap360(arrival_true + (90.0 if cw else -90.0)), r)
        d = geo.distance_nm(c_lat, c_lon, wp.lat, wp.lon)
        if d <= r:
            return None
        theta = math.degrees(math.acos(r / d))
        to_fix = geo.bearing_deg(c_lat, c_lon, wp.lat, wp.lon)
        start_radial = geo.bearing_deg(c_lat, c_lon, start.lat, start.lon)
        exit_radial = geo.wrap360(to_fix - theta if cw else to_fix + theta)
        x_lat, x_lon = geo.destination_point(c_lat, c_lon, exit_radial, r)
        return {
            "lat": c_lat,
            "lon": c_lon,
            "r_nm": r,
            "cw": cw,
            "sweep_deg": geo.arc_sweep_deg(start_radial, exit_radial, cw),
            "exit_lat": x_lat,
            "exit_lon": x_lon,
        }

    def _df_turn_geometry(self, ac_lat, ac_lon):
        """Anchor, atd (arc length left to the tangent point), xtk and true
        DTK on a DF's coded turn. A remaining sweep up to 10 deg more than
        the whole turn reads as just short of its start (the aircraft a
        little behind the point the leg began); past that, as past its end.

        The anchor (FPLFRLAT/FPLFRLON, which the map draws the active leg
        from) is the tangent point throughout, so the map shows the line the
        turn rolls out on, not a line swinging round with the aircraft."""
        t = self._df_turn
        ahead_max = min(359.0, t["sweep_deg"] + 10.0)
        exit_pt = Point(t["exit_lat"], t["exit_lon"])
        _, atd, xtk, dtk_true = self._circle_geometry(Point(t["lat"], t["lon"]), t["r_nm"], t["cw"],
                                                      exit_pt, ac_lat, ac_lon, ahead_max)
        return exit_pt, atd, xtk, dtk_true

    def _leg_from_anchor(self, to_wp, fr, to, magvar_deg):
        """The FROM anchor used for this leg's course/xtk/atd math: the
        real previous point for IF/TF/DF (a great circle from the prior
        fix -- the same geometry this engine has always flown), or a
        synthetic point on the leg's published magnetic course for a leg
        that is a course flown into a fix rather than a fix-to-fix path --
        CF (Tier 1), CA (PA13: course held to an altitude), and the inbound
        leg of a hold or procedure turn (PA13: turn back and re-intercept
        the coded inbound course into the fix) are geometrically the same
        problem, so they share this one synthetic-anchor construction.
        FA (PA13) only joins this set once it has passed the fix and is
        holding course past it (LEGPHASE_FA_COURSE) -- on the way to the
        fix it is flown like any other fix arrival, no special anchor.
        """
        uses_course_anchor = (
            to_wp.pt == "CF"
            or to_wp.pt == "CA"
            or (to_wp.pt == "FA" and self._leg_phase == LEGPHASE_FA_COURSE)
            or (to_wp.pt in (PT_HOLD | PT_PROC_TURN) and self._leg_phase == LEGPHASE_INBOUND)
        )
        if uses_course_anchor:
            if to_wp.pt in PT_PROC_TURN:
                true_course = self._pt_inbound_true(to_wp, magvar_deg)
            else:
                true_course = course_true(to_wp, magvar_deg)
            # A hold's inbound course is built on WGS-84 like the rest of
            # its racetrack (_hold_geometry), so the turn inbound ends on
            # it rather than up to 0.006 nm beside it.
            dest = geo.destination_point_wgs84 if to_wp.pt in PT_HOLD else geo.destination_point
            back_lat, back_lon = dest(to.lat, to.lon, geo.wrap360(true_course + 180.0), CF_VIRTUAL_FROM_NM)
            return Point(back_lat, back_lon)
        if to_wp.pt == "DF" and self._df_turn is not None:
            # A DF that opened with its coded turn (AER-4541) is the line
            # from where that turn ends.
            return Point(self._df_turn["exit_lat"], self._df_turn["exit_lon"])
        return fr

    @staticmethod
    def _line_geometry(anchor, target, ac_lat, ac_lon):
        atd = geo.along_track_distance_to_waypoint_nm(anchor.lat, anchor.lon, target.lat, target.lon, ac_lat, ac_lon)
        xtk = geo.cross_track_nm(anchor.lat, anchor.lon, target.lat, target.lon, ac_lat, ac_lon)
        dtk_true = geo.desired_track_true(anchor.lat, anchor.lon, target.lat, target.lon, ac_lat, ac_lon)
        return atd, xtk, dtk_true

    def _arc_geometry(self, to_wp, ac_lat, ac_lon):
        """Real constant-radius arc guidance (RF/AF, PA13) -- not a
        straight-line trick, an actual circle: center ctrlat/ctrlon,
        radius dst, direction turn ("R" clockwise viewed from above, "L"
        counterclockwise). XTK is computed by handing the aircraft's
        position to the existing, already-tested cross_track_nm against
        the tangent line at the aircraft's own radial (the point on the
        circle directly abeam it, and one nm further along the direction
        of travel) -- this reuses the codebase's one cross-track sign
        convention instead of re-deriving inside/outside-of-turn signs by
        hand. Progress/remaining distance come from the sweep angle
        (geo.arc_sweep_deg) between the aircraft's radial and the exit
        fix's radial, in the coded turn direction, converted to arc length
        by the radius -- the same role atd plays for a straight leg.
        """
        return self._circle_geometry(Point(to_wp.ctrlat, to_wp.ctrlon), to_wp.dst, to_wp.turn == "R",
                                     Point(to_wp.lat, to_wp.lon), ac_lat, ac_lon)

    @staticmethod
    def _circle_geometry(center, radius_nm, clockwise, exit_pt, ac_lat, ac_lon, ahead_max_deg=180.0,
                         destination_point=geo.destination_point):
        """Guidance on a circle around center, flown clockwise or not, up to
        the radial through exit_pt: the RF/AF arc above, and (fix-gateway#45)
        the two turns of a hold's racetrack. A remaining sweep past
        ahead_max_deg reads as already past the exit radial. A hold passes
        the WGS-84 destination_point its racetrack is built with, so the
        circle has the radius it was built with."""
        ac_radial = geo.bearing_deg(center.lat, center.lon, ac_lat, ac_lon)
        to_radial = geo.bearing_deg(center.lat, center.lon, exit_pt.lat, exit_pt.lon)
        tangent_brg = geo.wrap360(ac_radial + (90.0 if clockwise else -90.0))

        on_arc_lat, on_arc_lon = destination_point(center.lat, center.lon, ac_radial, radius_nm)
        ahead_lat, ahead_lon = destination_point(on_arc_lat, on_arc_lon, tangent_brg, 1.0)
        xtk = geo.cross_track_nm(on_arc_lat, on_arc_lon, ahead_lat, ahead_lon, ac_lat, ac_lon)

        remaining_sweep = geo.arc_sweep_deg(ac_radial, to_radial, clockwise)
        if remaining_sweep <= ahead_max_deg:
            atd = radius_nm * math.radians(remaining_sweep)
        else:
            # Past the exit radial -- the short way is backward, not the
            # long way forward around the rest of the circle.
            atd = -radius_nm * math.radians(360.0 - remaining_sweep)

        return Point(on_arc_lat, on_arc_lon), atd, xtk, tangent_brg

    def _hold_geometry(self, to_wp, ac_lat, ac_lon, magvar_deg):
        """Anchor, atd, xtk and true DTK on a hold's entry leg, turns and
        outbound leg (fix-gateway#45; the inbound leg is the CF course
        anchor, _leg_from_anchor). All are fixed to the ground at the fix:

        - ENTRY: from the fix for one minute at the GS it was reached at,
          on the outbound course (parallel) or 30 deg off it toward the
          holding side (teardrop).
        - TURN_OUT: a half circle of the hold's turn radius from the fix to
          two radii abeam it on the holding side.
        - OUTBOUND: the reciprocal course from there, ending when the
          along-track distance from the fix reaches the coded leg length
          (FAA-H-8083-16B ch. 3: for a GPS hold "the end of the outbound
          leg is determined by the ATD").
        - TURN_IN: the half circle back onto the inbound course, that far
          out from the fix.

        So the outbound needle is centred on the racetrack's outbound side,
        two turn radii from the inbound course, not on the inbound course
        extended. A pilot flying the reciprocal heading sees it centred;
        an autopilot coupled to the needle flies the same racetrack instead
        of steering back to the inbound course line."""
        fix = Point(to_wp.lat, to_wp.lon, to_wp.id)
        inbound_true = course_true(to_wp, magvar_deg)
        outbound_true = geo.wrap360(inbound_true + 180.0)
        clockwise = to_wp.turn == "R"
        side_true = geo.wrap360(inbound_true + (90.0 if clockwise else -90.0))
        r = self._hold_r_nm

        # Every point here is built on WGS-84 (AER-4218). The sphere puts
        # the turn-in point, a coded leg length out, up to 0.05 nm off,
        # and the turn's tangent swings by atan(offset / r) -- 1.6 deg on a
        # 5 nm leg at 110 kt, several degrees on the longest coded legs.
        def at(p, brg, nm):
            return Point(*geo.destination_point_wgs84(p.lat, p.lon, brg, nm))

        if self._leg_phase == LEGPHASE_ENTRY:
            course = outbound_true
            if self._hold_entry == HOLD_ENTRY_TEARDROP:
                course = geo.wrap360(outbound_true + (-HOLD_TEARDROP_OFFSET_DEG if clockwise
                                                      else HOLD_TEARDROP_OFFSET_DEG))
            target = at(fix, course, self._hold_entry_nm)
            atd, xtk, dtk_true = self._line_geometry(fix, target, ac_lat, ac_lon)
            return fix, atd, xtk, dtk_true
        if self._leg_phase == LEGPHASE_TURN_OUT:
            return self._circle_geometry(at(fix, side_true, r), r, clockwise, at(fix, side_true, 2.0 * r),
                                         ac_lat, ac_lon, HOLD_TURN_AHEAD_MAX_DEG, geo.destination_point_wgs84)
        if self._leg_phase == LEGPHASE_OUTBOUND:
            start = at(fix, side_true, 2.0 * r)
            atd, xtk, dtk_true = self._line_geometry(start, at(start, outbound_true, to_wp.dst), ac_lat, ac_lon)
            return start, atd, xtk, dtk_true
        # TURN_IN
        turn_end = at(fix, outbound_true, to_wp.dst)
        return self._circle_geometry(at(turn_end, side_true, r), r, clockwise, turn_end,
                                     ac_lat, ac_lon, HOLD_TURN_AHEAD_MAX_DEG, geo.destination_point_wgs84)

    def _pt_inbound_mag(self, to_wp):
        """The magnetic course a PI procedure turn comes back in on. The
        PI's own coded course is not it: ARINC 424 codes the outbound course
        of the 45 deg leg (the charted "106" of 106/286), and the turn
        direction of the 180 that follows. It is the course of the CF to the
        same fix after it, or of the first CF after it, up to the MAP.
        Without one, the coded 45 deg offset gives it."""
        return self._pt_inbound(to_wp)[0]

    def _pt_inbound_true(self, to_wp, magvar_deg):
        """_pt_inbound_mag made true with the variation of the slot it was
        read from: the CF's, or the PI's own for the coded offset."""
        course, src = self._pt_inbound(to_wp)
        return course_true(src, magvar_deg, course)

    def _pt_inbound(self, to_wp):
        """(course, slot it was read from) for _pt_inbound_mag."""
        coded = geo.wrap360(to_wp.crs + 180.0 + (PT_OFFSET_DEG if to_wp.turn == "R" else -PT_OFFSET_DEG))
        ahead = []
        for w in self.route[self.act_leg:] if self.act_leg else []:
            if w.pt == "CF" and _course_change_deg(coded, w.crs) <= PT_INBOUND_TOLERANCE_DEG:
                ahead.append(w)
            if w.flags & FLAG_MAP:
                break
        cf = next((w for w in ahead if _same_fix(w, to_wp)), ahead[0] if ahead else None)
        return (cf.crs, cf) if cf is not None else (coded, to_wp)

    def _pt_corner_lead_nm(self, gs_kt, delta_deg):
        """How far before a corner of the procedure turn the next part
        becomes active, so the turn rolls out on it."""
        d_ta = turn_anticipation_nm(gs_kt, delta_deg, self.turn_bank_deg)
        return d_ta + roll_in_lead_nm(gs_kt, d_ta, self.turn_bank_deg, self.roll_rate_dps)

    def _pt_points(self, to_wp, magvar_deg):
        """The corners of a PI procedure turn, fixed to the ground and sized
        from _pt_gs_kt: a dict of the turn start, the 180's start,
        center and end, the intercept of the inbound course, and the 180's
        radius and the corner lead.

        Worked in a plane at the fix, x along the outbound course and y to
        its right, then put on WGS-84 by bearing and distance."""
        gs = self._pt_gs_kt
        outbound_true = geo.wrap360(self._pt_inbound_true(to_wp, magvar_deg) + 180.0)
        off = (course_true(to_wp, magvar_deg) - outbound_true + 180.0) % 360.0 - 180.0
        a = math.radians(off)
        side = 1.0 if to_wp.turn == "R" else -1.0
        r = hold_turn_radius_nm(gs, self.turn_rate_deg_s)
        lead = self._pt_corner_lead_nm(gs, abs(off))
        # The 180 uses up 2r/tan of the 45 deg leg's offset: enough leg must
        # be left after it to roll out before the intercept.
        leg = max(gs * PT_45_LEG_S / 3600.0, 2.0 * r / math.tan(abs(a)) + 1.5 * lead)
        ax, ay = math.cos(a), math.sin(a)
        cx, cy = leg * ax - side * r * ay, leg * ay + side * r * ax
        ex, ey = 2.0 * cx - leg * ax, 2.0 * cy - leg * ay
        # Farthest the turn start can be with every point of the turn inside
        # the coded distance. 0 deg of the sweep is the 180's start.
        limit = to_wp.dst - PT_MARGIN_NM
        room = math.inf
        for deg in range(0, 181, 5):
            t = side * math.radians(deg)
            dx, dy = leg * ax - cx, leg * ay - cy
            x = cx + dx * math.cos(t) - dy * math.sin(t)
            y = cy + dx * math.sin(t) + dy * math.cos(t)
            room = min(room, math.sqrt(limit * limit - y * y) - x if limit > abs(y) else -math.inf)
        # Never less than the corner lead: a coded distance too short for any
        # turn at this speed gets the smallest one.
        # Long enough to join the next leg outside its fix, if there is room.
        past_next = (self._pt_next_fix_out_nm(to_wp, outbound_true) or 0.0) + PT_MARGIN_NM + lead
        start = max(lead, min(max(gs * PT_OUTBOUND_S / 3600.0, past_next - (ex - ey * ax / ay)), room))

        def at(x, y):
            return Point(*geo.destination_point_wgs84(
                to_wp.lat, to_wp.lon, geo.wrap360(outbound_true + math.degrees(math.atan2(y, x))),
                math.hypot(x, y)))

        return {
            "turn_start": at(start, 0.0),
            "reverse_start": at(start + leg * ax, leg * ay),
            "center": at(start + cx, cy),
            "reverse_end": at(start + ex, ey),
            "intercept": at(start + ex - ey * ax / ay, 0.0),
            "radius": r,
            "lead": lead,
        }

    def _pt_geometry(self, to_wp, ac_lat, ac_lon, magvar_deg):
        """Anchor, atd, xtk and true DTK on a procedure turn before its
        inbound leg (which is the CF course anchor, _leg_from_anchor)."""
        p = self._pt_points(to_wp, magvar_deg)
        if self._leg_phase == LEGPHASE_PT_REVERSE:
            return self._circle_geometry(p["center"], p["radius"], to_wp.turn == "R", p["reverse_end"],
                                         ac_lat, ac_lon, HOLD_TURN_AHEAD_MAX_DEG, geo.destination_point_wgs84)
        anchor, target = {
            LEGPHASE_OUTBOUND: (Point(to_wp.lat, to_wp.lon, to_wp.id), p["turn_start"]),
            LEGPHASE_PT_OUT: (p["turn_start"], p["reverse_start"]),
            LEGPHASE_PT_IN: (p["reverse_end"], p["intercept"]),
        }[self._leg_phase]
        atd, xtk, dtk_true = self._line_geometry(anchor, target, ac_lat, ac_lon)
        return anchor, atd, xtk, dtk_true

    def _pt_lead_nm(self, to_wp, magvar_deg):
        """The distance to go at which the active part of a procedure turn
        ends: the corner lead at its two 45 deg corners, else 0."""
        if to_wp.pt in PT_PROC_TURN and self._leg_phase in (LEGPHASE_OUTBOUND, LEGPHASE_PT_IN):
            return self._pt_points(to_wp, magvar_deg)["lead"]
        return 0.0

    def _pt_next_fix_out_nm(self, to_wp, outbound_true):
        """How far out from a PI's fix, along its outbound course, the next
        slot's fix is, when that slot is a CF the turn joins at the intercept
        instead of first flying back to its own fix: 0 for a CF to the same
        fix, more for one to a fix on the outbound side (KCHS VORDME 33
        turns from the VOR on the field, and the next leg is to BEVLY, 3.8 nm
        out). None when there is no such leg: the next fix is past the PI's
        own, so that one is flown over first."""
        nxt = self.route[self.act_leg] if 0 < self.act_leg < self.count else None
        if nxt is None or nxt.pt != "CF":
            return None
        if _same_fix(nxt, to_wp):
            return 0.0
        off = geo.bearing_deg(to_wp.lat, to_wp.lon, nxt.lat, nxt.lon) - outbound_true
        out = geo.distance_nm(to_wp.lat, to_wp.lon, nxt.lat, nxt.lon) * math.cos(math.radians(off))
        return out if out > 0.0 else None

    def _pt_joins_next(self, to_wp):
        """True when the turn ends on the next slot's leg at the intercept."""
        outbound_true = geo.wrap360(self._pt_inbound_true(to_wp, self._cycle_magvar_deg) + 180.0)
        return self._pt_next_fix_out_nm(to_wp, outbound_true) is not None

    def _leg_geometry(self, to_wp, fr, to, ac_lat, ac_lon, magvar_deg):
        if to_wp.pt == "DF" and self._leg_phase == LEGPHASE_DF_TURN:
            return self._df_turn_geometry(ac_lat, ac_lon)
        if to_wp.pt in PT_ARC:
            return self._arc_geometry(to_wp, ac_lat, ac_lon)
        if to_wp.pt in PT_HOLD and self._leg_phase in (LEGPHASES_PATTERN - {LEGPHASE_INBOUND}):
            return self._hold_geometry(to_wp, ac_lat, ac_lon, magvar_deg)
        if to_wp.pt in PT_PROC_TURN and self._leg_phase in (LEGPHASES_PT - {LEGPHASE_INBOUND}):
            return self._pt_geometry(to_wp, ac_lat, ac_lon, magvar_deg)
        anchor = self._leg_from_anchor(to_wp, fr, to, magvar_deg)
        atd, xtk, dtk_true = self._line_geometry(anchor, to, ac_lat, ac_lon)
        return anchor, atd, xtk, dtk_true

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def handle_command(self, cmd_str, position, dto_staged=None):
        """position: (lat, lon, ok) -- current aircraft position and whether
        it is fresh/good -- or (lat, lon, ok, track_true), with the true
        ground track or None if it is not good (AER-6294). dto_staged: (id, lat, lon, type) for a bare "DTO"
        (the editor's staged direct-to keys), or None.

        Returns (ack_value, msg) to write to FPLCMDACK/FPLMSG. ack_value is
        `seq` on success, `-seq` on rejection (or -1 if seq itself could not
        be parsed).
        """
        seq, verb, arg = self._parse(cmd_str)
        if seq is None:
            return -1, "PARSE"

        self._cmd_msg = None
        self.raim_request = None
        try:
            self._dispatch(verb, arg, position, dto_staged)
        except _Reject as r:
            return -seq, r.reason
        return seq, (self._cmd_msg or "")

    @staticmethod
    def _parse(cmd_str):
        try:
            seq, verb, args = command_line.parse(cmd_str)
        except command_line.Refused:
            return None, None, None
        return seq, verb, args

    def _dispatch(self, verb, args, position, dto_staged):
        arg = args[0] if args else None
        if verb == "RAIM":
            self._cmd_raim(args, position, dto_staged)
        elif verb == "ACT":
            self._cmd_act(arg, position)
        elif verb == "DTO":
            self._cmd_dto(arg, position, dto_staged)
        elif verb == "DTOX":
            self._cmd_dtox(position)
        elif verb == "SUSP":
            self._cmd_susp()
        elif verb == "RESUME":
            self._cmd_resume(position)
        elif verb == "SCALE":
            self._cmd_scale(arg)
        elif verb == "OBS":
            self._cmd_obs(arg, position)
        elif verb == "RULES":
            self._cmd_rules(args)
        elif verb == "ALTN":
            self._cmd_altn(args)
        else:
            raise _Reject("PARSE")

    def _require_position(self, position):
        if position is None or not position[2]:
            raise _Reject(DIRECT_TO_NEEDS_POSITION_REASON)
        return position[0], position[1]

    def _slot_arg(self, arg):
        if self.count == 0:
            raise _Reject("NO PLAN")
        try:
            k = int(arg)
        except (TypeError, ValueError):
            raise _Reject("BAD SLOT")
        if k < 1 or k > self.count:
            raise _Reject("BAD SLOT")
        return k

    def _begin_activation(self):
        """Common bookkeeping for any activating command (ACT/DTO/DTOX)."""
        was_none = self.mode == "NONE"
        self._missed = False
        self._map_suspended = False
        self._approach_suppressed = False
        self.suspended = False
        self.obs_crs = None   # OBS2: any ACT/DTO/DTOX leaves OBS
        if was_none:
            self._integrity_msg_posted = False
        self._prev_atd = None
        self._turning = False
        self._turn_arc = None
        # A fresh activation always starts a leg's "approach the fix" phase
        # (PA13) -- never mid-hold or past-the-fix-on-course from whatever
        # leg was previously active.
        self._clear_leg_phase()

    def _cmd_act(self, arg, position):
        """ACT <slot>: fly that slot's leg. A DF has no FROM fix (IPH
        FAA-H-8083-16B p.6-7: "an unspecified track starting from an
        undefined position"), so ACT on one starts it from the aircraft, not
        from the slot before it -- after a CA that slot is only a stand-in
        for where the climb ends. ACT on a DF means the leg before it is
        done, so a coded turn is flown from the aircraft's track, as if the
        leg had sequenced (Bill, AER-6294). DTO and a RESUME off vectors are
        a fresh "proceed direct" and fly the line, the short way.

        Where the coded turn cannot be flown as ruled, ACT is refused
        (_act_df_refusal) before anything changes, so the leg already active
        keeps its guidance: never a line in its place."""
        k = self._slot_arg(arg)
        wp = self.route[k - 1]
        if k == 1 or wp.pt == "DF":
            lat, lon = self._require_position(position)
            from_pt = Point(lat, lon)
        else:
            from_pt = Point.from_waypoint(self.route[k - 2])
        if self._df_coded_turn(wp):
            reason = self._act_df_refusal(wp, from_pt, _position_track(position))
            if reason is not None:
                raise _Reject(reason)
        self._begin_activation()
        self.mode = "LEG"
        self.act_leg = k
        self.from_point = from_pt
        self.to_point = Point.from_waypoint(wp)
        if wp.pt == "DF":
            self._df_turn_start(wp, from_pt, _position_track(position), self._last_gs_kt)

    def _act_df_refusal(self, wp, start, track_true):
        """The FPLMSG reason ACT cannot fly this coded DF's turn from
        `start` on track_true, or None (Bill, AER-6294). The coded turn is
        flown when the fix is more than ACT_DF_TURNED_DEG off the nose on
        the side away from it; inside that the aircraft has already turned
        toward the fix, and the coded turn would be most of a circle. A fix
        on the coded side is the short way, and is flown. With no good
        TRACK, or the fix inside the turn's circle, there is no coded turn
        to fly either; each points the pilot to Direct-To."""
        if track_true is None:
            return ACT_DF_NO_TRACK_REASON
        # + is right of the nose
        off = (geo.bearing_deg(start.lat, start.lon, wp.lat, wp.lon) - track_true + 180.0) % 360.0 - 180.0
        away = off < 0.0 if wp.turn == "R" else off > 0.0
        if away and abs(off) <= ACT_DF_TURNED_DEG:
            return ACT_DF_TURNED_REASON
        if self._df_turn_path(wp, start, track_true, self._last_gs_kt) is None:
            return ACT_DF_TOO_CLOSE_REASON
        return None

    def _cmd_dto(self, arg, position, dto_staged):
        if arg is not None:
            k = self._slot_arg(arg)
            self._activate_direct_to_slot(k, position)
            return

        if not dto_staged or not dto_staged[0]:
            raise _Reject("BAD SLOT")
        ident, lat, lon, wtype = dto_staged
        match_slot = None
        for i, wp in enumerate(self.route, start=1):
            if (
                wp.id == ident
                and abs(wp.lat - lat) <= DTO_MATCH_TOLERANCE_DEG
                and abs(wp.lon - lon) <= DTO_MATCH_TOLERANCE_DEG
            ):
                match_slot = i
                break
        if match_slot is not None:
            self._activate_direct_to_slot(match_slot, position)
            return

        # Off-route direct-to: the plan (if any) stays loaded but inactive.
        ac_lat, ac_lon = self._require_position(position)
        self._begin_activation()
        self.mode = "DIRECT"
        self.act_leg = 0
        self.from_point = Point(ac_lat, ac_lon)
        self.to_point = Point(lat, lon, ident)

    def _activate_direct_to_slot(self, k, position):
        # RS1: a direct-to a fix inside an airway (or procedure) leaves the
        # segment table alone. Slots k..LAST are still that one segment, so
        # FPLACTSEG keeps reporting it and FPLSEGREM counts from the
        # aircraft to k and on to the exit. The table is the editor's to
        # write (one key, one writer). An editor re-commit that keeps the
        # fix keeps this direct-to (load_route).
        ac_lat, ac_lon = self._require_position(position)
        faf_idx, map_idx = self._faf_map_idx()
        self._begin_activation()
        self.mode = "DIRECT"
        self.act_leg = k
        self.from_point = Point(ac_lat, ac_lon)
        self.to_point = Point.from_waypoint(self.route[k - 1])
        if faf_idx is not None and map_idx is not None and faf_idx < k < map_idx:
            # Direct-to a fix between the FAF and the MAP does not activate
            # approach scaling (guide 3-47).
            self._approach_suppressed = True

    def _cmd_dtox(self, position):
        if self.count == 0:
            # A bare DTO is accepted with no plan loaded, so DIRECT-with-no-
            # plan is reachable. With no leg to rejoin, cancelling it just
            # drops navigation back to NONE (fix-gateway #81).
            if self.mode == "DIRECT":
                self._reset_activation()
                return
            raise _Reject("NO PLAN")
        ac_lat, ac_lon = self._require_position(position)

        best_slot = None
        best_xtk = None
        for i in range(2, self.count + 1):
            wp_from = self.route[i - 2]
            wp_to = self.route[i - 1]
            leg_len = geo.distance_nm(wp_from.lat, wp_from.lon, wp_to.lat, wp_to.lon)
            atd = geo.along_track_nm(wp_from.lat, wp_from.lon, wp_to.lat, wp_to.lon, ac_lat, ac_lon)
            if 0.0 <= atd <= leg_len:
                xtk = abs(geo.cross_track_nm(wp_from.lat, wp_from.lon, wp_to.lat, wp_to.lon, ac_lat, ac_lon))
                if best_xtk is None or xtk < best_xtk:
                    best_xtk = xtk
                    best_slot = i

        self._begin_activation()
        self.mode = "LEG"
        if best_slot is not None:
            self.act_leg = best_slot
            self.from_point = Point.from_waypoint(self.route[best_slot - 2])
            self.to_point = Point.from_waypoint(self.route[best_slot - 1])
        else:
            nearest_i = min(
                range(1, self.count + 1),
                key=lambda i: geo.distance_nm(ac_lat, ac_lon, self.route[i - 1].lat, self.route[i - 1].lon),
            )
            self.act_leg = nearest_i
            self.to_point = Point.from_waypoint(self.route[nearest_i - 1])
            if nearest_i > 1:
                self.from_point = Point.from_waypoint(self.route[nearest_i - 2])
            else:
                self.from_point = Point(ac_lat, ac_lon)

    def _cmd_susp(self):
        if self.mode == "NONE":
            raise _Reject("NO PLAN")
        if self.obs_crs is not None:
            raise _Reject("IN OBS")   # OBS already holds the waypoint; OBS OFF leaves it
        self.suspended = True
        # SUSP keeps the TO waypoint, so it keeps that waypoint's leg too:
        # a SUSP in a fly-by turn takes the desired track back from the
        # next leg. RESUME re-enters the turn if it is still ahead.
        self._turning = False
        self._turn_arc = None

    def _cmd_resume(self, position):
        if self.obs_crs is not None:
            raise _Reject("IN OBS")
        if self._map_suspended:
            faf_idx, map_idx = self._faf_map_idx()
            self._missed = True
            self._map_suspended = False
            self.suspended = False
            if map_idx is not None and map_idx < self.count:
                self.from_point = Point.from_waypoint(self.route[map_idx - 1])
                self.act_leg = map_idx + 1
                self.to_point = Point.from_waypoint(self.route[map_idx])
                self.mode = "LEG"
                self._cmd_msg = f"SEQ {self.route[map_idx - 1].id} -> {self.route[map_idx].id}"
            else:
                self._cmd_msg = "NO MISSED APPROACH LEGS"
            self._prev_atd = None
            self._clear_leg_phase()
            if map_idx is not None and map_idx < self.count and position is not None and position[2]:
                # A missed approach that opens with a coded DF turns from
                # where the aircraft is, on the final course it was flying
                # past the MAP (AER-4541).
                self._df_turn_start(self.route[map_idx], Point(position[0], position[1]),
                                    self._cycle_dtk_true, self._cycle_gs_kt)
            return
        if self._on_vector_leg():
            self._resume_from_vectors(position)
            return
        if self._on_hm_hold():
            # RESUME while flying a published HM hold (PA13) means "exit at
            # completion of the current circuit", not "un-suspend" -- the
            # hold is actively flown (live CDI, not blanked like a vector
            # SUSP), so there is nothing to resume into except the plan's
            # normal suspended flag if the pilot had also frozen it.
            self.suspended = False
            if self.act_leg >= self.count:
                # A hold coded as the last slot has nothing to exit to:
                # the pattern goes on (can_exit=False), so say why rather
                # than ack an exit that will never come (HOLDFIX4). A
                # later commit that adds a leg after it arms as normal.
                self._cmd_msg = "NO NEXT LEG"
                return
            self._hold_exit_requested = True
            self._cmd_msg = "HOLD EXIT ARMED"
            return
        if self.mode == "NONE":
            raise _Reject("NO PLAN")
        self.suspended = False

    def _resume_from_vectors(self, position):
        """RESUME off a vector leg (PA4, guardrail 4): the box never
        invented a heading while suspended, so there is no track to
        rejoin -- sequence onto the next leg, FROM the aircraft's present
        position. What that means depends on the next leg (fix-gateway
        #174): a TF or DF is the line from where the aircraft is now, like
        a DTO, and a DF's coded turn is not flown (no arrival track,
        _df_turn_start). A CF ignores the FROM point and is flown on its
        coded course (_leg_from_anchor), so RESUME is an intercept of that
        course -- what a pilot cleared to "intercept the course to FLOUT"
        flies. WPFROM reads empty either way: a vector leg ends at an
        altitude, an intercept or a manual termination, not at a fix to
        name. With no next leg to
        join, stay suspended (there is nothing safe to fly toward) and
        just post the reason -- unlike the MAP case, there is no extended
        final-approach course to keep flying here."""
        ac_lat, ac_lon = self._require_position(position)
        next_idx = self.act_leg + 1
        if next_idx > self.count:
            self._cmd_msg = "NO NEXT LEG"
            return
        self._begin_activation()
        self.mode = "LEG"
        self.act_leg = next_idx
        self.from_point = Point(ac_lat, ac_lon)
        self.to_point = Point.from_waypoint(self.route[next_idx - 1])
        self._cmd_msg = f"RESUME NAV -> {self.route[next_idx - 1].id}"

    def _cmd_obs(self, arg, position):
        """FPLCMD OBS <deg> (OBS2): enter OBS on the TO waypoint with this
        magnetic course, or change the course while in OBS. FPLCMD OBS OFF:
        leave it.

        Refused with no active waypoint or no position, and on legs where
        the box flies a path of its own that a pilot course would replace:
        the final approach course (FAF to MAP, and a MAP however it is
        reached, the auto-suspend included), coded holds and procedure
        turns, vector legs, and an altitude-terminated leg with no fix to
        hold (a CA, or an FA past its fix). SUSP is the tool there, as on
        the GTN and GNX, which show SUSP for "leg types that do not support
        OBS" (GTN p.3-102).

        Entering OBS drops a fly-by turn in progress and a DF's coded turn,
        as SUSP does, and takes over from a pilot SUSP."""
        if arg is not None and arg.upper() == "OFF":
            self._cmd_obs_off(position)
            return
        crs = self._obs_course_arg(arg)
        if not self.obs_available:
            raise _Reject(OBS_DATABASE_REASON)
        if self.mode == "NONE" or self.to_point is None:
            raise _Reject(OBS_NO_WPT_REASON)
        if position is None or not position[2]:
            raise _Reject(OBS_NO_POSITION_REASON)
        reason = self._obs_refusal()
        if reason is not None:
            raise _Reject(reason)
        self.obs_crs = crs
        self.suspended = False
        self._turning = False
        self._turn_arc = None
        self._clear_leg_phase()
        self._prev_atd = None
        self.from_point = self._obs_anchor(self._cycle_magvar_deg)
        self._cmd_msg = f"OBS {crs:g}"

    @staticmethod
    def _obs_course_arg(arg):
        try:
            crs = float(arg)
        except (TypeError, ValueError):
            raise _Reject("PARSE")
        if not 0.0 <= crs <= 360.0:   # also refuses nan; inf is out of range
            raise _Reject("PARSE")
        return crs % 360.0

    def _obs_refusal(self):
        """The FPLMSG reason OBS cannot be entered on the active leg, or
        None. An off-route Direct-To's target is a plain fix."""
        if not self.act_leg:
            return None
        wp = self.route[self.act_leg - 1]
        if wp.pt in PT_VECTOR:
            return OBS_VECTORS_REASON
        faf_idx, map_idx = self._faf_map_idx()
        if wp.flags & FLAG_MAP or (faf_idx is not None and faf_idx < self.act_leg <= map_idx):
            return OBS_FINAL_REASON
        if wp.pt in PT_HOLD:
            return OBS_HOLD_REASON
        if wp.pt in PT_PROC_TURN:
            return OBS_PROC_TURN_REASON
        if wp.pt == "CA" or (wp.pt == "FA" and self._leg_phase == LEGPHASE_FA_COURSE):
            return OBS_NO_FIX_REASON
        return None

    def _obs_anchor(self, magvar_deg):
        """A point on the OBS course line, CF_VIRTUAL_FROM_NM behind the TO
        waypoint: the course is magnetic, made true with MAGVAR as a CF's
        coded course is (_leg_from_anchor)."""
        to = self.to_point
        true_course = geo.wrap360(self.obs_crs - magvar_deg)
        return Point(*geo.destination_point(to.lat, to.lon, geo.wrap360(true_course + 180.0), CF_VIRTUAL_FROM_NM))

    def _cmd_obs_off(self, position):
        """Leave OBS. Sequencing is enabled again, and "the unit will
        automatically select the next waypoint in the flight plan once the
        aircraft has crossed the present active-to waypoint" (GNS 430W
        p.198). So past the fix (FROM) it sequences to the next leg now, as
        RESUME does past a fix. Short of it (TO) the TO waypoint stays, and
        the leg into it keeps the OBS course (G1000 p.62: it resumes
        "following the course set in OBS Mode"): the FROM point stays on
        that line and the slot's own leg decides what it means, as after
        RESUME off vectors -- a TF or DF flies the OBS line, a CF its coded
        course. The last waypoint and an off-route Direct-To have nothing
        to sequence to and stay on the fix."""
        if self.obs_crs is None:
            raise _Reject("NOT IN OBS")
        self.obs_crs = None
        self._prev_atd = None
        to = self.to_point
        fr = self.from_point   # the OBS line's anchor, as of the last cycle
        past = (position is not None and position[2]
                and geo.along_track_distance_to_waypoint_nm(fr.lat, fr.lon, to.lat, to.lon,
                                                            position[0], position[1]) < 0.0)
        if past and not self._is_final(self.act_leg):
            self._sequence(to)
            self._cmd_msg, self._pending_msg = self._pending_msg, None
        else:
            self._cmd_msg = "OBS OFF"

    def _cmd_raim(self, args, position, dto_staged):
        """RAIM [<ident> [<utc>]] (RAIM3): ask for a RAIM prediction at a
        waypoint and time. With no ident, the plan's destination; with no
        time, the waypoint's ETA along the plan. The ident is looked up in
        the plan, then in the direct-to staging keys (the editor stages any
        waypoint there with its position). The prediction itself runs in
        the plugin, off this thread, and answers on RAIMPRED; this only
        checks the request and leaves it in raim_request. Nothing the engine
        flies changes."""
        if not self.raim_available:
            raise _Reject(RAIM_DATABASE_REASON)
        utc = None
        if len(args) > 1:
            utc = _parse_utc(args[1])
            if utc is None:
                raise _Reject(RAIM_BAD_TIME_REASON)
        if not args:
            dest = self._raim_destination()
            if dest is None:
                raise _Reject(RAIM_NO_WPT_REASON)
            ident, lat, lon, slot = dest
        else:
            ident = args[0].upper()
            slot = self._raim_slot(ident)
            if slot is not None:
                wp = self.route[slot - 1]
                lat, lon = wp.lat, wp.lon
            elif dto_staged and dto_staged[0] and dto_staged[0].upper() == ident:
                lat, lon = dto_staged[1], dto_staged[2]
            else:
                raise _Reject(RAIM_NO_WPT_REASON)
        self.raim_request = {"point": Point(lat, lon, ident), "slot": slot, "utc": utc}

    def _raim_slot(self, ident):
        """The slot named ident: the first from the active leg on, else the
        first anywhere."""
        named = [k for k, w in enumerate(self.route, start=1) if w.id.upper() == ident]
        start = self.act_leg if self.mode != "NONE" and self.act_leg else 1
        ahead = [k for k in named if k >= start]
        return (ahead or named or [None])[0]

    def _raim_destination(self):
        """(ident, lat, lon, slot) of where the plan ends: an off-route
        direct-to's fix; else an airport coded after the MAP, the MAP, or
        the last slot. None with no plan."""
        if self.mode == "DIRECT" and not self.act_leg and self.to_point is not None:
            return self.to_point.id, self.to_point.lat, self.to_point.lon, None
        if not self.route:
            return None
        _faf, map_idx = self._faf_map_idx()
        k = map_idx or self.count
        if map_idx:
            later = [j for j in range(map_idx + 1, self.count + 1) if self.route[j - 1].type == TYPE_AIRPORT]
            k = later[-1] if later else k
        wp = self.route[k - 1]
        return wp.id, wp.lat, wp.lon, k

    def _cmd_scale(self, arg):
        mapping = {"0.3": 0.3, "1.0": 1.0, "2.0": 2.0}
        if arg == "AUTO":
            self.scale_manual = None
        elif arg in mapping:
            self.scale_manual = mapping[arg]
        else:
            raise _Reject("PARSE")

    def _cmd_rules(self, args):
        """RULES VFR|IFR (FUELRING4): the flight's rules, for the reserve.
        Anything else is PARSE; only clearing the plan unsets them."""
        if not self.rules_available or len(args) != 1 or args[0].upper() not in RULES_WORDS:
            raise _Reject("PARSE")
        self.rules = RULES_WORDS[args[0].upper()]

    def _cmd_altn(self, args):
        """ALTN <ident> <lat> <lon> (FUELRING4): the alternate, its position
        as the panel resolved it (deg, north and east positive). A bare ALTN
        removes it. A missing or unreadable field, or a position off the
        globe, is PARSE and leaves the alternate as it was."""
        if not self.rules_available:
            raise _Reject("PARSE")
        if not args:
            self.altn = None
            return
        if len(args) != 3:
            raise _Reject("PARSE")
        try:
            lat, lon = float(args[1]), float(args[2])
        except ValueError:
            raise _Reject("PARSE")
        # NaN fails both comparisons, so it is refused here too.
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise _Reject("PARSE")
        self.altn = Point(lat, lon, args[0])

    def _destination_index(self):
        """FPLDESTIDX (FUELRING4): the slot FPLDESTDIS measures to, or None
        when it measures to no slot -- no plan, an off-route direct-to (its
        fix is not in the plan), a vector leg (no distance at all), or the
        missed being flown (the destination is behind). A plan fact: it
        does not depend on the position being good."""
        if not self.route:
            return None
        if self.mode == "DIRECT" and not self.act_leg:
            return None
        if self._on_vector_leg():
            return None
        return self._destination_slot()

    def flight_outputs(self):
        """FPLRULES, FPLALTN*, FPLALTNDIS and FPLDESTIDX (FUELRING4), with
        their `fail` flags: the alternate's position fails with no
        alternate, and its distance (great circle, from the destination
        slot) with no alternate or no destination slot."""
        dest = self._destination_index()
        altn = self.altn
        altn_dis = None
        if altn is not None and dest is not None:
            wp = self.route[dest - 1]
            altn_dis = geo.distance_nm(wp.lat, wp.lon, altn.lat, altn.lon)
        return {
            "rules": self.rules,
            "altn": altn.id if altn else "",
            "altn_lat": altn.lat if altn else 0.0,
            "altn_lon": altn.lon if altn else 0.0,
            "altn_fail": altn is None,
            "altn_dis": altn_dis if altn_dis is not None else 0.0,
            "altn_dis_fail": altn_dis is None,
            "dest_idx": dest or 0,
            "dest_idx_fail": dest is None,
        }

    # ------------------------------------------------------------------
    # Per-cycle guidance update
    # ------------------------------------------------------------------
    def update(self, ac_lat, ac_lon, gs_kt, magvar_deg, position_ok, fix_type_ok, accuracy_nm, now, alt_ft=None,
               position_time=None, integrity_monitored=False, vertical_inputs=None, track_true=None):
        """Recompute all engine outputs for one position/timer cycle.

        fix_type_ok: True/False/None (None = the fix-type key is not
        actively publishing -- skip that gate, matching the bench's X-Plane
        FMS which writes neither GPS_FIX_TYPE nor GPS_ACCURACY_HORIZ).
        accuracy_nm: the integrity gate's horizontal bound in nm, or None
        if there is none: a protection level, or the accuracy stand-in.
        integrity_monitored: True when accuracy_nm is a protection level
        (HPL1); False when it is the stand-in or None, which the engine
        publishes as integrity unmonitored (FPLINTMON) and never restricts.
        alt_ft: current indicated altitude in feet, or None if not
        published (PA13) -- the termination input for CA/FA and HA holds;
        None never terminates one (guardrail 1's "never invent" extended to
        altitude the same way position_ok's staleness gate already treats
        "no data" as "don't guess").
        position_time: when ac_lat/ac_lon were produced (AER-4217), or None
        for "now". The staleness bound runs from this time, so a position
        that is still flagged good but has not been refreshed fails after
        POSITION_TIMEOUT_S like any other.
        vertical_inputs: the VPL and the geometric altitude, a
        vertical.Inputs (VNAV2b); None reads as neither written.
        track_true: the true ground track, or None when it is not good
        (MISSHDG1): a heading leg judges where it meets its course from it.

        Returns a dict of output values (see OUTPUT_KEYS below) plus an
        optional "msg" key (only present when there is a new FPLMSG to post).
        """
        self._pending_msg = None
        if gs_kt is not None:
            self._last_gs_kt = gs_kt
        self._cycle_track, self._cycle_now = track_true, now

        if position_ok:
            self._last_good_time = now if position_time is None else position_time
            self._last_lat, self._last_lon = ac_lat, ac_lon
        elif self._last_lat is not None:
            ac_lat, ac_lon = self._last_lat, self._last_lon

        stale = self._last_good_time is None or (now - self._last_good_time) > POSITION_TIMEOUT_S
        vin = vertical_inputs if vertical_inputs is not None else vnav.Inputs()
        if stale or fix_type_ok is False:
            out = self._fail_outputs()
            self._add_hold_entry(out, magvar_deg)
            out["integmon"] = integrity_monitored is True
            # No position, or no 3-D fix: a held level is flagged (cause 1).
            self._add_vertical(out, False, None, vin, failed=True)
            return out

        self._fas_hal_nm = self.vertical.lateral_hal_nm()

        out = self._compute_guidance(ac_lat, ac_lon, gs_kt, magvar_deg, alt_ft)
        self._add_hold_entry(out, magvar_deg)
        self._compute_phase_and_integrity(out, ac_lat, ac_lon, accuracy_nm)
        if out.pop("vectors", False):
            out["phase"] = "VECTORS"  # PA4 guardrail 4 -- wins over ENR/TERM/LNAV
        elif out.pop("hold", False):
            out["phase"] = "HOLD"     # PA13 -- flying a published HM/HF/HA circuit
        elif out.pop("pturn", False):
            out["phase"] = "PTURN"    # PA13 -- flying a PI procedure turn
        elif out.pop("heading", False):
            out["phase"] = "HEADING"  # MISSHDG1 -- flying a coded heading to its course
        out["susp_map"] = self._suspended_at_map()
        out["integmon"] = integrity_monitored is True
        self._add_vertical(out, fix_type_ok, self._dist_to_map_nm(ac_lat, ac_lon), vin, position=(ac_lat, ac_lon))
        if self._pending_msg is not None:
            out["msg"] = self._pending_msg
        return out

    # ------------------------------------------------------------------
    # Vertical guidance (VNAV2b)
    # ------------------------------------------------------------------
    def set_vertical_path(self, path, restoring=False, fas=None):
        """The loaded approach's coded vertical path (vertical.CodedPath)
        and FAS block (vertical.FasPath, VNAV2c), each or both None. A
        different approach releases the held level; a restore keeps it."""
        self.vertical.set_path(path, keep_held=restoring, fas=fas)

    def _add_vertical(self, out, fix_type_ok, dist_to_map_nm, vin, failed=False, position=None):
        faf_idx, map_idx = self._faf_map_idx()
        on_final = faf_idx is not None and faf_idx <= self.act_leg <= map_idx
        v = self.vertical.update(out["apr"] == APR_ARMED, out["apr"] == APR_ACTIVE, on_final, self.aprtype,
                                 out["integ"], fix_type_ok, dist_to_map_nm, vin, failed=failed, position=position)
        out.update({"aprlvl": v["level"], "vmode": v["vmode"], "vdev": v["vdev"], "vdevfs": v["vdevfs"],
                    "vdevv": v["vdevv"], "vflgc": v["vflgc"], "gsi": v["gsi"], "gsv": v["gsv"]})

    def _dist_to_map_nm(self, ac_lat, ac_lon):
        """Along the plan to the MAP: along-track on the active leg, then
        the legs to the MAP. Straight to the MAP with no active leg (an
        armed plan not yet flown). None past the MAP, or with no MAP."""
        faf_idx, map_idx = self._faf_map_idx()
        if map_idx is None:
            return None
        mp = self.route[map_idx - 1]
        if not self.act_leg:
            return geo.distance_nm(ac_lat, ac_lon, mp.lat, mp.lon)
        if self.act_leg > map_idx:
            return None
        to = self.route[self.act_leg - 1]
        fr = self.from_point
        if fr is None:
            dist = geo.distance_nm(ac_lat, ac_lon, to.lat, to.lon)
        else:
            dist = max(0.0, geo.along_track_distance_to_waypoint_nm(fr.lat, fr.lon, to.lat, to.lon, ac_lat, ac_lon))
        for i in range(self.act_leg, map_idx):
            a, b = self.route[i - 1], self.route[i]
            dist += geo.distance_nm(a.lat, a.lon, b.lat, b.lon)
        return dist

    def _add_hold_entry(self, out, magvar_deg):
        """The next hold's entry (HOLDENT1), after this cycle's sequencing:
        a hold reached this cycle reads committed at once. Kept through
        failed guidance like FPLACTSEG -- it is the plan's, and a committed
        entry is the one being flown -- with the last good position for a
        prediction that needs one."""
        position = None if self._last_lat is None else (self._last_lat, self._last_lon)
        out["hold_slot"], out["hold_ent"], out["hold_commit"] = self._hold_entry_outputs(position, magvar_deg)

    def _fail_outputs(self):
        out = {
            "state": self._display_state(),
            "susp_map": self._suspended_at_map(),
            "act_leg": self.act_leg,
            "phase": "",
            "apr": self.apr,
            "integ": True,
            "cdiscale": 2.0,
            "crs": 0.0,
            "xtk": 0.0,
            "cdi": 0.0,
            "tf": TF_OFF,
            "fr_lat": 0.0,
            "fr_lon": 0.0,
            "wp_from": "",
            "wp_next": "",
            "wp_lat": 0.0,
            "wp_lon": 0.0,
            "wp_name": "",
            "wp_dis": 0.0,
            "wp_ete": 0,
            "rem_dis": 0.0,
            "rem_ete": 0,
            "dest_dis": 0.0,
            "dest_ete": 0,
            "act_seg": self._segment_index(self.act_leg),
            "seg_rem": 0.0,
            "alert": False,
            "fail": True,
            "turn": "",
            # The waypoint positions are blanked here, so they are flagged
            # failed too: 0.0/0.0 is not a waypoint (NULLWP1).
            "wp_fail": True,
            "fr_fail": True,
        }
        return out

    def _display_state(self):
        if self.obs_crs is not None:
            return STATE_OBS
        if self.suspended:
            return STATE_SUSP
        return {"NONE": STATE_NONE, "LEG": STATE_LEG, "DIRECT": STATE_DIRECT}[self.mode]

    def _suspended_at_map(self):
        """FPLSUSPMAP (G49): 1 only while the SUSP is the MAP auto-suspend,
        the one RESUME turns into the missed approach. A pilot SUSP is 0
        even past the MAP: held from before the MAP (the auto-suspend never
        fires over an existing SUSP) or after a missed with no MAHP leg."""
        return 1 if self.suspended and self._map_suspended else 0

    def _turn_anticipation_for(self, to_wp, anchor, to, gs_kt, next_idx=None):
        """d_ta for the active leg, or 0.0 (fly-over: no predictive
        anticipation) for a TO fix coded fly-over (FLAG_FLYOVER) or (PA13)
        a transition into or out of any Tier-2 leg -- an arc's exit
        tangent, a hold/PT's outbound/inbound pair and a CA/FA's open-ended
        course are not the simple bearing-delta case this anticipation
        formula was built for, so those transitions are abeam-triggered
        only, never anticipated early (fix-gateway#44: a hold coded at the
        TO fix also makes the next leg zero-length, so its bearing is
        meaningless as a turn). The FAF and the fixes between it and the
        MAP follow their coding like any other fix (TURN4, AER-4761): the
        procedure design criteria allow a turn at the FAF only when it is
        fly-by. The MAP never gets here: it never auto-sequences. A turn
        over MAX_FLYBY_TURN_DEG is flown as a fly-over too (TURN2).
        `next_idx` is the route index of the leg after the turn, the active
        leg's by default; turn_anticipations passes the ones ahead."""
        if to_wp.pt in PT_TIER2:
            return 0.0
        if to_wp.flags & FLAG_FLYOVER:
            return 0.0
        next_idx = self.act_leg if next_idx is None else next_idx
        next_wp = self.route[next_idx] if next_idx < self.count else None
        # Into a DF with a coded turn (AER-4541) the turn is the DF's own,
        # flown from the fix: no fly-by turn ahead of it.
        if next_wp is None or next_wp.pt in PT_TIER2 or self._df_coded_turn(next_wp):
            return 0.0
        in_course, out_course = self._turn_courses(anchor, to, next_wp)
        delta = _course_change_deg(in_course, out_course)
        if delta > MAX_FLYBY_TURN_DEG:
            return 0.0
        return turn_anticipation_nm(gs_kt, delta, self.turn_bank_deg)

    def _reversal_lead_nm(self, to_wp, anchor, to, gs_kt):
        """The lead a fly-by turn would take at the fix `to`, for a turn
        flown as a fly-over only because it is over MAX_FLYBY_TURN_DEG
        (brief 3.3.1 row 3); None for every other fix. Coded fly-over fixes
        and Tier-2 transitions are fly-over by the procedure, not by the
        engine, and keep sequencing abeam only (row 4, row 7)."""
        if to_wp.pt in PT_TIER2 or to_wp.pt in PT_VECTOR or to_wp.flags & FLAG_FLYOVER:
            return None     # a heading leg's turn onto its course (MISSHDG1) is its own
        next_wp = self.route[self.act_leg] if 0 < self.act_leg < self.count else None
        if (next_wp is None or next_wp.pt in PT_TIER2 or next_wp.pt in PT_VECTOR
                or self._df_coded_turn(next_wp)):
            return None
        in_course, out_course = self._turn_courses(anchor, to, next_wp)
        delta = _course_change_deg(in_course, out_course)
        if delta <= MAX_FLYBY_TURN_DEG:
            return None
        return turn_anticipation_nm(gs_kt, delta, self.turn_bank_deg)

    def _turned_back_short(self, to_wp, anchor, to, gs_kt, ac_lat, ac_lon):
        """True once an aircraft that turned back short of a row-3 fix has
        passed its closest approach to it (TURN2b, AER-5324). In straight
        flight the closest approach is abeam, where the abeam rule fires
        anyway; this only adds the turn that never gets there."""
        lead = self._reversal_lead_nm(to_wp, anchor, to, gs_kt)
        if lead is None:
            self._reversal_closest = None
            return False
        key = (self.act_leg, anchor.lat, anchor.lon, to.lat, to.lon)
        dist = geo.distance_nm(ac_lat, ac_lon, to.lat, to.lon)
        if self._reversal_closest is None or self._reversal_closest[0] != key:
            self._reversal_closest = (key, dist)
            return False
        closest = min(self._reversal_closest[1], dist)
        self._reversal_closest = (key, closest)
        return closest <= lead and dist >= closest + REVERSAL_PASSED_NM

    @staticmethod
    def _turn_courses(anchor, to, next_wp):
        """True courses at the fix `to`: arriving on the great circle from
        anchor, and leaving toward next_wp. The arrival course is taken at
        the fix, not at anchor, so a long leg's convergence is not read as
        a turn."""
        in_course = geo.wrap360(geo.bearing_deg(to.lat, to.lon, anchor.lat, anchor.lon) + 180.0)
        out_course = geo.bearing_deg(to.lat, to.lon, next_wp.lat, next_wp.lon)
        return in_course, out_course

    def _past_turn_bisector(self, anchor, to, ac_lat, ac_lon):
        """True once the aircraft has crossed the bisector of the turn at
        the fix `to` (AER-4675): the line through the fix at right angles
        to the mean of the arrival and departure courses. The arc of a
        fly-by turn crosses it at its midpoint. At a straight-through fix
        it is the abeam line."""
        in_course, out_course = self._turn_courses(anchor, to, self.route[self.act_leg])
        mean = geo.wrap360(in_course + ((out_course - in_course + 180.0) % 360.0 - 180.0) / 2.0)
        back_lat, back_lon = geo.destination_point(to.lat, to.lon, geo.wrap360(mean + 180.0), 1.0)
        return geo.along_track_distance_to_waypoint_nm(back_lat, back_lon, to.lat, to.lon, ac_lat, ac_lon) <= 0.0

    def _fly_by_arc(self, anchor, to, d_ta):
        """The arc of the fly-by turn at the fix `to` that starts d_ta
        before it (AER-4715): tangent to the arriving leg at turn start and
        to the next leg d_ta past the fix, so its radius is
        d_ta / tan(delta/2). That is the turn radius d_ta was computed from,
        except where turn_anticipation_nm capped d_ta at 5 nm: there it is
        the tighter arc that still joins the two legs from where the turn
        started. A turn over MAX_FLYBY_TURN_DEG never gets here (TURN2).
        None for a course change too small to bend the path (ARC_MIN_DEG)."""
        in_course, out_course = self._turn_courses(anchor, to, self.route[self.act_leg])
        delta = (out_course - in_course + 180.0) % 360.0 - 180.0
        if abs(delta) < ARC_MIN_DEG or d_ta <= 0.0:
            return None
        half = math.radians(abs(delta)) / 2.0
        back = geo.wrap360(in_course + 180.0)
        inside = geo.wrap360(back + ((out_course - back + 180.0) % 360.0 - 180.0) / 2.0)
        c_lat, c_lon = geo.destination_point(to.lat, to.lon, inside, d_ta / math.sin(half))
        x_lat, x_lon = geo.destination_point(to.lat, to.lon, out_course, d_ta)
        return {
            "leg": self.act_leg,
            "lat": c_lat,
            "lon": c_lon,
            "r_nm": d_ta / math.tan(half),
            "cw": delta > 0.0,
            "sweep_deg": abs(delta),
            "exit_lat": x_lat,
            "exit_lon": x_lon,
        }

    def turn_anticipations(self, gs_kt, magvar_deg):
        """FPLfTA (TURN3, AER-5418): for each slot, the d_ta of the fly-by
        turn at its fix, or 0.0 where the engine will not turn there by
        anticipation. The map draws a slot's turn as the arc tangent to the
        leg into the fix and the leg out of it, d_ta from the fix on both
        (_fly_by_arc), so the engine decides every case and the map only
        draws.

        - The turn in progress, from turn start until _turn_arc_xtk drops
          its arc (across the bisector, to the arc's end): the d_ta of the
          arc fixed at turn start, which the needle is measured from.
        - The active fix before turn start: the d_ta the engine is testing
          against this cycle, from the active leg's own anchor (a direct-to
          or a CF course included).
        - Fixes ahead: the same rule at the current groundspeed, with the
          leg in from the slot before (or the coded course, for CF). They
          are predictions: each one is fixed when its turn starts.
        - 0.0 for a fix already passed, a fix the engine never anticipates
          (fly-over, Tier 2 either side, over MAX_FLYBY_TURN_DEG, into a
          vector leg, the last slot and the MAP), a course change under
          ARC_MIN_DEG, while suspended or turning with no arc, and with no
          plan leg active.

        Call after update(), so the turn state is this cycle's."""
        ta = [0.0] * self.count
        if self.mode == "NONE" or not self.act_leg or self.to_point is None:
            return ta
        arc = self._turn_arc
        if arc is not None and self.route[arc["leg"] - 1].pt not in PT_VECTOR:
            # A heading leg's turn onto its course (MISSHDG1) is at no fix:
            # its slot's position is only a point on the heading.
            half = math.radians(arc["sweep_deg"]) / 2.0
            ta[arc["leg"] - 1] = arc["r_nm"] * math.tan(half)
        gs_kt = gs_kt or 0.0
        for slot in range(self.act_leg, self.count):
            if arc is not None and slot <= arc["leg"]:
                continue
            if self._is_final(slot) or gs_kt <= 0.0:
                continue
            to_wp = self.route[slot - 1]
            next_wp = self.route[slot]
            if to_wp.pt in PT_VECTOR or next_wp.pt in PT_VECTOR:
                continue
            to = Point.from_waypoint(to_wp)
            if slot == self.act_leg:
                if self.suspended or self._turning or self.obs_crs is not None:
                    continue
                anchor = self._leg_from_anchor(to_wp, self.from_point, self.to_point, magvar_deg)
                to = self.to_point
            elif to_wp.pt == "CF":
                back = geo.wrap360(course_true(to_wp, magvar_deg) + 180.0)
                anchor = Point(*geo.destination_point(to.lat, to.lon, back, CF_VIRTUAL_FROM_NM))
            else:
                prev = self.route[slot - 2]
                anchor = Point(prev.lat, prev.lon)
            d_ta = self._turn_anticipation_for(to_wp, anchor, to, gs_kt, next_idx=slot)
            in_course, out_course = self._turn_courses(anchor, to, next_wp)
            if d_ta > 0.0 and abs(_course_change_deg(in_course, out_course)) >= ARC_MIN_DEG:
                ta[slot - 1] = d_ta
        return ta

    def _turn_arc_xtk(self, ac_lat, ac_lon):
        """(xtk, short): the cross-track from the fly-by arc (AER-4715), or
        None where it does not apply: outside the turn it belongs to, or
        with the aircraft's radial from the arc's center not between the
        arc's ends. ``short`` is True short of the arc's start radial, in
        the roll-in lead (ROLLIN1). Clears the arc for good once the turn is
        over: the leg after the turn is active and the aircraft is past the
        arc's end, or neither the turn's waypoint nor the one after it is
        active any more."""
        arc = self._turn_arc
        if arc is None:
            return None, False
        before_seq = self._turning and self.act_leg == arc["leg"]
        after_seq = not self._turning and self.act_leg == arc["leg"] + 1
        if not (before_seq or after_seq):
            self._turn_arc = None
            return None, False
        _, to_go, xtk, _ = self._circle_geometry(
            Point(arc["lat"], arc["lon"]), arc["r_nm"], arc["cw"],
            Point(arc["exit_lat"], arc["exit_lon"]), ac_lat, ac_lon)
        if to_go < 0.0:
            if after_seq:
                self._turn_arc = None
            return None, False
        if to_go > arc["r_nm"] * math.radians(arc["sweep_deg"]):
            return None, True  # short of the arc's start radial
        return xtk, False

    def _next_leg_geometry(self, to, ac_lat, ac_lon, magvar_deg):
        """atd, xtk and true DTK on the leg after the TO fix `to`, flown
        from that fix: the desired track in a fly-by turn (AER-4675). Only
        reached for a next leg turn anticipation applies to (not Tier 2)."""
        next_wp = self.route[self.act_leg]
        next_to = Point.from_waypoint(next_wp)
        anchor = self._leg_from_anchor(next_wp, to, next_to, magvar_deg)
        return self._line_geometry(anchor, next_to, ac_lat, ac_lon)

    def _active_leg_arrival_from(self):
        """The point the active leg arrives at its fix from: the FROM point,
        or, for a DF that opened with its coded turn (AER-4541), the turn's
        end -- a hold at its fix is entered from that track, not from the
        line from where the DF began."""
        if self._df_turn is not None:
            return Point(self._df_turn["exit_lat"], self._df_turn["exit_lon"])
        return self.from_point

    def _sequence(self, reached_to):
        prev_from = self._active_leg_arrival_from()
        old_wp = self.route[self.act_leg - 1]
        self.from_point = reached_to
        self.act_leg += 1
        new_to = Point.from_waypoint(self.route[self.act_leg - 1])
        self.to_point = new_to
        self.mode = "LEG"
        # PA13: CA/FA-course terminate at the aircraft's position, no ident;
        # MISSHDG1: a heading leg where it meets its course or its altitude.
        label = reached_to.id or ("HDG %03.0f" % old_wp.crs if old_wp.pt in PT_HEADING else "ALT")
        self._pending_msg = f"SEQ {label} -> {new_to.id}"
        self._prev_atd = None
        self._turning = False
        self._clear_leg_phase()
        new_wp = self.route[self.act_leg - 1]
        if (
            new_wp.pt in (PT_HOLD | PT_PROC_TURN)
            and geo.distance_nm(reached_to.lat, reached_to.lon, new_to.lat, new_to.lon) < COINCIDENT_FIX_NM
        ):
            self._start_pattern(new_wp, self._arrival_track_true(prev_from, reached_to))
        # The track the leg just flown ended on: this cycle's desired track,
        # computed before it sequenced.
        self._df_turn_start(new_wp, reached_to, self._cycle_dtk_true, self._cycle_gs_kt)

    @staticmethod
    def _arrival_track_true(fr, fix):
        """The track at fix of the great circle from fr, or None if there is
        no distinct FROM point to have come from."""
        if fr is None or geo.distance_nm(fr.lat, fr.lon, fix.lat, fix.lon) < COINCIDENT_FIX_NM:
            return None
        return geo.wrap360(geo.bearing_deg(fix.lat, fix.lon, fr.lat, fr.lon) + 180.0)

    def _start_pattern(self, to_wp, arrival_true):
        """The hold/PT fix has just been reached on arrival_true (true, None
        if unknown). A PI turns outbound. A hold picks its AIM 5-3-8 entry
        (direct when the arrival track is unknown) and fixes its turn
        radius and entry leg from this cycle's GS."""
        self._prev_atd = None
        if to_wp.pt not in PT_HOLD:
            self._pt_gs_kt = max(PT_MIN_GS_KT, self._cycle_gs_kt)   # until the next cycle
            self._leg_phase = LEGPHASE_OUTBOUND
            return
        inbound_true = course_true(to_wp, self._cycle_magvar_deg)
        if arrival_true is None:
            self._hold_entry = HOLD_ENTRY_DIRECT
        else:
            self._hold_entry = hold_entry(inbound_true, to_wp.turn, arrival_true)
        self._ensure_hold_dims(self._cycle_gs_kt)
        self._leg_phase = LEGPHASE_TURN_OUT if self._hold_entry == HOLD_ENTRY_DIRECT else LEGPHASE_ENTRY

    def _hold_entry_outputs(self, position, magvar_deg):
        """FPLHOLDSLOT/FPLHOLDENT/FPLHOLDCOMMIT (HOLDENT1): the next hold in
        the plan -- the active slot or the first one after it, the first in
        the plan when none is active -- and its entry. Once the hold has
        been reached it is the entry being flown (committed). Before that
        it is the entry _start_pattern will pick, from the same point and
        with the same hold_entry call, so on the planned track the two
        cannot differ. Where that point is not known until the aircraft
        gets there (_planned_arrival_from), the line from the aircraft to
        the fix stands in. position is (lat, lon) or None.

        Returns (slot, entry, committed): (0, "", False) with no hold, and
        an entry of "" when there is nothing to predict it from."""
        start = self.act_leg if self.act_leg else 1
        h = next((i for i in range(start, self.count + 1) if self.route[i - 1].pt in PT_HOLD), None)
        if h is None:
            return 0, "", False
        if h == self.act_leg and self._hold_entry is not None:
            return h, self._hold_entry, True
        hold = self.route[h - 1]
        fr, fix = self._planned_arrival_from(h)
        live = fr is None
        if live:
            if position is None:
                return h, "", False
            fr = Point(*position)
        arrival_true = self._arrival_track_true(fr, fix)
        if arrival_true is None:
            # A planned FROM at the fix is _start_pattern's "arrival
            # unknown", a direct entry. The aircraft over the fix with no
            # planned FROM gives nothing to predict from.
            return h, "" if live else HOLD_ENTRY_DIRECT, False
        inbound_true = course_true(hold, magvar_deg)
        return h, hold_entry(inbound_true, hold.turn, arrival_true), False

    def _planned_arrival_from(self, h):
        """(from, fix): the two points the arrival track at hold slot h will
        be taken between when the fix is reached. from is None where it
        depends on where the aircraft will be.

        Mirrors the two places a hold starts. A hold coded at the fix the
        slot before it ends at (TF X then HM X) starts in _sequence, at
        that slot's fix, from the point its leg arrives from
        (_active_leg_arrival_from). Any other hold flies its own leg to the
        fix and starts in _advance_hold_or_pt, from that leg's FROM point.
        A leg not yet active starts at the fix of the slot before it, as
        _sequence sets it, except after a CA/FA or vector leg, which ends
        wherever the aircraft is, and at slot 1, which ACT starts from the
        aircraft. A DF with its coded turn arrives from the turn's end,
        fixed only when the DF starts, from the GS then."""
        hold_fix = Point.from_waypoint(self.route[h - 1])
        if h == self.act_leg:
            return self.from_point, self.to_point
        k = h - 1   # the slot before the hold
        if k < 1 or self.route[k - 1].pt in (PT_ALT_TERM | PT_VECTOR):
            return None, hold_fix
        prev = Point.from_waypoint(self.route[k - 1])
        if geo.distance_nm(prev.lat, prev.lon, hold_fix.lat, hold_fix.lon) >= COINCIDENT_FIX_NM:
            return prev, hold_fix
        if k == self.act_leg:
            return self._active_leg_arrival_from(), prev
        if k < 2 or self.route[k - 2].pt in (PT_ALT_TERM | PT_VECTOR) or self._df_coded_turn(self.route[k - 1]):
            return None, prev
        return Point.from_waypoint(self.route[k - 2]), prev

    def _ensure_hold_dims(self, gs_kt):
        if self._hold_r_nm is None:
            self._hold_r_nm = hold_turn_radius_nm(gs_kt, self.turn_rate_deg_s)
        if self._hold_entry_nm is None:
            self._hold_entry_nm = max(HOLD_MIN_NM, gs_kt * HOLD_ENTRY_LEG_S / 3600.0)

    def _advance_hold_or_pt(self, to_wp, to, alt_ft, can_exit=True):
        """Phase transition for HM/HF/HA/PI once the current sub-leg's
        endpoint is reached (PA13).

        A PI (PTURN1): None -> OUTBOUND on first reaching the fix, then
        PT_OUT -> PT_REVERSE -> PT_IN. At the intercept it exits to the next
        slot when that is a CF to the same fix or to one still ahead
        (_pt_next_fix_out_nm); otherwise it flies INBOUND and exits at the
        fix.

        A hold (fix-gateway#45): on first reaching the fix, the entry
        (_start_pattern) -- direct goes straight into TURN_OUT, parallel and
        teardrop fly ENTRY and then INBOUND back to the fix. Then TURN_OUT
        -> OUTBOUND -> TURN_IN -> INBOUND around the racetrack.

        Every arrival at the fix on INBOUND (including the return from a
        parallel or teardrop entry) either exits to the next slot or goes
        around again -- HF and PI always exit, HM exits only once RESUME has
        armed it (_on_hm_hold/_cmd_resume), HA exits once alt_ft has reached
        the coded altitude. can_exit is False for a hold/PT coded as the last
        slot, which has nothing to exit to."""
        if to_wp.pt in PT_HOLD:
            nxt = {
                LEGPHASE_ENTRY: LEGPHASE_INBOUND,
                LEGPHASE_TURN_OUT: LEGPHASE_OUTBOUND,
                LEGPHASE_OUTBOUND: LEGPHASE_TURN_IN,
                LEGPHASE_TURN_IN: LEGPHASE_INBOUND,
            }
        else:
            nxt = {
                LEGPHASE_OUTBOUND: LEGPHASE_PT_OUT,
                LEGPHASE_PT_OUT: LEGPHASE_PT_REVERSE,
                LEGPHASE_PT_REVERSE: LEGPHASE_PT_IN,
                LEGPHASE_PT_IN: LEGPHASE_INBOUND,
            }
            if can_exit and self._leg_phase == LEGPHASE_PT_IN and self._pt_joins_next(to_wp):
                self._sequence(to)
                return
        if self._leg_phase is None:
            self._start_pattern(to_wp, self._arrival_track_true(self.from_point, to))
            return
        if self._leg_phase in nxt:
            self._leg_phase = nxt[self._leg_phase]
            self._prev_atd = None
            return
        exit_now = can_exit
        if to_wp.pt == "HM":
            exit_now = exit_now and self._hold_exit_requested
        elif to_wp.pt == "HA":
            exit_now = exit_now and alt_ft is not None and _alt_reached_wp(to_wp, alt_ft)
        if exit_now:
            self._sequence(to)
        else:
            self._leg_phase = LEGPHASE_TURN_OUT if to_wp.pt in PT_HOLD else LEGPHASE_OUTBOUND
            self._prev_atd = None

    def _advance_leg(self, to_wp, to, alt_ft, ac_lat, ac_lon):
        """Dispatch for "this leg's termination condition has just been
        met" (PA13) -- the single place that decides what reaching a leg's
        endpoint means, since it is no longer always "sequence to the next
        slot" the way every Tier-1 leg was. An arc sequences like any
        other leg once its exit radial is reached. CA has no real
        endpoint fix -- it terminates on altitude wherever the aircraft
        happens to be, so the new FROM point is the aircraft's own
        position (guardrail-4-style: no invented ident for a point the
        data never gave one). FA reaches its real fix first (like DF) and
        only then starts the same altitude-terminated course CA flies.
        Holds and procedure turns hand off to _advance_hold_or_pt.
        """
        if to_wp.pt in PT_ARC:
            self._sequence(to)
        elif to_wp.pt == "CA":
            self._sequence(Point(ac_lat, ac_lon))
        elif to_wp.pt == "FA":
            if self._leg_phase != LEGPHASE_FA_COURSE:
                self._leg_phase = LEGPHASE_FA_COURSE
                self._prev_atd = None
            else:
                self._sequence(Point(ac_lat, ac_lon))
        elif to_wp.pt in (PT_HOLD | PT_PROC_TURN):
            self._advance_hold_or_pt(to_wp, to, alt_ft)
        else:
            self._sequence(to)

    def _compute_guidance(self, ac_lat, ac_lon, gs_kt, magvar_deg, alt_ft=None):
        if self.mode == "NONE" or self.to_point is None:
            return {
                "state": self._display_state(),
                "act_leg": 0,
                "crs": 0.0,
                "xtk": 0.0,
                "cdi": 0.0,
                "tf": TF_OFF,
                "fr_lat": 0.0,
                "fr_lon": 0.0,
                "wp_from": "",
                "wp_next": "",
                "wp_lat": 0.0,
                "wp_lon": 0.0,
                "wp_name": "",
                "wp_dis": 0.0,
                "wp_ete": 0,
                "rem_dis": 0.0,
                "rem_ete": 0,
                "dest_dis": 0.0,
                "dest_ete": 0,
                "act_seg": 0,
                "seg_rem": 0.0,
                "alert": False,
                # No active leg, so no guidance: the 0.0 course and centred
                # deviation above are placeholders, flagged failed so the HSI
                # flags its needle (through GPSSRC/NAVSRC's select, which
                # copies the flags) instead of drawing a valid-looking 000
                # (NOLEG1, fix-gateway#578). Unlike _fail_outputs this is not
                # a lost position: the phase and approach state are fresh.
                "fail": True,
                "no_leg": True,
                "turn": "",
                # No active waypoint: the 0.0/0.0 above is a placeholder, not
                # Null Island. Flagged failed so nothing downstream (the
                # bearing pointer via GPSBRGT, XTRACK) treats it as a fix --
                # independent of ownship position, which may be perfectly
                # good (NULLWP1).
                "wp_fail": True,
                "fr_fail": True,
            }

        if self._on_vector_leg():
            self.suspended = True
            return self._vector_guidance()
        if self.act_leg and self._heading_leg(self.act_leg) and not self._turning:
            # MISSHDG1: the heading is flown until it meets its course, when
            # the turn onto it is flown below as any fly-by turn.
            self._cycle_gs_kt, self._cycle_magvar_deg = gs_kt, magvar_deg
            out = self._heading_leg_cycle(ac_lat, ac_lon, gs_kt, magvar_deg, alt_ft)
            if out is not None:
                return out

        fr = self.from_point
        to = self.to_point
        if self.act_leg:
            to_wp = self.route[self.act_leg - 1]
        else:
            # Off-route direct-to: the target is not a plan slot, so it is a
            # plain TF from the aircraft. route[-1] here borrowed the last
            # slot's leg (a CF course, a hold) and, with no plan loaded,
            # raised IndexError (fix-gateway #81).
            to_wp = Waypoint(to.id, to.lat, to.lon)
        self._cycle_gs_kt, self._cycle_magvar_deg = gs_kt, magvar_deg
        if to_wp.pt in PT_HOLD and self._leg_phase in LEGPHASES_PATTERN:
            self._ensure_hold_dims(gs_kt)   # restored mid-hold from a pre-#45 state file
        if to_wp.pt in PT_PROC_TURN and (self._leg_phase == LEGPHASE_OUTBOUND or (
                self._leg_phase in LEGPHASES_PT and self._pt_gs_kt is None)):
            # Live until the turn starts: a headwind into the fix is a
            # tailwind outbound, and the turn has to fit the GS it is flown at.
            self._pt_gs_kt = max(PT_MIN_GS_KT, gs_kt)
        obs = self.obs_crs is not None
        if obs:
            # OBS2: the course line through the TO waypoint, whatever the
            # slot's leg type. from_point follows it (MAGVAR moves slowly).
            anchor = fr = self.from_point = self._obs_anchor(magvar_deg)
            atd, xtk, dtk_true = self._line_geometry(anchor, to, ac_lat, ac_lon)
        else:
            anchor, atd, xtk, dtk_true = self._leg_geometry(to_wp, fr, to, ac_lat, ac_lon, magvar_deg)
        if self._leg_phase == LEGPHASE_DF_TURN and atd <= 0.0:
            # Past the tangent point: the DF is now the line from it.
            self._leg_phase = None
            self._prev_atd = None
            anchor, atd, xtk, dtk_true = self._leg_geometry(to_wp, fr, to, ac_lat, ac_lon, magvar_deg)
        df_turning = self._leg_phase == LEGPHASE_DF_TURN
        self._cycle_dtk_true = dtk_true

        alert = False
        final = self._is_final(self.act_leg)
        # PA13: CA always, and FA once it has passed its fix, terminate on
        # altitude -- never on distance, since neither has a real endpoint
        # to be "reached". Checked every cycle regardless of atd/d_ta.
        alt_terminated = to_wp.pt == "CA" or (to_wp.pt == "FA" and self._leg_phase == LEGPHASE_FA_COURSE)
        if obs:
            # OBS: no sequencing, no MAP auto-suspend, no hold or PT phase
            # (none can be active), no waypoint alert. TO/FROM follows atd.
            pass
        elif df_turning:
            # In a DF's coded turn the fix is still ahead of the turn's end,
            # and nothing sequences or alerts until the turn is flown.
            pass
        elif not final and not self.suspended:
            if alt_terminated:
                reached = alt_ft is not None and _alt_reached_wp(to_wp, alt_ft)
            else:
                # A fly-by fix is two events (AER-4675). At turn start
                # (atd <= d_ta) the desired track moves to the next leg; at
                # the turn bisector the waypoint sequences. In between,
                # _turning holds the turn even if d_ta shrinks with the GS.
                # The abeam backstop (atd <= 0) sequences either way. Into a
                # vector leg there is no next track to turn onto, so it
                # stays one event, at turn start.
                d_ta = self._turn_anticipation_for(to_wp, anchor, to, gs_kt)
                alert_dist = d_ta + max(gs_kt * self.alert_s / 3600.0, 1.0)
                # ROLLIN1: the turn starts the roll-in lead before its arc.
                start = d_ta + roll_in_lead_nm(gs_kt, d_ta, self.turn_bank_deg,
                                               self.roll_rate_dps)
                if (not self._turning and 0.0 < atd <= start
                        and self.route[self.act_leg].pt not in PT_VECTOR):
                    self._turning = True
                    self._turn_arc = self._fly_by_arc(anchor, to, d_ta)
                alert = not self._turning and 0.0 <= atd <= alert_dist
                reached = (
                    atd <= self._pt_lead_nm(to_wp, magvar_deg)
                    or (self._turning and self._past_turn_bisector(anchor, to, ac_lat, ac_lon))
                    or (not self._turning and atd <= d_ta)
                    or self._turned_back_short(to_wp, anchor, to, gs_kt, ac_lat, ac_lon)
                )

            if reached:
                from_heading = to_wp.pt in PT_HEADING
                self._advance_leg(to_wp, to, alt_ft, ac_lat, ac_lon)
                if self._on_vector_leg():
                    self.suspended = True
                    return self._vector_guidance()
                if self._heading_leg(self.act_leg) and not self._turning:
                    # MISSHDG1: into a heading leg, its heading from this
                    # cycle, not a line to its slot's synthetic point.
                    out = self._heading_leg_cycle(ac_lat, ac_lon, gs_kt, magvar_deg, alt_ft)
                    if out is not None:
                        return out
                to = self.to_point
                fr = self.from_point
                to_wp = self.route[self.act_leg - 1]
                anchor, atd, xtk, dtk_true = self._leg_geometry(to_wp, fr, to, ac_lat, ac_lon, magvar_deg)
                final = self._is_final(self.act_leg)
                if from_heading and not final and atd <= 0.0:
                    # MISSHDG1: a turn onto the course that ended past its
                    # fix has passed the fix as well. Sequenced now, it never
                    # reads FROM on a leg that is not the last (KHSA ILS 18,
                    # 130 kt in 25 kt from the east: NAV dropped on that one
                    # cycle).
                    self._advance_leg(to_wp, to, alt_ft, ac_lat, ac_lon)
                    to = self.to_point
                    fr = self.from_point
                    to_wp = self.route[self.act_leg - 1]
                    anchor, atd, xtk, dtk_true = self._leg_geometry(to_wp, fr, to, ac_lat, ac_lon, magvar_deg)
                    final = self._is_final(self.act_leg)

        elif final and self.route and self.act_leg and self.route[self.act_leg - 1].flags & FLAG_MAP:
            # Auto-suspend the first time the aircraft is found past the MAP.
            # Not edge-triggered off the previous cycle's atd (a restart or a
            # coarse timestep could land the very first post-activation cycle
            # already past the MAP) -- `not self._missed` is what stops this
            # from re-firing every cycle after a no-MAHP RESUME leaves act_leg
            # sitting on the MAP with the aircraft still flying away from it.
            if not self.suspended and not self._missed and atd < 0.0:
                self.suspended = True
                self._map_suspended = True

        elif final and to_wp.pt in (PT_HOLD | PT_PROC_TURN) and not self.suspended:
            # A hold/PT coded as the very last slot has nowhere to
            # sequence to -- keep flying the pattern (entry, then around
            # the racetrack) rather than freezing on arrival, the same
            # "nothing after it" backstop _resume_from_vectors already has
            # for a vector leg with no next slot.
            if atd <= self._pt_lead_nm(to_wp, magvar_deg):
                self._advance_hold_or_pt(to_wp, to, alt_ft, can_exit=False)
                anchor, atd, xtk, dtk_true = self._leg_geometry(to_wp, fr, to, ac_lat, ac_lon, magvar_deg)

        leg_xtk = xtk
        if self._turning:
            # Turn start passed, bisector not yet: the course and deviation
            # are the next leg's. Everything that names the waypoint (and
            # the FROM anchor, which the map draws the active leg from)
            # stays on the fix being turned at until it sequences.
            _, xtk, dtk_true = self._next_leg_geometry(to, ac_lat, ac_lon, magvar_deg)
        # From turn start to the arc's end, across the bisector, the
        # deviation is from the turn's arc (AER-4715): the path a fly-by
        # turn flies, so a turn flown on it shows a centred CDI. The course
        # stays the next leg's.
        arc_xtk, short = self._turn_arc_xtk(ac_lat, ac_lon)
        if arc_xtk is not None:
            xtk = arc_xtk
        elif short and self._turning:
            # ROLLIN1: between turn start and the arc's start, the roll-in
            # lead, the path is still the leg into the fix.
            xtk = leg_xtk

        self._prev_atd = atd

        tf = TF_TO if atd >= 0.0 else TF_FROM
        if not obs and (to_wp.pt == "CA" or (to_wp.pt == "FA" and self._leg_phase == LEGPHASE_FA_COURSE)) \
                and not (alt_ft is not None and _alt_reached_wp(to_wp, alt_ft)):
            # CATF1 (fix-gateway#911): an altitude-terminated leg ends at
            # its altitude, not at its slot's point (a CA's is 2 nm along
            # its course, an FA's is the fix it has passed), so it reads TO
            # until the altitude ends it.
            tf = TF_TO
        wp_dis = geo.distance_nm(ac_lat, ac_lon, to.lat, to.lon)
        if to_wp.pt in PT_ARC and not obs:
            wp_dis = abs(atd)  # arc length remaining, not the fix's straight-line chord distance
        wp_ete_bad = gs_kt < 30.0
        wp_ete = int(round(wp_dis / gs_kt * 3600.0)) if gs_kt > 0 else 0

        rem_dis = self._along_plan_nm(wp_dis, self.count)
        rem_ete = int(round(rem_dis / gs_kt * 3600.0)) if gs_kt > 0 else 0
        dest_slot = self._destination_slot()
        if dest_slot is None:
            # Flying the missed: the destination is behind (Bill, AER-8050).
            dest_dis, dest_ete = 0.0, 0
        else:
            dest_dis = self._along_plan_nm(wp_dis, dest_slot)
            dest_ete = int(round(dest_dis / gs_kt * 3600.0)) if gs_kt > 0 else 0

        wp_next = ""
        if self.act_leg and self.act_leg < self.count:
            wp_next = self.route[self.act_leg].id

        result = {
            "state": self._display_state(),
            "act_leg": self.act_leg,
            # In OBS the course pointer is the pilot's course as set, not the
            # great circle's track at the aircraft's abeam point.
            "crs": self.obs_crs if obs else geo.wrap360(dtk_true + magvar_deg),
            "xtk": xtk,
            "cdi": None,  # filled in after CDISCALE is known
            "tf": tf,
            "fr_lat": anchor.lat,  # the geometry anchor -- the synthetic CF point, not necessarily fr
            "fr_lon": anchor.lon,
            "wp_from": fr.id,
            "wp_next": wp_next,
            "wp_lat": to.lat,
            "wp_lon": to.lon,
            "wp_name": to.id,
            "wp_dis": wp_dis,
            "wp_ete": wp_ete,
            "wp_ete_bad": wp_ete_bad,
            "rem_dis": rem_dis,
            "rem_ete": rem_ete,
            "dest_dis": dest_dis,
            "dest_ete": dest_ete,
            "dest_fail": dest_slot is None,
            "act_seg": self._segment_index(self.act_leg),
            "seg_rem": self._segment_remaining_nm(wp_dis),
            "alert": alert,
            "fail": False,
            "wp_fail": False,
            "fr_fail": False,
            # FPLTURN (AER-4541): the coded direction of the DF turn being
            # flown, for the display to annunciate.
            "turn": to_wp.turn if self._leg_phase == LEGPHASE_DF_TURN else "",
        }
        if to_wp.pt in PT_HOLD and self._leg_phase in LEGPHASES_PATTERN:
            result["hold"] = True
        elif to_wp.pt in PT_PROC_TURN and self._leg_phase in LEGPHASES_PT:
            result["pturn"] = True
        return result

    def _vector_guidance(self):
        """Output while the active leg is a vector type (PA4, guardrail
        4): identification only (state/act_leg/wp_from/wp_name) and no
        course, cross-track, distance or ETE at all -- the box does not
        invent a heading, and it does not invent a distance to one either.
        `update()` promotes FPLPHASE to "VECTORS" for this cycle."""
        fr = self.from_point
        to = self.to_point
        return {
            "state": self._display_state(),
            "act_leg": self.act_leg,
            "crs": 0.0,
            "xtk": 0.0,
            "cdi": 0.0,
            "tf": TF_OFF,
            "fr_lat": fr.lat if fr else 0.0,
            "fr_lon": fr.lon if fr else 0.0,
            "wp_from": fr.id if fr else "",
            "wp_next": "",
            "wp_lat": to.lat if to else 0.0,
            "wp_lon": to.lon if to else 0.0,
            "wp_name": to.id if to else "",
            "wp_dis": 0.0,
            "wp_ete": 0,
            "rem_dis": 0.0,
            "rem_ete": 0,
            "dest_dis": 0.0,
            "dest_ete": 0,
            "act_seg": self._segment_index(self.act_leg),
            "seg_rem": 0.0,
            "alert": False,
            "fail": False,
            "wp_fail": to is None,
            "fr_fail": fr is None,
            "turn": "",
            "vectors": True,
        }

    # ------------------------------------------------------------------
    # Heading legs (MISSHDG1)
    # ------------------------------------------------------------------
    def _heading_leg_cycle(self, ac_lat, ac_lon, gs_kt, magvar_deg, alt_ft):
        """One cycle on a heading leg before the turn onto its course: the
        heading's output, or None once the leg has sequenced or the turn onto
        the course has started, for _compute_guidance to fly on as any leg.
        A pilot SUSP holds it: the heading is still published, and nothing
        ends the leg until RESUME."""
        wp = self.route[self.act_leg - 1]
        heading_true = course_true(wp, magvar_deg)
        track = self._cycle_track
        self._heading_turn_done(wp, heading_true, track)
        if not self.suspended:
            if wp.pt == "VA":
                # A VA ends at its altitude, wherever that is, like a CA.
                if alt_ft is not None and _alt_reached_wp(wp, alt_ft):
                    self._sequence(Point(ac_lat, ac_lon))
                    return None
            else:
                why = self._heading_join(heading_true, track, ac_lat, ac_lon, gs_kt, magvar_deg)
                if why is True:
                    return None
                if why:
                    cf = self.route[self.act_leg]
                    self._leg_phase = LEGPHASE_HDG_NO_INTC
                    self._pending_msg = HDG_NO_INTERCEPT_MSG.format(hdg=wp.crs, fix=cf.id, why=why)[:64]
                    self.suspended = True
                    return self._vector_guidance()
        return self._heading_guidance(wp, heading_true, magvar_deg)

    def _heading_turn_done(self, wp, heading_true, track):
        """Latch LEGPHASE_HDG_HOLD once the coded turn to the heading is no
        longer owed: no coded direction, or the track within the short way of
        the heading (HDG_TURN_OWED_DEG the coded way round, or
        HDG_DRIFT_MAX_DEG past it). With no track nothing is judged."""
        if self._leg_phase is not None or track is None:
            return
        if wp.turn == "R":
            owed = (heading_true - track) % 360.0
        elif wp.turn == "L":
            owed = (track - heading_true) % 360.0
        else:
            owed = 0.0
        if owed <= HDG_TURN_OWED_DEG or owed >= 360.0 - HDG_DRIFT_MAX_DEG:
            self._leg_phase = LEGPHASE_HDG_HOLD

    def _judged_track(self, track, heading_true):
        """The track to judge the intercept from, or None while the
        aircraft may still be turning to the heading: the track now, once it
        has held within HDG_STEADY_DEG for HDG_STEADY_S within
        HDG_DRIFT_MAX_DEG of the heading; else the mean of the last half of
        HDG_SETTLED_S once the means of its two halves agree within
        HDG_SETTLED_DEG, whatever the wobble or the drift."""
        now = self._cycle_now
        if track is None or now is None:
            self._hdg_tracks = []
            return None
        keep = max(HDG_STEADY_S, HDG_SETTLED_S) + 1.0
        self._hdg_tracks = [(t, k) for t, k in self._hdg_tracks if 0.0 <= now - t <= keep]
        self._hdg_tracks.append((now, track))
        quiet = [k for t, k in self._hdg_tracks if now - t <= HDG_STEADY_S]
        spread = max(abs((k - track + 180.0) % 360.0 - 180.0) for k in quiet)
        drift = abs((track - heading_true + 180.0) % 360.0 - 180.0)
        if now - self._hdg_tracks[0][0] >= HDG_STEADY_S and spread <= HDG_STEADY_DEG and drift <= HDG_DRIFT_MAX_DEG:
            return track
        if now - self._hdg_tracks[0][0] < HDG_SETTLED_S:
            return None
        half = HDG_SETTLED_S / 2.0
        early = [k for t, k in self._hdg_tracks if half < now - t <= HDG_SETTLED_S]
        late = [k for t, k in self._hdg_tracks if now - t <= half]
        if not early or not late:
            return None
        a, b = _circular_mean(early), _circular_mean(late)
        return b if abs((b - a + 180.0) % 360.0 - 180.0) <= HDG_SETTLED_DEG else None

    def _not_closing(self, xtk):
        """HDG_JUDGE_MAX_S into the heading leg's hold, True when the
        cross-track from the course joined is no smaller than HDG_CLOSING_S
        ago: the backstop that ends a leg no track judgement has."""
        now = self._cycle_now
        if now is None:
            return False
        if self._leg_phase == LEGPHASE_HDG_HOLD and self._hdg_hold_since is None:
            self._hdg_hold_since = now
        self._hdg_xtks = [(t, x) for t, x in self._hdg_xtks if 0.0 <= now - t <= HDG_CLOSING_S]
        self._hdg_xtks.append((now, abs(xtk)))
        if self._hdg_hold_since is None or now - self._hdg_hold_since < HDG_JUDGE_MAX_S:
            return False
        then, was = self._hdg_xtks[0]
        return now - then >= HDG_CLOSING_S - 1.0 and abs(xtk) >= was

    def _heading_join(self, heading_true, track, ac_lat, ac_lon, gs_kt, magvar_deg):
        """Where the heading meets the next slot's CF course, this cycle.

        True once the leg has ended: the aircraft crossed the course, is on
        it (HDG_JOIN_NM), or has reached the start of the fly-by turn onto
        it, with the turn lead any fly-by turn takes (turn_anticipation_nm
        and roll_in_lead_nm at the GS now, from the point the track meets
        the course). The turn's arc is then fixed, and the needle is
        measured from it (AER-4715). A reason (HDG_PAST_FIX, ...) once the
        heading will not meet the course before its fix: judged from a
        judged track (_judged_track), or at once on reaching the course past
        its fix. None to
        go on flying the heading. Before the track is judged the
        intercept is predicted along the heading, and only starts a turn;
        HDG_JUDGE_MAX_S into the hold, a leg not closing on the course is
        DIVERGING whatever the track (_not_closing)."""
        cf = self.route[self.act_leg]
        fix = Point.from_waypoint(cf)
        cf_true = course_true(cf, magvar_deg)
        back = Point(*geo.destination_point(fix.lat, fix.lon, geo.wrap360(cf_true + 180.0), CF_VIRTUAL_FROM_NM))
        to_fix = geo.along_track_distance_to_waypoint_nm(back.lat, back.lon, fix.lat, fix.lon, ac_lat, ac_lon)
        xtk = geo.cross_track_nm(back.lat, back.lon, fix.lat, fix.lon, ac_lat, ac_lon)
        prev, self._hdg_prev_xtk = self._hdg_prev_xtk, xtk
        judged_track = self._judged_track(track, heading_true)
        steady = judged_track is not None
        trk = judged_track if steady else heading_true
        stalled = self._not_closing(xtk)
        delta = (cf_true - trk + 180.0) % 360.0 - 180.0     # + is a right turn onto the course
        crossed = prev is not None and (prev > 0.0) != (xtk > 0.0)
        if crossed or (abs(xtk) <= HDG_JOIN_NM and abs(delta) <= HDG_JOIN_MAX_DEG):
            # On the course: joined, unless that is beyond its fix. Being
            # abeam-past the fix elsewhere says nothing: on an intercept over
            # 90 deg the track runs back along the course as it closes
            # (KHSA ILS 18 starts 4 nm past STENN's abeam and meets its
            # course 2 nm before STENN).
            if to_fix <= 0.0:
                return HDG_PAST_FIX
            self._sequence(Point(ac_lat, ac_lon))
            return True
        why = None
        if xtk * math.sin(math.radians(delta)) <= 0.0:
            why = HDG_DIVERGING
        elif abs(delta) > HDG_INTERCEPT_MAX_DEG:
            why = HDG_TOO_WIDE
        elif cf.turn in ("L", "R") and (cf.turn == "R") != (delta > 0.0):
            why = HDG_WRONG_TURN
        else:
            along = abs(xtk / math.sin(math.radians(delta)))    # to where the track meets the course
            # Flown fly-by at any intercept up to HDG_INTERCEPT_MAX_DEG:
            # MAX_FLYBY_TURN_DEG is a limit on turns at a fix, and flown over,
            # a 125 deg intercept at 130 kt overshot the course by 0.9 nm.
            d_ta = turn_anticipation_nm(gs_kt, delta, self.turn_bank_deg)
            if to_fix - along * math.cos(math.radians(delta)) <= 0.0:
                why = HDG_PAST_FIX      # the track meets the course past the fix
        if stalled and not steady:
            return HDG_DIVERGING       # no track judgement, and not closing on the course
        if why is not None:
            return why if steady else None
        start = d_ta + roll_in_lead_nm(gs_kt, d_ta, self.turn_bank_deg, self.roll_rate_dps)
        if d_ta > 0.0 and along <= start:
            # The turn starts: the leg is the line along the track to the
            # point it meets the course, turned at like a fly-by fix.
            meet = Point(*geo.destination_point(ac_lat, ac_lon, trk, along))
            self.from_point = Point(*geo.destination_point(ac_lat, ac_lon, geo.wrap360(trk + 180.0), 1.0))
            self.to_point = meet
            self._turning = True
            self._turn_arc = self._fly_by_arc(self.from_point, meet, d_ta)
            self._prev_atd = None
            return True
        return None

    def _heading_guidance(self, wp, heading_true, magvar_deg):
        """Output on a heading leg (MISSHDG1): FPLCRS is the coded heading
        made true with the variation it was charted in (course_true), plus
        the live MAGVAR, as every leg publishes it; FPLPHASE is HEADING; FPLTURN is the coded turn while it
        is owed. There is no path, so the cross-track, needle, TO/FROM and
        distances are flagged failed (crs_valid keeps FPLCRS good), and no
        fix: the slot's position is only a point on the heading, so the
        waypoint and FROM positions are flagged failed too (NULLWP1)."""
        fr = self.from_point
        nxt = self.route[self.act_leg]
        return {
            "state": self._display_state(),
            "act_leg": self.act_leg,
            # True plus the live MAGVAR, as every leg publishes FPLCRS: with a
            # charted variation (FPLfCRSVAR) the heading flown is the one the
            # engine judges, not the raw coded figure (Architecture, #908).
            "crs": geo.wrap360(heading_true + magvar_deg),
            "xtk": 0.0,
            "cdi": 0.0,
            "tf": TF_OFF,
            "fr_lat": fr.lat if fr else 0.0,
            "fr_lon": fr.lon if fr else 0.0,
            "wp_from": fr.id if fr else "",
            "wp_next": nxt.id,
            "wp_lat": 0.0,
            "wp_lon": 0.0,
            "wp_name": "",
            "wp_dis": 0.0,
            "wp_ete": 0,
            "rem_dis": 0.0,
            "rem_ete": 0,
            "dest_dis": 0.0,
            "dest_ete": 0,
            "dest_fail": True,
            "act_seg": self._segment_index(self.act_leg),
            "seg_rem": 0.0,
            "alert": False,
            "fail": True,
            "crs_valid": True,
            "wp_fail": True,
            "fr_fail": True,
            "turn": wp.turn if self._leg_phase is None and wp.turn in ("L", "R") else "",
            "heading": True,
        }

    def _compute_phase_and_integrity(self, out, ac_lat, ac_lon, accuracy_nm):
        faf_idx, map_idx = self._faf_map_idx()
        approach_marked = faf_idx is not None

        dep_wp = self.route[0] if self.route else None
        dest_wp = self.route[-1] if self.route else None

        near_dep = dep_wp is not None and dep_wp.type == TYPE_AIRPORT and \
            geo.distance_nm(ac_lat, ac_lon, dep_wp.lat, dep_wp.lon) <= self.terminal_nm
        if approach_marked:
            dist_to_map = geo.distance_nm(ac_lat, ac_lon, self.route[map_idx - 1].lat, self.route[map_idx - 1].lon)
            if dest_wp is not None and dest_wp.type == TYPE_AIRPORT:
                near_dest = geo.distance_nm(ac_lat, ac_lon, dest_wp.lat, dest_wp.lon) <= self.terminal_nm
            else:
                near_dest = dist_to_map <= self.terminal_nm
        else:
            dist_to_map = None
            near_dest = dest_wp is not None and dest_wp.type == TYPE_AIRPORT and \
                geo.distance_nm(ac_lat, ac_lon, dest_wp.lat, dest_wp.lon) <= self.terminal_nm

        base_phase = "TERM" if (near_dep or near_dest) else "ENR"
        base_scale = 1.0 if base_phase == "TERM" else 2.0
        phase_key = "term" if base_phase == "TERM" else "enr"

        apr = APR_NONE
        phase_label = base_phase
        scale = base_scale

        if approach_marked and not self._missed:
            before_or_at_faf = self.act_leg == 0 or self.act_leg <= faf_idx
            armed = dist_to_map <= self.terminal_nm and before_or_at_faf

            active = False
            # OBS2: normal mode is required for the final approach course
            # (GNS 430W p.198), so an OBS course to the FAF stays armed.
            if (not self._approach_suppressed and self.obs_crs is None and self.act_leg
                    and faf_idx <= self.act_leg <= map_idx):
                if self.act_leg == faf_idx:
                    dist_to_faf = geo.distance_nm(
                        ac_lat, ac_lon, self.route[faf_idx - 1].lat, self.route[faf_idx - 1].lon
                    )
                    active = dist_to_faf <= self.approach_ramp_nm
                else:
                    active = True
                    dist_to_faf = 0.0

            if active:
                apr = APR_ACTIVE
                phase_key = "lnav"
                phase_label = "LNAV"
                if self.act_leg == faf_idx:
                    t = max(0.0, min(1.0, (self.approach_ramp_nm - dist_to_faf) / self.approach_ramp_nm))
                    scale = 1.0 - 0.7 * t
                else:
                    scale = 0.3
            elif armed:
                apr = APR_ARMED
                phase_key = "term"
                phase_label = "TERM"
                scale = 1.0
        elif self._missed:
            apr = APR_MISSED
            phase_label = base_phase
            scale = base_scale

        # Integrity gate: horizontal accuracy above the phase's HAL. On the
        # approach, a held LP or LPV level uses its FAS block's HAL (VNAV2c;
        # VNAV2a section 3), 40 m where the LNAV HAL is 0.3 nm.
        integ = True
        if accuracy_nm is not None:
            hal = self.hal_nm.get(phase_key, HAL_NM_DEFAULT[phase_key])
            if phase_key == "lnav" and self._fas_hal_nm is not None:
                hal = min(hal, self._fas_hal_nm)
            if accuracy_nm > hal:
                integ = False
                phase_label = "LOI"
                if apr == APR_ACTIVE:
                    apr = APR_ARMED
                    scale = 1.0
        else:
            # Don't clobber a "SEQ X -> Y" sequencing message from this same
            # cycle -- both share FPLMSG, but a sequence event took priority
            # since it just happened this instant.  The integrity message
            # then waits for the next cycle: it was marked posted first and
            # so never posted at all (pyEfis FHA NAV-9, HPL1).
            if self.mode != "NONE" and not self._integrity_msg_posted and self._pending_msg is None:
                self._integrity_msg_posted = True
                self._pending_msg = "NO INTEGRITY DATA"

        effective_scale = scale
        if self.scale_manual is not None:
            effective_scale = min(scale, self.scale_manual)
            if self.scale_manual < scale and integ:
                phase_label = "%.2f NM" % self.scale_manual

        self.apr = apr
        out["phase"] = phase_label
        out["apr"] = apr
        out["integ"] = integ
        out["cdiscale"] = effective_scale
        out["bad"] = not integ

        cdi = -out["xtk"] / effective_scale if effective_scale else 0.0
        out["cdi"] = max(-1.0, min(1.0, cdi))


class _Reject(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _parse_utc(text):
    """Unix seconds from a FPLCMD RAIM time: whole epoch seconds, or
    YYYY-MM-DDTHH:MM[:SS]Z. None when it is neither."""
    if text.isdigit():
        return int(text)
    for fmt in ("%Y-%m-%dT%H:%MZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return calendar.timegm(time.strptime(text.upper(), fmt))
        except ValueError:
            continue
    return None


def _position_track(position):
    """The true ground track a command's position carries (AER-6294), or
    None: a 3-tuple (no track), a track that is not good, or no position."""
    if position is None or len(position) < 4 or not position[2]:
        return None
    return position[3]
