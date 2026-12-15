# NAV radio keys (NAVR1)

NAVR1 (AER-7529, billmallard/fix-gateway#424, CAP-1104) gives the NAV radios
the contract the COM radios already have (`database/com_radio.yaml`, TESS6).
The keys live in the NAV block of `database/ahrs.yaml`, beside `NAV1CRS`,
`NAV1CDI` and the rest of each radio's slot.

## The rule: the radio reports, the pilot asks

| Key | Type | Meaning | Writer |
|---|---|---|---|
| `NAVnFREQ` | float, MHz | The active frequency the radio is tuned to. 0 = none. tol 2000 | The receiver, one writer |
| `NAVnSTDFREQ` | float, MHz | The standby frequency. 0 = none. tol 2000 | The receiver, one writer |
| `NAVnID` | str | The station ident the receiver **decodes** from the signal on the active frequency. Empty and `bad` while no station is received. tol 2000 | A receiver that decodes the ident; no other |
| `NAVnFREQSET` | int, kHz | The pilot's request to tune the active side (113900 is 113.90 MHz). tol 0 | The panel and the control heads |
| `NAVnSTDFREQSET` | int, kHz | The pilot's request to tune the standby side. tol 0 | The panel and the control heads |
| `NAVCMDn` | str | Command channel, `"<seq> VERB [arg]"` as `COMCMDn` and `FPLCMD`. `SWAP` is the only verb. tol 0 | The panel and the control heads, by seq |

`n` is 1 or 2. The NAV band is 108.00 to 117.95 MHz on 50 kHz channels (AIM
1-1-3.a). Localizers sit on the odd tenths below 112.00 MHz and VORs on the
rest, so every channel in the band is one or the other.

- **A radio acts on every request write.** The same frequency asked for twice
  is tuned twice, and two `SWAP` commands are two swaps. A request that is not
  a channel in the band, or a verb it does not know, is refused and logged.
  Nothing is clamped: the request keys' `max` is wide on purpose, because a
  clamp would turn a wrong request into a real channel.
- **The request keys are kHz ints**, as `COMACTFREQSETd` is: every channel
  is an exact integer, so a request never depends on float rounding.
- **`NAVnFREQSET` 0 asks for no frequency.** A receiver that can stop does
  (the SDR VOR releases its dongle); one that cannot (X-Plane) refuses it.
- **A writer of `NAVCMDn`** takes seq one past the seq of the last command on
  the bus. There is no acknowledgement key: a swap's result is the radio's
  report itself.
- **The bus shows the radio, never the request.** A request the radio refuses
  never shows.

## The one design call: who tunes the SDR VOR

Before NAVR1, `NAVnFREQ` was written by the pilot and read by the `sdr_vor`
plugin, which tuned itself to it. With a radio on the bus that reverses: the
receiver reports `NAVnFREQ` and the pilot asks through `NAVnFREQSET`. The SDR
VOR is itself a receiver, so it is a radio in this contract. It takes
`NAVnFREQSET`, `NAVnSTDFREQSET` and `NAVCMDn` on its own slot and reports
`NAVnFREQ` and `NAVnSTDFREQ`. A write to `NAVnFREQ` no longer tunes it, and
its next report overwrites it. The alternative was to leave `NAVnFREQ` a
pilot setting on SDR installs and a report on X-Plane installs. That is one
key with two meanings, and the reason the change was made in the same PR.

The SDR VOR does not decode the Morse ident, so it never writes `NAVnID`,
which stays old on its slot.

## Why `NAVnID` is a decoded ident only

AIM 1-1-3.c (2026-07-09 edition): "Some VOR equipment decodes the identifier
and displays it to the pilot for verification to charts, while other
equipment simply displays the expected identifier from a database to aid in
verification to the audio tones. ... If your equipment automatically decodes
the identifier, it is not necessary to listen to the audio identification."
The two displays carry different weight. So `NAVnID` holds only what a
receiver decoded from the signal. An ident looked up from the tuned frequency
belongs to the display, marked as a lookup, as roadmap 9.1's ADF block
decision (c) already rules for the ADF. That block has no `ADF1IDENT`,
because an ADF receiver does not decode the ident. Some VOR equipment does
(the AIM paragraph above), so the NAV block has the key, and a receiver that
cannot decode leaves it unwritten.

On the sim bench X-Plane's `navn_nav_id`, filled only while a station is
received, stands in for the decode.

## Receivers

- **X-Plane** (`plugins/xplane/nav.py`, the `nav:` block of
  `connections/xplane.yaml`): both radios, both frequencies, the ident, and
  the requests sent to the sim. A request is held as pending until the sim
  shows it, or 2 s pass. While it is pending, that side of the bus keeps the
  value it showed last, so the bus never shows a frequency the knob has
  already left. A swap holds both sides together, so
  the bus never shows one side swapped and the other not. A tune made in the
  sim shows at once. See `doc/plugins/xplane.rst`.
- **SDR VOR** (`plugins/sdr_vor`): one slot, NAV2 by default. See
  `docs/sdr_vor.md`.
- **CAN-FiX**: 1220 "VOR/ILS Frequency" index 0 is the current frequency.
  Mapping it on the `canfix` plugin is a follow-on, not part of NAVR1.

## Writer register

`database/writers.yaml` lists X-Plane under `sim` and `sdr_vor` under
`writers` for the reports, and both as readers of the requests. `NAVCMD1` and
`NAVCMD2` are `kind: command`, with the panel and the Tessera head granted in
`COMMAND_KEYS` (`tools/check_key_writers.py`), as `COMCMDn` is. The Tessera
NAV page (NAVR2, `doc/plugins/tessera.md`) writes them, and reads `NAVnFREQ`,
`NAVnSTDFREQ` and `NAVnID`; the glass radio is NAVR3.

## Out of scope

Tessera pages (NAVR2), the glass instrument (NAVR3), the configurator
(NAVR4), ident audio and the Morse tone (the audio panel), the CAN-FiX 1220
mapping, and DME.
