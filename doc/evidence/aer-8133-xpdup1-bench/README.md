# XPDUP1 on the X-Plane bench: one path per key (AER-8133, fix-gateway#553)

Beelink bench, 2026-12-15, inside sim-bench sessions `247d44e1c83d` and
`a541bfca3018` (V27 at 7,000 ft, `profile.yaml`). X-Plane 12's Data Output
reached the gateway throughout: 40 DATA rows about 19 times a second, beside
the RREF replies, on the same socket (udp 49001).

The bench's live `connections/xplane.yaml` was the 2026-12-14 configuration
that bounced the ADI (`data/xplane_bench_run.yaml`): DATA rows 3, 4, 17, 18
and 20 mapped, and the standing RREF block mapping the same 14 keys. Only the
fix-gateway code changed between the phases:

| Phase | UTC | fix-gateway | Climbing turn (over the bus, `ap.py`) |
|---|---|---|---|
| before, bus only | 07:14:31 | dev `06d6c4ea` | HDG +90, VS +700 (the session then aborted on low airspeed) |
| before, glass | 07:41:11 | dev `06d6c4ea` | HDG +90, VS +500 |
| after | 07:45:49 | `aer-8133/xplane-one-path` `552bb9c2` | HDG +90, VS +300 |

The 07:14 glass is not evidence: pyEfis had lost its connection after a
manual fixgw restart and showed red X's. The bus log of that phase is good.
At 07:41 the bench was on dev only because another run had staged its own
branch over mine at 07:23 and restored dev at 07:29 (the checkout's reflog).
That made 07:41 a second "before", with live glass. At 07:45 the branch was
staged again. The reflog and `ActiveEnterTimestamp` were read before and
after the capture, and both showed 552bb9c2 running.

## What pyEfis received

![PITCH on the bus, 2 s of each phase](pitch_bus.png)

PITCH as netfix delivered it, two seconds of each phase, on the same 0.8 deg
span. Left: dev, 07:43:20. Right: XPDUP1, 07:46:10.

From `busflick.py` over the whole climbing-turn window. A reversal is an
update that changes direction from the one before:

| Key | dev 07:14 | dev 07:41 | XPDUP1 07:45 |
|---|---|---|---|
| PITCH | 43.0/s, 90% reversals, median 0.145 deg | 42.9/s, 89%, 0.148 deg | 24.4/s, 1%, max 0.003 deg |
| ROLL | 43.0/s, 89%, 0.233 deg | 42.9/s, 89%, 0.232 deg | 24.4/s, 0%, 0 |
| ALAT | 43.0/s, 90%, 0.121 g | 42.9/s, 89%, 0.101 g | 24.4/s, 86%, 0.000 g (g_side's own sub-milli-g dither) |
| AOA (DATA row 18, single path) | 19.3/s | 19.2/s | 19.0/s, live |

## On the glass

![ADI, 8 consecutive frames, before and after](adi_frames.png)

Eight consecutive frames (33 ms apart) cropped around the aircraft symbol,
upscaled 2x nearest-neighbour, 20 s into each capture (left: dev, about
07:41:26; right: XPDUP1, about 07:46:05).
On the left, the pitch ladder steps up and down between frames by about
4 to 6 px. The ADI scale here is about 27 px per degree, and the offset is
0.15 to 0.2 deg. On the right it holds still. `clip_before.mp4` and
`clip_after.mp4` are 10 s of each, cropped to the ADI.

`after_frame.png` is the full left half of the screen at the same moment, in the
right climbing turn: AP, HDG, VS +300, ALT armed at 9,400. `before_frame.png`
is the same view in the 07:41 turn.

## Why both feeds did not write the same value

A probe (`probe.py`), its own RREF client on another port, subscribed the
candidate datarefs beside a capture of the DATA rows. This was in session
`bc0add33005c` at 07:19Z, 1184 DATA packets (`defs.py`, `results.txt`):

| DATA slot | matches | does not match |
|---|---|---|
| row 17 slot 0 (pitch) | `true_theta`, within 0.0006 deg | `theta`, median 0.088 deg off |
| row 17 slot 1 (roll) | `true_phi`, within 0.0012 deg | `phi`, median 0.25 deg off |
| row 4 slot 4 | `g_nrml`, within 0.0001 g | |
| row 4 slot 5 | `-g_axil`, within 0.0046 g | `g_side` |
| row 4 slot 6 | `g_side`, within 0.0004 g | |

So the two feeds carry different quantities. DATA row 17 gives attitude
against the local vertical (`true_theta`, `true_phi`). The bench's RREF block
reads `theta` and `phi`. DataRefs.txt gives `theta` as "the pitch relative
to the plane normal to the Y axis ... OpenGL coordinates" and `true_theta` as
"the pitch of the aircraft relative to the earth precisely below the
aircraft" (and the same for `phi`/`true_phi`; the copy in X-Plane's
XPlane2Blender repo, `io_xplane2blender/resources/DataRefs.txt`). Here they were a few tenths of a degree away. In
the 07:14 turn the pitch and roll offsets traded off as the heading
changed, at a near-constant magnitude (0.28 deg at the start, 0.29 at the
end; `offsets.py`). That is a tilt fixed to the earth, not a lag. It hardly
followed the rate of change. Each feed arrived about 20 times a second, so
PITCH and ROLL flipped between the two definitions on nearly every update.

ALAT is a separate defect. The shipped config read it from row 4 slot 5,
which is the axial load (about sin(pitch): 0.09 to 0.14 g in the climb). The
bench's RREF block reads `g_side`, so the slip ball flipped by about 0.1 g.

GS, HEAD, TRACK, VPATH, IAS, TAS and VS agreed between the feeds to within
noise (`twofeeds.py`). LAT, LONG and MAGVAR agreed exactly.

## Reproduce

```sh
gunzip -k data/*.gz
SRC=../../../src     # a fix-gateway checkout's src/
python3 defs.py data/probe_data.pcap data/probe.jsonl $SRC
python3 twofeeds.py data/run1_before_0714.pcap data/xplane_bench_run.yaml $SRC
python3 offsets.py data/run1_before_0714.pcap data/xplane_bench_run.yaml $SRC PITCH ROLL ALAT
python3 busflick.py data/run2_bus.jsonl PITCH 07:45:49 07:46:40
python3 plot_pitch.py data/run1_bus.jsonl 07:43:20 data/run2_bus.jsonl 07:46:10 pitch_bus.png
```

On the bench, under `~/bench-scratch/aer8133`:

- `buslog.py <dir>` logs the attitude and AP keys from netfix.
- `sh capture.sh <dir> <tag> 60` captures udp 49001 with tcpdump and records the screen with ffmpeg x11grab. Unlike a SIGUSR1 grab, x11grab includes the GL attitude panel.
- `python3 ap.py 90 800 300` sets HEADBUG and presses HDG, then sets ALTSEL and VSSEL and presses VS. These are the `APCMD`/`APCMDSEQ` writes the panel makes.

The frame strips came from
`ffmpeg -ss 20 -i <mp4> -vf "crop=360:110:444:300,scale=720:220:flags=neighbor,tile=1x8" -frames:v 1`.

## Bench state afterwards

fix-gateway is back on dev `06d6c4ea` (`bench-deploy.sh --restore=fix-gateway`).
The live `xplane.yaml` is back on the 2026-12-14 stopgap, with DATA rows
blanked except AOA, from `xplane.yaml.bak-aer8133-20261215T071028Z`. Once
XPDUP1 is on dev, the stopgap is no longer needed, but it does no harm.
