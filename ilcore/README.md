# ilcore: our own inner loop's core

ILOOP2 (fix-gateway#721). The design is `doc/own_inner_loop.md`, as rescoped by ATTSEAM1: the core
is step 3 only. It takes a commanded pitch and bank and drives an elevator and an aileron, inside the
limits that trust no command. **Simulator only:** nothing here moves a servo in an aircraft before
FGCDISC's bench gate (`doc/flight_guidance.md` 9.10).

## What it does

One call, `ilc_step(state, inputs, params, outputs)`, at a fixed step on the simulator's clock (50 Hz
on the bench). `ilcore.h` gives every field and its unit.

- **Pitch:** `de = de_i + s [k_t (theta_c - theta) - k_q (q - q_turn)] + de_turn`, with `de_i`
  integrating `s k_ti (theta_c - theta)`. `q_turn` is the pitch rate a level turn needs.
  `de_turn = s k_turn (1/cos(phi) - 1)` is the turn's feed-forward. Both are 0 above the bank
  limit, and also in a recovery once the bank passes 30 deg.
- **Roll**, step 3's twin: `da = da_i + s [k_phi (phi_c - phi) - k_p p]`.
- **The schedule:** `s = (v_ref / IAS)^2`, clamped. With the airspeed lost, it holds the last good
  value.
- **Limits that trust no command:** pitch -10 to +15 deg. The pitch command is slewed at the
  Euler rate of 0.2 g, and may lead that slew by `pitch_step`, 1.5 deg, the guidance law's own
  lead step at a rate change, as 9.11 item 2 allows (ILBOUND1; `fixgw.inner_loop.Bounds`). So a
  1 deg step is flown at once and a 12 deg step at the slew. Nothing moves in a pause. The bank is held to 60 deg and slewed at the roll rate. Each surface has an
  authority and a rate.
- **The recovery**, keyed on the state. It enters when the pitch leaves -10 to +15 deg or the bank
  passes 45 deg. It leaves after 2 s with the pitch within -8 to +13 deg and the bank under 40 deg.
  In the recovery the command starts at the present pitch and slews at +0.5 / -0.3 g, with no pull
  while the bank is over 30 deg.
- **The AOA limit:** it holds the pitch so that the normalised AOA stays under 0.7. It acts only
  while the vane is fresh and agrees with the lift-implied value. Otherwise it says "AOA lost".
- **Sensor losses:** an old or bad attitude or rate gives "Pitch sensor lost", and old or bad air
  data gives "Air data lost". Both let go.
- **The air-data response check:** the core lets go with "Air data lost" when the pitch moves more
  than 3 deg and the vertical speed moves less than half of `TAS sin(dtheta)` within 5 s. That
  catches a frozen static port.
- **Bumpless engage:** each command starts at the airplane's attitude, and the elevator starts at
  its own position, clamped to the authority.
- **Anti-windup on every clamp:** each integrator stops only in the direction that drives further
  into a clip. It also stops while the host senses the pilot on the controls.
- **`peff`:** the elevator less the turn's feed-forward, in % of travel. This is `ILPEFF` for
  `AP TRIM` (APTRIM1).

C99, float32, no heap, no I/O, no clock. All state is the caller's struct, and every loop has a fixed
bound. Nothing outside this directory feeds the build.

## Build and check

```sh
make            # libilcore.so, for the bench host and the tests (ctypes)
make check      # the core's own vectors (vectors.c)
```

Both use `-std=c99 -Wall -Wextra -Werror -pedantic`. CI runs `make -C ilcore all check`, and fails,
never skips, when there is no compiler. `tests/ilbox/` flies the core through ctypes, built by
`fixgw.ilbox.core.build()` with the same flags.

## The numbers

`ilc_default_params` holds proposals for the X-Plane SR22.

- **Step 3's gains** (`k_t` 0.10, `k_q` 0.05, `k_ti` 0.012; `k_phi` 0.025, `k_p` 0.006, `k_pi`
  0.0005) were tuned on ATTSIM1's SR22 flown from its surfaces (`tests/sr22_surface.py`). Its short
  period and roll mode are fitted to X-Plane's servo entry (`doc/evidence/iloop2/fit_surface.py`).
  A 3 deg pitch step reaches 90% in 2.1 to 3.6 s from 105 to 185 KTAS. A 15 deg bank step reaches
  90% in 1.6 to 2.1 s, with at most 5% overshoot. ILOOP3's tune sequence (`fixgw.ilbox.tune`, in
  the box, not here) sets them for an airframe from its own response, with `k_turn`, `v_ref_kias`
  and the clamp on `s`; the box flies its record with `--params`. These defaults stay as the
  bench's when no record is given.
- **The surfaces' rate,** 0.5 of travel a second, stands for a GA servo: 2 s from centre to a stop,
  4 s from stop to stop. It is a proposal, not a measured servo. No case here is limited by it: the
  largest elevator rate in LVL from 26 deg nose down is about 0.04 of travel a second.
- **`aoa_deg_per_unit`** (14) is a placeholder. The bench has no calibrated vane, so the AOA limit is
  off there (the host passes no vane), and only the tests exercise it.
- **The sensor timeout** of 0.2 s is the design's starting value. The box logs X-Plane's frame-gap
  distribution every 60 s, and `doc/evidence/iloop2/` records the session's distribution.
- Everything else is `doc/own_inner_loop.md` section 4's table.
