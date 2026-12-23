## Steps

| t (s) | Step | Result | Measured |
|---|---|---|---|
| 140.0 | caps | pass | {"caps": "AP,LVL,HDG,NAV,VS,ALT,DISC"} |
| 176.0 | weather read back | pass | {"rturb0": 0.30000001192092896, "rturb4": 0.30000001192092896, "rwind0_ms": 7.716660022735596, "rdir0": 270.0, "aturb0": 0.30000001192092896, "awind0_kt": 14.999987602233887, "wx_source": 0.0, "change_mode": 3.0, "g_nrml": 0.9213456511497498} |
| 176.8 | engage | pass | {"mode": ["True", "ROL", "VS", "", "False", ""]} |
| 212.5 | soak: HDG 90 R | pass | {"bug": 116, "head": 111.91582489013672} |
| 288.9 | soak: HDG 120 L | pass | {"bug": 357, "head": 1.7627782821655273} |
| 339.9 | soak: HDG 45 R | pass | {"bug": 42, "head": 40.57675552368164} |
| 531.1 | soak: VS -500, captured 1,000 ft down | pass | {"altsel": 8700, "altref": "8700", "alt": 8712.0927734375, "vssel": "-500"} |
| 710.1 | soak: VS +500, captured 1,000 ft up | pass | {"altsel": 9700, "altref": "9700", "alt": 9669.9541015625, "vssel": "500"} |
| 770.1 | soak: plan loaded | pass | {} |
| 770.1 | soak: ACT 2 | pass | {"xtk": "-1.0001042271713765"} |
| 781.0 | soak: NAV armed and captured | pass | {"xtk": "-0.9135271357102898"} |
| 878.1 | soak: NAV turn at B | pass | {"worst_xtk": 0.914} |
| 981.1 | soak: NAV turn at C | pass | {"worst_xtk": 0.265} |
| 1083.4 | soak: NAV turn at D | pass | {"worst_xtk": 0.171} |
| 1193.3 | soak: NAV flown to past E | pass | {"msg": "NAV lost: past the last waypoint"} |
| 1343.7 | soak: HDG fill 1 | **FAIL** | {"bug": 260, "head": 217.52874755859375} |
| 1410.6 | soak: HDG fill 2 | pass | {"bug": 130, "head": 134.59674072265625} |
| 1590.8 | soak: HDG fill 3 | **FAIL** | {"bug": 222, "head": 193.86231994628906} |
| 1655.8 | soak: HDG fill 4 | pass | {"bug": 106, "head": 109.95327758789062} |
| 1835.8 | soak: HDG fill 5 | **FAIL** | {"bug": 197, "head": 183.37925720214844} |
| 1977.8 | soak: no monitor trip and no AP line on CAS | **FAIL** | {"minutes": 30.0, "trips": [{"t": 816.7, "utc": "05:52:42Z", "phase": "soak", "key": "APMISTRK", "value": true, "roll": -8.349308013916016, "vs": 26.999643325805664, "aplat": "GPS", "apvert": "ALT"}, {"t": 816.7, "utc": "05:52:42Z", "phase": "soak", "key": "CAS", "value": [["2", "APMISTRK", "AP MIST |
| 1990.3 | AP MISCOMPARE: ROLL +8 raises it | pass | {"s": 2.21, "msg": "AP MISCOMPARE: bank 6 deg, inner loop -1"} |
| 1990.3 | AP MISCOMPARE: the CAS line | pass | {"cas": [["3", "APMISCMP", "AP MISCOMPARE"]]} |
| 1990.5 | AP MISCOMPARE: the autopilot stays on | pass | {} |
| 1990.7 | AP MISCOMPARE: cleared | pass | {} |
| 2007.3 | AP MISTRACK: VS +900 raises it | pass | {"s": 3.42, "msg": "VS mistrack: climbing the wrong way"} |
| 2007.3 | AP MISTRACK: the CAS line | pass | {"cas": [["2", "APMISTRK", "AP MISTRACK"]]} |
| 2007.6 | AP MISTRACK: the autopilot stays on | pass | {} |
| 2007.8 | AP MISTRACK: cleared | pass | {} |
| 2020.8 | AP LIMIT: ROLL +45 raises it | pass | {"s": 2.21, "msg": "AP LIMIT: bank 44 deg, pitch -1 deg"} |
| 2020.8 | AP LIMIT: the CAS line | pass | {"cas": [["3", "APLIMIT", "AP LIMIT"]]} |
| 2020.8 | AP LIMIT: an AUTO disengage | pass | {"src": "AUTO"} |
| 2020.8 | AP LIMIT: the inner loop released | pass | {"ilmsg": ""} |
| 2022.8 | AP LIMIT: the heartbeat stopped | pass | {"before": "18832", "after": "18832"} |
| 2026.2 | AP LIMIT: cleared by the pilot's DISC | pass | {} |
| 2027.2 | AP LIMIT: the heartbeat runs again | pass | {"before": "18834", "after": "18844"} |

## The soak

From t = 177 s to the first plant at 1988.1 s: 30.2 min, the autopilot engaged 100.0% of it.

| Lateral mode | share | Vertical mode | share |
|---|---|---|---|
| GPS | 22.8% | ALT | 86.2% |
| HDG | 77.2% | VS | 13.8% |
| ROL | 0.0% | - |  |

Bank: max 24.8 deg.
EFIS bank against the inner loop's own: median 0.29 deg, 99th percentile 2.43, max 13.86 (AP MISCOMPARE needs 5 deg for 2 s).

Weather read back at the end of the soak: region turbulence 0.30000001192092896 (layer 0), 0.30000001192092896 (layer 4); aircraft turbulence 0.30000001192092896; region wind 7.716660022735596 m/s from 270.0; aircraft wind 14.99998664855957 kt; weather_source 0.0, change_mode 3.0.
Normal load factor, spread within each second: median 0.233 g, 90th percentile 0.362 g, max 0.589 g (1684 s).

## Every verdict, APMSG and AP CAS change

| t (s) | UTC | phase | key | value | bank | VS | lat / vert |
|---|---|---|---|---|---|---|---|
| 129.9 | 05:41:15Z | setup | APMISTRK | false | 0.0 | 0.0 |  /  |
| 129.9 | 05:41:15Z | setup | APMISCMP | false | 0.0 | 0.0 |  /  |
| 129.9 | 05:41:15Z | setup | APLIMIT | false | 0.0 | 0.0 |  /  |
| 129.9 | 05:41:15Z | setup | APMSG | "" | 0.0 | 0.0 |  /  |
| 129.9 | 05:41:15Z | setup | CAS | [] | 0.0 | 0.0 |  /  |
| 139.5 | 05:41:24Z | setup | APMSG | "No altitude datum yet" | 1.7575019598007202 | -1058.554931640625 |  /  |
| 140.0 | 05:41:25Z | setup | APMSG | "" | 1.7575019598007202 | -1058.554931640625 |  /  |
| 816.7 | 05:52:42Z | soak | APMISTRK | true | -8.349308013916016 | 26.999643325805664 | GPS / ALT |
| 816.7 | 05:52:42Z | soak | APMSG | "GPS mistrack: 11 deg off" | -8.349308013916016 | 26.999643325805664 | GPS / ALT |
| 816.7 | 05:52:42Z | soak | CAS | [["2", "APMISTRK", "AP MISTRACK"]] | -8.349308013916016 | 26.999643325805664 | GPS / ALT |
| 821.1 | 05:52:46Z | soak | APMISTRK | false | -9.403491020202637 | 127.25541687011719 | GPS / ALT |
| 826.3 | 05:52:51Z | soak | CAS | [] | -7.547239780426025 | -161.66653442382812 | GPS / ALT |
| 826.8 | 05:52:52Z | soak | APMSG | "" | -7.181893825531006 | -146.87876892089844 | GPS / ALT |
| 1193.3 | 05:58:58Z | soak | APMSG | "NAV lost: past the last waypoint" | -1.412034511566162 | 70.87784576416016 | ROL / ALT |
| 1203.4 | 05:59:08Z | soak | APMSG | "" | 21.87105941772461 | -96.576171875 | HDG / ALT |
| 1990.1 | 06:12:15Z | miscompare | APMISCMP | true | 5.919211149215698 | -147.5338134765625 | HDG / ALT |
| 1990.1 | 06:12:15Z | miscompare | APMSG | "AP MISCOMPARE: bank 6 deg, inner loop -1" | 5.919211149215698 | -147.5338134765625 | HDG / ALT |
| 1990.1 | 06:12:15Z | miscompare | CAS | [["3", "APMISCMP", "AP MISCOMPARE"]] | 5.919211149215698 | -147.5338134765625 | HDG / ALT |
| 1990.5 | 06:12:15Z | miscompare | APMISCMP | false | -2.8474814891815186 | -106.9487075805664 | HDG / ALT |
| 1995.6 | 06:12:20Z | miscompare | CAS | [] | 1.8739967346191406 | 271.0198974609375 | HDG / ALT |
| 2000.2 | 06:12:25Z | mistrack | APMSG | "" | -0.968641996383667 | -344.8880310058594 | HDG / VS |
| 2007.3 | 06:12:32Z | mistrack | APMISTRK | true | -3.7264506816864014 | 395.879638671875 | HDG / VS |
| 2007.3 | 06:12:32Z | mistrack | APMSG | "VS mistrack: climbing the wrong way" | -3.7264506816864014 | 395.879638671875 | HDG / VS |
| 2007.3 | 06:12:32Z | mistrack | CAS | [["2", "APMISTRK", "AP MISTRACK"]] | -3.7264506816864014 | 395.879638671875 | HDG / VS |
| 2007.7 | 06:12:33Z | mistrack | APMISTRK | false | -4.805291175842285 | -526.970947265625 | HDG / VS |
| 2012.8 | 06:12:38Z | mistrack | CAS | [] | -0.19836091995239258 | 455.2577819824219 | HDG / ALT |
| 2017.4 | 06:12:42Z | mistrack | APMSG | "" | -0.40209853649139404 | -47.01121520996094 | HDG / ALT |
| 2020.7 | 06:12:46Z | limit | APLIMIT | true | 44.200464487075806 | 123.52322387695312 |  /  |
| 2020.7 | 06:12:46Z | limit | APMSG | "AP LIMIT: bank 44 deg, pitch -1 deg" | 44.200464487075806 | 123.52322387695312 |  /  |
| 2020.7 | 06:12:46Z | limit | CAS | [["3", "APLIMIT", "AP LIMIT"]] | 44.200464487075806 | 123.52322387695312 |  /  |
| 2026.0 | 06:12:51Z | limit | APLIMIT | false | -0.35388222336769104 | -106.37789154052734 |  /  |

**Trips in the soak: 2.**
