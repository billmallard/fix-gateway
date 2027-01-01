#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Scenario profile loader (SYN1). Format: src/fixgw/sim/PROFILE_FORMAT.md
#
"""Load and validate a scenario profile. Both tiers read the same file, so
validation here is about the scenario, not about how either tier flies it:
an unknown key is an error (a typo must not silently become "not set"),
and nothing X-Plane- or generator-specific is accepted."""

import os
from dataclasses import dataclass, field

import yaml

from fixgw.sim import fix_quality


class ProfileError(Exception):
    pass


_TOP = {"name", "description", "cifp", "aircraft", "environment", "start", "route",
        "departure", "destination", "pilot", "events", "end", "checks"}
_AIRCRAFT = {"tas_kt", "climb_fpm", "descent_fpm", "bank_max_deg", "turn_rate_deg_s"}
_ENV = {"magvar_deg", "wind"}
_START = {"fix", "runway", "before_nm", "alt_ft", "heading"}
_PROC = {"airport", "approach", "transition", "missed"}
_PILOT = {"missed_after_map_s"}
_END = {"after_event", "after_fix", "max_s"}
_ITEMS = ("climb_out", "waypoint", "airway", "procedure")
_CLIMB_OUT = {"runway", "alt_ft"}
_CHECK_KINDS = {"key_pair", "sequence", "flagged"}
_CHECK_KEYS = {"key_pair", "sequence", "flagged", "keys", "tol", "tol_deg", "tol_rel", "same_sign",
               "except_s_around_sequence", "skip_when", "after_s", "note", "unless_flagged",
               "tolerate_s", "while_no_fix", "while_silent", "within_s", "clear_within_s", "around_keys",
               "skip_when_silent", "skip_when_differ", "min_compared_share"}
_DO = ("offset_nm", "hold_min", "gps_loss_s", "gps_link_loss_s", "gps_status_loss_s", "gps_position_loss_s",
       "gps_degraded_s")


@dataclass
class Event:
    id: str
    at: dict
    do: dict


@dataclass
class Profile:
    name: str
    path: str
    description: str
    cifp_cycle: str
    cifp_file: str
    aircraft: dict
    magvar_deg: float
    wind_from_deg: float
    wind_kt: float
    start: dict
    procedure: dict               # None for a route with no procedure
    pilot: dict
    events: list
    end: dict
    checks: list = field(default_factory=list)
    enroute: list = field(default_factory=list)   # [{"kind": "waypoint", "fix"} | {"kind": "airway", "id", "exit"}]
    departure: str = None
    destination: str = None       # the procedure's airport, or the route's destination
    climb_out: dict = None        # {"runway": "RW30", "alt_ft": 3000.0}, the route's first item


def _only(d, allowed, where):
    if not isinstance(d, dict):
        raise ProfileError(f"{where}: expected a mapping")
    extra = set(d) - allowed
    if extra:
        raise ProfileError(f"{where}: unknown key(s) {sorted(extra)}")


