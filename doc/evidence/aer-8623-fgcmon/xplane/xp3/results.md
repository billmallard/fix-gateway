## Steps

| t (s) | Step | Result | Measured |
|---|---|---|---|
| 140.1 | caps | pass | {"caps": "AP,FD,LVL,HDG,NAV,VS,ALT,DISC"} |
| 176.1 | weather read back | pass | {"rturb0": 0.30000001192092896, "rturb4": 0.30000001192092896, "rwind0_ms": 7.716660022735596, "rdir0": 270.0, "aturb0": 0.30000001192092896, "awind0_kt": 14.999985694885254, "wx_source": 0.0, "change_mode": 3.0, "g_nrml": 1.0873398780822754, "psi": 36.515174865722656, "mag_psi": 24.90418243408203} |
| 176.9 | engage | pass | {"mode": ["True", "ROL", "VS", "", "False", ""]} |
| 210.6 | soak: HDG 90 R | pass | {"bug": 115, "head": 110.09628295898438} |
| 285.7 | soak: HDG 120 L | pass | {"bug": 355, "head": 358.3775939941406} |
| 336.1 | soak: HDG 45 R | pass | {"bug": 41, "head": 36.99791717529297} |
| 527.1 | soak: VS -500, captured 1,000 ft down | pass | {"altsel": 8700, "altref": "8700", "alt": 8713.5361328125, "vssel": "-500"} |
| 706.3 | soak: VS +500, captured 1,000 ft up | pass | {"altsel": 9700, "altref": "9700", "alt": 9673.4833984375, "vssel": "500"} |
| 766.4 | soak: plan loaded | pass | {} |
| 766.4 | soak: ACT 2 | pass | {"xtk": "-1.0013228260640084"} |
| 777.0 | soak: NAV armed and captured | pass | {"xtk": "-0.9132111243491055"} |
| 874.9 | soak: NAV turn at B | pass | {"worst_xtk": 0.913} |
| 978.6 | soak: NAV turn at C | pass | {"worst_xtk": 0.241} |
| 1081.0 | soak: NAV turn at D | pass | {"worst_xtk": 0.195} |
| 1190.9 | soak: NAV flown to past E | pass | {"msg": "NAV lost: past the last waypoint"} |
| 1223.5 | soak: HDG fill 1 | pass | {"bug": 260, "head": 255.51043701171875} |
| 1289.4 | soak: HDG fill 2 | pass | {"bug": 169, "head": 173.63525390625} |
| 1356.3 | soak: HDG fill 3 | pass | {"bug": 260, "head": 255.003662109375} |
| 1422.8 | soak: HDG fill 4 | pass | {"bug": 169, "head": 173.88780212402344} |
| 1489.3 | soak: HDG fill 5 | pass | {"bug": 261, "head": 256.28497314453125} |
| 1554.6 | soak: HDG fill 6 | pass | {"bug": 172, "head": 176.6372528076172} |
| 1620.5 | soak: HDG fill 7 | pass | {"bug": 263, "head": 258.3008117675781} |
| 1685.8 | soak: HDG fill 8 | pass | {"bug": 174, "head": 178.91966247558594} |
| 1750.3 | soak: HDG fill 9 | pass | {"bug": 265, "head": 260.0553283691406} |
| 1815.0 | soak: HDG fill 10 | pass | {"bug": 177, "head": 181.46910095214844} |
| 1978.0 | soak: no monitor trip and no AP line on CAS | pass | {"minutes": 30.0, "trips": []} |
| 1990.4 | AP MISCOMPARE: ROLL +8 raises it | pass | {"s": 2.21, "msg": "AP MISCOMPARE: bank 8 deg, inner loop -0"} |
| 1990.4 | AP MISCOMPARE: the CAS line | pass | {"cas": [["3", "APMISCMP", "AP MISCOMPARE"]]} |
| 1990.6 | AP MISCOMPARE: the autopilot stays on | pass | {} |
| 1990.8 | AP MISCOMPARE: cleared | pass | {} |
| 2009.3 | AP MISTRACK: VS +900 raises it | pass | {"s": 5.22, "msg": "VS mistrack: climbing the wrong way"} |
| 2009.3 | AP MISTRACK: the CAS line | pass | {"cas": [["2", "APMISTRK", "AP MISTRACK"]]} |
| 2009.5 | AP MISTRACK: the autopilot stays on | pass | {} |
| 2009.7 | AP MISTRACK: cleared | pass | {} |
| 2022.5 | AP LIMIT: ROLL +45 raises it | pass | {"s": 2.21, "msg": "AP LIMIT: bank 45 deg, pitch 1 deg"} |
| 2022.5 | AP LIMIT: the CAS line | pass | {"cas": [["3", "APLIMIT", "AP LIMIT"]]} |
| 2022.5 | AP LIMIT: an AUTO disengage | pass | {"src": "AUTO"} |
| 2022.5 | AP LIMIT: the inner loop released | pass | {"ilmsg": ""} |
| 2024.5 | AP LIMIT: the heartbeat stopped | pass | {"before": "18879", "after": "18879"} |
| 2027.9 | AP LIMIT: cleared by the pilot's DISC | pass | {} |
| 2028.9 | AP LIMIT: the heartbeat runs again | pass | {"before": "18881", "after": "18891"} |

