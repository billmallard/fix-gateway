# Audio plugin (the audio panel's state)

`fixgw.plugins.audio` owns the audio panel's state: per headset station, the
mic select, what the station hears from the radios, its intercom group, its
volume, its alert level and whether it hears the AUX (music) input and at
what level, and for the aircraft the intercom mode, the squelch and the AUX
duck. The design is the AUD0 brief, `doc/audio_panel_keys.md`; this is
AUD1 (fix-gateway#392, AER-7360). The keys are in
`database/audio_panel.yaml`, and the number of stations is `h` in
`database/variables.yaml` (1 to 8, 4 shipped). Station 1 is the pilot,
station 2 the copilot, the rest passengers.

The pilot asks; this plugin decides. It is the one writer of every state key.
The mixer (the ICOM1 hardware, not built yet, or X-Plane on the sim bench)
reads the state and writes only `AUDMIXER` and `AUDACK`.

## Operating constraints

Two behaviours of the audio panel that a builder should brief and a pilot
should expect. Both are by design (Bill, 2026-12-15, fix-gateway#540).

1. **A MODE press resets the receivers.** Any MODE press (ALL, CREW or ISO),
   from either head, sets every seat the mode gives the radios to the same
   default receivers: COM1 and COM2 on; NAV1, NAV2 and ADF off; the marker
   on at the crew's seats and off in the cabin, as at first boot. A receiver
   someone added at their seat, such as NAV1 to hear an ident, is turned off
   by the next MODE press, whoever makes it, and has to be selected again.
   The seats a mode takes off the radios (the cabin in CREW, the copilot and
   the cabin in ISO) have every receiver turned off.
2. **COM2 is not heard at first boot.** On a new installation, the panel
   starts with COM1 heard and COM2 not heard (COM 2 dark), even though MODE
   shows ALL. The first ALL press turns COM2 on.

Every receiver lamp shows what that seat hears, so the lamps always say
which of these has happened.

## Requests

Every pilot request is one write of `AUDCMD`, `"<seq> VERB args"`, as
`FPLCMD` and `COMCMDd` are. A writer takes `seq` one past the seq on the bus.
The plugin acts on every write (a database callback), so two writes with the
same text are two requests. The callback only queues the line; the plugin's
thread applies the queue in arrival order.

| Verb | Args | Example | Effect |
|---|---|---|---|
| `MODE` | `ALL`, `CREW` or `ISO` | `17 MODE CREW` | Sets `AUDMODE` and its preset: every station's isolation off and its six receivers to the mode's pattern (below) |
| `MIC` | station, `0`-`2` | `18 MIC 2 2` | Copilot's mic to COM2; turns on `AUD2COM2` |
| `LISTEN` | station, source, `ON` or `OFF` | `20 LISTEN 1 NAV1 ON` | Source is `COM1`, `COM2`, `NAV1`, `NAV2`, `ADF1`, `MKR` or `ALRT` |
| `ISO` | station, `ON` or `OFF` | `21 ISO 3 ON` | Station 3 leaves the intercom |
| `VOL` | station, dB | `22 VOL 1 -12` | -40 to 0 |
| `VOLSTEP` | station, signed dB | `23 VOLSTEP 1 +2` | Held at the range's end |
| `ALRTV` | station, dB | `24 ALRTV 2 6` | 0 to 20 dB above the installed alert floor |
| `ALRTSTEP` | station, signed dB | `25 ALRTSTEP 2 -2` | Held at 0 (the floor) and 20 |
| `SQL` | step `0`-`10` | `26 SQL 4` | Intercom squelch |
| `SQLSTEP` | signed steps | `27 SQLSTEP +1` | Held at 0 and 10 |
| `AUX` | station, `ON` or `OFF` | `28 AUX 3 ON` | Station 3 hears the AUX (music) input |
| `AUXV` | station, dB | `29 AUXV 3 -20` | -40 to 0 |
| `AUXSTEP` | station, signed dB | `30 AUXSTEP 3 +2` | Held at the range's end |

What a station hears from a receiver is that receiver's key, `AUDhCOM1` to
`AUDhMKR`, alone: a lit lamp is heard. AUD0d (fix-gateway#428, AER-8024)
retired `AUDhRX` and the `RX` verb, a master radio listen over the receivers
that let a seat show COM 2 lit and hear nothing. An `RX` request is now an
unknown verb, refused.

A mode press sets each station's receivers. Radios on is the default set,
COM1 and COM2 on, NAV1, NAV2 and ADF off, and the marker on at the crew's
seats only; radios off is every receiver off:

| Mode | Pilot (1) | Copilot (2) | Passengers (3 to `h`) |
|---|---|---|---|
| ALL | radios on | radios on | radios on |
| CREW | radios on | radios on | radios off |
| ISO | radios on | radios off | radios off |

So a seat's own receiver picks do not survive a mode press: a passenger's
NAV1, after ALL, CREW, ALL, is gone, and their COM1 and COM2 are back.

### The AUX input

One AUX (music) input serves the aircraft (AUD0e, fix-gateway#429). Each seat
hears it while `AUDhAUX` is on, at `AUDhAUXV` dB, inside the seat's mix and so
under its volume. It is off at every seat at first boot, a mode press and
isolation leave it alone, and no invariant holds it: a crew seat may turn it
on and off as a passenger's may.

The mixer ducks it at a seat by `AUDAUXDUCK` dB while a COM that seat hears
(its `AUDhCOM1` or `AUDhCOM2` lit) carries traffic: a partial duck, never a
mute. Traffic on a COM the seat does not hear, a NAV or ADF ident, the marker
and intercom speech do not duck it (Bill, 2026-12-13: intercom ducking may
come later as a setting). The alert tones keep their own path and level and
are not affected. `panel.aux_level` is the rule as code, for the mixer
provider to apply; how fast the duck comes and goes is the mixer's (ICOM1).
`AUDAUXDUCK` is an installation setting, `aux_duck` below, not a pilot
request.

Every switch verb names an absolute target. There is no toggle, so two heads
pressing the same lamp at once both send `ON` and the lamp ends on. Verbs and
arguments are not case sensitive. With two Tessera heads, both write the same
channel and neither is tied to a station: every verb names its station.

The seq is checked to be a number and dedupes nothing. **A writer never
retransmits or replays an `AUDCMD` write** (on reconnect, retry or a startup
sync): a replayed `VOLSTEP`, `ALRTSTEP`, `SQLSTEP` or `AUXSTEP` steps twice. A
writer that needs at-least-once delivery sends the absolute `VOL`, `ALRTV`,
`SQL` or `AUXV`. This is
the condition on the command-channel grant (Elon, AER-7380).

A request is refused, logged once per cause, and changes nothing when the
line does not parse, the verb is unknown, an argument is bad, the station is
above `h`, a level is outside its key's range (the database's min and max,
so a custom.ini change holds), or it would break one of these:

| # | Invariant |
|---|---|
| I1 | The pilot always hears the COM their mic selects: with `AUD1MIC` 1, `LISTEN 1 COM1 OFF` is refused (with 0, intercom only, nothing is held) |
| I2 | The crew always hear the alerts: `LISTEN 1 ALRT OFF` and `LISTEN 2 ALRT OFF` are refused |
| I3 | A passenger has no mic select: `MIC 3 1` is refused |
| I5 | Every level within its key's range |

After a change the changed state keys are written, then `AUDSEQ`, one up,
then the state file is saved. A request that changes nothing moves nothing.
There is no acknowledgement key: the result is the state itself.

## Start and restart

Power-up and a gateway restart are one path. The plugin reads its state file
(`{CONFIG}/audio_state.json` by default), restores it through I1 to I3 and
I5, raises a crew station's volume below -20 dB to -20 dB (I4), gives a
station with no saved state the first-boot defaults, and drops a saved
station above `h`. It then writes every state key, and `AUDSEQ`, one more
than the saved value (and than the bus's, when only the plugin restarted).
Each place the restored state differs from the file is logged. An unreadable
file is logged and the defaults apply. A file from before AUD0d may still hold
`RX` for a station: it loads, and `RX` is ignored. Where it was off, the log
says so, because that seat now hears its lit receivers. A file from before
AUD0e has no AUX setting: each seat starts with AUX off at -12 dB, and the log
says so once per seat.

First boot: mode ALL, squelch 3; the crew on COM1 with COM1 and the marker
heard and the alerts on; passengers with COM1 heard, alerts off and no mic;
every volume -12 dB and every alert level 10 dB; AUX off at every seat, at
-12 dB. COM2 is off at first boot
and in ALL's default set, so the first ALL press lights it.

## AUDPATH

`AUDPATH` is the one audio key a display annunciates. The plugin writes it at
1 Hz, with `tol: 2000`, so it goes old if the plugin stops.

| `AUDPATH` | When |
|---|---|
| 0 NONE | `mixer: none` |
| 1 DIGITAL | `AUDMIXER` 1, fresh, and `AUDACK` caught up with `AUDSEQ` within 2 s of a change |
| 2 ANALOG | `AUDMIXER` 2, fresh: the failover relays have dropped |
| 3 SIM | `AUDMIXER` 3, fresh, and in step as for 1 |
| 4 UNKNOWN | A mixer is configured and `AUDMIXER` is old, flagged or never written |
| 5 NOT APPLIED | `AUDACK` behind `AUDSEQ` for more than 2 s, timed from when it was first seen behind: a change the mixer takes, or a departure it undoes, inside 2 s is not annunciated |

## Configuration

```yaml
audio:
  load: AUDIO
  module: fixgw.plugins.audio
  mixer: ""                   # none, icom1 or xplane
  # aux_duck: 12              # dB, AUDAUXDUCK
  # state_file: "{CONFIG}/audio_state.json"
```

It ships off (`AUDIO: false`). A blank `mixer` is read from a top-level
`audio_mixer:` in `preferences.yaml.custom`, the `ownship_address` pattern;
with neither it is `none`. So the configurator's config-pull turns the panel
on with two lines in that file, and edits no shipped file:

```yaml
enabled:
  AUDIO: true
audio_mixer: xplane           # or icom1, or none
```

With `audio_mixer: xplane`, the `xplane` plugin's `audio:` block turns on by
itself unless it sets `enabled:` (`xplane.rst`). The connection's own
`mixer`, and the block's own `enabled`, win over the preference.

`aux_duck` (`AUDAUXDUCK`) is read the same way: the connection's own value,
else a top-level `audio_aux_duck:` in `preferences.yaml.custom`, else 12 dB.
A value outside the key's range (10 to 15 dB as shipped; custom.ini may
widen it) is held to the range's end, and one that is not a whole number
gives 12 dB; either is logged. The configurator's intercom section (AUD3) is
where an installer will set it. The plugin refuses to
start, with a critical log line, when `mixer` is not one of the three, when
`h` is missing or outside 1 to 8, or when the database lacks its keys.

## Not covered

- Two writes of `AUDCMD` landing within microseconds of each other: the
  database hands a callback the key's value as it is when the callback runs,
  not as the write left it, so the first of the two can be lost (about 1 in
  4000 writes when two threads write in a tight loop). This is the
  database's, and every command channel has it. A real press from each of two
  heads would have to land in the same few microseconds.
- The mixer itself (ICOM1), the Tessera Audio page (AUD2) and the
  configurator's intercom section (AUD3).
- The AUX input's hardware and the duck's timing (ICOM2, ICOM3), Bluetooth
  pairing, and a second AUX input.
