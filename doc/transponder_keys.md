# Transponder keys (XPDR1)

XPDR1 (AER-8407, billmallard/fix-gateway#604, CAP-714) mints the transponder
key contract that XPDR0 (`doc/transponder_control_spec.md`) proposed and
Architecture passed with amendments A1-A8 on AER-8341 (2026-12-17). The keys
are in `database/transponder.yaml`, which the default `database.yaml` includes
before `custom.yaml`. This file is the one live key table; the spec's section
4.1 points here.

## The rule: the transponder reports, the pilot asks

The same rule as COM and NAV (`doc/nav_radio_keys.md`): the transponder's
adapter is the one writer of what the bus shows, and a head never shows a
request, only the report. One transponder per aircraft, so no key carries an
index.

| Key | Type | Meaning | Writer |
|---|---|---|---|
| `XPDRCODE` | int, 0 to 7777 | The code the transponder is set to, as four octal digits written in decimal (1200 is 1200). A reported code with a digit 8 or 9 is never a code: the adapter writes it `fail`. tol 2000 | The transponder adapter, one writer |
| `XPDRMODE` | int enum | `0` OFF, `1` STBY, `2` ON (Mode A, no altitude), `3` ALT (altitude reporting), `4` GND (the box's ground mode), `5` TEST. What the box is doing, including a GND it chose itself. tol 2000 | The transponder adapter |
| `XPDRREPLY` | bool | The reply indicator: true while the transponder is replying. tol 2000 | The transponder adapter |
| `XPDRIDENT` | bool | True while the IDENT period is running. tol 2000 | The transponder adapter |
| `XPDRALT` | int, ft, -1000 to 126700 | The pressure altitude the transponder is reporting, in its 100 ft steps. Never `PALT` in its place. tol 2000 | The transponder adapter, when the box exposes it. X-Plane does not: no writer on the bench |
| `XPDRADSB` | bool | ADS-B Out transmitting. `fail` when the box reports an ADS-B Out fault. tol 2000 | The transponder adapter, when the box exposes it. X-Plane does not: no writer on the bench |
| `XPDRFLTID` | str, up to 8 characters | The flight ID (aircraft identification) the box is transmitting. tol 2000 | The transponder adapter, when the box exposes it |
| `XPDRSPECIAL` | int enum | `0` none, `1` 7500, `2` 7600-7677, `3` 7700-7776, `4` 7777. Derived from `XPDRCODE` and carries its flags. tol 2000 | `compute`, one function (`xpdr_special`), the one writer |
| `XPDRCMD` | str | Command channel, `"<seq> VERB [arg]"` as `COMCMDn`, `NAVCMDn` and `FPLCMD`. tol 0 | The panel and the Tessera page, by seq |

`XPDRCMD` verbs. Every verb but `IDENT` is an absolute target, never a toggle:

| Verb | Asks the transponder to |
|---|---|
| `CODE dddd` | set code `dddd`, four digits 0-7 |
| `VFR` | set its configured VFR code (the adapter's `vfr_code`; a COTS box's own setting) |
| `MODE OFF` / `STBY` / `ON` / `ALT` / `GND` | change mode |
| `IDENT` | start the IDENT period |
| `FLTID xxxxxxxx` | set the flight ID |

- **The transponder acts on every write.** The same code asked for twice is
  set twice, and two `IDENT`s are two IDENT periods. A verb the box does not
  have, or a code with a digit 8 or 9, is refused and logged. Nothing is
  clamped.
- **No acknowledgement key.** The result of a command is the transponder's
  report.
- **No special code is ever refused.** 7500, 7600 and 7700 are entered like
  any other code; the heads annunciate `XPDRSPECIAL`.
- **A writer of `XPDRCMD`** takes seq one past the seq of the last command on
  the bus. The grant is closed: the panel and the Tessera head
  (`COMMAND_KEYS`, `tools/check_key_writers.py`).
- **The VFR code is the transponder's configuration, not a key.**

## Flags

- **No transponder data:** the adapter writes nothing unless every subscribed
  value was heard within its freshness window. The keys go old by their tol,
  and the heads show stale, never the last value.
- **A transponder fault:** every reported key is written `fail`.
- **Every write sets every flag**, so a cleared fault clears.
- **`XPDRSPECIAL`** takes `XPDRCODE`'s old, bad and fail flags. A stale code
  is never annunciated as an emergency, and never as "no emergency" either. A
  failed code reads `0`, failed, as every failed compute output does.

`XPDRSPECIAL`'s series are AIM 4-1-20.e.1 (7500, 7600-7677 and 7700-7777
trigger special indicators on the ground) and 4-1-20.e.2 (7777 is reserved for
military interceptors).

## Writers

In `src/fixgw/database/writers.yaml` the X-Plane adapter is each reported
key's `sim` writer, as for `NAV1FREQ`; a COTS box's plugin will be its
`writers` entry, one per installation. `XPDRALT` and `XPDRADSB` carry a
`no_writer` reason until a box plugin writes them, as `COMACTRX1` does.
`XPDRSPECIAL`'s writer is `compute`.

## X-Plane as the transponder

The xplane plugin's `xpdr:` adapter (`plugins/xplane/xpdr.py`), off by
default (`xpdr: {enabled: false, vfr_code: 1200}` in
`config/connections/xplane.yaml`):

| Key / verb | X-Plane |
|---|---|
| `XPDRCODE`, `CODE`, `VFR` | `sim/cockpit2/radios/actuators/transponder_code`, read by RREF, written by DREF |
| `XPDRMODE`, `MODE` | `sim/cockpit2/radios/actuators/transponder_mode`: 0-3 straight, test (4) to TEST, GND (5) to GND, TA only and TA/RA (6, 7) to ALT. `MODE GND` writes 5 |
| `XPDRIDENT` | `sim/cockpit2/radios/indicators/transponder_id` |
| `IDENT` | the command `sim/transponder/transponder_ident` |
| `XPDRREPLY` | `sim/cockpit/radios/transponder_light`, while the sim's mode replies (ON, ALT, GND, TEST); false in OFF and STBY, where X-Plane's light keeps blinking (XPB-031) |
| `XPDRFLTID`, `FLTID` | `sim/cockpit2/radios/actuators/flight_id`, byte[8], one element per character. X-Plane transmits up to 7, so `FLTID` refuses 8; letters and digits only |
| fault | `sim/operation/failures/rel_xpndr` at 6 (inoperative): every reported key `fail` |

After a `CODE`, `VFR` or `MODE` request the bus keeps the value it showed
until X-Plane reports the one asked for, or 2 s pass; then it logs "not taken"
and shows what X-Plane reports. No retries. RREF indices start at 8000. Airborne, X-Plane returns a `MODE GND` to ALT
by itself (XPB-032), and the bus shows ALT. Bench evidence:
`doc/evidence/aer-8407-xpdr1-bench/`. A
`vfr_code` that is not four digits 0-7 keeps the adapter off, logged at start.

## Heads

The Tessera head's transponder is the NAV page's XPDR view (XPDR2,
`doc/plugins/tessera.md`, "The transponder view"): it writes only `XPDRCMD`,
sends a code whole on the fourth digit, and annunciates `XPDRSPECIAL`.

## Not here

The glass instrument (XPDR3), the configurator
(XPDR4), CAN-FIX (XPDR5, XPDR6: `config/canfix/map.yaml` cannot carry 274 or
1236), any real transponder, any air/ground key, and the roadmap 9.1 block,
which Architecture drafts after Bill's and Elon's rulings (spec section 13).
