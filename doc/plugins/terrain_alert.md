# Terrain alert plugin (forward-looking terrain alerting)

`fixgw.plugins.terrain_alert` looks ahead along the aircraft's path and
raises a caution or a warning when the path comes within the required
clearance of the terrain. The design is TAWS1's brief, pyEfis
`docs/terrain_alerting.md`, section 2; the numbers are the TAWS2 record's,
`doc/terrain_alert_spike.md` section 2 (Bill approved D1 to D13 as TAWS2
recommended, AER-9545, 2026-12-31). The keys are TERR2's
(`database/terrain_alert.yaml`, `doc/terrain_alert_keys.md`). This is TERR4
(fix-gateway#885, AER-9664).

**This is terrain alerting, not TAWS** (D3). It claims no TSO. Its envelope
is TSO-C151c Appendix 3 (Class C), which TSO-C151d and RTCA DO-367
superseded; neither was read, and either may differ in any line (D2). It is
supplementary: nothing in the stack depends on it, and it changes nothing
but its own keys.

It ships off (`TERRAIN_ALERT: false` in `preferences.yaml`), and stays off by
default until the premature descent alert (TERR5) is built: inside 1 nm of
a runway this alert is off, so nothing warns on short final (Bill,
2026-12-31). To turn it on, set `TERRAIN_ALERT: true` in
`preferences.yaml.custom`. It needs the terrain tiles and the airports pack
of the data root, as `glide` does.

## What it does

Four times a second, on the quorum leader only (`glide`'s rule: not before
the quorum plugin has voted once):

1. **Reads** `LAT`, `LONG`, `TRACK` (true) and `GS`, and `TALT`, the
   geometric height, never `ALT` (frozen decision (b)).
2. **Vertical speed is TALT's rate**: the least-squares slope of `TALT`'s
   samples over the last 2 s, by their own time stamps. `VS` is the EFIS's
   barometric rate, the one Mode 1 will read (brief sections 2.1, 2.3); this
   search projects geometric height, so it takes that height's rate. A
   climb or descent within 200 fpm is level flight (App. 3 para. 1.3).
3. **Turn rate** is the track's least-squares slope over the last 3 s, at
   most 8 deg/s.
4. **Searches** the path ahead, as the TAWS2 record's section 1 sets it: an
   arc at the turn rate (and the straight path too while turning faster
   than 0.5 deg/s), 60 s ahead for the caution and 40 s for the warning; a
   descent carried 12 s (caution) and 5 s (warning), then level; a climb
   carried throughout; swept 0.05 nm either side plus 5 % of the distance
   ahead, at most 0.5 nm; the highest post of each terrain cell
   (`TerrainSampler.swept_max`).
5. **Compares** the projected clearance with the Class C required terrain
   clearance (App. 3 Alternate Table 3.1.1), taken where the conflict lies:
   cruise 250 ft level, 200 ft descending; landing 150 and 100 ft (a path
   point within 5 nm of the runway being approached, below 1,000 ft above
   it); takeoff 100 ft.
6. **Holds** each level 3 s after its condition last held, so it does not
   flicker while a pull-up levels the projected path onto the clearance
   (without it the TSO lines lose and regain a level 8 times at sensor
   noise). The ring, the ground and unknown terrain end it at once.
7. **Writes** every key below.

The phase is Class C's (App. 3 para. 1.1), from the nearest usable runway
threshold in the airports pack: inside 5 nm and below 1,000 ft above it,
landing while the distance falls, takeoff while it grows and climbing,
cruise otherwise. Once inside, the aircraft leaves the traffic area's
phase only above 1,100 ft, and the height is taken against the runway's
higher end, so a circuit flown at 1,000 ft above the field is in the
landing or takeoff phase throughout rather than flipping each tick (Safety
and Compliance C1: the ring then cut a warning on and off at 4 Hz). Inside
1 nm of the runway such a circuit is therefore silent, as D6 rules. The
ring's 50 ft floor and the on-ground test take the height against the
nearest end's own threshold, so a landing at the low end of a sloped runway
keeps the ring to touchdown (C1a). Only ends an airplane can land on count (Safety and
Compliance R3): no helipad, water lane or roof-top pad, and no site whose
type is not airport or gliderport (`RunwayEndReader`, TERR3).

## What it writes

| Key | Value | Flags |
|---|---|---|
| `TERRSTAT` | The bits below | none |
| `TERRFLTA` | 0 none, 1 caution, 2 warning | none; 0 while any bit but `0x20` is set |
| `TERRVOICE` | Phrase id (`doc/terrain_alert_keys.md`): 0, 1 "Caution, Terrain; Caution, Terrain", 2 "Terrain; Terrain" | none |
| `TERRPHASE` | 0 unknown, 1 takeoff, 2 cruise, 3 landing | none; 0 while an input bit or `0x20` is set |
| `TERRBRG`, `TERRDIS` | True bearing (deg) and distance (nm) to the cell behind the alert shown | `fail` while `TERRFLTA` is 0 |

Every key is rewritten every tick and carries `tol` 3000, so when the plugin
stops or hangs every key goes `old` within 3 s. `TERRSINK` (Mode 1) is not
written until D5 gives it a source; `TERRPDA`, `TERRCALL` and `TERRCALLSEQ`
are TERR5's.

| Bit | Name | Set when | Effect |
|---|---|---|---|
| `0x01` | NO POSITION | `LAT`, `LONG`, `TRACK` or `GS` old, bad, failed or never written | No search |
| `0x02` | NO HEIGHT | `TALT` old, bad, failed or never written, or its rate not yet known (two samples 0.9 s apart) | No search |
| `0x04` | POOR ACCURACY | `GPS_ACCURACY_HORIZ` fresh and above `accuracy_limit_ft`, or `GPS_ACCURACY_VERTICAL` fresh and at or above `vertical_limit_ft`, or either written bad | No search |
| `0x10` | NO TERRAIN | A tile missing, or a post void, anywhere in the caution search | No alert; unknown is not clear |
| `0x20` | NO AIRPORTS | The airports pack missing or failing its table check | The search runs on the cruise clearance everywhere (the conservative side); no phase, no ring, no ground test by height |
| `0x80` | INHIBITED | `TERRINH` true (the pilot's inhibit, TERR9) | The search runs; `TERRFLTA` 0 |
| `0x100` | ON GROUND | Not yet airborne: below 35 kt within 75 ft of the nearest threshold, until above 50 kt and 100 ft above it (App. 1 para. 10.4) | No alert |
| `0x400` | NEAR RUNWAY | Within 1 nm of the nearest usable threshold in the landing or takeoff phase, and not more than 50 ft below it (D6; Safety and Compliance R2) | No alert |

`0x08` NO VS, `0x40` NO OBSTACLES and `0x200` TEST are not set by this row:
Mode 1, obstacles (TERR6) and the self-test are later rows.

No alert is computed from a stale input, and no alert is held over a gap
(frozen decision (c)). `TERRFLTA` 0 with no bit set always means "computed,
and clear".

**Accuracy not sent.** `GPS_ACCURACY_HORIZ` is sent by gpsd, mavlink and
stratux position sources, and `GPS_ACCURACY_VERTICAL` by gpsd and mavlink;
neither by `xplane` or the GNX 375. A source that does
not send it gates nothing; the plugin's status says `Accuracy: not
reported`.

## Configuration

`connections/terrain_alert.yaml`:

| Option | Default | Meaning |
|---|---|---|
| `accuracy_limit_ft` | 304 | POOR ACCURACY above this: 0.05 nm, the sweep's narrowest half-width |
| `vertical_limit_ft` | 200 | POOR ACCURACY at or above this: the height error Table G's -200 ft rows verified. The key clamps at 200, so 200 reads "200 or worse" (Safety and Compliance C3) |
| `airports_pack` | from the data root | `<data root>/navdata/current/airports.sqlite` |
| `terrain_dir` | from the data root | `<data root>/terrain/tiles` |
| `caution_s`, `warning_s`, `v_caution_s`, `v_warning_s`, `level_vs_fpm`, `alert_hold_s`, `turn_window_s`, `terminal_hyst_ft`, `half_width0_nm`, `half_width_slope`, `half_width_max_nm`, `traffic_area_nm`, `inhibit_nm`, `inhibit_floor_ft` | the TAWS2 record's | The search's numbers, each with its derivation in the shipped file. A change means running `tests/plugins/terrain_alert` again: the TSO tables bound four of them |

A number that is not a number, or is negative, stops the plugin at load
rather than being replaced.

## Evidence

- `tests/plugins/terrain_alert/test_tables.py`: every TSO-C151c Class C
  table line of the record's section 3 (72), measuring what the spike
  measured; the same lines on `TALT`'s rate at 1 and 5 Hz and with noise on
  height and track; the record's extras (Table B at the edge of level, the
  mesa, turning flight); Safety and Compliance's R2, R4 and R5 cases.
- `tests/plugins/terrain_alert/test_nuisance.py`: the record's circuits,
  circling, level-offs and published approaches (90 cases, 10.6 hours) over
  the real terrain they cross, with and without noise: one caution (KBDL's
  approach, 0.3 nm right and 50 ft under the MDA), no warning. The record's
  six circuit alerts came from the spike reading a 1,000 ft circuit as
  cruise; `test_nuisance.py` says why each now differs.
- `tests/plugins/terrain_alert/test_plugin.py`: each row of the brief's
  section 2.3, the silent states, the leader rule, the keys going old.

## What it does not do

- **Valley flying below the ridgelines alerts**, about half the time (the
  record's section 4). That is what a forward-looking alert is for; the
  pilot's inhibit is the answer (D12).
- **No alert inside 1 nm of a runway** in the landing and takeoff phases.
  A low pass or go-around toward terrain beyond the field alerts only once
  outside the ring: level at 500 ft toward a ridge 1.5 nm past the far
  threshold, the warning comes 20 s before the ridge at 90 kt and 15 s at
  120 kt, too late for a 6 degree climb to clear it (`test_tables.py`, R4).
  A circuit at pattern height is in that phase too: Johnson Creek's
  generated circuits, which fly into the canyon walls inside 1 nm of the
  strip, raise nothing (`test_nuisance.py`).
- **The warning's timing assumes a prompt pull to a 6 degree climb**, the
  TSO's escape. An airplane that cannot climb at 6 degrees should act on the
  caution and turn (Safety and Compliance R6; TERR9's pilot material).
- **An airport not in the pack is never a runway**: no landing phase, no
  ring, and no on-ground test by height there.
- **Mode 1, premature descent, the callout, obstacles, the self-test**: later
  rows (D5, TERR5, TERR6).