## The soak

From t = 177 s to the first plant at 1988.2 s: 30.2 min, the autopilot engaged 100.0% of it.

| Lateral mode | share | Vertical mode | share |
|---|---|---|---|
| GPS | 22.9% | ALT | 86.2% |
| HDG | 77.1% | VS | 13.8% |
| ROL | 0.0% | - |  |

Bank: max 23.9 deg.
EFIS bank against the inner loop's own: median 0.25 deg, 99th percentile 2.13, max 15.78 (AP MISCOMPARE needs 5 deg for 2 s).

Weather read back at the end of the soak: region turbulence 0.30000001192092896 (layer 0), 0.30000001192092896 (layer 4); aircraft turbulence 0.30000001192092896; region wind 7.716660022735596 m/s from 270.0; aircraft wind 14.99998664855957 kt; weather_source 0.0, change_mode 3.0.
Normal load factor, spread within each second: median 0.226 g, 90th percentile 0.353 g, max 0.622 g (1685 s).

## Every verdict, APMSG and AP CAS change

| t (s) | UTC | phase | key | value | bank | VS | lat / vert |
|---|---|---|---|---|---|---|---|
| 129.8 | 00:27:15Z | setup | APMISTRK | false | 0.0 | 0.0 |  /  |
| 129.8 | 00:27:15Z | setup | APMISCMP | false | 0.0 | 0.0 |  /  |
| 129.8 | 00:27:15Z | setup | APLIMIT | false | 0.0 | 0.0 |  /  |
| 129.8 | 00:27:15Z | setup | APMSG | "" | 0.0 | 0.0 |  /  |
| 129.8 | 00:27:15Z | setup | CAS | [] | 0.0 | 0.0 |  /  |
| 1190.7 | 00:44:56Z | soak | APMSG | "NAV lost: past the last waypoint" | 0.09004570543766022 | 73.20474243164062 | ROL / ALT |
| 1200.8 | 00:45:06Z | soak | APMSG | "" | 21.690977096557617 | 145.1809844970703 | HDG / ALT |
| 1990.3 | 00:58:15Z | miscompare | APMISCMP | true | 7.5772804617881775 | 33.339385986328125 | HDG / ALT |
| 1990.3 | 00:58:15Z | miscompare | APMSG | "AP MISCOMPARE: bank 8 deg, inner loop -0" | 7.5772804617881775 | 33.339385986328125 | HDG / ALT |
| 1990.3 | 00:58:15Z | miscompare | CAS | [["3", "APMISCMP", "AP MISCOMPARE"]] | 7.5772804617881775 | 33.339385986328125 | HDG / ALT |
| 1990.7 | 00:58:16Z | miscompare | APMISCMP | false | -0.6362304091453552 | 42.95585632324219 | HDG / ALT |
| 1995.7 | 00:58:21Z | miscompare | CAS | [] | -0.854281485080719 | 85.00820922851562 | HDG / ALT |
| 2000.3 | 00:58:26Z | mistrack | APMSG | "" | -1.0910123586654663 | 83.30159759521484 | HDG / VS |
| 2009.1 | 00:58:34Z | mistrack | APMISTRK | true | -0.26136934757232666 | 509.7471008300781 | HDG / VS |
| 2009.1 | 00:58:34Z | mistrack | APMSG | "VS mistrack: climbing the wrong way" | -0.26136934757232666 | 509.7471008300781 | HDG / VS |
| 2009.1 | 00:58:34Z | mistrack | CAS | [["2", "APMISTRK", "AP MISTRACK"]] | -0.26136934757232666 | 509.7471008300781 | HDG / VS |
| 2009.6 | 00:58:35Z | mistrack | APMISTRK | false | -0.7887519598007202 | -333.27691650390625 | HDG / VS |
| 2014.9 | 00:58:40Z | mistrack | CAS | [] | -0.09057017415761948 | 90.0181884765625 | HDG / ALT |
| 2019.2 | 00:58:44Z | mistrack | APMSG | "" | -1.0954899787902832 | -93.6415023803711 | HDG / ALT |
| 2022.4 | 00:58:48Z | limit | APLIMIT | true | 44.704813838005066 | 17.98399543762207 | HDG / ALT |
| 2022.4 | 00:58:48Z | limit | APMSG | "AP LIMIT: bank 45 deg, pitch 1 deg" | 44.704813838005066 | 17.98399543762207 | HDG / ALT |
| 2022.4 | 00:58:48Z | limit | CAS | [["3", "APLIMIT", "AP LIMIT"]] | 44.704813838005066 | 17.98399543762207 | HDG / ALT |
| 2027.8 | 00:58:53Z | limit | APLIMIT | false | -0.44574958086013794 | -154.09921264648438 | HDG / ALT |

**Trips in the soak: 0.**
