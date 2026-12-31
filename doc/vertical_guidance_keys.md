# VNAV2a: the vertical guidance output keys (ratified)

Brief for backlog item VNAV2a (board AER-8753), split from VNAV2
([fix-gateway#276](https://github.com/billmallard/fix-gateway/issues/276)) on
Bill's ruling of 2026-12-23. Capability CAP-213, epic pyEfis#618. Product spec:
`makerplane/product/specs/CAP-213-vertical-approach-guidance.md` (maos-workspace),
sections 4, 6, 9 and 10.

**Status: RATIFIED** (Bill, 2026-12-23, card `ca0ca127` on AER-8753: "Keys
ratified as written", both decisions in section 9 as recommended). No key in this
document exists on `dev` yet, and no code writes one. VNAV2b and VNAV2c build
against the block in section 7.

The frame, which this brief does not reopen:

1. **Hold and flag** (Bill, 2026-12-15, card on AER-7987, recorded on
   fix-gateway#276). Once an approach is activated, the engine keeps the service
   level it selected. If integrity falls short it raises a vertical flag. It never
   drops to LNAV on its own. The pilot may still elect LNAV minima. Before
   activation the engine offers the best level the selected source supports. Source:
   AIM (2026-07-09 edition) 1-1-18.d.2 and its NOTE: receivers "do not 'fail down'
   to lower levels of service once the approach has been activated."
2. **Engine state goes on the bus** (roadmap section 9, governing rule). The
   service level, the deviation and its validity are written by the `flightplan`
   engine alone. pyEfis derives none of them from the procedure name, the minima
   or the FAS row.
3. **The integrity inputs exist.** `GPS_PROTECTION_HORIZ` (HPL) and
   `GPS_PROTECTION_VERT` (VPL), in feet, from HPL1 (fix-gateway#317, merged as
   `3075dc4`; `database/ahrs.yaml`). A writer flags them `fail` while its receiver
   has no protection level, and they go `old` when it stops.
4. **`GSI` and `GSV` do not change**, and neither do `EXTGSI`/`EXTGSV`.
5. **The cause of a vertical flag goes on the bus as one integer** (VNAV5,
   fix-gateway#568, Bill's ruling of 2026-12-15: CAS caution, the detail names
   the cause).

## 1. Answers in brief

- **Eight keys, one writer, the engine.** One for the service level, five for a
  vertical deviation that pyEfis#470's en-route VNAV shares, and two that put the
  approach glidepath into the existing `GPSGSI`/`GPSGSV` select.
- **The service level is a string named as the chart names the minima**:
  `LPV`, `LP+V`, `LP`, `LNAV/VNAV`, `LNAV+V`, `LNAV`, or `""`. The two advisory
  levels have their own values, so approved and advisory never share one.
- **The deviation is in feet, positive above the path**, with its full scale in
  feet beside it. A mode string says which path it measures from: `GP` for the
  approach glidepath, `VPATH` for #470's descent path.
- **Full scale on the glidepath is angular**, plus or minus 0.25 times the
  glidepath angle about the glidepath intercept point (RTCA DO-229D 2.2.4.4.4, as
  quoted by EASA). It is clamped at 492 ft (150 m) far out, and at 49 ft (15 m)
  for LPV or 148 ft (45 m) for the other vertical levels close in (Garmin's
  pilot's guide). The angle has a citable source. The clamps come from a
  manufacturer's guide, not the FAA, and are **an assumption Bill accepted**
  (section 4).
- **The flag is a cause, not a separate bit.** `FPLVFLGC` is 0 with no flag, and
  1 to 6 name why the vertical flag is up. "No vertical guidance" (an LNAV
  approach) and "vertical guidance flagged" (an LPV approach with VPL over VAL)
  are then different on the bus, and the display has to work neither out.

## 2. The keys

All `tol: 5000`, as the other engine outputs (`doc/flightplan_keys.md`,
"Engine outputs"). One writer for every key: the `flightplan` engine.

| Key | Type | Range | Meaning |
|---|---|---|---|
| `FPLAPRLVL` | str | `LPV` / `LP+V` / `LP` / `LNAV/VNAV` / `LNAV+V` / `LNAV` / `""` | Approach service level. While `FPLAPR` = 1 (armed): the best level the loaded approach publishes, the selected source supports and the configured cap allows, re-evaluated every cycle. From `FPLAPR` = 2 (active): **the level selected at activation, held** until the approach ends. `""` with no approach loaded, and from `FPLAPR` = 3 (missed) on |
| `FPLVMODE` | str | `GP` / `VPATH` / `""` | What the vertical deviation measures from. `GP`: the approach glidepath of `FPLAPRLVL`, while that level carries vertical guidance (`LPV`, `LP+V`, `LNAV/VNAV`, `LNAV+V`) and `FPLAPR` is 1 or 2. `VPATH`: pyEfis#470's descent path to an altitude constraint (reserved; nothing writes it until #470 is built). `""`: no vertical path |
| `FPLVDEV` | float | +-20000 ft, **positive = above the path** | Height of the aircraft above the path `FPLVMODE` names, measured vertically at the aircraft's along-track position. 0 when `FPLVMODE` = `""` |
| `FPLVDEVFS` | float | 0..5000 ft | Full-scale deviation: the `FPLVDEV` that puts the needle at its stop. Navigator-owned, it changes with the level and the distance (section 4). 0 when `FPLVMODE` = `""` |
| `FPLVDEVV` | float | 0/1 | Vertical deviation valid. 1 only while `FPLVMODE` is not `""` and nothing in section 5 is flagging it |
| `FPLVFLGC` | int | 0..6 | Vertical flag cause (section 5). 0 = no flag. Non-zero only while a held vertical level is active (`FPLAPR` = 2), or while `FPLVMODE` = `VPATH` |
| `FPLGSI` | float | -1..+1, **positive = below the glidepath** | `-FPLVDEV / FPLVDEVFS`, clamped, while `FPLVMODE` = `GP`; 0 otherwise. The sign is `EXTGSI`'s, so the HSI's glidepath behaves the same for the internal plan and an external navigator |
| `FPLGSV` | float | 0/1 | `FPLVDEVV` while `FPLVMODE` = `GP`; 0 otherwise. The `EXTGSV` shape, for the `GPSGSV` select |

The pairs mirror the lateral keys: `FPLVDEV`/`FPLVDEVFS`/`FPLGSI` are to the
vertical what `FPLXTK`/`CDISCALE`/`FPLCDI` are to the lateral, with the same
"deviation over full scale, negated, clamped" form.

**How it reaches the HSI.** `GPSGSI`/`GPSGSV` are compute `select`s on `GPSSRC`
whose internal-plan slot is the constant 0 today (`connections/compute.yaml`,
AER-5145). VNAV2b replaces that constant with `FPLGSI`/`FPLGSV`: the selects
become `{FPLGSI, EXTGSI}` and `{FPLGSV, EXTGSV}`. `GSI`/`GSV`, their `NAVSRC`
selects and the external navigator's keys keep their meaning. Only `GP` reaches
the HSI glidepath: en-route `VPATH` guidance is a different indication with its
own scale, and reaches the glass through `FPLVDEV`/`FPLVDEVFS`/`FPLVMODE`, never
through `GSI`.

## 3. The level, over the life of an approach

| Moment | `FPLAPRLVL` | `FPLVMODE` | `FPLVFLGC` |
|---|---|---|---|
| No approach loaded, or loaded and not armed | `""` | `""` (or `VPATH` under #470) | 0 |
| Armed (`FPLAPR` 1) | best level available now; may move up or down | `GP` if that level is vertical | 0: before activation a short level is not offered, it is never flagged |
| Activated (`FPLAPR` 1 -> 2) | **latched** | `GP` if the latched level is vertical | 0 |
| Active, integrity falls short | **unchanged** | `GP` | the cause; `FPLVDEVV` and `FPLGSV` go 0 |
| Active, integrity comes back | unchanged | `GP` | 0; valid again |
| Missed approach (`FPLAPR` 3), plan reload, approach removed | `""` | `""` | 0 |

The rule in words: the level is chosen at activation and held. Lost integrity
raises the vertical flag. It never drops to LNAV by itself, and it never steps up
(AIM 1-1-18.d.2). LP is not a fail-down for LPV (AIM 5-4-5.m), so a held `LPV`
never becomes `LP`.

The lateral side is unchanged: `FPLINTEG`, `FPLPHASE` (`LOI`) and the HAL table
in `doc/flightplan_keys.md`, "Integrity key for FP2", keep their meaning. An LP or
LPV approach whose HPL passes its 40 m HAL raises the lateral flag through
`FPLINTEG` as today; the vertical flag rises with it (cause 3).

An installation that caps the levels in config (for example lateral only, CAP-213
section 4 item 5) caps what `FPLAPRLVL` can offer while armed. The cap is
VNAV2b's config, not a key.

## 4. Full scale (`FPLVDEVFS`) on the glidepath

Angular about the glidepath intercept point (GPIP), clamped at both ends:

    FPLVDEVFS = clamp( d * tan(0.25 * GPA),  inner(level),  492 ft )

where `d` is the horizontal distance from the aircraft to the GPIP along the
final approach course, `GPA` the glidepath angle, `inner` 49 ft (15 m) for `LPV`
and 148 ft (45 m) for `LNAV/VNAV`, `LNAV+V` and `LP+V`.

On a 3.00 deg glidepath, 0.25 x GPA is 0.75 deg: the needle reaches the 492 ft
outer clamp at 6.2 nm from the GPIP and is angular inside it. It reaches the LPV
inner clamp at 0.62 nm, and the 148 ft clamp at 1.86 nm.

| Part | Source | Standing |
|---|---|---|
| Angular, +-0.25 x GPA | RTCA DO-229D section 2.2.4.4.4, as quoted in EASA Certification Memorandum CM-AS-002 Issue 02 (2014-03-28), para 6.3, p. 13/17 | Citable; DO-229 itself is RTCA's and not public |
| Outer clamp 492 ft (150 m); inner 49 ft (15 m) LPV, 148 ft (45 m) LNAV/VNAV, LNAV+V, LP+V | Garmin pilot's guide, "Glidepath - GPS Source" ([webhelp](https://www8.garmin.com/manuals/webhelp/GUID-1FA95EDE-BA0A-4000-B109-7E73945389F7/EN-US/GUID-72F88211-BD89-4C39-878B-F90C00A32ABB.html)), for TSO-C145/C146 navigators built to DO-229 | **An assumption, accepted by Bill 2026-12-23.** A manufacturer's description of DO-229 behaviour, not the standard |
| Applying the angular form to `LNAV/VNAV` | The same Garmin page, which scales all four vertical levels angularly. EASA CM-AS-002 section 6 accepts angular deviation on LNAV/VNAV under conditions; AMC 20-27 assumes linear for baro-VNAV | Follows from this engine's path being geometric (frozen decision (e)); part of the assumption |

Searched and silent on the value (CAP-213 section 9, repeated here): AIM
(2026-07-09), AC 20-138D Change 2, AC 23.1311-1C, FAA-H-8083-15B, FAA-H-8083-16B.

`VPATH` full scale is pyEfis#470's to settle. The key carries it; this block sets
no value for it. No sourced figure for an en-route VDI scale was found.

## 5. Flag causes (`FPLVFLGC`), for VNAV5

VNAV5 asked for the list "the sources can actually report", with no cause the
stack cannot tell apart. Every cause below is a test on a key the engine already
reads, checked in this order (the first that holds wins):

| Code | Cause | Test | Applies to |
|---|---|---|---|
| 0 | None: no flag | -- | -- |
| 1 | No 3-D fix | `GPS_FIX_TYPE` < 3, or old | every vertical level and `VPATH` |
| 2 | Lateral integrity lost | `FPLINTEG` false (HPL over the phase's HAL, or no bound) | every vertical level |
| 3 | No vertical protection level | `GPS_PROTECTION_VERT` `bad`, `fail` or `old`, or never written this process | `LPV`, `LNAV/VNAV` |
| 4 | VPL over VAL | `GPS_PROTECTION_VERT` valid and above the approach's VAL (the FAS block's for LPV; 50 m for LNAV/VNAV, AIM 1-1-18.d.1) | `LPV`, `LNAV/VNAV` |
| 5 | Altitude input lost | the geometric altitude the path is measured against is `bad`, `fail` or `old` | every vertical level |
| 6 | Other | any other reason the engine sets `FPLVDEVV` 0 on a held level (for example a geometry fault) | every vertical level |

Not offered, because nothing on the bus tells it apart: **"SBAS corrections
lost"**. No key reports SBAS state. A WAAS receiver that loses SBAS stops
reporting an SBAS VPL, which shows here as cause 3. If a source later publishes
its SBAS state, a new code is additive.

The advisory levels (`LNAV+V`, `LP+V`) have no VAL, so causes 3 and 4 never apply
to them. Before activation (`FPLAPR` 1) nothing is flagged: a level that falls
short is simply not offered.

## 6. What pyEfis#470 gets

#470 (section 3) asks for one vertical deviation contract with a mode field, so
the display and a future autopilot see one vertical channel through the
transition to final. That is `FPLVMODE`, `FPLVDEV`, `FPLVDEVFS`, `FPLVDEVV` and
`FPLVFLGC`. #470 writes `VPATH` into the same keys, with its own scale and its
own baro altitude, and its other outputs (target, TOD, BOD, required vertical
speed) are new keys in its own 9.1 block.

The handover is an event, not a silent change of meaning: when the approach is
armed with a vertical level, `FPLVMODE` moves from `VPATH` to `GP`. #470 decides
whether `VPATH` stays up until then or ends at the last en-route constraint.

## 7. Roadmap 9.1 design-record block (ratified)

The text below is the block for MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md`
section 9.1, as Bill ratified it on 2026-12-23.

> **Vertical guidance outputs (`FPLAPRLVL`, `FPLVMODE`, `FPLVDEV`, `FPLVDEVFS`,
> `FPLVDEVV`, `FPLVFLGC`, `FPLGSI`, `FPLGSV`)** -- ratified 2026-12-23 (Bill;
> card `ca0ca127` on AER-8753, VNAV2a; fix-gateway `doc/vertical_guidance_keys.md`,
> fix-gateway#665; split of VNAV2, fix-gateway#276). The flight plan engine's vertical half: the approach service
> level, and one vertical deviation that the approach glidepath and pyEfis#470's
> en-route descent path share. Every key has one writer, the `flightplan` engine.
>
> | Key | Meaning | Writer / derivation |
> |---|---|---|
> | `FPLAPRLVL` | `str`, `LPV`/`LP+V`/`LP`/`LNAV/VNAV`/`LNAV+V`/`LNAV`/`""`: approach service level. Best available while armed; latched at activation and held until the missed approach or a reload | flight plan engine -- **one writer** |
> | `FPLVMODE` | `str`, `GP`/`VPATH`/`""`: the path the deviation measures from | flight plan engine |
> | `FPLVDEV` | `float`, ft, positive = above the path | flight plan engine |
> | `FPLVDEVFS` | `float`, ft: full-scale deviation | flight plan engine; on `GP`, angular +-0.25 x GPA about the GPIP, clamped 492 ft outer, 49 ft (LPV) or 148 ft inner |
> | `FPLVDEVV` | `float` 0/1: deviation valid | flight plan engine |
> | `FPLVFLGC` | `int` 0-6: vertical flag cause, 0 = no flag (1 no 3-D fix, 2 lateral integrity lost, 3 no VPL, 4 VPL over VAL, 5 altitude input lost, 6 other) | flight plan engine |
> | `FPLGSI` / `FPLGSV` | `float`: `-FPLVDEV/FPLVDEVFS` clamped, positive = below, and `FPLVDEVV`, while `FPLVMODE` = `GP`; 0 otherwise | flight plan engine; the internal-plan slot of the `GPSGSI`/`GPSGSV` `GPSSRC` selects |
>
> **Frozen decisions:** (a) Hold and flag (Bill, 2026-12-15, AER-7987; AIM
> 1-1-18.d.2 NOTE): the level is chosen at activation and held; lost integrity
> sets `FPLVFLGC` and clears `FPLVDEVV`, and the level never changes on its own.
> (b) Approved and advisory are separate values (`LNAV+V`, `LP+V`; AC 20-138D
> Change 2 para 4-3c), never one "glidepath valid" bit. (c) "No vertical
> guidance" is `FPLVMODE` `""` or `FPLVDEVV` 0 with `FPLVFLGC` 0; "vertical flag"
> is `FPLVFLGC` non-zero. The display reads which; it derives neither. (d) `GSI`,
> `GSV`, `EXTGSI` and `EXTGSV` keep their meaning; only the internal-plan slot of
> the `GPSGSI`/`GPSGSV` selects changes, from 0 to `FPLGSI`/`FPLGSV`. `VPATH`
> never reaches `GSI`. (e) Every `GP` level is flown on geometric altitude, never
> barometric, so no temperature limit applies to it; a baro-VNAV path would be a
> new `FPLVMODE` value. (f) The full-scale clamps are taken from Garmin's
> description of DO-229 behaviour, accepted by Bill as an assumption. (g) An
> **absent** key (an older gateway) leaves the glass as before VNAV2: no internal
> glidepath and an LNAV annunciation. (h) Additive only.

## 8. What each later item builds

- **VNAV2b** (LNAV/VNAV and LNAV+V), built in fix-gateway#663: see
  `doc/flightplan_keys.md`, "Vertical guidance (VNAV2b)". Two readings of
  this brief it settles: `FPLVFLGC` stays non-zero through a lateral
  integrity loss on final although the engine then sets `FPLAPR` back to 1
  (section 3's "the vertical flag rises with it"), and the geometric altitude
  is `TALT`. The pack had no coded vertical angle and no level-of-service
  record, contrary to "already holds" in CAP-213 and the brief, so VNAV2b
  reads columns makerplane-data adds (AER-9154). As drafted: all eight keys in `database/flightplan.yaml`;
  the `GP` path from the coded vertical angle; the `GPSGSI`/`GPSGSV` select change;
  the hold-and-flag tests; the FHA row in pyEfis `docs/safety/fha_avionics_stack.md`
  ("a deviation shown valid with integrity lost"). It names the geometric
  altitude key the path uses and its datum: an MSL path from a coded angle needs
  MSL geometric altitude (`TALT` since GALT1), or `GPS_ELLIPSOID_ALT` with a geoid
  model.
- **VNAV2c** (LP and LPV): the `GP` path from the FAS block (LTP, GPA, TCH; the
  LTP height is ellipsoidal, so `GPS_ELLIPSOID_ALT` is used directly), the
  on-load CRC re-check, the HAL/VAL gate on the HPL1 keys, causes 3 and 4.
  Built in fix-gateway#664: see `doc/flightplan_keys.md`, "LP and LPV
  (VNAV2c)". Two readings of this brief it settles. Section 3 says an HPL past
  LPV's 40 m HAL raises the lateral flag "as today"; the engine's lateral gate
  used the LNAV HAL (0.3 nm) on every approach until VNAV2c, which makes it
  the FAS block's HAL while LP or LPV is held. The same sentence names cause 3
  for the vertical flag that rises with it; section 5's order (the first cause
  that holds wins) gives cause 2, lateral integrity lost, and the engine
  follows section 5.
- **VNAV3** (pyEfis#619): the look, including how `LNAV+V` differs from `LPV` and
  whether `FPLAPR` = 1 with `FPLVMODE` = `GP` draws a preview diamond. Bill's, by
  its card.
- **VNAV4** (fix-gateway#277): sim sources write `GPS_FIX_TYPE` and the HPL1 keys,
  so the sim flies `LPV`.
- **VNAV5** (fix-gateway#568): one CAS entry per `FPLVFLGC` code, `value:
  FPLVFLGC == n`. This block replaces VNAV5's example name `VNAVFLGC`.

## 9. Decisions for Bill

Both accepted as recommended (Bill, 2026-12-23, card `ca0ca127` on AER-8753).

1. **The block in section 7**: these eight keys, their names and meanings.
   Recommended: ratify. **Ratified as written.**
2. **The full-scale clamps** (492 ft outer, 49 ft LPV, 148 ft for the other
   vertical levels) from Garmin's pilot's guide, as a stated assumption.
   Recommended: accept; the angular part is DO-229D's, and the clamps are what a
   pilot trained on a Garmin navigator sees. **Accepted as an assumption.**

## 10. Not covered

- Coupled-autopilot behaviour at the MDA on an advisory path (`LNAV+V`, `LP+V`):
  an autopilot following the guidance keeps descending below the MDA. That is the
  coupling work's decision (CAP-503, the AFC epic), not this block's. The level
  values make the distinction available to it.
- Missed-approach vertical guidance: none, as the table in section 3 says.
- RAIM or WAAS availability prediction for the vertical levels (RAIM3 covers
  fault detection only).

## 11. Sources

- AIM, 2026-07-09 edition: 1-1-18.d.1 (alert limits), 1-1-18.d.2 and NOTE (level
  announced and held, no fail-down), 5-4-5.m (LP is not a fail-down for LPV;
  advisory vertical guidance).
- AC 20-138D Change 2, para 4-3 a and c (advisory vertical guidance, PDF
  p. 35-36); appendix 1 (PDF p. 169-170) and appendix 2 (PDF p. 174): integrity is
  a protection level against the alert limit.
- EASA CM-AS-002 Issue 02, "Clarifications to AMC 20-27", 2014-03-28, para 6.3,
  p. 13/17: "Full Scale Deflection (FSD) of +-0.25 x (glide path angle), as defined
  in RTCA DO-229D, section 2.2.4.4.4." Fetched 2026-12-23 from easa.europa.eu.
  Not in maos-workspace `reference/faa_text/` (it is an EASA document).
- Garmin pilot's guide, "Glidepath - GPS Source" (link in section 4), read
  2026-12-23.
- fix-gateway `dev` at `dc4f52d9`: `doc/flightplan_keys.md` (engine outputs, GPS
  guidance source selection, integrity key), `database/ahrs.yaml`
  (`GPS_PROTECTION_HORIZ`/`_VERT`, `GPSGSI`/`GPSGSV`, `GPS_ELLIPSOID_ALT`),
  `connections/compute.yaml` (the `GPSSRC` selects).
- fix-gateway#276, #277, #317, #568; pyEfis#470.
