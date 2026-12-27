# CAS plugin (crew alerting)

`fixgw.plugins.cas` owns the crew alerting message list. A catalogue in
`connections/cas.yaml` names each alert. The plugin watches the keys those
alerts name, decides which are active, and publishes the sorted list on the
bus. Displays only draw it. The design is the CAS1 brief, maos-workspace
`makerplane/briefs/crew_alerting.md`: its first slice (CAS2, CAP-119) and the
engine limits of slice 2 (fix-gateway#468).

CAS is supplementary. Every instrument flag, red X and gauge colour stays as
it is. CAS adds a line in a window; it never replaces a cue.

## Keys

All in `database/cas.yaml`. The plugin is the one writer of every key except
`CASACK` and `CASACKBTN`.

| Key | Type | Meaning |
|---|---|---|
| `CASMSG1`..`CASMSG12` | str | Slot n of the sorted list, `LEVEL\|ACK\|ID\|TEXT\|DETAIL`, `""` when unused |
| `CASCNT` | int | Active messages, including any past slot 12 |
| `CASTOP` | int | Highest unacknowledged level: 0 none, 1 advisory, 2 caution, 3 warning |
| `CASSEQ` | int | Bumped on every change to the list, written after the slots |
| `CASACK` | int | A display writes the `CASSEQ` it is showing to acknowledge |
| `CASACKBTN` | bool | A panel button; a rising edge acknowledges the current `CASSEQ` |
| `NAVFAIL` | bool | The selected source's lateral guidance is lost: the HSI's NAV flag |

A slot reads, for example, `3|0|APLINK|AP LINK LOST|`: level 3 (warning), not
acknowledged, id, text, and an empty detail. The list is sorted warnings,
cautions, advisories; within a level unacknowledged first, then newest first.

The plugin rewrites every key once a second, and each has `tol: 3000`. A
stopped or broken plugin therefore turns them old within 3 s, and a display
can say `CAS FAIL` rather than draw an old list as current. If the list cannot
be computed (an exception in the evaluation), the keys are not rewritten.

The callbacks run inside the writing plugin's own write, so they only compare
flags and queue the change. Everything else happens on the cas thread. A slow
or failing evaluation does not slow the writer, and the tests show it. What
they do not cover is an evaluation that burns CPU: Python's interpreter lock
is shared by every plugin in the process. A 500 ms busy loop cut HEAD's write
rate to 62% in Safety and Compliance's probe (AER-6093). The real evaluation
is a few comparisons over about a dozen entries.

### Acknowledge

Writing `CASACK = n` acknowledges every message first published at sequence n
or earlier, on every display. A message that arrived after the display drew n
stays unacknowledged. Acknowledge stops the flash and nothing else: the line
stays while its condition holds.

Four rules keep a stale acknowledge from covering a new alert:

- `CASSEQ` starts above any `CASSEQ` or `CASACK` already on the bus. That
  covers a plugin restart under a running gateway.
- `CASSEQ` also starts above the seconds since 2026-01-01 UTC. After a full
  gateway restart the bus starts at 0 again, but a display still holds its
  `CASACK` from the last run. With a correct clock, that value is below
  anything the new run publishes.
- A `CASACK` above the current `CASSEQ` acknowledges nothing, and `CASSEQ`
  moves above it at once. That covers a box whose clock defeats the epoch,
  such as a Pi booted without NTP. Ignoring the value is not enough on its
  own: once `CASSEQ` had climbed past it, the same value re-sent on the next
  reconnect would cover messages nobody drew. After the jump it can cover
  only messages published before the display reconnected.
- `CASACKBTN` edges closer together than `ack_debounce` (0.5 s) are one press.

A `CASACK` more than 10^7 above both `CASSEQ` and the epoch clock is refused
and logged. No real sequence is that far ahead, and jumping to such a value
would pin `CASSEQ` at its maximum, where no acknowledge could reach a new
message.

**The panel button is optional, and it has a gap that touch does not.** A
button press acknowledges the `CASSEQ` the plugin has already published. It
cannot know what the pilot has seen. A message published in the time between
the plugin writing it and the pilot seeing it is covered by any press in that
window. The window is the display's redraw plus the pilot's reaction, on the
order of a second. Alerts often arrive together: a heading loss can take the
autopilot link with it, so a second alert tends to land while the pilot is
reaching for the button to clear the first. A message acknowledged that way is
drawn steady, never flashes, and does not count in `CASTOP`. Its line still
shows. Touch writes the `CASSEQ` the display actually drew, so it has no such
window. Fit the button only if that trade is acceptable (brief section 6.5).

### NAVFAIL

`NAVFAIL` is the HSI's NAV flag rule, moved to the gateway so the HSI and CAS
read one rule: the selected source's `CDI` old, bad or failed, `CDIV` below
0.5, or `COURSE` bad or failed. That is the HSI's rule as pyEfis has it
today (`_nav_flag_shown`), so the HSI's flag does not change when it starts
reading the key. A display falls back to
its own rule when `NAVFAIL` is absent or old. The key flags an untuned VOR, as
the HSI does; the `NAV FAIL` alert does not (below).

## The shipped catalogue

| Id | Text | Level | When |
|---|---|---|---|
| `CASTEST` | `CAS TEST` | advisory | From start until acknowledged (a touch on the window, or the panel button), or `test_backstop` seconds (600) after start. Always on |
| `APLINK` | `AP LINK LOST` | warning if `APENG` was last true, else caution | `APENG` old, bad or failed, after it has been valid in this run. Clears 5 s after the link is steady |
| `HDGFAIL` | `HDG FAIL` | caution | `HEAD` old, bad or failed. At once once it has been valid; a heading not yet valid 30 s after start also raises it |
| `APMISTRK` | `AP MISTRACK` | caution | `APMISTRK` true: the guidance computer's response check, or its monitor lost an input. Clears 5 s after |
| `APMISCMP` | `AP MISCOMPARE`, detail `HANDS ON THE CONTROLS` | warning | `APMISCMP` true: the inner loop's attitude or datum disagrees with the EFIS's. Clears 5 s after |
| `APLIMIT` | `AP LIMIT`, detail `HANDS ON THE CONTROLS` | warning | `APLIMIT` true: the envelope monitor disengaged the autopilot. Latched until acknowledged |
| `APSPDLO` | `AP MIN SPEED` | caution | `APSPD` 1: the guidance computer's speed protection is near or holding the minimum speed. Clears 5 s after |
| `APSPDHI` | `AP MAX SPEED` | caution | `APSPD` 2: the same at the maximum speed. Clears 5 s after |
| `APSPDMIS` | `AP SPD MISCOMPARE` | caution | `APSPD` 3: the airspeed is not trusted (it disagrees with the groundspeed with wind or AOA, or nothing checks it), so the protection does nothing. Clears 5 s after |
| `APTRIMUP`, `APTRIMDN` | `AP TRIM`, detail `TRIM NOSE UP` or `TRIM NOSE DOWN` | caution | `APTRIM` 1 or 2: the autopilot holds a steady pitch force against the trim, and the detail is the way to trim (APTRIM1, `doc/plugins/guidance.md`). Clears at once as the pilot trims: no hold |
| `NAVFAIL` | `NAV FAIL` | caution | Lateral guidance lost on a nav source that had it earlier in this run |
| `FUELQ<n>ND` | `FUEL QTY <n> NO DATA` | caution | `FUELQ<n>` not written 30 s after start, for tanks listed in `fuel_no_data_tanks` only |
| `MAGOLD` | `MAG MODEL OLD`, detail `MAGNETIC VARIATION OUT OF DATE` | caution | `MAGMODEL`'s annunciate flag: the magnetic model is past its validity |
| `OILP1` | `OIL PRESS` | warning | `OILP1` past an alarm point (annunciate) |
| `OILT1` | `OIL TEMP` | warning | `OILT1` past an alarm point |
| `TACH1` | `RPM` | warning | `TACH1` past its high alarm |
| `CHT<e><c>` | `CHT <c>` | warning | Each cylinder of each engine past an alarm point: `CHT11`..`CHT16` with `c: 6` |
| `EGT<e><c>` | `EGT <c>` | warning | Likewise for each EGT |
| `FUELP1` | `FUEL PRESS` | warning | `FUELP1` past an alarm point |
| `FUELQ<t>` | `FUEL QTY <t>` | warning | Each tank below its low alarm: `FUELQ1`..`FUELQ3` with `t: 3`. A tank no source writes raises nothing |
| `FUELQT` | `FUEL QTY TOTAL` | warning | Total fuel below its low alarm |
| `FUELLOW<t>` | `FUEL <t> LOW`, detail `FUEL IN TANK <m>` | caution | Each tank below its `lowWarn`, the yellow band (stock 5 gal): annunciate's `FUELLOW<t>`. The detail names `FUELXFER`, the fullest other tank above its own `lowWarn`, and is empty when none is. Flashes again, once acknowledged, when `TACH1` reaches `TACH1.takeoff` with `IAS` below `IAS.Vgnd` |
| `FUELPLOW1` | `FUEL PRESS LOW` | caution | `FUELP1` below its `lowWarn` with the engine running: annunciate's `FUELPLOW1`. Off while no `lowWarn` is set, as in the stock `default.ini` |
| `FUELDISAG` | `FUEL DISAGREE` | caution | `FUELDISAG` true: the fuel computer's `FUELREM` and the tank gauges have differed by more than the fuel plugin's `disagree_gal` for its `disagree_s` (FUELMM4). Off until both are set |
| `FUELLOADHI` | `FUEL LOAD > TANKS` | advisory | `FUELLOADHI` true: a fuel load just set reads above the tanks by more than `disagree_gal`. Latched until acknowledged. Off until both are set |
| `FUELNOLOAD` | `FUEL LOAD NOT SET` | advisory | `FUELNOLOAD` true: no fuel load set once an engine run has begun, by the fuel computer's own run rule (FUELMM7). Clears on a load. Off with the fuel plugin off |
| `FUELUNCONF` | `FUEL LOAD UNVERIFIED` | advisory | `FUELSTAT & 3 == 3`: a load carried across a gateway restart, SET and RESTORED, not yet confirmed (FUELMM7). Clears on `SAME` or a new load. Off with the fuel plugin off |
| `VOLT` | `VOLTS` | warning | `VOLT` past an alarm point. The shipped `default.ini` sets none |
| `CURRNT` | `AMPS` | warning | `CURRNT` past an alarm point. The shipped `default.ini` sets none |

`CAS TEST` proves the plugin, the bus, the display and the glass on every
start, the way a lamp test does. A window that draws nothing when quiet cannot
otherwise be told from a missing one.

The pilot taps it once at power-up. It is held until acknowledged because a
display draws later than the gateway starts: on the CAS3 bench pyEfis first
drew about 6 s after it connected, and 11 s after a gateway restart under it,
so the old fixed 5 s never reached the glass (AER-6346, AER-6497). The
backstop clears it on a panel whose display cannot acknowledge. A clear at the backstop, with nobody having touched it, is
logged as a warning. The old
`test_time` option is ignored with a warning, since installs carry a copied
`cas.yaml` with `test_time: 5`.

`AP LINK LOST` and `NAV FAIL` alert only on losing something the pilot had.
An install without an autopilot never writes `APENG`, and a VOR with nothing
tuned was never received; neither raises a line.

`FUEL QTY <n> NO DATA` is off until the installer lists fitted tanks. The
database defines tanks that many installs do not have.

### Engine limits

Each alarm point that `annunciate.yaml` checks raises a warning, one line per
key (slice 2, brief section 8). A warn point raises nothing: the gauge
colours the warn band, and a line for every excursion into it would teach
the pilot to dismiss the window (Bill, 2026-12-23, brief decision 3).

Two warn points are opted in as cautions (FUELMM3, fix-gateway#585; Bill,
AER-8928: amber at the yellow band, red at the alarm). A tank in its yellow
band is the sign of starvation with fuel aboard, when another tank still
holds fuel. Low fuel pressure is the first sign of starvation on a pumped
system. annunciate writes each to a bool key of its own (`flag_key`), so the
alarm point keeps the annunciate bit: `FUELLOW<t>` from `FUELQ<t>.lowWarn`,
and `FUELPLOW1` from `FUELP1.lowWarn`, with fuel pressure's engine-stopped
bypass and start hold. The flag is false while the key is old, bad or
failed, and while the limit is unset. So a failed or unfitted tank, and
fuel pressure with no limit, raise nothing. At the alarm the red
`FUEL QTY <t>` joins the amber line.

The re-flash at takeoff power is for CEN12FA037: its pilot "departed with
his flight displays indicating low fuel alerts" (NTSB SA-067, p. 3), so an
alert acknowledged on the ramp did nothing. On the ground (`IAS` below
`IAS.Vgnd`), `TACH1` reaching `TACH1.takeoff` makes an acknowledged
`FUEL <t> LOW` a new onset. It flashes again, once per edge. The stock
2200 rpm is a placeholder above a piston run-up: set it for the engine.
Unset, nothing flashes again.

CAS has no limit logic of its own. It reads the key's annunciate flag,
which `annunciate` sets past the alarm point with its deadband, start
bypass, engine-stopped bypass and the CHT and EGT warm-up applied
(`connections/annunciate.yaml`). Nor does it read the flag of a value that
is old, bad or failed: a failed sensor reads 0, below every low limit, and
is not an exceedance. The gauge's own red X covers it.

A line stays at least 1 s after its flag clears, on every `annunciate:`
entry. A source that sends its own annunciate bit, as CAN-FIX does on every
frame, clears the flag with each write until annunciate sets it again. Seen
in between, the line would clear and return as a new alert at the frame
rate, with its acknowledge lost. The hold delays the removal only.

The text names the instrument, not the side: the flag does not say whether
the high or the low alarm was passed, and the gauge shows which.

Keep the two files in step. An annunciated key with no entry is a missing
alert (FHA CAS-2), and an entry for a key annunciate does not check never
shows. The tests compare the shipped lists. `CHTMAX1` has a shipped high
alarm and no line: the hottest cylinder's own `CHT <c>` line is already up.

An install whose `cas.yaml` was edited keeps its own copy through an update
and gets none of these lines until the entries are copied in.

## Catalogue entries

```yaml
  entries:
  - id: APLINK               # 1-12 upper case letters or digits, unique
    level: caution           # warning, caution or advisory
    warning_if: APENG        # optional: warning when APENG was last true
    text: AP LINK LOST       # upper case, at most 20 characters
    detail: HANDS ON         # optional, at most 32 characters
    when: {invalid: APENG, after_valid: true}
    clear_delay: 5           # optional: stay 5 s after the condition clears
```

`when` takes exactly one of:

| Condition | Holds when |
|---|---|
| `invalid: KEY` | KEY is old, bad or failed. With `after_valid: true`, only once KEY has been written valid in this run. With `grace: s`, a KEY not yet valid holds off for s seconds after start, so a source still starting up does not alert at every power-up |
| `annunciate: KEY` | KEY's annunciate flag is set and KEY is valid. A failed value is published as 0, below every low limit, and is not an exceedance. The line stays at least 1 s after the flag clears |
| `value: KEY op LITERAL` | The comparison holds and KEY is valid, e.g. `APDISC == true`. Operators `< <= == != > >=` |
| `value: KEY & MASK op LITERAL` | The same on an int KEY's bits MASK (decimal or `0x`), e.g. `FUELSTAT & 3 == 3`. Refused on a key that is not an int |
| `never_written: KEY` | KEY has had no write `grace` seconds (default 30) after start. Its own expiry is not a write, and nor is a value from an ini file |
| `nav_lost: true` | `NAVFAIL` is true and the selected `NAVSRC` had valid guidance earlier in this run |

"Valid" and "written" mean a reading from a source: a write a plugin made, or
any write after cas started. The server's ini files write before any plugin
starts, credited to none, so a site `custom.ini` that seeds `HEAD = 20` does
not count as a heading the pilot had.

A key named with a database variable makes one entry per key it stands for,
as `annunciate.yaml` does: with `c: 6`,
`{id: CHTec, text: CHT %c, when: {annunciate: CHTec}}` is `CHT11`..`CHT16`,
texts `CHT 1`..`CHT 6`. The letter is replaced in the id and the key, `%`
and the letter in the text and detail. With more than one engine, an entry
whose text and detail do not name `%e` gets the detail `ENGINE n`, so two
engines' `CHT 3` read apart.

Other fields: `on_delay` (seconds the condition must hold before the line
shows; on a warning it needs an `on_delay_reason`, because it is latency on a
real alert) and `latch` (the line stays until acknowledged, for events that
clear themselves at once).

`detail_key` and `detail_text` (together) draw the detail from an int key:
`detail_text` with `%v` replaced by the key's value, while the key is valid
and reads neither 0 nor `detail_skip`. Otherwise the line shows `detail`. A
change of detail republishes the list and keeps the acknowledge.
`FUEL <t> LOW` uses `detail_key: FUELXFER`, `detail_text: FUEL IN TANK %v`,
`detail_skip: "%t"`, so a line never names its own tank.

`reflash` is a list of `KEY op value`, the value a number or `KEY.aux`
(`TACH1 >= TACH1.takeoff`), read at each evaluation. When they start to hold
together, an acknowledged line becomes a new onset and flashes again. A
condition on an invalid key, or on an unset aux value, does not hold.

An entry that breaks a rule is refused at load and the log names it:
a `;` or `|` in its text (netfix splits on `;`, a slot on `|`), text too long
or not upper case, an unknown field, an unknown key, a duplicate id. The rest
of the catalogue still loads. Refused ids show in the plugin status.

## Turning it on

On by default: `CAS: true` and `CAS_CONFIG` in the shipped `preferences.yaml`.
An update replaces that file only while it is unedited. An install that has
edited `preferences.yaml` itself (the Beelink bench sets `XPLANE` and `DEMO`
there) keeps its own copy. The gateway still starts and the CAS keys arrive,
but the plugin stays off and the keys read old. Turn it on in
`preferences.yaml.custom`:

```yaml
includes:
  CAS_CONFIG: connections/cas.yaml
enabled:
  CAS: true
```

If `database.yaml` has been edited and lacks
`- include: database/cas.yaml`, the plugin refuses to start and the log names
the missing keys.

## Not in this slice

Sound, recall and clear, phase-of-flight re-levelling, crew-set inhibits,
and cautions at engine warn points other than fuel's. See the brief,
sections 8 and 12.1.
