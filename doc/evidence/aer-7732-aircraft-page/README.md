# WEB1 evidence: the aircraft page at a phone's width (AER-7732)

The real gateway from a copy of the shipped config, with `demo` (on in the
shipped config) flying its KSBA-KSMX profile as the data source, and
`aircraft_page` and `fpl_exchange` turned on in `preferences.yaml.custom` as
a user would. Each page is rendered in headless Chrome at 390 CSS px wide,
device scale 2 (780 px images).

**What this is not:** a phone on the bench box's Wi-Fi. It is the same HTML
a phone would get, rendered by a desktop engine at a phone's width.

| File | What it shows |
|---|---|
| `status.png` | `/`: version, every plugin running with its own status lines, no load failures, the two packs from `sample_status.json`, the gateway details |
| `keys-alt.png` | `/keys?q=ALT`: the keys a plugin has written whose name or description holds ALT, with value, units, flags and writer (`demo`, `compute`) |
| `keys-written.png` | `/keys`: every key a plugin has written |
| `fpl-exchange-link.png` | fpl_exchange's page, unchanged but for the "Aircraft status" link at the bottom |
| `api_status.json`, `api_keys_alt.json`, `api_packs.json` | the read API's replies from the same run |
| `post.txt` | `POST /` and `POST /api/keys` answer 405 |
| `sample_status.json` | a hand-made pack status file in makerplane-data's `pyefis-data status --json` shape; the sandbox has no catalog to build a real one |

Regenerate from the repository root (headless Chrome, and fonts that
fontconfig can find):

    CHROME=/path/to/chrome-headless-shell sh doc/evidence/aer-7732-aircraft-page/capture.sh
