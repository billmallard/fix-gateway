# APRILS1: evidence for the coupled-approach design record

For `doc/coupled_approaches.md` (AER-9629, fix-gateway#900). Design evidence only: nothing here is
flown by the guidance computer, which has no approach mode yet.

## The study: `approach_sim.py`, `results.md`, `lateral_laws.png`

A point mass at a fixed true airspeed, banking at 5 deg/s through a 0.7 s lag toward 1 deg of bank
per deg of track error, up to the guidance computer's standard-rate bank limit, with an ideal localizer (700 ft wide at the threshold, the antenna 7,000 ft
past it) and glideslope (3 deg, full scale 0.7 deg, the antenna 1,000 ft past the threshold). The
law reads the needle 0.5 s late. Gusts are first-order lateral noise with a 4 s correlation; a beam
bend is a sine along the course. Each gusty case is the 95th percentile of 40 seeds.

It compares three lateral laws: VORNAV1's VOR law as built (the needle read as 10 deg full scale),
a fixed angular gain on the localizer's own scale, and the needle made a cross-track by the distance
to the antenna, then the GPS law, with T 20 s outside the FAF and 12 s or 8 s inside. It then flies
the distance law with the distance and the antenna's position wrong, and the glideslope capture
from below.

**Corrected after AERO's review (fix-gateway#904, AER-9643, finding 9):** the capture now uses the
course width the law believes (from the assumed antenna), not the true radio's; the bank limit is
standard rate (about 15 deg at 100 KTAS), not 20 deg, which raised the 90 deg cut's overshoot from
0.29 to 0.62 of full scale; the distance the law believes is named `d_law`. AERO's four review
scripts, posted on the PR, add the Annex 10 Cat I bend envelope, needle noise, the integral and a
vertical gust, and import this file unchanged.

**Limits.** It is not a flight model. The roll response is quicker than X-Plane's SR22's, the
vertical axis has no gust, and the radio has no noise beyond the bend. It sizes gains for AERO's
review and shows the trade between needle tracking and bank activity; the X-Plane runs of APRXP1
are the evidence for the airplane.

Regenerate (Python 3, matplotlib only for `--plot`), from the repo root:

```bash
python3 doc/evidence/aprils1/approach_sim.py --plot
```

## Pictures: `strip_*.png`, `panel_*.png`, `apr_strip_states.png`

pyEfis's shipped mode strip (`ap_annunciator`, 600 x 44) and autopilot panel (`autopilot_panel`,
600 x 260), drawn offscreen with each state of `doc/coupled_approaches.md` section 0 set by hand.
The strip draws whatever `APLAT`, `APLATARM`, `APVERT` and `APVERTARM` carry, so `LOC` and `GS`
need no display change. A state that follows a change of mode is drawn boxed, as the strip draws a
new mode for its first 10 s, in the "on" half of its blink. `apr_strip_states.png` is the eight
strips at 2x, nearest-neighbour, with captions, for the card.

Drawn at pyEfis `dev` `5d899127` (2027-01-01) by `render_strip.py`:

```bash
# in a pyEfis checkout, with Qt and a DejaVu font findable
cp <fix-gateway>/doc/evidence/aprils1/render_strip.py docs/images/autopilot/
GENERATE_SCREENSHOTS=1 PYTHONPATH=src:. QT_QPA_PLATFORM=offscreen \
    APRILS1_OUT=<fix-gateway>/doc/evidence/aprils1 \
    python3 -m pytest docs/images/autopilot/render_strip.py -o addopts= -q
rm docs/images/autopilot/render_strip.py
```

The contact sheet is built from the strips with Pillow: each strip scaled 2x with `Image.NEAREST`
under a one-line caption (the captions are in `doc/coupled_approaches.md` section 0).
