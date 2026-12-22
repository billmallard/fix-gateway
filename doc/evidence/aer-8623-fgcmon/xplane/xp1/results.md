## Steps

| t (s) | Step | Result | Measured |
|---|---|---|---|
| 140.5 | caps | pass | {"caps": "AP,LVL,HDG,NAV,VS,ALT,DISC"} |
| 176.5 | weather read back | pass | {"rturb0": 0.30000001192092896, "rturb4": 0.30000001192092896, "rwind0_ms": 7.716660022735596, "rdir0": 270.0, "aturb0": 0.30000001192092896, "awind0_kt": 14.99998664855957, "wx_source": 0.0, "change_mode": 3.0, "g_nrml": 0.9878251552581787} |
| 177.3 | engage | pass | {"mode": ["True", "ROL", "VS", "", "False", ""]} |
| 214.2 | soak: HDG 90 R | pass | {"bug": 116, "head": 111.02408599853516} |
| 291.9 | soak: HDG 120 L | pass | {"bug": 357, "head": 0.8605251312255859} |
| 340.9 | soak: HDG 45 R | pass | {"bug": 42, "head": 37.50020980834961} |
| 761.3 | soak: VS -500, captured 1,000 ft down | **FAIL** | {"altsel": 8700, "altref": "9730", "alt": 9624.833984375} |
| 1181.5 | soak: VS +500, captured 1,000 ft up | **FAIL** | {"altsel": 10600, "altref": "9730", "alt": 10234.7216796875} |
| 1241.5 | soak: plan loaded | pass | {} |
| 1241.5 | soak: ACT 2 | pass | {"xtk": "-1.0000115095224422"} |
| 1541.9 | soak: NAV armed and captured | **FAIL** | {"xtk": "-7.913114431506031"} |
| 1541.9 | soak: NAV turn at B | **FAIL** | {"worst_xtk": 7.913} |
| 1751.0 | soak: NAV turn at C | **FAIL** | {"worst_xtk": 8.87} |
| 1842.8 | soak: NAV turn at D | **FAIL** | {"worst_xtk": 0.168} |
| 1955.1 | soak: NAV flown to past E | pass | {"msg": "NAV lost: past the last waypoint"} |
| 1978.1 | soak: no monitor trip and no AP line on CAS | **FAIL** | {"minutes": 30.0, "trips": [{"t": 426.2, "utc": "05:08:36Z", "phase": "soak", "key": "APMISTRK", "value": true, "roll": 0.07147316634654999, "vs": 174.7980194091797, "aplat": "HDG", "apvert": "VS"}, {"t": 426.2, "utc": "05:08:36Z", "phase": "soak", "key": "CAS", "value": [["2", "APMISTRK", "AP MISTR |
| 1990.6 | AP MISCOMPARE: ROLL +8 raises it | pass | {"s": 2.21, "msg": "AP MISCOMPARE: bank 7 deg, inner loop -1"} |
| 1990.6 | AP MISCOMPARE: the CAS line | pass | {"cas": [["3", "APMISCMP", "AP MISCOMPARE"]]} |
| 1990.8 | AP MISCOMPARE: the autopilot stays on | pass | {} |
| 1991.0 | AP MISCOMPARE: cleared | pass | {} |
| 2009.5 | AP MISTRACK: VS +900 raises it | pass | {"s": 5.21, "msg": "VS mistrack: climbing the wrong way"} |
| 2009.5 | AP MISTRACK: the CAS line | pass | {"cas": [["2", "APMISTRK", "AP MISTRACK"]]} |
| 2009.7 | AP MISTRACK: the autopilot stays on | pass | {} |
| 2009.9 | AP MISTRACK: cleared | pass | {} |
| 2022.9 | AP LIMIT: ROLL +45 raises it | pass | {"s": 2.21, "msg": "AP LIMIT: bank 46 deg, pitch -2 deg"} |
| 2022.9 | AP LIMIT: the CAS line | pass | {"cas": [["3", "APLIMIT", "AP LIMIT"]]} |
| 2022.9 | AP LIMIT: an AUTO disengage | pass | {"src": "AUTO"} |
| 2022.9 | AP LIMIT: the inner loop released | pass | {"ilmsg": ""} |
| 2024.9 | AP LIMIT: the heartbeat stopped | pass | {"before": "18887", "after": "18887"} |
| 2028.3 | AP LIMIT: cleared by the pilot's DISC | pass | {} |
| 2029.4 | AP LIMIT: the heartbeat runs again | pass | {"before": "18889", "after": "18899"} |

## The soak

From t = 178 s to the first plant at 1988.4 s: 30.2 min, the autopilot engaged 100.0% of it.

| Lateral mode | share | Vertical mode | share |
|---|---|---|---|
| GPS | 11.4% | ALT | 48.2% |
| HDG | 78.7% | VS | 51.8% |
| ROL | 9.9% | - |  |

Bank: max 25.3 deg.
EFIS bank against the inner loop's own: median 0.25 deg, 99th percentile 1.91, max 13.66 (AP MISCOMPARE needs 5 deg for 2 s).

Weather read back at the end of the soak: region turbulence 0.30000001192092896 (layer 0), 0.30000001192092896 (layer 4); aircraft turbulence 0.30000001192092896; region wind 7.716660022735596 m/s from 270.0; aircraft wind 14.99998664855957 kt; weather_source 0.0, change_mode 3.0.
Normal load factor, spread within each second: median 0.267 g, 90th percentile 0.420 g, max 0.873 g (1684 s).

## Every verdict, APMSG and AP CAS change

| t (s) | UTC | phase | key | value | bank | VS | lat / vert |
|---|---|---|---|---|---|---|---|
| 129.4 | 05:03:40Z | setup | APMISTRK | false | 0.0 | 0.0 |  /  |
| 129.4 | 05:03:40Z | setup | APMISCMP | false | 0.0 | 0.0 |  /  |
| 129.4 | 05:03:40Z | setup | APLIMIT | false | 0.0 | 0.0 |  /  |
| 129.4 | 05:03:40Z | setup | APMSG | "" | 0.0 | 0.0 |  /  |
| 129.4 | 05:03:40Z | setup | CAS | [] | 0.0 | 0.0 |  /  |
| 139.7 | 05:03:50Z | setup | APMSG | "No altitude datum yet" | 1.5823707580566406 | -1373.17041015625 |  /  |
| 140.3 | 05:03:51Z | setup | APMSG | "" | 1.5823707580566406 | -1373.17041015625 |  /  |
| 426.2 | 05:08:36Z | soak | APMISTRK | true | 0.07147316634654999 | 174.7980194091797 | HDG / VS |
| 426.2 | 05:08:36Z | soak | APMSG | "VS mistrack: +174 fpm, not -500" | 0.07147316634654999 | 174.7980194091797 | HDG / VS |
| 426.2 | 05:08:36Z | soak | CAS | [["2", "APMISTRK", "AP MISTRACK"]] | 0.07147316634654999 | 174.7980194091797 | HDG / VS |
| 436.2 | 05:08:46Z | soak | APMSG | "" | -0.6540656685829163 | -12.939705848693848 | HDG / VS |
| 446.1 | 05:08:56Z | soak | APMSG | "VS mistrack: target not echoed" | -0.4079204797744751 | -61.84848403930664 | HDG / VS |
| 462.2 | 05:09:12Z | soak | APMSG | "" | -0.3865511119365692 | -86.73223876953125 | HDG / VS |
| 821.9 | 05:15:12Z | soak | APMISTRK | false | -0.41815662384033203 | 125.29743194580078 | HDG / VS |
| 827.1 | 05:15:17Z | soak | CAS | [] | -1.3557701110839844 | -166.11073303222656 | HDG / VS |
| 1955.0 | 05:34:05Z | soak | APMSG | "NAV lost: past the last waypoint" | -1.86250901222229 | 211.564453125 | ROL / ALT |
| 1964.9 | 05:34:15Z | soak | APMSG | "" | -0.45378556847572327 | 11.275147438049316 | ROL / ALT |
| 1990.5 | 05:34:41Z | miscompare | APMISCMP | true | 6.695972681045532 | -258.4068908691406 | HDG / ALT |
| 1990.5 | 05:34:41Z | miscompare | APMSG | "AP MISCOMPARE: bank 7 deg, inner loop -1" | 6.695972681045532 | -258.4068908691406 | HDG / ALT |
| 1990.5 | 05:34:41Z | miscompare | CAS | [["3", "APMISCMP", "AP MISCOMPARE"]] | 6.695972681045532 | -258.4068908691406 | HDG / ALT |
| 1990.9 | 05:34:41Z | miscompare | APMISCMP | false | -0.5463444590568542 | -243.86244201660156 | HDG / ALT |
| 1996.1 | 05:34:46Z | miscompare | CAS | [] | -1.323685884475708 | -10.282055854797363 | HDG / ALT |
| 2000.6 | 05:34:51Z | mistrack | APMSG | "" | -1.4987013339996338 | 100.04759979248047 | HDG / VS |
| 2009.4 | 05:35:00Z | mistrack | APMISTRK | true | -0.9130498170852661 | 875.6713352203369 | HDG / VS |
| 2009.4 | 05:35:00Z | mistrack | APMSG | "VS mistrack: climbing the wrong way" | -0.9130498170852661 | 875.6713352203369 | HDG / VS |
| 2009.4 | 05:35:00Z | mistrack | CAS | [["2", "APMISTRK", "AP MISTRACK"]] | -0.9130498170852661 | 875.6713352203369 | HDG / VS |
| 2009.8 | 05:35:00Z | mistrack | APMISTRK | false | -2.0067808628082275 | 1.376296043395996 | HDG / VS |
| 2014.8 | 05:35:05Z | mistrack | CAS | [] | -1.1707589626312256 | -187.46875 | HDG / ALT |
| 2019.4 | 05:35:10Z | mistrack | APMSG | "" | 1.7030651569366455 | 238.11949157714844 | HDG / ALT |
| 2022.9 | 05:35:13Z | limit | APLIMIT | true | 46.09950137138367 | -122.50222778320312 |  /  |
| 2022.9 | 05:35:13Z | limit | APMSG | "AP LIMIT: bank 46 deg, pitch -2 deg" | 46.09950137138367 | -122.50222778320312 |  /  |
| 2022.9 | 05:35:13Z | limit | CAS | [["3", "APLIMIT", "AP LIMIT"]] | 46.09950137138367 | -122.50222778320312 |  /  |
| 2028.3 | 05:35:18Z | limit | APLIMIT | false | -0.30318084359169006 | -391.3968200683594 |  /  |

**Trips in the soak: 2.**
