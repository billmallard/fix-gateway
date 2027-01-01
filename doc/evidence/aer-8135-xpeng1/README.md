# XPENG1 bench readings (AER-8135, fix-gateway#556)

The Beelink's fixgw with X-Plane 12's SR22 flying (sim-bench sessions for
AER-8136 and AER-8133, 2026-12-15). The bench's active `xplane.yaml` carried
the engine rows from Bill's 2026-12-14 session, which are the shipped rows
in this PR, without `OILT1`. The bench ran fix-gateway `aer-8133/xplane-one-path`
(dev plus one commit), which has no offset form, so `OILT1` reads old here.

- `capture2.jsonl`: 07:23:58Z to 07:29:15Z, 63 samples, steady power.
- `capture3.jsonl`: 07:45:10Z to 07:47:08Z, 24 samples, a power change.

Each line holds the FIX keys read over netfix (`[value, flags]`, flags
`aobfs`: annunciate, old, bad, fail, secfail) and, on a separate UDP port, the
raw X-Plane datarefs behind them plus independent twins: `ENGN_tacrad`
(rad/s) for RPM, the cockpit2 `CHT_CYL_deg_cel`, `ENGN_oil_temp_c`,
`acf_m_fuel_tot` and `acf_tank_rat` for full fuel. `acf_*_is_C` read 0 for
all three; whether those names exist at all is not known (an unknown name may
read 0), so nothing rests on them.

Reproduce, on the Beelink while X-Plane is up:

    python3 xpeng1_capture.py 10.110.10.167 240 > capture.jsonl

netfix closed the connection after 2 to 5 minutes in both runs
(BrokenPipeError); the lines before it are complete.
