# Running the conformance suite against a new inner-loop provider

An inner-loop provider is whatever flies what the guidance computer commands:
X-Plane's flight director, a servo controller of its own, an autopilot behind
MAVLink. It talks to the guidance computer only through the `IL*` keys
(`doc/flight_guidance.md` sections 3 and 3.6), and it says on `ILMON` what
monitoring of its own it brings (section 9.13). This page is for an author
who writes one: how to run the suite that passes or fails it on what it
declares (ILMON2, fix-gateway#821).

The suite does not certify hardware. It shows that the provider behaves as its
declaration says on the rig it is run on. Whether its own sensors are
independent of the display's on an aircraft is the installation's, and the
suite cannot see it: it fails a sensor only on the display's copy. Nor can it
see what your provider flies on once its own sensor fails, since the rig keeps
that sensor healthy: a provider that falls back to the display's keys then
passes, and is exposed again to the wrong picture the word rules out.

## What it tests

`tests/inner_loop_conformance.py` plays the guidance computer. It writes
only `ILCMD`, `ILPCMD` and `ILRCMD`, and reads only the `IL*` keys and the
display's sensors (`ROLL`, `PITCH`, `HEAD`, `MAGVAR`, `ALT`, `VS`, `TAS`).
It runs one section per word your provider can declare, and two that every
provider owes:

| Section | Owed when | Passes when |
|---|---|---|
| The declaration | always | `ILMON` is written, fresh, in the vocabulary's words only (`fixgw.inner_loop.MON`); a word withdrawn while engaged lets go within 1 s; no word is added after the suite's first read, which set what each section owes |
| Command loss | always | `ILCMD` silent for 2 s lets go with "Commands stopped", within 0.3 s plus, behind a link, one 1 s heartbeat; at attitude level `ILPCMD` and `ILRCMD` silent for 1 s too; `ILCMD` every 1.5 s, or a 0.6 s gap in the attitude command, does not |
| The bounds | `BOUNDS` | 9.11 item 1, each on both sides of its trip and in each direction: 100 ft past a descending or a climbing `VS` limit, or 200 ft from an `ALT` target, lets go within 20 ft of it; a rate 1,100 fpm too fast or too slow lets go 10 s after it is 1,000 fpm off, within 1 s; banked away on either side from an `HDG` or a `TRK` target, at the bank that turns 12 deg in 5 s, lets go within 3 s of the 5 s. Each says its reason ("Past selected altitude", "Rate far from target", "Turning away from target"). A level-off at either limit, a rate 900 fpm off either way, a bank away that turns 8 deg in 5 s, and a turn toward the target on either side do not |
| The limits | `LIMITS` | 9.11 item 2: pitch held in -10 to +15 deg, bank at the target's limit plus 3 deg (either way, at a limit of 20 and of 15), the pitch command slewed at 0.2 g after a 1.5 deg lead (up and down), the vertical speed held within 300 fpm past 2,500 fpm down and 4,000 up, each against a command far past it, without a release; commands inside each flown as sent |
| The air-data cross-check | `INERTIALV` | with its own static frozen in a 1,500 fpm descent it lets go, "Air data lost"; unfrozen, the same descent does not |
| Its own attitude | `OWNATT` | with the display's `ROLL` 20 deg and `PITCH` 10 deg wrong while reading valid, it flies the attitude asked (or completes a turn, at target level) and `ILAROLL`/`ILAPITCH` agree with the airplane |
| Its own air data | `OWNADC` | with the display's `ALT` 300 ft and `VS` 500 fpm wrong while reading valid, it still lets go 100 ft past a `VS` limit (attitude level) or holds the airplane's altitude within 100 ft for 40 s (target level) |
| Its own static source | `OWNSTATIC` | with the airplane's static line blocked for the display and every transducer on it, it still lets go past a limit |
| A simulator's | `SIM` | the rig flies a model. The word grants nothing (9.13) |

The bounds and limits are attitude-level requirements: a provider that flies
only targets owes them only if it declares them, and then fails them, since
they cannot run on it.

**A cross-check fails `OWNATT` today.** A provider that flies its own
attitude and also compares it with the display's, letting go on a miscompare,
lets go in the own-attitude section, and that section passes only with no
release. That provider is the better design: it alone would also catch the
display's attitude failing. No shipped provider cross-checks. Accepting such a
release, with its reason reported, is a follow-on (BACKLOG ILMON4): it must
still fail a provider that flies the display's keys and lets go only on the
bias's step.

**The verdict.** PASS only when every section owed passed. A section owed that
fails, or that cannot run on your rig (no hook for the sensor it needs), is a
FAIL: a declared capability with no passing section is a failure. A section
not owed still runs where it can and is reported as measured, never counted,
so you see what declaring a word would take.

## The rig: what you write

Your provider runs on a bus the suite drives. A bus is an object with:

| Call | Does |
|---|---|
| `read(key)`, `valid(key)` | the value; whether it is not old, bad or failed |
| `write_cmd(line)`, `write(key, value)` | one `ILCMD` write; any other write (`ILPCMD`, `ILRCMD`) |
| `now()`, `sleep(s)` | seconds on the bus's clock; let `s` seconds pass (flying a model, or waiting) |
| `say(text)` | a log line |
| `bias` | a dict of display key to an offset the bus adds before it writes that key |

and, where your rig can, these hooks. A section that needs one your rig lacks
is untestable there:

| Hook | Needed by | Does |
|---|---|---|
| `reset(alt, heading)` | every attitude-level case | the airplane placed level at `alt` ft on `heading` deg true, the provider let go |
| `freeze_own_static(on)` | `INERTIALV` | your provider's own altimeter and vertical speed held while the airplane moves on |
| `block_static(on)` | `OWNSTATIC` | the airplane's one static line blocked |
| `simulated` | `SIM` | True when the airplane is a model |
| `latency_s` | every time limit | how much later than your provider the bus sees a change, for a link |

The bus writes the display's sensors from the airplane, as the display's own
would, by a writer that is not your provider. The suite judges the airplane
by them, less the bias it planted. Your provider must not write them. A bus
that writes a sensor only as its link reports it (SITL's) lags a change of
the bias: the suite judges no sample within 1 s of one, and removes a bias at
the end of the case that planted it.

Three rigs ship, each a working example (`tests/conformance_rigs.py`): the
stand-in, X-Plane's provider on a model of X-Plane, and the box behind its
netfix parent, where every key crosses the Net-FIX wire format. The SITL
harness's buses are two more (`tests/sitl/sitl_bus.py`, `standin_bus.py`).

## Running it

In a test, on the gateway's database:

```python
from tests import inner_loop_conformance as suite

results = suite.run(my_bus)
print(suite.report(results, "my provider", my_bus.read("ILCAPS"), my_bus.read("ILMON")))
assert suite.verdict(results) == suite.PASS
```

Behind MAVLink on ArduPlane SITL, as the CI job does, the suite is a sequence
of the SITL harness:

```sh
PYTHONPATH=src python -m tests.sitl.run --sequence conformance --inner-loop sitl --out reports/sitl
```

It writes `reports/sitl/conformance/sitl/report.md` and `summary.json`, and
exits 0 on PASS, 1 on FAIL, 2 on VOID (the rig could not set up). A provider
of your own behind a link of its own needs a bus like `sitl_bus.py` that
starts it and writes the display's sensors.

`tests/test_inner_loop_conformance.py` runs the suite on every shipped
provider, and on providers planted to declare what they lack (no bounds, no
vertical-speed limit, an attitude loop closed on the display's `ROLL`, no
air-data check, no release on command loss, an unknown word, a word no rig can
show, a word withdrawn while engaged), each of which must fail. Fourteen more,
QA's, are each wrong beside a trip (a rate trip at 1,150 fpm, a 12.5 s rate
timer, an altitude trip 140 ft past), on one side of a bound or limit only
(the altitude bound on a descent only, the rate bound only when too fast, the
lateral bound on `HDG` only, a sign error that calls any left bank away, the
bank clipped on the right only, the pitch slewed nose-up only), or otherwise
off what the first cases set (a turn away judged past 20 deg of bank, or once
grown 14 deg; a bank capped at 23 deg whatever the limit; the rate's reason
past a climbing limit; a word added between engagements). Write your own
provider's planted failure the same way: a suite that passes everything has
shown nothing.

## The reports for the shipped providers

`doc/evidence/ilmon2/` holds one report per shipped provider, and the
commands that made them.