def load_profile(path, cifp_override=None):
    with open(path) as f:
        raw = yaml.safe_load(f)
    _only(raw, _TOP, "profile")
    for k in ("name", "cifp", "start", "route"):
        if k not in raw:
            raise ProfileError(f"profile: missing {k!r}")

    cifp = raw["cifp"]
    _only(cifp, {"cycle", "file"}, "cifp")
    cycle = str(cifp.get("cycle", ""))
    if not (len(cycle) == 4 and cycle.isdigit()):
        raise ProfileError("cifp.cycle: a 4-digit AIRAC cycle is required (pinned, e.g. \"2611\")")
    cifp_file = cifp_override or cifp.get("file")
    if not cifp_file:
        raise ProfileError("cifp.file: no CIFP file named, and none given on the command line")
    if not os.path.isabs(cifp_file) and not cifp_override:
        cifp_file = os.path.join(os.path.dirname(os.path.abspath(path)), cifp_file)

    aircraft = raw.get("aircraft", {}) or {}
    _only(aircraft, _AIRCRAFT, "aircraft")
    env = raw.get("environment", {}) or {}
    _only(env, _ENV, "environment")
    if "magvar_deg" not in env:
        raise ProfileError("environment.magvar_deg: required (FIX MAGVAR, positive west)")
    wind = env.get("wind", {}) or {}
    _only(wind, {"from_deg", "kt"}, "environment.wind")

    start = raw["start"]
    _only(start, _START, "start")
    if ("fix" in start) == ("runway" in start) or "alt_ft" not in start:
        raise ProfileError("start: alt_ft and exactly one of fix / runway are required")
    if "runway" in start and "before_nm" in start:
        raise ProfileError("start: before_nm goes with fix; a runway start is over the threshold")
    if start.get("heading", "on_course") != "on_course":
        raise ProfileError("start.heading: only on_course is supported")

    route = raw["route"]
    if not isinstance(route, list) or not route:
        raise ProfileError("route: a list of waypoint / airway items, then at most one procedure")
    enroute, proc, climb = [], None, None
    for n, item in enumerate(route):
        where = f"route[{n}]"
        if not isinstance(item, dict) or len(item.keys() & set(_ITEMS)) != 1:
            raise ProfileError(f"{where}: exactly one of {' / '.join(_ITEMS)}")
        _only(item, set(_ITEMS), where)
        if "climb_out" in item:
            if n != 0:
                raise ProfileError(f"{where}: climb_out opens the route; it must be the first item")
            climb = item["climb_out"]
            _only(climb, _CLIMB_OUT, f"{where}.climb_out")
            if not isinstance(climb.get("runway"), str) or not isinstance(climb.get("alt_ft"), (int, float)) \
                    or isinstance(climb.get("alt_ft"), bool):
                raise ProfileError(f"{where}.climb_out: {{runway: RW30, alt_ft: 3000}}")
            # ARINC 424 lets a CA be followed by a DF but not a TF: the leg
            # after it starts wherever the climb ended, not at a fix
            if len(route) < 2 or "waypoint" not in route[1]:
                raise ProfileError(f"{where}.climb_out: put a waypoint after it (flown direct from "
                                   "where the climb ends)")
            climb = {"runway": climb["runway"], "alt_ft": float(climb["alt_ft"])}
        elif "procedure" in item:
            if n != len(route) - 1:
                raise ProfileError(f"{where}: the procedure must be the last route item")
            proc = item["procedure"]
            _only(proc, _PROC, f"{where}.procedure")
            for k in ("airport", "approach", "transition"):
                if k not in proc:
                    raise ProfileError(f"{where}.procedure: missing {k!r}")
        elif "waypoint" in item:
            if not isinstance(item["waypoint"], str) or not item["waypoint"]:
                raise ProfileError(f"{where}.waypoint: a fix ident")
            enroute.append({"kind": "waypoint", "fix": item["waypoint"]})
        else:
            awy = item["airway"]
            _only(awy, {"id", "exit"}, f"{where}.airway")
            if "id" not in awy or "exit" not in awy:
                raise ProfileError(f"{where}.airway: {{id: V27, exit: AVOLS}}")
            if not enroute:
                raise ProfileError(f"{where}.airway: needs an entry fix: put a waypoint before it")
            if enroute[-1]["kind"] == "airway":
                raise ProfileError(f"{where}.airway: an airway straight after an airway is not supported "
                                   "(the junction fix would belong to both segments)")
            enroute.append({"kind": "airway", "id": str(awy["id"]), "exit": str(awy["exit"])})
    destination = raw.get("destination")
    if proc is None and not destination:
        raise ProfileError("destination: required when the route has no procedure")
    if proc is not None and destination and destination != proc["airport"]:
        raise ProfileError(f"destination: {destination} is not the procedure's airport {proc['airport']}")
    for k in ("departure", "destination"):
        if raw.get(k) is not None and not isinstance(raw[k], str):
            raise ProfileError(f"{k}: an airport ident")
    if climb is not None and not raw.get("departure"):
        raise ProfileError("departure: required with climb_out (the airport its runway is at)")
    if "runway" in start and (climb is None or start["runway"] != climb["runway"]):
        raise ProfileError(f"start.runway: {start['runway']} is not the runway of a climb_out opening the route")

    pilot = raw.get("pilot", {}) or {}
    _only(pilot, _PILOT, "pilot")

    events = []
    ids = set()
    for n, e in enumerate(raw.get("events", []) or []):
        _only(e, {"id", "at", "do"}, f"events[{n}]")
        eid = e.get("id") or f"event{n + 1}"
        if eid in ids:
            raise ProfileError(f"events[{n}]: duplicate id {eid!r}")
        ids.add(eid)
        at, do = e.get("at") or {}, e.get("do") or {}
        _only(at, {"leg", "after_s", "after", "hold_at"}, f"events[{n}].at")
        _only(do, set(_DO) | {"hold_s"} | set(fix_quality.FIELDS), f"events[{n}].do")
        if sum(k in at for k in ("leg", "after", "hold_at")) != 1:
            raise ProfileError(f"events[{n}].at: exactly one of leg / after / hold_at")
        if at.get("after") and at["after"] not in ids:
            raise ProfileError(f"events[{n}].at.after: {at['after']!r} is not an earlier event")
        if sum(k in do for k in _DO) != 1:
            raise ProfileError(f"events[{n}].do: exactly one of {' / '.join(_DO)}")
        if "hold_s" in do and "offset_nm" not in do:
            raise ProfileError(f"events[{n}].do: hold_s goes with offset_nm")
        quality = {k: do[k] for k in fix_quality.FIELDS if k in do}
        if quality and "gps_degraded_s" not in do:
            raise ProfileError(f"events[{n}].do: {', '.join(quality)} goes with gps_degraded_s")
        if "gps_degraded_s" in do:
            if not quality:
                raise ProfileError(f"events[{n}].do: gps_degraded_s needs one of {' / '.join(fix_quality.FIELDS)}")
            try:
                fix_quality.parse(quality)
            except ValueError as err:
                raise ProfileError(f"events[{n}].do: {err}")
        events.append(Event(eid, at, do))

    end = raw.get("end", {}) or {}
    _only(end, _END, "end")
    if end.get("after_event") and end["after_event"] not in ids:
        raise ProfileError(f"end.after_event: no event {end['after_event']!r}")
    if end.get("after_fix") is not None and not enroute:
        # the X-Plane tier counts it on the en-route legs only
        raise ProfileError("end.after_fix: names an en-route fix, and the route has none")

    checks = raw.get("checks", []) or []
    for n, c in enumerate(checks):
        _only(c, _CHECK_KEYS, f"checks[{n}]")
        if len(_CHECK_KINDS & set(c)) != 1:
            raise ProfileError(f"checks[{n}]: exactly one of key_pair / sequence / flagged")
        if "key_pair" in c and (not isinstance(c["key_pair"], list) or len(c["key_pair"]) != 2):
            raise ProfileError(f"checks[{n}].key_pair: [ENGINE_KEY, REFERENCE_KEY]")
        if "flagged" in c:
            if not isinstance(c["flagged"], list) or not c["flagged"]:
                raise ProfileError(f"checks[{n}].flagged: a list of engine keys")
            silent = c.get("while_silent")
            if (c.get("while_no_fix") is True) == (silent is not None):
                raise ProfileError(f"checks[{n}].flagged: exactly one condition, while_no_fix: true "
                                   "or while_silent: [KEY, ...]")
            if silent is not None and (not isinstance(silent, list) or not silent):
                raise ProfileError(f"checks[{n}].while_silent: a list of input keys")
        if "while_silent" in c and "flagged" not in c:
            raise ProfileError(f"checks[{n}].while_silent goes with flagged")
        sws = c.get("skip_when_silent")
        if sws is not None and (not isinstance(sws, dict) or not sws
                                or not all(isinstance(v, (int, float)) for v in sws.values())):
            raise ProfileError(f"checks[{n}].skip_when_silent: {{KEY: seconds, ...}}")
        swd = c.get("skip_when_differ")
        if swd is not None and (not isinstance(swd, list) or len(swd) < 2):
            raise ProfileError(f"checks[{n}].skip_when_differ: [KEY, KEY, ...]")
        mcs = c.get("min_compared_share")
        if mcs is not None and ("key_pair" not in c or isinstance(mcs, bool)
                                or not isinstance(mcs, (int, float)) or not 0.0 < mcs <= 1.0):
            raise ProfileError(f"checks[{n}].min_compared_share: a share, 0 < share <= 1, on a key_pair check")

    return Profile(
        name=raw["name"], path=os.path.abspath(path), description=raw.get("description", ""),
        cifp_cycle=cycle, cifp_file=cifp_file, aircraft=aircraft,
        magvar_deg=float(env["magvar_deg"]), wind_from_deg=float(wind.get("from_deg", 0.0)),
        wind_kt=float(wind.get("kt", 0.0)), start=start, procedure=proc, pilot=pilot,
        events=events, end=end, checks=checks, enroute=enroute, departure=raw.get("departure"),
        destination=proc["airport"] if proc else destination, climb_out=climb,
    )
