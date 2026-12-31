# Terrain alerting FIX keys (TERR2)

Spec: pyEfis `docs/terrain_alerting.md` (TAWS1, AER-8686), section 3, the
proposed roadmap section 9.1 block "Terrain alerting". The TAWS2 spike
(fix-gateway#876, `doc/terrain_alert_spike.md`) left the block unchanged.
Bill approved D1 to D13 as TAWS2 recommended (AER-9545, 2026-12-31). Backlog
item TERR2 (fix-gateway#883, AER-9583), capability CAP-405, epic pyEfis#1185.
"Brief section N" below is a section of `docs/terrain_alerting.md`.

The keys carry the terrain alerts that one fix-gateway plugin,
`terrain_alert`, computes from `TALT`, `VS`, position and the terrain and
airport packs: one level key per alert, a status bitfield saying which
alerts are unavailable and why, the phrase the aural host should be
sounding, the altitude callout, and two pilot settings. The displays draw
and sound them and compute nothing (roadmap section 9, governing rule). All
are in `database/terrain_alert.yaml`, which the default `database.yaml`
includes before `custom.yaml`.

Thresholds, look-ahead times, phrase texts and colours are not keys. They
are the plugin's configuration and Bill's decisions (frozen decision (f)).

## Writers

No key has a writer yet. Each `writers.yaml` row says, in `no_writer`, which
backlog row adds it:

| Row | Repo | Adds the writer of |
|---|---|---|
| TERR4 | fix-gateway (#885) | The `terrain_alert` plugin: `TERRSTAT`, `TERRFLTA`, `TERRSINK`, `TERRVOICE`, `TERRPHASE`, `TERRBRG`, `TERRDIS`, and the clear of `TERRINH` at every start |
| TERR5 | fix-gateway (#886) | The same plugin: `TERRPDA`, `TERRCALL`, `TERRCALLSEQ`, and `TERRDSNK` only if D8 gives Mode 3 an envelope |
| TERR9 | pyEfis | `TERRINH` (the guarded inhibit) and `TERRCALLSET` (the callout setting), pilot settings on the `CASACK` pattern |

TERR8 (pyEfis, the phrase player) reads `TERRVOICE`, `TERRCALL` and
`TERRCALLSEQ` and writes no key. TERR7 (fix-gateway, the CAS catalogue
entries) reads the level keys and `TERRSTAT` and writes none.

The plugin ships off (D13) until TERR5 and TERR11's flight evidence are in,
so on a stock install every key reads its initial value and the computed
keys go `old` at their `tol`. A reader then sees a stale key, never a value
the gateway computed.

## The keys

| Key | Type | Units | Range | Initial | tol (ms) | Writer | Meaning |
|---|---|---|---|---|---|---|---|
| `TERRSTAT` | int | - | 0 to 1023 | 0 | 3000 | terrain_alert plugin (TERR4) | Status bitfield: `0x01` NO POSITION (`LAT`, `LONG`, `TRACK` or `GS` not fresh), `0x02` NO HEIGHT (`TALT` not fresh), `0x04` POOR ACCURACY (`GPS_ACCURACY_HORIZ` above the limit), `0x08` NO VS (Mode 1 only), `0x10` NO TERRAIN (unknown terrain in the search area), `0x20` NO AIRPORTS, `0x40` NO OBSTACLES, `0x80` INHIBITED (`TERRINH` set), `0x100` ON GROUND (not yet airborne this run), `0x200` TEST. Rewritten every tick. Brief section 2.3 says which bit makes which function unavailable. |
| `TERRFLTA` | int | - | 0 to 2 | 0 | 3000 | terrain_alert plugin (TERR4) | Forward-looking terrain alert (and obstacle, by D9): 0 none, 1 caution, 2 warning. |
| `TERRSINK` | int | - | 0 to 2 | 0 | 3000 | terrain_alert plugin (TERR4) | Excessive descent rate (Mode 1): 0 none, 1 "Sink Rate", 2 "Pull-Up". |
| `TERRDSNK` | int | - | 0 to 1 | 0 | 3000 | terrain_alert plugin (TERR5) | Altitude loss after takeoff (Mode 3): 0 none, 1 "Don't Sink". Left out by D8 until an envelope exists, so it may never be written. |
| `TERRPDA` | int | - | 0 to 1 | 0 | 3000 | terrain_alert plugin (TERR5) | Premature descent: 0 none, 1 "Too Low". |
| `TERRVOICE` | int | - | 0 to 9999 | 0 | 3000 | terrain_alert plugin (TERR4) | The phrase id that should be sounding now, 0 none, already resolved by the internal priority (brief section 2.4). |
| `TERRCALL` | int | - | 0 to 9999 | 0 | 3000 | terrain_alert plugin (TERR5) | The last callout's phrase id (for example 500). |
| `TERRCALLSEQ` | int | - | 0 to 2147483647 | 0 | 3000 | terrain_alert plugin (TERR5) | Bumped once per callout, written after `TERRCALL`. It starts above any value on the bus, so the aural host plays each value once (frozen decision (e)). |
| `TERRPHASE` | int | - | 0 to 3 | 0 | 3000 | terrain_alert plugin (TERR4) | Phase of flight: 0 unknown, 1 takeoff, 2 cruise, 3 landing. |
| `TERRBRG` | float | deg | 0.0 to 359.9 | 0.0 | 3000 | terrain_alert plugin (TERR4) | **True** bearing to the cell behind the highest `TERRFLTA` alert, for the display to mark it (D11). `fail` when there is none. |
| `TERRDIS` | float | nM | 0.0 to 999.9 | 0.0 | 3000 | terrain_alert plugin (TERR4) | Distance to that cell. `fail` when there is none. |
| `TERRINH` | bool | - | - | false | 0 | panel (TERR9) | Pilot inhibit of the FLTA and PDA alerts (and obstacle alerts, if any). Not Mode 1, Mode 3 or the callout. Cleared by the plugin at every gateway start. |
| `TERRCALLSET` | int | ft | 0 to 9999 | 500 | 0 | panel (TERR9) | Callout height above the threshold (landing phase) or terrain (otherwise); 0 = off. |

## Choices this row made

The block gives each key's meaning, the type of `TERRSTAT` and `TERRINH`,
the level values, the phase values, the units of `TERRDIS` and
`TERRCALLSET`, `tol` 3000 on `TERRSTAT`, and the 500 ft callout default
(brief section 2.5). This row chose the rest. The writer's row can revisit
any of them:

- **`tol` 3000 ms on every computed key.** Brief section 2.6 puts `tol` 3000
  on every key the plugin writes, so all go `old` within 3 s of it stopping,
  and a CAS entry on `TERRSTAT` invalid raises `TERR FAIL`. The two pilot
  settings carry 0, as `CASACK` and the map toggles do: a setting does not
  age.
- **Ranges.** `TERRSTAT` 0 to 1023, the ten bits the block defines. Each
  level key's maximum is its highest level, so a writer bug that writes a
  level the block lacks is clamped to the range, not passed on. Phrase ids
  0 to 9999: the id table is TERR4's and TERR8's (D4), and a callout id
  names its height. `TERRCALLSEQ` has `CASSEQ`'s range. Distance 0.0 to
  999.9 nM, as the glide keys use. Callout height 0 to 9999 ft: the
  selections offered are TERR9's.
- **Initial values** are zero, `false` and 500. The computed ones mean
  nothing: every computed key is `old` until the plugin writes it, and a
  reader treats an `old` or never-written `TERRSTAT` as no alerting.
  `TERRCALLSET` starts at the brief's 500 ft default.
- **No `aux`** on any key. No threshold belongs to the block (frozen
  decision (f)).
- **Persistence** of `TERRCALLSET` (brief section 2.5: "persisted") is the
  writer's row, TERR9, as `MAPGLIDE`'s was GLIDE5's. `TERRINH` is never
  persisted.

## Frozen decisions

From the proposed block, to be ratified with it:

- (a) Every computed key has exactly one writer, the `terrain_alert` plugin.
  The two pilot settings are written by displays, as `CASACK` is.
- (b) Height is `TALT`, never `ALT`.
- (c) An alert is never computed from a stale input. An unavailable function
  sets its `TERRSTAT` bit, and its level key reads 0 with `TERRSTAT` saying
  why.
- (d) Level keys, not a bitfield, because CAS compares values and has no bit
  test.
- (e) The callout is an event with a sequence, like `CASSEQ`: the aural host
  plays each `TERRCALLSEQ` once.
- (f) No threshold, phrase text or colour belongs to this block. They are
  configuration and decisions.
