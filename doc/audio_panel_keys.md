# AUD0: the audio panel's key block and per-station routing model

Brief for backlog item AUD0 (fix-gateway#391, board AER-7292), epic pyEfis#741
(CAP-718). It defines the model of the audio panel's state that the gateway owns.
AUD1 (the keys, the gateway audio state and the X-Plane provider), AUD2 (the
Tessera Audio rail), AUD3 (the configurator's intercom section) and the ICOM1
hardware all build against it. It contains no code.

Bill's rulings of 2026-12-04 are the frame, and this brief does not reopen them:

1. At most 8 headset stations. Station 1 is the pilot and station 2 the copilot.
2. Alert tones never turn off, but their level is managed, as a control of its own.
3. The per-station matrix sits under the usual modes (ISO, CREW, ALL).
4. With two Tessera heads, both control the whole aircraft. Both write the same
   request keys, and the gateway applies requests in order.
5. Analog failover: if digital mixing fails, a path that needs no software gives
   the pilot and copilot COM1 listen and talk, and a crew intercom. The bus
   reports the failover state.

Where this brief chooses something those rulings leave open, the choice is in
section 10, "Decisions for Bill". Bill accepted all seven as recommended on
2026-12-04.

## 1. Answers in brief

- **Stations.** `h` stations, 1 to 8, set by the configurator (AUD3) in
  `variables.yaml`, as `c` sets the cylinder count. Stations 1 and 2 are always
  the crew; 3 to `h` are passengers. Every per-station key is templated on `h`:
  `AUDhCOM1` is `AUD1COM1` to `AUD8COM1`.
- **One request channel.** Every pilot request goes through one command key,
  `AUDCMD`, as `"<seq> VERB args"`, the `COMCMDd` pattern (fix-gateway#379). Each
  verb names an absolute target ("station 3 radio OFF"), never a toggle, so two
  heads pressing at once agree instead of cancelling.
- **One writer of the state.** A gateway plugin, `audio`, applies the requests in
  the order they arrive and is the only writer of every state key. The mixer
  (ICOM1, or X-Plane on the sim bench) only reads the state and reports its own
  health. It has no controls of its own.
- **Modes over a matrix.** `AUDMODE` (ISO, CREW, ALL) is a preset: a mode press
  sets every station's receivers and isolation to the mode's pattern. Then
  per-station keys refine it until the next mode press.
- **Radio listen, per station.** One key per receiver: COM1, COM2, NAV1,
  NAV2, ADF1, marker. A lit receiver is heard, a dark one is not: there is no
  layer over them (AUD0d retired the master `AUDhRX`). The pilot cannot turn
  off the COM their mic selects.
- **Alerts.** `AUDhALRT` says whether a station hears the alert tones. At the
  crew stations it is always on, and a request to turn it off is refused. Each
  station has its own alert level, `AUDhALRTV`, 0 to +20 dB above an alert floor
  the installer calibrates. Below the floor is not on the key's range, so no
  setting can make an alert inaudible.
- **The AUX input.** One AUX (music) input for the aircraft, heard at a seat
  while `AUDhAUX` is on, at `AUDhAUXV` dB. The mixer ducks it there by
  `AUDAUXDUCK` dB while a COM the seat hears carries traffic, never to silence
  (AUD0e, section 2.8).
- **Levels live on the bus.** Station volume (dB), alert level (dB above the
  floor) and intercom squelch (steps of 3 dB) are state keys, so the Tessera page
  and a knob can set them and they survive a restart. The mixer applies them.
- **Restart and power-up are one path.** The `audio` plugin restores its last
  state from its own file. If there is none, it applies the defaults in section
  6. At restore, a crew station's volume is raised to at least -20 dB.
- **No audio hardware.** `AUDPATH` reads `0` (NONE). The state still works and
  the Tessera page still drives it, so the configurator and the page can be
  built and tested before ICOM1 exists.
- **Failover.** `AUDPATH` is the one key the display annunciates. It reads
  DIGITAL, ANALOG (the failover relays have dropped), SIM (X-Plane),
  UNKNOWN (a mixer is configured but silent) or NOT APPLIED (the mixer's routing
  is not the gateway's).
- **X-Plane.** It models the pilot's and the copilot's audio panels: mic select
  and the listen switch for each receiver, nothing else. Stations 1 and 2 map to
  those datarefs. Intercom, isolation, levels, alerts and stations 3 to 8 are
  gateway state only.

## 2. The routing model

### 2.1 Stations

| Station | Role | Can transmit | Alerts |
|---|---|---|---|
| 1 | Pilot | yes, on the COM its mic selects | always heard |
| 2 | Copilot | yes, on the COM its mic selects | always heard |
| 3 to `h` | Passenger | no | the station's own choice, off by default |

`h` is a database variable (`variables.yaml`), 1 to 8. The default shipped in
`variables.yaml` is 4. The configurator sets it (AUD3), and the gateway refuses
to start with `h` above 8. A station's per-station keys exist only up to `h`.

Which stations are crew is fixed: 1 and 2. Ruling 1 names them, and a second
place to configure it would be a second way to get it wrong. So AUD3 sets only the
count. An aircraft with `h` = 1 has a pilot and no copilot.

**Why 8.** It is Bill's ruling. It also bounds the hardware: 8 mic preamps and 8
stereo headset amplifiers is the size ICOM1 studies.

### 2.2 Sources

What a station can hear:

| Source | Key suffix | Notes |
|---|---|---|
| COM1 receiver | `COM1` | |
| COM2 receiver | `COM2` | |
| NAV1 receiver (VOR/LOC ident) | `NAV1` | |
| NAV2 receiver | `NAV2` | |
| ADF receiver | `ADF1` | `ADF1` to match the ADF key block (`ADF1FREQ`, `ADF1MODE`) |
| Marker beacon | `MKR` | |
| Alert tones | `ALRT` | The CAS aural host's output (pyEfis `cas/aural.py`), a mixer input |
| AUX (music) input | `AUX` | One line input for the aircraft (AUD0e, 2.8) |
| Intercom | (groups) | The other stations' mics, by intercom group (2.4) |

COM3 and COM4 are left out until an aircraft has a third COM radio. The key
names leave room for them (`AUDhCOM3`), and adding them is one block in the
database file.

### 2.3 Transmit

`AUDhMIC` selects the radio a crew station's push-to-talk keys: `0` none
(intercom only), `1` COM1, `2` COM2. Each crew station selects on its own, so the
pilot on COM1 and the copilot on COM2 at once (what some panels call split mode)
is just two settings. A passenger station's `AUDhMIC` is always `0`, and a
request to change it is refused.

Selecting a COM for the mic also turns that COM's listen on at that station:
one press, and the pilot hears the frequency they now talk on. This is what
X-Plane's `audio_com_selection` does, and what the usual panels do. At the
copilot's seat, turning that COM's listen off afterwards is allowed and nothing
forces it back on. At the pilot's seat it is refused (I1, AUD0d): a pilot who
wants only the other COM selects it for the mic, or selects none (intercom
only).

### 2.4 Intercom: modes, groups and isolation

The intercom has two groups, A and B. Stations in the same group hear each
other's mics. A station in no group hears no intercom and is heard by no one on
the intercom; its own radio listen is unchanged.

`AUDMODE` sets the groups and is a **preset** for each station's receivers
and isolation:

| Mode | Pilot (1) | Copilot (2) | Passengers (3 to `h`) | In words |
|---|---|---|---|---|
| ALL | A, radios on | A, radios on | A, radios on | Everyone talks to everyone and hears the radios |
| CREW | A, radios on | A, radios on | B, radios off | The crew talk and fly; the cabin talks among itself |
| ISO | A (alone), radios on | B, radios off | B, radios off | The pilot hears only the radios; the copilot joins the cabin |

**Radios on** sets the station's receivers to the default set: COM1 and COM2
on, NAV1, NAV2 and ADF1 off, and the marker as at first boot (on at the crew's
seats, off at the passengers'). **Radios off** turns all six receivers off.
So a seat's own receiver picks do not survive a mode press: a passenger who
added NAV1 and dropped COM1 has, after ALL, CREW, ALL, COM1 and COM2 again
and no NAV1. That is the cost Bill accepted for a lamp that always means what
the seat hears (AUD0d). COM2 is off at first boot (6.1) and on in the default
set, so the first ALL press after first boot lights it.

These are the three modes of the usual panels. ISO here leaves the pilot alone
in group A rather than in no group, which is the same thing to the ear and keeps
"isolated" as a per-station key that means one thing.

**The matrix sits under the modes (ruling 3).** Two per-station keys refine the
mode:

- `AUDhISO` takes the station out of its group: "this seat is not on the
  intercom". A passenger who wants to sleep, or a pilot who wants ISO for
  themselves while the copilot stays in group A. Turning it off puts the station
  back in its mode's group.
- The receiver keys (2.5) set what the station hears from the radios.

**A mode press is a preset.** It sets every station's `AUDhISO` off and its
six receivers to the mode's column above. It does not change mic select,
levels or alerts. After that, per-station presses refine the state
until the next mode press. `AUDMODE` keeps naming the last mode pressed. The
per-station lamps show what each seat actually gets. So the cabin is one press
from a known state, and a single seat is one press from different. Section 10,
D2, has the alternative.

The effective group of each station is published as `AUDhGRP` (0 none, 1 A,
2 B), so the mixer reads the routing and never works it out from the mode.

### 2.5 Radio listen, per station

What station `s` hears from receiver `r` is

    AUDs<r>

alone, so every lamp shows what the seat hears. Until AUD0d (fix-gateway#428,
AER-8024) it was `AUDsRX and AUDs<r>`: a master radio listen over the
receivers. On the bench Tessera (2026-12-07) Bill found it a hidden second
layer. A passenger could show COM 2 lit with RADIOS off and hear nothing, and
MODE CREW did the same with no press, turning the cabin's `AUDhRX` off and
leaving its receiver lamps lit. `AUDhRX` and the `RX` verb are retired.

- **The pilot cannot turn off the COM their mic selects** (I1). With `AUD1MIC`
  1, `LISTEN 1 COM1 OFF` is refused; with 2, `LISTEN 1 COM2 OFF`. Every other
  receiver can go off, as on any panel. With `AUD1MIC` 0 (intercom only)
  nothing is held.
- The copilot's receivers can all be off (ISO mode sets them off, as the usual
  panels do). A copilot who selects a COM for the mic hears it again (2.3).
- Radio sidetone (a station hearing its own transmission) follows that station's
  listen on the COM it transmits on. It is the mixer's to produce (ICOM1).

### 2.6 Alerts

- `AUDhALRT` is whether the station hears the alert tones. It is **always true
  at the crew stations**. A request to turn it off there is refused, and
  `audio` writes it true at every restore. At a passenger station it is the
  station's choice, off by default.
- The alert path **bypasses the station volume.** A crew member who turns the
  radios and the intercom down still gets the alert at its own level.
- `AUDhALRTV` is the station's alert level, in dB above the **alert floor**,
  0 to +20. The floor is set at installation, not by the pilot (section 5.2), so
  the floor is the lowest any setting can give.
- **Per station, not one level for the aircraft.** Two crew members wear
  different headsets, with different sensitivity and different attenuation, and
  one of them may find a level painful that the other finds right. Bill's
  complaint about the GI 275's tones is exactly the case one aircraft-wide level
  cannot fix.

The CAS tone stays on the existing aural path (pyEfis `cas/aural.py`), played by
the one aural host (DSP1) into a mixer input. The mixer applies each station's
alert level to that input. The aural host's own `AuralVolume` becomes an
installation setting: the line level into the mixer, set once when the floor is
calibrated.

### 2.7 Invariants the `audio` plugin enforces

| # | Invariant | When it is applied |
|---|---|---|
| I1 | The pilot hears the COM their mic selects: `AUD1COM1` is true when `AUD1MIC` is 1, `AUD1COM2` when it is 2 | Every request; every restore |
| I2 | `AUD1ALRT` and `AUD2ALRT` are true | Every request; every restore |
| I3 | `AUDhMIC` is 0 for every passenger station | Every request; every restore |
| I4 | A crew station's `AUDhVOL` is at least -20 dB at restore | Restore only (power-up and gateway restart) |
| I5 | Every level is within its key's range | The database's min and max; `audio` refuses an out-of-range request rather than letting the database clamp it |

A request that would break I1 to I3 is refused, logged, and changes nothing.
The Tessera page should not offer it: AUD2 draws the crew ALRT lamps as fixed
and lit, with no press. The pilot's COM lamp that I1 holds moves with the mic
select, and the page has no fixed form that follows a key, so that press is
sent and refused, and the lamp stays lit.

### 2.8 The AUX input (AUD0e)

Bill, 2026-12-07: "We do need a music or AUX global audio input that can be
controlled individually." Added the way section 11 said music would join: a
source key per station, as `ALRT` is (fix-gateway#429, AER-8182).

- **One input for the aircraft.** A station hears it while `AUDhAUX` is on,
  at `AUDhAUXV` dB (-40 to 0). It is part of the station's mix, so the
  station's volume applies over it. It is off at every station at first boot.
- **A mode press and isolation leave it alone.** A mode is a preset for the
  receivers and the intercom (2.4); music is neither. No invariant holds it,
  so a crew station may turn it off and on as a passenger may.
- **Ducking (Bill's ruling, 2026-12-07 and 2026-12-13).** AUX ducks at a
  station only while a COM that station listens to (`AUDhCOM1` or
  `AUDhCOM2` on) carries traffic, by `AUDAUXDUCK` dB. It is a partial duck,
  never a mute. Traffic on a COM the station does not hear does not duck it,
  nor do the NAV and ADF idents, the marker, or intercom speech (Bill,
  2026-12-13: intercom ducking may come later, as a setting). Two COMs
  carrying traffic at once duck it once, not twice.
- **`AUDAUXDUCK`** is an installation setting, 12 dB by default, 10 to 15 dB.
  The `audio` plugin writes it from its `aux_duck` configuration (AUD3 will
  set it); no `AUDCMD` verb changes it.
- **Alerts are not affected.** The alert path bypasses the station volume
  (2.6), and the AUX input neither ducks it nor is ducked by it here.
  Priority ducking under alerts stays ICOM1's (section 11).
- **The mixer applies it.** "Traffic" is audio on that COM's channel at the
  station, received or its own sidetone, as the mixer detects it. How fast the
  duck comes and goes (attack and release) is ICOM1's to set and is not
  specified here. `fixgw.plugins.audio.panel.aux_level` states the rule as
  code for the mixer provider.

## 3. Requests: one command channel

`AUDCMD` is the audio panel's command channel, encoded as `FPLCMD`, `APCMD` and
`COMCMDd` are: `"<seq> VERB args"`. A writer takes `seq` one past the `seq` of the
last `AUDCMD` on the bus. `audio` acts on every write (a database callback), in
arrival order, so two writes are two requests even if their text is the same.

| Verb | Args | Example | Effect |
|---|---|---|---|
| `MODE` | `ALL`, `CREW` or `ISO` | `17 MODE CREW` | Sets `AUDMODE` and applies its preset (2.4) |
| `MIC` | station, `0`-`2` | `18 MIC 2 2` | Copilot's mic to COM2; turns on `AUD2COM2` |
| `LISTEN` | station, source, `ON` or `OFF` | `20 LISTEN 1 NAV1 ON` | Pilot hears NAV1. Source is `COM1`, `COM2`, `NAV1`, `NAV2`, `ADF1`, `MKR` or `ALRT` |
| `ISO` | station, `ON` or `OFF` | `21 ISO 3 ON` | Station 3 leaves the intercom |
| `VOL` | station, dB | `22 VOL 1 -12` | Station 1 volume to -12 dB |
| `VOLSTEP` | station, signed dB | `23 VOLSTEP 1 +2` | Station 1 volume up 2 dB, held at the range's end |
| `ALRTV` | station, dB | `24 ALRTV 2 6` | Copilot's alert level to 6 dB above the floor |
| `ALRTSTEP` | station, signed dB | `25 ALRTSTEP 2 -2` | Down 2 dB, held at 0 (the floor) |
| `SQL` | step `0`-`10` | `26 SQL 4` | Intercom squelch to step 4 |
| `SQLSTEP` | signed steps | `27 SQLSTEP +1` | One step tighter |
| `AUX` | station, `ON` or `OFF` | `28 AUX 3 ON` | Station 3 hears the AUX input (2.8) |
| `AUXV` | station, dB | `29 AUXV 3 -20` | Station 3's AUX level to -20 dB |
| `AUXSTEP` | station, signed dB | `30 AUXSTEP 3 +2` | Up 2 dB, held at the range's end |

Rules:

- **Absolute targets for every switch.** There is no `TOGGLE`. A head that
  shows a lamp off sends `ON`. If two heads press the same lit-off lamp at once,
  both send `ON` and the result is on, which is what both pilots meant. A toggle
  would apply twice and leave it off: the race the autopilot page accepted on
  `APCMD` (AER-7036) does not exist here. AUD2 needs a press form that picks
  the verb from the state the key shows (section 9).
- **Steps for levels.** A level key on a touch page is a pair of +/- keys, and a
  step is the honest request for "louder". Two heads stepping at once add their
  steps, which is harmless and visible. A knob that knows its target can send
  the absolute form.
- **Two Tessera heads (ruling 4).** Neither head is tied to a station. Both run
  the same page and write the same channel. The page addresses a station
  explicitly in every verb, so a press on either head means the same thing.
  Two `tessera` plugin instances (one per port) can take the same `seq`; that
  costs nothing, because `audio` applies every write and the verbs are absolute.
- **A writer never replays a write** (Elon's condition on the `AUDCMD` grant,
  AER-7380, 2026-12-05). The seq is checked to be a number and not otherwise
  used, so it dedupes nothing: every write is a request. An absolute verb
  survives a replay; a `*STEP` verb does not, and steps twice with nothing on
  the bus to catch it. So no writer retransmits or replays an `AUDCMD` write,
  on reconnect, on retry or on a startup sync. A writer that needs
  at-least-once delivery sends the absolute form (`VOL`, `ALRTV`, `SQL`,
  `AUXV`), never a step. This binds AUD2 and every later writer.
- **Refusals.** An unknown verb, a bad argument, a station above `h`, or a
  request against I1 to I3 is refused and logged once per cause, and changes no
  key. A refused press therefore changes no lamp, so the pilot sees it did
  nothing.
- **No `AUDCMDACK`**, for the reason `COMCMDd` has none: the result of a request
  is the state keys themselves. Add it if a verb can ever be refused for a reason
  the pilot can act on and that no lamp shows.
- **Writers.** `AUDCMD` is `kind: command`, granted to the panel (pyEfis) and
  `tessera` in `tools/check_key_writers.py`'s `COMMAND_KEYS`. That grant is a
  ruling routed through Elon (ORG-019), in AUD1's PR, as the `COMCMDd` grant was.

## 4. The key block

A new database file, `src/fixgw/config/database/audio_panel.yaml`, beside
`com_radio.yaml`, and a new variable `h` (headset stations) in `variables.yaml`.

**Writers.** `audio` is the plugin AUD1 adds (`fixgw.plugins.audio`); it joins
the `COMPUTE` category in `tools/check_key_writers.py`. "Mixer provider" is the
plugin that drives the mixing hardware (ICOM1, not built yet). On the sim bench
X-Plane stands in for it (`xplane`, a `sim` writer). Under the one-provider model
(fix-gateway#324) only one mixer provider runs in an installation.

**X-Plane column.** The dataref the X-Plane adapter sends the key's effective
value to, or **gateway only** where X-Plane has no equivalent. All the
datarefs are `sim/cockpit2/radios/actuators/` unless the path is given in full.
Section 7 has the source list.

### 4.1 Per station (`h` = 1 to 8)

| Key | Type, units, range | Initial | Writer | Request | X-Plane, station 1 / station 2 |
|---|---|---|---|---|---|
| `AUDhMIC` | int, enum: 0 none, 1 COM1, 2 COM2 | 1 for 1-2, 0 for passengers | `audio` | `MIC` | `audio_com_selection` (6 COM1, 7 COM2) / `audio_com_selection_man_copilot`; 0 is not sent (X-Plane has no "none"). Stations 3+: gateway only |
| `AUDhCOM1` | bool | true | `audio` | `LISTEN s COM1` | `audio_selection_com1` / `audio_selection_com1_copilot` |
| `AUDhCOM2` | bool | false | `audio` | `LISTEN s COM2` | `audio_selection_com2` / `audio_selection_com2_copilot` |
| `AUDhNAV1` | bool | false | `audio` | `LISTEN s NAV1` | `audio_selection_nav1` / `audio_selection_nav1_copilot` |
| `AUDhNAV2` | bool | false | `audio` | `LISTEN s NAV2` | `audio_selection_nav2` / `audio_selection_nav2_copilot` |
| `AUDhADF1` | bool | false | `audio` | `LISTEN s ADF1` | `audio_selection_adf1` / `audio_selection_adf1_copilot` |
| `AUDhMKR` | bool | true for 1-2, false for passengers | `audio` | `LISTEN s MKR` | `audio_marker_enabled` / `audio_marker_enabled_copilot` |
| `AUDhALRT` | bool | true for 1-2, false for passengers | `audio` | `LISTEN s ALRT` (refused off at 1-2) | gateway only (X-Plane's own warning sounds are not the CAS tones) |
| `AUDhISO` | bool | false | `audio` | `ISO` | gateway only (X-Plane has no intercom) |
| `AUDhGRP` | int, enum: 0 none, 1 A, 2 B | 1 | `audio` (derived from `AUDMODE` and `AUDhISO`) | none: it follows `MODE` and `ISO` | gateway only |
| `AUDhVOL` | int, dB, -40 to 0 | -12 | `audio` | `VOL`, `VOLSTEP` | gateway only (see 7.2) |
| `AUDhALRTV` | int, dB above the alert floor, 0 to 20 | 10 | `audio` | `ALRTV`, `ALRTSTEP` | gateway only |
| `AUDhAUX` | bool | false | `audio` | `AUX` | gateway only (X-Plane has no AUX input) |
| `AUDhAUXV` | int, dB, -40 to 0 | -12 | `audio` | `AUXV`, `AUXSTEP` | gateway only |

`AUDhVOL` is the station's headset output: radios and intercom together, after
the mix. 0 dB is the station's full output as ICOM1 calibrates it. -40 dB is
the bottom of the range, not silence: there is no mute key, and a station that
wants silence takes its headset off.

### 4.2 For the aircraft

| Key | Type, units, range | Initial | Writer | Request | X-Plane |
|---|---|---|---|---|---|
| `AUDCMD` | str, `"<seq> VERB args"` | `""` | `kind: command`: pyEfis (the panel), `tessera` | (it is the request) | read by `audio` only |
| `AUDMODE` | int, enum: 1 ISO, 2 CREW, 3 ALL | 3 | `audio` | `MODE` | gateway only |
| `AUDSQL` | int, step 0 to 10: 0 is an open (hot) mic, each step raises the VOX threshold 3 dB | 3 | `audio` | `SQL`, `SQLSTEP` | gateway only |
| `AUDAUXDUCK` | int, dB, 10 to 15: the AUX input's duck under a listened COM's traffic (2.8) | 12 | `audio`, from its `aux_duck` setting | none: an installation setting | gateway only |
| `AUDSEQ` | int, counts up by one per state change, never down (persisted) | 0 | `audio` | none: `audio` writes it last after a change | gateway only |
| `AUDMIXER` | int, enum: 1 DIGITAL, 2 ANALOG, 3 SIM; tol 2000 ms, written at 1 Hz | 0 | mixer provider; `sim: [xplane]` writes 3 | none | (the adapter writes 3 while X-Plane answers) |
| `AUDACK` | int, the `AUDSEQ` the mixer last applied and read back | 0 | mixer provider; `sim: [xplane]` | none | from the adapter's read-back of the datarefs above |
| `AUDPATH` | int, enum: 0 NONE, 1 DIGITAL, 2 ANALOG, 3 SIM, 4 UNKNOWN, 5 NOT APPLIED | 0 | `audio` | none | gateway only |

`AUDSEQ` and `AUDACK` are a staging pair (the handshake the writer register
calls `staging: AUDSEQ`). `audio` writes a change's state keys, then `AUDSEQ`.
The mixer applies the block when `AUDSEQ` moves, reads its own routing back, and
writes that `AUDSEQ` to `AUDACK`. `AUDACK` is a read-back, not an echo of what
was sent: a provider that cannot read its mixer's routing back leaves `AUDACK`
unwritten.

`AUDPATH` is the one fact the display annunciates. The mixer's report and the
configuration are combined into it by `audio`, so no display works it out (the
rule from G49: engine state goes on the bus). `audio`'s config names the mixer
the installation has (`mixer: none`, `icom1` or `xplane`; AUD3 delivers it).

| `AUDPATH` | When | The display (AUD2 and pyEfis) |
|---|---|---|
| 0 NONE | `mixer: none` | No annunciation. The Audio page works on gateway state |
| 1 DIGITAL | `AUDMIXER` 1, fresh, and `AUDACK` = `AUDSEQ` within 2 s of a change | Normal |
| 2 ANALOG | `AUDMIXER` 2, fresh: the provider reports the failover relays dropped | Caution: the crew have COM1 and the crew intercom only |
| 3 SIM | `AUDMIXER` 3, fresh, and in step as for 1 | Normal (sim bench) |
| 4 UNKNOWN | A mixer is configured and `AUDMIXER` is old, failed or never written | Caution: the audio panel's state is unknown. With the relays fail-safe, a dead mixer is on the analog path |
| 5 NOT APPLIED | `AUDACK` behind `AUDSEQ` for more than 2 s | Caution: the lamps show a routing the mixer has not confirmed |

If the gateway itself is down, no key is fresh, and pyEfis already shows
`GATEWAY LINK LOST`. The mixer's behaviour then is D4 in section 10.

### 4.3 Key count

14 keys per station and 8 for the aircraft: 120 keys at `h` = 8, 64 at the
default `h` = 4 (13 per station until AUD0d retired `AUDhRX`, then 12 until
AUD0e added `AUDhAUX` and `AUDhAUXV`, and `AUDAUXDUCK`). All are new; no existing key changes. The MGL V16 radio's own
`COMINTVOLd`, `COMRXVOLd` and `COMSQUELCHd` stay the radio's, and are not
the audio panel's: the V16 has its own intercom, and those keys describe it.

## 5. Levels

### 5.1 On the bus, applied in the hardware

Volume, alert level and squelch are state keys on the bus, and the mixer applies
them. The other choice, levels only in the hardware's own knobs, would give the
mixer controls of its own. Then the hardware has state the gateway does not
know, the Tessera page shows a level it cannot set, and a restart cannot restore
what the pilot chose. The ICOM1 item (pyEfis#701) already requires that the hardware take its state
from the gateway, not from its own buttons.

The units are the ones an audio engineer would read: gains in dB, integers,
1 dB resolution. Squelch is in steps because its absolute threshold depends on
the mic and the preamp. The step size is fixed at 3 dB so a step means the same
on every installation, and ICOM1 calibrates where step 0 sits.

### 5.2 The alert floor

The floor is an installation calibration, not a number in software. AC 25.1322-1
(12/13/2010), Appendix 2, paragraph 2.b, says the aural alert must be audible in
the worst-case ambient noise, whether or not the crew wear headsets, taking their
attenuation into account. It also says the alert should not be so loud and
intrusive that it interferes with the response. And the minimum volume any
adjustment can give should still be heard if flight deck noise later increases.
Paragraph 2.d(2)(b) gives an onset level of 20 to 30 dB above the ambient noise
level as acceptable. That AC is Part 25 guidance; it is borrowed here for its
structure, as the crew alerting brief borrows it, and no Part 23 document in the
corpus gives a level (AC 23.1311-1C sections 18.4 and 18.5 cover alert
prioritisation only).

Recommendation (D1):

- **The floor** is 10 dB above the ambient noise level at the ear, at the
  station's headset, at takeoff power: the loudest phase. The installer measures
  it once per headset station with the installed headsets (ICOM1 owns the
  procedure). This is the AC's "still heard if the noise increases": a level
  heard at takeoff power is heard in cruise.
- **The range** is the floor to floor + 20 dB, so the top is 30 dB above the
  takeoff ambient, the top of the AC's acceptable onset band. Nothing goes
  louder, which is the half of the AC that Bill's GI 275 misses.
- **The default** is floor + 10 dB: 20 dB above the takeoff ambient, the bottom
  of the onset band.

Automatic level control (the AC's "we recommend automatic volume control")
would follow cabin noise. It needs a noise measurement at each station, which is
ICOM1's question. It does not change the keys: it would move the level within
the same range.

## 6. Defaults, restart and failure

### 6.1 Power-up and gateway restart

`audio` cannot tell a power-up from a gateway restart, and it does not need to.
At start it:

1. Reads its state file (`{CONFIG}/audio_state.json`, its own file, written on
   every change). `audio` persists its own state, not through `state_persist`,
   because a restore must pass the same invariants as a request.
2. Applies I1 to I5. A crew station's volume below -20 dB is raised to -20 dB.
   This is the only place a restore differs from the saved state.
3. For a station with no saved state (a new install, or `h` raised by the
   configurator), applies the defaults below. A saved station above `h` is
   dropped.
4. Writes every state key, then `AUDSEQ`, one more than the saved value, so a
   mixer that held its routing through the restart sees one change and applies
   the same state again.

The first boot of a new installation, with no file:

| | Pilot (1) | Copilot (2) | Passengers |
|---|---|---|---|
| Mode | ALL | | |
| Mic | COM1 | COM1 | none |
| Receivers | COM1, MKR | COM1, MKR | COM1 |
| Alerts | on (fixed) | on (fixed) | off |
| Isolation | off | off | off |
| Volume | -12 dB | -12 dB | -12 dB |
| Alert level | floor + 10 dB | floor + 10 dB | floor + 10 dB |
| Squelch | step 3 | | |

Persisting everything is what the usual panels do: a pilot finds the panel as
they left it. It is D7 in section 10.

### 6.2 No audio hardware

With `mixer: none`, `AUDPATH` is 0 and stays 0. Every state key works as
usual: requests are applied, persisted and shown. That is the AUD1/AUD2 bench
before ICOM1. With no intercom section in the profile at all, AUD3 does not load
`audio`; the keys exist but are never written, so they read old, and the
configurator leaves the Audio module off the Tessera rail.

### 6.3 Analog failover (ruling 5)

The failover itself is hardware (ICOM1): fail-safe relays that rest on the analog
path when unpowered, connecting COM1's audio and mic to the pilot's and the
copilot's jacks, plus a minimal analog crew intercom. The bus side is:

- The mixer provider reports the relays' position in `AUDMIXER` (2 ANALOG) while
  it still runs, from a sense contact on the relays, not from what it asked for.
- If the mixer's processor or the provider stops, `AUDMIXER` goes old in 2 s and
  `AUDPATH` reads 4 UNKNOWN. With the relays fail-safe, that is the analog path
  or a working mixer; the caution says the state is unknown, which is true.
- Whether the alert tones reach the analog path is D5. Its power source, and
  whether it has its own breaker, are ICOM1's to state (ruling 5). The FHA row
  below assumes the passive part (COM1 to the crew jacks) needs no power, and the
  analog intercom has its own breaker, apart from the digital mixer's.

## 7. What X-Plane models

### 7.1 Source

Laminar's current master list,
`https://developer.x-plane.com/wp-content/plugins/datarefs-app/datarefs.json`,
fetched 2026-12-04: 6216 datarefs, newest `version_min` 12.4.4, so it reflects
the current sim (the source WXSIM1 used). The audio rows are in
`doc/evidence/aer-7292-aud0/audio_datarefs.txt`, made by
`extract_audio_datarefs.py` beside it (the commands are in its docstring).
Every dataref named in 4.1 is in that file, `CURRENT`, and writable
(`MUTABLE`, or `ACCESSOR` with a set expression). The copilot's are 12.0.0+.

What X-Plane has:

- **Two audio panels.** The pilot's (`audio_com_selection`, the
  `audio_selection_*` listen switches, `audio_marker_enabled`, `audio_volume_*`)
  and, since 12.0, the copilot's (the same names with `_copilot`).
- **Transmit select.** `audio_com_selection` (6 COM1, 7 COM2) also selects the
  listener, as 2.3 does; `audio_com_selection_man` does not. The copilot has
  only `audio_com_selection_man_copilot`.
- **A per-receiver volume per panel** (`audio_volume_com1`, ...), 0 to 1.
- **Sim-wide sound levels** in `sim/operation/sound/` (`radio_volume_ratio`,
  `warning_volume_ratio`, ...). These are the user's sound settings, not a panel.
- **Which jack the user's headset is in:** `sim/operation/sound/radios_are_copilot`
  (read-only), and the mic key state `sim/cockpit/switches/PTT_ATC_or_intercom`
  (12.4.4: -1 ATC, 0 none, 1 intercom).

What it does not have: an intercom, isolation, passenger stations, a
per-station master volume, a squelch, or any route for an outside program's
alert tones. A search of the whole list for intercom, isolation, passenger,
headset, VOX, squelch and mic finds only the two datarefs above. So stations 3
to 8, `AUDhISO`, `AUDhGRP`, `AUDMODE`, the levels, the alerts and the AUX
input (AUD0e) are gateway state only on the sim bench.

### 7.2 How the adapter uses them

- **A sink, with a read-back.** The X-Plane adapter reads the state keys and
  sends each receiver key's value to the datarefs in 4.1,
  for stations 1 and 2. It reads the same datarefs back (RREF), and when they
  match the block it sent, writes `AUDACK`. It writes `AUDMIXER` 3 while X-Plane
  answers.
- **A click in the sim's cockpit is undone.** X-Plane stands in for the mixer,
  and the mixer has no controls of its own (5.1), so the adapter does not follow
  the sim's switches. If a dataref differs from what was sent for longer than a
  settle time, the adapter sends it again and logs it once. `AUDPATH` shows 5
  NOT APPLIED meanwhile. This replaces the "echo rule" in AUD1's text: the echo
  rule is for a setting two devices may both change (roadmap 9.1(b)), and here
  only the pilot's requests change the state.
- **Levels are not sent.** `audio_volume_*` would make station 1's and 2's
  volume audible in the sim. But `AUDhVOL` is the station's whole output, and
  X-Plane's per-receiver volumes are not that. The sim-wide ratios are the bench
  user's own settings, which a gateway should not rewrite. AUD1 may revisit this
  if Bill wants to hear the levels on the bench.
- `audio_selection_com_auto` is set to 0 at connect, so X-Plane changes no
  listen switch on its own.

## 8. FHA rows

In the shape of pyEfis `docs/safety/fha_avionics_stack.md` (severity per
AC 23.1309-1E, Appendix 1, IFR Class I). They land in that file with AUD1, the
first audio code; until then they are proposals.

| ID | Function | Mode | Sev. | Mechanism | Mitigating requirements | Open |
|---|---|---|---|---|---|---|
| AUD-1 | Radio audio at the crew stations (COM receive and transmit through the audio panel) | L | Min (App. 1, Communication: total loss Minor; total loss of navigation and communication is Hazardous, and the audio panel does not take navigation with it). The panel is a common element of COM1 and COM2, the case AC 23.1309-1E paragraph 10.b(3)(a) names for a common power supply, so its loss is the loss of both radios at once | Mixer power, processor or software failure; the provider stops; the gateway is lost (D4); failover relays that do not drop; a crew station's listen or volume turned down; a headset or jack fault | Ruling 5: analog failover with fail-safe relays to COM1 for both crew and a crew intercom, needing no software (ICOM1); `AUDPATH` ANALOG and UNKNOWN annunciated; I1 (the pilot cannot turn off the listen of the COM their mic selects; AUD0d); I4 (crew volume at least -20 dB at power-up); mic select turns its COM's listen on (2.3). Designed in ICOM1, not built: three failover layers, each failing to the next, where layer 2 (analog, on its own breaker) gives both crew COM1 listen and talk and a crew intercom, and layer 3 (passive, no power) gives both crew COM1 driven by the radio itself; relays held by the firmware, not just by power, through a watchdog toggled from the audio path, so a hung mixer drops them in about 100 ms (target); a read-back of every relay coil that drops all six if any reads open; and a two-step run-up check (pull the mixer breaker and check layer 2, then the analog breaker too and check layer 3), a checklist item for ICOM4 | Nothing is built, and none of the failover design is bench-proven (ICOM2). The run-up check is the only catch for an open COM1-side relay contact, which both seats share, and for a failover relay stuck energised: a skipped check leaves either latent until the failover is needed. NAV and ADF idents are lost with the panel; the displayed ident, where a source decodes it, is the cross-check. A jack or headset fault is not detected at all (AUD0b, #404) |
| AUD-2 | Radio audio routing shown on the Audio page | M | Min (App. 1, Communication, misleading: Minor; Major only for a data link) | A lamp shows a routing the mixer has not applied (a dropped block, a provider fault); the mic select shown is not the radio keyed; a passenger hears the radio with the lamp off | Lamps follow the bus, not the press (AC 20-175, paragraph 2-6.b, "state of system response, if different from the commanded state"); `AUDSEQ`/`AUDACK` read-back from the mixer, `AUDPATH` 5 NOT APPLIED annunciated after 2 s | The read-back is only as good as the provider: it must read the mixer's own routing, never echo what it sent. `COMACTTXd` (the radio's TX report) is the cross-check for the keyed radio, where the radio reports it |
| AUD-3 | Alert tones at a crew station | L | Min (as CAS-8: CAS is supplementary, assumption A3, and every visual cue stays) | Alerts turned off at a crew station; the level set below audible; the station volume at its minimum; the mixer lost; the failover path without the tones (D5) | I2 (alerts always on at the crew stations); the alert floor is the bottom of the key's range (5.2); the alert path bypasses the station volume (2.6); D5 | The floor is an installation measurement: an installer who skips it leaves an uncalibrated floor, and nothing detects that. The "too loud" half of AC 25.1322-1 paragraph 2.b(1) is met only by the range's top (floor + 20 dB) |

## 9. What changes in AUD1, AUD2, AUD3 and ICOM1

- **AUD1** (fix-gateway#392): `audio_panel.yaml` and `h` as section 4; the
  `audio` plugin with the invariants, preset and persistence of sections 2 and
  6; `AUDCMD` in `COMMAND_KEYS` (Elon's grant under 9.1(c)); `audio` in
  `COMPUTE`; the X-Plane adapter as section 7.2 (a sink with read-back, not the
  echo rule); the FHA rows of section 8 in pyEfis's FHA. Its bench evidence: a
  `MIC` and a `LISTEN` request reaching X-Plane's datarefs, and `AUDACK`
  following `AUDSEQ`.
- **AUD2** (fix-gateway#393): the page writes only `AUDCMD`. Every switch key
  sends an absolute verb chosen from the state the key shows, which needs one
  addition to the page's `press` forms (for example
  `{command: AUDCMD, on: "LISTEN 3 COM1 ON", off: "LISTEN 3 COM1 OFF", from: AUD3COM1}`).
  Levels are +/- step keys (`VOLSTEP`, `ALRTSTEP`, `SQLSTEP`). Its two-head
  question is settled by ruling 4: both heads control the whole aircraft, and
  each verb names its station. The crew ALRT lamps are fixed, with no press
  (the pilot's RX lamp was too, until AUD0d retired it). `AUDPATH` 2, 4 and 5 are shown on the page.
- **AUD3** (makerplane-data#294): the intercom section sets `h` (1 to 8) and
  `mixer` (`none`, `icom1`, `xplane`). Which stations are crew is not a setting:
  stations 1 and 2 always are. Levels and squelch are pilot state on the bus,
  not profile settings; the alert floor is ICOM1's calibration.
- **ICOM1** (pyEfis#701), inputs for the study: 8 stations; the alert floor
  procedure (5.2); a sense contact on the failover relays for `AUDMIXER`; a
  read-back of the routing for `AUDACK`; per-station gains in dB; squelch steps
  of 3 dB; D4 and D5.

### AUD1 as built (AER-7360)

AUD1 follows sections 2 to 7 with these differences, each a detail the brief
left open or got wrong:

- **The `audio` plugin refuses to start** with `h` outside 1 to 8, not the
  whole gateway (2.1): a typo in the station count should not take the flight
  displays' data down with it. The refusal is a critical log line.
- **`AUDPATH` has `tol: 2000`** and is written at 1 Hz (4.2 gave it no tol),
  so a stopped `audio` plugin turns the annunciated key old instead of leaving
  SIM or DIGITAL standing.
- **A template carries one initial for every station.** Where 4.1's initials
  differ between crew and passengers (`AUDhMIC`, `AUDhMKR`, `AUDhALRT`), the
  database carries the passengers', and `audio` writes each station's own
  default at start (6.1).
- **The X-Plane adapter writes `AUDACK` 0** as soon as the sim is heard off a
  block it had confirmed (7.2), and sends the dataref again once it has been
  off for the settle time (1 s). Before the first read-back of a block,
  `AUDACK` simply stays behind.
- **NOT APPLIED's 2 s run from when `AUDACK` fell behind**, not from when
  `AUDSEQ` moved (4.2). Timed from `AUDSEQ`, a departure long after a change
  would annunciate at once, and one just after a change not at all. So a
  click in the sim undone inside 2 s is not annunciated; one held longer is
  (the bench run, case H2).
- **Two `AUDCMD` writes within microseconds can lose the first.** The
  database hands a callback the key's value at callback time, not the
  write's. Every command channel shares this; it is the database's to fix.

### AUD2 as built (AER-7458)

AUD2 follows section 9 with these differences, each forced by the panel or by
YAML:

- **The switch form is `turn_on` and `turn_off`**, not `on` and `off`: YAML 1.1
  reads a bare `on:` or `off:` key as true or false. The plugin refuses a press
  that has one, and says why.
- **Lamp centres are at most 6 characters.** A lit ring draws over a wider
  centre. The mic keys read MIC 1 and MIC 2, and the isolation key reads ISO,
  lit while the station is isolated (`AUDhISO` true), so a press on a dark ISO
  asks `ISO h ON` and on a lit one `ISO h OFF`. (It read ICS, lit while on the
  intercom, until Bill's 2026-12-07 ruling: ICS read as intercom on/off.) The receivers read COM 1, NAV 1 and so on, and a centre of 4 or 5
  characters (CREW, COM 1) is padded, so the firmware draws it at its
  smallest size.
- **NOT APPLIED reads PENDING** on the page (7 characters fit an unlit key, 11
  do not); the cautions are amber text on an empty ring for the same reason.
- **A press acts on what the panel shows**, not on the bus at the time of the
  press: the plugin keeps each pushed page's lamps and station, so two heads
  that both show a key dark both send ON.
- **One MODE key, not three** (Bill, after using the page on the bench,
  2026-12-06). It shows `AUDMODE` and steps ISO, CREW, ALL and round: a press
  sends the `MODE` verb for the mode after the one it shows, so ISO is one
  press from ALL, and two heads that both show ALL both ask ISO. Pressing the
  mode shown no longer re-applies its preset in one press; that is three
  presses round. SEAT is key 1, and ISO and ALERTS sit on the top row in both
  views. MODE takes a press only at seats 1 and 2 (Bill, 2026-12-07): it acts
  on the whole aircraft, so at a passenger's seat it shows the mode, SET BY
  CREW, and does nothing.

### AUD0d as built (AER-8024)

AUD0d (fix-gateway#428) retires the RADIOS layer, Bill's 2026-12-07 bench
finding, ruled on 2026-12-13 (packet AER-7917). The sections above are edited
in place; in short:

- **`AUDhRX` and the `RX` verb are gone.** What a station hears from a
  receiver is that receiver's key alone (2.5). An `RX` request is an unknown
  verb, refused and logged.
- **A mode press writes the receivers** (2.4): radios on is the default set,
  COM1 and COM2 on and the rest as at first boot; radios off is every receiver
  off. A seat's own picks do not survive a mode press.
- **I1 is now "the pilot cannot turn off the listen of the COM their mic
  selects"** (Bill's ruling, 2026-12-13). The old I1 ("`AUD1RX` is always on")
  was weaker than it read: the pilot could already turn COM1 and COM2 off one at
  a time. The new I1 holds after every mode press, because radios on includes
  both COMs.
- **A saved state that still holds `RX`** loads without error and `RX` is
  ignored. Where it was off, the restore logs that the seat's receivers now
  apply.
- **The Tessera AUDIO page** loses RADIOS (key 11, listen view); the slot is
  free for AUD0e. The page's station key is now `AUD{s}MIC`.
- **X-Plane** gets each receiver key's value, not `RX and <source>`.
- **Operating constraints.** Bill accepted it as built on 2026-12-15: a MODE
  press resets the receivers of every seat it gives the radios (2.4), and
  COM2 is not heard at first boot until the first ALL press (6.1). For
  builders and pilots, they are stated in `doc/plugins/audio.md` and the
  AUDIO page section of `doc/plugins/tessera.md`, "Operating constraints",
  and in the wiki's Plugins and X-Plane pages.

### AUD0e as built (AER-8182)

AUD0e (fix-gateway#429) adds the AUX input of section 2.8: `AUDhAUX`,
`AUDhAUXV` and `AUDAUXDUCK`, and the `AUX`, `AUXV` and `AUXSTEP` verbs. The
sections above are edited in place. Beyond the backlog item's text:

- **`AUXV`**, the absolute level, joins `AUXSTEP`, so a writer that needs
  at-least-once delivery has an absolute form, as `VOL` and `ALRTV` do.
- **AUX is off at every station at first boot**, at -12 dB. A saved state
  from before AUD0e loads with AUX off, and the restore logs it per station.
- **`AUDAUXDUCK` is configuration, not state.** The plugin reads `aux_duck`
  (or `audio_aux_duck` in the preferences), holds it to the key's range and
  writes it at start; it is not in the state file and has no verb.
- **The duck rule is `panel.aux_level`**, for the mixer provider (ICOM2b) to
  apply. No mixer runs it yet; X-Plane has no AUX input, and an AUX request
  there moves `AUDSEQ` over an unchanged block, which the adapter
  acknowledges.
- **The Tessera AUDIO page**: AUX on key 11 of the listen view (the slot
  AUD0d freed), and an AUX LEVEL row (readout, -, +) on keys 16 to 18 of the
  levels view. Key 18 there is AUX LEVEL +, not MENU: Bill's exception of
  2026-12-07 to MENU on every page. The listen view keeps MENU, one SHOW
  press away.
- **ICOM2 and ICOM3 must provide the AUX input** in the mixer hardware, and
  ICOM1 sets the duck's attack and release.

### Proposed roadmap 9.1 design-record block

For MAOS-DESIGN `docs/AVIONICS_STACK_ROADMAP.md` section 9.1; this repository
cannot push there, so the text is here for whoever lands it.

> **Audio panel** -- AUD0 (AER-7292, fix-gateway#391). The pilot asks; the
> `audio` plugin decides and is the **one writer** of every state key
> (`AUDhMIC`, the receiver listens, `AUDhALRT`, `AUDhISO`, `AUDhGRP`,
> `AUDhVOL`, `AUDhALRTV`, `AUDhAUX`, `AUDhAUXV`, `AUDMODE`, `AUDSQL`,
> `AUDAUXDUCK`, `AUDSEQ`, `AUDPATH`), for `h`
> headset stations, 1 to 8. `AUDCMD` is the command channel, `"<seq> VERB args"`
> as `FPLCMD`, arbitrated by seq (9.1(c)), written by the panel and the Tessera
> head; every verb is an absolute target or a signed step. The mixer provider
> (ICOM1, or `xplane` on the sim bench) writes only `AUDMIXER` and `AUDACK`.
> **Frozen decisions:** (a) a request never shows on the glass; the lamps follow
> the state keys, and a receiver lamp is what the seat hears (AUD0d). (b)
> Stations 1 and 2 are the crew; the pilot always hears the COM their mic
> selects, and the crew always hear the alerts. (c) A mode is a preset over the
> per-station receivers and isolation; it leaves the AUX input alone. (d)
> `AUDPATH` is the only audio key a display annunciates. (e) The AUX (music)
> input (AUD0e) is a per-station source; the mixer ducks it by `AUDAUXDUCK`
> (an installation setting, 10 to 15 dB) only under traffic on a COM the
> station listens to, never to silence, and intercom speech does not duck it.

## 10. Decisions for Bill

Bill accepted all seven as recommended on 2026-12-04 (the card on AER-7292),
so each recommendation below is the ruling.

- **D1. The alert floor and range.** Recommend: per station; the floor is 10 dB
  above the at-ear noise at takeoff power, measured at installation; the range
  is floor to floor + 20 dB; the default is floor + 10 dB (section 5.2). The
  alternative, one level for the aircraft, cannot serve two headsets.
- **D2. A mode is a preset.** Recommend: a mode press resets every station's
  radio listen and isolation to the mode's pattern, and per-station presses
  refine it until the next mode press. The alternative keeps per-station
  overrides through mode changes; then a mode press may visibly do nothing at a
  seat, and the cabin has no one-press known state.
- **D3. ISO follows the usual panels.** Recommend: in ISO the copilot joins the
  cabin and stops hearing the radios, as on the usual panels; one press on a
  receiver (or selecting a COM for the copilot's mic) brings it back. (Until
  AUD0d, one press on the copilot's RX.) The
  alternative keeps the radios for the copilot in ISO.
- **D4. The mixer holds its routing when the gateway is lost.** Recommend: the
  digital mixer keeps the last routing it applied while the gateway is gone, and
  fails over to analog only when the mixing itself fails (its power, processor
  or software). Dropping to analog on a gateway restart would cut COM2, the
  passengers and the alert levels for a working mixer. This refines ruling 5,
  which lists the gateway among the causes.
- **D5. Alerts on the analog path.** Recommend: yes; the failover path sums the
  alert tone into the crew's headsets at a fixed level, the default (floor
  + 10 dB). Without it, a failover takes the alert tones with it.
- **D6. One squelch for the aircraft.** Recommend: one intercom squelch on the
  bus, steps of 3 dB. ICOM1 may add automatic per-station VOX under it. The
  alternative is a squelch per station (or crew and cabin), more controls for a
  thing most pilots set once.
- **D7. The panel remembers.** Recommend: everything persists across power-off
  and restarts, as on the usual panels, with the crew volume raised to at least
  -20 dB at power-up. The alternative resets the panel to the defaults on every
  power-up.

## 11. Not covered

- Bluetooth pairing, a second AUX input, and the OnSpeed AOA tone (an aural
  source that pilots may want off) are not in the source list. Each would join
  as a source key per station, the way `ALRT` and `AUX` (AUD0e, 2.8) do.
- Recording, a cabin speaker and a PA function.
- Priority ducking (radios lowered under an alert) is mixer behaviour, ICOM1's.
- The station count above 8 is refused, not designed for.
- Nothing here was run: no code exists. The dataref facts are from Laminar's list,
  not from the bench sim; AUD1's bench session is where they are proven.

## 12. Sources

- Bill's rulings, 2026-12-04, on fix-gateway#391 and the epic pyEfis#741.
- fix-gateway `dev` at 5d8d1804: `src/fixgw/config/database/com_radio.yaml`
  (the `COMCMDd` block), `variables.yaml`, `src/fixgw/database.py`
  (`expand_entry`), `tools/check_key_writers.py` (`COMMAND_KEYS`, writer
  classes), `src/fixgw/database/writers.yaml`, `doc/plugins/tessera.md` (press
  forms; the APCMD two-head note), `src/fixgw/config/connections/state_persist.yaml`,
  `src/fixgw/plugins/xplane/adf.py`.
- pyEfis `dev`: `src/pyefis/instruments/cas/aural.py`;
  `docs/safety/fha_avionics_stack.md` (method, CAS-1, CAS-8).
- Laminar Research, X-Plane dataref master list, `datarefs.json`, fetched
  2026-12-04 (`doc/evidence/aer-7292-aud0/`).
- FAA AC 25.1322-1, Flightcrew Alerting, 12/13/2010, Appendix 2, paragraphs
  2.b(1)-(3) and 2.d(2)(b). Fetched from faa.gov
  (`AC_25.1322-1.pdf`); it is not in the maos-workspace `reference/faa_text`
  corpus.
- FAA AC 23.1309-1E, 11/17/2011, Appendix 1 (Communication row, p. A1-5) and
  paragraph 10.b(3)(a) (a common element of two radios); AC 23.1311-1C, sections 18.4 and 18.5;
  AC 20-175, Controls for Flight Deck Systems, 12/08/2011, paragraphs 2-6 and 3-6.
- Searched for an aural alert level and found none: AC 23.1311-1C, AC 25-11B,
  AC 23.1309-1E, AC 20-175 (ambient noise for controls only, 2-2.k), and 14 CFR
  as in the corpus (25.1322 sets two senses and suppression, not a level).
